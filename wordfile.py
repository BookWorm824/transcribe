# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: a Word document (.docx) of typeset pages, written here so no extra program or library is
needed. Word's own styles are used, so someone can change how every heading looks at once. Each page
starts on a new one, as the original does, and its charts and pictures are cut from the scan."""
import io
import os
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import documents
import pagefonts

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
TOP = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
EMU = 914400                # Word measures pictures in these: so many to an inch
ROOM = 6.5                  # inches between the margins
MOST_COLS = 60

# our style -> (Word's id, its name in Word, what it's based on, its paragraph look, its words' look)
LOOKS = {
    "title": ("Title", "Title", "Normal", '<w:keepNext/><w:spacing w:before="0" w:after="160"/><w:jc w:val="center"/>',
              '<w:b/><w:sz w:val="40"/>'),
    "h1": ("Heading1", "heading 1", "Normal",
           '<w:keepNext/><w:keepLines/><w:spacing w:before="280" w:after="80"/><w:outlineLvl w:val="0"/>',
           '<w:b/><w:sz w:val="30"/>'),
    "h2": ("Heading2", "heading 2", "Normal",
           '<w:keepNext/><w:keepLines/><w:spacing w:before="200" w:after="60"/><w:outlineLvl w:val="1"/>',
           '<w:b/><w:sz w:val="25"/>'),
    "center": ("Centered", "Centered", "Normal", '<w:jc w:val="center"/>', ""),
    "bullet": ("ListBullet", "List Bullet", "Normal",
               '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:spacing w:after="60"/><w:ind w:left="720" '
               'w:hanging="360"/>', ""),
    # numbered items keep the numbers on the page, so Word doesn't count them itself
    "num": ("NumberedItem", "Numbered Item", "Normal", '<w:spacing w:after="60"/><w:ind w:left="720" w:hanging="360"/>', ""),
    "quote": ("Quote", "Quote", "Normal", '<w:ind w:left="720" w:right="720"/>', "<w:i/>"),
    "cap": ("Caption", "caption", "Normal", '<w:spacing w:before="40" w:after="200"/>', '<w:i/><w:sz w:val="20"/>'),
    "note": ("SmallPrint", "Small Print", "Normal", '<w:spacing w:after="60"/>', '<w:sz w:val="18"/>'),
    "head": ("PageTop", "Page Top", "Normal", '<w:spacing w:after="60"/>', '<w:color w:val="595959"/><w:sz w:val="18"/>'),
    "foot": ("PageBottom", "Page Bottom", "Normal", '<w:spacing w:before="120" w:after="0"/>',
             '<w:color w:val="595959"/><w:sz w:val="18"/>'),
    "hand": ("Handwritten", "Handwritten", "Normal", "",
             '<w:rFonts w:ascii="Segoe Print" w:hAnsi="Segoe Print" w:cs="Segoe Print"/><w:color w:val="1F3864"/><w:sz w:val="21"/>'),
    "stamp": ("Stamp", "Stamp", "Normal", '<w:spacing w:after="0"/>', '<w:b/><w:caps w:val="0"/><w:color w:val="9C1C1C"/>')}


def _xml(s):
    return escape(re.sub("[^\t\n\r\x20-퟿-�\U00010000-\U0010ffff]", "", documents.plain(s)))


def _runs(words, look=""):
    out = []
    for text, bold, italic in documents.runs(words):
        props = look + ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
        out.append("<w:r>" + (f"<w:rPr>{props}</w:rPr>" if props else "") +
                   f'<w:t xml:space="preserve">{_xml(text)}</w:t></w:r>')
    return "".join(out)


def _para(style, inside, new_page=False, more=""):
    look = LOOKS.get(style)
    props = (f'<w:pStyle w:val="{look[0]}"/>' if look else "") + more + ("<w:pageBreakBefore/>" if new_page else "")
    return f"<w:p>{f'<w:pPr>{props}</w:pPr>' if props else ''}{inside}</w:p>"


def _table(heads, rows):
    """A table with lines. Its columns share the width by how much is in them."""
    wide = min(MOST_COLS, max(len(r) for r in rows))
    # boxes past the most Word allows go together in the last one: nothing is dropped
    rows = [r if len(r) <= wide else r[:wide - 1] + ["  ".join(x for x in r[wide - 1:] if x)] for r in rows]
    most = [max([4] + [min(40, len(r[c])) for r in rows if c < len(r)]) for c in range(wide)]
    all_, total = round(ROOM * 1440), sum(most)
    each = [max(1, round(all_ * m / total)) for m in most]
    lines = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="808080"/>'
                    for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(each)}" w:type="dxa"/><w:tblBorders>{lines}</w:tblBorders>'
           '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/>'
           "</w:tblCellMar></w:tblPr><w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in each) + "</w:tblGrid>"]
    for n, row in enumerate(rows):
        head = heads and n == 0
        out.append("<w:tr><w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if head else "") + "</w:trPr>")
        for c in range(wide):
            words = row[c] if c < len(row) else ""
            shade = '<w:shd w:val="clear" w:color="auto" w:fill="E3EEF7"/>' if head else ""
            out.append(f'<w:tc><w:tcPr><w:tcW w:w="{each[c]}" w:type="dxa"/>{shade}</w:tcPr><w:p><w:pPr>'
                       f'<w:spacing w:before="30" w:after="30"/></w:pPr>{_runs(words, "<w:b/>" if head else "")}</w:p></w:tc>')
        out.append("</w:tr>")
    return "".join(out) + "</w:tbl>"


def _picture(page, box):
    """The picture at this place on the page, cut from the scan. -> (JPEG, inches wide, inches high)"""
    im = page
    cut = im.crop((round(box[0] * im.width / 1000), round(box[1] * im.height / 1000),
                   round(box[2] * im.width / 1000), round(box[3] * im.height / 1000)))
    if cut.width < 4 or cut.height < 4:
        return None
    # as wide as it was on a letter page, or as fits
    across = 8.5 if im.width <= im.height else 11
    wide = min(ROOM, max(0.4, across * cut.width / im.width))
    high = wide * cut.height / cut.width
    if high > 8.2:
        wide, high = wide * 8.2 / high, 8.2
    if cut.width > wide * 300:
        from PIL import Image
        cut = cut.resize((round(wide * 300), max(1, round(high * 300))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    cut.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue(), wide, high


def _drawing(n, wide, high, what):
    cx, cy = round(wide * EMU), round(high * EMU)
    name = escape(re.sub(r"[\x00-\x1f]", " ", what or "Picture")[:200], {'"': "&quot;"})
    a = "http://schemas.openxmlformats.org/drawingml/2006"
    return ('<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Picture {n}" descr="{name}"/>'
            f'<a:graphic xmlns:a="{a}/main"><a:graphicData uri="{a}/picture"><pic:pic xmlns:pic="{a}/picture">'
            f'<pic:nvPicPr><pic:cNvPr id="{n}" name="picture{n}.jpg"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="rIdPic{n}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
            "</wp:inline></w:drawing></w:r>")


def _styles(font, size):
    k = size / pagefonts.DRAWN_AT
    resize = lambda look: re.sub(r'(<w:sz w:val=")(\d+)', lambda m: m[1] + str(round(int(m[2]) * k)), look)         # noqa: E731
    out = [f'{TOP}<w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault><w:rPr>'
           '<w:rFonts w:ascii="@font" w:hAnsi="@font" w:eastAsia="@font" w:cs="@font"/><w:sz w:val="22"/>'
           '<w:szCs w:val="@size"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
           '<w:spacing w:after="140" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
           '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>']
    out = [resize(out[0]).replace("@font", escape(font)).replace("@size", str(size * 2))]
    for id_, name, base, para, run in LOOKS.values():
        out.append(f'<w:style w:type="paragraph" w:styleId="{id_}"><w:name w:val="{name}"/><w:basedOn w:val="{base}"/>'
                   f'<w:next w:val="{id_ if id_ in ("ListBullet", "NumberedItem") else "Normal"}"/><w:qFormat/>'
                   + (f"<w:pPr>{para}</w:pPr>" if para else "") + (f"<w:rPr>{resize(run)}</w:rPr>" if run else "") + "</w:style>")
    return "".join(out) + "</w:styles>"


NUMBERING = (f'{TOP}<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/>'
             '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>'
             '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
             '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')


def write_docx(out, items, font=None, size=None):
    """items: layouts.together(pages). font, size: see pagefonts. -> (the file, how many pictures couldn't
    be cut out)"""
    font, size = pagefonts.chosen(font, size)
    body, media, missed, last, was_table = [], [], 0, None, False
    for kind, what, page in items:
        new_page = last is not None and page is not last
        # a recipe or table that isn't the first starts on a new page too, even when the scan had two
        new_page = new_page or (last is not None and kind == "recipe")
        last, scan = page, None
        for g in documents.groups(documents.as_lines(kind, what)):
            if g[0] == "table":
                # a table can't start a page itself, and two touching would be one
                if new_page or was_table:
                    body.append(_para("note", "", new_page))
                body.append(_table(g[1], g[2]))
                new_page, was_table = False, True
                continue
            if g[0] == "pic":
                box, said = documents.box_of(g[1])
                try:
                    if scan is None:
                        scan = page.picture()
                    cut = _picture(scan, box) if box else None
                except Exception:       # the scan was moved: its words are still worth having
                    cut = None
                if cut:
                    media.append(cut[0])
                    body.append(_para("center", _drawing(len(media), cut[1], cut[2], said), new_page, "<w:keepNext/>"
                                      if said else ""))
                    new_page = False
                else:
                    missed += 1
                if said or not cut:
                    body.append(_para("cap", _runs(said if cut else f"[Picture: {said or 'no caption'}]"), new_page))
                    new_page = False
            else:
                body.append(_para(g[0], _runs(g[1]), new_page))
                new_page = False
            was_table = False
    if was_table or not body:
        body.append("<w:p/>")           # Word needs one after a table
    types = "application/vnd.openxmlformats-officedocument.wordprocessingml."
    pkg = "http://schemas.openxmlformats.org/package/2006"
    files = {
        "[Content_Types].xml": (
            f'{TOP}<Types xmlns="{pkg}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-'
            'package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="jpg" '
            f'ContentType="image/jpeg"/><Override PartName="/word/document.xml" ContentType="{types}document.main+xml"/>'
            f'<Override PartName="/word/styles.xml" ContentType="{types}styles+xml"/>'
            f'<Override PartName="/word/numbering.xml" ContentType="{types}numbering+xml"/></Types>'),
        "_rels/.rels": (f'{TOP}<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" Type="{REL}/officeDocument" '
                        'Target="word/document.xml"/></Relationships>'),
        "word/document.xml": (
            f'{TOP}<w:document xmlns:w="{W}" xmlns:r="{REL}" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/'
            f'wordprocessingDrawing"><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" '
            'w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
            "</w:body></w:document>"),
        "word/styles.xml": _styles(font, size),
        "word/numbering.xml": NUMBERING,
        "word/_rels/document.xml.rels": (
            f'{TOP}<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" Type="{REL}/styles" Target="styles.xml"/>'
            f'<Relationship Id="rId2" Type="{REL}/numbering" Target="numbering.xml"/>' + "".join(
                f'<Relationship Id="rIdPic{n}" Type="{REL}/image" Target="media/picture{n}.jpg"/>'
                for n in range(1, len(media) + 1)) + "</Relationships>")}
    out = Path(out)
    tmp = out.with_name("~" + out.name)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in files.items():
                z.writestr(name, text)
            for n, data in enumerate(media, 1):
                z.writestr(f"word/media/picture{n}.jpg", data)
        os.replace(tmp, out)            # fails, leaving the old file alone, when it's open in Word
    finally:
        if tmp.exists():
            tmp.unlink()
    return str(out), missed
