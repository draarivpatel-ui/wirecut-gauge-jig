# WireCut Pro

WireCut Pro is a zero-support, print-in-place workshop jig for repeatable breadboard jumper wires and short heat-shrink tube pieces. It combines a graduated cutting rail, a sliding positive-detent length stop, and a clip-on insulation strip gauge in one small print set.

The rail is designed around real electronics-bench work: strip both ends consistently, cut wire to a repeatable length for a 2.54 mm breadboard grid, and cut heat-shrink tubing without measuring every piece by hand.

## What is included

- `cad/wirecut_main_rail.stl` - 135 x 36 x 16 mm graduated cutting rail.
- `cad/wirecut_sliding_stop.stl` - snap-in sliding stop carriage with a dovetail tongue and positive detent tooth.
- `cad/wirecut_strip_gauge.stl` - compact clip-on strip-length end gauge.
- `cad/generate_wirecut.py` - pure Python standard-library parametric generator.
- `cad/dimensions.json` - exact notch coordinates, strip steps, clearances, mesh statistics, and print settings.
- `index.html`, `styles.css`, `app.js` - offline interactive SVG companion, breadboard calculator, heat-shrink selector, and 30-second judge demo.
- `tests/test_suite.py` - binary STL, dimensional, browser, privacy, and repository hygiene tests.

## Geometry

- Main rail: 135 x 36 x 16 mm.
- Flush-cutter datum face: x = 0 mm.
- Indexed stop notches: 10, 15, 20, 25, 30, 40, 50, 60, 75, and 100 mm from the datum face.
- Fine graduation ticks: every 5 mm along the front indexing lane.
- Wire V-channel: 8 mm opening, 4.2 mm deep, intended for 22-14 AWG insulated wire.
- Heat-shrink V-channel: 9 mm opening, 5.0 mm deep, intended for 2-8 mm tubing.
- Sliding dovetail clearance: +0.25 mm per side.
- Detent tooth clearance inside each notch: +0.25 mm per side in x and y.
- Strip-gauge steps: exactly 5.0, 7.0, 10.0, and 12.0 mm from the end datum.
- Strip-gauge clip groove: 4.25 mm wide for a nominal 4.0 mm rib, giving +0.25 mm total clearance.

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
- Orientation: stand on either flat end face; a small brim is optional.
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
2. Press gently along the rail until the detent tooth drops into the notch for the desired length.
3. Put the wire or heat-shrink tube into the matching V-channel with its end against the stop blade.
4. Hold a sharp flush cutter flat against the x = 0 datum face and cut.
5. Use the strip gauge end steps for 5, 7, 10, or 12 mm insulation removal.
6. Open `index.html` locally for the breadboard hole-span calculator and heat-shrink ratio selector.

Practical notes:

- The indexed positions are measured from the cutter datum face to the center of each stop notch.
- The stop can still slide continuously between detents for rough work, but the detent positions are the repeatable references.
- Use a fresh flush cutter and light pressure for square wire ends.
- PETG is recommended if the detent tooth will be snapped in and out often.

## Regenerating and verifying

Run these commands from the project root:

```sh
python3 cad/generate_wirecut.py
python3 -m unittest discover -s tests -v
```

The test suite independently parses the binary STL files, verifies exact byte layout and manifold topology, measures notch and strip-step geometry, checks the +0.25 mm clearances, runs the offline page in real headless Chrome, and scans the project for privacy or online-resource regressions.
