# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: a PDF of typeset pages (the owner, 2026-11-30: "where it says save to text, can that go
away and we save to pdf instead"). Its words are real text, so it can be searched and copied from, and
the letters used are put in the file from this PC's own fonts, so it looks the same everywhere. It's
written here, so no extra program or library is needed (the PDF page reader's own way of adding text
turns spaces and hyphens into ones a search can't find). Charts and pictures are cut from the scan, as
for Word."""
import os
import re
import struct
import zlib
from pathlib import Path

import documents
import pagefonts
import wordfile

WIDE, HIGH, EDGE = 612.0, 792.0, 72.0           # a letter page, in points, and its margins
ROOM = WIDE - 2 * EDGE
# bold and italic together pick one of four
PEN = ("segoepr.ttf", "segoeprb.ttf", "segoepr.ttf", "segoeprb.ttf")
# for letters those don't have, the first one that does
OTHERS = ("segoeui.ttf", "arial.ttf", "seguisym.ttf", "malgun.ttf", "msgothic.ttc", "msyh.ttc", "simsun.ttc",
          "Nirmala.ttc", "Nirmala.ttf", "seguiemj.ttf")
INK, GREY, PEN_INK, RED = (25, 25, 25), (89, 89, 89), (31, 56, 100), (156, 28, 28)
# (at pagefonts.DRAWN_AT; see Paper.k) size, bold, italic, colour, left, first line's extra, right, space before, after, centred
LOOKS = {"title": (20, 1, 0, INK, 0, 0, 0, 0, 10, True), "h1": (15, 1, 0, INK, 0, 0, 0, 12, 5, False),
         "h2": (12.5, 1, 0, INK, 0, 0, 0, 8, 4, False), "p": (11, 0, 0, INK, 0, 0, 0, 0, 8, False),
         "center": (11, 0, 0, INK, 0, 0, 0, 0, 6, True), "bullet": (11, 0, 0, INK, 36, -15, 0, 0, 4, False),
         "num": (11, 0, 0, INK, 36, -18, 0, 0, 4, False), "quote": (11, 0, 1, INK, 36, 0, 36, 2, 9, False),
         "cap": (10, 0, 1, INK, 0, 0, 0, 2, 10, False), "note": (9, 0, 0, INK, 0, 0, 0, 0, 4, False),
         "head": (9, 0, 0, GREY, 0, 0, 0, 0, 4, False), "foot": (9, 0, 0, GREY, 0, 0, 0, 6, 0, False),
         "hand": (11, 0, 0, PEN_INK, 0, 0, 0, 0, 7, False), "stamp": (11, 1, 0, RED, 0, 0, 0, 0, 2, False),
         "line": (11, 0, 0, INK, 0, 0, 0, 0, 0, False)}
TALL = 1.36             # from one line to the next, in letter heights
TOP = 0.95              # from the top of a line down to the line its letters stand on


class Face:
    """A font file: which letters it has, and how wide each is."""

    def __init__(self, path):
        data = Path(path).read_bytes()
        at = struct.unpack(">I", data[12:16])[0] if data[:4] == b"ttcf" else 0
        count = struct.unpack(">H", data[at + 4:at + 6])[0]
        tables = {}
        for n in range(count):
            tag, _, start, size = struct.unpack(">4sIII", data[at + 12 + n * 16:at + 28 + n * 16])
            tables[tag] = data[start:start + size]
        self.tables = tables
        self.em = struct.unpack(">H", tables[b"head"][18:20])[0]
        many = struct.unpack(">H", tables[b"hhea"][34:36])[0]
        self.wide = struct.unpack(f">{many * 2}H", tables[b"hmtx"][:many * 4])[::2]
        self.glyphs = self._letters(tables[b"cmap"])

    def only(self, used):
        """This font with only these glyphs (and the parts they're made of), as a file of its own."""
        t = dict(self.tables)
        many = struct.unpack(">H", t[b"maxp"][4:6])[0]
        if struct.unpack(">h", t[b"head"][50:52])[0]:
            where = struct.unpack(f">{many + 1}I", t[b"loca"][:(many + 1) * 4])
        else:
            where = [x * 2 for x in struct.unpack(f">{many + 1}H", t[b"loca"][:(many + 1) * 2])]
        glyf, want, look = t[b"glyf"], {0}, [0, *used]
        while look:
            g = look.pop()
            if g >= many:
                continue
            want.add(g)
            one = glyf[where[g]:where[g + 1]]
            if len(one) > 10 and struct.unpack(">h", one[:2])[0] < 0:       # made of other glyphs
                k, more = 10, True
                while more:
                    flags, part = struct.unpack(">HH", one[k:k + 4])
                    if part not in want:
                        look.append(part)
                    k += 4 + (4 if flags & 1 else 2) + (2 if flags & 8 else 4 if flags & 64 else 8 if flags & 128 else 0)
                    more = flags & 32
        out, places = bytearray(), []
        for g in range(many):
            places.append(len(out))
            if g in want:
                out += glyf[where[g]:where[g + 1]]
                out += b"\0" * (-len(out) % 4)
        places.append(len(out))
        t[b"glyf"], t[b"loca"] = bytes(out), struct.pack(f">{many + 1}I", *places)
        t[b"head"] = t[b"head"][:8] + b"\0\0\0\0" + t[b"head"][12:50] + struct.pack(">h", 1) + t[b"head"][52:]
        keep = (b"head", b"hhea", b"hmtx", b"maxp", b"loca", b"glyf", b"cvt ", b"fpgm", b"prep")
        tables, n, power = {k: t[k] for k in keep if k in t}, 0, 1
        n = len(tables)
        while power * 2 <= n:
            power *= 2
        head = b"\0\1\0\0" + struct.pack(">HHHH", n, power * 16, power.bit_length() - 1, n * 16 - power * 16)
        at, where, body = 12 + n * 16, b"", b""
        for tag in sorted(tables):
            data = tables[tag]
            padded = data + b"\0" * (-len(data) % 4)
            check = sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF
            where += struct.pack(">4sIII", tag, check, at + len(body), len(data))
            body += padded
        return head + where + body

    @staticmethod
    def _letters(cmap):
        best = None
        for n in range(struct.unpack(">H", cmap[2:4])[0]):
            who, how, at = struct.unpack(">HHI", cmap[4 + n * 8:12 + n * 8])
            form = struct.unpack(">H", cmap[at:at + 2])[0]
            if form in (4, 12) and (who, how) in ((3, 10), (3, 1), (0, 3), (0, 4)):
                best = max(best or (0, 0), (form, at))
        out = {}
        if not best:
            return out
        form, at = best
        if form == 12:
            for n in range(struct.unpack(">I", cmap[at + 12:at + 16])[0]):
                a, b, g = struct.unpack(">III", cmap[at + 16 + n * 12:at + 28 + n * 12])
                out.update((c, g + c - a) for c in range(a, b + 1))
            return out
        segs = struct.unpack(">H", cmap[at + 6:at + 8])[0] // 2
        part = lambda k, sign="H": struct.unpack(f">{segs}{sign}", cmap[k:k + segs * 2])         # noqa: E731
        ends, starts = part(at + 14), part(at + 16 + segs * 2)
        moves, ranges = part(at + 16 + segs * 4, "h"), part(at + 16 + segs * 6)
        for n in range(segs):
            for c in range(starts[n], min(ends[n], 0xFFFE) + 1):
                if ranges[n]:
                    k = at + 16 + segs * 6 + n * 2 + ranges[n] + (c - starts[n]) * 2
                    g = struct.unpack(">H", cmap[k:k + 2])[0] if k + 2 <= len(cmap) else 0
                    g = (g + moves[n]) & 0xFFFF if g else 0
                else:
                    g = (c + moves[n]) & 0xFFFF
                if g:
                    out[c] = g
        return out

    def width(self, text):
        last = len(self.wide) - 1
        return sum(self.wide[min(self.glyphs.get(ord(c), 0), last)] for c in text) / self.em


_faces = {}


def _face(name):
    if name not in _faces:
        try:
            face = Face(pagefonts.FOLDER / name)
            _faces[name] = face if b"glyf" in face.tables and b"loca" in face.tables else None
        except (OSError, struct.error, KeyError, IndexError):
            _faces[name] = None
    return _faces[name]


def _which(ch, names):
    for name in names:
        face = _face(name)
        if face and ord(ch) in face.glyphs:
            return name
    return None


def _pieces(text, style, bold, italic, book):
    """Words -> [(words, font's name)]: each letter in a font that has it."""
    set_, k = PEN if style == "hand" else book, bold + 2 * italic
    names = [n for n in (set_[k], book[k], book[0], *OTHERS) if _face(n)]
    out = []
    for ch in text:
        name = out[-1][1] if ch == " " and out else _which(ch, names)
        if name is None:
            if ord(ch) in (0xFE0E, 0xFE0F, 0x200B, 0x200D, 0xFEFF, 0xAD):
                continue                        # these never show
            ch, name = "\ufffd" if _which("\ufffd", names) else "?", _which("\ufffd", names) or names[0]
        if out and out[-1][1] == name:
            out[-1][0] += ch
        else:
            out.append([ch, name])
    return out


def _clean(text):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]", "", text.replace("\t", "    ").replace("\xa0", " "))


def _measure(pieces, size):
    return sum(_face(name).width(text) for text, name in pieces) * size


def _wrap(words, style, size, bold, italic, wide, book, first=0.0):
    """Words (with their bold and italic marks) -> lines that fit. Each is [(words, font's name)]."""
    atoms = []              # (text, is it a gap?, pieces, how wide)
    for said, b, i in documents.runs(words):
        for text in re.findall(r" +|[^ ]+", _clean(said)):
            p = _pieces(text, style, int(bold or b), int(italic or i), book)
            atoms.append((text[:1] == " ", p, _measure(p, size)))
    # pieces of one word (some bold, some not) stay together
    units, n = [], 0
    while n < len(atoms):
        k = n + 1
        while k < len(atoms) and atoms[k][0] == atoms[n][0] and not atoms[n][0]:
            k += 1
        units.append((atoms[n][0], [x for a in atoms[n:k] for x in a[1]], sum(a[2] for a in atoms[n:k])))
        n = k
    lines, now, used, room = [], [], 0.0, wide - first
    for gap, pieces, w in units:
        if gap:
            if now or not lines:        # spaces at the start of a paragraph are its indent
                now, used = now + pieces, used + w
            continue
        if used + w > room and any(t.strip() for t, _ in now):
            lines.append(now)
            now, used, room = [], 0.0, wide
        if used + w > room:             # one long word: broken where it has to be
            for text, name in pieces:
                for ch in text:
                    cw = _face(name).width(ch) * size
                    if used + cw > room and now:
                        lines.append(now)
                        now, used, room = [], 0.0, wide
                    now, used = now + [[ch, name]], used + cw
            continue
        now, used = now + pieces, used + w
    lines.append(now)
    out = []
    for line in lines:                  # neighbours in one font are one piece
        joined = []
        for text, name in line:
            if joined and joined[-1][1] == name:
                joined[-1][0] += text
            else:
                joined.append([text, name])
        if joined:
            joined[-1][0] = joined[-1][0].rstrip(" ")
        out.append([p for p in joined if p[0]])
    return out


def _n(x):
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _said(text):
    """Words for the file's own details, such as its title."""
    return "<" + ("\ufeff" + text).encode("utf-16-be", "ignore").hex() + ">"


class Paper:
    """The pages. Nothing is written until save(), when it's known which letters are used."""

    def __init__(self, book, k):
        self.book, self.k = book, k             # the four font files, and how much bigger than in LOOKS
        self.pages, self.y = [], 0.0            # each page: (what's drawn, its pictures)
        self.used, self.pictures = {}, []       # font -> {glyph: letter}; [(JPEG, wide, high in dots)]

    def new_page(self):
        self.pages.append(([], []))
        self.y = EDGE

    def left(self):
        return HIGH - EDGE - self.y if self.pages else 0.0

    def need(self, high):
        if not self.pages or (high > self.left() + 0.01 and self.y > EDGE):
            self.new_page()
            return True
        return False

    def words(self, x, y, pieces, size, colour):
        """One line, from x, its letters standing on y (down from the top)."""
        draw = self.pages[-1][0]
        draw.append("BT " + " ".join(_n(c / 255) for c in colour) + " rg")
        at = 0.0
        for text, name in pieces:
            face = _face(name)
            used, said = self.used.setdefault(name, {}), []
            for ch in text:
                g = face.glyphs.get(ord(ch), 0)
                # two letters can share a shape (a space and a hard space): the one that's used is kept
                used.setdefault(g, ch)
                said.append(f"{g:04x}")
            draw.append(f"/{self._name(name)} {_n(size)} Tf 1 0 0 1 {_n(x + at)} {_n(HIGH - y)} Tm <{''.join(said)}> Tj")
            at += face.width(text) * size
        draw.append("ET")

    def _name(self, name):
        return "F" + str(list(self.used).index(name) + 1)

    def box(self, x, y, wide, high, fill=None, line=None):
        where = f"{_n(x)} {_n(HIGH - y - high)} {_n(wide)} {_n(high)} re"
        colour = lambda c: " ".join(_n(v / 255) for v in c)         # noqa: E731
        if fill:
            self.pages[-1][0].append(f"{colour(fill)} rg {where} f")
        if line:
            self.pages[-1][0].append(f"0.5 w {colour(line)} RG {where} S")

    def picture(self, jpeg, x, y, wide, high, dots):
        self.pictures.append((jpeg, *dots))
        n = len(self.pictures)
        self.pages[-1][0].append(f"q {_n(wide)} 0 0 {_n(high)} {_n(x)} {_n(HIGH - y - high)} cm /P{n} Do Q")
        self.pages[-1][1].append(n)

    def save(self, path, title=""):
        parts = [b"", b""]                      # the contents and the list of pages come first

        def add(text, data=None):
            text = text if isinstance(text, bytes) else text.encode("ascii")
            parts.append(text if data is None else text + b"\nstream\n" + data + b"\nendstream")
            return len(parts)

        def packed(data, more=""):
            small = zlib.compress(data, 9)
            return add(f"<< /Length {len(small)} /Filter /FlateDecode {more}>>", small)
        fonts = []
        for n, (name, used) in enumerate(self.used.items(), 1):
            face = _face(name)
            t, scale = face.tables, 1000 / face.em
            data = face.only(used)
            called = "".join(chr(65 + (n * k * 7) % 26) for k in range(1, 7)) + "+" + re.sub(r"\W", "", name.partition(".")[0])
            file = packed(data, f"/Length1 {len(data)} ")
            box = " ".join(str(round(v * scale)) for v in struct.unpack(">4h", t[b"head"][36:44]))
            up, down = (round(v * scale) for v in struct.unpack(">2h", t[b"hhea"][4:8]))
            about = add(f"<< /Type /FontDescriptor /FontName /{called} /Flags 4 /FontBBox [{box}] /ItalicAngle 0 "
                        f"/Ascent {up} /Descent {down} /CapHeight {up} /StemV 80 /FontFile2 {file} 0 R >>")
            last = len(face.wide) - 1
            wide = " ".join(f"{g} [{_n(face.wide[min(g, last)] * scale)}]" for g in sorted(used))
            inner = add(f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{called} /CIDSystemInfo << /Registry (Adobe) "
                        f"/Ordering (Identity) /Supplement 0 >> /FontDescriptor {about} 0 R /W [{wide}] /CIDToGIDMap /Identity >>")
            # what each shape says, so it can be searched and copied
            says = sorted(used.items())
            lists = "".join(f"{len(says[k:k + 100])} beginbfchar\n" + "".join(
                f"<{g:04x}> <{ch.encode('utf-16-be').hex()}>\n" for g, ch in says[k:k + 100]) + "endbfchar\n"
                for k in range(0, len(says), 100))
            reads = packed(("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CIDSystemInfo << /Registry "
                            "(Adobe) /Ordering (UCS) /Supplement 0 >> def\n/CMapName /Adobe-Identity-UCS def\n/CMapType 2 "
                            "def\n1 begincodespacerange\n<0000> <ffff>\nendcodespacerange\n" + lists + "endcmap\n"
                            "CMapName currentdict /CMap defineresource pop\nend\nend").encode("ascii"))
            fonts.append(add(f"<< /Type /Font /Subtype /Type0 /BaseFont /{called} /Encoding /Identity-H /DescendantFonts "
                             f"[{inner} 0 R] /ToUnicode {reads} 0 R >>"))
        pictures = [add(f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
                        f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg)} >>", jpeg)
                    for jpeg, w, h in self.pictures]
        all_fonts = " ".join(f"/F{n} {x} 0 R" for n, x in enumerate(fonts, 1))
        pages = []
        for draw, shown in self.pages:
            inside = packed("\n".join(draw).encode("ascii"))
            here = " ".join(f"/P{n} {pictures[n - 1]} 0 R" for n in shown)
            pages.append(add(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_n(WIDE)} {_n(HIGH)}] /Contents {inside} 0 R "
                             f"/Resources << /Font << {all_fonts} >> /XObject << {here} >> >> >>"))
        about = add(f"<< /Title {_said(title)} /Producer (Transcribe) >>")
        parts[0] = b"<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /DisplayDocTitle true >> >>"
        parts[1] = f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{p} 0 R' for p in pages)}] >>".encode("ascii")
        out, places = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"), []
        for n, part in enumerate(parts, 1):
            places.append(len(out))
            out += f"{n} 0 obj\n".encode("ascii") + part + b"\nendobj\n"
        start = len(out)
        out += f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n".encode("ascii")
        out += "".join(f"{p:010d} 00000 n \n" for p in places).encode("ascii")
        out += (f"trailer\n<< /Size {len(parts) + 1} /Root 1 0 R /Info {about} 0 R >>\nstartxref\n{start}\n%%EOF\n"
                ).encode("ascii")
        Path(path).write_bytes(out)


def _paragraph(paper, style, words):
    size, bold, italic, colour, *gaps, centre = LOOKS.get(style, LOOKS["p"])
    size, left, first, right, before, after = (v * paper.k for v in (size, *gaps))
    left, right = min(left, ROOM / 4), min(right, ROOM / 4)
    first = max(first, -left)
    if style == "bullet":
        words = "\u2022  " + words
    wide = ROOM - left - right
    lines = _wrap(words, style, size, bold, italic, wide, paper.book, first)
    step = size * TALL
    if paper.pages and paper.y > EDGE:
        paper.y += before
    # a heading isn't left alone at the bottom of a page, nor is one line of a paragraph
    paper.need(step * (min(len(lines), 2) if style not in ("title", "h1", "h2") else len(lines)) +
               (3 * 11 * paper.k * TALL if style in ("title", "h1", "h2") else 0))
    for n, line in enumerate(lines):
        paper.need(step)
        x = EDGE + left + (first if n == 0 else 0)
        if centre:
            x = EDGE + left + (wide - _measure(line, size)) / 2
        paper.words(x, paper.y + size * TOP, line, size, colour)
        paper.y += step
    paper.y += after


def _table(paper, heads, rows):
    cols = max(len(r) for r in rows)
    rows = [list(r) + [""] * (cols - len(r)) for r in rows]
    pad, size = (4.0 if cols <= 12 else 1.0), 10.0 * paper.k
    cell = lambda t, bold, wide: _wrap(t, "p", size, bold, 0, wide, paper.book)         # noqa: E731
    while True:             # as wide as its words need; smaller when they don't fit
        full, long_ = [1.0] * cols, [1.0] * cols
        for n, row in enumerate(rows):
            for c, text in enumerate(row):
                bold = int(heads and n == 0)
                for word in _clean(documents.plain(text)).split():
                    long_[c] = max(long_[c], _measure(_pieces(word, "p", bold, 0, paper.book), size))
                full[c] = max(full[c], _measure(_pieces(_clean(documents.plain(text)), "p", bold, 0, paper.book), size))
        spare = ROOM - 2 * pad * cols
        if sum(long_) <= spare or size <= 6:
            break
        size = max(6.0, size - 1)
    if sum(full) <= spare:
        each = [w + 2 * pad + (spare - sum(full)) * (w / sum(full)) * 0.5 for w in full]
    elif sum(long_) <= spare:
        # short columns get all they need, and the long ones share the rest
        each, todo, rest = list(long_), list(range(cols)), spare
        for c in sorted(range(cols), key=lambda c: full[c]):
            if full[c] + sum(long_[k] for k in todo if k != c) <= rest and full[c] <= rest / len(todo):
                each[c] = full[c]
                rest -= full[c]
                todo.remove(c)
        more = sum(full[c] - long_[c] for c in todo)
        for c in todo:
            each[c] = long_[c] + (rest - sum(long_[k] for k in todo)) * (full[c] - long_[c]) / max(1.0, more)
        each = [w + 2 * pad for w in each]
    else:
        each = [ROOM / cols] * cols
    step = size * TALL
    if paper.pages and paper.y > EDGE:
        paper.y += 2

    def draw(cells, head):
        """As much of a row as fits. -> what's left of it (a box taller than the page carries on)"""
        fit = max(1, int((paper.left() - 2 * 3) / step))
        tall = min(fit, max(len(x) for x in cells)) * step + 6
        x = EDGE
        for c, lines in enumerate(cells):
            paper.box(x, paper.y, each[c], tall, (227, 238, 247) if head else None, (128, 128, 128))
            for n, line in enumerate(lines[:fit]):
                paper.words(x + pad, paper.y + 3 + n * step + size * TOP, line, size, INK)
            x += each[c]
        paper.y += tall
        return [lines[fit:] for lines in cells]

    top = None
    for n, row in enumerate(rows):
        head = bool(heads and n == 0)
        cells = [cell(t, int(head), each[c] - 2 * pad + 0.01) for c, t in enumerate(row)]
        tall = max(len(x) for x in cells) * step + 6
        if head:
            top = cells if tall < 200 else None
            # its first row goes with the headings
            tall += step + 6 if len(rows) > 1 else 0
        if paper.need(min(tall, HIGH - 2 * EDGE)) and top and not head:
            draw(top, True)
            if tall > paper.left():
                pass                    # it starts under the headings and carries on
        while True:
            cells = draw(cells, head)
            if not any(cells):
                break
            paper.new_page()
            if top and not head:
                draw(top, True)
    paper.y += 10


def _dots(jpeg):
    import io
    from PIL import Image
    with Image.open(io.BytesIO(jpeg)) as im:
        return im.size


def write_pdf(out, items, font=None, size=None):
    """items: layouts.together(pages). font, size: see pagefonts. -> (the file, how many pictures couldn't
    be cut out)"""
    font, size = pagefonts.chosen(font, size)
    book = pagefonts.FONTS[font]
    if not any(_face(n) for n in (book[0], *OTHERS)):
        raise OSError("no fonts")
    paper, missed, last = Paper(book, size / pagefonts.DRAWN_AT), 0, None
    out = Path(out)
    tmp = out.with_name("~" + out.name)
    try:
        for kind, what, page in items:
            if last is None or page is not last or kind == "recipe":
                paper.new_page()
            last, scan = page, None
            for g in documents.groups(documents.as_lines(kind, what)):
                if g[0] == "table":
                    _table(paper, g[1], g[2])
                elif g[0] == "pic":
                    box, said = documents.box_of(g[1])
                    try:
                        if scan is None:
                            scan = page.picture()
                        cut = wordfile._picture(scan, box) if box else None
                    except Exception:       # the scan was moved: its words are still worth having
                        cut = None
                    if cut:
                        jpeg, wide, high = cut[0], cut[1] * 72, cut[2] * 72
                        paper.need(high + (30 if said else 0))
                        paper.picture(jpeg, EDGE + (ROOM - wide) / 2, paper.y + 4, wide, high, _dots(jpeg))
                        paper.y += high + 8
                    else:
                        missed += 1
                        said = f"[Picture: {said or 'no caption'}]"
                    if said:
                        _paragraph(paper, "cap", said)
                else:
                    _paragraph(paper, "line" if kind == "text" else g[0], g[1])
        if not paper.pages:
            paper.new_page()
        paper.save(tmp, out.stem)
        os.replace(tmp, out)            # fails, leaving the old file alone, when it's open somewhere
    finally:
        if tmp.exists():
            tmp.unlink()
    return str(out), missed
