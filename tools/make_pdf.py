# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
make_pdf — the repository's own documents as one illustrated PDF manual (docs/Unslice-manual.pdf).

    python tools/make_pdf.py [--out docs/Unslice-manual.pdf]

Markdown -> one HTML page (cover, contents, a chapter per document) -> Chromium's print to PDF (Playwright).
Pictures are copied as downscaled JPEGs first, so the PDF stays small; qpdf packs it afterwards when present.
Needs: markdown, pillow, playwright (+ `python -m playwright install chromium`).
"""
from __future__ import annotations

import argparse
import datetime
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GITHUB = "https://github.com/The-Dorkknight/unslice/blob/main/"
CHAPTERS = [("README.md", "Unslice"), ("HOW_IT_WORKS.md", "How it works"), ("docs/RESEARCH.md", "Research notes"),
            ("CHANGELOG.md", "Changelog"), ("THIRD_PARTY.md", "Third-party software"), ("LICENSE.md", "Licence")]
ACCENT = "#e4572e"


def version():
    sys.path.insert(0, os.path.join(REPO, "plugins"))
    from unslice import __version__, __build_date__
    return __version__, __build_date__


def small_image(src, tmp, cache):
    from PIL import Image
    if src in cache:
        return cache[src]
    im = Image.open(src)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    if im.width > 1000:
        im = im.resize((1000, int(im.height * 1000 / im.width)), Image.LANCZOS)
    out = os.path.join(tmp, "img%d.jpg" % len(cache))
    im.save(out, "JPEG", quality=72, progressive=True, optimize=True)
    cache[src] = "file://" + out
    return cache[src]


def chapter(md_path, idx, tmp, cache, anchors):
    import markdown
    text = open(os.path.join(REPO, md_path), encoding="utf-8").read()
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"^\s*#\s+.*\n", "", text, count=1, flags=re.M)        # the chapter header shows the title
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists", "toc", "attr_list"])
    base = os.path.dirname(os.path.join(REPO, md_path))

    def img(m):
        tag = m.group(0)
        src = re.search(r'src="([^"]+)"', tag).group(1)
        if src.startswith("http"):
            return ""                                   # badges and remote pictures are left out
        p = os.path.normpath(os.path.join(base, src))
        return tag.replace(src, small_image(p, tmp, cache)) if os.path.exists(p) else ""
    body = re.sub(r'<img [^>]*>', img, body)

    def link(m):
        href = m.group(1)
        if href.startswith(("http", "#", "mailto:")):
            return m.group(0)
        target = os.path.normpath(os.path.join(os.path.dirname(md_path), href.split("#")[0])).replace(os.sep, "/")
        if target in anchors:
            return '<a href="#%s"' % anchors[target]
        return '<a href="%s%s"' % (GITHUB, target)
    body = re.sub(r'<a href="([^"]+)"', link, body)
    body = re.sub(r'id="([^"]+)"', lambda m: 'id="c%d-%s"' % (idx, m.group(1)), body)
    return body


CSS = """
@page { size: A4; margin: 16mm 15mm 18mm 15mm; }
body { font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 10pt; line-height: 1.45; color: #1d2433; }
h1, h2, h3 { color: %(a)s; } h2 { font-size: 14pt; border-bottom: 2px solid #f4c7b8; padding-bottom: 2px; }
h3 { font-size: 11.5pt; }
.chap { page-break-before: always; }
.chap > header { background: linear-gradient(90deg, %(a)s, #f3a712); color: white; padding: 14px 18px;
  border-radius: 10px; font-size: 20pt; font-weight: bold; margin-bottom: 12px; }
code, pre { background: #fff3ec; border-radius: 4px; font-size: 8.5pt; } pre { padding: 8px; white-space: pre-wrap; }
table { border-collapse: collapse; width: 100%%; font-size: 8.3pt; margin: 8px 0; page-break-inside: auto; }
th { background: #29335c; color: white; text-align: left; } th, td { padding: 4px 6px; border: 1px solid #d8dbe3; vertical-align: top; }
tr:nth-child(even) td { background: #f6f7fb; } img { max-width: 100%%; height: auto; max-height: 120mm; }
blockquote { border-left: 4px solid #f3a712; background: #fff8e6; margin: 8px 0; padding: 6px 10px; }
a { color: #29335c; }
.cover { text-align: center; padding-top: 18mm; } .cover img.icon { width: 34mm; }
.cover h1 { font-size: 40pt; margin: 6mm 0 2mm; } .pill { display: inline-block; background: %(a)s; color: white;
  border-radius: 20px; padding: 3px 14px; font-weight: bold; }
.cover .shot { max-height: 95mm; margin-top: 8mm; border: 1px solid #ccc; border-radius: 6px; }
.toc li { margin: 4px 0; font-size: 12pt; }
""" % {"a": ACCENT}


def build(out):
    ver, built = version()
    tmp = tempfile.mkdtemp(prefix="unslice-pdf-")
    cache = {}
    anchors = {p: "chap%d" % i for i, (p, _t) in enumerate(CHAPTERS)}
    parts = ['<html><head><meta charset="utf-8"><style>%s</style></head><body>' % CSS]
    icon = small_image(os.path.join(REPO, "docs", "images", "icon-512.png"), tmp, cache)
    shot = small_image(os.path.join(REPO, "docs", "images", "tab-done.webp"), tmp, cache)
    parts.append('<div class="cover"><img class="icon" src="%s"><h1>Unslice</h1>'
                 '<p style="font-size:14pt">Sliced file in, STL and STEP out: a plug-in for Twoo STEP CAD Toolbox</p>'
                 '<p>Version %s · %s · <span class="pill">WORK IN PROGRESS</span></p><img class="shot" src="%s">'
                 '<p style="font-size:8.5pt;margin-top:8mm">Source-available, non-commercial: PolyForm Noncommercial '
                 'License 1.0.0. Provided as is, with no warranty and no liability.<br>Copyright Matthew Armstrong '
                 '(https://github.com/The-Dorkknight)</p></div>' % (icon, html.escape(ver), built[:10], shot))
    parts.append('<div class="chap"><header>Contents</header><ol class="toc">%s</ol></div>'
                 % "".join('<li><a href="#chap%d">%s</a></li>' % (i, t) for i, (_p, t) in enumerate(CHAPTERS)))
    for i, (p, title) in enumerate(CHAPTERS):
        parts.append('<div class="chap" id="chap%d"><header>%s</header>%s</div>'
                     % (i, html.escape(title), chapter(p, i, tmp, cache, anchors)))
    parts.append("</body></html>")
    page = os.path.join(tmp, "manual.html")
    open(page, "w", encoding="utf-8").write("".join(parts))
    from playwright.sync_api import sync_playwright
    foot = ('<div style="font-size:7pt;width:100%%;text-align:center;color:#777">Unslice %s · work in progress · '
            'PolyForm Noncommercial 1.0.0 · page <span class="pageNumber"></span> / <span class="totalPages"></span></div>'
            % html.escape(ver))
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--no-proxy-server", "--allow-file-access-from-files"])
        pg = b.new_page()
        pg.goto("file://" + page)
        pg.pdf(path=out + ".tmp", format="A4", print_background=True, display_header_footer=True,
               header_template="<div></div>", footer_template=foot,
               margin={"top": "16mm", "bottom": "18mm", "left": "15mm", "right": "15mm"})
        b.close()
    if shutil.which("qpdf"):
        subprocess.run(["qpdf", "--object-streams=generate", "--compress-streams=y", "--recompress-flate",
                        out + ".tmp", out], check=False)
        os.remove(out + ".tmp")
    else:
        os.replace(out + ".tmp", out)
    shutil.rmtree(tmp, ignore_errors=True)
    print("%s: %.0f kB" % (out, os.path.getsize(out) / 1024))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(REPO, "docs", "Unslice-manual.pdf"))
    a = ap.parse_args()
    build(a.out)
