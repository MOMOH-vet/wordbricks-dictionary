import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

import pool
import pool_link
import reviewer
import weekly
from tools.coordinator import pair
from wordbricks import encode


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = weekly.Dictionary()
        cls.q = pool.Queue(cls.book, weekly.START)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for item in (patch("instance.home",return_value=self.root),
                     patch("weekly.monday",return_value=weekly.START),
                     patch("reviewer.installed",return_value=self.root/"codex")):
            item.start()
            self.addCleanup(item.stop)
        self.batch = self.q.packets["1-de-0"]

    def test_cli_data_and_recovery(self):
        answers = ["Boot", None, None, None]
        def fake(args, **kw):
            self.assertEqual(args[1], "exec")
            for option in ("--sandbox","read-only","--ephemeral","--ignore-user-config","--output-schema",
                           "features.multi_agent=false","features.view_image=false","features.goals=false"):
                self.assertIn(option,args)
            self.assertFalse(kw.get("shell"))
            self.assertNotIn("OPENAI_API_KEY",kw["env"])
            self.assertNotIn(b"lease-secret",kw["input"])
            self.assertNotIn(b"Boot",kw["input"])
            self.assertIn(b"boat",kw["input"])
            self.assertLess(kw["timeout"],pool.REVIEW_TTL)
            self.assertEqual(len(list(Path(kw["cwd"]).iterdir())),1)
            Path(args[args.index("--output-last-message")+1]).write_bytes(encode(dict(answers=answers)))
        with patch.dict(os.environ, {"OPENAI_API_KEY":"test"}), patch("subprocess.run",side_effect=fake) as run:
            self.assertEqual(reviewer.Reviewer()(self.batch,"lease-secret"),answers)
            with self.assertRaises(ValueError):
                reviewer.Reviewer()(self.batch,"other-lease")
            run.assert_called_once()

    def test_limits_and_failed_model(self):
        worker = reviewer.Reviewer()
        with patch("reviewer.translate",side_effect=subprocess.TimeoutExpired(["codex"],180)) as model:
            with self.assertRaises(ValueError):
                worker(self.batch,"lease")
            self.assertTrue(worker.failed)
            self.assertFalse(worker.available(self.q.week))
            with self.assertRaises(ValueError):
                reviewer.Reviewer()(self.batch,"lease")
            model.assert_called_once()
        with patch.object(reviewer,"LIMIT",1):
            self.assertFalse(reviewer.Reviewer().available(self.q.week))

    def test_invalid_or_partial_output(self):
        for value in ({"answers":[]},{"answers":["x"]*4,"cmd":"bad"},{"answers":["http://bad"]*4}):
            def fake(args, **kwargs):
                Path(args[args.index("--output-last-message")+1]).write_bytes(encode(value))
            with patch("subprocess.run",side_effect=fake), self.assertRaises(ValueError):
                reviewer.translate(self.root/"codex",self.batch)

    def test_invitation_and_explicit_opt_in(self):
        program = weekly.schedule(self.root)
        pair(self.q,self.root,18460,False)
        other = self.root/"other"
        pair(self.q,other,18460,True)
        worker = Mock()
        worker.available.return_value = True
        calls = []
        def send(port,secret,msg):
            calls.append(msg["op"])
            return {"idle":True}
        with patch("pool_link.post",side_effect=send), patch("weekly.Dictionary",return_value=self.book):
            for folder,callback,expected in [(self.root,worker,["claim"]),(other,None,["claim"]),
                                             (other,worker,["claim_review","claim"])]:
                calls.clear()
                self.assertEqual(pool_link.tick(folder,lambda:False,lambda:None,program,review=callback),pool.IDLE)
                self.assertEqual(calls,expected)
            worker.assert_not_called()
        with self.assertRaises(ValueError):
            pair(self.q,self.root,18460,True)
