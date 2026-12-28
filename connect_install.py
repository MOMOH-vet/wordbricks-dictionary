"""Opt-in, offline Connect installation. Never execute project code or merge user files."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import stat

SOURCE = Path(__file__).resolve().parent / "connect"
PATHS = {"Flutter": "lib/wordbricks_connect", "Unity": "Packages/uz.vet-ka.wordbricks.connect",
         "Web": "wordbricks-connect"}
FILES = {
    "Flutter": ("lib/wordbricks_connect.dart", "lib/expressions.dart", "lib/text.dart", "lib/desktop.dart", "lib/lettering.dart", "lib/surface.dart", "LICENSE"),
    "Unity": ("Connect.cs", "Expressions.cs", "Text.cs", "DesktopTranslator.cs", "WordBricks.Connect.asmdef", "package.json", "LICENSE"),
    "Web": ("local.mjs", "connect.mjs", "text.mjs", "languages.json", "author.mjs", "scenes.mjs", "engine.mjs", "balloons.mjs", "inscriptions.mjs", "visual.mjs", "surface.mjs", "reader.mjs", "edition.mjs", "expressions.mjs", "install-models.mjs",
            "package.json", "LICENSE", "engine/NOTICE.txt", "engine/Apache-2.0.txt",
            "engine/MPL-2.0.txt", "engine/models.json")
}


def detect(root):
    if (root / "Assets").is_dir() and (root / "ProjectSettings").is_dir():
        return "Unity"
    if (root / "pubspec.yaml").is_file():
        return "Flutter"
    if any((root / f).is_file() for f in ("package.json", "index.html")):
        return "Web"
    return None


def safe(path):
    return not (path.is_symlink() or (path.exists() and
        getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def matches(dest, files, *, unity_metadata=False):
    if not safe(dest) or not dest.is_dir():
        return False
    # Validate directories before reading any nested file. Reject unexpected
    # contents so rollback cannot remove a newly created user file.
    directories = {Path(key).parent for key in files}
    for path in dest.rglob("*"):
        if not safe(path):
            return False
        part = path.relative_to(dest)
        if path.is_dir():
            if part not in directories:
                return False
        elif not path.is_file():
            return False
        elif part.as_posix() not in files:
            # Unity assigns GUIDs on import. Ignore only companions of known
            # package files on reconfiguration. Rollback always stays strict.
            if not (unity_metadata and part.suffix == ".meta" and part.with_suffix("").as_posix() in files):
                return False
    return all((dest / part).is_file() and (dest / part).stat().st_size == len(data)
               and (dest / part).read_bytes() == data for part, data in files.items())


def present(root, platform):
    dest = root / PATHS[platform]
    if not safe(dest.parent) or not safe(dest) or not dest.is_dir():
        return False
    entry = dest / FILES[platform][0].removeprefix("lib/")
    return safe(entry) and entry.is_file()


# Audited Connect 0.30 and 0.31–0.33 packages. Code may migrate only on
# explicit project setup. Startup still accepts generated tables alone.
MIGRATIONS = {
    "Web": {
        "1b5e352424704e83af490ac1ee26057b6209052ee45a238af9a47a499974fa66": ("local.mjs", "connect.mjs", "text.mjs"),
        "8dfdc89e6b90b1c202a6e790c5eda8961fa12c3f34aa36a87fb7e08eca603468": ("local.mjs", "text.mjs"),
    },
    "Flutter": {
        "5beebea01b896b1d47f0cce431318fc679578d81ad5cc49905157c29059fee58": ("wordbricks_connect.dart", "text.dart"),
        "a7ecfee26e29a1a3c6163ffa4d7ae7dd601de4e56587f070f92a16a2e7fac53f": ("wordbricks_connect.dart", "text.dart"),
    },
    "Unity": {
        digest: ("Text.cs",) for digest in (
            "5d6c48deed65b1e62c8ccfd46567150cf9b64bc6ff80a6fba8e5cccdf534c538",
            "7bb9b76c2591a1f1bf388ff8df18e919456b95ba918ed78d908f3d9707065fb8")
    },
}


TABLES = {"Web": ("expressions.mjs", "languages.json"), "Flutter": ("expressions.dart",),
          "Unity": ("Expressions.cs",)}


def package_files(platform):
    files = {}
    for part in FILES[platform]:
        src = SOURCE / platform.lower() / part
        if not src.is_file() or not src.resolve().is_relative_to(SOURCE):
            raise ValueError("Нужна полная версия SDK с WordBricks Connect")
        files[part.removeprefix("lib/")] = src.read_bytes()
    return files


def package_digest(platform, files=None):
    from local_catalog import encode, sha
    if files is None:
        files = package_files(platform)
    return sha(encode({name:sha(data) for name,data in files.items()}))


def preview(root, config):
    """Compare managed files without importing them or following project links."""
    from local_catalog import regular
    platform = config["platform"]
    files = package_files(platform)
    dest = root / PATHS[platform]
    tables = set(TABLES[platform])
    def versions(package):
        return dict(code=package_digest(platform, {k:v for k,v in package.items() if k not in tables}),
                    tables=package_digest(platform, {k:v for k,v in package.items() if k in tables}))
    result = dict(platform=platform, state="review", available=package_digest(platform, files),
                  versions=dict(available=versions(files)))
    if not safe(dest.parent) or not safe(dest) or not dest.is_dir():
        return result
    current = {}
    for name in files:
        path = _local_file(dest, name)
        if path is None or not regular(path, 4 * 1024 * 1024):
            return result
        current[name] = path.read_bytes()
    if not matches(dest, current, unity_metadata=platform == "Unity"):
        return result
    changed = {name for name in current if current[name] != files[name]}
    installed = package_digest(platform, current)
    result["versions"]["installed"] = versions(current)
    result.update(installed=installed, tables=sorted(changed & tables), code=sorted(changed - tables))
    if not changed:
        result["state"] = "current"
    elif config.get("adapterSha256") == installed and changed <= tables:
        result["state"] = "tables"
    elif installed in MIGRATIONS[platform] and changed <= tables.union(MIGRATIONS[platform][installed]):
        result["state"] = "migration"
    return result


@contextmanager
def _refresh_tables(dest, platform, files, previous, migration=()):
    """Check every file first. Leave author's changes and Unity GUIDs untouched."""
    from local_catalog import regular
    from local_catalog import save_result
    tables = TABLES[platform] + migration
    original = dict(files)
    for name in tables:
        path = dest / name
        if not safe(path) or not regular(path, 4 * 1024 * 1024):
            raise ValueError("Проверьте языковые файлы Connect")
        original[name] = path.read_bytes()
    if (package_digest(platform, original) != previous
            or not matches(dest, original, unity_metadata=platform == "Unity")):
        raise ValueError("Модуль Connect изменился. Проверьте его перед обновлением языков")
    written = []
    try:
        for name in tables:
            if original[name] == files[name]:
                continue
            path = dest / name
            if not safe(path) or path.read_bytes() != original[name]:
                raise ValueError("Языковой файл Connect изменился")
            save_result(path, files[name])
            written.append(name)
        if not matches(dest, files, unity_metadata=platform == "Unity"):
            raise ValueError("Проверка обновлённого Connect не пройдена")
        yield
    except Exception:
        for name in reversed(written):
            path = dest / name
            if safe(path) and path.is_file() and path.read_bytes() == files[name]:
                save_result(path, original[name])
        raise


@contextmanager
def install(root, platform, *, update_from=None, migrate=False):
    if not platform:
        yield
        return
    if platform not in PATHS:
        raise ValueError("Выберите Web, Flutter или Unity")
    dest = root / PATHS[platform]
    if not safe(dest.parent) or not safe(dest) or not dest.resolve().is_relative_to(root):
        raise ValueError("Проверьте путь WordBricks Connect")
    files = package_files(platform)
    if dest.exists():
        if matches(dest, files, unity_metadata=platform == "Unity"):
            yield
        elif (update_from or migrate) and dest.is_dir():
            previous, migration = update_from, ()
            if migrate:
                status = preview(root, {"platform": platform, "adapterSha256": update_from})
                if status["state"] == "migration" and update_from in (None, status["installed"]):
                    previous = status["installed"]
                    migration = MIGRATIONS[platform][previous]
                elif not previous:
                    raise ValueError("Проверьте установленную версию Connect")
            with _refresh_tables(dest, platform, files, previous, migration):
                yield
        else:
            raise ValueError(f"Папка {PATHS[platform]} уже занята. Сохраните её отдельно")
        return
    if update_from:
        raise ValueError("Не удалось найти подключённый модуль Connect")
    dest.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=dest.parent, prefix=".wb-") as temp:
        stage = Path(temp) / "connect"
        for part, data in files.items():
            target = stage / part
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if dest.exists() or not safe(dest):
            raise ValueError("Папка проекта изменилась")
        stage.rename(dest)
        try:
            yield
        except Exception:
            if matches(dest, files):
                dest.rename(stage)
            raise


def _local_file(root, relative, limit=4 * 1024 * 1024):
    """Only inspect known files within the selected folder, never project code."""
    path = root
    if not safe(root) or not root.is_dir():
        return None
    for part in Path(relative).parts:
        if part in ("", ".", "..") or Path(part).anchor:
            return None
        path = path / part
        if not safe(path):
            return None
    if path.is_file() and path.stat().st_size <= limit:
        return path
    return None


def embedded(root):
    """Identify vendored modules. Files alone cannot establish runtime use or locales."""
    result = {}
    if _local_file(root, "wordbricks/wordbricks.lock.json", 128 * 1024):
        from android_project import installed
        android = installed(root)
        if android:
            result["Android"] = android
    package = Path("packages/wordbricks_connect")
    dart = _local_file(root, package / "lib/wordbricks_connect.dart")
    spec = _local_file(root, "pubspec.yaml", 256 * 1024)
    if (dart and spec and b"class WordBricksConnect" in dart.read_bytes()
            and package.as_posix().encode() in spec.read_bytes()):
        result["Flutter"] = dart
    for directory in ("vendor/wordbricks", "web/assets/js/wordbricks", "assets/js/wordbricks"):
        path = Path(directory)
        reader = _local_file(root, path / "reader.mjs")
        if (reader and _local_file(root, path / "visual.mjs") and _local_file(root, path / "surface.mjs")
                and b"export function createPageReader(" in reader.read_bytes()):
            result["Web"] = reader
            break
    return result


def flutter_strings(root, locale):
    import project
    if locale not in project.UI_NAMES:
        return None
    # Flutter convention uses underscores for script tags. Preserve an existing
    # BCP 47 file too. Two competing authored sources require an explicit choice.
    choices = (locale.replace("-", "_"), locale) if "-" in locale else (locale,)
    paths = [path for code in choices if (path := _local_file(root, f"lib/l10n/app_{code}.arb"))]
    return paths[0] if len(paths) == 1 else None


def link_existing(root):
    """Register a recognized project locally. Do not install, build or write into it."""
    import project
    root = root.resolve()
    modules = embedded(root)
    config = project.read_config(root)
    content = project.read_content(root)
    if not modules and not content and not (config and "source" in config):
        return False
    if content and not modules and not present(root, content["platform"]):
        return False  # A partial managed install still needs the normal repair flow.
    previous = next((r for r in project.connections() if Path(r["folder"]) == root), {})
    if config and "source" in config:
        source = previous.get("arb") or flutter_strings(root, config["source"])
        project.remember(root, project.project_path(root), source)
    else:
        target = project.content_path(root) if content else next(iter(modules.values()))
        project.remember(root, target, content_only=True)
    return True


def interface_coverage(root, source, config):
    """Count compiled translations with the same authored ARBs as the Flutter build."""
    import project
    if source and source == flutter_strings(root, config["source"]):
        authored = [path for row in config["languages"]
                    if (path := flutter_strings(root, row["locale"]))]
        if authored:
            summary = project.build_ui(root, source, authored=authored)
            return {code: (sum(item["kinds"].values()), summary["total"], code in summary["distributed"])
                    for code, item in summary["languages"].items()}
    return {}
