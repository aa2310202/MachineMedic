# Glossary {#app-glossary}

::: lead
The terms of vibration analysis and of this instrument, in the sense in which this book uses them.
:::

::: raw
<div class="glossary">
<div><dt>1X, 2X, 3.59X</dt><dd>Orders: multiples of the running speed. 1X is the running speed itself.</dd></div>
<div><dt>A-weighting</dt><dd>A frequency weighting of sound that follows the sensitivity of the ear. Levels measured with it are in dB(A).</dd></div>
<div><dt>Acceleration</dt><dd>The quantity an accelerometer measures, here in g (1 g = 9.80665 m/s²). Emphasises high frequencies and impacts.</dd></div>
<div><dt>Anomaly score</dt><dd>How far a capture deviates from the learned baseline, in units of the baseline's own scatter. About 1 is normal; the default warning is at 3.</dd></div>
<div><dt>Automatic Diagnostic</dt><dd>The optional rule engine that names faults, scores health and raises alarms. Off unless started.</dd></div>
<div><dt>Axial, radial</dt><dd>Along the shaft; perpendicular to the shaft.</dd></div>
<div><dt>Bandwidth</dt><dd>The highest frequency a measurement shows: 0.45 times the sample rate for the accelerometers.</dd></div>
<div><dt>Baseline</dt><dd>The stored fingerprint of a machine in good condition, one per profile.</dd></div>
<div><dt>Bin, line</dt><dd>One value of a spectrum. Lines are spaced by the resolution.</dd></div>
<div><dt>BPFO, BPFI, BSF, FTF</dt><dd>The defect frequencies of a rolling bearing: ball pass outer race, ball pass inner race, ball spin, and cage (fundamental train).</dd></div>
<div><dt>Bump test</dt><dd>Tapping the stopped structure to find its natural frequencies.</dd></div>
<div><dt>Capture</dt><dd>One record of samples from each sensor, taken together and analysed as a unit.</dd></div>
<div><dt>Confidence</dt><dd>Of a finding: how well the evidence fits the rule for that fault, 0 to 100 %. Of the running speed: how sure the automatic search is, 0 to 1.</dd></div>
<div><dt>CPM</dt><dd>Cycles per minute: frequency in the unit of rotational speed. 60 CPM = 1 Hz.</dd></div>
<div><dt>Crest factor</dt><dd>Peak divided by RMS. About 3 for smooth vibration, above 6 for impacts.</dd></div>
<div><dt>dB SPL</dt><dd>Sound pressure level in decibels relative to 20 µPa.</dd></div>
<div><dt>Detent</dt><dd>One click of the knob.</dd></div>
<div><dt>Displacement</dt><dd>The distance a vibrating surface travels, here in µm peak-to-peak. Emphasises low frequencies.</dd></div>
<div><dt>ENBW</dt><dd>Equivalent noise bandwidth: the constant of a window that turns a sum of squared spectrum lines into a band value. 1.5 for Hann.</dd></div>
<div><dt>Envelope spectrum</dt><dd>The spectrum of the outline of a band-pass-filtered signal. Shows how often impacts repeat.</dd></div>
<div><dt>FFT</dt><dd>Fast Fourier transform: the computation that turns a time signal into a spectrum.</dd></div>
<div><dt>Finding</dt><dd>A fault reported by Automatic Diagnostic, with a confidence and a severity.</dd></div>
<div><dt>Frame</dt><dd>One message from the device in binary mode: start bytes, type, counter, length, payload, checksum.</dd></div>
<div><dt>Harmonic</dt><dd>A whole-number multiple of a frequency.</dd></div>
<div><dt>Health score</dt><dd>A summary of findings, velocity and thresholds as one number from 0 to 100, for trending.</dd></div>
<div><dt>Hold</dt><dd>Freezing the results on screen while the captures go on.</dd></div>
<div><dt>ISO zone</dt><dd>The class A, B, C or D into which the overall velocity falls for a given machine class.</dd></div>
<div><dt>Kurtosis</dt><dd>A statistic of the shape of a signal. 3 for random vibration; above 4 means impacts.</dd></div>
<div><dt>Line frequency</dt><dd>The frequency of the mains supply, 50 or 60 Hz. Electrical vibration appears at twice this value.</dd></div>
<div><dt>Live screen</dt><dd>One of the eighteen screens of the device that show measurements.</dd></div>
<div><dt>Manual analysis</dt><dd>The default way of working: the device measures and shows numbers; you judge.</dd></div>
<div><dt>Measuring point</dt><dd>The place on a machine where the sensor is mounted, usually a bearing housing.</dd></div>
<div><dt>Natural frequency</dt><dd>A frequency at which a structure vibrates readily when excited.</dd></div>
<div><dt>NDE, DE</dt><dd>Non-drive end and drive end of a machine: the ends away from and at the coupling.</dd></div>
<div><dt>Order</dt><dd>A frequency expressed as a multiple of the running speed.</dd></div>
<div><dt>Overall velocity</dt><dd>The RMS vibration velocity over the velocity band, 10 to 1,000 Hz by default. The quantity the ISO zones judge.</dd></div>
<div><dt>Peak</dt><dd>In a time signal, the largest excursion. In a spectrum, a line that stands above its surroundings.</dd></div>
<div><dt>Profile</dt><dd>The device's description of one machine: its settings, bearing, thresholds, baseline and bump-test result. There are four.</dd></div>
<div><dt>Recording</dt><dd>The mode in which captures follow each other continuously.</dd></div>
<div><dt>Resolution</dt><dd>The spacing of the lines of a spectrum: the sample rate divided by the number of samples.</dd></div>
<div><dt>Resonance</dt><dd>The amplification that occurs when a machine frequency coincides with a natural frequency.</dd></div>
<div><dt>RMS</dt><dd>Root mean square: the effective value of a signal, the one that corresponds to its energy.</dd></div>
<div><dt>Running speed</dt><dd>The frequency of rotation of the shaft; 1X.</dd></div>
<div><dt>Sample rate</dt><dd>How many samples per second a sensor delivers.</dd></div>
<div><dt>Severity</dt><dd>How much a finding matters now: INFO, WATCH, WARNING or ALARM.</dd></div>
<div><dt>Sideband</dt><dd>A line beside a stronger line, at a fixed spacing. A sign that the stronger line is modulated.</dd></div>
<div><dt>Six bands</dt><dd>The velocity spectrum cut into six bands at fixed orders, each summarised by one RMS value.</dd></div>
<div><dt>Spectrum</dt><dd>The strength of a signal as a function of frequency.</dd></div>
<div><dt>Sub-synchronous</dt><dd>Below the running speed.</dd></div>
<div><dt>Toast</dt><dd>A short message that appears over the screen and disappears by itself.</dd></div>
<div><dt>Velocity</dt><dd>The speed of a vibrating surface, here in mm/s RMS. The general-purpose measure of machine vibration.</dd></div>
<div><dt>Window</dt><dd>A weighting that fades a record in and out before the FFT, to prevent leakage between spectrum lines.</dd></div>
</div>
:::
