# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: reads pages, printed and handwritten (cursive too), from photos, scans and PDFs, with the
AI on this PC (Qwen, through Ollama). Nothing leaves the computer.

What each page gave is kept in APP_DATA/handwriting/<page>.json, with the person's own corrections,
so Cancel, closing the window or choosing the same page again never loses or repeats the work.
The pictures are never changed."""
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
from pathlib import Path

import cleanview_ai as ai
import documents
import grids
import layouts
import rerun

APP_DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Transcribe"
KEPT = APP_DATA / "handwriting"
# Tried on 2026-11-29 on four made-up cursive pages (script fonts, not real handwriting): 0.1% of
# letters wrong. To try another one, set TRANSCRIBE_MODEL: a page is read again when it isn't one of
# the two below (_key).
BIG_AI, SMALL_AI = "qwen3-vl:8b-instruct", "qwen3-vl:4b-instruct"
# GB on the graphics card (with the room a page uses) and GB to download
AI_SIZES = {BIG_AI: (6.2, 6.2), SMALL_AI: (4.0, 3.3)}
# The big one only where all of it fits on the card: an 8 GB card. On the owner's table pages
# (2026-12-10, an RTX 5070 laptop card) the big one read 97.3% of the numbers right in 342 s and the
# small one 96.9% in 246 s, with a few more row names to check. On a 6 GB card (a GTX 1660 Ti) the big
# one ran half on the processor: about 27 minutes a big page. With no card the small one is faster
# too (a big page on the processor alone: 564 s, the big one 1008 s) and as right.
BIG_CARD_MB = 7500


def _card_mb():
    """MB of memory on this PC's biggest NVIDIA graphics card, or 0 (another make, or no card)."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10,
                           **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        return max(int(x) for x in r.stdout.split()) if r.returncode == 0 else 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def pick_model():
    """The AI for this PC: TRANSCRIBE_MODEL if set, else the big one where it fits on the card."""
    return os.environ.get("TRANSCRIBE_MODEL") or (BIG_AI if _card_mb() >= BIG_CARD_MB else SMALL_AI)


MODEL = pick_model()
MODEL_GB, DOWNLOAD_GB = AI_SIZES.get(MODEL, (6.2, 6.2))


def key_model():
    """The AI name pages are kept under. Either of the two keeps them under the big one's name, so a
    page read on one PC (or before 1.12.0) and corrected is found, not read again, whichever reads."""
    return BIG_AI if MODEL in AI_SIZES else MODEL
LONG_SIDE = 2200        # pictures are shrunk to this: small writing stays clear and it fits the AI
MAX_PIXELS = 3_600_000
NUM_CTX, NUM_PREDICT = 8192, 3000
PICTURES = (".jpg", ".jpeg", ".jfif", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".heif")
UNSURE = "[?]"
# What pages of plain text are kept under (KEPT_AS), so it must never change. It's what was asked
# before 1.6.0, when printed words were often left out; PROMPTS has what's asked now.
PROMPT = ("Transcribe the handwriting in this picture into plain text, exactly as written. Copy every word, "
          "number and mark in order, line by line, one line of text for each written line. Keep the "
          "writer's own spelling, capitals, punctuation and short forms, even when they are wrong. "
          "Don't add, explain, translate or finish anything. Where you can't read a word, write [?]. "
          "If there is no writing, reply only: [blank]. Reply with the text alone.")
BLANK = "No writing was found on this page."
CHECK_END = "The AI may have repeated itself or stopped early here. Check this page against the picture."
# What a page is read as. KEPT_AS finds what was read and corrected before (Page._key): changing any of
# these words would hide everyone's corrections. PROMPTS is what the AI is asked, and can change.
KINDS = ("doc", "text", "recipe", "table")
BY = "lines"            # printed tables read by their lines (1.8.0, grids.py): see unread
KEPT_AS = {"text": PROMPT, "recipe": layouts.RECIPE_PROMPT, "table": layouts.TABLE_PROMPT, "doc": "typeset, 1.6.0"}


def _now_asks(kept, *pairs):
    for old, new in pairs:
        assert kept.count(old) == 1, old
        kept = kept.replace(old, new)
    return kept


PROMPTS = {
    "doc": documents.PROMPT,
    "text": _now_asks(PROMPT, ("Transcribe the handwriting in this picture into",
                               "Transcribe all the text in this picture, printed and handwritten, into"),
                      ("one line of text for each written line", "one line of text for each line on the page"),
                      ("If there is no writing,", "If there is no text,")),
    # Not changed: it reads printed recipes too. Saying so (tried 2026-11-30) made the AI shorten a recipe
    # written as sentences: "Take 4 potatoes ... and fry the pork brown." became "Fry the pork brown."
    "recipe": layouts.RECIPE_PROMPT,
    "table": _now_asks(layouts.TABLE_PROMPT, ("with a handwritten table or list in columns",
                                              "with a table or list in columns, printed or handwritten"))}
FORMS = {"doc": documents.FORM, "recipe": layouts.RECIPE_FORM, "table": layouts.TABLE_FORM}
ROOM = {"doc": (10240, 5500), "text": (NUM_CTX, NUM_PREDICT), "recipe": (NUM_CTX, NUM_PREDICT), "table": (10240, 5000)}
CHECK_LIST = ("Some ingredients may be only in the steps. Check the Ingredients list against the "
              "picture.")
NONE_FOUND = {"doc": "No words were found on this page.", "text": BLANK, "recipe": "No recipe was found on this page.",
              "table": "No table was found on this page."}
FAILED = "This page couldn't be read. Press “Check again”."
OLD_FAILED = "This page couldn't be read. Press “Read this page again”."
EMPTY = (*NONE_FOUND.values(), FAILED, OLD_FAILED)       # notes that go once there are words
_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}


class HandError(Exception):
    """Something to tell the person, in plain words."""


class Stuck(HandError):
    """The AI couldn't do what it was asked (it may manage a smaller piece)."""


class Stopped(Exception):
    pass


# ---------------------------------------------------------------------------
# pages: every picture, every page of a PDF, every sheet of a scanned TIFF
# ---------------------------------------------------------------------------
def can_read(path):
    return str(path).lower().endswith(PICTURES + (".pdf",))


def _heic_to_png(path):
    """An iPhone photo (HEIC), opened by Windows (it needs Windows' own HEIF add-on). -> PNG bytes."""
    if os.name != "nt":
        raise HandError(f"{Path(path).name} is an iPhone photo (HEIC). Save it as a JPG and choose that.")
    fd, out = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    script = ("$ErrorActionPreference='Stop'; Add-Type -AssemblyName PresentationCore; "
              "$s=[IO.File]::OpenRead($env:TR_IN); try { "
              "$d=[Windows.Media.Imaging.BitmapDecoder]::Create($s,'PreservePixelFormat','OnLoad'); "
              "$e=New-Object Windows.Media.Imaging.PngBitmapEncoder; "
              "$e.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create([Windows.Media.Imaging.BitmapSource]"
              "$d.Frames[0])); $o=[IO.File]::Create($env:TR_OUT); try { $e.Save($o) } finally { $o.Close() } "
              "} finally { $s.Close() }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           env=dict(os.environ, TR_IN=str(path), TR_OUT=out), capture_output=True,
                           timeout=90, **_NOWIN)
        data = Path(out).read_bytes()
        if r.returncode or not data:
            raise OSError("not opened")
        return data
    except (OSError, subprocess.SubprocessError):
        raise HandError(f"Windows couldn't open {Path(path).name} (an iPhone photo). Save it as a JPG "
                        "and choose that.") from None
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


def _file_id(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Page:
    """One page to read. `turn`: how far the person turned the picture (0, 90, 180, 270, clockwise).
    `joins`: it may carry on from the page before. `web`: it's from a link, not a picture (webrecipe.py).
    `kind`: what it's read as. Plain text, recipes and typeset pages (documents.py) are `text`; a table
    is `table` (layouts.py).
    For reading again (rerun.py): `seen` is every line an AI has read here, `kept` the differences they've
    chosen between, `review` what the last check added or asks about, `runs` how many checks there have
    been, and `before` the page as it was before the last one, to put back."""

    joins, web = True, False
    spoken = False              # said into the microphone (talking.py): also `web`, as it has no picture

    def __init__(self, path, n, of, file_id):
        self.path, self.n, self.of, self.file_id = str(path), n, of, file_id
        self.text, self.note, self.turn, self.read = "", "", 0, False
        self.kind, self.table, self.older = "text", None, False     # older: kept before 1.6.0
        self.seen, self.kept, self.review, self.runs, self.before = [], [], {}, 0, None
        self.by = ""            # BY, when it was read that way

    @property
    def label(self):
        name = Path(self.path).name
        return f"{name}, page {self.n + 1}" if self.of > 1 else name

    def words(self):
        """What's on the page now, in one piece (is there anything? any [?] in it?)."""
        return (layouts.table_words(self.table) if self.kind == "table" else
                documents.words_of(self.text) if self.kind == "doc" else self.text)

    def picture(self, closer=False):
        """The page the right way up, as an RGB picture. closer: a PDF page twice as big, to zoom in on."""
        from PIL import Image, ImageOps
        try:
            if self.path.lower().endswith(".pdf"):
                im = _pdf_page(self.path, self.n, LONG_SIDE * (2 if closer else 1))
            else:
                src = (io.BytesIO(_heic_to_png(self.path))
                       if self.path.lower().endswith((".heic", ".heif")) else self.path)
                with Image.open(src) as opened:
                    if self.n:
                        opened.seek(self.n)
                    im = ImageOps.exif_transpose(opened)     # the way the camera was held
                    im.load()
        except HandError:
            raise
        except Exception:
            raise HandError(f"{Path(self.path).name} couldn't be opened. It may be damaged or moved.") from None
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:    # see-through: on white paper
            im = im.convert("RGBA")
            paper = Image.new("RGBA", im.size, "white")
            paper.alpha_composite(im)
            im = paper
        im = im.convert("RGB")
        return im.rotate(-self.turn, expand=True) if self.turn else im

    # what was read, and their corrections, kept for next time
    # (each kind apart, so trying a page as a table never loses its corrected writing)
    def _key(self):
        return hashlib.sha1("|".join((self.file_id, str(self.n), key_model(), KEPT_AS[self.kind])).encode()).hexdigest()

    def as_kind(self, kind):
        """This page to be read as another kind: what was kept for it, or nothing yet."""
        new = Page(self.path, self.n, self.of, self.file_id)
        new.kind = kind
        new.load()
        new.turn = self.turn
        return new

    # which kind each page was last shown as, for the kind that was picked on the start page
    def _kind_file(self):
        return KEPT / (hashlib.sha1(f"{self.file_id}|{self.n}|kind".encode()).hexdigest() + ".kind")

    def recall_kind(self, picked):
        self.kind = picked
        try:
            d = json.loads(self._kind_file().read_text("utf8"))
            if d["picked"] == picked and d["kind"] in KINDS:
                self.kind = d["kind"]
                return
        except (OSError, ValueError, KeyError, TypeError):
            d = {}
        if picked != "doc" or (KEPT / (self._key() + ".json")).exists():
            return
        # Before 1.6.0 pages were read as plain text unless they picked something else. Those come back
        # just as they were left: typesetting them without being asked would look as if every
        # correction had gone. "Typeset" above the page still does it.
        was = d["kind"] if "from" not in d and d.get("picked") == "text" and d.get("kind") in KINDS else "text"
        old = self.as_kind(was)
        if old.read and old.older and old.words().strip():
            self.kind = was
            self.remember_kind(picked)

    def remember_kind(self, picked):
        KEPT.mkdir(parents=True, exist_ok=True)
        self._kind_file().write_text(json.dumps({"picked": picked, "kind": self.kind, "from": "1.6.0"}),
                                     encoding="utf8")

    def load(self):
        try:
            d = json.loads((KEPT / (self._key() + ".json")).read_text("utf8"))
            table = layouts.clean_table(d["table"]) if self.kind == "table" else None
            self.text, self.note, self.turn = str(d["text"]), str(d["note"]), int(d["turn"]) % 360
            self.table, self.read, self.older, self.by = table, True, "from" not in d, str(d.get("by") or "")
            self._checks_from(d)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return self.read

    def save(self):
        if not self.read:
            return
        KEPT.mkdir(parents=True, exist_ok=True)
        f = KEPT / (self._key() + ".json")
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._to_keep(), ensure_ascii=False), encoding="utf8")
        os.replace(tmp, f)

    def _to_keep(self):
        d = {"text": self.text, "note": self.note, "turn": self.turn, "from": "1.6.0", **self._checks()}
        if self.kind == "table":
            d["table"] = self.table
        if self.by:
            d["by"] = self.by
        return d

    def _untouched(self):
        """Is this just what an AI read, with nothing changed, chosen or checked since?"""
        return bool(self.seen) and not (self.runs or self.kept or self.before) and \
            rerun.keys(self.lines()) == set(self.seen)

    def _checks(self):
        return {k: getattr(self, k) for k in ("seen", "kept", "review", "runs", "before") if getattr(self, k)}

    def _checks_from(self, d):
        """Pages kept before 1.6.0 don't have these; anything muddled is left out, never the words."""
        is_text = lambda x: isinstance(x, list) and all(isinstance(y, str) for y in x)      # noqa: E731
        self.seen = d["seen"] if is_text(d.get("seen")) else []
        self.kept = [list(x) for x in d.get("kept") or [] if is_text(x) and len(x) == 2] if isinstance(
            d.get("kept"), list) else []
        r = d.get("review") if isinstance(d.get("review"), dict) else {}
        differ = [x for x in r.get("differ") or [] if isinstance(x, dict) and all(
            isinstance(x.get(k), str) for k in ("mine", "new", "style"))] if isinstance(r.get("differ"), list) else []
        self.review = {"added": r["added"] if is_text(r.get("added")) else [], "differ": differ,
                       "lost": r["lost"] if is_text(r.get("lost")) else [],
                       "same": r["same"] if isinstance(r.get("same"), int) else 0} if r else {}
        self.runs = d["runs"] if isinstance(d.get("runs"), int) else 0
        b = d.get("before")
        self.before = b if isinstance(b, dict) and isinstance(b.get("text"), str) else None

    # reading again
    def as_it_is(self):
        """The page now, to put back if they don't like what a check did."""
        return json.loads(json.dumps({"text": self.text, "table": self.table, "note": self.note, "seen": self.seen,
                                      "kept": self.kept, "review": self.review, "runs": self.runs, "read": self.read}))

    def put_back(self):
        """Undo the last check (or starting over), or redo it: the two change places, so whatever was
        done to either is never lost. -> was there one?"""
        b, now = self.before, self.as_it_is()
        if not b:
            return False
        now["redo"] = not b.get("redo")
        self._checks_from(b)
        self.text, self.note, self.read = b["text"], str(b.get("note") or ""), True
        if self.kind == "table":
            self.table = layouts.clean_table(b["table"]) if isinstance(b.get("table"), dict) else None
        self.before = now
        return True

    def lines(self):
        """What's on the page as lines (rerun.py); not for recipes."""
        return (rerun.table_lines(self.table) if self.kind == "table" else
                documents.parse(self.text) if self.kind == "doc" else rerun.text_lines(self.text))

    def set_lines(self, lines):
        if self.kind == "table":
            self.table = rerun.lines_table(lines)
        elif self.kind == "doc":
            self.text = documents.dump(documents.clean(lines))
        else:
            self.text = "\n".join(t for _, t in lines)


def _pdf(path):
    import pdfbook
    try:
        return pdfbook._open(pdfbook.reader(), path)
    except pdfbook.ConvertError as ex:
        raise HandError(str(ex)) from None


def _pdf_page(path, n, long_side=LONG_SIDE):
    doc = _pdf(path)
    try:
        page = doc[n]
        try:
            w, h = page.get_size()
            return page.render(scale=long_side / max(w, h, 1)).to_pil().copy()
        finally:
            page.close()
    finally:
        doc.close()


def _natural(path):
    """"page2.jpg" before "page10.jpg"."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.split(r"(\d+)", Path(path).name)]


def pages_of(paths):
    """Every page in the chosen files, in page order."""
    from PIL import Image
    out = []
    for path in sorted((p for p in paths if can_read(p)), key=_natural):
        try:
            low, of = str(path).lower(), 1
            if low.endswith(".pdf"):
                doc = _pdf(path)
                of = len(doc)
                doc.close()
            elif low.endswith((".tif", ".tiff")):
                with Image.open(path) as im:
                    of = getattr(im, "n_frames", 1)
            fid = _file_id(path)
        except HandError:
            raise
        except Exception:
            raise HandError(f"{Path(path).name} couldn't be opened. It may be damaged or moved.") from None
        out += [Page(path, n, of, fid) for n in range(of)]
    if not out:
        raise HandError("Choose photos, scans or a PDF of the handwritten pages.")
    return out


# ---------------------------------------------------------------------------
# the AI on this PC
# ---------------------------------------------------------------------------
def _models():
    with ai._api("/api/tags", timeout=10) as r:
        return {m.get("name") for m in json.loads(r.read()).get("models", [])}


def ready():
    """Is the AI that reads handwriting on this PC? (Starts Ollama to look.)"""
    try:
        return ai.start_ollama() and MODEL in _models()
    except (OSError, ValueError):
        return False


def get_ready(progress=None, cancel=None):
    """Get Ollama and the model, once. Only after the person said yes (the window asks)."""
    say, stop = progress or (lambda f, m: None), cancel or (lambda: False)
    if not ai.start_ollama():
        ai.install_ollama(say)
    if MODEL in _models():
        return
    with ai._api("/api/pull", {"model": MODEL, "stream": True}, timeout=600) as r:
        for line in r:
            if stop():
                raise Stopped()         # what came so far is kept by Ollama for next time
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("error"):
                raise HandError("Couldn't get the AI. Check the internet connection and try again.")
            if d.get("total"):
                done = d.get("completed", 0)
                say(done / d["total"], f"Getting the AI (one time) · {done / 1e9:.1f} of "
                                       f"{d['total'] / 1e9:.1f} GB")
    if MODEL not in _models():
        raise HandError("The AI didn't finish downloading. Try again.")


def _for_ai(im):
    """The picture, small enough for the AI, as base64."""
    from PIL import Image
    w, h = im.size
    scale = min(1.0, LONG_SIDE / max(w, h), (MAX_PIXELS / (w * h)) ** 0.5)
    if scale < 1.0:
        im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def tidy(text):
    """Just the words: none of the wrapping an AI sometimes puts round them."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).replace("\r\n", "\n").strip()
    m = re.fullmatch(r"```[a-z]*\n(.*?)\n?```", text, re.S)
    if m:
        text = m.group(1)
    text = "\n".join(ln.rstrip() for ln in text.split("\n")).strip("\n")
    return "" if text.strip().lower() in ("[blank]", "blank") else text


def repeats(text):
    """Is the same line (or pair of lines) said over and over? An AI that is stuck does that."""
    lines = [ln.strip().lower() for ln in text.split("\n") if len(ln.strip()) > 3]
    for size in (1, 2, 3):
        for k in range(len(lines) - size * 4 + 1):
            first = lines[k:k + size]
            if all(lines[k + size * r:k + size * (r + 1)] == first for r in range(1, 4)):
                return True
    return False


CARD_ROOM = 6144        # the most room asked for that's known to fit with all of the AI on an 8 GB card
_WHOLE = {"no": False}  # True: not again this time; a time: not before then
# The small AI on a small card (1.12.2; the owner, 2026-12-10: "i want it to use the whole card but if someone does
# open a browser make transcribe adjust to allow some space"). On a 6 GB card Ollama keeps a third of it on the
# processor (a big table page: about 12 minutes), though it fits with about 600 MB to spare. So: all of it on the
# card when that leaves LEAVE_MB free for other programs (a browser), and once it's there, while at least KEEP_MB
# is still free. Less than that (a browser was opened) and Ollama places it again, leaving them room; when there's
# room again, it all goes back. Each change loads the AI again (10-25 s).
# 1.12.2 left 500 MB, and the 6 GB card had 357 to spare (2026-12-10): 300 still leaves a browser room to open.
LEAVE_MB, KEEP_MB = 300, 150
PER_TOKEN_MB = 0.15     # more room for each more the AI is asked to keep in mind (4b, RTX 5070: 292 MB a 2048)


def _free_on_card():
    """MB free on the NVIDIA graphics card, or 0 when it can't be told (another make, or no card)."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10, **_NOWIN)
        return int(r.stdout.split()[0]) if r.returncode == 0 else 0
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return 0


def _loaded():
    """What Ollama says about this AI, if it's loaded: (MB in all, MB on the card, its room), else None."""
    try:
        with ai._api("/api/ps", None, timeout=10) as r:
            for m in json.loads(r.read()).get("models", []):
                if m.get("name") == MODEL or m.get("model") == MODEL:
                    return (m.get("size", 0) / 1048576, m.get("size_vram", 0) / 1048576,
                            int(m.get("context_length") or 0))
    except Exception:
        pass
    return None


def _small_whole(ctx):
    """The small AI: all of it on the card while that leaves room for other programs (above). Decided from
    what Ollama has loaded, so the first time Ollama places it itself and the next question may move it."""
    have = _loaded()
    free = _free_on_card()
    if not have or not free or not have[0]:
        return False
    size, on_card, room = have
    need = size + (ctx - room) * PER_TOKEN_MB if room else size
    spare = free + on_card - need               # what's left for everything else with all of it on the card
    staying = on_card >= size and ctx == room     # all there already, and not loaded again for more room
    if staying and not _WHOLE.get("put"):
        return False            # Ollama put it all there itself: asking for that would only load it again
    if staying and spare < KEEP_MB:
        _WHOLE["no"] = time.time() + 600    # something needed the room: leave it be a while, not back and forth
        return False
    return spare >= (KEEP_MB if staying else LEAVE_MB)


def _whole_on_card(ctx):
    """Put all of the AI on the graphics card? Ollama keeps some of it on the processor to be safe, and
    then it writes half as fast (2026-12-05, an 8 GB card: 30 a second, all of it: 56). Only when it
    surely fits: the room asked for is small, and it's already all there or there's room for it."""
    no = _WHOLE["no"]
    if no is True or (no and time.time() < no):
        return False
    if MODEL == SMALL_AI:
        return _small_whole(ctx)
    if ctx > CARD_ROOM:
        return False
    try:
        with ai._api("/api/ps", None, timeout=10) as r:
            for m in json.loads(r.read()).get("models", []):
                if m.get("name") == MODEL or m.get("model") == MODEL:
                    if m.get("size_vram", 0) >= m.get("size", 1):
                        return True
    except Exception:
        pass
    return _free_on_card() >= MODEL_GB * 1024 + 1100


# The AI lays its answers out over many lines with spaces in front, which is all more for it to write, and writing
# is most of a page's time. For printed tables it's asked for one line instead: on the answer key (2026-12-11) just
# as many numbers right, and faster with the big and the small AI. Only tables were tried, so only tables ask.
COMPACT_ASK = "Write the JSON on one line, with no line breaks and no spaces between its parts."


def ask_ai(prompt, image, form, ctx, most, compact=False):
    """Ask the AI on this PC. -> (its answer, was it cut short?). Trouble is a HandError."""
    message = {"role": "user", "content": prompt}
    if image:
        message["images"] = [image]
    body = {"model": MODEL, "stream": False, "keep_alive": "5m", "messages": [message],
            "options": {"temperature": 0, "num_ctx": ctx, "num_predict": most}}
    if form:
        body["format"] = form
        if compact:
            message["content"] = prompt + " " + COMPACT_ASK
    if _whole_on_card(ctx):
        body["options"]["num_gpu"] = 999
    for go in (1, 2):
        try:
            if not ai.start_ollama():       # another app closing may have stopped it
                raise OSError("Ollama isn't running")
            with ai._api("/api/chat", body, timeout=900) as r:
                d = json.loads(r.read())
            break
        except urllib.error.HTTPError as ex:
            said = ex.read().decode("utf8", "replace")[:300]
            if body["options"].pop("num_gpu", None):        # all of it didn't fit after all: as Ollama likes
                _WHOLE["no"] = time.time() + 600 if MODEL == SMALL_AI else True
            if go == 2:
                if "memory" in said.lower():
                    raise HandError("There wasn't enough free memory for the AI. Close other programs "
                                    "and try again.") from None
                raise Stuck("The AI had trouble with this page. Try again.") from None
        except (OSError, ValueError):
            if body["options"].pop("num_gpu", None):
                _WHOLE["no"] = time.time() + 600 if MODEL == SMALL_AI else True
            if go == 2:
                raise HandError("The AI on this PC didn't answer. Try again, or restart the PC.") from None
        time.sleep(2)
    _WHOLE["put"] = "num_gpu" in body["options"]       # all of it put on the card by asking
    return (d.get("message") or {}).get("content") or "", d.get("done_reason") == "length"


def printed_table(page):
    """The printed table on a page that's read as a table or typeset. -> (grid, its rows), or None when
    there isn't one whose lines can be trusted: then the AI works out where everything is."""
    if page.kind not in ("doc", "table"):
        return None
    try:
        grid = grids.find(page.picture(closer=True))
        rows = grids.rows_of(grid) if grid else None
        return (grid, rows) if rows else None
    except HandError:
        raise
    except Exception:               # an unusual page must never stop it being read the usual way
        return None


def _read_table(page, found, say, stop, many=grids.ROWS):
    """Read a page with a printed table. -> (the reading: a table, or lines; whole)"""
    grid, rows = found

    def ask(prompt, picture, form, boxes):
        if stop():
            raise Stopped()
        buf = io.BytesIO()
        picture.convert("RGB").save(buf, "PNG")
        try:
            return ask_ai(prompt, base64.b64encode(buf.getvalue()).decode(), form, *grids.room(picture, boxes),
                          compact=True)
        except Stuck:
            return "", True         # it's tried another way, then in smaller pieces (grids.read_rows)
    heads, body, whole = grids.read(grid, rows, ask, lambda f, m="": say(f * 0.95, m), stop, many)
    if stop():
        raise Stopped()
    if not body and (rows.full or not heads):
        raise HandError("The AI couldn't read this table. Try again, or try it as plain text.")
    above, below = [], []
    for first, picture in grids.outside(grid):
        say(0.95, "words around the table")
        said, short = ask(documents.PROMPT + documents.PART, picture, documents.FORM, 40)
        got, done = documents.from_ai(said)
        got = [("cap", documents.box_of(w)[1]) if s == "pic" else (s, w) for s, w in got]
        got = [(s, w) for s, w in got if w.strip()]
        if repeats("\n".join(w for _, w in got)):
            got, done = [], False
        whole = whole and done and not short
        (above if first else below).extend(got)
    table = ([heads] if heads else []) + body
    if page.kind == "doc":
        start = "th" if heads else "t1"
        return documents.clean([*above, *(("tr" if n else start, "\t".join(r)) for n, r in enumerate(table)), *below]), whole
    words = [documents.plain(w).replace("\t", "  ") for _, w in above]
    title = next((documents.plain(w) for s, w in above if s in ("title", "h1", "h2")), max(words, key=len, default=""))
    notes = [w for w in words if w != title] + [documents.plain(w).replace("\t", "  ") for _, w in below]
    return layouts.clean_table({"title": title, "heads": bool(heads), "rows": table, "notes": "\n".join(notes)}), whole


def totals_say(kind, lines):
    """What to tell someone about totals that don't add up on this page (its lines, as they are now),
    or ""."""
    if kind not in ("doc", "table"):
        return ""
    said = [grids.sums_say([[documents.plain(c) for c in r] for r in g[2][1 if g[1] else 0:]]) for g in documents.groups(
        [x for x in lines if x[0] in documents.ROWS] if kind == "table" else lines) if g[0] == "table"]
    return " ".join(x for x in said if x)


def read_page(page, keep=True, say=lambda f, m="": None, stop=lambda: False):
    """Read one page from the start: sets its text and note, and (keep) saves them. Trouble with the AI
    is a HandError."""
    found = printed_table(page)
    if found:
        reading, whole = _read_table(page, found, say, stop)
        if page.kind == "table":
            page.text, page.table = "", reading
        else:
            page.text = documents.dump(reading)
        return _just_read(page, not whole, None, keep)
    said, short = ask_ai(PROMPTS[page.kind], _for_ai(page.picture()), FORMS.get(page.kind), *ROOM[page.kind])
    if page.kind == "table":
        table, whole = layouts.table_from(said)
        if not whole and not layouts.has_table(table):
            raise HandError("The AI couldn't make a table from this page. Try it as plain text.")
        page.text, page.table, short = "", table, short or not whole
    elif page.kind == "recipe":
        try:
            found = layouts.recipes_from(said)
            page.text = layouts.recipe_text(found)
        except ValueError:
            raise HandError("The AI couldn't lay out a recipe from this page. Try it as plain text.") from None
        short = short or repeats(page.text)
    elif page.kind == "doc":
        lines, whole = documents.from_ai(said)
        if not whole and not lines:
            raise HandError("The AI couldn't typeset this page. Try it as plain text.")
        page.text = documents.dump(lines)
        short = short or not whole or repeats(documents.words_of(page.text))
    else:
        page.text = tidy(said)
        short = short or repeats(page.text)
    return _just_read(page, short, found if page.kind == "recipe" else None, keep)


def _just_read(page, short, found, keep):
    """A page that's just been read from the start. found: its recipes, if it is any."""
    page.note = CHECK_END if short else "" if page.words().strip() else NONE_FOUND[page.kind]
    if page.kind == "recipe" and not page.note and layouts.only_in_steps(found):
        page.note = CHECK_LIST
    page.seen = sorted(rerun.keys(rerun.recipe_lines(found) if page.kind == "recipe" else page.lines()))
    page.kept, page.review, page.runs, page.read, page.by = [], {}, 0, True, BY
    if keep:
        page.save()
    return page


# ---------------------------------------------------------------------------
# reading a page again: closer, and only ever adding (rerun.py)
# ---------------------------------------------------------------------------
def _ink(im, wide):
    """Where there's ink, on a small copy `wide` dots across: an array of True and False."""
    import numpy as np
    small = im.convert("L").resize((wide, max(1, round(im.height * wide / im.width))))
    a = np.asarray(small, dtype=np.int16)
    return np.abs(a - int(np.median(a))) > 45


def closer_parts(im, count):
    """The page straightened, without its empty edges, and cut into up to `count` parts, only where
    there's a clear gap between lines, so no line is ever cut through. -> (the whole picture,
    [(left, top, right, bottom)])"""
    import numpy as np
    from PIL import Image
    if im.width < 200 or im.height < 200:
        return im, [(0, 0, im.width, im.height)]
    # straight lines of print make the sharpest stripes
    base = im.convert("L").resize((500, max(1, round(im.height * 500 / im.width))))
    paper = int(np.median(np.asarray(base)))
    best, angle = 0.0, 0.0
    for k in range(-8, 9):
        turned = np.asarray(base.rotate(k / 4, fillcolor=paper, resample=Image.Resampling.BILINEAR), dtype=np.int16)
        rows = (np.abs(turned - paper) > 45)[15:-15, 15:-15].mean(axis=1)
        sharp = float(np.diff(rows).var()) * (1.0 if k else 1.05)       # leave it alone unless it clearly helps
        if sharp > best:
            best, angle = sharp, k / 4
    if angle:
        corner = tuple(int(x) for x in np.median(np.asarray(im.resize((60, 60))).reshape(-1, 3), axis=0))
        im = im.rotate(angle, fillcolor=corner, resample=Image.Resampling.BICUBIC)
    ink = _ink(im, 600)
    high, wide = ink.shape
    rows, cols = np.flatnonzero(ink.mean(axis=1) > 0.002), np.flatnonzero(ink.mean(axis=0) > 0.002)
    top, bottom, left, right = 0, high, 0, wide
    if len(rows) > 4 and len(cols) > 4:
        edge = round(wide * 0.025)
        top, bottom = max(0, rows[0] - edge), min(high, rows[-1] + 1 + edge)
        left, right = max(0, cols[0] - edge), min(wide, cols[-1] + 1 + edge)
    across = ink[:, left:right].mean(axis=1)
    cuts, tall = [top], bottom - top
    for n in range(1, count):
        want, reach = top + tall * n / count, tall * 0.4 / count
        gaps, start = [], None
        for y in range(max(cuts[-1] + 1, round(want - reach)), min(bottom, round(want + reach)) + 1):
            if y < high and across[y] < 0.002:
                start = y if start is None else start
            elif start is not None:
                gaps.append((y - start, start))
                start = None
        if start is not None:
            gaps.append((min(bottom, round(want + reach)) - start, start))
        gaps = [g for g in gaps if g[0] >= 4]
        if gaps:            # the biggest gap (between paragraphs), not too far from where it's wanted
            size, start = max(gaps, key=lambda g: g[0] * 4 - abs(g[1] + g[0] / 2 - want))
            cuts.append(start + size // 2)
    cuts.append(bottom)
    x, y = im.width / wide, im.height / high
    return im, [(round(left * x), round(a * y), round(right * x), round(b * y)) for a, b in zip(cuts, cuts[1:]) if b - a > 8]


def _part_for_ai(im, how):
    """A part of a page as big as the AI can take (up to twice its size), as base64; its contrast helped
    one way or another, so each check sees it a little differently."""
    from PIL import Image, ImageFilter, ImageOps
    im = ImageOps.autocontrast(im if how % 2 == 0 else im.convert("L"), cutoff=1).convert("RGB")
    w, h = im.size
    scale = min(2.0, LONG_SIDE / max(w, h), (MAX_PIXELS / (w * h)) ** 0.5)
    if abs(scale - 1) > 0.01:
        im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
    if how % 2:
        im = im.filter(ImageFilter.UnsharpMask(2, 60, 3))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def look_closer(page, say=lambda f, m: None, stop=lambda: False):
    """Read the page another way: zoomed in, a part at a time (more parts each check). A recipe or a
    table is read in one piece, unless the table's printed: then it's with other rows together each
    time. -> (the reading: lines, a table or recipes; whole: is all of it there?)"""
    found = printed_table(page)
    if found:
        return _read_table(page, found, say, stop, (9, 16, 11)[page.runs % 3])
    parts = {0: 2, 1: 3, 2: 4}[page.runs % 3] if page.kind in ("doc", "text") else 1
    im, boxes = closer_parts(page.picture(closer=True), parts)
    lines, whole = [], True
    for n, (left, top, right, bottom) in enumerate(boxes):
        if stop():
            raise Stopped()
        say(n / len(boxes), f"part {n + 1} of {len(boxes)}" if len(boxes) > 1 else "")
        img = _part_for_ai(im.crop((left, top, right, bottom)), page.runs)
        said, short = ask_ai(PROMPTS[page.kind] + (documents.PART if len(boxes) > 1 else ""), img,
                             FORMS.get(page.kind), *ROOM[page.kind])
        if page.kind == "table":
            table, done = layouts.table_from(said)
            return table, done and not short
        if page.kind == "recipe":
            try:
                return layouts.recipes_from(said), not short
            except ValueError:
                raise HandError("The AI couldn't check this page. What's there hasn't changed.") from None
        if page.kind == "text":
            got, done = [("p", ln) for ln in tidy(said).split("\n") if ln.strip()], True
        else:
            got, done = documents.from_ai(said)
            for k, (style, words) in enumerate(got):
                box, what = documents.box_of(words) if style == "pic" else (None, "")
                if box:             # its place on the part -> on the whole page
                    x = [(left + v * (right - left) / 1000) * 1000 / im.width for v in (box[0], box[2])]
                    y = [(top + v * (bottom - top) / 1000) * 1000 / im.height for v in (box[1], box[3])]
                    got[k] = ("pic", ",".join(str(round(v)) for v in (x[0], y[0], x[1], y[1])) + "\t" + what)
        if repeats("\n".join(t for _, t in got)):
            whole = False           # going round in circles: none of this part can be trusted
            continue
        whole = whole and done and not short
        if lines and got and lines[-1][0] in documents.ROWS and got[0][0] == "t1" and \
                lines[-1][1].count("\t") == got[0][1].count("\t"):
            got[0] = ("tr", got[0][1])      # a table cut between two rows is one table
        lines += got
    return lines, whole


def take_in(page, reading, whole=True):
    """A copy of the page with a new reading added to it: what's there stays (rerun.py). The page itself
    doesn't change."""
    import copy
    new = copy.copy(page)
    if page.kind == "recipe":
        found, m = rerun.merge_recipes(layouts.parse_recipes(page.text), reading, page.seen, page.kept, whole)
        # its own layout is only touched when there's something new to put in it
        new.text = layouts.recipe_text(found) if m.added else page.text
        lines = rerun.recipe_lines(reading)
    else:
        lines = rerun.table_lines(reading) if page.kind == "table" else list(reading)
        m = rerun.merge(page.lines() if page.words().strip() else [], lines, page.seen, page.kept, whole)
        if m.added:
            new.set_lines(m.lines)
    was = page.review or {"added": [], "differ": [], "lost": [], "same": 0}
    asked, differ = set(), []
    for d in [*m.differ, *was["differ"]]:       # what they haven't chosen between yet is still asked
        k = tuple(rerun.choice(d))
        if k not in asked:
            asked.add(k)
            differ.append(d)
    new.review = {"added": list(dict.fromkeys([*was["added"], *m.added])), "differ": differ, "lost": m.lost, "same": m.same}
    new.seen = sorted(set(page.seen) | rerun.keys(lines))
    new.kept, new.runs, new.before, new.read = [list(x) for x in page.kept], page.runs + 1, page.as_it_is(), True
    if new.words().strip():
        new.note = "" if page.note in EMPTY or (page.note == CHECK_END and whole) else page.note
        if page.kind == "recipe" and not page.note:
            new.note = CHECK_LIST if layouts.only_in_steps(layouts.parse_recipes(new.text)) else ""
    else:
        new.note = NONE_FOUND[page.kind]
    return new


def check_page(page, say=lambda f, m: None, stop=lambda: False):
    """Read a page again and add to it. -> a changed copy. The page itself doesn't change."""
    return take_in(page, *look_closer(page, say, stop))


def choose(page, n, use):
    """They've chosen on difference `n`: the new reading (use) or theirs. It's never asked again.
    -> False if their line has changed since, so nothing was replaced."""
    d = page.review["differ"].pop(n)
    mine, new = rerun.choice(d)
    page.kept += [x for x in ([mine, new], [new, mine]) if x not in page.kept]
    if not use:
        if not d["mine"] and new not in page.seen:
            page.seen = sorted([*page.seen, new])       # not wanted: never added
        return True
    if page.kind == "recipe":
        found = layouts.parse_recipes(page.text)
        done = _choose_in_recipes(found, d)
        if done:
            page.text = layouts.recipe_text(found)
        return done
    lines = page.lines()
    if d["mine"]:
        k = next((k for k, (_, t) in enumerate(lines) if t == d["mine"]), None)
        if k is None:
            return False
        lines[k] = (lines[k][0], d["new"])
    else:
        k = next((k for k, (_, t) in enumerate(lines) if t == d.get("after")), len(lines) - 1)
        lines.insert(k + 1, (d["style"], d["new"]))
    page.set_lines(lines)
    return True


def _choose_in_recipes(found, d):
    part = d["style"]
    for r in found:
        if part in ("title", "from", "makes", "link") and r[part] == d["mine"]:
            r[part] = d["new"]
            return True
        if part == "ingredients":
            rows = ["\t".join(x) for x in r["ingredients"]]
            at = d["mine"] if d["mine"] else d.get("after")
            if at in rows:
                k, new = rows.index(at), tuple((d["new"].split("\t") + [""])[:2])
                r["ingredients"][k:k + 1] = [new] if d["mine"] else [r["ingredients"][k], new]
                return True
        if part in ("steps", "notes"):
            rows = r["steps"] if part == "steps" else r["notes"].split("\n")
            at = d["mine"] if d["mine"] else d.get("after")
            if at in rows:
                k = rows.index(at)
                rows[k:k + 1] = [d["new"]] if d["mine"] else [at, d["new"]]
                if part == "notes":
                    r["notes"] = "\n".join(rows)
                return True
    return False


def choose_lost(page, n, keep):
    """They've chosen on a line the last check didn't find: keep it (never asked again) or take it out.
    -> False if it isn't there any more."""
    text = page.review["lost"].pop(n)
    if keep:
        page.kept += [x for x in rerun.lost_choice(text) if x not in page.kept]
        return True
    if page.kind == "recipe":
        found = layouts.parse_recipes(page.text)
        for r in found:
            rows, notes = ["\t".join(x) for x in r["ingredients"]], r["notes"].split("\n")
            if text in rows:
                del r["ingredients"][rows.index(text)]
            elif text in r["steps"]:
                r["steps"].remove(text)
            elif text in notes:
                notes.remove(text)
                r["notes"] = "\n".join(notes)
            else:
                continue
            page.text = layouts.recipe_text([x for x in found if layouts.has_recipe(x)])
            return True
        return False
    lines = page.lines()
    k = next((k for k, (_, t) in enumerate(lines) if t == text), None)
    if k is None:
        return False
    if page.kind == "doc" and lines[k][0] in ("th", "t1") and k + 1 < len(lines) and lines[k + 1][0] == "tr":
        lines[k + 1] = ("t1", lines[k + 1][1])          # the next row starts the table now
    del lines[k]
    page.set_lines(lines)
    return True


def _left(sec):
    m = max(1, round(sec / 60))
    return "under a minute left" if sec < 50 else f"about {m} minute{'s' if m != 1 else ''} left"


def unread(pages, kind="text"):
    """Bring back what was kept for these pages; -> the pages still to be read. That includes a page with
    a printed table that was read before 1.8.0 (which lost its place in them) and hasn't been
    changed at all since."""
    out = []
    for p in pages:
        p.recall_kind(kind)
        if not p.load():
            out.append(p)
        elif p.by != BY and p.kind in ("doc", "table") and p._untouched():
            try:
                if printed_table(p):
                    out.append(p)
                    continue
                p.by = BY               # nothing to do for it, next time either
                p.save()
            except (HandError, OSError):
                pass
    return out


def transcribe(paths, progress=None, cancel=None, kind="text"):
    """Read every page in the chosen files, as `kind` -> [Page]. Pages read before come straight back with
    their corrections. One page that can't be read doesn't stop the others; if none can, it says why."""
    say, stop = progress or (lambda f, m: None), cancel or (lambda: False)
    pages = pages_of(paths)
    todo = unread(pages, kind)
    t0, trouble = time.time(), None
    # read before (carrying on after Cancel or closing): said, so it doesn't look as if it started over (the
    # owner, 2026-12-10: "it went back to page 28 but it didnt say to")
    done = len(pages) - len(todo)
    done = f" ({done} {'was' if done == 1 else 'were'} done already)" if done else ""
    for k, page in enumerate(todo):
        if stop():
            raise Stopped()
        msg = f"Reading page {pages.index(page) + 1} of {len(pages)}{done}"
        if k:
            msg += " · " + _left((time.time() - t0) / k * (len(todo) - k))
        else:
            msg += " · the first page takes longest"
        say(k / len(todo), msg)
        was = page.as_it_is() if page.read else None
        try:
            read_page(page, not was, lambda f, m="", k=k, msg=msg: say(
                (k + f) / len(todo), msg.split(" \u00b7 ")[0] + (f", {m}" if m else "")), stop)
            if was:                     # Undo brings back how it was read before
                page.before = dict(was, why="table")
                page.save()
        except HandError as ex:
            if was is None:
                trouble, page.note = ex, FAILED
    if stop():
        raise Stopped()
    if trouble and not any(p.read for p in pages):
        raise trouble
    return pages


# ---------------------------------------------------------------------------
# saving
# ---------------------------------------------------------------------------
def all_text(pages, tabs=False):
    """Every page's words, a blank line between pages (tabs: between columns, to paste into Excel)."""
    return layouts.all_text(pages, tabs)


SAVED_AS = {".txt": " (plain text)", ".xlsx": " (spreadsheet)", ".docx": " (typeset)", ".pdf": " (typeset)"}


def out_name(pages, ending=".txt"):
    if getattr(pages[0], "spoken", False):      # named after its first words (talking.py)
        return pages[0].name() + ending
    if pages[0].web:            # named after the recipe, in letters Windows allows
        first = next((what["title"] for kind, what, _ in layouts.together(pages) if kind == "recipe"), "")
        name = "".join(" " if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in first)
        name = " ".join(name.split())[:80].strip(" .") or "Recipe"
        return (f"{name} and more" if len(layouts.together(pages)) > 1 else name) + ending
    return Path(pages[0].path).stem + SAVED_AS[ending] + ending


def _ready_to_save(pages, out, ending):
    if not any(p.words().strip() for p in pages):
        raise HandError("There are no words to save yet.")
    out = Path(out)
    out = out if out.suffix.lower() == ending else out.with_name(out.name + ending)
    for p in pages:                     # a scan can be a PDF too
        if not p.web and (os.path.normcase(os.path.abspath(p.path)) == os.path.normcase(os.path.abspath(out)) or (
                out.exists() and os.path.exists(p.path) and os.path.samefile(p.path, out))):
            raise HandError("That's one of your originals, and Transcribe never changes those. Save it with a "
                            "different name.")
    return out


def write_text(pages, out):
    """Save as a .txt file that Notepad, Word and CleanRead all open. Never over one of the originals."""
    out = _ready_to_save(pages, out, ".txt")
    tmp = out.with_name("~" + out.name)
    tmp.write_text(all_text(pages), encoding="utf-8")
    os.replace(tmp, out)
    return str(out)


def write_sheet(pages, out):
    """Save as an Excel file: a sheet for each table and recipe, and for each page of writing."""
    out = _ready_to_save(pages, out, ".xlsx")
    return layouts.write_xlsx(out, layouts.sheets(pages))


def write_word(pages, out, font=None, size=None):
    """Save as a Word document, typeset, with its tables, charts and pictures. -> (the file, how many
    pictures couldn't be put in)"""
    import wordfile
    return wordfile.write_docx(_ready_to_save(pages, out, ".docx"), layouts.together(pages), font, size)


def write_pdf(pages, out, font=None, size=None):
    """The same, as a PDF."""
    import pdffile
    return pdffile.write_pdf(_ready_to_save(pages, out, ".pdf"), layouts.together(pages), font, size)
