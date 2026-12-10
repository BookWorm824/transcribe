"""Transcribe's little writer (writer.py; the owner, 2026-12-10: "could we modify him so it looks like he
is writing"): the cleaning apps' little cleaner with a giant pencil, leaving wavy words like the logo's."""
import os
import random
import sys
import tkinter as tk

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import writer as W  # noqa: E402


def test_he_and_his_pencil_are_drawn():
    pic = np.full((120, 120, 3), 40, np.uint8)
    W.draw(pic, 40, 100, 80, W.sweeping(0.3), 1)
    yellow = (pic[..., 0] > 200) & (pic[..., 1] > 150) & (pic[..., 2] < 90)
    assert yellow.sum() > 40                       # the pencil's paint
    assert (pic != 40).any(axis=2).sum() > 1500   # and him


def test_a_word_appears_as_it_is_written_then_fades():
    def ink(age):
        pic = np.zeros((40, 80, 3), np.uint8)
        W.draw_puffs(pic, [(60, 30, age, 1, None)], 60)
        return int((pic.mean(axis=2) > 60).sum())
    early, written, late = ink(0.0), ink(W.WRITING * W.WORD), ink(W.PUFF_LIFE * 0.999)
    assert 0 < early < written and late < written


def test_writing_leaves_words_and_paused_he_stops():
    w = W.Walker(400, rng=random.Random(1))
    words = 0
    for _ in range(W.FPS * 30):
        before = len(w.puffs)
        w.step(1 / W.FPS)
        words += len(w.puffs) > before
    assert words >= 3
    w.paused = True
    x, y = w.x, w.y
    for _ in range(W.FPS * 2):
        w.step(1 / W.FPS)
    assert (w.x, w.y) == (x, y) and w.mode() == "pause"


def test_every_picture_is_drawn_once():
    pics = W.all_pictures(40, W.outfit())
    assert ("puff", 0, 1) in pics and ("puff", W.PUFF_STEPS - 1, -1) in pics
    assert all(p.shape[2] == 4 for p, _, _ in pics.values())


def test_on_the_working_page_he_plays_and_stops_with_the_page():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no screen")
    root.attributes("-alpha", 0.0)           # see-through: nothing shows on her screen
    import logo as L
    paused = [False]
    cv = L.put_logo(root, "cleanread.ico", "#f4f1ea", L.WORKING_LOGO, sweeper=True, paused=lambda: paused[0])
    root.update()
    assert cv is not None and cv.sweeper.running and cv.sweeper.pictures
    for _ in range(20):
        root.after(50)
        root.update()
    paused[0] = True
    for _ in range(10):
        root.after(50)
        root.update()
    assert cv.sweeper.walker.paused
    cv.master.destroy()
    root.update()
    assert not cv.sweeper.running
    root.destroy()


def test_now_and_then_a_real_word_left_to_be_read():
    """The owner, 2026-12-10, "a real word now and then": in handwriting, and he walks on after writing it."""
    if W.word_mask("Hi!", 60) is None:
        pytest.skip("no handwriting font")
    w = W.Walker(400, rng=random.Random(2))
    seen = set()
    for _ in range(W.FPS * 120):
        w.step(1 / W.FPS)
        seen |= {r for *_, r in w.puffs if r}
    assert seen and seen <= set(W.REAL_WORDS)
    pic = np.zeros((60, 120, 3), np.uint8)
    W.draw_puffs(pic, [(110, 50, W.WRITING * W.WORD, 1, "yes")], 60)
    assert (pic.mean(axis=2) > 100).sum() > 60
    pics = W.all_pictures(50, W.outfit())
    assert ("real", "Hi!", 0) in pics
