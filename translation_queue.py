"""Opt-in, local review queue. No network, model, project code or volunteer jobs."""
from collections import Counter, defaultdict
from pathlib import Path
import re

import instance
from local_catalog import encode, sha, staged_result
from shared_library import (ID, LOCALE, MAX_BYTES, MAX_ENTRIES, check, checked_pair, label, read_json)

FORMAT = "wordbricks.translation-queue.v1"
# Exclude obvious personal values as well as deliberately protected keys.
# Authors must still select only public interface resources and review each proposal.
PRIVATE = re.compile(r"@|://|(?:\+?\d[ ().-]*){8,}|[a-zA-Z0-9_-]{32,}|(?:^|\s)(?:[A-Za-z]:\\|/Users/|/home/)")
PROTECTED = re.compile(r"(?i)^(?:name|private|secret|token|password|user_data)(?:_|$)|api[_-]?key|access[_-]?token")


def owner(folder, source):
    return sha(encode([str(Path(folder).resolve()), str(Path(source).resolve())]))


def resource(source):
    return sha(encode(str(Path(source).resolve())))


def location(folder, source):
    return instance.home() / "translation-queues" / (owner(folder, source)+".json")


def _scope(key, raw):
    return sha(encode(raw.get("@"+key)))


def _allowed(key, original):
    if not key or not isinstance(original, str) or PROTECTED.search(key) or PRIVATE.search(original):
        return False
    try:
        label(key)
        checked_pair(original, original)
    except ValueError:
        return False
    return True


def _items(report, raw, names, library):
    candidates = {}
    rows = {}
    for row in report["rows"]:
        key, text, target = row["id"], row["original"], row["locale"]
        if (row["kind"] in ("key","project","shared","authored","name")
                or text in names or "unsupported" in row["issues"] or not _allowed(key, text)):
            continue
        slot = text, target
        if slot not in candidates:
            hits = library.find(report["source"], text, target)
            candidates[slot] = [hit["id"] for hit in hits if hit["value"] is not None]
        choices = candidates[slot]
        missing = row["kind"] == "original"
        if not missing and len(choices) < 2 and "context" not in row["issues"]:
            continue
        if key not in rows:
            rows[key] = dict(original=text, contextSha256=_scope(key, raw), targets={})
        rows[key]["targets"][target] = dict(reason="missing" if missing else "context",
                                            choices=choices)
    return rows


def load(path):
    data = read_json(path)
    def digest(value):
        return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
    check(isinstance(data, dict) and set(data) == {"format","owner","resource","source","items","sha256"}
          and data["format"] == FORMAT and isinstance(data["items"], dict)
          and len(data["items"]) <= MAX_ENTRIES
          and digest(data["owner"]) and digest(data["resource"])
          and isinstance(data["source"], str) and LOCALE.fullmatch(data["source"])
          and data["sha256"] == sha(encode({k:v for k,v in data.items() if k != "sha256"})),
          "Invalid or edited local queue")
    for key, item in data["items"].items():
        check(isinstance(item, dict) and set(item) == {"original","contextSha256","targets"}
              and _allowed(key, item["original"]) and digest(item["contextSha256"])
              and isinstance(item["targets"], dict) and 0 < len(item["targets"]) <= 128,
              "Invalid queued label")
        for code, task in item["targets"].items():
            check(LOCALE.fullmatch(code) and code != data["source"] and isinstance(task, dict)
                  and set(task) == {"reason","choices"} and task["reason"] in ("missing","context")
                  and isinstance(task["choices"], list)
                  and all(isinstance(k, str) and ID.fullmatch(k) for k in task["choices"]),
                  "Invalid translation task")
    return data


def _destination(path, folder):
    path = Path(path).absolute()
    check(path.suffix == ".json" and not path.is_symlink() and not path.parent.is_symlink()
          and not path.resolve().is_relative_to(folder.resolve()),
          "Keep the private queue outside the project")
    return path


def _lock(path):
    return instance.exclusive(instance.home() / "locks" / ("queue-" + sha(encode(str(path.resolve())))[:2]+".lock"))


def disable(folder, source):
    """Only the desktop's generated document can be removed after an explicit user action."""
    path = _destination(location(folder, source), folder)
    with _lock(path) as acquired:
        check(acquired and load(path)["owner"] == owner(folder, source), "Check local queue")
        path.unlink()


def refresh(folder, source, path, *, authored=(), bindings=None, library=None, expected_revision=None):
    """Replace this source's pending set. Removed and translated keys disappear on refresh."""
    import project
    from shared_library import bundled
    check(source is not None, "Choose a file of original interface labels")
    path = _destination(path, folder)
    identity = owner(folder, source)
    with _lock(path) as acquired:
        check(acquired, "Queue already in use")
        before = load(path) if path.exists() else None
        check(before is None or before["owner"] == identity, "Use a separate queue for each source")
        def snapshot():
            return project._snapshot(folder, source, authored, bindings, library)
        config, labels, raw, host, shared, revision = snapshot()
        check(expected_revision is None or expected_revision == revision, "Review changed, refresh the queue")
        report = project.report(config, source, labels, raw, host, shared=shared)
        items = _items(report, raw, config.get("names",{}), shared.library if shared else bundled())
        result = dict(format=FORMAT, owner=identity, resource=resource(source), source=report["source"], items=items)
        result["sha256"] = sha(encode(result))
        data = encode(result)
        check(len(items) <= MAX_ENTRIES and len(data) <= MAX_BYTES, "Choose a smaller interface resource")
        if before != result:
            with staged_result(path, data) as tmp:
                check(snapshot()[-1] == revision and _destination(path,folder) == path,
                      "Project changed during queue refresh")
                if before is None:
                    path.hardlink_to(tmp)
                else:
                    check(load(path) == before, "Queue changed during refresh")
                    tmp.replace(path)
    totals = Counter(issue["reason"] for row in items.values() for issue in row["targets"].values())
    return dict(keys=len(items), missing=totals["missing"], context=totals["context"],
                changed=before != result, sha256=result["sha256"])


def pending(paths):
    """Group identical requests for triage, keeping the original keys and distinct meanings separate."""
    groups = defaultdict(list)
    seen = set()
    for path in paths:
        doc = load(path)
        check(doc["owner"] not in seen, "Repeated project resource")
        seen.add(doc["owner"])
        for key, item in doc["items"].items():
            for target, task in item["targets"].items():
                group = doc["source"], target, item["original"]
                groups[group].append(dict(resource=len(seen), key=key, reason=task["reason"],
                                          contextSha256=item["contextSha256"], choices=task["choices"]))
    rows = [dict(source=src, target=target, original=text,
                 resources=len({r["resource"] for r in uses}), uses=uses)
            for (src,target,text),uses in groups.items()]
    rows.sort(key=lambda r:(-r["resources"],-len(r["uses"]),r["source"],r["target"],r["original"]))
    return dict(resources=len(seen), unique=len(rows), shared=sum(r["resources"]>1 for r in rows), rows=rows)


def selected(path, source_file, source, raw, selection, targets):
    """Only promote manually chosen meanings still matching this resource and its ARB context."""
    doc = load(path)
    check(doc["source"] == source and doc["resource"] == resource(source_file),
          "Choose the original resource for this queue")
    for key in selection:
        row = doc["items"].get(key)
        check(row and raw.get(key) == row["original"] and _scope(key,raw) == row["contextSha256"]
              and _allowed(key,raw[key]) and set(targets) <= row["targets"].keys(),
              "Check the selected source, context and target languages")
