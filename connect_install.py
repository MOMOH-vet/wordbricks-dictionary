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


@contextmanager
def install(root, platform):
    if not platform:
        yield
        return
    if platform not in PATHS:
        raise ValueError("Выберите Web, Flutter или Unity")
    dest = root / PATHS[platform]
    if not safe(dest.parent) or not safe(dest) or not dest.resolve().is_relative_to(root):
        raise ValueError("Проверьте путь WordBricks Connect")
    files = {}
    for part in FILES[platform]:
        src = SOURCE / platform.lower() / part
        if not src.is_file() or not src.resolve().is_relative_to(SOURCE):
            raise ValueError("Нужна полная версия SDK с WordBricks Connect")
        files[part.removeprefix("lib/")] = src.read_bytes()
    if dest.exists():
        if not dest.is_dir() or not matches(dest, files, unity_metadata=platform == "Unity"):
            raise ValueError(f"Папка {PATHS[platform]} уже занята. Сохраните её отдельно")
        yield
        return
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
    if locale not in project.NAMES:
        return None
    return _local_file(root, f"lib/l10n/app_{locale}.arb")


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
