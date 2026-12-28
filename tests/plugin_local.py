"""Install and exercise a real Codex plugin in an offline, disposable macOS profile."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import package_plugin as package

ID = "wordbricks@wordbricks-local"
SKILL = "wordbricks:wordbricks-localize"

# A standalone viewer in a separate process with only the standard library.
# Run after both the installed plugin and its marketplace have been removed.
VIEWER = """
import json, sys, tkinter as tk
from pathlib import Path
ru, en = [json.loads(Path(p).read_bytes()) for p in sys.argv[1:]]
root = tk.Tk()
try:
    labels = {k:tk.Label(root) for k in ru if not k.startswith('@')}
    for widget in labels.values():
        widget.pack()
    def select(data):
        for k, widget in labels.items():
            widget.configure(text=data.get(k, ru[k]).format(level=7))
    buttons = [tk.Button(root, text=code, command=lambda d=data:select(d))
               for code,data in (("RU",ru),("EN",en))]
    for button in buttons:
        button.pack()
    for i,data in ((0,ru),(1,en),(0,ru)):
        buttons[i].invoke()
        root.update()
        assert all(w.winfo_ismapped() and w.cget("text")==data[k].format(level=7) for k,w in labels.items())
finally:
    root.destroy()
"""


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
                    return [s for s in result["skills"] if s.get("pluginId") == ID and s["enabled"]]
            raise RuntimeError("Missing skills/list response")
        finally:
            proc.stdin.close()
            proc.wait()
            timeout.cancel()


def check(tmp, archive=None, screen=False):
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

    market = tmp / "WordBricks offline"
    index = package.MARKET
    (market / index.parent).mkdir(parents=True)
    shutil.copyfile(ROOT / index, market / index)
    files = package.entries()
    if archive is None:
        archive = package.build(tmp / "artifacts", files)
    package.verify(archive, files)
    assert discover(command, options) == []
    app = tmp / "Лаборатория & UI"
    app.mkdir()
    source, host = app / "app_ru.arb", app / "app_en.arb"
    reference = dict(save="Сохранить файл", level="Уровень {level}", exit="Выход",
                     door="Замок", palace="Замок", skip="Назад")
    source.write_text(json.dumps(reference), encoding="utf-8")
    host.write_text(json.dumps(dict(exit="Return to port", skip="")), encoding="utf-8")
    before = source.read_bytes(), host.read_bytes()
    durations = []
    for attempt in range(2):
        if attempt == 0:
            # A Git install receives the directory from the repository as is.
            shutil.copytree(ROOT / package.PLUGIN, market / package.PLUGIN)
            plugin("marketplace", "add", str(market))
        else:
            shutil.rmtree(market / package.PLUGIN)
            with ZipFile(archive) as bundle:
                bundle.extractall(market / package.PLUGIN)
        start = time.perf_counter()
        installed = Path(plugin("add", ID)["installedPath"])
        durations.append(round(1000 * (time.perf_counter() - start)))
        assert installed.is_relative_to(tmp / "CODEX_HOME")
        assert {p.relative_to(installed).as_posix() for p in installed.rglob("*") if p.is_file()} == files.keys()
        for key, data in files.items():
            assert (installed / key).read_bytes() == data
        skill, = discover(command, options)
        assert skill["name"] == SKILL
        assert Path(skill["path"]).resolve() == (installed / package.SKILL / "SKILL.md").resolve()
        run = [*command[:-1], sys.executable, "-I", "-B", "-S", installed / package.SCRIPTS / "wb.py"]

        def helper(*args, run=run, stdin=None):
            return json.loads(subprocess.check_output([*run, *args], input=stdin, **options, timeout=12))

        assert helper("lookup", "ja", "城", "--to", "de")["core"][0]["translation"] == "Burg"
        assert {r["value"] for r in helper("meanings", "ru", "Выйти", "--to", "zh-Hans")["matches"]} == {
            "退出游戏", "退出登录"}
        assert helper("lookup", "zh-Hans", "苹果", "--to", "en")["core"][0]["translation"] == "apple"
        assert {r["id"] for r in helper("meanings", "ru", "замок", "--to", "en", "--core")["matches"]} >= {
            "core.lock", "core.castle"}
        binding = tmp / "bindings.json"
        binding.write_text(json.dumps({"door":"sense.lock", "palace":"sense.castle"}), encoding="utf-8")
        inputs = [source, "--to", "en", "--authored", host]
        bound = [*inputs, "--bindings", binding]
        shared = app / f"bound{attempt}_en.arb"
        assert helper("draft", *bound, "--out", shared, "--strict")["created"]
        assert helper("verify", source, shared, *bound[1:])["counts"]["shared"] == 2
        assert json.loads(shared.read_bytes())["palace"] == "Castle"
        report = helper("preview", *inputs, "--pending", "10")
        assert {r["key"] for r in report["pending"]} == {"palace", "door"}
        target = report["targets"]["en"]
        assert target["protected"] == target["library"] == 2
        answers = tmp / f"answers{attempt}.json"
        review = "-" if attempt else answers
        prepared = helper("prepare", *inputs, "--out", review, "--core")
        assert set(prepared["core"]) == {"door", "palace"}
        assert all({item["conceptId"]: item["translation"] for item in options}
                   == {"castle": "castle", "lock": "lock"} for options in prepared["core"].values())
        assert prepared["pending"] == {"palace":"Замок", "door":"Замок"}
        assert prepared["senses"] == {"Замок": {"castle":"Castle", "lock":"Lock"}}
        template = prepared["review"] if attempt else json.loads(answers.read_bytes())
        assert template == {"revision":target["revision"], "values":{}}
        template["values"].update(door="Lock", palace="Castle")
        payload = json.dumps(template).encode()
        if not attempt:
            answers.write_bytes(payload)
        result = app / f"draft{attempt}_en.arb"
        assert helper("draft", *inputs, "--answers", review, "--out", result, "--strict",
                      stdin=payload if attempt else None)["created"]
        assert answers.exists() == (not attempt) and not (tmp / "-").exists()
        assert helper("verify", source, result, "--to", "en", "--authored", host)["checked"] == 6
        assert before == (source.read_bytes(), host.read_bytes())
    assert (app / "draft0_en.arb").read_bytes() == result.read_bytes()
    plugin("remove", ID)
    assert not installed.exists() and discover(command, options) == []
    plugin("marketplace", "remove", "wordbricks-local")
    shutil.rmtree(market)
    assert not list((tmp / "HOME").glob(".wordbricks*"))
    output = json.loads(result.read_bytes())
    assert output == {"@@locale":"en", "save":"Save file", "level":"Level {level}", "exit":"Return to port",
                      "door":"Lock", "palace":"Castle", "skip":""}
    if screen:
        subprocess.run([*command[:-1], sys.executable, "-I", "-B", "-S", "-c", VIEWER, source, result],
                       **options, check=True, timeout=15)
        print("PASS standalone RU / EN / RU after plugin removal")
    print("PASS offline repository and ZIP installs, discovery, preview/draft/verify, uninstall and independent resources",
          SKILL, "add/reinstall ms", durations)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, help="Previously built plugin to verify and exercise")
    parser.add_argument("--tk", action="store_true", help="Exercise standalone UI after uninstall with Python Tk")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder).resolve(), args.zip, args.tk)
