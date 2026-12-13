import copy
from datetime import timedelta
import http.client
from pathlib import Path
import secrets
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import weekly
from pool import ATTEMPTS, CAP, Conflict, MAX_BODY, Queue, TTL, deliver
from pool_link import ROUTE, identity, post, signature
from tools.coordinator import Budget, FirestoreBoard, Service, export, server
from wordbricks import encode, sha


def evidence(titles):
    return {"Q1": {"id": "Q1", "lastrevid": 5, "labels": {
        lang: {"language": lang, "value": v}
        for lang, v in {"en":"boat", "ru":"лодка", "de":"Boot"}.items()}}}


class Tickets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = weekly.Dictionary()
        cls.queue = Queue(cls.book, weekly.START)

    def setUp(self):
        self.rows = {}
        self.q = self.queue
        self.request = self.q.request("claim")
        self.now = 10
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.budget = self.root / "budget.sqlite3"

    def send(self, msg, who="A", langs=("de", "fr")):
        return self.q.transact(self.rows, who, langs, msg, self.now)

    def answer(self, offer):
        name = offer["packet"]
        return self.q.request("send", packet=name, lease=offer["lease"],
                              report=weekly.collect(self.q.packets[name], evidence))

    def test_100_participants_and_legacy_round_trip(self):
        offers = [self.send(self.request, str(i), ("fr",) if i < 10 else ("de",)) for i in range(100)]
        real = [o for o in offers if "packet" in o]
        self.assertEqual(len(real), 8)
        self.assertEqual(len({o["packet"] for o in real}), len(real))
        self.assertEqual(self.q.summary(self.rows, self.now)["active"], 8)
        tickets = []
        for i, offer in enumerate(offers):
            if "packet" not in offer:
                continue
            jobs = self.q.packets[offer["packet"]]["tasks"]
            self.assertTrue(all(t["lang"] == ("fr" if i < 10 else "de") for t in jobs))
            self.assertLessEqual(len(jobs), CAP)
            tickets.extend(map(weekly.ticket, jobs))
            self.send(self.answer(offer), str(i))
        self.assertEqual(len(set(tickets)), 32)
        export(self.q, self.rows, self.root)
        rebuilt = {}
        for slot, batch in self.q.original.items():
            report = weekly.read(self.root / weekly.filename(batch))
            self.assertEqual(report, weekly.collect(batch, evidence))
            self.q.seed(rebuilt, slot, report)
            self.q.seed(rebuilt, slot, report)
        self.assertEqual(list(self.q.completed(rebuilt)), list(self.q.completed(self.rows)))
        self.assertEqual(self.q.transact(rebuilt, "C", ["fr"], self.request, 10), {"idle": True})

    def test_lost_lease_expiration_and_limits(self):
        first = self.send(self.request, "A", ["fr"])
        second = self.send(self.request, "B", ["fr"])
        self.assertEqual(first, self.send(self.request, "A", ["fr"]))
        self.assertEqual(self.send(self.request, "C", ["fr"]), {"idle": True})
        self.send(self.answer(second), "B")
        self.assertFalse(list(self.q.completed(self.rows)))
        for i in range(1, ATTEMPTS):
            self.now += TTL
            with self.assertRaises(Conflict):
                self.send(self.answer(first))
            replacement = self.send(self.request, "C", ["fr"])
            self.assertEqual(first["packet"], replacement["packet"])
            self.assertNotEqual(first["lease"], replacement["lease"])
            with self.assertRaises(Conflict):
                self.send(self.answer(first))
        self.now += TTL
        self.assertEqual(self.send(self.request, "C", ["fr"]), {"idle":True})
        self.assertEqual(self.q.summary(self.rows, self.now)["held"], 1)

    def test_foreign_mutated_stale_duplicate(self):
        offer = self.send(self.request)
        answer = self.answer(offer)
        for bad in [dict(answer, plan="x"), dict(answer, week="2027-02-01"),
                    dict(answer, extra={}), dict(answer, packet="../"),
                    dict(answer, lease="0"*32), dict(answer, report={})]:
            with self.assertRaises(ValueError):
                self.send(bad)
        with self.assertRaises(Conflict):
            self.send(answer, "B")
        self.assertEqual(self.send(answer), {"receipt":sha(encode(answer))})
        self.now += TTL
        self.assertEqual(self.send(answer), {"receipt":sha(encode(answer))})
        mutation = copy.deepcopy(answer)
        mutation["report"]["items"][0] = None
        with self.assertRaises(Conflict):
            self.send(mutation)
        self.assertEqual(self.rows[offer["packet"]]["report"],answer["report"])

    def test_disconnect_pause_wrong_receipt_and_late(self):
        def lose(msg):
            reply = self.send(msg)
            if msg["op"] == "send":
                raise ConnectionError()
            return reply
        def no_fetch(titles):
            self.fail("Repeated lookup")
        with self.assertRaises(ConnectionError):
            deliver(self.q, self.root, lose, fetch=evidence)
        self.assertEqual(deliver(self.q, self.root, self.send, lambda:True, no_fetch), "")
        with self.assertRaises(ValueError):
            deliver(self.q, self.root, lambda _:{"receipt":"bad"}, fetch=no_fetch)
        self.assertIn("Принято", deliver(self.q, self.root, self.send, fetch=no_fetch))
        self.assertEqual(self.q.summary(self.rows, self.now)["received"], 1)
        self.assertFalse(list(self.root.iterdir()))
        pause = iter([False, False, True])
        self.assertIn("Сохранено",deliver(self.q, self.root, self.send, lambda:next(pause), evidence))
        self.now += TTL
        self.assertIn("истёк", deliver(self.q, self.root, self.send, fetch=no_fetch))
        self.assertEqual(len(list(self.root.glob("*.late.json"))), 1)

    def test_untrusted_jobs_cannot_supply_lookup_text(self):
        offer = self.send(self.request)
        for value in [dict(offer, tasks=["abc"]),dict(offer, packet="unknown"),dict(offer, assignment="x")]:
            with self.assertRaises(ValueError):
                deliver(self.q, self.root, lambda _:value, fetch=lambda titles:self.fail())
        with self.assertRaises(Conflict):
            self.send(Queue(self.book,weekly.START+timedelta(days=7)).request("claim"))

    def test_budget_survives_restart_and_competing_writers(self):
        from concurrent.futures import ThreadPoolExecutor
        first = Budget(self.budget, self.q.week)
        self.assertTrue(first.reserve("member", "same", False))
        other = Budget(self.budget, self.q.week)
        self.assertFalse(other.reserve("member", "same", False))
        with ThreadPoolExecutor(4) as pool:
            winners = list(pool.map(lambda i: (first,other)[i%2].reserve("member",str(i),False), range(24)))
        self.assertEqual(sum(winners), Budget.BURST-1)
        with patch("tools.coordinator.time.time",return_value=time.time()+130):
            self.assertTrue(other.reserve("member","new",False))
            with patch.object(Budget, "TOTAL", 121):
                self.assertFalse(first.reserve("other","no",False))
                self.assertTrue(first.reserve("other","yes",True))
            with patch.object(Budget, "PER_MEMBER", 26):
                self.assertFalse(first.reserve("member","more",False))
                self.assertTrue(first.reserve("member","send",True))
        fresh = Budget(self.budget, "2026-12-21")
        self.assertTrue(fresh.reserve("member","same",False))

    def test_demo_guard(self):
        for bad in ["", "example.com:8080", "127.0.0.1:8000/path"]:
            with patch.dict("os.environ", {"FIRESTORE_EMULATOR_HOST":bad}), self.assertRaises(ValueError):
                FirestoreBoard(self.q)

    def test_private_mode_and_automatic_inbox(self):
        key = secrets.token_hex(32)
        target = self.root / "incoming"
        service = Service(self.q, lambda fn:fn(self.rows), {key:["de","fr"]}, self.budget, target)
        with patch("weekly.monday", return_value=weekly.START), server(0, service) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                weekly.write_once(self.root/"slot.json",weekly.POOL)
                self.assertEqual(weekly.tick(self.root), "")
                weekly.write_once(weekly.invitation(self.root), {
                    "week":self.q.week, "secret":key, "port":httpd.server_port})
                self.assertEqual(weekly.tick(self.root,lambda:True), "")
                self.assertFalse(self.rows)
                original = weekly.collect
                with patch("weekly.get_json", return_value=weekly.read(weekly.SCHEDULE)), \
                        patch("weekly.Dictionary",return_value=self.book), patch(
                        "weekly.collect",side_effect=lambda batch,_:original(batch,evidence)):
                    for i in range(4):
                        self.assertIn("Принято",weekly.tick(self.root))
                        if i < 3:
                            self.assertFalse(target.exists())
                batch = self.q.original["1"]
                self.assertEqual(weekly.read(target/weekly.filename(batch)), original(batch,evidence))
                restored = self.root / "restored"
                Service(self.q, lambda fn:fn(self.rows), {key:["de","fr"]}, self.budget, restored)
                self.assertEqual(weekly.read(restored/weekly.filename(batch)), original(batch,evidence))
            finally:
                httpd.shutdown()
                thread.join()

    def test_paired_transport_and_input_budget(self):
        key = secrets.token_hex(32)
        calls = []
        def apply(fn):
            calls.append(True)
            return fn(self.rows)
        service = Service(self.q, apply, {key:["fr"]}, self.budget)
        with patch("weekly.monday", return_value=weekly.START), server(0, service) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            port = httpd.server_port
            try:
                raw = encode(self.request)
                def request(data, extra=None, nonce=None):
                    stamp = nonce or str(int(time.time()))+"-"+secrets.token_hex(16)
                    headers = {"Content-Type":"application/json","X-Nonce":stamp,
                               "X-Member":identity(key), "X-Signature":signature(key,stamp,data)}
                    headers.update(extra or {})
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    try:
                        conn.request("POST",ROUTE,body=data,headers=headers)
                        return conn.getresponse().status
                    finally:
                        conn.close()
                self.assertEqual(request(raw,{"X-Signature":"0"*64}),403)
                self.assertEqual(request(raw,{"X-Member":"x"}),403)
                self.assertEqual(request(raw,{"Content-Encoding":"gzip"}),400)
                for invalid in [b"PK\x03\x04", b"x"*(MAX_BODY+1), b"["*1600, b'{"op":"claim","op":"send"}']:
                    self.assertEqual(request(invalid),400)
                self.assertFalse(calls)
                stamp = str(int(time.time()))+"-"+secrets.token_hex(16)
                self.assertEqual(request(raw,nonce=stamp),200)
                self.assertEqual(request(raw,nonce=stamp),429)
                httpd.service = Service(self.q, apply, {key:["fr"]}, self.budget)
                self.assertEqual(request(raw,nonce=stamp),429)
                self.assertEqual(len(calls),1)
                offer = post(port,key,self.request)
                self.assertIn("-fr-",offer["packet"])
                answer = self.answer(offer)
                self.assertEqual(post(port,key,answer), {"receipt":sha(encode(answer))})
                self.assertEqual(post(port,key,answer), {"receipt":sha(encode(answer))})
                for _ in range(22):
                    status = request(raw)
                self.assertEqual(status,429)
                self.assertLessEqual(len(calls),20)
            finally:
                httpd.shutdown()
                thread.join()
