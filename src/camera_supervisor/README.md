# Camera supervisor – developer notes

Thermal control daemon and CLI for the [AstroMeters AMASC01 AllSky Camera](https://astrometers.eu/products/AMASC01/).

User documentation:

- [Thermal control](../../doc/thermal-control.md) – how the control works, configuration, CLI, hardware test,
  troubleshooting.
- [AMRPI4HAT01 carrier board](../../doc/amrpi4hat01.md) – hardware, GPIO and I²C map, connectors, board variant, AMHATLED01 LED board.
- [Release & installation](../../release/README.md) – installing on the camera from a GitHub release.

This page is for development: code layout, running from a git checkout and the socket protocol.

## Code layout

- `thermal/`
  - `config.py` – default configuration (I²C buses and addresses, sensor types, PWM channels, PID gains, limits,
    failsafe values, socket and status paths).
  - `sensors.py` – drivers for SHT31, SHT40, BME280 and the CPU temperature.
  - `controllers.py` – sysfs PWM (hardware and `pwm-gpio`, chip lookup by device tree) and GPIO outputs, PID
    controller.
  - `thermal_controller.py` – main control loop, failsafe handling, dew point, status.
  - `socket_server.py` – Unix socket server for CLI commands.
- `thermal_control.py` – daemon entrypoint: command line / environment, logging, board variant, starts the
  controller and the socket server.
- `thermal_control_cli.py` – CLI client including the interactive hardware test.
- `thermal-control.service` – systemd unit (paths for a git checkout, rewritten by `release/build.sh`).
- `netact-led.service` – sets the NETWORK LED to the `netdev` trigger on `eth0`.
- `config.txt.fragment` – device tree overlays for `/boot/firmware/config.txt`.
- `amasc01.env.example` – template of `/amasc01.env`.
- `install.sh` – installs the services directly from a git checkout (development).
- `restart.sh` – reloads systemd and restarts the service, shows status and the last log lines.

## Architecture

`thermal_control.py` reads the configuration, applies the board variant (`BOARD_OUTPUTS` in `config.py` maps the
heater, body fan and LED dimming to PWM outputs per `BOARD_VARIANT`) and
creates a `ThermalController`. `ThermalController.run()` reads all sensors once per second, drives the heater (PID on
DOME), the body fan (linear on BODY) and the CPU fan (curve with hysteresis on CPU temperature), handles sensor
failures and writes the status JSON.

### PWM outputs

| Output | Driver | Period | sysfs chip |
|---|---|---|---|
| `pwm0`, `pwm1` | SoC hardware PWM (`pwm-2chan`, GPIO12 / GPIO13) | per output | first chip that is not a `pwm-gpio` |
| `gpio6` – CPU fan | software PWM, kernel `pwm-gpio` (`dtoverlay=pwm-gpio,gpio=6`) | 20 ms | `pwm-gpio` chip with GPIO6 |
| `gpio26` – heater on AMRPI4HAT01E | software PWM, kernel `pwm-gpio` (`dtoverlay=pwm-gpio,gpio=26`) | 20 ms | `pwm-gpio` chip with GPIO26 |

| `BOARD_VARIANT` | heater | body fan | LED dimming |
|---|---|---|---|
| A, B, C (default) | `pwm0` | `pwm1` | – |
| `AMRPI4HAT01D` | `pwm1` | `pwm0` | – |
| `AMRPI4HAT01E` | `gpio26` | `pwm0` | `pwm1` (2 ms) |

The overlays in `config.txt.fragment` are the same for all revisions; GPIO26 is not connected on AMRPI4HAT01A–D.
A heater output that cannot be set up (no `pwm-gpio` chip before the reboot) is not fatal: the heater stays off,
`heater_present` is `false` and the fans keep running. A missing body fan or CPU fan output stops the daemon.

`pwmchipN` numbers depend on the probe order, so `find_pwmchip()` identifies the chips by their device tree node
(`compatible = "pwm-gpio"` and the pin in `gpios`). Without the `pwm-gpio` chip for GPIO6 (overlay not loaded yet,
before the reboot after an update) the CPU fan falls back to on/off control on the sysfs GPIO `CPU_FAN_GPIO`.
`pwm-gpio` is timed by a kernel hrtimer; at 0 % and 100 % the pin is static and no timer runs. `SocketServer` runs in a background thread and changes the controller state
(targets, overrides, PID gains) on request.

Configuration sources, in order of precedence:

1. command line options of `thermal_control.py`,
2. environment variables (from `/amasc01.env`, then `Environment=` in the unit),
3. defaults in `thermal/config.py`.

Only the values below can be set from the command line or environment; everything else is a constant in
`thermal/config.py`.

| Option | Environment | Default (`config.py`) |
|---|---|---|
| `--target-temp` | `TARGET_TEMP` | 20 °C (max 60) |
| `--cooling-min` | `COOLING_MIN` | 10 °C |
| `--cooling-max` | `COOLING_MAX` | 40 °C |
| `--cpu-fan-gpio` | `CPU_FAN_GPIO` | none (fallback on/off control) |
| `--cpu-fan-pwm-gpio` | `CPU_FAN_PWM_GPIO` | 6 (`none` disables PWM) |
| `--cpu-fan-threshold` | `CPU_FAN_THRESHOLD` | 60 °C |
| `--cpu-fan-full-temp` | `CPU_FAN_FULL_TEMP` | 70 °C |
| `--led-brightness` | `LED_BRIGHTNESS` | 100 % (day) |
| `--led-night-brightness` | `LED_NIGHT_BRIGHTNESS` | 10 % |
| `--led-night-start` | `LED_NIGHT_START` | 18:00 (`none` = no night dimming) |
| `--led-night-end` | `LED_NIGHT_END` | 07:00 |
| `--led-night-delay` | `LED_NIGHT_DELAY` | 300 s after boot |
| `--body-fan-threshold` | `BODY_FAN_THRESHOLD` | 35 °C |
| – | `BOARD_VARIANT` | none |
| `--log-level` | – | `INFO` |
| `--log-file` | – | `/var/log/thermal_control.log` |
| `--test` | – | read DOME and BODY once and exit |

The systemd unit overrides some of these defaults (target 20 °C, cooling 30–70 °C, CPU fan GPIO 518, CPU fan PWM on
GPIO6, threshold 45 °C, full speed 65 °C).

## Running from a git checkout

The development install expects the repository at `/home/astrometers/repos/AMASC01` (path used in
`thermal-control.service`).

```bash
sudo ./install.sh        # config.txt block, /amasc01.env, smbus2, links the units with systemctl link
sudo systemctl start thermal-control netact-led
./restart.sh             # after code changes
./thermal_control_cli.py status
```

A release install (`release/setup.sh`) replaces the linked units with copies pointing to `/opt/amasc01/current`.

Run the daemon in the foreground (stop the service first, it holds the PWM outputs and the socket):

```bash
sudo systemctl stop thermal-control
sudo ./thermal_control.py --log-level DEBUG
```

Requirements: Python 3 and `smbus2` (`python3-smbus2`). The daemon needs root for I²C, PWM and GPIO access.

## Socket protocol

The daemon listens on `/var/run/thermal-control.sock` (mode 0666). Each connection carries one JSON request and one
JSON response:

```bash
python3 -c 'import socket,json; s=socket.socket(socket.AF_UNIX); s.connect("/var/run/thermal-control.sock"); s.send(json.dumps({"command":"status"}).encode()); print(s.recv(4096).decode())'
```

| `command` | Parameters | Response |
|---|---|---|
| `status` | – | full status (same keys as the status file) |
| `set-target` | `temperature` (0–60) | `target_temp` |
| `set-cooling` | `min`, `max` (optional) | `cooling_min`, `cooling_max` |
| `set-pid` | `kp`, `ki`, `kd` (optional) | `kp`, `ki`, `kd` |
| `heater-override` | `percent` (0–100) | `heater_override` |
| `heater-auto` | – | `heater_mode` |
| `fan-override` | `percent` (0–100) | `fan_override` |
| `fan-auto` | – | `fan_mode` |
| `cpu-fan-override` | `percent` (0–100) or `state` (`true`/`false` = 100/0 %) | `cpu_fan_override`, `cpu_fan_mode` (`pwm`/`gpio`) |
| `cpu-fan-auto` | – | `cpu_fan_mode` |
| `led-brightness` | `percent` (0–100), manual until `led-auto` | `led_brightness`, `led_pwm` |
| `led-auto` | – | `led_mode`, `led_brightness`, `led_night` |

Successful responses contain `"success": true`, errors `{"error": "..."}`. The status keys are listed in
[thermal control – integration](../../doc/thermal-control.md#integration).

## Logging

- console / journal – the selected level (INFO by default), one telemetry line per second,
- `/var/log/thermal_control.log` – WARNING and higher only, to minimize SD card writes.

## Development notes

- Keep `thermal_control.py`, `thermal/config.py`, `thermal-control.service` and `release/build.sh` consistent
  (paths, environment variable names).
- New socket commands need a handler in `SocketServer._process_command()` and a subcommand in
  `thermal_control_cli.py`; update the tables here and in [thermal control](../../doc/thermal-control.md).
