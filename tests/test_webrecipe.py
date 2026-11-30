"""Recipes from web links, with a little website on this PC and a stand-in for the AI: nothing here
goes on the internet. Run with a Python that has pytest."""
import gzip
import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import handwriting as H  # noqa: E402
import layouts as Y  # noqa: E402
import webrecipe as W  # noqa: E402
from test_handwriting import answers, apart  # noqa: E402,F401

PIE = {"@type": ["Recipe", "NewsArticle"], "name": "Aunt Jo&#39;s Pie", "author": [{"@type": "Person", "name": "Jo"}],
       "recipeYield": ["8", "Makes 8 slices"], "prepTime": "PT20M", "cookTime": "PT1H5M", "totalTime": "P0DT1H25M",
       "recipeIngredient": ["2 cups flour", "0.25 teaspoon salt", "&amp;frac12; cup <b>butter</b>, cold", "250 g apples",
                            "ice water"],
       "recipeInstructions": [
           {"@type": "HowToSection", "name": "Crust:", "itemListElement": [
               {"@type": "HowToStep", "text": "Mix the flour &amp; salt."}, {"@type": "HowToStep", "text": "2. Chill."}]},
           {"@type": "HowToStep", "name": "Bake", "text": "Bake at 375&deg;F until it's &lt; golden."}]}


def form(x):
    return f'<script type="application/ld+json">{json.dumps(x)}</script>'


def page(x, words="<p>Hello</p>"):
    return f"<html><head><title>Pie</title>{form(x)}</head><body>{words}</body></html>"


# ---------- what they pasted ----------
def test_links_and_words_are_told_apart():
    assert W.what_is_it(" https://a.com/pie \r\n\r\nwww.b.co.uk/x?id=1\nhttps://a.com/pie\n") == (
        ["https://a.com/pie", "https://www.b.co.uk/x?id=1"], "")
    links, words = W.what_is_it("https://a.com/pie\nPie\n2 cups flour\nBake it.")
    assert links == ["https://a.com/pie"] and words.endswith("Bake it.")
    assert W.what_is_it("Pie\n1 cup flour\nhttps://a.com") == ([], "Pie\n1 cup flour\nhttps://a.com")
    assert W.what_is_it(" \n ") == ([], "")


@pytest.mark.parametrize("said,link", [
    ("example.com", "https://example.com"), ("<http://x.org/a%20b>", "http://x.org/a%20b"), ("sugar", ""),
    ("2.5", ""), ("file:///C:/secret.txt", ""), ("javascript:alert(1)", ""), ("ftp://a.com/x", ""), ("C:\\pie.txt", ""),
    ("localhost/x", ""), ("me@example.com", ""), ("Bake it.", ""), ("1 cup flour", "")])
def test_only_web_links_count_as_links(said, link):
    assert W.as_link(said) == link


# ---------- a recipe made for programs ----------
@pytest.mark.parametrize("wrapped", [PIE, [PIE], {"@graph": [{"@type": "WebPage"}, PIE]},
                                     {"@type": "WebPage", "mainEntity": dict(PIE, **{"@type": "https://schema.org/Recipe"})}])
def test_it_is_copied_however_the_site_puts_it(wrapped):
    r, = W.from_forms(W.read_html(page(wrapped))[1])
    assert (r["title"], r["from"], r["makes"]) == ("Aunt Jo's Pie", "Jo", "8 slices")
    assert r["ingredients"] == [("2 cups", "flour"), ("1/4 teaspoon", "salt"), ("\u00bd cup", "butter, cold"),
                                ("250 g", "apples"), ("", "ice water")]
    assert r["steps"] == ["Crust: Mix the flour & salt.", "Chill.", "Bake at 375\u00b0F until it's < golden."]
    assert r["notes"] == "Prep time: 20 minutes\nCook time: 1 hour 5 minutes\nTotal time: 1 hour 25 minutes"
    assert Y.parse_recipes(Y.recipe_text([r])) == [r]


def test_steps_come_in_other_shapes():
    for x in ("<ol><li>Mix.</li><li>Bake.</li></ol>", "Mix.\nBake.", ["Mix.", "Bake."], [["Mix."], {"text": "Bake."}],
              {"@type": "ItemList", "itemListElement": [{"item": {"text": "Mix."}}, {"name": "Bake."}]}):
        assert W._steps(x) == ["Mix.", "Bake."], x
    assert W._steps(None) == W._steps({}) == W._steps(5) == []


def test_untidy_forms_still_work_and_useless_ones_are_passed_over():
    good = json.dumps(PIE).replace("Jo&#39;s Pie", "Jo&#39;s\nPie")        # a line end inside its words
    forms = ["{broken", "null", "[" * 5000, "<!--\n" + good + ";\n//-->", json.dumps(PIE).replace("Jo&#39;s Pie", "Jo&#39;s Pie"),
             json.dumps({"@type": "Recipe", "name": "Only a link"}),
             json.dumps({"@type": "WebPage", "isRelatedTo": [dict(PIE, name="Another")]})]
    got = W.from_forms(forms)
    assert [r["title"] for r in got] == ["Aunt Jo's Pie"]


@pytest.mark.parametrize("said,want", [
    ("0.25 teaspoon", "1/4 teaspoon"), ("1.5 cups", "1 1/2 cups"), ("0.33333334326744 cup", "1/3 cup"), ("2.3333332538605 cups", "2 1/3 cups"), ("0.33 cup", "1/3 cup"),
    ("0.67 cup", "2/3 cup"), ("0.3 cup", "0.3 cup"), ("0.6 cup", "0.6 cup"), ("0.333 kg", "0.333 kg"),
    ("0.333 cup", "1/3 cup"), ("0.3333333333 cup", "1/3 cup"), ("0.66666667 cup", "2/3 cup"), ("1.50", "1 1/2"),
    ("0.5 g", "0.5 g"), ("1.5 kg", "1.5 kg"), ("0.5 litres", "0.5 litres"), ("0.4 cup", "0.4 cup"), ("2 cups", "2 cups"),
    ("1/4 cup", "1/4 cup"), ("", "")])
def test_decimals_become_the_fractions_cooks_use_but_only_exact_ones(said, want):
    assert W.kitchen(said) == want


# ---------- the page's words ----------
def test_only_the_words_that_show_are_read():
    words, _, title = W.read_html(
        "<title>My &amp; Pie</title><style>x{}</style><nav>Menu</nav><h1>Pie</h1><ul><li>1 cup <b>sugar</b><li>2 eggs"
        "</ul><script>var a='<p>no</p>'</script><p>Mix<br>well</p></div><svg><text>no</text></svg><footer>(c)</footer>"
        "<table><tr><td>a</td><td>b</td></tr></table>")
    assert title == "My & Pie" and words == "Pie\n1 cup sugar\n2 eggs\nMix\nwell\na b"


def test_the_ai_is_given_the_part_with_the_recipe():
    story = "I love the ingredients of fall\nIngredients\nare lovely\n" + "Once upon a time.\n" * 2000
    text = story + "Ingredients\n2 cups flour\n1 cup sugar\n" + "Mix it.\n" * 10 + "Comment\n" * 3000
    part = W.part_for_ai(text)
    assert len(part) == W.MOST_LETTERS and "2 cups flour\n1 cup sugar" in part
    assert W.part_for_ai("short") == "short"


# ---------- opening links: a little website on this PC ----------
class Site(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        Site.seen.append((self.path, dict(self.headers)))
        html = page(PIE).encode("utf8")
        send = {"/pie": (200, html, {}), "/moved": (302, b"", {"Location": "/pie"}),
                "/file": (302, b"", {"Location": "file:///C:/Windows/win.ini"}),
                "/zip": (200, gzip.compress(html), {"Content-Encoding": "gzip"}),
                "/badzip": (200, b"not gzip at all", {"Content-Encoding": "gzip"}),
                "/no": (403, b"", {}), "/busy": (500, b"", {}), "/pdf": (200, b"%PDF", {"Content-Type": "application/pdf"}),
                "/latin": (200, "<p>Cr\u00eape</p>".encode("latin-1"), {"Content-Type": "text/html; charset=latin-1"}),
                "/plain": (200, b"<h1>Toast</h1><p>2 slices bread</p><p>Toast the bread.</p>", {}),
                "/empty": (200, b"<script>app()</script>", {}),
                "/caf%C3%A9?q=a%20b": (200, html, {})}.get(self.path, (404, b"", {}))
        self.send_response(send[0])
        for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(send[1])), **send[2]}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(send[1])

    def log_message(self, *a):
        pass


@pytest.fixture
def site():
    Site.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_pages_open_and_say_plainly_what_went_wrong(site):
    for path in ("/pie", "/zip", "/moved", "/caf\u00e9?q=a b"):
        assert "recipeIngredient" in W.open_page(site + path)[1], path
    assert "Cr\u00eape" in W.open_page(site + "/latin")[1]
    for path, says in (("/no", "doesn't let other programs"), ("/gone", "isn't there"), ("/busy", "Try again later"),
                       ("/pdf", "isn't a web page"), ("/badzip", "Couldn't open"), ("/file", "problem|Couldn't")):
        with pytest.raises(H.HandError, match=says):
            W.open_page(site + path)
    for link in ("file:///C:/Windows/win.ini", "ftp://a.com/x", "https://"):
        with pytest.raises(H.HandError, match="isn't a web link"):
            W.open_page(link)
    with pytest.raises(H.HandError, match="Couldn't open"):
        W.open_page("http://127.0.0.1:1/x")


def test_it_says_what_it_is_and_sends_nothing_about_the_person(site):
    W.open_page(site + "/pie")
    sent = Site.seen[0][1]
    assert sent["User-Agent"] == W.AGENT and "Mozilla" not in W.AGENT
    assert not {"Cookie", "Referer", "Authorization", "From"} & set(sent)


def test_unpacking_stops_at_the_limit(monkeypatch):
    monkeypatch.setattr(W, "MOST_BYTES", 1000)
    assert len(W._unpack(gzip.compress(b"a" * 5_000_000), "gzip")) == 1000


# ---------- the whole way ----------
def test_a_ready_recipe_needs_no_ai_and_its_corrections_are_kept(site, monkeypatch):
    asked = answers(monkeypatch, OSError("the AI must not be asked"))
    need = []
    p, = W.get([W.WebPage(site + "/pie")], get_ai=lambda: need.append(1))
    assert not asked and not need and p.label == "127.0.0.1" and f"Website: {site}/pie" in p.text
    assert p.source.startswith("Pie") and "Hello" in p.source
    p.text = "Mine\n\nSteps\n1. Eat."
    p.save()
    again, = W.get([W.WebPage(site + "/pie")])
    assert again.text == p.text and again.source == p.source and len(Site.seen) == 1


def test_getting_a_recipe_again_adds_to_it_and_keeps_every_correction(site, monkeypatch):
    answers(monkeypatch, OSError("the AI must not be asked"))
    p, = W.get([W.WebPage(site + "/pie")])
    r, = Y.parse_recipes(p.text)
    r["title"] = "My pie"                                       # corrected
    r["ingredients"] = [x for x in r["ingredients"] if "apples" not in x[1]]     # taken out
    r["notes"] = (r["notes"] + "\nGrandma used less salt.").strip()             # their own note
    p.text = Y.recipe_text([r])
    was, seen = p.text, list(p.seen)
    new = W.check_one(p)
    assert p.text == was and new.text == was and not new.review["added"] and not new.review["differ"]
    assert "Grandma used less salt." in new.text and "apples" not in new.text.split("Steps")[0]
    # an ingredient the site (or the AI) left out before is added
    p.seen = [x for x in seen if "butter" not in x]
    r["ingredients"] = [x for x in r["ingredients"] if "butter" not in x[1]]
    p.text = Y.recipe_text([r])
    new = W.check_one(p)
    got, = Y.parse_recipes(new.text)
    assert len(new.review["added"]) == 1 and "butter" in new.review["added"][0]
    assert [x for x in got["ingredients"] if "butter" not in x[1]] == r["ingredients"]
    assert got["title"] == "My pie" and "Grandma used less salt." in got["notes"]
    new.save()
    back, = W.get([W.WebPage(site + "/pie")])
    assert back.text == new.text and back.review == new.review and back.seen == new.seen
    assert back.put_back() and back.text == p.text
    # a site that's down changes nothing
    q = W.WebPage(site + "/no")
    q.text, q.read = was, True
    with pytest.raises(H.HandError):
        W.check_one(q)
    assert q.text == was
    # one that wasn't got the first time is simply got now, with nothing to undo
    q = W.check_one(W.WebPage(site + "/pie"))
    assert q.read and "Aunt Jo's Pie" in q.text and q.before is None


def recipe(**kw):
    return json.dumps({"recipes": [dict({"title": "Toast", "from": "", "makes": "", "notes": "", "ingredients": [
        {"amount": "2", "item": "slices bread"}], "steps": ["Toast the bread."]}, **kw)]})


def test_other_pages_use_the_ai_and_words_that_arent_there_are_pointed_out(site, monkeypatch):
    asked, need = answers(monkeypatch, recipe()), []
    p, = W.get([W.WebPage(site + "/plain")], get_ai=lambda: need.append(1))
    assert need == [1] and p.note == "" and "2\tslices bread" in p.text
    said = asked[0]["messages"][0]
    assert "images" not in said and said["content"].endswith("Toast\n2 slices bread\nToast the bread.")
    for made_up in ({"ingredients": [{"amount": "3", "item": "slices bread"}]},
                    {"ingredients": [{"amount": "2", "item": "slices ham"}]}, {"steps": ["Toast the bread. Add salt."]}):
        answers(monkeypatch, recipe(**made_up))
        assert W.read_one(W.WebPage(site + "/plain"), keep=False).note == W.CHECK_WEB, made_up


def test_pasted_words_are_never_sent_anywhere(site, monkeypatch):
    answers(monkeypatch, recipe())
    p = W.WebPage(site + "/pie", "Toast\n2 slices bread\nToast the bread.")
    W.read_one(p)
    assert not Site.seen and p.pasted and f"Website: {site}/pie" in p.text
    q = W.WebPage("", p.source)
    assert q.label == "Pasted recipe" and q.load() and q.text == p.text


def test_one_bad_link_keeps_its_reason_and_all_bad_says_why(site, monkeypatch):
    answers(monkeypatch, '{"recipes": []}')
    pages = W.get([W.WebPage(site + "/no"), W.WebPage(site + "/pie")])
    assert [p.read for p in pages] == [False, True] and "paste them here" in pages[0].note
    for path, says in (("/gone", "isn't there"), ("/plain", "No recipe was found"), ("/empty", "didn't show its words|No recipe")):
        with pytest.raises(H.HandError, match=says):
            W.get([W.WebPage(site + path)])
    with pytest.raises(H.HandError, match="No recipe was found in those words"):
        W.get([W.WebPage("", "just a story")])


def test_cancel_stops_before_the_next_link(site):
    with pytest.raises(H.Stopped):
        W.get([W.WebPage(site + "/pie"), W.WebPage(site + "/zip")], cancel=lambda: len(Site.seen) >= 1)
    assert len(Site.seen) == 1


def test_web_recipes_are_saved_apart_and_named_after_the_dish(site, tmp_path):
    a, b = W.WebPage(site + "/pie"), W.WebPage(site + "/zip")
    a.text, b.text = 'Jo\'s "Best" Pie: 1/2\nWebsite: https://a.com\n\nSteps\n1. Bake.', "Steps\n1. No title."
    assert len(Y.together([a, b])) == 2                         # not the back of the same card
    assert H.out_name([a], ".xlsx") == "Jo's Best Pie 1 2.xlsx"
    assert H.out_name([a, b]) == "Jo's Best Pie 1 2 and more.txt"
    assert H.out_name([W.WebPage(site)]) == "Recipe.txt"
    assert "Website" in str(Y.sheets([a])) and H.write_sheet([a, b], tmp_path / "x").endswith("x.xlsx")


def test_reviews_are_kept_out_of_the_notes_but_real_notes_stay(site, monkeypatch):
    notes = "Review: Add 3 carrots!\nComment from Pat - yum\nRated: 5 stars\nKeeps 5 days.\nReview the oven setting first."
    answers(monkeypatch, recipe(notes=notes))
    p = W.read_one(W.WebPage("", "Toast\n2 slices bread\nToast the bread."), keep=False)
    r, = Y.parse_recipes(p.text)
    assert r["notes"] == "Keeps 5 days.\nReview the oven setting first."


def test_a_step_a_website_broke_in_two_is_put_back_together():
    # Food Network's Chicken Parmesan (the owner, 2026-11-30)
    x = dict(PIE, recipeInstructions=[{"@type": "HowToStep", "text": "Pack the crumbs on. Very gently\nshake off any excess."},
                                      {"@type": "HowToStep", "text": "Bake."}])
    r, = W.from_forms([json.dumps(x)])
    assert r["steps"] == ["Pack the crumbs on. Very gently shake off any excess.", "Bake."]
