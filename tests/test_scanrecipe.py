"""Scanning, with stand-in scanners in place of Windows' (the rest of the PowerShell is the real one).
No scanner was here to try: these follow how Windows' scanning (WIA) says scanners answer."""
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import handwriting as H  # noqa: E402
import layouts as Y  # noqa: E402
import scanrecipe as C  # noqa: E402

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows' scanning")

# New-Object gives this instead of Windows' scanning. $fake: what each test changes.
FAKE = r"""
$global:log = $env:TR_LOG
function Note($x) { if ($global:log) { [IO.File]::AppendAllText($global:log, $x + [Environment]::NewLine) } }
function Make-Prop($id, $value, $refuse, $max) {
    $p = [pscustomobject]@{ PropertyID = $id; V = $value; Refuse = $refuse; SubType = $(if ($max) { 1 } else { 0 }); SubTypeMax = $max }
    $p | Add-Member ScriptProperty Value { $this.V } {
        if ($this.Refuse -contains $args[0]) { throw [Runtime.InteropServices.COMException]::new('no', -2147024809) }
        $this.V = $args[0]; Note ('set ' + $this.PropertyID + '=' + $args[0])
    }
    $p
}
function Fail($code) { throw [Runtime.InteropServices.COMException]::new('scanner', [Convert]::ToInt32($code, 16)) }
function New-Object {
    if ($args -notcontains 'WIA.DeviceManager' -and $args -notcontains '-ComObject') {
        return Microsoft.PowerShell.Utility\New-Object @args
    }
    $all = foreach ($d in $fake.devices) {
        $info = [pscustomobject]@{ Type = $d.type; DeviceID = $d.id; Properties = @(Make-Prop 7 $d.name) }
        $info | Add-Member ScriptMethod Connect {
            Note ('connect ' + $this.DeviceID)
            if ($fake.connect) { Fail $fake.connect }
            $item = [pscustomobject]@{ N = 0; Properties = @(
                (Make-Prop 6146 0), (Make-Prop 6147 75 $fake.refuse), (Make-Prop 6148 75), (Make-Prop 6149 9), (Make-Prop 6150 9),
                (Make-Prop 6151 10 $null $fake.max), (Make-Prop 6152 10)) }
            $item | Add-Member ScriptMethod Transfer {
                param($format)
                $this.N++
                Note ('transfer ' + $this.N + ' ' + $format)
                if ($fake.wait) { Start-Sleep -Seconds $fake.wait }
                if ($fake.at -eq $this.N) { Fail $fake.fail }
                if ($fake.sheets -and $this.N -gt $fake.sheets) { Fail '80210003' }
                $image = [pscustomobject]@{ N = $this.N }
                $image | Add-Member ScriptMethod SaveFile {
                    param($path)
                    [IO.File]::Copy((Join-Path $env:TR_FAKE_PAGES ([string]$this.N + '.bmp')), $path)
                }
                $image
            }
            $items = [pscustomobject]@{ The = $item }
            $items | Add-Member ScriptMethod Item { param($n) if ($n -ne 1) { throw 'item' }; $this.The }
            [pscustomobject]@{ Items = $items; Properties = @(
                (Make-Prop 3074 8500), (Make-Prop 3075 11700), (Make-Prop 3086 $fake.has), (Make-Prop 3087 $fake.ready),
                (Make-Prop 3088 0), (Make-Prop 3096 0)) }
        }
        $info
    }
    [pscustomobject]@{ DeviceInfos = @($all) }
}
"""
ONE = "@{ type = 1; id = '{one}'; name = 'Kitchen Scanner é' }"
CAMERA = "@{ type = 2; id = '{cam}'; name = 'A camera' }"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    pages, log = tmp_path / "pages", tmp_path / "log.txt"
    pages.mkdir()
    for n in range(1, 5):
        Image.new("RGB", (40 + n, 60), (n * 50, 0, 0)).save(pages / f"{n}.bmp")
    monkeypatch.setenv("TR_FAKE_PAGES", str(pages))
    monkeypatch.setenv("TR_LOG", str(log))

    def set_up(devices=(CAMERA, ONE), **kw):
        kw = {"has": 2, "ready": 0, **kw}
        parts = ["devices = @(" + ", ".join(devices) + ")"] + [
            f"{k} = " + (f"'{v}'" if isinstance(v, str) and not v.startswith("@") else str(v)) for k, v in kw.items()]
        monkeypatch.setattr(C, "BEFORE", "$fake = @{ " + "; ".join(parts) + " }\n" + FAKE.replace('"', "'"))
        log.unlink(missing_ok=True)
        return lambda: log.read_text("utf8").splitlines() if log.exists() else []
    return set_up


def test_the_script_can_go_on_a_command_line():
    assert '"' not in C.SCRIPT and len(C.SCRIPT) < 20000 and C.BEFORE == ""


def test_scanners_are_listed_and_cameras_are_not(fake):
    fake()
    assert C.scanners() == [{"id": "{one}", "name": "Kitchen Scanner é"}]
    fake(devices=(CAMERA,))
    assert C.scanners() == []


def test_the_only_or_the_remembered_one_is_used_and_otherwise_they_choose():
    a, b = {"id": "a", "name": "A"}, {"id": "b", "name": "B"}
    assert C.choose([a]) == a and C.choose([a, b], "b") == b and C.choose([a], "gone") == a
    for remembered in ("", "gone"):
        with pytest.raises(C.NeedChoice) as ex:
            C.choose([a, b], remembered)
        assert ex.value.found == [a, b]
    with pytest.raises(H.HandError, match="No scanner was found"):
        C.choose([], "a")


def test_the_whole_glass_is_scanned_once_in_colour(fake, tmp_path):
    did, seen = fake(has=3, ready=0), []
    files, trouble = C.scan({"id": "{one}"}, tmp_path / "Scans", lambda f, m: seen.append(m))
    assert len(files) == 1 and not trouble and seen[0] == "Scanning…"
    f = Path(files[0])
    assert f.parent.name == "Scans" and f.name.startswith("Scan ") and f.suffix == ".jpg" and "page" not in f.name
    with Image.open(f) as im:
        assert im.size == (41, 60) and im.format == "JPEG" and round(im.info["dpi"][0]) == 300
    log = did()
    assert log[0] == "connect {one}" and sum(x.startswith("transfer") for x in log) == 1
    for want in ("set 3088=2", "set 6146=1", "set 6147=300", "set 6148=300", "set 6149=0", "set 6150=0",
                 "set 6151=2550", "set 6152=3510", "transfer 1 {B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"):
        assert want in log, want
    assert "set 3096=1" not in log


def test_everything_in_the_feeder_is_scanned_until_its_empty(fake, tmp_path):
    did, seen = fake(has=3, ready=1, sheets=3), []
    files, trouble = C.scan({"id": "{one}"}, tmp_path, lambda f, m: seen.append(m))
    assert [Image.open(f).size[0] for f in files] == [41, 42, 43] and not trouble
    assert [Path(f).name.rsplit(", ", 1)[1] for f in files] == ["page 1.jpg", "page 2.jpg", "page 3.jpg"]
    assert [p.path for p in H.pages_of(files)] == files
    assert "set 3088=1" in did() and "set 3096=1" in did() and "Scanning page 3…" in seen


def test_the_scanners_own_limits_are_kept_to(fake, tmp_path):
    did = fake(refuse="@(300)", max=1234)
    files, _ = C.scan({"id": "{one}"}, tmp_path)
    assert round(Image.open(files[0]).info["dpi"][0]) == 200
    assert "set 6147=200" in did() and "set 6151=1234" in did() and "set 6152=2340" in did()


@pytest.mark.parametrize("code,says", [("80210002", "jammed"), ("80210003", "feeder is empty"), ("80210005", "off or not"),
                                       ("80210006", "busy"), ("80210016", "cover is open"), ("8021000A", "lost touch"),
                                       ("80004005", "had a problem")])
def test_trouble_is_said_plainly_and_leaves_nothing_behind(fake, tmp_path, code, says):
    fake(at=1, fail=code)
    out = tmp_path / "Scans"
    with pytest.raises(H.HandError, match=says):
        C.scan({"id": "{one}"}, out)
    assert not out.exists()


def test_trouble_connecting_or_a_scanner_thats_gone_is_said_plainly(fake, tmp_path):
    fake(connect="80210005")
    with pytest.raises(H.HandError, match="off or not"):
        C.scan({"id": "{one}"}, tmp_path / "Scans")
    fake(devices=(CAMERA,))
    with pytest.raises(H.HandError, match="No scanner was found"):
        C.scan({"id": "{one}"}, tmp_path / "Scans")


def test_a_jam_later_on_keeps_the_pages_already_scanned(fake, tmp_path):
    fake(has=1, ready=1, sheets=4, at=3, fail="80210002")
    files, trouble = C.scan({"id": "{one}"}, tmp_path / "Scans")
    assert len(files) == 2 and "jammed" in trouble


def test_cancel_stops_the_scan_at_once_and_keeps_nothing(fake, tmp_path):
    did = fake(wait=30)
    out, t = tmp_path / "Scans", time.time()
    with pytest.raises(H.Stopped):
        C.scan({"id": "{one}"}, out, cancel=lambda: any(x.startswith("transfer") for x in did()))
    assert time.time() - t < 20 and not out.exists()


def test_a_scanner_that_stops_answering_or_a_crash_doesnt_hang(fake, tmp_path, monkeypatch):
    fake(wait=30)
    monkeypatch.setattr(C, "QUIET", 3)
    with pytest.raises(H.HandError, match="stopped answering"):
        C.scan({"id": "{one}"}, tmp_path / "Scans")
    for crash in ("exit 3\n", "[Console]::Out.WriteLine('driver noise'); [Console]::Out.WriteLine('5'); exit 0\n"):
        monkeypatch.setattr(C, "BEFORE", crash)
        with pytest.raises(H.HandError, match="had a problem"):
            C.scanners()


def test_a_scan_never_replaces_another(tmp_path):
    names = []
    for _ in range(3):
        names.append(C._new_name(tmp_path, "2026-12-01 09.31.05", 1, False))
        names[-1].write_bytes(b"x")
    assert [n.name for n in names] == ["Scan 2026-12-01 09.31.05.jpg", "Scan 2026-12-01 09.31.05 (2).jpg",
                                       "Scan 2026-12-01 09.31.05 (3).jpg"]


def test_a_scan_is_never_taken_for_the_back_of_a_website_recipe():
    def page(text, web):
        return SimpleNamespace(kind="recipe", path="p", text=text, table=None, joins=not web, web=web)
    front, back = "Cake\n\nIngredients\n1 cup\tflour", "Steps\n1. Bake."
    assert len(Y.together([page(front, False), page(back, False)])) == 1         # both sides of a card
    assert len(Y.together([page(front, True), page(back, False)])) == 2


def test_windows_own_scanning_really_answers():
    assert isinstance(C.scanners(), list)           # none here, or the ones this PC has: only looks
