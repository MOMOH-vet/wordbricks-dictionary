"""Give the Tk status item a fresh macOS process and a display-scale AppKit icon."""
import ctypes as c
import json
import os
import signal
import stat
import subprocess
import sys

from desktop_style import BRAND
from login_start import LABEL


# A Tk status item created after exec can belong to a stale PID version in
# macOS Control Center. Keep the established launcher and start Tk in a new PID.
_REPLACED = "WORDBRICKS_MAC_REPLACED_PID"
_PARENT = "WORDBRICKS_MAC_RESTART_PIPE"
_writer = None


def needs_fresh_process():
    """Called once, only by the owner of the desktop lock."""
    global _writer
    parent, _, descriptor = os.environ.pop(_PARENT, "").partition(":")
    replaced = os.environ.pop(_REPLACED, "") == str(os.getpid())
    if parent == str(os.getppid()) and descriptor.isdecimal() and len(descriptor) <= 8:
        fd = int(descriptor)
        if fd < 3 or not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise ValueError("Invalid Mac restart pipe")
        os.set_inheritable(fd, False)
        _writer = fd
        return False
    if "--mac-ui" in sys.argv[1:]:
        return False
    # Support already installed .app shortcuts that exec Python directly.
    service = os.environ.get("XPC_SERVICE_NAME", "")
    finder = service.startswith("application." + LABEL + ".")
    # Older updaters drop --at-login when the user opens the window.
    login_reopen = service == LABEL and "--at-login" not in sys.argv[1:]
    return (finder or login_reopen or replaced or "--after-update" in sys.argv[1:]
            or "--recovered" in sys.argv[1:])


def request_restart(args, reminder):
    if _writer is None:
        # Both generations of the Mac bootstrap use execv. The PID matches
        # only that replacement, never a probe or a separately launched SDK.
        os.environ[_REPLACED] = str(os.getpid())
        return False
    # Reuse the same parent across updates. The pipe is private to this pair.
    message = json.dumps([args, reminder]).encode("utf-8")
    if len(message) > 512 or os.write(_writer, message) != len(message):
        raise OSError("Incomplete Mac restart request")
    return True


def start_fresh(command, reminder_key):
    flags = ("--at-login", "--after-update", "--contribute-only", "--recovered", "--finder")
    args = [arg for arg in sys.argv[1:] if arg in flags]
    if "--at-login" not in args and os.environ.get("XPC_SERVICE_NAME") != LABEL:
        subprocess.Popen(command(*args, "--mac-ui"), start_new_session=True)
        return

    # launchd reaps the whole login job if the leader exits. Wait for one UI
    # at a time. Only an explicit update can request another launch.
    _hide_parent()
    env = os.environ.copy()
    reminder = env.pop(reminder_key, None)
    while True:
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as pipe:
            with os.fdopen(writer, "wb"):
                child_env = dict(env, **{_PARENT: f"{os.getpid()}:{writer}"})
                if reminder:
                    child_env[reminder_key] = reminder
                process = subprocess.Popen(command(*args), env=child_env, pass_fds=(writer,))
            previous = signal.signal(signal.SIGTERM, lambda *_: process.terminate())
            try:
                if process.wait():
                    return
            finally:
                signal.signal(signal.SIGTERM, previous)
            data = pipe.read(513)
        if not data:
            return
        args, reminder = json.loads(data)
        if any(arg not in ("--at-login", "--after-update", "--contribute-only") for arg in args):
            raise ValueError("Unexpected desktop restart flags")


def _objc():
    objc = c.CDLL("/usr/lib/libobjc.A.dylib")
    ptr = c.c_void_p
    for fn in (objc.objc_getClass, objc.sel_registerName):
        fn.argtypes = [c.c_char_p]
        fn.restype = ptr

    def send(obj, selector, *args, result=ptr, arg=ptr):
        signature = c.CFUNCTYPE(result, ptr, ptr, *([arg] * len(args)))
        return signature(("objc_msgSend", objc))(obj, objc.sel_registerName(selector), *args)

    return objc, send


def _hide_parent():
    # Destroying the bootstrap's Tk root leaves a Dock entry for the waiting
    # process. Only the interactive child should be in the app switcher.
    try:
        objc, send = _objc()
        app = send(objc.objc_getClass(b"NSApplication"), b"sharedApplication")
        send(app, b"setActivationPolicy:", 1, arg=c.c_long, result=c.c_bool)  # accessory
    except (OSError, AttributeError, c.ArgumentError):
        pass  # The desktop must still start if the Dock integration fails.


def set_template(title, path=BRAND / "ui" / "menu.svg"):
    # Tk 9.0 converts even an nsimage to a 1x bitmap and drops its template flag.
    # Use only the SDK's own status button, immediately after Tk creates it.
    objc, send = _objc()

    def items(array):
        iterator = send(array, b"objectEnumerator")
        while item := send(iterator, b"nextObject"):
            yield item

    def views(view):
        yield view
        for child in items(send(view, b"subviews")):
            yield from views(child)

    def string(data):
        return send(objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", data, arg=c.c_char_p)

    app = send(objc.objc_getClass(b"NSApplication"), b"sharedApplication")
    button = objc.objc_getClass(b"NSStatusBarButton")
    tooltip = string(title.encode())
    for window in items(send(app, b"windows")):
        for view in views(send(window, b"contentView")):
            if not send(view, b"isKindOfClass:", button, result=c.c_bool):
                continue
            if not send(send(view, b"toolTip"), b"isEqualToString:", tooltip, result=c.c_bool):
                continue
            image = send(send(objc.objc_getClass(b"NSImage"), b"alloc"),
                         b"initWithContentsOfFile:", string(os.fsencode(path)))
            if not image:
                return False
            try:
                send(image, b"setTemplate:", True, arg=c.c_bool, result=None)
                send(view, b"setImage:", image, result=None)
                return send(send(view, b"image"), b"isTemplate", result=c.c_bool)
            finally:
                send(image, b"release", result=None)
    return False
