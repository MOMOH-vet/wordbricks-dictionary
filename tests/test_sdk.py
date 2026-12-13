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
        self.assertEqual(len(directions),12)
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
        self.assertEqual(sum(w.audit(self.book,i)["checked"] for i in range(32)),28392)
        self.assertEqual(c.report(self.book,0)["sha256"],
                         "56a42b6fdcf5c157bb096f33b3cae4d1e43ac5bef423105b182f05133e6141ca")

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
            self.assertIsNone(developer.process(source,False,0)[1])
        self.assertEqual(developer.process(source,True,0)[1], c.report(self.book,0))
