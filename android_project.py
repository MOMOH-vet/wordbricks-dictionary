"""Native Android project linking. Read only known files, never run Gradle or project code."""
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
import re
import stat

import android_connect as android
import connect_install as connect
import instance
import local_catalog
import offline_models
import project

MODULE = "wordbricks"
LIMIT = 256 * 1024
INCLUDE = 'include(":wordbricks")'
DEPENDENCY = 'dependencies { implementation(project(":wordbricks")) }'


def candidate(folder):
    """Do not divert a Flutter project, a Unity export or a non-Android Gradle build."""
    if (folder / "pubspec.yaml").exists() or (folder / "ProjectSettings").is_dir():
        return False
    if not any((folder / ("settings.gradle" + suffix)).exists() for suffix in ("", ".kts")):
        return False
    for suffix in ("", ".kts"):
        script = connect._local_file(folder, "app/build.gradle" + suffix, LIMIT)
        if script and (connect._local_file(folder, "app/src/main/AndroidManifest.xml") or
                       re.search(rb'(?:com\.android\.application|android\.application\b|(?m:^\s*android\s*\{))',
                                 script.read_bytes())):
            return True
    return False


def scripts(folder):
    for name in ("settings.gradle", "app/build.gradle"):
        paths = [name + ext for ext in (".kts", "") if (folder / (name + ext)).exists()]
        if len(paths) != 1:
            raise ValueError("Ambiguous Gradle location")
        path = connect._local_file(folder, paths[0], LIMIT)
        if not path or path.stat().st_nlink != 1:
            raise ValueError("Check Gradle paths")
        yield path


def linked(text, settings):
    # Look for a literal declaration. Do not silently guess at custom dependencies,
    # variables or disabled lines inside comments and multiline strings.
    clean = re.sub(r'(?s:/\*.*?\*/|""".*?"""|\'\'\'.*?\'\'\')|//[^\r\n]*', ' ', text)
    target = r"""['"]:wordbricks['"]"""
    if settings:
        return bool(re.search(r'(?m)^\s*include(?:\s*\(|[ \t]+)[^)\n;]*?' + target, clean))
    return bool(re.search(r'(?:^|[;{\n])\s*implementation(?:\s*\(|[ \t]+)\s*project\s*\(\s*' +
                          target + r'\s*\)', clean))


def installed(folder):
    lock = connect._local_file(folder, MODULE + "/" + android.LOCK, 128 * 1024)
    if not lock or not connect._local_file(folder, MODULE + "/" + android.ASSETS + "routes.json"):
        return None
    try:
        if (b'"wordbricks.android.v1"' in lock.read_bytes() and
                all(linked(path.read_text(encoding="utf-8-sig"), i == 0)
                    for i, path in enumerate(scripts(folder)))):
            return lock
    except (OSError, ValueError):
        pass
    return None


@dataclass(frozen=True)
class GradleFile:
    path: Path
    original: bytes
    mode: int
    proposed: bytes

    def replace(self, source, target):
        with local_catalog.staged_result(self.path, target) as temp:
            temp.chmod(self.mode)
            if (not connect.safe(self.path.parent) or not connect.safe(self.path) or
                    self.path.stat().st_nlink != 1 or self.path.stat().st_size != len(source) or
                    stat.S_IMODE(self.path.stat().st_mode) != self.mode or self.path.read_bytes() != source):
                raise ValueError("Gradle changed during setup")
            temp.replace(self.path)


def gradle_file(path, addition):
    data = path.read_bytes()
    text = data.decode("utf-8-sig")
    if not text.strip() or "\0" in text:
        raise ValueError("Expected a UTF-8 Gradle script")
    after = data
    if not linked(text, addition == INCLUDE):
        if ":wordbricks" in text or re.search(r"""\bproject\s*\(\s*['"]wordbricks['"]""", text):
            raise ValueError("Review the existing WordBricks reference")
        end = b"\r\n" if b"\r\n" in data else b"\n"
        after = data + (b"" if data.endswith(b"\n") else end) + end + addition.encode() + end
    return GradleFile(path, data, stat.S_IMODE(path.stat().st_mode), after)


@dataclass(frozen=True)
class Preview:
    folder: Path
    gradle: tuple
    previous: dict | None

    @property
    def models(self):
        return self.previous["models"] if self.previous else ["enru"]

    @property
    def edits(self):
        return [entry for entry in self.gradle if entry.original != entry.proposed]


def preview(folder):
    if not connect.safe(folder) or not folder.is_dir():
        raise ValueError("Invalid Android project")
    settings, app = scripts(folder)
    files = gradle_file(settings, INCLUDE), gradle_file(app, DEPENDENCY)
    dest = folder / MODULE
    if not connect.safe(dest):
        raise ValueError("Invalid module link")
    previous = android.verify_existing(dest) if dest.exists() else None
    return Preview(folder, files, previous)


def assets(pairs):
    if not pairs or any(pair not in offline_models.MODELS for pair in pairs):
        raise ValueError("Select a model")
    return {f["expectedSha256Hash"]: f for p in pairs for f in offline_models.MODELS[p].values()}


def prepare(pairs, preload, cancelled, *, fetch=offline_models.get_bytes):
    """Only public assets cross the network. Closing the dialog prevents project writes."""
    files = assets(pairs)
    def download(url, size):
        if cancelled.is_set():
            raise InterruptedError()
        return fetch(url, size)
    out = android.files(pairs, fetch=download)
    if preload:
        for descriptor in files.values():
            if cancelled.is_set():
                raise InterruptedError()
            offline_models.asset(descriptor, instance.home() / "translation-cache", download)
    return out


def apply(plan, output):
    """Revalidate the preview after downloads, and undo our changes if any step fails."""
    if preview(plan.folder) != plan:
        raise ValueError("Android project changed since the preview")
    project.connections()
    dest = plan.folder / MODULE
    if plan.previous and plan.previous["files"].keys() - output.keys():
        raise ValueError("Previous module contains extra files")
    with android.publishing(dest, output, update=True, expected=plan.previous), ExitStack() as undo:
        for item in plan.edits:
            item.replace(item.original, item.proposed)
            undo.callback(item.replace, item.proposed, item.original)
        if not installed(plan.folder):
            raise ValueError("Missing Android integration")
        project.remember(plan.folder, dest / android.LOCK, content_only=True)
        undo.pop_all()
