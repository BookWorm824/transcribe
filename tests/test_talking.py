"""Talk, and it types (talking.py). No microphone and no model: stand-ins for Windows' sound functions, the
microphone and the listening model."""
import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import documents as D  # noqa: E402
import handwriting as H  # noqa: E402
import talking as K  # noqa: E402


@pytest.fixture(autouse=True)
def kept_here(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")
    monkeypatch.setattr(K, "KEPT", tmp_path / "kept")
    monkeypatch.setenv("CLEANVIEW_MULTI_MODEL", str(tmp_path / "model"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


# ---------- what was heard, as words to type ----------
@pytest.mark.parametrize("said, want", [
    ("Hello there.", ["Hello there."]),
    ("New paragraph.", ["\n"]),
    ("new line", ["\n"]),
    ("Thanks. New paragraph. See you soon.", ["Thanks.", "\n", "See you soon."]),
    ("Thanks, new line, bye", ["Thanks", "\n", "bye"]),
    ("One. New paragraph. Two. New paragraph. Three.", ["One.", "\n", "Two.", "\n", "Three."]),
    ("A newspaper line.", ["A newspaper line."]),            # not "new" on its own
    ("The next line, please", ["The next line, please"]),     # only "new paragraph" and "new line"
    ("We renew lines here.", ["We renew lines here."]),
])
def test_pieces(said, want):
    assert K.pieces(said) == want


# ---------- punctuation said out loud (the owner, 2026-12-05: "It's not doing the quotation marks") ----------
@pytest.mark.parametrize("said, want", [
    # how the speech model writes it, with its own commas around the words
    ("Open quote, my dear Mr. Bennet, comma, close quote, his lady said to him one day, open quote, have you "
     "heard that Netherfield Park is let at last? Close quote.",
     "“My dear Mr. Bennet,” his lady said to him one day, “Have you heard that Netherfield Park is let at last?”"),
    ("Mr. Bennett replied that he had not, close quote.", "Mr. Bennett replied that he had not.”"),
    ("He said, quote, no, unquote.", "He said, “No.”"),
    ("Hello there, comma, how are you, question mark, I am fine, period, thanks.",
     "Hello there, how are you? I am fine. Thanks."),
    ("Stop, exclamation point.", "Stop!"),
    ("Begin quotation, yes, end quotation.", "“Yes.”"),
    ("Close quote.", "”"),
    ("Open quote.", "“"),
    ("wait dot dot dot what", "wait… what"),
    ("open bracket see page two close bracket", "(see page two)"),
    ("Eggs, colon, two. Milk, semicolon, one cup.", "Eggs: two. Milk; one cup."),
    # what the speech model really wrote for Windows' voice saying it
    ("My dear Mr. Bennett, comma. Close quote. His lady said to him one day. Open quote. Have you heard that "
     "Netherfield Park is let at last? Question mark. Close quote.",
     "My dear Mr. Bennett,” His lady said to him one day. “Have you heard that Netherfield Park is let at last?”"),
    ("He said. Quote. No. Unquote. It was a long period of time. Period.",
     "He said. “No.” It was a long period of time."),
    # the words themselves, when that's what was meant
    ("A period of time.", "A period of time."),
    ("The period of time was long, period.", "The period of time was long."),
    ("Put a comma here.", "Put a comma here."),
    ("I need a quote for the roof.", "I need a quote for the roof."),
    ("Hi, Mama. See? It does all of that.", "Hi, Mama. See? It does all of that."),
])
def test_said_punctuation(said, want):
    assert K.pieces(said) == [want]


@pytest.mark.parametrize("before, said, want", [
    ("", "hello.", "Hello."),                                # a new paragraph starts with a capital
    ("Here, can I keep my arm up?", "such a man", " Such a man"),   # a pause after a question
    ("Done.", "next", " Next"),
    ("He said, “", "my dear", "My dear"),                    # straight after an open quote
    ("“Yes.”", "then", " Then"),
    ("“Yes?”", "he said", " he said"),                       # “Have you heard?” his lady said
    ("Dear Ann,", "thank you.", " thank you."),
    ("at last", "?”", "?”"),                                 # marks go straight after the word
    ("Hello ", "there", "there"),
])
def test_join(before, said, want):
    assert K.join(before, said) == want


# ---------- the spoken page ----------
def test_page_is_kept_and_opened_again():
    p = K.TalkPage()
    assert p.spoken and p.web and p.kind == "doc" and p.read and p.label == "What you said" and p.link == ""
    assert K.last(p.stamp) is None                  # nothing said yet
    p.text = D.dump([("p", "Dear Ann, thank you for the flowers."), ("p", "With love, Margaret.")])
    p.save()
    again = K.last(p.stamp)
    assert again is not None and again.text == p.text and again.stamp == p.stamp and again.spoken
    assert K.last("") is None and K.last("1999-01-01 00.00.00") is None
    with pytest.raises(H.HandError):
        p.picture()


def test_saved_file_is_named_after_its_first_words():
    p = K.TalkPage()
    p.text = D.dump([("title", D.BOLD + "Shopping: eggs/milk?" + D.BOLD_END + " and bread, then the rest of the list"),
                     ("p", "More")])
    assert H.out_name([p], ".docx") == "Shopping eggs milk and bread, then the rest.docx"
    p.text = ""
    assert H.out_name([p], ".pdf") == "What I said.pdf"


def test_a_page_from_a_picture_still_isnt_spoken():
    assert H.Page("a.png", 0, 1, "x").spoken is False


# ---------- getting ready ----------
def _model(d, size=10):
    d.mkdir(parents=True, exist_ok=True)
    for f in K.cvlang.MODEL_FILES:
        (d / f).write_bytes(b"m" * size)


def test_model_copied_from_cleanlisten_not_downloaded(tmp_path, monkeypatch):
    src = tmp_path / "local" / "CleanListen" / "app" / "models" / K.cvlang.MODEL_NAME
    _model(src, 3 << 20)
    monkeypatch.setattr(K, "_sherpa", lambda: object())
    monkeypatch.setattr(K.cvlang, "install_model", lambda *a, **k: pytest.fail("downloaded"))
    assert K.elsewhere() == src and K.download_mb() == 0 and not K.ready()
    said = []
    K.get_ready(lambda f, m: said.append((f, m)))
    assert K.ready() and K.cvlang.model_ready()
    assert any("no download" in m and "CleanListen" in m for _, m in said)
    assert [f for f, _ in said] == sorted(f for f, _ in said) and said[-1][0] == pytest.approx(1.0)
    assert not list((tmp_path / "model").parent.glob("*.part"))


def test_cleanview_copy_used_too(tmp_path, monkeypatch):
    _model(tmp_path / "local" / "CleanView" / "app" / "models" / K.cvlang.MODEL_NAME)
    assert K.elsewhere().parts[-4] == "CleanView"


def test_copy_stopped_halfway_leaves_nothing(tmp_path, monkeypatch):
    _model(tmp_path / "local" / "CleanListen" / "app" / "models" / K.cvlang.MODEL_NAME, 20 << 20)
    monkeypatch.setattr(K, "_sherpa", lambda: object())
    n = {"asked": 0}

    def stop():
        n["asked"] += 1
        return n["asked"] > 3
    with pytest.raises(H.Stopped):
        K.get_ready(lambda f, m: None, stop)
    assert not K.cvlang.model_ready()
    assert not list((tmp_path / "model").parent.glob("*.part"))


def test_download_when_no_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(K, "_sherpa", lambda: object())
    assert K.download_mb() == K.cvlang.MODEL_MB
    got = []
    monkeypatch.setattr(K.cvlang, "install_model", lambda say: (got.append(1), _model(tmp_path / "model"), say(1.0, "ok")))
    K.get_ready(lambda f, m: None)
    assert got and K.ready()


def test_download_trouble_is_said_plainly(monkeypatch):
    monkeypatch.setattr(K, "_sherpa", lambda: object())

    def broken(say):
        raise RuntimeError("Couldn't download the listening model. Check your internet connection.\n\n<urlopen error>")
    monkeypatch.setattr(K.cvlang, "install_model", broken)
    with pytest.raises(H.HandError) as ex:
        K.get_ready(lambda f, m: None)
    assert "urlopen" not in str(ex.value) and "internet" in str(ex.value)


def test_speech_addon_fetched_once_and_trouble_said(monkeypatch):
    calls = []
    monkeypatch.setattr(K, "_sherpa", lambda: None)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: calls.append(cmd) or
                        subprocess.CompletedProcess(cmd, 1, "", "no internet"))
    assert K.download_mb() == K.SHERPA_MB + K.cvlang.MODEL_MB
    with pytest.raises(H.HandError) as ex:
        K.get_ready(lambda f, m: None)
    assert str(ex.value) == K.TROUBLE
    assert calls and calls[0][1:4] == ["-m", "pip", "install"] and K.SHERPA in calls[0]


# ---------- the microphone, with a stand-in for Windows' sound functions ----------
class FakeWinmm:
    """Fills each buffer as soon as it's given back, with a steady tone."""

    def __init__(self, devices=1, open_says=0):
        self.devices, self.open_says, self.given, self.closed, self.unprepared = devices, open_says, 0, False, 0

    def waveInGetNumDevs(self):
        return self.devices

    def waveInOpen(self, h, dev, fmt, *a):
        f = fmt._obj
        assert (dev, f.nSamplesPerSec, f.nChannels, f.wBitsPerSample, f.nBlockAlign) == (K._MAPPER, 16000, 1, 16, 2)
        h._obj.value = 1234
        return self.open_says

    def waveInPrepareHeader(self, h, hd, n):
        assert n == ctypes.sizeof(K._Header)
        return 0

    def waveInAddBuffer(self, h, hd, n):
        head = hd._obj
        self.given += 1
        x = (np.sin(np.arange(head.dwBufferLength // 2) / 3) * 8000).astype(np.int16).tobytes()
        ctypes.memmove(head.lpData, x, len(x))
        head.dwBytesRecorded = len(x)
        head.dwFlags |= K._DONE
        return 0

    def waveInStart(self, h):
        return 0

    def waveInStop(self, h):
        return 0

    def waveInReset(self, h):
        return 0

    def waveInUnprepareHeader(self, h, hd, n):
        self.unprepared += 1
        return 0

    def waveInClose(self, h):
        self.closed = True
        return 0


def test_microphone_reads_pieces_and_closes(monkeypatch):
    w = FakeWinmm()
    monkeypatch.setattr(K, "_winmm", lambda: w)
    mic = K.Microphone(many=4)
    pieces = [mic.read() for _ in range(9)]
    assert all(len(p) == 3200 for p in pieces)          # 0.1 s, 16-bit
    assert w.given == 4 + 9                             # each one given back after it's read
    mic.close()
    mic.close()                                         # twice is fine
    assert w.closed and w.unprepared == 4


def test_no_microphone(monkeypatch):
    monkeypatch.setattr(K, "_winmm", lambda: FakeWinmm(devices=0))
    with pytest.raises(H.HandError) as ex:
        K.Microphone()
    assert str(ex.value) == K.NO_MIC


def test_microphone_blocked(monkeypatch):
    monkeypatch.setattr(K, "_winmm", lambda: FakeWinmm(open_says=4))
    with pytest.raises(H.HandError) as ex:
        K.Microphone()
    assert "Privacy" in str(ex.value)


def test_real_windows_functions_load():
    if sys.platform != "win32":
        pytest.skip("Windows only")
    assert K.microphones() >= 0                         # counts them; nothing is recorded


# ---------- listening: cut where they pause ----------
class FakeMic:
    finished = False

    def __init__(self, parts):
        self.all = np.concatenate([np.asarray(p, dtype=np.int16) for p in parts])
        self.at, self.closed = 0, False

    def read(self, wait=1.0):
        if self.at >= len(self.all):
            self.finished = True
            return None
        piece = self.all[self.at:self.at + 1600]
        self.at += 1600
        return piece.tobytes()

    def close(self):
        self.closed = True


class FakeRec:
    """Says how long each piece it was given is."""

    def __init__(self):
        self.heard = []

    def create_stream(self):
        rec = self

        class S:
            def accept_waveform(self, rate, x):
                assert rate == 16000 and np.max(np.abs(x)) <= 1.0
                self.n = len(x)

            @property
            def result(self):
                class R:
                    pass
                r = R()
                r.text = f"Piece of {self.n / 16000:.1f} seconds. New paragraph."
                rec.heard.append(self.n / 16000)
                return r
        return S()

    def decode_stream(self, s):
        pass


def _run(parts, drafts=False):
    events, mic, rec = [], FakeMic(parts), FakeRec()
    lis = K.Listener(lambda k, v: events.append((k, v)), drafts=drafts, mic=mic, rec=rec)
    end = time.time() + 20
    while time.time() < end and not any(k == "stopped" for k, _ in events):
        time.sleep(0.02)
    lis.stop()
    return events, mic, rec


rng = np.random.default_rng(5)
quiet = lambda s: rng.normal(0, 50, int(16000 * s))                     # noqa: E731
tone = lambda s: np.sin(np.arange(int(16000 * s)) / 4) * 6000            # noqa: E731


def test_cut_at_pauses():
    events, mic, rec = _run([quiet(0.5), tone(2.0), quiet(1.0), tone(1.0), quiet(0.3), tone(1.0), quiet(1.2)])
    words = [v for k, v in events if k == "words"]
    assert len(words) == 2                              # a short gap (0.3 s) doesn't cut
    assert rec.heard[0] == pytest.approx(2.0 + K.BEFORE + K.QUIET_END, abs=0.25)
    assert words[0][-1] == "\n"
    assert mic.closed and events[0][0] in ("ready", "level") and events[-1][0] == "stopped"
    assert any(k == "ready" for k, _ in events)


def test_coughs_and_clicks_arent_heard():
    events, _, rec = _run([quiet(0.5), tone(0.1), quiet(1.0), tone(0.2), quiet(1.5)])
    assert not rec.heard and not [v for k, v in events if k == "words"]
    events, _, rec = _run([quiet(0.5), tone(0.1), quiet(1.0), tone(0.2), quiet(1.5)], drafts=True)
    assert not rec.heard and not [v for k, v in events if k == "words" or k == "draft" and v]


# ---------- grey words while they're still talking (the owner, 2026-12-05: "shorten the delay") ----------
def test_words_so_far_come_while_talking():
    events, _, rec = _run([quiet(0.5), tone(3.0), quiet(1.0), tone(2.0), quiet(1.2)], drafts=True)
    said = [(k, v) for k, v in events if k in ("draft", "words")]
    words = [v for k, v in said if k == "words"]
    assert len(words) == 2                              # the real words, once each piece ends, as before
    first = said[:said.index(("words", words[0]))]
    grey = [v for k, v in first if v]
    assert grey and all(v[0].startswith("Piece of") for v in grey)      # the words so far, before the pause
    lengths = [float(v[0].split()[2]) for v in grey]
    assert lengths == sorted(lengths) and lengths[-1] <= 3.0 + K.BEFORE + 0.05   # longer each time
    assert all(n >= K.DRAFT_EVERY for n in lengths)
    for w in words:                                     # nothing grey left over after the real words
        k = said.index(("words", w))
        assert not [v for kk, v in said[k + 1:k + 2] if kk == "draft" and v and v[0] == w[0]]
    assert max(rec.heard) == pytest.approx(3.0 + K.BEFORE + K.QUIET_END, abs=0.25)


def test_grey_words_are_never_part_of_the_page():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        import docbox
        look = {k: "#ffffff" for k in ("bg", "card", "ink", "muted", "accent", "line", "yellow", "tint", "added",
                                       "hand", "stamp")}
        box = docbox.DocBox(root, [], look, "Segoe UI", lambda n: n)
        changed = []
        box.changed = lambda: changed.append(1)
        box.add_spoken(["Hello there."])
        n = len(changed)
        box.show_heard(["how are"])
        assert box.text.get("1.0", "end-1c") == "Hello there. How are"      # shown, with its capital
        assert box.text.index("insert") == "1.12"                        # the cursor stays before it
        assert box.get() == [("p", "Hello there.")] and len(changed) == n     # not the page's, not kept
        box.show_heard(["how are you"])
        assert box.text.get("1.0", "end-1c") == "Hello there. How are you"
        box.add_spoken(["How are you doing?"])                            # the real words take its place
        assert box.text.get("1.0", "end-1c") == "Hello there. How are you doing?"
        assert not box.text.tag_ranges("heard")
        box.show_heard(["fine"])
        box.show_heard([])                                                # taken away
        assert box.text.get("1.0", "end-1c") == "Hello there. How are you doing?"
        box.text.edit_undo()                                              # undo: the real words, not the grey
        assert box.text.get("1.0", "end-1c") == "Hello there."
        box.show([("title", "My letter"), ("t1", "a\tb")])
        box.text.mark_set("insert", "2.1")                                # never inside a table row
        box.show_heard(["words"])
        assert not box.text.tag_ranges("heard")
    finally:
        root.destroy()
        del box
        __import__("gc").collect()


def test_long_talking_is_heard_every_so_often():
    _, _, rec = _run([quiet(0.3), tone(K.LONGEST + 5), quiet(1.0)])
    assert len(rec.heard) == 2 and rec.heard[0] == pytest.approx(K.LONGEST, abs=0.5)


def test_words_said_when_the_microphone_stops():
    _, _, rec = _run([quiet(0.3), tone(1.5)])           # no pause at the end
    assert len(rec.heard) == 1


def test_silent_microphone_pointed_out():
    events, _, _ = _run([np.zeros(16000 * 5)])
    assert sum(k == "silent" for k, _ in events) == 1


def test_trouble_is_said_with_details_apart(monkeypatch):
    def broken():
        raise H.HandError(K.MIC_BLOCKED)
    monkeypatch.setattr(K, "Microphone", broken)
    events = []
    K.Listener(lambda k, v: events.append((k, v)), drafts=False, rec=FakeRec())
    end = time.time() + 10
    while time.time() < end and not any(k == "stopped" for k, _ in events):
        time.sleep(0.02)
    trouble = [v for k, v in events if k == "trouble"]
    assert trouble == [(K.MIC_BLOCKED, "")]


# ---------- typed onto the page (the window's text box, never shown) ----------
def test_words_typed_where_the_cursor_is():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        import docbox
        look = {k: "#ffffff" for k in ("bg", "card", "ink", "muted", "accent", "line", "yellow", "tint", "added",
                                       "hand", "stamp")}
        box = docbox.DocBox(root, [], look, "Segoe UI", lambda n: n)
        changed = []
        box.changed = lambda: changed.append(1)
        assert box.add_spoken(["Dear Ann,"]) and box.add_spoken(["thank you."])
        assert box.add_spoken(["\n", "See you soon."])
        assert box.get() == [("p", "Dear Ann, thank you."), ("p", "See you soon.")]
        box.text.mark_set("insert", "1.4")              # after "Dear": typed there, with spaces around it
        box.add_spoken(["dear"])
        assert box.get()[0] == ("p", "Dear dear Ann, thank you.")
        box.show([("title", "My letter"), ("t1", "a\tb")])
        box.text.mark_set("insert", "2.1")              # in a table row: a new paragraph after it instead
        box.add_spoken(["Hello."])
        assert box.get() == [("title", "My letter"), ("t1", "a\tb"), ("p", "Hello.")]
        box.text.mark_set("insert", "1.end")            # after a title: in the title's style
        box.add_spoken(["again"])
        assert box.get()[0] == ("title", "My letter again")
        box.text.mark_set("insert", "end-1c")           # pauses between pieces: capitals and quotes still right
        box.add_spoken(["\n", "his lady said,"])
        box.add_spoken(K.pieces("Open quote."))
        box.add_spoken(K.pieces("have you heard? Close quote."))
        box.add_spoken(["he had not."])
        box.add_spoken(["such a man"])
        assert box.get()[-1] == ("p", "His lady said, “Have you heard?” he had not. Such a man")
        box.text.mark_set("insert", "end-1c linestart +3c")   # straight after "His"
        box.add_spoken(K.pieces("comma"))
        assert box.get()[-1][1].startswith("His, lady said")
        assert changed
    finally:
        root.destroy()
        del box
        # the window's leftovers are tidied here, on its own thread: a listener's thread tidying them later crashes
        __import__("gc").collect()


def test_version_lists_talking():
    v = json.loads((ROOT / "version.json").read_text("utf8"))
    assert "talking.py" in v["files"]


# ---------- sensitivity (the slider) ----------
def test_needed_follows_the_slider():
    assert K.needed(50, 0.5) == pytest.approx(250.0)            # what 1.10.0 had
    assert K.needed(200, 0.5) == pytest.approx(600.0)
    quiet_room = [K.needed(50, s) for s in (0.0, 0.25, 0.5, 0.75, 1.0)]
    assert quiet_room == sorted(quiet_room, reverse=True)       # more sensitive: quieter speech counts
    assert K.needed(50, -3) == K.needed(50, 0.0) and K.needed(50, 9) == K.needed(50, 1.0)


def test_quiet_speech_made_louder_for_the_model():
    x = np.full(100, 0.05)
    assert np.max(K.louder(x)) == pytest.approx(0.4)            # at most 8 times
    assert np.max(K.louder(np.full(100, 0.2))) == pytest.approx(0.5)
    loud = np.full(100, 0.6)
    assert K.louder(loud) is loud and not K.louder(np.zeros(10)).any()


def _quiet_talk(sensitivity):
    soft = lambda s: np.sin(np.arange(int(16000 * s)) / 4) * 400        # noqa: E731  (rms ~280)
    events, mic, rec = [], FakeMic([quiet(0.5), soft(1.5), quiet(1.2)]), FakeRec()
    K.Listener(lambda k, v: events.append((k, v)), drafts=False, mic=mic, rec=rec, sensitivity=sensitivity)
    end = time.time() + 20
    while time.time() < end and not any(k == "stopped" for k, _ in events):
        time.sleep(0.02)
    return rec.heard, [v for k, v in events if k == "level"]


def test_soft_voice_heard_only_when_sensitive_enough():
    heard, levels = _quiet_talk(0.9)
    assert len(heard) == 1
    assert all(isinstance(v, tuple) and len(v) == 2 for v in levels)
    assert _quiet_talk(0.1)[0] == []


def test_sensitivity_changed_while_listening():
    soft = lambda s: np.sin(np.arange(int(16000 * s)) / 4) * 400        # noqa: E731

    class Slow(FakeMic):
        def read(self, wait=1.0):
            time.sleep(0.005)
            return super().read(wait)
    events, rec = [], FakeRec()
    lis = K.Listener(lambda k, v: events.append((k, v)), drafts=False, mic=Slow([quiet(0.5), soft(1.5), quiet(1.5), soft(1.5),
                                                                   quiet(1.2)]), rec=rec, sensitivity=0.1)
    end = time.time() + 20
    while time.time() < end and not any(k == "stopped" for k, _ in events):
        if lis.mic is not None and lis.mic.at > 16000 * 3.5:
            lis.sensitivity = 0.9                   # moved the slider during the gap
        time.sleep(0.005)
    assert len(rec.heard) == 1                      # only the second time they spoke


# ---------- cursive fonts ----------
def test_cursive_fonts_offered_when_on_this_pc():
    import pagefonts as P
    for name in ("Segoe Script", "Segoe Print", "Ink Free", "Lucida Handwriting", "Brush Script MT"):
        assert name in P.FONTS and len(P.FONTS[name]) == 4
    here = P.here()
    assert P.FONT in here
    assert all(all((P.FOLDER / f).exists() for f in P.FONTS[n]) for n in here if n != P.FONT)
    if (P.FOLDER / "segoesc.ttf").exists():
        assert "Segoe Script" in here and P.chosen("Segoe Script", 16) == ("Segoe Script", 16)


# ---------- Pause / Resume ----------
def test_pause_closes_its_own_microphone_and_resume_opens_it(monkeypatch):
    opened = []

    class Live(FakeMic):
        """A microphone that goes on making sound (the room, and someone talking) until closed."""

        def __init__(self):
            super().__init__([quiet(0.1)])
            opened.append(self)

        def read(self, wait=1.0):
            time.sleep(0.002)
            return (tone(0.1) if talking_now[0] else quiet(0.1)).astype(np.int16).tobytes()

    talking_now = [False]
    monkeypatch.setattr(K, "Microphone", Live)
    events, rec = [], FakeRec()
    lis = K.Listener(lambda k, v: events.append((k, v)), drafts=False, rec=rec)

    def wait(cond, sec=10):
        end = time.time() + sec
        while time.time() < end and not cond():
            time.sleep(0.01)
        return cond()
    assert wait(lambda: any(k == "ready" for k, _ in events))
    talking_now[0] = True
    time.sleep(0.3)
    lis.pause(True)                                     # in the middle of talking
    assert wait(lambda: opened[0].closed)               # the microphone is off
    assert wait(lambda: len(rec.heard) == 1)            # what was said before Pause is still heard
    time.sleep(0.3)                                     # talking while paused: not heard
    assert len(opened) == 1 and len(rec.heard) == 1
    talking_now[0] = False
    lis.pause(False)
    assert wait(lambda: len(opened) == 2 and sum(k == "ready" for k, _ in events) == 2)
    talking_now[0] = True
    time.sleep(0.6)
    talking_now[0] = False
    assert wait(lambda: len(rec.heard) == 2)            # heard again after Resume
    lis.stop()
    assert wait(lambda: any(k == "stopped" for k, _ in events)) and opened[1].closed


def test_paused_before_it_was_ready_never_opens_the_microphone(monkeypatch):
    monkeypatch.setattr(K, "Microphone", lambda: pytest.fail("opened while paused"))
    go = __import__("threading").Event()
    monkeypatch.setattr(K, "recognizer", lambda: (go.wait(5), FakeRec())[1])     # the model takes a while to load
    events = []
    lis = K.Listener(lambda k, v: events.append((k, v)))
    lis.pause(True)                                     # Pause pressed while it was getting ready
    go.set()
    time.sleep(0.3)
    lis.stop()
    end = time.time() + 10
    while time.time() < end and not any(k == "stopped" for k, _ in events):
        time.sleep(0.02)
    assert any(k == "stopped" for k, _ in events) and not [v for k, v in events if k == "trouble"]
