"""Offline Git and release checks. Only the explicit setup command downloads Gitleaks."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

VERSION = "8.30.1"
ARCHIVES = {
    "darwin_arm64": "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
    "darwin_x64": "dfe101a4db2255fc85120ac7f3d25e4342c3c20cf749f2c20a18081af1952709",
    "linux_x64": "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    "linux_arm64": "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
    "windows_x64": "d29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e",
    "windows_arm64": "b95f5e4f5c425cedca7ee203d9afd29597e692c4924a12ed42f970537c72cc0f",
}
EXE = "gitleaks.exe" if os.name == "nt" else "gitleaks"
HERE = Path(__file__).resolve().parent


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def storage():
    return Path(os.fsdecode(git("rev-parse", "--absolute-git-dir").rstrip(b"\n"))) / "wordbricks-privacy"


def setup(hooks=False):
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(machine, machine)
    target = platform.system().lower() + "_" + arch
    if target not in ARCHIVES:
        raise SystemExit("No pinned Gitleaks build for this platform.")
    root = storage()
    root.mkdir(mode=0o700, exist_ok=True)
    name = f"gitleaks_{VERSION}_{target}." + ("zip" if os.name == "nt" else "tar.gz")
    url = f"https://github.com/gitleaks/gitleaks/releases/download/v{VERSION}/{name}"
    raw = subprocess.check_output(["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir",
                                   "=https", "--retry", "2", "--max-time", "100", url])
    if hashlib.sha256(raw).hexdigest() != ARCHIVES[target]:
        raise SystemExit("Invalid Gitleaks archive digest.")
    if os.name == "nt":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            binary = archive.read(EXE)
    else:
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            binary = archive.extractfile(EXE).read()
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        tool = Path(tmp) / EXE
        tool.write_bytes(binary)
        tool.chmod(0o700)
        tool.replace(root / EXE)
    if hooks:
        install_hooks(root)


def install_hooks(root):
    # Copy the reviewed scripts. A later checkout cannot replace local hook code.
    if subprocess.run(["git", "config", "--get", "core.hooksPath"], stdout=subprocess.DEVNULL).returncode != 1:
        raise SystemExit("Existing core.hooksPath. Keep your hooks and integrate the checks manually.")
    hooks = Path(os.fsdecode(git("rev-parse", "--git-path", "hooks").rstrip(b"\n")))
    hooks.mkdir(exist_ok=True)
    commands = {"pre-commit": "staged", "commit-msg": 'message "$1"'}
    header = "#!/bin/sh\n# WordBricks privacy hook v1\n"
    for name in commands:
        path = hooks / name
        if path.is_symlink() or (path.exists() and not path.read_bytes().startswith(header.encode())):
            raise SystemExit(f"Existing {name} hook. Nothing replaced.")
    for name in ("privacy.py", "gitleaks.toml"):
        shutil.copyfile(HERE / name, root / name)
    shutil.copyfile(".gitignore", root / "deny-paths")
    for name, args in commands.items():
        script = shlex.join([Path(sys.executable).as_posix(), "-I", "-B", (root / "privacy.py").as_posix()])
        path = hooks / name
        path.write_text(header + f"exec {script} {args}\n", encoding="utf-8", newline="\n")
        path.chmod(0o700)


def scan(args, data=None):
    tool = storage() / EXE
    if not tool.is_file():
        raise SystemExit("Run python tools/privacy.py setup in this checkout first.")
    # Never put a secret, a command line excerpt or a raw report in CI output.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITLEAKS_")}
    with tempfile.TemporaryDirectory() as tmp:
        blank = Path(tmp) / "empty"
        blank.touch()
        result = subprocess.run([str(tool), *args, "--config", str(HERE / "gitleaks.toml"),
            "--gitleaks-ignore-path", str(blank), "--ignore-gitleaks-allow", "--redact=100",
            "--exit-code=23", "--no-banner", "--no-color", "--log-level=error",
            "--report-format=json", "--report-path=-"], capture_output=True, input=data, env=env)
    if result.returncode == 23:
        if not os.environ.get("GITHUB_ACTIONS"):
            for hit in json.loads(result.stdout)[:8]:
                print("Check", ascii(hit["File"]), "line", hit["StartLine"], hit["RuleID"], file=sys.stderr)
        raise SystemExit("Possible secret. Remove private data before sharing.")
    if result.returncode:
        raise SystemExit("Gitleaks could not complete. Check setup and the local rules.")


def check_tree(staged):
    # Also reject ignored names added with git add -f, even if the content is innocuous.
    policy = HERE / "deny-paths"
    with tempfile.TemporaryDirectory() as tmp:
        if not policy.is_file():
            policy = Path(tmp) / "paths"
            policy.write_bytes(git("show", ":.gitignore" if staged else "HEAD:.gitignore"))
        if git("-c", "core.ignorecase=true", "ls-files", "-ci", "-z", "--exclude-from=" + str(policy)):
            raise SystemExit("Private or generated files in Git. Check git ls-files -ci --exclude-from=.gitignore.")
    if staged:
        scan(["git", "--pre-commit", "--staged", "."])
    else:
        scan(["git", "--log-opts=HEAD", "."])


def check_release(folder):
    scan(["dir", "--max-archive-depth=2", str(folder)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("setup", "staged", "history", "message", "release"))
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--hooks", action="store_true")
    args = parser.parse_args()
    if args.mode == "setup":
        setup(args.hooks)
    elif args.mode == "message" and args.path:
        scan(["stdin"], args.path.read_bytes())
    elif args.mode == "release" and args.path and args.path.is_dir():
        check_release(args.path)
    elif args.mode in ("staged", "history"):
        check_tree(args.mode == "staged")
    else:
        parser.error("Expected an existing file or release folder.")


if __name__ == "__main__":
    main()
