from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch, Mock

import cloud
import weekly
from wordbricks import encode, sha


class Cloud(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = weekly.Dictionary()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for p in (patch("instance.home", return_value=self.root/"profile"),
                  patch("weekly.monday", side_effect=lambda day=None: day or weekly.START)):
            p.start()
            self.addCleanup(p.stop)

    def test_disjoint_cloud_catalog(self):
        weeks = cloud.plans(self.book)
        self.assertEqual(len(weeks), cloud.WEEKS)
        for spec in weeks.values():
            self.assertEqual(sum(size for digest, size in spec["packets"].values()),
                             sum(cloud.PROGRAM[0][1].values()))

    def test_explicit_opt_in_and_recovery(self):
        q = cloud.queue(self.book, weekly.START)
        entries = {}
        def reply(msg, installation):
            self.assertEqual(installation, cloud.device())
            return q.transact(entries, installation, q.languages, msg, 10)
        with patch("cloud.post",side_effect=reply) as send, patch("weekly.wikidata",return_value={}):
            self.assertEqual(weekly.tick(self.root),"")
            self.assertFalse((self.root/"profile").exists())
            weekly.write_once(self.root/"slot.json",weekly.CLOUD)
            scope = weekly.resume_scope(self.root)
            weekly.tick(self.root, paused=lambda:True, scope=scope)
            weekly.tick(self.root, scope="other")
            send.assert_not_called()
            result = weekly.tick(self.root,scope=scope)
            self.assertEqual(result.seconds,cloud.PERIOD)
            self.assertIn("сдано 1",result)
            msg = send.call_args.args[0]
            receipt, = self.root.glob("cloud/*/*/receipts/*.json")
            self.assertEqual(weekly.read(receipt)["receipt"],sha(encode(msg)))
            self.assertNotIn(cloud.device(),receipt.read_text())
            self.assertEqual(weekly.resume_scope(self.root),scope)

    def test_wire_does_not_send_device_key(self):
        installation = cloud.device()
        q = cloud.queue(self.book, weekly.START)
        with patch("cloud.http.client.HTTPSConnection") as https:
            conn = https.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.getheader.return_value = "identity"
            response.read.return_value = b'{"result":{"idle":true}}'
            self.assertEqual(cloud.post(q.request("claim"),installation),{"idle":True})
            body = conn.request.call_args.kwargs["body"]
            self.assertNotIn(installation.encode(),body)
            self.assertEqual(set(json.loads(body)["data"]),{"action","device","stamp","message"})
            conn.close.assert_called_once()

    def test_regional_retry_replays_exact_bytes_and_respects_denials(self):
        msg = cloud.queue(self.book,weekly.START).request("claim")
        for status in (503, 403, 429):
            first, second = Mock(), Mock()
            first.getresponse.return_value.status = status
            reply = second.getresponse.return_value
            reply.status = 200
            reply.getheader.return_value = "identity"
            reply.read.return_value = b'{"result":{"idle":true}}'
            with patch("cloud.http.client.HTTPSConnection",side_effect=[first,second]) as connect:
                if status == 503:
                    self.assertEqual(cloud.post(msg,cloud.device()),{"idle":True})
                    self.assertEqual([a.args[0] for a in connect.call_args_list],[cloud.HOST,cloud.SECONDARY])
                    self.assertEqual(first.request.call_args, second.request.call_args)
                else:
                    with self.assertRaises(ValueError):
                        cloud.post(msg,cloud.device())
                    second.request.assert_not_called()
                first.close.assert_called_once()
