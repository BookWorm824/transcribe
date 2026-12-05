"""All of the AI on the graphics card, only when it surely fits (2026-12-05: an 8 GB card wrote 30 a second with some of
it on the processor, 56 with all of it on the card). On a smaller card, another make, or when Ollama says no, it's
asked as before. No real AI: Ollama's answers are made up here."""
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import handwriting as H  # noqa: E402


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def ollama(monkeypatch):
    """What was asked, and what Ollama says it has loaded."""
    state = {"asked": [], "loaded": [], "fail": 0}

    def api(path, payload=None, timeout=10):
        if path == "/api/ps":
            return Answer(json.dumps({"models": state["loaded"]}).encode())
        state["asked"].append(json.loads(json.dumps(payload)))
        if state["fail"]:
            state["fail"] -= 1
            raise urllib.error.HTTPError("x", 500, "error", {}, io.BytesIO(b"unable to allocate CUDA buffer"))
        return Answer(json.dumps({"message": {"content": "ok"}, "done_reason": "stop"}).encode())
    monkeypatch.setattr(H.ai, "_api", api)
    monkeypatch.setattr(H.ai, "start_ollama", lambda: True)
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    monkeypatch.setitem(H._WHOLE, "no", False)
    return state


def gpu(answers):
    return [a["options"].get("num_gpu") for a in answers]


def test_all_of_it_on_a_big_enough_card(ollama, monkeypatch):
    monkeypatch.setattr(H, "_free_on_card", lambda: 7900)
    assert H.ask_ai("hi", None, None, 6144, 100) == ("ok", False)
    assert gpu(ollama["asked"]) == [999]


@pytest.mark.parametrize("free,ctx", [(5800, 6144), (0, 6144), (7900, 10240), (7900, 8192)])
def test_as_before_when_it_might_not_fit(ollama, monkeypatch, free, ctx):
    """A 6 GB card, a card that isn't NVIDIA, or more room than is known to fit."""
    monkeypatch.setattr(H, "_free_on_card", lambda: free)
    H.ask_ai("hi", None, None, ctx, 100)
    assert gpu(ollama["asked"]) == [None]


def test_already_all_on_the_card(ollama, monkeypatch):
    """Then the card has less free, because the AI is using it: that's fine."""
    monkeypatch.setattr(H, "_free_on_card", lambda: 900)
    ollama["loaded"] = [{"name": H.MODEL, "size": 6_600_000_000, "size_vram": 6_600_000_000}]
    H.ask_ai("hi", None, None, 6144, 100)
    ollama["loaded"] = [{"name": H.MODEL, "size": 6_600_000_000, "size_vram": 5_300_000_000}]
    H.ask_ai("hi", None, None, 6144, 100)
    assert gpu(ollama["asked"]) == [999, None]


def test_if_ollama_says_no_it_asks_as_before_from_then_on(ollama, monkeypatch):
    monkeypatch.setattr(H, "_free_on_card", lambda: 7900)
    ollama["fail"] = 1
    assert H.ask_ai("hi", None, None, 6144, 100) == ("ok", False)
    assert gpu(ollama["asked"]) == [999, None]
    H.ask_ai("hi", None, None, 6144, 100)
    assert gpu(ollama["asked"]) == [999, None, None]


def test_how_much_is_free(monkeypatch):
    class R:
        returncode, stdout = 0, "7712\n"
    monkeypatch.setattr(H.subprocess, "run", lambda *a, **k: R())
    assert H._free_on_card() == 7712
    monkeypatch.setattr(H.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    assert H._free_on_card() == 0
