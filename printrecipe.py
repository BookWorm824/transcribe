# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: print just the recipe (the owner, 2026-11-30: "add a print this page button so people
can print just the recipe using their default printer"; then "it needs to pop up the screen": Windows'
own print window, with the default printer picked, to choose the printer, copies and so on). That
window has a preview (winprint.py); choose() is the older one, for a computer that can't show it.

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
import pagefonts

FONTS = Path(os.environ.get("WINDIR") or r"C:\Windows") / "Fonts"
# the look, then others to look in for a letter it doesn't have (a fraction must never be a box)
SERIF, SERIF_BOLD, SANS = "georgia.ttf", "georgiab.ttf", "segoeui.ttf"
OTHERS = ("segoeui.ttf", "seguisym.ttf", "arial.ttf", "msgothic.ttc", "malgun.ttf", "msyh.ttc", "Nirmala.ttf")
# of the words, in points, when they haven't picked a size: the first that fits one sheet, else the usual
SIZES = (float(pagefonts.SIZE), 13.0, 12.0, 11.5, 11.0, 10.5, 10.0, 9.5)
USUAL = SIZES[0]
TWO_COLUMNS = tuple(n for n in SIZES if n <= 11.5)      # bigger, and amounts don't fit on their line
MOST_DPI = 300
BLACK, GREY, LINE = 0, 95, 170


class Canceled(Exception):
    """They closed the printer's own window (Print to PDF asks where to save)."""


# ---------------------------------------------------------------------------
# letters
# ---------------------------------------------------------------------------
class Letters:
    """Fonts at one size of sheet. Words are drawn in runs, each in the first font that has its letters."""

    def __init__(self, dpi, look=None):
        self.dpi, self.fonts, self.has, self.wide = dpi, {}, {}, {}
        # the font they chose for the page, if they did
        files = pagefonts.FONTS.get((look or {}).get("font"))
        self.words, self.heads = (files[0], files[1]) if files else (SANS, SERIF_BOLD)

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
    amounts = [let.width(a, let.words, size) for a, _ in items if a]
    col = max([w + gap for w in amounts if w + gap <= most] or ([most] if amounts else [0]))
    out = []
    for amount, item in items:
        left = let.wrap(amount, let.words, size, max(1, col - gap)) if amount else []
        right = let.wrap(item, let.words, size, wide - col)
        many = max(len(left), len(right))
        for k in range(many):
            out.append(([(x, side[k], let.words, size, BLACK) for x, side in ((0, left), (col, right)) if k < len(side)],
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
        add([(0, text, let.heads, size * 1.22, BLACK)], size * 1.8 * px, size * 1.0, True)

    for line in let.wrap(r["title"], let.heads, size * 1.95, wide) if r["title"] else []:
        add([(0, line, let.heads, size * 1.95, BLACK)], size * 2.5 * px, keep=True)
    about = "   \u00b7   ".join(f"{n}: {r[k]}" for n, k in (("From", "from"), ("Makes", "makes")) if r[k])
    for text in (about, r["link"]):
        for line in let.wrap(text, let.words, size * 0.86, wide) if text else []:
            add([(0, line, let.words, size * 0.86, GREY)], size * 1.25 * px, keep=True)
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
            col = let.width("00. ", let.words, size)
            lines = let.wrap(text, let.words, size, wide - col)
            for k, line in enumerate(lines):
                add(([(0, number, let.words, size, BLACK)] if k == 0 else []) + [(col, line, let.words, size, BLACK)],
                    before=size * 0.4 if k == 0 and n > 1 else 0,
                    # a step of a few lines is never split; a long one never leaves one line alone
                    keep=k + 1 < len(lines) and (len(lines) <= 8 or k == 0 or k == len(lines) - 2))
    if r["notes"]:
        heading("Notes")
        for text in r["notes"].split("\n"):
            for line in let.wrap(text, let.words, size, wide):
                add([(0, line, let.words, size, BLACK)])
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


def layout(recipes, wide, high, dpi, look=None):
    """Every sheet's lines for these recipes, on paper with this much room (in dots). look: the font and
    size they chose for the page ({"font", "size"}, either may be left out). -> [{"rows", "foot"}]"""
    let, out = Letters(dpi, look), []
    size_ = (look or {}).get("size")
    sizes, usual = ((size_,), size_) if size_ else (SIZES, USUAL)
    foot = 9 * 2.2 * dpi / 72
    for r in recipes:
        got = None
        # one column is easiest to follow while cooking, so two only when that's what makes it one
        # sheet, and only when each has room for words
        ways = [False] + ([True] if len(r["ingredients"]) >= 6 and wide >= 5 * dpi else [])
        for two, size in ((two, size) for two in ways for size in (sizes if size_ or not two else TWO_COLUMNS)):
            sheets = _sheets(_rows(r, size, wide, let, two), high)
            if len(sheets) <= 1:
                got = sheets
                break
        if got is None:             # more than a sheet: an easy size, with room for "page 1 of 2"
            got = _sheets(_rows(r, usual, wide, let), high - foot)
        for n, rows in enumerate(got, 1):
            name = f"{r['title']}   \u00b7   " if r["title"] else ""
            out.append({"rows": rows, "foot": f"{name}Page {n} of {len(got)}" if len(got) > 1 else ""})
    return out, let


def draw(recipes, paper, look=None):
    """Each sheet as a grey picture of the part of the paper the printer can print on.
    paper: {"wide", "high": that part; "left", "top", "right", "bottom": how much of the margin is
    inside it}, all in inches, and "dpi"."""
    from PIL import Image, ImageDraw
    dpi = min(MOST_DPI, paper["dpi"])
    dots = lambda inches: round(inches * dpi)       # noqa: E731
    W, H = max(1, dots(paper["wide"])), max(1, dots(paper["high"]))
    left, top = dots(paper["left"]), dots(paper["top"])
    wide, high = W - left - dots(paper["right"]), H - top - dots(paper["bottom"])
    sheets, let = layout(recipes, max(dpi, wide), max(dpi, high), dpi, look)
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
NO_PRINTER = ("This PC doesn't have a default printer. Open Windows Settings, go to Bluetooth & "
              "devices, then Printers & scanners, and choose one.")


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


class _PrintWindow(ctypes.Structure):
    """PRINTDLGEXW"""
    _fields_ = [("size", ctypes.c_uint32), ("owner", ctypes.c_void_p), ("mode", ctypes.c_void_p),
                ("names", ctypes.c_void_p), ("dc", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                ("flags2", ctypes.c_uint32), ("leave_out", ctypes.c_uint32), ("ranges", ctypes.c_uint32),
                ("most_ranges", ctypes.c_uint32), ("range_list", ctypes.c_void_p), ("first", ctypes.c_uint32),
                ("last", ctypes.c_uint32), ("copies", ctypes.c_uint32), ("program", ctypes.c_void_p),
                ("template", ctypes.c_wchar_p), ("callback", ctypes.c_void_p), ("more_pages", ctypes.c_uint32),
                ("page_list", ctypes.c_void_p), ("start", ctypes.c_uint32), ("result", ctypes.c_uint32)]


def copies_by(wanted, printer_can):
    """Who makes the copies. -> (how many times the printer is told to print each page, how many times
    Transcribe sends them). Only one of them, or they'd be multiplied: on 2026-11-30, 2 copies came out
    as 4, because Print to PDF says it can't make copies, then makes them."""
    wanted = max(1, min(999, wanted))
    return (wanted, 1) if printer_can >= wanted else (1, wanted)


# where things are in Windows' DEVMODEW, and which of its settings count
COPIES_AT, DUPLEX_AT, COLLATE_AT, FIELDS_AT, COPIES_SET, DUPLEX_SET, COLLATE_SET = 86, 94, 100, 72, 0x100, 0x1000, 0x8000


def _set_copies(spool, printer, mode, many):
    """The settings they chose (DEVMODEW, as bytes), with this many copies. The driver goes over them, as
    it keeps some settings in a part of its own."""
    both = ctypes.create_string_buffer(mode, len(mode))
    fields = ctypes.c_uint32.from_buffer(both, FIELDS_AT)
    ctypes.c_int16.from_buffer(both, COPIES_AT).value = many
    fields.value |= COPIES_SET
    if many > 1:
        ctypes.c_int16.from_buffer(both, COLLATE_AT).value = 1
        fields.value |= COLLATE_SET
    handle = ctypes.c_void_p()
    if not spool.OpenPrinterW(printer, ctypes.byref(handle), None):
        return both
    try:
        size = spool.DocumentPropertiesW(None, handle, printer, None, None, 0)
        if size <= 0:
            return both
        out = ctypes.create_string_buffer(max(size, len(mode)))
        return out if spool.DocumentPropertiesW(None, handle, printer, out, both, 2 | 8) == 1 else both
    finally:
        spool.ClosePrinter(handle)


def sheets_for(recipes, size, look=None):
    """Each sheet, for the paper Windows' print window says (winprint.PageSize)."""
    full_x, full_y, edge_x, edge_y = (v / 96 for v in (size.wide, size.high, size.left, size.top))
    wide, high = size.part_wide / 96, size.part_high / 96
    margin = min(0.75, full_x * 0.09, full_y * 0.09)        # as in _paper
    return list(draw(recipes, {"dpi": min(size.dpi_x, size.dpi_y) or MOST_DPI, "wide": wide, "high": high,
                               "left": max(0.0, margin - edge_x), "top": max(0.0, margin - edge_y),
                               "right": max(0.0, margin - (full_x - edge_x - wide)),
                               "bottom": max(0.0, margin - (full_y - edge_y - high))}, look))


def choose(owner=0):
    """Windows' print window, over Transcribe's (owner). -> (what to draw on, the printer's name, how many
    times to send the pages, does it print on both sides?); Canceled when they close it."""
    gdi, spool = _windows()
    user, com, kernel = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "comdlg32", "kernel32"))
    P, I, U, W = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_wchar_p
    for lib, name, gives, takes in (
            (user, "IsWindow", I, (P,)), (user, "GetWindowRect", I, (P, P)), (user, "DestroyWindow", I, (P,)),
            (user, "CreateWindowExW", P, (U, W, W, U, I, I, I, I, P, P, P, P)), (user, "SetForegroundWindow", I, (P,)),
            (user, "ShowWindow", I, (P, I)), (com, "PrintDlgExW", ctypes.c_long, (P,)),
            (com, "CommDlgExtendedError", U, ()), (kernel, "GlobalSize", ctypes.c_size_t, (P,)),
            (spool, "OpenPrinterW", I, (W, P, P)), (spool, "ClosePrinter", I, (P,)),
            (spool, "DocumentPropertiesW", ctypes.c_long, (P, P, W, P, P, U)),
            (spool, "DeviceCapabilitiesW", I, (W, W, ctypes.c_uint16, P, P)),
            (kernel, "GlobalLock", P, (P,)), (kernel, "GlobalUnlock", I, (P,)), (kernel, "GlobalFree", P, (P,))):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = gives, takes
    if not owner or not user.IsWindow(owner):
        owner = 0
    # the print window needs one of this program's own windows to belong to. This one is a dot in the
    # middle of Transcribe's, and belongs to it, so the print window opens there and stays in front
    r = (ctypes.c_long * 4)(0, 0, 0, 0)
    if owner:
        user.GetWindowRect(owner, ctypes.byref(r))
    own = user.CreateWindowExW(0x80, "STATIC", "Transcribe", 0x80000000, (r[0] + r[2]) // 2, (r[1] + r[3]) // 2, 1, 1,
                               owner or None, None, None, None)
    user.ShowWindow(own, 5)
    user.SetForegroundWindow(own)
    # COLLATE, and no choosing pages: a recipe is nearly always one sheet
    ask = _PrintWindow(size=ctypes.sizeof(_PrintWindow), owner=own, flags=0x10 | 0x4 | 0x8 | 0x800000,
                       copies=1, start=0xFFFFFFFF)
    try:
        failed = com.PrintDlgExW(ctypes.byref(ask))
        if failed:
            if com.CommDlgExtendedError() in (0x1007, 0x1008):      # no printers, or no default one
                raise hand.HandError(NO_PRINTER)
            raise hand.HandError("Windows couldn't open its print window. Try again. If it still doesn't open, "
                                 "click \u201cSave as PDF\u201d and print that.")
        if ask.result != 1 or not ask.names or not ask.mode:
            raise Canceled()
        at = kernel.GlobalLock(ask.names)
        name, port = (ctypes.wstring_at(at + 2 * ctypes.c_uint16.from_address(at + k).value) for k in (2, 4))
        kernel.GlobalUnlock(ask.names)
        at = kernel.GlobalLock(ask.mode)
        mode = ctypes.string_at(at, kernel.GlobalSize(ask.mode))
        kernel.GlobalUnlock(ask.mode)
        said = lambda k, bit: int.from_bytes(mode[k:k + 2], "little") if (          # noqa: E731
            int.from_bytes(mode[FIELDS_AT:FIELDS_AT + 4], "little") & bit) else 1
        wanted = max(ask.copies, said(COPIES_AT, COPIES_SET))
        told, times = copies_by(wanted, spool.DeviceCapabilitiesW(name, port, 18, None, None))
        mode_ = _set_copies(spool, name, mode, told)
        return gdi.CreateDCW("WINSPOOL", name, None, mode_), name, times, said(DUPLEX_AT, DUPLEX_SET) > 1
    finally:
        for x in (ask.mode, ask.names):
            if x:
                kernel.GlobalFree(x)
        user.DestroyWindow(own)


def _note(ex):
    """Why it couldn't print the usual way, for looking into later. Nothing about the recipe."""
    try:
        hand.APP_DATA.mkdir(parents=True, exist_ok=True)
        (hand.APP_DATA / "print_note.txt").write_text(f"{type(ex).__name__}: {ex}\n", encoding="utf8")
    except OSError:
        pass


def send(recipes, printer=None, output=None, look=None, owner=None):
    """Print these recipes (layouts recipes). -> the printer's name. owner: Transcribe's window, to ask
    in the print window first. Without it nothing's asked: it goes to the default printer unless
    it's named. output: a file for the printer to print into (only the tests use these two). look:
    see layout."""
    recipes = list(recipes)
    if not recipes:
        raise hand.HandError("There's no recipe here to print yet.")
    gdi, _ = _windows()
    times, both_sides = 1, False
    if owner is not None:
        import winprint
        title = next((r["title"] for r in recipes if r["title"]), "Recipe")
        try:
            if winprint.show(title, lambda size: sheets_for(recipes, size, look), owner) == "canceled":
                raise Canceled()
            return "the printer"
        except winprint.Trouble as ex:
            _note(ex)                   # nothing was printed: the older window instead
        except winprint.NotSent as ex:
            _note(ex)
            raise hand.HandError("Nothing printed. If you didn't cancel it, check that the printer is turned on and "
                                 "has paper, then try again.") from None
        except RuntimeError as ex:
            _note(ex)
            raise hand.HandError("The printer had a problem and it may not have printed. Check that it's turned on "
                                 "and has paper, then try again.") from None
        dc, printer, times, both_sides = choose(owner)
    else:
        printer = printer or default_printer()
        if not printer:
            raise hand.HandError(NO_PRINTER)
        dc = gdi.CreateDCW("WINSPOOL", printer, None, None)
    trouble = hand.HandError(f"Couldn't print on {printer}. Check that it's turned on and has paper, then try again.")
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
            sheets = draw(recipes, paper, look)
            if times > 1:
                sheets = list(sheets)
                # a copy never starts on the back of another's last sheet
                sheets = (sheets + ([None] if both_sides and len(sheets) % 2 else [])) * (times - 1) + sheets
            for sheet in sheets:
                if gdi.StartPage(dc) <= 0:
                    raise trouble
                if sheet is not None:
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
def _program():
    """What runs the small program. Windows puts its name on the print window, so it's Transcribe's own
    Transcribe.exe when there is one (launcher.py only makes it where Windows lets it run), else Python."""
    here = Path(sys.executable)
    names = [here] if here.name.lower() == "transcribe.exe" else []
    names.append(Path(sys.prefix) / "Transcribe" / "Transcribe.exe")
    return next((p for p in names if p.exists() and (p.parent / "made.txt").exists()), None)


def print_apart(recipes, printer=None, output=None, look=None, owner=None):
    """send(), in a program of its own, so nothing a printer's driver does can close Transcribe. It waits
    as long as it takes: Print to PDF asks where to save."""
    if not recipes:
        raise hand.HandError("There's no recipe here to print yet.")
    # the window may run as Transcribe.exe (launcher.pyw), which has no python.exe beside it
    py = (_program() if owner is not None else None) or next((p for p in (Path(sys.prefix) / "Scripts" / "python.exe", Path(sys.prefix) / "python.exe",
                           Path(sys.executable).with_name("python.exe")) if p.exists()), Path(sys.executable))
    flags = {}
    if os.name == "nt":
        flags["creationflags"] = 0x08000000                     # no black window
        try:            # the printer's own window may come to the front
            ctypes.WinDLL("user32").AllowSetForegroundWindow(ctypes.c_uint32(0xFFFFFFFF))
        except (OSError, AttributeError):
            pass
    job = json.dumps({"recipes": recipes, "printer": printer, "output": output, "look": look, "owner": owner})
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
            try:
                ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)       # so its windows aren't blurry
            except (OSError, AttributeError):
                pass
            ctypes.WinDLL("ole32").CoInitializeEx(None, 2)      # some drivers' windows need it
            ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("BookWorm824.Transcribe"))
        said = {"printer": send(job["recipes"], job.get("printer"), job.get("output"), job.get("look"), job.get("owner"))}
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
