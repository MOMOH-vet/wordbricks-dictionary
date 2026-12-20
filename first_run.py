"""Safety notice for a new base distribution. No application imports, network or jobs."""
import hashlib
import os
from pathlib import Path
import stat
import sys

RELEASE = "0.26.0"
TITLE = f"WordBricks SDK {RELEASE}   /   Ветка (Vetka)"
NOTICE = (
    "До запуска проверьте архив по SECURITY.md. Программа получит права вашей учётной записи. "
    "Не запускайте её на устройстве с доступом к банковским системам или закрытым данным. "
    "Для локализации участие и ИИ не нужны.\n\n"
    "Verify this release before running it. The SDK runs with your account permissions. "
    "Do not use it on devices with access to banking or confidential systems. "
    "Help and paid AI are optional."
)


def receipt():
    directory = Path(os.environ["LOCALAPPDATA"]) / "WordBricks" if sys.platform == "win32" else Path.home() / ".wordbricks"
    return directory / ("notice-" + RELEASE)


def ask():
    if sys.stdin is not None and sys.stdout is not None and "--finder" not in sys.argv[1:]:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(errors="backslashreplace")
        print(TITLE, NOTICE, sep="\n\n", flush=True)
        try:
            return input("\nПродолжить? Для согласия введите yes / Enter yes to continue: ").strip().lower() in ("yes","да")
        except EOFError:
            return False
    if sys.platform == "win32":
        import ctypes
        return ctypes.windll.user32.MessageBoxW(None, NOTICE+"\n\nПродолжить? / Continue?", TITLE, 0x134) == 6
    from tkinter import messagebox
    return messagebox.askyesno(TITLE, NOTICE+"\n\nПродолжить? / Continue?", default="no")


def ordinary(path):
    mode = path.lstat()
    return not (stat.S_ISLNK(mode.st_mode) or getattr(mode,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def accepted(*, unattended=False):
    # This is an acknowledgement only. Artifact verification must happen
    # independently of this download, before even this script is run.
    path = receipt()
    expected = hashlib.sha256((TITLE+"\n"+NOTICE).encode()).hexdigest().encode("ascii")
    if path.parent.exists() and not ordinary(path.parent):
        return False
    if path.exists() or path.is_symlink():
        if not ordinary(path) or not path.is_file():
            return False
        if path.stat().st_size == len(expected) and path.read_bytes() == expected:
            return True
    if unattended or not ask():
        return False
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    import tempfile
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as output:
        output.write(expected)
    try:
        os.replace(output.name,path)
    finally:
        Path(output.name).unlink(missing_ok=True)
    return True


def require():
    try:
        if accepted(unattended=any(arg in ("--at-login", "--probe-update") for arg in sys.argv[1:])):
            return
    except (OSError, KeyError, UnicodeError):
        pass
    raise SystemExit(3)


if __name__ == "__main__":
    require()
