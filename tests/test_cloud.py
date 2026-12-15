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

    def test_effort_grouping_partial_lease_and_delivery_across_downgrade(self):
        import cloud_stream
        q=cloud_stream.Page("b003")
        weekly.write_once(self.root/"slot.json",weekly.CLOUD)
        scope=weekly.resume_scope(self.root)
        posted=[]
        def send(msg,installation):
            posted.append(msg)
            if msg["op"]=="route":
                return {"page":q.week}
            if msg["op"]=="claim_batch":
                self.assertEqual(msg,q.request("claim_batch",stream=q.stream,turbo=False,effort=100,count=20))
                return dict(offers=[dict(packet="p"+str(i),lease="%032x"%i,assignment=q.spec[i])
                                    for i in range(19)])
            self.assertEqual(msg["op"],"send_batch")
            if len(posted)==3:
                raise ConnectionError("lost receipt")
            return dict(receipt=sha(encode(msg)))
        with patch("cloud.post",side_effect=send),patch("weekly.wikidata",return_value={}) as wiki:
            with self.assertRaises(ConnectionError):
                weekly.tick(self.root,scope=scope,effort=100)
            with patch("weekly.monday",return_value=weekly.START+cloud.timedelta(weeks=1)):
                result=weekly.tick(self.root,scope=scope,effort=1)
            self.assertEqual([len(item.args[0]) for item in wiki.call_args_list],[32,32,12])
            self.assertEqual(len(posted),4)
            self.assertEqual(posted[2],posted[3])
            self.assertEqual(result.collected,19)
            self.assertEqual(len(list(self.root.rglob("send-*.json"))),19)
            self.assertFalse(list(self.root.rglob("*.pending")))

    def test_batch_limits_pinning_and_pause(self):
        import cloud_stream
        q=cloud_stream.Page("b001")
        weekly.write_once(self.root/"slot.json",weekly.CLOUD)
        with patch("cloud.post") as net:
            for effort,count in [(0,1),(True,1),(5,5),(10,11),(100,21),(100,0),(1,False)]:
                with self.assertRaises(ValueError):
                    weekly.tick(self.root,effort=effort,count=count)
            net.assert_not_called()
        offers=[dict(packet="p"+str(i),lease="%032x"%i,assignment=q.spec[i]) for i in range(3)]
        with patch("weekly.wikidata") as wiki:
            for invalid in [offers,[],[offers[0]]*2,[dict(offers[0],assignment=q.spec[1])],
                            [offers[0],dict(offers[1],lease=offers[0]["lease"])]]:
                with self.assertRaises(ValueError):
                    cloud_stream.collect_batch(q,self.root,lambda msg:dict(offers=invalid),lambda:False,True,2,2)
            self.assertFalse(cloud_stream.collect_parts(q,offers,lambda:True))
            wiki.assert_not_called()

    def test_long_reports_split_on_whole_packets_only_and_retry_remaining(self):
        import cloud_stream,pool
        q=cloud_stream.Page("b001")
        parts=[dict(packet=f"p{i}",lease="%032x"%i,report=dict(assignment=q.spec[i],
                    items=[dict(qid="Q1",revision=1,value="Ж"*64)]*4)) for i in range(20)]
        pending=self.root/"collection.pending"
        weekly.write_once(pending,q.request("send_batch",parts=parts))
        sent=[]
        def call(msg):
            self.assertLess(len(encode(msg)),7801)
            self.assertEqual(msg["op"],"send_batch")
            if len(sent)==1:
                sent.append(msg)
                return {"receipt":"tampered"}
            sent.append(msg)
            return {"receipt":sha(encode(msg))}
        with self.assertRaises(ValueError):
            cloud_stream.process(q,self.root,call,lambda:False,None,False)
        self.assertTrue(pending.is_file())
        self.assertIsInstance(cloud_stream.process(q,self.root,call,lambda:False,None,False),pool.Accepted)
        self.assertFalse(pending.exists())
        self.assertEqual(sent[1],sent[2])
        self.assertEqual([p for msg in sent[:1]+sent[2:] for p in msg["parts"]],parts)
        weekly.write_once(pending,q.request("send_batch",parts=parts))
        expired=Mock(side_effect=pool.Conflict("expired"))
        self.assertIn("истёк",cloud_stream.process(q,self.root,expired,lambda:False,None,False))
        self.assertEqual(weekly.read(next(self.root.glob("*.late.json")))["parts"],parts)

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
            if msg["op"]=="route":
                self.assertFalse(msg["review"])
                return {"page":q.week}
            if msg["op"]=="claim":
                self.assertFalse(msg["turbo"])
                self.assertEqual(len(msg["stream"]),64)
                msg=q.request("claim")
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

    def test_group_only_accepts_local_tasks_and_retries_without_restarting_agent(self):
        import cloud_stream
        import pool
        q = cloud_stream.queue(self.book,weekly.START)
        pending = self.root / "reviews"
        offers = [dict(packet=k,assignment=sha(encode(v)),lease="%032x"%i)
                  for i,(k,v) in enumerate(list(q.packets.items())[:8])]
        worker = Mock(cancelled=False,return_value=[None]*32)
        for invalid in ([], offers[:1]*2, offers+[offers[1]], [dict(offers[0],assignment="0"*64)],
                        [dict(offers[0],packet="../other")], [dict(offers[0],command="extra")]):
            with self.assertRaises(ValueError):
                cloud_stream.group(q,pending,lambda msg:dict(offers=invalid),lambda:False,worker,True)
        worker.assert_not_called()
        sent = []
        def call(message):
            if message["op"]=="claim_group":
                return dict(offers=offers)
            sent.append(message)
            if len(sent)==1:
                raise ConnectionError()
            return dict(receipt=sha(encode(message)))
        with self.assertRaises(ConnectionError):
            cloud_stream.group(q,pending,call,lambda:False,worker,True)
        self.assertTrue((pending/"group.pending").exists())
        self.assertIsInstance(cloud_stream.group(q,pending,call,lambda:False,worker,True),pool.Accepted)
        worker.assert_called_once()
        self.assertEqual(set(worker.call_args.args[0]),{"tasks","week","plan"})
        self.assertEqual(sent[0],sent[1])
        self.assertFalse((pending/"group.pending").exists())
        self.assertEqual(len(list((self.root/"receipts").glob("*.json"))),8)

    def test_dictionary_only_accepts_known_origins_and_no_redirects(self):
        import wordbricks
        with patch("urllib.request.build_opener") as build:
            for url in ("file:///motd", "https://invalid.example/data", "http://127.0.0.1/"):
                with self.assertRaises(ValueError):
                    wordbricks.download(url,100)
            build.assert_not_called()
        self.assertIsNone(wordbricks._NoRedirect().redirect_request(None,None,302,None,None,"https://invalid.example/"))

    def test_router_rejects_unrecognized_addresses_before_any_lookup(self):
        weekly.write_once(self.root/"slot.json",weekly.CLOUD)
        scope=weekly.resume_scope(self.root)
        with patch("weekly.wikidata") as lookup, patch("cloud.post") as server:
            for answer in ({"page":"../file"},{"page":"b400"},{"page":weekly.START.isoformat(),"url":"x"},
                           {"page":"2099-01-01"},{"page":"2026-12-15"},{"page":False},{"page":[]},{}):
                server.return_value=answer
                with self.assertRaises(ValueError):
                    weekly.tick(self.root,scope=scope)
            self.assertEqual(server.call_count,8)
            lookup.assert_not_called()

    def test_bank_and_first_eight_weeks_disjoint(self):
        import cloud_stream as stream
        from datetime import timedelta
        words=stream.words()
        self.assertEqual(len(words),len(set(words)))
        self.assertEqual(len(words),80000)
        previous=set()
        for i in range(cloud.WEEKS):
            q=stream.queue(self.book,weekly.START+timedelta(weeks=i))
            for k,p in q.packets.items():
                if k in q.excluded:
                    continue
                for t in p["tasks"]:
                    key=weekly.ticket(t)
                    self.assertNotIn(key,previous)
                    previous.add(key)
        for i in range(stream.PAGE_COUNT):
            page=stream.Page(f"b{i:03}",words)
            self.assertEqual(len(page.packets),50)
            self.assertEqual(len(page.spec),50)
            self.assertEqual([t["en"] for p in page.packets.values() for t in p["tasks"]],
                             words[i*200:(i+1)*200])
        self.assertFalse({"ru/discover-"+w for w in words}.intersection(previous))

    def test_crash_between_send_and_receipt_preserves_page_and_privacy(self):
        import cloud_stream
        q=cloud_stream.Page("b003")
        msg=q.request("claim")
        calls=[]
        rows={}
        def server(message,installation):
            op=message["op"]
            calls.append(op)
            if op=="route":
                return {"page":q.week}
            if op=="claim":
                self.assertTrue(message["turbo"])
                self.assertEqual(message["stream"],q.stream)
                message=msg
            result=q.transact(rows,installation,q.languages,message,10)
            if calls==["route","claim","send"]:
                raise ConnectionError()
            return result
        weekly.write_once(self.root/"slot.json",weekly.CLOUD)
        scope=weekly.resume_scope(self.root)
        with patch("cloud.post",side_effect=server), patch("weekly.wikidata",return_value={}) as wiki:
            with self.assertRaises(ConnectionError):
                weekly.tick(self.root,scope=scope,turbo=True)
            with patch("weekly.monday",return_value=weekly.START+cloud.timedelta(weeks=1)):
                result=weekly.tick(self.root,scope=scope,turbo=True)
            self.assertLess(result.seconds,cloud.PERIOD)
            self.assertEqual(calls,["route","claim","send","send"])
            wiki.assert_called_once()
            self.assertEqual(len(rows),1)
            self.assertFalse(list(self.root.rglob("*.pending.json")))
            self.assertEqual(len(list(self.root.rglob("send-p0.json"))),1)

    def test_old_and_new_directions_need_classification(self):
        import cloud_stream
        q=cloud_stream.Page("b000")
        batch=q.original["s0"]
        task=batch["tasks"][0]
        data={"Q1":{"id":"Q1","lastrevid":1,"labels":{
            "en":{"language":"en","value":task["en"]},
            "ru":{"language":"ru","value":"Тест"}}}}
        packet=weekly.collect(batch, lambda _:data)
        value={weekly.ticket(task):"Тест"}
        comparison=weekly.compare(batch,packet,{"a":value,"b":value},lambda _:data)
        self.assertEqual(len(comparison["ready"]),1)
        with self.assertRaisesRegex(ValueError,"classification"):
            weekly.approve(batch,comparison,value,self.root)
