"""Three Transcribe logos on CleanRead's blue tile, in the same 3D look (tools/icon_3d.py). Each is drawn flat at
1024 px and shrunk to 256, then given the look. Writes option_<n>_flat.ico, option_<n>.ico, option_<n>_logo.png
and a sheet of all three at the sizes they're seen at."""
import io
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
CL = HERE.parents[1] / "cleanlisten"         # CleanListen's folder, beside Transcribe's: its tools/icon_3d.py
sys.path.insert(0, str(CL / "tools"))
import icon_3d as I3  # noqa: E402

flat = I3.read_ico(str(CL / "tools" / "cleanread_flat.ico"))
tile = Image.open(io.BytesIO(flat[256])).convert("RGBA")
a = np.asarray(tile).astype(int)
SHAPE = a[..., 3]                       # the rounded tile's own shape and soft edge
# Transcribe's blue (its cleanread.ico is CleanRead's tile made blue): the flat colour that gives it after the look
LOOKED = np.array([45, 106, 142])
FLAT_GREEN, LOOKED_GREEN = np.array([47, 111, 98]), np.array([54, 127, 112])     # CleanRead's, before and after
blue = tuple(int(v) for v in np.round(LOOKED * (FLAT_GREEN / LOOKED_GREEN)))
print("tile blue", blue)

K = 4
W = 256 * K
INK = (255, 255, 255, 255)


def base():
    """A clean tile in Transcribe's blue: no trace of the book that was on CleanRead's."""
    t = np.zeros((256, 256, 4), np.uint8)
    t[..., :3] = blue
    t[..., 3] = SHAPE
    im = Image.fromarray(t).resize((W, W), Image.Resampling.LANCZOS)
    return im, ImageDraw.Draw(im)


def page(d, x0, y0, x1, y1, fold, w):
    """A sheet of paper with its top right corner folded."""
    d.line([(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1), (x0, y0)], fill=INK, width=w, joint="curve")
    d.line([(x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)], fill=INK, width=w, joint="curve")
    r = w // 2
    for x, y in ((x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1), (x1 - fold, y0 + fold)):
        d.ellipse((x - r, y - r, x + r, y + r), fill=INK)


def bar(d, x0, y, x1, w):
    d.line([(x0, y), (x1, y)], fill=INK, width=w)
    r = w // 2
    d.ellipse((x0 - r, y - r, x0 + r, y + r), fill=INK)
    d.ellipse((x1 - r, y - r, x1 + r, y + r), fill=INK)


def squiggle(d, x0, y, x1, h, w):
    """Handwriting: a wave."""
    pts = [(x, y + h * np.sin((x - x0) / (x1 - x0) * np.pi * 3.2)) for x in np.linspace(x0, x1, 80)]
    d.line(pts, fill=INK, width=w, joint="curve")
    r = w // 2
    for x, yy in (pts[0], pts[-1]):
        d.ellipse((x - r, yy - r, x + r, yy + r), fill=INK)


def pen(d, tip, length, width, angle):
    """A pen, its tip at `tip`, pointing down and left."""
    ca, sa = np.cos(angle), np.sin(angle)
    ax, ay = tip
    bx, by = ax + ca * length, ay - sa * length
    nx, ny = -sa * width / 2, -ca * width / 2
    body = [(ax + ca * width * 1.1 + nx, ay - sa * width * 1.1 + ny), (bx + nx, by + ny), (bx - nx, by - ny),
            (ax + ca * width * 1.1 - nx, ay - sa * width * 1.1 - ny)]
    d.polygon(body, fill=INK)
    d.polygon([tip, body[0], body[3]], fill=INK)


def option_1():
    """A page: a line of handwriting turning into typed lines."""
    im, d = base()
    w = 26 * K // 2 * 2 // 2
    page(d, 300, 215, 724, 815, 120, 46)
    squiggle(d, 380, 395, 640, 26, 34)
    for y, x1 in ((520, 644), (612, 644), (704, 560)):
        bar(d, 380, y, x1, 36)
    return im


def option_2():
    """A page with lines, and a pen writing."""
    im, d = base()
    page(d, 250, 205, 650, 815, 115, 46)
    for y, x1 in ((390, 570), (490, 570), (590, 520), (690, 470)):
        bar(d, 330, y, x1, 34)
    pen(d, (560, 720), 370, 92, np.radians(52))
    return im


def option_3():
    """A photo of a page becoming a typed page: a little scanned page, an arrow, a clean page."""
    im, d = base()
    page(d, 160, 300, 470, 740, 85, 40)
    squiggle(d, 215, 430, 410, 20, 28)
    squiggle(d, 215, 530, 410, 20, 28)
    squiggle(d, 215, 630, 360, 20, 28)
    d.line([(500, 520), (575, 520)], fill=INK, width=36)
    d.polygon([(560, 470), (615, 520), (560, 570)], fill=INK)
    page(d, 640, 300, 900, 740, 75, 40)
    for y, x1 in ((430, 840), (530, 840), (630, 790)):
        bar(d, 690, y, x1, 30)
    return im


def to_ico(im, name):
    small = im.resize((256, 256), Image.Resampling.LANCZOS)
    flat_ico = HERE / f"{name}_flat.ico"
    buf = io.BytesIO()
    small.save(buf, "PNG")
    I3.write_ico(str(flat_ico), I3.png_rgba(buf.getvalue()))
    subprocess.run([sys.executable, str(CL / "tools" / "icon_3d.py"), str(flat_ico), str(HERE / f"{name}.ico"),
                    str(HERE / f"{name}_logo.png")], check=True)
    # the sizes the icon it replaced had (20 and 40 too: the start page shows it at 40)
    look = I3.png_rgba(I3.read_ico(str(HERE / f"{name}.ico"))[256])
    I3.SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    I3.write_ico(str(HERE / f"{name}.ico"), look)


sheet = Image.new("RGB", (3 * 560, 640), (243, 246, 250))
d = ImageDraw.Draw(sheet)
for n, make in enumerate((option_1, option_2, option_3), 1):
    to_ico(make(), f"option_{n}")
    logo = Image.open(HERE / f"option_{n}_logo.png").convert("RGBA").resize((300, 300), Image.Resampling.LANCZOS)
    x = (n - 1) * 560 + 40
    sheet.paste(logo, (x, 40), logo)
    ico = Image.open(HERE / f"option_{n}.ico")
    for size, (dx, dy) in ((64, (370, 60)), (32, (370, 160)), (16, (370, 230))):
        ico.size = (size, size)
        pic = ico.convert("RGBA")
        sheet.paste(pic, (x + dx, 40 + dy), pic)
    d.text((x + 120, 380), f"Option {n}", fill=(30, 40, 60))
sheet.save(HERE / "options.png")
print("made", HERE / "options.png")
