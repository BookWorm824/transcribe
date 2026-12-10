# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: more for the talking page (1.11.0; the owner, 2026-12-05: "lets add all of those").

- Read aloud: the page read out in Windows' own voice, so it can be checked by ear (Reader).
- A recording to text: a voice memo or any sound file, heard by the same listening model as the microphone. It's
  played into talking.Listener as if it were being said now, so it's cut at the same pauses (heard_recording).
- Tidy up: the AI on this PC puts quote marks round what people say and fixes punctuation and capitals. It may
  never change a word: any paragraph whose words would change is left as it was (tidy).

Nothing here talks to the window, and nothing is sent anywhere."""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

import json

import documents
import talking
from handwriting import HandError, Stopped

_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}       # no black window


# ---------------------------------------------------------------------------
# read aloud
# ---------------------------------------------------------------------------
# $args: the words' file, how fast (-10 to 10), and a sound file to write instead of the speakers (tests)
_SPEAK = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$w = [IO.File]::ReadAllText($args[0], [Text.Encoding]::UTF8); $s.Rate = [int]$args[1]; "
          "if ($args.Count -gt 2) { $s.SetOutputToWaveFile($args[2]) } else { $s.SetOutputToDefaultAudioDevice() }; "
          "$s.Speak($w); $s.Dispose()")


def speakable(lines):
    """The words of these lines as they'd be read out: no bold or italic marks, tables row by row, no pictures."""
    out = []
    for style, text in lines:
        if style == "pic":
            continue
        words = documents.plain(text).replace("\t", ", ").strip()
        if words:
            out.append(words)
    return "\n".join(out)


def _powershell():
    p = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(p) if p.exists() else "powershell"


class Reader:
    """Reads words out in Windows' own voice, in a small program of its own: Stop is at once, and nothing waits
    for it. to_file: write a sound file instead of using the speakers (the tests)."""

    def __init__(self, words, to_file=None, rate=0):
        fd, self.words = tempfile.mkstemp(prefix="transcribe-read-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(words)
        cmd = [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
               "& {" + _SPEAK + "}", self.words, str(int(rate))] + ([str(to_file)] if to_file else [])
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, **_NOWIN)

    def reading(self):
        if self.proc.poll() is None:
            return True
        self._tidy()
        return False

    def stop(self):
        if self.proc.poll() is None:
            try:
                self.proc.kill()
                self.proc.wait(5)
            except (OSError, subprocess.SubprocessError):
                pass
        self._tidy()

    def _tidy(self):
        try:
            os.unlink(self.words)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# a recording to text
# ---------------------------------------------------------------------------
SOUNDS = (".wav", ".mp3", ".m4a", ".aac", ".wma", ".ogg", ".opus", ".flac", ".mp4", ".m4v", ".mov", ".webm",
          ".amr", ".3gp", ".mkv", ".avi")
FFMPEG_ADDON, FFMPEG_MB = "imageio-ffmpeg", 30
NO_SOUND = "That file has no sound Transcribe can hear. Try another recording."
CANT_OPEN = "Transcribe couldn't open that recording. It may be damaged, or a kind it can't play."
NOTHING_SAID = "No talking was heard in that recording."


def ffmpeg():
    """A program that can open any kind of recording: CleanListen's or CleanView's, else the add-on, else None."""
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for p in (local / "Transcribe" / "bin" / "ffmpeg.exe", local / "CleanListen" / "app" / "bin" / "ffmpeg.exe",
              local / "CleanView" / "app" / "bin" / "ffmpeg.exe"):
        if p.exists():
            return str(p)
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _plain_wav(path):
    """A WAV file Python can read itself (16-bit), as numbers at 16,000 a second on one channel; else None."""
    import numpy as np
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2 or w.getcomptype() != "NONE":
                return None
            rate, ch = w.getframerate(), w.getnchannels()
            x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
    except (wave.Error, EOFError, OSError):
        return None
    if ch > 1:
        x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
    if rate != talking.RATE and len(x):
        n = int(len(x) * talking.RATE / rate)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return x.astype(np.float32)


def needs_addon(path):
    """True when this recording can only be opened with the add-on, and it isn't here yet."""
    return _plain_wav(path) is None and ffmpeg() is None


def get_addon(progress=lambda f, m: None):
    progress(0.02, f"Getting the add-on that opens recordings (one time, about {FFMPEG_MB} MB)…")
    try:
        r = subprocess.run([talking._pip_python(), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                            "--no-input", FFMPEG_ADDON], capture_output=True, text=True, timeout=900, **_NOWIN)
        ok = r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    import importlib
    importlib.invalidate_caches()
    if not ok or ffmpeg() is None:
        raise HandError("Transcribe couldn't get the add-on that opens recordings. Check the internet "
                        "connection and try again.")


def decode(path, stop=lambda: False):
    """The recording's sound as numbers at 16,000 a second on one channel (float, like the microphone's)."""
    import numpy as np
    x = _plain_wav(path)
    if x is None:
        exe = ffmpeg()
        if exe is None:
            raise HandError(CANT_OPEN)
        cmd = [exe, "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(talking.RATE),
               "-f", "s16le", "-"]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_NOWIN)
        except OSError:
            raise HandError(CANT_OPEN) from None
        got = []
        while True:
            if stop():
                proc.kill()
                raise Stopped()
            part = proc.stdout.read(1 << 20)
            if not part:
                break
            got.append(part)
        proc.wait()
        raw = b"".join(got)
        x = np.frombuffer(raw[: len(raw) // 2 * 2], dtype=np.int16).astype(np.float32)
        if proc.returncode and not len(x):
            raise HandError(CANT_OPEN)
    if not len(x) or float(np.max(np.abs(x))) < 1.0:
        raise HandError(NO_SOUND)
    top = float(np.percentile(np.abs(x), 99.9))
    if 0 < top < 12000:                                 # a quiet recording made louder, as the slider would
        x = np.clip(x * min(20.0, 12000 / top), -32767, 32767)
    return x


class _Played:
    """A recording played into the Listener as fast as it can hear it (it waits while pieces are waiting)."""
    finished = False

    def __init__(self, x):
        import numpy as np
        self.x = np.asarray(x, dtype=np.int16)
        self.at, self.listener = 0, None

    def read(self, wait=1.0):
        import time
        while self.listener is not None and self.listener.todo.qsize() > 1 and not self.listener.quit.is_set():
            time.sleep(0.02)
        if self.at >= len(self.x):
            self.finished = True
            return None
        piece = self.x[self.at:self.at + int(talking.RATE * talking.PIECE)]
        self.at += len(piece)
        return piece.tobytes()

    def close(self):
        pass


def heard_recording(path, progress=lambda f, m: None, stop=lambda: False, rec=None):
    """What's said in the recording, as a list of talking.pieces() lists, in order. progress(fraction, words)."""
    progress(0.01, "Opening the recording…")
    x = decode(path, stop)
    seconds = len(x) / talking.RATE
    progress(0.03, "Getting ready to listen…")
    rec = rec or talking.recognizer()
    if stop():
        raise Stopped()
    out, trouble, done = [], [], threading.Event()

    def say(kind, value):
        if kind == "words":
            out.append(value)
        elif kind == "trouble":
            trouble.append(value)
        elif kind == "stopped":
            done.set()
    played = _Played(x)
    lis = talking.Listener(say, mic=played, rec=rec, drafts=False)
    played.listener = lis
    while not done.wait(0.25):
        if stop():
            lis.stop()
            done.wait(30)
            raise Stopped()
        f = played.at / max(1, len(x))
        progress(0.03 + 0.97 * f, f"Listening to the recording · {_clock(f * seconds)} of {_clock(seconds)}")
    progress(1.0, f"Listening to the recording · {_clock(seconds)} of {_clock(seconds)}")
    if trouble and not out:
        raise HandError(trouble[0][0])
    if not out:
        raise HandError(NOTHING_SAID)
    return out


def _clock(s):
    s = int(round(s))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


# ---------------------------------------------------------------------------
# tidy up (the AI on this PC)
# ---------------------------------------------------------------------------
NOT_READY = ("Tidy up uses the AI Transcribe reads pages with, and it isn't set up on this PC yet. Read any page "
             "once (Text and handwriting on the first page) to set it up, then try again.")
TIDY_PROMPT = """These paragraphs were spoken aloud and typed by speech recognition. Fix only their punctuation and \
capital letters:
- Put quotation marks \u201c and \u201d around the words a person in the text says out loud (their speech), with a \
comma, full stop, question mark or exclamation mark that ends the speech inside the closing mark, as books do.
- Add or fix full stops, commas, question marks, exclamation marks and capital letters where they are wrong or missing.
Never add, remove, change, correct or reorder any word. Keep each paragraph separate, in the same order and in its \
own language. If a paragraph needs nothing, give it back exactly as it is.
Answer with JSON: {"paragraphs": [the paragraphs, one string each, as many as you were given]}.

Paragraphs:
"""
SCHEMA = {"type": "object", "properties": {"paragraphs": {"type": "array", "items": {"type": "string"}}},
          "required": ["paragraphs"]}
TIDY_ROWS = documents.ROWS + ("pic",)


def words_in(text):
    """Only the words, to check nothing but punctuation and capitals changed."""
    return re.findall(r"[^\W_]+(?:['\u2019][^\W_]+)*", text.lower().replace("\u2019", "'"))


def curly(text):
    """Straight double quotes as the curly ones a book would have."""
    out = []
    for k, ch in enumerate(text):
        if ch == '"':
            before = text[k - 1] if k else " "
            ch = "\u201c" if before.isspace() or before in "([{\u2014-" else "\u201d"
        out.append(ch)
    return "".join(out)


TIDY_ROOM, TIDY_MOST = 6144, 1500      # as the pages' reading mostly asks, so the AI isn't loaded again for it


def tidy_ai():
    """The AI on this PC that tidies up -> a function that asks it, or None when there's none yet.
    The cleaning apps' small text AI when it's here (as Tidy up always used); otherwise the AI Transcribe
    reads pages with. Until 1.12.6 only the first was looked for, and Transcribe never downloads that one: on
    a PC without CleanListen or CleanView, Tidy up said to "read any page once" and that never helped
    (found 2026-12-10)."""
    import cleanview_ai as ai
    import handwriting as hand
    if not ai.start_ollama():
        return None
    if ai.model_ready():
        return lambda prompt: ai.chat(prompt, schema=SCHEMA, timeout=300)
    try:
        if hand.MODEL not in hand._models():
            return None
    except (OSError, ValueError):
        return None

    def ask(prompt):
        said, _ = hand.ask_ai(prompt, None, SCHEMA, TIDY_ROOM, TIDY_MOST)
        found = re.search(r"\{.*\}", said, re.S)
        if not found:
            raise ValueError("no JSON in reply")
        return json.loads(found.group(0))
    return ask


def tidy(lines, ask=None, progress=lambda f, m: None, stop=lambda: False, most=1800):
    """lines with their punctuation tidied -> (new lines, how many paragraphs changed). Bold or italic lines,
    tables and pictures are left alone, and so is any paragraph whose words the AI changed."""
    if ask is None:
        ask = tidy_ai()
        if ask is None:
            raise HandError(NOT_READY)
    todo = [k for k, (style, text) in enumerate(lines)
            if style not in TIDY_ROWS and text == documents.plain(text) and words_in(text)]
    groups, now = [], []
    for k in todo:
        if now and (sum(len(lines[j][1]) for j in now) + len(lines[k][1]) > most or len(now) >= 12):
            groups.append(now)
            now = []
        now.append(k)
    if now:
        groups.append(now)
    new, changed = list(lines), 0
    for g, group in enumerate(groups):
        if stop():
            raise Stopped()
        progress(g / max(1, len(groups)), f"Tidying up · part {g + 1} of {len(groups)}")
        prompt = TIDY_PROMPT + "\n".join(f"{n + 1}. {lines[k][1]}" for n, k in enumerate(group))
        try:
            got = ask(prompt).get("paragraphs")
        except Exception:
            continue
        if not isinstance(got, list) or len(got) != len(group):
            continue
        for k, text in zip(group, got):
            if not isinstance(text, str):
                continue
            text = curly(re.sub(r"^\s*\d+\.\s+", "", text).strip()) if not re.match(r"^\d+\.", lines[k][1]) else \
                curly(text.strip())
            if text != lines[k][1] and words_in(text) == words_in(lines[k][1]):
                new[k] = (lines[k][0], text)
                changed += 1
    progress(1.0, "Tidied up")
    return new, changed
