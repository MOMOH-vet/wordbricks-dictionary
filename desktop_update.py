"""Trusted bootstrap for the desktop only. No project, dictionary or queue input."""
import base64
from http_body import checked_body, framing
from contextlib import contextmanager
import hashlib
import io
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

import instance
from install import plain, version

NAME = "WordBricks-desktop.wbu"
RELEASES = "/MOMOH-vet/wordbricks-dictionary/releases/"
URL = "https://github.com" + RELEASES + "latest/download/" + NAME
ENTRY = Path(__file__).resolve().with_name("launch.py")
PUBLIC = int(
    "D86AAFCD0677D2E02D7C1F2BD5855C1F2560EFC862A1DB2903D5552D7D48E73127476BC81693767443FAD4FDDF641D65"
    "589A5A7B95F8352D135780BB7183EE883533F70A17A4EB8860FC01E120E04427CA46C9A15F6BFB26957F40620A3D04F0"
    "A37F8C6F32A3B9EBF3B11C5D22EE0199B362CE1E652B0D9A3A8776364ADE130097C873E15574C4C29D8452EF5A560FFD"
    "8212ED9CF7F72C7956BCED7ADE99DCA533F048D6682609CB3507DE0DA738D0F62B39AA3BEBD337687CE1EE770F817D75"
    "53FEC8F84FB9E9DC700A524B003CBF2B5898060BDF8A51525E05012E4536CB0F8C1A2E6E4F724DF75E779E3868BA9770"
    "03880DF68B4D64F76EC5FD70C61AF12888FAFC7FD5C9CBC038EEB80241BE4E53EBEA0E082CFA96FE0AD8F31C9934E07D"
    "D1FD2651E4BE5DF103F44D9828D8A41085BB3CC10E8B612E44C3D50595E9568C2BA60F284B94A318770AD08F496D44FE"
    "083F7019AD4745EB8FD51854F321CD66C0F8FE7865D9412961EDDBFF9D704213FCFC92DA965CFFE191EBA2273B2CB7DF", 16)
DOMAIN = b"WordBricks desktop release v1\n"
MAX = 4 * 1024 * 1024
ACTIVE = "desktop.wbu"
PREVIOUS = "previous.wbu"
PROBE = "probe.wbu"
REQUIRED = {"diagnostics.py", "developer.py", "instance.py", "desktop_update.py",
            "login_start.py", "catalog/dictionary.json", "launch.py", "CONNECT.md"}


def payload(release, timestamp, archive):
    return DOMAIN + f"{release}\n{timestamp}\n{hashlib.sha256(archive).hexdigest()}\n".encode()


def verify(data, signature):
    # RFC 8017, 8.2.2 / 9.2. One pinned RSA-3072 key, e=65537 and SHA-256.
    # Compare the entire encoded message, never parse attacker-provided ASN.1.
    size = 384
    number = int.from_bytes(signature, "big")
    if len(signature) != size or number >= PUBLIC:
        raise ValueError("Bad signature size")
    digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(data).digest()
    expected = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    if pow(number, 65537, PUBLIC).to_bytes(size, "big") != expected:
        raise ValueError("Untrusted desktop release")


def package(data, *, fresh=False):
    if len(data) > MAX:
        raise ValueError("Oversized update")
    head, sep, _ = data[:600].partition(b"\n")
    if not sep or not re.fullmatch(rb"(?:[0-9]{1,5}\.){2}[0-9]{1,5} [0-9]{10} [a-zA-Z0-9+/]{512}", head):
        raise ValueError("Malformed header")
    release, timestamp, signature = head.decode("ascii").split()
    archive = data[len(head)+1:]
    verify(payload(release, timestamp, archive), base64.b64decode(signature, validate=True))
    if fresh and not -3600 <= time.time() - int(timestamp) <= 90 * 86400:
        raise ValueError("Expired release channel")
    return release, archive


def unpack(release, archive, target):
    # Run only after signature verification, into a new private directory.
    seen, total = set(), 0
    with zipfile.ZipFile(io.BytesIO(archive)) as src:
        if len(src.infolist()) > 512:
            raise ValueError("Too many entries")
        for item in src.infolist():
            name = item.orig_filename
            parts = name.split("/")
            total += item.file_size
            if (total > 12 * 1024 * 1024 or name.lower() in seen or len(name) > 160 or
                    stat.S_ISLNK(item.external_attr >> 16) or
                    any(not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", part) or part.endswith(".")
                        or re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])",part.split(".")[0])
                        for part in parts)):
                raise ValueError("Invalid application file")
            seen.add(name.lower())
            path = target / name
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as out:
                out.write(src.read(item))
    if not {s.lower() for s in REQUIRED} <= seen or (
            f'SDK = "{release}"'.encode() not in (target/"diagnostics.py").read_bytes().splitlines()):
        raise ValueError("Incomplete desktop release")


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        allowed = (parsed.netloc == "github.com" and parsed.path.startswith(RELEASES) or
                   parsed.netloc == "release-assets.githubusercontent.com" and
                   parsed.path.startswith("/github-production-release-asset/"))
        if parsed.scheme != "https" or not allowed:
            raise ValueError("Unexpected release host")
        framing(headers, MAX)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download():
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    opener = urllib.request.build_opener(Redirects(), urllib.request.HTTPSHandler(context=context))
    with opener.open(URL, timeout=25) as response:
        return checked_body(response, MAX)


def folder():
    cache = instance.data_folder().absolute()
    root = cache/"desktop-releases"
    if cache.is_symlink() or root.is_symlink():
        raise ValueError("Unexpected release directory")
    return root


def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX:
        raise ValueError("Invalid release file")
    with path.open("rb") as stream:
        return stream.read(MAX+1)


def command(*args):
    return [sys.executable, "-E", "-s", "-B", "-X", "utf8", str(ENTRY), *args]


class Relaunch:
    """Return to the installed entry point after releasing the lock and staged files."""
    def __init__(self, *args):
        self.args = args

    def start(self):
        cmd = command(*self.args)
        if sys.platform == "darwin":
            # launchd reaps the login item's process group when its leader exits.
            os.execv(cmd[0], cmd)
        else:
            subprocess.Popen(cmd, cwd=ENTRY.parent)


def probe():
    subprocess.run(command("--probe-update", "doctor"), cwd=ENTRY.parent,
                   timeout=60, check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def rollback(failed):
    """Only roll back our own failed activation, never an unrelated file."""
    from wordbricks import save_result
    root = folder()
    live, previous = root/ACTIVE, root/PREVIOUS
    with instance.exclusive(instance.home()/"desktop.lock") as owned:
        if not owned:
            return False
        for file in [live,previous]:
            try:
                release = package(read(file))[0]
            except (OSError,ValueError):
                continue
            if release != failed:
                return False
            if file == live and previous.exists():
                try:
                    old = read(previous)
                    if version(package(old)[0]) < version(failed):
                        save_result(live,old)
                        previous.unlink()
                        return True
                except (OSError,ValueError):
                    pass
            file.unlink()
            return True
    return False


def prepare(current):
    from wordbricks import save_result
    data = download()
    release, _ = package(data, fresh=True)
    if version(release) == version(current):
        return None
    if version(release) < version(current):
        raise ValueError("Downgrade")
    # Only the running desktop can install. doctor cannot enable help.
    root = folder()
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    path = root/PROBE
    save_result(path, data)
    try:
        probe()
        if read(path) != data:
            raise ValueError("Changed during probe")
    finally:
        path.unlink(missing_ok=True)
    return release, data


def activate(prepared, current):
    from wordbricks import save_result
    release, data = prepared
    if package(data, fresh=True)[0] != release or version(release) <= version(current):
        raise ValueError("Stale update")
    root = folder()
    live = root/ACTIVE
    if live.exists():
        try:
            previous = read(live)
            previous_version = package(previous)[0]
        except ValueError:
            # The launcher fell back to the last valid package or the base.
            previous_version = None
        if previous_version:
            if version(previous_version) > version(current):
                raise ValueError("Newer installation")
            save_result(root/PREVIOUS, previous)
    save_result(live, data)


class InstalledCopyMismatch(ValueError):
    """A running older window found locally changed files of the target version."""


def check_installed_copy(staged):
    """Confirm an in-place update before probing the installed launch path."""
    for source in staged.rglob("*"):
        installed = ENTRY.parent / source.relative_to(staged)
        plain(installed)
        if source.is_dir():
            if not installed.is_dir():
                raise ValueError("Unexpected SDK directory")
        elif (not installed.is_file() or installed.stat().st_size != source.stat().st_size
              or installed.read_bytes() != source.read_bytes()):
            raise InstalledCopyMismatch("Installed SDK differs from the signed release")


@contextmanager
def selected(base, testing=False):
    """Never import from a writable unpacked cache. Keep one verified rollback."""
    root = folder()
    names = [PROBE] if testing else [ACTIVE, PREVIOUS]
    for name in names:
        path = root/name
        if not path.exists():
            if testing:
                raise ValueError("Missing candidate")
            continue
        # The window may run for weeks. System temp cleaners can remove
        # catalogs and lazy imports from a still-running process overnight.
        # Keep a fresh private copy beside the signed packages for this run.
        plain(root)
        with tempfile.TemporaryDirectory(prefix="wb-session-", dir=root) as tmp:
            try:
                release, archive = package(read(path), fresh=testing)
                if version(release) <= version(base):
                    if not testing:
                        break
                    if release != base:
                        raise ValueError("Outdated candidate")
                    # A still-running older app requested the probe after the
                    # source directory was updated. Test what restart will use.
                    unpack(release, archive, Path(tmp))
                    check_installed_copy(Path(tmp))
                    break
                unpack(release, archive, Path(tmp))
            except (OSError, ValueError, zipfile.BadZipFile):
                if testing:
                    raise
                continue
            yield Path(tmp)
            return
    yield None
