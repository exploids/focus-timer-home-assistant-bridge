set dotenv-load

unit := "focus-timer-home-assistant-bridge.service"
share := env("HOME") / ".local/share/focus-timer-home-assistant-bridge"
unit-dir := env("HOME") / ".config/systemd/user"
env-dir := env("HOME") / ".config/focus-timer-home-assistant-bridge"

# Run the script directly.
run:
    uv run focus-timer-home-assistant-bridge

# Lint the project.
lint:
    uv run basedpyright

# Copy script + unit, seed env file if missing, reload systemd.
install:
    install -Dm755 focus_timer_home_assistant_bridge.py {{ share }}/focus_timer_home_assistant_bridge.py
    install -Dm644 {{ unit }} {{ unit-dir }}/{{ unit }}
    install -dm700 {{ env-dir }}
    [ -f {{ env-dir }}/env ] || install -m600 env.example {{ env-dir }}/env
    systemctl --user daemon-reload
    @echo "Next: edit {{ env-dir }}/env, then 'just enable'."

# Enable and start the user unit.
enable:
    systemctl --user enable --now {{ unit }}

# Stop, disable, and remove the script + unit. Leaves the env file alone.
uninstall:
    -systemctl --user disable --now {{ unit }}
    rm -f {{ unit-dir }}/{{ unit }}
    rm -rf {{ share }}
    systemctl --user daemon-reload
    @echo "Config left at {{ env-dir }}, remove manually if desired."

# Show the current status of the service.
status:
    systemctl --user status {{ unit }}
