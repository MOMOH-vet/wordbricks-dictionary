"""Project-level game resources stay independent of UI, Connect and archival data."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import game_project as games
from local_catalog import encode
import project
import wordbricks
from python.wordbricks_game import load_game


class GameProject(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Моя игра"
        self.root.mkdir()
        for ctx in (patch("instance.home", return_value=self.root.parent/"profile"),
                    patch.object(project, "LINK", self.root.parent/"links.json"),
                    patch.object(wordbricks, "download", side_effect=AssertionError),
                    patch.object(wordbricks, "archive", side_effect=AssertionError)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.filters = dict(length=5, difficulty=1)

    def test_independent_ui_content_archive_and_desktop_history(self):
        target = project.connect(self.root, "ru", ["en","fr"])
        source = self.root / "app_ru.arb"
        project.remember(self.root, target, source)
        project.connect(self.root)  # existing full legacy client
        original = target.read_bytes()
        content = project.content_path(self.root)
        content.write_bytes(encode(project.content_config("Web", "ru", ["de"])))
        before = content.read_bytes()
        plan = games.attach(self.root, "en", "ru", preview=True, **self.filters)
        self.assertEqual(plan["status"], "planned")
        self.assertFalse(games.path(self.root).exists())
        self.assertFalse((self.root / plan["file"]).exists())
        receipt = games.attach(self.root, "en", "ru", **self.filters)
        self.assertEqual(receipt, dict(plan, status="added"))
        self.assertEqual(receipt["pairCount"], 232)
        pack = self.root / receipt["file"]
        wordbricks.export_game(pack, "en", "ru", check=True, **self.filters)
        project.remember(self.root, games.path(self.root))
        self.assertEqual(project.connections()[0]["arb"], str(source))
        self.assertEqual(target.read_bytes(), original)
        self.assertEqual(content.read_bytes(), before)
        stats = [path.stat().st_mtime_ns for path in (pack, games.path(self.root))]
        self.assertEqual(games.attach(self.root, "en", "ru", **self.filters)["status"], "current")
        self.assertEqual(stats, [path.stat().st_mtime_ns for path in (pack, games.path(self.root))])
        games.attach(self.root, "fr", "uz", length=4)
        attached = games.path(self.root).read_bytes()
        self.assertEqual([p["id"] for p in games.inspect(self.root)["packs"]], ["en-ru-l5-d1","fr-uz-l4"])
        self.assertNotIn(b"https:", attached)
        project.remember(self.root, project.connect(self.root, "fr", ["en"]))
        self.assertTrue(project.connections()[0]["game"])
        self.assertTrue(project.connections()[0]["words"])
        project.forget(self.root)
        self.assertEqual(games.path(self.root).read_bytes(), attached)
        self.assertFalse(project.connections())

    def test_resource_paths_and_cli(self):
        (self.root/"Assets").mkdir()
        (self.root/"ProjectSettings").mkdir()
        resources = self.root / "Assets/Resources"
        self.assertEqual(games.path(self.root), resources / games.NAME)
        def run(*args, ok=True):
            result = subprocess.run([sys.executable, "-B", str(Path(project.__file__)), str(self.root), *args],
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
            if ok:
                return json.loads(result.stdout)
        args = ("--game","en","ru","--length","5","--difficulty","1")
        for invalid in [("--check-game",),("--game","en","ja"),("--length","5"),
                        (*args,"--words"),(*args,"--check-game"),(*args,"--review"),
                        ("ru","fr",*args),(*args,"--cpp"),(*args,"--arb","ui.arb")]:
            run(*invalid, ok=False)
        self.assertEqual(run(*args, "--plan")["status"], "planned")
        self.assertFalse(resources.exists())
        self.assertEqual(run(*args)["status"], "added")
        self.assertEqual(run("--check-game"), games.inspect(self.root))
        self.assertEqual(len(list(resources.iterdir())), 2)
        other = self.root / "Unreal"
        other.mkdir()
        (other/"A.uproject").touch()
        games.attach(other, "ru","fr")
        self.assertTrue((other/"Content/WordBricks"/games.NAME).exists())
        self.assertFalse((other/"Source").exists())

    def test_standalone_python_adapter_reads_only_requested_local_data(self):
        games.attach(self.root,"en","ru",**self.filters)
        games.attach(self.root,"fr","uz")
        index = games.path(self.root).read_bytes()
        names = []
        def read(name):
            names.append(name)
            return (self.root/name).read_bytes()
        pack = load_game(index, "en-ru-l5-d1", read)
        self.assertEqual(names, ["wordbricks-en-ru-l5-d1.json"])
        self.assertEqual(len(pack["pairs"]), 232)
        self.assertEqual(pack["pairs"][0]["translation"], "актёр")
        self.assertEqual(pack["pairs"][-1]["conceptId"], "zebra")
        self.assertEqual(load_game(index, "fr-uz", read)["pairCount"], 2158)
        with self.assertRaises(ValueError):
            load_game(index, "en-ru-l5-d1", lambda name: b"x"+read(name)[1:])
        for key, raw in [("../xx",index), ("fr-en",index),
                         ("fr-uz",index.replace(b"wordbricks-fr-uz.json",b"../../untrusted.json")),
                         ("en-ru-l5-d1",index.replace(b'"length":5',b'"length":6'))]:
            with self.assertRaises(ValueError):
                load_game(raw, key, lambda _: self.fail("Invalid reference reached the reader"))

    def test_no_partial_writes_on_errors_or_local_edits(self):
        original_create = games._create
        def fail_index(path, data):
            if path.name == games.NAME:
                raise OSError("disk full")
            original_create(path, data)
        with patch.object(games, "_create", side_effect=fail_index), self.assertRaises(OSError):
            games.attach(self.root, "en","ru")
        self.assertFalse(list(self.root.iterdir()))
        existing = self.root / "wordbricks-en-ru.json"
        existing.write_bytes(b"work")
        with self.assertRaises(ValueError):
            games.attach(self.root, "en","ru")
        self.assertEqual(existing.read_bytes(), b"work")
        existing.unlink()
        wordbricks.export_game(existing,"en","ru")  # interruption before publishing index
        games.attach(self.root, "en","ru")
        index = games.path(self.root)
        original = index.read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            games.attach(self.root, "ru","fr")
        self.assertEqual(index.read_bytes(), original)
        self.assertEqual(set(self.root.iterdir()), {index, existing})
        existing.write_bytes(existing.read_bytes().replace(b"boat", b"best"))
        for fn in (lambda: games.attach(self.root,"fr","en"), lambda: games.inspect(self.root)):
            with self.assertRaises(ValueError):
                fn()
        self.assertEqual(index.read_bytes(), original)
        self.assertEqual(set(self.root.iterdir()), {index, existing})
        existing.unlink()
        with self.assertRaises(ValueError):
            games.inspect(self.root, verify=False)

    def test_unsafe_manifest_or_path_is_never_followed(self):
        games.attach(self.root,"en","ru")
        index = games.path(self.root)
        original = json.loads(index.read_bytes())
        for diff in [dict(file="../external"),dict(id="ru-en"),dict(pairCount=True),
                     dict(selection=0),dict(sha256=None),dict(byteCount=99_999_999)]:
            probe = encode(dict(original,packs=[dict(original["packs"][0],**diff)])) + b"\n"
            index.write_bytes(probe)
            with self.assertRaises(ValueError):
                games.attach(self.root,"en","fr")
            self.assertEqual(index.read_bytes(), probe)
        if sys.platform != "win32":
            external = self.root.parent/"external"
            external.mkdir()
            (self.root/"Assets").symlink_to(external, target_is_directory=True)
            (self.root/"ProjectSettings").mkdir()
            with self.assertRaises(ValueError):
                games.attach(self.root,"en","ru")
            self.assertFalse(list(external.iterdir()))
