# OLED screenshots

The same screens on the 1.44" colour TFT, with its second live screen below:
[`../tft/`](../tft/README.md).

Every picture in this folder is rendered from the real firmware UI code by the
host snapshot program in [`firmware/tests/ui_snapshots`](../../../firmware/tests/ui_snapshots/)
(4x scale, 128 x 64 pixels). Regenerate them with `build.bat --docs` /
`build.sh --docs` after changing anything in `src/ui`.

The demo machine is a pump at 1482 RPM with unbalance (4.1 mm/s, ISO zone C),
an early outer-race bearing defect and the external microphone plugged in.

## Live screens (rotate to change, long press = menu)

| | |
|---|---|
| ![Dashboard](live_00_dashboard.png) Dashboard (home) | ![Overview](live_01_overview.png) Overview |
| ![Waveform](live_02_waveform.png) Waveform | ![Spectrum](live_03_spectrum.png) Spectrum with 1X harmonics |
| ![Spectrum cursor](live_03b_spectrum_cursor.png) Spectrum cursor (click) | ![Envelope](live_04_envelope.png) Envelope with bearing markers |
| ![Orders](live_05_orders.png) Orders 0.5X..10X | ![Axes](live_06_axes.png) Axes |
| ![ISO](live_07_iso.png) ISO 10816 gauge | ![Diagnosis](live_08_diagnosis.png) Diagnosis |
| ![Acoustic](live_09_acoustic.png) Acoustic | ![Mic spectrum](live_10_micspec.png) Mic spectrum |
| ![Waterfall](live_11_waterfall.png) Waterfall (run-up) | ![Trend](live_12_trend.png) Session trend |
| ![Environment](live_13_environment.png) Environment | ![Level](live_14_level.png) Bubble level |
| ![System](live_15_system.png) System | ![Alarm](ovl_alarm_banner.png) Alarm banner |
| ![Dashboard idle](live_00b_dashboard_idle.png) Dashboard while idle: IDLE, sensor chips (IMU off, no mic) | ![Recording toast](ovl_record_toast.png) Start recording: the sensors it records |
| ![Dashboard manual](live_00c_dashboard_manual.png) Dashboard in manual analysis (Automatic Diagnostic off): no health, strongest line | ![Diagnosis off](live_08b_diagnosis_off.png) Diagnosis while Automatic Diagnostic is off (reached from Live views) |
| ![Peaks](live_03c_peaks.png) Peaks: the strongest lines with their order | ![Bands](live_05b_bands.png) Bands: six-band method, velocity per band |
| ![Bands peaks](live_05c_bands_peaks.png) Bands, second click set: each band's strongest line | ![Dashboard clipped](live_00d_dashboard_clipped.png) Manual analysis: a clipped capture is flagged on the Dashboard |

## Menus, editors, pages and wizards

| | |
|---|---|
| ![Main menu](menu_main.png) Main menu | ![Machine](menu_machine.png) Machine profile |
| ![Record](menu_record.png) Record page (click the Dashboard) | ![Record while recording](menu_record_rec.png) Record page while recording |
| ![Record, all sensors ready](menu_record_ready.png) Record page with every sensor ready | ![Self-test running](wiz_selftest.png) Self-test: the encoder step |
| ![Enum](edit_enum_iso.png) Option picker | ![Number](edit_number_rpm.png) Number editor |
| ![Text](edit_text_name.png) Name editor | ![Confirm](edit_confirm_factory.png) Confirmation |
| ![Diagnosis list](diag_list.png) Findings | ![Detail](diag_detail.png) Finding detail |
| ![Calibration](wiz_cal_value.png) Calibration wizard | ![Bump test](wiz_bump.png) Bump test |
| ![Self-test](wiz_selftest_done.png) Self-test result | ![About](info_about.png) About |
| ![External mic advanced](menu_sensors_xmic_adv.png) External mic, Advanced (record length) | ![Onboard mic advanced](menu_sensors_pdm_adv.png) Onboard mic, Advanced |
| ![Automatic Diagnostic](menu_autodiag.png) Automatic Diagnostic (off) | ![Automatic Diagnostic running](menu_autodiag_running.png) Automatic Diagnostic running |
| ![Alarms](menu_autodiag_alarms.png) Automatic Diagnostic ▸ Alarms | ![Six bands](menu_analysis_bands.png) Analysis ▸ Six bands (band edges) |

Files starting with `var_` show the same screens in other units
(in/s, m/s2, CPM, orders, deg F); `empty_` shows screens before the first measurement.
