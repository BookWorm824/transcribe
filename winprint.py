# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: Windows' own print window, with a picture of each page (the owner, 2026-11-30: "it goes
to python print. it needs to go to regular print window like anything else", and "it says python
print no preview available").

Windows 11 shows that window for any program, but only has a preview when the program hands over its
pages through Windows.Graphics.Printing. That's done here with ctypes, so nothing is downloaded and no
unsigned program is made (Smart App Control would block one). Windows looks after the printer, copies,
colour, both sides and which way up.

show() is run by printrecipe.py in a small program of its own, never inside Transcribe."""
import ctypes
import math
import os
import sys
import time
import uuid
from ctypes import POINTER, byref, c_float, c_int32, c_int64, c_uint32, c_void_p

if os.name == "nt":
    _combase = ctypes.WinDLL("combase")
    _ole = ctypes.WinDLL("ole32")
    _user = ctypes.WinDLL("user32", use_last_error=True)
    CALL, OUT = ctypes.WINFUNCTYPE, ctypes.WINFUNCTYPE
else:               # so the tests can read this file anywhere
    _combase = _ole = _user = None
    CALL = ctypes.CFUNCTYPE

OK, NO_INTERFACE, FAILED, BAD_ARG = 0, -2147467262, -2147467259, -2147024809
GUID = ctypes.c_ubyte * 16
IUNKNOWN, IINSPECTABLE = "00000000-0000-0000-c000-000000000046", "af86e2e0-b12d-4c6a-9c5a-d7aa65101e90"
AGILE = "94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90"
PRINT_MANAGER = "Windows.Graphics.Printing.PrintManager"
I_MANAGER_FOR_WINDOW = "c5435a42-8d43-4e7b-a68a-ef311e392087"
I_MANAGER = "ff2a9694-8c99-44fd-ae4a-19d9aa9a0f0a"
I_REQUESTED = "d0aff924-a31b-454c-a7b6-5d0cc522fc16"
I_SOURCE_HANDLER = "6c109fa8-5cb6-4b3a-8663-f39cb02dc9b4"
I_OPTIONS = "1bdbb474-4ed1-41eb-be3c-72d18ed67337"
I_TASK = "61d80247-6cf6-4fad-84e2-a5e82e2d4ceb"
I_COMPLETED = "5bcd34af-24e9-4c10-8d07-14c346ba3fce"
I_ASYNC_INFO = "00000036-0000-0000-c000-000000000046"
I_SOURCE, I_PAGES = "dedc0c30-f1eb-47df-aae6-ed5427511f01", "a96bb1db-172e-4667-82b5-ad97a252318f"
I_PREVIEW = "0b31cc62-d7ec-4747-9d6e-f2537d870f2b"
I_PREVIEW_TARGET = "1a6dd0ad-1e2a-4e99-a5ba-91f17818290e"
I_SURFACE, I_DXGI = "cafcb56c-6ac3-4889-bf47-9e23bbd260ec", "54ec77fa-1377-44e6-8c32-88fd5f44c84c"
I_FACTORY = "bb12d362-daee-4b9a-aa1d-14ba401cfa1f"
WIC, I_WIC = "cacaf262-9370-4615-a13b-9f5539da4c0a", "ec5ec8a9-c395-4314-9c77-54d7a935ff70"
COMPLETED = {0: "canceled", 1: "canceled", 2: "failed", 3: "printed"}      # abandoned, canceled, failed, sent
FROM_ANY_PAGE = 0xFFFFFFFF


class Trouble(Exception):
    """Windows' print window can't be used here (the older way is used instead)."""


class NotSent(Exception):
    """They clicked Print, but Windows stopped before it asked for any pages. Canceling the window that asks
    where to save a PDF does that, and Windows may call it a failure (tried 2026-11-30)."""


def guid(text):
    return GUID(*uuid.UUID(text).bytes_le)


def _kind(generic, *parts):
    """The id of one of Windows' "of these types" interfaces, worked out as Windows does."""
    said = f"pinterface({{{generic}}};" + ";".join(parts) + ")"
    space = uuid.UUID("11f47ad5-7b73-42c0-abae-878b1e16adee")
    return str(uuid.uuid5(space, said))


_class = lambda name, iid: f"rc(Windows.Graphics.Printing.{name};{{{iid}}})"        # noqa: E731
EVENT = "9de1c534-6ae1-11e0-84e1-18a905bcc53f"
H_REQUESTED = _kind(EVENT, _class("PrintManager", I_MANAGER), _class("PrintTaskRequestedEventArgs", I_REQUESTED))
H_COMPLETED = _kind(EVENT, _class("PrintTask", I_TASK), _class("PrintTaskCompletedEventArgs", I_COMPLETED))
ASYNC_YES = _kind("9fc2b0bb-e446-44e2-aa61-9cab8f636af2", "b1")


# ---------------------------------------------------------------------------
# using Windows' objects, and making ours
# ---------------------------------------------------------------------------
def method(thing, n, kinds, *args, gives=c_int32):
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p)))[0]
    return CALL(gives, c_void_p, *kinds)(table[n])(thing, *args)


def must(result, what):
    if result < 0:
        raise Trouble(f"{what}: 0x{result & 0xFFFFFFFF:08x}")
    return result


def ask(thing, iid):
    """The same object as another interface."""
    out = c_void_p()
    must(method(thing, 0, (c_void_p, c_void_p), byref(guid(iid)), byref(out)), "interface " + iid[:8])
    return out.value


def let_go(*things):
    for thing in things:
        if thing:
            method(thing, 2, (), gives=c_uint32)


def keep(thing):
    method(thing, 1, (), gives=c_uint32)
    return thing


class Thing:
    """An object Windows can use, made of Python functions. faces: [(its id, is it a Windows Runtime one?,
    [(the kinds of its arguments, what to do)])]. It lives as long as this program. agile: Windows may
    use it from any thread."""
    all = []

    def __init__(self, faces, agile=False, trouble=None):
        self.faces, self.held, self.trouble = {}, [], trouble
        Thing.all.append(self)
        extra = [AGILE] if agile else []
        for iid, runtime, does in faces:
            funcs = [((c_void_p, c_void_p), self._interface), ((), self._count), ((), self._count)]
            if runtime:
                funcs += [((c_void_p, c_void_p), self._no_list), ((c_void_p,), self._no_name), ((c_void_p,), self._trust)]
            funcs += [(kinds, self._safely(do)) for kinds, do in does]
            made = [CALL(c_int32, c_void_p, *kinds)(do) for kinds, do in funcs]
            table = (c_void_p * len(made))(*(ctypes.cast(f, c_void_p).value for f in made))
            face = c_void_p(ctypes.addressof(table))
            self.held += [made, table, face]
            at = ctypes.addressof(face)
            for name in (iid, *([IUNKNOWN, *extra] if not self.faces else []), *([IINSPECTABLE] if runtime else [])):
                self.faces.setdefault(uuid.UUID(name).bytes_le, at)

    def at(self, iid):
        return self.faces[uuid.UUID(iid).bytes_le]

    def _interface(self, this, iid, out):
        if not out:
            return BAD_ARG
        at = self.faces.get(ctypes.string_at(iid, 16))
        c_void_p.from_address(out).value = at
        return OK if at else NO_INTERFACE

    def _count(self, this):
        return 2

    def _no_list(self, this, count, out):
        c_uint32.from_address(count).value = 0
        c_void_p.from_address(out).value = None
        return OK

    def _no_name(self, this, out):
        c_void_p.from_address(out).value = None
        return OK

    def _trust(self, this, out):
        c_int32.from_address(out).value = 0
        return OK

    def _safely(self, do):
        def call(this, *args):
            try:
                do(*args)
                return OK
            except Exception as ex:             # never into Windows
                if self.trouble is not None:
                    self.trouble.append(ex)
                return FAILED
        return call


def text(said):
    """A string as Windows Runtime wants it."""
    out = c_void_p()
    units = len(said.encode("utf-16-le")) // 2
    must(_combase.WindowsCreateString(ctypes.c_wchar_p(said), c_uint32(units), byref(out)), "a string")
    return out


# ---------------------------------------------------------------------------
# pages as pictures
# ---------------------------------------------------------------------------
class PageSize(ctypes.Structure):
    """Windows' PrintPageDescription: 1/96s of an inch"""
    _fields_ = [("wide", c_float), ("high", c_float), ("left", c_float), ("top", c_float), ("part_wide", c_float),
                ("part_high", c_float), ("dpi_x", c_uint32), ("dpi_y", c_uint32)]


def page_size(options, page=1):
    core = ask(options, I_OPTIONS)
    try:
        size = PageSize()
        must(method(core, 6, (c_uint32, c_void_p), page, byref(size)), "the paper")
    finally:
        let_go(core)
    if not (size.wide > 48 and size.high > 48):
        raise Trouble("the paper has no size")
    if size.part_wide < 24 or size.part_high < 24:          # it didn't say: all of it
        size.left = size.top = 0
        size.part_wide, size.part_high = size.wide, size.high
    return size


class _Texture(ctypes.Structure):
    _fields_ = [(n, c_uint32) for n in ("wide", "high", "levels", "many", "kind", "samples", "quality", "use", "bind",
                                        "cpu", "other")]


class _Filled(ctypes.Structure):
    _fields_ = [("at", c_void_p), ("row", c_uint32), ("slice", c_uint32)]


class _Bitmap(ctypes.Structure):
    _fields_ = [("kind", c_uint32), ("alpha", c_uint32), ("dpi_x", c_float), ("dpi_y", c_float), ("use", c_uint32),
                ("colours", c_void_p)]


class _Wide(ctypes.Structure):
    _fields_ = [("wide", c_uint32), ("high", c_uint32)]


class _Size(ctypes.Structure):
    _fields_ = [("wide", c_float), ("high", c_float)]


class _Box(ctypes.Structure):
    _fields_ = [(n, c_float) for n in ("left", "top", "right", "bottom")]


class _Control(ctypes.Structure):
    _fields_ = [("fonts", c_uint32), ("dpi", c_float), ("colours", c_uint32)]


class _Colour(ctypes.Structure):
    _fields_ = [(n, c_float) for n in "rgba"]


def _graphics():
    """Windows' drawing (the graphics chip's, or the processor's when that can't be used). -> ID3D11Device"""
    make = ctypes.WinDLL("d3d11").D3D11CreateDevice
    for driver in (1, 5):
        device = c_void_p()
        if make(None, driver, None, 0x20, None, 0, 7, byref(device), None, None) >= 0 and device:
            return device.value
    raise Trouble("no way to draw")


def _bgra(im):
    return im.convert("RGBA").tobytes("raw", "BGRA")


class Pages:
    """The document Windows asks for pages. sheets(size): the page pictures (PIL), each of the part of the
    paper that can be printed on, for a PageSize."""

    def __init__(self, sheets):
        self.sheets, self.trouble, self.asked = sheets, [], False
        self.target, self.device, self.size, self.made, self.made_for = None, None, None, [], None
        P, U, F = c_void_p, c_uint32, c_float
        self.source = Thing([
            (I_SOURCE, True, []),
            (I_PAGES, False, [((P, P), self.preview), ((P, P), self.document)]),
            (I_PREVIEW, False, [((U, P), self.paginate), ((U, F, F), self.page)])], trouble=self.trouble)

    def _get(self, size):
        key = tuple(getattr(size, n) for n, _ in size._fields_)
        if key != self.made_for:
            self.made, self.made_for = list(self.sheets(size)), key
        return self.made

    def _draws(self):
        if self.device is None:
            self.device = _graphics()
        return self.device

    # what Windows asks for
    def preview(self, package, out):
        c_void_p.from_address(out).value = None
        got = c_void_p()
        must(method(package, 4, (c_void_p, c_void_p, c_void_p), byref(guid(I_PREVIEW_TARGET)),
                    byref(guid(I_PREVIEW_TARGET)), byref(got)), "the preview")
        self.target = got.value
        c_void_p.from_address(out).value = self.source.at(I_PREVIEW)

    def paginate(self, page, options):
        self.size = page_size(options, page if 0 < page < FROM_ANY_PAGE else 1)
        many = len(self._get(self.size))
        must(method(self.target, 3, (c_int32, c_uint32), 0, many), "how many pages")
        must(method(self.target, 5, ()), "a new preview")

    def page(self, number, wide, high):
        if not (wide > 0 and high > 0) or self.size is None:
            raise Trouble("a preview before its paper")
        sheets = self._get(self.size)
        n = 1 if number == FROM_ANY_PAGE else number
        if not 1 <= n <= len(sheets):
            raise Trouble("no such page")
        im = preview_picture(sheets[n - 1], self.size, wide, high)
        data = _bgra(im)
        buf = ctypes.create_string_buffer(data, len(data))
        about = _Texture(im.width, im.height, 1, 1, 87, 1, 0, 0, 0x28, 0, 0)        # drawn on, and shown
        filled, texture = _Filled(ctypes.addressof(buf), im.width * 4, 0), c_void_p()
        must(method(self._draws(), 5, (c_void_p, c_void_p, c_void_p), byref(about), byref(filled), byref(texture)), "a picture")
        surface = None
        try:
            surface = ask(texture, I_SURFACE)
            must(method(self.target, 4, (c_uint32, c_void_p, c_float, c_float), number if number != FROM_ANY_PAGE else 1,
                        surface, DPI, DPI), "showing a page")
        finally:
            let_go(surface, texture)

    def document(self, options, package):
        """Every page, for the printer."""
        self.asked = True
        size = page_size(options)
        write_pages(self._get(size), size, package, self._draws())


DPI = 192.0         # of the preview: twice what it needs, so small print is sharp on any screen


def preview_picture(sheet, size, wide, high):
    """The whole page as it'll come out, as big as the preview (which is in 1/96s of an inch)."""
    from PIL import Image
    W, H = (max(1, min(4096, math.ceil(v * DPI / 96))) for v in (wide, high))
    im = Image.new("RGB", (W, H), "white")
    # the page fits the preview without being stretched
    k = min(W / size.wide, H / size.high)
    x, y = (W - size.wide * k) / 2, (H - size.high * k) / 2
    part = sheet.convert("RGB").resize((max(1, round(size.part_wide * k)), max(1, round(size.part_high * k))),
                                       Image.Resampling.LANCZOS)
    im.paste(part, (round(x + size.left * k), round(y + size.top * k)))
    return im


def write_pages(sheets, size, package, device):
    """Send the pages to the printer Windows gave us (an IPrintDocumentPackageTarget)."""
    P, U, F = c_void_p, c_uint32, c_float
    opened = []

    def new(result, out, what):
        must(result, what)
        opened.append(out.value)
        return out.value
    control = None
    try:
        dxgi = ask(device, I_DXGI)
        opened.append(dxgi)
        out = P()
        make = ctypes.WinDLL("d2d1").D2D1CreateFactory
        make.argtypes, make.restype = (c_uint32, P, P, P), c_int32
        factory = new(make(1, byref(guid(I_FACTORY)), None, byref(out)), out, "drawing")
        out = P()
        drawer = new(method(factory, 17, (P, P), dxgi, byref(out)), out, "a drawing device")
        out = P()
        create = _ole.CoCreateInstance
        create.argtypes, create.restype = (P, P, c_uint32, P, P), c_int32
        pictures = new(create(byref(guid(WIC)), None, 1, byref(guid(I_WIC)), byref(out)), out, "pictures")
        out = P()
        control = new(method(drawer, 5, (P, P, P, P), pictures, package, byref(_Control(0, 300.0, 1)), byref(out)), out,
                      "the printer")
        out = P()
        draw = new(method(drawer, 4, (c_uint32, P), 0, byref(out)), out, "somewhere to draw")
        for sheet in sheets:
            out = P()
            must(method(draw, 67, (P,), byref(out)), "a page")
            page, bitmap = out.value, P()
            try:
                data = _bgra(sheet)
                buf = ctypes.create_string_buffer(data, len(data))
                about = _Bitmap(87, 3, 96.0, 96.0, 0, None)         # every dot is solid
                must(method(draw, 57, (_Wide, P, U, P, P), _Wide(sheet.width, sheet.height), buf, sheet.width * 4,
                            byref(about), byref(bitmap)), "a page's picture")
                method(draw, 74, (P,), page, gives=None)
                method(draw, 48, (), gives=None)
                method(draw, 47, (P,), byref(_Colour(1, 1, 1, 1)), gives=None)
                where = _Box(size.left, size.top, size.left + size.part_wide, size.top + size.part_high)
                method(draw, 26, (P, P, F, U, P), bitmap, byref(where), 1.0, 1, None, gives=None)
                must(method(draw, 49, (P, P), None, None), "drawing a page")
                method(draw, 74, (P,), None, gives=None)
                must(method(page, 5, ()), "finishing a page")
                must(method(control, 3, (P, _Size, P, P, P), page, _Size(size.wide, size.high), None, None, None),
                     "sending a page")
            finally:
                let_go(bitmap, page)
        must(method(control, 4, ()), "finishing")
    finally:
        let_go(*reversed(opened))


# ---------------------------------------------------------------------------
# the print window
# ---------------------------------------------------------------------------
class _Message(ctypes.Structure):
    _fields_ = [("window", c_void_p), ("message", c_uint32), ("w", c_void_p), ("l", c_void_p), ("time", c_uint32),
                ("x", c_int32), ("y", c_int32), ("more", c_uint32)]


def _window(owner):
    """Windows only opens its print window over a window of this program's own. This one can't be seen. It
    covers Transcribe's and belongs to it, so the print window opens there and stays in front."""
    P, I, U = c_void_p, c_int32, c_uint32
    for name, gives, takes in (
            ("IsWindow", I, (P,)), ("GetWindowRect", I, (P, P)), ("ShowWindow", I, (P, I)),
            ("SetForegroundWindow", I, (P,)), ("DestroyWindow", I, (P,)), ("SetLayeredWindowAttributes", I, (P, U, ctypes.c_ubyte, U)),
            ("CreateWindowExW", P, (U, ctypes.c_wchar_p, ctypes.c_wchar_p, U, I, I, I, I, P, P, P, P)),
            ("PeekMessageW", I, (P, P, U, U, U)), ("TranslateMessage", I, (P,)), ("DispatchMessageW", ctypes.c_ssize_t, (P,)),
            ("MsgWaitForMultipleObjects", U, (U, P, I, U, U))):
        fn = getattr(_user, name)
        fn.restype, fn.argtypes = gives, takes
    r = (ctypes.c_long * 4)(200, 150, 1100, 850)
    if owner and _user.IsWindow(owner):
        _user.GetWindowRect(owner, byref(r))
    else:
        owner = None
    # WS_EX_LAYERED | WS_EX_TOOLWINDOW (nothing on the taskbar), WS_POPUP
    w = _user.CreateWindowExW(0x80080, "STATIC", "Transcribe", 0x80000000, r[0], r[1], max(400, r[2] - r[0]),
                              max(300, r[3] - r[1]), owner, None, None, None)
    if not w:
        raise Trouble("no window")
    _user.SetLayeredWindowAttributes(w, 0, 1, 2)
    _user.ShowWindow(w, 5)
    _user.SetForegroundWindow(w)
    return w


def _wait(until, most=None):
    """Windows' messages, until this says so."""
    m, end = _Message(), time.monotonic() + most if most else None
    while not until():
        while _user.PeekMessageW(byref(m), None, 0, 0, 1):
            _user.TranslateMessage(byref(m))
            _user.DispatchMessageW(byref(m))
        if until():
            break
        if end and time.monotonic() > end:
            return False
        _user.MsgWaitForMultipleObjects(0, None, 0, 50, 0x4FF)
    return True


def show(title, sheets, owner=0):
    """Open Windows' print window, with these pages (see Pages), and wait until they're done with it.
    -> "printed" or "canceled". Trouble: it can't be used, and nothing was printed. NotSent: nothing was
    printed, perhaps because they canceled. RuntimeError: the printing failed part way."""
    if os.name != "nt" or sys.getwindowsversion().build < 10240:
        raise Trouble("not on this Windows")
    P = c_void_p
    for fn in (_combase.WindowsCreateString, _combase.WindowsDeleteString, _combase.RoGetActivationFactory):
        fn.restype = c_int32
    _combase.RoInitialize(0)
    window = _window(owner)
    pages, done, opened = Pages(sheets), [], []
    held = []

    def completed(task, args):
        got = c_int32()
        about = ask(args, I_COMPLETED)
        must(method(about, 6, (P,), byref(got)), "how it went")
        let_go(about)
        done.append(COMPLETED.get(got.value, "failed"))

    def source(args):
        must(method(args, 7, (P,), pages.source.at(I_SOURCE)), "the pages")

    def requested(manager, args):
        about, request, task, name = ask(args, I_REQUESTED), P(), P(), text(title[:100] or "Recipe")
        try:
            must(method(about, 6, (P,), byref(request)), "the request")
            made = Thing([(I_SOURCE_HANDLER, False, [((P,), source)])], agile=True, trouble=pages.trouble)
            must(method(request, 7, (P, P, P), name, made.at(I_SOURCE_HANDLER), byref(task)), "a print job")
            opened.append(True)
            ended, token = Thing([(H_COMPLETED, False, [((P, P), completed)])], agile=True, trouble=pages.trouble), c_int64()
            must(method(task, 15, (P, P), ended.at(H_COMPLETED), byref(token)), "knowing when it's done")
            held.append(task.value)
        finally:
            let_go(request, about)
            _combase.WindowsDeleteString(name)
    factory, manager, showing, info = P(), P(), P(), None
    name = text(PRINT_MANAGER)
    try:
        must(_combase.RoGetActivationFactory(name, byref(guid(I_MANAGER_FOR_WINDOW)), byref(factory)), "Windows' printing")
        must(method(factory, 6, (P, P, P), window, byref(guid(I_MANAGER)), byref(manager)), "printing from this window")
        asked, token = Thing([(H_REQUESTED, False, [((P, P), requested)])], agile=True, trouble=pages.trouble), c_int64()
        must(method(manager, 6, (P, P), asked.at(H_REQUESTED), byref(token)), "being asked for pages")
        _wait(lambda: False, 0.2)           # its window is really there first
        must(method(factory, 7, (P, P, P), window, byref(guid(ASYNC_YES)), byref(showing)), "opening the print window")
        info = ask(showing, I_ASYNC_INFO)

        def state():
            got = c_int32()
            method(info, 7, (P,), byref(got))
            return got.value                # 0: still opening, 1: open, 2: canceled, 3: an error
        if not _wait(lambda: state() != 0 or done, 30) or state() > 1:
            raise Trouble("the print window didn't open")
        yes = ctypes.c_ubyte()
        if state() == 1 and (method(showing, 8, (P,), byref(yes)) < 0 or not yes.value) and not done:
            raise Trouble("the print window said no")
        if not _wait(lambda: opened or done, 20):
            raise Trouble("the print window didn't ask for anything")
        _wait(lambda: done)
        if done[0] == "failed":
            if not pages.asked:
                raise NotSent("stopped before any pages")
            raise RuntimeError("; ".join(map(str, pages.trouble[:3])) or "the printer said it failed")
        return done[0]
    finally:
        _combase.WindowsDeleteString(name)
        let_go(info, showing, manager, factory)
        _user.DestroyWindow(window)
