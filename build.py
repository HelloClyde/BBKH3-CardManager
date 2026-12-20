"""Windows x64 build, self-test and release verification. No physical disks."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "release"
EXE = "H3CardManager.exe"
ZIP = "H3CardManager-Windows-x64.zip"
SUMS = "SHA256SUMS.txt"
LICENSES = ["LICENSE", "NOTICE", "licenses/Python.txt", "licenses/Tcl.txt",
            "licenses/Tk.txt", "licenses/PyInstaller.txt"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def payload():
    exe = (OUT / EXE).read_bytes()
    docs = {name:(ROOT / name).read_bytes() for name in LICENSES}
    docs["使用说明.txt"] = (ROOT / "docs/usage.md").read_text("utf8").encode("utf-8-sig")
    docs["SHA256.txt"] = f"{sha(exe)}  {EXE}\n".encode("ascii")
    return {EXE:exe, **docs}


def hashes():
    return "".join(f"{sha((OUT / name).read_bytes())}  {name}\n" for name in (EXE, ZIP))


def verify():
    if (OUT / SUMS).read_text("ascii") != hashes():
        raise ValueError("Release SHA-256 mismatch")
    expected = payload()
    with ZipFile(OUT / ZIP) as arc:
        if sorted(arc.namelist()) != sorted(expected) or arc.testzip():
            raise ValueError("Invalid ZIP manifest")
        for name,data in expected.items():
            if arc.read(name) != data:
                raise ValueError(f"Invalid content: {name}")
    print(hashes())


def main():
    os.chdir(ROOT)
    options = argparse.ArgumentParser()
    options.add_argument("--verify",action="store_true")
    options.add_argument("--tag")
    args = options.parse_args()
    version = (ROOT / "VERSION").read_text("ascii").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+",version) or (args.tag and args.tag!="v"+version):
        raise ValueError("Tag must match VERSION")
    if args.verify:
        verify()
        return
    if sys.platform != "win32" or platform.machine().upper() not in ("AMD64","X86_64") or sys.maxsize<2**32:
        raise RuntimeError("Build requires x64 Python on Windows x64")
    OUT.mkdir(exist_ok=True)
    for name in (EXE, ZIP, SUMS):
        (OUT / name).unlink(missing_ok=True)
    python = [sys.executable, "-B", "-X", "utf8"]
    subprocess.run(python+["test_card.py"],check=True)
    subprocess.run(python+["-m","PyInstaller","--clean","--noconfirm","--distpath",str(OUT),
                           "H3CardManager.spec"],check=True)
    subprocess.run([str(OUT / EXE),"--self-test"],check=True,timeout=90)
    with ZipFile(OUT / ZIP,"x",ZIP_DEFLATED) as arc:
        for name,data in payload().items():
            arc.writestr(name,data)
    (OUT / SUMS).write_bytes(hashes().encode("ascii"))
    verify()


if __name__ == "__main__":
    main()
