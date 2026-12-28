"""Run the desktop and five adapter checks on macOS, in a disposable profile."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def snapshot(target):
    # Include edits to tracked files, never a local profile or a project cache.
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    digest = hashlib.sha256()
    for key in files.split(b"\0"):
        if not key:
            continue
        name = os.fsdecode(key)
        src = ROOT / name
        if src.is_symlink() or not src.is_file() or not src.resolve().is_relative_to(ROOT):
            raise ValueError(f"Unexpected source file: {name}")
        data = src.read_bytes()
        digest.update(key + b"\0" + hashlib.sha256(data).digest())
        dest = target / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(data)
    # A new installation must work with no historical ZIP or local profile.
    return digest.hexdigest()


def check(base):
    sdk, profile = base / "Проверка SDK", base / "profile"
    profile.mkdir()
    paths = os.environ["PATH"]
    if not shutil.which("mcs") or not shutil.which("mono"):
        hub = Path("/Applications/Unity/Hub/Editor")
        bins = sorted(hub.glob("*/Unity.app/Contents/Resources/Scripting/MonoBleedingEdge/bin"))
        if bins:
            paths = str(bins[-1]) + os.pathsep + paths
    missing = [tool for tool in ("node", "dart", "c++", "mcs", "mono") if not shutil.which(tool, path=paths)]
    if missing:
        raise SystemExit("Missing check dependencies: " + ", ".join(missing))
    env = dict(os.environ, PATH=paths, HOME=str(profile), PYTHONDONTWRITEBYTECODE="1",
               PYTHONNOUSERSITE="1", PYTHONUTF8="1", DART_SUPPRESS_ANALYTICS="true",
               FLUTTER_SUPPRESS_ANALYTICS="true")
    env.setdefault("PUB_CACHE", str(Path.home() / ".pub-cache"))
    env.pop("PYTHONPATH", None)
    fingerprint = snapshot(sdk)
    print("Testing tracked sources SHA-256", fingerprint, flush=True)

    def run(*args):
        subprocess.run(args, cwd=sdk, env=env, check=True, timeout=150)

    python = sys.executable
    subprocess.run([python, "-B", "first_run.py"], cwd=sdk, env=env, input=b"yes\n", check=True, timeout=10)
    run(python, "launch.py", "doctor")
    version = subprocess.check_output([python, "-B", "-c", "from diagnostics import SDK; print(SDK)"],
                                      cwd=sdk, env=env, text=True).strip()
    run(python, "tests/release_cli.py", version,
        "plugins/wordbricks/skills/wordbricks-localize/scripts/wb.py")
    run(python, "wordbricks.py", "check")
    sample = ("wordbricks.py", "export-game", "en", "ru", ".work/level.json", "--length", "5", "--difficulty", "1")
    run(python, *sample)
    run(python, *sample, "--check")
    run(python, "tools/word_labels.py", "--check")
    run(python, "-m", "unittest", "discover", "-s", "tests")
    run(python, "tests/window.py")
    run(python, "wordbricks.py", "contribute", "--all")
    run(python, "-c", "from pathlib import Path; import sys; sys.path.insert(0,'tests'); "
        "from test_edits import runtime_fixture; runtime_fixture(Path('.work/game'))")
    run(python, "project.py", ".work/game", "--check-game")
    env["WB_PYTHON"] = python
    run("node", "tests/volunteer.mjs")
    run("node", "tests/packs.mjs")
    run("node", "--test", "connect/tests/connect.test.mjs")
    (sdk / "pubspec.yaml").write_text(
        'name: wordbricks_local_check\nenvironment:\n  sdk: ">=3.0.0 <4.0.0"\ndependencies:\n  crypto: ^3.0.0\n',
        encoding="utf-8")
    run("dart", "pub", "get", "--offline")
    run("dart", "--enable-asserts", "tests/packs.dart")
    for case in ("connect", "lettering", "surface"):
        run("dart", "--enable-asserts", f"connect/tests/{case}.dart")
    run("c++", "-std=c++17", "-Wall", "-Werror", "-I.work/game/Source", "tests/packs.cpp", "-o", ".work/portable")
    run(".work/portable")
    run("mcs", "-r:System.Runtime.Serialization", "-out:.work/Packs.exe", "unity/WordBricks.cs", "tests/Packs.cs")
    run("mono", ".work/Packs.exe")
    run("mcs", "-out:.work/Connect.exe", "connect/unity/Connect.cs",
        "connect/unity/Expressions.cs", "connect/unity/Text.cs", "connect/unity/DesktopTranslator.cs",
        "connect/tests/Unity.cs")
    run("mono", ".work/Connect.exe")
    print("PASS macOS desktop and adapter checks", fingerprint)


if __name__ == "__main__":
    if sys.platform != "darwin":
        raise SystemExit("This check requires a Mac with an active desktop.")
    import tkinter
    if tkinter.TkVersion < 9:
        raise SystemExit("Use Python with Tk 9 to test menu bar integration.")
    with tempfile.TemporaryDirectory(prefix="WordBricks Приёмка ") as folder:
        check(Path(folder))
