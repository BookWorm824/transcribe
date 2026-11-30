# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: recipes and tables (the owner, 2026-11-29: "lets do recipes and tables on transcribe").

What the AI is asked for, turning its answer into something to correct (a recipe is laid-out text, a
table is rows of boxes), and saving both as text or as an Excel file. Nothing here talks to the AI
or the window, and nothing is worked out or filled in: only what was on the page."""
import json
import os
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

EXACT = ("Copy everything exactly as written: keep the writer's own spelling, capitals, punctuation, short "
         "forms, numbers and fractions, even when they are wrong. Don't add, explain, translate, work out or "
         "finish anything. Where you can't read something, write [?]. ")
_S = {"type": "string"}


def _form(**parts):
    return {"type": "object", "properties": parts, "required": list(parts)}


def _list(of):
    return {"type": "array", "items": of}


# Filling in a form (JSON), not writing an HTML table: on four made-up tables with empty boxes
# (2026-11-29) it got 128 of 128 boxes right, HTML 115 (a table without lines came out as one row).
TABLE_PROMPT = (
    "This picture is a page with a handwritten table or list in columns. " + EXACT +
    "Give: \"title\" (words written above the table, or \"\"), \"headings\" (the column headings as written, "
    "or [] when there are none), \"rows\" (each written row, with one entry for every column in order; "
    "use \"\" for every empty box, never skip one) and \"notes\" (other words on the page outside the "
    "table, or \"\").")
TABLE_FORM = _form(title=_S, headings=_list(_S), rows=_list(_list(_S)), notes=_S)
RECIPE_PROMPT = (
    "This picture is a page with one or more handwritten recipes. " + EXACT +
    "For each recipe give: \"title\" (or \"\" if this page carries on a recipe from another page), \"from\" "
    "(who it is from, only if written), \"makes\" (how much it makes or serves, only if written), "
    "\"ingredients\" (in order; \"amount\" is the number and measure as written, or \"\" when there is none, "
    "and \"item\" is the ingredient with everything else said about it), \"steps\" (what to do, in the "
    "writer's words, in order, one whole sentence in each step) and \"notes\" (anything else written). If a "
    "recipe is written as sentences instead of a list, keep every sentence whole in \"steps\", starting "
    "with its first word, and also list in \"ingredients\" every ingredient those sentences name. Use \"\" "
    "or [] for parts that aren't written. Never make up an ingredient, amount, step, time or heat. Every "
    "word on the page must be in there.")
RECIPE_FORM = _form(recipes=_list(_form(
    title=_S, **{"from": _S}, makes=_S, ingredients=_list(_form(amount=_S, item=_S)), steps=_list(_S), notes=_S)))
MOST_ROWS, MOST_COLS = 500, 40


def one_line(s):
    return " ".join(str(s if s is not None else "").split())


# ---------------------------------------------------------------------------
# tables: {"title", "heads": the first row is headings, "rows": [[box, ...], ...], "notes"}
# ---------------------------------------------------------------------------
def clean_table(t):
    """Every row the same length, every box one line; rows with nothing in them are dropped."""
    rows = [[one_line(c) for c in r] for r in (t.get("rows") or []) if isinstance(r, (list, tuple))]
    heads = bool(t.get("heads")) and bool(rows) and any(rows[0])
    rows = [r for r in rows if any(r)][:MOST_ROWS]
    wide = min(MOST_COLS, max((len(r) for r in rows), default=0))
    while wide > 1 and not any(len(r) >= wide and r[wide - 1] for r in rows):
        wide -= 1                                           # empty columns on the end
    rows = [(r + [""] * wide)[:wide] for r in rows]
    return {"title": one_line(t.get("title")), "heads": heads, "rows": rows,
            "notes": "\n".join(one_line(x) for x in str(t.get("notes") or "").splitlines()).strip()}


def _rows_so_far(raw):
    """The whole rows in an answer that was cut short."""
    out, m = [], re.search(r'"rows"\s*:\s*\[', raw)
    at, dec = (m.end() if m else len(raw)), json.JSONDecoder()
    while True:
        while at < len(raw) and raw[at] in " \r\n\t,":
            at += 1
        if at >= len(raw) or raw[at] != "[":
            return out
        try:
            row, at = dec.raw_decode(raw, at)
        except ValueError:
            return out
        out.append(row)


def table_from(raw):
    """The AI's answer -> (table, whole: False when it was cut short)."""
    try:
        d, whole = json.loads(raw), True
        if not isinstance(d, dict):
            raise ValueError("not a form")
    except ValueError:
        whole, d = False, {"rows": _rows_so_far(raw)}
        for key in ("title", "headings"):
            m = re.search(rf'"{key}"\s*:\s*', raw)
            try:
                d[key] = json.JSONDecoder().raw_decode(raw, m.end())[0] if m else ""
            except ValueError:
                pass
    heads = d.get("headings")
    heads = heads if isinstance(heads, list) and any(one_line(h) for h in heads) else []
    rows = [r for r in (d.get("rows") or []) if isinstance(r, list)]
    same = lambda r: [one_line(c).lower() for c in r]      # noqa: E731
    if heads and rows and same(rows[0]) == same(heads):     # the headings given twice
        rows = rows[1:]
    return clean_table({"title": d.get("title"), "heads": bool(heads), "rows": ([heads] if heads else []) + rows,
                        "notes": d.get("notes")}), whole


def has_table(t):
    return bool(t and (t["rows"] or t["title"] or t["notes"]))


def table_words(t):
    return "\n".join([t["title"], *("\t".join(r) for r in t["rows"]), t["notes"]]) if t else ""


def table_text(t, tabs=False):
    """A table as plain text: its columns lined up, or (tabs) with tabs between, to paste into Excel."""
    parts = [t["title"]] if t["title"] else []
    if t["rows"]:
        if tabs:
            lines = ["\t".join(r) for r in t["rows"]]
        else:
            wide = [max(len(r[c]) for r in t["rows"]) for c in range(len(t["rows"][0]))]
            lines = ["   ".join(x.ljust(w) for x, w in zip(r, wide)).rstrip() for r in t["rows"]]
            if t["heads"]:
                lines.insert(1, "   ".join("-" * max(1, w) for w in wide))
        parts.append("\n".join(lines))
    return "\n\n".join(parts + ([t["notes"]] if t["notes"] else []))


# ---------------------------------------------------------------------------
# recipes: {"title", "from", "makes", "link", "ingredients": [(amount, item)], "steps": [...], "notes"}
# ("link": the web page it came from, on a line that starts "Website:")
# As text to correct: a tab between an amount and its item, the three headings on their own lines,
# and a line of dashes between recipes.
# ---------------------------------------------------------------------------
BETWEEN = "-" * 30
_HEAD = re.compile(r"^\s*(ingredients|steps|notes)\s*:?\s*$", re.I)
_FRAC = "¼½¾⅐-⅞"
_UNIT = (r"(?:cup(?:ful)?s?|cps?|c|teaspoon(?:ful)?s?|tsps?|t|tablespoon(?:ful)?s?|tbsps?|tbs|tb|pints?|pts?|"
         r"quarts?|qts?|gallons?|gals?|gills?|ounces?|ozs?|pounds?|lbs?|pinch(?:es)?|dash(?:es)?|cans?|"
         r"packages?|pkgs?|sticks?|cloves?|dozens?|doz|grams?|g|kg|ml|litres?|liters?|squares?|slices?)")
# Only for splitting a line in two, not for noticing what's only in the steps ("cut into 4 pieces")
_COUNT = (rf"(?:{_UNIT}|sprigs?|bunch(?:es)?|heads?|stalks?|ribs?|ears?|jars?|bottles?|boxes|box|bags?|"
          r"containers?|cartons?|envelopes?|packets?|tubs?|bars?|pieces?|strips?|handfuls?|knobs?|splash(?:es)?)")
_N = (rf"(?:\d+\s*[/\u2044]\s*\d+|\d+(?:[.,]\d+)?(?:\s*[{_FRAC}]|\s+\d+\s*[/\u2044]\s*\d+)?|[{_FRAC}])")
_WORD = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b"
_Q = (rf"(?:{_N}|{_WORD})(?:(?:\s+(?:to|or|and|&)\s+|\s*[-\u2013\u2014]\s*)(?:{_N}|{_WORD}))?"
      r"(?:\s+and\s+a\s+half\b)?")
# the size of a can or a packet: "28-ounce", "(14.5 oz.)"
_SIZE = (rf"(?:\(?{_N}\s*[-\u2013]?\s*(?:fluid\s+|fl\.?\s+)?(?:ounces?|ozs?|pounds?|lbs?|inch(?:es)?|grams?|g|kg|ml|"
         r"litres?|liters?|quarts?|pints?)\b\.?\)?\s+)")
_MEASURE = rf"{_Q}\s*{_SIZE}?{_COUNT}\b\.?"
_AMOUNT = re.compile(
    rf"^({_MEASURE}(?:,?\s+(?:plus|and|or|to|\+|&)\s+{_MEASURE})*"           # 1/2 cup plus 1/3 cup
    rf"|an?\s+(?:pinch|dash|cup|few|handful|splash|sprig|bunch|can|package|stick|clove|dozen)\b(?:\s+of\b)?"
    rf"|half\s+(?:an?\s+)?{_COUNT}\b\.?(?:\s+of\b)?"
    rf"|{_N}\s*-\s*inch\s+(?:pieces?|knobs?|sticks?|slices?)\b(?:\s+of\b)?"
    # a number alone ("2 eggs"), but not "Seven grain bread" or "2 percent milk"
    rf"|{_Q}(?!\s+(?:grain|spice|layer|bean|percent|per\s+cent)\b))\s+(\S.*)$", re.I)


def split_amount(line):
    """"2 cups sugar" -> ("2 cups", "sugar"): a line typed without a tab."""
    m = _AMOUNT.match(line.strip())
    return (m.group(1).strip(), m.group(2).strip()) if m else ("", line.strip())


def whole_steps(steps):
    """Steps as whole sentences: the AI sometimes ends one where the written line ended, and some
    websites break one in the middle ("Very gently" / "shake off any excess")."""
    out = []
    for s in steps:
        if out and not re.search(r"[.!?:;][\"')\]]*$", out[-1]) and s[:1].islower():
            out[-1] += " " + s
        else:
            out.append(s)
    return out


def recipe_parts(r):
    got = {k: one_line(r.get(k)) for k in ("title", "from", "makes", "link")}
    got["ingredients"] = []
    for x in r.get("ingredients") or []:
        if isinstance(x, dict):
            amount, item = one_line(x.get("amount")), one_line(x.get("item"))
            if amount and not item:             # "alum, a lump like a walnut" all given as the amount
                amount, item = split_amount(amount)
            if item and item.lower() in amount.lower():    # "a piece of salt pork the size of an egg", "salt pork"
                amount, item = "", amount
            if item:
                got["ingredients"].append((amount, item))
    steps = [re.sub(r"^\(?\d{1,2}[.)]\s+(?=\S)", "", one_line(s)) for s in r.get("steps") or []]
    got["steps"] = whole_steps([s for s in steps if s])
    got["notes"] = "\n".join(one_line(x) for x in str(r.get("notes") or "").splitlines()).strip()
    return got


def has_recipe(r):
    return any(r[k] for k in ("title", "from", "makes", "link", "ingredients", "steps", "notes"))


def recipes_from(raw):
    """The AI's answer -> its recipes. ValueError when it can't be used."""
    d = json.loads(raw)
    got = d.get("recipes") if isinstance(d, dict) else None
    if not isinstance(got, list):
        raise ValueError("no recipes")
    return [r for r in (recipe_parts(x) for x in got if isinstance(x, dict)) if has_recipe(r)]


_MEASURED = re.compile(rf"(?:\d|[{_FRAC}])[\d\s/.{_FRAC}\u2013-]*{_UNIT}\b\.?\s+(?:of\s+)?([a-z]{{3,}})", re.I)


def only_in_steps(recipes):
    """Does a step measure out something the ingredients don't list ("1 qt. milk")? In a recipe written
    as sentences the AI's list is often missing some (a made-up chowder's, 2026-11-29)."""
    for r in recipes:
        listed = " ".join(f"{a} {i}" for a, i in r["ingredients"]).lower()
        for m in _MEASURED.finditer(" ".join(r["steps"])):
            w = m.group(1).lower()
            if w not in ("more", "the", "each", "and", "this", "for", "into", "over") and w[:-1] not in listed:
                return True
    return False


def recipe_text(recipes, tabs=True):
    """Recipes as text. tabs: to correct on screen; without, amounts are lined up with spaces, to save."""
    out = []
    for r in recipes:
        parts = [[r["title"]] if r["title"] else []]
        parts[0] += [f"{name}: {r[k]}" for name, k in (("From", "from"), ("Makes", "makes"), ("Website", "link")) if r[k]]
        if r["ingredients"]:
            wide = max(len(a) for a, _ in r["ingredients"])
            parts.append(["Ingredients"] + [a + "\t" + i if tabs else (a.ljust(wide) + "  " + i if wide else i)
                                            for a, i in r["ingredients"]])
        if r["steps"]:
            parts.append(["Steps"] + [f"{n}. {s}" for n, s in enumerate(r["steps"], 1)])
        if r["notes"]:
            parts.append(["Notes", r["notes"]])
        out.append("\n\n".join("\n".join(p) for p in parts if p))
    return f"\n\n{BETWEEN}\n\n".join(out)


def parse_recipes(text):
    """The corrected text -> its recipes. No words are dropped: a line that fits nowhere is a note."""
    out = []
    for block in re.split(r"(?m)^[ \t]*-{5,}[ \t]*$", text.replace("\r\n", "\n")):
        r = {"title": "", "from": "", "makes": "", "link": "", "ingredients": [], "steps": [], "notes": ""}
        part, notes, first = "", [], True
        for line in block.split("\n"):
            if not line.strip():
                continue
            m = _HEAD.match(line)
            if m:
                part, first = m.group(1).lower(), False
                continue
            said = one_line(line)
            if part == "ingredients":
                if "\t" in line:
                    amount, item = (one_line(x) for x in line.split("\t", 1))
                    if not item:
                        amount, item = "", amount
                else:
                    amount, item = split_amount(said)
                r["ingredients"].append((amount, item))
            elif part == "steps":
                r["steps"].append(re.sub(r"^\d{1,2}[.)]\s+(?=\S)", "", said))
            elif part == "notes":
                notes.append(said)
            else:
                m = re.match(r"(from|makes|website)\s*:\s*(.*)$", said, re.I)
                key = {"website": "link"}.get(m.group(1).lower(), m.group(1).lower()) if m else ""
                if m and not r[key]:
                    r[key] = m.group(2)
                elif first:
                    r["title"] = said
                else:
                    notes.append(said)
                first = False
        r["notes"] = "\n".join(notes)
        if has_recipe(r):
            out.append(r)
    return out


# ---------------------------------------------------------------------------
# every page together
# ---------------------------------------------------------------------------
def _same_table(a, b):
    """Does table b carry on table a (an account book's next page)? Only when that's clear."""
    if not (a["rows"] and b["rows"]) or len(a["rows"][0]) != len(b["rows"][0]):
        return False
    if b["heads"]:
        low = lambda r: [x.lower().rstrip(".:") for x in r]     # noqa: E731
        return a["heads"] and low(a["rows"][0]) == low(b["rows"][0]) and b["title"].lower() in (
            "", a["title"].lower())
    return not b["title"]


def together(pages):
    """[(kind, what, page)], what: a table, a recipe, words, or a typeset page's lines. Pages in order, with a table or a recipe that carries on to the next page
    put back together (the back of a recipe card has no title)."""
    out, prev = [], None
    for page in pages:
        if page.kind == "table":
            t = page.table
            if has_table(t):
                if prev == "table" and _same_table(out[-1][1], t):
                    old = out[-1][1]
                    old["rows"] += [list(r) for r in (t["rows"][1:] if t["heads"] else t["rows"])]
                    old["notes"] = "\n".join(x for x in (old["notes"], t["notes"]) if x)
                else:
                    out.append(("table", dict(t, rows=[list(r) for r in t["rows"]]), page))
                prev = "table"
                continue
        elif page.kind == "recipe":
            got = parse_recipes(page.text)
            if got:
                if (prev == "recipe" and not got[0]["title"] and page.joins
                        and not getattr(out[-1][2], "web", False)):    # a website's recipe has no back
                    old, more = out[-1][1], got.pop(0)
                    for k in ("from", "makes", "link"):
                        if more[k] and old[k] and more[k] != old[k]:
                            more["notes"] = "\n".join(x for x in (more["notes"], f"{k.title()}: {more[k]}") if x)
                        old[k] = old[k] or more[k]
                    old["ingredients"] += more["ingredients"]
                    old["steps"] += more["steps"]
                    old["notes"] = "\n".join(x for x in (old["notes"], more["notes"]) if x)
                out += [("recipe", r, page) for r in got]
                prev = "recipe"
                continue
        elif page.kind == "doc":
            import documents
            lines = documents.parse(page.text) if page.text.strip() else []
            if lines:
                out.append(("doc", lines, page))
        elif page.text.strip():
            out.append(("text", page.text.strip("\n"), page))
        prev = None
    return out


def all_text(pages, tabs=False):
    """Every page as plain text. tabs: between columns, to paste into Excel."""
    import documents
    out, was = [], None
    for kind, what, _ in together(pages):
        if kind == "doc":
            out.append(documents.as_text(what, tabs))
        elif kind == "recipe":
            if was == "recipe":
                out.append(BETWEEN)
            out.append(recipe_text([what], tabs))
        else:
            out.append(table_text(what, tabs) if kind == "table" else what)
        was = kind
    return "\n\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# the Excel file (written here: no extra program or library is needed)
# ---------------------------------------------------------------------------
_NUM = re.compile(r"^(\$?)(0|[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)(\.\d{1,6})?$")


def as_number(s):
    """"$1,212.50" -> ("1212.50", the Excel format that shows it just as written), so it can be added
    up. None for anything else: "1/2", "007" and dates stay as they were written."""
    m = _NUM.match(s)
    if not m or len(re.sub(r"\D", "", s)) > 15:
        return None
    money, whole, dec = m.group(1), m.group(2), m.group(3) or ""
    fmt = ('"$"' if money else "") + ("#,##0" if "," in whole else "0") + ("." + "0" * (len(dec) - 1) if dec else "")
    return whole.replace(",", "") + dec, fmt


def _letters(c):
    s, c = "", c + 1
    while c:
        c, k = divmod(c - 1, 26)
        s = chr(65 + k) + s
    return s


def _sheet_name(want, used):
    """A name Excel allows: 31 letters at most, none of []:*?/\\, and not used already."""
    base = re.sub(r"[\x00-\x1f\[\]:*?/\\]", " ", want)
    base = " ".join(base.split()).strip("'")[:31].strip(" '") or "Page"
    if base.lower() == "history":       # Excel keeps that name for itself
        base = "History page"
    name, n = base, 1
    while name.lower() in used:
        n += 1
        name = base[:31 - len(f" ({n})")].rstrip() + f" ({n})"
    used.add(name.lower())
    return name


def sheets(pages):
    """[(name, rows, the row to keep in view or 0)]; a row is [(words, look)], look: "" (as typed),
    "n" (a number if it is one), "h" (heading) or "t" (title)."""
    out, used = [], set()
    for kind, what, page in together(pages):
        rows, keep = [], 0
        if kind == "table":
            if what["title"]:
                rows += [[(what["title"], "t")], []]
            for k, r in enumerate(what["rows"]):
                head = what["heads"] and k == 0
                rows.append([(x, "h" if head else "n") for x in r])
                if head:
                    keep = len(rows)
            if what["notes"]:
                rows += [[]] + [[(x, "")] for x in what["notes"].split("\n")]
            name = what["title"] or f"Table {1 + sum(1 for s in out if s[0].startswith('Table'))}"
        elif kind == "recipe":
            if what["title"]:
                rows.append([(what["title"], "t")])
            rows += [[(n, "h"), (what[k], "")] for n, k in (("From", "from"), ("Makes", "makes"),
                                                                 ("Website", "link")) if what[k]]
            if what["ingredients"]:
                rows += [[], [("Amount", "h"), ("Ingredient", "h")]]
                rows += [[(a, ""), (i, "")] for a, i in what["ingredients"]]
            if what["steps"]:
                rows += [[], [("Step", "h"), ("What to do", "h")]]
                rows += [[(str(n), "n"), (s, "")] for n, s in enumerate(what["steps"], 1)]
            if what["notes"]:
                rows += [[], [("Notes", "h"), (what["notes"], "")]]
            name = what["title"] or "Recipe"
        elif kind == "doc":
            import documents
            for g in documents.groups(what):
                if g[0] == "table":
                    rows += [[]] + [[(x, "h" if g[1] and not k else "n") for x in r] for k, r in enumerate(g[2])] + [[]]
                elif g[0] == "pic":
                    rows.append([(f"[Picture: {documents.box_of(g[1])[1] or 'no caption'}]", "")])
                else:
                    rows.append([(documents.plain(g[1]), "t" if g[0] in ("title", "h1", "h2") else "")])
            name = Path(page.path).stem + (f", page {page.n + 1}" if getattr(page, "of", 1) > 1 else "")
        else:
            rows = [[(x, "")] for x in what.split("\n")]
            name = "Writing, " + Path(page.path).stem
        out.append((_sheet_name(name, used), rows, keep))
    return out


def _xml(s):
    s = re.sub("[^\t\n\r\x20-퟿-�\U00010000-\U0010ffff]", "", s)[:32000]
    return escape(re.sub(r"_(?=x[0-9A-Fa-f]{4}_)", "_x005F_", s))       # Excel's own codes, kept as typed


def write_xlsx(out, the_sheets):
    """An Excel file of these sheets (see sheets())."""
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    top = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    looks = {"": 0, "h": 1, "t": 2}
    formats, files = [], {}
    for n, (_, rows, keep) in enumerate(the_sheets, 1):
        lines, wide = [], {}
        for r, row in enumerate(rows, 1):
            cells = []
            for c, (said, look) in enumerate(row):
                if not said and look != "h":
                    continue
                ref = f"{_letters(c)}{r}"
                num = as_number(said) if look == "n" else None
                if look != "t" and not (len(row) == 1 and look == ""):      # a title or note runs across
                    wide[c] = max(wide.get(c, 0), *(len(x) for x in said.split("\n")))
                if num:
                    if num[1] not in formats:
                        formats.append(num[1])
                    cells.append(f'<c r="{ref}" s="{4 + formats.index(num[1])}"><v>{num[0]}</v></c>')
                else:
                    style = 3 if len(row) == 1 and look == "" else looks.get(look, 0)
                    cells.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">'
                                 f'{_xml(said)}</t></is></c>')
            lines.append(f'<row r="{r}">{"".join(cells)}</row>')
        cols = "".join(f'<col min="{c + 1}" max="{c + 1}" width="{min(60, max(9, w + 3))}" customWidth="1"/>'
                       for c, w in sorted(wide.items()))
        pane = (f'<pane ySplit="{keep}" topLeftCell="A{keep + 1}" activePane="bottomLeft" state="frozen"/>'
                f'<selection pane="bottomLeft"/>' if keep else "")
        last = f"{_letters(max([len(r) for r in rows] + [1]) - 1)}{max(1, len(rows))}"
        files[f"xl/worksheets/sheet{n}.xml"] = (
            f'{top}<worksheet {ns}><sheetViews><sheetView workbookViewId="0">{pane}</sheetView></sheetViews>'
            + (f"<cols>{cols}</cols>" if cols else "") + f'<sheetData>{"".join(lines)}</sheetData>'
            f'<ignoredErrors><ignoredError sqref="A1:{last}" numberStoredAsText="1" twoDigitTextYear="1"/>'
            '</ignoredErrors></worksheet>')
    count = range(1, len(the_sheets) + 1)
    fmts = "".join(f'<numFmt numFmtId="{164 + k}" formatCode="{escape(f, {chr(34): "&quot;"})}"/>'
                   for k, f in enumerate(formats))
    wrap = '<alignment vertical="top" wrapText="1"/>'
    xfs = (f'<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" '
           f'applyAlignment="1">{wrap}</xf>'
           f'<xf numFmtId="49" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" '
           f'applyFill="1" applyAlignment="1">{wrap}</xf>'
           '<xf numFmtId="49" fontId="2" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>'
           '<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
           + "".join(f'<xf numFmtId="{164 + k}" fontId="0" fillId="0" borderId="0" xfId="0" '
                     'applyNumberFormat="1" applyAlignment="1"><alignment vertical="top"/></xf>'
                     for k in range(len(formats))))
    font = '<name val="Calibri"/>'
    files["xl/styles.xml"] = (
        f'{top}<styleSheet {ns}>' + (f'<numFmts count="{len(formats)}">{fmts}</numFmts>' if formats else "") +
        f'<fonts count="3"><font><sz val="11"/>{font}</font><font><b/><sz val="11"/>{font}</font>'
        f'<font><b/><sz val="14"/>{font}</font></fonts><fills count="3"><fill><patternFill patternType="none"/>'
        '</fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid">'
        '<fgColor rgb="FFE3EEF7"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        f'<cellXfs count="{4 + len(formats)}">{xfs}</cellXfs></styleSheet>')
    files["xl/workbook.xml"] = (
        f'{top}<workbook {ns} xmlns:r="{rel}"><sheets>' + "".join(
            f'<sheet name="{escape(the_sheets[n - 1][0], {chr(34): "&quot;"})}" sheetId="{n}" r:id="rId{n}"/>'
            for n in count) + "</sheets></workbook>")
    pkg = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
    files["xl/_rels/workbook.xml.rels"] = (
        f"{top}<Relationships {pkg}>" + "".join(
            f'<Relationship Id="rId{n}" Type="{rel}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in count) +
        f'<Relationship Id="rId{len(the_sheets) + 1}" Type="{rel}/styles" Target="styles.xml"/></Relationships>')
    files["_rels/.rels"] = (f'{top}<Relationships {pkg}><Relationship Id="rId1" Type="{rel}/officeDocument" '
                            'Target="xl/workbook.xml"/></Relationships>')
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    files["[Content_Types].xml"] = (
        f'{top}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{kind}sheet.main+xml"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{kind}styles+xml"/>' + "".join(
            f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="{kind}worksheet+xml"/>'
            for n in count) + "</Types>")
    out = Path(out)
    tmp = out.with_name("~" + out.name)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name in ["[Content_Types].xml"] + [f for f in files if f != "[Content_Types].xml"]:
                z.writestr(name, files[name])
        os.replace(tmp, out)            # fails, leaving the old file alone, when it's open in Excel
    finally:
        if tmp.exists():
            tmp.unlink()
    return str(out)
