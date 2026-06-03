#!/usr/bin/env python3
"""
Mirror GNOME Focus Timer state to a Home Assistant input_text or input_select
helper over the REST API.

Pushed values: paused, stopped, idle, pomodoro, short-break, long-break.

Required env: HOME_ASSISTANT_BASE_URL, HOME_ASSISTANT_ACCESS_TOKEN,
HOME_ASSISTANT_ENTITY_ID. Optional: LOG_LEVEL.
"""

import asyncio
import logging
import os
import signal
from typing import Any

import aiohttp
from dbus_fast.aio import MessageBus
from dbus_fast.constants import BusType
from dbus_fast.errors import DBusError

log = logging.getLogger("focus-timer-home-assistant-bridge")

BUS_NAME = "io.github.focustimerhq.FocusTimer"
OBJECT_PATH = "/io/github/focustimerhq/FocusTimer"
IFACE_TIMER = "io.github.focustimerhq.FocusTimer.Timer"
IFACE_SESSION = "io.github.focustimerhq.FocusTimer.Session"

SINK_BY_DOMAIN = {
    "input_text": ("set_value", "value"),
    "input_select": ("select_option", "option"),
}


def _env(name: str) -> str:
    try:
        return os.environ[name]
    except KeyError:
        raise SystemExit(f"required environment variable not set: {name}")


class Bridge:
    def __init__(self, base_url: str, access_token: str, entity_id: str):
        self._access_token = access_token
        self._entity_id = entity_id

        domain = entity_id.split(".", 1)[0]
        if domain not in SINK_BY_DOMAIN:
            raise SystemExit(
                f"HOME_ASSISTANT_ENTITY_ID must be input_text.* or input_select.*, got {entity_id!r}"
            )
        service, self._payload_key = SINK_BY_DOMAIN[domain]
        self._service_url = f"{base_url.rstrip('/')}/api/services/{domain}/{service}"

        self._bus: MessageBus | None = None
        self._http: aiohttp.ClientSession | None = None
        # dbus-fast proxy interfaces are dynamically generated from
        # introspection XML, so static analysis can't see their methods.
        self._timer: Any = None
        self._session: Any = None
        self._attached = False
        self._last_pushed: str | None = None
        self._dirty = asyncio.Event()
        self._stop = asyncio.Event()

    async def run(self) -> None:
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        async with aiohttp.ClientSession(headers=headers) as self._http:
            self._bus = await MessageBus(bus_type=BusType.SESSION).connect()
            await self._watch_name_owner()
            await self._try_attach()

            loop = asyncio.get_running_loop()
            for s in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(s, self._stop.set)

            sync_task = asyncio.create_task(self._sync_loop())
            try:
                await self._stop.wait()
            finally:
                sync_task.cancel()
                self._bus.disconnect()

    async def _get_proxy(self, bus_name: str, path: str):
        bus = self._bus
        assert bus is not None
        intro = await bus.introspect(bus_name, path)
        return bus.get_proxy_object(bus_name, path, intro)

    async def _watch_name_owner(self) -> None:
        obj = await self._get_proxy("org.freedesktop.DBus", "/org/freedesktop/DBus")
        dbus_iface: Any = obj.get_interface("org.freedesktop.DBus")
        dbus_iface.on_name_owner_changed(self._on_name_owner_changed)

    def _on_name_owner_changed(self, name: str, old: str, new: str) -> None:
        if name != BUS_NAME:
            return
        if new and not old:
            log.info("Focus Timer appeared on the bus")
            asyncio.create_task(self._try_attach())
        elif old and not new:
            log.info("Focus Timer left the bus")
            self._attached = False
            self._timer = self._session = None
            self._mark_dirty()

    async def _try_attach(self) -> None:
        if self._attached:
            return
        try:
            obj = await self._get_proxy(BUS_NAME, OBJECT_PATH)
        except DBusError as e:
            log.info("Focus Timer not on bus yet: %s", e.text)
            return
        self._timer = obj.get_interface(IFACE_TIMER)
        self._session = obj.get_interface(IFACE_SESSION)
        props: Any = obj.get_interface("org.freedesktop.DBus.Properties")
        props.on_properties_changed(self._on_properties_changed)
        # .Changed is a fallback for properties not annotated to emit PropertiesChanged.
        self._timer.on_changed(self._mark_dirty)
        self._session.on_changed(self._mark_dirty)
        self._attached = True
        log.info("Attached to Focus Timer")
        self._mark_dirty()

    def _on_properties_changed(
        self, iface: str, changed: dict, invalidated: list
    ) -> None:
        if iface in (IFACE_TIMER, IFACE_SESSION):
            self._mark_dirty()

    def _mark_dirty(self, *_args) -> None:
        self._dirty.set()

    async def _sync_loop(self) -> None:
        DEBOUNCE_S = 0.1  # coalesce property-change bursts at transitions
        while True:
            await self._dirty.wait()
            await asyncio.sleep(DEBOUNCE_S)
            self._dirty.clear()
            value = await self._read_value()
            if value == self._last_pushed:
                continue
            log.info("State: %s -> %s", self._last_pushed, value)
            await self._push(value)
            self._last_pushed = value

    async def _read_value(self) -> str:
        if not self._attached or self._timer is None or self._session is None:
            return "stopped"
        try:
            if await self._timer.call_is_paused():
                return "paused"
            session_state = await self._session.get_current_state()
            if await self._timer.call_is_running():
                return session_state
            return "stopped" if session_state == "stopped" else "idle"
        except DBusError as e:
            log.warning("Failed to read state: %s", e.text)
            return "stopped"

    async def _push(self, value: str) -> None:
        assert self._http is not None
        body = {"entity_id": self._entity_id, self._payload_key: value}
        try:
            async with self._http.post(
                self._service_url,
                json=body,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status >= 400:
                    log.warning(
                        "POST %s -> %s: %s",
                        self._service_url,
                        resp.status,
                        (await resp.text())[:200],
                    )
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            log.error("POST %s failed: %s", self._service_url, e)


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    bridge = Bridge(
        base_url=_env("HOME_ASSISTANT_BASE_URL"),
        access_token=_env("HOME_ASSISTANT_ACCESS_TOKEN"),
        entity_id=_env("HOME_ASSISTANT_ENTITY_ID"),
    )
    try:
        asyncio.run(bridge.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
