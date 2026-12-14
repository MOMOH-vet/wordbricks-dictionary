"""Short project writes and one running desktop per OS user, across SDK folders."""
from contextlib import contextmanager
import errno
import hashlib
import os
from pathlib import Path
import sys


def home():
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "WordBricks"
    return Path.home() / ".wordbricks"


@contextmanager
def exclusive(path):
    """The OS releases the lock after a crash. Never unlink a live lock file."""
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Проверьте каталог WordBricks")
    with path.open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
                raise
            yield False
        else:
            yield True


@contextmanager
def project_write(folder):
    # A bounded number of lock files, outside the user's source tree.
    key = hashlib.sha256(os.fsencode(str(folder.resolve()).casefold())).hexdigest()[:2]
    with exclusive(home() / "locks" / key) as acquired:
        if not acquired:
            raise ValueError("Идёт запись проекта. Обновите список и повторите")
        yield


def data_folder():
    # Managed Windows updates swap only program files. Keep the portable layout elsewhere.
    if sys.platform == "win32" and Path(__file__).resolve().parent == (home() / "SDK").resolve():
        return home() / ".work"
    return Path(".work")
