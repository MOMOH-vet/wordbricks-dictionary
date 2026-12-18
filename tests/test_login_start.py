"""Use only disposable login destinations, including on a developer's own workstation."""
from pathlib import Path
import os
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import login_start as login


class Login(unittest.TestCase):
    def test_files_safe_launch_and_removal(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp)), \
                patch.dict(os.environ, XDG_CONFIG_HOME=tmp):
            for platform in ("darwin","linux"):
                with patch.object(sys,"platform",platform):
                    args=login.command(True)
                    path,_=login._file(args)
                    self.assertTrue(path.is_relative_to(tmp))
                    login.configure(True,True)
                    first=path.read_bytes()
                    if platform=="darwin":
                        data=plistlib.loads(first)
                        self.assertEqual(data["ProgramArguments"],args)
                        self.assertTrue(data["RunAtLoad"])
                        self.assertNotIn("KeepAlive",data)
                    else:
                        self.assertIn(b"Terminal=false",first)
                        self.assertIn(b'"--at-login" "--contribute-only"',first)
                    login.configure(True,True)
                    self.assertEqual(first,path.read_bytes())
                    login.configure(True,False)
                    self.assertNotIn(b"--contribute-only",path.read_bytes())
                    login.configure(False,False)
                    self.assertFalse(path.exists())
                    login.configure(False,False)
                    path.write_bytes(b"another application")
                    for state in (True,False):
                        with self.assertRaises(ValueError):
                            login.configure(state,False)
                    self.assertEqual(path.read_bytes(),b"another application")

    def test_failed_revocation_must_not_look_successful(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp)), \
                patch.object(sys,"platform","darwin"):
            login.configure(True,False)
            with patch.object(Path,"unlink"), self.assertRaises(OSError):
                login.configure(False,False)
        registry = MagicMock(REG_SZ=1)
        registry.QueryValueEx.return_value = ("python launch.py --at-login", 1)
        with patch.dict(sys.modules,winreg=registry), self.assertRaises(OSError):
            login._windows(["python","launch.py","--at-login"],False)
        registry.DeleteValue.assert_called_once()

    def test_control_chars_and_field_codes(self):
        self.assertIn("%%",login._quote("50% project"))
        with self.assertRaises(ValueError):
            login._quote("bad\nname")

    @unittest.skipUnless(sys.platform=="win32","Windows registry")
    def test_windows_disposable_user_key(self):
        import winreg,uuid
        key=r"Software\WordBricks-SDK-Tests-"+uuid.uuid4().hex
        with patch.object(login,"RUN",key):
            try:
                login.configure(True,True)
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key) as test:
                    value,kind=winreg.QueryValueEx(test,login.TITLE)
                    self.assertEqual(kind,winreg.REG_SZ)
                    self.assertIn("--at-login --contribute-only",value)
                    login.configure(False,True)
                    with self.assertRaises(FileNotFoundError):
                        winreg.QueryValueEx(test,login.TITLE)
            finally:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER,key)
