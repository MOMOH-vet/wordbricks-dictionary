from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import unittest
import subprocess
import sys
from unittest.mock import patch

import connect_install as install
import project
import setup_guide


class Content(unittest.TestCase):
    def test_generated_languages_and_exact_lookups_match_their_sources(self):
        root=install.SOURCE.parent
        with TemporaryDirectory() as d:
            dest=Path(d)
            for name in ("tools/build_expressions.py","catalog/languages.json",
                         "connect/expressions.json","connect/context.json","connect/web/engine/models.json",
                         *(f"catalog/v1/{lang}.json" for lang in project.NAMES)):
                (dest/name).parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(root/name,dest/name)
            for directory in ("connect/flutter/lib","connect/unity"):
                (dest/directory).mkdir(parents=True)
            subprocess.run([sys.executable,"-B",str(dest/"tools/build_expressions.py")],check=True,timeout=15)
            for name in ("web/languages.json","web/expressions.mjs","flutter/lib/expressions.dart","unity/Expressions.cs"):
                self.assertEqual((dest/"connect"/name).read_bytes(),(install.SOURCE/name).read_bytes(),name)
        registry=json.loads((install.SOURCE/"web/languages.json").read_bytes())
        self.assertEqual([row["code"] for row in registry["languages"]],list(project.NAMES))
        self.assertEqual({(p["from"],p["to"]) for p in registry["pairs"]},
                         {(a,b) for a in project.NAMES for b in project.NAMES if a!=b})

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
                self.assertFalse(setup_guide.installed_content(root))
                for _ in range(2):
                    project.connect(root,'ru',['en'],content=platform)
                    self.assertTrue((target/'LICENSE').exists())
                    if platform=='Web':
                        for module in ('visual.mjs','surface.mjs','reader.mjs','edition.mjs','balloons.mjs','inscriptions.mjs','author.mjs','text.mjs','languages.json'):
                            self.assertEqual((target/module).read_bytes(),
                                             (install.SOURCE/'web'/module).read_bytes())
                    choices = setup_guide.installed_content(root)
                    self.assertEqual(choices, ['Connect для '+platform])
                    self.assertIn('Привет, мир!', setup_guide.example(choices[0])[1])
                (target/'LICENSE').write_bytes(b'author')
                with self.assertRaises(ValueError):
                    project.connect(root,'ru',['fr'],content=platform)
                self.assertEqual((target/'LICENSE').read_bytes(),b'author')
                self.assertEqual(project.read_config(root)['languages'][0]['locale'],'en')

    def test_connect_examples_use_declared_languages(self):
        for choice in setup_guide.CONTENT:
            settings = dict(source="ja",languages=["fr","en"])
            note,snippet,path = setup_guide.example(choice,content=settings)
            self.assertIsNone(path)
            self.assertIn("Bonjour le monde !",note)
            self.assertIn("こんにちは、世界！",snippet)
            self.assertIn("ja",snippet)
            self.assertIn("fr",snippet)
            self.assertNotIn("Привет",snippet)
            reverse = dict(source="en",languages=["ru"])
            self.assertEqual(setup_guide.content_sample(reverse),("en","ru","Hello, world!","Привет, мир!"))
            self.assertIn('"en", "ru"',setup_guide.example("Connect для Unity",content=reverse)[1])

    def test_content_only_and_interface_keep_independent_languages(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            with patch.object(project,"LINK",root/"refs.json"):
                path=project.connect(root,"ja",["en","fr"],content="Web",interface=False)
                self.assertFalse((root/"wordbricks.json").exists())
                self.assertEqual(path,root/"wordbricks.connect.json")
                self.assertEqual(project.read_content(root),dict(format="wordbricks.connect.v1",
                    platform="Web",source="ja",languages=["en","fr"]))
                project.remember(root,path)
                self.assertTrue(project.connections()[0]["content"])
                self.assertFalse(project.connections()[0]["localization"])
                saved=path.read_bytes()
                ui=project.connect(root,"ru",["de"])
                self.assertEqual(path.read_bytes(),saved)
                ui_bytes=ui.read_bytes()
                project.remember(root,ui,root/"app_ru.arb")
                project.connect(root,"ja",["ru","uz"],content="Web",interface=False)
                project.remember(root,path,content_only=True)
                self.assertEqual(project.connections()[0]["arb"],str(root/"app_ru.arb"))
                self.assertEqual(ui.read_bytes(),ui_bytes)
                self.assertEqual(project.read_content(root)["languages"],["ru","uz"])
                project.forget(root)
                self.assertEqual(project.connections(),[])
                self.assertEqual(ui.read_bytes(),ui_bytes)
                self.assertTrue(path.exists())

    def test_both_modules_reject_foreign_settings_and_roll_back(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            path=root/"wordbricks.connect.json"
            path.write_bytes(b'{"user":"file"}')
            with self.assertRaises(ValueError):
                project.connect(root,"ja",["en"],content="Web")
            self.assertEqual(path.read_bytes(),b'{"user":"file"}')
            self.assertFalse((root/"wordbricks.json").exists())
            path.unlink()
            for targets in ([],["ja"],["en","en"],["zz"]):
                with self.assertRaises(ValueError):
                    project.connect(root,"ja",targets,content="Web",interface=False)
                self.assertFalse(path.exists())
                self.assertFalse((root/install.PATHS["Web"]).exists())
            project.connect(root,"ja",["en"],content="Web")
            previous=path.read_bytes()
            with patch.object(project,"write_config",side_effect=OSError),self.assertRaises(OSError):
                project.connect(root,"ru",["fr"],content="Web")
            self.assertEqual(path.read_bytes(),previous)

    def test_explicit_cli_modules_and_agent_prompts(self):
        with TemporaryDirectory() as d:
            root=Path(d).resolve()
            def cli(*args):
                return subprocess.run([sys.executable, "-B", "project.py", str(root), *args],
                                      capture_output=True,text=True,timeout=15)
            for bad in [("--support",),("--words",),("--with-content","Web"),("--word-labels",)]:
                result=cli("ja","en","--content-only","Web",*bad)
                self.assertNotEqual(result.returncode,0)
                self.assertFalse(list(root.iterdir()))
            result=cli("ja","fr","en","--content-only","Web")
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(project.read_content(root)["languages"],["fr","en"])
            self.assertIsNone(project.read_config(root))
            result=cli("ru","en","--with-content","Web")
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(project.read_content(root)["source"],"ru")
            self.assertEqual(project.read_config(root)["source"],"ru")
            result=cli("ja","en","--content-only","Web")
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(project.read_config(root)["source"],"ru")
            self.assertEqual(project.read_content(root)["source"],"ja")
        prompt=setup_guide.agent_prompt(False,False,True)
        self.assertIn("wordbricks.connect.json",prompt)
        self.assertNotIn("--apply",prompt)
        self.assertIn(prompt,setup_guide.agent_prompt(False,True,True))
        self.assertNotIn(prompt,setup_guide.agent_prompt(False,True,False))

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
