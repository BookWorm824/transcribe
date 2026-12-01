"""Windows' print window with a preview, without opening it: a stand-in asks for the pages, as Windows does.
Nothing shows and nothing is printed."""
import ctypes
import os
import sys
from ctypes import byref, c_float, c_int32, c_uint32, c_void_p as P
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import handwriting as H  # noqa: E402
import printrecipe as R  # noqa: E402
import winprint as W  # noqa: E402

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows only")
PIE = {"title": "Pie", "from": "", "makes": "8", "link": "", "ingredients": [("1 cup", "sugar")], "steps": ["Bake."], "notes": ""}
PACKAGE = "1b8efec4-3019-4c27-964e-367202156906"


def size(wide=816, high=1056, edge=24):
    return W.PageSize(wide, high, edge, edge, wide - 2 * edge, high - 2 * edge, 600, 600)


class Windows:
    """What Windows' print window does with the pages."""

    def __init__(self, sheets, paper=None):
        self.paper, self.did, self.trouble = paper or size(), [], []
        W._combase.RoInitialize(0)
        self.options = W.Thing([(W.I_OPTIONS, True, [((c_uint32, P), self._paper)])], trouble=self.trouble)
        self.target = W.Thing([(W.I_PREVIEW_TARGET, False, [
            ((c_int32, c_uint32), lambda kind, many: self.did.append(("pages", kind, many))),
            ((c_uint32, P, c_float, c_float), self._shown), ((), lambda: self.did.append("again"))])], trouble=self.trouble)
        self.package = W.Thing([(PACKAGE, False, [((P, P), lambda a, b: None), ((P, P, P), self._give), ((), lambda: None)])],
                               trouble=self.trouble)
        self.pages = W.Pages(sheets)
        self.source = W.ask(P(self.pages.source.at(W.I_SOURCE)), W.I_PAGES)

    def _paper(self, page, at):
        ctypes.memmove(at, byref(self.paper), ctypes.sizeof(self.paper))

    def _give(self, kind, iid, at):
        P.from_address(at).value = self.target.at(W.I_PREVIEW_TARGET)

    def _shown(self, page, surface, dx, dy):
        self.did.append(("shown", page, bool(surface)))

    def preview(self):
        got = P()
        assert W.method(self.source, 3, (P, P), self.package.at(PACKAGE), byref(got)) == 0
        self.previews = got
        return self.paginate()

    def paginate(self):
        return W.method(self.previews, 3, (c_uint32, P), 1, self.options.at(W.I_OPTIONS))

    def page(self, n, wide=400.0, high=518.0):
        return W.method(self.previews, 4, (c_uint32, c_float, c_float), n, wide, high)


def blank(many):
    return lambda s: [Image.new("L", (round(s.part_wide), round(s.part_high)), 255) for _ in range(many)]


def test_the_ids_worked_out_are_the_ones_windows_uses():
    assert W.ASYNC_YES == "cdb5efb3-5788-509d-9be1-71ccb8a3362a"       # IAsyncOperation of a yes or no
    assert W.H_REQUESTED == "8a8cb877-70c5-54ce-8b42-d790e2914859"
    assert ctypes.sizeof(W.PageSize) == 32


def test_the_preview_has_every_page_and_changes_with_the_paper():
    made = []
    w = Windows(lambda s: made.append((s.wide, s.high)) or blank(3)(s))
    assert w.preview() == 0 and w.did[:2] == [("pages", 0, 3), "again"]
    assert [w.page(n) for n in (W.FROM_ANY_PAGE, 1, 3)] == [0, 0, 0]
    assert [d for d in w.did if d[0] == "shown"] == [("shown", n, True) for n in (1, 1, 3)]
    assert w.paginate() == 0 and len(made) == 1                     # the same paper isn't drawn again
    w.paper = size(1056, 816)                                       # turned on its side
    assert w.paginate() == 0 and made == [(816, 1056), (1056, 816)]
    assert w.page(2, 518.0, 400.0) == 0 and not w.pages.trouble and not w.trouble


def test_anything_odd_is_refused_and_never_reaches_windows_as_an_error():
    w = Windows(blank(1))
    w.previews = P(w.pages.source.at(W.I_PREVIEW))
    assert w.page(1) == W.FAILED                                    # asked for before there's any paper
    assert w.preview() == 0
    assert [w.page(0), w.page(2), w.page(1, 0.0, 10.0)] == [W.FAILED] * 3
    w = Windows(lambda s: 1 / 0)
    assert w.preview() == W.FAILED and isinstance(w.pages.trouble[0], ZeroDivisionError)
    w = Windows(blank(1), size(0, 0))
    assert w.preview() == W.FAILED


def test_ours_only_says_yes_to_what_it_is():
    pages = W.Pages(blank(1))
    at = P(pages.source.at(W.I_SOURCE))
    for iid in (W.IUNKNOWN, W.IINSPECTABLE, W.I_SOURCE, W.I_PAGES, W.I_PREVIEW):
        assert W.ask(at, iid)
    # it's always the same object, whichever way it's asked for
    assert W.ask(P(pages.source.at(W.I_PAGES)), W.IUNKNOWN) == W.ask(P(pages.source.at(W.I_PREVIEW)), W.IUNKNOWN)
    for iid in (W.AGILE, W.I_MANAGER):
        with pytest.raises(W.Trouble):
            W.ask(at, iid)


@pytest.mark.parametrize("wide,high", [(400, 518), (518, 400), (200, 900), (1, 1), (5000, 5000)])
def test_the_preview_is_the_whole_page_and_never_stretched(wide, high):
    s = size(edge=96)
    im = W.preview_picture(Image.new("L", (624, 864), 0), s, wide, high)
    assert im.width <= 4096 and im.height <= 4096
    if min(im.size) < 100:
        return
    box = Image.eval(im.convert("L"), lambda v: 255 - v).getbbox()
    k = min(im.width / s.wide, im.height / s.high)
    assert (box[2] - box[0]) / (box[3] - box[1]) == pytest.approx(624 / 864, rel=0.02)
    assert box[0] == pytest.approx((im.width - s.wide * k) / 2 + 96 * k, abs=2)


@pytest.mark.parametrize("paper", [size(), size(1056, 816), size(384, 576, 0), size(794, 1123, 16)])
def test_a_recipe_fits_the_paper_windows_says(paper):
    sheets = R.sheets_for([PIE], paper, {"size": 18})
    assert len(sheets) == 1
    for sheet in sheets:
        assert sheet.width == pytest.approx(paper.part_wide / 96 * 300, abs=2)
        assert sheet.height == pytest.approx(paper.part_high / 96 * 300, abs=2)
        assert sheet.getextrema() == (0, 255)
    assert len(R.sheets_for([PIE, PIE], paper)) == 2


def test_the_printer_gets_every_page_as_one_document(tmp_path):
    """The real Print to PDF, into a file: no window and no paper."""
    if os.environ.get("TRANSCRIBE_PRINT_TEST") != "1":
        pytest.skip("only when asked: it uses Print to PDF")
    import time
    pdfium = pytest.importorskip("pypdfium2")
    w = Windows(lambda s: R.sheets_for([PIE, PIE, PIE], s))
    factory, real, stream, out = P(), P(), P(), tmp_path / "out.pdf"
    create = W._ole.CoCreateInstance
    create.argtypes, create.restype = (P, P, c_uint32, P, P), c_int32
    W.must(create(byref(W.guid("348ef17d-6c81-4982-92b4-ee188a43867a")), None, 1,
                  byref(W.guid("d2959bf7-b31b-4a3d-9600-712eb1335ba4")), byref(factory)), "factory")
    make = ctypes.WinDLL("shlwapi").SHCreateStreamOnFileEx
    make.argtypes = (ctypes.c_wchar_p, c_uint32, c_uint32, c_int32, P, P)
    W.must(make(str(out), 0x1021, 0x80, 1, None, byref(stream)), "a file")
    W.must(W.method(factory, 3, (ctypes.c_wchar_p, ctypes.c_wchar_p, P, P, P), "Microsoft Print to PDF", "Test", stream,
                    None, byref(real)), "the printer")
    assert W.method(w.source, 4, (P, P), w.options.at(W.I_OPTIONS), real) == 0 and not w.pages.trouble
    W.let_go(real, stream, factory)
    for _ in range(60):
        if out.exists() and b"%%EOF" in out.read_bytes()[-64:]:
            break
        time.sleep(0.5)
    pdf = pdfium.PdfDocument(str(out))
    assert len(pdf) == 3 and pdf[0].get_size() == (612, 792)
    assert min(pdf[2].render(scale=0.5).to_pil().convert("L").getextrema()) < 100
    pdf.close()


# ---------------------------------------------------------------------------
# what printing does with it
# ---------------------------------------------------------------------------
def shows(monkeypatch, what):
    used = []

    def show(title, sheets, owner):
        used.append((title, owner, len(sheets(size()))))
        if isinstance(what, Exception):
            raise what
        return what
    monkeypatch.setattr(W, "show", show)
    monkeypatch.setattr(R, "_note", lambda ex: used.append(type(ex).__name__))
    monkeypatch.setattr(R, "choose", lambda owner: used.append("the older window") or (_ for _ in ()).throw(R.Canceled()))
    return used


def test_the_preview_window_is_used_and_nothing_is_printed_twice(monkeypatch):
    used = shows(monkeypatch, "printed")
    assert R.send([PIE], owner=5) == "the printer" and used == [("Pie", 5, 1)]
    used = shows(monkeypatch, "canceled")
    with pytest.raises(R.Canceled):
        R.send([PIE], owner=5)
    assert used == [("Pie", 5, 1)]


def test_the_older_window_only_opens_when_nothing_could_have_printed(monkeypatch):
    used = shows(monkeypatch, W.Trouble("not here"))
    with pytest.raises(R.Canceled):
        R.send([PIE], owner=5)
    assert used[1:] == ["Trouble", "the older window"]
    for trouble, said in ((W.NotSent("x"), "If you didn't cancel it"), (RuntimeError("x"), "may not have printed")):
        used = shows(monkeypatch, trouble)
        with pytest.raises(H.HandError, match=said):
            R.send([PIE], owner=5)
        assert "the older window" not in used


def test_it_runs_as_transcribe_when_it_can_and_never_as_one_that_didnt_work(tmp_path, monkeypatch):
    monkeypatch.setattr(R.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(R.sys, "executable", str(tmp_path / "Scripts" / "pythonw.exe"))
    assert R._program() is None
    own = tmp_path / "Transcribe"
    own.mkdir()
    (own / "Transcribe.exe").write_bytes(b"")
    assert R._program() is None                     # launcher.pyw hasn't said it works
    (own / "made.txt").write_text("1")
    assert R._program() == own / "Transcribe.exe"
