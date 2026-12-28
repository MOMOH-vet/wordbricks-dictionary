"""Prepare an optional local Connect engine. No project text, npm, or project scripts."""
import argparse
import base64
import gzip
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.request import HTTPSHandler, build_opener

import connect_install
from http_body import checked_body
import instance
import project
from wordbricks import _NoRedirect, encode, save_result, sha

WEB = connect_install.SOURCE / "web"
FLUTTER = connect_install.SOURCE / "flutter/offline"
MOBILE_FILES = ("lib/wordbricks_offline.dart", "bridge.html", "pubspec.yaml")
MODELS = json.loads((WEB / "engine/models.json").read_bytes())
RUNTIME = dict(name="https://registry.npmjs.org/@browsermt/bergamot-translator/-/bergamot-translator-0.4.9.tgz",
               size=1852075, expectedSha256Hash="9011be93222d839d7448ffdf00549d53ce8f541fd782ffc79779d1756397c41f")
MODEL_ORIGIN = ("https://storage.googleapis.com/download/storage/v1/b/"
                "moz-fx-translations-data--303e-prod-translations-data/o/models%2F")
RUNTIME_FILES = ("translator.js", "worker/translator-worker.js",
                 "worker/bergamot-translator-worker.js", "worker/bergamot-translator-worker.wasm")


def location(settings):
    """A project-independent versioned tool. Settings contain only language codes and platform."""
    settings = {k:v for k,v in settings.items() if k not in ("languageSelection", "adapterSha256")}
    version = [sha((WEB / key).read_bytes()) for key in (*connect_install.FILES["Web"], "worker.mjs")]
    if settings["platform"] == "Flutter":
        version.extend(sha((FLUTTER / key).read_bytes()) for key in MOBILE_FILES)
    return instance.home() / "translation-engines" / sha(encode([1, settings, version, RUNTIME]))[:20]


def plan(source, languages):
    """Count the shared pivot once. A dictionary-only language needs zero weights."""
    project.content_config("Web", source, languages)
    legs, lookup = {}, []
    for target in languages:
        direct = source + target
        path = [direct] if direct in MODELS else [source+"en", "en"+target]
        if all(pair in MODELS for pair in path):
            for pair in path:
                legs[pair] = MODELS[pair]
        else:
            lookup.append(target)
    assets = {f["expectedSha256Hash"]:f for pair in legs.values() for f in pair.values()}
    return dict(source=source, languages=languages, models=list(legs), lookup=lookup,
                modelBytes=sum(f["size"] for f in assets.values()))


def get_bytes(url, limit):
    if url != RUNTIME["name"] and not url.startswith(MODEL_ORIGIN):
        raise ValueError("Unknown translation model origin")
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    with build_opener(_NoRedirect(), HTTPSHandler(context=context)).open(url, timeout=90) as response:
        return checked_body(response, limit)


def asset(file, cache, fetch):
    size, digest = file["size"], file["expectedSha256Hash"]
    if not 0 < size <= 64*1024*1024 or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Missing model size or SHA-256")
    path = cache / digest
    if not connect_install.safe(path):
        raise ValueError("Invalid model cache")
    if path.is_file() and path.stat().st_size == size:
        data = path.read_bytes()
        if sha(data) == digest:
            return data
    if fetch is None:
        raise ValueError("Нет проверенного локального файла модели")
    data = fetch(file["name"], size + 65536)
    if file != RUNTIME and data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=BytesIO(data)) as stream:
            data = stream.read(size+1)
    if len(data) != size or sha(data) != digest:
        raise ValueError("Не совпадает размер или контрольная сумма модели")
    save_result(path, data)
    return data


def runtime_files(data):
    # Read four fixed members of a pinned archive. No npm lifecycle or tar extraction.
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as tar:
        for key in RUNTIME_FILES:
            member = tar.getmember("package/"+key)
            if not member.isfile() or member.size > 8*1024*1024:
                raise ValueError("Unexpected engine archive")
            content = tar.extractfile(member).read()
            if key == "worker/translator-worker.js":
                # Node: support spaces, non-ASCII paths and Windows file URLs.
                content = content.replace(b"readFile(url.pathname)", b"readFile(url)")
                content = content.replace(b"new URL(`file://${__filename}`)",
                                          b"require('node:url').pathToFileURL(__filename)")
            yield "engine/"+key, content
    yield "engine/worker/package.json", b'{"type":"commonjs"}\n'


def mobile_files(settings, models, runtime):
    # Reuse the same pinned runtime in a WebView that cannot access the
    # network or local filesystem. All bytes cross from the Flutter asset bundle.
    worker = runtime["engine/worker/translator-worker.js"]
    for old, new in (
        (b"await self.fetch(new URL('./bergamot-translator-worker.wasm', self.location))",
         b"new Response(this.options.wasm,{headers:{'Content-Type':'application/wasm'}})"),
        (b"self.importScripts('bergamot-translator-worker.js')", b"self.importScripts(this.options.glue)"),
    ):
        if worker.count(old) != 1:
            raise ValueError("Unexpected mobile engine")
        worker = worker.replace(old, new)
    worker_path = "engine/worker/mobile-worker.js"
    yield worker_path, worker
    bridge = (FLUTTER / "bridge.html").read_bytes().replace(b"\r\n", b"\n")
    script = bridge.split(b"<script>", 1)[1].split(b"</script>", 1)[0]
    bridge = bridge.replace(b"WB_SCRIPT_HASH", base64.b64encode(bytes.fromhex(sha(script))))
    yield "bridge.html", bridge
    checked = {"bridge.html": bridge, worker_path: worker}
    for ext in ("js", "wasm"):
        key = "engine/worker/bergamot-translator-worker." + ext
        checked[key] = runtime[key]
    manifest = encode(dict(settings=settings, models=models, runtime={k:sha(v) for k,v in checked.items()}))
    yield "mobile.json", manifest
    library = "lib/wordbricks_offline.dart"
    yield library, (FLUTTER / library).read_bytes().replace(b"WB_ASSET_ID", sha(manifest).encode())
    yield "pubspec.yaml", (FLUTTER / "pubspec.yaml").read_bytes()


def kit_files(settings, cache, fetch, cancelled=None):
    def load(file):
        if cancelled and cancelled.is_set():
            raise ValueError("Загрузка отменена")
        return asset(file, cache, fetch)

    summary = plan(settings["source"], settings["languages"])
    if not summary["models"]:
        raise ValueError("Для выбранных языков доступны только словарь и правки автора")
    runtime = dict(runtime_files(load(RUNTIME)))
    yield from runtime.items()
    for key in connect_install.FILES["Web"]:
        if key not in ("engine/models.json","install-models.mjs","package.json"):
            yield key, (WEB/key).read_bytes()
    yield "package.json", b'{"type":"module","private":true}\n'
    yield "worker.mjs", (WEB/"worker.mjs").read_bytes()
    yield "settings.json", encode(settings)
    models, done = {}, set()
    for pair in summary["models"]:
        models[pair] = {}
        for key, row in MODELS[pair].items():
            digest = row["expectedSha256Hash"]
            models[pair][key] = dict(row, name="weights/"+digest)
            if digest not in done:
                yield "engine/weights/"+digest, load(row)
                done.add(digest)
    yield "engine/models.json", encode(models)
    if settings["platform"] == "Flutter":
        yield from mobile_files(settings, models, runtime)


def install(settings, destination=None, *, cache=None, fetch=get_bytes, cancelled=None):
    """Install only into a new directory, or check every byte on a repeated run."""
    verified = project.content_config(settings["platform"], settings["source"], settings["languages"],
                                      selection=settings.get("languageSelection"), installed=settings.get("adapterSha256"))
    if verified != settings:
        raise ValueError("Проверьте настройки проекта")
    cache = cache or instance.home() / "translation-cache"
    destination = Path(destination or location(verified)).absolute()
    if (not all(connect_install.safe(p) for p in (destination, destination.parent, cache, cache.parent))
            or destination.resolve().is_relative_to(cache.resolve())
            or cache.resolve().is_relative_to(destination.resolve())):
        raise ValueError("Проверьте папки для моделей")
    destination.parent.mkdir(exist_ok=True, parents=True)
    cache.mkdir(exist_ok=True, mode=0o700, parents=True)
    with instance.project_write(destination), TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "kit"
        expected = set()
        existing = destination.exists()
        for key, data in kit_files(verified, cache, fetch, cancelled):
            if cancelled and cancelled.is_set():
                raise ValueError("Загрузка отменена")
            expected.add(key)
            if existing:
                file = destination/key
                if (not all(connect_install.safe(p) for p in (file, file.parent, file.parent.parent))
                        or not file.is_file() or not project.regular(file,len(data)) or file.read_bytes()!=data):
                    raise ValueError("Папка занята. Выберите новую папку для языкового пакета")
            else:
                file = stage/key
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
        if existing:
            directories = {Path(key).parent for key in expected}
            if any(not connect_install.safe(p) or (p.relative_to(destination) not in directories if p.is_dir()
                   else p.relative_to(destination).as_posix() not in expected) for p in destination.rglob("*")):
                raise ValueError("Посторонние файлы в папке пакета")
        else:
            if destination.exists() or not connect_install.safe(destination) or (cancelled and cancelled.is_set()):
                raise ValueError("Папка пакета изменилась")
            stage.rename(destination)
    return destination


def ui_plan(report, *, allow_empty=False):
    """Only supported missing labels. Do not send metadata, IDs, aliases or existing translations."""
    if report["scope"] == "catalog":
        raise ValueError("Выберите файл строк проекта")
    pending = [row for row in report["rows"] if row["kind"] == "original" and row["id"]
               and "unsupported" not in row["issues"] and not row["id"].startswith("name_")
               and any(c.isalpha() for c in row["original"])]
    if not pending:
        if allow_empty:
            return dict(source=report["source"], languages=[], models=[], lookup=[], modelBytes=0, count=0), []
        raise ValueError("Нет пропусков для перевода обычного текста")
    summary = plan(report["source"], list(dict.fromkeys(row["locale"] for row in pending)))
    rows = [row for row in pending if row["locale"] not in summary["lookup"]]
    if not rows and not allow_empty:
        raise ValueError("Для оставшихся языков доступны библиотека и правки автора")
    summary["count"] = len(rows)
    return summary, rows


def node_binary(node, folder):
    """Never pick a project executable, relative command, shell wrapper or script."""
    path = Path(node)
    name = "node.exe" if sys.platform == "win32" else "node"
    if (not path.is_absolute() or path.name.lower() != name or not path.is_file()
            or not os.access(path, os.X_OK) or path.is_relative_to(folder.resolve())
            or path.resolve().is_relative_to(folder.resolve()) or path.resolve().name.lower() != name):
        raise ValueError("Выберите доверенный Node.js 22 вне папки проекта")
    return path.resolve()


def _ui_results(node, kit, names, items, cancelled):
    # Never use a shell, user preload options, project paths or labels in argv.
    env = {k:os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR") if k in os.environ}
    body = encode(dict(names=names, items=items)) + b"\n"
    deadline = monotonic() + min(900, 60 + len(items))
    if cancelled and cancelled.is_set():
        raise ValueError("Подготовка отменена")
    with subprocess.Popen([str(node), "./worker.mjs", "--ui"], cwd=kit, env=env,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            while True:
                if cancelled and cancelled.is_set():
                    raise ValueError("Подготовка отменена")
                if monotonic() > deadline:
                    raise ValueError("Перевод занял слишком много времени. Проверьте Node.js и модели")
                try:
                    raw, _ = child.communicate(body, timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    body = None
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    if child.returncode:
        raise ValueError("Не удалось подготовить черновики. Нужен Node.js 22 или новее")
    try:
        values = json.loads(raw)
        if isinstance(values, list) and len(values) == len(items):
            return values
    except ValueError:
        pass
    raise ValueError("Не удалось прочитать результат перевода")


def draft_ui(folder, source, node, revision, *, fetch=None, cancelled=None, authored=()):
    """Return private suggestions. The caller must review and explicitly save each change."""
    binary = node_binary(node, folder)
    config, labels, raw, host, current = project.snapshot(folder, source, authored)
    if current != revision:
        raise ValueError("Проект изменился. Обновите переводы")
    details, rows = ui_plan(project.report(config, source, labels, raw, host))
    targets = [code for code in details["languages"] if code not in details["lookup"]]
    settings = project.content_config("Web", config["source"], targets)
    # A Web kit doubles as the local authoring engine, including for UI-only projects.
    kit = install(settings, fetch=fetch, cancelled=cancelled)
    items = list(dict.fromkeys((r["locale"], r["original"]) for r in rows))
    values = _ui_results(binary, kit, list(config.get("names", {})), items, cancelled)
    suggestions = {}
    for (target, original), value in zip(items, values):
        try:
            project.validate_message(original, value)
        except ValueError:
            continue
        if value.strip().casefold() != original.strip().casefold():
            suggestions[target, original] = value
    if project.snapshot(folder, source, authored)[-1] != revision:
        raise ValueError("Строки изменились. Обновите переводы")
    return dict(revision=revision, changes=[
        dict(locale=r["locale"], id=r["id"], original=r["original"], value=suggestions[r["locale"],r["original"]])
        for r in rows if (r["locale"],r["original"]) in suggestions])


def main():
    parser = argparse.ArgumentParser(description="Локальные модели WordBricks Connect")
    parser.add_argument("project", type=Path)
    parser.add_argument("--output", type=Path, help="Новая папка для моделей или новый JSON с черновиками --ui")
    parser.add_argument("--offline", action="store_true", help="Не обращаться к сети")
    parser.add_argument("--ui", type=Path, help="Файл исходных строк интерфейса ARB, JSON или UI_TEXT")
    parser.add_argument("--authored", type=Path, action="append", default=[], help="Файл переводов автора для --ui")
    parser.add_argument("--node", type=Path, help="Полный путь к доверенному Node.js 22 для --ui")
    parser.add_argument("--download", action="store_true", help="Разрешить загрузку недостающих моделей для --ui")
    args = parser.parse_args()
    if args.ui:
        if bool(args.output) != bool(args.node) or args.download and (args.offline or not args.output):
            parser.error("Для черновиков нужны --node и --output. Загрузка моделей разрешается отдельно")
        report = project.review(args.project, args.ui, authored=args.authored)
        details, _ = ui_plan(report, allow_empty=True)
        if args.output and details["count"]:
            if (args.output.suffix.lower() != ".json" or not connect_install.safe(args.output)
                    or args.output.exists()):
                parser.error("Выберите новый файл JSON для проверки переводов")
            result = draft_ui(args.project, args.ui, args.node, report["revision"], authored=args.authored,
                              fetch=get_bytes if args.download else None)
            details["drafts"] = len(result["changes"])
            payload = encode(result)
            if len(payload) > 1024*1024:
                parser.error("Черновики превышают 1 МБ. Разделите исходные строки")
            if result["changes"]:
                with project.staged_result(args.output, payload) as temp:
                    args.output.hardlink_to(temp)
        elif args.output:
            details["drafts"] = 0
        print(json.dumps(details))
        return
    if args.node or args.authored or args.download:
        parser.error("--node, --authored и --download требуют --ui")
    settings = project.read_content(args.project)
    if not settings:
        parser.error("Сначала подключите контент")
    print(json.dumps(plan(settings["source"], settings["languages"]),ensure_ascii=False),flush=True)
    if args.output:
        print(install(settings, args.output, fetch=None if args.offline else get_bytes))


if __name__ == "__main__":
    try:
        main()
    except (ValueError,OSError,tarfile.TarError,EOFError) as exc:
        raise SystemExit(str(exc)) from None
