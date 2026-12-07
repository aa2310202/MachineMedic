# MachineMedic Desktop: architecture and internal contract

The native Windows app (`MachineMedic.exe`): a Qt program with the analysis pages
plus the **Test Bench**: a page where you compose the live and measured plots you need from raw sensor
streams. Read this before changing code in `desktop/`.

## Stack

| Piece | Choice | Why |
|-------|--------|-----|
| GUI | PySide6 (Qt 6, LGPL) | native widgets, HiDPI, one-file exe with PyInstaller |
| Plots | pyqtgraph | fast live plotting (100k+ points at 30 fps) |
| Maths | numpy | FFT, Welch, integration, statistics |
| Async | qasync (asyncio on the Qt loop) | device commands are coroutines |
| USB | pyserial (reader thread) | |
| Bluetooth | bleak (own asyncio loop in a worker thread) | WinRT wants an MTA thread; the Qt thread is STA |
| Protocol | `tools/mmproto.py` (shared with the CLI, checked against the firmware's golden frames) | one source of truth |

Code imports Qt only through `mmdesk/qt.py` (`from ..qt import QtCore, QtGui, QtWidgets, Qt, Signal`) and uses
fully qualified enums (`Qt.AlignmentFlag.AlignLeft`), so it also runs on PyQt6 for development.

## Run, test, build

```
python desktop/run.py --demo bearing_outer --view testbench     # from source (pip install -r desktop/requirements.txt)
python -I desktop/tests/run_all.py                              # unit + offscreen UI smoke tests
desktop\build.bat                                               # -> desktop\dist\MachineMedic.exe
```

Offscreen screenshots (CI, docs, checking a view without a display):

```
set QT_QPA_PLATFORM=offscreen
set QT_QPA_FONTDIR=C:\Windows\Fonts
python desktop/run.py --demo bearing_outer --view vibration --screenshot out.png --screenshot-delay 6
```

## Package map

```
desktop/run.py              entry script (adds desktop/ and tools/ to sys.path); PyInstaller entry
desktop/mmdesk/
  app.py                    QApplication + qasync loop + command line options
  qt.py                     Qt binding shim
  proto.py                  imports tools/mmproto.py as `mp`; numpy RAW decoder (RawBlock)
  links.py                  Link base, SerialLink, BleLink, list_serial_ports(), ble_scan()
  sim.py                    SimLink: the firmware simulator behind a Link (demo mode, tests)
  device.py                 Device (QObject): handshake, command queue, state, signals, streaming
  store.py                  Store (current device + forwarded signals + history), Prefs (QSettings)
  units.py                  formatting, unit conversion, ISO zones, A-weighting
  dsp.py                    host-side DSP with the firmware's conventions
  bands.py                  six-band method: band RMS / peaks from FEATURES (firmware 1.4) or a spectrum
  ui/setup_panel.py         Measurement setup: device settings that shape a measurement + derived numbers
  kb.py                     fault knowledge base
  streams.py                StreamHub: per-sensor ring buffers + timed recordings for the Test Bench
  ui/theme.py               colour tokens (dark/light), style sheet, colour helpers
  ui/widgets.py             Card, KpiTile, Badge, Chip, Gauge, HealthRing, ConfidenceBar, Sparkline, LevelBar, Banner, ...
  ui/plots.py               ThemedPlot, SpectrumPlot, TimePlot, WaterfallPlot, BarPlot (pyqtgraph)
  ui/icons.py               line icons -> QIcon / QPixmap
  ui/base.py                View base class + AppContext (services for views)
  ui/connect.py             USB port and Bluetooth scan dialogs
  ui/mainwindow.py          header, navigation, pages, alarm banner, status bar, toasts, shortcuts
  ui/views/*.py             one module per page, each exporting VIEW = <View subclass>; _shared.py (SpecPlot with
                            cursors and read-outs, GroupedBars, SettingField, ...), _kit_b.py (staged settings
                            editor of the Machine / Automatic Diagnostic pages), _kit_c.py
desktop/tests/              unittest suites (no hardware; the simulator stands in)
```

## Threads and async rules

* Everything (devices, views, timers) runs in the Qt main thread on one asyncio loop (qasync). Links deliver
  bytes on that loop (`SerialLink` from a reader thread via `call_soon_threadsafe`; `BleLink` from its bleak
  thread the same way).
* Device methods are coroutines. From a slot: `self.run(dev.measure(), "Measure failed")` (a `View`
  helper; errors become toasts). Never block the GUI thread with long loops; use numpy.
* **Never call a modal `exec()` inside an `async def`**: `QDialog.exec`, `QMessageBox.*`,
  `QFileDialog.get*`, `QInputDialog.get*`, `QMenu.exec`, `QApplication.processEvents`. A nested Qt loop inside
  a coroutine step makes asyncio raise "Cannot enter into task ... while another task is being executed" and
  kills other tasks. In plain (synchronous) slots they are fine: ask first, then `self.run(...)`. Inside a
  coroutine use `await ctx.ask(...)` / `await ctx.ask_save_path(...)` (non-blocking `open()` + future).

## Device (`mmdesk/device.py`)

`Device(link)`, then `await dev.open()` runs the handshake
(`mode bin` -> HELLO -> `time` -> schema pages -> `get all` pages -> subscriptions). State: `hello`, `schema`
(normalised descriptors), `schema_by_key`, `settings` (key -> raw text), `live`, `diag`, `features`
(`adxl/imu/xmic/pdm`), `spectra` (slot name -> `Spectrum`), `waveforms` (`adxl:z`, `xmic` -> `Waveform`),
`subs`, `streaming` (`StreamInfo` or None), `stats`, `cal_event`, `selftest_event`, `kind` (`serial|ble|sim`),
`state` (`idle|connecting|connected|reconnecting|disconnected`), `is_connected`, `stream_max`.

Coroutines: `command(text, timeout, expect)`, `ok(text)`, `refresh_schema()`, `refresh_settings()`,
`set(key, value)`, `get(key)`, `subscribe(items)`, `unsubscribe(items)`, `measure()`, `monitor(on)`, `hold(on)`,
`ack()`, `cancel()`, `request_spectrum(slot)`, `request_waveform(src, axis, points)`, `start_stream([...])`,
`stop_stream()`, `log_count()`, `log_get(start, n, progress)`, `log_get_all(progress)`, `log_clear()`,
`log_now()`, `baseline(action, n)`, `bump(hits)`, `selftest()`, `cal(action, arg)` (normalised: `accepted`,
`passed`, `ok`), `set_profile(1..4)`, `get_profile()`, `set_time()`, `save()`, `defaults(keep_cal)`,
`set_name()`, `version()`, `help()`, `info()`, `status()`, `stats_cmd()`, `reboot()`, `dfu()`,
`sleep_device()`, `send_raw(text)`, `close(reason)`, `autodiag_start(setup)`, `autodiag_stop()`,
`autodiag_status()`. Sync helpers: `get_value(key)` (typed), `get_text(key)` (display text), `descriptor(key)`,
`snapshot()`.

**Manual analysis first (1.4.0).** The device only measures unless **Automatic Diagnostic** runs:
`dev.autodiag = {"supported", "on", "setup": "auto"|"profile"}` (from HELLO `autodiag`, the `autodiag` EVENT and
replies; signal `autodiagChanged`), `dev.diagnosing` (True while it runs, and always on firmware before 1.4.0, which
cannot switch it: `supported` False), `dev.diag` (None while off) and `dev.last_diag` (kept). Findings, health and
alarms belong on the Automatic Diagnostic page only; the manual pages show measurements as numbers.

Replies are dicts; a failed command returns `{"ok": False, "err": ...}` (check it) or raises
`DeviceError` / `CommandTimeout` (timeouts, link loss). `ok(text)` raises on `ok: false`.

`Spectrum`: `slot_name, source_name, axis_name, kind_name ('acc'|'env'|'audio'), capture_id, df, speed_hz,
averages, values (np.ndarray, linear: g RMS/bin or Pa RMS/bin), unit ('g'|'Pa'), freqs`.
`Waveform`: `key, source_name, axis_name, fs, decimation, samples (np.ndarray, g or Pa), unit`.
`RawBlock` (`mmdesk/proto.py`): `sensor_name, channels, frames, seq, fs, scale, data (frames x channels,
physical units)`.

## Store (`mmdesk/store.py`)

`ctx.store` re-emits the current device's signals, so views connect once and survive reconnects:
`deviceChanged(dev|None)`, `stateChanged(str)`, `connected(dict)`, `disconnected(str)`, `reconnecting(dict)`,
`hello(dict)`, `live(dict)`, `diag(dict)`, `features(dict)`, `spectrum(Spectrum)`, `waveform(Waveform)`,
`raw(RawBlock)`, `trend(dict)`, `deviceEvent(dict)` (protocol EVENT documents), `json(dict)`, `text(str)`,
`settings(dict {changed: [...]})`, `schema(list)`, `stream(StreamInfo|None)`, `autodiag(dict)`, `error(str)`.
History: `store.live_history` (deque of the last 3600 LIVE dicts), `store.waterfall[slot]` (deque of the last
120 `Spectrum` for `adxl_z`, `imu_z`, `xmic`, `pdm`), `store.session_started`.
Preferences: `ctx.prefs.get(key)`, `ctx.prefs.set(key, value)` (JSON values, persisted), signal
`prefs.changed(key, value)`; `ctx.units()` -> `{'vel': 'mm/s'|'in/s', 'acc': 'g'|'m/s²', 'temp': '°C'|'°F',
'freq': 'Hz'|'CPM'|'Orders'}` (re-render when a `units.*` pref changes).

LIVE dict keys are the protocol names (`velRms, accRms, accPeak, crest, kurtosis, rpm, speedConf, amp1x, amp2x,
hfRms, xmicDbA, pdmDbA, tempC, humidity, pressureHpa, battV, battPct, isoZone, isoZoneName, topFault,
topFaultKey, topConf, health, sensors {adxl: {present, enabled}, ...}, activeProfile, anomaly, progress,
tiltPitch, tiltRoll, uptimeS, captureCount, mode, modeName, alarmLevel, flags {capturing, hold, alarmLatched,
baseline, usbPower, xmicPlugged, timeSynced, streaming}`); NaN fields are `None`.

## Views (`mmdesk/ui/views/*.py`)

```python
from ..base import View
class OverviewView(View):
    view_id, title, subtitle, icon, order = "overview", "Overview", "Live condition at a glance", "overview", 10
    scrollable = True          # page wrapped in a QScrollArea (False: the view manages its own space)
    def __init__(self, ctx):
        super().__init__(ctx)  # self.ctx, self.store
        ...build widgets once, connect store signals...
    def on_show(self): ...     # page visible: redraw from current state
    def on_hide(self): ...     # hidden: skip heavy redraws (check self.is_shown in slots)
    def on_theme(self): ...    # optional, plots restyle themselves
VIEW = OverviewView
```

Orders: overview 10, vibration 20, bands 25, acoustic 30, testbench 45, trends 50, machine 60, autodiag 65,
calibration 70, settings 90, device 100, help 110. A view that raises in `__init__` is replaced by an error
card; a missing module is skipped.

Manual-analysis rules for pages: every marked line, cursor and band shows its numbers (frequency AND amplitude,
order when the speed is known); measurement parameters are changed through `ui/setup_panel.py`
(`SetupPanel(ctx, sections)` embedded or `show_setup(ctx, parent, sections, title)`); a single setting shown
next to its value (e.g. `m.iso` under the gauge, `mon.gap`, `m.point`) uses `_shared.SettingField`; six-band
values come from `bands.for_axis(dev, sensor, axis)`.

Amplitude conventions: the device's peak list, orders and six-band "largest line" are **line RMS** values (the
power of the line's bins / window ENBW, firmware `powerSum`), so they do not depend on where a line falls between
two bins; cursor and harmonic / sideband read-outs and host-found peak labels give the **bin value of the plotted
spectrum** (with a Hann window up to 15 % lower for a line half-way between bins; the flat-top window reads
within 0.1 %). Captions say which is which. Cursor read-out helpers: `_shared.cursor_row`, `harmonic_table`,
`sideband_table`, `delta_table`; grouped bars: `_shared.GroupedBars`.

`ctx` (`AppContext`): `store`, `prefs`, `device`, `connected_device`, `setting(key)`, `units()`,
`toast(msg, kind)` (`info|ok|warn|error`), `navigate(view_id)`, `set_badge(view_id, text, kind)`,
`run(coro, error_prefix, on_done)`, sync dialogs `confirm(...)`, `save_path(...)`, `open_path(...)` (plain slots
only), async dialogs `await ask(...)`, `await ask_save_path(...)`.

Building blocks: `ui/widgets.py` (`Card`, `KpiTile`, `Badge`, `severity_badge`, `Chip`, `Gauge`,
`HealthRing`, `ConfidenceBar`, `Sparkline`, `LevelBar`, `Banner`, `ViewHeader`, `EmptyState`, `label(text,
role)`, `button(text, variant, icon, tip, checkable, on_click)`, `tool_button`, `combo`, `set_combo`,
`hbox`, `vbox`, `divider`), `ui/plots.py`, `ui/theme.py` (`color(token)`, `hex_color`, `series(i)`,
`severity_color(level)`, `zone_color(zone)`, `health_color(h)`, `set_role(w, role)`, `set_variant(w, v)`,
`THEME.changed`). Label roles: `cardTitle viewTitle viewSubtitle muted small kpi kpiSmall kpiUnit h2 h3 mono
link badge chip error ok` (`mono` also for QLineEdit/QPushButton). Button variants: `primary ghost danger record
sm`. Never `show()` a parentless widget (it opens as a top-level window); add it to a layout first.

## pyqtgraph pitfalls

* `PlotWidget.__init__` copies `plotItem` methods onto the instance (`addItem`, `removeItem`, `clear`,
  `setXRange`, `setYRange`, `setLabel`, `setLogMode`, ...): a subclass method with one of those names is
  silently shadowed. Use other names (`clear_data()`, `clear_curves()`).
* pyqtgraph calls `resizeEvent` from its own constructor, before a subclass `__init__` has set its attributes;
  guard attributes used there.
* `PlotDataItem.getData()` returns the displayed data: log10 values on a log axis.
* Connect `THEME.changed` (and other long-lived signals) to bound methods of the widget, never to lambdas:
  Qt drops bound-method connections when the widget is deleted, a lambda keeps calling into the dead object.
* Antialiasing is off for plot lines (software rendering of dense antialiased curves saturates a CPU core with
  four live streams); painted widgets turn it on themselves.

## Conventions

* The firmware sends mm/s, g, um, Hz, Pa and degrees C; convert for display with `units.py`
  (`fmt_vel(v, units['vel'])`, `fmt_acc`, `fmt_temp`, `fmt_freq(hz, units['freq'], speed_hz)`).
* Colour is never the only carrier: severities and zones are always named in text too.
* Every value may be missing (`None`, NaN, no device): show an em dash (`units.DASH`), never crash.
* No blocking I/O in the GUI thread; files are small (CSV/JSON/PNG/WAV) and fine to write synchronously.
* SPDX header `# SPDX-License-Identifier: MIT` and a module docstring in every file.
