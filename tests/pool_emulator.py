"""Opt-in integration check. Requires a clean demo emulator and the operator dependency."""
import concurrent.futures
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pool import Queue
from pool_link import post
from tools.coordinator import FirestoreBoard, Service, server, export
import weekly


def main():
    q = Queue(weekly.Dictionary(), weekly.START)
    board = FirestoreBoard(q)
    if board.apply(bool):
        raise ValueError("Use an empty Firestore emulator")
    keys = [secrets.token_hex(32) for _ in range(100)]
    roster = {k: ["de", "fr"] for k in keys}
    incoming = tempfile.TemporaryDirectory()
    inbox = Path(incoming.name) / "inbox"
    service = Service(q, board.apply, roster, Path(incoming.name)/"budget.sqlite3", inbox,
                      reviewers=keys[-2:])
    fixture = Path(sys.argv[1]) if len(sys.argv) == 2 else None
    expected = {}
    seed = {}
    for slot, batch in q.original.items():
        original = (weekly.read(fixture / weekly.filename(batch)) if fixture
                    else weekly.collect(batch, lambda _: {}))
        q.seed(seed, slot, original)
        expected[weekly.filename(batch)] = weekly.encode(original)
    with patch("weekly.monday", return_value=weekly.START), server(0, service) as httpd:
        listener = threading.Thread(target=httpd.serve_forever, daemon=True)
        listener.start()
        def send(k, msg):
            return post(httpd.server_port, k, msg)
        try:
            # Separate Firestore clients compete for the last packet.
            claims = [(k, send(k, q.request("claim"))) for k in keys[:len(q.packets)-1]]
            peers = [FirestoreBoard(q), FirestoreBoard(q)]
            gate = threading.Barrier(2)
            def last(i):
                from pool_link import identity
                k = keys[len(claims)+i]
                gate.wait(timeout=10)
                return k, peers[i].apply(lambda rows: q.transact(
                    rows, identity(k), roster[k], q.request("claim"), int(time.time())))
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                final = list(pool.map(last,[0,1]))
            claims.extend(final)
            for k in keys[len(claims):]:
                claims.append((k, send(k, q.request("claim"))))
            assigned = [(k,m) for k,m in claims if "packet" in m]
            assert len(assigned) == len({m["packet"] for k,m in assigned}) == len(q.packets)
            print(f"claims={len(claims)} distinct={len(assigned)} waiting={len(claims)-len(assigned)}")
            for k, offer in assigned:
                name = offer["packet"]
                assert send(k,q.request("claim")) == offer
                msg = q.request("send",packet=name,lease=offer["lease"],report=seed[name]["report"])
                assert send(k,msg) == send(k,msg)
            # Synthetic blind positions only. No paid model, and no approval.
            pairs = sum(any(v["report"]["items"]) for v in seed.values())
            if pairs:
                gate = threading.Barrier(2)
                def blind(i):
                    from pool_link import identity
                    k = keys[-2+i]
                    gate.wait(timeout=10)
                    return peers[i].apply(lambda rows: q.transact(
                        rows, identity(k), roster[k], q.request("claim_review"), int(time.time())))
                with concurrent.futures.ThreadPoolExecutor(2) as pool:
                    first, second = pool.map(blind, [0,1])
                assert first["packet"] == second["packet"] and first["lease"] != second["lease"]
                assert send(keys[-2],q.request("claim_review")) == first
                assert send(keys[-1],q.request("claim_review")) == second
            for key in keys[-2:]:
                for _ in range(pairs):
                    offer = send(key, q.request("claim_review"))
                    assert set(offer) == {"packet", "assignment", "lease"}
                    name = offer["packet"]
                    votes = ["Boot" if t["lang"] == "de" and t["id"] == "boat" else None
                             for t in q.packets[name]["tasks"]]
                    answer = q.request("send_review", packet=name, lease=offer["lease"], report=votes)
                    assert "receipt" in send(key, answer)
                assert send(key, q.request("claim_review")) == {"idle": True}
            assert len(list((inbox/"reviews").glob("*.json"))) == pairs
            print(f"paired reviews={pairs}, responses={2*pairs}")
            for peer in peers:
                peer.db.close()
        finally:
            httpd.shutdown()
            listener.join()
    assert {p.name:p.read_bytes() for p in inbox.glob("*.json")} == expected
    reviews = {p.name:p.read_bytes() for p in (inbox/"reviews").glob("*.json")}
    print("automatic review inbox verified")
    incoming.cleanup()
    board.db.close()
    # New Firestore connection, no participant state in memory.
    restart = FirestoreBoard(q)
    entries = restart.apply(lambda rows:rows)
    assert q.summary(entries,time.time())["received"] == len(q.packets)
    assert q.summary(entries,time.time())["reviews"]["paired"] == pairs
    with tempfile.TemporaryDirectory() as root:
        dest = Path(root)
        export(q,entries,dest)
        assert {p.name:p.read_bytes() for p in dest.glob("*.json")} == expected
        assert {p.name:p.read_bytes() for p in (dest/"reviews").glob("*.json")} == reviews
        print("restored and verified",len(expected),"complete reports, bytes",len(weekly.encode(entries)))
    restart.db.close()


if __name__ == "__main__":
    main()
