"""Exercise version changes in private fixtures, never in the live installation."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install
import instance


class Install(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "WordBricks"
        self.data = self.home / ".work" / "weekly" / "outbox" / "pending.json"
        self.data.parent.mkdir(parents=True)
        self.data.write_bytes(b"unconfirmed")
        self.first = self.package("0.11.0-preview.1")
        self.next = self.package("0.11.0-preview.2")
        self.live = install.install(self.first, self.home, self.probe)

    def package(self, version):
        root = self.root / ("Проба " + version)
        files = {}
        for key in install.REQUIRED:
            item = root / key
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(version.encode())
            files[key] = hashlib.sha256(item.read_bytes()).hexdigest()
        (root / install.INDEX).write_text(json.dumps(dict(sdk=version, files=files)))
        return root

    def probe(self, root):
        install.inventory(root, managed=True)

    def test_replace_only_managed_program(self):
        preferences = self.home / "help.json"
        projects = self.home / ".work" / "project.json"
        preferences.write_bytes(b'{"mode":"paused"}')
        projects.write_bytes(b'[{"folder":"game"}]')
        (self.next / ".work").mkdir()
        (self.next / ".work/draft.txt").write_text("private")
        self.assertEqual(install.install(self.next, self.home, self.probe), self.live)
        self.assertEqual(install.install(self.next, self.home, self.probe), self.live)
        self.assertEqual((self.live / "launch.py").read_text(), "0.11.0-preview.2")
        self.assertFalse((self.live / ".work").exists())
        self.assertFalse((self.home / "previous").exists())
        self.assertEqual(preferences.read_bytes(), b'{"mode":"paused"}')
        self.assertEqual(projects.read_bytes(), b'[{"folder":"game"}]')
        self.assertTrue((self.first / "launch.py").exists())
        with self.assertRaises(ValueError):
            install.install(self.first, self.home, self.probe)
        self.assertEqual(self.data.read_bytes(), b"unconfirmed")
        with patch.object(instance, "home", return_value=self.home), patch.object(
                instance, "__file__", str(self.live / "instance.py")), patch("sys.platform", "win32"):
            self.assertEqual(instance.data_folder(), self.home / ".work")

    def test_failed_probe_rollback_and_interrupted_move(self):
        def fail_after_move(root):
            if root == self.live:
                raise OSError("simulated startup failure")
        with self.assertRaises(OSError):
            install.install(self.next, self.home, fail_after_move)
        self.assertEqual((self.live / "launch.py").read_text(), "0.11.0-preview.1")
        self.live.rename(self.home / "previous")
        self.assertEqual(install.install(self.next, self.home, self.probe), self.live)
        self.assertEqual(self.data.read_bytes(), b"unconfirmed")

    def test_occupied_and_unexpected_files_stop_update(self):
        with instance.exclusive(self.home / "desktop.lock") as locked:
            self.assertTrue(locked)
            with self.assertRaises(ValueError):
                install.install(self.next, self.home, self.probe)
        extra = self.live / "my-project.arb"
        extra.write_text("keep")
        with self.assertRaises(ValueError):
            install.install(self.next, self.home, self.probe)
        self.assertEqual(extra.read_text(), "keep")
        extra.unlink()
        (self.live / "launch.py").write_text("manual changes")
        with self.assertRaises(ValueError):
            install.install(self.next, self.home, self.probe)
        self.assertEqual((self.live / "launch.py").read_text(), "manual changes")
        self.assertEqual(self.data.read_bytes(), b"unconfirmed")

    def test_second_probe_after_interrupted_swap(self):
        self.live.rename(self.home / "previous")
        import shutil
        shutil.copytree(self.next, self.live)
        (self.live / install.MARK).write_bytes(hashlib.sha256((self.live / install.INDEX).read_bytes()).digest())
        def broken(root):
            if root == self.live:
                raise OSError("interrupted first boot")
        with self.assertRaises(OSError):
            install.install(self.next, self.home, broken)
        self.assertEqual((self.live / "launch.py").read_text(), "0.11.0-preview.1")
        install.install(self.next, self.home, self.probe)
        self.assertEqual(self.data.read_bytes(), b"unconfirmed")

    def test_cleanup_interruption_keeps_single_live_version(self):
        move = Path.rename
        def interrupt(path, target):
            move(path, target)
            if target.name == "retired":
                raise OSError("interrupted cleanup")
        with patch.object(Path, "rename", interrupt), self.assertRaises(OSError):
            install.install(self.next, self.home, self.probe)
        self.assertFalse((self.home / "previous").exists())
        self.assertEqual(install.install(self.next, self.home, self.probe), self.live)
        self.assertEqual(self.data.read_bytes(), b"unconfirmed")

    def test_modified_download(self):
        (self.next / "launch.py").write_text("changed")
        with self.assertRaises(ValueError):
            install.install(self.next, self.home, self.probe)
        self.assertEqual((self.live / "launch.py").read_text(), "0.11.0-preview.1")
