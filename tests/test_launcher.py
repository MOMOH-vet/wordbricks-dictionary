"""Exercise the same probe as the desktop, including the Windows wrapper in CI."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import launch


class Launcher(unittest.TestCase):
    def test_copy_only_installed_pair(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "Python проба"
            tk = SimpleNamespace(TclVersion=8.6, TkVersion=8.6)
            for directory, script in (("tcl8.6", "init.tcl"), ("tk8.6", "tk.tcl")):
                self.assertEqual(launch.libraries(tk, root), {})
                target = root / "tcl" / directory
                target.mkdir(parents=True)
                (target/script).write_text("test")
            installed = launch.libraries(tk, root)
            self.assertEqual(set(installed), {"TCL_LIBRARY", "TK_LIBRARY"})
            seen = []

            def child(command, env):
                self.assertEqual(command[0], sys.executable)
                self.assertEqual(command[-2:], ["--local-tk", "doctor"])
                for var, original in installed.items():
                    duplicate = Path(env[var])
                    self.assertNotEqual(original, duplicate)
                    self.assertEqual(next(duplicate.iterdir()).read_text(), "test")
                    seen.append(duplicate)
                return SimpleNamespace(returncode=2)

            previous = os.environ.copy()
            with patch.object(launch.subprocess, "run", side_effect=child):
                self.assertEqual(launch.retry_local(installed, True), 2)
            self.assertTrue(seen and not any(path.exists() for path in seen))
            self.assertEqual(previous, dict(os.environ))

    def test_retry_only_once_and_only_on_windows(self):
        class TclError(Exception):
            pass

        def fail():
            raise TclError("init.tcl")

        tk = SimpleNamespace(Tk=fail, TclError=TclError)
        with patch.dict(sys.modules, {"tkinter": tk}), patch.object(launch, "record", return_value={}), \
                patch.object(launch, "draft"), patch.object(launch, "retry_local", return_value=0) as retry, \
                patch.object(launch, "libraries", return_value={"TCL_LIBRARY": "installed"}), \
                patch.dict(os.environ), patch("sys.stdout", new_callable=io.StringIO):
            with patch.object(sys,"platform","win32"):
                self.assertEqual(launch.main(True), 0)
                self.assertEqual(launch.main(True, local=True), 2)
            with patch.object(sys,"platform","linux"):
                self.assertEqual(launch.main(True), 2)
            retry.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_windows_cmd(self):
        def check(env):
            result = subprocess.run([os.environ["COMSPEC"],"/d","/c","Windows.cmd doctor"],
                                    env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=40)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(b"GUI ready", result.stdout)

        env = os.environ.copy()
        env.pop("WORDBRICKS_PYTHON", None)
        check(dict(env, WORDBRICKS_PYTHON=sys.executable))
        with tempfile.TemporaryDirectory() as folder:
            alias = Path(folder) / "Microsoft" / "WindowsApps"
            alias.mkdir(parents=True)
            (alias / "python.exe").write_bytes(b"alias")
            runtime = alias / "PythonSoftwareFoundation.Python.3.12"
            # A genuine runtime under WindowsApps must still be considered.
            subprocess.run([os.environ["COMSPEC"],"/d","/c","mklink","/J",str(runtime),
                            str(Path(sys.executable).parent)], check=True, capture_output=True)
            try:
                env["LOCALAPPDATA"] = folder
                env["PATH"] = os.pathsep.join([str(alias),str(runtime),os.environ["SystemRoot"] + r"\System32"])
                check(env)
            finally:
                os.rmdir(runtime)

    @unittest.skipUnless(os.name == "nt", "Windows Tcl/Tk layout")
    def test_real_tk_from_temporary_directory(self):
        import tkinter as tk
        paths = launch.libraries(tk, Path(sys.base_prefix))
        self.assertEqual(len(paths), 2)
        self.assertEqual(launch.retry_local(paths, True), 0)
