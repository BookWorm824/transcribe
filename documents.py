# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: whole pages, typeset (the owner, 2026-11-30: "it needs to do all text not just handwriting
- so like if its a scanned report it needs to typeset everything").

A page is lines, each with a style (STYLES). As text it's kept as "style<tab>words", one line each. A
table row's boxes have tabs between them, and its first row is "th" (headings) or "t1", so two tables
in a row stay apart. A picture's words are "left,top,right,bottom<tab>what it is", from 0 to 1000 of the
page. Bold and italic are marked with letters nothing is written with (MARKS). Nothing here talks to
the AI or the window."""
import json
import re

import layouts
from layouts import one_line

BOLD, BOLD_END, ITALIC, ITALIC_END = MARKS = ""
# the AI's name for each, ours, and what the window calls it
STYLES = (("title", "title", "Title"), ("heading", "h1", "Heading"), ("subheading", "h2", "Subheading"),
          ("paragraph", "p", "Normal"), ("centered", "center", "Centered"), ("bullet", "bullet", "Bullet"),
          ("numbered", "num", "Numbered"), ("quote", "quote", "Quote"), ("caption", "cap", "Caption"),
          ("footnote", "note", "Footnote"), ("header", "head", "Page header"), ("footer", "foot", "Page footer"),
          ("handwriting", "hand", "Handwritten"), ("stamp", "stamp", "Stamp"))
OURS = {ai: ours for ai, ours, _ in STYLES}
NAMES = {ours: name for _, ours, name in STYLES}
ROWS = ("th", "t1", "tr")
MOST_LINES = 1500

PROMPT = (
    "Typeset this whole page: every word on it, printed and handwritten, from top to bottom, including small "
    "print, headers, footers, page numbers, footnotes, captions, labels, form answers and stamps. " + layouts.EXACT +
    "When there are columns, finish the left column before the right one. Give \"blocks\" in reading order. Each "
    "block has a \"kind\": title (the page's main title), heading, subheading, paragraph (join its lines; one "
    "block for each paragraph), centered, bullet (one for each item, without the dot), numbered (one for each "
    "item, with its own number or letter), quote (set in from the sides, with its quotation marks), caption, "
    "footnote, header, footer, handwriting (handwritten notes that aren't answers on a form) or stamp. For a "
    "form, put each label and its answer together in one paragraph. Put <b></b> around bold words inside a "
    "paragraph and <i></i> around italic ones. For a table use kind table with \"rows\" (every box in order, \"\" "
    "for an empty box, never skip one) and \"headings\" (true when its first row is headings). For a picture, "
    "photo, drawing, chart or map use kind picture, with \"text\" its caption, or a few words saying what it is, "
    "and \"box\" its place as [left, top, right, bottom] from 0 to 1000; don't give the words inside it again. "
    "If there is nothing on the page, give an empty list.")
PART = (" This picture is only one part of a page, made bigger. Give what's in it, starting and stopping just "
        "where it does, even in the middle of a paragraph. Don't guess what comes before or after.")
_S = {"type": "string"}


def _form(**parts):
    return {"type": "object", "properties": parts, "required": list(parts)}


# Tried 2026-11-30 on four made-up report pages (headings, lists, small print, two columns, a chart, a
# table with empty boxes, a form filled in by hand): every word came back, where the handwriting
# instructions gave 12 of the form's 84. The chart's box was within 5 dots.
FORM = _form(blocks={"type": "array", "items": {"anyOf": [
    _form(kind={"type": "string", "enum": [ai for ai, _, _ in STYLES]}, text=_S),
    _form(kind={"type": "string", "enum": ["table"]}, headings={"type": "boolean"},
          rows={"type": "array", "items": {"type": "array", "items": _S}}),
    _form(kind={"type": "string", "enum": ["picture"]}, text=_S,
          box={"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4})]}})


# ---------------------------------------------------------------------------
# lines: [(style, words)]
# ---------------------------------------------------------------------------
def plain(words):
    """Without the bold and italic marks."""
    return re.sub(f"[{MARKS}]", "", words)


def marked(text):
    """The AI's <b> and <i> as our marks. One that's never closed is left out."""
    text = plain(str(text if text is not None else ""))
    for tag, on, off in (("b", BOLD, BOLD_END), ("i", ITALIC, ITALIC_END)):
        text = re.sub(rf"(?is)<{tag}>(.*?)</{tag}>", lambda m, on=on, off=off: on + m.group(1) + off, text)
        text = re.sub(rf"(?i)</?{tag}>", "", text)
    return text


def runs(words):
    """[(text, bold, italic)]"""
    out, bold, italic, text = [], False, False, ""
    for ch in words + "\0":
        if ch in MARKS or ch == "\0":
            if text:
                out.append((text, bold, italic))
            text = ""
            bold = True if ch == BOLD else False if ch == BOLD_END else bold
            italic = True if ch == ITALIC else False if ch == ITALIC_END else italic
        else:
            text += ch
    return out


def from_runs(parts):
    """runs() put back together, each style closed on its own line."""
    out, bold, italic = "", False, False
    for text, b, i in [*parts, ("", False, False)]:
        if italic and not i:
            out, italic = out + ITALIC_END, False
        if bold and not b:
            out, bold = out + BOLD_END, False
        if b and not bold:
            out, bold = out + BOLD, True
        if i and not italic:
            out, italic = out + ITALIC, True
        out += text
    return out


def box_of(words):
    """A picture line -> ([left, top, right, bottom], what it is); None for a place that isn't one."""
    where, _, what = words.partition("\t")
    try:
        box = [int(x) for x in where.split(",")]
    except ValueError:
        return None, words.replace("\t", " ")
    if len(box) != 4 or not (0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000):
        return None, what
    return box, what


def cells(words):
    return words.split("\t")


def clean(lines):
    """Only styles we know, one line each, and each table's rows the same length. No words are dropped."""
    out, table = [], []

    def finish():
        wide = max((len(r) for _, r in table), default=0)
        out.extend((style, "\t".join(r + [""] * (wide - len(r)))) for style, r in table)
        table.clear()
    for style, words in lines[:MOST_LINES]:
        words = str(words)
        if style in ROWS:
            row = [one_line(c) for c in cells(words)]
            if not any(row):
                continue
            if style != "tr" or not table:
                finish()
                style = "t1" if style == "tr" else style
            table.append((style, row))
            continue
        if style == "pic":
            box, what = box_of(words)
            finish()
            if box:
                out.append(("pic", ",".join(map(str, box)) + "\t" + one_line(what)))
            elif one_line(what):
                out.append(("cap", one_line(what)))
            continue
        for part in words.replace("\t", " ").splitlines():
            if one_line(plain(part)):
                finish()
                out.append((style if style in NAMES else "p", one_line(part)))
    finish()
    return out


def parse(text):
    """Kept text -> lines. A line without a style we know is a normal paragraph, with all its words."""
    out = []
    for line in text.split("\n"):
        style, tab, words = line.partition("\t")
        if tab and (style in NAMES or style in ROWS or style == "pic"):
            out.append((style, words))
        else:
            out.append(("p", line))
    return clean(out)


def dump(lines):
    return "\n".join(f"{style}\t{words}" for style, words in lines)


def words_of(text):
    """Only what someone would read, from kept text (is there any? any [?] in it?)."""
    return "\n".join(box_of(w)[1] if s == "pic" else plain(w) for s, w in parse(text)) if text else ""


# ---------------------------------------------------------------------------
# the AI's answer
# ---------------------------------------------------------------------------
def _blocks_so_far(raw):
    """The whole blocks in an answer that was cut short."""
    out, m = [], re.search(r'"blocks"\s*:\s*\[', raw)
    at, dec = (m.end() if m else len(raw)), json.JSONDecoder()
    while True:
        while at < len(raw) and raw[at] in " \r\n\t,":
            at += 1
        if at >= len(raw) or raw[at] != "{":
            return out
        try:
            block, at = dec.raw_decode(raw, at)
        except ValueError:
            return out
        out.append(block)


def from_ai(raw):
    """-> (lines, whole: False when it was cut short)"""
    try:
        blocks, whole = json.loads(raw)["blocks"], True
        if not isinstance(blocks, list):
            raise ValueError("not a form")
    except (ValueError, KeyError, TypeError):
        blocks, whole = _blocks_so_far(raw), False
    lines = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        kind = b.get("kind")
        if kind == "table":
            rows = [r for r in b.get("rows") or [] if isinstance(r, list) and any(one_line(c) for c in r)]
            for n, row in enumerate(rows):
                style = "tr" if n else "th" if b.get("headings") else "t1"
                lines.append((style, "\t".join(one_line(plain(marked(c))) for c in row)))
        elif kind == "picture":
            box = b.get("box")
            if isinstance(box, list) and len(box) == 4 and all(isinstance(x, (int, float)) for x in box):
                box = [max(0, min(1000, round(x))) for x in box]
                lines.append(("pic", ",".join(map(str, box)) + "\t" + one_line(plain(marked(b.get("text"))))))
            elif one_line(b.get("text")):
                lines.append(("cap", marked(b["text"])))
        else:
            style, text = OURS.get(kind, "p"), marked(b.get("text"))
            if style == "bullet":
                text = re.sub(r"^\s*[•●▪◦·‣]\s*", "", text)
            # a style's marks are closed on each line they cross
            for part in from_lines(text):
                lines.append((style, part))
    return clean(lines), whole


def from_lines(text):
    """Marked words with line ends in them -> one piece for each line, its bold and italic closed."""
    out, now = [], []
    for said, b, i in runs(text):
        for k, part in enumerate(said.split("\n")):
            if k:
                out.append(from_runs(now))
                now = []
            if part:
                now.append((part, b, i))
    return out + [from_runs(now)]


# ---------------------------------------------------------------------------
# as plain text, as rows for Excel, and other kinds of page as lines for Word
# ---------------------------------------------------------------------------
def groups(lines):
    """[("table", heads, [[box, ...], ...])] for each table and [(style, words)] for everything else"""
    out = []
    for style, words in lines:
        if style in ROWS:
            if style == "tr" and out and out[-1][0] == "table":
                out[-1][2].append(cells(words))
            else:
                out.append(("table", style == "th", [cells(words)]))
        else:
            out.append((style, words))
    return out


def as_text(lines, tabs=False):
    parts, was = [], ""
    for g in groups(lines):
        if g[0] == "table":
            said = layouts.table_text({"title": "", "heads": g[1], "rows": g[2], "notes": ""}, tabs)
        elif g[0] == "pic":
            said = f"[Picture: {box_of(g[1])[1] or 'no caption'}]"
        else:
            said = ("• " if g[0] == "bullet" else "    " if g[0] == "quote" else "") + plain(g[1])
        close = g[0] == was and g[0] in ("bullet", "num", "stamp", "head", "foot", "center", "note")
        parts.append(("\n" if close else "\n\n" if parts else "") + said)
        was = g[0]
    return "".join(parts)


def as_lines(kind, what):
    """Any kind of page (from layouts.together) as lines."""
    if kind == "doc":
        return list(what)
    if kind == "text":
        return [("p", ln) for ln in what.split("\n")]          # each line as it was written
    out = []
    if kind == "table":
        out += [("h1", what["title"])] if what["title"] else []
        for n, r in enumerate(what["rows"]):
            out.append(("tr" if n else "th" if what["heads"] else "t1", "\t".join(r)))
        return clean(out + [("note", x) for x in what["notes"].split("\n") if x])
    out += [("title", what["title"])] if what["title"] else []
    out += [("note", f"{name}: {what[k]}") for name, k in (("From", "from"), ("Makes", "makes"), ("Website", "link"))
            if what[k]]
    if what["ingredients"]:
        out += [("h1", "Ingredients")] + [("bullet", f"{a} {i}".strip()) for a, i in what["ingredients"]]
    if what["steps"]:
        out += [("h1", "Steps")] + [("num", f"{n}. {s}") for n, s in enumerate(what["steps"], 1)]
    if what["notes"]:
        out += [("h1", "Notes")] + [("p", x) for x in what["notes"].split("\n")]
    return clean(out)
