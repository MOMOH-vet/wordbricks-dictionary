"""Keep Tk's status item and callbacks, but let AppKit render its icon at display scale."""
import ctypes as c
import os

from desktop_style import BRAND


def set_template(title, path=BRAND / "ui" / "menu.svg"):
    # Tk 9.0 converts even an nsimage to a 1x bitmap and drops its template flag.
    # Use only the SDK's own status button, immediately after Tk creates it.
    objc = c.CDLL("/usr/lib/libobjc.A.dylib")
    ptr = c.c_void_p
    for fn in (objc.objc_getClass, objc.sel_registerName):
        fn.argtypes = [c.c_char_p]
        fn.restype = ptr

    def send(obj, selector, *args, result=ptr, arg=ptr):
        signature = c.CFUNCTYPE(result, ptr, ptr, *([arg] * len(args)))
        return signature(("objc_msgSend", objc))(obj, objc.sel_registerName(selector), *args)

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
