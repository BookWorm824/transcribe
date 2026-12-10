"""Which AI reads: the big one where all of it fits on the graphics card, else the small one (1.12.0).
Pages read and corrected before are found whichever of the two reads now. Run with a Python that has pytest."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import handwriting as H  # noqa: E402
from test_handwriting import apart, pic  # noqa: E402,F401


def test_an_8_gb_card_gets_the_big_ai_and_a_6_gb_card_or_none_the_small_one(monkeypatch):
    monkeypatch.delenv("TRANSCRIBE_MODEL", raising=False)
    for mb, want in ((8151, H.BIG_AI), (12288, H.BIG_AI), (6144, H.SMALL_AI), (4096, H.SMALL_AI), (0, H.SMALL_AI)):
        monkeypatch.setattr(H, "_card_mb", lambda mb=mb: mb)
        assert H.pick_model() == want, mb


def test_a_chosen_ai_wins(monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_MODEL", "some-other:7b")
    monkeypatch.setattr(H, "_card_mb", lambda: 8151)
    assert H.pick_model() == "some-other:7b"


def test_the_card_is_read_from_nvidia_smi_and_nothing_breaks_without_it(monkeypatch):
    class R:
        returncode, stdout = 0, "6144\n8151\n"
    monkeypatch.setattr(H.subprocess, "run", lambda *a, **k: R())
    assert H._card_mb() == 8151

    def gone(*a, **k):
        raise FileNotFoundError("nvidia-smi")
    monkeypatch.setattr(H.subprocess, "run", gone)
    assert H._card_mb() == 0
    R.returncode = 1
    monkeypatch.setattr(H.subprocess, "run", lambda *a, **k: R())
    assert H._card_mb() == 0


def test_a_page_corrected_with_the_big_ai_comes_back_when_the_small_one_reads(tmp_path, monkeypatch):
    p = H.pages_of([pic(tmp_path / "a.png")])[0]
    H.KEPT.mkdir(parents=True)
    key = hashlib.sha1("|".join((p.file_id, "0", H.BIG_AI, H.PROMPT)).encode()).hexdigest()
    (H.KEPT / (key + ".json")).write_text('{"text": "my words", "note": "", "turn": 0, "from": "1.6.0"}',
                                          encoding="utf8")
    monkeypatch.setattr(H, "MODEL", H.SMALL_AI)
    p = H.pages_of([pic(tmp_path / "a.png")])[0]
    p.kind = "text"
    assert p.load() and p.text == "my words"
    p.text = "my words, fixed"
    p.save()
    assert [f.name for f in H.KEPT.iterdir()] == [key + ".json"]      # kept in the same place


def test_another_ai_keeps_its_pages_apart(monkeypatch):
    monkeypatch.setattr(H, "MODEL", "some-other:7b")
    assert H.key_model() == "some-other:7b"
    monkeypatch.setattr(H, "MODEL", H.SMALL_AI)
    assert H.key_model() == H.BIG_AI


def test_the_download_size_asked_about_is_the_ai_this_pc_gets():
    assert H.AI_SIZES[H.SMALL_AI][1] < 4 <= H.AI_SIZES[H.BIG_AI][1]
    assert (H.MODEL_GB, H.DOWNLOAD_GB) == H.AI_SIZES.get(H.MODEL, (6.2, 6.2))
    src = (ROOT / "Transcribe.pyw").read_text("utf8")
    assert src.count("{hand.DOWNLOAD_GB:.0f} GB") == 2 and "hand.MODEL_GB:.0f" not in src
