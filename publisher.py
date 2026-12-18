"""Check a full local archive against Vetka's signed, versioned statement. No network."""
import hashlib
from pathlib import Path
import re
import stat

import desktop_update

STATEMENT = "WordBricks-release.txt"
SIGNATURE = "WordBricks-release.sig"
CHECKSUMS = "SHA256SUMS"
HEADER = desktop_update.DOMAIN + b"bundles-v1\n"
HASH = r"[a-f0-9]{64}"
VERSION = r"(?:[0-9]{1,5}\.){2}[0-9]{1,5}"


def bounded(path, limit):
    mode = path.lstat()
    if (not stat.S_ISREG(mode.st_mode) or mode.st_size > limit
            or getattr(mode,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Expected a regular release file")
    with path.open("rb") as src:
        data = src.read(limit+1)
    if len(data) != mode.st_size:
        raise ValueError("Release file changed during verification")
    return data


def digest(path):
    return hashlib.sha256(bounded(path,80*1024*1024)).hexdigest()


def statement(sdk, commit, python, runtime, source, windows, checksums):
    fields = {"sdk":(sdk,VERSION), "commit":(commit,r"[a-f0-9]{40}"), "python":(python,VERSION),
              "runtime":(runtime,HASH), "source":(source,HASH), "windows":(windows,HASH),
              "checksums":(checksums,HASH)}
    if not all(isinstance(v,str) and re.fullmatch(pattern,v) for v,pattern in fields.values()):
        raise ValueError("Invalid release statement")
    return HEADER + "".join(f"{k} {v}\n" for k,(v,_) in fields.items()).encode("ascii")


def identity(directory, sdk):
    data = bounded(directory/STATEMENT,511)
    signature = bounded(directory/SIGNATURE,384)
    desktop_update.verify(data,signature)
    rows = data.removeprefix(HEADER).decode("ascii").splitlines()
    fields = dict(line.split(" ",1) for line in rows)
    if (fields.keys() != {"sdk","commit","python","runtime","source","windows","checksums"}
            or fields["sdk"] != sdk or statement(**fields) != data):
        raise ValueError("Wrong SDK version or incomplete release statement")
    return fields


def check_zip(path, sdk):
    path = Path(path)
    fields = identity(path.parent,sdk)
    fingerprint = digest(path)
    for kind in ("source","windows"):
        if fingerprint == fields[kind]:
            return dict(fields,kind=kind)
    raise ValueError("Archive does not match the publisher signature")
