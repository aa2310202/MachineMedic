# Command reference {#app-commands}

::: lead
Every command of protocol version 1. The same commands work in a terminal, in the Console card of the desktop
application, through the command line tool and from your own programs.
:::

## Rules of the conversation {#sec-cmd-rules}

* A command is one line of ASCII text, at most 190 characters, ending in a newline.
* Command words are not case-sensitive. Setting keys are lower case. Arguments are separated by spaces.
* `#<n>` in front of a command is a request id from 0 to 99,999,999. The reply carries `"id": n`.
* One command is carried out at a time. Send the next after the reply to the previous one.
* In text mode the reply is a readable line. In binary mode it is one JSON frame with `"re"` (the command
  word) and `"ok"` (true or false); a failure adds `"err"` with the reason.
* Data that a command requests, such as spectra, waveforms or log records, follows the reply as separate
  frames.

## Information and mode {#sec-cmd-info}

::: table tab-cmd-info class=small widths=30,70
Information and link mode.

| Command | Effect and reply |
|---|---|
| `help` | The list of commands |
| `info` | The HELLO document: firmware, board, sensors, profiles, state (text mode: a summary) |
| `version` | Firmware version, protocol version, build date |
| `status` | The live values: one LIVE frame, or one line of text |
| `stats` | Statistics of both links: pending and dropped bytes, Bluetooth state and MTU |
| `mode text`, `mode bin` (also `@text`, `@bin`) | Switch this link between text and binary mode. `mode bin` is answered with HELLO |
| `time [unix]` | Read the clock, or set it to a Unix time in seconds |
| `name [text]` | Read or set the Bluetooth name; takes effect after a restart |
:::

## Settings {#sec-cmd-settings}

::: table tab-cmd-settings class=small widths=30,70
Settings and profiles.

| Command | Effect and reply |
|---|---|
| `get <key>` | One setting: the raw value and the display text |
| `get all [from]` | All settings as raw values, in pages; `next` gives the start of the following page |
| `set <key> <value>` | Change a setting. Accepts the raw value, a value with unit, an option label or its unique beginning, and on/off for switches. The reply says whether a restart is needed |
| `schema [from]` | The settings registry in pages: id, key, label, group, type, range, step, default, decimals, unit, options, flags, help |
| `save` | Write the settings to flash now (after the running capture, if one runs) |
| `defaults [keepcal]` | Restore the defaults. With `keepcal` the calibration is kept |
| `profile [1-4]` | Show or select the active machine profile |
:::

## Measuring {#sec-cmd-measure}

::: table tab-cmd-measure class=small widths=30,70
Measuring, recording and results.

| Command | Effect and reply |
|---|---|
| `measure` | One measurement of as many captures as `fft.avg` says. The results follow as frames; text mode prints a summary with the six bands |
| `monitor [on\|off]` | Start or stop a recording. `off` also stops Automatic Diagnostic |
| `hold [on\|off]` | Freeze or release the results; without an argument, toggle |
| `cancel` | Stop the running task, the stream and the pending transfers of this link |
| `sub <items>`, `unsub <items>` | Add or remove subscriptions of this link: `live`, `diag`, `features`, `events`, `log`, `spec:<slot>`, `spec:all`, `wave:<sensor>[:<axis>]`, `wave:all`, `all`, `none`, `default` |
| `spec <slot>` | Send one spectrum. Slots: `adxl_x`, `adxl_y`, `adxl_z`, `adxl_env`, `imu_x`, `imu_y`, `imu_z`, `pdm`, `pdm_env`, `xmic`, `xmic_env` |
| `wave <sensor> [axis] [points]` | Send the last time signal, averaged down to at most `points` values (1,024 by default; 0 = every sample) |
:::

## Automatic Diagnostic and alarms {#sec-cmd-autodiag}

::: table tab-cmd-autodiag class=small widths=30,70
Automatic Diagnostic.

| Command | Effect and reply |
|---|---|
| `autodiag` or `autodiag status` | Whether it runs, and the setup |
| `autodiag start [auto\|profile]` | Start it, optionally choosing the setup first (`profile` = Machine details). From idle this starts a recording. Fails with `Busy: <mode>` during a task and with `No sensor enabled` when there is nothing to record |
| `autodiag stop` | Stop it. A recording that it started stops too |
| `ack` | Acknowledge a latched alarm |
:::

## Tasks {#sec-cmd-tasks}

::: table tab-cmd-tasks class=small widths=30,70
Baseline, bump test, calibration, self-test.

| Command | Effect and reply |
|---|---|
| `baseline learn [n]` | Learn a baseline from `n` captures (3 to 60; 10 by default). Progress arrives as events |
| `baseline clear`, `baseline status` | Delete the baseline of the active profile; report its state |
| `bump [hits]` | Start a bump test with 1 to 20 taps (5 by default). The final event carries the natural frequencies |
| `cal list` | The calibration wizards: `adxl_flat`, `adxl_6pt`, `adxl_ref`, `imu_flat`, `xmic_spl`, `pdm_spl`, `battery` |
| `cal start <type>` | Start a wizard. The reply and the following events carry the prompt, the step, and the limits of a value if one is asked for |
| `cal confirm [value]` | The click of the wizard, with the value where one is needed |
| `cal cancel`, `cal status` | Cancel the wizard; report its state |
| `selftest` | Run the self-test. Each item arrives as an event |
:::

## Log, streaming and service {#sec-cmd-log}

::: table tab-cmd-log class=small widths=30,70
Trend log, raw streaming, service.

| Command | Effect and reply |
|---|---|
| `log count` | Number of records and the capacity |
| `log get <from> <n>` | Send records `from` to `from + n − 1` as TREND frames; index 0 is the oldest |
| `log now`, `log clear` | Write a record now; erase the log |
| `stream <adxl\|imu\|pdm\|xmic\|all> ... [csv]` | Stream raw samples of one or several sensors on this link. The reply gives, per sensor, the rate on this link, the sensor's own rate and the averaging factor. `csv` gives text lines and works for one sensor in text mode |
| `stream off`, `stream` | Stop the stream; report what is streaming |
| `plot <adxl\|imu\|xmic\|pdm\|off>` | Output for the Arduino Serial Plotter (text mode only) |
| `reboot`, `dfu`, `sleep` | Restart; restart into the bootloader; deep sleep. Each is carried out after its reply |
:::

## Events {#sec-cmd-events}

An event is sent to every link that subscribes to `events`; both modes do by default. In text mode an event
is a short line (the capture and settings events are not printed there); in binary mode it is a JSON document with `"t": "event"` and the name in `"ev"`.

::: table tab-cmd-events class=small widths=24,76
The events.

| Event | Sent when, and with what |
|---|---|
| `capture_start`, `capture_done` | A capture begins and ends, with the capture id; `capture_done` adds the time it took |
| `mode` | The device changed mode: idle, monitor, single, stream, bump, baseline, calibrate, selftest |
| `autodiag` | Automatic Diagnostic started or stopped, or its setup changed: `on`, `setup` |
| `alarm`, `alarm_clear` | An alarm was raised (with level, fault and text) or has gone |
| `profile` | The active profile changed: index and name |
| `settings` | A setting was changed through another link: the keys, or `*` after `defaults` |
| `cal` | The state of a calibration wizard: step, prompt, whether it is measuring, done and successful, and the result |
| `selftest` | The list of test items with their status, as it grows |
| `bump`, `baseline` | Progress of the bump test and of baseline learning |
| `error` | A problem the user should know of, as text |
:::

## Fault and severity codes {#sec-cmd-codes}

Frames carry faults as numbers. Severity is 0 for INFO, 1 for WATCH, 2 for WARNING and 3 for ALARM.

::: table tab-cmd-faults class=small widths=8,26,16,8,26,16
The fault numbers and keys.

| # | Fault | Key | # | Fault | Key |
|---|---|---|---|---|---|
| 1 | Unbalance | `unbalance` | 11 | Blade / vane pass | `blade_pass` |
| 2 | Misalignment | `misalignment` | 12 | Electrical (2 × line) | `electrical` |
| 3 | Bent shaft | `bent_shaft` | 13 | Rotor bar | `rotor_bar` |
| 4 | Mechanical looseness | `looseness` | 14 | Cavitation / flow noise | `cavitation` |
| 5 | Bearing outer race | `bearing_outer` | 15 | Rub / squeal | `rub` |
| 6 | Bearing inner race | `bearing_inner` | 16 | Sub-synchronous | `subsync` |
| 7 | Bearing rolling element | `bearing_ball` | 17 | Resonance | `resonance` |
| 8 | Bearing cage | `bearing_cage` | 18 | Deviation from baseline | `anomaly` |
| 9 | Bearing wear / lubrication | `bearing_wear` | 19 | Measurement quality | `sensor` |
| 10 | Gear mesh | `gear_mesh` | 0 | None | `none` |
:::
