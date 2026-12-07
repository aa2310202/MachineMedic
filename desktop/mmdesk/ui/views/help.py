# SPDX-License-Identifier: MIT
"""Help page (order 110): quick start, the Test Bench, sensor mounting, the device's controls and live screens, a
searchable glossary, this app's keyboard shortcuts, troubleshooting, documentation links and an About card.

Static content: it never talks to the device and works offline.  The firmware
version in the About card comes from the device and is shown as plain text.

Documentation links open the Markdown files of the repository checkout this app runs from (or sits in, for
``MachineMedic.exe``) with the default program; without a checkout they point at the GitHub address.
"""
from __future__ import annotations

import os
import platform

from ... import __version__
from ...qt import QT_LIB, Qt, QtCore, QtWidgets
from ..base import View
from ..widgets import Card, ViewHeader, button
from ._kit_c import (REPO_URL, Disclosure, GridTable, IconSet, StepNumber, ThemedSvg, badge, icon_button, open_local,
                     open_url, plain, repo_root, rich)

# ------------------------------------------------------------------ content ---
QUICK_START = [
    ("Connect",
     "Click <b>USB</b> in the header with the board on a data cable (when exactly one Arduino port is found the app "
     "connects at once, otherwise pick the COM port), or <b>Bluetooth</b> and pick <code>MachineMedic-XXXX</code> "
     "from the scan. <b>Do not pair</b> the device in the Windows Bluetooth settings: the app connects directly. No "
     "hardware at hand? Choose a scenario and click <b>Demo</b> for the built-in simulator (or start the app with "
     "<code>--demo bearing_outer</code>)."),
    ("Mount the sensor",
     "With the machine stopped, clean a flat spot on the bearing housing and screw the measuring nut on <b>tight</b> "
     "- a loose mount rattles and hides high frequencies. The accelerometer's <b>Z axis is perpendicular</b> to the "
     "surface (radial); turn the device so the <b>X arrow points along the shaft</b> (axial), or set <i>Machine ▸ "
     "Axial axis</i>. Always measure at the same, marked point so trends are comparable."),
    ("Point the microphone",
     "Hold the KY-037 mic module on its short leads 2-10 cm from the bearing, gearbox or pump casing you want to "
     "listen to, without touching anything that vibrates (not on the case: it would hear the case shake). Keep it "
     "away from other loud machines and air jets. The mic icon in the device's status bar confirms the module is "
     "detected."),
    ("Record",
     "Select the machine profile (<i>Machine</i> page or on the device <i>Machine ▸ Profile</i>). The device starts "
     "idle: nothing is recorded until you press <b>Record</b> (Overview, or click the Dashboard screen on the device "
     "and choose <i>Start recording</i>). For a single capture press <b>Measure once</b> (key <b>M</b> here) or "
     "double-click the encoder on a live screen while idle. A capture takes a few seconds; keep the machine at its "
     "normal operating point."),
    ("Analyse the data yourself",
     "MachineMedic is built for <b>manual vibration analysis</b>: <i>Overview</i> gives the overall levels (velocity "
     "with its ISO zone as a reference, acceleration, crest factor, kurtosis, speed) and the largest lines as numbers; "
     "<i>Vibration</i> has the spectra with cursors (single, harmonic, sideband, delta) and exact read-outs; "
     "<i>Six Bands</i> splits the velocity into six bands of the running speed so you see where the energy sits (one "
     "or both accelerometers; Measure for a set measurement time, Record with an interval, every setting on the "
     "page; when the device finds no running speed, use the strongest line or a clicked line as 1X); the "
     "<i>Test Bench</i> plots any sensor live or from a timed measurement. <b>Measurement setup</b> (on those pages) "
     "changes the sample rate, range, samples, window, averages and band edges."),
    ("Automatic Diagnostic (optional)",
     "If you want the device to judge the machine for you, open <i>Automatic Diagnostic</i>, choose <b>Auto</b> (no "
     "machine details needed) or <b>Machine details</b>, and press <b>Start</b>: it then records continuously, "
     "diagnoses every capture, ranks findings with evidence and advice, and raises alarms. Stop it to return to "
     "manual analysis. A <b>baseline</b> learnt on the healthy machine adds an anomaly score. On the device: main "
     "menu ▸ <i>Automatic Diagnostic</i> (Setup, Start/Stop, Results, Alarms, Start at boot)."),
]

TESTBENCH = [
    ("Plot cards",
     ["~Add a card with <b>+ Add plot</b> (or start from a <b>preset</b>) and choose:",
      "<b>Sensor</b> - ADXL345 (the external accelerometer on the measuring nut), onboard IMU (the internal "
      "accelerometer of the Nano 33 BLE Sense), external mic (KY-037 module), onboard PDM mic, or the device's own "
      "readings.",
      "<b>Channel</b> - X, Y, Z, all three axes or the magnitude |a| (accelerometers; a microphone has one "
      "channel).",
      "<b>View</b> - time waveform, spectrum (FFT), spectrogram, envelope spectrum, statistics (RMS, peak, crest "
      "factor, kurtosis …) or <b>six bands</b> (accelerometers: velocity in six bands of the running speed).",
      "<b>Numbers, not estimates</b> - every marked line shows its frequency and its amplitude; the table under a "
      "spectrum lists the lines, the 0 Hz value (gravity: about 1 g on the vertical axis) and, after you click a "
      "line to pin the cursor, the cursor with its 2X and 3X. Spectra read in plain g by default (the amplitude of "
      "the waveform's swing); the card settings switch to RMS or peak-to-peak.",
      "<b>Acquisition</b> sets each sensor's sample rate, range and samples and the running speed; the stream "
      "restarts with the new values.",
      "Each card has its own settings (gear) and a menu to duplicate, move or export it. Your layout is saved "
      "automatically and comes back on the next start."]),
    ("Live and Measure",
     ["<b>Live</b> - a continuous raw stream of every sensor a card uses. Firmware 1.3.0 or newer streams several "
      "sensors at once; older firmware streams one sensor at a time. <b>Freeze</b> holds the plots while the stream runs.",
      "<b>Measure</b> - records the chosen number of seconds from all those sensors, then plots the whole record "
      "in every card: zoom, pan, a cursor read-out and spectra averaged over the full record (Welch). <b>Back to "
      "live</b> returns.",
      "The device pauses its own analysis while it streams; the stream stops when you leave the page. Use "
      "<b>USB</b> for full-rate data: over Bluetooth the device averages the samples down and lost chunks are "
      "counted in the status bar."]),
    ("Export",
     ["<b>CSV</b> - a measurement (one file per sensor) or the data a card shows, for a spreadsheet or your own "
      "scripts; also NumPy <code>.npz</code>.",
      "<b>WAV</b> - the microphones as sound files (listen to a bearing, open them in an audio editor).",
      "<b>PNG</b> - one plot or all plots as an image for a report.",
      "Plots: wheel zooms, drag pans, double-click resets the view."]),
]

OLED_INPUT = [
    ["Live screens", "Next / previous screen",
     "Screen action (Dashboard: Record page; cursor, axis, source, details)", "HOLD toggle (Measure once when idle)",
     "Open the main menu"],
    ["Menus", "Move the selection", "Enter / toggle / edit", "-", "Back"],
    ["Editors", "Change the value (accelerated)", "Confirm", "-", "Cancel"],
    ["Wizards", "- / change the value", "Confirm the step", "-", "Cancel"],
]

LIVE_SCREENS = [            # in the device's order (firmware ScreenId)
    ("Dashboard", "Velocity RMS + ISO zone, acceleration, crest factor, kurtosis, RPM, largest line, dB(A), mode "
                  "(home screen); a CLIPPED / FIFO overrun warning; health and top finding only while Automatic "
                  "Diagnostic runs."),
    ("Overview", "Big velocity RMS, ISO zone bar, acceleration RMS/peak, crest factor, kurtosis, RPM."),
    ("Waveform", "Time signal; click cycles ADXL X/Y/Z, IMU, external mic, onboard mic."),
    ("Spectrum", "Acceleration (linear g axis) or velocity spectrum with 1X harmonic markers. Click starts the "
                 "cursor on the highest peak, rotate jumps from peak to peak and the bottom line reads frequency, "
                 "order and amplitude (e.g. 74.2 Hz 3.00X 0.022 g); click again = next axis / unit, long press "
                 "ends it."),
    ("Peaks", "The largest spectrum lines: frequency, order and amplitude (mm/s)."),
    ("Envelope", "Envelope spectrum with bearing defect markers O, I, B, C and their SNR."),
    ("Orders", "Velocity bar chart 0.5X ... 10X."),
    ("Bands", "Six-band method: velocity RMS in six bands of the running speed (sub-sync, 1X, 2X, 3X, 4-10X, >10X); "
              "1X on the heading line."),
    ("Axes", "X/Y/Z velocity RMS labelled radial / axial."),
    ("ISO", "Severity gauge with the zone boundaries of the selected class."),
    ("Diagnosis", "Only while Automatic Diagnostic runs: findings with confidence bars and severity; click for "
                  "evidence, advice and sensors."),
    ("Acoustic", "dB(A) meter, octave bands, kurtosis, source (external / onboard), module status."),
    ("Mic spectrum", "Audio spectrum with peak markers."),
    ("Waterfall", "Scrolling spectrogram; click toggles accelerometer / microphone."),
    ("Trend", "Session history of velocity and dB(A)."),
    ("Environment", "Temperature, humidity, pressure, battery."),
    ("Level", "Bubble level (pitch / roll) to align the device when mounting."),
    ("System", "Battery, Bluetooth name and state, USB, uptime, captures, firmware."),
]

GLOSSARY = [
    ("RMS", "Root mean square - the energy-equivalent level of a signal. Vibration severity is the RMS velocity in "
            "mm/s over 10-1000 Hz (ISO 10816 / 20816).", "root mean square level overall"),
    ("Peak, peak-to-peak", "Largest excursion from the mean, and the distance between the most positive and most "
                           "negative sample. Peaks react to impacts long before RMS does.", "amplitude p2p"),
    ("Crest factor", "Peak / RMS. A pure sine gives 1.41; higher values mean impacting (bearing damage, looseness, "
                     "cavitation). It rises when damage starts and may fall again near the end of a bearing's life, "
                     "so always trend it together with RMS.", "cf impact"),
    ("Kurtosis", "\"Peakiness\" of the amplitude distribution: about 3 for a healthy, random signal, above ~4 when "
                 "short impacts appear. Very late damage can bring it back towards 3.", "impulsiveness statistics"),
    ("Acceleration, velocity, displacement", "The same motion with different frequency weighting: displacement "
     "emphasises low frequencies, velocity is the best all-round severity measure, acceleration emphasises high "
     "frequencies (bearings, gears). v [mm/s] = a [g] · 9806.65 / (2πf).", "units g mm/s um"),
    ("Spectrum (FFT)", "Splits the vibration into its frequencies. Each peak points to a source: running speed, gear "
                       "mesh, bearing defect, electrical forces.", "fft frequency domain"),
    ("Order, 1X", "A multiple of the running speed: 1X is the shaft frequency (RPM / 60), 2X twice that. Faults show at "
                  "typical orders, so spectra are often read in orders.", "running speed harmonic"),
    ("Six-band method", "Manual analysis aid: the velocity spectrum split into six bands of the running speed - "
                        "sub-synchronous (0.2-0.8X: oil whirl, belts), 1X (unbalance), 2X (misalignment, looseness), "
                        "3X, 4-10X (looseness, blade pass, bearing frequencies) and above 10X (bearings, gears). Which "
                        "band holds the energy points to the fault family; the edges are adjustable.",
     "band alarms spectral bands"),
    ("Peak / RMS / peak-to-peak amplitude", "Three ways to state a spectrum line's size. A vibration swinging "
     "±0.05 g reads 0.05 g peak, 0.035 g RMS and 0.10 g peak-to-peak. The Test Bench uses peak (plain g) by default; "
     "the device's own spectra and the ISO zones use RMS.", "g rms convention"),
    ("Automatic Diagnostic", "Optional mode: the device diagnoses every capture with rules, ranks findings and raises "
                             "alarms. Off, MachineMedic only measures and you analyse.", "auto diagnosis findings"),
    ("Spectrogram", "Spectra over time as an image (time against frequency, colour = level): shows run-ups, "
                    "intermittent noise and lines that come and go.", "waterfall time frequency"),
    ("Welch averaging", "Splits a long record into overlapping windowed segments and averages their spectra: less "
                        "noise in the spectrum at the price of a coarser resolution.", "psd average segments"),
    ("1X, orders", "1X is the running speed (RPM / 60 Hz); 2X is twice that, 0.5X half. Expressing peaks in orders "
                   "makes them independent of speed: unbalance shows at 1X, misalignment at 2X (and axial 1X), "
                   "looseness as many harmonics and half-orders.", "running speed rpm harmonics"),
    ("Harmonics, sub-synchronous", "Harmonics are integer multiples of 1X (2X, 3X ...). Sub-synchronous lines lie "
                                   "below 1X: oil whirl in journal bearings (0.38-0.48X), belts, rubs.",
     "subsync whirl"),
    ("Envelope (demodulation)", "Bearing impacts make the structure ring at high frequency. Band-pass filtering that "
     "ringing, rectifying it and taking the spectrum of the envelope reveals how often the impacts repeat - BPFO, "
     "BPFI ... show up as clear lines long before they are visible in velocity.", "enveloping hfd demod"),
    ("BPFO", "Ball pass frequency, outer race: rate at which rolling elements roll over a defect on the stationary "
             "outer ring. BPFO = n/2 · (1 - d/D · cosα) · 1X, typically 3-5X.", "bearing outer race"),
    ("BPFI", "Ball pass frequency, inner race: n/2 · (1 + d/D · cosα) · 1X. Usually accompanied by sidebands at "
             "±1X because the defect rotates through the load zone.", "bearing inner race"),
    ("BSF, 2×BSF", "Ball spin frequency: D/(2d) · (1 - (d/D · cosα)²) · 1X. A ball defect strikes both races per "
                   "revolution of the ball, so it appears at 2×BSF, often modulated by FTF.", "rolling element ball"),
    ("FTF", "Fundamental train (cage) frequency: 1/2 · (1 - d/D · cosα) · 1X, about 0.4X. Cage damage and ball "
            "defects modulate at this rate.", "cage"),
    ("GMF", "Gear mesh frequency = number of teeth × shaft speed. Wear raises GMF and its harmonics; sidebands spaced "
            "at the shaft speed of the damaged gear indicate local tooth faults.", "gear mesh teeth"),
    ("Blade / vane pass", "Number of fan blades or pump vanes × 1X. Rises with flow problems, recirculation or a "
                          "blade rubbing.", "bpf fan pump"),
    ("2×LF", "Twice the line frequency (100 Hz in 50 Hz grids, 120 Hz in 60 Hz grids): magnetic forces in AC motors. "
             "An electrical fault sits exactly at 2×LF and disappears the instant the power is cut.",
     "electrical line frequency mains"),
    ("Pole pass, rotor bars", "Pole pass frequency Fp = poles × slip speed = 2 · slip · LF. Sidebands at ±Fp around "
                              "1X suggest broken or cracked rotor bars (needs long, fine-resolution captures).",
     "slip motor"),
    ("ISO zones", "Zone A: newly commissioned machines. B: unrestricted long-term operation. C: unsatisfactory for "
                  "continuous operation - plan the repair. D: vibration severe enough to cause damage. The limits "
                  "depend on the machine class (see Machine ▸ ISO helper).", "iso 10816 20816 severity class"),
    ("dB SPL, dB(A)", "Sound pressure level relative to 20 µPa. dB(A) applies the A-weighting curve (IEC 61672) that "
                      "follows the sensitivity of the human ear. Absolute values need a calibrated microphone.",
     "sound level decibel a-weighting"),
    ("Octave bands", "Sound energy in bands one octave wide (63 Hz ... 16 kHz). Useful to see where noise sits: hum "
                     "low, gear whine mid, cavitation and squeal high.", "acoustic bands"),
    ("Cavitation", "Vapour bubbles collapsing in a pump: crackling, broadband high-frequency noise without clear "
                   "lines, often rising with flow or falling suction pressure.", "pump flow noise"),
    ("Looseness", "Mechanical looseness produces many harmonics of 1X (and half-orders 0.5X, 1.5X ...), a raised "
                  "noise floor and a non-repeating waveform.", "loose base bolts"),
    ("Baseline, anomaly score", "A statistical fingerprint of the healthy machine. Every later measurement is "
                                "compared feature by feature; the anomaly score is the RMS of the z-scores - about 1 "
                                "for normal variation, above ~3 for a significant change.",
     "fingerprint z-score learn"),
    ("Bump test, natural frequency", "Tap the stopped machine with a soft mallet: the structure rings at its natural "
                                     "frequencies. A forcing frequency (1X, 2X, blade pass, mesh) close to one of "
                                     "them is amplified by resonance.", "impact test resonance modal"),
    ("Health score", "0-100 summary of the latest diagnosis (100 = no findings); penalties for findings, their "
                     "severity and the ISO zone.", "health"),
    ("Confidence vs severity", "Confidence says how well the evidence matches the fault pattern; severity says how "
                               "bad it is (info, watch, warning, alarm). A confident finding can still be harmless.",
     "severity confidence"),
    ("CPM", "Cycles per minute = Hz × 60; common in vibration charts because it equals RPM for 1X.", "units cpm"),
]

# Key caps; an entry starting with "~" is a plain separator ("~+" between the keys of a combination).
GLOBAL_SHORTCUTS = [
    (["1", "~…", "9"], "Go to page 1 … 9 of the navigation list"),
    (["Ctrl", "~+", "1 … 9"], "The same"),
    (["T"], "Switch between the dark and the light theme"),
    (["M"], "Measure once (when a device is connected)"),
    (["F1", "~or", "?"], "Open this Help page"),
]
LOCAL_SHORTCUTS = [
    ("Settings", ["/"], "Focus the search box"),
    ("Settings", ["Ctrl", "~+", "Enter"], "Apply the changed settings"),
    ("Device ▸ Console", ["Enter"], "Send the command"),
    ("Device ▸ Console", ["↑", "↓"], "Browse the command history"),
    ("Device ▸ Console", ["Esc"], "Clear the input line"),
    ("Device ▸ Wiring", ["+", "−", "0", "arrows"], "Zoom, fit, pan (click the diagram first; also wheel and drag)"),
    ("Plots", ["wheel", "drag", "double-click"], "Zoom, pan, reset the view; click a spectrum for a cursor"),
]

TROUBLE = [
    ("Bluetooth: the device is not found in the scan",
     "Check that it is switched on and that Bluetooth is enabled on the device (Connectivity ▸ Bluetooth; the status "
     "bar shows the Bluetooth symbol). Press the knob to wake a sleeping device. Only <b>one</b> app can be connected "
     "at a time: disconnect the phone app, nRF Connect or <code>mm_cli</code>. Bluetooth must be "
     "on in Windows (Settings ▸ Bluetooth &amp; devices)."),
    ("Bluetooth: connecting fails or the link drops",
     "If the MachineMedic was ever paired in the Windows Bluetooth settings, remove it there: the app connects "
     "directly, without pairing. Stay within a few metres, keep the antenna end of the Nano clear of metal and the "
     "battery, and charge a low battery. A dropped link is restored by itself when the device comes back."),
    ("Bluetooth on Windows 10",
     "Recent releases of the Bluetooth library (bleak 3.1 and later) need Windows 11. Running from source on "
     "Windows 10: <code>pip install bleak==3.0.2</code>. Or use USB."),
    ("USB: \"port is busy\" / \"access denied\"",
     "A COM port can be open in one program at a time. Close the Arduino Serial Monitor, a terminal, "
     "<code>mm_cli</code> or another MachineMedic window, then connect again."),
    ("USB: the port is missing",
     "Use a <b>data</b> cable (charge-only cables have no data lines), wake the device with the knob, try another "
     "USB port. A double-tap on reset starts the bootloader (the orange LED pulses)."),
    ("USB device shows up with a different product id (0x005A)",
     "The board is in its bootloader (after \"dfu\" or a double-tap on reset). Flash the firmware with the Arduino "
     "IDE / arduino-cli or press reset once to start the sketch."),
    ("\"No reply from the MachineMedic firmware (no HELLO frame)\"",
     "The port answered, but not with the MachineMedic protocol: another sketch runs on the board or the firmware is "
     "not flashed. Flash the MachineMedic firmware (firmware/README.md)."),
    ("Bluetooth is slow or the Test Bench loses chunks",
     "Bluetooth carries a few kB/s and shares the radio with other devices: the device averages raw streams down "
     "and the status bar counts lost chunks (gaps). Use USB for full-rate data."),
    ("ADXL345 not found",
     "KS0012 module: 3.3V → 3V3, SDA → A4, SCL → A5, GND → GND, +5V unconnected (with the TFT display the ADXL345 "
     "must be on I²C). Run the self-test on the Device page and compare with the wiring diagram there."),
    ("External microphone not detected",
     "Detection reads the module's AO level (on A0 when wired directly, on A2 with the mic circuit; 0.3-3.25 V = "
     "connected). Direct: \"+\" → 3V3, \"G\" → GND, \"AO\" → A0, and Sensors ▸ External mic ▸ Input = Direct. Set "
     "the module trimmer so AO sits at about 1-1.5 V, or switch off xmic.detect to capture regardless."),
    ("External microphone: loud steady hiss",
     "A high noise floor at every frequency, far above the onboard mic, is electrical noise folded into the audio "
     "band. Turn the module trimmer until its DO LED is fully off, and fit the noise filter of the direct hookup: R1 "
     "100 Ω in \"+\" with C1 10 µF at the module, R3 1 kΩ in AO with C3 1 nF from A0 to GND (wiring diagram, "
     "hardware README §5.1)."),
    ("Implausibly high or erratic vibration",
     "Usually the mount: tighten the nut, clean the surface, avoid thin sheet-metal covers. Check the accelerometer "
     "range (clipping is reported as a measurement-quality finding)."),
]

DOCS = [
    ("Project README", "README.md", "Overview, features, build and flash instructions"),
    ("User manual", "docs/user-manual.md", "Screens, menus, measuring, alarms, battery"),
    ("Calibration", "docs/calibration.md", "Accelerometer, microphone and battery wizards"),
    ("Troubleshooting", "docs/troubleshooting.md", "Symptoms and fixes, self-test results"),
    ("Bring-up guide", "docs/bring-up.md", "Test every component on the breadboard before assembly"),
    ("Hardware", "hardware/README.md", "Wiring, schematic, bill of materials, enclosure"),
    ("Diagnostics", "docs/diagnostics.md", "Fault rules, thresholds and their sources"),
    ("Protocol", "docs/protocol.md", "USB / Bluetooth command set and frame formats"),
    ("Architecture", "docs/architecture.md", "Firmware structure for contributors"),
    ("Desktop app", "desktop/ARCHITECTURE.md", "Structure of this Windows app for contributors"),
    ("Firmware", "firmware/README.md", "Build options, libraries, flashing"),
    ("Contributing", "CONTRIBUTING.md", "How to report bugs and submit changes"),
]

MOUNT_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 170" font-family="Segoe UI, Arial, sans-serif">'
    '<rect x="10" y="118" width="200" height="40" rx="4" fill="none" stroke="{fg}" stroke-opacity="0.5"/>'
    '<text x="110" y="143" text-anchor="middle" font-size="11" fill="{fg}" fill-opacity="0.7">bearing housing</text>'
    '<line x1="10" y1="108" x2="210" y2="108" stroke="{fg}" stroke-opacity="0.35" stroke-dasharray="6 4"/>'
    '<text x="14" y="104" font-size="10" fill="{fg}" fill-opacity="0.6">shaft axis</text>'
    '<rect x="88" y="100" width="44" height="18" fill="{fg}" fill-opacity="0.25" stroke="{fg}"/>'
    '<text x="110" y="113" text-anchor="middle" font-size="9" fill="{fg}">nut</text>'
    '<rect x="80" y="78" width="60" height="22" rx="3" fill="none" stroke="{fg}" stroke-width="1.5"/>'
    '<text x="110" y="93" text-anchor="middle" font-size="9" fill="{fg}">ADXL345</text>'
    '<line x1="110" y1="76" x2="110" y2="27" stroke="{accent}" stroke-width="2"/>'
    '<path d="M104 29 L110 18 L116 29 Z" fill="{accent}"/>'
    '<text x="119" y="30" font-size="12" font-weight="bold" fill="{fg}">Z</text>'
    '<text x="119" y="44" font-size="9" fill="{fg}" fill-opacity="0.7">radial (perpendicular)</text>'
    '<line x1="142" y1="89" x2="196" y2="89" stroke="{accent}" stroke-width="2"/>'
    '<path d="M194 83 L205 89 L194 95 Z" fill="{accent}"/>'
    '<text x="196" y="78" font-size="12" font-weight="bold" fill="{fg}">X</text>'
    '<text x="144" y="78" font-size="9" fill="{fg}" fill-opacity="0.7">along shaft</text>'
    '</svg>')


def _keys(keys: list[str]) -> QtWidgets.QWidget:
    """Key caps (chip labels) in a row; an entry starting with ``~`` is a plain separator."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    for k in keys:
        if k.startswith("~"):
            lay.addWidget(plain(k[1:], "muted"))
        else:
            cap = plain(k, "chip")
            cap.setAccessibleName(f"key {k}")
            lay.addWidget(cap)
    lay.addStretch(1)
    return w


def _bullets(items: list[str]) -> QtWidgets.QLabel:
    """Bullet list with a hanging indent (a borderless table: Qt's rich-text lists indent by 40 px).  An item that
    starts with ``~`` is an introductory line without a bullet."""
    rows = "".join(f"<tr><td colspan='2' style='padding-bottom:5px'>{t[1:]}</td></tr>" if t.startswith("~") else
                   f"<tr><td width='14' valign='top'>•</td><td style='padding-bottom:5px'>{t}</td></tr>"
                   for t in items)
    return rich(f"<table cellspacing='0' cellpadding='0'>{rows}</table>", None, wrap=True)


# ==================================================================== view ===
class HelpView(View):
    view_id, title, subtitle, icon, order = ("help", "Help", "Quick start, Test Bench, controls, glossary, "
                                             "troubleshooting", "help", 110)
    scrollable = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._icons = IconSet()
        self.root_dir = repo_root()
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        root.setSpacing(12)
        root.addWidget(ViewHeader(self.title, self.subtitle))

        hero = Card()
        hero.add(plain("Getting started with MachineMedic", "h2"))
        hero.add(plain("From unboxing to your first manual analysis, then the optional Automatic Diagnostic and the "
                       "Test Bench for your own plots. Everything here also works offline.", "muted", wrap=True))
        root.addWidget(hero)
        root.addWidget(self._build_quick_start())
        root.addWidget(self._build_testbench())
        root.addLayout(self._grid2(self._build_mounting(), self._build_controls()))
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(self._build_shortcuts())
        right.addWidget(self._build_troubleshooting())
        right.addStretch(1)
        root.addLayout(self._grid2(self._build_glossary(), right))
        right2 = QtWidgets.QVBoxLayout()
        right2.setSpacing(12)
        right2.addWidget(self._build_docs())
        right2.addWidget(self._build_about())
        right2.addStretch(1)
        root.addLayout(self._grid2(self._build_live_screens(), right2))
        root.addStretch(1)

        st = self.store
        for sig in (st.deviceChanged, st.hello, st.connected, st.disconnected):
            sig.connect(lambda *_: self._update_about())
        self._update_about()

    @staticmethod
    def _grid2(left, right) -> QtWidgets.QGridLayout:
        g = QtWidgets.QGridLayout()
        g.setHorizontalSpacing(12)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        for col, item in enumerate((left, right)):
            if isinstance(item, QtWidgets.QLayout):
                g.addLayout(item, 0, col)
            else:
                g.addWidget(item, 0, col, Qt.AlignmentFlag.AlignTop)
        return g

    # ----------------------------------------------------------- sections ---
    def _build_quick_start(self) -> QtWidgets.QWidget:
        c = Card("Quick start")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        cols = 3
        for i, (title, body) in enumerate(QUICK_START):
            f = QtWidgets.QFrame()
            f.setObjectName("cardSoft")
            lay = QtWidgets.QHBoxLayout(f)
            lay.setContentsMargins(12, 12, 12, 12)
            lay.setSpacing(12)
            lay.addWidget(StepNumber(i + 1), 0, Qt.AlignmentFlag.AlignTop)
            col = QtWidgets.QVBoxLayout()
            col.setSpacing(6)
            col.addWidget(plain(title, "h3"))
            col.addWidget(rich(body, None, wrap=True))
            col.addStretch(1)
            lay.addLayout(col, 1)
            grid.addWidget(f, i // cols, i % cols)
        for k in range(cols):
            grid.setColumnStretch(k, 1)
        c.add(grid)
        return c

    def _build_testbench(self) -> QtWidgets.QWidget:
        c = Card("Test Bench")
        self.btn_tb = icon_button(self._icons, "Open the Test Bench", "testbench", "primary",
                                  "Go to the Test Bench page", lambda: self.ctx.navigate("testbench"))
        c.add_header_widget(self.btn_tb)
        c.add(rich("The <b>Test Bench</b> page builds the plots you need from the raw sensor streams, live or from a "
                   "timed recording - for bring-up, for checking a mount, or for any manual analysis, with every "
                   "line's frequency and amplitude as numbers.", "muted", wrap=True))
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(18)
        for i, (title, items) in enumerate(TESTBENCH):
            col = QtWidgets.QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(plain(title, "h3"))
            col.addWidget(_bullets(items))
            col.addStretch(1)
            grid.addLayout(col, 0, i)
            grid.setColumnStretch(i, 1)
        c.add(grid)
        return c

    def _build_mounting(self) -> QtWidgets.QWidget:
        c = Card("Mounting the sensor correctly")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(16)
        self.mount_svg = ThemedSvg(MOUNT_SVG, 230)
        self.mount_svg.setAccessibleName("Sensor mounting: nut on the machine, Z axis perpendicular to the surface, "
                                         "X along the shaft")
        row.addWidget(self.mount_svg, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(_bullets([
            "Screw the nut onto a stud or a tapped hole on the bearing housing, as close to the bearing load zone as "
            "possible.",
            "Tighten firmly: a loose nut adds rattles and cuts off the high frequencies bearings need.",
            "Z (perpendicular to the surface) is the primary, radial measuring direction.",
            "Align the X arrow with the shaft so the axial readings are labelled correctly (setting "
            "<code>m.axial</code>).",
            "Use the device's <i>Level</i> screen to repeat the same orientation every time.",
            "Painted, curved or thin sheet-metal surfaces give poor readings - use the bearing cap or a machined "
            "face."]), 1)
        c.add(row)
        note = QtWidgets.QFrame()
        note.setObjectName("cardSoft")
        nl = QtWidgets.QHBoxLayout(note)
        nl.setContentsMargins(12, 10, 12, 10)
        nl.setSpacing(10)
        b = badge("Safety", "warn")
        nl.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        b.show()
        nl.addWidget(plain("Mount and remove the sensor only while the machine is stopped and secured against restart. "
                           "Keep hands, hair and the microphone cable clear of shafts, belts and couplings. "
                           "MachineMedic is a diagnostic aid, not a machine-protection system.", None, wrap=True), 1)
        c.add(note)
        return c

    def _build_controls(self) -> QtWidgets.QWidget:
        c = Card("Device controls (rotary encoder)")
        c.add(GridTable(["Context", "Rotate", "Click", "Double-click", "Long press"], OLED_INPUT,
                        stretch=(2, 3, 4, 3, 3), bold_first=True))
        c.add(plain("Any input while the screen is dimmed or off only wakes it. Holding the encoder button while "
                    "switching on picks the next display variant if the screen shows garbage (1.44\" TFT: A → B → C → "
                    "D; OLED: SH1106 ↔ SSD1306). On the TFT the main UI is the top half; the bottom half shows the "
                    "Dashboard (the Spectrum while the top shows the Dashboard).", "muted", wrap=True))
        c.add(plain("Status bar: mode (▶ recording, ■ idle, ● capturing), profile number, alarm, external mic "
                    "detected, Bluetooth (filled = connected), USB and battery. The bottom row of the Dashboard shows "
                    "REC or IDLE and one chip per sensor: ACC (ADXL345), IMU, MIC (external mic), PDM (onboard mic). "
                    "Filled = being recorded, outlined = recorded when you press Record, struck through = off, not "
                    "found or (MIC) not detected.", "muted", wrap=True))
        c.body.addStretch(1)
        return c

    def _build_live_screens(self) -> QtWidgets.QWidget:
        c = Card("Device live screens")
        rows = [[str(i), name, text] for i, (name, text) in enumerate(LIVE_SCREENS)]
        c.add(GridTable(["#", "Screen", "Shows"], rows, stretch=(0, 1, 4), wrap_cols=(2,)))
        c.add(plain("Rotate to page through them; switch screens off under Display ▸ Live views (setting group "
                    "\"Views\").", "muted", wrap=True))
        c.body.addStretch(1)
        return c

    def _build_glossary(self) -> QtWidgets.QWidget:
        c = Card("Glossary")
        self.gloss_search = QtWidgets.QLineEdit()
        self.gloss_search.setPlaceholderText("Search the glossary…")
        self.gloss_search.setClearButtonEnabled(True)
        self.gloss_search.setMaximumWidth(360)
        self.gloss_search.setAccessibleName("Search the glossary")
        self.gloss_search.textChanged.connect(self._filter_glossary)
        c.add(self.gloss_search)
        w = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(w)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(8)
        g.setColumnStretch(1, 1)
        self.gloss_items: list[tuple[QtWidgets.QLabel, QtWidgets.QLabel, str]] = []
        for i, (term, text, tags) in enumerate(GLOSSARY):
            t = plain(term, "h3", wrap=True)
            t.setMinimumWidth(120)
            t.setMaximumWidth(190)
            t.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            dd = plain(text, None, wrap=True, selectable=True)
            g.addWidget(t, i, 0)
            g.addWidget(dd, i, 1)
            self.gloss_items.append((t, dd, f"{term} {text} {tags}".lower()))
        c.add(w)
        self.gloss_empty = plain("No glossary entry matches.", "muted")
        self.gloss_empty.hide()
        c.add(self.gloss_empty)
        c.body.addStretch(1)
        return c

    def _filter_glossary(self, *_a) -> int:
        q = self.gloss_search.text().strip().lower()
        words = q.split()
        shown = 0
        for t, dd, hay in self.gloss_items:
            hit = all(w in hay for w in words)
            t.setVisible(hit)
            dd.setVisible(hit)
            shown += hit
        self.gloss_empty.setVisible(shown == 0)
        return shown

    def _build_shortcuts(self) -> QtWidgets.QWidget:
        c = Card("Keyboard shortcuts")
        rows = [["Everywhere", _keys(keys), what] for keys, what in GLOBAL_SHORTCUTS]
        rows += [[where, _keys(keys), what] for where, keys, what in LOCAL_SHORTCUTS]
        c.add(GridTable(["Where", "Keys", "Action"], rows, stretch=(2, 3, 4)))
        self.pages_label = plain("", "muted", wrap=True)
        c.add(self.pages_label)
        c.add(plain("Single-key shortcuts act while the focus is not in a text field.", "muted", wrap=True))
        return c

    def _build_troubleshooting(self) -> QtWidgets.QWidget:
        c = Card("Troubleshooting")
        for i, (q, a) in enumerate(TROUBLE):
            c.body.addWidget(Disclosure(q, a, top_line=i > 0))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(plain("Symptom tables for every part, and what each self-test result means:", "muted",
                            wrap=True), 1)
        row.addWidget(button("Open troubleshooting.md", "sm", on_click=lambda: self.open_doc("docs/troubleshooting.md")))
        c.add(row)
        return c

    def _build_docs(self) -> QtWidgets.QWidget:
        c = Card("Documentation")
        local = self.root_dir is not None
        rows = []
        for title, path, what in DOCS:
            btns = QtWidgets.QWidget()
            bl = QtWidgets.QHBoxLayout(btns)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(6)
            exists = local and os.path.isfile(os.path.join(self.root_dir, path))
            if exists:
                bl.addWidget(button("Open", "sm", tip=f"Open {path} of this checkout",
                                    on_click=lambda p=path: self.open_doc(p)))
            bl.addWidget(button("GitHub", "sm", tip=self._github(path), on_click=lambda p=path: self._open_github(p)))
            bl.addStretch(1)
            rows.append([f"<b>{title}</b>", plain(what, "muted", wrap=True), btns])
        c.add(GridTable(["Document", "Contents", "Open"], rows, stretch=(2, 4, 2)))
        if local:
            txt = f"“Open” shows the files of this checkout ({self.root_dir}) with the program Windows uses for .md files."
        else:
            txt = "No repository checkout found next to the app, so the documents open on GitHub."
        c.add(plain(txt, "muted", wrap=True))
        return c

    def _build_about(self) -> QtWidgets.QWidget:
        c = Card("About MachineMedic")
        c.add(plain("An open-source vibration and acoustic condition monitor for rotating machinery: ADXL345 "
                    "accelerometer on a threaded nut, external and onboard microphones, Arduino Nano 33 BLE Sense, "
                    "1.44\" colour TFT (or OLED) and a rotary encoder, and this Windows app.",
                    None, wrap=True))
        self.fw_label = plain("", None, wrap=True, selectable=True)
        rows = [["Firmware", self.fw_label],
                ["Desktop app", plain(f"MachineMedic Desktop {__version__}", None, selectable=True)],
                ["Qt", plain(f"{QT_LIB} · Qt {QtCore.qVersion()} · Python {platform.python_version()}", None,
                             wrap=True, selectable=True)],
                ["License", "MIT"]]
        c.add(GridTable([], rows, stretch=(1, 3), bold_first=True))
        c.add(plain("Diagnoses are probabilistic aids based on published rules of thumb (ISO 10816/20816, SKF, "
                    "Bruel & Kjaer). Confirm important findings with a second method before major repairs.", "muted",
                    wrap=True))
        return c

    # ------------------------------------------------------------ actions ---
    @staticmethod
    def _github(path: str) -> str:
        return REPO_URL.rstrip("/") + "/blob/main/" + path

    def _open_github(self, path: str) -> None:
        if not open_url(self._github(path)):
            self.toast(f"Could not open {self._github(path)}", "warn")

    def open_doc(self, path: str) -> None:
        """Open a repository document locally when the checkout is there, else on GitHub."""
        full = os.path.join(self.root_dir, path) if self.root_dir else None
        if full and os.path.isfile(full):
            if open_local(full):
                return
            folder = os.path.dirname(full)
            open_local(folder)
            self.toast(f"No program is set to open .md files - opened the folder of {os.path.basename(full)}", "warn")
            return
        self._open_github(path)

    def _update_about(self) -> None:
        d = self.store.device
        hello = (d.hello if d is not None else None) or {}
        if d is not None and d.is_connected and hello.get("fw"):
            self.fw_label.setText(f"{hello['fw']} (protocol {hello.get('proto', '?')})"
                                  + (f" · {hello.get('name')}" if hello.get("name") else ""))
        else:
            self.fw_label.setText("not connected")

    def _update_pages(self) -> None:
        views = getattr(getattr(self.ctx, "window", None), "views", None) or []
        names = []
        for i, v in enumerate(list(views)[:9]):
            t = getattr(v, "title", None)
            if isinstance(t, str) and t:
                names.append(f"{i + 1} {t}")
        self.pages_label.setText(("Pages: " + " · ".join(names)) if names else "")
        self.pages_label.setVisible(bool(names))

    # ---------------------------------------------------------- lifecycle ---
    def on_show(self) -> None:
        self._update_pages()
        self._update_about()

    def on_theme(self) -> None:
        self._icons.refresh()


VIEW = HelpView
