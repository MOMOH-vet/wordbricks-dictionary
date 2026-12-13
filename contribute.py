"""Public, data-only issue format. No credentials or automatic submissions."""
import collections
import json
import re
import urllib.parse
from wordbricks import VERSION, DIGEST, LANG, Dictionary, audit, encode, sha, key, download

from diagnostics import REPO
TITLE = "WordBricks pilot v1"


def report(book, block):
    result = audit(book, block)
    return {"version": VERSION, "block": block, "sha256": sha(encode(result))}


def issue_url(result):
    return "https://github.com/" + REPO + "/issues/new?" + urllib.parse.urlencode(
        {"title": TITLE, "body": encode(result).decode()})


def ballot(book, item, language, translation):
    # Accept a proposed single word for a known sense, never a command or URL.
    if not isinstance(translation, str) or not LANG.fullmatch(language) or not 1 <= len(translation) <= 64:
        raise ValueError("Invalid language or length")
    if not translation[0].isalpha() or any(not c.isalpha() and c not in "'’ʻʼ-" for c in translation):
        raise ValueError("Use a single word")
    if not any(r["conceptId"] == item for r in book.rows):
        raise ValueError("Unknown concept")
    return {"version": VERSION, "conceptId": item, "language": language,
            "translation": key(translation), "license": "CC-BY-SA-4.0"}


def tasks(book, block):
    """Stable ordering within one pinned version. No remote task instructions."""
    gaps = audit(book, block)["missingReverse"]
    return [{"version": VERSION, "dataset": DIGEST, "block": block,
             "conceptId": cid, "source": dst, "target": src}
            for cid, src, dst in gaps]


def decision(book, block, item, answer):
    if type(item) is not int or item < 0 or answer not in ("allow", "exclude", "unsure"):
        raise ValueError("Invalid review")
    rows = tasks(book, block)
    if item >= len(rows):
        raise ValueError("Unknown item")
    return {**rows[item], "item": item, "decision": answer}


def review_cli(book, args):
    rows = tasks(book, args.block)
    if args.decision is not None and args.item is None:
        raise ValueError("Select --item from this block first")
    if args.item is not None and not 0 <= args.item < len(rows):
        raise ValueError("Unknown item")
    by_key = {(r["conceptId"], r["targetLanguage"], r["sourceLanguage"]): r for r in book.rows}
    print("Review the proposed reverse direction in this sense. Missing may be intentional.")
    for i, task in enumerate(rows):
        if args.item is not None and i != args.item:
            continue
        cid, src, dst = (task[k] for k in ("conceptId", "source", "target"))
        original = by_key[cid, src, dst]
        print(i, cid, src, original["translation"], "->", dst, original["word"], original.get("sense", ""))
    if args.decision:
        message = decision(book, args.block, args.item, args.decision)
        print(encode(message).decode())
        print("Nothing sent. Optional public GitHub draft:", issue_url(message))


def verify_issue(book, number):
    if type(number) is not int or number < 1:
        raise ValueError("Invalid issue number")
    path = f"https://api.github.com/repos/{REPO}/issues/{number}"
    issue = json.loads(download(path, 200_000))
    if issue.get("number") != number:
        raise ValueError("Wrong issue")
    result = tally(book, [issue])
    if not any(result[k] for k in ("verifiedReports", "reviewOnly", "directions")):
        raise ValueError("No valid open contribution found")
    return f"#{number} is a valid open submission. Eligible for tally. No publication implied."


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Repeated fields")
    return obj


def majority(group, uncertainty=None):
    counts = collections.Counter(v for v in group.values() if v)
    best, count = counts.most_common(1)[0] if counts else (None, 0)
    return {"counts": dict(counts), "conflicts": sum(v is None for v in group.values()),
            "candidate": best if best != uncertainty and count >= 3 and count * 2 > sum(counts.values()) else None}


def tally(book, issues):
    decisions = collections.defaultdict(dict)
    audits = collections.defaultdict(set)
    votes = collections.defaultdict(dict)
    expected = {}
    rejected = 0
    for issue in issues:
        if issue.get("title") != TITLE or "pull_request" in issue or issue.get("state") != "open":
            continue
        user = issue.get("user") or {}
        actor = user.get("id")
        if type(actor) is not int or actor <= 0 or user.get("type") != "User":
            continue
        body = issue.get("body") or ""
        try:
            if not isinstance(body, str) or len(body) > 1024:
                raise ValueError()
            message = json.loads(body, object_pairs_hook=unique_keys)
            if not isinstance(message, dict):
                raise ValueError()
            if "block" in message:
                block = message["block"]
                if type(block) is not int or not 0 <= block < 32:
                    raise ValueError()
                if "decision" in message:
                    item, answer = message["item"], message["decision"]
                    if message != decision(book, block, item, answer):
                        raise ValueError()
                    group = decisions[(block, item)]
                    if group.setdefault(actor, answer) != answer:
                        group[actor] = None
                    continue
                if block not in expected:
                    expected[block] = report(book, block)
                if message != expected[block]:
                    raise ValueError()
                audits[block].add(actor)
            else:
                concept, lang, term = (message[k] for k in ("conceptId","language","translation"))
                if message != ballot(book, concept, lang, term):
                    raise ValueError()
                group = votes[(concept, lang)]
                if group.setdefault(actor, term) != term:
                    group[actor] = None  # conflicting submissions invalidate this vote
        except (ValueError, TypeError, KeyError, RecursionError):
            rejected += 1
    review = []
    for (concept, lang), group in sorted(votes.items()):
        if any(group.values()):
            review.append({"conceptId": concept, "language": lang, **majority(group)})
    directions = [{**tasks(book, block)[item], "item": item, **majority(group, "unsure")}
                  for (block, item), group in sorted(decisions.items())]
    return {"verifiedReports": {k: len(v) for k,v in audits.items()},
            "directions": directions, "reviewOnly": review, "invalid": rejected}


def public_issues():
    for page in range(1, 6):
        path = f"https://api.github.com/repos/{REPO}/issues?state=open&per_page=100&page={page}"
        data = download(path, 8_000_000)
        rows = json.loads(data)
        yield from rows
        if len(rows) < 100:
            return
    raise ValueError("Review queue too large. Refusing partial tally.")


if __name__ == "__main__":
    print(json.dumps(tally(Dictionary(), public_issues()), ensure_ascii=False, indent=2))
