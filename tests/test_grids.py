"""Tables with printed lines, read by where everything is. No AI: a stand-in fills in the boxes it's asked
about. The page is made up here, with what made a real one hard: black scanner edges, punch holes,
double lines, two rows between each pair of lines, headings over two columns, empty columns, a
crossed-out row and tall totals."""
import json
import os
import random
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import documents as D  # noqa: E402
import grids as G  # noqa: E402
import handwriting as H  # noqa: E402
import layouts as Y  # noqa: E402
import rerun as R  # noqa: E402

FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
pytestmark = pytest.mark.skipif(not (FONTS / "segoepr.ttf").exists(), reason="uses Windows' fonts")
XS = (100, 390, 530, 690, 820, 970, 1100, 1260, 1600)      # the edges of the columns
DOUBLE = (390, 690, 970, 1260)
TOP, SUB, BODY, END, STEP = 130, 380, 430, 2530, 60
USED = (0, 1, 2, 3, 4, 7)                                   # columns 5 and 6 are empty


def made_up_rows():
    """[(name, five numbers, is it a total?)]: three groups, each with its total"""
    rnd, out = random.Random(7), []
    for name, many in (("ALDER", 2), ("BIRCH GROVE", 9), ("CEDAR", 24)):
        rows = [[rnd.randint(10, 140) for _ in range(5)] for _ in range(many)]
        for n, r in enumerate(rows, 1):
            out.append((f"{name} {n}" if n == 1 else str(n), [str(v) for v in r], False))
        out.append(("Total", [str(sum(c)) for c in zip(*rows)], True))
    return out


def draw(rows, turn=0.0, seed=1):
    font = lambda name, size: ImageFont.truetype(str(FONTS / name), size)        # noqa: E731
    typed, pen, big = font("cour.ttf", 21), font("segoepr.ttf", 18), font("segoepr.ttf", 24)
    im = Image.new("L", (1700, 2600), 255)
    d, rnd = ImageDraw.Draw(im), random.Random(seed)
    for x in XS[1:-1]:
        top = SUB if x in (530, 820, 1100) else TOP
        for off in ((-4, 4) if x in DOUBLE else (0,)):
            d.line((x + off, top, x + off, END), fill=0, width=2)
    d.line((390, SUB, 1260, SUB), fill=0, width=2)
    for y in range(BODY, END + 1, STEP):
        d.line((100, y, 1600, y), fill=0, width=2)
    d.line((100, BODY - 5, 1600, BODY - 5), fill=0, width=2)
    d.text((300, 40), "RECORD OF THE VILLAGE FAIR", font=font("arial.ttf", 34), fill=0)
    d.text((410, 190), "FLOWERS\nAND FRUIT", font=typed, fill=0)
    d.text((710, 190), "JAMS AND\nPICKLES", font=typed, fill=0)
    d.text((1310, 190), "VISITORS", font=typed, fill=0)
    for n, words in enumerate(("SENT", "WON") * 3, 1):
        a, b = XS[n:n + 2]
        d.text(((a + b) / 2, (SUB + BODY) / 2 - 3), words, font=font("arialbd.ttf", 22), fill=0, anchor="mm")
    y = BODY + 14
    for name, nums, total in rows:
        if total:
            y += 6
        first, _, last = name.rpartition(" ")
        if first:
            d.text((110, y + 5), first, font=typed, fill=0, anchor="lm")
        d.text((372, y + 5), last, font=typed, fill=0, anchor="rm")
        for c, v in zip(USED[1:], nums):
            x = (XS[c] + XS[c + 1]) / 2 + rnd.randint(-12, 12)
            d.text((x, y + rnd.randint(-2, 2)), v, font=big if total else pen, fill=0, anchor="mm")
        y += 45 if total else 30
    for hole in (700, 1400):
        d.ellipse((150, hole, 190, hole + 40), fill=0)
    for _ in range(150):                        # specks
        x, v = rnd.randint(110, 1590), rnd.randint(TOP, END)
        d.point((x, v), fill=0)
    im = im.rotate(turn, fillcolor=255, resample=Image.Resampling.BICUBIC)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 96, 2600), fill=0)
    d.rectangle((1604, 0, 1700, 2600), fill=0)
    return im


@pytest.fixture(scope="module")
def form():
    return draw(made_up_rows())


def stand_in(rows, lie=None):
    """Answers only what it's asked about, as the AI would. Keeps what it was asked. The names of every
    row are asked about first, then the rest."""
    names, others, asked = [r[0] for r in rows], [r[1] for r in rows], []

    def ask(prompt, picture, shape, boxes):
        asked.append((prompt, picture.size, shape, boxes))
        if prompt == G.HEADS:
            words = ["FLOWERS AND FRUIT", "SENT", "WON", "JAMS AND PICKLES", "SENT", "WON", "SENT", "WON", "VISITORS"]
            return json.dumps(dict(zip(shape["properties"], words))), False
        out = {}
        for r, row in shape["properties"].items():
            if names:
                out[r] = {"c1": names.pop(0)} if "properties" in row else names.pop(0)
            elif row.get("type") == "array":            # the short way: every column, in order
                out[r] = list(others.pop(0))[:row["maxItems"]]
            else:
                nums = others.pop(0)
                out[r] = {c: nums[int(c[1:]) - 1] for c in row["properties"]}
        if lie:
            lie(out)
        return json.dumps(out), False
    return ask, asked


# ---------------------------------------------------------------------------
# where everything is
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("turn", (0.0, 0.5, -0.75))
def test_the_columns_are_where_the_lines_are(turn):
    g = G.find(draw(made_up_rows(), turn))
    assert g and len(g.columns) == 8
    for (a, b), x, z in zip(g.columns[1:-1], XS[1:], XS[2:]):
        assert abs(a - x) < 22 and abs(b - z) < 22
    assert abs(g.body[0] - BODY) < 16
    assert G.written(g) == [c in USED for c in range(8)]        # specks and holes aren't writing


@pytest.mark.parametrize("seed", range(4))
def test_every_row_is_found_two_to_a_line_or_not(seed):
    rows = made_up_rows()
    g = G.find(draw(rows, seed=seed))
    found = G.rows_of(g)
    assert len(found.full) == len(rows) and found.columns == list(USED)
    assert all(len(found.ink[k]) == 6 for k in found.full)
    parts = G.groups(found)
    assert [k for p in parts for k in p] == found.full and max(map(len, parts)) <= G.ROWS * 1.6


def test_a_heading_over_two_columns_is_found_by_its_lines(form):
    g = G.find(form)
    assert [(cols, up) for *_, cols, up in G.head_boxes(g)] == [
        ([1, 2], True), ([1], False), ([2], False), ([3, 4], True), ([3], False), ([4], False), ([5], False), ([6], False),
        ([7], False)]


def test_what_the_ai_is_shown_has_every_column_once(form):
    g = G.find(form)
    rows = G.rows_of(g)
    for some in G.groups(rows):
        im = G.piece(g, rows, some)
        assert 600 < im.width <= G.BIG and im.height <= 2200
        ctx, answer = G.room(im, len(some) * 6)
        assert 4096 <= ctx <= 12288 and answer > len(some) * 6 * 9
    above, = G.outside(g)
    assert above[0] is True


@pytest.mark.parametrize("make", [
    lambda: Image.new("L", (1700, 2300), 255), lambda: Image.new("RGB", (100, 100)), lambda: Image.new("L", (1700, 2300), 0),
    lambda: Image.effect_noise((1700, 2300), 90), lambda: Image.linear_gradient("L").resize((1700, 2300))])
def test_pages_without_a_printed_table_are_left_alone(make):
    g = G.find(make())
    assert g is None or G.rows_of(g) is None


def test_a_page_of_words_or_numbers_in_columns_without_lines_is_left_alone():
    im = Image.new("L", (1700, 2300), 255)
    d, f = ImageDraw.Draw(im), ImageFont.truetype(str(FONTS / "cour.ttf"), 24)
    for n in range(70):
        # numbers right above each other look like lines with gaps
        for x in (200, 500, 800, 1100, 1400):
            d.text((x, 100 + n * 28), "111", font=f, fill=0)
    assert G.find(im) is None
    im = Image.new("L", (1700, 2300), 255)                  # a border round a page isn't a table
    d = ImageDraw.Draw(im)
    for off in (0, 10):
        d.rectangle((200 + off, 200 + off, 1500 - off, 2100 - off), outline=0, width=2)
    assert G.find(im) is None


def work_book(rows=28, grey=90, turn=0.4, two=0, high=66, across=False, heads=True):
    """One handwritten row to each printed line. two: how many columns have two lines of words in each
    box. across: the writing is across the lines. heads=False: the headings are in the first row."""
    xs, top, rnd = (110, 430, 760, 930, 1100, 1270, 1440, 1600), 220, random.Random(5)
    body = 330 if heads else top
    pen, small = (ImageFont.truetype(str(FONTS / "segoepr.ttf"), s) for s in (24, 17))
    im = Image.new("L", (1700, body + high * rows + 150), 250)
    d, said = ImageDraw.Draw(im), []
    for n in range(rows):
        row = [f"Person {n % 7}", "fence posts", str(rnd.randint(1, 26)), f"{rnd.randint(1, 9)}.25",
               "" if n % 4 == 1 else str(rnd.randint(2, 60)), "" if n % 3 else "5", str(rnd.randint(2, 9))]
        if not heads and not n:
            row = ["Name", "Work", "Days", "Rate", "Paid", "Owed", "Book"]
        y = body + high * n + high / 2 + (high * 0.45 if across else 0)
        for c, words in enumerate(row):
            if words and c < two:
                for off in (-15, 15):
                    d.text((xs[c] + 15, y + off), words, font=small, fill=50, anchor="lm")
            elif words:
                d.text((xs[c] + 15, y + rnd.randint(-4, 4)), words, font=pen, fill=50, anchor="lm")
        said.append(row)
    end = body + high * rows
    for x in xs:
        d.line((x, top, x, end), fill=grey, width=2)
    for y in [*([top] if heads else []), *range(body, end + 1, high)]:
        d.line((xs[0], y, xs[-1], y), fill=grey, width=2)
    return im.rotate(turn, fillcolor=250, resample=Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(0.6)), said


@pytest.mark.parametrize("turn", (0.4, -0.9))
def test_one_row_to_each_line_is_cut_at_the_lines(turn):
    """Thin grey lines, slanted a little, as a scan often is; and nothing outside them is a column."""
    im, said = work_book(turn=turn)
    g = G.find(im)
    rows = G.rows_of(g)
    assert len(g.columns) == 7 and [rows.ink[k] for k in rows.full] == [[c for c, v in enumerate(r) if v] for r in said]
    middles = [(a + b) / 2 for a, b in g.rules if a >= g.body[0] - 2]
    assert all(min(abs(y - m) for m in middles) <= 6 for p in rows.places[:-1] for y in p)


def test_small_simple_tables_and_ones_that_cant_be_told_are_read_the_usual_way():
    small = G.find(work_book(rows=7)[0])
    assert small and G.rows_of(small) is None
    # when some boxes have two lines of words and some have one, rows can't be told from lines
    for two in (1, 2, 3):
        wrapped = G.find(work_book(rows=24, two=two, high=76)[0])
        assert wrapped
        rows = G.rows_of(wrapped)
        assert rows is None or len(rows.full) == 24, two


def test_words_across_the_lines_arent_cut_at_them():
    im, said = work_book(rows=24, across=True)
    g = G.find(im)
    rows = G.rows_of(g)
    if rows:
        assert len(rows.full) == 24


def test_a_dark_edge_outside_the_table_isnt_a_column():
    im, _ = work_book(turn=0)
    d = ImageDraw.Draw(im)
    for y in range(0, im.height, 9):            # patchy, so it isn't taken off as a black edge
        d.rectangle((0, y, 30 + y % 37, y + 4), fill=20)
    assert len(G.find(im).columns) == 7


def test_headings_written_in_the_first_row():
    im, said = work_book(heads=False)
    g = G.find(im)
    ask, _ = stand_in([(r[0], r[1:], False) for r in said])

    def fill(prompt, picture, shape, boxes):
        if prompt == G.HEADS:
            return json.dumps({k: "" for k in shape["properties"]}), False
        return ask(prompt, picture, shape, boxes)
    heads, got, whole = G.read(g, G.rows_of(g), fill)
    assert whole and heads == said[0] and got == said[1:]
    assert not G.first_is_heads(said[1:])                       # numbers in the first row
    assert not G.first_is_heads([["a", "b"], ["c", "d"], ["e", "f"], ["g", "h"]])           # no numbers at all
    assert not G.first_is_heads([["Ada", "", ""], *[["x", "1", "2"]] * 5])                  # a row with only a name
    assert not G.first_is_heads([])


def test_a_thin_digit_is_writing_and_the_end_of_the_next_row_isnt():
    import numpy as np
    box = np.zeros((28, 100), bool)
    box[8:22, 40:42] = True
    assert G._dots(box) == 28 >= G.INK          # a thin typed 1
    for rows in (slice(0, 5), slice(23, 28)):
        box = np.zeros((28, 100), bool)
        box[rows, 20:34] = True
        assert G._dots(box) == 0
    box[8:22, 40:42] = True                     # both
    assert G._dots(box) == 28
    box = np.zeros((28, 100), bool)
    box[13:15, 30:50] = True
    assert G._dots(box) == 40                   # a dash
    assert G._dots(np.zeros((28, 100), bool)) == G._dots(np.zeros((0, 100), bool)) == 0


# ---------------------------------------------------------------------------
# reading it
# ---------------------------------------------------------------------------
def test_everything_ends_up_in_its_own_box(form):
    rows = made_up_rows()
    g = G.find(form)
    ask, asked = stand_in(rows)
    heads, got, whole = G.read(g, G.rows_of(g), ask)
    assert whole and heads == ["", "FLOWERS AND FRUIT: SENT", "FLOWERS AND FRUIT: WON", "JAMS AND PICKLES: SENT",
                               "JAMS AND PICKLES: WON", "SENT", "WON", "VISITORS"]
    assert got == [[name, *nums[:4], "", "", nums[4]] for name, nums, _ in rows]
    for _, _, shape, boxes in asked[1:]:
        if "properties" in next(iter(shape["properties"].values())):          # keyed: names
            assert boxes == sum(len(r["properties"]) for r in shape["properties"].values())
        else:                                                               # short: numbers
            wide = next(iter(shape["properties"].values()))["maxItems"]
            assert boxes == 1000 * wide + wide * len(shape["properties"])
    assert G.sums(got) == (15, []) and G.sums_say(got) == ""


def test_nothing_can_be_put_in_an_empty_box(form, monkeypatch):
    """Whatever it says, and even when it's asked about every box because it got stuck."""
    monkeypatch.setattr(G, "SHORT_FIRST", False)
    g = G.find(form)
    rows = G.rows_of(g)
    some = rows.full[:4]
    rows.ink = dict(rows.ink)
    rows.ink[some[1]] = [0]                     # say this row has only a name
    calls = []

    def ask(prompt, picture, shape, boxes):
        calls.append(shape)
        if len(calls) == 1:
            return "", True                     # stuck
        return json.dumps({f"r{k}": {f"c{c}": f"{k}-{c}" for c in range(1, 7)} for k in range(1, 5)}), False
    got, whole = G.read_rows(g, rows, some, ask)
    assert whole and len(calls) == 2 and list(calls[0]["properties"]["r2"]["properties"]) == ["c1"]
    assert got[1] == ["2-1", "", "", "", "", ""] and got[2] == [f"3-{c}" for c in range(1, 7)]


def test_when_it_gets_stuck_only_what_cant_be_read_is_left_out(form, monkeypatch):
    monkeypatch.setattr(G, "SHORT_FIRST", False)
    g = G.find(form)
    rows = G.rows_of(g)
    some, bad = rows.full[:8], []

    def ask(prompt, picture, shape, boxes):
        many = len(shape["properties"])
        if many > 2:
            return '{"r1": {"c1": "half', True
        bad.append(many)
        return json.dumps({r: {c: "7" for c in row["properties"]} for r, row in shape["properties"].items()}), False
    got, whole = G.read_rows(g, rows, some, ask)
    assert whole and got == [["7"] * 6] * 8 and bad == [2] * 4
    got, whole = G.read_rows(g, rows, some, lambda *a: ("", True))
    assert not whole and got == [[""] * 6] * 8


def test_labels_in_the_bars_given_as_if_they_were_on_the_page_are_read_again(form, monkeypatch):
    """Everything after them would be a column out."""
    monkeypatch.setattr(G, "SHORT_FIRST", False)
    rows = made_up_rows()
    g = G.find(form)
    found = G.rows_of(g)
    some, calls = found.full[:12], []

    def ask(prompt, picture, shape, boxes):
        many = len(shape["properties"])
        calls.append(many)
        if many > 6:
            return json.dumps({f"r{k}": {f"c{c}": str(k) if c == 1 else rows[k - 1][0] for c in range(1, 7)} for k in range(1, many + 1)}), False
        first = 0 if len(calls) == 2 else 6
        return json.dumps({f"r{k}": {"c1": rows[first + k - 1][0], **{f"c{c}": rows[first + k - 1][1][c - 2] for c in range(2, 7)}}
                           for k in range(1, many + 1)}), False
    got, whole = G.read_rows(g, found, some, ask)
    assert whole and calls == [12, 6, 6] and got == [[n, *v] for n, v, _ in rows[:12]]
    # one that really does count 1, 2, 3 is kept
    got, whole = G.read_rows(g, found, some, lambda prompt, picture, shape, boxes: (json.dumps(
        {r: {c: r[1:] if c == "c1" else "5" for c in row["properties"]} for r, row in shape["properties"].items()}), False))
    assert whole and all(r[1:] == ["5"] * 5 for r in got)


def test_names_are_read_by_themselves(form):
    """So the 1 in a name can't be taken for the next column; and all of them first."""
    g = G.find(form)
    found, asked = G.rows_of(g), []

    def ask(prompt, picture, shape, boxes):
        if prompt != G.HEADS:
            asked.append({row.get("maxItems") or len(row["properties"]) for row in shape["properties"].values()})
        return json.dumps({r: [f"{r}-{c}" for c in range(1, row["maxItems"] + 1)] if row.get("type") == "array" else
                           {f"c{c}": f"{r}-{c}" for c in range(1, 9)} for r, row in shape["properties"].items()}), False
    parts = G.groups(found)
    heads, got, whole = G.read(g, found, ask)
    assert asked == [{1}] * len(parts) + [{5}] * len(parts) and len(got) == len(found.full)
    assert got[0] == ["r1-1", "r1-1", "r1-2", "r1-3", "r1-4", "", "", "r1-5"]
    # with no names at all there's nothing to ask
    asked.clear()
    found.ink = {k: [1, 2, 3, 4, 5] for k in found.full}
    _, got, whole = G.read(g, found, ask)
    assert whole and asked == [{5}] * len(parts) and all(r[0] == "" and r[1] for r in got)


def test_telling_labels_from_the_page():
    assert G.from_bars([["r1", "5"], ["r2", "6"], ["r3", "7"]])
    assert G.from_bars([[str(n), "x"] for n in range(1, 13)])
    assert not G.from_bars([["ALDER 1", "5"], *[[str(n), "5"] for n in (2, 4, 6, 7, 8)]])
    assert not G.from_bars([["ALDER 1", "5"], *[[str(n), "5"] for n in range(2, 13)]])
    assert not G.from_bars([["1", "5"], ["2", "6"]]) and not G.from_bars([]) and not G.from_bars([["", ""]] * 8)


def lined(*columns, high=120):
    """Boxes of writing: for each column, [(top, bottom, how), ...]. how: "number" (strokes all the way down),
    "line" (drawn under a number, sloping a little)."""
    import numpy as np
    wide = 130
    ink = np.zeros((high, wide * len(columns)), bool)
    for c, things in enumerate(columns):
        for a, b, how in things:
            if how == "number":
                for x in (30, 48, 66):
                    ink[a:b, c * wide + x:c * wide + x + 3] = True
                    ink[a:a + 3, c * wide + x:c * wide + x + 10] = True
            else:
                for x in range(10, 110):
                    y = a + (x - 10) // 25
                    ink[y:y + 2, c * wide + x] = True
    return ink, [(c * wide + 5, (c + 1) * wide - 5) for c in range(len(columns))]


def test_a_line_under_a_number_doesnt_join_it_to_its_total():
    n = "number"
    two = [(2, 24, n), (26, 28, "line"), (36, 62, n)]
    ink, spots = lined([(4, 20, n), (38, 56, n)], two, two, two, two)
    places, cost = [[0] * 5, [70] * 5, [119] * 5], [0.0, 0.0, 0.0]
    G._part(ink, spots, places, cost, 28.0)
    assert len(places) == len(cost) == 4
    assert places[0] == [0] * 5 and places[2] == [70] * 5 and all(24 <= y <= 38 for y in places[1])


def test_a_tall_total_is_never_split():
    n = "number"
    for names in ([(10, 40, n)], [(4, 22, n)], []):
        for after in ([], [(74, 90, n)]):
            ink, spots = lined(names + after, *[[(2, 52, n)]] * 4)
            places, cost = [[0] * 5, [60] * 5, [100] * 5, [119] * 5], [0.0] * 4
            was = [list(r) for r in places]
            G._part(ink, spots, places, cost, 28.0)
            assert places == was and len(cost) == 4
    # one column with two lines (a note under a number) isn't two rows
    ink, spots = lined([(4, 22, n)], [(2, 20, n), (30, 48, n)], *[[(2, 22, n)]] * 3)
    places = [[0] * 5, [60] * 5, [119] * 5]
    G._part(ink, spots, places, [0.0] * 3, 28.0)
    assert len(places) == 3


def test_two_rows_whose_numbers_touch_are_told_by_their_names():
    n = "number"
    ink, spots = lined([(5, 22, n), (33, 50, n)], *[[(0, 26, n), (26, 52, n)]] * 4)
    # the cut slid below both rows of numbers, though not their names
    places = [[0] * 5, [28, 48, 50, 51, 50], [56] * 5, [119] * 5]
    G._part(ink, spots, places, [0.0] * 4, 28.0)
    assert len(places) == 4 and places[1][0] == 28 and all(20 <= y <= 33 for y in places[1][1:])
    # names that are further apart belong to a tall total and what comes after it
    ink, spots = lined([(5, 22, n), (48, 65, n)], *[[(0, 52, n)]] * 4)
    places = [[0] * 5, [44, 54, 54, 54, 54], [70] * 5, [119] * 5]
    was = [list(r) for r in places]
    G._part(ink, spots, places, [0.0] * 4, 28.0)
    assert places == was


def test_numbers_are_asked_for_the_short_way(form):
    """A list for each row instead of a name for every box: about half as much for the AI to write
    (2026-12-05: a page of the owner's took 80 s instead of 226 s, with the same numbers)."""
    g = G.find(form)
    rows = G.rows_of(g)
    some, asked = rows.full[:5], []
    want = [[f"{k}{c}" for c in "abcde"] for k in range(5)]

    def ask(prompt, picture, shape, boxes):
        asked.append((prompt, shape, boxes))
        return json.dumps({r: want[n] for n, r in enumerate(shape["properties"])}), False
    got, whole = G.read_rows(g, rows, some, ask, [1, 2, 3, 4, 5])
    assert whole and got == want and len(asked) == 1
    prompt, shape, boxes = asked[0]
    assert prompt == G.SHORT and boxes == 5025 and shape["properties"]["r1"] == {
        "type": "array", "items": {"type": "string"}, "minItems": 5, "maxItems": 5}
    ctx, answer = G.room(G.piece(g, rows, some, [1, 2, 3, 4, 5]), boxes)
    assert ctx == G.ROOM_LEAST and 400 < answer < 1000


@pytest.mark.parametrize("answer,why", [
    ({"r1": ["5", "6", "7", "8", "9"], "r2": ["", "", "", "", "3"]}, "a number where there's no writing"),
    ({"r1": ["5", "6", "7", "8"], "r2": ["1", "", "", "", ""]}, "a list that's too short"),
    ({"r1": ["5", "6", "7", "8", "9"]}, "a row left out")])
def test_anything_odd_the_short_way_is_read_the_keyed_way(form, answer, why):
    g = G.find(form)
    rows = G.rows_of(g)
    some = rows.full[:2]
    rows.ink = dict(rows.ink)
    rows.ink[some[1]] = [0, 1]                  # only a name and one number in the second row
    asked = []

    def ask(prompt, picture, shape, boxes):
        asked.append(prompt)
        if prompt == G.SHORT:
            return json.dumps(answer), False
        return json.dumps({"r1": {f"c{c}": str(c) for c in range(1, 6)}, "r2": {"c1": "4"}}), False
    got, whole = G.read_rows(g, rows, some, ask, [1, 2, 3, 4, 5])
    assert asked == [G.SHORT, G.BODY], why
    assert whole and got == [["1", "2", "3", "4", "5"], ["4", "", "", "", ""]]


def test_one_room_for_a_whole_page(form):
    """A change of room loads the AI again: 10-25 s each time."""
    g = G.find(form)
    rows = G.rows_of(g)
    sizes = {G.room(G.piece(g, rows, some, only), n)[0]
             for some in G.groups(rows) for only, n in (([0], len(some)), ([1, 2, 3, 4, 5], 5 * len(some) + 5000))}
    sizes.add(G.room(G.heads_picture(g, G.head_boxes(g)), 18)[0])
    assert sizes == {G.ROOM_LEAST}


def test_an_answer_that_was_cut_short_keeps_whole_rows():
    raw = json.dumps({f"r{k}": {"c1": f"name {k}", "c2": str(k)} for k in range(1, 4)})
    got, whole = G.rows_from(raw[:-12], [[0, 1]] * 3, 2)
    assert not whole and got == [["name 1", "1"], ["name 2", "2"], ["", ""]]
    for odd in ("", "[]", "null", "nonsense", '{"r1": 5}', '{"r1": {"c1": null}}'):
        assert G.rows_from(odd, [[0, 1]], 2)[0] == [["", ""]]


class FakeRows:
    def __init__(self, ink):
        self.ink = dict(enumerate(ink))


def test_a_number_across_two_rows_goes_with_the_rest_of_its_row():
    every, some = [0, 1, 2, 3], [0, 1]
    # 88 is given beside a crossed-out name, and its own row has the other totals
    got = G.settle(FakeRows([[0, 3], every]), [["ELM", "", "", "88"], ["Total", "31", "52", ""]], some)
    assert got == [["ELM", "", "", ""], ["Total", "31", "52", "88"]]
    # given in both
    got = G.settle(FakeRows([[0, 3], every]), [["ELM", "", "", "88"], ["Total", "31", "52", "88"]], some)
    assert got == [["ELM", "", "", ""], ["Total", "31", "52", "88"]]
    # two real rows with the same number, or one really empty, are left alone
    for same in ([["A", "5", "6", "7"], ["B", "5", "6", "7"]], [["A", "", "", "7"], ["B", "1", "2", ""]]):
        assert G.settle(FakeRows([[0, 3], [0, 1, 2]]), [list(r) for r in same], some) == same
    # rows that aren't next to each other
    far = [["ELM", "", "", "88"], ["Total", "31", "52", ""]]
    assert G.settle(FakeRows([[0, 3], [], every]), [list(r) for r in far], [0, 2]) == far
    # a smudge read as the number beside it; a real number on its own stays
    assert G.settle(FakeRows([every, [1]]), [["Total", "31", "52", "88"], ["", "88", "", ""]], some)[1] == [""] * 4
    assert G.settle(FakeRows([every, [1]]), [["Total", "31", "52", "88"], ["", "99", "", ""]], some)[1][1] == "99"
    # hardly any of it is in its own row's box
    got = G.settle(FakeRows([[0, 2, 3], [1]]), [["Total", "", "52", "88"], ["", "31", "", ""]], some)
    assert got == [["Total", "31", "52", "88"], [""] * 4]
    # but not when more is missing, it has a name, it's a row further on, or it could be either row's
    for ink, rows_, at in (([[0, 3], [1]], [["Total", "", "", "88"], ["", "31", "", ""]], [0, 1]),
                           ([[0, 2, 3], [0, 1]], [["Total", "", "52", "88"], ["ELM", "31", "", ""]], [0, 1]),
                           ([[0, 2, 3], [], [1]], [["Total", "", "52", "88"], ["", "31", "", ""]], [0, 2])):
        assert G.settle(FakeRows(ink), [list(r) for r in rows_], at) == rows_
    both = [["A", "", "52", "88"], ["", "31", "", ""], ["B", "", "7", "9"]]
    assert G.settle(FakeRows([[0, 2, 3], [1], [0, 2, 3]]), [list(r) for r in both], [0, 1, 2]) == both


# ---------------------------------------------------------------------------
# totals: only ever pointed out
# ---------------------------------------------------------------------------
def table():
    return [[n, *v] for n, v, _ in made_up_rows()]


def test_a_total_that_doesnt_add_up_is_pointed_out_and_nothing_is_changed():
    rows = table()
    rows[4][2] = str(int(rows[4][2]) + 10)
    was = [list(r) for r in rows]
    said = G.sums_say(rows)
    assert rows == was and G.sums(rows)[0] == 14
    assert "column 3" in said and "\u201cBIRCH GROVE 1\u201d to \u201cTotal\u201d" in said and said.count("Check") == 1
    rows[4][2] = "8.3.1"
    assert "isn't a number" in G.sums_say(rows)
    for n in range(3, 8):
        rows[n][1 + n % 5] = "1"
    assert "more don't add up" in G.sums_say(rows) or G.sums_say(rows).count("Check") <= 3


def test_totals_made_another_way_never_cause_a_warning():
    rows = [[n, *(["5"] * 5 if t else v)] for n, v, t in made_up_rows()]
    assert G.sums(rows) == (0, []) and G.sums_say(rows) == ""           # none of them add up: not that sort
    assert G.sums_say([["Total", "5", "6"]]) == G.sums_say([]) == G.sums_say([["a", "1", "2"], ["b", "3", "4"]]) == ""


@pytest.mark.parametrize("said,worth", [("12,345", 1234500), ("$12.50", 1250), ("07", 700), ("5.5", None), ("3A", None),
                                        ("", None), ("1 2", None), ("12,34", None), ("[?]", None)])
def test_what_counts_as_a_number(said, worth):
    assert G.number(said) == worth


# ---------------------------------------------------------------------------
# in Transcribe
# ---------------------------------------------------------------------------
@pytest.fixture
def page(tmp_path, monkeypatch, form):
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")
    form.convert("RGB").save(tmp_path / "fair.png")

    def make(kind):
        p, = H.pages_of([str(tmp_path / "fair.png")])
        p.kind = kind
        return p
    return make


def answers(monkeypatch, rows=None):
    ask, asked = stand_in(rows or made_up_rows())

    def ask_ai(prompt, image, shape, ctx, most, compact=False):
        if not prompt.startswith(D.PROMPT):
            assert compact, "printed tables ask for one-line answers"
        if prompt.startswith(D.PROMPT):
            asked.append((prompt,))
            return json.dumps({"blocks": [{"kind": "heading", "text": "RECORD OF THE VILLAGE FAIR"}, {"kind": "paragraph", "text": "ok"}]}), False
        return ask(prompt, Image.new("L", (10, 10)), shape, sum(len(r.get("properties", ())) for r in shape["properties"].values()))
    monkeypatch.setattr(H, "ask_ai", ask_ai)
    return asked


def test_tables_and_everything_both_use_the_lines(page, monkeypatch):
    rows = made_up_rows()
    want = [[n, *v[:4], "", "", v[4]] for n, v, _ in rows]
    answers(monkeypatch)
    p, steps = page("table"), []
    H.read_page(p, say=lambda f, m="": steps.append((round(f, 2), m)))
    assert p.table["title"] == "RECORD OF THE VILLAGE FAIR" and p.table["notes"] == "ok" and p.table["heads"]
    assert p.table["rows"][1:] == want and p.note == "" and p.by == H.BY
    assert steps == sorted(steps) and any("part 2 of" in m for _, m in steps)
    answers(monkeypatch)
    p = page("doc")
    H.read_page(p)
    lines = p.lines()
    assert lines[:2] == [("h1", "RECORD OF THE VILLAGE FAIR"), ("p", "ok")]
    assert [s for s, _ in lines[2:]] == ["th"] + ["tr"] * len(rows)
    assert [w.split("\t") for _, w in lines[3:]] == want
    assert H.totals_say("doc", lines) == "" == H.totals_say("text", lines)
    s, w = lines[5]
    lines[5] = (s, w.replace(want[2][1], D.BOLD + "999" + D.BOLD_END))
    assert "column 2" in H.totals_say("doc", lines)
    # plain text and recipes never look for lines
    assert H.printed_table(page("text")) is None and H.printed_table(page("recipe")) is None


def test_checking_again_with_the_same_answers_changes_nothing(page, monkeypatch):
    answers(monkeypatch)
    p = page("table")
    H.read_page(p)
    sizes = []
    for _ in range(3):
        asked = answers(monkeypatch)
        new = H.check_page(p)
        assert new.table == p.table and not new.review["added"] and not new.review["differ"] and not new.review["lost"]
        sizes.append(len(asked))
        p = new
    assert len(set(sizes)) > 1                  # rows are with others each time


def test_a_blank_form_is_only_its_headings(tmp_path, monkeypatch):
    """Asked for a whole blank form, the AI went on and on."""
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")
    draw([]).save(tmp_path / "blank.png")
    for kind in ("table", "doc"):
        asked = answers(monkeypatch)
        p, = H.pages_of([str(tmp_path / "blank.png")])
        p.kind = kind
        H.read_page(p)
        assert len(asked) == 2 and p.note == ""         # the headings, and the words above the table
        if kind == "table":
            assert p.table["heads"] and len(p.table["rows"]) == 1 and p.table["rows"][0][-1] == "VISITORS"
        else:
            assert [s for s, _ in p.lines()] == ["h1", "p", "th"]
        assert H.totals_say(kind, p.lines()) == ""


def test_stopping_or_trouble_changes_nothing(page, monkeypatch):
    p = page("doc")
    p.read = True
    p.set_lines([("p", "Mine")])
    with pytest.raises(H.Stopped):
        H.read_page(p, stop=lambda: True)

    def gone(*a, **k):
        raise H.HandError("The AI on this PC didn't answer.")
    monkeypatch.setattr(H, "ask_ai", gone)
    with pytest.raises(H.HandError):
        H.read_page(p)

    def stuck(*a, **k):
        raise H.Stuck("stuck")
    monkeypatch.setattr(H, "ask_ai", stuck)
    with pytest.raises(H.HandError):
        H.read_page(p)
    assert p.lines() == [("p", "Mine")]


def test_a_page_whose_lines_cant_be_looked_for_is_read_the_usual_way(page, monkeypatch):
    monkeypatch.setattr(G, "find", lambda im: 1 / 0)
    assert H.printed_table(page("table")) is None


def kept_before(p, rows):
    """As 1.7 kept a page it had read (wrongly)."""
    p.read, p.table = True, Y.clean_table({"title": "", "heads": False, "rows": rows, "notes": ""})
    p.seen = sorted(R.keys(p.lines()))
    p.by = ""
    p.save()


def test_a_page_read_before_is_read_again_only_if_nothing_was_changed(page, monkeypatch):
    jumbled = [["ALDER 1", "2", "3"], ["all", "mixed", "up"]]
    p = page("table")
    kept_before(p, jumbled)
    asked = answers(monkeypatch)
    now, = H.transcribe([p.path], kind="table")
    assert asked and len(now.table["rows"]) == len(made_up_rows()) + 1 and now.before["why"] == "table"
    # it comes back as it is now, and Undo brings back the old one, which then stays
    asked = answers(monkeypatch)
    back, = H.transcribe([p.path], kind="table")
    assert not asked and back.table == now.table and back.put_back() and back.table["rows"] == jumbled
    back.save()
    back, = H.transcribe([p.path], kind="table")
    assert not asked and back.table["rows"] == jumbled
    # one they've corrected is never read again
    q = page("table")
    kept_before(q, jumbled)
    q.table["rows"][0][1] = "corrected"
    q.save()
    back, = H.transcribe([p.path], kind="table")
    assert not asked and back.table["rows"][0][1] == "corrected"


def test_if_reading_it_again_fails_the_old_one_is_still_there(page, monkeypatch):
    p = page("table")
    kept_before(p, [["old", "1"]])

    def gone(*a, **k):
        raise H.HandError("The AI on this PC didn't answer.")
    monkeypatch.setattr(H, "ask_ai", gone)
    back, = H.transcribe([p.path], kind="table")
    assert back.read and back.table["rows"] == [["old", "1"]] and back.before is None and back.note == ""


def test_an_ordinary_page_read_before_isnt_read_again(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")
    Image.new("RGB", (900, 1200), "white").save(tmp_path / "x.png")
    p, = H.pages_of([str(tmp_path / "x.png")])
    p.kind = "table"
    kept_before(p, [["a", "1"]])
    looked = []
    find = G.find
    monkeypatch.setattr(G, "find", lambda im: looked.append(1) or find(im))
    for _ in range(3):
        assert H.unread(H.pages_of([p.path]), "table") == []
    assert len(looked) == 1                     # and it's only looked at once
