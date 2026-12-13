# Greenhouse robot setup

The Agribot web app is at `/`. It has a sidebar on a computer and a bottom tab bar on a phone, with six screens: **Home** (robot state, counts, leaves that need attention, latest patrol), **Drive** (live camera, capture and check, hold-to-drive pad, W/A/S/D keys, Space stops, beep test), **Patrol** (start/end, live progress and photos, settings, past patrols with reports and CSV), **Leaves** (photo grid with filters and full reports), **Assistant** (chat about a chosen leaf in English, Bangla or Banglish) and **System** (hardware, camera, model and links). The red **STOP** button is on every screen. Driving buttons only move the robot while held, and the robot stops if the page is hidden, closed or loses connection. Add the page to a phone's home screen to install it as the "Agribot" app. `/farmer` is the simple read-only reports page. Both the app and `/farmer` have an **EN / বাং** switch in the header. The choice is remembered on that phone or computer (cookie `agribot_lang`) and applies to both pages. The first visit follows the device language. Interface text and the plant and disease names are translated; the Bangla disease names use the same terms as the approved knowledge base (for example টমেটো — আগাম ধসা). Sample IDs, chat replies and advice text keep their recorded language, and the database and CSV keep the English names. Each leaf report has a **Delete report** button that asks first, then removes the report and its photo. The **Auto delete** box on Leaves can be Off (the default), 7 days, 30 days or a custom 1–3650 days. When it is on, older reports and photos are deleted at once and then every hour. The setting is saved in `data/retention.json`, and every delete and setting change is written to the `agribot_events` table. Download the CSV before turning auto delete on if the records are needed for the thesis. The older control room was removed on 2026-12-14, and its old addresses redirect to the app.

## Hardware this package drives

| Part | Interface | Configuration |
|---|---|---|
| 4 DC gear motors, skid steer | 2 × L298N, one per side; each board's channel A = front wheel, channel B = rear wheel | `robot_config.json → drive` |
| Buzzer (active or passive) | GPIO17 | `robot_config.json → buzzer` |
| Emergency stop switch (optional, recommended) | Normally-closed switch GPIO27 → GND | `emergency_stop_pin` |
| Camera Module 3 | CSI ribbon | `config.json → camera_size` |
| Camera pan stepper (optional) | STEP/DIR/EN driver | `camera_pan` (only for `line_follow` patrols) |

Full pin table, power wiring, first power-up and beep codes: **[WIRING.md](WIRING.md)**.

## Bring-up order

1. Wire as in WIRING.md, remove the ENA/ENB jumper caps, join all grounds.
2. `./install.sh` (installs `python3-gpiozero` and `python3-lgpio`, which gpiozero needs on the Pi 5).
3. Stop the service and bench-test with the wheels lifted: `motor_test.py pins`, `buzzer`, `wheels`, `drive …`. Fix `invert` flags and `min_duty`.
4. Set `"hardware_verified": true` and start the service. The control page now enables the drive pad; WASD/arrow keys also drive, Space stops.
5. Drive manually on the floor. Adjust `left_trim`/`right_trim` until it runs straight at `autopilot.speed`.
6. Measure plant spacing → set `autopilot.travel_seconds`, then `"calibrated": true`. Start a supervised patrol.

Until step 4, the service keeps the motors locked and the page shows why. The buzzer and the camera work before the motors are verified.

## Settings in `robot_config.json`

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Load the motor drivers at all |
| `hardware_verified` | `false` | Set `true` only after the lifted-wheel test |
| `max_speed` | `0.6` | Manual forward/backward speed (0.05–1.0, normalised) |
| `turn_speed` | `0.75` | Manual spin-turn speed; skid steer needs more power to turn |
| `command_timeout_seconds` | `0.6` | Every movement stops unless refreshed within this time |
| `operator_timeout_seconds` | `3.0` | Stop when the controlling page stops sending heartbeats |
| `drive.pwm_frequency_hz` | `1000` | PWM on ENA/ENB |
| `drive.min_duty` | `0.35` | Lowest PWM duty used for any non-zero speed (gear motors stall below this) |
| `drive.stop_mode` | `coast` | `brake` shorts the motors for a quicker stop |
| `drive.left_trim/right_trim` | `1.0` | Reduce the faster side (0.5–1.0) to drive straight |
| `drive.*.invert` | `false` | Reverse one motor without rewiring |
| `buzzer.type` | `active` | `passive` for a PWM buzzer with tones |
| `buzzer.active_high` | `true` | `false` for low-level-triggered modules |
| `buzzer.movement_beeps / result_beeps` | `true` | Turn beep groups off |
| `navigation.mode` | `timed_stops` | or `line_follow` (needs the camera pan stepper and a black floor line) |
| `autopilot.speed` | `0.45` | Patrol speed (must not exceed `max_speed`) |
| `autopilot.travel_seconds` | `3.0` | Drive time between leaf stops |
| `autopilot.settle_seconds` | `1.5` | Wait after stopping so the photo is sharp |
| `autopilot.max_stations` / `max_duration_seconds` | `20` / `600` | Hard patrol limits |
| `autopilot.require_operator` | `true` | `false` lets a patrol continue with the page closed |
| `autopilot.calibrated` | `false` | Patrols are refused until this is `true` |

Speeds are normalised: a command `s` becomes PWM duty `min_duty + (1 − min_duty) × s`, multiplied by the side's trim.

## Patrol behaviour (`timed_stops`)

The camera faces the plant row. Each cycle: drive forward for `travel_seconds` (one beep), stop (long beep), wait `settle_seconds`, take a photo (two chirps), classify it, beep the result, save the report and photo, repeat. The patrol ends at `max_stations`, `max_duration_seconds`, the end-tour button, an emergency stop, a stale camera, or (when `require_operator` is true) loss of the controlling page.

Travel time is not distance. The robot has no wheel encoders, obstacle sensors or position estimate, so it cannot know which plant it is at or prove that every plant was checked. Stops are numbered in capture order. Use the patrol report to spot misses. Battery voltage changes speed, so re-check `travel_seconds` after charging.

## Patrol behaviour (`line_follow`)

Unchanged from the earlier design: the stepper turns the camera to its floor position, the robot follows a black tape line for `travel_seconds`, stops, turns the camera to the leaves and captures. A lost line, a fork or a wide marker interrupts the patrol. The camera centre must be set after every restart (**Set camera center here**).

## Reports and photos

Every inspection stores the prediction, confidence, route, leaf-gate result, image-quality checks, sensor snapshot and the analysed photo (JPEG with the detected leaf box drawn in green for healthy or red for disease) under `data/captures/<date or tour>/<inspection id>.jpg`. Set `SAVE_CAPTURE_IMAGES=0` in `.env` to keep only the SHA-256 fingerprint. Patrol reports at `/missions/<id>` show one row per stop with its photo and a CSV download.

## Safety boundary

* No spraying or chemical actuation exists in the code. Treatment text is decision support for expert review.
* Fit a physical main power switch that cuts the motor battery. The software stop cannot help if the Pi crashes while a motor driver is latched (the command timeout covers a crashed browser or network, not a hung kernel).
* Lifted-wheel testing is required before `hardware_verified`.

## Tests

```bash
.venv/bin/python check_robot.py        # mock GPIO: L298N pin states, invert, e-stop, buzzer, both patrol modes
.venv/bin/python check_controlroom.py  # web app with the real model, photos, /farmer, manifest
.venv/bin/python motor_test.py --mock wheels
```

These simulations do not prove that the physical robot moves correctly or covers the greenhouse; a supervised greenhouse trial is still required.
