"""Assemble the Microscope Journey site: shared chrome + five pages + assets into out/site.

Usage: build_site.py   (run from the repo root)
index.html is the published page (the host wraps it in a document skeleton); every other page
is served as-is, so it carries its own doctype, charset and viewport.
"""
import json
import os
import shutil
import sys

sys.path.insert(0, ".")
OUT = "out/site"
PAGES = [  # (key, file, short label, long title)
    ("home", "index.html", "Home", "Our microscope journey"),
    ("ant", "ant.html", "Ant", "An ant at full resolution"),
    ("hair", "hair.html", "Sheep hair", "Every sheep hair, measured"),
    ("feather", "feather.html", "Peacock feather", "Peacock barbules in 3D"),
    ("leg", "leg.html", "Mystery leg", "A mystery leg, identified"),
]
TITLES = {"home": "Our Microscope Journey", "ant": "Ant at Full Resolution", "hair": "Sheep Hair Census",
          "feather": "Peacock Barbules in Depth", "leg": "Mystery Leg Identified"}
FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500'
         '&family=Spectral:wght@500;600&family=Work+Sans:wght@400;500;600&display=swap">'
         '<link rel="stylesheet" href="site.css">')
MICRO = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
         'stroke-linejoin="round" aria-hidden="true"><path d="M9 3h4l-1 9H10z"/><path d="M8 12h6"/>'
         '<path d="M11 12v3"/><path d="M6 21h12"/><path d="M15 9a5 5 0 0 1 0 9"/><path d="M8 18h7"/></svg>')


def head(key):
    title = f"<title>{TITLES[key]}</title>"
    if key == "home":  # the published page: host adds the skeleton
        return title + FONTS
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
            + title + FONTS + '<style>body{margin:0}img{max-width:100%}[hidden]{display:none!important}</style>'
            '</head><body>')


def tail(key):
    return "" if key == "home" else "</body></html>"


# Every page opens at its top. Inside the claude.ai viewer the scroll position can carry over from
# the page you came from (e.g. clicking "Next" at the bottom of a long page), so on arrival we scroll
# to a marker at the very top: scrollIntoView also moves any scrolling container around the page.
# Re-applied once everything has loaded (late images and the 3D viewer change the layout), unless the
# reader has already started scrolling, and again when a page is restored from the back/forward cache.
TO_TOP = """<script>
(function () {
  try { if ('scrollRestoration' in history) history.scrollRestoration = 'manual'; } catch (e) {}
  var touched = false;
  ['wheel', 'touchmove', 'keydown', 'mousedown'].forEach(function (t) {
    window.addEventListener(t, function () { touched = true; }, { passive: true, once: true });
  });
  function toTop() {
    if (location.hash && location.hash.length > 1) return;
    window.scrollTo(0, 0);
    var m = document.getElementById('page-top');
    if (m && m.scrollIntoView) m.scrollIntoView({ block: 'start', inline: 'nearest' });
  }
  toTop();
  document.addEventListener('DOMContentLoaded', toTop);
  window.addEventListener('load', function () { if (!touched) toTop(); });
  window.addEventListener('pageshow', function (e) { if (e.persisted) { touched = false; toTop(); } });
})();
</script>"""


def nav(key):
    items = []
    for i, (k, f, label, _) in enumerate(PAGES[1:], 1):
        cur = ' aria-current="page"' if k == key else ""
        items.append(f'<li><a href="{f}"{cur}><b>{i}</b>{label}</a></li>')
    cur = ' aria-current="page"' if key == "home" else ""
    return ('<div id="page-top" aria-hidden="true"></div>'
            '<nav class="site-bar" aria-label="Microscope journey"><div class="in">'
            f'<a class="home" href="index.html"{cur}>{MICRO}<span>Microscope journey</span></a>'
            f'<ol>{"".join(items)}</ol></div></nav>')


def pager(key):
    keys = [p[0] for p in PAGES]
    i = keys.index(key)
    exps = PAGES[1:]
    if key == "home":
        nxt = exps[0]
        return ('<nav class="pager" aria-label="Start"><div class="in">'
                '<span class="empty"></span><span class="empty"></span>'
                f'<a class="next" href="{nxt[1]}"><span class="k">Start with experiment 1</span><span class="t">{nxt[3]} →</span></a>'
                '</div></nav>')
    j = i - 1  # index within experiments
    prev = exps[j - 1] if j > 0 else None
    nxt = exps[j + 1] if j + 1 < len(exps) else None
    p = (f'<a class="prev" href="{prev[1]}"><span class="k">← Experiment {j}</span><span class="t">{prev[3]}</span></a>'
         if prev else '<a class="prev" href="index.html"><span class="k">← Back to</span><span class="t">Our microscope journey</span></a>')
    n = (f'<a class="next" href="{nxt[1]}"><span class="k">Experiment {j + 2} →</span><span class="t">{nxt[3]}</span></a>'
         if nxt else '<a class="next" href="index.html"><span class="k">That was the last one →</span><span class="t">Back to the journey</span></a>')
    h = '<a class="homebtn" href="index.html"><span class="k">All experiments</span><span class="t">Home</span></a>'
    return f'<nav class="pager" aria-label="Experiments"><div class="in">{p}{h}{n}</div></nav>'


def fill(tpl_path, key, **kw):
    h = open(tpl_path).read()
    kw = {"__HEAD__": head(key), "__NAV__": nav(key), "__PAGER__": pager(key) + TO_TOP, "__TAIL__": tail(key), **kw}
    for k, v in kw.items():
        h = h.replace(k, v)
    out = os.path.join(OUT, dict((p[0], p[1]) for p in PAGES)[key])
    open(out, "w").write(h)
    left = [t for t in ("__HEAD__", "__NAV__", "__PAGER__", "__TAIL__", "__DATA__", "__META__", "__CONFIG__") if t in h]
    assert not left, (out, left)
    print("wrote", out, f"{len(h) / 1e3:.0f} kB")


os.makedirs(OUT, exist_ok=True)
shutil.copy("site/site.css", OUT)

# assets
for src, dst in [("out/share/hub/ant.jpg", "thumb_ant.jpg"), ("out/share/hub/hair.jpg", "thumb_hair.jpg"),
                 ("out/share/hub/peacock.jpg", "thumb_feather.jpg"), ("out/share/hub/leg.jpg", "thumb_leg.jpg"),
                 ("out/report/overview.jpg", "hair_overview.jpg"),
                 ("out/preport/cmp_single.jpg", "feather_single.jpg"), ("out/preport/cmp_stacked.jpg", "feather_stacked.jpg"),
                 ("out/preport/depth_colour.jpg", "feather_depth.jpg"), ("out/preport/points.txt", "feather_points.txt")]:
    shutil.copy(src, os.path.join(OUT, dst))

fill("site/pages/hub.html", "home")
fill("site/pages/hair.html", "hair", __DATA__=open("out/report/data.json").read().replace("</", "<\\/"))
fill("site/pages/feather.html", "feather", __META__=open("out/preport/meta.json").read())

# viewer pages reuse the content definitions from build_share.py
import build_share as bs  # noqa: E402  (module-level code writes the old pages; harmless)


def fact(k, v):
    return f'<div class="fact"><div class="k">{k}</div><div class="v">{v}</div></div>'


for key, cfg, kw in bs.VIEWERS:
    fill("site/pages/viewer.html", key, __CONFIG__=json.dumps(cfg), **kw)
