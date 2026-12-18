"""Replace only a managed Windows installation from a locally verified release archive."""
if __name__ == "__main__":
    import sys
    sys.dont_write_bytecode = True
    from first_run import require
    require()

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


def runtime_digest(files):
    parts = {k:v for k,v in files.items() if k.startswith("runtime/")}
    return hashlib.sha256(json.dumps(parts,sort_keys=True,separators=(",",":")).encode("ascii")).hexdigest()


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
    incoming = version(info["sdk"])
    if incoming >= version("0.23.0"):
        evidence = info.get("runtime")
        if (not isinstance(evidence,dict) or not re.fullmatch(r"[0-9a-f]{64}",evidence.get("source",""))
                or evidence.get("sha256") != runtime_digest(found)
                or not re.fullmatch(r"3\.[0-9]+\.[0-9]+",evidence.get("version",""))):
            raise ValueError("Missing or changed Python runtime")
    return incoming, found


def check_running_runtime(root):
    """Confirm the actual loaded DLL in the child process, not a PATH lookup."""
    import ctypes
    from ctypes import wintypes
    info = json.loads((root/INDEX).read_bytes())
    actual = ".".join(map(str,sys.version_info[:3]))
    library = ctypes.create_unicode_buffer(32768)
    get_name = ctypes.windll.kernel32.GetModuleFileNameW
    get_name.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
    get_name.restype = wintypes.DWORD
    n = get_name(sys.dllhandle,library,len(library))
    key = f"runtime/python{sys.version_info.major}{sys.version_info.minor}.dll"
    if (not 0<n<len(library) or Path(library.value).resolve()!=(root/key).resolve()
            or actual != info["runtime"]["version"]
            or hashlib.sha256((root/key).read_bytes()).hexdigest() != info["files"][key]):
        raise ValueError("Unexpected Python version or runtime DLL")
    print("Verified loaded Python",actual,key,info["files"][key])


def doctor(root):
    env = os.environ.copy()
    for name in ("TCL_LIBRARY", "TK_LIBRARY", "TCLLIBPATH"):
        env.pop(name, None)
    if "runtime" in json.loads((root/INDEX).read_bytes()):
        subprocess.run([str(root/"runtime/python.exe"),"-B","-X","utf8","install.py","--verify-runtime"],
                       cwd=root, check=True, timeout=30, env=env)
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
        if sys.argv[1:] == ["--verify-runtime"]:
            check_running_runtime(Path(__file__).resolve().parent)
        else:
            print(install(Path(__file__).parent, instance.home()))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit("Update stopped. " + str(exc))
