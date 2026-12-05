"""Transcribe's icon, sharp when it's small (the owner, 2026-12-05: "the clean programs logo looks fine in the windows
bar when pinned, but transcribe is fuzzzy"). The chosen picture (icon_book.py, book_flat) has three squiggles a page,
a thin outline and a thin pen: shrunk to the taskbar's 16-48 dots they run together. CleanListen's and CleanRead's
logos are a few bold shapes. So the small sizes get the same book drawn bolder and simpler (bold below), and 64 and up
keep the chosen picture exactly. usage: python tools/icon_small.py [<the .ico to change>] (default: cleanread.ico)."""
import io
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
target = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "cleanread.ico"
sys.argv = [sys.argv[0]]
src = (HERE / "icon_book.py").read_text("utf8")
exec(compile(src[:src.index("\nsheet = Image.new(")], "icon_book", "exec"))     # base(), outline(), wave(), pen() ...

SMALL = (16, 20, 24, 32, 40, 48)      # drawn bold; the rest stay the chosen picture
TINY = (16, 20)                       # just the book and the pen


def bold(tiny=False):
    """The same open book and pen, for 24-48 dots: a thick outline, two thick lines of writing on the left page, one
    being written on the right, and a big pen, all well inside the tile. tiny (16-20 dots): just the book and the pen."""
    im, d = base()
    w = 78 if tiny else 66
    left = [(188, 352), (498, 386), (498, 760), (188, 726)]
    right = [(526, 386), (836, 352), (836, 726), (526, 760)]
    outline(d, left, w)
    outline(d, right, w)
    if not tiny:
        wave(d, 262, 505, 430, 516, 26, 52, turns=1.2)
        wave(d, 262, 635, 430, 646, 26, 52, turns=1.2)
        wave(d, 596, 568, 662, 562, 22, 52, turns=0.8)
    # a little longer (the owner, 2026-12-05: "can we make the pen just a little longer"), still inside the tile
    pen(d, (676, 560) if not tiny else (650, 600), 300 if not tiny else 325, 128 if not tiny else 150, np.radians(58), 44)
    return im


def looked(im):
    """The 3D look, at 256 (as tools/icon_3d.py gives every size)."""
    small = im.resize((256, 256), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, "PNG")
    return I3.three_d(I3.png_rgba(buf.getvalue()))


def write(path, bold_look, tiny_look, keep):
    """An .ico: SMALL sizes shrunk from the bold ones, the others exactly as they are in `keep` ({size: PNG bytes})."""
    sizes = sorted(set(SMALL) | set(keep))
    pics = [I3.png(I3.shrink(tiny_look if n in TINY else bold_look, n)) if n in SMALL else keep[n] for n in sizes]
    head = struct.pack("<HHH", 0, 1, len(pics))
    off, dirs = 6 + 16 * len(pics), b""
    for n, p in zip(sizes, pics):
        dirs += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(p), off)
        off += len(p)
    Path(path).write_bytes(head + dirs + b"".join(pics))


if __name__ == "__main__":
    keep = {n: p for n, p in I3.read_ico(str(target)).items() if n not in SMALL}
    assert 256 in keep and 64 in keep, "the big sizes of the chosen picture are needed"
    write(target, looked(bold()), looked(bold(tiny=True)), keep)
    print("made", target, sorted(I3.read_ico(str(target))))
