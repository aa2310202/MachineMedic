# The protocol between device and dashboard {#ch-interaction}

::: lead
The device and the dashboard are separate programs on separate computers. What makes them one system is a
small protocol: a set of text commands in one direction and a set of framed messages in the other. This
chapter explains that protocol by following four everyday events: a connection, a measurement, a change of a
setting and a raw stream.
:::

## One protocol, two links {#sec-links}

The device offers two links, and it speaks the same protocol on both ({@fig-protocol-stack}).

::: fig fig-protocol-stack fig/protocol-stack.svg
The layers on each side. Commands travel to the device as text lines; results travel back as text in a
terminal and as binary frames to an application.
:::

::: table tab-links widths=18,41,41
The two links.

| | USB | Bluetooth LE |
|---|---|---|
| **Transport** | A serial port over USB (CDC). Any baud rate except 1,200 works (1,200 restarts the board into its bootloader); 115,200 is the convention | The Nordic UART Service: one characteristic for writing, one for notifications |
| **Speed** | High: carries raw streams of every sensor at full rate | About 6 kB/s of raw data; live values and results arrive without trouble |
| **Devices at once** | One program per port | One connected application |
| **Also offers** | Firmware upload | The standard Battery and Device Information services |
:::

The two links are independent. A terminal on USB and an application on Bluetooth can be connected at the same
time, each with its own mode and its own subscriptions. A setting changed through one link is announced on
the other.

## Commands and frames {#sec-frames}

**To the device**, everything is a line of text: a command word, its arguments, and a newline. An optional
number in front, as in `#7 set m.rpm 2950`, is a request id; the reply carries the same number, so an
application can match replies to requests. The device carries out one command at a time.

**From the device**, there are two modes. Every connection starts in **text mode**, in which replies are
readable lines; this is what makes a plain terminal a usable console. The command `mode bin` switches that
link to **binary mode**, in which everything the device sends is a **frame** ({@fig-frame}).

::: fig fig-frame fig/frame-format.svg
The frame. Two fixed bytes mark its start, a counter lets the receiver notice lost frames, and a checksum
protects the content.
:::

A receiver finds frames by looking for the two start bytes and checking the checksum. A frame that fails the
check is discarded, never repaired and never used. The counter `seq` increases by one with every frame on a
link, so a gap in the numbers means that frames were lost. The desktop application shows both counts in its
status bar.

The eleven frame types fall into three groups.

::: table tab-frame-types widths=16,18,66
The frame types.

| Group | Type | Contents |
|---|---|---|
| **Conversation** | HELLO | Who the device is: firmware, board, sensors, profiles, state of Automatic Diagnostic |
| | JSON | The reply to a command, with `ok` true or false and, on failure, the reason |
| | TEXT | Console text while the link is in binary mode |
| | EVENT | Something happened: a mode changed, a capture started or finished, an alarm, a setting changed elsewhere |
| **Results** | LIVE | A fixed block of 100 bytes with the live values: velocity, zone, speed, levels, battery, mode |
| | FEATURES | Every number of one sensor's analysis: per-axis values, orders, peaks, the six bands, the envelope |
| | DIAG | The diagnosis: findings, health, anomaly. Sent only while Automatic Diagnostic runs |
| **Bulk data** | SPECTRUM | One spectrum, in chunks; each line as a 16-bit value in hundredths of a decibel |
| | WAVEFORM | One time signal, in chunks, scaled to 16 bits |
| | TREND | Records of the trend log, 32 bytes each |
| | RAW | A chunk of streamed samples, with the sensor, the rate and the scale |
:::

Two design choices keep the frames small. Spectra are sent logarithmically, as hundredths of a decibel in
16 bits, which preserves a dynamic range far beyond what the sensors deliver at half the size of
floating-point numbers. And results that are structured and change with firmware versions, such as FEATURES,
travel as JSON text, so that an older application simply ignores fields it does not know.

## A connection {#sec-handshake}

When an application connects, it runs a short opening conversation ({@fig-handshake}).

::: fig fig-handshake fig/handshake.svg
The opening handshake between the dashboard and the device.
:::

Each step has a purpose:

::: steps
1. **`mode bin`.** The application asks for frames. The device answers with HELLO, which tells the
   application everything it must know before it shows anything: the firmware version, which sensors exist,
   the names of the profiles, whether Automatic Diagnostic is running.
2. **`time`.** The application sends the present time. The device has no battery-backed clock, so this is
   what gives the trend log real dates.
3. **`schema`.** The application asks for the settings registry: for each of the 134 settings its key, label,
   group, type, range, options, default and help text. The Settings page and the Measurement setup are built
   from this answer. The dashboard therefore needs no update when a firmware adds a setting.
4. **`get all`.** The present value of every setting.
5. **`sub`.** The application subscribes to the results it wants: a lean set over Bluetooth (the features,
   three spectra and one waveform), every spectrum and waveform over USB. A link in binary mode
   receives LIVE, DIAG and events by default; FEATURES, spectra and waveforms are sent only to links that
   asked for them.
:::

From then on the device sends a LIVE frame at a steady rate, once a second by default, and an EVENT whenever
something changes.

::: note Subscriptions keep Bluetooth usable
A complete set of spectra and waveforms is tens of kilobytes per capture. Over USB that is nothing; over
Bluetooth it would take seconds. Because the application asks for a lean set of results on Bluetooth and for
everything on USB, the slow link carries only what it can deliver in time.
:::

## A measurement {#sec-measure-seq}

{@fig-measure-seq} follows a single measurement from the click to the redrawn page.

::: fig fig-measure-seq fig/measure-sequence.svg
One measurement, end to end. The same sequence runs for every capture of a recording, without the first
two steps.
:::

The sequence shows the division of labour. **The device does all the measuring and all the mathematics.**
The velocity, the zone, the peaks and the bands that the dashboard shows are the device's own results, sent as
numbers; the dashboard does not measure them again. This is why the device's screen and the dashboard always
agree, and why the device is complete without a computer. The dashboard adds presentation: larger plots,
cursors, tables, history. It derives what follows directly from the transmitted data: the velocity and
displacement spectra from the acceleration spectrum, and the labels of the peaks in a plot. Only the Test
Bench, which works on raw samples, does a complete analysis of its own, and it follows the firmware's
conventions so that its numbers agree as well.

Three details are worth knowing.

* **Events bracket the capture.** `capture_start` and `capture_done` let an application show progress. A
  measurement with four averages sends four pairs.
* **Results follow in a fixed order** after each analysis: DIAG if there is one, the subscribed waveforms,
  FEATURES of each sensor, then the subscribed spectra. LIVE is sent after every analysis as well.
* **Manual analysis sends no DIAG.** A client that wants the results of a measurement in manual analysis
  subscribes to `features`.

## A change of a setting {#sec-settings-sync}

A setting can be changed in three places: with the knob, in the dashboard, and in the console. All three reach
the same registry in the firmware ({@fig-settings-sync}).

::: fig fig-settings-sync fig/settings-sync.svg
One registry, three editors. The registry validates every change and announces it to the other link.
:::

Because every change passes through the registry, the rules are the same everywhere: the same ranges, the
same options, the same refusal with a reason when a value is not allowed. The registry also knows which
settings belong to a machine profile, which need a restart, and which are calibration constants that
*Defaults* must not touch.

When a setting changes through one link, the device sends an EVENT named `settings` on the other, with the
keys that changed. An application that receives it reads those keys again. A change made with the knob
is not announced; the dashboard shows it after it reads the settings again (**Reload** on the Settings page).

## A raw stream {#sec-stream-seq}

A raw stream reverses the usual division of labour: the device only measures, and the computer analyses.

::: steps
1. The application sends `stream adxl imu`. The reply lists, for each sensor, the rate at which its samples
   will arrive on this link, which on Bluetooth can be lower than the sensor's own rate.
2. The device leaves its current mode, and the status bar shows the stream symbol.
3. RAW frames arrive, each with a sensor id, a chunk counter of that sensor, the sample rate and the scale
   that turns the 16-bit samples into g or pascal.
4. `stream off`, or leaving the Test Bench, ends the stream, and the device returns to what it was doing.
:::

If a link cannot keep up, the device drops whole chunks; it never delays the sensors. Because each sensor
counts its own chunks, the receiver knows exactly what is missing and where, and the Test Bench shows the
count on the stream's chip.

## Flow control and robustness {#sec-flow}

The firmware never lets communication disturb a measurement. A few rules follow from that, and they explain
behaviour you may notice.

::: table tab-flow widths=34,66
How the device protects its timing.

| Rule | What you see |
|---|---|
| Each link has a transmit buffer that is emptied a little at a time | Large results arrive over a few hundred milliseconds, not in one burst |
| A command is carried out only when its link has room for a complete reply | On Bluetooth, a reply can wait up to about half a second behind a large frame |
| During a capture, at most one bulk frame is queued per loop | Spectra of the previous capture may still be arriving when the next capture has started |
| Stream chunks give way to commands and are dropped when the buffer is full | Gaps in a stream on a slow link; commands always get through |
| A USB host that stops reading has its queue discarded after a quarter of a second | After a frozen application resumes, it resynchronises on the next frame |
:::

## Compatibility {#sec-compat}

The protocol has had one version since the first release, and it grows by addition. New fields are added to
JSON documents and new settings to the registry; existing fields keep their meaning. The rules for both sides
are simple: ignore what you do not know, and treat a missing field as the behaviour of the firmware that did
not have it. An application that connects to firmware older than 1.4.0, for instance, finds no `autodiag` field
in HELLO and concludes, correctly, that this device diagnoses every capture.

The firmware's communication layer is tested against itself: a test program builds the real code for a PC,
feeds it a known measurement, and records the frames it sends. The desktop application and the command line
tool each decode those recorded frames in their own tests. Whatever the device sends, both have been shown
to read.

Appendix C lists every command with its reply, and the file `docs/protocol.md` in the repository gives the
byte layout of every frame.
