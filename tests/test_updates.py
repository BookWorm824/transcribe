"""Transcribe's updates: its own, sealed, and all or nothing. These use a made-up key, never the
owner's, and a stand-in for GitHub, so nothing goes online."""
import ast
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import re
import subprocess
import sys
import urllib.error
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import sign_release  # noqa: E402

SEED = bytes(range(32))             # a made-up key, never the owner's


def launcher():
    loader = importlib.machinery.SourceFileLoader("tr_launcher_test", str(ROOT / "launcher.pyw"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tr_launcher_test", loader))
    loader.exec_module(mod)
    return mod


def test_the_seal_works_like_the_standard_says():
    lm = launcher()             # RFC 8032 section 7.1, test 2
    sk, pk, msg, sig = map(bytes.fromhex, (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"))
    assert sign_release.public_of(sk, lm) == pk and sign_release.sign(sk, msg, lm) == sig
    assert lm.ed25519_ok(pk, msg, sig) and not lm.ed25519_ok(pk, msg + b"!", sig)


def test_everything_about_its_updates_is_its_own():
    lm = launcher()
    assert lm.RAW == "https://raw.githubusercontent.com/BookWorm824/transcribe/main/"
    assert lm.SEAL_FOR == "Transcribe update\n" and lm.APP_DATA.name == "Transcribe"
    assert lm.one_name().endswith("Transcribe-open") and lm.OWN == {"": ("Transcribe", "cleanread.ico")}
    src = (ROOT / "launcher.pyw").read_text("utf8")
    code = "\n".join(ln for ln in src.split("\n") if not ln.lstrip().startswith("#"))
    code = code.replace(ast.get_docstring(ast.parse(src), clean=False), "")
    for word in ("CLEANLISTEN_", "CleanListen.pyw", "CleanRead.pyw", "update.json", "import shortcuts",
                 "BookWorm824/cleanlisten"):
        assert word not in code, word
    # CleanListen's own public key must not be here (each program has its own)
    assert "ec59a11c89a57c23" not in src
    assert "TRANSCRIBE_SEAL_KEY" in (ROOT / "tools" / "sign_release.py").read_text("utf8")
    assert sign_release.KEY_FILE.name == "Transcribe update key - SECRET.txt"


def test_with_no_key_every_update_is_refused():
    lm = launcher()
    data = json.dumps({"version": "9.0", "files": [], "sha256": {}}).encode()
    with pytest.raises(lm.NotSealed, match="switched on"):
        lm.sealed(data, "00" * 64, lm.NO_KEY)
    if lm.PUBLIC_KEY != lm.NO_KEY:
        assert lm._ed_point(lm.PUBLIC_KEY) is not None


def test_every_file_it_needs_is_in_an_update():
    """A file left out of version.json would never reach anyone, and Transcribe wouldn't open."""
    files = json.loads((ROOT / "version.json").read_text("utf8"))["files"]
    assert len(files) == len(set(files)) and all(re.fullmatch(r"[\w-]+\.\w+", f) for f in files)
    here = {f.name for f in ROOT.iterdir() if f.is_file()}
    assert not set(files) - here
    assert "version.json" not in files and "version.sig" not in files
    mine = {f[:-3]: f for f in here if f.endswith(".py")}
    for f in [x for x in files if x.endswith((".py", ".pyw"))]:
        for node in ast.walk(ast.parse((ROOT / f).read_text("utf8"))):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                     [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            for n in names:
                if n.split(".")[0] in mine:
                    assert mine[n.split(".")[0]] in files, f"{f} needs {n}"
    for f in ("launcher.pyw", "Transcribe.pyw", "cleanread.ico", "cleanread_logo.png", "shared_learned.json"):
        assert f in files


class Copy:
    """An installed copy, with a stand-in for GitHub."""

    def __init__(self, folder, seal_for=None):
        self.lm, self.here = launcher(), folder
        self.lm.PUBLIC_KEY = sign_release.public_of(SEED, self.lm)
        (folder / "version.json").write_text(json.dumps({"version": "1.9.0", "files": []}))
        (folder / "Transcribe.pyw").write_bytes(b"old = 1\n")
        self.files = {"Transcribe.pyw": b"new = 2\n", "extra.py": b"x = 1\n", "launcher.pyw": b"z = 3\n"}
        self.remote, self.seed = {"version": "1.10.0", "files": list(self.files)}, SEED
        self.seal_for = seal_for or self.lm.SEAL_FOR
        self.asked = []
        self.serve()

    def serve(self):
        remote = dict(self.remote)
        remote.setdefault("sha256", {n: hashlib.sha256(self.files[n]).hexdigest() for n in self.files})
        data = json.dumps(remote).encode("utf8")
        sig = sign_release.sign(self.seed, self.seal_for.encode("utf8") + data, self.lm).hex()
        self.served = dict(self.files, **{"version.json": data, "version.sig": sig.encode()})

    def urlopen(self, url, timeout=None):
        self.asked.append(url)
        name = url.rsplit("/", 1)[-1]
        if name not in self.served:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        r = io.BytesIO(self.served[name])
        return mock.MagicMock(__enter__=lambda s: r, __exit__=lambda s, *a: None)

    def update(self):
        with mock.patch.object(self.lm.urllib.request, "urlopen", self.urlopen), \
                mock.patch.object(self.lm, "HERE", self.here):
            return self.lm.update()

    def unchanged(self):
        return ((self.here / "Transcribe.pyw").read_bytes() == b"old = 1\n" and not (self.here / "extra.py").exists()
                and json.loads((self.here / "version.json").read_text())["version"] == "1.9.0"
                and sorted(f.name for f in self.here.iterdir() if f.name != ".git") == ["Transcribe.pyw", "version.json"])


def test_a_sealed_update_is_installed_and_only_once(tmp_path):
    c = Copy(tmp_path)
    assert c.update() == "1.10.0"                   # newer than 1.9.0, as numbers
    assert (tmp_path / "Transcribe.pyw").read_bytes() == b"new = 2\n" and (tmp_path / "extra.py").exists()
    assert c.lm.LAUNCHER_CHANGED
    assert all(u.startswith("https://raw.githubusercontent.com/BookWorm824/transcribe/main/") for u in c.asked)
    n = len(c.asked)
    assert c.update() is None and len(c.asked) == n + 2


def wrong_key(c):
    c.seed = bytes(32)


def changed_after_sealing(c):
    c.after = lambda: c.served.__setitem__("version.json", c.served["version.json"].replace(b"1.10.0", b"1.11.0"))


def changed_file(c):
    c.after = lambda: c.served.__setitem__("extra.py", b"bad = 1\n")


def missing_file(c):
    c.after = lambda: c.served.pop("extra.py")


def no_seal(c):
    c.after = lambda: c.served.pop("version.sig")


def broken_code(c):
    c.files["extra.py"] = b"def (:\n"


def outside(c):
    c.files = {"../evil.py": b"x = 1\n"}
    c.remote["files"] = list(c.files)


def not_listed(c):
    c.remote["sha256"] = {"Transcribe.pyw": hashlib.sha256(c.files["Transcribe.pyw"]).hexdigest()}


@pytest.mark.parametrize("spoil", [wrong_key, changed_after_sealing, changed_file, missing_file, no_seal, broken_code,
                                   outside, not_listed])
def test_anything_wrong_means_nothing_at_all_is_changed(tmp_path, spoil):
    c = Copy(tmp_path)
    c.after = lambda: None
    spoil(c)
    c.serve()
    c.after()
    with pytest.raises(Exception):
        c.update()
    assert c.unchanged() and not (tmp_path.parent / "evil.py").exists()


def test_another_programs_seal_is_refused_even_with_the_same_key(tmp_path):
    c = Copy(tmp_path, seal_for="CleanListen update\n")
    with pytest.raises(c.lm.NotSealed):
        c.update()
    assert c.unchanged()


def test_an_older_version_is_never_installed(tmp_path):
    c = Copy(tmp_path)
    for v in ("1.8.9", "1.9.0"):
        c.remote["version"] = v
        c.serve()
        assert c.update() is None and c.unchanged()


def test_the_folder_its_made_in_never_updates_itself(tmp_path):
    (tmp_path / ".git").mkdir()
    c = Copy(tmp_path)
    assert c.update() is None and c.unchanged() and not c.asked


def test_a_release_is_sealed_from_whats_staged_and_the_key_stays_out_of_it(tmp_path, monkeypatch):
    """The whole release step in a throwaway git folder, with a made-up key."""
    repo = tmp_path / "repo"
    repo.mkdir()
    lm = launcher()
    public = sign_release.public_of(SEED, lm)
    src = (ROOT / "launcher.pyw").read_text("utf8")
    src, n = re.subn(r"(?m)^PUBLIC_KEY = .*$", f'PUBLIC_KEY = bytes.fromhex("{public.hex()}")', src)
    assert n == 1
    (repo / "launcher.pyw").write_bytes(src.encode("utf8"))
    (repo / "a.py").write_bytes(b"x = 1\n")
    (repo / "version.json").write_bytes(json.dumps({"version": "2.0", "files": ["launcher.pyw", "a.py"]}).encode())
    key = tmp_path / "key.txt"
    key.write_text(sign_release.key_text(SEED, public), encoding="utf8")
    said = key.read_text("utf8")
    assert said.startswith("TRANSCRIBE UPDATE KEY  -  SECRET") and "CleanListen" not in said
    assert sign_release.read_key(key) == SEED

    def git(*a):
        return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, check=True).stdout
    git("init", "-q")
    git("config", "core.autocrlf", "false")
    git("add", "-A")
    monkeypatch.setattr(sign_release, "REPO", repo)
    monkeypatch.setattr(sign_release, "KEY_FILE", key)
    sign_release.seal()
    data, sig = git("show", ":version.json"), git("show", ":version.sig").decode()
    assert lm.sealed(data, sig, public)["version"] == "2.0"
    everything = b"".join(git("show", ":" + f) for f in git("ls-files").decode().split())
    assert SEED.hex().encode() not in everything
    with pytest.raises(SystemExit):                 # never replaces a key that's there
        sign_release.new_key()
    assert sign_release.read_key(key) == SEED
