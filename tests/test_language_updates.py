"""Automatic localization is per project. All tests use isolated, disposable connections."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import connect_install
import core_library
import instance
import local_catalog as catalog
import localizer
import project
from python.wordbricks_game import Languages
from shared_library import bundled


class LanguageUpdates(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "Пример проекта"
        self.root.mkdir()
        self.enter(patch.object(instance, "home", return_value=self.base/"profile"))
        self.enter(patch.object(project, "LINK", self.base/"profile/projects.json"))
        self.old = patch.object(catalog, "UI_LANGUAGES", catalog.LANGUAGES)

    def enter(self, context):
        self.addCleanup(context.stop)
        return context.start()

    def write(self, name, obj):
        path = self.root/name
        path.write_bytes(catalog.encode(obj))
        return path

    def test_explicit_list_even_of_every_old_language_keeps_its_bytes(self):
        with self.old:
            selected = project.automatic_targets("ru")
            path = project.connect(self.root, "ru", selected, words=False, content="Web")
            project.remember(self.root, path, with_content=True)
        self.assertEqual(len(selected), 6)
        before = {p:p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertNotIn("automatic", project.connections()[0])
        self.assertEqual(project.sync_languages(self.root), {})
        self.assertEqual(before, {p:p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertNotIn("zh-Hans", project.review(self.root)["languages"])

    def test_joint_setup_preserves_independent_manual_choices_even_without_explicit_list(self):
        for platform in connect_install.PATHS:
            with self.subTest(platform=platform):
                folder = self.root/platform
                folder.mkdir()
                project.connect(folder, "ru", ["en"])
                project.connect(folder, "ru", ["uz","kk"], content=platform, interface=False)
                project.connect(folder, "ru", None, content=platform, all_languages=True)
                self.assertEqual(project.manual_targets(project.read_config(folder)), ["en"])
                self.assertEqual(project.manual_targets(project.read_content(folder)), ["uz","kk"])
                self.assertEqual(project.sync_languages(folder), {})
                with self.assertRaises(ValueError):
                    project.connect(folder, "fr", None, content=platform, all_languages=True)
                self.assertEqual(project.manual_targets(project.read_content(folder)), ["uz","kk"])
                # Explicit lists still mean a joint choice, as in the desktop confirmation.
                project.connect(folder, "ru", ["fr"], content=platform, all_languages=True)
                self.assertEqual(project.manual_targets(project.read_content(folder)), ["fr"])
                self.assertEqual(project.manual_targets(project.read_config(folder)), ["fr"])

    def test_same_languages_refresh_only_intact_tables_and_never_code(self):
        for platform in connect_install.PATHS:
            with self.subTest(platform=platform):
                folder = self.root/platform
                folder.mkdir()
                actual = connect_install.package_files(platform)
                table = connect_install.TABLES[platform][0]
                code = next(k for k in actual if k not in connect_install.TABLES[platform])
                old = {**actual, table:b"previous"}
                with patch.object(connect_install, "package_files", return_value=old):
                    target = project.connect(folder,"ru",["en"],content=platform,all_languages=True)
                    project.remember(folder,target,with_content=True)
                    grant = project.connections()[0]["automatic"]
                dest = folder/connect_install.PATHS[platform]
                preview = connect_install.preview(folder, project.read_content(folder))
                self.assertEqual(preview["state"], "tables")
                self.assertEqual(preview["tables"], [table])
                versions = preview["versions"]
                self.assertEqual(versions["available"]["code"], versions["installed"]["code"])
                self.assertNotEqual(versions["available"]["tables"], versions["installed"]["tables"])
                self.assertEqual((dest/table).read_bytes(), b"previous")
                self.assertEqual(project.sync_languages(folder,approved=grant), {"tables":platform})
                self.assertEqual((dest/table).read_bytes(), actual[table])
                self.assertEqual(project.sync_languages(folder,approved=grant), {})
                with patch.object(connect_install,"package_files", return_value={**actual, code:b"program"}):
                    preview = connect_install.preview(folder, project.read_content(folder))
                    self.assertEqual(preview["state"], "review")
                    self.assertEqual(preview["code"], [code])
                    with self.assertRaises(ValueError):
                        project.sync_languages(folder, approved=grant)
                self.assertEqual((dest/code).read_bytes(), actual[code])
                (dest/table).write_bytes(b"hand-edited")
                self.assertEqual(connect_install.preview(folder,project.read_content(folder))["state"], "review")
                with patch.object(connect_install,"package_files", return_value=old), self.assertRaises(ValueError):
                    project.sync_languages(folder, approved=grant)
                self.assertEqual((dest/table).read_bytes(), b"hand-edited")

    def test_preview_compares_ready_export_without_rewriting_it(self):
        project.connect(self.root,"ru",["en"],content="Web")
        src = self.write("ui_ru.json", {"back":"Назад"})
        dest = self.root/"saved.json"
        project.build_ui(self.root,src,destination=dest)
        before = dest.read_bytes()
        info = project.updates(self.root,src,against=dest)
        self.assertEqual(info["adapter"]["state"], "current")
        self.assertEqual(info["export"]["languages"]["en"], dict(translated=1, missing=0, invalid=0))
        self.assertTrue(info["export"]["current"])
        self.assertFalse(info["ui"]["automatic"])
        self.write("ui_ru.json", {"back":"Назад","start":"Играть"})
        author = self.write("ui_en.json", {"start":"Play now"})
        info = project.updates(self.root,src,authored=[author],against=dest)
        self.assertFalse(info["export"]["current"])
        self.assertEqual(dest.read_bytes(), before)
        self.assertNotIn("Play now", str(info))

    def test_opt_in_refresh_reverts_to_manual_preserving_overrides_and_content(self):
        self.write("wordbricks.names.json", {"Анна":{"zh-Hans":"安娜"}})
        manual = ["uz", "en"]
        with self.old:
            target = project.connect(self.root,"ru",manual,words=False,cpp=True,content="Web",all_languages=True)
            project.remember(self.root,target,with_content=True)
            batch = dict(revision=project.review(self.root)["revision"],changes=[
                dict(locale="en",id="10",original="Играть",value="Start now")])
            project.apply_changes(self.root,None,batch)
        old = target.read_bytes()
        choices = project.connections()[0]["automatic"]
        self.assertEqual(set(choices), {"ui", "content"})
        self.assertNotIn("zh-Hans", [row["locale"] for row in project.read_config(self.root)["languages"]])
        self.assertIn("zh-Hans", project.review(self.root)["languages"])
        self.assertEqual(target.read_bytes(), old)
        self.assertEqual(project.sync_languages(self.root, approved=choices), {"ui":["zh-Hans"],"content":["zh-Hans"]})
        current = project.read_config(self.root)
        self.assertEqual(project.manual_targets(current), manual)
        self.assertNotIn("wordSource", current)
        self.assertEqual(current["overrides"][0]["value"], "Start now")
        self.assertEqual(project.lookup(current,"zh-Hans")("name_hero","Анна"), ("安娜","name"))
        self.assertEqual((self.root/"Source/WordBricksLanguages.h").read_bytes(), project.cpp_header(current))
        before = target.stat().st_mtime_ns
        self.assertEqual(project.sync_languages(self.root, approved=choices), {})
        self.assertEqual(target.stat().st_mtime_ns, before)
        project.connect(self.root, "ru", project.manual_targets(current))
        project.remember(self.root,target)
        self.assertEqual(set(project.connections()[0]["automatic"]), {"content"})
        self.assertEqual(project.review(self.root)["languages"], manual)
        self.assertIn("zh-Hans",project.read_content(self.root)["languages"])
        self.assertEqual(project.read_config(self.root)["overrides"],current["overrides"])

    def test_unavailable_new_strings_do_not_block_a_complete_language_or_ship_a_partial_set(self):
        source = self.write("app_ru.json", {"back":"Назад","custom":"Мой особый проект","play":"Играть"})
        author = self.write("app_en.json", {"custom":"My special project"})
        path = project.connect(self.root, "ru", ["en"], all_languages=True)
        destination = self.root/"release.json"
        result = project.build_ui(self.root, source, authored=[author], destination=destination)
        self.assertTrue(result["ready"])
        self.assertEqual(result["distributed"], ["en"])
        self.assertIn("zh-Hans", result["deferred"])
        self.assertEqual(result["languages"]["zh-Hans"]["missing"], ["custom"])
        pack = json.loads(destination.read_bytes())
        self.assertNotIn("languageSelection", pack)
        self.assertEqual([row["locale"] for row in pack["languages"]], ["en"])
        self.assertIn("languageSelection", json.loads(path.read_bytes()))
        invalid = self.write("app_zh_Hans.arb", {"@@locale":"zh_Hans", "custom":"{x}我的项目"})
        draft = self.root/"invalid.json"
        invalid_report = project.build_ui(self.root, source, authored=[author, invalid], destination=draft)
        self.assertFalse(invalid_report["ready"])
        self.assertEqual(invalid_report["languages"]["zh-Hans"]["invalid"], ["custom"])
        self.assertFalse(draft.exists())

    def test_all_languages_excludes_source_and_pilots_and_validates_saved_manual_list(self):
        pilot = [{**row, "ui":"pilot"} if row["code"] == "de" else row for row in catalog.UI_LANGUAGES]
        with patch.object(catalog,"UI_LANGUAGES",pilot):
            path = project.connect(self.root, "zh-Hans", ["ru"], all_languages=True)
            languages = project.review(self.root)["languages"]
            self.assertEqual(set(languages), set(catalog.UI_NAMES) - {"de","zh-Hans"})
            self.assertEqual(len(set(languages)),len(languages))
        raw = json.loads(path.read_bytes())
        for manual in (None, "ru", ["zh-Hans"], ["ru","ru"], ["xx"], ["de"], [2]):
            raw["languageSelection"]["manual"] = manual
            path.write_bytes(catalog.encode(raw))
            with self.assertRaises(ValueError):
                project.sync_languages(self.root)
            self.assertEqual(path.read_bytes(), catalog.encode(raw))

    def test_opted_in_adapter_updates_only_verified_tables_with_rollback(self):
        actual = connect_install.package_files("Web")
        prior = {**actual, "expressions.mjs":b"// prior table"}
        with self.old, patch.object(connect_install, "package_files", return_value=prior):
            path = project.connect(self.root, "ru", ["en"], all_languages=True, content="Web")
            project.remember(self.root, path, with_content=True)
        table = self.root / connect_install.PATHS["Web"] / "expressions.mjs"
        before = {p:p.read_bytes() for p in [path, project.content_path(self.root), table]}
        with patch.object(project, "write_config", side_effect=OSError), self.assertRaises(OSError):
            project.sync_languages(self.root)
        self.assertEqual({p:p.read_bytes() for p in before}, before)
        table.write_bytes(b"// authored")
        with self.assertRaises(ValueError):
            project.sync_languages(self.root)
        self.assertEqual(table.read_bytes(),b"// authored")
        self.assertEqual(path.read_bytes(), before[path])
        table.write_bytes(prior["expressions.mjs"])
        grant = project.connections()[0]["automatic"]
        with self.assertRaises(ValueError):
            project.sync_languages(self.root,approved={**grant,"ui":"0"*64})
        self.assertEqual(table.read_bytes(),prior["expressions.mjs"])
        self.assertEqual(project.sync_languages(self.root,approved=grant)["content"], ["zh-Hans"])
        self.assertEqual(table.read_bytes(),actual["expressions.mjs"])
        self.assertEqual(project.read_content(self.root)["adapterSha256"],connect_install.package_digest("Web"))

    def test_flutter_script_resource_preserves_author_and_manual_list(self):
        directory = self.root / "lib/l10n"
        directory.mkdir(parents=True)
        source = self.write("lib/l10n/app_ru.arb", {"play":"Играть", "back":"Назад"})
        manual = self.write("lib/l10n/app_zh_Hans.arb", {"@@locale":"zh_Hans", "back":"返回上页"})
        self.assertEqual(connect_install.flutter_strings(self.root, "zh-Hans"), manual)
        self.assertIsNone(connect_install.flutter_strings(self.root, "zh-Hant"))
        project.connect(self.root, "ru", ["en"], all_languages=True)
        self.assertEqual(connect_install.interface_coverage(
            self.root, source, project.read_config(self.root))["zh-Hans"], (2, 2, True))
        self.assertEqual(project.application_ui(self.root,source,authored=[manual])["zh-Hans"]["back"], "返回上页")
        self.write("lib/l10n/app_zh-Hans.arb", {"back":"后退"})
        self.assertIsNone(connect_install.flutter_strings(self.root, "zh-Hans"))

    def test_cli_and_offline_readback_with_exact_contexts(self):
        def cli(*args):
            return subprocess.check_output([sys.executable,"-B",project.__file__,str(self.root),*args],
                                           cwd=self.base, timeout=12)
        cli("ru","en","uz")
        original = project.project_path(self.root).read_bytes()
        self.assertIn("zh-Hans",json.loads(cli("ru","--plan","--all-languages"))["languages"])
        self.assertEqual(project.project_path(self.root).read_bytes(),original)
        cli("ru","--all-languages")
        self.assertEqual(json.loads(cli("--sync-languages")),{})
        self.assertEqual(project.manual_targets(project.read_config(self.root)), ["en","uz"])
        source = self.write("buttons_ru.arb", {"@@locale":"ru","list":"Обновить","app":"Обновить","back":"Назад"})
        keys = self.write("keys.json", {"list":"content.refresh", "app":"catalog.115"})
        destination = self.root/"release.json"
        result = project.build_ui(self.root, source, bindings=keys, destination=destination)
        self.assertTrue(result["ready"])
        ui = Languages(destination, self.base/"cache")
        self.assertEqual(set(ui.locales),set(catalog.UI_NAMES))
        self.assertTrue(ui.select("zh-Hans", fetch=lambda *_:self.fail("Unexpected network")))
        self.assertEqual(ui.get("list","Обновить"),"刷新")
        self.assertEqual(ui.get("app","Обновить"),"更新")
        self.assertEqual(ui.get("list","Изменилось"),"Изменилось")
        self.assertEqual(ui.text("Назад","返回上页"),"返回上页")
        self.assertEqual(ui.text("Назад"),"返回")
        self.assertFalse(ui.select("zh-Hant"))
        self.assertEqual(ui.text("Назад"),"Назад")
        self.assertTrue(ui.select("zh-Hans", fetch=lambda *_:self.fail("Unexpected network")))
        self.assertTrue(ui.select("ru"))
        self.assertEqual(ui.get("app","Обновить"),"Обновить")


class CompleteChinese(unittest.TestCase):
    def test_published_v1_columns_are_immutable_even_after_registry_edits(self):
        # New languages may add files. Corrections belong to shared editions,
        # never to the pinned bytes embedded in existing project manifests.
        paths = [catalog.CATALOG/(code + ".json") for code in
                 ("ru", "en", "fr", "uz", "de", "ja", "kk", "zh-Hans")]
        digests = {p.name:catalog.sha(p.read_bytes()) for p in paths}
        self.assertEqual(catalog.sha(catalog.encode(digests)),
                         "ed641287b0e94cf124850817a16ff009103c39733f61d1b6bb25d7979f1be9ab")

    def test_personal_core_correction_also_applies_in_both_lookup_directions(self):
        from library_store import revisions
        from shared_library import Library
        doc = bundled().document()
        doc["entries"]["core.book"]["terms"]["zh-Hans"] = "书本"
        personal = Library.parse(doc)
        before, after = revisions(bundled()), revisions(personal)
        self.assertEqual(before["meanings"], after["meanings"])
        self.assertEqual([lang for lang, value in before["languages"].items()
                          if after["languages"][lang] != value], ["zh-Hans"])
        self.assertEqual(next(r["translation"] for r in localizer.lookup(personal,"en","book","zh-Hans")["core"]
                              if r["conceptId"]=="book"), "书本")
        self.assertIn("core.book", {r["id"] for r in personal.find("zh-Hans","书本","en",include_core=True)})
        self.assertNotIn("core.book", {r["id"] for r in personal.find("zh-Hans","书","en",include_core=True)})
        self.assertEqual(bundled().resolve("core.book","en","book","zh-Hans"), "书")

    def test_sparse_lexical_extension_does_not_disable_unrelated_complete_interface(self):
        from shared_library import Bindings, Library
        doc = bundled().document()
        doc["languages"]["xx"] = "Fixture"
        doc["entries"]["core.discover-aardwolf"]["terms"] = {"xx":"Test"}
        config = catalog.manifest("ru", ["zh-Hans"], words=False)
        def resolve():
            linked = Bindings(Library.parse(doc), {"animal":"core.discover-aardwolf"}, {"animal":"земляной волк"})
            return catalog.lookup(config, "zh-Hans", for_export=True, shared=linked)
        get = resolve()
        self.assertEqual(get("animal", "земляной волк"), ("земляной волк","original"))
        self.assertEqual(get("back", "Назад"), ("返回","catalog"))
        del doc["entries"]["ui.file.files"]["terms"]["zh-Hans"]
        self.assertEqual(resolve()("back", "Назад"), ("Назад","original"))

    def test_additional_language_round_trips_every_reviewed_translation_without_mutating_v1(self):
        core = core_library.bundled()
        self.assertEqual(len(core.directions),42)
        self.assertGreaterEqual(len(core.additional["zh-Hans"]), 6160)
        examples = 0
        for key, row in core.by_id.items():
            self.assertNotIn("zh-Hans",row["terms"])
            if key not in core.additional["zh-Hans"]:
                self.assertNotIn("zh-Hans", core.localized(key)["terms"])
                continue
            text = core.additional["zh-Hans"][key]
            hit, = core.lookup("zh-Hans",text,target="ru",concept_id=key)
            reverse, = core.lookup("ru",row["terms"]["ru"],target="zh-Hans",concept_id=key)
            field = "example" if hit["match"] == "example" else "translation"
            if field == "example":
                self.assertNotIn("translation",reverse)
                examples += 1
            self.assertEqual(hit[field],row["terms"]["ru"])
            self.assertEqual(reverse[field],text)
        self.assertGreaterEqual(examples,329)
        library = bundled()
        for lang, info in localizer.inspect(library)["languages"].items():
            if lang in catalog.NAMES or lang == "zh-Hans":
                self.assertGreaterEqual(info["available"], 7469, lang)
                self.assertIn(lang, library.ui_complete)
        self.assertEqual(library.resolve("ui.file.files","zh-Hans","文件","ru"),"Файлы")
        self.assertEqual(library.resolve("ui.file.file","zh-Hans","文件","ru"),"Файл")
        self.assertEqual(library.resolve("core.book","ru","книга","zh-Hans"),"书")
        self.assertEqual({r["value"] for r in library.find("ru","Выйти","zh-Hans")},{"退出登录","退出游戏"})
