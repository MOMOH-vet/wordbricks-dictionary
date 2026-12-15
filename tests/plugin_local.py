"""Opt-in macOS smoke check. Local CLI only, no conversations, account or network."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
ID = "wordbricks@wordbricks-local"
SKILL = "wordbricks:wordbricks-localize"


def discover(command, options):
    requests = [
        dict(method="initialize", id=1, params={"clientInfo": {"name": "wb_check", "version": "1"}}),
        dict(method="initialized", params={}),
        dict(method="skills/list", id=2, params={"forceReload": True}),
    ]
    with subprocess.Popen([*command, "app-server", "--stdio"], **options,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        timeout = threading.Timer(15, proc.kill)
        timeout.start()
        try:
            for request in requests:
                print(json.dumps(request), file=proc.stdin, flush=True)
            for line in proc.stdout:
                msg = json.loads(line)
                if msg.get("id") == 2:
                    result = msg["result"]["data"][0]
                    if result["errors"]:
                        raise RuntimeError(result["errors"])
                    return [s["name"] for s in result["skills"] if s.get("pluginId") == ID and s["enabled"]]
            raise RuntimeError("Missing skills/list response")
        finally:
            proc.stdin.close()
            proc.wait()
            timeout.cancel()


def check(tmp):
    codex = shutil.which("codex")
    if not codex or not Path("/usr/bin/sandbox-exec").exists():
        raise SystemExit("Requires macOS sandbox-exec and Codex CLI with local plugin add/remove")
    profile = ('(version 1)(allow default)(deny network*)(deny file-write*)'
               f'(allow file-write* (subpath {json.dumps(str(tmp))}) (literal "/dev/null"))')
    command = ["/usr/bin/sandbox-exec", "-p", profile, codex]
    env = {"PATH": os.environ["PATH"], "LANG": "en_US.UTF-8"}
    for name in ("HOME", "CODEX_HOME", "TMPDIR", "XDG_CACHE_HOME"):
        (tmp / name).mkdir()
        env[name] = str(tmp / name)
    options = dict(env=env, cwd=tmp)

    def plugin(*args):
        return json.loads(subprocess.check_output([*command, "plugin", *args, "--json"],
                                                  **options, timeout=15))

    market = tmp / "sdk"
    index = Path(".agents/plugins/marketplace.json")
    (market / index.parent).mkdir(parents=True)
    shutil.copyfile(ROOT / index, market / index)
    source = ROOT / "plugins/wordbricks"
    shutil.copytree(source, market / "plugins/wordbricks")
    assert discover(command, options) == []
    plugin("marketplace", "add", str(market))
    for _ in range(2):
        installed = Path(plugin("add", ID)["installedPath"])
        assert installed.is_relative_to(tmp / "CODEX_HOME")
        for path in source.rglob("*"):
            if path.is_file():
                assert (installed / path.relative_to(source)).read_bytes() == path.read_bytes()
        assert discover(command, options) == [SKILL]
    plugin("remove", ID)
    assert not installed.exists() and discover(command, options) == []
    plugin("marketplace", "remove", "wordbricks-local")
    print("PASS install, rediscovery, removal:", SKILL)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder).resolve())
