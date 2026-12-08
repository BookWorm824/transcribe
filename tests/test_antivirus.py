"""No Transcribe.exe where another antivirus is in charge (the owner, 2026-12-08, in CleanView
Save: AVG held the app's own .exe in its sandbox for about 10 seconds; "skip the exe", "for all
programs"). Then Transcribe runs under Python's own signed pythonw.exe."""
import importlib.machinery
import importlib.util
import os
import time
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows only")


@pytest.fixture
def lm():
    loader = importlib.machinery.SourceFileLoader("tr_launcher_av", str(ROOT / "launcher.pyw"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tr_launcher_av", loader))
    loader.exec_module(mod)
    return mod


def _av(lm, tmp_path, monkeypatch, out):
    monkeypatch.delenv("TRANSCRIBE_ANTIVIRUS", raising=False)
    with mock.patch("subprocess.run", return_value=mock.Mock(stdout=out)) as run:
        return lm.other_antivirus(tmp_path / "antivirus.txt"), run


def test_no_own_exe_when_another_antivirus_is_in_charge(lm, monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_ANTIVIRUS", "AVG Antivirus")
    with mock.patch.object(lm, "_smart_app_control_off", return_value=True), \
            mock.patch.object(lm, "make_own_exe") as make, \
            mock.patch.object(lm.sys, "executable", r"C:\venv\Scripts\pythonw.exe"), \
            mock.patch("subprocess.Popen") as popen:
        lm.start_app()
        make.assert_not_called()
        assert popen.call_args[0][0][0] == r"C:\venv\Scripts\pythonw.exe"
    monkeypatch.setenv("TRANSCRIBE_ANTIVIRUS", "")
    with mock.patch.object(lm, "_smart_app_control_off", return_value=True), \
            mock.patch.object(lm, "make_own_exe", return_value=None) as make, \
            mock.patch.object(lm.sys, "executable", r"C:\venv\Scripts\pythonw.exe"), \
            mock.patch("subprocess.Popen"):
        lm.start_app()
        make.assert_called_once()


def test_an_old_trial_doesnt_count_while_defender_is_on(lm, tmp_path, monkeypatch):
    assert _av(lm, tmp_path, monkeypatch, "defender=yes\nMcAfee VirusScan\n")[0] == []


def test_another_antivirus_is_found_and_kept_two_days(lm, tmp_path, monkeypatch):
    assert _av(lm, tmp_path, monkeypatch, "defender=no\nAVG Antivirus\n")[0] == ["AVG Antivirus"]
    with mock.patch("subprocess.run") as run:
        assert lm.other_antivirus(tmp_path / "antivirus.txt") == ["AVG Antivirus"]
        run.assert_not_called()
    old = time.time() - 3 * 86400
    os.utime(tmp_path / "antivirus.txt", (old, old))
    names, run = _av(lm, tmp_path, monkeypatch, "defender=yes\n")
    run.assert_called_once()
    assert names == []


def test_a_check_that_cant_tell_changes_nothing(lm, tmp_path, monkeypatch):
    assert _av(lm, tmp_path, monkeypatch, "")[0] == []
    with mock.patch("subprocess.run", side_effect=OSError("no powershell")):
        assert lm.other_antivirus(tmp_path / "antivirus.txt") == []
    assert not (tmp_path / "antivirus.txt").exists()
