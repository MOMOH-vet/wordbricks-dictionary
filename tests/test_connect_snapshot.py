"""Compatibility tests for a project compiler without a desktop install."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import connect_install
import instance
import local_catalog as catalog
import project
from tools import connect_snapshot as snapshots


class OfflineConnection(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        home = patch.object(instance, "home", return_value=self.root / "profile")
        home.start()
        self.addCleanup(home.stop)

    def test_desktop_and_game_sources_are_not_part_of_the_ui_compiler(self):
        for profile in ("flutter", "flutter-web"):
            files = snapshots.snapshot(profile)["files"]
            self.assertIn("connect/flutter/lib/flutter_locale.dart", files["flutter"])
            self.assertEqual("web" in files, profile == "flutter-web")
            self.assertEqual("connect/flutter/lib/desktop.dart" in files["flutter"], profile == "flutter-web")
            for name in files["compiler"]:
                self.assertFalse(name.startswith(("catalog/core", "catalog/dictionary", "wordbricks.py")))
                dest = self.root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(snapshots.ROOT / name, dest)
        subprocess.run([sys.executable, "-ISB", "-c", """
import sys
sys.path.insert(0, '.')
import project, local_catalog as lc
assert 'wordbricks' not in sys.modules and 'core_library' not in sys.modules
assert set(lc.localization_tables()[0]['languages']) == set(lc.UI_NAMES)
for tag in lc.UI_NAMES:
    assert lc.phrases(tag, words=False)[0]
"""], cwd=self.root, check=True)

    def test_edited_site_module_cannot_be_overwritten_and_failure_rolls_back(self):
        dest = self.root / "sdk"
        dest.mkdir()
        snapshots.sync_site(dest, check=False)
        snapshots.sync_site(dest, check=True)
        module = dest / "text.mjs"
        intact = module.read_bytes()
        module.write_bytes(b"// customized")
        with self.assertRaisesRegex(ValueError, "local changes"):
            snapshots.sync_site(dest, check=False)
        self.assertEqual(module.read_bytes(), b"// customized")
        lock = dest / "snapshot.json"
        pin = json.loads(lock.read_bytes())
        pin["files"]["web"]["connect/web/text.mjs"] = catalog.sha(module.read_bytes())
        lock.write_bytes(snapshots.encode(pin))
        before = {p: p.read_bytes() for p in dest.iterdir()}
        put = snapshots.write

        def fail(path, data):
            if path == lock:
                raise OSError("simulated write failure")
            put(path, data)

        with patch.object(snapshots, "write", side_effect=fail), self.assertRaises(OSError):
            snapshots.sync_site(dest, check=False)
        self.assertEqual(before, {p: p.read_bytes() for p in dest.iterdir()})
        snapshots.sync_site(dest, check=False)
        self.assertEqual(module.read_bytes(), intact)

    def test_user_approval_of_setup_changes_only_a_known_intact_adapter(self):
        for platform, relative in connect_install.PATHS.items():
            with self.subTest(platform=platform):
                folder = self.root / platform
                folder.mkdir()
                files = connect_install.package_files(platform)
                code = next(k for k in files if k not in connect_install.TABLES[platform])
                previous = {**files, code: b"// old API"}
                digest = connect_install.package_digest(platform, previous)
                with patch.object(connect_install, "package_files", return_value=previous):
                    ui = project.connect(folder, "ru", ["en"], content=platform)
                before = ui.read_bytes()
                package = folder / relative
                cfg = project.read_content(folder)
                with patch.dict(connect_install.MIGRATIONS[platform], {digest: (code,)}):
                    self.assertEqual(connect_install.preview(folder, cfg)["state"], "migration")
                    self.assertFalse(project.sync_languages(folder))
                    self.assertTrue(connect_install.matches(package, previous))
                    with patch.object(project, "write_config", side_effect=OSError), self.assertRaises(OSError):
                        project.connect(folder, "ru", ["en"], content=platform)
                    self.assertTrue(connect_install.matches(package, previous))
                    changed = package / code
                    changed.write_bytes(b"// custom API")
                    with self.assertRaises(ValueError):
                        project.connect(folder, "ru", ["en"], content=platform)
                    self.assertEqual(changed.read_bytes(), b"// custom API")
                    changed.write_bytes(previous[code])
                    project.connect(folder, "ru", ["en"], content=platform)
                    self.assertTrue(connect_install.matches(package, files))
                    self.assertEqual(before, ui.read_bytes())
                    self.assertEqual(cfg, project.read_content(folder))

    def test_script_tags_do_not_collapse_into_a_different_writing_system(self):
        for tag, expected in {"zh_CN": "zh-Hans", "zh-Hans-MY": "zh-Hans", "zh-TW": None,
                              "zh-Hant-CN": None, "zh": None, "zh_HK": None, "uz-Latn-UZ": "uz",
                              "uz-Cyrl-UZ": None, "RU-Cyrl-RU": "ru", "en-GB": "en",
                              "en-GB-extra": None, "fr_419": "fr"}.items():
            self.assertEqual(catalog.locale_code(tag), expected, tag)
        for option in ({"aliases": ["zh-Hant"]}, {"aliases": ["zh"]}, {"aliases": ["en"]},
                       {"aliases": ["zh-CN", "zh-CN"]}, {"aliases": "zh-CN"},
                       {"cardinal": "unknown"}, {"numberWords": "yes"},
                       {"punctuation": ".!a,"}, {"punctuation": ",!?."},
                       {"homographs": [["x", "x"]]}, {"typo": []}):
            registry = deepcopy(catalog.REGISTRY)
            registry["rules"]["zh-Hans"] = option
            with self.subTest(option=option), self.assertRaises(ValueError):
                catalog.language_rules(registry)

    def test_flutter_icu_is_grouped_by_message_not_by_hardcoded_keys(self):
        data = {"en": {"@@locale": "en", "countItems": "{n, plural, one{Item} other{{n} items}}",
                       "@countItems": {"placeholders": {"n": {"type": "int"}}}, "more": "Show {a} {z}"},
                "zh-Hans": {"@@locale": "zh_Hans", "countItems": "{n} 项", "more": "显示 {z} {a}"}}
        original = deepcopy(data)
        plain, icu = project.split_flutter_arb(data, template="en")
        self.assertEqual(plain["en"], {"@@locale": "en", "more": "Show {a} {z}"})
        self.assertEqual(icu["en"]["@countItems"], data["en"]["@countItems"])
        self.assertEqual(icu["zh-Hans"]["countItems"], "{n} 项")
        self.assertEqual(icu["zh-Hans"]["@@locale"], "zh_Hans")
        self.assertEqual(data, original)
        del data["zh-Hans"]["more"]
        with self.assertRaises(ValueError):
            project.split_flutter_arb(data, template="en")

    def test_a_new_complete_column_reaches_only_opted_in_projects_without_code_changes(self):
        """Synthetic language in a disposable compiler. It is never shipped."""
        base = self.root / "sdk"
        manual, auto = self.root / "manual", self.root / "auto"
        manual.mkdir()
        auto.mkdir()
        original = project.connect(manual, "ru", ["en"]).read_bytes()
        project.connect(auto, "ru", ["en"], all_languages=True)
        for name in (*catalog.catalog_files(), "project.py", "core_library.py", "instance.py",
                     "connect_install.py", "local_catalog.py", "connect/context.json",
                     "connect/web/engine/models.json", "tools/build_expressions.py"):
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(snapshots.ROOT / name, path)
        for folder in ("connect/flutter/lib", "connect/unity"):
            (base / folder).mkdir(parents=True)
        registry = deepcopy(catalog.REGISTRY)
        spec = {**catalog.SUPPLEMENTS["zh-Hans"], "code": "zz", "nativeName": "Test"}
        registry["supplements"].append(spec)
        registry["rules"]["zz"] = {"homographs": registry["rules"]["zh-Hans"]["homographs"]}
        for prefix, sha in (("v1/", "labelsSha256"), ("", "columnSha256"), ("core-", "coreSha256")):
            source = base / "catalog" / (prefix + "zh-Hans.json")
            row = json.loads(source.read_bytes())
            row["locale"] = "zz"
            body = catalog.encode(row)
            spec[sha] = catalog.sha(body)
            (base / "catalog" / (prefix + "zz.json")).write_bytes(body)
        (base / "catalog/languages.json").write_bytes(catalog.encode(registry))
        subprocess.run([sys.executable, "-ISB", "tools/build_expressions.py"], cwd=base,
                       check=True, timeout=30)
        result = json.loads((base / "connect/web/languages.json").read_bytes())
        tags = {*catalog.UI_NAMES, "zz"}
        self.assertEqual({(v["from"], v["to"]) for v in result["pairs"]},
                         {(a, b) for a in tags for b in tags if a != b})
        for name in ("web/expressions.mjs", "flutter/lib/expressions.dart", "unity/Expressions.cs",
                         "android/src/main/java/uz/vetka/wordbricks/connect/LanguageRules.kt"):
            self.assertIn(b'"zz"', (base / "connect" / name).read_bytes())
        subprocess.run([sys.executable, "-ISB", "-c", """
import sys
from pathlib import Path
sys.path.insert(0, '.')
import project, local_catalog, core_library, instance
instance.home = lambda: Path.cwd() / 'profile'
a, b = map(Path, sys.argv[1:])
assert project.sync_languages(a) == {}
assert project.sync_languages(b) == {'ui': ['zz']}
assert project.sync_languages(b) == {}
assert project.manual_targets(project.read_config(b)) == ['en']
assert local_catalog.phrases('zz', words=False)[0] == local_catalog.phrases('zh-Hans', words=False)[0]
core = core_library.bundled()
assert core.additional['zz'] == core.additional['zh-Hans']
""", str(manual), str(auto)], cwd=base, check=True, timeout=30)
        self.assertEqual(original, project.project_path(manual).read_bytes())
