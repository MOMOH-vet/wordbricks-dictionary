"""Visible per-user login entry. No service, elevation, shell, or restart loop."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys

import desktop_update

from wordbricks import save_result

LABEL = "uz.vetka.wordbricks.sdk"
TITLE = "WordBricks SDK"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command(only_help):
    entry = desktop_update.ENTRY
    python = Path(sys.executable).absolute()
    if sys.platform == "win32" and python.with_name("pythonw.exe").is_file():
        python = python.with_name("pythonw.exe")
    if not python.is_file() or not entry.is_file():
        raise ValueError("Missing desktop runtime")
    return [str(python), "-E", "-s", "-B", "-X", "utf8", str(entry), "--at-login"] + (
        ["--contribute-only"] if only_help else [])


def _quote(arg):
    # Desktop Entry string unescaping precedes Exec argument unquoting.
    if any(ord(c) < 32 for c in arg):
        raise ValueError("Invalid login path")
    quoted = "".join(("\\" if c in '"`$\\' else "")+c for c in arg)
    return '"' + quoted.replace("\\","\\\\").replace("%","%%") + '"'


def _file(args):
    if sys.platform == "darwin":
        path = Path.home()/"Library/LaunchAgents"/(LABEL+".plist")
        return path, plistlib.dumps(dict(Label=LABEL, ProgramArguments=args,
                                        LimitLoadToSessionType="Aqua", RunAtLoad=True))
    if sys.platform.startswith("linux"):
        xdg = Path(os.environ.get("XDG_CONFIG_HOME",""))
        if not xdg.is_absolute():
            xdg = Path.home()/".config"
        path = xdg/"autostart"/(LABEL+".desktop")
        statement = " ".join(map(_quote,args))
        return path, ("[Desktop Entry]\nType=Application\nName="+TITLE+
                      "\nTerminal=false\nExec="+statement+"\n").encode()
    raise OSError("This desktop has no supported login manager")


def _windows(args, enable):
    import winreg
    line = subprocess.list2cmdline(args)
    if enable and len(line.encode("utf-16-le")) > 518:
        raise ValueError("Choose a shorter SDK path")
    flags = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, flags) as key:
        try:
            current, kind = winreg.QueryValueEx(key,TITLE)
        except FileNotFoundError:
            current = None
        if current is not None and (kind != winreg.REG_SZ or not isinstance(current,str)
                or not current.endswith(("--at-login","--at-login --contribute-only"))
                or "launch.py" not in current):
            raise ValueError("Login name already used")
        if enable:
            winreg.SetValueEx(key,TITLE,0,winreg.REG_SZ,line)
            if winreg.QueryValueEx(key,TITLE) != (line,winreg.REG_SZ):
                raise OSError("Login registration failed")
        elif current is not None:
            winreg.DeleteValue(key,TITLE)
            try:
                winreg.QueryValueEx(key,TITLE)
            except FileNotFoundError:
                return
            raise OSError("Login entry still registered")


def configure(enable, only_help):
    args = command(only_help)
    if sys.platform == "win32":
        return _windows(args,enable)
    path, data = _file(args)
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Unexpected login link")
    if path.exists():
        if not path.is_file() or path.stat().st_size > 16384:
            raise ValueError("Unexpected login entry")
        old = path.read_bytes()
        if not (b"--at-login" in old and b"launch.py" in old and
                (LABEL.encode() if sys.platform=="darwin" else b"Name=WordBricks SDK\n") in old):
            raise ValueError("Login name already used")
        if enable and old == data:
            return
    if enable:
        save_result(path,data)
        if path.read_bytes()!=data:
            raise OSError("Login registration failed")
    else:
        path.unlink(missing_ok=True)
        try:
            path.lstat()
        except FileNotFoundError:
            return
        raise OSError("Login entry still registered")
