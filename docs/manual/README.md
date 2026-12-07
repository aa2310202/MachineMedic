# The MachineMedic Manual

**[MachineMedic-Manual.pdf](MachineMedic-Manual.pdf)** is the book-style user and technical manual: the device,
the dashboard and the protocol between them, with numbered figures, annotated screenshots and device screens.
It describes firmware 1.4.0 and MachineMedic Desktop 1.4.0.

This folder holds its sources. The PDF is generated; change the sources, not the PDF.

| Path | Contents |
|------|----------|
| `src/*.md` | The chapters and appendices, in Markdown with a few block commands (below) |
| `build.py` | Assembles the chapters, numbers figures and tables, resolves references, prints the PDF |
| `manual.css` | The print style sheet (A4) |
| `fig/*.svg` | Diagrams and plots, drawn by `tools/make_figures.py` |
| `img/desktop/` | Screenshots of the desktop app, made by `tools/make_desktop_shots.py` |
| `img/device/` | Device screens, made by `tools/make_device_screens.py` from the firmware's display snapshots |
| `img/enclosure-*.png` | Renders of the case and cover, made by `tools/make_enclosure.py` from the STL files |
| `tools/` | The generators for all of the above |

## Build the PDF

```
pip install -r docs/manual/requirements.txt
python docs/manual/build.py            # two passes, about a minute
python docs/manual/build.py --draft    # one pass: the contents show 000 as page numbers
```

Needs Microsoft Edge or Google Chrome (their print engine makes the PDF; set `MM_BROWSER` to the executable if it
is not found) and the fonts that ship with Windows 10 and 11: Sitka Text, Bahnschrift, Segoe UI, Cascadia Mono. On
another system the build works with substitute fonts, but the pages will break differently.

## Regenerate the pictures

Only needed when the firmware's screens, the app's pages or a figure change.

| Pictures | Command | Needs |
|----------|---------|-------|
| Diagrams and plots | `python docs/manual/tools/make_figures.py` | matplotlib, numpy, scipy. Every figure is then measured in the browser and its frame is widened where lettering would be cut off |
| Device screens | `firmware\tests\ui_snapshots\build.bat`, then `python docs/manual/tools/make_device_screens.py` | A C++ compiler and the U8g2 library (see `firmware/tests/ui_snapshots/README.md`) |
| Desktop app | `python docs/manual/tools/make_desktop_shots.py` | The desktop app's requirements (`desktop/requirements.txt`); runs offscreen with the simulator |
| Enclosure | `python docs/manual/tools/make_enclosure.py` | numpy-stl |
| Settings appendix | `python docs/manual/tools/make_settings_appendix.py` | Writes `src/b-settings.md` from `desktop/mmdesk/data/fw_schema.json` |

The device screens are frames drawn by the firmware's own UI code, and the app screenshots are the real program
running its simulator, so the manual follows the code. The states the device screens show are scripted in
`firmware/tests/ui_snapshots/snapshots.cpp`; keep them to what the firmware can really show (names, order and
texts of the self-test, wizard prompts, no health or bell in manual analysis). After re-shooting the app, check
the call-out positions in `src/13-*.md` to `src/17-*.md`: they are pixel coordinates in the screenshots
(`img/desktop/<page>.json` lists where the cards and buttons are). The build stops if a call-out lies outside
its picture.

## Writing

A chapter starts with `# Title {#id}`; `##` sections are numbered. Besides ordinary Markdown:

| Block | Purpose |
|-------|---------|
| `::: lead` | The chapter's opening paragraph |
| `::: fig <id> <file> [w=NN] [class=sideways]` | A numbered figure from `fig/`; the body is the caption |
| `::: screens <id> [cols=N]` | Device screens side by side: lines `name \| label`, then `---`, then the caption |
| `::: shot <id> <file> [crop=x,y,w,h] [pad=N] [cut=b] [w=NN]` | A picture with numbered call-outs. Each line is `N x,y text` (a point, marked with a dot), `N x,y,w,h text` (a region, outlined) or `N! x,y,w,h text` (a single control, touched by an arrowhead); then `---`, then the caption. The balloons stand in the white margin on the nearest side; `N@l`, `@r`, `@t`, `@b` choose the side and `N@t1700` also the position along it. Coordinates are pixels of the uncropped picture. `pad` adds a margin in the page colour around a crop, `cut=b` fades the lower edge where the page goes on |
| `::: gallery <id> [cols=N] [widths=a,b]` | Pictures side by side: lines `file \| label` |
| `::: table <id> [widths=..] [class=small]` | A numbered table: caption, blank line, Markdown table |
| `::: note`, `tip`, `caution`, `warning`, `example` | Boxed remarks |
| `::: steps` | A numbered procedure |
| `::: eq <id>` | A numbered equation (inline HTML) |
| `::: kv` | A row of key figures: lines `value \| label` |

Inline: `[[Menu ▸ Item]]` is a menu path, `((text))` is text as shown on the device screen, and `{@id}` is a
reference to a figure, table, section or chapter ("Figure 3.2"). Use `-` as the id for an unnumbered block.

Licence: MIT, like the rest of the repository.
