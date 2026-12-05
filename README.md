# WireCut Pro

WireCut Pro is a zero-support three-part workshop jig concept for repeatable breadboard jumper wires and short heat-shrink tube pieces. It combines a graduated cutting rail, a sliding positive-index length stop, and a handheld insulation strip gauge in one small print set.

The rail is designed around real electronics-bench work: strip both ends consistently, cut wire to a repeatable length for a 2.54 mm breadboard grid, and cut heat-shrink tubing without measuring every piece by hand.

## What is included

- `cad/wirecut_main_rail.stl` - 135 x 36 x 16 mm graduated cutting rail.
- `cad/wirecut_sliding_stop.stl` - sliding stop carriage with a dovetail tongue, positive indexing tooth, and zero-offset channel stop fingers.
- `cad/wirecut_strip_gauge.stl` - compact handheld strip-length end gauge.
- `cad/generate_wirecut.py` - pure Python standard-library parametric generator.
- `cad/dimensions.json` - exact notch coordinates, strip steps, clearances, mesh statistics, and print settings.
- `index.html`, `styles.css`, `app.js` - offline interactive SVG companion, breadboard calculator, heat-shrink selector, and 30-second judge demo.
- `tests/test_suite.py` - binary STL, dimensional, offline-contract, privacy, and repository hygiene tests.

## Geometry

- Main rail: 135 x 36 x 16 mm.
- Flush-cutter datum face: x = 0 mm.
- Indexed stop notches: 10, 15, 20, 25, 30, 40, 50, 60, 75, and 100 mm from the datum face.
- Fine graduation ticks: every 5 mm as triangular engraved grooves on the front face, sized 1.6 mm wide in x with a 0.8 mm depth.
- Wire V-channel: 8 mm opening, 4.2 mm deep, intended for ordinary 18-26 AWG insulated hookup wire.
- Heat-shrink V-channel: 9 mm opening, 5.0 mm deep, intended for 2-8 mm tubing.
- Sliding dovetail opening clearance: +0.25 mm per side, with a narrowed captive head that allows controlled lift-and-set travel.
- Detent tooth clearance inside each notch: +0.25 mm per side in x and y; the seated tip reaches 1.00 mm into the 2.00 mm deep notch and keeps 1.00 mm of floor clearance.
- Strip-gauge steps: exactly 5.0, 7.0, 10.0, and 12.0 mm from the end datum.
- Stop measuring face: exactly aligned with the detent center, so each indexed notch center is the actual cut length from the x = 0 cutter datum.
- The minimum continuous rail land is 2.0 mm at the governing channel and dovetail sections; the smallest solid stop finger is 1.65 mm wide.

## Printing

Main rail:

- Material: PETG or PLA.
- Orientation: flat bottom on the build plate.
- Layer height: 0.20 mm.
- Wall loops: 4.
- Top shell layers: 5.
- Bottom shell layers: 4.
- Infill: 35 percent.
- Supports: none.

Sliding stop:

- Material: PETG preferred for the detent tooth.
- Orientation: the committed sliding-stop STL and the packaged 3MF are inverted onto the broad flat top face; a small brim is optional.
- Layer height: 0.20 mm.
- Wall loops: 4.
- Infill: 35 percent.
- Supports: none.

Strip gauge:

- Material: PETG or PLA.
- Orientation: flat back face on the build plate.
- Layer height: 0.20 mm.
- Wall loops: 4.
- Infill: 35 percent.
- Supports: none.

## Using the jig

1. Slide the stop carriage into the rear dovetail rail from either end of the main rail.
2. Lift the carriage slightly to move along the rail, align the tooth with the notch for the desired length, and lower it fully.
3. Put the wire or heat-shrink tube into the matching V-channel with its end against the measuring face at the leading edge of the stop fingers.
4. Hold a sharp flush cutter flat against the x = 0 datum face and cut.
5. Use the strip gauge end steps for 5, 7, 10, or 12 mm insulation removal.
6. Open `index.html` locally for the breadboard hole-span calculator and heat-shrink ratio selector.

Practical notes:

- The indexed positions are measured from the cutter datum face to the zero-offset stop measuring face; because that face and the detent center are both at x = 15 mm in the carriage, the nominal index and cut length match exactly.
- The CAD verifies exact geometric seating and 1.545 mm of ideal lift travel; a 1.20 mm lift clears the rail by 0.20 mm. Sliding force, wear, and tactile feel remain unvalidated until the required physical print test, so no click action is claimed.
- Use a fresh flush cutter and light pressure for square wire ends.
- PETG is recommended for the small stop carriage and its indexing tooth.

## Regenerating and verifying

Run these commands from the project root:

```sh
python3 cad/generate_wirecut.py
python3 -m unittest discover -s tests -v
```

The test suite independently parses the binary STL files, verifies exact byte layout and manifold topology, measures notch and strip-step geometry, checks the +0.25 mm dovetail opening clearance, verifies assembled detent engagement, lift-and-set clearance, channel finger reach, and exact zero-offset cut lengths, checks the offline page source contract without launching a browser, verifies plate overhang angles, and scans the project for privacy or online-resource regressions.
