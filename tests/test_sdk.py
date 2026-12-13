import copy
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

    def test_gui_flow(self):
        try:
            import developer
        except ImportError:
            self.skipTest("Tk not installed")
        source = Path("examples/ru.arb")
        with patch.object(developer,"Dictionary",side_effect=AssertionError()):
            result = developer.build_packs(source, Path("examples/memory.json"))
            self.assertTrue(result and all(done == total for done, total in result.values()))
        report = w.audit_summary([w.audit(self.book, 0)])
        self.assertEqual(report["blocks"][0]["sha256"], c.report(self.book, 0)["sha256"])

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
