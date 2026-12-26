"""Export a self-contained Android library from a trusted WordBricks checkout."""
import argparse
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
from tempfile import mkdtemp

import connect_install
import core_library
import instance
import local_catalog
import offline_models
from wordbricks import encode, sha

SOURCE = connect_install.SOURCE / "android"
ASSETS = "src/main/assets/wordbricks/"
LOCK = "wordbricks.lock.json"


def catalog():
    """Exact complete labels first. Never collapse two dictionary senses into a translation."""
    languages = list(local_catalog.NAMES)
    yield languages
    index, _ = local_catalog._line_library()
    for (lang, sense, _), (terms, _) in index.items():
        if lang == "en" and not sense:
            yield [terms[code] for code in languages]
    games = json.loads((connect_install.SOURCE / "games.json").read_bytes())
    yield from games["ui"]
    for pattern in games["patterns"].values():
        yield [pattern[code] for code in languages]
    columns = [local_catalog.phrases(code, words=False)[0] for code in languages]
    for key in columns[0]:
        yield [column[key] for column in columns]
    doc = core_library.unpack(json.loads(core_library.PACK.read_bytes()))
    core_library.validate(doc)
    rows = [row["terms"] for row in doc["entries"] if row["entryKind"] == "base"]
    counts = {code: Counter(local_catalog._line_key(row[code]) for row in rows) for code in languages}
    for row in rows:
        # A homonym is not an exact match, even when its other sense is less common.
        yield [row[c] if counts[c][local_catalog._line_key(row[c])] == 1 else "" for c in languages]


def files(pairs, cache=None, fetch=offline_models.get_bytes):
    if not pairs or any(p not in offline_models.MODELS for p in pairs):
        raise ValueError("Choose models from connect/web/engine/models.json")
    models = {p: offline_models.MODELS[p] for p in sorted(set(pairs))}
    cache = cache or instance.home() / "translation-cache"
    cache.mkdir(exist_ok=True, parents=True, mode=0o700)
    source = offline_models.asset(offline_models.RUNTIME, cache, fetch)
    runtime = dict(offline_models.runtime_files(source))
    mobile = dict(offline_models.mobile_files({}, {}, runtime))
    out = {}
    for name in ("build.gradle.kts", "assets.py", "src/main/AndroidManifest.xml"):
        out[name] = (SOURCE / name).read_bytes()
    for part in ("main", "test"):
        for path in sorted((SOURCE / "src" / part / "java").rglob("*.kt")):
            if not connect_install.safe(path) or not path.resolve().is_relative_to(SOURCE.resolve()):
                raise ValueError("Unexpected Android source path")
            out[path.relative_to(SOURCE).as_posix()] = path.read_bytes()

    def asset(name, data):
        out[ASSETS + name] = data

    # Android WebView streams public model bytes from its app-private origin.
    # The script and its CSP hash stay identical to the Flutter mobile kit.
    bridge = mobile["bridge.html"]
    if bridge.count(b"default-src 'none';") != 1:
        raise ValueError("Missing mobile bridge policy")
    asset("bridge.html", bridge.replace(b"default-src 'none';", b"default-src 'none'; connect-src 'self';"))
    asset("worker.js", mobile["engine/worker/mobile-worker.js"])
    asset("glue.js", runtime["engine/worker/bergamot-translator-worker.js"])
    wasm = sha(runtime["engine/worker/bergamot-translator-worker.wasm"])
    out["models.json"] = encode(dict(models=models, runtime=offline_models.RUNTIME, wasm=wasm)) + b"\n"
    # No URLs in the runtime registry. The app only receives package-local asset names.
    asset("routes.json", encode({p: {slot: info["expectedSha256Hash"] for slot, info in slots.items()}
                                  for p, slots in models.items()}))
    rows = list(catalog())
    if any(len(r) != len(rows[0]) or any(not s.replace("\u00a0", " ").isprintable() for s in r) for r in rows):
        raise ValueError("Invalid label in the Android catalog")
    asset("catalog.tsv", "".join("\t".join(r) + "\n" for r in rows).encode())
    asset("interface.tsv", (SOURCE / "interface.tsv").read_bytes())
    for key in ("LICENSE", "engine/MPL-2.0.txt"):
        asset(Path(key).name, (offline_models.WEB / key).read_bytes())
    notice = (offline_models.WEB / "engine/NOTICE.txt").read_text(encoding="utf-8")
    # This module shares the mobile worker, but does not include the Web OCR runtime.
    notice = notice.partition("Tesseract.js")[0].replace("Flutter mobile-worker.js", "Android worker.js")
    asset("NOTICE.txt", notice.encode())
    attribution = json.loads(core_library.PACK.read_bytes())["metadata"]["sources"]
    asset("CORE.txt", ("\n".join(attribution.values()) +
                       "\nOnly unambiguous headwords are selected from Core for this multilingual table.\n").encode())
    out[LOCK] = encode(dict(format="wordbricks.android.v1", models=list(models),
                            files={k: sha(v) for k, v in out.items()})) + b"\n"
    return out


def verify_existing(root):
    """Only replace a generated module if every managed file is unchanged."""
    lock = connect_install._local_file(root, LOCK)
    if not lock:
        raise ValueError("Choose a new folder for the Android module")
    saved = json.loads(lock.read_bytes(), object_pairs_hook=local_catalog.unique_keys)
    if (not isinstance(saved, dict) or saved.get("format") != "wordbricks.android.v1" or
            not isinstance(saved.get("files"), dict) or not isinstance(saved.get("models"), list) or
            not saved["models"] or not all(isinstance(k, str) and k in offline_models.MODELS for k in saved["models"]) or
            not {"build.gradle.kts", "assets.py", "models.json", ASSETS + "routes.json"} <= saved["files"].keys()):
        raise ValueError("Unknown WordBricks module")
    found = {}
    for entry in root.iterdir():
        if not connect_install.safe(entry):
            raise ValueError("Unexpected module link")
        if entry.name == LOCK or (entry.name == "build" and entry.is_dir()):
            continue
        for path in ([entry] if entry.is_file() else entry.rglob("*")):
            if not connect_install.safe(path):
                raise ValueError("Unexpected module link")
            if path.is_file() and path.stat().st_size <= 8 * 1024 * 1024:
                found[path.relative_to(root).as_posix()] = sha(path.read_bytes())
            elif not path.is_dir():
                raise ValueError("Unexpected module file")
    if found != saved["files"]:
        raise ValueError("Local edits in the Android module. Export to a new folder instead")
    return saved


@contextmanager
def publishing(destination, output, update=False, *, expected=...):
    """Keep the previous module until the host has committed its Gradle changes."""
    dest = Path(destination).absolute()
    if (not connect_install.safe(dest) or not connect_install.safe(dest.parent) or not dest.parent.is_dir()
            or dest.name in ("", ".", "..") or dest == SOURCE.absolute()):
        raise ValueError("Check the Android module destination")
    with instance.project_write(dest):
        before = None
        if dest.exists():
            before = verify_existing(dest)
        if expected is not ... and before != expected:
            raise ValueError("Android module changed since the preview")
        if before is not None:
            if before == json.loads(output[LOCK]):
                yield
                return
            if not update:
                raise ValueError("Pass --update to refresh an unmodified Android module")
        folder = Path(mkdtemp(prefix=".wordbricks-", dir=dest.parent))
        stage, previous = folder / "new", folder / "old"
        try:
            for key, data in output.items():
                parts = key.split("/")
                if (any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts)
                        or parts[0] == "build" or Path(key).is_absolute()):
                    raise ValueError("Invalid Android module path")
                path = stage / key
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(data)
            verify_existing(stage)
            if before is not None:
                dest.rename(previous)
            try:
                if before is not None:
                    if verify_existing(previous) != before:
                        raise ValueError("Android module changed during export")
                    if (previous / "build").is_dir():
                        (previous / "build").rename(stage / "build")
                if dest.exists() or not connect_install.safe(dest):
                    raise ValueError("Android module destination changed during export")
                stage.rename(dest)
                try:
                    yield
                except BaseException:
                    if verify_existing(dest) != json.loads(output[LOCK]):
                        raise ValueError("Android module changed during rollback")
                    dest.rename(stage)
                    raise
            except BaseException:
                if previous.exists():
                    if (stage / "build").is_dir():
                        (stage / "build").rename(previous / "build")
                    if dest.exists() or not connect_install.safe(dest):
                        raise ValueError(f"Destination busy. Previous module preserved in {previous}")
                    previous.rename(dest)
                raise
            if previous.exists() and verify_existing(previous) == before:
                shutil.rmtree(previous)
        finally:
            # A failed rollback must never delete the only copy of the original.
            if not previous.exists():
                shutil.rmtree(folder, ignore_errors=True)


def export(destination, output, update=False):
    with publishing(destination, output, update):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--models", nargs="+", choices=sorted(offline_models.MODELS))
    parser.add_argument("--offline", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--update", action="store_true")
    mode.add_argument("--check", action="store_true", help="Check the export against this checkout without writing it")
    options = parser.parse_args()
    previous = verify_existing(options.destination) if options.destination.exists() or options.check else None
    pairs = options.models or (previous["models"] if previous else ["enru"])
    output = files(pairs, fetch=None if options.offline else offline_models.get_bytes)
    if options.check:
        if previous != json.loads(output[LOCK]):
            parser.error("Export differs from this checkout. Review changes before running --update")
    else:
        with publishing(options.destination, output, update=options.update, expected=previous):
            pass
    print("WordBricks Android:", ", ".join(sorted(set(pairs))), sha(output[LOCK])[:16])


if __name__ == "__main__":
    main()
