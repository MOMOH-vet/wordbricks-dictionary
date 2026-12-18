"""Private pilot coordinator. Only the loopback Firestore emulator is allowed in this build."""
import argparse
from contextlib import closing
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import time

from pool import Conflict, MAX_BODY, Queue, decode
from pool_link import ROUTE, credentials, identity, signature
import weekly
from wordbricks import encode

PROJECT = "demo-wordbricks-pool"


class FirestoreBoard:
    """One small transactional document per weekly plan, maximum 32 source words."""
    def __init__(self, queue):
        host = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
        if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{3,4}", host):
            raise ValueError("Start a dedicated local Firestore emulator first")
        from google.auth.credentials import AnonymousCredentials
        from google.cloud import firestore
        self.db = firestore.Client(project=PROJECT, credentials=AnonymousCredentials())
        self.ref = self.db.collection("dictionaryPilotWeeks").document(queue.week)
        self.queue = queue

    def _apply(self, snapshot, change):
        old = snapshot.to_dict() if snapshot.exists else None
        if old is not None and old["plan"] != self.queue.plan:
            raise Conflict("Cannot switch plans during a week")
        entries = json.loads(old["entries"]) if old else {}
        result = change(entries)
        raw = encode(entries)
        if len(raw) > weekly.MAX_BYTES:
            raise ValueError("Weekly capacity exceeded")
        if raw != (old["entries"] if old else b"{}"):
            data = {"plan": self.queue.plan, "entries": raw}
            if snapshot.exists:
                option = self.db.write_option(last_update_time=snapshot.update_time)
                self.ref.update(data, option=option, retry=None, timeout=3)
            else:
                self.ref.create(data, retry=None, timeout=3)
        return result

    def apply(self, change):
        # All assignments live in one document. Conditional writes let two
        # simultaneous readers compete without both upgrading a read lock.
        from google.api_core import exceptions
        for attempt in range(5):
            snapshot = self.ref.get(retry=None, timeout=3)
            try:
                return self._apply(snapshot, change)
            except (exceptions.Conflict, exceptions.FailedPrecondition, exceptions.Aborted):
                if attempt == 4:
                    raise
                time.sleep((1 + secrets.randbelow(5)) * 2**attempt / 1000)


class Budget:
    """Reserve capacity on the coordinator disk before accessing Firestore."""
    TOTAL, PER_MEMBER, BURST = 3200, 100, 20

    def __init__(self, path, week):
        import sqlite3
        self.path, self.week = path, week
        if path.is_symlink():
            raise ValueError("Invalid budget path")
        with closing(sqlite3.connect(path)) as db:
            with db:
                db.execute("""CREATE TABLE IF NOT EXISTS requests (
                    week TEXT, member TEXT, nonce TEXT, received INTEGER,
                    PRIMARY KEY (week, member, nonce)) WITHOUT ROWID""")
                db.execute("DELETE FROM requests WHERE week < ?", (week,))

    def reserve(self, member, nonce, submitting):
        import sqlite3
        # Allow the same five-second busy wait as initialization. A burst of
        # durable writes can occupy a slow Windows disk for more than two seconds.
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                now = int(time.time())
                total = db.execute("SELECT COUNT(*) FROM requests WHERE week=?", (self.week,)).fetchone()[0]
                count, recent = db.execute(
                    "SELECT COUNT(*), SUM(received>=?) FROM requests WHERE week=? AND member=?",
                    (now - 125, self.week, member)).fetchone()
                # Keep final deliveries possible when the claim allowance is exhausted.
                if (total >= self.TOTAL - (0 if submitting else 100)
                        or count >= self.PER_MEMBER - (0 if submitting else 5)
                        or (recent or 0) >= self.BURST):
                    return False
                inserted = db.execute("INSERT OR IGNORE INTO requests VALUES (?,?,?,?)",
                                      (self.week, member, nonce, now))
                return inserted.rowcount == 1


class Service:
    def __init__(self, queue, apply, roster, budget_path, incoming=None, *, reviewers=()):
        if not 1 <= len(roster) <= 100:
            raise ValueError("Provide between 1 and 100 invitations")
        self.queue, self.apply, self.incoming = queue, apply, incoming
        self.budget = Budget(budget_path, queue.week)
        if incoming is not None:
            # Recover from a crash between the database commit and the local write.
            export(queue, apply(lambda rows: rows), incoming)
        self.authorized = {}
        self.reviewers = {identity(secret) for secret in reviewers}
        for secret, languages in roster.items():
            if (not re.fullmatch("[a-f0-9]{64}", secret) or not languages
                    or not set(languages) <= set(queue.languages)):
                raise ValueError("Invalid invitation")
            self.authorized[identity(secret)] = (secret, languages)
        if not self.reviewers <= self.authorized.keys():
            raise ValueError("Unknown reviewer")

    def handle(self, member, nonce, proof, raw):
        auth = self.authorized.get(member)
        if (not auth or not re.fullmatch("[0-9]{10}-[a-f0-9]{32}", nonce)
                or abs(int(nonce[:10]) - int(time.time())) > 60
                or not re.fullmatch("[0-9a-f]{64}", proof)
                or not hmac.compare_digest(signature(auth[0], nonce, raw), proof)):
            return 403, b"{}", None
        def response(status, data=None):
            body = encode(data or {})
            return status, body, signature(auth[0], nonce, str(status).encode()+body)
        if weekly.monday().isoformat() != self.queue.week:
            return response(410)
        try:
            msg = decode(raw)
            self.queue.check(msg)  # No malformed submission can cause a database read.
            if msg["op"] in ("claim_review", "send_review") and member not in self.reviewers:
                return response(403)
            if not self.budget.reserve(member, nonce, msg["op"] in ("send", "send_review")):
                return response(429)
            def change(entries):
                result = self.queue.transact(entries, member, auth[1], msg, int(time.time()))
                return result, entries
            result, committed = self.apply(change)
            if self.incoming is not None and msg["op"] in ("send", "send_review"):
                export(self.queue, committed, self.incoming)
            return response(200, result)
        except Conflict:
            return response(409)
        except ValueError:
            return response(400)
        except Exception:
            # Do not send backend exceptions or payloads to participants.
            return response(503)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def do_POST(self):
        lengths = self.headers.get_all("Content-Length", [])
        if (self.path != ROUTE or len(lengths) != 1 or not re.fullmatch("[1-9][0-9]{0,3}", lengths[0])
                or int(lengths[0]) > MAX_BODY or "Transfer-Encoding" in self.headers
                or "Content-Encoding" in self.headers or self.headers.get_all("Content-Type") != ["application/json"]):
            self.send_error(400)
            return
        data = self.rfile.read(int(lengths[0]))
        if len(data) != int(lengths[0]):
            self.send_error(400)
            return
        status, body, receipt = self.server.service.handle(
            self.headers.get("X-Member", ""), self.headers.get("X-Nonce", ""),
            self.headers.get("X-Signature", ""), data)
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if receipt:
            self.send_header("X-Receipt", receipt)
        self.end_headers()
        self.wfile.write(body)


def server(port, service):
    # The local pilot serializes requests. Cross-process exclusivity relies on Firestore.
    httpd = HTTPServer(("127.0.0.1", port), Handler)
    httpd.service = service
    return httpd


def export(queue, entries, dest):
    for batch, report in queue.completed(entries):
        weekly.write_once(dest / weekly.filename(batch), report)
    for name, evidence in queue.evidence(entries):
        weekly.write_once(dest / "reviews" / name, evidence)


def pair(queue, root, port, review):
    path = weekly.invitation(root)
    if not path.exists():
        invite = dict(port=port, week=queue.week, secret=secrets.token_hex(32))
        if review:
            invite["review"] = True
        weekly.write_once(path, invite)
    current = credentials(root)
    if current["port"] != port or current.get("review", False) != review:
        raise ValueError("Port or role differs from the existing invitation. Use the original role and port.")
    return current["secret"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("serve", "import", "export", "status"))
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--port", type=int, default=18460)
    parser.add_argument("--allow-review", action="store_true", help="Offer reviews in the local desktop profile")
    parser.add_argument("--reviewer-root", action="append", type=Path, default=[],
                        help="Private weekly directory for another paired local reviewer")
    args = parser.parse_args()
    if args.command != "serve" and (args.allow_review or args.reviewer_root):
        parser.error("Invitations are only for serve")
    week = weekly.monday()
    queue = Queue(weekly.Dictionary(), week, program=weekly.schedule(weekly.ROOT, refresh=True))
    board = FirestoreBoard(queue)
    if args.command == "import":
        if not args.folder:
            parser.error("Specify a source folder of previously collected pilot reports")
        files = {k: args.folder / weekly.filename(b) for k, b in queue.original.items()}
        results = {k: weekly.read(path) for k, path in files.items() if path.exists()}
        if not results:
            parser.error("No reports for this week")
        def load(entries):
            for slot, report in results.items():
                queue.seed(entries, slot, report)
        board.apply(load)
    elif args.command == "serve":
        if not 1024 <= args.port <= 65535:
            parser.error("Invalid loopback port")
        invite = weekly.invitation(weekly.ROOT)
        current = pair(queue, weekly.ROOT, args.port, args.allow_review)
        reviewers = [pair(queue, root, args.port, True) for root in args.reviewer_root]
        if args.allow_review:
            reviewers.append(current)
        roster = {k:list(queue.languages) for k in [current, *reviewers]}
        if len(roster) != 1 + len(args.reviewer_root):
            parser.error("Use separate private profiles")
        service = Service(queue, board.apply, roster, invite.parent.parent / "budget.sqlite3",
                          args.folder or weekly.ROOT/"incoming", reviewers=reviewers)
        with server(args.port, service) as local:
            print("Local pilot active. Select the coordinator in the desktop app.", flush=True)
            try:
                local.serve_forever()
            except KeyboardInterrupt:
                pass
    entries = board.apply(lambda rows: rows)
    if args.command == "export":
        export(queue, entries, args.folder or weekly.ROOT/"incoming")
    print(queue.summary(entries, time.time()))


if __name__ == "__main__":
    main()
