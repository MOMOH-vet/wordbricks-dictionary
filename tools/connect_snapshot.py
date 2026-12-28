"""Pin the minimal, reviewed inputs of an offline Connect integration."""
import argparse
from pathlib import Path
import sys
import json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from local_catalog import catalog_files, regular, sha, staged_result, unique_keys
from connect_install import FILES


def sources(profile):
    """Omit Core, historical archives, networking and jobs from UI compilers."""
    if profile == "site":
        return {"web": ["connect/web/" + item for item in
                        ("catalog.mjs", "text.mjs", "expressions.mjs", "local.mjs", "LICENSE")]}
    if profile not in ("flutter", "flutter-web"):
        raise ValueError("Unknown Connect profile")
    parts = {"compiler": ["project.py", "local_catalog.py", "instance.py", *catalog_files(lexical=False)],
             "flutter": ["connect/flutter/" + item for item in ("pubspec.yaml", "lib/flutter_locale.dart", *FILES["Flutter"])
                         if profile == "flutter-web" or item != "lib/desktop.dart"]}
    if profile == "flutter-web":
        parts["web"] = ["connect/web/" + item for item in FILES["Web"]
                        if item.endswith(".mjs") and item != "install-models.mjs"
                        or item in ("LICENSE", "languages.json", "engine/NOTICE.txt", "engine/models.json")]
    return parts


def read(root, name):
    file = root / name
    if not file.resolve().is_relative_to(root.resolve()) or not regular(file, 4 * 1024 * 1024):
        raise ValueError("Missing or linked SDK input: " + name)
    return file.read_bytes().replace(b"\r\n", b"\n")


def snapshot(profile):
    sections = {group: {name: sha(read(ROOT, name)) for name in files}
                for group, files in sources(profile).items()}
    return {"format": "wordbricks.connect.snapshot.v1", "profile": profile, "files": sections}


def write(path, data):
    with staged_result(path, data) as temp:
        temp.chmod(0o644)
        temp.replace(path)


def sync_site(dest, *, check, adopt=None):
    """Replace only known SDK files. The lock is written last and verified on every build."""
    if not dest.is_dir() or dest.is_symlink():
        raise ValueError("Choose the existing site SDK directory")
    lock = dest / "snapshot.json"
    pin = snapshot("site")
    current = json.loads(read(dest, "snapshot.json"), object_pairs_hook=unique_keys) if lock.exists() else None
    changes, before = {}, {}
    if current is not None:
        if current.get("format") != pin["format"] or current.get("profile") != "site":
            raise ValueError("Unexpected project snapshot")
        expected = current["files"]["web"]
    elif adopt:
        expected = json.loads(adopt.read_bytes(), object_pairs_hook=unique_keys)["files"]["web"]
    elif any(dest.iterdir()):
        raise ValueError("Initial import requires a reviewed SDK snapshot")
    else:
        expected = {}
    for name, digest in expected.items():
        if name not in pin["files"]["web"] or sha(read(dest, Path(name).name)) != digest:
            raise ValueError("Review local changes to " + name)
    for name, digest in pin["files"]["web"].items():
        old = dest / Path(name).name
        if name not in expected and (old.exists() or old.is_symlink()):
            raise ValueError("Unmanaged file: " + name)
        if digest != expected.get(name):
            before[old] = old.read_bytes() if name in expected else None
            changes[old] = read(ROOT, name)
            if sha(changes[old]) != digest:
                raise ValueError("SDK changed during sync")
    if current != pin:
        changes[lock] = encode(pin)
        before[lock] = lock.read_bytes() if current else None
    if changes and check:
        raise ValueError("Site snapshot is out of date")
    written = []
    try:
        for path, body in changes.items():
            if path.is_symlink() or (path.read_bytes() if path.exists() else None) != before[path]:
                raise ValueError("Site changed during sync")
            write(path, body)
            written.append(path)
        if changes:
            sync_site(dest, check=True)
    except Exception:
        for path in reversed(written):
            if not path.is_symlink() and path.is_file() and path.read_bytes() == changes[path]:
                if before[path] is None:
                    path.unlink()
                else:
                    write(path, before[path])
        raise
    return pin


def encode(pin):
    return (json.dumps(pin, indent=2, sort_keys=True) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("site", "flutter", "flutter-web"))
    parser.add_argument("path", type=Path, help="Site sdk/ directory or Flutter snapshot JSON")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--adopt", type=Path, help="Existing reviewed file hashes for a one-time site migration")
    args = parser.parse_args()
    if args.profile == "site":
        pin = sync_site(args.path, check=not args.write, adopt=args.adopt)
    else:
        pin = snapshot(args.profile)
        if args.write:
            if args.path.suffix != ".json" or args.path.is_symlink():
                parser.error("Choose a JSON lock file")
            if args.path.exists() and json.loads(args.path.read_bytes()).get("profile") != args.profile:
                parser.error("Refusing to overwrite a different snapshot")
            write(args.path, encode(pin))
        if args.path.read_bytes() != encode(pin):
            parser.error("Snapshot changed. Review SDK inputs before updating.")
    print(args.profile, sha(encode(pin)))


if __name__ == "__main__":
    main()
