"""End-to-end check on a disposable, already initialized desktop (including an older bootstrap)."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory


def check(expected, plugin=None, previous_plugin=None):
    def run(*args):
        return subprocess.check_output([sys.executable, "-B", "-X", "utf8", *args], timeout=30)

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        project = root / "Проверка SDK"
        project.mkdir()

        def cli(*args):
            return run("launch.py", "--project-cli", project, *args)

        cli("ru", "en")
        cli("ru", "uz", "kk", "--content-only", "Web")
        cli("ru", "--all-languages", "--with-content", "Web")
        ui = project/"wordbricks.json"
        before = ui.read_bytes(), ui.stat().st_mtime_ns
        assert json.loads(cli("--sync-languages")) == {}
        assert (ui.read_bytes(), ui.stat().st_mtime_ns) == before
        status = json.loads(cli("--updates"))
        assert status["sdk"] == expected and status["adapter"]["state"] == "current"
        assert status["ui"]["manual"] == ["en"] and status["content"]["manual"] == ["uz","kk"]
        for kind in ("ui","content"):
            assert "zh-Hans" in status[kind]["languages"]
        src = project/"app_ru.json"
        src.write_text(json.dumps({"list":"Обновить","app":"Обновить"}), encoding="utf8")
        keys = project/"keys.json"
        keys.write_text(json.dumps({"list":"content.refresh","app":"catalog.115"}), encoding="utf8")
        queue = root/"queue.json"
        assert json.loads(cli("--json", src, "--queue", queue))["keys"] == 2
        assert json.loads(cli("--json", src, "--queue", queue, "--bindings", keys))["keys"] == 0
        dest = root/"export.json"
        report = json.loads(cli("--json",src,"--bindings",keys,"--export-ui",dest))
        assert "zh-Hans" in report["distributed"]
        results = {row["id"]:row["value"] for row in json.loads(dest.read_bytes())["overrides"]
                   if row["locale"] == "zh-Hans"}
        assert results == {"list":"刷新", "app":"更新"}
        print("Desktop CLI", expected, "verified", len(status["ui"]["languages"]), "targets")
        if plugin:
            favorite = json.loads(run(plugin, "meanings", "en", "Add to favorites", "--to", "zh-Hans"))
            assert {item["value"] for item in favorite["matches"]} == {"添加到收藏"}
        for edition in filter(None, (plugin, previous_plugin)):
            results = json.loads(run(edition, "meanings","ru","Выйти","--to","zh-Hans"))
            assert {row["value"] for row in results["matches"]} == {"退出登录","退出游戏"}
            print("Verified both Chinese meanings with the pinned plugin")


if __name__ == "__main__":
    check(*sys.argv[1:])
