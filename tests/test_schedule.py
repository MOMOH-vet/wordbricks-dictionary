import json
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import weekly as w
from pool import Queue


class ScheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = w.Dictionary()
        cls.initial = w.read(w.SCHEDULE, w.SCHEDULE_SIZE)
        cls.legacy = dict(cls.initial, stages=cls.initial["stages"][:1])
        cls.week2 = w.START + timedelta(days=7)
        cls.week3 = cls.week2 + timedelta(days=7)
        cls.update = dict(cls.legacy, stages=cls.legacy["stages"] + [
            {"from": cls.week2.isoformat(), "limits": {"it": 4, "es": 4, "de": 16, "fr": 8}},
            {"from": cls.week3.isoformat(), "limits": {"fr": 8, "de": 24}},
        ])

    def test_previous_assignment_digests_unchanged(self):
        plan = w.plan(self.book, w.START, program=w.stages(self.update))
        self.assertEqual(plan, w.plan(self.book, w.START))
        for slot, prefix in [("1", "ffabfff5dcb9ed7b2cb104adf1e51686"), ("2", "4915d060b4dbf8965c09bf8909c458ba")]:
            self.assertTrue(w.sha(w.encode(plan[slot])).startswith(prefix))

    def test_new_targets_and_continuation_have_no_repeats(self):
        program = w.stages(self.update)
        seen = set()
        for week in (w.START, self.week2, self.week3):
            queue = Queue(self.book, week, program=program)
            names = [w.ticket(task) for b in queue.packets.values() for task in b["tasks"]]
            self.assertEqual(len(names), 32)
            self.assertEqual(len(set(names)), len(names))
            self.assertFalse(seen.intersection(names))
            seen.update(names)
            if week == self.week2:
                self.assertEqual(set(queue.languages), {"de","fr","it","es"})
                self.assertEqual(sum(s.startswith("es/") for s in names), 4)
                self.assertEqual(sum(s.startswith("it/") for s in names), 4)
                with patch("weekly.get_json", return_value={"success": 1, "entities": {}}) as get:
                    w.collect(queue.original["1"])
                    languages = parse_qs(urlsplit(get.call_args.args[0]).query)["languages"][0]
                    self.assertEqual(set(languages.split("|")), {"ru","en","de","fr","es","it"})
            else:
                self.assertEqual(set(queue.languages), {"de","fr"})
        self.assertIn("21.12.2026", w.headings(program, w.START))

    def test_cache_rejects_rewrites_and_disabled_desktop_makes_no_request(self):
        with tempfile.TemporaryDirectory() as tmp, patch("weekly.read", wraps=w.read) as read:
            root = Path(tmp)
            read.side_effect = lambda path, *args: self.legacy if path == w.SCHEDULE else json.loads(path.read_bytes())
            with patch("weekly.get_json", return_value=self.update) as get:
                self.assertEqual(w.tick(root), "")
                get.assert_not_called()
                result = w.schedule(root, refresh=True)
                get.assert_called_once_with(w.SCHEDULE_URL, w.SCHEDULE_SIZE)
            self.assertEqual(result, w.schedule(root))
            for bad in [self.legacy, dict(self.update, stages=self.update["stages"][:-1] +
                        [{"from": self.week3.isoformat(), "limits": {"es": 1}}])]:
                with patch("weekly.get_json", return_value=bad), self.assertRaises(ValueError):
                    w.schedule(root, refresh=True)
                self.assertEqual(w.schedule(root), result)

    def test_rejects_invalid_update(self):
        for limits in ({"de":33}, {"fr":True}, {"fr":0}, {"de":31, "es":2}, {"en":1}, {"../fr":1},
                       {"fr|ru":2}, {"fr":"exec"}, {"fr":-1}, {c*2:1 for c in "abcdefghi"}):
            bad = dict(self.legacy, stages=[{"from":w.START.isoformat(), "limits":limits}])
            with self.assertRaises(ValueError):
                w.stages(bad)
        for doc in (dict(self.initial, dataset="abc"), dict(self.initial, schema=True),
                    dict(self.initial, url="https://example.org"), dict(self.initial, stages=[]),
                    dict(self.initial, stages=self.legacy["stages"]*2),
                    dict(self.initial, stages=[{"from":"2026-12-15","limits":{}}])):
            with self.assertRaises(ValueError):
                w.stages(doc)
