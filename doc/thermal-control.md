# AMASC01 thermal control

The thermal control daemon keeps the AMASC01 camera dry and cool during long-term outdoor operation:

- it **heats the optical dome** so that dew and frost do not form on it,
- it **ventilates the camera body** when the electronics get warm,
- it **controls the CPU fan speed** when the Raspberry Pi gets hot,
- it **dims the status LEDs at night** on boards that support it (AMRPI4HAT01E),
- it **monitors** temperature, humidity, pressure and dew point at three places in and around the camera.

It runs as the `thermal-control` systemd service and is controlled with the `thermal-control-cli` command.
The hardware it drives is described in [AMRPI4HAT01 carrier board](amrpi4hat01.md); the source code and developer
notes are in [src/camera_supervisor](../src/camera_supervisor/README.md).

## Quick start

On a camera installed from a release (see [release/README.md](../release/README.md)):

```bash
thermal-control-cli --help           # list of all commands
thermal-control-cli test --help      # options of a command
python3 /opt/amasc01/current/camera_supervisor/thermal_control.py --help   # daemon configuration options
thermal-control-cli status           # current readings and outputs
thermal-control-cli test             # interactive hardware test (fans, LEDs, sensors, heater)
journalctl -u thermal-control -f     # live log
```

The daemon `--help` shows the built-in defaults; the running service uses the values from the systemd unit and
`/amasc01.env`, see [Configuration](#configuration).

![Thermal Control Status](thermal_control_status.png)

After the first installation set the board variant in `/amasc01.env` (see [Configuration](#configuration)) and
restart the service.

## How it works

### Sensors

| Name | Chip | I²C bus / address | Location | Used for |
|---|---|---|---|---|
| **DOME** | SHT40 | bus 10 / `0x44` | at the optical dome | heater control (PID) |
| **BODY** | BME280 | bus 1 / `0x76` | on the [AMRPI4HAT01](amrpi4hat01.md) board, inside the camera body | body fan control, pressure |
| **ENVI** | SHT41 | bus 1 / `0x44` | on the [AMHATLED01](amrpi4hat01.md#amhatled01-led-and-sensor-board) board, at the air intake | monitoring only |
| **CPU** | – | `/sys/class/thermal/thermal_zone0/temp` | Raspberry Pi SoC | CPU fan control |

For DOME, BODY and ENVI the daemon also computes the **dew point** (Magnus formula). Readings outside
**−20 °C … 70 °C** are treated as failed reads.

> [!NOTE]
> The ENVI sensor does not replace a weather station. It measures the temperature and humidity of the air at the
> camera's air intake, and the reading is influenced by the camera casing (sunlight, heat from the camera body).

### Outputs

| Output | Driven by | Control |
|---|---|---|
| **Heater** | hardware PWM (50 Hz); AMRPI4HAT01E: software PWM on GPIO26 | PID on DOME temperature |
| **Body fan** | hardware PWM (50 Hz) | linear on BODY temperature |
| **CPU fan** | software PWM (50 Hz, kernel `pwm-gpio` on GPIO6) | CPU temperature, curve with hysteresis |
| **LED dimming** | hardware PWM1 (500 Hz, GPIO13) | day/night schedule by local time, AMRPI4HAT01E only |

The software PWM outputs need the `pwm-gpio` overlays in `/boot/firmware/config.txt` (the same for all board
revisions), which the installer adds; they are active after the next **reboot**. Until then the CPU fan is only
switched on/off (GPIO `CPU_FAN_GPIO`) and on AMRPI4HAT01E the heater stays **off**.

Which output drives the heater, the fan and the LEDs depends on the board variant, see
[AMRPI4HAT01 – thermal outputs](amrpi4hat01.md#thermal-outputs).

### Control loop

The daemon runs a loop once per second:

1. **Heater** – a PID controller (Kp = 10, Ki = 0.5, Kd = 2) drives the heater so that the DOME temperature reaches
   `TARGET_TEMP`. The output is limited to 0–100 %; with only the P term the heater runs at 10 % per 1 °C below the
   target.
2. **Body fan** – the fan speed follows the BODY temperature linearly: 0 % at `COOLING_MIN` and below, 100 % at
   `COOLING_MAX` and above. With the default 30–70 °C the fan runs at 25 % at 40 °C.
3. **CPU fan** – starts when the CPU temperature reaches `CPU_FAN_THRESHOLD` + 10 % and stops when it drops below
   `CPU_FAN_THRESHOLD` − 10 %. While running, its speed rises linearly from 30 % at the stop temperature to 100 % at
   `CPU_FAN_FULL_TEMP`. With the defaults (45 °C, 65 °C) it starts at 49.5 °C with 56 %, reaches 100 % at 65 °C
   and stops at 40.5 °C. A fan starting from standstill gets 100 % for 1 s so that it spins up reliably. Without the
   `pwm-gpio` overlay the fan is only switched on and off at the same temperatures.
4. **LEDs** (AMRPI4HAT01E) – between `LED_NIGHT_START` and `LED_NIGHT_END` (local time, default 18:00–07:00) the
   LEDs run at `LED_NIGHT_BRIGHTNESS` (default 10 %, 0 = off), otherwise at `LED_BRIGHTNESS`. During the first
   `LED_NIGHT_DELAY` seconds after boot (default 5 minutes) they stay at the day brightness also at night, so you can
   see that the camera started. The delay counts from the boot of the Raspberry Pi, a restart of the service does
   not start it again. Night is decided by the clock only (no sunrise/sunset); the clock comes from NTP or the
   board's RTC.
5. **Status** – the current state is written to `/var/run/thermal-control-status.json`.

The dome target is a fixed temperature; the daemon does not adjust it according to the dew point. See
[Choosing the target temperature](#choosing-the-target-temperature).

### Sensor failures and failsafe

The daemon starts even when some sensors are missing and keeps the outputs in a safe state:

| Situation | Heater | Body fan | CPU fan |
|---|---|---|---|
| All sensors OK | PID | automatic / manual | automatic / manual |
| DOME failed 5 times in a row | **off** (or manual value) | automatic / manual | automatic / manual |
| BODY read failed | PID | **100 %** | **100 %** |
| DOME and BODY unavailable (**failsafe**) | **off** | **100 %** | **100 %** |
| ENVI failed | no effect, ENVI is only monitored | | |

A sensor that has failed (or was not found at startup) is marked unavailable and is **not retried** until the service
is restarted. In failsafe mode manual overrides are ignored. When the service stops, the heater, the body fan and the
CPU fan are switched off; systemd restarts the service after 10 s. LED brightness is not affected by sensor failures
and stays as it is when the service stops.

## Configuration

### `/amasc01.env` (persistent)

Machine-specific settings live in `/amasc01.env`. The installer creates it from
[amasc01.env.example](../src/camera_supervisor/amasc01.env.example) and never overwrites it. Values in this file take
precedence over the defaults in the systemd unit.

```bash
sudo nano /amasc01.env
sudo systemctl restart thermal-control
```

| Variable | Default | Description |
|---|---|---|
| `BOARD_VARIANT` | `AMRPI4HAT01A` (example file) | revision of the carrier board, selects the output mapping (heater, fan, LED dimming) – **set it to the revision of your board**, e.g. `AMRPI4HAT01E` |
| `TARGET_TEMP` | `20` | DOME target temperature in °C (0–60) |
| `COOLING_MIN` | `30` | BODY temperature in °C for 0 % fan |
| `COOLING_MAX` | `70` | BODY temperature in °C for 100 % fan |
| `CPU_FAN_PWM_GPIO` | `6` | GPIO of the `pwm-gpio` overlay driving the CPU fan; `none` = on/off control only |
| `CPU_FAN_GPIO` | `518` | sysfs GPIO number of the CPU fan (GPIO6) for on/off control, used when the `pwm-gpio` overlay is not loaded |
| `CPU_FAN_THRESHOLD` | `45` | CPU fan threshold in °C (±10 % hysteresis) |
| `CPU_FAN_FULL_TEMP` | `65` | CPU temperature in °C for 100 % CPU fan speed |
| `LED_BRIGHTNESS` | `100` | LED brightness by day in % (perceived, 0 = off), AMRPI4HAT01E only |
| `LED_NIGHT_BRIGHTNESS` | `10` | LED brightness at night in %, 0 = off |
| `LED_NIGHT_START` | `18:00` | start of the night, local time; `none` = no night dimming |
| `LED_NIGHT_END` | `07:00` | end of the night, local time |
| `LED_NIGHT_DELAY` | `300` | seconds after boot with day brightness also at night |
| `BODY_FAN_THRESHOLD` | `35` | shown in the status, currently not used for control |

Example:

```ini
BOARD_VARIANT=AMRPI4HAT01E
TARGET_TEMP=15
LED_NIGHT_BRIGHTNESS=0
LED_NIGHT_START=17:00
```

The board revision is printed on the PCB (`AMRPI4HAT01D`). The variant in use is shown on the first line of
`thermal-control-cli status` together with the outputs.

Other parameters (sensor buses and addresses, sensor types, PID gains, failsafe values, valid temperature range) are
constants in [thermal/config.py](../src/camera_supervisor/thermal/config.py).

### Runtime changes (not persistent)

Target temperature, cooling range, PID gains and manual overrides can be changed while the service is running with
the CLI. These changes are **lost when the service restarts**; put permanent values into `/amasc01.env`.

### Choosing the target temperature

Dew forms on the dome when its temperature drops to the dew point of the surrounding air. Compare the DOME temperature
with the **ENVI dew point** in the status output: keeping the dome a few degrees above the ambient dew point keeps it
clear. A higher target costs more heater power and warms up the air around the lens.

## CLI reference

`thermal-control-cli` talks to the running daemon over the Unix socket `/var/run/thermal-control.sock`; any user can
use it. In a git checkout run `./src/camera_supervisor/thermal_control_cli.py` instead.

| Command | Description |
|---|---|
| `status` | readings, outputs and parameters |
| `status --from-file` | read the status file instead of asking the daemon |
| `set-target 25` | DOME target temperature (0–60 °C) |
| `set-cooling --min 30 --max 60` | BODY fan range (either option can be omitted) |
| `set-pid --kp 8 --ki 0.4 --kd 1.5` | PID gains (any subset) |
| `heater-override 50` / `heater-auto` | manual heater power in %, back to PID |
| `fan-override 50` / `fan-auto` | manual body fan speed in %, back to automatic |
| `cpu-fan-override 60` / `cpu-fan-auto` | manual CPU fan speed in % (`on` = 100, `off` = 0), back to automatic; on/off control only switches |
| `led-brightness 20` / `led-auto` | manual LED brightness in % (0 = off), back to the day/night schedule; AMRPI4HAT01E only |
| `test` | interactive hardware test |

Manual overrides stay active until the matching `*-auto` command or a service restart. Manual body fan and CPU fan
control only works while the BODY sensor is available.

### Status output

| Section | Fields |
|---|---|
| header | board variant and outputs for heater, fan and LEDs (`HEATER OUTPUT MISSING` if the heater cannot be driven) |
| DOME | temperature, humidity, dew point, heater power (AUTO / MANUAL) |
| BODY | temperature, humidity, dew point, pressure, fan speed (AUTO / MANUAL) |
| CPU | SoC temperature, CPU fan speed in % (ON/OFF without PWM) (AUTO / MANUAL) |
| LED | brightness, PWM duty cycle, AUTO (day/night) / MANUAL, schedule (only with LED dimming) |
| ENVI | temperature, humidity, dew point |
| Control Parameters | target, cooling range, fan thresholds, consecutive DOME read errors |

`N/A` means the sensor has not delivered a valid value.

## Hardware test

The interactive test checks the complete thermal hardware, e.g. after assembly or installation:

```bash
thermal-control-cli test
```

1. **Fans** – stops all fans, ramps the CPU fan 30 → 100 % (only switches it on without PWM), then ramps the body
   fan 20 → 100 %; after each step it asks whether the fan really behaves as expected (`y`/`n`).
2. **LEDs** – on AMRPI4HAT01E sets the LED brightness to 100, 30, 5 and 0 % and asks whether the LEDs dimmed; the
   original mode (schedule or manual value) is restored. Skipped on other boards.
3. **Sensors** – checks that DOME, BODY, ENVI and CPU are available, deliver fresh readings and that temperature,
   humidity and pressure are within plausible ranges.
4. **Heater** – sets the heater to 100 % and waits until the DOME temperature rises by 5 °C, printing temperature and
   heating rate; reports the time to +1 °C (response) and to +5 °C. It is not started when DOME is already above
   50 °C and aborts at 60 °C or after 20 minutes.

All outputs are returned to automatic control at the end, also after Ctrl+C. The test prints a PASS/FAIL summary and
exits with code 0 only when everything passed.

| Option | Default | Description |
|---|---|---|
| `--skip-fans`, `--skip-leds`, `--skip-sensors`, `--skip-heater` | | skip a part of the test |
| `--fan-step-time S` | 3 | seconds per fan and LED step |
| `--heat-delta C` | 5 | required DOME temperature rise |
| `--heat-power PCT` | 100 | heater power during the test |
| `--heat-timeout S` | 1200 | maximum heating time |
| `--heat-interval S` | 10 | print interval |
| `--max-start-temp C` | 50 | skip heating when DOME is warmer |
| `--max-temp C` | 60 | abort heating at this DOME temperature |

The daemon must be running. The fan test needs a working BODY sensor, the heater test a working DOME sensor.

If a fan or the heater reacts to the wrong command (the heater warms up during the fan test, or the fan spins during
the heater test), `BOARD_VARIANT` in `/amasc01.env` does not match the board.

## Service and logs

```bash
sudo systemctl status thermal-control
sudo systemctl restart thermal-control
journalctl -u thermal-control -f
```

- **journal** – INFO and higher, one line per second with temperatures and outputs.
- **`/var/log/thermal_control.log`** – only warnings and errors (start, sensor failures, failsafe), to spare the SD card.

## Integration

Other software (e.g. the AllSky overlay module `allsky_amasc01_thermalstatus`) can read the status without talking to
the daemon: `/var/run/thermal-control-status.json` is rewritten every second.

| Keys | Content |
|---|---|
| `dome_temp`, `body_temp`, `envi_temp`, `cpu_temp` | temperatures in °C |
| `dome_humidity`, `body_humidity`, `envi_humidity` | relative humidity in % |
| `dome_dew_point`, `body_dew_point`, `envi_dew_point` | dew point in °C |
| `body_pressure` | pressure in hPa |
| `heater_pwm`, `fan_pwm`, `cpu_fan_pwm`, `cpu_fan_state` | current outputs (`cpu_fan_state` = CPU fan running) |
| `cpu_fan_mode` | `pwm`, `gpio` (on/off) or `null` (no CPU fan) |
| `led_dim_present`, `led_brightness`, `led_pwm` | LED dimming available, applied brightness and duty cycle in % (`null` without dimming) |
| `led_override`, `led_night` | manual brightness (`null` = schedule), night brightness in effect |
| `led_day_brightness`, `led_night_brightness`, `led_night_start`, `led_night_end`, `led_night_delay` | LED schedule |
| `heater_override`, `fan_override`, `cpu_fan_override` | manual values, `null` = automatic |
| `target_temp`, `cooling_min`, `cooling_max`, `cpu_fan_threshold`, `cpu_fan_full_temp`, `body_fan_threshold` | parameters |
| `board_variant`, `pwm_heater`, `pwm_fan`, `pwm_led` | board variant and outputs (`PWM0`, `PWM1`, `GPIO26`, …) |
| `heater_present` | heater output could be set up (`false` e.g. before the reboot after an update) |
| `failsafe_mode`, `error_count` | failsafe flag, consecutive DOME read errors |
| `dome_available`, `body_available`, `envi_available` | sensor in use (not failed) |
| `dome_healthy`, `body_healthy`, `envi_healthy`, `cpu_healthy` | valid reading in the last 10 s |

Missing values are `null`. The socket protocol for sending commands is described in the
[developer documentation](../src/camera_supervisor/README.md#socket-protocol).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Socket /var/run/thermal-control.sock not found` | the service is not running: `systemctl status thermal-control`, `journalctl -u thermal-control` |
| a sensor shows `N/A` | sensor not found or failed; check the cable and `sudo i2cdetect -y 1` / `sudo i2cdetect -y 10` (package `i2c-tools`), then restart the service |
| body fan at 100 %, CPU fan on all the time | BODY sensor unavailable or failsafe mode; check `body_available` / `failsafe_mode` in the status file |
| dome does not heat, heater 0 % | DOME warmer than the target, or DOME sensor failed (heater is switched off) |
| heater and fan swapped | wrong `BOARD_VARIANT` in `/amasc01.env` |
| `CPU fan not configured (...)` | neither the `pwm-gpio` overlay for GPIO6 nor `CPU_FAN_GPIO` is available |
| CPU fan only ON/OFF, `cpu_fan_mode` is `gpio` | the `pwm-gpio` overlay is not loaded: reboot after the update, check `ls /sys/bus/platform/drivers/pwm-gpio/` and the `CAMERA_SUPERVISOR` block in `/boot/firmware/config.txt` |
| `LED dimming not available` | `BOARD_VARIANT` is not `AMRPI4HAT01E` |
| `HEATER OUTPUT MISSING` in the status | AMRPI4HAT01E: the `pwm-gpio` overlay for GPIO26 is not loaded – reboot after the update |
| LEDs do not dim at night | manual brightness set with `led-brightness` (run `led-auto`), wrong time zone (`timedatectl`), or less than `LED_NIGHT_DELAY` since boot |
| CPU fan hums but does not start at low speed | raise `CPU_FAN_MIN_PWM` in [thermal/config.py](../src/camera_supervisor/thermal/config.py) |
| changes made with the CLI are gone | runtime changes are not persistent, use `/amasc01.env` |

Expected I²C devices: bus 1 – `0x44` (ENVI), `0x51` (RTC, shown as `UU` when the kernel driver is loaded), `0x76`
(BODY); bus 10 – `0x44` (DOME).
