# The knob and the display {#ch-controls}

::: lead
One knob and one small display are the whole user interface of the device. This chapter explains the four
gestures, the layout that every screen shares, and the editors you meet in the menus.
:::

## Four gestures {#sec-gestures}

The knob is a rotary encoder with a push button. Everything the device can do is reached with four gestures
({@fig-gestures}).

::: fig fig-gestures fig/gestures.svg
The four gestures. The traces show the button over one second; for rotation, the two signals of the
encoder over one detent.
:::

What a gesture does depends on where you are. {@tab-gestures} gives the complete picture. Two rules hold
almost everywhere and are worth remembering: **click goes forward, long press goes back.**

::: table tab-gestures class=small widths=17,23,26,15,19
What each gesture does in each context.

| Where | Rotate | Click | Double-click | Long press |
|---|---|---|---|---|
| **Live screen** | Next or previous screen | The screen's own action: next axis or source, a detail page, or the cursor | Idle: measure once. Recording: hold or release the results | Open the main menu |
| **Live screen with cursor** | Spectrum: jump to the next or previous peak. Envelope, Mic spectrum: one column | Next axis or source; the cursor stays | – | End the cursor |
| **Alarm banner** | Dismiss | Acknowledge and dismiss | As a click | Dismiss |
| **Menu** | Move the selection | Open the entry, or run the action | – | Back one level |
| **Option list** | Move through the options | Choose and return | – | Cancel |
| **Number editor** | Change the value; fast turning takes larger steps | Apply | – | Cancel |
| **Text editor** | Scroll the character wheel | Insert the character, or run OK, DEL, < or > | – | Cancel |
| **Confirm box** | Choose Cancel or OK | Carry out the choice | – | Cancel |
| **Information page** | Scroll | Close, or next item | – | Close |
| **Wizard running** | Calibration: adjust the value | Calibration: confirm the step | – | Cancel the task |
| **Wizard result** | Scroll | Close | – | Close |
:::

::: note Waking the screen
To save the battery, the display dims after 30 seconds without input and switches off after three minutes.
The first gesture after that only wakes the screen. It is not carried out, so you never trigger something you
cannot see. While a wizard runs, the screen stays on.
:::

The timing of the gestures can be changed under [[Input]]: the direction of rotation, whether fast turning
accelerates, and how long a long press must be held (300 to 2,000 ms, default 600 ms).

## The layout of a live screen {#sec-layout}

Every live screen has the same frame: a **status bar** across the top and the content below it. The Dashboard
adds a line at the bottom for the recording state. {@fig-dash-anatomy} names the parts.

::: shot fig-dash-anatomy img/device/live_00c_dashboard_manual.png w=78
1@l 4,2,1016,56 **Status bar**: mode, profile, title and the state of the links and the battery.
2@l 8,128,476,146 **Overall velocity** in large digits, the quantity the ISO zones judge.
3@r 520,202,496,80 **ISO zone** as a letter, with its meaning in words.
4@r 948,308 **Acceleration**: RMS value and peak of the main axis.
5@r 800,362 **Crest factor** and **kurtosis**: is the signal smooth or impacting?
6@r 912,428 The **strongest line** of the velocity spectrum, with frequency and amplitude.
7@b 44,452,106,58 **Recording state**: REC, IDLE or BUSY.
8@b 156,452,442,58 One **tag per sensor**: filled while it is being recorded.
9@b 608,452,414,58 **Running speed** and **sound level**.
---
The Dashboard in manual analysis, the home screen of the device.
:::

### The status bar

The top line is the same on every live screen. It tells you at a glance what the device is doing and what it
is connected to.

::: shot fig-statusbar img/device/live_00_dashboard.png crop=0,0,1024,60
1@b! 0,2,34,54 **Mode.** Triangle: recording, waiting for the next capture. Filled square: idle. Blinking disc: a capture is running. Hourglass: a task is busy.
2@b! 54,2,58,54 **Profile**: the active machine profile, 1 to 4.
3@b! 126,2,448,54 **Title**: the name of the screen; on the Dashboard, the name of the profile.
4@b! 594,2,54,54 **Bell**: a warning (steady) or an alarm (blinking). Only while Automatic Diagnostic runs.
5@b! 668,2,48,54 **Microphone**: the external microphone module is detected and switched on.
6@b! 734,2,58,54 **Bluetooth**: outline when ready, filled when an application is connected.
7@b! 808,2,44,54 **Plug**: a USB host is connected. A bolt in this place means the cell is charging.
8@b! 858,2,64,54 **Charge** in per cent. Shows USB when the device runs from USB without a battery.
9@b! 934,2,90,54 **Battery gauge.** Blinks when the cell is low.
---
The status bar, enlarged. Pause bars appear between the title and the bell while the results are held.
:::

### The two halves of the colour display

The TFT is twice as tall as the picture the firmware draws, so it shows two pictures ({@fig-tft-layout}). The
**upper half** is the screen you are working with: any live screen, menu, editor or wizard in this book. The
knob acts on the upper half only. The **lower half** is a second live screen that keeps the essentials in
view: it shows the Dashboard under every other screen, and the Spectrum while the upper half shows the
Dashboard.

::: shot fig-tft-layout img/device/tft_01_spectrum.png w=46
1@r 6,6,1012,494 **Upper half:** the screen the knob controls. Here the Spectrum, in acceleration.
2@r 6,514,1012,60 **Header** of the lower half, with the name of the profile.
3@r 6,582,1012,436 **Lower half:** a second live screen. Here the Dashboard.
---
The colour display with the Spectrum in the upper half.
:::

::: table tab-colours widths=24,76
What the colours on the TFT mean.

| Colour | Meaning |
|---|---|
| Green, lime, orange, red | ISO zones A, B, C and D. Also the health score: green from 80, yellow from 60, orange from 40, red below. |
| Grey, yellow, orange, red | Severity of a finding: INFO, WATCH, WARNING, ALARM. |
| Red tags | **REC** and the sensors being recorded. |
| Cyan | Spectra and bars. |
| Amber | The strongest peak, the largest band, the selected menu row. |
| Blue | Menu titles. |
:::

## Menus {#sec-menus-how}

A long press on any live screen opens the **main menu**. A menu is a list; the selected row is highlighted,
and a line at the bottom explains it ({@fig-menu-anatomy}).

::: shot fig-menu-anatomy img/device/menu_machine.png w=62
1@l 6,2,690,58 **Title** of the menu; here it carries the active profile.
2@r 846,2,172,58 **Position** in the list: row 1 of 15.
3@l 4,80,1016,70 The **selected row**. A row shows its name on the left and its present value on the right.
4@r 508,366,510,66 A value that does not fit is shortened with two dots.
5@l 4,452,1016,58 The **help line** explains the selected row and scrolls if it is long.
---
A menu. Rotate to move, click to open, long press to go back.
:::

A click on a row does one of four things, depending on the row:

* it opens a **submenu** (rows that end in a small triangle);
* it opens an **editor** for the value of the row;
* it switches an on/off setting directly;
* it carries out an **action**, such as *Start recording* or *Self-test*.

Menus that contain rarely needed settings end with a row called **Advanced**, which opens a second list. This
keeps the everyday menus short.

::: note When settings are saved
A change takes effect at once and is written to permanent memory three seconds after your last change, but
never in the middle of a capture. [[System ▸ Save now]] writes immediately. A few settings need a restart;
the device then says ((Saved - reboot to apply)).
:::

## Editors {#sec-editors}

Five kinds of editor cover every setting ({@fig-editors}).

::: screens fig-editors cols=3
edit_enum_iso | Option list
edit_number_rpm | Number editor
edit_text_name | Text editor
edit_profile | Profile list
edit_confirm_factory | Confirm box
ovl_toast | A message (toast)
---
The editors and a message. In every editor a click applies and a long press cancels.
:::

**Option list.** Rotate to the option you want and click. The option in force is marked.

**Number editor.** Rotate to change the value. Turning quickly takes larger steps, and the value never leaves
its permitted range, which the scale under the number shows. Values with a unit are shown and entered in the
unit you chose under [[Units]].

**Text editor.** Names are entered with a character wheel. Rotate to a character and click to insert it. The
wheel also contains four commands: **OK** applies the text, **DEL** deletes the character before the cursor,
and **<** and **>** move the cursor.

**Confirm box.** Actions that cannot be undone ask first. *Cancel* is always the default, so a careless click
does nothing.

**Messages.** A short message in the middle of the screen, a *toast*, confirms an action or explains why it
could not be carried out, for example ((Settings saved)) or ((Cannot measure now)).

## Finding your way {#sec-navigation}

{@fig-navigation} puts the pieces together. The live screens form a ring that you travel by turning the knob.
A long press leaves the ring for the menus; further long presses bring you back.

::: fig fig-navigation fig/navigation.svg
The navigation of the device. Screens you never use can be removed from the ring under
[[Display ▸ Live views]].
:::
