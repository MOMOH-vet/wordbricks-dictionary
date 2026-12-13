"""Public, data-only issue format. No credentials or automatic submissions."""
import collections
import json
import re
import urllib.parse
import urllib.request
from wordbricks import VERSION, LANG, Dictionary, audit, encode, sha, key

REPO = "MOMOH-vet/wordbricks-dictionary"
TITLE = "WordBricks pilot v1"


def report(book, block):
    result = audit(book, block)
    return {"version": VERSION, "block": block, "sha256": sha(encode(result))}


def issue_url(result):
    return "https://github.com/" + REPO + "/issues/new?" + urllib.parse.urlencode(
        {"title": TITLE, "body": encode(result).decode()})


def ballot(book, item, language, translation):
    # Accept a proposed single word for a known sense, never a command or URL.
    if not LANG.fullmatch(language) or not 1 <= len(translation) <= 64:
        raise ValueError("Invalid language or length")
    if not translation[0].isalpha() or any(not c.isalpha() and c not in "'’ʻʼ-" for c in translation):
        raise ValueError("Use a single word")
    if not any(r["conceptId"] == item for r in book.rows):
        raise ValueError("Unknown concept")
    return {"version": VERSION, "conceptId": item, "language": language,
            "translation": key(translation), "license": "CC-BY-SA-4.0"}


def tally(book, issues):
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
            if len(body) > 1024:
                raise ValueError()
            message = json.loads(body)
            if not isinstance(message, dict):
                raise ValueError()
            if "block" in message:
                block = message["block"]
                if type(block) is not int or not 0 <= block < 32:
                    raise ValueError()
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
        counts = collections.Counter(v for v in group.values() if v)
        if not counts:
            continue
        best, count = counts.most_common(1)[0]
        review.append({"conceptId": concept, "language": lang, "counts": dict(counts),
                       "candidate": best if count >= 3 and count * 2 > sum(counts.values()) else None})
    return {"verifiedReports": {k: len(v) for k,v in audits.items()},
            "reviewOnly": review, "invalid": rejected}


def public_issues():
    for page in range(1, 6):
        path = f"https://api.github.com/repos/{REPO}/issues?state=open&per_page=100&page={page}"
        with urllib.request.urlopen(path, timeout=20) as response:
            data = response.read(8_000_001)
        if len(data) > 8_000_000:
            raise ValueError("Page too large")
        rows = json.loads(data)
        yield from rows
        if len(rows) < 100:
            return
    raise ValueError("Review queue too large. Refusing partial tally.")


if __name__ == "__main__":
    print(json.dumps(tally(Dictionary(), public_issues()), ensure_ascii=False, indent=2))
