# focus-timer-home-assistant-bridge

Mirrors [GNOME Focus Timer][ft] state into a single [Home Assistant][ha] helper entity over its REST API. The helper can drive scenes, announcements, and automations.

The bridge listens on the session D-Bus for Focus Timer state changes and pushes a one-word value to the helper on every transition.

[ft]: https://github.com/focustimerhq/FocusTimer
[ha]: https://www.home-assistant.io/

```mermaid
flowchart LR
ft[Focus Timer] -- D-Bus --> br([Bridge]) -- REST API --> ha[Home Assistant]
```

## State values

| Value         | Meaning                                           |
| ------------- | ------------------------------------------------- |
| `stopped`     | fully stopped, or Focus Timer not running         |
| `paused`      | timer paused                                      |
| `idle`        | between cycles: break ended, next pomodoro queued |
| `pomodoro`    | focus session running                             |
| `short-break` | short break running                               |
| `long-break`  | long break running                                |

This is roughly how the bridge picks a new state value on every property change:

```mermaid
flowchart TD
    start([property changed]) --> if_reachable{Focus Timer<br/>reachable?}
    if_reachable -- False --> stopped([stopped])
    if_reachable -- True --> if_paused{Timer.IsPaused?}
    if_paused -- True --> paused([paused])
    if_paused -- False --> if_running{Timer.IsRunning?}
    if_running -- True --> current_state(["Session.CurrentState<br/>(pomodoro | short-break | long-break)"])
    if_running -- False --> if_sess{"Session.CurrentState<br/>== stopped?"}
    if_sess -- True --> stopped
    if_sess -- False --> idle([idle])
```

## Home Assistant helper

Add this to `configuration.yaml`:

```yaml
input_text:
  focus_timer_state:
    name: Focus Timer State
    initial: stopped
    max: 16
```

Or use an `input_select` if you prefer a dropdown:

```yaml
input_select:
  focus_timer_state:
    name: Focus Timer State
    initial: stopped
    options:
      - stopped
      - paused
      - idle
      - pomodoro
      - short-break
      - long-break
```

Then reload YAML helpers from Developer Tools, or restart HA.

Example HA triggers:

```yaml
trigger:
  - platform: state
    entity_id: input_text.focus_timer_state
    to: short-break # short break start
  - platform: state
    entity_id: input_text.focus_timer_state
    from: short-break # short break end
  - platform: state
    entity_id: input_text.focus_timer_state
    to: pomodoro # focus session start
```

## Install

```bash
# Fedora
sudo dnf install python3-aiohttp python3-dbus-fast just

# Debian / Ubuntu
sudo apt install python3-aiohttp python3-dbus-fast just

just install
$EDITOR ~/.config/focus-timer-home-assistant-bridge/env
just enable
```

Logs: `journalctl --user -fu focus-timer-home-assistant-bridge.service`.

## Development

Requires [uv](https://docs.astral.sh/uv/) for dependency management.

```bash
uv sync
uv run focus-timer-home-assistant-bridge
```

Configuration is via environment variables; see `env.example`.
