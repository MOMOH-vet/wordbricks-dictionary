from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import gzip
import json
import shutil
import unittest
import subprocess
import sys
import tarfile
import threading
from unittest.mock import patch

import connect_install as install
import offline_models as models
import project
import setup_guide


class OfflineModels(unittest.TestCase):
    def test_ui_suggestions_are_local_private_and_revision_bound(self):
        with TemporaryDirectory() as d, patch.object(models.instance, "home", return_value=Path(d).resolve()):
            root = Path(d).resolve() / "project"
            root.mkdir()
            src, author = root / "game_ru.json", root / "game_en.json"
            src.write_bytes(project.encode(dict(
                ready="Открыть сундук", retry="Перейти на новую станцию", duplicate="Перейти на новую станцию",
                name_person="Имя героя", custom="Надпись героя", untouched="Новая подсказка",
                slot="Приветствую {name}", rich="<b>Жирный</b>")))
            author.write_bytes(project.encode(dict(custom="Handwritten")))
            (root / "wordbricks.names.json").write_bytes(project.encode({"Алиса": {"en": "Alice"}}))
            project.connect(root, "ru", ["en", "kk"])
            inputs = dict(authored=[author])
            report = project.review(root, src, **inputs)
            details, rows = models.ui_plan(report)
            self.assertEqual(details["count"], 4)
            self.assertEqual(details["lookup"], ["kk"])
            self.assertEqual({row["id"] for row in rows}, {"retry", "duplicate", "untouched", "slot"})
            before = {file:file.read_bytes() for file in root.iterdir()}
            def preview():
                return models.draft_ui(root, src, "/test/node", report["revision"], **inputs)
            def respond(node, kit, names, items, cancelled):
                self.assertEqual(names, ["Алиса"])
                self.assertEqual(len(items), 3)
                self.assertEqual({lang for lang, _ in items}, {"en"})
                return [{"Перейти на новую станцию": "Go to the new station", "Новая подсказка": "Новая подсказка",
                         "Приветствую {name}": "Greetings"}[original] for _, original in items]
            with (patch.object(models, "node_binary", return_value="/test/node"),
                  patch.object(models, "install") as install_kit, patch.object(models, "_ui_results", respond)):
                draft = preview()
                self.assertIsNone(install_kit.call_args.kwargs["fetch"])
                self.assertEqual(install_kit.call_args.args[0]["languages"], ["en"])
                self.assertEqual({r["id"] for r in draft["changes"]}, {"retry", "duplicate"})
                self.assertEqual(before, {file:file.read_bytes() for file in root.iterdir()})
                author.write_bytes(project.encode(dict(custom="Also handmade")))
                with self.assertRaises(ValueError):
                    preview()
                install_kit.assert_called_once()
                with self.assertRaises(ValueError):
                    project.apply_changes(root, src, draft, **inputs)
                author.write_bytes(before[author])
                project.apply_changes(root, src, draft, **inputs)
                self.assertEqual(len(project.read_config(root)["overrides"]), 2)

    def test_ui_rejects_a_project_runtime_and_keeps_an_empty_plan_offline(self):
        with TemporaryDirectory() as d, patch.object(models.instance, "home", return_value=Path(d).resolve()):
            root = Path(d).resolve()
            exe = root / ("node.exe" if sys.platform == "win32" else "node")
            exe.write_bytes(b"not an executable")
            exe.chmod(0o700)
            for path in (exe, exe.name, root / "node.cmd"):
                with self.assertRaises(ValueError):
                    models.node_binary(path, root)
            project.connect(root, "ru", ["en"])
            src = root / "game_ru.json"
            src.write_bytes(project.encode({"chest":"Открыть сундук"}))
            with patch.object(models, "install") as prepare:
                summary, rows = models.ui_plan(project.review(root, src), allow_empty=True)
                self.assertEqual((summary["count"], rows), (0, []))
                prepare.assert_not_called()

    def test_mobile_bundle_pins_script_runtime_and_settings(self):
        settings = project.content_config("Flutter", "ru", ["ja", "kk"])
        worker = (b"await self.fetch(new URL('./bergamot-translator-worker.wasm', self.location))\n"
                  b"self.importScripts('bergamot-translator-worker.js')")
        runtime = {"engine/worker/translator-worker.js": worker,
                   "engine/worker/bergamot-translator-worker.js": b"glue",
                   "engine/worker/bergamot-translator-worker.wasm": b"wasm"}
        files = dict(models.mobile_files(settings, {}, runtime))
        manifest = json.loads(files["mobile.json"])
        self.assertEqual(manifest["settings"], settings)
        self.assertEqual(len(manifest["runtime"]), 4)
        for name, pin in manifest["runtime"].items():
            self.assertEqual(pin, models.sha((runtime | files)[name]))
            self.assertIn(name.encode(), files["pubspec.yaml"])
        bridge = files["bridge.html"]
        script = bridge.split(b"<script>")[1].split(b"</script>")[0]
        self.assertIn(b"default-src 'none'", bridge)
        self.assertIn(b"'sha256-" + base64.b64encode(bytes.fromhex(models.sha(script))) + b"'", bridge)
        self.assertNotIn(b"self.fetch", files["engine/worker/mobile-worker.js"])
        self.assertIn(models.sha(files["mobile.json"]).encode(), files["lib/wordbricks_offline.dart"])
        runtime["engine/worker/translator-worker.js"] = b"other runtime"
        with self.assertRaises(ValueError):
            dict(models.mobile_files(settings, {}, runtime))

    def test_local_examples_follow_only_the_matching_selection(self):
        with TemporaryDirectory() as d, patch.object(models.instance, "home", return_value=Path(d).resolve()):
            for platform, api in [("Web", "openProject"), ("Flutter", "WordBricksOffline"),
                                  ("Unity", "DesktopTranslator")]:
                choice = "Connect для " + platform
                settings = project.content_config(platform, "ru", ["ja"])
                target = models.location(settings)
                self.assertIsNone(setup_guide.model_folder(choice, settings))
                target.mkdir(parents=True)
                path = target / "settings.json"
                path.write_bytes(models.encode(settings))
                self.assertEqual(setup_guide.model_folder(choice, settings), target)
                note, sample, _ = setup_guide.example(choice, content=settings)
                self.assertIn(api, sample)
                self.assertNotIn(str(target), note + sample)
                path.write_bytes(models.encode(project.content_config(platform, "ru", ["fr"])))
                self.assertIsNone(setup_guide.model_folder(choice, settings))

    def test_sizes_and_routes_match_clients(self):
        pairs = json.loads((models.WEB / "languages.json").read_bytes())["pairs"]
        for pair in pairs:
            choice = models.plan(pair["from"], [pair["to"]])
            self.assertEqual(choice["modelBytes"], pair["modelBytes"])
            self.assertEqual(bool(choice["lookup"]), pair["text"] == "lookup")
        s = models.plan("ru", ["de", "ja", "uz", "kk", "en"])
        self.assertEqual(s["models"], ["ruen", "ende", "enja"])
        self.assertEqual(s["lookup"], ["uz", "kk"])
        self.assertLess(s["modelBytes"], sum(models.plan("ru", [to])["modelBytes"] for to in ["ja","de"]))
        with self.assertRaises(ValueError):
            models.get_bytes("https://untrusted.invalid/model", 1000)
        with self.assertRaises(ValueError):
            models.plan("ru", ["ru", "ja"])

    def test_isolated_install_resume_and_recheck(self):
        # Only these in-memory assets are reachable, including on retry.
        data = BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            for key in (*models.RUNTIME_FILES, "../do-not-write"):
                content = key.encode()
                member = tarfile.TarInfo("package/" + key)
                member.size = len(content)
                archive.addfile(member, BytesIO(content))
        payloads = {"runtime": data.getvalue(), "one": b"model1", "two": b"model2", "shared": b"vocab"}

        def pin(name):
            value = payloads[name]
            return dict(name=name, size=len(value), expectedSha256Hash=models.sha(value))

        assets = {"ruen": dict(model=pin("one"), vocab=pin("shared")),
                  "ende": dict(model=pin("two"), vocab=pin("shared"))}
        requests = []
        def fetch(name, limit):
            requests.append(name)
            if name == "two" and requests.count(name) == 1:
                return gzip.compress(b"bad")
            return gzip.compress(payloads[name]) if name == "two" else payloads[name]

        with (TemporaryDirectory() as d, patch.object(models, "RUNTIME", pin("runtime")),
              patch.object(models, "MODELS", assets), patch.object(models.instance, "home", return_value=Path(d).resolve())):
            root = Path(d).resolve()
            settings = project.content_config("Unity", "ru", ["de", "kk"])
            target = models.location(settings)
            stop = threading.Event()
            stop.set()
            with self.assertRaises(ValueError):
                models.install(settings, cancelled=stop, fetch=fetch)
            self.assertEqual(requests, [])
            with self.assertRaises(ValueError):
                models.install(settings, fetch=fetch)
            self.assertFalse(target.exists())
            self.assertEqual(models.install(settings, fetch=fetch), target)
            self.assertEqual(requests, ["runtime", "one", "shared", "two", "two"])
            self.assertEqual(json.loads((target / "settings.json").read_bytes()), settings)
            self.assertTrue((target / "worker.mjs").is_file())
            self.assertFalse(list(root.rglob("do-not-write")))
            registry = json.loads((target / "engine/models.json").read_bytes())
            self.assertEqual(set(registry), set(assets))
            self.assertEqual(len(list((target / "engine/weights").iterdir())), 3)
            for pair in registry.values():
                for row in pair.values():
                    path = target / "engine" / row["name"]
                    self.assertEqual(row["name"], "weights/" + models.sha(path.read_bytes()))
            self.assertEqual(models.install(settings, fetch=None), target)
            extra = target / "personal"
            extra.mkdir()
            with self.assertRaises(ValueError):
                models.install(settings, fetch=None)
            extra.rmdir()
            weight = target / "engine/weights" / models.sha(b"model1")
            weight.write_bytes(b"other!")
            with self.assertRaises(ValueError):
                models.install(settings, fetch=None)
            self.assertEqual(weight.read_bytes(), b"other!")
            with self.assertRaises(ValueError):
                models.install(settings, root / "translation-cache/sub", fetch=None)
            with self.assertRaises(ValueError):
                models.install(project.content_config("Unity", "ru", ["kk"]), fetch=None)

    def test_corrupt_cache_is_never_used_offline(self):
        with TemporaryDirectory() as d:
            cache = Path(d)
            row = dict(size=3, name="one", expectedSha256Hash=models.sha(b"one"))
            path = cache / row["expectedSha256Hash"]
            path.write_bytes(b"two")
            with self.assertRaises(ValueError):
                models.asset(row, cache, None)
            self.assertEqual(models.asset(row, cache, lambda *_: b"one"), b"one")
            self.assertEqual(path.read_bytes(), b"one")
            path.unlink()
            with self.assertRaises(ValueError):
                models.asset(row, cache, None)


class Content(unittest.TestCase):
    def test_reconfigure_unity_preserves_imported_guids_and_rejects_unknown_files(self):
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            def configure(languages):
                return project.connect(root, "ru", languages, interface=False, content="Unity")
            path = configure(["en"])
            package = root / install.PATHS["Unity"]
            metadata = package / "Text.cs.meta"
            original = b"fileFormatVersion: 2\nguid: 2e336250c50447c589ca232f33029abe\n"
            metadata.write_bytes(original)
            self.assertEqual(configure(["de", "ja"]), path)
            self.assertEqual(project.read_content(root)["languages"], ["de", "ja"])
            self.assertEqual(metadata.read_bytes(), original)
            before = path.read_bytes()
            (package / "Other.cs.meta").write_bytes(b"unrelated")
            with self.assertRaises(ValueError):
                configure(["fr"])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(metadata.read_bytes(), original)
            self.assertEqual((package / "Other.cs.meta").read_bytes(), b"unrelated")

    def test_generated_languages_and_exact_lookups_match_their_sources(self):
        root=install.SOURCE.parent
        with TemporaryDirectory() as d:
            dest=Path(d)
            for name in ("tools/build_expressions.py","local_catalog.py","catalog/languages.json","catalog/ui.json",
                         "catalog/shared.json", *(f"catalog/{code}.json" for code in project.SUPPLEMENTS),
                         "connect/expressions.json","connect/context.json","connect/games.json","connect/web/engine/models.json",
                         *(f"catalog/v1/{lang}.json" for lang in project.UI_NAMES)):
                (dest/name).parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(root/name,dest/name)
            for directory in ("connect/flutter/lib","connect/unity"):
                (dest/directory).mkdir(parents=True)
            subprocess.run([sys.executable,"-B",str(dest/"tools/build_expressions.py")],check=True,timeout=15)
            for name in ("web/languages.json","web/expressions.mjs","flutter/lib/expressions.dart","unity/Expressions.cs",
                         "android/src/main/java/uz/vetka/wordbricks/connect/LanguageRules.kt"):
                self.assertEqual((dest/"connect"/name).read_bytes(),(install.SOURCE/name).read_bytes(),name)
        registry=json.loads((install.SOURCE/"web/languages.json").read_bytes())
        self.assertEqual([row["code"] for row in registry["languages"]],list(project.UI_NAMES))
        self.assertEqual({(p["from"],p["to"]) for p in registry["pairs"]},
                         {(a,b) for a in project.UI_NAMES for b in project.UI_NAMES if a!=b})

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
                        for module in ('visual.mjs','surface.mjs','reader.mjs','edition.mjs','balloons.mjs','inscriptions.mjs','author.mjs','scenes.mjs','text.mjs','languages.json'):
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


class ExistingProjects(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "app"
        self.app.mkdir()
        link = patch.object(project, "LINK", self.root / "local" / "project.json")
        link.start()
        self.addCleanup(link.stop)

    def reader(self, folder):
        folder.mkdir(parents=True)
        (folder / "reader.mjs").write_text("export function createPageReader(manifest) {}")
        for name in ("visual.mjs", "surface.mjs"):
            (folder / name).write_text("export {}")

    def flutter(self):
        project.connect(self.app, "ru", ["en"])
        (self.app / "pubspec.yaml").write_text("  wordbricks_connect:\n    path: packages/wordbricks_connect\n")
        package = self.app / "packages/wordbricks_connect/lib"
        package.mkdir(parents=True)
        (package / "wordbricks_connect.dart").write_text("class WordBricksConnect {}")
        files = self.app / "lib/l10n"
        files.mkdir(parents=True)
        (files / "app_ru.arb").write_bytes(project.encode(dict(label="Любимая глава")))
        (files / "app_en.arb").write_bytes(project.encode(dict(label="Favourite chapter")))

    def test_two_local_links_no_install_or_project_writes(self):
        self.flutter()
        self.reader(self.app / "web/assets/js/wordbricks")
        other = self.root / "pilot"
        self.reader(other / "vendor/wordbricks")
        snapshot = lambda: {p: p.read_bytes() for f in (self.app, other) for p in f.rglob("*") if p.is_file()}
        before = snapshot()
        with patch.object(project, "connect", side_effect=AssertionError):
            for root in [self.app, other, self.app]:
                self.assertTrue(install.link_existing(root))
        self.assertEqual(snapshot(), before)
        self.assertEqual(list(install.embedded(self.app)), ["Flutter", "Web"])
        self.assertEqual(list(install.embedded(other)), ["Web"])
        ui, reader = project.connections()
        self.assertFalse(reader["localization"])
        self.assertEqual(reader["folder"], str(other))
        self.assertEqual(ui["arb"], str(self.app / "lib/l10n/app_ru.arb"))
        coverage = install.interface_coverage(self.app, Path(ui["arb"]), project.read_config(self.app))
        self.assertEqual(coverage, {"en": (1, 1, True)})
        project.forget(other)
        self.assertEqual(project.connections(), [ui])
        self.assertEqual(snapshot(), before)

    def test_ordinary_folder_broken_files_and_links_do_not_guess_a_project(self):
        self.assertFalse(install.link_existing(self.app))
        path = self.app / "vendor/wordbricks"
        self.reader(path)
        (path / "visual.mjs").unlink()
        self.assertFalse(install.link_existing(self.app))
        (self.app / "wordbricks.json").write_text("{}")
        with self.assertRaises(ValueError):
            install.link_existing(self.app)
        self.assertFalse(project.connections())

    def test_symlinked_parent_is_not_followed(self):
        self.reader(self.root / "outside/wordbricks")
        try:
            (self.app / "vendor").symlink_to(self.root / "outside", target_is_directory=True)
        except OSError:
            self.skipTest("Directory links unavailable")
        self.assertFalse(install.link_existing(self.app))
        self.assertFalse(project.connections())

    def test_managed_settings_are_linked_without_resetting_source(self):
        target = project.connect(self.app, "ru", ["en"])
        custom = self.app / "labels_ru.json"
        custom.write_bytes(project.encode(dict(start="Начать")))
        project.remember(self.app, target, custom)
        self.assertTrue(install.link_existing(self.app))
        self.assertEqual(project.connections()[0]["arb"], str(custom))
