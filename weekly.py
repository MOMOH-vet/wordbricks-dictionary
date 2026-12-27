"""Small deterministic dictionary pilot. Only public, pinned words enter the network."""
import argparse
from http_body import checked_body
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import ssl
import sys
import urllib.parse
import urllib.request

from contribute import unique_keys
from wordbricks import CACHE, DIGEST, Dictionary, _NoRedirect, encode, key, save_result, sha, staged_result

ROOT = CACHE / "weekly"
START = date(2026, 12, 14)
ZONE = timezone(timedelta(hours=5))
POOL = "pool"
CLOUD = "cloud"
# Each member has an agreed slot. Changing a roster starts a different plan.
TEAM = ("1", "2")
# A review-only computer must not change the two collectors' assignments.
REVIEWERS = (*TEAM, "3")
SCHEDULE = Path(__file__).resolve().parent / "catalog" / "weekly-v1.json"
SCHEDULE_URL = "https://raw.githubusercontent.com/MOMOH-vet/wordbricks-dictionary/main/catalog/weekly-v1.json"
SCHEDULE_SIZE = 16384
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
    try:
        data = json.loads(raw, object_pairs_hook=unique_keys)
    except RecursionError as exc:
        raise ValueError("Nested input") from exc
    # Decoder recursion limits vary across Python builds. Local reports,
    # receipts and preferences have shallow, fixed structures.
    def check_depth(value, depth):
        if isinstance(value, (list, dict)):
            if depth > 12:
                raise ValueError("Nested input")
            for child in value.values() if isinstance(value, dict) else value:
                check_depth(child, depth + 1)
    check_depth(data, 1)
    return data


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


def language(code):
    return isinstance(code, str) and code not in ("en", "ru") and bool(re.fullmatch("[a-z]{2,3}", code))


def stages(document):
    if (not isinstance(document, dict) or set(document) != {"schema", "dataset", "stages"}
            or type(document["schema"]) is not int or document["schema"] != 1
            or document["dataset"] != DIGEST or not isinstance(document["stages"], list)
            or not 1 <= len(document["stages"]) <= 120):
        raise ValueError("Invalid schedule")
    parsed = []
    for row in document["stages"]:
        if (not isinstance(row, dict) or set(row) != {"from", "limits"}
                or not isinstance(row["from"], str)):
            raise ValueError("Invalid schedule stage")
        begin, limits = date.fromisoformat(row["from"]), row["limits"]
        if (begin.isoformat() != row["from"] or begin.weekday() != 0
                or (begin <= parsed[-1][0] if parsed else begin != START)
                or not isinstance(limits, dict) or len(limits) > 8
                or any(not language(k) or type(n) is not int or n < 1 for k,n in limits.items())
                or sum(limits.values()) > 32):
            raise ValueError("Invalid week or language limits")
        parsed.append((begin, dict(sorted(limits.items()))))
    return parsed


def schedule(root, *, refresh=False):
    """Only append verified stages. A bad update must never replace the last good plan."""
    current = stages(read(SCHEDULE, SCHEDULE_SIZE))
    path = root / SCHEDULE.name
    if path.exists():
        cached = stages(read(path, SCHEDULE_SIZE))
        if cached[:len(current)] == current:
            current = cached
        elif current[:len(cached)] != cached:
            raise ValueError("Conflicting schedules")
    if refresh:
        doc = get_json(SCHEDULE_URL, SCHEDULE_SIZE)
        received = stages(doc)
        if received[:len(current)] != current:
            raise ValueError("Schedule rollback or rewrite")
        if len(received) > len(current):
            save_result(path, encode(doc))
        current = received
    return current


def allocation(week, program):
    # Advance only active languages by their actual earlier quotas.
    offsets, active = {}, {}
    for index, (start, limits) in enumerate(program):
        if start > week:
            break
        end = min(week, program[index+1][0]) if index+1 < len(program) else week
        elapsed = (end - start).days // 7
        for code, count in limits.items():
            offsets[code] = offsets.get(code, 0) + elapsed * count
        active = limits
    return active, offsets


def plan(book, week, team=None, *, program=None, reverse=False):
    if book.digest != DIGEST or week != monday(week) or week < START:
        raise ValueError("Wrong dataset or week")
    limits, offsets = allocation(week, program or stages(read(SCHEDULE, SCHEDULE_SIZE)))
    terms, seen = {}, set()
    for row in book.rows:
        cid, src, dst = row["conceptId"], row["sourceLanguage"], row["targetLanguage"]
        seen.update(((cid, src), (cid, dst)))
        if src == "en" and dst == "ru" and re.fullmatch("[a-z]{3,28}", row["word"]):
            terms[cid] = dict(id=cid, en=row["word"], ru=row["translation"], sense=row["sense"])
    jobs = []
    for lang, count in limits.items():
        priority = FIRST.get(lang, [])
        choices = sorted((cid for cid in terms if (cid, lang) not in seen),
                         key=lambda cid: (priority.index(cid) if cid in priority else len(priority),
                                          "(noun)" not in terms[cid]["sense"], sha(cid.encode())))
        if reverse:
            choices.reverse()
        jobs.extend(dict(terms[cid], lang=lang) for cid in choices[offsets[lang]:offsets[lang]+count])
    roster = team if team is not None else {slot: tuple(limits) for slot in TEAM}
    slots = distribute(jobs, roster)
    digest = sha(encode([DIGEST, week.isoformat(), roster, slots]))
    return {k: dict(schema=1, week=week.isoformat(), dataset=DIGEST, slot=k,
                    plan=digest, tasks=rows) for k, rows in slots.items()}


def get_json(url, limit):
    request = urllib.request.Request(url, headers={
        "User-Agent": "WordBricks-Dictionary/0.10 (https://github.com/MOMOH-vet/wordbricks-dictionary)",
        "Accept-Encoding": "identity"})
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
                                         urllib.request.HTTPSHandler(context=context))
    with opener.open(request, timeout=20) as response:
        if response.getheader("Content-Encoding", "identity") != "identity":
            raise ValueError("Unexpected encoding")
        raw = checked_body(response, limit)
    if len(raw) > limit:
        raise ValueError("Oversize reference")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    except RecursionError as exc:
        raise ValueError("Nested reference") from exc


def wikidata(titles, languages):
    if (not 1 <= len(titles) <= 32 or any(not re.fullmatch("[A-Z][a-z]{2,27}", t) for t in titles)
            or not 1 <= len(languages) <= 8 or not all(c=="ru" or language(c) for c in languages)):
        raise ValueError("Invalid titles or languages")
    args = dict(action="wbgetentities", sites="enwiki", titles="|".join(sorted(set(titles))),
                props="labels|info", languages="|".join(["en","ru",*sorted(set(languages)-{"ru"})]), format="json")
    reply = get_json(API + "?" + urllib.parse.urlencode(args), 256 * 1024)
    if reply.get("success") != 1 or len(reply["entities"]) > len(titles):
        raise ValueError("Reference unavailable")
    return reply["entities"]


def term(value):
    return (isinstance(value, str) and 1 <= len(value) <= 64 and value[0].isalpha()
            and all(c.isalpha() or c in "'’ʻʼ- " for c in value) and value.strip() == value)


def collect(batch, fetch=None):
    """Exact English and Russian anchors restrict a proposal to the intended sense."""
    jobs = batch["tasks"]
    titles = [j["en"].capitalize() for j in jobs]
    source = fetch or (lambda titles: wikidata(titles, {j["lang"] for j in jobs}))
    entities = source(titles) if jobs else {}
    output = []
    for task in jobs:
        matches = []
        for qid, entry in entities.items():
            if not re.fullmatch("Q[1-9][0-9]{0,11}", qid) or entry.get("id") != qid:
                continue
            labels = {k: v["value"] for k, v in entry.get("labels", {}).items()
                      if v.get("language") == k and term(v.get("value"))}
            anchors = ("en",) if task.get("kind") in ("base","form") and task["lang"]=="ru" else ("en","ru")
            if any(key(labels.get(k, "")) != key(task[k]) for k in anchors):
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
    with staged_result(dest, data) as temp:
        try:
            os.link(temp, dest)
        except FileExistsError:
            if encode(read(dest)) != data:
                raise ValueError("Conflicting data for this assignment")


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


def work(batch, root, fetch=None, paused=lambda: False):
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
    if reviewer not in REVIEWERS or batch["slot"] == reviewer:
        raise ValueError("Choose a different reviewer")
    check_draft(batch, proposed)
    return dict(assignment=sha(encode(batch)), reviewer=reviewer, answers=proposed)


def verify(batch, report, proposed=None, fetch=None, *, opinions=()):
    """Compare blind answers with a fresh reference. Neither the collector nor the source votes."""
    validate(batch, report)
    answers = {}
    if proposed is not None:
        check_draft(batch, proposed)
        answers["local"] = proposed
    for reviewer, peer in opinions:
        if (reviewer in answers or not isinstance(peer, dict)
                or peer != review(batch, reviewer, peer.get("answers"))):
            raise ValueError("Duplicate reviewer or wrong assignment")
        answers[reviewer] = peer["answers"]
    if not answers:
        raise ValueError("Provide at least one independent opinion")
    return compare(batch, report, answers, fetch)


def compare(batch, report, answers, fetch=None):
    """Use the same fresh reference and disagreement rules for both transports."""
    validate(batch, report)
    for draft in answers.values():
        check_draft(batch, draft)
    reference = collect(batch, fetch)
    ready, deferred, conflicts = [], {}, []
    checks = {name: {"answered": len(draft), "matched": 0, "different": 0}
              for name, draft in answers.items()}
    for task, remote, known in zip(batch["tasks"], report["items"], reference["items"]):
        name = ticket(task)
        votes = {who: draft[name] for who, draft in answers.items() if name in draft}
        if len(set(votes.values())) > 1:
            conflicts.append(name)
        if not known or not remote:
            deferred[name] = "missing_source"
            continue
        if known["qid"] != remote["qid"] or known["value"] != remote["value"]:
            deferred[name] = "source_changed"
            continue
        for who, choice in votes.items():
            checks[who]["matched" if choice == known["value"] else "different"] += 1
        if any(choice != known["value"] for choice in votes.values()):
            deferred[name] = "disagreement"
        elif len(votes) < 2:
            deferred[name] = "needs_review"
        else:
            ready.append({**task, **known, "reviewers": sorted(votes)})
    return {"assignment": report["assignment"], "ready": ready, "deferred": deferred,
            "checks": checks, "reviewerConflicts": conflicts}


def approve(batch, comparison, decisions, root, catalog=None):
    """Explicit editor decisions, after source and sense checks. Never mutate the release."""
    if comparison["assignment"] != sha(encode(batch)):
        raise ValueError("Wrong comparison")
    allowed = {ticket(t): t for t in comparison["ready"] if len(set(t["reviewers"])) >= 2}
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
    from core_library import bundled
    for task in delta["reviewed"]:
        if task.get("kind") in ("base","form"):
            raise ValueError("New concepts require independent editorial classification")
        if task["lang"] in ("en", "fr", "ru", "uz"):
            if catalog is None:
                rows = bundled().lookup("en", task["en"], concept_id=task["id"])
                partial = False
            else:
                rows, partial = catalog.lookup("en", task["en"])
            base = [r for r in rows if r["conceptId"] == task["id"]]
            if partial or len(base) != 1 or base[0]["terms"].get(task["lang"]):
                raise ValueError("Existing or unresolved detailed entry: " + ticket(task))
    write_once(dest, delta)
    return dest


def reviewed(root, on_error=None):
    for path in sorted((root/"reviewed").glob("WB-????-??-??-*.json"))[-240:]:
        try:
            doc = read(path)
            if doc["dataset"] != DIGEST:
                continue
            rows = doc["reviewed"]
            if filename(doc) != path.name or not isinstance(rows, list) or not 1 <= len(rows) <= 32:
                raise ValueError("Invalid local supplement")
            for row in rows:
                if (not isinstance(row, dict) or not language(row["lang"]) or not term(row["value"])
                        or not all(isinstance(row[k], str) and row[k] for k in ("en", "ru", "sense"))):
                    raise ValueError("Invalid local entry")
        except (KeyError, TypeError, OSError, ValueError) as exc:
            if on_error:
                on_error(exc)
                on_error = None
            continue
        yield from rows


def local_matches(lang, word, root):
    from wordbricks import search_key
    result = []
    for entry in reviewed(root):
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
        if slot == CLOUD:
            return CLOUD
        if isinstance(slot,str) and slot in TEAM:
            return slot
        raise ValueError("Invalid participant slot")


def resume_scope(root):
    """Changing the profile or what it shares needs a new explicit start."""
    slot = enabled(root)
    destination = None
    if slot == POOL:
        destination = read(invitation(root), 4096)
    elif slot == CLOUD:
        import cloud
        destination = cloud.scope()
    elif slot and (root / "exchange.json").exists():
        destination = read(root / "exchange.json", 4096)
    # Keep paths and invitation material out of the preference file.
    return sha(encode([str(root.resolve()), slot, destination]))


def headings(program, week):
    def codes(limits):
        return " · ".join(code.upper() for code in limits) or "нет заданий"
    current, _ = allocation(week, program)
    lines = ["Сбор слов  ·  " + codes(current)]
    for start, limits in program:
        if start > week:
            lines.append(f"С {start:%d.%m.%Y}  ·  " + codes(limits))
            break
    return "\n".join(lines)


def tick(root, paused=lambda: False, *, checkpoint=lambda: None, scope=None, refresh=True, review=None, turbo=False, effort=1, count=None):
    def boundary():
        checkpoint()
        return paused()

    slot = enabled(root)
    if not slot or boundary():
        return ""
    changed = "Изменились настройки помощи. Проверьте их и включите помощь заново."
    if scope is not None and scope != resume_scope(root):
        return changed
    if slot == CLOUD:
        import cloud
        return cloud.tick(root, boundary, checkpoint, review=review, scope=scope, turbo=turbo, effort=effort, count=count)
    program = schedule(root, refresh=refresh)
    if boundary():
        return ""
    if scope is not None and scope != resume_scope(root):
        return changed
    if slot == POOL:
        from pool_link import tick as run_pool
        return run_pool(root, boundary, checkpoint, program, review=review)
    week = monday()
    batch = plan(Dictionary(checkpoint=checkpoint), week, program=program)[slot]
    report = work(batch, root, paused=boundary)
    if report is None:
        return ""
    items = report["items"]
    directory = exchange(root)
    if items and directory:
        if boundary():
            return ""
        if scope is not None and scope != resume_scope(root):
            return changed
        write_once(directory / filename(batch), report)
    codes = " ".join(sorted({task["lang"].upper() for task in batch["tasks"]}))
    if not items:
        return "Нет заданий на эту неделю"
    where = "В общей папке" if directory else "Сохранено на ПК"
    return f"Партия {slot}  ·  {codes}  ·  найдено {sum(bool(i) for i in items)} из {len(items)}  ·  {where}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan","run","check","approve","receive","share","unshare","review","receipts"])
    parser.add_argument("slot", nargs="?", choices=list(TEAM))
    parser.add_argument("--week", type=date.fromisoformat, default=monday())
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--reviewer", action="append", choices=REVIEWERS, default=[])
    parser.add_argument("--peer", action="append", type=Path, default=[])
    parser.add_argument("--pool", action="store_true", help="Use this coordinator's private inbox and paired reviews")
    parser.add_argument("--explain", action="store_true",
                        help="Show agreement counts and reasons for deferred words")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--decisions", type=Path)
    args = parser.parse_args()
    if args.command == "receipts":
        if (args.slot or args.week != monday(args.week) or not START <= args.week <= monday()
                or args.pool or args.draft or args.reviewer or args.peer or args.explain
                or args.file or args.folder or args.decisions):
            parser.error("Use receipts [--week YYYY-MM-DD] with a pilot Monday")
        import cloud_stream
        summary = cloud_stream.receipt_summary(ROOT,args.week)
        if (ROOT/"expressions").exists():
            summary["expressions"] = cloud_stream.receipt_summary(ROOT,args.week,expressions=True)
        print(encode(summary).decode())
        return
    if not args.slot:
        parser.error("Specify a participant slot")
    if args.explain and args.command != "check":
        parser.error("Use --explain with check")
    if args.pool and (args.command not in ("check", "approve") or args.draft or args.reviewer or args.peer):
        parser.error("Use --pool only with check or approve, without manual opinions")
    if args.command == "review":
        if len(args.reviewer) != 1 or not args.draft or args.peer or args.slot in args.reviewer:
            parser.error("Provide --draft and a different --reviewer")
    elif args.command in ("check", "approve"):
        if (len(args.reviewer) != len(args.peer) or len(set(args.reviewer)) != len(args.reviewer)
                or args.slot in args.reviewer):
            parser.error("Pair each --peer with one distinct --reviewer other than the collector")
        count = len(args.peer) + int(args.draft is not None)
        if not args.pool and (not count or (args.command == "approve" and count < 2)):
            parser.error("Provide independent answers. Approval requires two reviewers")
        if args.command == "approve" and not args.decisions:
            parser.error("Explicit --decisions required")
    elif args.reviewer or args.peer:
        parser.error("Use --reviewer and --peer with check or approve")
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
    program = schedule(ROOT, refresh=args.command != "review")
    if args.pool:
        from pool import Queue
        queue = Queue(Dictionary(), args.week, program=program)
        batch = queue.original[args.slot]
    else:
        batch = plan(Dictionary(), args.week, program=program)[args.slot]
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
    if args.command == "review":
        reviewer = args.reviewer[0]
        result = review(batch, reviewer, read(args.draft))
        dest = ROOT/"opinions"/f"WB-{args.week}-{args.slot}-by-{reviewer}.json"
        write_once(dest, result)
        print(dest)
        return
    if args.pool:
        comparison = queue.compare(args.slot, ROOT / "incoming")
    else:
        opinions = [(number, read(path)) for number, path in zip(args.reviewer, args.peer)]
        comparison = verify(batch, read(path), read(args.draft) if args.draft else None, opinions=opinions)
    if args.command == "check":
        print(encode(comparison if args.explain else comparison["ready"]).decode())
    else:
        print(approve(batch, comparison, read(args.decisions), ROOT))


if __name__ == "__main__":
    main()
