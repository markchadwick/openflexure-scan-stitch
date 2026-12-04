---
name: openflexure-microscope
description: Drive an OpenFlexure microscope over its web API with the openflexure-scan-stitch scripts — survey a slide, full-res tiled and z-stack (focus-stacked) scans, stitching, fibre measurement, specimen ID, and building a results site. Use whenever the user mentions the microscope, a slide/sample on the stage, scanning, stitching or focus stacking.
---

# OpenFlexure microscope: scan, stitch, stack, measure

Code: this repository (openflexure-scan-stitch). Run everything from the repo root with the venv
Python (`.venv/bin/python`; deps in requirements.txt). Set **`OFM_HOST`** to the microscope's
address (default `http://microscope.local:5000`). Outputs go in `out/`, which is gitignored and
gets large; don't delete it. For recipes, numbers and history, read [reference.md](reference.md)
before scanning.

## The hardware assumed

- OpenFlexure server 2.11, LabThings API at `$OFM_HOST/api/v2`.
- Sangaboard stage and Pi camera v2 (IMX219). Preview stream 832×624; full capture 3280×2464.
- 40× objective: nominal **0.0896 µm/px** at full res. Unless a stage micrometer has been
  imaged, call lengths approximate. Z is roughly 0.05 µm per step.
- The user swaps slides by hand. Before scanning, take a snapshot to see what's there.

## Client (`ofm.py`)

```python
from ofm import Microscope, has_content, stain_sharpness, stain_autofocus
m = Microscope()
m.position()                      # {'x','y','z'}
m.move(x=..., y=..., z=...)       # absolute by default
img = m.snapshot()                # 832x624 BGR numpy array from the stream
m.fast_autofocus(dz=2000)         # built-in; can lock onto coverslip dust
z = stain_autofocus(m, z0)        # z sweep scoring stained-content sharpness
m.capture_jpeg()                  # full-res JPEG (capture with temporary=True)
A = m.stage_matrix()              # stage_xy = A @ (row, col), see gotcha 1
m.save_calibration(outdir)        # scanners call this; stitch.py reads it
```

## Gotchas

1. The calibration `image_to_stage_displacement` is in numpy **(row, col)** order:
   `stage_xy = A @ (row, col)`. Image displacement for a stage move is `(Ainv @ dstage)[::-1]` in (x, y).
2. The stored calibration is about 10% off in scale over long moves, and the stage has
   direction-dependent backlash. stitch.py refits the map from image matches.
3. The `ram-capture` action returns HTTP 500 on 2.11; use `capture` (temporary).
4. The illumination has a fixed pattern, so flat-field by the median of blank tiles (stitch.py does this).
5. The built-in autofocus locks onto dust. Use `stain_autofocus` (scan.py arg `stain`) or zstack_scan.py.
6. Thick specimens exceed the depth of field: use zstack_scan.py, then focus_stack.py.
7. For unstained or colourless specimens, run `STITCH_TEXTURE=1` so texture, not stain colour, counts as content.

## Standard pipeline

1. **Survey.** `survey.py OUT.jpg NX NY STEP_X STEP_Y [CX CY]` writes a mosaic plus a `.json`
   sidecar. A frame is about 4930 × 2840 stage steps.
2. **Plan** full-res tiles at about 25% overlap, in snake order, near the specimen only:
   `{"z0": int, "tiles": [[x, y], ...]}`. Z-stack plans add `"step"` and `"margin"`.
3. **Scan.**
   - `scan.py SCANDIR PLAN.json [stain]`
   - or `zstack_scan.py SCANDIR PLAN.json`, then `focus_stack.py SCANDIR FSDIR`.
   - Both scanners are resumable. Run them in the background with a log; 100+ fields take 30 min to 2 h.
4. **Stitch.** `stitch.py SCANDIR_or_FSDIR out/NAME` writes NAME.tif, previews and
   NAME_positions.json. A median residual of 1.5–3 px is good. Then run `seam_check.py`.
5. **Look at the result** at full resolution (crop with pyvips) before claiming anything about it.
6. **Heights.** `blend_height.py FSDIR out/NAME_positions.json out/NAME_height`.

## Results site (`site/`)

- `site/make_tiles.py` builds deep-zoom tiles (pyvips dzsave).
- `site/build_site.py` assembles `out/site` from `site/pages/*.html` templates.
  Placeholders: `__HEAD__ __NAV__ __PAGER__ __TAIL__`.
- `build_share.py` holds the `VIEWERS` text and points of interest for the zoomable pages.
- All pages share the same chrome: a sticky nav bar with Home, a prev/home/next pager, and
  scroll-to-top on arrival. To add an experiment:
  - add it to `PAGES` and `TITLES`
  - add a template or a `VIEWERS` entry
  - add a hub card
