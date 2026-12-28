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

    def test_no_presence_without_enabled_cloud_and_matching_scope(self):
        with patch("cloud.post",return_value={"ok":True}) as post:
            self.assertFalse(cloud.pulse(self.root,"inactive","waiting"))
            weekly.write_once(self.root/"slot.json",weekly.CLOUD)
            self.assertFalse(cloud.pulse(self.root,"inactive","waiting"))
            self.assertFalse((self.root/"profile"/"contributor.json").exists())
            with self.assertRaises(ValueError):
                cloud.pulse(self.root,"inactive","arbitrary text")
            scope=weekly.resume_scope(self.root)
            self.assertFalse(cloud.pulse(self.root,"changed","waiting"))
            post.assert_not_called()
            self.assertTrue(cloud.pulse(self.root,scope,"reviewing"))
            msg=post.call_args.args[0]
            self.assertEqual(set(msg),{"op","week","plan","stage"})
            self.assertEqual(msg["op"],"pulse")

    def test_recovery_flag_outside_immutable_receipt(self):
        msg={"op":"send_group","week":"b002","parts":[]}
        with patch("cloud.exchange",return_value={}) as send:
            cloud.post(msg,cloud.device())
            data=json.loads(send.call_args.args[1])["data"]
            self.assertEqual(data["message"],msg)
            self.assertIs(data["recover"],True)

    def test_rejects_ambiguous_http_response_before_consuming_any_bytes(self):
        from email.message import Message
        for lengths, transfer in ((["1", "2"], None), (["3", "3"], None), (["12,12"], None),
                                  (["24"], "chunked"), (["-1"], None), ([], "gzip")):
            with self.subTest(lengths=lengths,transfer=transfer), patch("cloud.http.client.HTTPSConnection") as https:
                reply = https.return_value.getresponse.return_value
                reply.status = 200
                reply.getheader.return_value = "identity"
                reply.headers = Message()
                for length in lengths:
                    reply.headers["Content-Length"] = length
                if transfer:
                    reply.headers["Transfer-Encoding"] = transfer
                reply.read.return_value = b'{"result":{"idle":true}}'
                with self.assertRaises(ValueError):
                    cloud.exchange(cloud.HOST, b"{}", None)
                reply.read.assert_not_called()
                https.return_value.close.assert_called_once()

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
            reply.headers = {}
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
        worker = Mock(cancelled=False)
        worker.review_group.return_value = (list(range(8)),[None]*32)
        for invalid in ([], offers[:1]*2, offers+[offers[1]], [dict(offers[0],assignment="0"*64)],
                        [dict(offers[0],packet="../other")], [dict(offers[0],command="extra")]):
            with self.assertRaises(ValueError):
                cloud_stream.group(q,pending,lambda msg:dict(offers=invalid),lambda:False,worker,True)
        worker.review_group.assert_not_called()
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
        worker.review_group.assert_called_once_with(q.week,q.plan,[q.packets[o["packet"]]["tasks"] for o in offers])
        self.assertEqual(sent[0],sent[1])
        self.assertFalse((pending/"group.pending").exists())
        self.assertEqual(len(list((self.root/"receipts").glob("*.json"))),8)

    def review_fixture(self):
        import reviewer, cloud_stream
        weekly.write_once(self.root/"slot.json",weekly.CLOUD)
        scope = weekly.resume_scope(self.root)
        agent = reviewer.Agent(reviewer.CODEX,self.root/"fixture")
        agent.binary.write_bytes(b"no executable")
        installed = patch.object(reviewer,"installed",return_value=agent)
        installed.start()
        self.addCleanup(installed.stop)
        worker = reviewer.Reviewer(agent)
        worker.turbo = True
        q = cloud_stream.Page("b002")
        offers = [dict(packet=f"p{i}",assignment=q.spec[i],lease="%032x"%i) for i in (4,0,6,2,7,1,5,3)]
        return q,offers,worker,scope

    def test_invalid_word_keeps_other_leases_and_does_not_repeat_cli(self):
        import cloud_stream, reviewer
        q, offers, worker, _ = self.review_fixture()
        values = [chr(ord("А")+i) for i in range(32)]
        values[7] = "«Футурама»"
        sent = []
        def call(message):
            if message["op"] == "claim_group":
                return dict(offers=offers)
            sent.append(message)
            if len(sent) == 1:
                raise ConnectionError("lost receipt")
            return {"receipt":sha(encode(message))}
        def fake(args, **kw):
            Path(args[args.index("--output-last-message")+1]).write_bytes(encode({"answers":values}))
        with patch("reviewer.subprocess.run", side_effect=fake) as cli:
            pending = self.root/"reviews"
            with self.assertRaises(ConnectionError):
                cloud_stream.group(q, pending, call, lambda:False, worker, True)
            self.assertNotIn("Футурама", (pending/"group.pending").read_text())
            result = cloud_stream.group(q, pending, call, lambda:False, worker, True)
            self.assertTrue(result.skip_review)
            self.assertEqual(sent[0], sent[1])
            self.assertEqual(sent[0]["parts"], [
                dict(packet=offer["packet"], lease=offer["lease"], report=values[i*4:i*4+4])
                for i,offer in enumerate(offers) if i != 1])
            self.assertEqual(len(list((self.root/"receipts").glob("send_review-*.json"))), 7)
            self.assertFalse(worker.failed)
            self.assertEqual((worker.attempts,worker.positions), (1,32))
            with self.assertRaises(reviewer.RepeatReview):
                reviewer.Reviewer(worker.agent).review_group(worker.week, q.plan,
                    [q.packets[offers[1]["packet"]]["tasks"]])
            cli.assert_called_once()

    def test_last_two_packets_fill_4000_and_receipt_survives_reopen_at_limit(self):
        import reviewer, cloud_stream, pool
        q,offers,worker,scope = self.review_fixture()
        pending = self.root/"reviews"
        worker.effort = 100
        prior = dict(week=worker.week,day=worker.day,used=["%064x"%i for i in range(130)],today=130,items=[])
        weekly.write_once(worker.path,prior)
        weekly.write_once(worker.counter,dict(budget=sha(encode(prior)),positions=3992))
        self.assertTrue(worker.available(worker.week))
        self.assertEqual(worker.allocation(),2)
        sent = []
        def call(m):
            if m["op"]=="claim_group":
                self.assertEqual((m["effort"],m["count"]),(100,2))
                return dict(offers=offers[:2])
            sent.append(m)
            if len(sent)==1:
                raise ConnectionError("sleep before receipt")
            return {"receipt":sha(encode(m))}
        with patch("reviewer._request_answers",return_value=[None]*8) as model:
            with self.assertRaises(ConnectionError):
                cloud_stream.group(q,pending,call,lambda:False,worker,True)
            worker = reviewer.Reviewer(worker.agent,effort=100)
            self.assertFalse(worker.available(worker.week))
            self.assertEqual(worker.remaining(),(29,0))
            result = cloud_stream.process(q,self.root,call,lambda:False,worker,True)
            self.assertIsInstance(result,pool.Accepted)
            self.assertEqual(sent,[sent[0],sent[0]])
            model.assert_called_once()
            with self.assertRaises(reviewer.ReviewDeferred):
                worker.review_group(worker.week,q.plan,[q.packets["p7"]["tasks"]])
            model.assert_called_once()

    def test_limit_keeps_basic_mode_and_wakes_for_review_at_midnight(self):
        import reviewer
        q,offers,worker,scope = self.review_fixture()
        weekly.write_once(worker.path,dict(week=worker.week,day=worker.day,
                                         used=["%064x"%i for i in range(40)],today=40,items=[]))
        routes = []
        def post(msg,installation):
            if msg["op"]=="route":
                routes.append(msg)
                return {"idle":True} if len(routes)==1 else {"page":q.week}
            if msg["op"]=="claim_group":
                return dict(offers=offers[:1],remainingMs=1800000)
            self.assertEqual(msg["op"],"send_group")
            return dict(receipt=sha(encode(msg)))
        with patch("cloud.post",side_effect=post), patch("reviewer._request_answers",return_value=[None]*4) as cli:
            limited = weekly.tick(self.root,scope=scope,review=worker,turbo=True)
            self.assertEqual(limited.stage,"limit")
            self.assertFalse(routes[0]["review"])
            self.assertNotIn("resolve",routes[0])
            cli.assert_not_called()
            tomorrow = weekly.date.fromisoformat(worker.day)+weekly.timedelta(days=1)
            with patch("reviewer.today",return_value=tomorrow.isoformat()):
                ok = weekly.tick(self.root,scope=scope,review=worker,turbo=True)
                self.assertEqual(worker.remaining(),(39,1276))
            self.assertTrue(routes[1]["resolve"])
            self.assertIn("принято позиций ИИ 4",ok)
            cli.assert_called_once()

    def test_sleep_or_expiring_lease_never_spends_or_revokes_consent(self):
        import reviewer, cloud_stream
        q,offers,worker,scope = self.review_fixture()
        for elapsed,remaining in [(1600,1800000), (0,200000), (-1,1800000)]:
            reply = dict(offers=offers,remainingMs=remaining)
            with patch("cloud_stream.time", **{"time.side_effect":[0,elapsed]}), \
                    patch("reviewer._request_answers") as cli, self.assertRaises(reviewer.ReviewDeferred):
                cloud_stream.group(q,self.root,lambda m: reply,lambda:False,worker,True)
            self.assertFalse(worker.path.exists())
            self.assertFalse(worker.failed)
            cli.assert_not_called()
        for bad in (True,0,1800001,"10000"):
            with self.assertRaises(ValueError):
                cloud_stream.group(q,self.root,lambda m:dict(offers=offers,remainingMs=bad),
                                   lambda:False,worker,True)

    def test_old_region_and_auto_collection_keep_the_conservative_ai_budget(self):
        import reviewer
        q,offers,worker,scope = self.review_fixture()
        worker.effort = 0
        sent = []
        def post(m,installation):
            sent.append(m)
            if "resolve" in m or "effort" in m:
                raise cloud.UnsupportedRequest()
            if m["op"]=="route":
                return {"page":q.week}
            if m["op"]=="claim_group":
                return dict(offers=offers)
            return {"receipt":sha(encode(m))}
        with patch("cloud.post",side_effect=post), patch("reviewer._request_answers",return_value=[None]*32) as model:
            weekly.tick(self.root,scope=scope,review=worker,effort=20,turbo=True)
            self.assertEqual(worker.remaining(),(39,1248))
            self.assertEqual([m["op"] for m in sent],["route","route","claim_group","claim_group","send_group"])
            self.assertEqual(sent[2]["effort"],1)
            model.assert_called_once()

    def test_mixed_group_sends_only_fresh_packets_and_skips_page(self):
        self.check_mixed_group(disconnect=False)

    def test_mixed_group_resumes_delivery_and_skips_page_after_disconnect(self):
        self.check_mixed_group(disconnect=True)

    def check_mixed_group(self, disconnect):
        import reviewer
        q,offers,worker,scope = self.review_fixture()
        previous = [t for i in range(5) for t in q.packets[f"p{i}"]["tasks"]]
        # Simulate the existing weekly journal. Interleaving makes a slice of the
        # first or last 12 positions incorrect.
        prior = [sha(weekly.ticket(t).encode()) for t in previous]
        weekly.write_once(worker.path,dict(week=worker.week,day=worker.day,used=["a"*64],today=1,items=prior))
        fresh = [o for o in offers if o["packet"] in {"p5","p6","p7"}]
        expected = [t for o in fresh for t in q.packets[o["packet"]]["tasks"]]
        answers = ["А","Б",None,"Г","Д","Е","Ж","З","И","К","Л","М"]
        calls,submissions = [],[]
        def post(msg,installation):
            calls.append(msg["op"])
            if msg["op"] == "route":
                if submissions:
                    self.assertEqual(msg["skip"],q.week)
                    return {"page":"b003"}
                return {"page":q.week}
            if msg["op"] == "claim_group":
                return {"idle":True} if submissions else dict(offers=offers)
            if msg["op"] == "claim":
                self.assertEqual(msg["week"],"b003")
                return {"idle":True}
            self.assertEqual(msg["op"],"send_group")
            submissions.append(msg)
            if disconnect and len(submissions)==1:
                raise ConnectionError("receipt lost")
            return {"receipt":sha(encode(msg))}
        def tick():
            return weekly.tick(self.root,scope=scope,review=worker,turbo=True)
        with patch("cloud.post",side_effect=post), patch("reviewer._request_answers",return_value=answers) as model:
            if disconnect:
                with self.assertRaises(ConnectionError):
                    tick()
                pending, = self.root.rglob("group.pending")
                self.assertEqual(weekly.read(pending),submissions[0])
                worker = reviewer.Reviewer(worker.agent)
            tick()
            model.assert_called_once_with(worker.agent,dict(week=worker.week,plan=q.plan,tasks=expected),
                                          profile=worker.profile)
            self.assertEqual(calls,["route","claim_group","send_group"]+(["send_group"] if disconnect else []))
            for msg in submissions:
                self.assertEqual(msg,q.request("send_group",parts=[
                    dict(packet=o["packet"],lease=o["lease"],report=answers[i*4:i*4+4]) for i,o in enumerate(fresh)]))
            self.assertFalse(list(self.root.rglob("group.pending")))
            self.assertEqual({p.name for p in self.root.rglob("send_review-*.json")},
                             {f"send_review-p{i}.json" for i in (5,6,7)})
            state = weekly.read(worker.path)
            self.assertEqual((state["today"],len(state["used"]),len(state["items"])),(2,2,32))
            self.assertTrue(set(prior).issubset(state["items"]))
            tick()
            self.assertEqual(calls[-3:],["route","claim_group","claim"])
            model.assert_called_once()

    def test_busy_and_repeated_group_do_not_send_or_block_collection_on_last_page(self):
        import instance
        q,offers,worker,scope = self.review_fixture()
        calls = []
        def post(msg,installation):
            calls.append(msg["op"])
            if msg["op"] == "route":
                self.assertEqual(msg["skip"],q.week if calls.count("route")==3 else "")
                return {"page":q.week}
            if msg["op"] == "claim_group":
                return {"offers":offers}
            self.assertEqual(msg["op"],"claim")
            return {"idle":True}
        def tick():
            return weekly.tick(self.root,scope=scope,review=worker,turbo=True)
        with patch("cloud.post",side_effect=post),patch("reviewer._request_answers") as model:
            with instance.exclusive(worker.path.with_suffix(".lock")) as locked:
                self.assertTrue(locked)
                self.assertIn("занята",tick())
                self.assertFalse(worker.path.exists())
            items = [sha(weekly.ticket(q.packets[o["packet"]]["tasks"][0]).encode()) for o in offers]
            weekly.write_once(worker.path,dict(week=worker.week,day=worker.day,used=["a"*64],today=1,items=items))
            before = worker.path.read_bytes()
            self.assertIn("Повтор",tick())
            self.assertEqual(tick().seconds,180)
            self.assertEqual(calls,["route","claim_group"]*2+["route","claim"])
            self.assertEqual(worker.path.read_bytes(),before)
            self.assertFalse(worker.failed)
            self.assertFalse(list(self.root.rglob("group.pending")))
            self.assertFalse(list(self.root.rglob("send_review-*.json")))
            model.assert_not_called()

    def test_bad_filtered_reply_and_damaged_pending_group_never_leave_client(self):
        import cloud_stream
        q,offers,worker,scope = self.review_fixture()
        pending = self.root/"pending"
        for selected,answers in (([2,2],["A"]*8),([1],["A"]*3),([1],["A"]*5),([1],["A"]*3+["?"])):
            call = Mock(return_value={"offers":offers})
            with patch.object(worker,"review_group",return_value=(selected,answers)),self.assertRaises(ValueError):
                cloud_stream.group(q,pending,call,lambda:False,worker,True)
            call.assert_called_once()
            self.assertFalse((pending/"group.pending").exists())
        parts = [dict(packet=o["packet"],lease=offers[0]["lease"],report=["A"]*4) for o in offers[:2]]
        weekly.write_once(pending/"group.pending",q.request("send_group",parts=parts))
        call = Mock()
        with self.assertRaises(ValueError):
            cloud_stream.group(q,pending,call,lambda:False,worker,True)
        call.assert_not_called()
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

    def test_local_receipts_are_offline_deduplicated_and_scoped_to_tashkent(self):
        import cloud_stream
        import os
        start = weekly.datetime(2026,12,14,tzinfo=weekly.ZONE).timestamp()
        def receipt(profile,packet,offset,op="send_group"):
            prefix = "send" if op=="send" else "send_review"
            path = self.root/"cloud"/"b000"/profile/"receipts"/(prefix+"-"+packet+".json")
            value = dict(operation=op,packet=packet,receipt="f"*64,found=2)
            if op!="send":
                value["positions"] = 4
            weekly.write_once(path,value)
            os.utime(path,(start+offset,)*2)
            return path
        receipt("private","p0",-1)
        receipt("private","p1",0)
        receipt("copy","p1",0)
        receipt("private","p2",1)
        receipt("private","p3",7*86400)
        legacy = receipt("private","p1",12,"send")
        with patch("cloud.device") as profile, patch("cloud.post") as post, patch("wordbricks.archive") as archive:
            data = cloud_stream.receipt_summary(self.root,weekly.START)
            self.assertEqual(data["duplicates"],1)
            self.assertEqual(data["totals"]["reviews"],dict(submissions=1,packets=2,positions=8,nonempty=4))
            self.assertEqual(data["byDirection"]["en-ru"]["collection"]["positions"],4)
            for marker in ("private","f"*64,"b000","p1"):
                self.assertNotIn(marker,json.dumps(data))
            profile.assert_not_called()
            post.assert_not_called()
            archive.assert_not_called()
        legacy.write_bytes(encode(dict(weekly.read(legacy),found=5)))
        os.utime(legacy,(start,)*2)
        with self.assertRaises(ValueError):
            cloud_stream.receipt_summary(self.root,weekly.START)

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
