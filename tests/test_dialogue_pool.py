"""The dialogue stream uses the existing participant consent and receipt model."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock
import json

import cloud
import cloud_stream
import dialogue_pool as dialogue
import pool
import reviewer
import weekly
from wordbricks import encode, sha


class DialogueTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.q = dialogue.Dialogue()
        self.packet = self.q.packets["ru0"]
        self.offer = dict(packet="ru0", lease="a"*32, assignment=sha(encode(self.packet)))
        self.batch = dict(week=weekly.START.isoformat(), plan=dialogue.PLAN, tasks=self.packet["tasks"])

    def test_known_lines_only_and_no_approved_set_overlap(self):
        approved = json.loads((dialogue.CATALOG.parent.parent/"connect/expressions.json").read_bytes())
        self.assertEqual(len(self.q.sources), 24)
        self.assertTrue({r["en"] for r in self.q.sources.values()}.isdisjoint(r[1] for r in approved))
        path = self.root/"dialogue-v1.json"
        path.write_bytes(dialogue.CATALOG.read_bytes()+b" ")
        with patch.object(dialogue,"CATALOG",path), self.assertRaises(ValueError):
            dialogue.Dialogue()
        tasks = self.batch["tasks"]
        for invalid in ([dict(tasks[0],sense="project text")], tasks*2, [dict(tasks[0],extra="untrusted")]):
            with self.assertRaises(ValueError):
                reviewer.approved_tasks(dict(self.batch,tasks=invalid))
        with self.assertRaises(ValueError):
            reviewer.approved_tasks(dict(self.batch,plan=cloud_stream.BANK, tasks=[dict(tasks[0],ru="")]))
        with self.assertRaises(ValueError):
            self.q.validate(self.packet,dict(assignment=self.offer["assignment"],items=["Other."]*4))

    def test_blind_cli_and_answer_rules(self):
        answers = ["Скоро вернусь.", None, "Слишком поздно!", "Есть идея!"]
        with patch.object(reviewer,"_arguments",return_value=["fixture"]), \
                patch.object(reviewer.subprocess,"run") as run, \
                patch.object(reviewer,"_reply",return_value={"answers":answers}):
            self.assertEqual(reviewer.translate(Mock(),self.batch),answers)
        prompt = run.call_args.kwargs["input"].decode()
        self.assertNotIn("dictionary form",prompt)
        self.assertNotIn("Я вернусь.",prompt)
        self.assertNotIn("ru0",prompt)
        self.assertIn("I'll be back.",prompt)
        self.assertEqual(set(json.loads(prompt.splitlines()[-1])[0]),{"sense","en","lang"})
        for item in ["Bad\nline","A"*65, "<p>Hey", "file:///secret","",False]:
            with self.assertRaises(ValueError):
                self.q.check_answers(self.packet,[item]*4)

    def test_pause_recovery_and_no_word_dependency(self):
        directory = self.root/"expressions"/self.q.week/"fixture"
        messages = []
        def send(msg):
            messages.append(msg)
            if msg["op"] == "claim":
                return self.offer
            if len(messages)==2:
                raise ConnectionError("lost reply")
            return dict(receipt=sha(encode(msg)))
        def work(paused=False):
            return cloud_stream.process(self.q,directory,send,lambda:paused,None,True,100,20)
        with patch.object(weekly,"wikidata",side_effect=AssertionError):
            self.assertFalse(work(True))
            self.assertFalse(messages)
            with self.assertRaises(ConnectionError):
                work()
            self.assertIsInstance(work(),pool.Accepted)
        self.assertEqual([m["op"] for m in messages],["claim","send","send"])
        self.assertEqual(messages[1],messages[2])
        self.assertFalse(list(directory.glob("*.pending.json")))

    def test_compatible_route_alternates_and_keeps_receipts_separate(self):
        routes = []
        def post(msg, _):
            if msg["op"] == "route":
                routes.append(msg)
                return {"page":dialogue.PAGE} if msg.get("dialogue")==dialogue.PLAN else {"idle":True}
            if msg["op"] == "claim":
                return self.offer
            self.assertEqual(msg["op"],"send")
            return dict(receipt=sha(encode(msg)))
        def tick():
            return cloud.tick(self.root,lambda:False,None,review=None,scope=None)
        with patch.object(cloud,"device",return_value="fixture"), patch.object(weekly,"Dictionary"), \
                patch.object(cloud,"post",side_effect=post):
            self.assertIn("Выражения",tick())
            self.assertIn("ждём",tick())
            self.assertNotIn("dialogue",routes[1])
            self.assertFalse(routes[0]["review"])
        with patch.object(cloud,"device",return_value="fixture"), patch.object(weekly,"Dictionary"), \
                patch.object(cloud,"post",side_effect=[cloud.UnsupportedRequest(),{"idle":True}]) as legacy:
            self.assertIn("ждём",tick())
            self.assertNotIn("dialogue",legacy.call_args.args[0])
        self.assertFalse(cloud_stream.receipt_summary(self.root,weekly.monday())["totals"])
        report = cloud_stream.receipt_summary(self.root,weekly.monday(),expressions=True)
        self.assertEqual(report["totals"]["collection"]["positions"],4)
