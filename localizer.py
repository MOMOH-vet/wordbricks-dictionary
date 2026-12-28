"""WordBricks local authoring API. No account, model, network or background collection."""
from collections import Counter
from copy import deepcopy
import argparse
import json
from pathlib import Path
import sys

from local_catalog import encode, read_strings, sha, staged_result
from shared_library import (
    Bindings, Library, LOCALE, MAX_BYTES, MAX_ENTRIES, bind_key, bundled, check, checked_pair,
    compact, identifier, label, language, read_json,
)

REVIEW = "wordbricks.review.v1"
CORRECTION = "wordbricks.correction.v1"
LANGUAGE = "wordbricks.language.v1"
LABELS = "wordbricks.labels.v1"
EDITS = "wordbricks.labels.edits.v1"


def save_new(path, document):
    """Write a complete, new local JSON file. Never replace an existing review or product."""
    path = Path(path)
    check(path.suffix == ".json", "Choose a new JSON file")
    data = encode(document)
    check(len(data) <= MAX_BYTES, "Output exceeds library limit")
    with staged_result(path, data) as temp:
        path.hardlink_to(temp)
    return sha(data)


def merge(library, review):
    """Check the entire proposed change before approval, including parent references."""
    if isinstance(review, dict) and review.get("format") == CORRECTION:
        return _correct(library, review)
    check(isinstance(review, dict) and set(review) == {"format", "base", "languages", "entries"}
          and review["format"] == REVIEW and review["base"] == library.revision, "Stale or invalid review")
    entries, extra = review["entries"], review["languages"]
    check(isinstance(entries, dict) and 0 < len(entries) <= MAX_ENTRIES and isinstance(extra, dict),
          "Select at least one translation")
    document = library.document()
    for code, name in extra.items():
        language(code, name)
        check(code not in document["languages"], "Language already registered")
        document["languages"][code] = name
    additions = Counter()
    for key, row in entries.items():
        identifier(key)
        old = library.entry(key) if key.startswith("core.") else document["entries"].get(key)
        check(isinstance(row, dict) and isinstance(row.get("terms"), dict), "Missing terms")
        if old is not None:
            check({k:v for k,v in row.items() if k != "terms"} ==
                  {k:v for k,v in old.items() if k != "terms"}, "Different meaning requires its own ID")
            check(any(old["terms"][lang] == value for lang,value in row["terms"].items()
                      if lang in old["terms"]), "No matching source for an existing meaning")
        combined = deepcopy(old) if old is not None else {**row, "terms": {}}
        for lang, value in row["terms"].items():
            previous = combined["terms"].get(lang)
            if previous is not None:
                check(previous == value, "Conflicting approved translation: " + key + "/" + lang)
            else:
                additions[lang] += 1
                combined["terms"][lang] = value
        document["entries"][key] = compact(key, combined)
    check(extra.keys() <= additions.keys(), "Cannot register an empty language")
    return Library.parse(document), dict(additions)


def _review(library, entries, languages=None):
    proposal = dict(format=REVIEW, base=library.revision, languages=languages or {}, entries=entries)
    merge(library, proposal)
    return proposal


def collect(library, source, translations, selection, *, queue=None):
    """Extract only explicitly selected resource keys. Never copy paths, notes or other labels."""
    check(isinstance(selection, dict) and 0 < len(selection) <= MAX_ENTRIES and translations,
          "Provide a selection and approved translation files")
    languages = library.languages
    src, labels, raw = read_strings(Path(source), languages=languages)
    tables = {src: labels}
    for path in translations:
        code, rows, _ = read_strings(Path(path), languages=languages)
        check(code not in tables, "Repeated language")
        tables[code] = rows
    if queue:
        from translation_queue import selected
        selected(queue, source, src, raw, selection, tables.keys()-{src})
    entries = {}
    for key, spec in selection.items():
        label(key)
        check(isinstance(spec, dict) and "id" in spec and set(spec) <= {"id","kind","context","formOf"},
              "Select an ID, kind and meaning for each resource")
        unit = identifier(spec["id"])
        check(all(key in table for table in tables.values()), "Missing selected translation")
        row = {k:v for k,v in spec.items() if k != "id"}
        row["terms"] = {code:table[key] for code,table in tables.items()}
        check(entries.setdefault(unit, row) == row, "Selected keys disagree on their meaning")
    return _review(library, entries)


def dialogues(library, path, expected):
    """Propose only the coordinator's public, matched pairs for editorial review.

    The operator supplies a trusted report digest. This client never reads
    author, voter or queue state and cannot grant editorial approval.
    """
    from dialogue_pool import Dialogue
    from local_catalog import regular, unique_keys
    path = Path(path)
    check(regular(path, 64 * 1024), "Expected a local dialogue report")
    data = path.read_bytes()
    check(len(data) <= 64 * 1024 and sha(data) == expected, "Dialogue report checksum mismatch")
    report = json.loads(data.decode("utf8"), object_pairs_hook=unique_keys)
    queue = Dialogue()
    check(isinstance(report, dict) and set(report) == {
        "page","packets","totalPackets","positions","status","forEditorialReview"}
        and report["page"] == queue.week and report["totalPackets"] == len(queue.packets)
        and type(report["packets"]) is int and 0 <= report["packets"] <= len(queue.packets),
        "Wrong dialogue page or report")
    status, positions, rows = report["status"], report["positions"], report["forEditorialReview"]
    check(isinstance(status, dict) and status.keys() <= {"matched","waiting","abstained","different"}
          and all(type(n) is int and n >= 0 for n in status.values())
          and type(positions) is int and sum(status.values()) == positions
          and positions <= len(queue.sources) and isinstance(rows, list)
          and 2 * len(rows) <= status.get("matched",0), "Inconsistent dialogue counts")
    known, required = {}, {}
    for name, packet in queue.packets.items():
        answers = queue.proposals[name]["items"]
        for task, text in zip(packet["tasks"], answers, strict=True):
            key = task["id"]
            origin = known.setdefault(key, dict(id=key, en=task["en"], sense=task["sense"]))
            origin[task["lang"]] = text
            required.setdefault(key, set()).add(name)
    check(status.get("matched",0) <= len(known) + len(rows), "Missing matched dialogue pairs")
    proposed, selected = {}, set()
    for row in rows:
        check(isinstance(row, dict) and isinstance(row.get("id"), str)
              and row == known.pop(row["id"], None), "Unknown, changed or repeated dialogue")
        selected.update(required[row["id"]])
        key = "dialogue." + queue.week + "." + row["id"]
        unit = dict(kind="phrase", context=row["sense"], terms={c:row[c] for c in ("en","ru","fr")})
        if library.resolve(key, "en", row["en"], "ru") == row["ru"]:
            old = library.entry(key)
            if (old["context"] == unit["context"] and old["kind"] == unit["kind"]
                    and old["terms"].get("fr") == row["fr"]):
                continue
        proposed[key] = unit
    sizes = [len(packet["tasks"]) for packet in queue.packets.values()]
    check(len(selected) <= report["packets"] and
          report["packets"]*min(sizes) <= positions <= report["packets"]*max(sizes),
          "Incomplete dialogue packets")
    return _review(library, proposed) if proposed else None


def extend(library, pack):
    """Add a sparse, reviewed language column. Never infer a script or a model."""
    check(isinstance(pack, dict) and set(pack) == {"format","source","locale","nativeName","translations"}
          and pack["format"] == LANGUAGE, "Expected " + LANGUAGE)
    source, code, name = pack["source"], pack["locale"], pack["nativeName"]
    language(code, name)
    registry = library.languages
    check(source in registry and source != code and registry.get(code, name) == name,
          "Incompatible language pair")
    values = pack["translations"]
    check(isinstance(values, dict) and 0 < len(values) <= MAX_ENTRIES, "Missing translations")
    entries = {}
    for key, item in values.items():
        row = library.entry(identifier(key))
        check(isinstance(item, dict) and set(item) == {"original", "value"}
              and source in row["terms"] and item["original"] == row["terms"][source],
              "Stale or missing original: " + key)
        entries[key] = {**row, "terms": {source:item["original"], code:item["value"]}}
    return _review(library, entries, {} if code in registry else {code:name})


def approve(library, review, digest):
    check(sha(encode(review)) == digest, "Review changed after inspection")
    return merge(library, review)[0]


def lookup(library, source, text, target):
    """Keep word forms, lemma hints, full lines and different senses separate."""
    matches = library.find(source, text, target)
    hits = []
    if source in library.complete and target in library.complete and len(text) <= 256 and text.strip():
        hits = [row for row in library.core_hits(source, text, target) if target in row["terms"]]
    return {"matches":matches, "core":hits}


def inspect(library):
    """Availability is per meaning. Additional locales stay separate from the SDK UI registry."""
    rows = library.document()["entries"]
    for key in rows:
        if key.startswith("core."):
            rows[key] = library.entry(key)
    counts = Counter(lang for row in rows.values() for lang in row["terms"])
    return dict(revision=library.revision, entries=len(rows), kinds=dict(Counter(
        row["kind"] for row in rows.values())), languages={
            code:dict(nativeName=name, available=counts[code], missing=len(rows)-counts[code],
                      pilot=code not in library.complete)
            for code,name in library.languages.items()})


def suggest(library, source, target, *, core=False):
    """Show exact candidates to the author. A single hit is still not a binding."""
    code, labels, raw = read_strings(Path(source), languages=library.languages)
    check(target in library.languages and target != code, "Invalid target language")
    choices = {}
    for key, text in labels.items():
        if key.startswith("name_"):
            continue
        matches = library.find(code, text, target, include_core=core)
        if matches:
            choices[key] = [{**row, "binding":bind_key(key, row["id"], raw)} for row in matches]
    return dict(source=code, target=target, total=len(labels), choices=choices)


def prepare(library, source, bindings, targets, *, authored=()):
    """Compile just the bound keys. Return a complete pack or a report, never partial labels."""
    names = library.languages
    code, _, raw = read_strings(Path(source), languages=names)
    check(isinstance(targets, (list, tuple)) and targets and len(set(targets)) == len(targets)
          and all(lang in names and lang != code for lang in targets), "Choose distinct target languages")
    current = Bindings(library, bindings, raw)
    authors = {}
    for path in authored:
        lang, values, _ = read_strings(Path(path), languages=names)
        check(lang in targets and lang not in authors, "Choose one author file per requested language")
        authors[lang] = values
    report = dict(source=code, keys=len(current.keys), targets={}, ready=True)
    rows = {key:dict(id=unit, original=raw[key], terms={}) for key,unit in current.keys.items()}
    for lang in targets:
        missing, manual = [], 0
        for key, row in rows.items():
            original = row["original"]
            if key in authors.get(lang, {}):
                value = authors[lang][key]
                manual += 1
            else:
                value = current.resolve(key, code, original, lang)
            if value is None:
                missing.append(key)
                continue
            checked_pair(original, original)
            checked_pair(original, value)
            row["terms"][lang] = value
        report["targets"][lang] = dict(missing=missing, authored=manual,
            shared=len(rows)-len(missing)-manual, pilot=lang not in library.complete)
        if missing:
            report["ready"] = False
    if not report["ready"]:
        return report, None
    # Arrays also work with engines that cannot deserialize arbitrary map keys.
    pack = dict(format=LABELS, source=code,
                languages=[dict(locale=k, nativeName=names[k]) for k in targets],
                entries=[dict(key=k, id=row["id"], original=row["original"],
                              values=[row["terms"][lang] for lang in targets])
                         for k, row in sorted(rows.items())])
    if any(key.startswith("core.") for key in current.keys.values()):
        from core_library import bundled as core
        pack["sources"] = core().sources
    data = encode(pack)
    check(len(data) <= 4 * 1024 * 1024, "Choose a smaller project subset")
    report["sha256"] = sha(data)
    return report, pack


def read_labels(path, expected):
    """Read the same bytes as the standalone Python client, pinned by the caller."""
    from python.wordbricks_game import SharedLabels
    from local_catalog import regular, unique_keys
    path = Path(path)
    check(regular(path, 4 * 1024 * 1024), "Expected a local label pack")
    data = path.read_bytes()
    SharedLabels(data, expected)
    document = json.loads(data.decode("utf8"), object_pairs_hook=unique_keys)
    fields = {"format","source","languages","entries"}
    if any(row["id"].startswith("core.") for row in document["entries"]):
        check(isinstance(document.get("sources"), dict), "Expected Core attribution")
        fields.add("sources")
    check(set(document) == fields
          and LOCALE.fullmatch(document["source"]) and len(document["languages"]) < 128
          and len(document["entries"]) <= MAX_ENTRIES and encode(document) == data,
          "Use the original compiler output")
    for row in document["languages"]:
        check(set(row) == {"locale","nativeName"}, "Invalid language")
        language(row["locale"], row["nativeName"])
    for row in document["entries"]:
        check(set(row) == {"id","key","original","values"}, "Invalid label")
        identifier(row["id"])
        label(row["key"])
        checked_pair(row["original"], row["original"])
        for value in row["values"]:
            checked_pair(row["original"], value)
    return document


def revise(pack, edits):
    """Apply a review only to a new project subset, never to the shared library."""
    check(isinstance(edits, dict) and set(edits) == {"format","base","changes"}
          and edits["format"] == EDITS and edits["base"] == sha(encode(pack))
          and isinstance(edits["changes"], list) and 0 < len(edits["changes"]) <= MAX_ENTRIES,
          "Check the original edition and choose at least one change")
    result = deepcopy(pack)
    rows = {row["key"]:row for row in result["entries"]}
    columns = {row["locale"]:i for i,row in enumerate(result["languages"])}
    seen = set()
    for change in edits["changes"]:
        check(isinstance(change, dict) and set(change) == {"key","locale","value"},
              "Invalid reviewed label")
        key, code, value = change["key"], change["locale"], change["value"]
        check(key in rows and code in columns and (key, code) not in seen, "Repeated or unknown label")
        checked_pair(rows[key]["original"], value)
        rows[key]["values"][columns[code]] = value
        seen.add((key, code))
    check(len(encode(result)) <= 4 * 1024 * 1024, "Edited pack exceeds language limit")
    return result


def corrections(library, pack, edits, keys, target):
    """Lift selected edits into a separate proposal without any project keys."""
    revised = revise(pack, edits)
    columns = [item["locale"] for item in pack["languages"]]
    check(target in columns and keys and len(keys) == len(set(keys)), "Choose keys and one language")
    column = columns.index(target)
    selected = set(keys)
    entries = {}
    for old, new in zip(pack["entries"], revised["entries"], strict=True):
        if old["key"] not in selected:
            continue
        selected.remove(old["key"])
        unit = old["id"]
        change = dict(context=library.entry(unit)["context"], original=old["original"],
                      before=old["values"][column], after=new["values"][column])
        check(entries.setdefault(unit, change) == change, "Conflicting edits for the same meaning")
    check(not selected, "Unknown project key")
    proposal = dict(format=CORRECTION, base=library.revision, source=pack["source"],
                    target=target, entries=entries)
    merge(library, proposal)
    return proposal


def _correct(library, review):
    check(set(review) == {"format", "base", "source", "target", "entries"}
          and review["base"] == library.revision, "Stale or invalid correction")
    source, target, entries = review["source"], review["target"], review["entries"]
    names = library.languages
    check(source in names and target in names and source != target and isinstance(entries, dict)
          and 0 < len(entries) <= MAX_ENTRIES, "Choose existing translations to correct")
    document = library.document()
    for key, change in entries.items():
        row = library.entry(key)
        check(isinstance(change, dict) and set(change) == {"context","original","before","after"}
              and row["context"] == change["context"] and source in row["terms"] and target in row["terms"]
              and row["terms"][source] == change["original"] and row["terms"][target] == change["before"]
              and change["after"] != change["before"], "No change or different shared translation: " + key)
        checked_pair(change["original"], change["after"])
        row["terms"][target] = change["after"]
        document["entries"][key] = compact(key, row)
    return Library.parse(document), {target: len(entries)}


def _open(path):
    if path is None:
        return bundled()
    if Path(path).is_dir():
        import library_store
        return library_store.load(path)
    return Library.load(path)


def run(args):
    if args.action == "pending":
        from translation_queue import pending
        return pending(args.queues)
    if args.action in ("prune", "rollback"):
        import library_store
        action = library_store.prune if args.action == "prune" else library_store.rollback
        return action(args.cache, confirm=args.confirm)
    if args.action == "revise":
        pack = read_labels(args.input, args.sha256)
        edits = read_json(args.edits)
        revised = revise(pack, edits)
        return dict(sha256=save_new(args.out, revised), changed=len(edits["changes"]))
    if args.action in ("install", "fetch"):
        import library_store
        install = library_store.install_folder if args.action == "install" else library_store.fetch_package
        return install(args.cache, args.package, args.sha256, replace_from=args.replace_from)
    library = _open(args.library)
    if args.action == "inspect":
        return inspect(library)
    if args.action == "lookup":
        return lookup(library, args.source, args.text, args.to)
    if args.action == "suggest":
        return suggest(library, args.source, args.to, core=args.core)
    if args.action == "collect":
        batch = collect(library, args.source, args.translation, read_json(args.selection), queue=args.queue)
    elif args.action == "correct":
        pack = read_labels(args.input, args.sha256)
        batch = corrections(library, pack, read_json(args.edits), args.key, args.to)
    elif args.action == "dialogues":
        batch = dialogues(library, args.input, args.sha256)
        if batch is None:
            return {"meanings":0}
    elif args.action == "language":
        batch = extend(library, read_json(args.input))
    elif args.action in ("review", "approve"):
        batch = read_json(args.input)
        if args.action == "approve":
            updated = approve(library, batch, args.sha256)
            return dict(sha256=save_new(args.out, updated.document()), **inspect(updated))
        _, counts = merge(library, batch)
        field = "corrections" if batch["format"] == CORRECTION else "additions"
        return {"sha256":sha(encode(batch)), field:counts, "review":batch}
    elif args.action == "package":
        import library_store
        previous = _open(args.since) if args.since else None
        return library_store.package(library, args.out, previous=previous)
    elif args.action == "snapshot":
        return dict(sha256=save_new(args.out, library.document()), **inspect(library))
    elif args.action == "labels":
        def build():
            return prepare(library, args.source, read_json(args.bindings), args.to, authored=args.authored)
        report, pack = build()
        if args.out and pack:
            check(_open(args.library).revision == library.revision and build() == (report, pack),
                  "Project changed during export")
            save_new(args.out, pack)
        return report
    else:
        raise ValueError("Unknown operation")
    return {"sha256":save_new(args.out, batch), "meanings":len(batch["entries"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    def command(name, message, *, output=False):
        p = commands.add_parser(name, help=message)
        p.add_argument("--library", type=Path, help="Approved library JSON or installed cache (default: SDK)")
        if output:
            p.add_argument("--out", type=Path, required=True)
        return p
    command("inspect", "Count available meanings and languages")
    command("snapshot", "Save the current library as a new JSON file", output=True)
    find = command("lookup", "Look up an exact expression and Core word senses")
    find.add_argument("source")
    find.add_argument("text")
    find.add_argument("--to", required=True)
    choices = command("suggest", "List possible bindings for a resource without applying them")
    choices.add_argument("source", type=Path)
    choices.add_argument("--to", required=True)
    choices.add_argument("--core", action="store_true", help="Also offer exact Core words and translated forms")
    capture = command("collect", "Propose only selected, approved resource keys", output=True)
    capture.add_argument("source", type=Path)
    capture.add_argument("--translation", type=Path, required=True, action="append")
    capture.add_argument("--selection", type=Path, required=True)
    capture.add_argument("--queue", type=Path, help="Require selected pending keys and unchanged source context")
    pending = commands.add_parser("pending", help="Prioritize local missing and ambiguous translations")
    pending.add_argument("queues", type=Path, nargs="+")
    lines = command("dialogues", "Propose matched lines from a trusted coordinator report", output=True)
    lines.add_argument("input", type=Path)
    lines.add_argument("--sha256", required=True, help="Trusted digest of the exact report bytes")
    column = command("language", "Propose additional language entries", output=True)
    column.add_argument("input", type=Path)
    show = command("review", "Show proposed entries and the digest to approve")
    show.add_argument("input", type=Path)
    accept = command("approve", "Apply the reviewed digest to a new library", output=True)
    accept.add_argument("input", type=Path)
    accept.add_argument("--sha256", required=True)
    labels = command("labels", "Check or export the selected subset for an offline reader")
    labels.add_argument("source", type=Path)
    labels.add_argument("--bindings", type=Path, required=True)
    labels.add_argument("--authored", action="append", type=Path, default=[])
    labels.add_argument("--to", nargs="+", required=True)
    labels.add_argument("--out", type=Path)
    revise_cli = commands.add_parser("revise", help="Apply offline review edits to a new project label pack")
    revise_cli.add_argument("--out", type=Path, required=True)
    correct = command("correct", "Propose selected corrections to existing shared translations", output=True)
    correct.add_argument("--key", required=True, action="append", help="Choose a specific edited project key")
    correct.add_argument("--to", required=True, help="Choose one edited locale")
    for p in (revise_cli, correct):
        p.add_argument("input", type=Path)
        p.add_argument("--sha256", required=True, help="Expected digest of the original label pack")
        p.add_argument("--edits", type=Path, required=True)
    parts = command("package", "Build a full or incremental local library package", output=True)
    parts.add_argument("--since", type=Path, help="Previous approved library JSON or installed cache")
    install = commands.add_parser("install", help="Verify a package and activate its complete edition")
    install.add_argument("package", type=Path)
    fetch = commands.add_parser("fetch", help="Download a pinned HTTPS manifest and only missing blocks")
    fetch.add_argument("package", metavar="HTTPS_MANIFEST")
    for action in (install, fetch):
        action.add_argument("--cache", type=Path, required=True)
        action.add_argument("--sha256", required=True, help="Expected manifest SHA-256 from a trusted publisher")
        action.add_argument("--replace-from", help="Allow a full snapshot over exactly this active revision")
    prune = commands.add_parser("prune", help="Preview obsolete blocks in one local library cache")
    rollback = commands.add_parser("rollback", help="Preview restoring the previous verified local edition")
    for action in (prune, rollback):
        action.add_argument("--cache", type=Path, required=True)
        action.add_argument("--confirm", help="Apply only the exact plan returned by the preview")
    try:
        result = run(parser.parse_args())
    except (ValueError, OSError, KeyError, TypeError, RecursionError) as exc:
        parser.error(str(exc) if type(exc) is ValueError else "Check inputs, encoding, file access and output paths")
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode())
    if result.get("ready") is False:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
