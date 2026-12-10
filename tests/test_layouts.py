"""Recipes and tables, without the AI (a stand-in answers). Run with a Python that has pytest."""
import hashlib
import json
import sys
import xml.dom.minidom
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import handwriting as H  # noqa: E402
import layouts as Y  # noqa: E402
from test_handwriting import answers, apart, pic  # noqa: E402,F401


def table(rows, title="", heads=False, notes=""):
    return Y.clean_table({"title": title, "heads": heads, "rows": rows, "notes": notes})


def page(kind, what, name="p.jpg"):
    got = SimpleNamespace(kind=kind, path=name, text="", table=None, joins=True)
    setattr(got, "table" if kind == "table" else "text", what)
    return got


# ---------- tables ----------
def test_empty_boxes_stay_where_they_are():
    t, whole = Y.table_from(json.dumps({"title": " Eggs ", "headings": ["Wk", "Mon", "Tue"], "notes": "a\n b",
                                        "rows": [["1", "", "9"], ["", "", ""], ["2", "8"], ["3", "", ""]]}))
    assert whole and t == {"title": "Eggs", "heads": True, "notes": "a\nb",
                           "rows": [["Wk", "Mon", "Tue"], ["1", "", "9"], ["2", "8", ""], ["3", "", ""]]}


def test_headings_given_twice_are_used_once_and_blank_ones_are_not_headings():
    t, _ = Y.table_from(json.dumps({"title": "", "headings": ["A", "B"], "rows": [["a", "b"], ["1", "2"]], "notes": ""}))
    assert t["rows"] == [["A", "B"], ["1", "2"]]
    t, _ = Y.table_from(json.dumps({"title": "", "headings": ["", ""], "rows": [["1", "2"]], "notes": ""}))
    assert not t["heads"] and t["rows"] == [["1", "2"]]


def test_an_answer_cut_short_keeps_its_whole_rows():
    raw = json.dumps({"title": "Accounts", "headings": ["Day", "Paid"],
                      "rows": [["1", "$2.00"], ["2", "a ] b"], ["3", "$4.00"]], "notes": ""})
    t, whole = Y.table_from(raw[:raw.index('"$4')])
    assert not whole and t["title"] == "Accounts"
    assert t["rows"] == [["Day", "Paid"], ["1", "$2.00"], ["2", "a ] b"]]
    assert Y.table_from("nothing useful") == (table([]), False)


def test_removing_everything_leaves_an_empty_table():
    assert table([["", ""], ["", ""]], heads=True) == {"title": "", "heads": False, "rows": [], "notes": ""}
    assert not Y.has_table(table([])) and Y.has_table(table([], notes="x"))


def test_a_table_as_text_lines_up_and_as_tabs_for_pasting():
    t = table([["Date", "Paid"], ["Mar. 2", ""], ["", "$1"]], "Account", True, "Settled")
    assert Y.table_text(t) == ("Account\n\nDate     Paid\n------   ----\nMar. 2\n         $1\n\nSettled")
    assert "Date\tPaid\nMar. 2\t\n\t$1" in Y.table_text(t, tabs=True)


@pytest.mark.parametrize("a,b,joined", [
    (dict(rows=[["Day", "Paid"], ["1", "2"]], heads=True), dict(rows=[["day.", "Paid:"], ["3", "4"]], heads=True), True),
    (dict(rows=[["Day", "Paid"], ["1", "2"]], heads=True), dict(rows=[["3", "4"]]), True),
    (dict(rows=[["Day", "Paid"], ["1", "2"]], heads=True), dict(rows=[["Name", "Born"], ["3", "4"]], heads=True), False),
    (dict(rows=[["1", "2"]]), dict(rows=[["3", "4", "5"]]), False),
    (dict(rows=[["1", "2"]]), dict(rows=[["3", "4"]], title="Births"), False),
    (dict(rows=[["1", "2"]]), dict(rows=[["Day", "Paid"], ["3", "4"]], heads=True), False)])
def test_only_a_table_that_clearly_carries_on_is_joined(a, b, joined):
    first, second = page("table", table(**a)), page("table", table(**b))
    got = Y.together([first, second])
    assert len(got) == (1 if joined else 2)
    if joined:
        assert got[0][1]["rows"][-1] == ["3", "4"] and len(got[0][1]["rows"]) == 3
        assert len(first.table["rows"]) == 2, "saving must never change the page itself"
    assert len(Y.together([first, page("text", "a letter"), second])) == 3


# ---------- recipes ----------
R1 = {"title": "Ginger Cake", "from": "Nettie", "makes": "1 loaf", "ingredients": [
    {"amount": "1/2 cup", "item": "butter"}, {"amount": "", "item": "flour to make stiff"},
    {"amount": "2 cups sugar", "item": ""}, {"amount": "a lump like a walnut", "item": ""},
    {"amount": "a piece of salt pork the size of an egg", "item": "salt pork"}, {"amount": "", "item": ""}],
    "steps": ["1. Mix and chill. Roll", "thin. Bake 10 min.", "Serve hot."], "notes": "Good\n for company"}


def test_a_recipe_is_tidied_without_losing_words_and_comes_back_the_same():
    r, = Y.recipes_from(json.dumps({"recipes": [R1, {}]}))
    assert r["ingredients"] == [("1/2 cup", "butter"), ("", "flour to make stiff"), ("2 cups", "sugar"),
                                ("", "a lump like a walnut"), ("", "a piece of salt pork the size of an egg")]
    assert r["steps"] == ["Mix and chill. Roll thin. Bake 10 min.", "Serve hot."]
    assert r["notes"] == "Good\nfor company"
    two = [r, dict(r, title="Another", notes="")]
    assert Y.parse_recipes(Y.recipe_text(two)) == two


def test_a_recipe_they_changed_is_understood():
    got, = Y.parse_recipes("Jam\r\nfrom: Aunt Vi\nan old favourite\n\nINGREDIENTS:\n2 1/2 cups sugar\n½ tsp. salt\n"
                           "3 eggs\nbutter\n1 lb.\tplums\tripe\n4 oz\t\n\nsteps\nBoil it.\n2) Cool it.\nNotes\nx\ny")
    assert got["title"] == "Jam" and got["from"] == "Aunt Vi"
    assert got["ingredients"] == [("2 1/2 cups", "sugar"), ("½ tsp.", "salt"), ("3", "eggs"), ("", "butter"),
                                  ("1 lb.", "plums ripe"), ("", "4 oz")]
    assert got["steps"] == ["Boil it.", "Cool it."] and got["notes"] == "an old favourite\nx\ny"
    assert Y.parse_recipes("\n \n-----\n") == []


def test_the_back_of_a_card_joins_the_front():
    front = page("recipe", "Cake\nFrom: Vi\n\nIngredients\n1 cup\tflour")
    back = page("recipe", "From: May\n\nSteps\n1. Bake.\n\n----------\n\nJam")
    (_, cake, _), (_, jam, _) = Y.together([front, back])
    assert cake["steps"] == ["Bake."] and cake["from"] == "Vi" and cake["notes"] == "From: May"
    assert jam["title"] == "Jam"
    assert len(Y.together([back])) == 2                         # nothing before it to join


def test_ingredients_only_in_the_steps_are_noticed():
    def r(items, *steps):
        return [{"ingredients": items, "steps": list(steps)}]
    assert Y.only_in_steps(r([("4", "potatoes")], "Add the potatoes and 1 qt. milk."))
    assert not Y.only_in_steps(r([("1 qt.", "milk"), ("2", "Eggs")], "Heat 1 qt. milk. Bake at 350 for 20 minutes.",
                                 "Beat 2 eggs, add 1 cup more"))


# ---------- everything together, and Excel ----------
MIXED = [page("text", "Dear Amos,\n=1+1", "letter.jpg"), page("recipe", "Cake\n\nIngredients\n1/2 cup\tflour"),
         page("recipe", "Jam\n\nSteps\n1. Boil."),
         page("table", table([["Day", "Paid", "No."], ["3/4", "$1,212.50", "007"]], "A/B: <x> & \"y\"", True, "n"))]


def test_every_page_is_in_the_text():
    text = Y.all_text(MIXED)
    for words in ("Dear Amos,", "1/2 cup  flour", Y.BETWEEN, "1. Boil.", "$1,212.50", "007"):
        assert words in text
    assert "\t" not in text and "1/2 cup\tflour" in Y.all_text(MIXED, tabs=True)


@pytest.mark.parametrize("said,want", [
    ("12", ("12", "0")), ("$0.45", ("0.45", '"$"0.00')), ("1,200", ("1200", "#,##0")),
    ("$1,212.50", ("1212.50", '"$"#,##0.00')), ("0", ("0", "0")), ("1/2", None), ("007", None), ("1,20", None),
    ("Mar. 2", None), ("3-4", None), ("[?]", None), ("", None), ("1234567890123456", None), ("-5", None),
    ("٣", None)])
def test_only_plain_numbers_become_numbers_and_look_the_same(said, want):
    assert Y.as_number(said) == want


def test_sheet_names_are_ones_excel_allows():
    used = set()
    names = [Y._sheet_name(n, used) for n in ("A/B: [x]?*\\", "a b x", "", "History", "'q'", "L" * 40, "L" * 40)]
    assert names == ["A B x", "a b x (2)", "Page", "History page", "q", "L" * 31, "L" * 27 + " (2)"]


def test_the_excel_file_is_sound_and_says_just_what_was_written(tmp_path):
    got = Y.sheets(MIXED)
    assert [n for n, _, _ in got] == ["Writing, letter", "Cake", "Jam", 'A B <x> & "y"'] and got[3][2] == 3
    out = Y.write_xlsx(tmp_path / "x.xlsx", got)
    with zipfile.ZipFile(out) as z:
        parts = {n: z.read(n).decode("utf8") for n in z.namelist()}
    for text in parts.values():
        xml.dom.minidom.parseString(text.encode("utf8"))
    assert "<f>" not in "".join(parts.values()) and ">=1+1</t>" in parts["xl/worksheets/sheet1.xml"]
    last = parts["xl/worksheets/sheet4.xml"]
    assert "<v>1212.50</v>" in last and ">3/4</t>" in last and ">007</t>" in last and 'ySplit="3"' in last
    assert [f.name for f in tmp_path.iterdir()] == ["x.xlsx"]
    assert Y._xml("a\x00\x0b_x000D_<") == "a_x005F_x000D_&lt;"


def test_a_file_open_in_excel_is_left_alone(tmp_path, monkeypatch):
    out = tmp_path / "x.xlsx"
    out.write_bytes(b"old")
    monkeypatch.setattr(Y.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("open")))
    with pytest.raises(OSError):
        Y.write_xlsx(out, Y.sheets(MIXED))
    assert out.read_bytes() == b"old" and [f.name for f in tmp_path.iterdir()] == ["x.xlsx"]


# ---------- reading pages as each kind ----------
def test_writing_corrected_before_recipes_and_tables_still_comes_back(tmp_path):
    """Version 1.0.0 kept its pages under exactly these instructions. Changing them loses corrections."""
    assert hashlib.sha1(H.PROMPT.encode()).hexdigest() == "1d07f58e50f2e7cce919ad869a4ec3c7e250f244"
    p = H.pages_of([pic(tmp_path / "a.png")])[0]
    H.KEPT.mkdir(parents=True)
    key = hashlib.sha1("|".join((p.file_id, "0", "qwen3-vl:8b-instruct", H.PROMPT)).encode()).hexdigest()
    (H.KEPT / (key + ".json")).write_text('{"text": "my words", "note": "", "turn": 90}', encoding="utf8")
    assert p.load() and p.text == "my words" and p.turn == 90


def test_each_kind_asks_its_own_way_and_is_kept_apart(tmp_path, monkeypatch):
    f = pic(tmp_path / "a.png")
    form = json.dumps({"title": "T", "headings": [], "rows": [["1", ""], ["", "2"]], "notes": ""})
    asked = answers(monkeypatch, "Dear Amos,", form, json.dumps({"recipes": [R1]}))
    text, = H.transcribe([f])
    text.text, text.turn = "Dear Amos, (mine)", 90
    text.save()
    grid = text.as_kind("table")
    assert not grid.read and grid.turn == 90
    H.read_page(grid)
    assert grid.table["rows"] == [["1", ""], ["", "2"]] and grid.words().startswith("T")
    card = text.as_kind("recipe")
    H.read_page(card)
    assert card.text.startswith("Ginger Cake\nFrom: Nettie") and "1/2 cup\tbutter" in card.text
    assert [a.get("format") for a in asked] == [None, H.FORMS["table"], H.FORMS["recipe"]]
    assert text.as_kind("text").text == "Dear Amos, (mine)" and text.as_kind("table").table == grid.table
    assert len(asked) == 3


def test_a_page_changed_on_its_own_comes_back_that_way(tmp_path, monkeypatch):
    fs = [pic(tmp_path / "1.png", size=(310, 200)), pic(tmp_path / "2.png")]
    asked = answers(monkeypatch, json.dumps({"recipes": [R1]}), json.dumps({"recipes": [R1]}), "a letter")
    pages = H.transcribe(fs, kind="recipe")
    H.read_page(pages[1].as_kind("text")).remember_kind("recipe")
    assert [p.kind for p in H.transcribe(fs, kind="recipe")] == ["recipe", "text"] and len(asked) == 3
    assert not H.unread(H.pages_of(fs[1:]), "text")


def test_pages_with_nothing_found_or_a_muddled_answer_say_so(tmp_path, monkeypatch):
    p = H.pages_of([pic(tmp_path / "1.png")])[0]
    for kind, said in (("recipe", '{"recipes": []}'), ("table", '{"title":"","headings":[],"rows":[],"notes":""}')):
        answers(monkeypatch, said)
        assert H.read_page(p.as_kind(kind)).note == H.NONE_FOUND[kind]
        answers(monkeypatch, '{"reci')
        with pytest.raises(H.HandError, match="Try it as plain text"):
            H.read_page(p.as_kind(kind))
    answers(monkeypatch, {"message": {"content": '{"title": "T", "headings": [], "rows": [["1", "2"], ["3'},
                          "done_reason": "length"})
    got = H.read_page(p.as_kind("table"))
    assert got.note == H.CHECK_END and got.table["rows"] == [["1", "2"]]


def test_saving_needs_words_and_adds_the_ending(tmp_path):
    p = H.pages_of([pic(tmp_path / "Aunt May.png")])[0].as_kind("table")
    with pytest.raises(H.HandError, match="no words"):
        H.write_sheet([p], tmp_path / "x")
    p.table = table([["1", "2"]])
    assert H.write_sheet([p], tmp_path / "vol. 2").endswith("vol. 2.xlsx")
    assert H.out_name([p], ".xlsx") == "Aunt May (spreadsheet).xlsx"


@pytest.mark.parametrize("line,amount,item", [
    # the owner's Chicken Parmesan, 2026-11-30
    ("1/2 cup plus 1/3 cup olive oil", "1/2 cup plus 1/3 cup", "olive oil"),
    ("Two 28-ounce cans diced tomatoes", "Two 28-ounce cans", "diced tomatoes"),
    ("3 sprigs basil, plus torn leaves for serving", "3 sprigs", "basil, plus torn leaves for serving"),
    ("2 large boneless skinless chicken breasts (about 8 ounces each)", "2",
     "large boneless skinless chicken breasts (about 8 ounces each)"),
    ("Kosher salt and freshly ground black pepper", "", "Kosher salt and freshly ground black pepper"),
    ("1/2 cup grated Parmesan, plus more for serving", "1/2 cup", "grated Parmesan, plus more for serving"),
    # and others like them
    ("2 to 3 cups flour", "2 to 3 cups", "flour"), ("1 \u00bd\u20132 tsp. salt", "1 \u00bd\u20132 tsp.", "salt"),
    ("1-1/2 cups milk", "1-1/2 cups", "milk"), ("1 and 1/2 cups milk", "1 and 1/2 cups", "milk"),
    ("2 and a half cups oats", "2 and a half cups", "oats"), ("1\u00bd cups oats", "1\u00bd cups", "oats"),
    ("1 (14.5 oz.) can beans", "1 (14.5 oz.) can", "beans"), ("2 8-ounce packages cream cheese", "2 8-ounce packages",
                                                              "cream cheese"),
    ("1 cup, plus 2 tablespoons sugar", "1 cup, plus 2 tablespoons", "sugar"), ("100g plain flour", "100g", "plain flour"),
    ("2 cups (250g) flour", "2 cups", "(250g) flour"), ("1-inch piece ginger", "1-inch piece", "ginger"),
    ("half a cup sugar", "half a cup", "sugar"), ("a pinch of salt", "a pinch of", "salt"), ("One egg", "One", "egg"),
    ("2 or 3 cloves garlic", "2 or 3 cloves", "garlic"), ("6 cloves", "6", "cloves"), ("1 head garlic", "1 head", "garlic"),
    ("1 cup plus more flour", "1 cup", "plus more flour"), ("2 eggs and 1 yolk", "2", "eggs and 1 yolk"),
    # words that only look like an amount
    ("half and half", "", "half and half"), ("Seven grain bread", "", "Seven grain bread"), ("Tender greens", "",
                                                                                             "Tender greens"),
    ("2% milk", "", "2% milk"), ("Five-spice powder", "", "Five-spice powder"), ("Oneida onions", "", "Oneida onions"),
    ("a canned ham", "", "a canned ham"), ("butter", "", "butter")])
def test_the_whole_amount_is_split_off(line, amount, item):
    assert Y.split_amount(line) == (amount, item)


def test_a_very_long_line_is_split_quickly():
    import time
    t = time.time()
    for s in ("1 " * 4000, "1/2 cup plus " * 1500, "1 1/2 - " * 2000, "one or " * 3000):
        Y.split_amount(s + "x")
    assert time.time() - t < 3
