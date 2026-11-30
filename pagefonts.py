# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: the font and size people can choose for a page before they save or print it (the owner,
2026-11-30: "can we had an adjust to change font size before saving", "maybe font and bold choice").
All of these come with Windows, and only the ones on this PC are offered."""
import os
from pathlib import Path

FOLDER = Path(os.environ.get("WINDIR") or r"C:\Windows") / "Fonts"
# its normal, bold, italic, and bold italic files
FONTS = {
    "Georgia": ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),
    "Times New Roman": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "Cambria": ("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
    "Palatino Linotype": ("pala.ttf", "palab.ttf", "palai.ttf", "palabi.ttf"),
    "Arial": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "Calibri": ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
    "Segoe UI": ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    "Verdana": ("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
    "Trebuchet MS": ("trebuc.ttf", "trebucbd.ttf", "trebucit.ttf", "trebucbi.ttf"),
    "Comic Sans MS": ("comic.ttf", "comicbd.ttf", "comici.ttf", "comicz.ttf"),
    "Courier New": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf")}
# what a page has until they choose. The size is the normal text's (the owner, 2026-11-30: "make default
# text size 14 on save page")
FONT, SIZE = "Georgia", 14
DRAWN_AT = 11       # the size every style's own size was worked out for: others grow or shrink from it
SIZES = (8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 24, 28)


def here():
    """The fonts on this PC. The usual one is always offered."""
    return [n for n, files in FONTS.items() if n == FONT or all((FOLDER / f).exists() for f in files)]


def chosen(font=None, size=None):
    """What to use for these choices: the usual one for anything that isn't a choice."""
    try:
        size = int(size)
    except (TypeError, ValueError):
        size = SIZE
    return (font if font in here() else FONT), (size if size in SIZES else SIZE)
