"""Build the deep-zoom tile pyramids the site's viewer pages load (ant_files/, leg_files/).

Usage: make_tiles.py   (run from the repo root, with .venv/bin/python)
Crops each mosaic to its specimen, fills uncovered (black) mosaic corners with the slide
background, and writes DZI tiles into out/site. Tile size keeps the whole site under the artifact
host's 511-files-per-version limit: the leg uses 4096 px tiles for that reason.
Only the *_files/ folders are used (the page carries width/height/tileSize inline), so the .dzi
and vips-properties.xml are removed.
"""
import os

import pyvips

OUT = "out/site"
# name, mosaic, crop box (x0, y0, x1, y1) in mosaic px, tile size, background RGB for empty areas
MOSAICS = [
    ("ant", "out/ant.tif", (1728, 1080, 26624, 27504), 2048, None),
    ("leg", "out/leg_composite.tif", (2656, 1712, 36192, 30048), 4096, [243, 247, 239]),
]

os.makedirs(OUT, exist_ok=True)
for name, src, (x0, y0, x1, y1), tile, bg in MOSAICS:
    im = pyvips.Image.new_from_file(src).crop(x0, y0, x1 - x0, y1 - y0)
    if bg is not None:
        black = (im[0] < 8) & (im[1] < 8) & (im[2] < 8)
        im = black.ifthenelse(bg, im)
    im.dzsave(f"{OUT}/{name}", tile_size=tile, overlap=1, suffix=".jpg[Q=82,optimize_coding,strip]", layout="dz")
    for f in (f"{OUT}/{name}.dzi", f"{OUT}/{name}_files/vips-properties.xml"):
        if os.path.exists(f):
            os.remove(f)
    n = sum(len(fs) for _, _, fs in os.walk(f"{OUT}/{name}_files"))
    print(name, im.width, im.height, "tiles", n)
