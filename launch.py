"""Open the desktop app or test Tk, without changing installed runtimes."""
if __name__ == "__main__":
    import sys
    sys.dont_write_bytecode = True
    from first_run import require
    require()

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if sys.version_info < (3, 10):
    sys.exit("Python 3.10+ required. Select an interpreter via WORDBRICKS_PYTHON.")

from diagnostics import SDK, record, draft


def libraries(tk, prefix):
    paths = {}
    for var, name, script in (("TCL_LIBRARY", f"tcl{tk.TclVersion}", "init.tcl"),
                              ("TK_LIBRARY", f"tk{tk.TkVersion}", "tk.tcl")):
        folder = prefix / "tcl" / name
        if not (folder / script).is_file():
            return {}
        paths[var] = folder
    return paths


def retry_local(paths, doctor):
    # A failed Tcl initialization can leave the interpreter unusable. Retry once
    # with a fresh process and only the scripts shipped by this same Python.
    with tempfile.TemporaryDirectory(prefix="wb-tk-") as temp:
        env = os.environ.copy()
        for var, folder in paths.items():
            target = Path(temp) / folder.name
            shutil.copytree(folder, target)
            env[var] = str(target)
        command = [sys.executable, str(Path(__file__).resolve()), "--local-tk"]
        if doctor:
            command.append("doctor")
            if "--probe-update" in sys.argv:
                command.append("--probe-update")
        elif "--contribute-only" in sys.argv[1:]:
            command.append("--contribute-only")
        if not doctor and "--at-login" in sys.argv[1:]:
            command.append("--at-login")
        return subprocess.run(command, env=env).returncode


def main(doctor=False, local=False):
    if doctor:
        print("SDK", SDK, "Python", sys.version.split()[0], "CLI ready", flush=True)
    try:
        import tkinter as tk
        paths = {}
        if sys.platform == "win32" and not local:
            paths = libraries(tk, Path(sys.base_prefix))
            for var, path in paths.items():
                os.environ.setdefault(var, str(path))
        try:
            root = tk.Tk()
        except tk.TclError:
            if not paths:
                raise
            print("Tk failed. Retrying once with a temporary copy of the installed Tcl/Tk scripts.", flush=True)
            return retry_local(paths, doctor)
        if doctor:
            root.withdraw()
            import developer
            with tempfile.TemporaryDirectory() as folder:
                previous = developer.CACHE, developer.project.LINK
                try:
                    developer.CACHE = Path(folder)
                    developer.project.LINK = developer.CACHE / "project.json"
                    app = developer.Desktop(root)
                    root.withdraw()
                    root.update_idletasks()
                    app.remove_tray()
                finally:
                    developer.CACHE, developer.project.LINK = previous
                    root.destroy()
            print("GUI ready", "(temporary Tcl/Tk)" if local else "(installed Tcl/Tk)")
        else:
            import developer
            only_help = "--contribute-only" in sys.argv[1:]
            if developer.main(root=root, only_help=only_help, at_login="--at-login" in sys.argv[1:]):
                # The old window and its OS lock are gone. Keep the stable entry point.
                import desktop_update
                args = ["--contribute-only"] if only_help else []
                subprocess.Popen(desktop_update.command(*args), cwd=desktop_update.ENTRY.parent)
    except Exception as exc:
        report = record("startup", exc)
        print("Cannot open the window. Check python -m tkinter on a desktop.")
        print("Windows: install Tcl/Tk via the Python installer or set WORDBRICKS_PYTHON.")
        print("Offline alternative: python wordbricks.py build examples/ru.arb examples/memory.json .work/packs")
        print("Local diagnosis:", report)
        print("Optional public draft (nothing sent):", draft(report))
        return 2 if doctor else 1
    return 0


def desktop():
    global SDK, record, draft
    import desktop_update
    cli = sys.argv[1:2] == ["--project-cli"]
    doctor = not cli and "doctor" in sys.argv[1:]
    testing = not cli and "--probe-update" in sys.argv[1:]
    if testing and not doctor:
        return 2
    sys.dont_write_bytecode = True
    with desktop_update.selected(SDK, testing) as release:
        if release:
            sys.path.insert(0, str(release))
            sys.modules.pop("diagnostics", None)
            import diagnostics
            SDK, record, draft = diagnostics.SDK, diagnostics.record, diagnostics.draft
        if cli:
            import runpy
            del sys.argv[1]
            runpy.run_module("project", run_name="__main__")
            return 0
        result = main(doctor=doctor, local="--local-tk" in sys.argv[1:])
        if result and release and not doctor and "--recovered" not in sys.argv and desktop_update.rollback(SDK):
            subprocess.Popen(desktop_update.command("--recovered", *sys.argv[1:]), cwd=desktop_update.ENTRY.parent)
        return result


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    import desktop_update
    try:
        sys.exit(desktop())
    except desktop_update.InstalledCopyMismatch:
        if "--probe-update" in sys.argv and "doctor" in sys.argv:
            # The parent suppresses all diagnostic output to protect local paths.
            sys.exit(42)
        raise
