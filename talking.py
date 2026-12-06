# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: talk, and it types (1.10.0; the owner, 2026-12-05: "is it possible in transcribe if people had a mic
that they could talk and transcribe would put text? in any font?", then "Yes, build it").

Everything stays on this PC:
- The microphone is read with Windows' own sound functions (winmm), so nothing extra is needed for it.
- The words are heard by the same listening model CleanListen and CleanView use for other languages (NeMo
  Parakeet TDT 0.6B v3, about 25 European languages, with capitals and full stops), through sherpa-onnx. Both are
  fetched once, the first time: the model is copied from CleanListen or CleanView when this PC has it there.
- Speech is cut where the speaker pauses, and each piece is typed as soon as it's heard.

Saying "new paragraph" or "new line" starts a new paragraph. Nothing here talks to the window: Listener sends
what happens through `say(kind, value)` from its own threads."""
import ctypes
import hashlib
import importlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import cvlang
import documents
from handwriting import KEPT, HandError, Page, Stopped

RATE = 16000                    # what the model hears: 16,000 a second, one channel
PIECE = 0.1                     # seconds in each piece of sound from the microphone
SHERPA = "sherpa-onnx==1.13.8"  # the version CleanListen and CleanView use
SHERPA_MB = 30
_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}       # no black window for pip

NO_MIC = ("No microphone was found. Plug one in (or turn on the computer's own), then try again.")
MIC_BLOCKED = ("Transcribe couldn't use the microphone. In Windows Settings, open Privacy & security, then "
               "Microphone, and turn on “Let desktop apps access your microphone”. If another program is "
               "using the microphone, close it. Then try again.")
TROUBLE = "Couldn't get talking ready. Check the internet connection and try again (it's only needed once)."


# ---------------------------------------------------------------------------
# getting ready (once)
# ---------------------------------------------------------------------------
def _pip_python():
    """The venv's python.exe (the window runs as Transcribe.exe, a renamed pythonw.exe)."""
    for p in (Path(sys.prefix) / "Scripts" / "python.exe", Path(sys.executable).with_name("python.exe")):
        if p.exists():
            return str(p)
    return sys.executable


def _sherpa():
    try:
        import sherpa_onnx
        return sherpa_onnx
    except ImportError:
        return None


def elsewhere():
    """The listening model in CleanListen's or CleanView's folder, to copy instead of downloading (or None)."""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    for app in ("CleanListen", "CleanView"):
        d = base / app / "app" / "models" / cvlang.MODEL_NAME
        if all((d / f).is_file() and (d / f).stat().st_size > 0 for f in cvlang.MODEL_FILES):
            return d
    return None


def ready():
    return _sherpa() is not None and cvlang.model_ready()


def download_mb():
    """About how much getting ready downloads (0 when everything is here or can be copied)."""
    return (0 if _sherpa() is not None else SHERPA_MB) + (0 if cvlang.model_ready() or elsewhere() else cvlang.MODEL_MB)


def get_ready(progress, stop=lambda: False):
    """The speech add-on and the listening model, getting whichever isn't here. progress(fraction, words)."""
    if _sherpa() is None:
        progress(0.02, f"Getting the speech add-on (one time, about {SHERPA_MB} MB)…")
        try:
            r = subprocess.run([_pip_python(), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                                "--no-input", SHERPA], capture_output=True, text=True, timeout=900, **_NOWIN)
            ok = r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        importlib.invalidate_caches()
        if not ok or _sherpa() is None:
            raise HandError(TROUBLE)
    if stop():
        raise Stopped()
    if cvlang.model_ready():
        return
    src = elsewhere()
    if src:
        _copy_model(src, progress, stop)
    else:
        try:
            cvlang.install_model(lambda f, m: progress(0.1 + 0.9 * f, m))
        except RuntimeError as ex:
            raise HandError(str(ex).split("\n\n")[0]) from None
    if not cvlang.model_ready():
        raise HandError(TROUBLE)


def _copy_model(src, progress, stop):
    """CleanListen's (or CleanView's) copy, put in place only once it's all there."""
    d = cvlang.model_dir()
    part = d.with_name(d.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    try:
        total = sum((src / f).stat().st_size for f in cvlang.MODEL_FILES)
        done = 0
        for f in cvlang.MODEL_FILES:
            with open(src / f, "rb") as a, open(part / f, "wb") as b:
                while True:
                    if stop():
                        raise Stopped()
                    block = a.read(8 << 20)
                    if not block:
                        break
                    b.write(block)
                    done += len(block)
                    progress(0.1 + 0.9 * done / total, "Copying the listening model from "
                             f"{src.parents[2].name} (no download): {done >> 20} of {total >> 20} MB…")
        d.mkdir(parents=True, exist_ok=True)
        for f in cvlang.MODEL_FILES:
            os.replace(part / f, d / f)
    finally:
        shutil.rmtree(part, ignore_errors=True)


def recognizer(threads=None):
    sherpa = _sherpa()
    d = cvlang.model_dir()
    threads = threads or max(1, min(4, (os.cpu_count() or 2) // 2))
    return sherpa.OfflineRecognizer.from_transducer(
        encoder=str(d / "encoder.int8.onnx"), decoder=str(d / "decoder.int8.onnx"),
        joiner=str(d / "joiner.int8.onnx"), tokens=str(d / "tokens.txt"),
        num_threads=threads, model_type="nemo_transducer")


def hear(rec, samples):
    """What's said in these samples (floats from -1 to 1, at RATE)."""
    s = rec.create_stream()
    s.accept_waveform(RATE, samples)
    rec.decode_stream(s)
    return s.result.text.strip()


# ---------------------------------------------------------------------------
# what was heard, as words to type
# ---------------------------------------------------------------------------
# the full stop before it stays ("Thanks. New paragraph." -> "Thanks."), a comma doesn't
_NEW = re.compile(r"[\s,;:]*\bnew\s+(?:paragraph|line)\b[\s,.;:!?]*", re.I)


# "scratch that" / "delete that": the last thing they said is taken away (the owner, 2026-12-05: "lets add all
# of those"); SCRATCH stands for it among the pieces
_SCRATCH = re.compile(r"[\s,;:.]*\b(?:scratch|delete)\s+that\b[\s,.;:!?]*", re.I)
SCRATCH = "\x00scratch"


def pieces(text):
    """The words heard, with "new paragraph" / "new line" as "\n": ["Dear Ann,", "\n", "Thank you."]
    Punctuation said out loud ("open quote", "comma") becomes the mark itself (see punctuate), "scratch that"
    becomes SCRATCH, and their own words are spelled their way (set_words)."""
    out = []
    for j, chunk in enumerate(_SCRATCH.split(" " + text.strip() + " ")):
        if j:
            out.append(SCRATCH)
        parts = _NEW.split(" " + chunk.strip() + " ")
        for k, said in enumerate(parts):
            said = mine(punctuate(said))
            if said:
                out.append(said)
            if k < len(parts) - 1:
                out.append("\n")
    return out


# their own words: names and spellings it learns (the owner, 2026-12-05: names spelled their way, e.g. "Bennet"
# when it hears "Bennett"). The window sets them from its settings.
_MINE = []


def set_words(pairs):
    """pairs: [(what it writes, how they want it written)], e.g. [("Bennett", "Bennet")]."""
    global _MINE
    _MINE = []
    for heard, write in pairs or ():
        heard, write = str(heard).strip(), str(write).strip()
        if heard and write and heard != write:
            rx = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, heard.split())) + r"(?!\w)", re.I)
            _MINE.append((rx, write))


def mine(said):
    """Their own spellings in what was heard. A word that starts a sentence keeps its capital."""
    def put(m, write):
        return write[:1].upper() + write[1:] if m.group(0)[:1].isupper() and write[:1].islower() else write
    for rx, write in _MINE:
        said = rx.sub(lambda m, w=write: put(m, w), said)
    return said


# Punctuation said out loud. The speech model writes its own commas and full stops around the words
# ("Bennet, comma, close quote."), so those go with them. _UP = a capital letter comes next.
# (the owner, 2026-12-05: "It's not doing the quotation marks" / "it missed some puctuation")
_UP = "\x02"
_SAID_MARKS = [
    # (the words, the model's marks taken from just before them, what goes in their place)
    (r"(?:open|begin|start)\s+(?:the\s+)?(?:quotes?|quotation(?:\s+marks?)?)|quote(?=.*\bunquote\b)", r"\s",
     " “" + _UP),
    (r"(?:close|end)\s+(?:the\s+|of\s+)?(?:quotes?|quotation(?:\s+marks?)?)|unquote", r"[\s,;:]", "” "),
    (r"open\s+(?:brackets?|parenthes[ie]s)", r"\s", " ("),
    (r"close\s+(?:brackets?|parenthes[ie]s)", r"[\s,;:]", ") "),
    (r"question\s+mark", r"[\s,.;:?!]", "? " + _UP),
    (r"exclamation\s+(?:mark|point)", r"[\s,.;:?!]", "! " + _UP),
    (r"full\s+stop|period", r"[\s,.;:?!]", ". " + _UP),
    (r"semi\s*-?\s*colon", r"[\s,.;:]", "; "),
    (r"colon", r"[\s,.;:]", ": "),
    (r"comma", r"[\s,.;:]", ", "),
    (r"dot\s+dot\s+dot|ellipsis", r"[\s,.;:]", "… "),
]
_SAID = re.compile("|".join(r"(?P<m%d>%s*\b(?:%s)\b[\s,.;:]*)" % (k, before, words)
                            for k, (words, before, _) in enumerate(_SAID_MARKS)), re.I)
_A_WORD = re.compile(r"\b(?:a|an|the|each|every|my|your|his|her|our|their)\s*\Z", re.I)
_TIGHT = ",.;:?!…”)"             # marks that go straight after the word before them
_OPENS = "“("                     # marks that go straight before the word after them


def _capital(s):
    return re.sub(r"^([^\w]*)(\w)", lambda m: m.group(1) + m.group(2).upper(), s, count=1)


def punctuate(said):
    """'Open quote, my dear Mr. Bennet, comma, close quote, his lady said.'
    -> '“My dear Mr. Bennet,” his lady said.'"""
    def mark(m):
        k = int(m.lastgroup[1:])
        if k > 3 and (_A_WORD.search(m.string, 0, m.start() + 1) or re.match(r"\s*of\b", m.string[m.end() - 1:])):
            return m.group(0)                    # "a period of time", "the comma": the word itself
        if k == 1:                               # "...he had not, close quote." -> "...he had not.”"
            stop = re.search(r"[.?!]", m.group(0)[m.group(0).lower().rfind("quot"):])
            here = m.string[:m.start()].rstrip(" ,;:")
            if stop and here[-1:] not in ".?!":
                return stop.group(0) + "” "
        return _SAID_MARKS[k][2]
    s = _SAID.sub(mark, " " + said.strip() + " ")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(_UP + r"(?=\s*[%s])" % re.escape(_TIGHT), "", s)     # "?” he said": no capital
    s = re.sub(r" ([%s])" % re.escape(_TIGHT), r"\1", s)              # "word ," -> "word,"
    s = re.sub(r"([%s]) " % re.escape(_OPENS), r"\1", s)              # "“ word" -> "“word"
    s = re.sub(_UP + r"([^\w]*)(\w)", lambda m: m.group(1) + m.group(2).upper(), s)
    return s.replace(_UP, "").strip()


def join(before, said):
    """What to type after `before` (that paragraph's words up to the cursor): a space unless a mark goes
    straight on, and a capital letter at the start of a sentence, even when a pause came between."""
    b = before.rstrip()
    if not b or b[-1] in ".?!“(" or b.endswith(".”"):
        said = _capital(said)
    gap = "" if not before or before[-1].isspace() or said[:1] in _TIGHT or b[-1:] in _OPENS else " "
    return gap + said


# ---------------------------------------------------------------------------
# the microphone (Windows' own waveIn functions)
# ---------------------------------------------------------------------------
class _Format(ctypes.Structure):
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort), ("nSamplesPerSec", ctypes.c_ulong),
                ("nAvgBytesPerSec", ctypes.c_ulong), ("nBlockAlign", ctypes.c_ushort),
                ("wBitsPerSample", ctypes.c_ushort), ("cbSize", ctypes.c_ushort)]


class _Header(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_ulong), ("dwBytesRecorded", ctypes.c_ulong),
                ("dwUser", ctypes.c_size_t), ("dwFlags", ctypes.c_ulong), ("dwLoops", ctypes.c_ulong),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


_DONE = 0x1
_MAPPER = 0xFFFFFFFF            # whichever microphone Windows uses


def _winmm():
    w = ctypes.WinDLL("winmm")
    h, p, u = ctypes.c_void_p, ctypes.POINTER(_Header), ctypes.c_uint
    w.waveInGetNumDevs.restype = u
    w.waveInOpen.argtypes = [ctypes.POINTER(h), u, ctypes.POINTER(_Format), ctypes.c_size_t, ctypes.c_size_t,
                             ctypes.c_ulong]
    for name, args in (("waveInPrepareHeader", [h, p, u]), ("waveInUnprepareHeader", [h, p, u]),
                       ("waveInAddBuffer", [h, p, u]), ("waveInStart", [h]), ("waveInStop", [h]),
                       ("waveInReset", [h]), ("waveInClose", [h])):
        getattr(w, name).argtypes = args
        getattr(w, name).restype = u
    w.waveInOpen.restype = u
    return w


def microphones():
    """How many microphones Windows has (0: none)."""
    try:
        return int(_winmm().waveInGetNumDevs())
    except (OSError, AttributeError):
        return 0


class Microphone:
    """Sound from the microphone, a PIECE at a time, as bytes (16-bit, one channel, RATE a second)."""

    def __init__(self, many=10):
        self.w = _winmm()
        if not self.w.waveInGetNumDevs():
            raise HandError(NO_MIC)
        fmt = _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
        self.h = ctypes.c_void_p()
        if self.w.waveInOpen(ctypes.byref(self.h), _MAPPER, ctypes.byref(fmt), 0, 0, 0):
            raise HandError(MIC_BLOCKED)
        size = int(RATE * PIECE) * 2
        self.bufs = [ctypes.create_string_buffer(size) for _ in range(many)]
        self.heads = [_Header(ctypes.cast(b, ctypes.c_void_p), size, 0, 0, 0, 0, None, 0) for b in self.bufs]
        self.next = 0
        n = ctypes.sizeof(_Header)
        for hd in self.heads:
            if self.w.waveInPrepareHeader(self.h, ctypes.byref(hd), n) or self.w.waveInAddBuffer(self.h, ctypes.byref(hd), n):
                self.close()
                raise HandError(MIC_BLOCKED)
        if self.w.waveInStart(self.h):
            self.close()
            raise HandError(MIC_BLOCKED)

    def read(self, wait=1.0):
        """The next piece, or None if none came in `wait` seconds."""
        hd = self.heads[self.next]
        end = time.monotonic() + wait
        while not hd.dwFlags & _DONE:
            if time.monotonic() > end:
                return None
            time.sleep(0.01)
        got = ctypes.string_at(hd.lpData, hd.dwBytesRecorded)
        hd.dwFlags &= ~_DONE
        hd.dwBytesRecorded = 0
        self.w.waveInAddBuffer(self.h, ctypes.byref(hd), ctypes.sizeof(_Header))
        self.next = (self.next + 1) % len(self.heads)
        return got

    def close(self):
        if not self.h:
            return
        self.w.waveInStop(self.h)
        self.w.waveInReset(self.h)
        for hd in self.heads:
            self.w.waveInUnprepareHeader(self.h, ctypes.byref(hd), ctypes.sizeof(_Header))
        self.w.waveInClose(self.h)
        self.h = None


# ---------------------------------------------------------------------------
# listening: cut where they pause, hear each piece, send its words
# ---------------------------------------------------------------------------
QUIET_END = 0.7                 # a pause this long ends a piece
LONGEST = 20.0                  # a piece is heard after this long anyway
BEFORE = 0.3                    # sound kept from before the speaking started (its first letter)
SENSITIVITY = 0.5               # the slider's middle: what 1.10.0 had
LEVEL_TOP = 3000.0              # the loudness that fills the level bar


def needed(floor, sensitivity=SENSITIVITY):
    """How loud a piece must be to count as speech, over the room's own noise (floor). More sensitive: quieter
    speech counts, and so does more of the room's noise (the owner, 2026-12-05: "a microphone sensitvity slider").
    At 0.5: 3 times the noise, and at least 250 (of 32768)."""
    s = min(1.0, max(0.0, float(sensitivity)))
    return max(floor * (4.5 - 3.0 * s), 250.0 * 4.0 ** (1.0 - 2.0 * s))


def louder(samples):
    """A quiet microphone's speech made louder for the model (never more than 8 times, never clipped)."""
    import numpy as np
    top = float(np.max(np.abs(samples))) if len(samples) else 0.0
    return samples * min(8.0, 0.5 / top) if 0.0 < top < 0.25 else samples


SPOKE = 3                       # pieces loud enough to be speech, for it to be heard (0.3 s)
LOUDEST = 32768.0
DRAFT_EVERY = 0.5               # while they're still talking, what they've said so far is heard this often


class Listener:
    """Listens until stop(). say(kind, value) is called from its threads with:
    "ready" (listening now), "level" (0-1, how loud), "words" (a list from pieces()), "draft" (the words so far
    while they're still talking, a list from pieces(), shown until "words" comes; [] = none), "silent" (no sound at all
    from the microphone for a few seconds), "trouble" ((words for them, details for the error file or "")),
    "stopped". pause(True / False): Pause and Resume (the owner, 2026-12-05: "maybe a pause button too"). While paused
    nothing is heard, and its own microphone is closed (Windows shows it isn't in use); the listening model stays
    loaded, so Resume carries on at once. What was being said when Pause was pressed is still typed.
    mic: something with read()/close() (a Microphone, unless a test gives another). sensitivity: 0 to 1 (see
    needed()); it can be changed while it listens. "level" is (how loud, where speech starts), each 0 to 1."""

    def __init__(self, say, mic=None, rec=None, sensitivity=SENSITIVITY, drafts=True):
        self.say, self.mic, self.rec, self.sensitivity, self.drafts = say, mic, rec, sensitivity, drafts
        self.quit, self.paused, self.busy = threading.Event(), threading.Event(), threading.Event()
        self.todo = queue.Queue()
        threading.Thread(target=self._listen, daemon=True, name="talking: listen").start()

    def stop(self):
        self.quit.set()

    def pause(self, on=True):
        (self.paused.set if on else self.paused.clear)()

    def _listen(self):
        import numpy as np
        hearing = None
        try:
            if self.rec is None:
                self.say("level", (0.0, 0.0))
                self.rec = recognizer()
            if self.quit.is_set():          # stopped while it was getting ready: the microphone isn't opened
                return
            own = self.mic is None          # opened here, so closed while paused and opened again after
            if own and not self.paused.is_set():
                self.mic = Microphone()
            hearing = threading.Thread(target=self._hear, daemon=True, name="talking: hear")
            hearing.start()
            self.say("ready", None)
            floor, talking, quiet, kept, piece, silent_for, spoke = None, False, 0.0, [], [], 0.0, 0
            keep = max(1, round(BEFORE / PIECE))
            while not self.quit.is_set():
                if self.paused.is_set():
                    if talking:
                        self._done(piece, spoke)                    # what they were saying when they paused
                    talking, kept, piece, spoke, silent_for = False, [], [], 0, 0.0
                    if own and self.mic is not None:
                        self.mic.close()
                        self.mic = None
                    elif not own and self.mic.read() is None and getattr(self.mic, "finished", False):
                        break                           # a test's stand-in, played on while paused
                    if own:
                        time.sleep(0.05)
                    continue
                if self.mic is None:                    # Resume
                    self.mic = Microphone()
                    self.say("ready", None)
                raw = self.mic.read()
                if raw is None:
                    if self.mic is not None and getattr(self.mic, "finished", False):
                        break
                    continue
                x = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
                if not len(x):
                    continue
                loud = float(np.sqrt(np.mean(x * x)))
                silent_for = silent_for + PIECE if loud < 1.0 else 0.0
                if silent_for >= 4.0 and silent_for - PIECE < 4.0:
                    self.say("silent", None)
                floor = loud if floor is None else floor
                if not talking:
                    floor = min(loud, 0.9 * floor + 0.1 * loud) if loud < floor * 2.5 else floor
                need = needed(floor, self.sensitivity)
                speaking = loud > need
                self.say("level", (min(1.0, loud / LEVEL_TOP), min(1.0, need / LEVEL_TOP)))
                if not talking:
                    kept = (kept + [x])[-keep:]
                    if speaking:
                        talking, quiet, piece, spoke, drafted = True, 0.0, list(kept), 1, 0
                    continue
                piece.append(x)
                spoke += speaking
                quiet = 0.0 if speaking else quiet + PIECE
                if quiet >= QUIET_END or len(piece) * PIECE >= LONGEST:
                    self._done(piece, spoke)
                    talking, kept, piece = False, [], []
                elif (self.drafts and spoke >= SPOKE and speaking and not self.busy.is_set()
                      and (len(piece) - drafted) * PIECE >= DRAFT_EVERY):
                    # the words so far, shown in grey at once (the owner, 2026-12-05: "is there any way to
                    # shorten the delay from speaking to the words being written?"); one at a time, so a slow
                    # computer only shows them less often
                    self.busy.set()
                    drafted = len(piece)
                    self.todo.put(("draft", np.concatenate(piece) / LOUDEST))
            if talking:
                self._done(piece, spoke)                                # what they were saying when they stopped
        except HandError as ex:
            self.say("trouble", (str(ex), ""))
        except Exception:
            import traceback
            self.say("trouble", ("Couldn't listen. Close Transcribe, open it again and try again.",
                                 traceback.format_exc()))
        finally:
            if self.mic is not None:
                try:
                    self.mic.close()
                except Exception:
                    pass
            self.todo.put(None)
            if hearing is not None:
                hearing.join(timeout=30)
            self.say("stopped", None)

    def _done(self, piece, spoke):
        """A piece has ended: heard, unless it was a cough, a click or a knock (its grey words go)."""
        import numpy as np
        if spoke >= SPOKE:
            self.todo.put(("words", np.concatenate(piece) / LOUDEST))
        elif self.drafts:
            self.todo.put(("draft", None))

    def _hear(self):
        while True:
            job = self.todo.get()
            if job is None:
                return
            kind, samples = job
            try:
                if kind == "draft":
                    if not self.todo.empty():       # the piece has ended, or more has come: this is out of date
                        continue
                    said = hear(self.rec, louder(samples)) if samples is not None else ""
                    if self.todo.empty():
                        self.say("draft", pieces(said) if said else [])
                    continue
                said = hear(self.rec, louder(samples))
            except Exception:
                continue
            finally:
                if kind == "draft":
                    self.busy.clear()
            if said:
                self.say("words", pieces(said))
            elif self.drafts:
                self.say("draft", [])


# ---------------------------------------------------------------------------
# a page of Transcribe's, spoken instead of read from a picture
# ---------------------------------------------------------------------------
class TalkPage(Page):
    """What was said, typeset (a "doc" page). It has no picture, as a page from the web hasn't (`web`), and it's
    kept as it changes, under when it was started (`stamp`), so the last one can be opened again."""
    joins = False
    web = True
    spoken = True
    link = ""

    def __init__(self, stamp=""):
        self.stamp = stamp or time.strftime("%Y-%m-%d %H.%M.%S")
        super().__init__("What you said", 0, 1, "")
        self.kind, self.read = "doc", True

    @property
    def label(self):
        return "What you said"

    def picture(self, closer=False):
        raise HandError("This page was spoken, so it has no picture.")

    def _key(self):
        return hashlib.sha1(f"talk|{self.stamp}".encode("utf8")).hexdigest()

    def load(self):
        try:
            d = json.loads((KEPT / (self._key() + ".json")).read_text("utf8"))
            self.text, self.note = str(d["text"]), str(d["note"])
            self._checks_from(d)
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def _to_keep(self):
        return {"text": self.text, "note": self.note, "turn": 0, "stamp": self.stamp, **self._checks()}

    def name(self):
        """For the saved file: its first words, in letters Windows allows."""
        first = next((w for _, w in documents.parse(self.text) if documents.plain(w).strip()), "")
        first = " ".join("".join(" " if c in '<>:"/\\|?*' or ord(c) < 32 else c
                                 for c in documents.plain(first)).split()[:8])
        return first[:60].strip(" .,;:!?") or "What I said"


def last(stamp):
    """The page started at `stamp`, if it's still kept and has words on it (or None)."""
    if not stamp:
        return None
    page = TalkPage(stamp)
    return page if page.load() and page.words().strip() else None
