"""Project isolation, agent protocol, contention, interruption and offline runtime."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import instance
import game_project
import project as p
import setup_guide
import weekly
from python.wordbricks_game import Languages


def change(key, value, original="Замок", lang="en"):
    return dict(locale=lang, id=key, original=original, value=value)


class Edits(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "Слова и фразы & UI"
        self.folder.mkdir()
        self.arb = self.folder / "app_ru.arb"
        self.arb.write_bytes(Path("examples/context_ru.arb").read_bytes())
        self.file = p.connect(self.folder, "ru", ["en", "fr"])
        self.batch = dict(revision=p.review(self.folder, self.arb)["revision"],
                          changes=[change("doorLock", "Lock"), change("mapCastle", "Castle"),
                                   change("nickname", "Bryklia", "Брыкля")])

    def test_core_review_is_read_only_and_approval_is_scoped_to_one_key(self):
        before = self.file.read_bytes()
        plain = p.review(self.folder, self.arb)
        run = subprocess.run([sys.executable, "-B", "project.py", str(self.folder),
                              "--review", "--core", "--arb", str(self.arb)],
                             check=True, capture_output=True, timeout=12)
        result = json.loads(run.stdout)
        self.assertTrue(result["coreVersion"])
        self.assertEqual(result["revision"], plain["revision"])
        self.assertEqual(result["summary"], plain["summary"])
        self.assertEqual(self.file.read_bytes(), before)
        self.assertFalse(any("core" in row for row in plain["rows"]))
        rows = {r["id"]:r for r in result["rows"] if r["locale"] == "en" and "core" in r}
        self.assertEqual(set(rows), {"mapCastle", "doorLock"})
        for row in rows.values():
            self.assertEqual(row["value"], "Замок")
            self.assertIn("missing", row["issues"])
            self.assertEqual({v["conceptId"]:v["translation"] for v in row["core"]},
                             {"castle":"castle", "lock":"lock"})
            self.assertTrue(all(v["sense"] for v in row["core"]))
        self.assertIn("doorLock", p.build_ui(self.folder, self.arb)["languages"]["en"]["missing"])
        p.apply_changes(self.folder, self.arb, dict(revision=result["revision"], changes=[change("doorLock", "Lock")]))
        after = p.review(self.folder, self.arb, core=True)
        remaining = {(r["locale"], r["id"]) for r in after["rows"] if "core" in r}
        self.assertNotIn(("en", "doorLock"), remaining)
        self.assertIn(("en", "mapCastle"), remaining)
        self.assertIn(("fr", "doorLock"), remaining)
        self.assertEqual(p.translated(self.arb, p.read_config(self.folder), "en")["doorLock"], "Lock")

    def test_core_respects_authored_text_names_placeholders_and_word_opt_out(self):
        source = self.folder / "ui_ru.json"
        source.write_bytes(p.encode(dict(name_owner="Маяк", menu="Маяк", other="Замок",
                                         boats="Лодками", boat="Лодка", sentence="Мой маяк",
                                         slot="Маяк {number}", large="ы" * 257)))
        author = self.folder / "ui_en.json"
        author.write_bytes(p.encode(dict(other="Tower")))
        result = p.review(self.folder, source, core=True, authored=[author])
        options = {r["id"]:r["core"] for r in result["rows"] if r["locale"] == "en" and "core" in r}
        self.assertEqual(set(options), {"menu"})
        self.assertEqual(options["menu"][0]["translation"], "lighthouse")
        p.connect(self.folder, "ru", ["en"], words=False)
        with patch("core_library.bundled", side_effect=AssertionError):
            self.assertEqual(p.review(self.folder, source, core=True), p.review(self.folder, source))

    def test_ui_export_drops_only_implicit_legacy_links(self):
        self.arb.write_bytes(p.encode(dict(play="Играть")))
        for detailed in (False, True):
            config = p.read_config(self.folder)
            config["dictionary"] = p.dictionary_config(detailed)
            original = p.encode(config)
            self.file.write_bytes(original)
            output = self.folder / f"ui-{detailed}.json"
            result = p.build_ui(self.folder, self.arb, destination=output)
            self.assertTrue(result["ready"])
            self.assertEqual(self.file.read_bytes(), original)
            exported = json.loads(output.read_bytes())
            self.assertEqual(exported.get("dictionary"), config["dictionary"] if detailed else None)
            self.assertEqual(p.lookup(exported,"en")("play","Играть")[0], "Play")

    def test_input_estimate_credits_only_independent_exact_translations(self):
        from tools.library_benchmark import benchmark
        # Only the first label matches the library in both directions.
        data = dict(ru=dict(a="Сохранить файл", b="Как туда добраться?", c="XL", d="<b>", e="Мой заголовок"),
                    en=dict(a="Save file", b="Directions, please?", c="XL", d="<strong>", e="My special title"))
        measured = []
        def measure(body):
            measured.append(json.loads(body))
            return len(measured[-1])
        report = benchmark(data,measure)
        self.assertEqual([report[k] for k in ("exact","different","identical","unsupported","noMatch")],
                         [2,1,2,2,3])
        self.assertEqual(report["excludedInputTokens"], 2)
        self.assertEqual(report["excludedInputPercent"],33.33)
        self.assertEqual([set(x) for x in measured],[set("abe"),set("be")]*2)
        self.assertNotIn("inputTokens",benchmark(data))
        self.assertIsNone(benchmark(dict(ru={"a":"X"},en={"a":"X"}),len)["excludedInputPercent"])

    def test_product_catalog_rejects_gaps_and_keeps_authors(self):
        src = self.folder / "game_ru.json"
        destination = self.folder / "runtime.json"
        target = self.folder / "game_en.arb"
        values = dict(chest="Открыть сундук", menu="Выбрать уровень", coins="У вас {count} монет", play="Играть")
        src.write_bytes(p.encode({**values,"missing":"Несуществующее игровое сообщение"}))
        target.write_bytes(p.encode(dict(chest="Unlock",coins="Coins")))
        before = self.file.read_bytes()
        def cli(*args):
            return subprocess.run([sys.executable, "-B", "project.py", str(self.folder), "--json", str(src),
                                   "--authored", str(target), *args],capture_output=True,timeout=15)
        failed = cli("--export-ui", str(destination))
        self.assertEqual(failed.returncode,1,failed.stderr)
        summary = json.loads(failed.stdout)
        self.assertEqual(summary["languages"]["en"]["invalid"],["coins"])
        self.assertEqual(summary["languages"]["fr"]["missing"],["missing"])
        self.assertNotIn("Несуществующее",failed.stdout.decode())
        self.assertFalse(destination.exists())
        src.write_bytes(p.encode(values))
        target.write_bytes(p.encode(dict(chest="Unlock",coins="Balance {count}",old="unused private edit")))
        check = cli("--check-ui")
        self.assertEqual(check.returncode,0,check.stderr)
        self.assertTrue(json.loads(check.stdout)["ready"])
        self.assertFalse(destination.exists())
        done = cli("--export-ui", str(destination))
        self.assertEqual(done.returncode,0,done.stderr)
        data = destination.read_bytes()
        self.assertNotIn(b"unused private edit",data)
        config = json.loads(data)
        self.assertEqual(p.lookup(config,"en")("chest",values["chest"]),("Unlock","key"))
        self.assertEqual(p.lookup(config,"fr")("coins",values["coins"]),("Pièces : {count}","key"))
        self.assertNotEqual(cli("--export-ui", str(destination)).returncode,0)
        self.assertEqual(destination.read_bytes(),data)
        self.assertEqual(self.file.read_bytes(),before)

    def test_product_catalog_checks_every_selected_language_and_source_revision(self):
        for locales, words in [(["en","fr"],False), (["en","de","ja","kk","fr","uz"],False),
                               (["en","de","ja","kk","fr","uz"],True)]:
            p.connect(self.folder, "ru", locales, words=words)
            self.arb.write_bytes(p.encode(dict(button="Выбрать уровень",chest="Открыть сундук",
                                               coins="У вас {count} монет",play="Играть")))
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)/"ui.json"
                result = p.build_ui(self.folder,self.arb,destination=target)
                self.assertTrue(result["ready"])
                self.assertEqual(list(result["languages"]),locales)
                self.assertEqual(result["languages"]["en"]["libraryMatches"], 4)
                for row in json.loads(target.read_bytes())["languages"]:
                    self.assertEqual(p.sha(row["bundled"].encode()),row["sha256"])
                first = p.snapshot(self.folder, self.arb)
                with patch.object(p, "snapshot", side_effect=[first, (*first[:-1], "changed")]):
                    other=Path(tmp)/"different.json"
                    with self.assertRaises(ValueError):
                        p.build_ui(self.folder,self.arb,destination=other)
                    self.assertFalse(other.exists())

    def test_product_objectives_cover_all_languages_without_models(self):
        src = self.folder / "game_ru.json"
        output = self.folder / "menu.json"
        labels = dict(task="Собери три ключа!", chest="Открой 12 сундуков", money="У вас {Count} монет")
        src.write_bytes(p.encode(labels))
        p.connect(self.folder, "ru", [code for code in p.UI_NAMES if code != "ru"])
        report = p.build_ui(self.folder, src, destination=output)
        self.assertTrue(report["ready"])
        self.assertEqual(len(report["languages"]), 7)
        self.assertTrue(all(row["kinds"] == {"game":3} for row in report["languages"].values()))
        data = json.loads(output.read_bytes())
        self.assertEqual(set(report["distributed"]), set(p.UI_NAMES) - {"ru"})
        self.assertEqual({v["locale"] for v in data["languages"]}, set(report["distributed"]))
        self.assertTrue(all(v["locale"] in report["distributed"] for v in data["overrides"]))
        for to, expected in (("en","Collect 3 keys!"), ("uz","3 ta kalit to‘pla!")):
            self.assertEqual(p.lookup(data, to)("task", labels["task"]), (expected, "key"))
        # Verify the published package as well as the local preview.
        for to, expected in (("kk","3 кілт жина!"), ("ja","鍵を3個集める！"), ("zh-Hans","收集3把钥匙！")):
            self.assertEqual(p.translated(src, p.read_config(self.folder), to)["task"], expected)
            self.assertEqual(p.lookup(data, to)("task", labels["task"]), (expected, "key"))
        self.assertEqual(p.translated(src, p.read_config(self.folder), "de")["money"], "Münzen: {Count}")
        lookup = p.lookup(p.manifest("en", ["ru"]), "ru", for_export=True)
        self.assertEqual(lookup("count","You have 112 coins")[0], "У вас 112 монет")
        self.assertEqual(lookup("count","You have 21 coins")[0], "У вас 21 монета")
        for text in ("Collect 09 keys", "Collect # keys", "Collect 2 keys at home", "Collect 1000000000 keys"):
            self.assertEqual(lookup("key",text), (text,"original"))
        self.assertEqual(lookup("name_speaker","Collect 2 keys")[1], "original")

    def test_all_interface_and_expression_directions_use_whole_labels(self):
        from local_catalog import localization_tables
        ui, lines, _, _ = localization_tables()
        self.assertEqual(ui["languages"],list(p.UI_NAMES))
        self.assertEqual(len(p.UI_NAMES),8)
        for source in p.UI_NAMES:
            targets = list(p.UI_NAMES.keys()-{source})
            config = p.manifest(source, targets)
            items = {k:v for k,v in p.phrases(source)[0].items() if k.isdigit()}
            pos = list(p.UI_NAMES).index(source)
            def distinct(values):
                return len({"".join(c for c in s.lower() if c.isalnum()) for s in values})
            self.assertGreaterEqual(distinct([*items.values(), *(r[pos] for r in ui["items"].values())]),1000)
            self.assertGreaterEqual(distinct(r[pos] for r in lines if len(r)==len(p.UI_NAMES)),500)
            for to in targets:
                resolve = p.lookup(config, to, for_export=True)
                target = p.phrases(to)[0]
                for k,text in items.items():
                    self.assertEqual(resolve(k, text), (target[k],"catalog"))
                j = list(p.UI_NAMES).index(to)
                for k,row in ui["items"].items():
                    if source == "zh-Hans" and row[pos] in ("文件","消息"):
                        self.assertEqual(resolve(k, row[pos]), (row[pos],"original"))
                    else:
                        self.assertEqual(resolve(k, row[pos]), (row[j],"ui"))
                for row in lines:
                    self.assertEqual(resolve("dialogue",row[pos],sense=row[-1] if len(row)>len(p.UI_NAMES) else ""),
                                     (row[j],"expression"))
        resolve = p.lookup(p.manifest("ru",["ja"]),"ja",for_export=True)
        self.assertEqual(resolve("page","Страница {Page} из {TOTAL}"), ("全{TOTAL}ページ中{Page}ページ","ui"))
        for label in ("Замок","Мир","Сохранить файл как черновик","Страница {Page} из {Unknown}"):
            self.assertEqual(resolve("display",label), (label,"original"))
        self.assertEqual(resolve("name_person","Обложка"), ("Обложка","original"))
        self.assertEqual(resolve("line","Мир",sense="unknown"), ("Мир","original"))
        uz = p.lookup(p.manifest("uz", ["ru"]), "ru", for_export=True)
        for spelling in ("Soʻz maʼnosi", "So‘z ma’nosi", "So'z ma'nosi"):
            self.assertEqual(uz("meaning",spelling), ("Значение слова", "ui"))
        self.assertEqual(p.lookup(p.manifest("ru",["ja"]),"ja")("page","Сохранить файл"),
                         ("Сохранить файл","original"))

    def test_bundled_expansion_preserves_authored_text_reuse_and_old_lookups(self):
        src, en = self.folder/"ui_ru.json", self.folder/"ui_en.json"
        p.connect(self.folder,"ru",["en","ja"])
        inputs = dict(file="Сохранить файл", page="Страница {Page} из {TOTAL}", ask="Как туда добраться?")
        src.write_bytes(p.encode(inputs))
        en.write_bytes(p.encode(dict(file="Store this file", ask="How can I reach it?")))
        out = self.folder/"app.json"
        report = p.build_ui(self.folder,src,authored=[en],destination=out)
        self.assertEqual(report["languages"]["ja"]["kinds"], {"ui":2,"expression":1})
        self.assertEqual(report["languages"]["en"]["kinds"], {"authored":2,"ui":1})
        client = Languages(out,self.folder/"cache")
        for lang in ("ja","en"):
            self.assertTrue(client.select(lang,lambda _:self.fail("Unexpected network access")))
            self.assertEqual(client.get("ask",inputs["ask"]),
                             "How can I reach it?" if lang=="en" else "そこへはどう行けばいいですか？")
            self.assertEqual(client.get("ask",inputs["ask"]+"!"),inputs["ask"]+"!")
        en.write_bytes(p.encode(dict(file="Keep file")))
        result = p.application_ui(self.folder,src,reuse=out,authored=[en])
        self.assertEqual(result["en"],dict(file="Keep file", page="Page {Page} of {TOTAL}", ask="How can I reach it?"))

    def test_reusable_labels_require_same_key_and_source_and_preserve_host(self):
        old = self.folder/"old.json"
        self.arb.write_bytes(p.encode(dict(refresh="Обновить", unlocked="Замок", name_author="Лена")))
        en = self.folder/"en.arb"
        en.write_bytes(p.encode(dict(refresh="Refresh", unlocked="Lock", name_author="Lena")))
        p.connect(self.folder, "ru", ["en"])
        self.assertTrue(p.build_ui(self.folder,self.arb,authored=[en],destination=old)["ready"])
        other = self.folder/"next"
        other.mkdir()
        p.connect(other, "ru", ["en"])
        src = other/"ru.arb"
        src.write_bytes(p.encode(dict(refresh="Обновить", unlocked="Замок", newKey="Замок", name_author="Лена")))
        result = p.build_ui(other, src, reuse=old)
        self.assertFalse(result["ready"])
        self.assertEqual(result["languages"]["en"]["kinds"], {"reused":2})
        self.assertEqual(set(result["languages"]["en"]["missing"]), {"name_author","newKey"})
        src.write_bytes(p.encode(dict(refresh="Обновить",unlocked="Заперто навсегда")))
        self.assertEqual(p.build_ui(other, src, reuse=old)["languages"]["en"]["missing"], ["unlocked"])
        en.write_bytes(p.encode(dict(unlocked="Locked forever")))
        self.assertEqual(p.application_ui(other,src,reuse=old,authored=[en])["en"],
                         {"unlocked":"Locked forever","refresh":"Refresh"})
        self.assertIn("Refresh",p.flutter_ui(other,src,reuse=old,authored=[en])[1])
        current = other/"new.json"
        with patch.object(p, "_reusable_ui", side_effect=[p._reusable_ui(old, "ru"),{}]):
            with self.assertRaises(ValueError):
                p.build_ui(other,src,reuse=old,authored=[en],destination=current)
        self.assertFalse(current.exists())
        for field, value in (("source","fr"),("format","other"),("languages",[])):
            bad = other/"bad.json"
            bad.write_bytes(p.encode({**json.loads(old.read_bytes()),field:value}))
            with self.assertRaises(ValueError):
                p.build_ui(other,src,reuse=bad,authored=[en])

    def test_distribution_threshold_and_flutter_labels(self):
        self.assertFalse(p.distribution_language("en", 49, 100))
        self.assertTrue(p.distribution_language("en", 50, 100))
        self.assertFalse(p.distribution_language("fr", 1, 3))
        self.assertTrue(p.distribution_language("ja", 100, 100))
        self.assertFalse(p.distribution_language("xx", 1, 1))
        self.assertFalse(p.distribution_language("uz", 0, 0))
        self.arb.write_bytes(p.encode(dict(item="Цена {price}", logo="ABC")))
        target = self.folder/"empty.json"
        summary = p.build_ui(self.folder, self.arb, destination=target)
        self.assertFalse(summary["ready"])
        self.assertEqual(summary["distributed"], [])
        self.assertFalse(target.exists())
        author, other = self.folder/"en.arb", self.folder/"fr.arb"
        author.write_bytes(p.encode(dict(item="Cost $ {price}", logo="ABC")))
        other.write_bytes(self.arb.read_bytes())
        args = dict(authored=[author, other])
        result = p.build_ui(self.folder, self.arb, **args)
        self.assertEqual(result["distributed"], ["en"])
        self.assertEqual(result["languages"]["fr"]["translated"], 0)
        locales, code = p.flutter_ui(self.folder, self.arb, **args)
        self.assertEqual(locales, ["ru", "en"])
        self.assertIn('supportedCodes = ["ru", "en"]', code)
        self.assertIn('item(Object price)', code)
        self.assertIn(r'Cost \$ {price}', code)
        other.write_bytes(p.encode(dict(logo="ABC")))
        self.assertEqual(p.build_ui(self.folder, self.arb, **args)["distributed"], ["en"])
        self.assertEqual(list(p.application_ui(self.folder, self.arb, **args)), ["ru", "en"])
        for kind in ("int", "int) { throw Error(); } //"):
            source = dict(item="Цена {price}", logo="ABC")
            source["@item"] = {"placeholders":{"price":{"type":kind}}}
            self.arb.write_bytes(p.encode(source))
            if kind == "int":
                self.assertIn("item(int price)", p.flutter_ui(self.folder, self.arb, **args)[1])
            else:
                with self.assertRaisesRegex(ValueError, "тип параметра"):
                    p.flutter_ui(self.folder, self.arb, **args)
        self.arb.write_bytes(p.encode(dict(item="Цена {price}", logo="ABC")))
        author.write_bytes(p.encode(dict(item="No amount", logo="ABC")))
        with self.assertRaises(ValueError):
            p.flutter_ui(self.folder, self.arb, **args)

    def test_support_export_excludes_paths_source_keys_and_revisions(self):
        self.apply(change("doorLock", "Lock"))
        result = subprocess.run([sys.executable, "project.py", str(self.folder), "--support",
                                 "--arb", str(self.arb)], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(set(report), {"sdk","source","summary"})
        self.assertEqual(report["source"],"ru")
        self.assertEqual(report["summary"]["en"]["kinds"]["key"],1)
        for label in ("doorLock","Замок","ключом","revision","Lock",str(self.folder)):
            self.assertNotIn(label,json.dumps(report, ensure_ascii=False))
        result = subprocess.run([sys.executable, "project.py", str(self.folder), "--support",
                                 "--since", str(self.arb)], capture_output=True, timeout=15)
        self.assertNotEqual(result.returncode,0)
        self.assertFalse(result.stdout)

    def test_stale_write_and_link(self):
        old = p.read_config(self.folder)
        p.connect(self.folder,"ru",["uz"])
        current = self.file.read_bytes()
        with self.assertRaises(ValueError):
            p.write_config(self.folder.resolve(), old, old)
        self.assertEqual(current,self.file.read_bytes())
        link = self.folder/"link.arb"
        try:
            link.symlink_to(self.arb)
        except OSError:
            self.skipTest("Links unavailable")
        with self.assertRaises(ValueError):
            p.read_arb(link)

    def apply(self, *rows, manual=True):
        return p.apply_changes(self.folder, self.arb,
                               dict(revision=p.review(self.folder, self.arb)["revision"], changes=list(rows)),
                               manual=manual)

    def test_prompt_real_cli_and_isolation(self):
        other = self.folder / "Other"
        other.mkdir()
        other_file = p.connect(other, "ru", ["en", "fr"])
        before = other_file.read_bytes()
        prompt = setup_guide.review_prompt(self.folder, self.arb)
        args = json.loads(prompt.splitlines()[-1])
        # Windows pythonw uses the adjacent console executable in the actual prompt.
        self.assertIn("--apply", prompt)
        profile = other / "test-profile"
        env = dict(os.environ,HOME=str(profile),LOCALAPPDATA=str(profile))
        first_run=Path("first_run.py").resolve()
        subprocess.run([sys.executable,"-B","-X","utf8",str(first_run)],cwd=other,env=env,
                       input=b"yes\n",capture_output=True,check=True,timeout=10)
        def run(*extra, ok=True):
            result = subprocess.run([*args, *extra], cwd=other, env=env, capture_output=True, timeout=15)
            self.assertEqual(result.returncode == 0, ok, result.stderr)
            return result.stdout
        first = json.loads(run("--review"))
        self.assertIn("ключом", first["rows"][0]["description"])
        self.assertIn("context", first["rows"][0]["issues"])
        batch = self.folder / "edits.json"
        batch.write_bytes(p.encode(self.batch))
        run("--apply", str(batch))
        run("--apply", str(batch), ok=False)
        fresh = json.loads(run("--review"))
        self.assertEqual(fresh["rows"][0]["issues"], [])
        self.assertEqual(fresh["rows"][0]["value"], "Lock")
        self.assertEqual(other_file.read_bytes(), before)
        client = Languages(self.file, self.folder / "cache")
        self.assertEqual(client.get("doorLock", "Замок"), "Замок")
        fetch = lambda name: (p.CATALOG / name).read_bytes()
        self.assertTrue(client.select("en", fetch))
        self.assertEqual(client.get("doorLock", "Замок"), "Lock")
        self.assertEqual(client.get("mapCastle", "Замок"), "Castle")
        self.assertEqual(client.get("nickname", "Брыкля"), "Bryklia")
        self.assertEqual(client.get("doorLock", "Играть"), "Play")
        self.assertEqual(client.text("Замок"), "Замок")
        self.assertEqual(client.get("other", "Замок"), "Замок")
        self.assertTrue(client.select("fr", fetch))
        self.assertEqual(client.get("doorLock", "Замок"), "Замок")
        alt = Languages(other_file, self.folder / "cache")
        self.assertTrue(alt.select("en", lambda _: self.fail("cache not reused")))
        self.assertEqual(alt.get("mapCastle", "Замок"), "Замок")

    def test_priority_reset_changed_original_and_reconnect(self):
        self.apply(change("", "Fortress"), change("doorLock", "Lock"))
        with self.assertRaises(ValueError):
            self.apply(change("mapCastle", "Castle"), manual=False)
        p.connect(self.folder)
        p.connect(self.folder, "ru", ["fr"])
        p.connect(self.folder, "fr", ["en"])
        self.assertEqual(p.lookup(p.read_config(self.folder), "en")("doorLock", "Замок")[0], "Замок")
        p.connect(self.folder, "ru", ["en"], words=False)
        config = p.read_config(self.folder)
        self.assertEqual(p.coverage(self.arb, config), (3, 5))
        self.assertIn("detailed", config["dictionary"])
        get = p.lookup(config, "en")
        self.assertEqual(get("doorLock", "Замок"), ("Lock", "key"))
        self.assertEqual(get("mapCastle", "Замок"), ("Fortress", "project"))
        self.assertEqual(get("other", "Замок короля"), ("Замок короля", "original"))
        self.arb.write_bytes(p.encode({"doorLock": "Играть"}))
        self.assertEqual(p.translated(self.arb, config, "en"), {"doorLock": "Play"})
        self.assertIn("stale", [i for row in p.review(self.folder, self.arb)["rows"] for i in row["issues"]])
        self.apply(change("doorLock", None), change("", None))
        self.assertNotIn("overrides", p.read_config(self.folder))

    def test_quest_text_and_unsupported_plural(self):
        joke = "Шнырь, не шныряй! " + "До замка ещё далеко. " * 12 + "Осталось {n}."
        translated = "Shnyr, stop snooping! " + "The castle is still far away. " * 12 + "{n} left."
        plural = "{n, plural, one{Один ключ} other{Много ключей}}"
        self.arb.write_bytes(p.encode({"@@locale":"ru", "quest":joke, "keys":plural}))
        self.apply(change("quest", translated, joke))
        before = self.file.read_bytes()
        for invalid in (change("quest", "No count", joke), change("keys", "{n} keys", plural)):
            with self.assertRaises(ValueError):
                self.apply(invalid)
            self.assertEqual(self.file.read_bytes(), before)
        game = Languages(self.file, self.folder / "cache")
        self.assertTrue(game.select("en", lambda name: (p.CATALOG / name).read_bytes()))
        self.assertEqual(game.get("quest", joke).format(n=7), translated.format(n=7))
        self.assertEqual(game.get("keys", plural), plural)
        self.assertEqual(game.get("quest", joke + "!"), joke + "!")

    def test_conflicts_preserve_every_row(self):
        before = self.file.read_bytes()
        for bad in (change("doorLock", "Repeat"), change("missing", "X"),
                    change("mapCastle", "<b>Castle</b>"), change("line", "Hi", "Привет, {name}"),
                    change("mapCastle", "Castle", "Ключ"), change("mapCastle", "Castle", lang="uz"),
                    change("", "Lock"), change("mapCastle", 42)):
            with self.assertRaises(ValueError):
                self.apply(change("doorLock", "Lock"), bad, manual=False)
            self.assertEqual(self.file.read_bytes(), before)
        with instance.project_write(self.folder):
            with self.assertRaises(ValueError):
                self.apply(change("doorLock", "Lock"))
            with self.assertRaises(ValueError):
                p.connect(self.folder, "ru", ["fr"])
        self.assertEqual(self.file.read_bytes(), before)
        self.apply(change("line", "Hi {name}", "Привет, {name}"))
        with self.assertRaises(ValueError):
            p.apply_changes(self.folder, self.arb, self.batch)
        self.apply(change("doorLock", "Lock"))
        with self.assertRaises(ValueError):
            self.apply(change("mapCastle", "Castle"), change("doorLock", "Other"), manual=False)
        self.assertEqual(p.lookup(p.read_config(self.folder), "en")("mapCastle", "Замок")[0], "Замок")

    def test_failed_flush_preserves_complete_results(self):
        before = self.file.read_bytes()
        pending = self.folder / "report.json"
        files = set(self.folder.iterdir())
        with patch("os.fsync", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.apply(change("doorLock", "Lock"))
            with self.assertRaises(OSError):
                weekly.write_once(pending, {"ready": True})
        self.assertEqual(set(self.folder.iterdir()), files)
        self.assertEqual(self.file.read_bytes(), before)
        weekly.write_once(pending, {"ready": True})
        weekly.write_once(pending, {"ready": True})
        self.assertEqual(weekly.read(pending), {"ready": True})

    def test_cpp_migration_interruption_repair_and_hand_edits(self):
        p.connect(self.folder, "ru", ["en", "fr"], cpp=True)
        header = self.folder / "Source" / "WordBricksLanguages.h"
        config = p.read_config(self.folder)
        header.write_bytes(p.cpp_header(config, legacy=True))
        self.apply(change("doorLock", "Lock"))
        before = header.read_bytes()
        save = p.save_result
        def crash(path, data):
            if path.resolve() == self.file.resolve():
                raise InterruptedError()
            save(path, data)
        with patch.object(p, "save_result", side_effect=crash), self.assertRaises(InterruptedError):
            self.apply(change("mapCastle", "Castle"))
        self.assertEqual(header.read_bytes(), before)
        header.write_bytes(p.cpp_header(config))
        with self.assertRaises(ValueError):
            p.review(self.folder, self.arb)
        p.connect(self.folder, "ru", ["en", "fr"])
        self.assertEqual(header.read_bytes(), before)
        header.write_bytes(before + b"// author\n")
        with self.assertRaises(ValueError):
            p.connect(self.folder, "ru", ["en"])
        self.assertEqual(header.read_bytes(), before + b"// author\n")

    def test_os_lock_survives_second_launch_and_releases_after_crash(self):
        path = self.folder / "desktop.lock"
        script = ("import os, sys; from pathlib import Path; import instance\n"
                  "with instance.exclusive(Path(sys.argv[1])) as active:\n"
                  "    os._exit(3 if active else 4)")
        def probe():
            return subprocess.run([sys.executable, "-B", "-c", script, str(path)], timeout=10,
                                  cwd=Path(instance.__file__).parent).returncode
        with instance.exclusive(path) as acquired:
            self.assertTrue(acquired)
            self.assertEqual(probe(), 4)
        self.assertEqual(probe(), 3)
        with instance.exclusive(path) as acquired:
            self.assertTrue(acquired)


def runtime_fixture(folder):
    """Build shared input for the five language adapters, without network access."""
    folder.mkdir(parents=True, exist_ok=True)
    game_project.attach(folder, "en", "ru", length=5, difficulty=1)
    game_project.attach(folder, "fr", "uz")
    for platform in ("Web", "Flutter"):
        fixture = folder/platform
        fixture.mkdir(exist_ok=True)
        p.connect(fixture, "ru", ["en"], all_languages=True, content=platform, interface=False)
    with tempfile.TemporaryDirectory() as tmp:
        build = Path(tmp)
        p.connect(build,"ru",["en","de","fr","ja","kk","uz"], all_languages=True)
        labels = build/"game_ru.json"
        labels.write_bytes(p.encode(dict(open="Открыть сундук",level="Выбрать уровень",
                                         file="Сохранить файл", page="Страница {Page} из {TOTAL}",
                                         ask="Как туда добраться?", greeting="Привет, {Name}!",
                                         balance="У вас {count} монет",play="Играть")))
        author = build/"game_en.json"
        author.write_bytes(p.encode({"open":"Unlock chest"}))
        output = build/"complete.json"
        p.build_ui(build,labels,authored=[author],destination=output)
        p.save_result(folder/"ui.json", output.read_bytes())
    japanese = folder / "ja"
    japanese.mkdir(exist_ok=True)
    p.connect(japanese, "ja", [code for code in p.UI_NAMES if code!="ja"], cpp=True)
    (folder / "wordbricks.names.json").write_bytes(Path("examples/wordbricks.names.json").read_bytes())
    p.connect(folder, "ru", ["en", "fr"], cpp=True)
    edits = [change("doorLock", "Lock"), change("mapCastle", "Castle"),
             change("", "Bryklia", "Брыкля"), change("nickname", "Bryk", "Брыкля")]
    p.apply_changes(folder, None, dict(revision=p.review(folder)["revision"], changes=edits), manual=True)
