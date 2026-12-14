"""Replace only a managed Windows installation from a locally verified release archive."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

import instance

INDEX = "wordbricks-package.json"
MARK = ".managed-wordbricks"
REQUIRED = {"Windows.cmd", "launch.py", "diagnostics.py", "runtime/python.exe", "runtime/pythonw.exe"}


def version(text):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-preview\.(\d+))?", text)
    if not match:
        raise ValueError("Unknown SDK version")
    return tuple(map(int, match.groups()[:3])) + (match[4] is None, int(match[4] or 0))


def plain(path):
    mode = path.lstat()
    if (not (stat.S_ISREG(mode.st_mode) or stat.S_ISDIR(mode.st_mode))
            or getattr(mode, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Unexpected link or device in SDK")


def inventory(root, *, managed=False):
    """Only a matching package with no extra data is eligible for replacement."""
    plain(root)
    found = {}
    directories = set()
    def visit(folder):
        for path in folder.iterdir():
            key = path.relative_to(root).as_posix()
            if not managed and key in (".work", "__pycache__"):
                continue
            plain(path)
            if path.is_dir():
                directories.add(key)
                visit(path)
            elif key != INDEX and not (managed and key == MARK):
                found[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    visit(root)
    data = (root / INDEX).read_bytes()
    info = json.loads(data)
    owned = {parent.as_posix() for key in found for parent in Path(key).parents if parent != Path(".")}
    if not REQUIRED <= found.keys() or directories != owned or found != info["files"]:
        raise ValueError("SDK differs from the package. Preserve the folder and check your files")
    if managed and (root / MARK).read_bytes() != hashlib.sha256(data).digest():
        raise ValueError("Not a managed WordBricks installation")
    return version(info["sdk"]), found


def doctor(root):
    env = os.environ.copy()
    for name in ("TCL_LIBRARY", "TK_LIBRARY", "TCLLIBPATH"):
        env.pop(name, None)
    subprocess.run([str(root / "runtime/python.exe"), "-B", "-X", "utf8", "launch.py", "doctor"],
                   cwd=root, check=True, timeout=60, env=env)


def retire(folder):
    # Detach verified code first. A partial cleanup cannot block the next update.
    inventory(folder, managed=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        folder.rename(Path(temp) / "retired")


def install(source, state, probe=doctor):
    source, state = source.absolute(), state.absolute()
    live, backup = state / "SDK", state / "previous"
    if source.resolve().is_relative_to(state.resolve()) or state.resolve().is_relative_to(source.resolve()):
        raise ValueError("Run Install.cmd from a separate extracted release")
    with instance.exclusive(state / "desktop.lock") as acquired:
        if not acquired:
            raise ValueError("Exit WordBricks from the tray before updating")
        plain(state)
        incoming, files = inventory(source)
        # An interrupted swap leaves either the old app or a verified rollback folder.
        if backup.exists():
            inventory(backup, managed=True)
            if not live.exists():
                backup.rename(live)
            else:
                inventory(live, managed=True)
                try:
                    probe(live)
                except (OSError, subprocess.SubprocessError):
                    probe(backup)
                    retire(live)
                    backup.rename(live)
                    raise
                retire(backup)
        if live.exists():
            current, existing = inventory(live, managed=True)
            if current > incoming or current == incoming and existing != files:
                raise ValueError("Refusing to downgrade or replace the same version with different files")
            if current == incoming:
                probe(live)
                return live
        with tempfile.TemporaryDirectory(dir=state) as tmp:
            stage = Path(tmp) / "new"
            for key in [*files, INDEX]:
                dest = stage / key
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / key, dest)
            (stage / MARK).write_bytes(hashlib.sha256((stage / INDEX).read_bytes()).digest())
            if inventory(stage, managed=True) != (incoming, files):
                raise ValueError("Package changed during installation")
            probe(stage)
            if live.exists():
                inventory(live, managed=True)
                live.rename(backup)
            try:
                stage.rename(live)
                probe(live)
            except BaseException:
                if not stage.exists() and live.exists():
                    live.rename(stage)
                if backup.exists() and not live.exists():
                    backup.rename(live)
                raise
            if backup.exists():
                retire(backup)
    return live


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Use the Windows x64 package")
    try:
        print(install(Path(__file__).parent, instance.home()))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit("Update stopped. " + str(exc))
