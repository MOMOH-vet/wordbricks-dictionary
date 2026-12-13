"""Keep the manual copy/paste path in sync with the bundled adapters and catalog."""
import tempfile
import unittest
from pathlib import Path

import project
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

    def test_dictionary_samples(self):
        for name in guide.WORDS:
            _, code, path = guide.example(name)
            self.assertIsNone(path)
            compile(code, "<dictionary>", "exec")
            self.assertIn("from wordbricks import ", code)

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
