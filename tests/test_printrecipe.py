"""Printing a recipe, without a printer: what would be on each sheet. NOTHING here may print on paper.
With TRANSCRIBE_PRINT_TEST=1, one test also prints to a file with "Microsoft Print to PDF"."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import handwriting as H  # noqa: E402
import printrecipe as P  # noqa: E402

pytestmark = pytest.mark.skipif(os.name != "nt", reason="the Windows fonts")
LETTER = {"dpi": 600, "wide": 8.0, "high": 10.5, "left": 0.5, "top": 0.5, "right": 0.5, "bottom": 0.5}


def recipe(items=8, steps=5, **kw):
    words = "Stir it slowly in the big blue bowl until it is smooth and even all the way through."
    return dict({"title": "Best Pie", "from": "Jo", "makes": "8 slices", "link": "https://example.com/" + "pie-" * 40,
                 "ingredients": [(f"{n} cups", f"thing number{n}") for n in range(1, items + 1)],
                 "steps": [f"Step{n} begins. {words}" for n in range(1, steps + 1)], "notes": "Keeps a week.\nFreezes."},
                **kw)


def said(sheets):
    return [" ".join(p[1] for _, row in s["rows"] for p in row["parts"]) for s in sheets]


def test_every_word_is_printed_in_order():
    r = recipe(30, 40)
    sheets, _ = P.layout([r], 2100, 2850, 300)
    text = " ".join(said(sheets))
    assert len(sheets) > 1 and [s["foot"] for s in sheets][0] == f"Best Pie   ·   Page 1 of {len(sheets)}"
    want = ["Best Pie", "From: Jo", "Makes: 8 slices"] + [f"{n} cups thing number{n}" for n in range(1, 31)] + [
        f"{n}. Step{n} begins." for n in range(1, 41)] + ["Keeps a week.", "Freezes."]
    at = -1
    for w in want:
        new = text.find(w, at + 1)
        assert new > at, w
        at = new
    assert r["link"] in text.replace(" ", "") and text.count("through.") == 40


def test_lines_stay_inside_the_paper_and_headings_are_never_alone():
    for items, steps in ((3, 60), (45, 10), (70, 3), (38, 38)):
        sheets, let = P.layout([recipe(items, steps)], 2100, 2850, 300)
        for s in sheets:
            ys = [y for y, _ in s["rows"]]
            assert ys == sorted(ys) and all(y + row["high"] <= 2851 for y, row in s["rows"])
            for _, row in s["rows"]:
                for x, text, name, points, _ in row["parts"]:
                    assert x + let.width(text, name, points) <= 2101, text
            assert s["rows"][-1][1]["parts"][0][1] not in ("Ingredients", "Steps", "Notes")


def test_a_recipe_that_nearly_fits_is_made_to_fit_one_sheet_but_stays_readable():
    sizes = []
    for steps in range(1, 40):
        sheets, _ = P.layout([recipe(14, steps)], 2100, 2850, 300)
        size = next(p[3] for _, row in sheets[0]["rows"] for p in row["parts"] if p[1].startswith("1 cups"))
        sizes.append((len(sheets), size))
    assert sizes[0] == (1, P.SIZES[0]) and (1, P.SIZES[-1]) in sizes and sizes[-1][0] > 1


def test_two_columns_only_when_they_save_a_sheet_and_they_read_down_each():
    def columns(r, wide=2100):
        sheets, _ = P.layout([r], wide, 2850, 300)
        return len(sheets), any(len(row["parts"]) == 4 for s in sheets for _, row in s["rows"])
    assert columns(recipe(14, 3)) == (1, False) and columns(recipe(60, 60))[1] is False
    r = next(recipe(20, n) for n in range(5, 40) if columns(recipe(20, n)) == (1, True))
    sheets, let = P.layout([r], 2100, 2850, 300)
    rows = [row["parts"] for _, row in sheets[0]["rows"] if len(row["parts"]) == 4]
    assert [p[1][1] for p in rows] == [f"thing number{n}" for n in range(1, 11)]
    assert [p[3][1] for p in rows] == [f"thing number{n}" for n in range(11, 21)]
    for p in rows:
        assert p[1][0] + let.width(*p[1][1:4]) < p[2][0]
    assert columns(r, 1200)[1] is False                         # no room for two on small paper


def test_a_short_step_is_never_split_between_sheets():
    sheets, _ = P.layout([recipe(30, 60)], 2100, 2850, 300)
    assert len(sheets) > 2
    for text in said(sheets):
        assert text.count("begins.") == text.count("through.")


def test_the_size_is_one_of_ours():
    sizes = []
    for steps in (1, 10, 30, 60):
        sheets, _ = P.layout([recipe(14, steps)], 2100, 2850, 300)
        sizes.append((len(sheets), next(p[3] for _, row in sheets[0]["rows"] for p in row["parts"] if p[1] == "1 cups")))
    assert all(size == P.USUAL for n, size in sizes if n > 1) and min(P.SIZES) >= 9.5


def test_each_recipe_starts_its_own_sheet_and_bare_ones_work():
    bare = dict.fromkeys(("title", "from", "makes", "link", "notes"), "")
    sheets, _ = P.layout([recipe(), dict(bare, ingredients=[], steps=["Mix."]),
                          dict(bare, ingredients=[("", "salt")], steps=[])], 2100, 2850, 300)
    text = said(sheets)
    assert len(text) == 3 and text[1] == "Steps 1. Mix." and text[2] == "Ingredients salt"


def test_long_amounts_and_small_paper_still_fit():
    r = recipe(ingredients=[("1 very long amount that goes on and on and on for a very long way", "salt"), ("2", "eggs")])
    for wide, high in ((2100, 2850), (900, 1500)):              # a letter sheet, and a 3 x 5 card
        sheets, let = P.layout([r], wide, high, 300)
        for s in sheets:
            for _, row in s["rows"]:
                ends = [(x, x + let.width(t, n, p)) for x, t, n, p, _ in row["parts"]]
                assert all(b <= wide + 1 for _, b in ends)
                assert all(a[1] <= b[0] for a, b in zip(ends, ends[1:])), "words on top of each other"


def test_fractions_and_accents_are_never_drawn_as_boxes():
    let = P.Letters(300)
    for ch in "¼½¾⅓⅔⅛⅜⅝⅞⅕⁄°éñü–’“…×":
        assert any(let._can(n, ch) for n in (P.SANS, *P.OTHERS)), ch
        (font, part), = let.runs(ch, P.SANS, 11)
        assert bytes(font.getmask(part)) != bytes(font.getmask("\U0010ffff")), ch
    assert not let._can(P.SERIF, "\U0010fffe")


def test_the_sheets_are_grey_pictures_with_clear_margins():
    for im in P.draw([recipe(30, 40)], LETTER):
        assert im.mode == "L" and im.size == (2400, 3150)       # never more than 300 dots an inch
        a, b, c, d = im.point(lambda v: 255 - v).getbbox()
        assert a >= 140 and b >= 140 and c <= 2400 - 148 and d <= 3150 - 140
    blank = dict(LETTER, wide=0.5, high=0.5)
    assert list(P.draw([recipe(1, 1)], blank))                  # silly paper doesn't stop it


def test_nothing_to_print_and_no_printer_are_said_plainly(monkeypatch):
    with pytest.raises(H.HandError, match="no recipe here"):
        P.send([])
    monkeypatch.setattr(P, "default_printer", lambda: "")
    with pytest.raises(H.HandError, match="default printer"):
        P.send([recipe()])
    with pytest.raises(H.HandError, match="Couldn't print on No Such Printer"):
        P.send([recipe()], printer="No Such Printer for Transcribe")


class FakeWindows:
    """Stands in for Windows' printing, so nothing is sent to a printer."""

    def __init__(self, start=1, page=1):
        self.did, self.start, self.page = [], start, page

    def GetDeviceCaps(self, dc, n):
        return {88: 600, 90: 600, 8: 4800, 10: 6300, 110: 5100, 111: 6600, 112: 150, 113: 150}[n]

    def CreateDCW(self, *a):
        self.did.append(a[1])
        return 5

    def StartDocW(self, *a):
        P.ctypes.set_last_error(1223 if self.start == -1 else 5)
        return self.start

    def StartPage(self, dc):
        self.did.append("page")
        return self.page

    def __getattr__(self, name):
        return lambda *a: self.did.append(name) or 1


def test_it_goes_to_the_default_printer_and_never_prints_half(monkeypatch):
    from PIL import ImageWin
    drawn = []
    monkeypatch.setattr(ImageWin, "Dib", lambda im: type("D", (), {"draw": lambda s, dc, to: drawn.append((im.size, to))})())
    monkeypatch.setattr(P, "default_printer", lambda: "Kitchen Printer")

    def go(**kw):
        fake = FakeWindows(**kw)
        monkeypatch.setattr(P, "_windows", lambda: (fake, None))
        return fake
    fake = go()
    assert P.send([recipe(), recipe()]) == "Kitchen Printer"
    assert fake.did == ["Kitchen Printer", "page", "EndPage", "page", "EndPage", "EndDoc", "DeleteDC"]
    assert drawn == [((2400, 3150), (0, 0, 4800, 6300))] * 2
    fake = go(page=0)
    with pytest.raises(H.HandError, match="turned on and has paper"):
        P.send([recipe()])
    assert fake.did[-2:] == ["AbortDoc", "DeleteDC"] and "EndDoc" not in fake.did
    for start, trouble in ((-1, P.Canceled), (0, H.HandError)):
        fake = go(start=start)
        with pytest.raises(trouble):
            P.send([recipe()])
        assert fake.did == ["Kitchen Printer", "DeleteDC"]


def test_amounts_in_two_columns_stay_on_one_line():
    amounts = ["2", "1/2 cup plus 1/3 cup", "1/4 teaspoon", "Two 28-ounce cans", "1 teaspoon", "8 ounces"]
    let = P.Letters(300)
    for size in P.TWO_COLUMNS:
        each = (2100 - size * 2 * 300 / 72) / 2
        lines = P._ingredients([(a, "olive oil") for a in amounts], size, each, let, 0.56)
        assert [parts[0][1] for parts, _ in lines] == amounts and not any(more for _, more in lines)


def test_the_printing_program_says_how_it_went(monkeypatch):
    with pytest.raises(H.HandError, match="no recipe here"):
        P.print_apart([])
    # the real program, with a printer that isn't there: nothing can print
    with pytest.raises(H.HandError, match="Couldn't print on No Such Printer \u00e9"):
        P.print_apart([recipe(title="Cr\u00eape \u2153 \U0001f370")], printer="No Such Printer \u00e9")

    def says(out):
        monkeypatch.setattr(P.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": out})())
    says(b'noise from a driver\r\n{"printer": "Kitchen"}\r\n')
    assert P.print_apart([recipe()]) == "Kitchen"
    says(b'{"canceled": true}')
    with pytest.raises(P.Canceled):
        P.print_apart([recipe()])
    for crashed in (b"", b"noise", b"\xff"):
        says(crashed)
        with pytest.raises(H.HandError, match="had a problem"):
            P.print_apart([recipe()])


@pytest.mark.skipif(not os.environ.get("TRANSCRIBE_PRINT_TEST"), reason="only when asked: uses Print to PDF")
def test_windows_really_prints_it_into_a_file(tmp_path):
    import time

    import pypdfium2
    out = tmp_path / "printed.pdf"
    assert P.print_apart([recipe(), recipe(30, 40)], printer="Microsoft Print to PDF", output=str(out))
    for _ in range(100):
        if out.exists() and out.stat().st_size > 1000:
            break
        time.sleep(0.2)
    time.sleep(1)
    doc = pypdfium2.PdfDocument(str(out))
    assert len(doc) == 1 + len(P.layout([recipe(30, 40)], 2100, 2850, 300)[0])
    doc.close()
