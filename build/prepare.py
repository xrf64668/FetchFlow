"""Fetch pinned upstream files for redistribution; fail closed on checksum mismatch."""
import hashlib, io, os, platform, shutil, subprocess, sys, zipfile
from pathlib import Path
from urllib.request import Request,urlopen
ROOT=Path(__file__).resolve().parent.parent
BIN=ROOT/"bin"
VER="1.37.0"
SOURCE=f"aria2-{VER}.tar.xz"
WIN=f"aria2-{VER}-win-64bit-build1.zip"
BASE=f"https://github.com/aria2/aria2/releases/download/release-{VER}/"
HASHES={SOURCE:"60a420ad7085eb616cb6e2bdf0a7206d68ff3d37fb5a956dc44242eb2f79b66b",WIN:"67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288"}
def fetch(name):
    with urlopen(Request(BASE+name,headers={"User-Agent":"FetchFlow-Build"}),timeout=60) as response:
        data=response.read(64*1024*1024)
    if hashlib.sha256(data).hexdigest()!=HASHES[name]: raise RuntimeError(f"SHA256 mismatch: {name}")
    return data
def main():
    BIN.mkdir(exist_ok=True)
    for p in BIN.iterdir():
        if p.is_file() and p.name != "README.txt": p.unlink()
    (BIN/SOURCE).write_bytes(fetch(SOURCE))
    if sys.platform=="win32":
        with zipfile.ZipFile(io.BytesIO(fetch(WIN))) as archive:
            for entry in archive.infolist():
                name=Path(entry.filename).name
                if entry.is_dir() or not name: continue
                if name.lower().endswith((".exe",".dll")) or name.lower().startswith(("copying","license","readme","notice","authors")):
                    (BIN/name).write_bytes(archive.read(entry))
        executable=BIN/"aria2c.exe"
    elif sys.platform=="darwin":
        brew=shutil.which("brew")
        if not brew: raise RuntimeError("Build host requires Homebrew; end users do not.")
        subprocess.run([brew,"install","aria2"],check=True)
        original=Path(subprocess.check_output([brew,"--prefix","aria2"],text=True).strip())/"bin/aria2c"
        executable=BIN/"aria2c"; shutil.copy2(original,executable)
        (BIN/"homebrew-build-info.json").write_text(subprocess.check_output([brew,"info","--json=v2","aria2"],text=True),encoding="utf-8")
        for name in ("COPYING","LICENSE","README.rst","AUTHORS"):
            matches=list(original.parent.parent.rglob(name))
            if matches and matches[0].is_file(): shutil.copy2(matches[0],BIN/name)
    else: raise RuntimeError("Run on macOS or Windows")
    output=subprocess.check_output([str(executable),"--version"],text=True)
    if f"aria2 version {VER}" not in output: raise RuntimeError(f"Expected aria2 {VER}, got {output.splitlines()[0]}")
    print(output.splitlines()[0])
if __name__=="__main__": main()
