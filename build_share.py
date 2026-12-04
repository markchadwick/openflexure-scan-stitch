"""Fill the shared viewer template for the ant and fly-leg pages.

Usage: build_share.py [HUB_URL]
"""
import json
import sys

HUB = sys.argv[1] if len(sys.argv) > 1 else ""
tpl = open("share_viewer_template.html").read()


def fact(k, v):
    return f'<div class="fact"><div class="k">{k}</div><div class="v">{v}</div></div>'


def step(title, num, body):
    return f'<li><div><h3>{title}</h3><span class="num">{num}</span><p>{body}</p></div></li>'


VIEWERS = []  # (key, config, template fields) for the site builder


def page(out, **kw):
    key = "ant" if "/ant/" in out else "leg"
    VIEWERS.append((key, json.loads(kw["__CONFIG__"]), {k: v for k, v in kw.items() if k != "__CONFIG__"}))
    h = tpl
    crumb = f'<a class="crumb" href="{HUB}">← Our microscope journey</a>' if HUB else ""
    footer = ("<span>OpenFlexure microscope, scanned and stitched October 2026.</span>"
              + (f'<a href="{HUB}">See the whole microscope journey →</a>' if HUB else ""))
    for k, v in {"__CRUMB__": crumb, "__FOOTER__": footer, **kw}.items():
        h = h.replace(k, v)
    open(out, "w").write(h)


UMPX = 0.0896

# ---------------------------------------------------------------- ant
ant_cfg = {"width": 24896, "height": 26424, "tileSize": 2048, "tiles": "ant_files/", "umPerPx": UMPX, "pois": [
    {"label": "Honeycomb cuticle", "x": 7172, "y": 18120, "w": 3600,
     "note": "The hard outer skin is patterned in polygonal cells, each a few micrometres across. Zoom further to see single cell walls."},
    {"label": "Jointed segments", "x": 22172, "y": 12920, "w": 3800,
     "note": "A chain of short segments ending in a long spindle-shaped one: the jointed appendages show their articulations clearly."},
    {"label": "Dark rounded plate", "x": 3872, "y": 11220, "w": 3800,
     "note": "A heavily pigmented, rounded plate of cuticle with a honeycomb-textured border."},
]}
page("out/share/ant/index.html",
     __TITLE__="Ant at Full Resolution",
     __EYEBROW__="Experiment 1 of 4 · learning to stitch · 40× · 176 fields",
     __H1__="An ant, 2.4 mm across, at full resolution",
     __LEDE__="A small cleared ant on a slide, photographed in 176 overlapping fields and stitched into one image of 660 million pixels. Zoom from the whole insect down to single cells in its cuticle.",
     __ALT__="Stitched brightfield image of a cleared ant seen from below, legs and antennae spread",
     __UMPX__=str(UMPX),
     __FACTS__=fact("Image size", "24,896 × 26,424 <small>px</small>") + fact("Area shown", "2.23 × 2.37 <small>mm</small>")
     + fact("Fields captured", "176 <small>(83 with ant)</small>") + fact("Scan time", "27 <small>min</small>")
     + fact("Pixel size", f"{UMPX} <small>µm</small>"),
     __EXTRA__="",
     __HOW__="".join([
         step("Took control of the microscope", "OpenFlexure server 2.11 · LabThings web API",
              "A small Python client drives the motorised stage, focus and 8-megapixel Raspberry Pi camera over the network, and reads the microscope's stored camera-to-stage calibration."),
         step("Found the ant", "about 300 preview frames, 832 × 624 px",
              "Two coarse grids of fast preview snapshots, laid side by side, showed where the ant sat and how far it extended."),
         step("Captured the scan", "11 × 16 = 176 fields · 3280 × 2464 px each · ~27 % overlap",
              "The stage stepped through a snake-ordered grid. In each of the 83 fields that contained ant, the microscope's own autofocus picked the sharpest depth before capture. Empty fields were captured as they were."),
         step("Corrected the lighting", "flat-field from 93 empty fields",
              "The lamp lights the field unevenly in a fixed pattern. Dividing every field by the median of the empty ones removes it, so the background is even across seams."),
         step("Stitched the mosaic", "169 field-to-field matches · 3.2 px median residual",
              "Neighbouring fields were aligned by matching fine texture in their overlaps, each match weighted by how firmly it pins down each direction, then all positions solved together. The stage's stored calibration turned out to be about 10 % off in scale, so it was refitted from the matches."),
         step("Blended and published", "29,560 × 29,088 px mosaic · shown here cropped to the ant",
              "Overlaps were feather-blended, favouring the sharper centres of each field. The image is served here as a zoomable pyramid of 251 tiles."),
     ]),
     __NOTES__='<section><h2>Worth knowing</h2><ul class="plain">'
     '<li><b>One focus depth per field.</b> <span>The ant is thicker than the depth of focus at this magnification, so some parts are soft. The later fly-leg scan merges many depths per field to fix this.</span></li>'
     '<li><b>Scale is nominal.</b> <span>0.0896 µm per pixel comes from the 40× objective and camera optics, not a calibration slide.</span></li>'
     '<li><b>First attempt was scrambled.</b> <span>The microscope stores its calibration in (row, column) order; reading it as (x, y) laid fields out in the wrong places. Fixed before the final scan.</span></li>'
     '</ul></section>',
     __CONFIG__=json.dumps(ant_cfg))

# ---------------------------------------------------------------- leg
leg_cfg = {"width": 33536, "height": 28336, "tileSize": 4096, "tiles": "leg_files/", "umPerPx": UMPX, "pois": [
    {"label": "Claws and foot pad", "x": 31144, "y": 24888, "w": 2800,
     "note": "Two smooth curved claws with a soft pad between them, covered in fine adhesive hairs: an insect's climbing foot."},
    {"label": "Five foot segments", "x": 26594, "y": 25388, "w": 12500,
     "note": "One long first segment with a comb of spines, then four short ones before the claws. Spiders have two segments here; insects up to five."},
    {"label": "Spurs at the tibia tip", "x": 17294, "y": 17788, "w": 6500,
     "note": "Long, ribbed spurs ring the end of the tibia where the foot attaches."},
    {"label": "Knee", "x": 2544, "y": 9238, "w": 4200,
     "note": "The femur joins the tibia directly. A spider would have an extra kneecap segment (patella) here."},
    {"label": "Femur base", "x": 16844, "y": 2788, "w": 3800,
     "note": "A clean break at the hip joint: this leg came off the body at the femur."},
]}
verdict = ('<section><h2>What is it?</h2><div class="verdict">'
           '<div class="big">A single insect leg, most likely from a fly</div>'
           '<p>Certain: it is an insect leg running from the femur to a five-segment foot with paired claws. '
           'Likely but not certain: a fly about the size of a house fly.</p>'
           '<ul class="plain">'
           '<li><b>Insect, not spider:</b> <span>five foot segments, no kneecap segment, smooth (not comb-toothed) claws, and air tubes (tracheae) visible inside the femur.</span></li>'
           '<li><b>Points to a fly:</b> <span>the pad between the claws is covered in fine adhesive hairs, like the pads flies use on glass; stout ribbed bristles all over, with long ones under the femur; simple hairs (bees have feathery ones), no scales (moths, mosquitoes).</span></li>'
           '<li><b>Size:</b> <span>femur about 1.6 mm, tibia about 1.45 mm, foot about 1.7 mm: about 4.7 mm in all.</span></li>'
           '<li><b>Not ruled out:</b> <span>a cockroach or beetle leg shares several of these features. Two hairy pads plus a central bristle would confirm a fly; the pads sit at the limit of what this objective resolves.</span></li>'
           '</ul></div></section>')
page("out/share/leg/index.html",
     __TITLE__="Mystery Leg Identified",
     __EYEBROW__="Experiment 4 of 4 · what is it? · 40× · focus-stacked",
     __H1__="A mystery leg, sharp from top to bottom",
     __LEDE__="An unlabelled specimen went on the slide. We scanned it at 747 combinations of position and focus, merged the depths so every bristle is sharp, and worked out what it is.",
     __ALT__="Stitched, focus-stacked image of a bristly insect leg bent at the knee, ending in a clawed foot",
     __UMPX__=str(UMPX),
     __FACTS__=fact("Image size", "33,536 × 28,336 <small>px</small>") + fact("Area shown", "3.00 × 2.54 <small>mm</small>")
     + fact("Images captured", "747 <small>in 108 fields</small>") + fact("Focus depths", "up to 15 <small>per field</small>")
     + fact("Scan time", "1 h 48 <small>min</small>"),
     __EXTRA__=verdict,
     __HOW__="".join([
         step("Found the specimen", "11 × 15 and 6 × 9 preview grids",
              "A first preview grid showed a jointed leg running off one edge; a second grid followed it to the clawed foot."),
         step("Planned fields along the leg only", "108 fields instead of a full rectangle",
              "Fields were kept only where the preview showed specimen nearby, skipping the empty corners of the V-shaped leg."),
         step("Found the depth in every field", "27 preview frames per field across ±4,000 focus steps",
              "A quick focus sweep measured where things came into focus. Fields with nothing in focus got a single image; the leg rises by about 5,000 focus steps from femur to claws, so each field got its own depth range."),
         step("Captured focus stacks", "full-resolution image every 350 focus steps · up to 15 per field",
              "Each stack was approached from below every time, so slack in the focus drive could not shift the depths."),
         step("Merged each stack", "per-pixel sharpness · all-in-focus image + height map",
              "Slices were aligned to each other (the focus drive shifts the image slightly), sharpness was scored at every pixel, and each pixel was taken from the depths where it was sharpest."),
         step("Stitched the merged fields", "90 consistent matches · 1.5 px median residual",
              "Same texture-matching stitch as the ant, then cropped to the leg and served as a zoomable pyramid of 104 tiles."),
     ]),
     __NOTES__='<section><h2>Worth knowing</h2><ul class="plain">'
     '<li><b>Scale is nominal.</b> <span>0.0896 µm per pixel from the optics; lengths are approximate.</span></li>'
     '<li><b>Twelve faint edge fields</b> <span>had too little texture to align and sit at their stage positions; they are almost empty.</span></li>'
     '<li><b>Identification is from one leg.</b> <span>Knowing where the specimen came from, or a view of the head or wings, would settle it.</span></li>'
     '</ul></section>',
     __CONFIG__=json.dumps(leg_cfg))
print("pages written")
