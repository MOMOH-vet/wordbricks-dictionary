"""One reviewed meaning for multiple projects, without publishing resources."""
from copy import deepcopy
from itertools import permutations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import library_store
import localizer as api
from local_catalog import NAMES, encode, sha
import project
from python.wordbricks_game import SharedLabels
from shared_library import Library, bind_key, bundled, checked_pair, read_json


class SharedLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = bundled(extended=False)
        cls.change = api.extend(cls.base, read_json("examples/language-zh-Hans.json"))
        cls.pilot = api.approve(cls.base, cls.change, sha(encode(cls.change)))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def write(self, name, data):
        path = self.root/name
        path.write_bytes(encode(data))
        return path

    def test_exact_directions_and_lexical_forms_do_not_guess_a_translation(self):
        for origin, english, *_ in read_json("connect/games.json")["ui"]:
            matches = self.base.find("ru", origin, "en")
            game, = (row for row in matches if row["id"].startswith("game."))
            self.assertEqual(game["value"], english)
            self.assertIsNotNone(self.pilot.resolve(game["id"], "ru", origin, "zh-Hans"))
        for source, target in permutations(NAMES, 2):
            for key in ("account.sign_out", "catalog.47", "sense.lock", "sense.castle"):
                terms = self.base.entry(key)["terms"]
                self.assertEqual(self.base.resolve(key, source, terms[source], target), terms[target])
                self.assertIn(key, {r["id"] for r in self.base.find(source, terms[source], target)})
        self.assertEqual({r["value"] for r in self.base.find("ru", "Выйти", "en")}, {"Quit","Sign out"})
        self.assertIsNone(self.base.resolve("account.sign_out", "ru", "выйти", "en"))
        result = api.lookup(self.base, "ru", "книги", "en")
        self.assertTrue(any(r["entryKind"] == "form" and r["translation"] == "books" for r in result["core"]))
        self.assertEqual(api.lookup(self.pilot, "ru", "книги", "zh-Hans")["core"], [])
        self.assertNotIn("zh-Hans", NAMES)
        counts = api.inspect(self.pilot)["languages"]["zh-Hans"]
        self.assertTrue(counts["pilot"] and counts["missing"] > counts["available"] > 0)
        self.assertEqual(counts["available"], len(self.change["entries"]))
        self.assertEqual(api.inspect(self.base)["entries"] + 2, api.inspect(self.pilot)["entries"])

    def test_core_words_and_translated_forms_are_references_and_never_verb_examples(self):
        from core_library import bundled as core
        form = "core.volume11-en-70ad90b6e1135fc5"
        raw = self.pilot.document()
        for unit in ("core.book", form):
            self.assertNotIn(unit, self.base.document()["entries"])
            stored = raw["entries"][unit]
            self.assertEqual(set(stored), {"core","terms"})
            self.assertEqual(set(stored["terms"]), {"zh-Hans"})
        self.assertEqual(self.pilot.entry(form)["formOf"], "core.book")
        src = self.write("viewer_ru.json", {"one":"книга","many":"книги","tower":"замок"})
        choices = api.suggest(self.base, src, "en", core=True)["choices"]
        self.assertEqual({r["id"] for r in choices["tower"]}, {"core.castle","core.lock"})
        self.assertIn(form, {r["id"] for r in choices["many"]})
        self.assertIsNone(self.base.resolve("core.book", "ru", "книги", "en"))
        keys = {"one":"core.book","many":form}
        report, pack = api.prepare(self.pilot, src, keys, ["en","zh-Hans"])
        self.assertTrue(report["ready"])
        self.assertEqual(pack["sources"], core().sources)
        file = self.write("family.json", pack)
        self.assertEqual(api.read_labels(file, report["sha256"]), pack)
        self.assertEqual(pack["entries"][0]["values"], ["books","书籍"])
        self.assertEqual(pack["entries"][1]["values"], ["book","书"])
        raw["entries"][form]["core"] = "0"*64
        with self.assertRaises(ValueError):
            Library.parse(raw)
        example = next(k for k,r in core().by_id.items()
                       if r["entryKind"]=="form" and r["partOfSpeech"]=="verb")
        with self.assertRaises(ValueError):
            self.base.entry("core." + example)
        raw = self.pilot.document()
        del raw["entries"]["core.book"]
        with self.assertRaises(ValueError):
            Library.parse(raw)

    def test_sample_regenerates_reader_fixture_and_authored_values_win(self):
        src = Path("examples/reader_ru.json")
        keys = read_json("examples/reader.bindings.json")
        langs = ["en","uz","zh-Hans"]
        result, pack = api.prepare(self.pilot, src, keys, langs)
        raw = Path("examples/reader.labels.json").read_bytes()
        self.assertEqual(encode(pack), raw)
        self.assertEqual(result["sha256"], sha(raw))
        reader = SharedLabels(raw, result["sha256"])
        self.assertEqual(reader.locales, tuple(langs))
        for row in pack["entries"]:
            key, source = row["key"], row["original"]
            for locale, value in zip(langs, row["values"]):
                self.assertEqual(reader.read(key, source, locale, meaning=row["id"]), value)
            for locale in ("ru","zh","zh-Hant","xx"):
                self.assertEqual(reader.read(key, source, locale), source)
        self.assertEqual(reader.read("castle", "Замок", "en", authored="Fortress"), "Fortress")
        self.assertEqual(reader.read("lock", "Замок", "en", meaning="sense.castle"), "Замок")
        self.assertEqual(reader.read("castle", "Крепость", "en"), "Крепость")
        self.assertEqual(reader.read("profile", "Выйти", "zh-Hans"), "退出登录")
        self.assertEqual(reader.read("quit", "Выйти", "zh-Hans"), "退出游戏")
        with self.assertRaises(ValueError):
            SharedLabels(raw[1:], result["sha256"])
        for mutate in (lambda p: p["entries"].append(p["entries"][0]),
                       lambda p: p["languages"].append(p["languages"][0]),
                       lambda p: p["entries"][0]["values"].pop(),
                       lambda p: next(r for r in p["entries"] if r["key"] == "counter")["values"].clear()):
            bad = deepcopy(pack)
            mutate(bad)
            data = encode(bad)
            with self.assertRaises(ValueError):
                SharedLabels(data, sha(data))
        author = self.write("reviewed_zh_Hans.arb", {"@@locale":"zh_Hans","castle":"城堡啊"})
        _, revised = api.prepare(self.pilot, src, keys, langs, authored=[author])
        self.assertEqual(next(r["values"][-1] for r in revised["entries"] if r["key"]=="castle"), "城堡啊")
        for name in ("app_zh_Hant.arb", "app_en.arb"):
            with self.assertRaises(ValueError):
                api.prepare(self.pilot, src, keys, langs, authored=[
                    self.write(name, {"@@locale":"zh_Hans","castle":"城堡"})])

    def test_selected_words_forms_phrases_and_context_cross_projects_only_after_review(self):
        src = self.write("reader_ru.arb", {
            "term":"книга","plural":"книги","thanks":"За новый том!", "lock":"замок",
            "@term":{"description":"private editor notes"},"unselected":"private heading","name_user":"Имя"})
        translation = self.root/"billing_en.py"
        translation.write_text("UI_TEXT = " + repr(dict(
            term="book",plural="books",thanks="To the new volume!",lock="lock",
            unselected="private label",name_user="Name")), encoding="utf8")
        selection = {
            "term":dict(id="reader.book", kind="word", context="One printed book"),
            "plural":dict(id="reader.books", kind="form", context="Plural", formOf="reader.book"),
            "thanks":dict(id="reader.toast", kind="phrase", context="Toast"),
            "lock":dict(id="door.lock", kind="expression", context="On a door"),
        }
        draft = api.collect(self.base, src, [translation], selection)
        for fragment in ("private", "reader_ru", "name_user", "unselected", "billing_en", "description"):
            self.assertNotIn(fragment, str(draft))
        digest = sha(encode(draft))
        with self.assertRaises(ValueError):
            api.approve(self.base, {**draft,"entries":{}}, digest)
        with self.assertRaises(ValueError):
            api.approve(self.pilot, draft, digest)
        approved = api.approve(self.base, draft, digest)
        self.assertEqual(approved.entry("reader.books")["formOf"], "reader.book")
        self.assertIsNone(self.base.resolve("reader.book", "ru", "книга", "en"))
        other = self.write("inventory_ru.json", {"item":"книга", "unused":"private"})
        with self.assertRaises(ValueError):
            api.prepare(self.base, other, {"item":"reader.book"}, ["en"])
        status, pack = api.prepare(approved, other, {"item":"reader.book"}, ["en"])
        self.assertTrue(status["ready"])
        self.assertEqual(pack["entries"], [dict(id="reader.book",key="item",original="книга",values=["book"])])
        status, pack = api.prepare(approved, other, {"item":"reader.book"}, ["en","fr"])
        self.assertEqual(status["targets"]["fr"]["missing"], ["item"])
        self.assertFalse(status["ready"])
        self.assertIsNone(pack)
        for bad in ({"name_user":selection["term"]}, {"plural":selection["plural"]},
                    {"term":selection["term"], "plural":selection["term"]},
                    {"term":{**selection["term"],"id":"../config"}},
                    {"term":{**selection["term"],"context":" "}}):
            with self.assertRaises(ValueError):
                api.collect(self.base, src, [translation], bad)
        with self.assertRaises(ValueError):
            api.collect(approved, src, [self.write("new_en.json", {"term":"novel"})], {"term":selection["term"]})

    def test_dialogue_report_is_a_proposal_and_excludes_conflicts_and_voters(self):
        from dialogue_pool import Dialogue
        queue = Dialogue()
        lines = {}
        for name, packet in queue.packets.items():
            for job, answer in zip(packet["tasks"], queue.proposals[name]["items"]):
                row = lines.setdefault(job["id"], dict(id=job["id"], en=job["en"], sense=job["sense"]))
                row[job["lang"]] = answer
        total = len(lines) * 2
        report = dict(page=queue.week, packets=len(queue.packets), totalPackets=len(queue.packets),
                      status=dict(matched=total), positions=total, forEditorialReview=list(lines.values()))
        path = self.write("dialogue.json", report)
        digest = sha(path.read_bytes())
        with self.assertRaises(ValueError):
            api.dialogues(self.base, path, "0"*64)
        draft = api.dialogues(self.base, path, digest)
        self.assertEqual(len(draft["entries"]), len(lines))
        self.assertEqual(set(next(iter(draft["entries"].values()))["terms"]), {"en","ru","fr"})
        edited = api.approve(self.base, draft, sha(encode(draft)))
        self.assertIsNone(api.dialogues(edited, path, digest))
        self.assertNotEqual(self.base.revision, edited.revision)
        partial = dict(report, status=dict(matched=total-2, abstained=1, different=1),
                       forEditorialReview=list(lines.values())[2:])
        self.write(path.name, partial)
        candidate = api.dialogues(self.base, path, sha(path.read_bytes()))
        self.assertEqual(len(candidate["entries"]), len(lines) - 2)
        pending = dict(report, status=dict(waiting=total), forEditorialReview=[])
        self.write(path.name, pending)
        self.assertIsNone(api.dialogues(self.base, path, sha(path.read_bytes())))
        invalid = deepcopy(report)
        invalid["forEditorialReview"][0]["ru"] = "Другая фраза."
        for bad in (invalid, dict(report, page="x002"), dict(report, members={}),
                    dict(report, forEditorialReview=[]), dict(report, status=dict(waiting=total)),
                    dict(report, forEditorialReview=[report["forEditorialReview"][0]]*len(lines))):
            self.write(path.name, bad)
            with self.assertRaises(ValueError):
                api.dialogues(self.base, path, sha(path.read_bytes()))

    def test_extend_requires_a_valid_source_script_and_unchanged_parameters(self):
        original = read_json("examples/language-zh-Hans.json")
        more = dict(original, translations={"line.51fb53a57fb82aba1cb8":
                    {"original":"Привет, мир!", "value":"你好，世界！"}})
        change = api.extend(self.pilot, more)
        updated, counts = api.merge(self.pilot, change)
        self.assertEqual(counts, {"zh-Hans":1})
        self.assertEqual(updated.find("zh-Hans","你好，世界！","ru")[0]["value"], "Привет, мир!")
        for broken in (dict(original, locale="zh_hans"), dict(original, nativeName="Other"),
                       dict(original, translations={"catalog.47":{"original":"Вход","value":"进入"}}),
                       dict(original, translations={"catalog.47":{"original":"Выйти","value":"新"}}),
                       dict(original, translations={"ui.reader.page_page_of_total":{
                           "original":"Страница {page} из {total}","value":"第{page}页"}})):
            with self.assertRaises(ValueError):
                api.extend(self.pilot, broken)
        checked_pair("Hi, %1$s %2$d {total}", "{total} %2$d %1$s")
        for broken in ("%s %d", "%s %s", "%d", "%d %s %s", "%d %s %lld", "%d %s %@"):
            with self.assertRaises(ValueError):
                checked_pair("%d %s", broken)
        with self.assertRaises(ValueError):
            checked_pair("%1$.*2$f", "%f")
        with self.assertRaises(ValueError):
            checked_pair("{name}", "{Name}")

    def test_arb_metadata_and_source_changes_cannot_fall_through_to_another_meaning(self):
        raw = {"profile":"Выйти", "@profile":{"description":"End this user's session"}}
        src = self.write("auth_ru.arb", raw)
        choices = api.suggest(self.base, src, "en")
        self.assertEqual({row["id"] for row in choices["choices"]["profile"]}, {"catalog.47","account.sign_out"})
        keys = {"profile":bind_key("profile","account.sign_out",raw)}
        self.assertNotIn("description", str(keys))
        for invalid in ({"profile":"account.sign_out"}, {"profile":None}, {"missing":"catalog.47"}):
            with self.assertRaises(ValueError):
                api.prepare(self.base, src, invalid, ["en"])
        project.connect(self.root, "ru", ["en","uz"], words=False)
        mapping = self.write("bindings.json", keys)
        opts = dict(folder=self.root, source=src, bindings=mapping)
        ui = self.root/"ui.json"
        project.build_ui(**opts, destination=ui)
        self.assertEqual(project.application_ui(**opts)["en"]["profile"], "Sign out")
        destination = self.root/"out_en.arb"
        project.export_arb(**opts, lang="en", destination=destination)
        self.assertEqual(read_json(destination)["@profile"], raw["@profile"])
        self.assertEqual(read_json(destination)["profile"], "Sign out")
        with self.assertRaises(FileExistsError):
            project.export_arb(**opts, lang="en", destination=destination)
        self.write(src.name, {**raw,"@profile":{"description":"Close game"}})
        with self.assertRaises(ValueError):
            project.review(**opts)
        self.write(src.name, {**raw,"profile":"Далее"})
        stale = self.root/"stale.json"
        result = project.build_ui(**opts, reuse=ui, destination=stale)
        self.assertFalse(result["ready"])
        self.assertFalse(stale.exists())
        self.assertEqual(result["languages"]["en"]["missing"], ["profile"])
        with self.assertRaises(ValueError):
            project.export_arb(**opts, lang="en", destination=self.root/"stale.arb")
        self.assertFalse((self.root/"stale.arb").exists())

    def test_approved_binding_then_project_edit_then_author_and_new_cache_revision(self):
        src = self.write("menu_ru.json", {"exit":"Выйти","confirm":"Подтвердить","back":"Назад"})
        mapping = self.write("keys.json", {"exit":"account.sign_out","confirm":"request.approve"})
        project.connect(self.root, "ru", ["en"], words=False)
        cache = self.root/"cache"
        full = library_store.package(self.base, self.root/"full")
        library_store.install_folder(cache, self.root/"full", full["sha256"])
        opts = dict(folder=self.root,source=src,bindings=mapping,library=cache)
        review = project.review(**opts)
        self.assertEqual(review["summary"]["en"]["kinds"]["shared"], 2)
        self.assertEqual(project.application_ui(**opts)["en"]["confirm"], "Approve")
        digest = review["revision"]
        row = dict(id="exit", locale="en", original="Выйти", value="Log out now")
        edits = dict(revision=digest, changes=[row])
        delta = library_store.package(self.pilot, self.root/"delta", previous=self.base)
        library_store.install_folder(cache, self.root/"delta", delta["sha256"])
        with self.assertRaises(ValueError):
            project.apply_changes(**opts, batch=edits)
        with self.assertRaises(ValueError):
            project.build_ui(**opts, expected_revision=digest)
        edits["revision"] = project.review(**opts)["revision"]
        project.apply_changes(**opts, batch=edits)
        self.assertEqual(project.application_ui(**opts)["en"]["exit"], "Log out now")
        author = self.write("menu_en.json", {"exit":"Log off"})
        data = project.application_ui(**opts, authored=[author])
        self.assertEqual(data["en"]["exit"], "Log off")
        output = self.root/"out.json"
        project.build_ui(**opts, authored=[author], destination=output)
        self.assertNotIn(b"zh-Hans", output.read_bytes())
        self.assertNotIn(b"account.sign_out", output.read_bytes())
        self.assertEqual(project.application_ui(self.root, src, reuse=output)["en"]["confirm"], "Approve")

    def test_stale_inputs_block_publication_and_explicit_language_with_gaps(self):
        src = self.write("source_ru.json", {"keep":"Выйти", "other":"Далее"})
        keys = self.write("keys.json", {"keep":"account.sign_out"})
        project.connect(self.root, "ru", ["en"], words=False)
        path = self.root/"ui.json"
        snapshot = project._snapshot
        def change(*args, **kwargs):
            before = snapshot(*args, **kwargs)
            self.write(keys.name, {"keep":"catalog.47"})
            return before
        with patch.object(project, "_snapshot", side_effect=change), self.assertRaises(ValueError):
            project.build_ui(self.root, src, bindings=keys, destination=path)
        self.assertFalse(path.exists())
        path = self.root/"partial.json"
        src = self.write("source_ru.json", {"keep":"Выйти", "other":"Привет, мир!"})
        self.write(keys.name, {"keep":"account.sign_out","other":"line.51fb53a57fb82aba1cb8"})
        lib = self.write("reviewed.json", self.pilot.document())
        process = subprocess.run([sys.executable, "-B", api.__file__, "labels", src,
            "--bindings", keys, "--library", lib, "--to", "en", "zh-Hans", "--out", path],
            capture_output=True, cwd=self.root, timeout=15)
        self.assertEqual(process.returncode, 1, process.stderr)
        self.assertEqual(json.loads(process.stdout)["targets"]["zh-Hans"]["missing"], ["other"])
        self.assertFalse(path.exists())

    def test_local_review_is_self_contained_and_edits_are_bound_to_the_pack(self):
        from tools import preview_library
        import re
        file = Path("examples/reader.labels.json")
        digest = sha(file.read_bytes())
        original = api.read_labels(file, digest)
        with self.assertRaises(ValueError):
            api.read_labels(file, "0"*64)
        page = preview_library.generate(original, digest, name="</title><script>Oops</script>", total=80)
        self.assertIn(b"connect-src 'none'", page)
        self.assertNotIn(b"<script>Oops", page)
        self.assertNotIn(b"fetch(", page)
        self.assertNotIn(b"localStorage", page)
        self.assertNotIn(b"wordbricks.core.", page)
        for tag in ("script","style"):
            body, = re.findall("<"+tag+"(?: type=.module.)?>(.+?)</"+tag+">",page.decode(),re.S)
            self.assertIn((tag+"-src "+preview_library.digest(body)).encode(), page)
        edit = dict(key="castle", locale="en", value="Fortress")
        review = dict(format=api.EDITS, base=digest, changes=[edit])
        revised = api.revise(original, review)
        data = encode(revised)
        self.assertEqual(SharedLabels(data,sha(data)).read("castle","Замок","en"), "Fortress")
        self.assertEqual(encode(original), file.read_bytes())
        with self.assertRaises(ValueError):
            api.revise(revised, review)
        for changes in ([], [edit, edit], [{**edit,"key":"unknown"}],
                        [{**edit,"locale":"ru"}], [{**edit,"key":"counter"}]):
            with self.assertRaises(ValueError):
                api.revise(original, dict(review,changes=changes))
        self.assertEqual(sha(encode(original)), digest)

    def test_only_selected_project_corrections_reach_other_projects_after_review(self):
        source = self.write("page_ru.json", {"privateButton":"Обновить", "privateDialog":"Обновить"})
        mapping = {"privateButton":"content.refresh", "privateDialog":"catalog.115"}
        _, pack = api.prepare(self.pilot, source, mapping, ["zh-Hans", "en"])
        edits = dict(format=api.EDITS, base=sha(encode(pack)), changes=[
            dict(key="privateButton", locale="zh-Hans", value="刷新内容"),
            dict(key="privateButton", locale="en", value="Reload"),
            dict(key="privateDialog", locale="zh-Hans", value="立即更新")])
        proposal = api.corrections(self.pilot, pack, edits, ["privateButton"], "zh-Hans")
        self.assertNotIn("private", encode(proposal).decode())
        self.assertNotIn("立即更新", encode(proposal).decode())
        self.assertNotIn("Reload", encode(proposal).decode())
        self.assertEqual(proposal["entries"]["content.refresh"]["before"], "刷新")
        digest = sha(encode(proposal))
        approved = api.approve(self.pilot, proposal, digest)
        other = self.write("web_ru.json", {"list":"Обновить", "software":"Обновить"})
        _, output = api.prepare(approved, other, {"list":"content.refresh", "software":"catalog.115"},
                                ["zh-Hans", "en"])
        self.assertEqual([row["values"] for row in output["entries"]],
                         [["刷新内容", "Refresh"], ["更新", "Update"]])
        self.assertEqual(self.pilot.resolve("content.refresh", "ru", "Обновить", "zh-Hans"), "刷新")
        self.assertEqual(library_store.package(approved, self.root/"delta", previous=self.pilot)["blocks"], 1)
        with self.assertRaisesRegex(ValueError, "Stale"):
            api.approve(approved, proposal, digest)
        for field, value in (("context","Другой контекст"), ("original","Открыть"),
                             ("before","特殊"), ("after","刷新"), ("after","刷新 {new}")):
            changed = deepcopy(proposal)
            changed["entries"]["content.refresh"][field] = value
            with self.assertRaises(ValueError):
                api.approve(self.pilot, changed, sha(encode(changed)))
        for keys, locale in [(["unknown"],"en"), (["privateDialog"],"en"),
                             (["privateButton"]*2,"zh-Hans"), (["privateButton"],"fr")]:
            with self.assertRaises(ValueError):
                api.corrections(self.pilot, pack, edits, keys, locale)
        custom = self.write("page_en.json", {"privateButton":"My version"})
        _, authored = api.prepare(self.pilot, source, mapping, ["en"], authored=[custom])
        change = dict(format=api.EDITS, base=sha(encode(authored)), changes=[edits["changes"][1]])
        with self.assertRaisesRegex(ValueError, "different shared"):
            api.corrections(self.pilot, authored, change, ["privateButton"], "en")

    def test_correction_cannot_change_a_pinned_core_translation(self):
        source = self.write("page_ru.json", {"object":"книга"})
        _, pack = api.prepare(self.pilot, source, {"object":"core.book"}, ["en", "zh-Hans"])
        edits = dict(format=api.EDITS, base=sha(encode(pack)), changes=[
            dict(key="object", locale="en", value="a book"),
            dict(key="object", locale="zh-Hans", value="书本")])
        with self.assertRaisesRegex(ValueError, "immutable"):
            api.corrections(self.pilot, pack, edits, ["object"], "en")
        proposal = api.corrections(self.pilot, pack, edits, ["object"], "zh-Hans")
        approved = api.approve(self.pilot, proposal, sha(encode(proposal)))
        self.assertEqual(approved.document()["entries"]["core.book"]["terms"], {"zh-Hans":"书本"})
        self.assertEqual(approved.resolve("core.book", "ru", "книга", "en"), "book")

    def test_exported_snapshot_is_pinned_bounded_and_cannot_overwrite(self):
        file = self.root/"library.json"
        self.assertEqual(api.save_new(file, self.pilot.document()), self.pilot.revision)
        with self.assertRaises(FileExistsError):
            api.save_new(file, self.base.document())
        self.assertEqual(Library.load(file).revision, self.pilot.revision)
        with self.assertRaises(ValueError):
            read_json(file, 64)
        file.write_bytes(b'{"format":"a","format":"b"}')
        with self.assertRaises(ValueError):
            read_json(file)
        with self.assertRaises(ValueError):
            Library({}, {"xx":"<script>"})
        with self.assertRaises(ValueError):
            Library({}, {"ru":"Misleading language"})
        unsafe = self.pilot.document()
        unsafe["entries"]["account.sign_out"]["terms"]["en"] = "Sign out" + chr(0xfffd)
        with self.assertRaises(ValueError):
            Library.parse(unsafe)
