# MachineMedic tools

Command line companions to the desktop app. They speak the same protocol
(`docs/protocol.md`) over **USB serial** or **Bluetooth LE** and are handy for
scripting, long recordings and CI.

| File | Purpose |
|------|---------|
| `mm_cli.py` | The command line tool (see below). |
| `mmproto.py` | Frame parser, decoders and test encoders; the desktop app uses it too. Standard library only. |
| `test_mmproto.py` | Unit tests for the above (and the CLI session logic against an in-memory fake device). |

## Install

```
pip install -r tools/requirements.txt      # pyserial (USB) and bleak (Bluetooth)
```

Both packages are imported only when needed, so `mmproto.py` and the tests need nothing.
Python 3.10 or newer. On Windows 10 install `bleak==3.0.2` (3.1 needs Windows 11).

## Use

By default the tool uses the USB board if one is plugged in, otherwise the first
MachineMedic it finds over Bluetooth. Force a link with `--serial PORT` or `--ble [NAME]`.

```
python tools/mm_cli.py scan                         # serial ports + MachineMedic devices in range
python tools/mm_cli.py info                         # HELLO as JSON
python tools/mm_cli.py live -n 20                   # live values, one line per second
python tools/mm_cli.py measure                      # one measurement: values + six bands (the diagnosis while Automatic Diagnostic runs)
python tools/mm_cli.py get all                      # every setting (raw values)
python tools/mm_cli.py get m.rpm
python tools/mm_cli.py set m.rpm 2950 --save
python tools/mm_cli.py schema                       # all settings with type, range, default, help
python tools/mm_cli.py stream adxl -s 10 -o raw.csv # raw samples -> CSV (use USB for high rates)
python tools/mm_cli.py stream adxl imu -o raw.csv   # several at once (firmware 1.3.0): raw_adxl.csv, raw_imu.csv
python tools/mm_cli.py log -o trend.csv             # the on-device trend log -> CSV
python tools/mm_cli.py spectrum adxl_z -o spec.csv  # one spectrum -> CSV (freq, amplitude, dB)
```

Slots for `spectrum`: `adxl_x adxl_y adxl_z adxl_env imu_x imu_y imu_z pdm pdm_env xmic xmic_env`.

## Notes

* **The serial port is never opened at 1200 baud.** That is the Arduino "touch" that
  reboots the Nano 33 BLE into its bootloader; the tool refuses it. USB CDC ignores the
  baud rate otherwise (default 115200).
* Close the Arduino Serial Monitor and the desktop app first: a COM port can only be
  opened by one program at a time. The desktop app and the tool can use *Bluetooth*
  only one at a time as well (the device accepts a single central).
* Bluetooth writes are chunked to the negotiated MTU - 3 (20 bytes when unknown), one GATT
  operation at a time, and the Windows GATT cache is disabled (`use_cached_services=False`).
  BLE carries roughly 5-10 kB/s, so raw streaming of the 800 Hz accelerometer works at full
  rate, while the device averages audio streams down to about 6 kB/s on BLE (a 32 kHz mic
  arrives at 2909 Hz, see `decim` in the `stream` reply): use USB for `stream xmic` / `stream pdm`.
  Several sensors streamed at once share those 6 kB/s on BLE (each one's rate is in the reply).
* `stream` takes several sources (`adxl imu pdm xmic` or `all`, spaces or commas). With more
  than one, each sensor goes to its own file: `-o raw.csv` writes `raw_adxl.csv`, `raw_imu.csv`, ...
  Dropped chunks are counted per sensor (each sensor numbers its own chunks).
* Do not pair the device in the operating system's Bluetooth settings; connect directly.

## Tests

```
python -I tools/test_mmproto.py
```

Besides the unit tests this decodes the **golden frames** in `firmware/tests/comms_golden/frames/`: wire
bytes recorded from the real firmware comms layer by `firmware/tests/comms_golden/` (see its
README), checked against the values the firmware was fed. It also runs the CLI's `log`
download over them, including the torn slot that the firmware skips, and a two-sensor
`stream` (one CSV per sensor).
