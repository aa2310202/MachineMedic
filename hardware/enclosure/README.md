# MachineMedic enclosure

A 3D-printed box with a screw-on cover that holds the electronics and screws
onto the machine through a captive nut in its floor. The cover has a window for
the display. The CAD files in this folder are the originals and must not be
edited here; change `Case.SLDPRT` / `Cover.SLDPRT` and re-export.

| File | What it is |
|------|------------|
| `Case V4.STL` | **Latest case — print this one.** 55 mm high. |
| `Cover V5.STL` | **Latest cover — print this one.** 5 mm thick, with the display window. |
| `Case V3.STL`, `Case V2.STL` | Earlier cases, 50 mm high (kept for reference). |
| `Case.STL` | First version (plain box, no wall openings). |
| `Cover V2.STL` … `Cover V4.STL`, `Cover.STL` | Earlier covers (kept for reference). |
| `Case.SLDPRT`, `Cover.SLDPRT` | SolidWorks sources. They were saved together with the V4 and V5 exports, so they should match them. |
| `case-*-iso.png`, `case-*-top.png`, `case-*-front.png` | Renders of case V1 to V3 (see below). |

All cases and covers have the same footprint:

* **70.9 × 70.9 mm** measured over the four corner posts (the walls themselves are about 64 × 64 mm),
* case V4 **55.0 mm** high (V1 to V3: 50.0 mm); the cover adds **5.0 mm**,
* walls about 2.5–3 mm, floor 3 mm, inside about 59 × 59 mm.

Units are millimetres. The axes are the SolidWorks export frame: Y is up, and
"front" means the +Z face. The dimensions in this file were measured from the
STL meshes, so treat them as ±0.1 mm and check them in `Case.SLDPRT` before
you design parts that mate with them.

## Renders

The renders come from the STL files themselves. Far surfaces are tinted
warmer, so you can see an opening in a wall because the inside of the case
shows through it.

| Case V4 with cover V5 | Case V4, inside | Case V4, underside |
|---|---|---|
| ![Case V4 and cover V5](../../docs/manual/img/enclosure-exploded.png) | ![Case V4 inside](../../docs/manual/img/enclosure-inside.png) | ![Case V4 underside](../../docs/manual/img/enclosure-underside.png) |

These three pictures are drawn by `docs/manual/tools/make_enclosure.py` for the
manual. The earlier versions:

| | isometric | top (open side) | front (+Z face) |
|---|---|---|---|
| V3 | ![V3 iso](case-v3-iso.png) | ![V3 top](case-v3-top.png) | ![V3 front](case-v3-front.png) |
| V2 | ![V2 iso](case-v2-iso.png) | ![V2 top](case-v2-top.png) | ![V2 front](case-v2-front.png) |
| V1 | ![V1 iso](case-iso.png) | ![V1 top](case-top.png) | ![V1 front](case-front.png) |

## What is in case V4

These features show in the renders and in the mesh. The CAD does not say which
part each opening is for, so check each one against **your** parts before you
rely on it.

**Front wall (+Z face).** One through-hole near the bottom: 7.2 mm wide and
8.2 mm high (a Ø 7.2 mm hole drawn out 1 mm upwards), centred 20.0 mm from the
left edge and 15.5 mm above the bottom.

For comparison, a KY-040 bushing is M7, and a grommet for the mic module's
leads fits a Ø 5–7 mm hole.

**Back wall (−Z face).** Two rectangular cut-outs (positions are given in the
model's X, so they are mirrored when you look at the back):

* About 6 × 13 mm with 1 mm corner radii, at X 7.5–13.5 mm, 5–18 mm above the bottom.
* About 8.5 × 14 mm, at X ≈ 54.5–63 mm, ≈ 4.5–19 mm above the bottom.

Compare them with the TP4056 USB-C receptacle (≈ 9 × 3.2 mm), the Nano's micro-USB
plug and its overmould, and the slide switch actuator.

**Side walls (±X).** No openings.

**Corner posts.** Four full-height posts, Ø 7 mm, each with a Ø 4.5 mm hole
from the top, 11 mm deep. That size suits M3 heat-set inserts; the cover
screws onto them (see below and [`../README.md`](../README.md), section 7.1).

**Floor.**

* A central round boss, Ø 11 mm, that rises to 14 mm above the underside (11 mm
  above the inside floor). It has a Ø 4.5 mm blind hole, 6 mm deep, from the top.
* Underneath, directly below the boss, a **hexagonal pocket 8.3 mm across flats
  and 6 mm deep**. It is a snug fit for an **M5 hex nut** (8 mm across flats).
  2 mm of plastic separates the pocket from the boss hole.
* Four raised pads with holes near the corners, about 5 mm above the floor.

Smaller ribs and blocks on the inside of the back and left walls can be seen in
the renders. Their purpose is not documented.

**Changes from V3 to V4.** The case is 5 mm taller (55 mm instead of 50 mm).
The front wall keeps one opening: the Ø 5.0 mm hole of V3 (49.0 mm from the left
edge, 7.0 mm above the bottom) is gone, and the Ø 7.2 mm hole is drawn out to
8.2 mm high. The back-wall cut-outs are unchanged.

**Changes from V2 to V3.** Both front holes moved 4 mm towards the left edge,
and the Ø 7.2 mm hole moved up from 12 to 15 mm. V2 also had a long narrow
slot/rib on the floor near the back wall, which V3 removes. V1 has no wall
openings, no corner pads and an inner ledge near the top rim. It has the same
central boss and the same hexagonal pocket.

## The cover (V5)

A flat plate with the footprint of the case, **5.0 mm** thick, with a rounded
edge.

* **Display window.** A rectangular opening of **35 × 33 mm**, centred across
  the width and shifted 9.8 mm from the centre of the cover towards the front
  wall. Check it against the glass and the board of **your** display module
  (1.44" TFT or 1.3" OLED) before you print.
* **Screw holes.** Four Ø 3.5 mm holes over the corner posts, for M3 screws
  into the heat-set inserts.
* There is no opening for the encoder in the cover: the front wall's hole can
  take its M7 bushing.

Earlier covers differ in the window: cover V4, for example, has a stepped
window, 37 × 30 mm widening to 44 × 30.5 mm.

## How the case is meant to work with the sensor

The vibration path should be **machine → stud → nut → plastic → ADXL345**, and
as short and stiff as you can make it:

1. **Fit the nut.** Press an M5 nut, or a nut to suit your machine's stud, into
   the hexagonal pocket and bond it with epoxy so it cannot rattle.
2. **Mount the sensor on the central boss.** Mount the KS0012 so the ADXL345
   chip sits over the nut axis. This makes its **Z axis go through the nut**
   (perpendicular to the mounting face). One option is an M3 heat-set insert in
   the boss's Ø 4.5 mm hole, with the module bolted through its mounting hole and
   then bonded flat with a thin layer of epoxy. Don't use foam tape or hot glue:
   they damp exactly what you want to measure.
3. **Mark the X arrow.** Mark the module's printed X arrow on the outside of the
   case. Screw the case on so that X points **along the shaft**. Y is then the
   second radial direction.
4. **Keep the cable off the sensor.** Strain-relieve the 4-wire cable to the
   KS0012 inside the case so it does not pull on or load the module.

Plastic is not a perfect mechanical path. Above a few hundred hertz the case and
the plastic resonate, and that shows up in the spectrum. The bump test
(**Tools ▸ Bump test**) finds those resonances. The firmware's
resonance check uses them.

## Printing

| Setting | Recommendation |
|---------|----------------|
| Material | **PETG** (preferred: tough, takes ~70 °C near motors) or **ABS / ASA** (enclosure printer, brim). Avoid PLA near warm machines: it creeps and softens around 55 °C. |
| Orientation | Case as modelled: floor on the bed, open side up. Cover flat on the bed. No supports are needed. The wall hole is small and the back cut-outs bridge ≤ 9 mm. |
| Layer height | 0.2 mm |
| Perimeters | **3 or more** (4–6 around the central boss helps stiffness) |
| Infill | **30–40 %**, gyroid or cubic. Add a 100 % infill modifier around the central boss and the floor if your slicer supports it. |
| Top / bottom | 5 layers |
| After printing | Clean the hex pocket so the nut seats flat. Install heat-set inserts with the iron at the material's recommended temperature. |

## Fitting the electronics

* **Lay out the parts before you fit anything.** Put the electronics on the
  bench in their final layout and run the bring-up tests in `docs/bring-up.md`
  first. Only then fit them into the case.
* **Antenna end.** Keep the Nano's antenna end (the end opposite the USB
  connector) away from the battery and any metal. BLE range drops a lot when
  the antenna sits against the cell.
* **Battery.** Pad the Li-ion cell, and keep it away from screw tips and sharp
  edges. Never squeeze it.
* **Onboard mic.** If you want to use it, leave the Nano's onboard PDM mic port
  free.

See `../README.md` for the wiring and the test procedure.
