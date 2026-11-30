# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: print just the recipe on the default printer (the owner, 2026-11-30: "add a print this
page button so people can print just the recipe using their default printer").

layout() works out where every line goes, draw() makes each sheet as a picture, and send() hands the
sheets to a Windows printer. Black and grey only, to save ink. A recipe that nearly fits on one sheet
is made a little smaller, or its ingredients go in two columns, so that it does; each recipe starts
on its own sheet.

The window prints through print_apart(), which runs this file as a small program of its own: a printer's
driver can crash, or stumble over something inside and carry on (Microsoft Print to PDF does: 0x80040155),
which Transcribe's crash log would take for a crash of its own (2026-11-30)."""
import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path

import handwriting as hand

FONTS = Path(os.environ.get("WINDIR") or r"C:\Windows") / "Fonts"
# the look, then others to look in for a letter it doesn't have (a fraction must never be a box)
SERIF, SERIF_BOLD, SANS = "georgia.ttf", "georgiab.ttf", "segoeui.ttf"
OTHERS = ("segoeui.ttf", "seguisym.ttf", "arial.ttf", "msgothic.ttc", "malgun.ttf", "msyh.ttc", "Nirmala.ttf")
SIZES = (11.5, 11.0, 10.5, 10.0, 9.5)       # of the words, in points: the first that fits one sheet, else 11
USUAL = 11.0
MOST_DPI = 300
BLACK, GREY, LINE = 0, 95, 170


class Canceled(Exception):
    """They closed the printer's own window (Print to PDF asks where to save)."""


# ---------------------------------------------------------------------------
# letters
# ---------------------------------------------------------------------------
class Letters:
    """Fonts at one size of sheet. Words are drawn in runs, each in the first font that has its letters."""

    def __init__(self, dpi):
        self.dpi, self.fonts, self.has, self.wide = dpi, {}, {}, {}

    def font(self, name, points):
        from PIL import ImageFont
        key = (name, points)
        if key not in self.fonts:
            size = max(1, round(points * self.dpi / 72))
            try:
                self.fonts[key] = ImageFont.truetype(str(FONTS / name), size)
            except OSError:
                self.fonts[key] = None
        return self.fonts[key]

    def _can(self, name, ch):
        """Does this font have this letter? One it doesn't have is drawn as its "missing" box."""
        key = (name, ch)
        if key not in self.has:
            font = self.font(name, 12)
            if font is None:
                self.has[key] = False
            elif ch.isspace():
                self.has[key] = True
            else:
                one, none = font.getmask(ch), font.getmask("\U0010ffff")
                self.has[key] = one.size != none.size or bytes(one) != bytes(none)
        return self.has[key]

    def runs(self, text, name, points):
        out = []
        for ch in text:
            use = next((n for n in (name, *OTHERS) if self._can(n, ch)), name)
            if out and out[-1][0] == use:
                out[-1][1] += ch
            else:
                out.append([use, ch])
        got = []
        for use, part in out:
            font = self.font(use, points)
            if font is None:
                from PIL import ImageFont
                font = ImageFont.load_default(max(1, round(points * self.dpi / 72)))
            got.append((font, part))
        return got

    def width(self, text, name, points):
        key = (text, name, points)
        if key not in self.wide:
            self.wide[key] = sum(f.getlength(part) for f, part in self.runs(text, name, points))
        return self.wide[key]

    def wrap(self, text, name, points, most):
        """The text as lines that fit; a word wider than a whole line (a web link) is split."""
        lines, line, about = [], "", 0.0
        space = self.width(" ", name, points)
        for word in text.split():
            new = f"{line} {word}" if line else word
            # adding up the words is quick; the whole line is measured only when it's nearly full
            about += (space if line else 0) + self.width(word, name, points)
            if about <= most * 0.95 or self.width(new, name, points) <= most:
                line = new
                continue
            if line:
                lines.append(line)
            while self.width(word, name, points) > most and len(word) > 1:
                k = len(word) - 1
                while k > 1 and self.width(word[:k], name, points) > most:
                    k -= 1
                lines.append(word[:k])
                word = word[k:]
            line, about = word, self.width(word, name, points)
        return lines + [line] if line or not lines else lines


# ---------------------------------------------------------------------------
# where everything goes
# ---------------------------------------------------------------------------
def _ingredients(items, size, wide, let, share=0.36):
    """Ingredients as lines of parts (see _rows), their amounts lined up. share: the most of the width amounts may
    take. -> [(parts, more of it follows?)]"""
    gap, most = size * 1.3 * let.dpi / 72, wide * share
    amounts = [let.width(a, SANS, size) for a, _ in items if a]
    col = max([w + gap for w in amounts if w + gap <= most] or ([most] if amounts else [0]))
    out = []
    for amount, item in items:
        left = let.wrap(amount, SANS, size, max(1, col - gap)) if amount else []
        right = let.wrap(item, SANS, size, wide - col)
        many = max(len(left), len(right))
        for k in range(many):
            out.append(([(x, side[k], SANS, size, BLACK) for x, side in ((0, left), (col, right)) if k < len(side)],
                        k + 1 < many))
    return out


def _rows(r, size, wide, let, two=False):
    """two: the ingredients in two columns. One recipe as rows: {"parts": [(x, words, font, points, shade)], "high", "before": space above,
    "keep": stay with the next row, so a heading is never alone at the bottom}."""
    rows, px = [], let.dpi / 72
    step = size * 1.38 * px

    def add(parts, high=step, before=0.0, keep=False):
        rows.append({"parts": parts, "high": high, "before": before * px, "keep": keep})

    def heading(text):
        add([(0, text, SERIF_BOLD, size * 1.22, BLACK)], size * 1.8 * px, size * 1.0, True)

    for line in let.wrap(r["title"], SERIF_BOLD, size * 1.95, wide) if r["title"] else []:
        add([(0, line, SERIF_BOLD, size * 1.95, BLACK)], size * 2.5 * px, keep=True)
    about = "   \u00b7   ".join(f"{n}: {r[k]}" for n, k in (("From", "from"), ("Makes", "makes")) if r[k])
    for text in (about, r["link"]):
        for line in let.wrap(text, SANS, size * 0.86, wide) if text else []:
            add([(0, line, SANS, size * 0.86, GREY)], size * 1.25 * px, keep=True)
    if r["ingredients"]:
        heading("Ingredients")
        items = r["ingredients"]
        if two:                         # down the left column, then down the right
            half = (len(items) + 1) // 2
            each = (wide - size * 2 * px) / 2
            left, right = (_ingredients(part, size, each, let, 0.56) for part in (items[:half], items[half:]))
            for k in range(max(len(left), len(right))):
                parts = list(left[k][0]) if k < len(left) else []
                if k < len(right):
                    parts += [(wide - each + x, *rest) for x, *rest in right[k][0]]
                add(parts, before=size * 0.12)
        else:
            for parts, more in _ingredients(items, size, wide, let):
                add(parts, before=size * 0.12, keep=more)
    if r["steps"]:
        heading("Steps")
        for n, text in enumerate(r["steps"], 1):
            number = f"{n}."
            col = let.width("00. ", SANS, size)
            lines = let.wrap(text, SANS, size, wide - col)
            for k, line in enumerate(lines):
                add(([(0, number, SANS, size, BLACK)] if k == 0 else []) + [(col, line, SANS, size, BLACK)],
                    before=size * 0.4 if k == 0 and n > 1 else 0,
                    # a step of a few lines is never split; a long one never leaves one line alone
                    keep=k + 1 < len(lines) and (len(lines) <= 8 or k == 0 or k == len(lines) - 2))
    if r["notes"]:
        heading("Notes")
        for text in r["notes"].split("\n"):
            for line in let.wrap(text, SANS, size, wide):
                add([(0, line, SANS, size, BLACK)])
    return rows


def _sheets(rows, high):
    """Rows on sheets: a sheet is [(y, row)]. Rows that stay together move to the next sheet together."""
    sheets, sheet, y, k = [], [], 0.0, 0
    while k < len(rows):
        end = k
        while end + 1 < len(rows) and rows[end]["keep"]:
            end += 1
        group = rows[k:end + 1]
        need = sum(row["high"] + row["before"] for row in group) - (0 if sheet else group[0]["before"])
        if sheet and y + need > high:
            sheets.append(sheet)
            sheet, y = [], 0.0
        for row in group:
            if sheet and y + row["before"] + row["high"] > high:       # a group taller than a whole sheet
                sheets.append(sheet)
                sheet, y = [], 0.0
            y += row["before"] if sheet else 0
            sheet.append((y, row))
            y += row["high"]
        k = end + 1
    return sheets + [sheet] if sheet else sheets


def layout(recipes, wide, high, dpi):
    """Every sheet's lines for these recipes, on paper with this much room (in dots). -> [{"rows", "foot"}]"""
    let, out = Letters(dpi), []
    foot = 9 * 2.2 * dpi / 72
    for r in recipes:
        got = None
        # one column is easiest to follow while cooking, so two only when that's what makes it one
        # sheet, and only when each has room for words
        ways = [False] + ([True] if len(r["ingredients"]) >= 6 and wide >= 5 * dpi else [])
        for two, size in ((two, size) for two in ways for size in SIZES):
            sheets = _sheets(_rows(r, size, wide, let, two), high)
            if len(sheets) <= 1:
                got = sheets
                break
        if got is None:             # more than a sheet: an easy size, with room for "page 1 of 2"
            got = _sheets(_rows(r, USUAL, wide, let), high - foot)
        for n, rows in enumerate(got, 1):
            name = f"{r['title']}   \u00b7   " if r["title"] else ""
            out.append({"rows": rows, "foot": f"{name}Page {n} of {len(got)}" if len(got) > 1 else ""})
    return out, let


def draw(recipes, paper):
    """Each sheet as a grey picture of the part of the paper the printer can print on.
    paper: {"wide", "high": that part; "left", "top", "right", "bottom": how much of the margin is
    inside it}, all in inches, and "dpi"."""
    from PIL import Image, ImageDraw
    dpi = min(MOST_DPI, paper["dpi"])
    dots = lambda inches: round(inches * dpi)       # noqa: E731
    W, H = max(1, dots(paper["wide"])), max(1, dots(paper["high"]))
    left, top = dots(paper["left"]), dots(paper["top"])
    wide, high = W - left - dots(paper["right"]), H - top - dots(paper["bottom"])
    sheets, let = layout(recipes, max(dpi, wide), max(dpi, high), dpi)
    for sheet in sheets:
        im = Image.new("L", (W, H), 255)
        d = ImageDraw.Draw(im)

        def words(x, base, text, name, points, shade):
            for font, part in let.runs(text, name, points):
                d.text((x, base), part, font=font, fill=shade, anchor="ls")     # all on one line, whatever the font
                x += font.getlength(part)
        for y, row in sheet["rows"]:
            base = top + y + row["high"] * 0.74
            for x, text, name, points, shade in row["parts"]:
                words(left + x, base, text, name, points, shade)
        if sheet["foot"]:
            base = top + high
            d.line((left, base - dots(0.2), left + wide, base - dots(0.2)), fill=LINE, width=max(1, dots(0.005)))
            text = sheet["foot"]
            while let.width(text, SANS, 8.5) > wide and len(text) > 20:
                text = "\u2026" + text.lstrip("\u2026")[1:]
            words(left, base, text, SANS, 8.5, GREY)
        yield im


# ---------------------------------------------------------------------------
# Windows printing
# ---------------------------------------------------------------------------
class _DocInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", ctypes.c_wchar_p), ("lpszOutput", ctypes.c_wchar_p),
                ("lpszDatatype", ctypes.c_wchar_p), ("fwType", ctypes.c_uint32)]


def _windows():
    if os.name != "nt":
        raise hand.HandError("Printing only works on Windows. Save the recipe and print it from there.")
    gdi, spool = ctypes.WinDLL("gdi32", use_last_error=True), ctypes.WinDLL("winspool.drv", use_last_error=True)
    P, I, S = ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p
    for lib, name, gives, takes in (
            (gdi, "CreateDCW", P, (S, S, S, P)), (gdi, "DeleteDC", I, (P,)), (gdi, "GetDeviceCaps", I, (P, I)),
            (gdi, "StartDocW", I, (P, ctypes.POINTER(_DocInfo))), (gdi, "EndDoc", I, (P,)), (gdi, "AbortDoc", I, (P,)),
            (gdi, "StartPage", I, (P,)), (gdi, "EndPage", I, (P,)),
            (spool, "GetDefaultPrinterW", I, (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)))):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = gives, takes
    return gdi, spool


def default_printer():
    """The default printer's name, or "" when there isn't one."""
    _, spool = _windows()
    size = ctypes.c_uint32(0)
    spool.GetDefaultPrinterW(None, ctypes.byref(size))
    if not size.value:
        return ""
    name = ctypes.create_unicode_buffer(size.value)
    return name.value if spool.GetDefaultPrinterW(name, ctypes.byref(size)) else ""


def _paper(gdi, dc):
    """What this printer prints on (see draw), and its printable part in its own dots."""
    cap = lambda n: gdi.GetDeviceCaps(dc, n)        # noqa: E731
    dpi_x, dpi_y, dots_x, dots_y = cap(88), cap(90), cap(8), cap(10)
    if min(dpi_x, dpi_y, dots_x, dots_y) <= 0:
        raise hand.HandError("The printer didn't say what paper it has. Check it's turned on, then try again.")
    full_x, full_y = max(cap(110), dots_x) / dpi_x, max(cap(111), dots_y) / dpi_y
    edge_x, edge_y = max(0, cap(112)) / dpi_x, max(0, cap(113)) / dpi_y
    wide, high = dots_x / dpi_x, dots_y / dpi_y
    margin = min(0.75, full_x * 0.09, full_y * 0.09)        # less on small paper, such as recipe cards
    return {"dpi": min(dpi_x, dpi_y), "wide": wide, "high": high,
            "left": max(0.0, margin - edge_x), "top": max(0.0, margin - edge_y),
            "right": max(0.0, margin - (full_x - edge_x - wide)),
            "bottom": max(0.0, margin - (full_y - edge_y - high))}, (dots_x, dots_y)


def send(recipes, printer=None, output=None):
    """Print these recipes (layouts recipes). -> the printer's name. printer: the default one unless
    it's named; output: a file for the printer to print into (only the tests use these two)."""
    recipes = list(recipes)
    if not recipes:
        raise hand.HandError("There's no recipe here to print yet.")
    gdi, _ = _windows()
    printer = printer or default_printer()
    if not printer:
        raise hand.HandError("This PC doesn't have a default printer. Open Windows Settings, go to Bluetooth & "
                             "devices, then Printers & scanners, and choose one.")
    trouble = hand.HandError(f"Couldn't print on {printer}. Check that it's turned on and has paper, then try again.")
    dc = gdi.CreateDCW("WINSPOOL", printer, None, None)
    if not dc:
        raise trouble
    try:
        from PIL import ImageWin
        paper, dots = _paper(gdi, dc)
        name = next((r["title"] for r in recipes if r["title"]), "Recipe")
        info = _DocInfo(ctypes.sizeof(_DocInfo), name[:100], output, None, 0)
        ctypes.set_last_error(0)
        if gdi.StartDocW(dc, ctypes.byref(info)) <= 0:
            raise Canceled() if ctypes.get_last_error() == 1223 else trouble
        try:
            for sheet in draw(recipes, paper):
                if gdi.StartPage(dc) <= 0:
                    raise trouble
                ImageWin.Dib(sheet).draw(ImageWin.HDC(dc), (0, 0, *dots))
                if gdi.EndPage(dc) <= 0:
                    raise trouble
        except BaseException:
            gdi.AbortDoc(dc)            # never half a recipe
            raise
        if gdi.EndDoc(dc) <= 0:
            raise trouble
    finally:
        gdi.DeleteDC(dc)
    return printer


# ---------------------------------------------------------------------------
# a small program of its own
# ---------------------------------------------------------------------------
def print_apart(recipes, printer=None, output=None):
    """send(), in a program of its own, so nothing a printer's driver does can close Transcribe. It waits
    as long as it takes: Print to PDF asks where to save."""
    if not recipes:
        raise hand.HandError("There's no recipe here to print yet.")
    # the window may run as Transcribe.exe (launcher.pyw), which has no python.exe beside it
    py = next((p for p in (Path(sys.prefix) / "Scripts" / "python.exe", Path(sys.prefix) / "python.exe",
                           Path(sys.executable).with_name("python.exe")) if p.exists()), Path(sys.executable))
    flags = {}
    if os.name == "nt":
        flags["creationflags"] = 0x08000000                     # no black window
        try:            # the printer's own window may come to the front
            ctypes.WinDLL("user32").AllowSetForegroundWindow(ctypes.c_uint32(0xFFFFFFFF))
        except (OSError, AttributeError):
            pass
    job = json.dumps({"recipes": recipes, "printer": printer, "output": output})
    try:
        r = subprocess.run([str(py), "-B", str(Path(__file__).resolve())],
                           input=job.encode("ascii"), capture_output=True, **flags)
        said = json.loads(r.stdout.decode("ascii").strip().splitlines()[-1])
    except (OSError, ValueError, IndexError):
        raise hand.HandError("The printer had a problem and nothing may have printed. Check that it's turned on "
                             "and has paper, then try again.") from None
    if said.get("canceled"):
        raise Canceled()
    if said.get("trouble"):
        raise hand.HandError(said["trouble"])
    return said["printer"]


def main():
    try:
        job = json.loads(sys.stdin.buffer.read())
        if os.name == "nt":
            ctypes.WinDLL("ole32").CoInitializeEx(None, 2)      # some drivers' windows need it
        said = {"printer": send(job["recipes"], job.get("printer"), job.get("output"))}
    except hand.HandError as ex:
        said = {"trouble": str(ex)}
    except Exception as ex:
        if type(ex).__name__ == "Canceled":
            said = {"canceled": True}
        else:
            said = {"trouble": "Couldn't print this recipe. Check that the printer is turned on, then try again."}
    sys.stdout.write("\n" + json.dumps(said) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
