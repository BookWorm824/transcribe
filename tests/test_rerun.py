"""Reading a page again: what's there is never lost, what's missed is added, and differences are theirs
to choose. No AI here: the readings are made up."""
import random
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import documents as D  # noqa: E402
import layouts as Y  # noqa: E402
import rerun as R  # noqa: E402

PAGE = [("title", "Annual Wells Report"), ("h1", "1. Summary"),
        ("p", "The district ran seven wells this year and delivered 418.6 million gallons of water."),
        ("h1", "2. Work Finished"), ("bullet", "Installed 118 new meters"), ("bullet", "Repainted the Hilltop tank"),
        ("th", "Well\t1986\t1987"), ("tr", "No. 1\t61.0\t60.4"), ("tr", "No. 2\t\t74.3"), ("tr", "No. 3\t40.1\t41.7"),
        ("pic", "100,600,500,800\tMap of the wells"), ("foot", "Page 1 of 4")]


def without(lines, *ns):
    return [x for n, x in enumerate(lines) if n not in ns]


def changed(lines, n, words):
    return [(s, words if k == n else t) for k, (s, t) in enumerate(lines)]


def test_the_same_reading_changes_nothing_and_checks_everything():
    m = R.merge(PAGE, PAGE, R.keys(PAGE))
    assert m.lines == PAGE and not m.added and not m.differ and not m.lost and m.same == len(PAGE)


def test_capitals_punctuation_and_bold_are_not_differences():
    new = changed(changed(PAGE, 0, "ANNUAL WELLS REPORT."), 4, f"{D.BOLD}Installed{D.BOLD_END} 118 new meters;")
    m = R.merge(PAGE, new, R.keys(PAGE))
    assert m.lines == PAGE and not m.added and not m.differ


@pytest.mark.parametrize("n", range(len(PAGE)))
def test_any_one_missed_line_is_added_in_its_place(n):
    old = without(PAGE, n)
    if n == 6:                      # without its headings, the table's first row is its first
        old = [("t1" if k == 6 else s, t) for k, (s, t) in enumerate(old)]
    m = R.merge(old, PAGE, R.keys(old))
    assert m.lines == PAGE, m.lines
    assert m.added == [PAGE[n][1]] and not m.differ and not m.lost


def test_a_page_number_misread_is_a_choice_and_is_asked_only_once():
    # seen with the real AI on 2026-11-30: "5" at the foot of the page was read as "S" close up,
    # which added the "S" and said the "5" wasn't found
    page, wrong = [*PAGE[:-1], ("foot", "5")], [*PAGE[:-1], ("foot", "S")]
    seen = R.keys(page)
    m = R.merge(page, wrong, seen)
    assert m.lines == page and not m.added and not m.lost
    assert [(d["mine"], d["new"]) for d in m.differ] == [("5", "S")]
    seen |= R.keys(wrong)
    for kept in ([], [R.choice(m.differ[0])]):
        for reading in (wrong, page):
            again = R.merge(page, reading, seen, kept)
            assert again.lines == page and not (again.added or again.lost or again.differ)
    # their correction of a misread one isn't questioned either
    again = R.merge(page, wrong, R.keys(wrong))
    assert again.lines == page and not (again.added or again.lost or again.differ)


def test_a_short_line_that_was_missed_is_still_added():
    page = [*PAGE[:-1], ("foot", "5")]
    assert R.merge(PAGE[:-1], page, R.keys(PAGE[:-1])).lines == page            # no short line there
    both = [("head", "AB"), *page]
    assert R.merge(page, both, R.keys(page)).lines == both                      # found, so not that one
    old, new = [("head", "AB"), *PAGE[:-1]], page                               # in different places
    m = R.merge(old, new, R.keys(old))
    assert m.lines == [("head", "AB"), *page] and m.added == ["5"] and m.lost == ["AB"]
    # more than one it could be: nothing is guessed
    m = R.merge([("p", "A")], [("p", "B"), ("p", "C")], {"a"})
    assert m.lines[0] == ("p", "A") and not m.differ


def test_several_missed_at_the_start_middle_and_end_go_in_order():
    old = without(PAGE, 0, 1, 4, 5, 10, 11)
    assert R.merge(old, PAGE, R.keys(old)).lines == PAGE


def test_a_whole_missed_table_stays_one_table():
    old = without(PAGE, 6, 7, 8, 9)
    m = R.merge(old, PAGE, R.keys(old))
    assert m.lines == PAGE and len([g for g in D.groups(m.lines) if g[0] == "table"]) == 1


def test_a_different_reading_is_only_offered():
    new = changed(changed(PAGE, 2, PAGE[2][1].replace("418.6", "413.6")), 5, "Repainted the Hilltop bank")
    m = R.merge(PAGE, new, R.keys(PAGE))
    assert m.lines == PAGE and not m.added and not m.lost
    assert [(d["mine"], d["new"]) for d in m.differ] == [(PAGE[2][1], new[2][1]), (PAGE[5][1], new[5][1])]
    again = R.merge(PAGE, new, R.keys(PAGE) | R.keys(new), [R.choice(d) for d in m.differ])
    assert not again.differ and again.lines == PAGE         # chosen once, never asked again


def test_a_correction_is_kept_and_the_old_mistake_isnt_brought_up_again():
    seen = R.keys(PAGE)
    mine = changed(changed(changed(PAGE, 0, "Yearly Wells Report"), 7, "No. 1\t61.0\t66.4"), 2,
                   PAGE[2][1].replace("seven", "eight"))
    m = R.merge(mine, PAGE, seen)
    assert m.lines == mine and not m.added and not m.differ and not m.lost


def test_what_they_typed_stays_and_isnt_called_missing():
    mine = PAGE[:3] + [("p", "A note of my own about the report."), *PAGE[3:]]
    m = R.merge(mine, PAGE, R.keys(PAGE))
    assert m.lines == mine and not m.lost and not m.added


@pytest.mark.parametrize("n", range(len(PAGE)))
def test_what_they_took_out_isnt_put_back(n):
    mine = without(PAGE, n)
    if n == 6:
        mine = [("t1" if k == 6 else s, t) for k, (s, t) in enumerate(mine)]
    new = [(s, "102,604,498,797\tA map" if s == "pic" else t) for s, t in PAGE]     # never quite the same place
    m = R.merge(mine, new, R.keys(PAGE))
    assert m.lines == mine and not m.added, m.added


def test_part_of_something_they_took_out_isnt_put_back_either():
    mine, half = without(PAGE, 2), ("p", "delivered 418.6 million gallons of water.")
    m = R.merge(mine, PAGE[:2] + [half, *PAGE[3:]], R.keys(PAGE))
    assert m.lines == mine and not m.added and not m.differ


def test_an_ai_line_that_isnt_found_is_only_pointed_out():
    m = R.merge(PAGE, without(PAGE, 5, 9), R.keys(PAGE))
    assert m.lines == PAGE and m.lost == [PAGE[5][1], PAGE[9][1]]
    assert not R.merge(PAGE, without(PAGE, 5), R.keys(PAGE), whole=False).lost
    assert not R.merge(PAGE, [], R.keys(PAGE)).lost and R.merge(PAGE, [], R.keys(PAGE)).lines == PAGE


# ---------- paragraphs ----------
A = "Work began in January, but high water in April held the crew up for five weeks."
B = "The county paid most of the cost, and tolls on the bridge will end next summer."


def test_a_paragraph_split_or_joined_another_way_isnt_added_twice():
    whole, two = [("p", A + " " + B)], [("p", A), ("p", B)]
    words = A.split()
    pieces = [("p", " ".join(words[:6])), ("p", " ".join(words[6:])), ("p", B)]
    for old, new in ((whole, two), (two, whole), (two, pieces), (whole, pieces), (pieces, whole), (pieces, two)):
        for seen in (R.keys(old), set()):
            m = R.merge(old, new, seen)
            assert m.lines == old and not m.added and not m.lost, (old, new, m.added, m.lost)
            assert not m.differ, (old, new, m.differ)


def test_a_missed_sentence_is_added_to_its_paragraph_unless_they_changed_it():
    old, new = [("h1", "Bridge"), ("p", A)], [("h1", "Bridge"), ("p", A + " It opened on Saturday.")]
    m = R.merge(old, new, R.keys(old))
    assert m.lines == new and m.added == [new[1][1]] and not m.differ
    mine = [("h1", "Bridge"), ("p", A.replace("crew", "men"))]
    m = R.merge(mine, new, R.keys(old))
    assert m.lines == mine and not m.added and len(m.differ) == 1


def test_a_spot_that_couldnt_be_read_is_filled_but_never_emptied():
    old, new = [("p", "Pay the [?] clerk by June 4")], [("p", "Pay the county clerk by June 4")]
    assert R.merge(old, new, R.keys(old)).lines == new
    m = R.merge(new, old, R.keys(new))
    assert m.lines == new and not m.differ


def test_a_paragraph_that_may_be_partly_new_is_asked_about():
    old = [("p", A)]
    new = [("p", A.split(" held")[0] + " then a fire burned two sheds and the men went home until the spring thaw came")]
    m = R.merge(old, new, R.keys(old))
    assert m.lines == old and not m.added
    assert len(m.differ) == 1 and m.differ[0]["new"] == new[0][1]


def test_small_print_that_repeats_itself_still_gets_its_missed_parts():
    def part(n):
        return ("p", f"{n}. Section {n}. The owner shall give written notice no later than {n * 7 + 3} days before any "
                     f"change. Form {n * 91}-K must be kept at the front office for {n + 4} years, and a fee applies.")
    page = [part(n) for n in range(1, 13)]
    for gone in ((4,), (0, 11), (2, 3, 4), (6, 8)):
        old = without(page, *gone)
        m = R.merge(old, page, R.keys(old))
        assert m.lines == page and len(m.added) == len(gone) and not m.differ, gone
    # one misread and another missed
    old = without(changed(page, 6, page[6][1].replace("52", "62")), 4)
    m = R.merge(old, page, R.keys(old))
    assert [t for _, t in m.lines] == [t for _, t in (page[:6] + [old[5]] + page[7:])]
    assert m.added == [page[4][1]] and [d["mine"] for d in m.differ] == [old[5][1]]


def test_columns_read_in_another_order_arent_added_twice():
    new = PAGE[3:6] + PAGE[:3] + PAGE[10:] + PAGE[6:10]
    m = R.merge(PAGE, new, R.keys(PAGE))
    assert m.lines == PAGE and not m.added and not m.differ and not m.lost


def test_the_same_line_twice_is_two_lines():
    old, new = [("p", "Paid"), ("p", "Owed")], [("p", "Paid"), ("p", "Owed"), ("p", "Paid")]
    assert R.merge(old, new, R.keys(old)).lines == old      # they may have taken one out
    assert R.merge(old, new, set()).lines == new


def test_a_page_with_nothing_on_it_gets_everything():
    m = R.merge([], PAGE, set())
    assert m.lines == PAGE and m.added == [t for _, t in PAGE]
    assert R.merge([], PAGE, R.keys(PAGE)).lines == []      # unless they cleared it


def test_one_chart_seen_in_two_parts_is_one_chart():
    old = [("pic", "100,200,900,800\tChart")]
    m = R.merge(old, [("pic", "100,200,900,500\tTop"), ("pic", "100,500,900,800\tBottom")], R.keys(old))
    assert m.lines == old and not m.added
    two = old + [("pic", "100,850,400,950\tLogo")]
    assert R.merge(old, two, R.keys(old)).lines == two


# ---------- tables ----------
def test_empty_boxes_are_filled_and_different_ones_are_offered():
    new = changed(changed(PAGE, 8, "No. 2\t72.5\t74.3"), 9, "No. 3\t40.1\t47.7")
    m = R.merge(PAGE, new, R.keys(PAGE))
    assert m.lines == changed(PAGE, 8, "No. 2\t72.5\t74.3") and m.added == ["No. 2\t72.5\t74.3"]
    assert [(d["mine"], d["new"]) for d in m.differ] == [("No. 3\t40.1\t41.7", "No. 3\t40.1\t47.7")]


def test_a_box_they_emptied_stays_empty_and_one_never_loses_its_words():
    mine = changed(PAGE, 7, "No. 1\t\t60.4")
    m = R.merge(mine, PAGE, R.keys(PAGE))
    assert m.lines == mine and not m.added and not m.differ
    m = R.merge(PAGE, changed(PAGE, 7, "No. 1\t\t60.4"), R.keys(PAGE))
    assert m.lines == PAGE and not m.differ
    m = R.merge(PAGE, changed(PAGE, 9, "No. 3\t\t47.7"), R.keys(PAGE))
    assert m.differ[0]["new"] == "No. 3\t40.1\t47.7"        # choosing the new one keeps the rest


def test_account_book_rows_on_the_same_day_are_different_rows():
    rows = [("t1", "Mar. 2\tFlour, 25 lbs\t\t$1.10"), ("tr", "Mar. 2\tLamp oil\t$0.45\t"), ("tr", "\tThread\t\t$0.10")]
    for n in range(3):
        old = without(rows, n)
        old[0] = ("t1", old[0][1])
        m = R.merge(old, rows, R.keys(old))
        assert [t for _, t in m.lines] == [t for _, t in rows] and not m.differ
        assert len(D.groups(m.lines)) == 1, m.lines


def test_a_table_page_goes_there_and_back():
    t = Y.clean_table({"title": "Eggs", "heads": True, "rows": [["Wk", "Mon"], ["1", "12"], ["2", ""]], "notes": "a\nb"})
    assert R.lines_table(R.table_lines(t)) == t and R.table_lines(None) == []
    new = Y.clean_table({"title": "Eggs", "heads": True, "rows": [["Wk", "Mon"], ["1", "12"], ["2", "9"], ["3", "7"]],
                         "notes": "a\nb"})
    old = R.table_lines(t)
    m = R.merge(old, R.table_lines(new), R.keys(old))
    assert R.lines_table(m.lines) == new


# ---------- recipes ----------
def recipe(**kw):
    return dict({"title": "Ginger Cake", "from": "Nettie", "makes": "", "link": "",
                 "ingredients": [("1 cup", "molasses"), ("", "flour to make stiff"), ("2", "eggs")],
                 "steps": ["Mix it all together well.", "Bake it for 35 minutes."], "notes": "Good cold."}, **kw)


def both(old, new, seen=None, kept=()):
    return R.merge_recipes(old, new, R.keys(R.recipe_lines(old)) if seen is None else seen, kept)


def test_a_recipe_gets_whats_missing_in_each_part():
    old = [recipe()]
    new = [recipe(makes="1 loaf", notes="Good cold.\nFreezes well.",
                  ingredients=[("1 cup", "molasses"), ("1 tsp.", "ginger"), ("3 cups", "flour to make stiff"), ("2", "eggs")],
                  steps=["Mix it all together well.", "Pour it into a tin.", "Bake it for 35 minutes."])]
    got, m = both(old, new)
    assert got == new and not m.differ and not m.lost
    assert set(m.added) == {"1 loaf", "1 tsp.\tginger", "3 cups\tflour to make stiff", "Pour it into a tin.", "Freezes well."}
    assert old == [recipe()], "the page itself must not change"


def test_a_different_amount_is_asked_about_and_never_becomes_a_second_ingredient():
    new = [recipe(ingredients=[("1 cup", "molasses"), ("", "flour to make stiff"), ("3", "eggs")],
                  steps=["Mix it all together well.", "Bake it for 85 minutes."])]
    got, m = both([recipe()], new)
    assert got == [recipe()] and not m.added
    assert [(d["mine"], d["new"]) for d in m.differ] == [("2\teggs", "3\teggs"), (
        "Bake it for 35 minutes.", "Bake it for 85 minutes.")]
    got, m = both([recipe()], new, kept=[R.choice(d) for d in m.differ])
    assert not m.differ


def test_their_changes_to_a_recipe_are_kept():
    ai = [recipe()]
    mine = [recipe(title="Nettie's Cake", ingredients=[("2 cups", "molasses"), ("2", "eggs")], notes="",
                   steps=["Mix it all together well.", "Bake it for 40 minutes."])]
    mine[0]["from"] = ""
    got, m = both(mine, ai, seen=R.keys(R.recipe_lines(ai)))
    assert got == mine and not m.added and not m.differ and not m.lost


def test_recipes_arent_mixed_up_and_a_missed_one_is_added():
    jam = recipe(title="Plum Jam", ingredients=[("3 lbs.", "plums"), ("1 cup", "sugar")], steps=["Boil it down."], notes="")
    got, m = both([recipe()], [jam, recipe()])
    assert got == [recipe(), jam] and "Plum Jam" in m.added
    got, m = both([recipe(), jam], [jam, recipe()])
    assert got == [recipe(), jam] and not m.added and not m.differ and not m.lost
    got, m = both([recipe()], [jam, recipe()], seen=R.keys(R.recipe_lines([recipe(), jam])))
    assert got == [recipe()] and not m.added                # they took the jam out


# ---------- the promise itself ----------
def test_whatever_is_read_nothing_there_is_ever_lost():
    """Thousands of muddled readings: every word that was there still is, as many times, in order."""
    rnd = random.Random(5)
    words = "well pump water main 12 3.5 $40 tank road the of and to not [?] Alder June paid owed".split()

    def line():
        kind = rnd.choice(("p", "p", "h1", "bullet", "tr", "th", "num"))
        if kind in D.ROWS:
            return kind, "\t".join(rnd.choice(["", *words]) for _ in range(rnd.choice((2, 3, 3))))
        return kind, " ".join(rnd.choice(words) for _ in range(rnd.randint(1, 14)))
    for round_ in range(2500):
        old = D.clean([line() for _ in range(rnd.randint(0, 9))])
        new = [x for x in old if rnd.random() > 0.25]
        for _ in range(rnd.randint(0, 5)):
            new.insert(rnd.randint(0, len(new)), line())
        new = [(s, " ".join(w for w in t.split(" ") if rnd.random() > 0.1) if rnd.random() < 0.3 and s not in D.ROWS else t)
               for s, t in new]
        rnd.random() < 0.3 and rnd.shuffle(new)
        new = D.clean(new)
        seen = R.keys(rnd.choice((old, new, old + new, [], old[:3])))
        before = list(old)
        m = R.merge(old, new, seen, whole=rnd.random() < 0.5)
        assert old == before
        have = [R.bare(t).replace("|", " ").split() for _, t in m.lines]
        want = [w for _, t in old for w in R.bare(t).replace("|", " ").split()]
        assert not Counter(want) - Counter(w for ws in have for w in ws), (old, new, m.lines)
        flat = iter(w for ws in have for w in ws)
        assert all(w in flat for w in want), ("out of order", old, new, m.lines)
        assert D.clean(m.lines) is not None


def test_a_long_page_is_quick():
    rnd = random.Random(3)
    page = [("p", " ".join(rnd.choice("abcdefghijklmnop") * 3 for _ in range(25))) for _ in range(80)]
    old = without(page, *range(0, 80, 7))
    new = [(s, t.replace("aaa", "bbb", 1)) for s, t in page]
    t = time.time()
    R.merge(old, new, R.keys(old))
    assert time.time() - t < 20
