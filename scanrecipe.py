# Copyright (c) 2026 BookWorm824. All rights reserved. See LICENSE.
"""Transcribe: scan a recipe with the PC's scanner (the owner, 2026-11-30: "a scan recipe button by
the print for transcribe using default scanner").

Windows has no default scanner, as it has a default printer: the window uses the only one there is, or
asks which once and remembers it. This scans through Windows' own scanning (WIA), so nothing extra is
installed, in a PowerShell of its own, so a scanner's driver can't close Transcribe. Paper in the feeder
is all scanned; otherwise it's one scan of the glass. No scanner was here to try it on: the tests put
stand-ins in place of Windows' (BEFORE)."""
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

import handwriting as hand

DPI = 300
MOST_PAGES = 50
QUIET = 300             # seconds without a word from the scanner before giving up
BEFORE = ""             # only for the tests: PowerShell run first, to stand in for a scanner
_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}

# WIA's numbers: 7 name; 3074/3075 glass and 3076/3077 feeder size (thousandths of an inch); 3086 what
# it has (1 feeder, 2 glass), 3087 paper ready (1), 3088 which to use, 3096 pages at a time; 6146
# colour (1), 6147/6148 dots an inch, 6149-6152 the area. A scanner may not have them all, or may
# refuse a value, so each is only set when it can be. No double quotes: it's passed on a command line.
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
function Say($x) { [Console]::Out.WriteLine((ConvertTo-Json -Compress -Depth 4 -InputObject $x)); [Console]::Out.Flush() }
function Code($e) {
    $x = $e.Exception
    while ($x.InnerException) { $x = $x.InnerException }
    '0x{0:X8}' -f $x.HResult
}
function Prop($o, $id) { foreach ($p in $o.Properties) { if ($p.PropertyID -eq $id) { return $p } }; return $null }
function Value($o, $id) { $p = Prop $o $id; if ($null -ne $p) { try { return [int]$p.Value } catch {} }; return 0 }
function Put($o, $id, $v) {
    $p = Prop $o $id
    if ($null -eq $p) { return $false }
    try { $p.Value = $v; return $true } catch { return $false }
}
function Whole($dev, $item, $edge, $extent, $size, $dots) {
    [void](Put $item $edge 0)
    $p = Prop $item $extent
    if ($null -eq $p) { return }
    $most = 0
    try { if ($p.SubType -eq 1) { $most = [int]$p.SubTypeMax } } catch {}
    if ($most -le 0) { $most = [int][Math]::Floor((Value $dev $size) * $dots / 1000) }
    if ($most -gt 0) { try { $p.Value = $most } catch {} }
}
try {
    $manager = New-Object -ComObject WIA.DeviceManager
    $found = @($manager.DeviceInfos | Where-Object { $_.Type -eq 1 })
    if ($env:TR_DO -eq 'list') {
        foreach ($d in $found) {
            $n = Prop $d 7
            $name = 'Scanner'
            if ($null -ne $n -and $n.Value) { $name = [string]$n.Value }
            Say @{ id = [string]$d.DeviceID; name = $name }
        }
        Say @{ done = $true }
        exit 0
    }
    $info = $found | Where-Object { $_.DeviceID -eq $env:TR_SCANNER } | Select-Object -First 1
    if ($null -eq $info) { Say @{ error = '0x80210015' }; exit 0 }
    $dev = $info.Connect()
    $has = Value $dev 3086
    $feeder = $false
    if (($has -band 1) -and ((Value $dev 3087) -band 1)) { $feeder = Put $dev 3088 1 }
    if ($feeder) { [void](Put $dev 3096 1) } elseif ($has -band 2) { [void](Put $dev 3088 2) }
    $item = $dev.Items.Item(1)
    [void](Put $item 6146 1)
    foreach ($dots in $env:TR_DPI, 200, 400, 150) { if (Put $item 6147 ([int]$dots)) { [void](Put $item 6148 ([int]$dots)); break } }
    $x = Value $item 6147
    $y = Value $item 6148
    if ($y -le 0) { $y = $x }
    if ($feeder -and (Value $dev 3076) -gt 0 -and (Value $dev 3077) -gt 0) { $w = 3076; $h = 3077 } else { $w = 3074; $h = 3075 }
    Whole $dev $item 6149 6151 $w $x
    Whole $dev $item 6150 6152 $h $y
    $n = 0
    while ($true) {
        Say @{ scanning = $n + 1 }
        try { $image = $item.Transfer('{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}') }
        catch { if ($n -gt 0 -and (Code $_) -eq '0x80210003') { break }; throw }
        $n++
        $file = Join-Path $env:TR_OUT ('{0:D3}.bmp' -f $n)
        $image.SaveFile($file)
        Say @{ page = $file; dpi = $x }
        if (-not $feeder -or $n -ge [int]$env:TR_MOST) { break }
    }
    Say @{ done = $true }
} catch { Say @{ error = (Code $_) } }
"""

NONE = ("No scanner was found. Check that it's turned on and connected. If it's new, add it in Windows Settings, "
        "under Bluetooth & devices, then Printers & scanners.")
SAYS = {
    "80210015": NONE,
    "80210002": "Paper is jammed in the scanner. Clear it, then scan again.",
    "80210003": "The scanner's feeder is empty. Put the recipe in, then scan again.",
    "80210004": "There's a problem with the paper in the scanner. Straighten it, then scan again.",
    "80210005": "The scanner is off or not connected. Turn it on, wait a moment, then scan again.",
    "80210006": "The scanner is busy. Wait for it to finish, close any other scanning program, then scan again.",
    "80210007": "The scanner is warming up. Wait a moment, then scan again.",
    "80210008": "The scanner needs something done. Check its screen or lights, then scan again.",
    "8021000A": "Transcribe lost touch with the scanner. Check its cable or Wi-Fi, then scan again.",
    "8021000D": "The scanner is locked. Unlock it, then scan again.",
    "80210016": "The scanner's cover is open. Close it, then scan again.",
    "80210017": "The scanner's light is off. Turn the scanner off and on, then scan again.",
    "80210019": "Another computer is using the scanner. Wait for it to finish, then scan again.",
    "80210020": "The scanner pulled in more than one sheet at once. Straighten them, then scan again."}
TROUBLE = "The scanner had a problem. Check that it's turned on and ready, then scan again."


class NeedChoice(Exception):
    """More than one scanner, and none remembered (or it isn't there now): ask which."""

    def __init__(self, found):
        super().__init__("which scanner?")
        self.found = found


def _run(env, heard, cancel=None):
    """Run SCRIPT, giving heard() each thing it says, until it's done. An error it says, or not
    finishing, is a HandError; cancel() stops it (Stopped)."""
    if os.name != "nt":
        raise hand.HandError("Scanning only works on Windows.")
    try:
        proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Sta", "-Command", BEFORE + SCRIPT],
                                env=dict(os.environ, **env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, **_NOWIN)
    except OSError:
        raise hand.HandError(TROUBLE) from None
    lines = queue.Queue()

    def listen():
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)
    threading.Thread(target=listen, daemon=True, name="listen to the scanner").start()
    try:
        last = time.time()
        while True:
            if cancel and cancel():
                raise hand.Stopped()
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                if time.time() - last > QUIET:
                    raise hand.HandError("The scanner stopped answering. Turn it off and on, then scan again.") from None
                continue
            if line is None:
                raise hand.HandError(TROUBLE)
            last = time.time()
            try:
                said = json.loads(line.decode("utf8", "replace"))
            except ValueError:
                continue                # a driver's own chatter
            if not isinstance(said, dict):
                continue
            if "error" in said:
                raise hand.HandError(SAYS.get(str(said["error"])[2:].upper(), TROUBLE))
            if said.get("done"):
                return
            heard(said)
    finally:
        if proc.poll() is None:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:                    # let go of its files before they're cleared away
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass


def scanners(cancel=None):
    """The scanners Windows can use now. -> [{"id", "name"}]"""
    found = []
    _run({"TR_DO": "list"}, lambda d: found.append({"id": str(d["id"]), "name": str(d["name"])}) if "id" in d else None,
         cancel)
    return found


def choose(found, remembered=""):
    """The scanner to use: the remembered one, or the only one. None at all is a HandError; NeedChoice
    when the person has to say which."""
    if not found:
        raise hand.HandError(NONE)
    if remembered:
        for s in found:
            if s["id"] == remembered:
                return s
    if len(found) == 1:
        return found[0]
    raise NeedChoice(found)


def _new_name(folder, stamp, n, many):
    """"Scan 2026-12-01 09.31.05, page 2.jpg": never over a file that's there."""
    base = f"Scan {stamp}" + (f", page {n}" if many else "")
    out, k = Path(folder) / f"{base}.jpg", 2
    while out.exists():
        out, k = Path(folder) / f"{base} ({k}).jpg", k + 1
    return out


def scan(scanner, folder, progress=None, cancel=None):
    """Scan what's in the scanner into `folder`. -> (the new pictures in order, what went wrong or "").
    Cancel, or trouble with the first page, leaves nothing behind; trouble after that keeps the pages
    already scanned, and says what it was."""
    import tempfile
    from PIL import Image
    say, pages, trouble = progress or (lambda f, m: None), [], None
    with tempfile.TemporaryDirectory(prefix="transcribe_scan_", ignore_cleanup_errors=True) as tmp:
        def heard(d):
            if "page" in d:
                pages.append((str(d["page"]), d.get("dpi")))
            elif "scanning" in d:
                n = int(d["scanning"])
                say(min(0.9, 0.1 * n), "Scanning…" if n == 1 else f"Scanning page {n}…")
        try:
            _run({"TR_DO": "scan", "TR_SCANNER": scanner["id"], "TR_OUT": tmp, "TR_DPI": str(DPI),
                  "TR_MOST": str(MOST_PAGES)}, heard, cancel)
        except hand.HandError as ex:
            if not pages:
                raise
            trouble = ex
        if not pages:
            raise hand.HandError(TROUBLE)
        say(0.95, "Saving the scan…")
        stamp, out = time.strftime("%Y-%m-%d %H.%M.%S"), []
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            for n, (bmp, dpi) in enumerate(pages, 1):
                name = _new_name(folder, stamp, n, len(pages) > 1)
                out.append(name)
                with Image.open(bmp) as im:
                    dots = int(dpi) if dpi and int(dpi) > 0 else DPI
                    im.convert("RGB").save(name, "JPEG", quality=93, dpi=(dots, dots))
        except Exception:
            for name in out:
                try:
                    name.unlink(missing_ok=True)
                except OSError:
                    pass
            raise hand.HandError("Couldn't save the scan. Check that there's free space on this PC, then scan "
                                 "again.") from None
    return [str(p) for p in out], str(trouble or "")
