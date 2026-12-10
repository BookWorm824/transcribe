"""Reading handwriting, without the AI (a stand-in answers). Run with a Python that has pytest."""
import json
import io
import re
import sys
import urllib.error
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import handwriting as H  # noqa: E402


@pytest.fixture(autouse=True)
def apart(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")
    monkeypatch.setattr(H.ai, "start_ollama", lambda *a, **k: True)
    monkeypatch.setattr(H.time, "sleep", lambda s: None)


def answers(monkeypatch, *said):
    """The AI answers these in turn (an exception is raised); -> what it was asked."""
    asked, left = [], list(said)

    def api(path, payload=None, timeout=10):
        asked.append(payload)
        one = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(one, Exception):
            raise one
        d = one if isinstance(one, dict) else {"message": {"content": one}, "done_reason": "stop"}
        return io.BytesIO(json.dumps(d).encode())
    monkeypatch.setattr(H.ai, "_api", api)
    return asked


def pic(path, size=(300, 200), **kw):
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).rectangle((0, 0, 40, 20), fill="black")      # marks the top left corner
    im.save(path, **kw)
    return str(path)


def test_pages_come_in_order_and_every_kind_opens(tmp_path):
    a, b = pic(tmp_path / "page10.jpg"), pic(tmp_path / "page2.png")
    tif = tmp_path / "scan.tif"
    Image.new("L", (80, 60), 255).save(tif, save_all=True, append_images=[Image.new("L", (90, 60), 200)])
    pdf = tmp_path / "z.pdf"
    Image.new("RGB", (200, 300), "white").save(pdf, save_all=True, append_images=[Image.new("RGB", (300, 200))])
    pages = H.pages_of([a, str(pdf), str(tif), b, str(tmp_path / "notes.docx")])
    assert [p.label for p in pages] == ["page2.png", "page10.jpg", "scan.tif, page 1", "scan.tif, page 2",
                                        "z.pdf, page 1", "z.pdf, page 2"]
    ims = [p.picture() for p in pages]
    assert all(im.mode == "RGB" for im in ims)
    assert ims[3].size == (90, 60) and ims[4].height > ims[4].width and ims[5].width > ims[5].height


def test_names_that_start_with_numbers_and_letters_sort_together(tmp_path):
    assert len(H.pages_of([pic(tmp_path / "1.jpg"), pic(tmp_path / "a.jpg"), pic(tmp_path / "a1.jpg")])) == 3


def test_a_phone_photo_is_the_right_way_up_and_turn_turns_it_clockwise(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6                                    # held sideways
    page = H.pages_of([pic(tmp_path / "p.jpg", exif=exif)])[0]
    assert page.picture().size == (200, 300)
    page = H.pages_of([pic(tmp_path / "q.png")])[0]
    page.turn = 90
    im = page.picture()
    assert im.size == (200, 300) and im.getpixel((195, 5)) == (0, 0, 0)


def test_a_see_through_picture_gets_white_paper(tmp_path):
    f = tmp_path / "ink.png"
    Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(f)
    assert H.pages_of([f])[0].picture().getpixel((9, 9)) == (255, 255, 255)


def test_big_pictures_are_shrunk_for_the_ai():
    import base64
    im = Image.open(io.BytesIO(base64.b64decode(H._for_ai(Image.new("RGB", (6000, 5000))))))
    assert max(im.size) <= H.LONG_SIDE and im.width * im.height <= H.MAX_PIXELS * 1.01


def test_damaged_and_wrong_files_say_so_plainly(tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not a picture")
    with pytest.raises(H.HandError, match="couldn't be opened"):
        H.pages_of([bad])[0].picture()
    (tmp_path / "bad.pdf").write_bytes(b"nope")
    with pytest.raises(H.HandError):
        H.pages_of([tmp_path / "bad.pdf"])
    with pytest.raises(H.HandError, match="Choose photos"):
        H.pages_of([tmp_path / "x.docx"])


@pytest.mark.skipif(H.os.name != "nt", reason="Windows opens these")
def test_windows_opens_a_picture_for_us(tmp_path):
    # the way an iPhone's HEIC is opened, tried on a JPG (there's no HEIC here to try)
    im = Image.open(io.BytesIO(H._heic_to_png(pic(tmp_path / "it's a [photo].jpg"))))
    assert im.size == (300, 200)


@pytest.mark.parametrize("said,want", [
    ("```text\nDear Amos,\n```", "Dear Amos,"), ("[blank]", ""), ("[Blank]\n", ""),
    ("<think>hmm</think>\nDear  ", "Dear"), ("  an indented start\r\nand on", "an indented start\nand on")])
def test_only_the_words_are_kept(said, want):
    assert H.tidy(said) == want


def test_an_ai_going_round_in_circles_is_noticed():
    assert H.repeats("Dear Amos\n" + "and so it was\n" * 4)
    assert H.repeats("a line here\nanother line\n" * 4)
    assert not H.repeats("do.\ndo.\ndo.\ndo.\ndo.\n")               # dittos in an account book
    assert not H.repeats("one fine day\ntwo fine days\nthree fine days")


def test_pages_are_read_noted_kept_and_not_read_twice(tmp_path, monkeypatch):
    fs = [pic(tmp_path / f"{n}.png", size=(300 + n, 200)) for n in range(3)]
    asked = answers(monkeypatch, "Dear [?],", "[blank]",
                    {"message": {"content": "and on"}, "done_reason": "length"})
    seen = []
    pages = H.transcribe(fs, lambda f, m: seen.append(m))
    assert [p.text for p in pages] == ["Dear [?],", "", "and on"]
    assert [p.note for p in pages] == ["", H.BLANK, H.CHECK_END]
    assert len(asked) == 3 and all(a["model"] == H.MODEL and a["messages"][0]["images"] for a in asked)
    assert seen[0].startswith("Reading page 1 of 3")
    pages[0].text, pages[0].turn = "Dear Amos,", 90                 # corrected by the person
    pages[0].save()
    again = H.transcribe(fs)
    assert len(asked) == 3 and again[0].text == "Dear Amos," and again[0].turn == 90


def test_cancel_keeps_the_pages_already_read(tmp_path, monkeypatch):
    fs = [pic(tmp_path / f"{n}.png", size=(300 + n, 200)) for n in range(3)]
    asked = answers(monkeypatch, "words")
    with pytest.raises(H.Stopped):
        H.transcribe(fs, cancel=lambda: len(asked) >= 2)
    assert len(asked) == 2
    H.transcribe(fs)
    assert len(asked) == 3


def test_one_bad_page_does_not_stop_the_rest_but_all_bad_says_why(tmp_path, monkeypatch):
    good, bad = pic(tmp_path / "1.png"), tmp_path / "2.jpg"
    bad.write_bytes(b"not a picture")
    answers(monkeypatch, "words")
    pages = H.transcribe([good, bad])
    assert [p.read for p in pages] == [True, False] and pages[1].note == H.FAILED
    answers(monkeypatch, OSError("no answer"))
    with pytest.raises(H.HandError, match="didn't answer"):
        H.transcribe([pic(tmp_path / "3.png", size=(99, 99))])


def test_not_enough_memory_is_said_plainly_and_one_hiccup_is_tried_again(tmp_path, monkeypatch):
    def full():
        return urllib.error.HTTPError("u", 500, "no", {}, io.BytesIO(b'{"error":"requires more system memory"}'))
    page = H.pages_of([pic(tmp_path / "1.png")])[0]
    answers(monkeypatch, full(), full())
    with pytest.raises(H.HandError, match="free memory"):
        H.read_page(page)
    answers(monkeypatch, OSError("stopped"), "words")
    assert H.read_page(page).text == "words"


def test_reading_again_on_a_copy_keeps_nothing_until_it_is_used(tmp_path, monkeypatch):
    answers(monkeypatch, "new words")
    page = H.pages_of([pic(tmp_path / "1.png")])[0]
    H.read_page(page, keep=False)
    assert not H.pages_of([page.path])[0].load()


def test_the_words_are_saved_as_plain_text(tmp_path):
    pages = H.pages_of([pic(tmp_path / "a.png"), pic(tmp_path / "b.png"), pic(tmp_path / "c.png")])
    with pytest.raises(H.HandError, match="no words"):
        H.write_text(pages, tmp_path / "out.txt")
    pages[0].text, pages[2].text = "Café — 5¢\nline two", "the end\n"
    out = H.write_text(pages, tmp_path / "Letters vol. 2")
    assert out.endswith("Letters vol. 2.txt") and H.out_name(pages) == "a (plain text).txt"
    assert Path(out).read_text("utf8") == "Café — 5¢\nline two\n\nthe end\n"


def test_transcribe_never_touches_cleanread():
    """Its own settings and its own updates (test_updates.py), and no shortcut fixer."""
    for f in ("update.json", "shortcuts.py", "CleanRead.pyw", "CleanListen.pyw"):
        assert not (ROOT / f).exists()
    for f in [*ROOT.glob("*.py"), *ROOT.glob("*.pyw")]:
        assert not re.search(r'^\w+ = .*/ "CleanListen"', f.read_text("utf8"), re.M), f.name
    s = (ROOT / "Transcribe.pyw").read_text("utf8")
    assert "import shortcuts" not in s and 'APP = "Transcribe"' in s and "CLEANLISTEN_UPDATE" not in s


def test_carrying_on_says_how_many_were_done_already(tmp_path, monkeypatch):
    """So it doesn't look as if it started over (1.12.3)."""
    fs = [pic(tmp_path / f"{n}.png", size=(300 + n, 200)) for n in range(3)]
    answers(monkeypatch, "one", "two", "three")
    H.read_page(H.pages_of(fs)[0])
    seen = []
    H.transcribe(fs, lambda f, m: seen.append(m))
    assert seen[0].startswith("Reading page 2 of 3 (1 was done already)")
    fs.append(pic(tmp_path / "3.png", size=(304, 200)))
    answers(monkeypatch, "four")
    seen.clear()
    H.transcribe(fs, lambda f, m: seen.append(m))
    assert seen[0].startswith("Reading page 4 of 4 (3 were done already)")
