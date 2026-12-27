import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import wordbricks as w
import contribute as c


class Pilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = w.Dictionary()

    def test_dataset(self):
        directions = {(r["sourceLanguage"],r["targetLanguage"]) for r in self.book.rows}
        self.assertEqual(len(directions),len(self.book.manifest["pairCounts"]))
        for src, dst in directions:
            pair = self.book.pick(src,dst)
            self.assertIn(pair,list(self.book.select(src,dst,word=pair["word"])))
        self.assertIsNone(self.book.pick("en","ru",length=999))
        self.assertEqual(self.book.pick("en","ru",word="ABLE")["translation"], "способный")
        self.assertEqual(self.book.pick("en","ru",length=5,difficulty=1)["generationClass"],1)

    def test_corrupt_archive(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(w,"CACHE",Path(folder)):
            (w.CACHE / (w.VERSION+".zip")).write_bytes(b"bad")
            with self.assertRaises(ValueError):
                w.archive()

    def test_blocks(self):
        self.assertEqual(sum(w.audit(self.book,i)["checked"] for i in range(32)),self.book.manifest["pairCount"])
        self.assertEqual(c.report(self.book,0)["sha256"],w.sha(w.encode(w.audit(self.book,0))))

    def test_votes(self):
        def issue(actor, body):
            return {"title":c.TITLE, "user":{"id":actor,"type":"User"},
                    "state":"open","body":json.dumps(body)}
        yes = c.ballot(self.book,"able","de","fähig")
        no = c.ballot(self.book,"able","de","falsch")
        good = c.report(self.book,0)
        data = [issue(1,yes)]*5 + [issue(2,yes),issue(4,no),issue(1,good)]*2
        data += [issue(7,dict(good,sha256="bad")),issue(8,dict(yes,translation="<bad>"))]
        t = c.tally(self.book,data)
        self.assertIsNone(t["reviewOnly"][0]["candidate"])
        self.assertEqual(t["verifiedReports"],{0:1})
        self.assertEqual(t["invalid"],2)
        data.append(issue(3,yes))
        self.assertEqual(c.tally(self.book,data)["reviewOnly"][0]["candidate"],"fähig")
        data.append(issue(3,no))
        self.assertIsNone(c.tally(self.book,data)["reviewOnly"][0]["candidate"])

    def test_packs(self):
        source = json.loads(Path("examples/ru.arb").read_bytes())
        memory = json.loads(Path("examples/memory.json").read_bytes())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            w.build(source,memory,target)
            for f in Path("examples/packs").glob("*.json"):
                self.assertEqual((target/f.name).read_bytes(),f.read_bytes())
            source["ranking"] = "Другое"
            self.assertIn("ranking",w.build(source,memory,target)["fr"])
            for bad in ("<script>", "Missing", "{oops}", "{name}{name}"):
                edited = copy.deepcopy(memory)
                edited["messages"]["player"]["en"] = bad
                with self.assertRaises(ValueError):
                    w.build(source,edited,target)
            memory["languages"].append("../escape")
            with self.assertRaises(ValueError):
                w.build(source,memory,target)

    def test_minimum_coverage_for_local_packs(self):
        source = {"@@locale":"ru","menu":"Меню","logo":"X"}
        memory = {"source":"ru","languages":["en","fr","ja-JP"],"messages":{
            "menu":{"original":"Меню","en":"Menu","ja-JP":"メニュー"},
            "logo":{"original":"X","fr":"X"}}}
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            w.build(source,memory,target)
            self.assertEqual({f.name for f in target.iterdir()}, {"manifest.json", "en.json", "ja-JP.json"})
            before = (target/"manifest.json").read_bytes()
            source["newKey"] = "Главная"
            with self.assertRaises(ValueError):
                w.build(source,memory,target)
            self.assertEqual((target/"manifest.json").read_bytes(), before)

    def test_live_pack_cache(self):
        from preview import selected
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            def offline(*args):
                raise AssertionError("Unexpected network access")
            self.assertEqual(selected("ru", offline, cache)[0]["ranking"],"Рейтинг")
            self.assertEqual(selected("en", cache=cache)[0]["ranking"],"Leaderboard")
            self.assertEqual(len(list(cache.iterdir())),1)
            self.assertEqual(selected("en", offline, cache)[0]["ranking"],"Leaderboard")
            with self.assertRaises(ValueError):
                selected("fr",lambda *args:b"corrupt",cache)
            self.assertEqual(len(list(cache.iterdir())),1)

    def test_project(self):
        import project
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            arb = root / "app_ru.arb"
            arb.write_bytes(w.encode({"play": "Играть", "id": "Своя строка"}))
            target = project.connect(root, "ru", ["en", "fr"])
            data = target.read_bytes()
            config = json.loads(data)
            self.assertNotIn("Своя строка", data.decode())
            self.assertNotIn("dictionary", config)
            # Existing projects remain readable and keep their original links.
            legacy = dict(config, dictionary=w.dictionary_config())
            self.assertEqual(legacy["dictionary"]["sha256"], self.book.digest)
            self.assertEqual(legacy["dictionary"]["version"], self.book.version)
            target.write_bytes(w.encode(legacy))
            self.assertEqual(project.read_config(root), legacy)
            project.connect(root, "ru", ["en", "fr"])
            self.assertEqual(target.read_bytes(), w.encode(legacy))
            target.write_bytes(data)
            self.assertEqual(project.coverage(arb,config), (1,2))
            self.assertEqual(project.translated(arb,config,"en"), {"play":"Play","id":"Своя строка"})
            arb.write_bytes(w.encode({"play": "Новая игра", "newKey": "Играть"}))
            self.assertEqual(project.translated(arb,config,"fr"), {"play":"Nouvelle partie","newKey":"Jouer"})
            self.assertEqual(data, target.read_bytes())
            with self.assertRaises(ValueError):
                project.translated(arb,config,"uz")
            for original in project.NAMES:
                choices = [x for x in project.NAMES if x != original]
                manifest = project.manifest(original, choices)
                for code in choices:
                    expected = project.phrases(code)[0]
                    if original in project.EXTENDED_CODES:
                        expected = {k:v for k,v in expected.items() if not k.startswith("w.")}
                    self.assertEqual(project.translated(None, manifest, code),expected)
            target.write_text("{}")
            with self.assertRaises(ValueError):
                project.connect(root, "ru", ["fr"])
            self.assertEqual(target.read_text(), "{}")
            (root/"Assets").mkdir()
            (root/"ProjectSettings").mkdir()
            self.assertEqual(project.connect(root, "en", ["ru"]),root/"Assets/Resources/wordbricks.json")
            other = root/"Unreal"
            (other/"Content").mkdir(parents=True)
            (other/"Game.uproject").touch()
            self.assertEqual(project.connect(other, "fr", ["uz"]),other/"Content/WordBricks/wordbricks.json")

    def test_game_adapter(self):
        import project
        from python.wordbricks_game import Languages
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = project.connect(root, "ru", ["en", "fr"])
            client = Languages(config, root/"cache")
            def fetch(file):
                self.assertEqual(file, "en.json")
                return (project.CATALOG/file).read_bytes()
            self.assertEqual(client.locales, ("ru","en","fr"))
            self.assertFalse(client.select("uz", fetch))
            self.assertTrue(client.select("en", fetch))
            self.assertEqual(client.text("Играть"), "Play")
            self.assertEqual(client.text("Новая игра"), "New game")
            self.assertEqual(client.text("Неизвестно"), "Неизвестно")
            self.assertTrue(client.select("en", lambda _: self.fail("cache miss")))
            self.assertFalse(client.select("fr", lambda _: b"bad"))
            self.assertEqual(client.text("Играть"), "Играть")
            self.assertTrue(client.select("ru", fetch))

    def test_next_release(self):
        import zipfile
        import io
        version = "2027.01.01.1.1"
        row = {"conceptId":"c","sourceLanguage":"ru","targetLanguage":"en","word":"пауза","translation":"pause"}
        manifest = dict(self.book.manifest, version=version, entryCount=1, pairCount=1, pairCounts={"ru-en":1})
        raw = io.BytesIO()
        with zipfile.ZipFile(raw,"w") as z:
            z.writestr("dataset.json", w.encode(manifest))
            z.writestr("pairs.jsonl", w.encode(row))
        data = raw.getvalue()
        blob = w.encode({"version":version, "schemaVersion":1, "downloads":{"basic":{
            "file":"wordbricks-basic.zip","sha256":w.sha(data),"byteCount":len(data)}}})
        latest = w.encode({"version":version,"schemaVersion":1,"manifestSha256":w.sha(blob)})
        files = {w.ORIGIN+"latest.json":latest, w.ORIGIN+version+"/manifest.json":blob,
                 w.ORIGIN+version+"/wordbricks-basic.zip":data}
        for limit in range(3):
            calls = []
            def checkpoint():
                if len(calls) == limit:
                    raise InterruptedError()
            def fetch(url, size):
                calls.append(url)
                return files[url]
            with self.assertRaises(InterruptedError):
                w.next_audit(fetch=fetch, checkpoint=checkpoint)
            self.assertEqual(calls, list(files)[:limit])

        book = w.next_audit(fetch=lambda url,n:files[url])
        self.assertEqual(sum(w.audit(book,i)["checked"] for i in range(w.BLOCKS)),1)
        self.assertIsNone(w.next_audit(book.release, lambda url,n: latest))
        files[w.ORIGIN+version+"/wordbricks-basic.zip"] = bytes(len(data))
        with self.assertRaises(ValueError):
            w.next_audit(fetch=lambda url,n:files[url])
        with self.assertRaises(ValueError):
            w.next_audit(fetch=lambda url,n:latest.replace(version.encode(), b"../invalid"))

    def test_future_manifest(self):
        m = dict(self.book.manifest, languages=["aa","bb"], entryCount=1, pairCount=1, pairCounts={"aa-bb":1})
        rows = [{"conceptId":"test","sourceLanguage":"aa","targetLanguage":"bb"}]
        w.validate_dataset(m, rows)
        for change in ({"pairCount":2},{"pairCounts":{"bb-aa":1}},{"entryCount":2},{"languages":["aa"]}):
            with self.assertRaises(ValueError):
                w.validate_dataset(dict(m, **change), rows)

    def test_direction_review_and_receipt(self):
        b = next(i for i in range(32) if c.tasks(self.book,i))
        def vote(actor, answer="allow", **changes):
            msg = dict(c.decision(self.book,b,0,answer),**changes)
            return {"title":c.TITLE,"user":{"id":actor,"type":"User"},"number":7,
                    "body":json.dumps(msg),"state":"open"}
        issues = [vote(1),vote(2),vote(3),vote(1),vote(4,"exclude"),vote(5,dataset="other"),vote(7,item=True)]
        result = c.tally(self.book,issues)
        self.assertEqual(result["invalid"],2)
        self.assertEqual(result["directions"][0]["candidate"],"allow")
        issues.append(vote(1,"exclude"))
        self.assertIsNone(c.tally(self.book,issues)["directions"][0]["candidate"])
        with patch.object(c,"download",return_value=w.encode(vote(2))):
            self.assertIn("valid open",c.verify_issue(self.book,7))
        with patch.object(c,"download",return_value=w.encode(dict(vote(2),state="closed"))):
            with self.assertRaises(ValueError):
                c.verify_issue(self.book,7)

    def test_safe_diagnostics(self):
        from diagnostics import record,draft
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = record("build",ValueError("private@host /tmp/game"),root)
            self.assertEqual(set(report),{"sdk","python","code","stage","os"})
            self.assertEqual(json.loads((root/"last-error.json").read_bytes()),report)
            self.assertNotIn("private",draft(report))
            self.assertNotIn("tmp",draft(report))

    def test_local_pack_offline(self):
        from preview import selected
        source = {"@@locale":"ru","play":"Игра","skip":"Нет"}
        memory = {"source":"ru","languages":["pt-BR"],"messages":{"play":{"original":"Игра","pt-BR":"Jogo"}}}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            arb = root/"test.arb"
            arb.write_bytes(w.encode(source))
            w.build(source,memory,root)
            def offline(*args):
                raise AssertionError("Network")
            self.assertEqual(selected("pt-BR",offline,source=arb,folder=root)[0],{"play":"Jogo","skip":"Нет"})
            (root/"pt-BR.json").write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                selected("pt-BR",offline,source=arb,folder=root)
            memory["languages"].append("pt-br")
            with self.assertRaises(ValueError):
                w.build(source,memory,root)

    @unittest.skipUnless(importlib.util.find_spec("_sqlite3"), "Operator tool requires a full Python with SQLite")
    def test_private_trial(self):
        from staging import trial
        base = {"id":"apple","kind":"dependency","parent":None,"payload":{"word":"яблоко"}}
        form = {"id":"apples","kind":"form","parent":{"id":"apple","sha256":w.sha(w.encode(base))},
                "payload":{"analyses":[["plural"]],"source":"test","notes":"яблоки"}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"test.jsonl"
            def run(*rows):
                data = b"".join(w.encode(r)+b"\n" for r in rows)
                path.write_bytes(data)
                return trial(path,w.sha(data))
            self.assertTrue(run(form,base)["roundTrip"])
            with self.assertRaises(ValueError):
                trial(path,"0"*64)
            for rows in ((form,), (form,dict(base,payload={"changed":True})),
                         (base,form,form), (form,base,dict(base,payload={"other":42}))):
                with self.assertRaises(ValueError):
                    run(*rows)
            self.assertEqual(list(Path(folder).iterdir()),[path])
