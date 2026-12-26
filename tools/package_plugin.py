"""Build a reproducible, offline WordBricks skill and an isolated local marketplace."""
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
FILES = ("plugin.json", "assets/wordbricks.png", "assets/NOTICES.md",
         SKILL + "SKILL.md", SKILL + "agents/openai.yaml", SKILL + "references/integration.md",
         SCRIPTS + "wb.py", LOCK)
LANGUAGES = ("de", "en", "fr", "ja", "kk", "ru", "uz")
LIBRARY = ("local_catalog.py", "core_library.py", "catalog/core.json", "catalog/dictionary.json",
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


def lockfile():
    hashes = {name: digest(read(name)) for name in LIBRARY}
    return (json.dumps({"files": hashes}, sort_keys=True, indent=2) + "\n").encode()


def entries(archive=None):
    files = {key: read(PLUGIN / key) for key in FILES}
    require(files[LOCK] == lockfile(), "SDK differs from the reviewed offline library. Check changes before --refresh-lock.")
    require(files["assets/wordbricks.png"] == read("brand/sdk.png"), "Unexpected product icon")
    for name, expected in json.loads(files[LOCK])["files"].items():
        raw = read(name)
        require(digest(raw) == expected, "SDK input changed")
        files[SCRIPTS + "library/" + name] = raw
    files["LICENSE"] = read("LICENSE")
    # Carry the source-specific notices from the exact public basic archive.
    # No participant state or project data is used to construct the package.
    pub = json.loads(files[SCRIPTS + "library/catalog/dictionary.json"])
    basic = pub["basic"]
    archive = archive or ROOT / ".work" / (pub["version"] + ".zip")
    require(archive.is_file() and not archive.is_symlink() and archive.stat().st_size == basic["byteCount"],
            "Supply --archive with the pinned WordBricks basic ZIP")
    data = archive.read_bytes()
    require(digest(data) == basic["sha256"], "Wrong basic archive")
    with ZipFile(io.BytesIO(data)) as src:
        for name in src.namelist():
            if re.fullmatch(r"licenses\.json|license-references/source-[0-9]+-[0-9]+\.json", name):
                files["assets/" + name] = src.read(name)
    require("assets/licenses.json" in files and any(k.startswith("assets/license-references/") for k in files),
            "Missing license references")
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


def build(output, files):
    """Only publish a complete ZIP and a matching local catalog in a new folder."""
    require(not output.exists() and not output.is_symlink(), "Use a new output directory")
    require(not output.resolve().is_relative_to((ROOT / PLUGIN).resolve()), "Keep build outputs outside the source plugin")
    index = read(MARKET)
    spec = json.loads(index)
    require(spec["name"] == "wordbricks-local" and len(spec["plugins"]) == 1 and
            spec["plugins"][0]["name"] == "wordbricks" and
            spec["plugins"][0]["source"] == {"source": "local", "path": "./plugins/wordbricks"},
            "Unexpected local marketplace entry")
    name = "WordBricks-Localization-" + version(files) + ".zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "release"
        stage.mkdir()
        (stage / name).write_bytes(package(files))
        verify(stage / name, files)
        market = stage / "marketplace"
        (market / MARKET).parent.mkdir(parents=True)
        (market / MARKET).write_bytes(index)
        with ZipFile(stage / name) as reader:
            reader.extractall(market / PLUGIN)
        require(all((market / PLUGIN / key).read_bytes() == data for key, data in files.items()),
                "Marketplace differs from ZIP")
        stage.rename(output)
    return output / name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="Create a ZIP and a local marketplace in this new folder")
    mode.add_argument("--verify", type=Path, help="Compare an existing ZIP with the current reviewed inputs")
    mode.add_argument("--refresh-lock", action="store_true", help="Record reviewed SDK inputs for the source skill")
    parser.add_argument("--archive", type=Path, help="Previously verified basic dictionary ZIP with source notices")
    args = parser.parse_args()
    if args.refresh_lock:
        lock = ROOT / PLUGIN / LOCK
        require(lock.resolve() == lock, "Linked lock file")
        lock.write_bytes(lockfile())
        print("Updated", PLUGIN / LOCK)
        return
    files = entries(args.archive)
    target = build(args.out, files) if args.out else args.verify
    verify(target, files)
    print(f"Verified WordBricks {version(files)}, {len(files)} files, {target.stat().st_size} bytes")
    print(digest(target.read_bytes()), target)


if __name__ == "__main__":
    main()
