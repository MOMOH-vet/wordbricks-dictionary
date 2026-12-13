"""Small deterministic dictionary pilot. Only public, pinned words enter the network."""
import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
import tempfile
from pathlib import Path
import re
import ssl
import sys
import urllib.parse
import urllib.request

from contribute import unique_keys
from wordbricks import CACHE, DIGEST, Dictionary, WordCatalog, encode, key, save_result, sha

ROOT = CACHE / "weekly"
START = date(2026, 12, 14)
ZONE = timezone(timedelta(hours=5))
POOL = "pool"
# Each member has an agreed slot. Changing a roster starts a different plan.
TEAM = {"1": ("de", "fr"), "2": ("de", "fr")}
LIMITS = {"de": 24, "fr": 8}
FIRST = {
    "de": "boat apple book bicycle house tree water bread sun milk moon bridge horse chair table salt flower forest school city fish dog cat window".split(),
    "fr": "ball bathroom bedroom breakfast butterfly coin camera earring".split(),
}
API = "https://www.wikidata.org/w/api.php"
MAX_BYTES = 65536


def monday(day=None):
    day = day or datetime.now(ZONE).date()
    return day - timedelta(days=day.weekday())


def read(path, limit=MAX_BYTES):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Invalid input file")
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Oversize input")
    return json.loads(raw, object_pairs_hook=unique_keys)


def distribute(jobs, team):
    """Round robin within an eligible language, never duplicate an assignment."""
    if not team or len(team) > 100:
        raise ValueError("Invalid roster")
    slots = {member: [] for member in sorted(team)}
    for job in jobs:
        eligible = [k for k in slots if job["lang"] in team[k] and len(slots[k]) < 32]
        if eligible:
            slots[min(eligible, key=lambda k: len(slots[k]))].append(job)
    return slots


def plan(book, week, team=None):
    if book.digest != DIGEST or week != monday(week) or week < START:
        raise ValueError("Wrong dataset or week")
    number = (week - START).days // 7
    terms, seen = {}, set()
    for row in book.rows:
        cid, src, dst = row["conceptId"], row["sourceLanguage"], row["targetLanguage"]
        seen.update(((cid, src), (cid, dst)))
        if src == "en" and dst == "ru" and re.fullmatch("[a-z]{3,28}", row["word"]):
            terms[cid] = dict(id=cid, en=row["word"], ru=row["translation"], sense=row["sense"])
    jobs = []
    for lang, count in LIMITS.items():
        priority = FIRST.get(lang, [])
        choices = sorted((cid for cid in terms if (cid, lang) not in seen),
                         key=lambda cid: (priority.index(cid) if cid in priority else len(priority),
                                          "(noun)" not in terms[cid]["sense"], sha(cid.encode())))
        jobs.extend(dict(terms[cid], lang=lang) for cid in choices[number*count:(number+1)*count])
    roster = team if team is not None else TEAM
    slots = distribute(jobs, roster)
    digest = sha(encode([DIGEST, week.isoformat(), roster, slots]))
    return {k: dict(schema=1, week=week.isoformat(), dataset=DIGEST, slot=k,
                    plan=digest, tasks=rows) for k, rows in slots.items()}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def wikidata(titles):
    if not 1 <= len(titles) <= 32 or any(not re.fullmatch("[A-Z][a-z]{2,27}", t) for t in titles):
        raise ValueError("Invalid titles")
    args = dict(action="wbgetentities", sites="enwiki", titles="|".join(sorted(set(titles))),
                props="labels|info", languages="en|ru|" + "|".join(sorted(LIMITS)), format="json")
    request = urllib.request.Request(API + "?" + urllib.parse.urlencode(args), headers={
        "User-Agent": "WordBricks-Dictionary/0.6 (https://github.com/MOMOH-vet/wordbricks-dictionary)",
        "Accept-Encoding": "identity"})
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                         urllib.request.HTTPSHandler(context=context))
    with opener.open(request, timeout=20) as response:
        raw = response.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise ValueError("Oversize reference")
    reply = json.loads(raw, object_pairs_hook=unique_keys)
    if reply.get("success") != 1 or len(reply["entities"]) > len(titles):
        raise ValueError("Reference unavailable")
    return reply["entities"]


def term(value):
    return (isinstance(value, str) and 1 <= len(value) <= 64 and value[0].isalpha()
            and all(c.isalpha() or c in "'’ʻʼ- " for c in value) and value.strip() == value)


def collect(batch, fetch=wikidata):
    """Exact English and Russian anchors restrict a proposal to the intended sense."""
    jobs = batch["tasks"]
    entities = fetch([j["en"].capitalize() for j in jobs]) if jobs else {}
    output = []
    for task in jobs:
        matches = []
        for qid, entry in entities.items():
            if not re.fullmatch("Q[1-9][0-9]{0,11}", qid) or entry.get("id") != qid:
                continue
            labels = {k: v["value"] for k, v in entry.get("labels", {}).items()
                      if v.get("language") == k and term(v.get("value"))}
            if any(key(labels.get(k, "")) != key(task[k]) for k in ("en","ru")):
                continue
            value = labels.get(task["lang"])
            rev = entry.get("lastrevid")
            if value and type(rev) is int and 0 < rev < 10**14:
                matches.append({"qid": qid, "revision": rev, "value": value})
        output.append(matches[0] if len(matches) == 1 else None)
    return {"assignment": sha(encode(batch)), "items": output}


def validate(batch, report):
    if (not isinstance(report, dict) or set(report) != {"assignment", "items"}
            or report["assignment"] != sha(encode(batch))
            or not isinstance(report["items"], list) or len(report["items"]) != len(batch["tasks"])):
        raise ValueError("Wrong report or assignment")
    for row in report["items"]:
        if row is not None and not (isinstance(row, dict) and set(row) == {"qid", "revision", "value"}
                and isinstance(row["qid"], str) and re.fullmatch("Q[1-9][0-9]{0,11}",row["qid"])
                and type(row["revision"]) is int and 0 < row["revision"] < 10**14 and term(row["value"])):
            raise ValueError("Malformed report")
    return report


def filename(batch):
    return f"WB-{batch['week']}-{batch['slot']}.json"


def write_once(dest, value):
    """Single immutable output despite overlapping processes. No untrusted replacement."""
    data = encode(value)
    if len(data) > MAX_BYTES:
        raise ValueError("Oversize output")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.parent.is_symlink():
        raise ValueError("Invalid output directory")
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        try:
            os.link(temp, dest)
        except FileExistsError:
            if encode(read(dest)) != data:
                raise ValueError("Conflicting data for this assignment")
    finally:
        temp.unlink(missing_ok=True)


def exchange(root):
    config = root / "exchange.json"
    if not config.exists():
        return None
    directory = Path(read(config, 4096))
    if not directory.is_absolute() or not directory.is_dir() or directory.is_symlink():
        raise ValueError("Exchange folder unavailable")
    return directory


def receive(batch, root, source):
    path = root / filename(batch)
    report = validate(batch, read(source))
    write_once(path, report)
    return path


def work(batch, root, fetch=wikidata, paused=lambda: False):
    path = root / filename(batch)
    if path.exists():
        return validate(batch, read(path))
    if paused():
        return None
    result = validate(batch, collect(batch, fetch))
    if paused():
        return None
    write_once(path, result)
    return result


def ticket(task):
    return task["lang"] + "/" + task["id"]


def check_draft(batch, proposed):
    if (not isinstance(proposed, dict) or set(proposed) - {ticket(t) for t in batch["tasks"]}
            or not all(term(value) for value in proposed.values())):
        raise ValueError("Unexpected draft")


def review(batch, reviewer, proposed):
    """Bind a private second opinion to a numbered assignment. Slot numbers are not authentication."""
    if reviewer not in TEAM or batch["slot"] == reviewer:
        raise ValueError("Choose a different reviewer")
    check_draft(batch, proposed)
    return dict(assignment=sha(encode(batch)), reviewer=reviewer, answers=proposed)


def verify(batch, report, proposed, fetch=wikidata, *, peer=None, reviewer=None):
    # Reproduce every proposal from known IDs. Never trust text supplied by a PC.
    validate(batch, report)
    tasks = batch["tasks"]
    check_draft(batch, proposed)
    if peer is not None or reviewer is not None:
        if not isinstance(peer, dict) or peer != review(batch, reviewer, peer.get("answers")):
            raise ValueError("Wrong review or assignment")
        proposed = {k:v for k,v in proposed.items() if peer["answers"].get(k) == v}
    reference = collect(batch, fetch)
    results = []
    for task, remote, known in zip(tasks, report["items"], reference["items"]):
        draft = proposed.get(ticket(task))
        if (known and remote and known["qid"] == remote["qid"]
                and known["value"] == remote["value"] and term(draft) and draft == known["value"]):
            results.append({**task, **known})
    return results


def approve(batch, candidates, decisions, root, catalog=None):
    """Explicit editor decisions, after source and sense checks. Never mutate the release."""
    allowed = {ticket(t): t for t in candidates}
    if not isinstance(decisions, dict) or not decisions or any(
            k not in allowed or allowed[k]["value"] != v for k,v in decisions.items()):
        raise ValueError("Unconfirmed approval")
    delta = {"week": batch["week"], "slot": batch["slot"], "dataset": DIGEST,
             "plan": batch["plan"], "reviewed": [allowed[k] for k in sorted(decisions)]}
    dest = root / "reviewed" / filename(batch)
    if dest.exists():
        if encode(read(dest)) != encode(delta):
            raise ValueError("Week already closed with other content")
        return dest
    # A missing game direction can already have a translation in the full dictionary.
    reader = catalog or WordCatalog()
    for task in delta["reviewed"]:
        if task["lang"] in ("en", "fr", "ru", "uz"):
            rows, partial = reader.lookup("en", task["en"])
            base = [r for r in rows if r["conceptId"] == task["id"]]
            if partial or len(base) != 1 or base[0]["terms"].get(task["lang"]):
                raise ValueError("Existing or unresolved detailed entry: " + ticket(task))
    write_once(dest, delta)
    return dest


def local_matches(lang, word, root):
    from wordbricks import search_key
    result = []
    for path in sorted((root/"reviewed").glob("WB-????-??-??-?.json"))[-240:]:
        doc = read(path)
        if doc.get("dataset") != DIGEST:
            continue
        for entry in doc["reviewed"]:
            if entry["lang"] not in LIMITS:
                continue
            terms = {"en":entry["en"], "ru":entry["ru"], entry["lang"]:entry["value"]}
            if lang in terms and search_key(terms[lang]) == search_key(word):
                result.append({"terms":terms, "sense":entry["sense"], "local":True})
    return result


def invitation(root):
    return root / "pool" / monday().isoformat() / "invite.json"


def enabled(root):
    config = root/"slot.json"
    if config.exists():
        slot = read(config,128)
        if slot is None:
            return None
        if slot == POOL:
            return POOL if invitation(root).is_file() else None
        if isinstance(slot,str) and slot in TEAM:
            return slot
        raise ValueError("Invalid participant slot")


def tick(root, paused=lambda: False, *, checkpoint=lambda: None):
    def boundary():
        checkpoint()
        return paused()

    slot = enabled(root)
    if not slot or boundary():
        return ""
    if slot == POOL:
        from pool_link import tick as run_pool
        return run_pool(root, boundary, checkpoint)
    batch = plan(Dictionary(checkpoint=checkpoint), monday())[slot]
    report = work(batch, root, paused=boundary)
    if report is None:
        return ""
    items = report["items"]
    directory = exchange(root)
    if items and directory and not boundary():
        write_once(directory / filename(batch), report)
    return f"Партия {slot}  ·  найдено {sum(bool(i) for i in items)} из {len(items)}" if items else "Нет заданий на эту неделю"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan","run","check","approve","receive","share","unshare","review"])
    parser.add_argument("slot", choices=list(TEAM))
    parser.add_argument("--week", type=date.fromisoformat, default=monday())
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--reviewer", choices=list(TEAM))
    parser.add_argument("--peer", type=Path)
    parser.add_argument("--file", type=Path)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--decisions", type=Path)
    args = parser.parse_args()
    if args.command == "review":
        if not args.reviewer or not args.draft or args.peer or args.slot == args.reviewer:
            parser.error("Provide --draft and a different --reviewer")
    elif args.reviewer or args.peer:
        if args.command not in ("check","approve") or not (args.reviewer and args.peer):
            parser.error("Use both --reviewer and --peer with check or approve")
    if args.command == "unshare":
        (ROOT/"exchange.json").unlink(missing_ok=True)
        return
    if args.command == "share":
        folder = args.folder
        if not folder or folder.is_symlink() or not folder.is_dir() or enabled(ROOT) != args.slot:
            parser.error("Select the participant in the app and supply a dedicated existing folder")
        save_result(ROOT/"exchange.json", encode(str(folder.resolve())))
        print("Private exchange folder configured")
        return
    if not START <= args.week <= monday():
        parser.error("Week outside pilot")
    batch = plan(Dictionary(), args.week)[args.slot]
    if args.command == "receive":
        source = args.file
        if not source:
            folder = exchange(ROOT)
            if not folder:
                parser.error("Use --file or configure a private exchange folder")
            source = folder/filename(batch)
        print(receive(batch, ROOT, source))
        return
    if args.command == "plan":
        print(encode(batch).decode())
        return
    path = ROOT / filename(batch)
    if args.command == "run":
        report = work(batch, ROOT)
        print(path, "found", sum(bool(item) for item in report["items"]), "of", len(report["items"]))
        return
    if not args.draft:
        parser.error("Provide independent --draft")
    if args.command == "review":
        result = review(batch, args.reviewer, read(args.draft))
        dest = ROOT/"opinions"/f"WB-{args.week}-{args.slot}-by-{args.reviewer}.json"
        write_once(dest, result)
        print(dest)
        return
    candidates = verify(batch, read(path), read(args.draft),
                        peer=read(args.peer) if args.peer else None, reviewer=args.reviewer)
    if args.command == "check":
        print(encode(candidates).decode())
    elif args.decisions:
        print(approve(batch, candidates, read(args.decisions), ROOT))
    else:
        parser.error("Explicit --decisions required")


if __name__ == "__main__":
    main()
