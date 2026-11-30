# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: reads handwriting (cursive too) from photos, scans and PDFs and types it out as plain
text, with the AI on this PC (Qwen, through Ollama). Nothing leaves the computer.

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
import layouts

APP_DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Transcribe"
KEPT = APP_DATA / "handwriting"
# Tried on 2026-11-29 on four made-up cursive pages (script fonts, not real handwriting): 0.1% of
# letters wrong. To try another one, set TRANSCRIBE_MODEL or change it here: a page is read again
# when the model or the instructions change (_key).
MODEL = os.environ.get("TRANSCRIBE_MODEL", "qwen3-vl:8b-instruct")
MODEL_GB = 6.2
LONG_SIDE = 2200        # pictures are shrunk to this: small writing stays clear and it fits the AI
MAX_PIXELS = 3_600_000
NUM_CTX, NUM_PREDICT = 8192, 3000
PICTURES = (".jpg", ".jpeg", ".jfif", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".heif")
UNSURE = "[?]"
PROMPT = ("Transcribe the handwriting in this picture into plain text, exactly as written. Copy every word, "
          "number and mark in order, line by line, one line of text for each written line. Keep the "
          "writer's own spelling, capitals, punctuation and short forms, even when they are wrong. "
          "Don't add, explain, translate or finish anything. Where you can't read a word, write [?]. "
          "If there is no writing, reply only: [blank]. Reply with the text alone.")
BLANK = "No writing was found on this page."
CHECK_END = "The AI may have repeated itself or stopped early here. Check this page against the picture."
# What a page is read as. "text" must keep asking for exactly PROMPT: what was read and corrected
# before recipes and tables came (1.1.0) is kept under it (Page._key).
KINDS = ("text", "recipe", "table")
PROMPTS = {"text": PROMPT, "recipe": layouts.RECIPE_PROMPT, "table": layouts.TABLE_PROMPT}
FORMS = {"recipe": layouts.RECIPE_FORM, "table": layouts.TABLE_FORM}
ROOM = {"text": (NUM_CTX, NUM_PREDICT), "recipe": (NUM_CTX, NUM_PREDICT), "table": (10240, 5000)}
CHECK_LIST = ("Some ingredients may be only in the steps. Check the Ingredients list against the "
              "picture.")
NONE_FOUND = {"text": BLANK, "recipe": "No recipe was found on this page.",
              "table": "No table was found on this page."}
FAILED = "This page couldn't be read. Press “Read this page again”."
EMPTY = (*NONE_FOUND.values(), FAILED)       # notes that go once there are words
_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}


class HandError(Exception):
    """Something to tell the person, in plain words."""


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
    `kind`: what it's read as. Writing and recipes are `text`; a table is `table` (layouts.py)."""

    joins, web = True, False

    def __init__(self, path, n, of, file_id):
        self.path, self.n, self.of, self.file_id = str(path), n, of, file_id
        self.text, self.note, self.turn, self.read = "", "", 0, False
        self.kind, self.table = "text", None

    @property
    def label(self):
        name = Path(self.path).name
        return f"{name}, page {self.n + 1}" if self.of > 1 else name

    def words(self):
        """What's on the page now, in one piece (is there anything? any [?] in it?)."""
        return layouts.table_words(self.table) if self.kind == "table" else self.text

    def picture(self):
        """The page the right way up, as an RGB picture."""
        from PIL import Image, ImageOps
        try:
            if self.path.lower().endswith(".pdf"):
                im = _pdf_page(self.path, self.n)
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
        return hashlib.sha1("|".join((self.file_id, str(self.n), MODEL, PROMPTS[self.kind])).encode()).hexdigest()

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
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def remember_kind(self, picked):
        KEPT.mkdir(parents=True, exist_ok=True)
        self._kind_file().write_text(json.dumps({"picked": picked, "kind": self.kind}), encoding="utf8")

    def load(self):
        try:
            d = json.loads((KEPT / (self._key() + ".json")).read_text("utf8"))
            table = layouts.clean_table(d["table"]) if self.kind == "table" else None
            self.text, self.note, self.turn = str(d["text"]), str(d["note"]), int(d["turn"]) % 360
            self.table, self.read = table, True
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
        d = {"text": self.text, "note": self.note, "turn": self.turn}
        if self.kind == "table":
            d["table"] = self.table
        return d


def _pdf(path):
    import pdfbook
    try:
        return pdfbook._open(pdfbook.reader(), path)
    except pdfbook.ConvertError as ex:
        raise HandError(str(ex)) from None


def _pdf_page(path, n):
    doc = _pdf(path)
    try:
        page = doc[n]
        try:
            w, h = page.get_size()
            return page.render(scale=LONG_SIDE / max(w, h, 1)).to_pil().copy()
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


def ask_ai(prompt, image, form, ctx, most):
    """Ask the AI on this PC. -> (its answer, was it cut short?). Trouble is a HandError."""
    message = {"role": "user", "content": prompt}
    if image:
        message["images"] = [image]
    body = {"model": MODEL, "stream": False, "keep_alive": "5m", "messages": [message],
            "options": {"temperature": 0, "num_ctx": ctx, "num_predict": most}}
    if form:
        body["format"] = form
    for go in (1, 2):
        try:
            if not ai.start_ollama():       # another app closing may have stopped it
                raise OSError("Ollama isn't running")
            with ai._api("/api/chat", body, timeout=900) as r:
                d = json.loads(r.read())
            break
        except urllib.error.HTTPError as ex:
            said = ex.read().decode("utf8", "replace")[:300]
            if go == 2:
                if "memory" in said.lower():
                    raise HandError("There wasn't enough free memory for the AI. Close other programs "
                                    "and try again.") from None
                raise HandError("The AI had trouble with this page. Try again.") from None
        except (OSError, ValueError):
            if go == 2:
                raise HandError("The AI on this PC didn't answer. Try again, or restart the PC.") from None
        time.sleep(2)
    return (d.get("message") or {}).get("content") or "", d.get("done_reason") == "length"


def read_page(page, keep=True):
    """Read one page: sets its text and note, and (keep) saves them. Trouble with the AI is a HandError."""
    said, short = ask_ai(PROMPTS[page.kind], _for_ai(page.picture()), FORMS.get(page.kind), *ROOM[page.kind])
    if page.kind == "table":
        table, whole = layouts.table_from(said)
        if not whole and not layouts.has_table(table):
            raise HandError("The AI couldn't make a table from this page. Try it as writing.")
        page.text, page.table, short = "", table, short or not whole
    elif page.kind == "recipe":
        try:
            found = layouts.recipes_from(said)
            page.text = layouts.recipe_text(found)
        except ValueError:
            raise HandError("The AI couldn't lay out a recipe from this page. Try it as writing.") from None
        short = short or repeats(page.text)
    else:
        page.text = tidy(said)
        short = short or repeats(page.text)
    page.note = CHECK_END if short else "" if page.words().strip() else NONE_FOUND[page.kind]
    if page.kind == "recipe" and not page.note and layouts.only_in_steps(found):
        page.note = CHECK_LIST
    page.read = True
    if keep:
        page.save()
    return page


def _left(sec):
    m = max(1, round(sec / 60))
    return "under a minute left" if sec < 50 else f"about {m} minute{'s' if m != 1 else ''} left"


def unread(pages, kind="text"):
    """Bring back what was kept for these pages; -> the pages still to be read."""
    for p in pages:
        p.recall_kind(kind)
    return [p for p in pages if not p.load()]


def transcribe(paths, progress=None, cancel=None, kind="text"):
    """Read every page in the chosen files, as `kind` -> [Page]. Pages read before come straight back with
    their corrections. One page that can't be read doesn't stop the others; if none can, it says why."""
    say, stop = progress or (lambda f, m: None), cancel or (lambda: False)
    pages = pages_of(paths)
    todo = unread(pages, kind)
    t0, trouble = time.time(), None
    for k, page in enumerate(todo):
        if stop():
            raise Stopped()
        msg = f"Reading page {pages.index(page) + 1} of {len(pages)}"
        if k:
            msg += " · " + _left((time.time() - t0) / k * (len(todo) - k))
        else:
            msg += " · the first page takes longest"
        say(k / len(todo), msg)
        try:
            read_page(page)
        except HandError as ex:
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


def out_name(pages, ending=".txt"):
    if pages[0].web:            # named after the recipe, in letters Windows allows
        first = next((what["title"] for kind, what, _ in layouts.together(pages) if kind == "recipe"), "")
        name = "".join(" " if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in first)
        name = " ".join(name.split())[:80].strip(" .") or "Recipe"
        return (f"{name} and more" if len(layouts.together(pages)) > 1 else name) + ending
    return Path(pages[0].path).stem + (" (spreadsheet)" if ending == ".xlsx" else " (plain text)") + ending


def _ready_to_save(pages, out, ending):
    if not any(p.words().strip() for p in pages):
        raise HandError("There are no words to save yet.")
    out = Path(out)
    return out if out.suffix.lower() == ending else out.with_name(out.name + ending)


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
