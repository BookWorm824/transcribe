# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""1.11.0: "scratch that", My words, Read aloud, a recording to text, Tidy up, and Enter to start and stop
(the owner, 2026-12-05: "lets add all of those except use the space bar for start stop", then "maybe use enter")."""
import json
import os
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import handwriting as H  # noqa: E402
import talking as K  # noqa: E402
import talktools as TT  # noqa: E402
from documents import BOLD, BOLD_END  # noqa: E402


REAL_LOCAL = os.environ.get("LOCALAPPDATA", "")


@pytest.fixture(autouse=True)
def kept_here(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "KEPT", tmp_path / "kept")
    monkeypatch.setattr(K, "KEPT", tmp_path / "kept")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    K.set_words([])
    yield
    K.set_words([])


# ---------- "scratch that" ----------
@pytest.mark.parametrize("said, want", [
    ("Scratch that.", [K.SCRATCH]),
    ("Delete that", [K.SCRATCH]),
    ("Hello there. Scratch that.", ["Hello there", K.SCRATCH]),
    ("Scratch that. I mean goodbye.", [K.SCRATCH, "I mean goodbye."]),
    ("Please scratch the paint.", ["Please scratch the paint."]),         # only "scratch that" / "delete that"
    ("Delete that file, new paragraph", [K.SCRATCH, "File", "\n"]),
])
def test_scratch_that_in_pieces(said, want):
    got = K.pieces(said)
    assert [g.lower() if g not in (K.SCRATCH, "\n") else g for g in got] == \
        [w.lower() if w not in (K.SCRATCH, "\n") else w for w in want]


# ---------- My words ----------
def test_my_words_spelled_their_way():
    K.set_words([("Bennett", "Bennet"), ("mister", "Mr."), ("gruffy", "Gruffi"), ("", "x"), ("same", "same")])
    assert K.pieces("Mister Bennett replied that he had not.") == ["Mr. Bennet replied that he had not."]
    assert K.pieces("I saw gruffy and Bennetts.") == ["I saw Gruffi and Bennetts."]      # whole words only
    K.set_words([("the shop", "The Shop"), ("colour", "color")])
    assert K.pieces("Colour me in at the  shop.") == ["Color me in at The Shop."]       # keeps a sentence's capital
    K.set_words([])
    assert K.pieces("Mister Bennett.") == ["Mister Bennett."]


def _box():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    import docbox
    look = {k: "#ffffff" for k in ("bg", "card", "ink", "muted", "accent", "line", "yellow", "tint", "added",
                                   "hand", "stamp")}
    box = docbox.DocBox(root, [], look, "Segoe UI", lambda n: n)
    box.changed = lambda: None
    return root, box


def test_scratch_that_takes_back_what_was_said():
    root, box = _box()
    try:
        box.add_spoken(["Dear Ann,"])
        box.add_spoken(["thank you for the flowers."])
        box.add_spoken(K.pieces("I hated them. Scratch that."))
        assert box.get() == [("p", "Dear Ann, thank you for the flowers.")]
        box.add_spoken([K.SCRATCH])
        assert box.get() == [("p", "Dear Ann,")]
        box.add_spoken(["thank you so much."])
        assert box.get() == [("p", "Dear Ann, thank you so much.")]
        box.add_spoken([K.SCRATCH, K.SCRATCH, K.SCRATCH])                # more than was said: nothing breaks
        assert box.get() == [] or box.get() == [("p", "")]
        box.add_spoken(["Hello."])
        assert box.get() == [("p", "Hello.")]
        box.show_heard([K.SCRATCH, "more"])                              # never shown in grey
        assert box.text.get("1.0", "end-1c") == "Hello. More"
    finally:
        root.destroy()
        del box
        __import__("gc").collect()


# ---------- Read aloud ----------
def test_speakable_words():
    lines = [("title", f"My {BOLD}letter{BOLD_END}"), ("pic", "a.png\tA cat"), ("p", "Dear Ann,"),
             ("th", "Name\tAge"), ("t1", "Ann\t9")]
    said = TT.speakable(lines)
    assert "My letter" in said and BOLD not in said and "cat" not in said
    assert "Name, Age" in said and "Ann, 9" in said


@pytest.mark.skipif(os.name != "nt", reason="Windows' own voice")
def test_reads_aloud_in_windows_voice(tmp_path):
    out = tmp_path / "read.wav"
    r = TT.Reader("Hello Ann. “Thank you,” she said.", to_file=out)         # a file: nothing is heard in tests
    end = time.time() + 60
    while r.reading() and time.time() < end:
        time.sleep(0.1)
    assert not r.reading() and out.exists() and out.stat().st_size > 20000
    assert not Path(r.words).exists()                                   # its words' file is tidied away
    r2 = TT.Reader("A long time ago " * 200, to_file=tmp_path / "long.wav")
    time.sleep(0.5)
    r2.stop()                                                           # Stop is at once
    assert not r2.reading() and not Path(r2.words).exists()


# ---------- a recording to text ----------
RATE = 16000
rng = np.random.default_rng(3)
quiet = lambda s: rng.normal(0, 30, int(RATE * s))                       # noqa: E731
tone = lambda s, a=6000: np.sin(np.arange(int(RATE * s)) / 4) * a       # noqa: E731


def _wav(path, x, rate=RATE, ch=1):
    x = np.asarray(x)
    if ch == 2:
        x = np.stack([x, x], axis=1).reshape(-1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.clip(x, -32767, 32767).astype(np.int16).tobytes())


class FakeRec:
    def __init__(self):
        self.heard = []

    def create_stream(self):
        rec = self

        class S:
            def accept_waveform(self, rate, x):
                self.n = len(x)

            @property
            def result(self):
                class R:
                    pass
                r = R()
                r.text = f"Piece of {self.n / RATE:.1f} seconds."
                rec.heard.append(self.n / RATE)
                return r
        return S()

    def decode_stream(self, s):
        pass


def test_plain_wav_any_rate_and_channels(tmp_path):
    _wav(tmp_path / "a.wav", np.sin(np.arange(44100) / 11) * 6000, rate=44100, ch=2)     # one second
    x = TT.decode(tmp_path / "a.wav")
    assert len(x) == pytest.approx(RATE, abs=2)
    _wav(tmp_path / "quiet.wav", tone(1.0, a=300))
    assert np.max(np.abs(TT.decode(tmp_path / "quiet.wav"))) > 5000           # a quiet recording made louder
    _wav(tmp_path / "silent.wav", np.zeros(RATE))
    with pytest.raises(H.HandError, match="no sound"):
        TT.decode(tmp_path / "silent.wav")
    (tmp_path / "junk.mp3").write_bytes(b"not a recording")
    if TT.ffmpeg() is None:
        assert TT.needs_addon(tmp_path / "junk.mp3")
    else:
        with pytest.raises(H.HandError):
            TT.decode(tmp_path / "junk.mp3")


def test_a_recording_is_heard_in_pieces(tmp_path):
    _wav(tmp_path / "memo.wav", np.concatenate([quiet(0.5), tone(2.0), quiet(1.0), tone(3.0), quiet(1.0)]))
    rec, seen = FakeRec(), []
    heard = TT.heard_recording(tmp_path / "memo.wav", lambda f, m: seen.append((f, m)), rec=rec)
    assert len(heard) == 2 and all(h[0].startswith("Piece of") for h in heard)
    assert [float(h[0].split()[2]) for h in heard] == pytest.approx([2.0 + K.BEFORE + K.QUIET_END,
                                                                      3.0 + K.BEFORE + K.QUIET_END], abs=0.25)
    assert seen and all(0 <= f <= 1 for f, _ in seen) and any("0:08 of 0:08" in m for _, m in seen)
    _wav(tmp_path / "nothing.wav", quiet(3.0))
    with pytest.raises(H.HandError, match="No talking"):
        TT.heard_recording(tmp_path / "nothing.wav", rec=FakeRec())
    with pytest.raises(H.Stopped):
        TT.heard_recording(tmp_path / "memo.wav", rec=FakeRec(), stop=lambda: True)


def test_other_kinds_of_recording(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", REAL_LOCAL)                      # CleanListen's or CleanView's, if here
    exe = TT.ffmpeg()
    if exe is None:
        pytest.skip("nothing here can make an mp3")
    _wav(tmp_path / "memo.wav", np.concatenate([quiet(0.5), tone(2.0), quiet(1.0)]))
    r = subprocess.run([exe, "-v", "error", "-y", "-i", str(tmp_path / "memo.wav"), str(tmp_path / "memo.mp3")],
                       capture_output=True)
    assert r.returncode == 0
    assert not TT.needs_addon(tmp_path / "memo.mp3")
    x = TT.decode(tmp_path / "memo.mp3")
    assert len(x) / RATE == pytest.approx(3.5, abs=0.15)
    assert len(TT.heard_recording(tmp_path / "memo.mp3", rec=FakeRec())) == 1


def test_clock():
    assert TT._clock(5) == "0:05" and TT._clock(75) == "1:15" and TT._clock(3725) == "1:02:05"


# ---------- Tidy up ----------
def test_tidy_puts_in_quotes_and_never_changes_a_word():
    lines = [("title", "A story"),
             ("p", "my dear Mr. Bennet, his lady said to him one day, have you heard that Netherfield Park is let "
                   "at last? Mr. Bennet replied that he had not."),
             ("p", "it was a dark night"),
             ("p", f"{BOLD}Bold{BOLD_END} words stay as they are"),
             ("t1", "a\tb"),
             ("p", "the cat sat")]
    asked = []

    def ask(prompt):
        asked.append(prompt)
        n = prompt.count("\n1. ") and len([x for x in prompt.split("Paragraphs:")[1].splitlines() if x.strip()])
        out = []
        for line in prompt.split("Paragraphs:")[1].strip().splitlines():
            text = line.split(". ", 1)[1]
            if text.startswith("my dear"):
                out.append('"My dear Mr. Bennet," his lady said to him one day, "have you heard that Netherfield '
                           'Park is let at last?" Mr. Bennet replied that he had not.')
            elif text.startswith("it was"):
                out.append("It was a dark and stormy night.")                    # a word added: not used
            else:
                out.append(text.capitalize() + ".")
        assert len(out) == n
        return {"paragraphs": out}
    new, changed = TT.tidy(lines, ask=ask)
    assert changed == 3
    assert new[1][1].startswith("“My dear Mr. Bennet,” his lady said") and "last?” Mr." in new[1][1]
    assert new[2] == lines[2]                                       # the AI changed its words: left as it was
    assert new[3] == lines[3] and new[4] == lines[4]                # bold, and a table row: never sent
    assert new[0] == ("title", "A story.") and new[5] == ("p", "The cat sat.")
    assert "Bold" not in asked[0] and "a\tb" not in asked[0]


def test_tidy_when_the_ai_answers_badly():
    lines = [("p", "one two"), ("p", "three four")]
    assert TT.tidy(lines, ask=lambda p: {"paragraphs": ["One two."]}) == (lines, 0)     # not one each
    assert TT.tidy(lines, ask=lambda p: {"nothing": 1}) == (lines, 0)

    def broken(p):
        raise ValueError("no JSON in reply")
    assert TT.tidy(lines, ask=broken) == (lines, 0)
    with pytest.raises(H.Stopped):
        TT.tidy(lines, ask=broken, stop=lambda: True)


def test_tidy_in_parts():
    lines = [("p", f"line number {n} has some words in it") for n in range(30)]
    asked = []

    def ask(prompt):
        got = [x.split(". ", 1)[1] for x in prompt.split("Paragraphs:")[1].strip().splitlines()]
        asked.append(len(got))
        return {"paragraphs": [g.capitalize() + "." for g in got]}
    new, changed = TT.tidy(lines, ask=ask, most=200)
    assert changed == 30 and sum(asked) == 30 and len(asked) > 2 and max(asked) <= 12
    assert all(t.startswith("Line number") and t.endswith(".") for _, t in new)


def test_curly_quotes_and_words():
    assert TT.curly('He said "no" and "yes."') == "He said “no” and “yes.”"
    assert TT.curly('"Hi," she said.') == "“Hi,” she said."
    assert TT.words_in("Don’t, Mr. Bennet!") == TT.words_in("don't mr bennet") == ["don't", "mr", "bennet"]


def test_tidy_without_the_ai_set_up(monkeypatch):
    import cleanview_ai as ai
    monkeypatch.setattr(ai, "start_ollama", lambda wait=60: False)
    with pytest.raises(H.HandError, match="isn't set up"):
        TT.tidy([("p", "one two")])


def test_tidy_uses_the_reading_ai_on_a_pc_without_the_cleaning_apps(monkeypatch):
    """Found 2026-12-10: Tidy up looked only for the cleaning apps' text AI, which Transcribe never downloads."""
    import cleanview_ai as ai
    monkeypatch.setattr(ai, "start_ollama", lambda wait=60: True)
    monkeypatch.setattr(ai, "model_ready", lambda: False)
    monkeypatch.setattr(H, "_models", lambda: {H.MODEL})
    asked = []

    def ask_ai(prompt, image, form, ctx, most):
        asked.append((image, form, ctx))
        return 'Here: {"paragraphs": ["One, two."]}', False
    monkeypatch.setattr(H, "ask_ai", ask_ai)
    assert TT.tidy([("p", "one two")]) == ([("p", "One, two.")], 1)
    assert asked == [(None, TT.SCHEMA, TT.TIDY_ROOM)]
    # the cleaning apps' AI is still the one used when it's here
    monkeypatch.setattr(ai, "model_ready", lambda: True)
    monkeypatch.setattr(ai, "chat", lambda prompt, schema=None, timeout=300: {"paragraphs": ["One; two."]})
    assert TT.tidy([("p", "one two")]) == ([("p", "One; two.")], 1)
    # and with neither, it says to read a page once (which gets the reading AI)
    monkeypatch.setattr(ai, "model_ready", lambda: False)
    monkeypatch.setattr(H, "_models", lambda: set())
    with pytest.raises(H.HandError, match="isn't set up"):
        TT.tidy([("p", "one two")])


def test_version_lists_talktools():
    v = json.loads((ROOT / "version.json").read_text("utf8"))
    assert "talktools.py" in v["files"] and v["version"] >= "1.11.0"
