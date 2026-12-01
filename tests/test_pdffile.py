"""Saving as a PDF, the font and size choices, and who makes the copies when printing. No AI, no printer."""
import ctypes
import os
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
pdfium = pytest.importorskip("pypdfium2")
import documents as D  # noqa: E402
import handwriting as H  # noqa: E402
import layouts as Y  # noqa: E402
import pagefonts as F  # noqa: E402
import pdffile as P  # noqa: E402
import printrecipe as R  # noqa: E402

B, B_, I, I_ = D.MARKS
pytestmark = pytest.mark.skipif(os.name != "nt", reason="uses Windows' fonts")


@pytest.fixture(autouse=True)
def apart(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")


def page(tmp_path, lines=None, kind="doc", name="page.png"):
    im = Image.new("RGB", (1000, 1300), "white")
    ImageDraw.Draw(im).rectangle((100, 100, 500, 400), fill="green")
    im.save(tmp_path / name)
    p, = H.pages_of([str(tmp_path / name)])
    p.kind, p.read = kind, True
    if lines:
        p.set_lines(lines)
    return p


def read(path):
    """-> each page's words, as someone searching or copying would get them"""
    pdf = pdfium.PdfDocument(str(path))
    try:
        return [pdf[n].get_textpage().get_text_bounded() for n in range(len(pdf))]
    finally:
        pdf.close()


def squash(text):
    return "".join(text.split())


def test_every_style_is_in_it_and_can_be_searched(tmp_path):
    words = f"The {{}} {B}bold{B_} {I}italic{I_} & <tags> \"quotes\" [?] Form 255-K, 1/2 ½ € — “so”"
    p = page(tmp_path, [(s, words.format(n)) for _, s, n in D.STYLES])
    out, missed = H.write_pdf([p], tmp_path / "My report")
    assert out.endswith("My report.pdf") and missed == 0
    got = " ".join("\n".join(read(out)).split())
    for _, _, name in D.STYLES:
        # ordinary spaces and hyphens, so "Form 255-K" can be found
        assert f'The {name} bold italic & <tags> "quotes" [?] Form 255-K, 1/2 ½ € — “so”' in got, name
    assert "\xa0" not in got and "\xad" not in got
    assert Path(out).stat().st_size < 400_000           # only the letters used are in it


@pytest.mark.parametrize("font", F.here())
@pytest.mark.parametrize("size", (F.SIZES[0], F.SIZES[-1]))
def test_every_font_and_size_keeps_every_word(tmp_path, font, size):
    lines = [(s, f"Some {n} words {B}bold{B_} {I}italic{I_} {B}{I}both{I_}{B_} 12-34 " * 3) for _, s, n in D.STYLES]
    lines += [("th", "Item\tCost\tNotes"), ("tr", "Seeds\t\t$12.50"), ("tr", "Rope\t$3.00\tA long note about the rope, its length and who has it now")]
    out, _ = H.write_pdf([page(tmp_path, lines)], tmp_path / "x.pdf", font, size)
    got = squash("".join(read(out)))
    for style, words in lines:
        for box in words.split("\t"):
            assert squash(D.plain(box)) in got, (style, box)


def test_words_in_any_language_and_signs_are_kept(tmp_path):
    said = "Crêpe naïve Живаго Αθήνα 日本語 中文 한글 → ✓"
    out, _ = H.write_pdf([page(tmp_path, [("p", said), ("p", "bell\x07 half\ud83d end")])], tmp_path / "x.pdf")
    got = "\n".join(read(out))
    for word in said.split():
        assert all(P._which(ch, P.OTHERS + F.FONTS["Georgia"]) is None or ch in got for ch in word), word
    assert "bell" in got and "end" in got


def test_long_paragraphs_words_and_tables_go_over_pages_with_nothing_lost(tmp_path):
    lines = [("p", " ".join(f"word{n}" for n in range(2500))), ("p", "x" * 900),
             ("th", "No.\tName\tNotes")] + [("tr", f"{n}\tPerson {n}\t" + f"note{n} " * (n % 9)) for n in range(120)]
    lines += [("t1", " ".join(f"tall{n}" for n in range(1500)) + "\tother"), ("t1", "\t".join(f"c{n}" for n in range(70)))]
    out, _ = H.write_pdf([page(tmp_path, lines)], tmp_path / "x.pdf")
    pages = read(out)
    got = squash("".join(pages))
    assert all(f"word{n}" in got for n in range(2500)) and got.count("x" * 60)
    assert all(squash(f"Person {n}") in got for n in range(120)) and sum(p.count("No.") for p in pages) >= 3
    assert all(f"tall{n}" in got for n in range(1500)) and all(f"c{n}" in got for n in range(70))
    # nothing is off the paper
    pdf = pdfium.PdfDocument(out)
    for n in range(len(pdf)):
        for obj in pdf[n].get_objects():
            left, bottom, right, top = obj.get_bounds() if hasattr(obj, "get_bounds") else obj.get_pos()
            assert left > 60 and right < 612 - 60 and bottom > 50 and top < 792 - 50, (n, left, bottom, right, top)
    pdf.close()


def test_pages_pictures_and_other_kinds(tmp_path):
    a = page(tmp_path, [("p", "First"), ("pic", "100,77,500,308\tThe green barn")], name="a.png")
    text = page(tmp_path, kind="text", name="b.png")
    text.text = "Dear Sir,\n\n    Yours"
    table = page(tmp_path, kind="table", name="c.png")
    table.table = Y.clean_table({"title": "Costs", "heads": True, "rows": [["A", "B"], ["1", "2"]], "notes": "n"})
    recipe = page(tmp_path, kind="recipe", name="d.png")
    recipe.text = "Pie\n\nIngredients\n1 cup\tsugar\n\nSteps\n1. Bake."
    out, missed = H.write_pdf([a, text, table, recipe], tmp_path / "x.pdf")
    pages = read(out)
    assert missed == 0 and [next(w in p for w in (w_,)) for p, w_ in zip(pages, ("First", "Dear Sir,", "Costs", "Pie"))] == [True] * 4
    pdf = pdfium.PdfDocument(out)
    im = pdf[0].render(scale=1).to_pil().convert("RGB")
    green = sum(n for n, c in im.getcolors(1 << 20) if abs(c[1] - 128) < 12 and c[0] < 40 and c[2] < 40)
    assert green > 20_000                               # the picture shows, the right way up
    pdf.close()
    Path(a.path).unlink()
    out, missed = H.write_pdf([a], tmp_path / "y.pdf")
    assert missed == 1 and "The green barn" in read(out)[0]


# ---------------------------------------------------------------------------
# an original is never saved over
# ---------------------------------------------------------------------------
def test_a_pdf_that_was_scanned_is_never_saved_over(tmp_path):
    scan = tmp_path / "Scan.pdf"
    Image.new("RGB", (400, 500), "white").save(scan)
    was = scan.read_bytes()
    p, = H.pages_of([str(scan)])
    p.kind, p.read = "doc", True
    p.set_lines([("p", "Words")])
    assert H.out_name([p], ".pdf") == "Scan (typeset).pdf"
    for name in (scan, tmp_path / "Scan", tmp_path / "SCAN.PDF", tmp_path / "x" / ".." / "scan.pdf"):
        (tmp_path / "x").mkdir(exist_ok=True)
        with pytest.raises(H.HandError, match="originals"):
            H.write_pdf([p], name)
    link = tmp_path / "Another name.pdf"
    os.link(scan, link)                                 # the same file by another name
    with pytest.raises(H.HandError, match="originals"):
        H.write_pdf([p], link)
    assert scan.read_bytes() == was
    out, _ = H.write_pdf([p], tmp_path / "Scan (typeset).pdf")
    assert "Words" in read(out)[0] and scan.read_bytes() == was


def test_a_failed_save_leaves_the_old_pdf_alone(tmp_path, monkeypatch):
    p, out = page(tmp_path, [("p", "New")]), tmp_path / "o.pdf"
    out.write_bytes(b"old")
    monkeypatch.setattr(P.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("it's open")))
    with pytest.raises(OSError):
        H.write_pdf([p], out)
    assert out.read_bytes() == b"old" and not [f for f in tmp_path.iterdir() if f.name.startswith("~")]


# ---------------------------------------------------------------------------
# font and size
# ---------------------------------------------------------------------------
def test_only_real_choices_are_used():
    assert F.chosen() == F.chosen("No such font", "big") == F.chosen(None, 1000) == ("Georgia", 14)
    assert F.chosen("Arial", "11") == ("Arial", 11) and F.chosen("Arial", 1000) == ("Arial", 14)
    assert "Georgia" in F.here() and len(F.here()) > 4


def test_a_page_starts_at_14_and_it_really_is_14(tmp_path):
    import zipfile
    p = page(tmp_path, [("title", "Big"), ("p", "Normal words")])
    assert F.SIZE == 14 and F.chosen() == ("Georgia", 14)
    with zipfile.ZipFile(H.write_word([p], tmp_path / "x.docx")[0]) as z:
        styles = z.read("word/styles.xml").decode()
    assert '<w:sz w:val="28"/><w:szCs w:val="28"/>' in styles            # Word counts in half points
    heights = []
    for size in (None, 14, 11):
        pdf = pdfium.PdfDocument(H.write_pdf([p], tmp_path / f"{size}.pdf", None, size)[0])
        words = pdf[0].get_textpage()
        _, bottom, _, top = words.get_charbox(words.get_text_bounded().index("Normal"), loose=True)
        heights.append(top - bottom)
        pdf.close()
    assert heights[0] == pytest.approx(heights[1]) and heights[1] / heights[2] == pytest.approx(14 / 11, rel=0.02)


def test_word_and_pdf_use_the_font_and_size(tmp_path):
    import zipfile
    p = page(tmp_path, [("title", "Big"), ("p", "Normal words")])
    out, _ = H.write_word([p], tmp_path / "x.docx", "Arial", 22)
    with zipfile.ZipFile(out) as z:
        styles = z.read("word/styles.xml").decode()
    assert "Georgia" not in styles and 'w:ascii="Arial"' in styles and '<w:sz w:val="28"/>' in styles      # 22 isn't a choice
    out, _ = H.write_word([p], tmp_path / "x.docx", "Arial", 20)
    with zipfile.ZipFile(out) as z:
        styles = z.read("word/styles.xml").decode()
    assert '<w:sz w:val="40"/><w:szCs w:val="40"/>' in styles and '<w:sz w:val="73"/>' in styles        # the title grew too
    usual, big = (H.write_pdf([p], tmp_path / f"{n}.pdf", "Arial", n)[0] for n in (11, 20))
    tall = []
    for f in (usual, big):
        pdf = pdfium.PdfDocument(f)
        tall.append(pdf[0].get_textpage().get_charbox(0))
        assert b"Arial" in Path(f).read_bytes() or b"arial" in Path(f).read_bytes()
        pdf.close()
    a, b = ((top - bottom) for _, bottom, _, top in tall)
    assert b / a == pytest.approx(20 / 11, rel=0.05)


def test_a_printed_recipe_uses_them_only_when_chosen():
    r = {"title": "Pie", "from": "", "makes": "", "link": "", "ingredients": [("1 cup", "sugar")], "steps": ["Bake."], "notes": ""}
    fonts = lambda look: {(part[2], round(part[3], 2)) for s in R.layout([r], 2000, 2600, 300, look)[0]        # noqa: E731
                          for _, row in s["rows"] for part in row["parts"]}
    assert ("segoeui.ttf", 14) in fonts(None) and fonts({}) == fonts(None) and ("segoeui.ttf", 11) in fonts({"size": 11})
    assert {f for f, _ in fonts({"font": "Arial"})} == {"arial.ttf", "arialbd.ttf"}
    assert ("segoeui.ttf", 16) in fonts({"size": 16}) and ("arial.ttf", 18) in fonts({"font": "Arial", "size": 18})


# ---------------------------------------------------------------------------
# copies: only one of them makes them
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("wanted,printer_can", [(w, c) for w in (1, 2, 5, 999) for c in (-1, 0, 1, 2, 99, 9999)])
def test_exactly_the_copies_asked_for(wanted, printer_can):
    told, times = R.copies_by(wanted, printer_can)
    assert told * times == wanted and 1 in (told, times)
    assert told == 1 or told <= printer_can
    assert R.copies_by(0, 5) == (1, 1)


def only_the_older_window(monkeypatch):
    import winprint

    def cant(*a):
        raise winprint.Trouble("not here")
    monkeypatch.setattr(winprint, "show", cant)
    monkeypatch.setattr(R, "_note", lambda ex: None)


def test_the_print_window_is_the_size_windows_expects():
    assert ctypes.sizeof(R._PrintWindow) == (136 if ctypes.sizeof(ctypes.c_void_p) == 8 else 84)


@pytest.mark.parametrize("times,both_sides,sheets,want", [
    (1, False, 1, "A"), (1, True, 1, "A"), (3, False, 1, "AAA"), (2, False, 2, "ABAB"),
    (3, True, 1, "A-A-A"), (2, True, 2, "ABAB"), (2, True, 3, "ABC-ABC")])
def test_a_copy_never_starts_on_the_back_of_another(monkeypatch, times, both_sides, sheets, want):
    from PIL import ImageWin
    only_the_older_window(monkeypatch)
    drawn = []

    class Gdi:
        StartDocW = StartPage = EndDoc = DeleteDC = staticmethod(lambda *a: drawn.append("") or 1)

        @staticmethod
        def EndPage(dc):
            drawn.append("|")
            return 1
    monkeypatch.setattr(R, "_windows", lambda: (Gdi, None))
    monkeypatch.setattr(R, "choose", lambda owner: (7, "Kitchen", times, both_sides))
    monkeypatch.setattr(R, "_paper", lambda gdi, dc: ({}, (10, 10)))
    monkeypatch.setattr(R, "draw", lambda recipes, paper, look: iter("ABC"[:sheets]))
    monkeypatch.setattr(ImageWin, "Dib", lambda sheet: type("D", (), {"draw": lambda self, dc, box: drawn.append(sheet)})())
    monkeypatch.setattr(ImageWin, "HDC", lambda dc: dc)
    assert R.send([{"title": "Pie"}], owner=5) == "Kitchen"
    assert [x or "-" for x in "".join(drawn).split("|")][:-1] == list(want)


def test_closing_the_print_window_prints_nothing(monkeypatch):
    only_the_older_window(monkeypatch)

    def closed(owner):
        raise R.Canceled()
    monkeypatch.setattr(R, "_windows", lambda: (None, None))
    monkeypatch.setattr(R, "choose", closed)
    with pytest.raises(R.Canceled):
        R.send([{"title": "Pie"}], owner=5)


def test_a_printed_recipe_starts_at_14_and_only_shrinks_to_fit_one_sheet():
    def sizes(items, look=None):
        r = {"title": "Pie", "from": "", "makes": "", "link": "", "notes": "",
             "ingredients": [("1 cup", f"thing {n}") for n in range(items)], "steps": ["Bake."]}
        sheets = R.layout([r], 2000, 2600, 300, look)[0]
        body = {part[3] for s in sheets for _, row in s["rows"] for part in row["parts"] if part[1] == "Bake."}
        return len(sheets), body.pop()
    assert sizes(5) == (1, 14)
    assert sizes(5, {"size": 11}) == (1, 11)
    fits = [sizes(n) for n in range(5, 120)]
    assert any(many == 1 and size < 14 for many, size in fits)
    assert all(size == 14 for many, size in fits if many > 1) and fits[-1][0] > 1
