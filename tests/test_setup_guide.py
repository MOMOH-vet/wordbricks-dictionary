"""Keep the manual copy/paste path in sync with the bundled adapters and catalog."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import project
import game_project
import setup_guide as guide


class ManualSetup(unittest.TestCase):
    def test_examples_follow_config(self):
        for src in project.NAMES:
            for dest in project.NAMES:
                if src == dest:
                    continue
                config = project.manifest(src, [dest])
                _, _, original, translation = guide.sample(config)
                self.assertEqual(project.translated(None, config, dest)[guide.PLAY], translation)
                for choice in guide.PLATFORMS:
                    with self.subTest(platform=choice, source=src, target=dest):
                        _, text, path = guide.example(choice, config)
                        self.assertIn(original, text)
                        self.assertTrue('"' + dest + '"' in text or "'" + dest + "'" in text)
                        if path:
                            self.assertTrue((guide.SDK_ROOT / path).is_file())
                        if choice == "Python":
                            compile(text, "<localization>", "exec")

    def test_project_example_in_isolated_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Проба SDK & Python"
            folder.mkdir()
            project.connect(folder, "ru", ["en"])
            config = project.read_config(folder)
            _, code, adapter = guide.example("Python", config)
            guide.save_adapter(adapter, folder)
            script = folder / "example.py"
            script.write_text(code, encoding="utf-8")
            cache = folder / ".language-cache"
            cache.mkdir()
            digest = config["languages"][0]["sha256"]
            (cache / (digest+".json")).write_bytes((project.CATALOG/"en.json").read_bytes())
            # Keep the project outside the runtime's module search path, even on Unix.
            (root / "wordbricks_game.py").write_text("raise AssertionError('Wrong adapter')")
            for cwd in (folder, root):
                result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(script)],
                                        cwd=cwd, capture_output=True, timeout=20, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), "Play")

    def test_powershell_console_path(self):
        with patch.object(sys,"platform","win32"), patch.object(sys,"executable","D:/It’s/pythonw.exe"):
            self.assertIsNone(guide.python_command())
        with patch.object(sys,"platform","win32"), patch.object(sys,"executable","D:/It's here/pythonw.exe"):
            self.assertEqual(guide.python_command().replace(chr(92), "/"),
                             "& 'D:/It''s here/python.exe' -B -X utf8 ./example.py")

    def test_dictionary_samples(self):
        for name in guide.WORDS:
            _, code, path = guide.example(name)
            self.assertIsNone(path)
            compile(code, "<dictionary>", "exec")
            self.assertIn("from wordbricks import ", code)

    def test_linked_game_example_uses_the_selected_game_without_the_sdk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            item = game_project.attach(root, "fr","uz",length=4)
            for name in guide.GAME_CLIENTS:
                _, text, adapter = guide.game_example(name, item)
                self.assertIn("fr-uz-l4", text)
                self.assertNotIn("en-ru-l5-d1", text)
                self.assertTrue((guide.SDK_ROOT / adapter).is_file())
                if name == "Python":
                    guide.save_adapter(adapter, root)
                    script = root/"example.py"
                    script.write_text(text, encoding="utf-8")
                    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(script)],
                                            cwd=root.parent, capture_output=True, timeout=15, encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(result.stdout.strip())

    def test_install_does_not_replace_files(self):
        with tempfile.TemporaryDirectory() as folder:
            for choice in guide.PLATFORMS:
                _, _, path = guide.example(choice)
                if path:
                    target = Path(folder) / Path(path).name
                    guide.save_adapter(path, Path(folder))
                    self.assertEqual(target.read_bytes(), (guide.SDK_ROOT / path).read_bytes())
                    target.write_bytes(b"custom changes")
                    with self.assertRaises(FileExistsError):
                        guide.save_adapter(path, Path(folder))
                    self.assertEqual(target.read_bytes(), b"custom changes")
