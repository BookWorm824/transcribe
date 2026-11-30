"""Typeset pages, Word files and checking a page again, without the AI (a stand-in answers)."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import documents as D  # noqa: E402
import handwriting as H  # noqa: E402
import layouts as Y  # noqa: E402
import rerun as R  # noqa: E402
import wordfile as W  # noqa: E402

B, B_, I, I_ = D.MARKS
WNS = "{" + W.W + "}"


@pytest.fixture(autouse=True)
def apart(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")


def scan(path, lines=12):
    im = Image.new("RGB", (1000, 1300), "white")
    d = ImageDraw.Draw(im)
    for n in range(lines):
        for x in range(100, 880, 14):
            d.rectangle((x, 100 + n * 90, x + 9, 128 + n * 90), fill="black")
    im.save(path)
    return str(path)


def page(tmp_path, kind="doc", lines=None, name="page.png"):
    p, = H.pages_of([scan(tmp_path / name)])
    p.kind, p.read = kind, True
    if lines:
        p.set_lines(lines)
        p.seen = sorted(R.keys(p.lines()))
    return p


def says(monkeypatch, *answers):
    """The AI answers these in turn. -> what it was asked: (words, form)"""
    asked, left = [], list(answers)

    def ask(prompt, image, form, ctx, most):
        asked.append((prompt, form))
        x = left.pop(0) if left else {"blocks": []}
        if isinstance(x, Exception):
            raise x
        return x if isinstance(x, str) else json.dumps(x), False
    monkeypatch.setattr(H, "ask_ai", ask)
    return asked


def blocks(*pairs):
    return {"blocks": [x if isinstance(x, dict) else {"kind": x[0], "text": x[1]} for x in pairs]}


# ---------------------------------------------------------------------------
# nothing saved by an older version is ever lost
# ---------------------------------------------------------------------------
def test_what_finds_saved_pages_never_changes():
    """Every correction anyone has made is found by these words. If this fails, put them back."""
    got = {k: hashlib.sha256(v.encode()).hexdigest()[:16] for k, v in H.KEPT_AS.items()}
    assert got == FROZEN


FROZEN = {"doc": "b04ca3b835f556c7", "text": "1bc30ab6331a2c4a", "recipe": "02272e7a2bc7b25e", "table": "c87bbf919ffe15fc"}


def test_a_page_saved_by_1_5_0_opens_with_its_corrections(tmp_path):
    p = page(tmp_path, "text")
    p.text = "my own correction"
    p.save()
    f, = H.KEPT.glob("*.json")
    d = json.loads(f.read_text("utf8"))
    for k in ("seen", "kept", "review", "runs", "before"):
        d.pop(k, None)                          # 1.5.0 had none of these
    f.write_text(json.dumps(d), encoding="utf8")
    q, = H.pages_of([p.path])
    q.kind = "text"
    assert q.load() and q.text == "my own correction"
    assert (q.seen, q.kept, q.review, q.runs, q.before) == ([], [], {}, 0, None)
    new = H.take_in(q, [("p", "my own correction"), ("p", "a line that was missed")])
    assert new.text.split("\n") == ["my own correction", "a line that was missed"]


def kept_by_1_5_0(p, picked=None):
    """As 1.5.0 kept a page (and what it was last shown as)."""
    p.save()
    f = H.KEPT / (p._key() + ".json")
    d = json.loads(f.read_text("utf8"))
    f.write_text(json.dumps({k: d[k] for k in ("text", "note", "turn", "table") if k in d}), encoding="utf8")
    if picked:
        p._kind_file().write_text(json.dumps({"picked": picked, "kind": p.kind}), encoding="utf8")


def test_pages_corrected_before_1_6_0_come_back_even_though_typeset_is_picked_now(tmp_path, monkeypatch):
    asked = says(monkeypatch, blocks(("title", "Typeset now")))
    p = page(tmp_path, "text")
    p.text = "every word corrected by me"
    kept_by_1_5_0(p)
    back, = H.transcribe([p.path], kind="doc")
    assert not asked and (back.kind, back.text) == ("text", "every word corrected by me")
    back.text += "\nand more"                   # still there after 1.6.0 has kept a change to it
    back.save()
    for _ in range(2):
        back, = H.transcribe([p.path], kind="doc")
        assert not asked and back.kind == "text" and back.text.endswith("and more")
    # they can still have it typeset, and the plain text stays
    new = back.as_kind("doc")
    assert not new.read
    H.read_page(new)
    new.remember_kind("doc")
    back, = H.transcribe([p.path], kind="doc")
    assert back.kind == "doc" and back.lines() == [("title", "Typeset now")] and len(asked) == 1
    assert back.as_kind("text").text.endswith("and more")


def test_a_page_changed_to_a_recipe_before_1_6_0_comes_back_as_one(tmp_path, monkeypatch):
    asked = says(monkeypatch)
    p = page(tmp_path, "recipe")
    p.text = "Pie\n\nSteps\n1. Bake."
    kept_by_1_5_0(p, picked="text")
    back, = H.transcribe([p.path], kind="doc")
    assert not asked and (back.kind, back.text) == ("recipe", p.text)


def test_plain_text_read_by_1_6_0_doesnt_stop_everything_being_typeset(tmp_path, monkeypatch):
    asked = says(monkeypatch, "Plain words", blocks(("title", "Typeset")), blocks(("title", "Blank one")))
    p, = H.transcribe([scan(tmp_path / "a.png")], kind="text")
    assert p.text == "Plain words"
    p, = H.transcribe([p.path], kind="doc")
    assert p.kind == "doc" and len(asked) == 2
    # nor does a page where 1.5.0 found nothing
    q = page(tmp_path, "text", name="b.png")
    q.note = H.BLANK
    Image.open(q.path).rotate(90).save(q.path)          # a different page from the first
    q, = H.pages_of([q.path])
    q.kind, q.read = "text", True
    kept_by_1_5_0(q)
    q, = H.transcribe([q.path], kind="doc")
    assert q.kind == "doc" and len(asked) == 3


@pytest.mark.parametrize("bad", [{"seen": 5, "kept": "x", "review": [1], "runs": "y", "before": 3},
                                 {"seen": [1, None], "kept": [[1], "ab"], "review": {"differ": [4], "added": 1},
                                  "before": {"text": 4}}])
def test_a_damaged_saved_check_never_loses_the_words(tmp_path, bad):
    p = page(tmp_path, "doc", [("p", "Kept words.")])
    p.save()
    f, = H.KEPT.glob("*.json")
    f.write_text(json.dumps({**json.loads(f.read_text("utf8")), **bad}), encoding="utf8")
    q, = H.pages_of([p.path])
    q.kind = "doc"
    assert q.load() and q.lines() == [("p", "Kept words.")]
    new = H.take_in(q, [("p", "Kept words."), ("p", "Another line here.")])
    assert new.lines()[0] == ("p", "Kept words.") and len(new.lines()) == 2
    new.put_back()
    assert new.lines() == [("p", "Kept words.")]


# ---------------------------------------------------------------------------
# typeset pages
# ---------------------------------------------------------------------------
def test_every_kind_of_block_is_read_and_kept():
    raw = json.dumps(blocks(*[(ai, f"The {ai}") for ai, _, _ in D.STYLES],
                            {"kind": "table", "headings": True, "rows": [["A", "B"], ["1", ""], ["", ""]]},
                            {"kind": "picture", "text": "A map", "box": [10, 20, 300, 2000]},
                            ("something new", "Still kept")))
    lines, whole = D.from_ai(raw)
    assert whole and [s for s, _ in lines] == [o for _, o, _ in D.STYLES] + ["th", "tr", "pic", "p"]
    assert lines[-4:] == [("th", "A\tB"), ("tr", "1\t"), ("pic", "10,20,300,1000\tA map"), ("p", "Still kept")]
    assert D.parse(D.dump(lines)) == lines


def test_bold_and_italic_are_kept_and_other_signs_are_left_alone():
    lines, _ = D.from_ai(json.dumps(blocks(("paragraph", "A <b>bold <i>both</i></b> word, 3 < 4 > 2 & <x>, <b>never closed"))))
    words = lines[0][1]
    assert words == f"A {B}bold {I}both{I_}{B_} word, 3 < 4 > 2 & <x>, never closed"
    assert D.from_runs(D.runs(words)) == words
    assert D.plain(words) == "A bold both word, 3 < 4 > 2 & <x>, never closed"


def test_an_answer_cut_short_keeps_every_whole_block():
    raw = json.dumps(blocks(("heading", "One"), ("paragraph", "Two"), ("paragraph", "Three is cut")))
    lines, whole = D.from_ai(raw[:-15])
    assert not whole and lines == [("h1", "One"), ("p", "Two")]
    assert D.from_ai("nothing like it") == ([], False)


def test_words_without_a_style_are_never_lost():
    assert D.parse("just words\nzz\tmore\nh1\tHead") == [("p", "just words"), ("p", "zz more"), ("h1", "Head")]


def test_saved_as_text_and_for_excel(tmp_path):
    p = page(tmp_path, "doc", [("title", "Report"), ("bullet", "One"), ("bullet", f"{B}Two{B_}"), ("th", "Item\tCost"),
                               ("tr", "Seeds\t$12.50"), ("pic", "1,1,500,500\tA map")])
    text = H.all_text([p])
    assert "Report\n\n• One\n• Two\n\nItem" in text and "[Picture: A map]" in text and B not in text
    out = H.write_sheet([p], tmp_path / "x")
    with zipfile.ZipFile(out) as z:
        sheets = "".join(z.read(n).decode("utf8") for n in z.namelist() if n.endswith(".xml"))
    assert "Seeds" in sheets and "12.5" in sheets


def test_out_names():
    p = type("P", (), {"path": "C:/x/My report.pdf", "web": False, "kind": "doc", "text": ""})()
    assert [H.out_name([p], e) for e in (".docx", ".xlsx", ".txt")] == [
        "My report (typeset).docx", "My report (spreadsheet).xlsx", "My report (plain text).txt"]


# ---------------------------------------------------------------------------
# Word
# ---------------------------------------------------------------------------
def word(path):
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        parts = {n: z.read(n) for n in z.namelist()}
    for n, data in parts.items():
        if n.endswith((".xml", ".rels")):
            ET.fromstring(data)
    return parts, ET.fromstring(parts["word/document.xml"])


def test_word_has_every_word_with_real_styles_tables_and_pictures(tmp_path):
    lines = [(s, f"The {n} {B}bold{B_} & <tags> \"quotes\" [?]") for _, s, n in D.STYLES]
    p = page(tmp_path, "doc", [*lines, ("th", "A\tB"), ("tr", "1\t"), ("t1", "x\ty"), ("pic", "100,50,900,400\tFig. 1")])
    out, missed = H.write_word([p], tmp_path / "Report")
    assert out.endswith("Report.docx") and missed == 0
    parts, doc = word(out)
    styles = [x.get(WNS + "val") for x in doc.iter(WNS + "pStyle")]
    assert {W.LOOKS[s][0] for _, s, _ in D.STYLES if s in W.LOOKS} <= set(styles)
    for _, _, name in D.STYLES:
        assert any(f'The {name} bold & <tags> "quotes" [?]' == "".join(t.text or "" for t in para.iter(WNS + "t"))
                   for para in doc.iter(WNS + "p"))
    tables = list(doc.iter(WNS + "tbl"))
    assert [len(list(t.iter(WNS + "tr"))) for t in tables] == [2, 1] and len(list(doc.iter(WNS + "tblHeader"))) == 1
    body = [x.tag for x in doc[0]]
    assert all((a, b) != (WNS + "tbl",) * 2 for a, b in zip(body, body[1:])), "two tables touching would be one"
    im = Image.open(__import__("io").BytesIO(parts["word/media/picture1.jpg"]))
    assert im.size == (800, 455)                # just its part of the page
    # every picture the page names is there, and the other way round
    rels = parts["word/_rels/document.xml.rels"].decode()
    assert rels.count("media/picture") == 1 and b'r:embed="rIdPic1"' in parts["word/document.xml"]


def test_each_scanned_page_starts_on_a_new_one(tmp_path):
    a = page(tmp_path, "doc", [("p", "First page")], "a.png")
    b = page(tmp_path, "doc", [("th", "Starts\twith a table"), ("tr", "1\t2")], "b.png")
    c = page(tmp_path, "doc", [("pic", "1,1,500,500\t"), ("p", "After")], "c.png")
    _, doc = word(H.write_word([a, b, c], tmp_path / "out.docx")[0])
    assert len(list(doc.iter(WNS + "pageBreakBefore"))) == 2


def test_a_picture_that_cant_be_cut_out_keeps_its_caption_and_is_counted(tmp_path):
    p = page(tmp_path, "doc", [("p", "Words"), ("pic", "1,1,500,500\tThe old mill")])
    Path(p.path).unlink()
    out, missed = H.write_word([p], tmp_path / "out.docx")
    _, doc = word(out)
    words = "".join(t.text or "" for t in doc.iter(WNS + "t"))
    assert missed == 1 and "Words" in words and "The old mill" in words


def test_word_with_odd_letters_and_very_wide_tables(tmp_path):
    p = page(tmp_path, "doc", [("p", "bell\x07 null\x00 half\ud83d whole\U0001F600 end"), ("t1", "\t".join(map(str, range(90))))])
    _, doc = word(H.write_word([p], tmp_path / "o.docx")[0])
    words = " ".join(t.text or "" for t in doc.iter(WNS + "t"))
    assert "whole\U0001F600 end" in words and words.split()[:3] == ["bell", "null", "half"]
    assert len(list(doc.iter(WNS + "gridCol"))) == W.MOST_COLS and "88" in words and "89" in words


def test_every_kind_of_page_goes_in_one_word_file(tmp_path):
    text = page(tmp_path, "text", name="a.png")
    text.text = "Dear Sir,\nYours"
    table = page(tmp_path, "table", name="b.png")
    table.table = Y.clean_table({"title": "Costs", "heads": True, "rows": [["A", "B"], ["1", "2"]], "notes": "n"})
    recipe = page(tmp_path, "recipe", name="c.png")
    recipe.text = "Pie\n\nIngredients\n1 cup\tsugar\n\nSteps\n1. Bake."
    _, doc = word(H.write_word([text, table, recipe], tmp_path / "o.docx")[0])
    words = " ".join(t.text or "" for t in doc.iter(WNS + "t"))
    for x in ("Dear Sir,", "Yours", "Costs", "Pie", "1 cup sugar", "1. Bake."):
        assert x in words


def test_a_failed_save_leaves_the_old_word_file_alone(tmp_path, monkeypatch):
    p = page(tmp_path, "doc", [("p", "New")])
    out = tmp_path / "o.docx"
    out.write_bytes(b"old")
    monkeypatch.setattr(W.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("open in Word")))
    with pytest.raises(OSError):
        W.write_docx(out, Y.together([p]))
    assert out.read_bytes() == b"old" and [f.name for f in tmp_path.iterdir() if f.name.startswith("~")] == []


# ---------------------------------------------------------------------------
# checking again
# ---------------------------------------------------------------------------
def test_closer_parts_cover_the_whole_page_and_never_cut_a_line(tmp_path):
    import numpy as np
    im = Image.open(scan(tmp_path / "x.png")).convert("RGB")
    for count in (1, 2, 3, 4):
        turned, parts = H.closer_parts(im, count)
        assert len(parts) == count
        assert all(a[3] == b[1] for a, b in zip(parts, parts[1:]))      # nothing between two parts
        dark = np.asarray(turned.convert("L")) < 128
        left, top, right, bottom = parts[0][0], parts[0][1], parts[0][2], parts[-1][3]
        assert dark.sum() == dark[top:bottom, left:right].sum()         # nothing left out
        for _, y, _, _ in parts[1:]:
            assert not dark[y].any()


def test_a_page_with_no_gaps_is_never_cut(tmp_path):
    im = Image.new("RGB", (1000, 1300), "white")
    d = ImageDraw.Draw(im)
    for x in range(100, 900, 40):
        d.line((x, 60, x + 30, 1240), fill="black", width=6)
    assert len(H.closer_parts(im, 4)[1]) == 1
    assert H.closer_parts(Image.new("RGB", (50, 50)), 3)[1] == [(0, 0, 50, 50)]
    assert H.closer_parts(Image.new("RGB", (900, 900), "white"), 2)[1][0][0] == 0      # a blank page


def test_a_pictures_place_is_worked_out_for_the_whole_page(tmp_path, monkeypatch):
    p = page(tmp_path)
    im, parts = H.closer_parts(p.picture(closer=True), 2)
    says(monkeypatch, blocks(("paragraph", "Top")), blocks({"kind": "picture", "text": "Map", "box": [0, 0, 1000, 1000]}))
    (_, (style, words)), whole = H.look_closer(p)
    left, top, right, bottom = parts[1]
    want = [left / im.width, top / im.height, right / im.width, bottom / im.height]
    assert style == "pic" and whole
    assert all(abs(a - 1000 * b) <= 1 for a, b in zip(D.box_of(words)[0], want))


def test_a_table_cut_between_two_rows_is_one_table(tmp_path, monkeypatch):
    p = page(tmp_path)
    top = {"kind": "table", "headings": True, "rows": [["A", "B"], ["1", "2"]]}
    end = {"kind": "table", "headings": False, "rows": [["3", "4"]]}
    says(monkeypatch, blocks(top), blocks(end))
    assert H.look_closer(p)[0] == [("th", "A\tB"), ("tr", "1\t2"), ("tr", "3\t4")]


def test_each_check_looks_a_different_way(tmp_path, monkeypatch):
    p = page(tmp_path, "doc", [("p", "Words on the page.")])
    counts = []
    for _ in range(4):
        asked = says(monkeypatch, *[blocks(("paragraph", "Words on the page."))] * 4)
        p = H.check_page(p)
        counts.append(len(asked))
    assert counts == [2, 3, 4, 2] and p.lines() == [("p", "Words on the page.")]


@pytest.mark.parametrize("kind,answer", [
    ("doc", blocks(("paragraph", "Mine."), ("paragraph", "A line that was missed."))),
    ("text", "Mine.\nA line that was missed.")])
def test_a_check_adds_and_the_page_itself_doesnt_change(tmp_path, monkeypatch, kind, answer):
    p = page(tmp_path, kind, [("p", "Mine.")])
    was = p.as_it_is()
    says(monkeypatch, answer, "" if kind == "text" else blocks())
    new = H.check_page(p)
    assert p.as_it_is() == was                              # only the copy changed (so Cancel is safe)
    assert [w for _, w in new.lines()] == ["Mine.", "A line that was missed."]
    assert new.review["added"] == ["A line that was missed."] and new.runs == 1
    assert new.put_back() and [w for _, w in new.lines()] == ["Mine."]
    assert new.put_back() and [w for _, w in new.lines()] == ["Mine.", "A line that was missed."]   # and redo
    assert new.before["redo"] is False


def test_an_ai_that_fails_or_repeats_itself_changes_nothing(tmp_path, monkeypatch):
    p = page(tmp_path, "doc", [("p", "All of my words are here.")])
    says(monkeypatch, H.HandError("stopped"))
    with pytest.raises(H.HandError):
        H.check_page(p)
    says(monkeypatch, *[blocks(*[("paragraph", "the same thing again and again")] * 60)] * 2)
    new = H.check_page(p)
    assert new.lines() == p.lines() and not new.review["added"] and not new.review["lost"]
    says(monkeypatch, "not a form at all", "still not")
    new = H.check_page(p)
    assert new.lines() == p.lines() and not new.review["lost"]
    with pytest.raises(H.Stopped):
        H.check_page(p, stop=lambda: True)


def test_a_check_of_a_page_with_nothing_yet(tmp_path, monkeypatch):
    p = page(tmp_path)
    p.note = H.FAILED
    says(monkeypatch, blocks(("title", "Found now")))
    new = H.check_page(p)
    assert new.lines() == [("title", "Found now")] and new.note == ""
    says(monkeypatch)
    again = H.check_page(page(tmp_path, name="b.png"))
    assert again.note == H.NONE_FOUND["doc"] and not again.words().strip()


def test_choosing(tmp_path):
    p = page(tmp_path, "doc", [("h1", "Costs"), ("th", "Item\tCost"), ("tr", "Seeds\t$12.50"), ("p", "It was cold on Monday.")])
    reading = [("h1", "Costs"), ("th", "Item\tCost"), ("tr", "Seeds\t$17.50"), ("p", "It was cold on Sunday.")]
    new = H.take_in(p, reading)
    assert new.lines() == p.lines() and [d["new"] for d in new.review["differ"]] == ["Seeds\t$17.50", "It was cold on Sunday."]
    assert H.choose(new, 0, True) and H.choose(new, 0, False)
    assert new.lines() == [("h1", "Costs"), ("th", "Item\tCost"), ("tr", "Seeds\t$17.50"), ("p", "It was cold on Monday.")]
    for again in (reading, p.lines(), reading):             # neither is ever asked about again
        new = H.take_in(new, again)
        assert not new.review["differ"] and not new.review["added"]
    assert new.lines()[2:] == [("tr", "Seeds\t$17.50"), ("p", "It was cold on Monday.")]


def test_choosing_after_changing_the_line_replaces_nothing(tmp_path):
    p = page(tmp_path, "doc", [("p", "It was cold on Monday.")])
    new = H.take_in(p, [("p", "It was cold on Sunday.")])
    new.set_lines([("p", "It was cold on Tuesday, I checked.")])
    assert H.choose(new, 0, True) is False
    assert new.lines() == [("p", "It was cold on Tuesday, I checked.")]


def test_questions_not_answered_yet_are_kept_by_the_next_check(tmp_path):
    p = page(tmp_path, "doc", [("p", "It was cold on Monday."), ("p", "The end of the page.")])
    new = H.take_in(p, [("p", "It was cold on Sunday."), ("p", "The end of the page.")])
    new = H.take_in(new, [("p", "It was cold on Monday."), ("p", "The end of the page.")])
    assert [d["new"] for d in new.review["differ"]] == ["It was cold on Sunday."]


def test_taking_out_or_keeping_a_line_that_wasnt_found(tmp_path):
    p = page(tmp_path, "doc", [("th", "Item\tCost"), ("tr", "Seeds\t$12.50"), ("p", "Something it made up entirely.")])
    reading = [("t1", "Seeds\t$12.50")]
    new = H.take_in(p, reading)
    assert new.lines() == p.lines() and new.review["lost"] == ["Item\tCost", "Something it made up entirely."]
    assert H.choose_lost(new, 1, True) and H.choose_lost(new, 0, False)
    assert new.lines() == [("t1", "Seeds\t$12.50"), ("p", "Something it made up entirely.")]
    new = H.take_in(new, reading)
    assert new.review["lost"] == [] and len(new.lines()) == 2
    # and what they took out doesn't come back
    new = H.take_in(new, p.lines())
    assert new.lines() == [("t1", "Seeds\t$12.50"), ("p", "Something it made up entirely.")]


def test_recipes_are_added_to_and_chosen_between(tmp_path):
    p = page(tmp_path, "recipe")
    p.text = "Pie\n\nIngredients\n1 cup\tsugar\n\nSteps\n1. Bake it for an hour."
    p.seen = sorted(R.keys(R.recipe_lines(Y.parse_recipes(p.text))))
    reading = Y.parse_recipes("Pie\n\nIngredients\n1 cup\tsugar\n2\teggs\n\nSteps\n1. Bake it for two hours.")
    new = H.take_in(p, reading)
    r, = Y.parse_recipes(new.text)
    assert ["\t".join(x) for x in r["ingredients"]] == ["1 cup\tsugar", "2\teggs"] and r["steps"] == ["Bake it for an hour."]
    d, = new.review["differ"]
    assert H.choose(new, 0, True) and Y.parse_recipes(new.text)[0]["steps"] == ["Bake it for two hours."]
    assert new.put_back() and new.text == p.text


def test_only_the_difference_is_shown():
    long = " ".join(f"word{n}" for n in range(40))
    mine, new = R.only_the_difference(long + " cost $12.50 in " + long, long + " cost $17.50 in " + long)
    assert mine.startswith("… ") and mine.endswith(" …") and "$12.50" in mine and "$17.50" in new
    assert len(mine.split()) < 20 and R.only_the_difference("", "a\tb") == ("", "a  |  b")
    assert R.only_the_difference("one two", "one") == ("one two", "one")


def test_what_the_ai_is_asked():
    assert H.PROMPTS["recipe"] == H.KEPT_AS["recipe"]       # see handwriting.py: other words lost some
    for kind in ("doc", "text", "table"):
        assert "print" in H.PROMPTS[kind].lower() and "handwrit" in H.PROMPTS[kind].lower(), kind
