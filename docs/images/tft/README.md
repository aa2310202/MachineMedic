# 1.44" colour TFT screenshots

Every picture in this folder is read back from a simulated ST7735S controller
that receives exactly the SPI bytes the firmware sends. The host snapshot
program in [`firmware/tests/ui_snapshots`](../../../firmware/tests/ui_snapshots/)
writes them (`ui_snapshots <dir> --tft`, 128 × 128 pixels shown at 3x).
Regenerate them with `build.bat --docs` / `build.sh --docs` after changing
anything in `src/ui` or `drivers/Display.cpp`.

The top half is the main UI, the same as on the 1.3" OLED
([`../oled/`](../oled/README.md)). The bottom half is a second live screen: the
Dashboard, or the Spectrum while the top half shows the Dashboard. The demo
machine is the OLED pictures' pump at 1482 RPM with unbalance, recording with
all four sensors.

| | |
|---|---|
| ![Dashboard + Spectrum](tft_00_dashboard.png) Dashboard, Spectrum below | ![Spectrum + Dashboard](tft_01_spectrum.png) Spectrum, Dashboard below |
| ![Overview](tft_02_overview.png) Overview: ISO bar in the zone colour | ![Diagnosis](tft_03_diagnosis.png) Diagnosis: severity colours |
| ![Acoustic](tft_04_acoustic.png) Acoustic | ![Waveform](tft_05_waveform.png) Waveform |
| ![Record](tft_06_record.png) Record page | ![Main menu](tft_07_menu.png) Main menu |
| ![Alarm](tft_08_alarm.png) Alarm banner | ![Splash](tft_boot_splash.png) Boot splash |
| ![Dashboard manual](tft_09_dashboard_manual.png) Dashboard in manual analysis (Automatic Diagnostic off) | ![Bands](tft_10_bands.png) Bands: the largest band amber |
| ![Peaks](tft_11_peaks.png) Peaks: the strongest line amber | |
