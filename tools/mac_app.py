"""Make a local Finder launcher for this checkout with the current Python."""
from pathlib import Path
import plistlib
import shlex
import sys
import struct


def create():
    if sys.platform != "darwin":
        raise SystemExit("Use macOS to create the launcher.")
    import tkinter as tk
    if tk.TkVersion < 9:
        raise SystemExit("Use a Python with Tk 9 for menu bar support.")
    base = Path(__file__).resolve().parents[1]
    app = base / "WordBricks SDK.app"
    contents = app / "Contents"
    exe = contents / "MacOS" / "WordBricks"
    exe.parent.mkdir(exist_ok=True, parents=True)
    resources = contents / "Resources"
    resources.mkdir(exist_ok=True)
    png = (base / "brand" / "sdk.png").read_bytes()
    header = struct.pack(">4sI4sI", b"icns", len(png)+16, b"ic07", len(png)+8)
    (resources / "WordBricks.icns").write_bytes(header + png)
    (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
        CFBundleName="WordBricks SDK", CFBundleDisplayName="WordBricks SDK",
        CFBundleIdentifier="uz.vetka.wordbricks.sdk", CFBundlePackageType="APPL",
        CFBundleExecutable=exe.name, CFBundleIconFile="WordBricks.icns", CFBundleVersion="1", NSHighResolutionCapable=True,
        LSUIElement=True)))
    # Replacing Finder's process with exec can leave the status item off screen
    # on macOS 26. Keep the shell until Tk exits, including on a failed launch.
    command = shlex.join([sys.executable, "-E", "-s", str(base / "launch.py"), "--finder"])
    exe.write_text(f"#!/bin/sh\n{command}\nexit $?\n", encoding="utf-8")
    exe.chmod(0o755)
    print(app)


if __name__ == "__main__":
    create()
