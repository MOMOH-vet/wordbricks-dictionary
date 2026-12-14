import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import timedelta

import project
from python.wordbricks_game import Languages
import weekly as w


class Weekly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = w.Dictionary()
        cls.plan = w.plan(cls.book, w.START)
        cls.batch = cls.plan['1']

    def test_assignments(self):
        self.assertEqual(w.plan(self.book, w.START), self.plan)
        ids = lambda batch: {w.ticket(row) for row in batch["tasks"]}
        self.assertFalse(ids(self.batch) & ids(self.plan['2']))
        follow = w.plan(self.book, w.START + timedelta(weeks=1))
        self.assertFalse((ids(self.batch) | ids(self.plan['2'])) &
                         (ids(follow['1']) | ids(follow['2'])))
        roster = {str(i): ('fr',) if i % 2 else ('de',) for i in range(100)}
        jobs = [dict(lang='de' if n%2 else 'fr',id=str(n)) for n in range(1300)]
        slots = w.distribute(jobs, roster)
        self.assertEqual(len({w.ticket(j) for rows in slots.values() for j in rows}),len(jobs))
        self.assertTrue(all(len(rows)==13 and all(j["lang"] in roster[k] for j in rows)
                            for k,rows in slots.items()))

    def test_repeat_reports_actual_destination_without_recollecting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = root / "shared"
            shared.mkdir()
            w.write_once(root / "slot.json", "1")
            with patch.object(w, "monday", return_value=w.START), \
                    patch.object(w, "schedule", return_value=w.stages(w.read(w.SCHEDULE, w.SCHEDULE_SIZE))), \
                    patch.object(w, "wikidata", side_effect=lambda titles, languages: self.source(titles)) as fetch:
                self.assertIn("Сохранено на ПК", w.tick(root))
                first = fetch.call_count
                self.assertGreater(first, 0)
                path = root / w.filename(self.batch)
                received = path.read_bytes()
                scope = w.resume_scope(root)
                w.write_once(root / "exchange.json", str(shared.resolve()))
                self.assertIn("Изменились настройки", w.tick(root, scope=scope))
                self.assertFalse((shared / path.name).exists())
                with patch.object(w, "exchange", wraps=w.exchange) as destination:
                    self.assertEqual(w.tick(root, paused=lambda: destination.called), "")
                self.assertFalse((shared / path.name).exists())
                self.assertIn("В общей папке", w.tick(root))
                self.assertEqual((shared / path.name).read_bytes(), received)
                self.assertEqual(fetch.call_count, first)

    def source(self, titles):
        self.assertIn('Boat', titles)
        def item(qid, en, ru, de):
            return {"id":qid,"lastrevid":1,"labels":{
                k:{"language":k,"value":v} for k,v in dict(en=en,ru=ru,de=de).items()}}
        return {'Q1':item('Q1','boat','лодка','Boot'),
                'Q2':item('Q2','chair','председатель','Vorsitzender'),
                'Q3':item('Q3','cat','кошка','Fahrrad')}

    def test_pause_replay_untrusted_and_ambiguous(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seq = iter([False,True])
            self.assertIsNone(w.work(self.batch,root,self.source,lambda:next(seq)))
            self.assertFalse(list(root.iterdir()))
            report = w.work(self.batch,root,self.source)
            self.assertEqual(w.work(self.batch,root,lambda _: self.fail("double request")),report)
            with self.assertRaises(ValueError):
                w.validate(self.plan['2'], report)
            draft = {'de/boat':'Boot','de/cat':'Katze'}
            peer = w.review(self.batch, "2", draft)
            matches = w.verify(self.batch, report, draft, self.source, opinions=[("2", peer)])
            self.assertEqual([w.ticket(m) for m in matches["ready"]],['de/boat'])
            report["items"][0]["value"] = 'Fahrrad'
            changed = w.verify(self.batch, report, {'de/boat':'Fahrrad'}, self.source, opinions=[("2", peer)])
            self.assertFalse(changed["ready"])
            self.assertEqual(changed["deferred"]["de/boat"], "source_changed")
            report["items"][0]["url"] = 'invalid'
            with self.assertRaises(ValueError):
                w.validate(self.batch, report)
            with self.assertRaises(ValueError):
                w.approve(self.batch,matches,{'de/boat':'Fahrrad'},root)
            dest = w.approve(self.batch,matches,{'de/boat':'Boot'},root)
            self.assertEqual(w.approve(self.batch,matches,{'de/boat':'Boot'},root),dest)
            self.assertEqual(w.local_matches("de","boot",root)[0]["terms"]["ru"],"лодка")
            self.assertEqual(w.local_matches("en","boat",root)[0]["terms"]["de"],"Boot")
            self.assertEqual(w.local_matches("ru","кошка",root),[])
            errors = []
            broken = dest.with_name("WB-2026-12-21-1.json")
            broken.write_bytes(b'{"reviewed":[')
            self.assertEqual([row["value"] for row in w.reviewed(root, errors.append)], ["Boot"])
            self.assertEqual(len(errors), 1)
            self.assertEqual(w.local_matches("de", "boot", root)[0]["terms"]["ru"], "лодка")
            for raw in (b'{"a":1,"a":2}', b'x'*(w.MAX_BYTES+1), b'['*24 + b']'*24):
                (root/"input.json").write_bytes(raw)
                with self.assertRaises(ValueError):
                    w.read(root/"input.json")

    def test_independent_review_required_per_word(self):
        draft = {"de/boat":"Boot", "de/cat":"Katze"}
        report = w.collect(self.batch, self.source)
        peer = w.review(self.batch, "2", draft)
        other = w.review(self.batch, "3", {"de/boat":"Boot"})
        wrong = w.review(self.batch, "2", {"de/boat":"Schiff"})
        def check(opinion):
            return w.verify(self.batch, report, draft, self.source, opinions=[("2", opinion)])
        first = w.verify(self.batch, report, draft, self.source)
        self.assertFalse(first["ready"])
        self.assertEqual(first["deferred"]["de/boat"], "needs_review")
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            w.approve(self.batch, first, {"de/boat":"Boot"}, Path(tmp))
        self.assertEqual(check(peer)["ready"][0]["reviewers"], ["2", "local"])
        self.assertEqual(check(wrong)["deferred"]["de/boat"], "disagreement")
        self.assertEqual(check(w.review(self.batch, "2", {}))["deferred"]["de/boat"], "needs_review")
        self.assertEqual(check(peer)["deferred"]["de/cat"], "disagreement")
        self.assertEqual(check(peer)["checks"]["2"]["different"], 1)
        self.assertIn("missing_source", check(peer)["deferred"].values())
        peers = w.verify(self.batch, report, fetch=self.source, opinions=[("2", peer), ("3", other)])
        self.assertEqual(peers["ready"][0]["reviewers"], ["2", "3"])
        self.assertEqual(len(peers["ready"]), 1)
        split = w.verify(self.batch, report, draft, self.source, opinions=[("2", wrong), ("3", other)])
        self.assertEqual(split["deferred"]["de/boat"], "disagreement")
        self.assertFalse(split["ready"])
        for bad in (dict(peer, reviewer="1"), dict(peer,assignment="stale"), dict(peer,other="x"), None):
            with self.assertRaises(ValueError):
                check(bad)
        for invalid in [[("2", peer), ("2", peer)], [("2", peer), ("3", peer)]]:
            with self.assertRaises(ValueError):
                w.verify(self.batch, report, fetch=lambda _: self.fail("unexpected request"), opinions=invalid)
        for number in ("1", "4"):
            with self.assertRaises(ValueError):
                w.review(self.batch, number, draft)
        for invalid in ({"de/boat":"https://example.com"}, {"fr/unknown":"mot"}, {"de/boat":[]}):
            with self.assertRaises(ValueError):
                w.review(self.batch, "2", invalid)

    def test_private_exchange_and_idempotent_import(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sender, shared, owner = base/"sender", base/"shared", base/"owner"
            self.assertIsNone(w.exchange(sender))
            shared.mkdir()
            report = w.work(self.batch, sender, self.source)
            w.save_result(sender/"exchange.json",w.encode(str(shared)))
            source = w.exchange(sender) / w.filename(self.batch)
            w.write_once(source,report)
            with ThreadPoolExecutor(max_workers=4) as pool:
                paths = list(pool.map(lambda _:w.receive(self.batch,owner,source), range(4)))
            self.assertEqual(len(set(paths)),1)
            with self.assertRaises(ValueError):
                w.receive(self.plan["2"],owner,source)
            mutated = {**report, "items":[None]*len(report["items"])}
            w.save_result(source, w.encode(mutated))
            with self.assertRaises(ValueError):
                w.receive(self.batch,owner,source)
            self.assertEqual(w.read(paths[0]),report)

    def test_existing_expanded_french_meaning(self):
        class Reader:
            def lookup(self,lang,word):
                return [{"conceptId":"ball","terms":{"fr":"balle ou ballon"}}], False
        with tempfile.TemporaryDirectory() as tmp:
            task = dict(next(t for t in self.batch["tasks"] if t["id"]=="ball"),value="balle")
            comparison = {"assignment": w.sha(w.encode(self.batch)),
                          "ready": [dict(task, reviewers=["local", "2"])]}
            with self.assertRaisesRegex(ValueError, "Existing or unresolved"):
                w.approve(self.batch,comparison,{'fr/ball':'balle'},Path(tmp),Reader())

    def test_names_scoped_to_author_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            path=folder/"wordbricks.names.json"
            path.write_bytes(w.encode({"Шнырь":{"fr":"Furet"},"Пазузу":{}}))
            target=project.connect(folder,'ru',['en','fr'])
            config=project.read_config(folder)
            arb=folder/"hero_ru.arb"
            arb.write_bytes(w.encode({"name_actor":"Шнырь","joke":"Шнырь","line":"Шнырь тут!"}))
            self.assertEqual(project.translated(arb,config,'fr'),
                             {"name_actor":"Furet","joke":"Шнырь","line":"Шнырь тут!"})
            client=Languages(target,folder/"cache")
            self.assertEqual(client.name("Шнырь"),"Шнырь")
            for code, name in (("en","Shnyr"),("fr","Furet")):
                self.assertTrue(client.select(code,lambda f:(project.CATALOG/f).read_bytes()))
                self.assertEqual(client.name("Шнырь"),name)
                self.assertEqual(client.name("Пазузу"),"Pazuzu")
                self.assertEqual(client.name("Другой"),"Другой")
                self.assertEqual(client.text("Шнырь"),"Шнырь")
            self.assertFalse(client.select("zh"))
            self.assertEqual(client.name("Шнырь"),"Шнырь")
            before=target.read_bytes()
            path.write_text('{"bad":{"en":"<script>"}}')
            with self.assertRaises(ValueError):
                project.connect(folder,'ru',['en'])
            self.assertEqual(before,target.read_bytes())
