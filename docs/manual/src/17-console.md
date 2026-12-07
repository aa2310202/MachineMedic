# The console and the command line {#ch-console}

::: lead
Besides the desktop application, MachineMedic can be reached from any serial terminal and from a command line
tool for scripts. Both speak the same protocol as the desktop application, so every measurement and every setting
can also be reached by typing or from a script.
:::

## The console {#sec-console}

Every link starts in **text mode**: the device answers plain commands with plain text. Any serial terminal
therefore works as a console: the Arduino Serial Monitor, PuTTY, or the Console card on the desktop
application's Device page. Open the port at 115,200 baud with a newline as line ending and type `help`.

```
> get adxl.odr
adxl.odr = 800 Hz
> set m.rpm 2950
OK m.rpm = 2950 RPM
> measure
Measuring... done (1.3 s)  vel 2.31 mm/s [B]  1X 24.6 Hz (1478 RPM)
  bands mm/s: 0.04 2.12 0.41 0.23 0.13 0.10  (from 0.2 0.8 1.2 2.2 3.8 10.2 X)
> autodiag start
Automatic Diagnostic running (setup auto)
> measure
Measuring... done (1.3 s)  vel 2.31 mm/s [B]  1X 24.6 Hz (1478 RPM)
  bands mm/s: 0.04 2.12 0.41 0.23 0.13 0.10  (from 0.2 0.8 1.2 2.2 3.8 10.2 X)
  1. Unbalance            78%  WARNING  1X 4.1mm/s=86% of overall, 2X 9%
```

::: table tab-console widths=40,60
The commands you will use most. Appendix C lists them all.

| Command | What it does |
|---|---|
| `help`, `info`, `status` | The command list, a summary of the device, the live values |
| `get <key>`, `get all` | Read one setting or all of them |
| `set <key> <value>` | Change a setting. The value is checked; the change is saved after three seconds |
| `profile [1-4]` | Show or select the machine profile |
| `measure` | One measurement, printed with the six bands |
| `monitor on`, `monitor off` | Start or stop a recording |
| `autodiag start [auto\|profile]`, `autodiag stop` | Start or stop Automatic Diagnostic |
| `hold`, `ack` | Hold the results; acknowledge an alarm |
| `baseline learn [n]`, `bump [hits]`, `selftest` | The tasks of Chapter 8 and Chapter 12 |
| `cal start <type>`, `cal confirm [value]` | Run a calibration wizard |
| `log count`, `log get <from> <n>`, `log now` | The trend log |
| `stream <sensor> ... [csv]`, `stream off` | Raw samples of one or several sensors |
| `time [unix]` | Read or set the clock |
| `reboot`, `dfu`, `sleep` | Restart, bootloader, deep sleep |
:::

`set` is forgiving about how you write a value. It accepts the plain number, a number with its unit
(`800 Hz`), the label of an option or the start of it, and `on`, `off`, `yes` or `no` for switches. If a
value is not allowed, the reply says what is: `expected one of 100,200,400,800,1600,3200`.

::: caution Never open the port at 1,200 baud
On Arduino boards, opening the serial port at 1,200 baud is the signal to restart into the bootloader. Any
other speed works; the USB port ignores it.
:::

### The Serial Plotter

The Arduino IDE has a simple live chart, the Serial Plotter. Send `plot adxl` in the Serial Monitor, then open
the plotter: the three axes of the accelerometer scroll across the screen. `plot xmic` and `plot pdm` show a
microphone, and `plot off` stops the output. Plotting works in text mode on USB.

## The command line tool {#sec-cli}

`tools/mm_cli.py` is a Python program for scripts and long recordings. It finds the device by itself, on USB
if a board is plugged in and otherwise over Bluetooth.

```
python tools/mm_cli.py scan                          # ports and devices in range
python tools/mm_cli.py info                          # who the device is
python tools/mm_cli.py live -n 20                    # live values, one line per second
python tools/mm_cli.py measure                       # one measurement with the six bands
python tools/mm_cli.py set m.rpm 2950 --save         # change a setting and save it
python tools/mm_cli.py schema                        # all settings: range, default, help
python tools/mm_cli.py spectrum adxl_z -o spec.csv   # one spectrum as CSV
python tools/mm_cli.py log -o trend.csv              # the trend log as CSV
python tools/mm_cli.py stream adxl imu -s 10 -o raw.csv   # 10 s raw, a file per sensor
```

Install its two libraries with `pip install -r tools/requirements.txt`. The protocol module beside it,
`mmproto.py`, needs only Python's standard library and is a compact reference implementation of the protocol
of Chapter 18, should you want to write a client of your own.

## Raw streaming {#sec-streaming}

Raw streaming sends the samples of a sensor to the computer as they are measured, for analysis outside the
device. It can be started in four ways: from the Test Bench of the desktop application, which is the most
convenient; from [[Tools ▸ Raw stream]] on the device, for one sensor; with the `stream` command; and with
the command line tool.

```
> stream adxl imu           # both accelerometers, as binary frames
> stream xmic csv           # the external microphone as text lines, one sample per line
> stream off
```

Three facts are worth knowing. While a stream runs, the device does not capture or analyse; the status bar
shows the stream symbol. Up to four sensors can stream together, and each numbers its own chunks, so a
receiver can tell exactly which sensor lost data on a slow link. And Bluetooth carries only about 6 kB/s of
raw data, so fast streams are averaged down to fit ({@fig-stream-budget}); use USB for sound.
