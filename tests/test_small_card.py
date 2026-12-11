"""The small AI on a small card (1.12.2): all of it on the card while that leaves room for other programs, and
Ollama places it again when a browser (or anything) needs the room. No real AI: Ollama's answers are made up."""
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import handwriting as H  # noqa: E402

MB = 1048576


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def card(monkeypatch):
    """A 6 GB card (a GTX 1660 Ti, 2026-12-10): the small AI, 4.9 GB at 10240, 64% on the
    card, 2308 MB free."""
    state = {"asked": [], "loaded": [], "free": 2308, "fail": 0}

    def api(path, payload=None, timeout=10):
        if path == "/api/ps":
            return Answer(json.dumps({"models": state["loaded"]}).encode())
        state["asked"].append(json.loads(json.dumps(payload)))
        if state["fail"]:
            state["fail"] -= 1
            raise urllib.error.HTTPError("x", 500, "error", {}, io.BytesIO(b"unable to allocate CUDA buffer"))
        return Answer(json.dumps({"message": {"content": "ok"}, "done_reason": "stop"}).encode())
    monkeypatch.setattr(H, "MODEL", H.SMALL_AI)
    monkeypatch.setattr(H.ai, "_api", api)
    monkeypatch.setattr(H.ai, "start_ollama", lambda: True)
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    monkeypatch.setitem(H._WHOLE, "no", False)
    monkeypatch.setitem(H._WHOLE, "put", False)
    monkeypatch.setattr(H, "_free_on_card", lambda: state["free"])
    return state


def loaded(on_card_mb, size_mb=4673, ctx=10240):
    return [{"name": H.SMALL_AI, "size": size_mb * MB, "size_vram": on_card_mb * MB, "context_length": ctx}]


def gpu(card):
    return [a["options"].get("num_gpu") for a in card["asked"]]


def test_first_time_ollama_places_it(card):
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [None]


def test_then_all_of_it_goes_on_the_card_when_it_leaves_room(card):
    card["loaded"], card["free"] = loaded(2990), 2040   # as that card was later: 357 left for other programs
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [999]


def test_not_when_it_would_leave_too_little(card):
    card["loaded"], card["free"] = loaded(2990), 1900      # 217 left: a browser would have no room
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [None]


def test_a_browser_opened_so_it_makes_room_and_takes_it_back_later(card, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(H.time, "time", lambda: now[0])
    card["loaded"], card["free"] = loaded(4673), 357       # all on the card (put there by asking), 357 free
    H._WHOLE["put"] = True
    H.ask_ai("hi", None, None, 10240, 100)
    card["free"] = 200                                       # a browser took some: still enough
    H.ask_ai("hi", None, None, 10240, 100)
    card["free"] = 100                                       # took more: Ollama places it again
    H.ask_ai("hi", None, None, 10240, 100)
    card["loaded"], card["free"] = loaded(3000), 2000        # as Ollama placed it: 327 would be spare again
    H.ask_ai("hi", None, None, 10240, 100)                   # but not back and forth: it waits
    now[0] += 601
    card["free"] = 2400                                      # the browser closed
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [999, 999, None, None, 999]


def test_more_room_asked_for_needs_more_of_the_card(card):
    card["loaded"], card["free"] = loaded(4673, ctx=10240), 550
    H._WHOLE["put"] = True
    H.ask_ai("hi", None, None, 10240, 100)
    H.ask_ai("hi", None, None, 12288, 100)                   # about 300 more: 250 left isn't enough
    assert gpu(card) == [999, None]


def test_if_it_doesnt_fit_after_all_it_waits_ten_minutes_before_trying_again(card, monkeypatch):
    card["loaded"], card["fail"] = loaded(2990), 1
    now = [1000.0]
    monkeypatch.setattr(H.time, "time", lambda: now[0])
    assert H.ask_ai("hi", None, None, 10240, 100) == ("ok", False)
    H.ask_ai("hi", None, None, 10240, 100)
    now[0] += 601
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [999, None, None, 999]


def test_put_there_by_ollama_itself_it_isnt_loaded_again(card):
    card["loaded"], card["free"] = loaded(4673), 2000       # a card with room: Ollama put it all there
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [None]


def test_no_nvidia_card_or_ollama_says_nothing(card):
    card["loaded"], card["free"] = loaded(2990), 0
    H.ask_ai("hi", None, None, 10240, 100)
    card["loaded"], card["free"] = [{"name": H.SMALL_AI}], 2308
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [None, None]


def test_the_big_ai_is_as_before(card, monkeypatch):
    monkeypatch.setattr(H, "MODEL", H.BIG_AI)
    card["free"] = 7900
    H.ask_ai("hi", None, None, 6144, 100)
    H.ask_ai("hi", None, None, 10240, 100)
    assert gpu(card) == [999, None]


def test_one_line_answers_only_when_asked(card):
    """1.12.8: printed tables ask for one-line answers (as right on the answer key, and faster); nothing else does."""
    form = {"type": "object"}
    H.ask_ai("Read it.", None, form, 10240, 100, compact=True)
    H.ask_ai("Read it.", None, form, 10240, 100)
    H.ask_ai("Read it.", None, None, 10240, 100, compact=True)       # no form: nothing to lay out
    said = [a["messages"][0]["content"] for a in card["asked"]]
    assert said == ["Read it. " + H.COMPACT_ASK, "Read it.", "Read it."]
