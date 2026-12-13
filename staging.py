"""Offline trial import of a trusted, private snapshot. Never opens a live database."""
import argparse
import json
import re
import sqlite3
import tempfile
from pathlib import Path
from wordbricks import sha
from contribute import unique_keys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def parse(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys,
                      parse_constant=lambda _: require(False, "Non-finite number"))


def stage(source, expected, work):
    """Each line preserves the complete record. Parent hashes refer to exact lines without LF."""
    require(re.fullmatch("[a-f0-9]{64}", expected), "Expected SHA-256 required")
    require(len(source) <= 128 * 1024 * 1024 and sha(source) == expected, "Snapshot mismatch")
    require(source.endswith(b"\n") and b"\r" not in source, "Use UTF-8 LF JSONL")
    db = sqlite3.connect(work / "trial.sqlite")
    try:
        db.execute("CREATE TABLE records (id TEXT PRIMARY KEY, digest TEXT, parent TEXT, ref TEXT, kind TEXT, data BLOB)")
        def insert():
            with db:
                before = db.total_changes
                for raw in source.split(b"\n")[:-1]:
                    require(0 < len(raw) <= 2**20, "Invalid line size")
                    row = parse(raw)
                    require(isinstance(row, dict) and set(row) == {"id","kind","parent","payload"}, "Envelope fields")
                    cid, kind, parent = row["id"], row["kind"], row["parent"]
                    require(isinstance(cid, str) and 0 < len(cid) <= 256 and kind in ("base","form","dependency"), "Invalid identity")
                    require(isinstance(row["payload"], dict) and row["payload"], "Empty payload")
                    pid = ref = None
                    if kind == "form":
                        require(isinstance(parent, dict) and set(parent) == {"id","sha256"}, "Parent required")
                        pid, ref = parent["id"], parent["sha256"]
                        require(isinstance(pid,str) and isinstance(ref,str) and re.fullmatch("[a-f0-9]{64}",ref), "Invalid parent")
                    else:
                        require(parent is None, "Unexpected parent")
                    digest = sha(raw)
                    previous = db.execute("SELECT digest FROM records WHERE id=?", (cid,)).fetchone()
                    if previous is not None:
                        require(previous[0] == digest, "Conflicting ID")
                        continue
                    db.execute("INSERT INTO records VALUES (?,?,?,?,?,?)", (cid,digest,pid,ref,kind,raw))
                require(not db.execute("""SELECT 1 FROM records f LEFT JOIN records p ON f.parent=p.id
                    WHERE f.kind='form' AND (p.id IS NULL OR p.kind='form' OR p.digest!=f.ref) LIMIT 1""").fetchone(),
                        "Missing or mismatched parent")
                return db.total_changes - before
        inserted = insert()
        require(inserted == source.count(b"\n"), "Duplicate input ID")
        require(insert() == 0, "Non-idempotent replay")
        counts = dict(db.execute("SELECT kind,count(*) FROM records GROUP BY kind"))
        require(counts.get("base",0) + counts.get("form",0) > 0, "No records")
        db.close()
        db = sqlite3.connect(work / "trial.sqlite")
        import hashlib
        restored = hashlib.sha256()
        for raw, in db.execute("SELECT data FROM records ORDER BY rowid"):
            restored.update(raw + b"\n")
        require(restored.hexdigest() == expected, "Round trip failed")
        return {"counts": counts, "replayInserted": 0, "roundTrip": True, "sha256": expected}
    finally:
        db.close()


def trial(path, expected):
    require(path.stat().st_size <= 128 * 1024 * 1024, "Snapshot too large")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        return stage(path.read_bytes(), expected, Path(folder))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("sha256")
    args = cli.parse_args()
    print(json.dumps(trial(args.snapshot, args.sha256)))
