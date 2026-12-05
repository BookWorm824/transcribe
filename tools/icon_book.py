"""Transcribe logos, round two (the owner, 2026-12-05: "i like the idea of option 2 more. could we have the book
laying on its cover and the pen up and some squiggles to show writing"): an open book lying flat, handwriting on
its pages, a pen raised over it. Same blue tile and 3D look as icon_options.py. She chose A, book_flat: it's
Transcribe's cleanread.ico and cleanread_logo.png (book_A.ico, book_A_logo.png; its flat one is transcribe_flat.ico)."""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.argv = [sys.argv[0]]
src = (HERE / "icon_options.py").read_text("utf8")
exec(compile(src[:src.index("sheet = Image.new")], "icon_options", "exec"))     # base(), squiggle(), to_ico() ...

BLUE = (*blue, 255)


def outline(d, pts, w):
    """A closed shape drawn as a line, its corners rounded."""
    d.line(pts + [pts[0]], fill=INK, width=w, joint="curve")
    r = w // 2
    for x, y in pts:
        d.ellipse((x - r, y - r, x + r, y + r), fill=INK)


def wave(d, x0, y0, x1, y1, h, w, turns=2.6):
    """Handwriting along a slanting line from (x0, y0) to (x1, y1)."""
    pts = []
    for s in np.linspace(0, 1, 90):
        pts.append((x0 + (x1 - x0) * s, y0 + (y1 - y0) * s + h * np.sin(s * np.pi * 2 * turns)))
    d.line(pts, fill=INK, width=w, joint="curve")
    r = w // 2
    for x, y in (pts[0], pts[-1]):
        d.ellipse((x - r, y - r, x + r, y + r), fill=INK)


def pen(d, tip, length, width, angle, gap):
    """A pen raised over the page, its point at `tip`, leaning up and right at `angle`. A band of the tile's blue
    round it (`gap`) keeps it apart from what's behind it."""
    ca, sa = np.cos(angle), np.sin(angle)
    ax, ay = tip

    def shape(extra):
        nx, ny = -sa * (width / 2 + extra), -ca * (width / 2 + extra)
        cone = width * 1.25
        bx, by = ax + ca * (length + extra), ay - sa * (length + extra)
        cx, cy = ax + ca * cone, ay - sa * cone
        point = (ax - ca * extra * 1.6, ay + sa * extra * 1.6)
        return [point, (cx + nx, cy + ny), (bx + nx, by + ny), (bx - nx, by - ny), (cx - nx, cy - ny)]
    d.polygon(shape(gap), fill=BLUE)
    body = shape(0)
    d.polygon(body, fill=INK)
    # the end of the pen, rounded
    bx, by = ax + ca * length, ay - sa * length
    d.ellipse((bx - width / 2, by - width / 2, bx + width / 2, by + width / 2), fill=INK)
    # a band where the grip meets the point
    nx, ny = -sa * width / 2, -ca * width / 2
    gx, gy = ax + ca * width * 1.55, ay - sa * width * 1.55
    d.line([(gx + nx, gy + ny), (gx - nx, gy - ny)], fill=BLUE, width=max(8, int(width * 0.16)))


def book_flat():
    """Open, lying flat, seen from above; the pen raised over the right page."""
    im, d = base()
    w = 40
    left = [(150, 330), (497, 365), (497, 770), (150, 735)]
    right = [(527, 365), (874, 330), (874, 735), (527, 770)]
    outline(d, left, w)
    outline(d, right, w)
    for k in range(3):
        wave(d, 215, 470 + k * 95, 430, 488 + k * 95, 17, 26)
    wave(d, 590, 478, 805, 462, 17, 26)
    wave(d, 590, 573, 690, 565, 17, 26, turns=1.3)
    pen(d, (712, 556), 330, 80, np.radians(58), 24)
    return im


def book_on_table():
    """Open, lying on a table, seen a little from the front: the pages lean back."""
    im, d = base()
    w = 38
    left = [(258, 360), (500, 380), (500, 790), (120, 755)]
    right = [(524, 380), (766, 360), (904, 755), (524, 790)]
    outline(d, left, w)
    outline(d, right, w)
    for k in range(3):
        wave(d, 230 - k * 22, 480 + k * 95, 440, 495 + k * 95, 15, 24)
    wave(d, 585, 492, 795, 478, 15, 24)
    wave(d, 585, 587, 690, 579, 15, 24, turns=1.3)
    pen(d, (712, 570), 330, 80, np.radians(62), 24)
    return im


def book_pen_up():
    """As book_flat, with the pen standing up straighter."""
    im, d = base()
    w = 40
    left = [(150, 380), (497, 415), (497, 800), (150, 765)]
    right = [(527, 415), (874, 380), (874, 765), (527, 800)]
    outline(d, left, w)
    outline(d, right, w)
    for k in range(3):
        wave(d, 215, 515 + k * 92, 430, 533 + k * 92, 16, 26)
    wave(d, 590, 523, 805, 507, 16, 26)
    wave(d, 590, 615, 690, 607, 16, 26, turns=1.3)
    pen(d, (712, 598), 400, 80, np.radians(74), 24)
    return im


sheet = Image.new("RGB", (3 * 560, 410), (243, 246, 250))
d = ImageDraw.Draw(sheet)
for n, (make, name) in enumerate(((book_flat, "A"), (book_on_table, "B"), (book_pen_up, "C")), 1):
    to_ico(make(), f"book_{name}")
    logo = Image.open(HERE / f"book_{name}_logo.png").convert("RGBA").resize((300, 300), Image.Resampling.LANCZOS)
    x = (n - 1) * 560 + 40
    sheet.paste(logo, (x, 40), logo)
    ico = Image.open(HERE / f"book_{name}.ico")
    for size, (dx, dy) in ((64, (370, 60)), (32, (370, 160)), (16, (370, 230))):
        ico.size = (size, size)
        pic = ico.convert("RGBA")
        sheet.paste(pic, (x + dx, 40 + dy), pic)
    d.text((x + 120, 370), f"Option {name}", fill=(30, 40, 60))
sheet.save(HERE / "book options.png")
print("made")
