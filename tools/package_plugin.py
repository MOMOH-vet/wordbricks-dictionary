"""Check the installable Git marketplace and export its exact files as an offline ZIP."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = Path("plugins/wordbricks")
SKILL = "skills/wordbricks-localize/"
SCRIPTS = SKILL + "scripts/"
LOCK = SCRIPTS + "sdk.lock.json"
MARKET = Path(".agents/plugins/marketplace.json")
NOTICE = re.compile(r"licenses\.json|license-references/source-[0-9]+-[0-9]+\.json")
FILES = ("plugin.json", "assets/wordbricks.png", "assets/NOTICES.md",
         SKILL + "SKILL.md", SKILL + "agents/openai.yaml", SKILL + "references/integration.md",
         SCRIPTS + "wb.py", LOCK)
LANGUAGES = ("de", "en", "fr", "ja", "kk", "ru", "uz", "zh-Hans")
LIBRARY = ("local_catalog.py", "core_library.py", "shared_library.py", "catalog/shared.json",
           "catalog/core.json", "catalog/dictionary.json", "catalog/core-zh-Hans.json", "catalog/zh-Hans.json",
           "catalog/languages.json", "catalog/ui.json", "connect/expressions.json", "connect/games.json",
           *(f"catalog/v1/{code}.json" for code in LANGUAGES))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(name):
    path = ROOT / name
    require(path.is_file() and path.resolve() == path, f"Missing or linked input: {name}")
    return path.read_bytes()


def notices_from_archive(archive=None):
    pub = json.loads(read("catalog/dictionary.json"))
    basic = pub["basic"]
    archive = archive or ROOT / ".work" / (pub["version"] + ".zip")
    require(archive.is_file() and not archive.is_symlink() and archive.stat().st_size == basic["byteCount"],
            "Supply --archive with the pinned WordBricks basic ZIP")
    data = archive.read_bytes()
    require(digest(data) == basic["sha256"], "Wrong basic archive")
    with ZipFile(io.BytesIO(data)) as src:
        files = {"assets/" + name: src.read(name) for name in src.namelist() if NOTICE.fullmatch(name)}
    require("assets/licenses.json" in files and any(k.startswith("assets/license-references/") for k in files),
            "Missing license references")
    return files


def tracked_notices():
    assets = PLUGIN / "assets"
    refs = ROOT / assets / "license-references"
    require(refs.is_dir() and refs.resolve() == refs, "Missing or linked license references")
    names = ["licenses.json", *("license-references/" + p.name for p in refs.iterdir())]
    require(len(names) > 1 and all(NOTICE.fullmatch(name) for name in names), "Unexpected license reference")
    return {"assets/" + name: read(assets / name) for name in names}


def lockfile(notices=None):
    if notices is None:
        notices = tracked_notices()
    hashes = {name: digest(read(name)) for name in LIBRARY}
    refs = {name: digest(raw) for name, raw in notices.items()}
    lock = {"files": hashes, "noticesSha256": digest(json.dumps(refs, sort_keys=True).encode())}
    return (json.dumps(lock, sort_keys=True, indent=2) + "\n").encode()


def snapshot(notices):
    return {LOCK: lockfile(notices), "LICENSE": read("LICENSE"), **notices,
            **{SCRIPTS + "library/" + name: read(name) for name in LIBRARY}}


def refresh(archive=None):
    """Explicit maintainer operation. Never download or remove files."""
    if archive is None:
        # A code-only refresh must keep every previously reviewed license byte.
        notices = tracked_notices()
        previous = json.loads(read(PLUGIN / LOCK))
        current = json.loads(lockfile(notices))
        require(current["noticesSha256"] == previous["noticesSha256"]
                and current["files"]["catalog/dictionary.json"] == previous["files"]["catalog/dictionary.json"],
                "License changes require the verified source archive")
        # New reviewed rows can share the existing notices only when the
        # attribution and source edition still agree with the locked copy.
        name = "catalog/core.json"
        old = read(PLUGIN / (SCRIPTS + "library/" + name))
        require(digest(old) == previous["files"][name], "Unverified previous Core license")
        old_meta, meta = (json.loads(data)["metadata"] for data in (old, read(name)))
        require(all(old_meta[k] == meta[k] for k in ("baseVersion", "baseManifestSha256", "sources")),
                "License changes require the verified source archive")
    else:
        notices = notices_from_archive(archive)
    generated = snapshot(notices)
    for name in generated:
        dest = ROOT / PLUGIN / name
        require(dest.resolve() == dest and (not dest.exists() or dest.is_file()), f"Unsafe output: {name}")
    for name, raw in generated.items():
        dest = ROOT / PLUGIN / name
        if not dest.exists() or dest.read_bytes() != raw:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                path = Path(tmp) / "next"
                path.write_bytes(raw)
                path.replace(dest)
    entries(archive)


def entries(archive=None):
    # Codex copies just the plugin directory. Its Git, ZIP and local contents
    # have to agree, even on a fresh checkout without a dictionary download.
    notices = tracked_notices()
    if archive is not None:
        require(notices == notices_from_archive(archive), "Different dictionary notices")
    generated = snapshot(notices)
    files = {name: read(PLUGIN / name) for name in set(FILES) | generated.keys()}
    for name, data in generated.items():
        require(files[name] == data, f"Stale plugin file: {name}. Review changes before --refresh-lock.")
    require(files["assets/wordbricks.png"] == read("brand/sdk.png"), "Unexpected product icon")
    base = ROOT / PLUGIN
    for path in base.rglob("*"):
        require(not path.is_symlink() and (path.is_dir() or path.relative_to(base).as_posix() in files),
                "Unexpected file or link in the Git plugin")
    return files


def version(files):
    manifest = json.loads(files["plugin.json"])
    require(manifest["name"] == "wordbricks" and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", manifest["version"]),
            "Unexpected plugin identity")
    return manifest["version"]


def package(files):
    result = io.BytesIO()
    with ZipFile(result, "w") as out:
        for key, data in sorted(files.items()):
            info = ZipInfo(key)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            out.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    return result.getvalue()


def verify(path, files):
    with ZipFile(path) as reader:
        require(len(reader.infolist()) == len(files) and set(reader.namelist()) == files.keys(),
                "Mixed or unexpected archive contents")
        for info in reader.infolist():
            data = files[info.filename]
            require(info.file_size == len(data) and info.external_attr >> 16 == 0o100644
                    and reader.read(info) == data, f"Changed plugin file: {info.filename}")


def marketplace(files):
    index = read(MARKET)
    spec = json.loads(index)
    require(spec["name"] == "wordbricks-local" and len(spec["plugins"]) == 1 and
            spec["plugins"][0]["name"] == "wordbricks" and
            spec["plugins"][0]["source"] == {"source": "local", "path": "./plugins/wordbricks"},
            "Unexpected local marketplace entry")
    return {MARKET.as_posix(): index, **{(PLUGIN / key).as_posix(): data for key, data in files.items()}}


def build(output, files):
    """Publish the portable ZIP, installable marketplace and checksums together."""
    require(not output.exists() and not output.is_symlink(), "Use a new output directory")
    require(not output.resolve().is_relative_to((ROOT / PLUGIN).resolve()), "Keep build outputs outside the source plugin")
    name = "WordBricks-Localization-" + version(files) + ".zip"
    catalog_name = "WordBricks-Marketplace-" + version(files) + ".zip"
    catalog = marketplace(files)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "release"
        stage.mkdir()
        sums = []
        for filename, items in ((name, files), (catalog_name, catalog)):
            bundle = package(items)
            (stage / filename).write_bytes(bundle)
            verify(stage / filename, items)
            sums.append(f"{digest(bundle)}  {filename}\n")
        (stage / "SHA256SUMS").write_bytes("".join(sums).encode())
        market = stage / "marketplace"
        with ZipFile(stage / catalog_name) as reader:
            reader.extractall(market)
        require(all((market / key).read_bytes() == data for key, data in catalog.items()),
                "Marketplace differs from ZIP")
        stage.rename(output)
    return output / name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="Create two ZIPs, checksums and a local marketplace in a new folder")
    mode.add_argument("--verify", type=Path, help="Compare an existing ZIP with the current reviewed inputs")
    mode.add_argument("--refresh-lock", action="store_true", help="Refresh the bundled library, notices and lock from reviewed inputs")
    parser.add_argument("--archive", type=Path, help="Previously verified basic dictionary ZIP with source notices")
    args = parser.parse_args()
    if args.refresh_lock:
        refresh(args.archive)
        print("Updated offline library, attribution and", PLUGIN / LOCK)
        return
    files = entries(args.archive)
    target = build(args.out, files) if args.out else args.verify
    is_market = target.name == f"WordBricks-Marketplace-{version(files)}.zip"
    expected = marketplace(files) if is_market else files
    verify(target, expected)
    print(f"Verified WordBricks {version(files)}, {len(expected)} files, {target.stat().st_size} bytes")
    print(digest(target.read_bytes()), target)


if __name__ == "__main__":
    main()
