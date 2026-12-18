"""Local outbox maintenance. No network, queue calls, or creation of a contributor ID."""
import re

from install import plain
import instance
import weekly
from wordbricks import sha


def _directory(path):
    try:
        plain(path)
    except FileNotFoundError:
        return False
    if not path.is_dir():
        raise ValueError("Unexpected outbox path")
    return True


def _profile():
    home = instance.home()
    if not _directory(home):
        return None
    path = home / "contributor.json"
    if not path.exists():
        return None
    plain(path)
    key = weekly.read(path, 128)
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("Invalid profile")
    return sha(key.encode())[:16]


def pending(root):
    """Return identities of retryable envelope files, not reports, leases or receipts."""
    if not _directory(root.parent) or not _directory(root):
        return ()
    profile = _profile()
    entries = []
    for name in ("cloud", "expressions", "outbox"):
        base = root / name
        if not _directory(base) or (name != "outbox" and profile is None):
            continue
        for page in base.iterdir():
            if not re.fullmatch(r"(?:b[0-3][0-9]{2}|x001|[0-9]{4}-[0-9]{2}-[0-9]{2})", page.name):
                continue
            if not _directory(page):
                continue
            users = ([path for path in page.iterdir() if re.fullmatch("[a-f0-9]{64}", path.name)]
                     if name == "outbox" else [page / profile])
            for user in users:
                if not _directory(user):
                    continue
                for directory, group in ((user,"collection.pending"),(user/"reviews","group.pending")):
                    if directory != user and not _directory(directory):
                        continue
                    for path in directory.iterdir():
                        if path.name != group and not re.fullmatch(r"[a-f0-9]{32}\.pending\.json", path.name):
                            continue
                        plain(path)
                        if not path.is_file():
                            raise ValueError("Unexpected pending entry")
                        info = path.lstat()
                        entries.append((path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
    return tuple(sorted(entries))


def discard(root, confirmed):
    current = pending(root)
    if current != confirmed:
        raise ValueError("Saved replies changed")
    for path, *_ in current:
        path.unlink()


def forget_device(root):
    if pending(root) or (instance.home() / "help.json").exists():
        raise ValueError("Stop participation and resolve pending replies first")
    if _profile() is not None:
        (instance.home() / "contributor.json").unlink()
