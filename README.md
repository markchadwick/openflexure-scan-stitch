# openflexure-scan-stitch

**Whole-slide scanning, stitching, focus stacking and measurement for the
[OpenFlexure Microscope](https://openflexure.org/), driven over its web API.**

<p align="center">
  <img src="docs/images/ant.jpg" width="640" alt="A cleared ant stitched from 176 microscope fields">
  <br><sub>A 2.4 mm ant: 176 fields at 40×, stitched into one 660-megapixel image (shown downsized).</sub>
</p>

A low-cost, 3D-printed microscope with a Raspberry Pi camera can see a field about 0.3 mm
wide at 40×. These scripts turn it into a slide scanner:

- **Survey** a slide with fast preview frames to find the specimen.
- **Scan** it field by field at full resolution, focusing each field and
  capturing a focus stack where the specimen is thick.
- **Stitch** hundreds of fields into one seamless, zoomable image.
- **Measure** what's in it.

Everything talks to the stock OpenFlexure server (v2, LabThings API) over the network, so no
firmware changes are needed.

**[See the results: our microscope journey →](https://claude.ai/artifact/6LEAafwHTzZ7MYzss4k98y)**
(zoomable ant, measured hair, 3D peacock feather, a mystery leg identified).

## What it has done so far

| | Specimen | How | Result |
|---|---|---|---|
| <img src="docs/images/ant_detail.jpg" width="160"> | **Ant** | 176 fields, autofocus per field, 27 min | 24,896 × 26,424 px image; zoom from the whole ant to single cuticle cells |
| <img src="docs/images/hair_overlay.jpg" width="160"> | **Sheep hair** | 209 fields, stain-aware autofocus | 46 strands traced and measured: median diameter 18.9 µm, 23.6 mm of hair in total |
| <img src="docs/images/feather_depth.jpg" width="160"> | **Peacock feather** | 16 fields × up to 15 focus slices | All-in-focus image plus a 3D height map (516k points) of the barbules |
| <img src="docs/images/leg.jpg" width="160"> | **Mystery specimen** | 108 fields, 747 images, 1 h 48 min | Focus-stacked composite; identified as an insect leg, most likely a fly's |

<p align="center">
  <img src="docs/images/feather_stack_compare.jpg" width="820" alt="Single focus slice vs focus-stacked composite">
  <br><sub>Peacock barbules: one focus slice (left) vs the focus-stacked composite (right).</sub>
</p>

## Why not just use the built-in scan?

We started with the obvious approach and hit these problems, each fixed in the code:

- **Phase-correlation stitching failed** on sparse specimens, leaving seams about 250 px out.
  `stitch.py` matches high-pass texture by NCC instead:
  - It weights every match by the shape of its correlation peak, which says how firmly that
    match pins down each direction.
  - It drops outliers by Mahalanobis distance, then solves all field positions together by
    least squares.
  - On the ant, seam agreement went from 0.07 to 0.34 NCC, with a 3.2 px median residual.
- **The stage calibration is about 10% off** over long moves, and the stage has direction-dependent
  backlash. The stitcher refits the stage-to-pixel map from the image matches, so it never trusts
  raw positions.
- **Autofocus locks onto dust** on the coverslip. `stain_autofocus` sweeps z and scores sharpness
  only in stained (coloured) pixels.
- **Thick specimens don't fit the depth of field.** `zstack_scan.py` sweeps each field to find its
  in-focus band, then captures slices across it, always approaching from below to cancel backlash.
  `focus_stack.py` then:
  - aligns the slices to each other, because the focus drive shifts the image slightly
  - scores each pixel's sharpness with a Laplacian measure
  - fits a parabola through the scores for sub-slice depth
  - outputs an all-in-focus image and a height map
- **The lamp lights the field unevenly**, in a fixed pattern. Every field is flat-fielded by the median
  of the empty fields before matching, or the pattern dominates registration.
- **Half-maximum widths under-read fibre diameters** by about 13%: a translucent round fibre's
  absorbance profile is a chord-length curve, not a box. `cylfit.py` fits a blurred-cylinder model
  instead.

### The calibration gotcha

The camera-stage mapping stored by the OpenFlexure server (`image_to_stage_displacement`) is in
numpy **(row, col)** order: `stage_xy = A @ (row, col)`. Reading it as (x, y) gives a scrambled
mosaic and tile plans with no vertical overlap.

## Setup

```bash
git clone https://github.com/markchadwick/openflexure-scan-stitch
cd openflexure-scan-stitch
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # pyvips needs libvips
export OFM_HOST=http://microscope.local:5000                          # your microscope
```

Your microscope needs the camera-stage mapping calibrated: run it once from OpenFlexure Connect.
Tested with server 2.11, a Sangaboard stage, the Pi camera v2 (IMX219) and a 40× objective
(0.0896 µm per full-resolution pixel, nominal).

## Workflow

**1. Survey: find the specimen.**

```bash
.venv/bin/python survey.py out/survey.jpg 11 15 4000 2800        # NX NY STEP_X STEP_Y [CX CY]
```

This snaps a grid of preview frames, places them using the calibration, and writes a mosaic plus a
`.json` sidecar. Look at it to see where the specimen is.

**2. Plan the tiles.** A plan is a JSON list of stage positions in snake order:

```json
{"z0": -298650, "tiles": [[0, 7500], [-3000, 7500], ...]}
```

Space the tiles for about 25% overlap: we used 3000 × 2067 stage steps, against a field of about
4930 × 2840. Keep only fields near the specimen; the leg scan used 108 fields instead of 165.

**3. Scan.**

```bash
.venv/bin/python scan.py out/scan PLAN.json stain                 # flat specimen; 'stain' = dust-proof AF
.venv/bin/python zstack_scan.py out/zscan PLAN.json               # thick specimen; plan adds "step", "margin"
.venv/bin/python focus_stack.py out/zscan out/zstacked
```

Both scanners are resumable: rerun to continue after an interruption. Each saves the calibration
next to its tiles, so stitching works offline.

**4. Stitch.**

```bash
.venv/bin/python stitch.py out/scan out/specimen                  # STITCH_TEXTURE=1 for unstained specimens
.venv/bin/python seam_check.py out/scan out/specimen_positions.json
```

The output is `specimen.tif` (a pyramidal BigTIFF), preview JPEGs, and the solved tile
positions. The stitcher prints match residuals: 1.5 to 3 px median is good.

**5. Go further.**

- Height map for z-stacks: `blend_height.py out/zstacked out/specimen_positions.json out/height`.
- Fibre measurement:
  1. `trace_fibres.py` finds Hessian-ridge centrelines.
  2. `review_crops.py` renders gridded crops; place waypoints by eye in a strands JSON.
  3. `build_strands.py` routes each strand along the ridges and measures it with `cylfit.py`.
  4. `qa_strands.py` checks for stained areas no strand explains.
  5. `build_report.py` builds the report assets.
- Deep zoom for the web: `site/make_tiles.py` uses pyvips `dzsave` to make tiles for
  [OpenSeadragon](https://openseadragon.github.io/).

## Files

| File | What it does |
|---|---|
| `ofm.py` | API client: stage moves, snapshots, captures, calibration, stain-aware autofocus |
| `survey.py` | Preview-grid survey into a low-res mosaic |
| `scan.py` | Resumable full-res tiled scan with per-field autofocus |
| `zstack_scan.py` | Resumable tiled z-stack scan with a per-field focus band |
| `focus_stack.py` | All-in-focus composite, height map and confidence per field |
| `stitch.py` | Flat-field, NCC registration, robust global solve, feather blend |
| `seam_check.py` | Seam quality (overlap NCC) at the stitched positions |
| `blend_height.py` | Mosaic-wide height map from per-field heights |
| `trace_fibres.py`, `build_strands.py`, `cylfit.py`, `qa_strands.py`, `review_crops.py`, `fullres_crop.py` | Fibre tracing and measurement |
| `build_report.py`, `make_peacock_assets.py` | Assets for the hair report and the feather 3D page |
| `site/` | The results site: shared design, page templates, builder, tile maker |
| `skill/` | A [Claude Code](https://claude.com/claude-code) skill describing all of the above |

## Built with Claude Code

This project was built by [Claude Code](https://claude.com/claude-code) driving the microscope
directly. It read the API, moved the stage, judged focus, stitched, and fixed each problem above as
it showed up on real slides. `skill/openflexure-microscope` packages that knowledge, so a new
session can pick up where it left off. To use it, copy it to `~/.claude/skills/`.

## Caveats

- **Lengths are approximate.** The pixel scale is nominal, from the optics, and has not been checked
  against a stage micrometer.
- **The z scale is uncalibrated.** It is roughly 0.05 µm per step, so heights are relative.
- **Specimen-specific scripts.** Several scripts (`build_report.py`, `make_peacock_assets.py`,
  `site/`) were written for these particular slides. Treat them as worked examples.

## License

MIT
