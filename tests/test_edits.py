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
        p.connect(self.folder, "ru", [code for code in p.NAMES if code != "ru"])
        report = p.build_ui(self.folder, src, destination=output)
        self.assertTrue(report["ready"])
        self.assertEqual(len(report["languages"]), 6)
        self.assertTrue(all(row["kinds"] == {"game":3} for row in report["languages"].values()))
        data = json.loads(output.read_bytes())
        for to, expected in (("en","Collect 3 keys!"), ("uz","3 ta kalit to‘pla!"),
                             ("kk","3 кілт жина!"), ("ja","鍵を3個集める！")):
            self.assertEqual(p.lookup(data, to)("task", labels["task"]), (expected, "key"))
        self.assertEqual(p.lookup(data, "de")("money", labels["money"])[0], "Münzen: {Count}")
        lookup = p.lookup(p.manifest("en", ["ru"]), "ru", for_export=True)
        self.assertEqual(lookup("count","You have 112 coins")[0], "У вас 112 монет")
        self.assertEqual(lookup("count","You have 21 coins")[0], "У вас 21 монета")
        for text in ("Collect 09 keys", "Collect # keys", "Collect 2 keys at home", "Collect 1000000000 keys"):
            self.assertEqual(lookup("key",text), (text,"original"))
        self.assertEqual(lookup("name_speaker","Collect 2 keys")[1], "original")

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
    with tempfile.TemporaryDirectory() as tmp:
        build = Path(tmp)
        p.connect(build,"ru",["en","de","fr","ja","kk","uz"])
        labels = build/"game_ru.json"
        labels.write_bytes(p.encode(dict(open="Открыть сундук",level="Выбрать уровень",
                                         balance="У вас {count} монет",play="Играть")))
        author = build/"game_en.json"
        author.write_bytes(p.encode({"open":"Unlock chest"}))
        output = build/"complete.json"
        p.build_ui(build,labels,authored=[author],destination=output)
        p.save_result(folder/"ui.json", output.read_bytes())
    japanese = folder / "ja"
    japanese.mkdir(exist_ok=True)
    p.connect(japanese, "ja", [code for code in p.NAMES if code!="ja"], cpp=True)
    (folder / "wordbricks.names.json").write_bytes(Path("examples/wordbricks.names.json").read_bytes())
    p.connect(folder, "ru", ["en", "fr"], cpp=True)
    edits = [change("doorLock", "Lock"), change("mapCastle", "Castle"),
             change("", "Bryklia", "Брыкля"), change("nickname", "Bryk", "Брыкля")]
    p.apply_changes(folder, None, dict(revision=p.review(folder)["revision"], changes=edits), manual=True)
