"""Make Transcribe-Setup.zip: python make_zip.py <the folder to put it in>"""
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
out = Path(sys.argv[1]) / "Transcribe-Setup.zip"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for name in ("Install Transcribe.bat", "install.ps1", "READ ME FIRST.txt"):
        text = (HERE / name).read_text("ascii").replace("\n", "\r\n")       # Windows line ends
        z.writestr("Transcribe-Setup/" + name, text)
    for f in sorted(APP.iterdir()):
        if f.is_file() and not f.name.startswith(".") and f.name not in ("version.sig", "update_error.txt"):
            z.write(f, "Transcribe-Setup/app/" + f.name)
print(out, round(out.stat().st_size / 1e6, 2), "MB")
