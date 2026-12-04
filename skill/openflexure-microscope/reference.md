# Reference: recipes, numbers, history

All paths are relative to the repo root. The interpreter is `.venv/bin/python`.

## Geometry and tile spacing

- A camera frame (preview and full-res see the same field) is about 4930 stage steps wide (x) and
  2840 steps tall (y), and covers about 294 × 221 µm at 0.0896 µm/px full res.
- Tile spacing used so far:
  - Ant (plan2.json): 3000 × 2067 steps, about 27–39% overlap.
  - Hair (hplan.json): 3150 × 2183 steps.
  - Both work with the stitcher; don't go below ~20% overlap.
- Snake order: alternate the x direction on each row. This limits backlash surprises; the stitcher absorbs the rest.

## Plan formats (examples in out/*.json)

- **scan.py**:
  ```
  {"z0", "tiles": [[x,y]...], "max_jump"?, "content_sat"?, "xs"?, "ys"?}
  ```
  - Only `tiles` is required.
  - `max_jump` (default 1500) rejects autofocus results that far from the neighbours' z, which protects against locking onto dust.
  - `content_sat` (default 50) is the saturation threshold for "this field has specimen"; hair used 35.
  - Fields with no content are captured at the predicted z without focusing; they become flat-field references.
- **zstack_scan.py**:
  ```
  {"z0", "tiles", "step": 250-350, "margin": 300-350, "blank_sharpness": 0.4}
  ```
  - Per tile: a 27-frame preview sweep over ±4000 steps finds the in-focus band.
  - It then captures full-res slices every `step` across band ± margin.
  - Every slice is approached from below, for backlash.
  - Tiles with nothing sharp get one slice.

## Experiments so far (October 2026)

| # | Specimen | Scan | Result |
|---|---|---|---|
| 1 | Cleared ant | plan2: 11×16=176 fields, built-in AF on 83 content fields, 27 min | out/ant.tif 29,560×29,088; re-stitched with NCC (seam NCC 0.07→0.34, 3.2 px median residual) |
| 2 | Sheep hair (pink stain) | hplan: 209 fields, `stain` AF | out/hair.tif; 46 strands, out/hair2_strands.{json,csv}; report in out/report |
| 3 | Peacock feather | pplan: 16-field z-stack pilot (step 250) → out/pscan, focus-stacked to out/pfs | out/peacock.tif + peacock_height.npy; 516k-point 3D cloud; assets via make_peacock_assets.py → out/preport |
| 4 | Unknown → insect (likely fly) leg | uplan: 108 fields, 747 images, up to 15 slices, step 350, 1 h 48 min → out/uscan, out/ufs | out/leg_composite.tif; ID crops out/id_*.jpg |

Survey mosaics: out/survey1/2.jpg (ant), out/hsurvey1.jpg (hair), out/usurvey1/2.jpg (leg), each with a `.json` sidecar.

## Stitcher internals (stitch.py), in case results look wrong

1. Flat-field by the median of blank tiles; if none are blank, the median of all tiles.
2. Content test:
   - Default: stain signal log(R/G).
   - `STITCH_TEXTURE=1`: high-pass texture instead.
3. Two-pass NCC template matching on high-pass grey at DS=2, in overlaps between neighbouring fields:
   - Pass 1 refits the stage→pixel affine map.
   - Pass 2 searches near the refit prediction.
4. Each match's peak-shape covariance gives the weight in whitened least squares.
5. Outliers are rejected by Mahalanobis distance, with a weak nominal-position prior (1/60).
6. Weights get a +1e-6 floor; without it they produce NaN.
7. Low-texture edge fields fall back to their stage positions. That's fine when they are near-empty.
8. Feather blend favouring tile centres; output is a pyramidal BigTIFF.

Phase correlation was tried first and failed: ~250 px seam errors on sparse specimens. Don't go back to it.

## Focus stacking (focus_stack.py)

1. Align slices to each other, because the focus drive shifts the image slightly.
2. Score each pixel with a Laplacian focus measure.
3. Fit a parabola to the score to get sub-slice depth.
4. Composite with sharpness weights.
5. Outputs per tile: `tile_XXXX.jpg`, `height_XXXX.npy` (stage z, NaN where there's no texture), `conf_XXXX.npy`.
   `tiles.jsonl` is in the format stitch.py reads.

## Fibre (hair) measurement

- **Detection.** Absorbance of the stain: A_G − A_R from −log(channel/background) at DS=8.
  Multi-scale Hessian ridges (trace_fibres.py) keep each fibre's centre through crossings.
- **Automatic linking failed** in dense tangles. The working method was human-reviewed waypoints:
  - `review_crops.py` renders gridded crops.
  - Waypoints go in out/hair_strands_v2.json, with ends marked tip/cut/hidden.
  - `build_strands.py` routes between waypoints along the ridge map (skimage route_through_array).
  - Snap can be disabled per strand (needed for M2).
- **Diameter.** `cylfit.py` fits a blurred translucent cylinder to perpendicular absorbance profiles.
  Half-max width reads ~0.86–0.87× the true diameter, so the fallback is half-max/0.87, flagged approximate.
- **Length** is measured along the smoothed centreline. "hidden" ends make it a lower bound.
- **Checks.** `qa_strands.py` finds stained area not explained by any strand.
- **Report.** `build_report.py MOSAIC STRANDS.json out/report` builds the data.json, overview and crops
  that the site's hair page uses.

## Identifying an unknown

- Survey, then z-stack scan, then focus-stack composite.
- Pull full-res crops of diagnostic features (out/id_*.jpg) and look at them.
- Give the verdict at three confidence levels:
  - **certain** (insect leg: 5 tarsomeres, no patella, simple claws, tracheae)
  - **likely** (fly: hairy pulvilli, ribbed bristles)
  - **not ruled out** (cockroach or beetle)
- Measure segment lengths along the leg.

## Deep-zoom viewer

- pyvips dzsave, JPEG Q82, overlap 1, DZ layout. Crop boxes and background fill are in site/make_tiles.py.
- OpenSeadragon 4.1.0 from cdnjs, with an inline tileSources object (width, height, tileSize, `ant_files/` URL).
  This needs no .dzi file.
- POIs (label, x, y, w, note) in mosaic-crop px are defined in build_share.py.
- Uncovered mosaic areas are black. Fill them with the slide background before tiling.

## Site build details

- `build_site.py` copies these assets from out/share/hub, out/report and out/preport:
  - thumbnails `thumb_*.jpg`
  - `hair_overview.jpg`
  - `feather_single`, `feather_stacked` and `feather_depth` jpgs
  - `feather_points.txt` (base64 point cloud)
- It writes `index/ant/hair/feather/leg.html`.
- Importing build_share overwrites out/share/*/index.html, which is harmless.
- `nav()` emits `<div id="page-top">`. TO_TOP is appended to the pager; it sets scrollRestoration manual,
  then scrolls to top on load and on pageshow. Leave it alone unless a page still opens mid-way.
- The site currently has about 369 files: ant_files at 2048 px and leg_files at 4096 px.
