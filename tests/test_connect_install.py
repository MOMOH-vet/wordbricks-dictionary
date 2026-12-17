from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import connect_install as install
import project


class Content(unittest.TestCase):
    def test_targets_and_opt_in(self):
        for platform,markers in [('Unity',['Assets','ProjectSettings']), ('Flutter',['pubspec.yaml']), ('Web',['index.html'])]:
            with self.subTest(platform=platform), TemporaryDirectory() as d:
                root=Path(d)
                for name in markers:
                    (root/name).touch() if '.' in name else (root/name).mkdir()
                self.assertEqual(install.detect(root),platform)
                target=root/install.PATHS[platform]
                project.connect(root,'ru',['en'])
                self.assertFalse(target.exists())
                for _ in range(2):
                    project.connect(root,'ru',['en'],content=platform)
                    self.assertTrue((target/'LICENSE').exists())
                (target/'LICENSE').write_bytes(b'author')
                with self.assertRaises(ValueError):
                    project.connect(root,'ru',['fr'],content=platform)
                self.assertEqual((target/'LICENSE').read_bytes(),b'author')
                self.assertEqual(project.read_config(root)['languages'][0]['locale'],'en')

    def test_no_escape_or_partial_write(self):
        with TemporaryDirectory() as d, TemporaryDirectory() as elsewhere:
            root=Path(d)
            with patch.object(project,'write_config',side_effect=OSError):
                with self.assertRaises(OSError):
                    project.connect(root,'ru',['en'],content='Web')
            self.assertFalse((root/install.PATHS['Web']).exists())
            try:
                (root/'lib').symlink_to(elsewhere,target_is_directory=True)
            except OSError:
                self.skipTest('Symlink privileges required')
            with self.assertRaises(ValueError):
                project.connect(root,'ru',['en'],content='Flutter')
            self.assertEqual(list(Path(elsewhere).iterdir()),[])
