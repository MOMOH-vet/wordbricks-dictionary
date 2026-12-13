"""Start with an installed desktop Python. Keep the CLI usable without Tk."""
import sys
from pathlib import Path
import os

if sys.version_info < (3, 10):
    sys.exit("Python 3.10+ required. Select an interpreter via WORDBRICKS_PYTHON.")

from diagnostics import record, draft


def main():
    os.chdir(Path(__file__).resolve().parent)
    if sys.platform == "win32":
        for var, name, script in (("TCL_LIBRARY", "tcl8.6", "init.tcl"), ("TK_LIBRARY", "tk8.6", "tk.tcl")):
            path = Path(sys.base_prefix) / "tcl" / name
            if (path / script).is_file():
                os.environ.setdefault(var, str(path))
    try:
        import developer
        developer.main()
    except Exception as exc:
        report = record("startup", exc)
        print("Cannot open the window. Check python -m tkinter on a desktop.")
        print("Windows: install Tcl/Tk via the Python installer or set WORDBRICKS_PYTHON.")
        print("Offline alternative: python wordbricks.py build examples/ru.arb examples/memory.json .work/packs")
        print("Local diagnosis:", report)
        print("Optional public draft (nothing sent):", draft(report))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
