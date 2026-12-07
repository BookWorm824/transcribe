# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""1.11.1: the taskbar and title bar get the icon's own small pictures, not Tk's 32-px one shrunk (the owner,
2026-12-05: "the logo is still fuzzier than others")."""
import ctypes
import json
import sys
import tkinter as tk
from ctypes import wintypes as w
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import logo as LOGO  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows icons")

user = ctypes.WinDLL("user32")
gdi = ctypes.WinDLL("gdi32")
user.SendMessageW.restype = w.HANDLE
user.SendMessageW.argtypes = [w.HWND, ctypes.c_uint, w.WPARAM, w.LPARAM]
user.GetIconInfo.argtypes = [w.HANDLE, ctypes.c_void_p]
gdi.GetObjectW.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p]
gdi.DeleteObject.argtypes = [w.HANDLE]
user.GetDpiForWindow.argtypes = [w.HWND]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", w.BOOL), ("x", w.DWORD), ("y", w.DWORD), ("mask", w.HBITMAP), ("color", w.HBITMAP)]


class BITMAP(ctypes.Structure):
    _fields_ = [("t", w.LONG), ("w", w.LONG), ("h", w.LONG), ("wb", w.LONG), ("p", w.WORD), ("b", w.WORD),
                ("bits", ctypes.c_void_p)]


def icon_size(hwnd, big):
    h = user.SendMessageW(hwnd, 0x7F, 1 if big else 0, 0)                 # WM_GETICON
    ii = ICONINFO()
    assert h and user.GetIconInfo(h, ctypes.byref(ii))
    bm = BITMAP()
    gdi.GetObjectW(ii.color or ii.mask, ctypes.sizeof(bm), ctypes.byref(bm))
    gdi.DeleteObject(ii.color)
    gdi.DeleteObject(ii.mask)
    return bm.w


@pytest.fixture(scope="module")
def root():
    r = tk.Tk()                     # one Tk for the file: making several in a row can fail
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def win(root):
    top = tk.Toplevel(root)
    top.geometry("120x80+0+0")
    top.update()
    yield top
    top.destroy()


def test_tk_alone_gives_the_taskbar_the_32_px_picture(win):
    """Why it was fuzzy: Tk's own taskbar icon is the 32-px picture, so Windows shrinks it to 24."""
    win.iconbitmap(str(ROOT / "cleanread.ico"))
    hwnd = int(win.wm_frame(), 16)
    assert icon_size(hwnd, True) == 32


def test_set_icon_gives_the_sharp_small_pictures(win):
    assert LOGO.set_icon(win, "cleanread.ico", again=())
    hwnd = int(win.wm_frame(), 16)
    scale = (user.GetDpiForWindow(hwnd) or 96) / 96
    assert icon_size(hwnd, True) == round(24 * scale)
    assert icon_size(hwnd, False) == round(16 * scale)


def test_set_again_keeps_them_sharp_and_reuses_the_handles(win):
    LOGO.set_icon(win, "cleanread.ico", again=())
    n = len(LOGO._ICONS)
    LOGO.set_icon(win, "cleanread.ico", again=())          # set again, as it is after 0.5 and 3 seconds
    hwnd = int(win.wm_frame(), 16)
    assert len(LOGO._ICONS) == n
    assert icon_size(hwnd, True) < 32


def test_no_icon_file_is_no_trouble(win, tmp_path):
    assert LOGO.sharp_icon(win, str(tmp_path / "missing.ico")) is None


def test_the_icon_has_the_small_pictures_and_the_version_is_bumped():
    from PIL import Image
    sizes = Image.open(ROOT / "cleanread.ico").info["sizes"]
    assert {(16, 16), (24, 24), (32, 32), (48, 48)} <= set(sizes)
    v = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    assert tuple(int(x) for x in v["version"].split(".")) >= (1, 11, 1)
    assert "logo.py" in v["files"]
