"""Package a tracked SDK export and the pinned official CPython Windows runtime."""
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import urllib.request
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

# https://www.python.org/ftp/python/index-windows.json, pythoncore-3.14-64
URL = "https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.zip"
DIGEST = "3cc72b5a42e613a1927f9fcf8c595760164fb488ec86db37bda4d6c6f0e75d6e"
ROOT = {"python.exe", "pythonw.exe", "python314.dll", "python3.dll", "vcruntime140.dll",
        "vcruntime140_1.dll", "LICENSE.txt"}
OMIT = ("Lib/site-packages/", "Lib/ensurepip/", "Lib/idlelib/", "Lib/turtledemo/", "Lib/venv/")


def runtime(archive):
    if hashlib.sha256(archive).hexdigest() != DIGEST:
        raise ValueError("CPython ZIP failed SHA-256 verification")
    with ZipFile(io.BytesIO(archive)) as src:
        for key in src.namelist():
            if key in ROOT or (key.startswith(("DLLs/", "Lib/")) and not key.startswith(OMIT)):
                yield key, src.read(key)
    # Only CPython, its stdlib, and the adjacent SDK. No site or user imports.
    yield "python314._pth", b".\r\nDLLs\r\nLib\r\n..\r\n"
    yield "SOURCE.txt", (
        f"CPython 3.14.11 x64 with Tcl/Tk. See LICENSE.txt.\n{URL}\nSHA-256 {DIGEST}\n"
        "Unmodified binaries and library files. Documentation, development headers, "
        "installer, pip, venv, IDLE and demos omitted. Added python314._pth "
        "to limit imports to this distribution and the SDK.\n"
    ).encode("ascii")


def build(source, archive):
    name = source.stem + "-Windows-x64"
    output = source.with_name(name + ".zip")
    manifest = hashlib.sha256()
    files = {}
    with ZipFile(source) as src, io.BytesIO() as buf:
        with ZipFile(buf, "w") as dst:
            def add(key, data):
                entry = ZipInfo(name + "/" + key)
                entry.create_system = 3
                dst.writestr(entry, data, compress_type=ZIP_DEFLATED)
                files[key] = hashlib.sha256(data).hexdigest()
                manifest.update(key.encode() + b"\0" + hashlib.sha256(data).digest())

            version_file = src.read(source.stem + "/diagnostics.py").decode()
            version = re.search(r'^SDK = "([0-9a-z.-]+)"$', version_file, re.MULTILINE)[1]
            for entry in src.infolist():
                if entry.is_dir():
                    continue
                key = entry.filename.removeprefix(source.stem + "/")
                if key == entry.filename or key.startswith("runtime/"):
                    raise ValueError("Expected a fresh, prefixed git archive")
                data = src.read(entry)
                if key == "Windows.cmd":
                    flag = b'set "WB_PORTABLE=0"'
                    if data.count(flag) != 1:
                        raise ValueError("Windows launcher template changed")
                    data = data.replace(flag, b'set "WB_PORTABLE=1"')
                add(key, data)
            for key, data in runtime(archive):
                add("runtime/" + key, data)
            add("Install.cmd", b'@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                b'cd /d "%~dp0" || exit /b 1\r\n'
                b'"runtime\\python.exe" -B -X utf8 install.py\r\n'
                b'if errorlevel 1 (\r\n  pause\r\n  exit /b 1\r\n)\r\n'
                b'call "%LOCALAPPDATA%\\WordBricks\\SDK\\Windows.cmd"\r\n')
            add("wordbricks-package.json", json.dumps(dict(sdk=version, files=files), sort_keys=True).encode())
        output.write_bytes(buf.getvalue())
    print(output.name, "content SHA-256", manifest.hexdigest())
    print("ZIP SHA-256", hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit("Usage: python tools/windows_portable.py SOURCE.zip [CACHED_CPYTHON.zip]")
    if len(sys.argv) == 3:
        binary = Path(sys.argv[2]).read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=60) as response:
            binary = response.read(40 * 1024 * 1024)
    build(Path(sys.argv[1]), binary)
