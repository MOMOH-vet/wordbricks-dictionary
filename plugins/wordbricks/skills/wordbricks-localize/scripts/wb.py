"""Offline WordBricks UI preview, draft and dictionary lookup. Python 3.10+."""
import argparse
from collections import Counter
from functools import lru_cache
import hashlib
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LOCK = HERE / "sdk.lock.json"
MAX_ROWS = 20000
MAX_BYTES = 4 * 1024 * 1024
PROTECTED = frozenset(("key", "project", "authored", "name", "shared"))
MODULES = ("local_catalog", "core_library", "shared_library")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def runtime():
    """Only use the reviewed, bundled library, even inside the SDK repository."""
    require(sys.version_info >= (3, 10), "WordBricks requires Python 3.10 or later.")
    base = HERE / "library"
    require(base.is_dir() and base.resolve() == base and LOCK.resolve() == LOCK,
            "Missing or linked SDK library. Reinstall the matching package.")
    stamp = LOCK.read_bytes()
    modules = {}
    for name, digest in json.loads(stamp)["files"].items():
        path = base / name
        require(path.is_relative_to(base) and path.resolve(strict=True) == path and path.is_file()
                and path.stat().st_size < 8 * 1024 * 1024,
                "Unexpected SDK library. Reinstall the matching package.")
        data = path.read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest,
                "Unexpected SDK library. Reinstall the matching package.")
        if name.endswith(".py") and name[:-3] in MODULES:
            modules[path.stem] = data

    # Use the checked source bytes, never a cached .pyc or a package with
    # the same name. Do not add the SDK or a project to the import path.
    class PinnedModule(SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(modules[fullname], self.path)

    for name in MODULES:
        require(name in modules and name not in sys.modules, "Unexpected SDK module.")
        loader = PinnedModule(name, str(base / (name + ".py")))
        module = module_from_spec(spec_from_loader(name, loader))
        sys.modules[name] = module
        loader.exec_module(module)
    return sys.modules["local_catalog"], sys.modules["core_library"], hashlib.sha256(stamp).hexdigest()


@lru_cache(maxsize=42)
def resolver(lib, source, target):
    return lib.lookup(lib.manifest(source, [target], words=False), target, for_export=True)


def senses(lib, source, target, text):
    spelling = lib._line_key(text)
    return {key: row[target] for (code, key, normalized), (row, _) in lib._line_library()[0].items()
            if code == source and key and normalized == spelling}


def lookup(lib, core, source, text, target, *, sense=None, concept=None, limit=6):
    require(isinstance(text, str) and 0 < len(text) <= 1000 and text.strip()
            and type(limit) is int and 1 <= limit <= 20, "Check lookup text and limit.")
    require(source in lib.UI_NAMES and target in lib.UI_NAMES and source != target, "Invalid direction.")
    require(not (sense and concept) and all(item is None or isinstance(item, str) and 0 < len(item) <= 128
            for item in (sense, concept)), "Select one sense or one concept.")
    query = resolver(lib, source, target)
    value, kind = query("", text, sense=sense or "")
    response = {"from": source, "to": target}
    if not concept and kind != "original":
        response.update(kind=kind, text=value)
    if not sense and not concept and kind == "original":
        variants = senses(lib, source, target, text)
        if variants:
            response["senses"] = variants
    if not sense and len(lib.search_key(text)) <= core.QUERY_LIMIT:
        matches = core.bundled().lookup(source, text, target=target, concept_id=concept)
        if matches:
            fields = ("conceptId", "match", "translation", "lemmaTranslation", "example", "sense")
            response["core"] = [{k: hit[k] for k in fields if k in hit} for hit in matches[:limit]]
            response["more"] = len(matches) - len(response["core"])
    if len(response) == 2:
        response["matched"] = False
    return response


def batch(lib, core, requests):
    require(isinstance(requests, list) and 1 <= len(requests) <= 64, "Expected 1 to 64 queries.")
    results = []
    for row in requests:
        require(isinstance(row, dict) and {"from","to","text"} <= row.keys()
                <= {"from","to","text","sense","concept","limit"}, "Invalid query keys.")
        results.append(lookup(lib, core, row["from"], row["text"], row["to"],
                              sense=row.get("sense"), concept=row.get("concept"), limit=row.get("limit", 6)))
    return results


def resource(lib, path, locale=None, *, languages=None):
    if languages is None and locale and locale not in lib.UI_NAMES:
        languages = (locale,)
    code, labels, raw = lib.read_strings(path, locale=locale, languages=languages)
    require(0 < len(labels) <= MAX_ROWS and all(k and k == k.strip() and len(k) <= 256
            and k.isprintable() for k in labels), "Check key count and names.")
    return code, labels, raw


def reuse(lib, paths, source, target, raw, rows, current):
    """Reuse explicitly approved pairs only when key, source and ARB context still match."""
    _, old, meta = resource(lib, paths[0], source)
    _, approved, prior = resource(lib, paths[1], target)
    inherited = {}
    for row in rows:
        key = row["id"]
        if key not in approved or key not in old or "stale" in row["issues"] or "meaning" in row:
            continue
        if old[key] != row["original"]:
            # A changed source can legitimately retain its translation.
            # Flag it for review without reviving or overwriting it.
            row["previous"] = approved[key]
            continue
        if row["kind"] not in lib.LIBRARY_KINDS | {"original"} or meta.get("@" + key) != raw.get("@" + key):
            continue
        # An explicitly approved brand or empty caption can intentionally
        # match the source. Preserve it, including the editor's ARB notes.
        lib.check_authored(old[key], approved[key])
        note = "@" + key
        if note in prior:
            inherited[note] = lib.merge_metadata(prior[note], current.get(note, {}), old[key])
        row.update(kind="reused", value=approved[key], issues=[])
    return {**current, **inherited}


def make_plan(lib, stamp, args):
    shared_lib = sys.modules["shared_library"]
    library = shared_lib.Library.load(args.library) if args.library else None
    languages = library.languages if library else None
    source, labels, raw = resource(lib, args.source, args.language, languages=languages)
    targets = args.to
    require(len(set(targets)) == len(targets) and source not in targets,
            "Use the original source file and distinct target languages.")
    shared = shared_lib.for_project(args.bindings, library, raw)
    require({source, *targets} <= set(languages or lib.UI_NAMES), "Unknown source or target language.")
    if args.project:
        config = lib.expanded_config(lib.read_config(args.project))
        require(config, "No wordbricks.json. Use the connected project's root or omit --project for standalone files.")
        require(config.get("source") == source and
                set(targets) <= {r["locale"] for r in config["languages"]}, "Check the project's enabled languages.")
    else:
        regular = [code for code in targets if source in lib.UI_NAMES and code in lib.UI_NAMES]
        config = lib.manifest(source, regular, words=False) if regular else dict(source=source, languages=[])
        config["languages"].extend(dict(locale=code) for code in targets if code not in regular)
    authors = {}
    for path in args.authored:
        code, _, original = resource(lib, path, targets[0] if len(targets) == 1 else None, languages=languages)
        require(code in targets and code not in authors, "Supply one authored file per requested language.")
        authors[code] = original
    scope = dict(config, languages=[r for r in config["languages"] if r["locale"] in targets])
    if shared:
        stamp = lib.sha(lib.encode([stamp, shared.revision]))
    report = lib.report(scope, args.source, labels, raw, authors, shared=shared)
    rows = report["rows"]
    if args.reuse:
        require(len(targets) == 1, "Use an approved pair with one target language.")
        target = targets[0]
        authors[target] = reuse(lib, args.reuse, source, target, raw, rows, authors.get(target, {}))
    for row in rows:
        if not row["id"] or "stale" in row["issues"]:
            continue
        key = "@" + row["id"]
        if key in raw or key in authors.get(row["locale"], {}):
            lib.merge_metadata(raw.get(key, {}), authors.get(row["locale"], {}).get(key, {}), row["original"])
    # One revision per target keeps a multi-language preview valid for a
    # single language draft, while binding answers to text and context.
    revisions = {code: lib.sha(lib.encode([stamp, source, code, raw, authors.get(code),
                 [row for row in rows if row["locale"] == code]])) for code in targets}
    return source, raw, authors, rows, scope, revisions


def reviewed_values(lib, path, revision):
    if not path:
        return {}
    if path == Path("-"):
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        require(len(raw) <= MAX_BYTES, "Review JSON too large.")
    else:
        require(lib.regular(path, MAX_BYTES) and path.suffix.lower() == ".json", "Expected a review JSON file.")
        raw = path.read_bytes()
    doc = json.loads(raw, object_pairs_hook=lib.unique_keys)
    require(isinstance(doc, dict) and set(doc) == {"revision", "values"}
            and isinstance(doc["values"], dict), "Expected the prepare template. Edit only its values object.")
    require(doc["revision"] == revision,
            "Review revision mismatch. Repeat the same source, target, --authored, --reuse and --project "
            "options as prepare. If the inputs changed, prepare a fresh review.")
    return doc["values"]


def output_map(lib, destination, code, raw, authored, values):
    ext = destination.suffix.lower()
    require(ext in (".json", ".arb", ".py"), "Use an ARB, JSON or Python output.")
    result = dict(authored)
    result.update(values)
    if ext == ".arb":
        for key, meta in raw.items():
            if key.startswith("@@") and key != "@@locale":
                result.setdefault(key, meta)
            elif key.startswith("@") and key[1:] in values:
                result[key] = lib.merge_metadata(meta, authored.get(key, {}))
    if ext == ".arb" or (ext == ".json" and "@@locale" in raw):
        result.setdefault("@@locale", code)
    if ext == ".py":
        result = {k: v for k, v in result.items() if not k.startswith("@")}
    lib._labels(destination, result, locale=code, languages=None if code in lib.UI_NAMES else (code,))
    return result


def render(lib, destination, code, raw, authored, values):
    ext = destination.suffix.lower()
    result = output_map(lib, destination, code, raw, authored, values)
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    return (("UI_TEXT = " if ext == ".py" else "") + payload + "\n").encode()


def recheck(result, rows, values, limit=None):
    keys = [row["id"] for row in rows
            if "previous" in row and values.get(row["id"]) == row["previous"]]
    if keys:
        result["unchangedAfterEdit"] = len(keys)
        if limit:
            result["recheckKeys"] = keys[:limit]
    return result


def verify(lib, stamp, args):
    """Check a finished resource without trusting its producer or running its code."""
    target = args.to[0]
    source, raw, authors, rows, _, _ = make_plan(lib, stamp, args)
    _, actual, data = resource(lib, args.candidate, target)
    require(not args.candidate.samefile(args.source), "Expected a separate target file.")
    counts, values, changed = Counter(), {}, []
    for row in rows:
        key, kind = row["id"], row["kind"]
        if not key or "stale" in row["issues"]:
            continue
        require(key in actual, "Missing source key in candidate.")
        original, value = row["original"], actual[key]
        if kind in PROTECTED or kind == "reused":
            if value != row["value"]:
                changed.append(key)
            lib.check_authored(original, value)
            outcome = kind if kind in ("shared", "reused") else "protected"
        elif value == original:
            outcome = "kept"
        else:
            lib.validate_message(original, value)
            outcome = "libraryMatch" if kind in lib.LIBRARY_KINDS and value == row["value"] else "other"
        counts[outcome] += 1
        values[key] = value
    expected = output_map(lib, args.candidate, target, raw, authors.get(target, {}), values)
    require(lib.encode(expected) == lib.encode(data), "Unexpected keys, changed metadata or extra authored text.")
    result = {"from": source, "to": target, "checked": len(values), "counts": dict(counts)}
    if changed:
        result.update(error="Protected or previously approved translation changed.", changedProtected=len(changed))
        if args.pending:
            result["changedKeys"] = changed[:args.pending]
    return recheck(result, rows, actual, args.pending)


def publish(lib, stamp, args, revisions, data, checked):
    dest = args.out.absolute()
    require(dest.parent.is_dir() and not dest.exists() and not dest.is_symlink(),
            "Use a new output file in an existing directory.")
    require(len(data) <= (256 * 1024 if dest.suffix.lower() == ".py" else MAX_BYTES), "Draft too large.")
    # Publish complete bytes only, with an atomic no-replace operation.
    with lib.staged_result(dest, data) as tmp:
        require(make_plan(lib, stamp, args)[-1] == revisions, "Inputs changed during export.")
        # Recheck mutable files before publishing. A stdin document was
        # already read once into memory and has no path to re-open.
        if checked is not None and args.answers != Path("-"):
            require(reviewed_values(lib, args.answers, revisions[args.to[0]]) == checked,
                    "Review changed during export.")
        os.link(tmp, dest)


def preview(lib, core, stamp, args):
    source, raw, authors, rows, scope, revisions = make_plan(lib, stamp, args)
    draft = args.action == "draft"
    target = args.to[0]
    checked = reviewed_values(lib, args.answers, revisions[target]) if draft else {}
    answers = checked.copy()
    counts = {lang: Counter() for lang in args.to}
    issues, values = [], {}
    for row in rows:
        key, lang = row["id"], row["locale"]
        kind, flags, original = row["kind"], row["issues"], row["original"]
        if "stale" in flags or not key or key not in raw:
            if "stale" in flags:
                counts[lang]["stale"] += 1
            continue
        if key in answers:
            require(kind not in PROTECTED and kind != "reused",
                    "Review cannot replace a protected translation.")
            value = answers.pop(key)
            if value is None:
                value, outcome = original, "kept"
            else:
                lib.validate_message(original, value)
                outcome = "reviewed"
        elif "check-author" in flags:
            require(not draft, "A target string failed validation. Repair it before exporting.")
            outcome, value = "invalidAuthor", original
        elif kind in ("shared", "reused"):
            outcome, value = kind, row["value"]
        elif kind in PROTECTED:
            outcome, value = "protected", row["value"]
        elif flags:
            outcome, value = "pending", original
        else:
            outcome, value = "library", row["value"]
        counts[lang][outcome] += 1
        if outcome in ("pending", "invalidAuthor"):
            issues.append(row)
        if draft:
            values[key] = value
    require(not answers, "Unknown review keys.")
    result = {"from": source, "targets": {k: dict(c) for k, c in counts.items()}}
    if args.action == "preview":
        for lang, revision in revisions.items():
            result["targets"][lang]["revision"] = revision
    if args.pending:
        selected = issues[args.offset:args.offset + args.pending]
        if getattr(args, "core", False) and source in lib.UI_NAMES and (not args.project or "wordSource" in scope):
            # Only preview this page. Suggestions never become accepted answers.
            library = core.bundled()
            result["coreVersion"] = library.version
            regular = [row for row in selected if row["locale"] in lib.UI_NAMES]
            for row, options in library.label_options(source, regular, scope.get("names", {})):
                result.setdefault("core", {}).setdefault(row["locale"], {})[row["id"]] = options
        if args.compact:
            result["pending"] = {}
            for row in selected:
                lang, key = row["locale"], row["id"]
                result["pending"].setdefault(lang, {})[key] = row["original"][:1000]
                if row["issues"] != ["missing"]:
                    result.setdefault("flags", {}).setdefault(lang, {})[key] = row["issues"]
                if row["description"]:
                    result.setdefault("hints", {})[key] = row["description"][:256]
        else:
            result["pending"] = [dict(lang=r["locale"], key=r["id"], text=r["original"][:1000], issues=r["issues"],
                **({"hint": r["description"][:256]} if r["description"] else {})) for r in selected]
        if any(len(r["original"]) > 1000 or len(r["description"]) > 256 for r in selected):
            result["truncated"] = True
        result["more"] = max(0, len(issues) - args.offset - len(selected))
    if args.action == "prepare":
        template = {"revision": revisions[target], "values": {}}
        if args.out == Path("-"):
            result["review"] = template
        else:
            require(args.out.suffix.lower() == ".json", "Use a new JSON file for review.")
            publish(lib, stamp, args, revisions, (json.dumps(template, indent=2) + "\n").encode(), None)
        result["pending"] = result["pending"].get(target, {})
        if "core" in result:
            result["core"] = result["core"][target]
        # Offer each ambiguous expression once. Each control stays pending
        # until its meaning has been reviewed in context.
        for text in dict.fromkeys(row["original"] for row in selected if "context" in row["issues"]):
            if (source in lib.UI_NAMES and target in lib.UI_NAMES
                    and len(text) <= 256 and len(choices := senses(lib, source, target, text)) > 1):
                result.setdefault("senses", {})[text] = choices
        if "flags" in result:
            result["flags"] = result["flags"][target]
        del result["from"], result["targets"]
        if not result["more"]:
            del result["more"]
    elif draft:
        require(not args.strict or not issues, "Unresolved strings. Fill values in the prepare template and use --answers.")
        data = render(lib, args.out, target, raw, authors.get(target, {}), values)
        publish(lib, stamp, args, revisions, data, checked)
        result["created"] = True
        recheck(result, rows, values)
    return result


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    find = sub.add_parser("lookup", help="Find whole UI phrases, meanings and Core dictionary candidates")
    find.add_argument("language")
    find.add_argument("text")
    find.add_argument("--to", required=True)
    find.add_argument("--limit", type=int, default=6)
    choice = find.add_mutually_exclusive_group()
    choice.add_argument("--sense")
    choice.add_argument("--concept")
    sub.add_parser("batch", help="Read a JSON array of 1 to 64 queries from stdin")
    matches = sub.add_parser("meanings", help="List exact shared meanings without choosing one")
    matches.add_argument("language")
    matches.add_argument("text")
    matches.add_argument("--to", required=True)
    matches.add_argument("--library", type=Path)
    matches.add_argument("--core", action="store_true", help="Include exact Core words and translated forms")
    for action, help_text in (("preview", "Read a UI resource"), ("prepare", "Create a new review template"),
                              ("draft", "Create a new translation file"), ("verify", "Check a finished translation")):
        p = sub.add_parser(action, help=help_text)
        p.add_argument("source", type=Path)
        p.add_argument("--from", dest="language", help="For a file without a locale marker")
        p.add_argument("--to", nargs="+" if action == "preview" else 1, required=True)
        p.add_argument("--authored", type=Path, default=[], action="append")
        p.add_argument("--reuse", type=Path, nargs=2, metavar=("OLD_SOURCE", "APPROVED_TARGET"))
        p.add_argument("--project", type=Path, help="Only for an existing project with wordbricks.json, never the SDK folder")
        p.add_argument("--bindings", type=Path, help="Explicit project key to shared translation ID map")
        p.add_argument("--library", type=Path, help="Trusted local library JSON for --bindings")
        if action in ("preview", "prepare"):
            p.add_argument("--core", action="store_true", help="Offer local Core meanings for the pending page")
        if action == "verify":
            p.add_argument("candidate", type=Path)
            p.add_argument("--pending", type=int, choices=range(1, 101), metavar="N",
                           help="Include up to N affected keys for each check")
            continue
        p.add_argument("--pending", type=int, choices=range(1, 101), metavar="N", help="Include up to N unresolved rows")
        if action == "prepare":
            p.set_defaults(pending=50, compact=True, offset=0)
        else:
            p.add_argument("--compact", action="store_true", help="Group pending key/text pairs by language")
            p.add_argument("--offset", type=int, default=0)
        if action != "preview":
            p.add_argument("--out", required=True, type=Path,
                           help="New review JSON file or - for stdout" if action == "prepare" else "New draft file")
        if action == "draft":
            p.add_argument("--answers", type=Path, help="Review JSON bound to the target revision, or - for stdin")
            p.add_argument("--strict", action="store_true", help="Require a decision for every unresolved string")
    return cli


def main():
    args = parser().parse_args()
    try:
        lib, core, stamp = runtime()
        require(getattr(args, "offset", 0) >= 0, "Negative offset.")
        if args.action == "lookup":
            result = lookup(lib, core, args.language, args.text, args.to, sense=args.sense,
                            concept=args.concept, limit=args.limit)
        elif args.action == "meanings":
            shared = sys.modules["shared_library"]
            library = shared.Library.load(args.library) if args.library else shared.bundled()
            matches = library.find(args.language, args.text, args.to, include_core=args.core)
            result = dict(matches=matches[:20], more=max(0, len(matches)-20))
        elif args.action == "batch":
            raw = sys.stdin.buffer.read(524289)
            require(len(raw) <= 524288, "Batch too large.")
            result = batch(lib, core, json.loads(raw, object_pairs_hook=lib.unique_keys))
        elif args.action == "verify":
            result = verify(lib, stamp, args)
            if "error" in result:
                sys.stderr.buffer.write(lib.encode(result) + b"\n")
                raise SystemExit(2)
        else:
            require(args.pending or not (args.offset or args.compact or getattr(args, "core", False)),
                    "Use --pending with --offset, --compact or --core.")
            result = preview(lib, core, stamp, args)
        sys.stdout.buffer.write(lib.encode(result) + b"\n")
    except (ValueError, OSError, TypeError, KeyError, RecursionError, UnicodeError) as exc:
        # Avoid echoing paths, contents or invalid source fragments.
        message = str(exc) if type(exc) is ValueError else "Check file paths, text encoding and supported input format."
        if isinstance(exc, PermissionError):
            message = "Access denied. Use a new, writable path within the allowed workspace."
        elif isinstance(exc, FileNotFoundError):
            message = "Missing input file or library. Check the resource paths and plugin installation."
        print(json.dumps({"error": message}, ensure_ascii=True), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
