"""Assemble the no-network Web subset from reviewed SDK translations and reader code."""
import base64
import hashlib
from html import escape
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from diagnostics import SDK

LANGUAGES = json.loads((ROOT/"catalog/languages.json").read_bytes())["languages"]


def code():
    base = ROOT / "connect/web"
    # Ship only the exact lookup and reader functions, without the optional
    # model layer, endpoints, queue client, or OS integrations.
    lines = (base/"expressions.mjs").read_text(encoding="utf8")
    local = (base/"local.mjs").read_text(encoding="utf8").split("// All providers run",1)[0]
    text = (base/"text.mjs").read_text(encoding="utf8").split("export {languageRegistry};",1)[1]
    core = (base/"connect.mjs").read_text(encoding="utf8")
    local = local.split("from './expressions.mjs';",1)[1]
    core = core.split("export {dialogueSegments};",1)[1]
    source = "\n".join((lines,local,text,core,
                       'export function label(id,locale,original){return uiPhrases[locale]?.[id] ?? original;}\n'))
    for token in ("import ", "fetch(", "globalThis.Translator", "http://", "https://", "</script"):
        if token in source:
            raise ValueError("Unexpected dependency in offline example")
    return source


def digest(text):
    return "'sha256-"+base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()+"'"


def generate(module):
    web = ROOT/"web"
    script = module + "\n" + (web/"local.js").read_text(encoding="utf-8")
    style = (web/"local.css").read_text(encoding="utf-8")
    icon = base64.b64encode((ROOT/"brand/sdk.png").read_bytes()).decode()
    body = (web/"local.html").read_text(encoding="utf-8").replace("@ICON@",icon).replace("@SDK@",SDK)
    options = "\n".join(f'<option value="{escape(r["code"])}">{escape(r["nativeName"])}</option>'
                        for r in LANGUAGES)
    body = body.replace("@LANGUAGES@", options)
    rules = (f"default-src 'none'; connect-src 'none'; script-src {digest(script)}; style-src {digest(style)}; "
             "img-src data:; base-uri 'none'; form-action 'none'; object-src 'none'")
    return (f'<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{rules}">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<link rel="icon" href="data:image/png;base64,{icon}">'
            f'<title>WordBricks SDK {SDK} — Локальный пример</title><style>{style}</style></head>'
            f'<body>{body}<script type="module">{script}</script></body></html>').encode()


def build(directory):
    module = code()
    html = generate(module)
    labels = sum(row["id"].isdigit() for row in json.loads((ROOT/"catalog/v1/en.json").read_bytes())["items"])
    labels += len(json.loads((ROOT/"catalog/ui.json").read_bytes())["items"])
    page = directory/"WordBricks-Local.html"
    archive = directory/f"WordBricks-Local-{SDK}.zip"
    page.write_bytes(html)
    readme = f"""# WordBricks SDK {SDK} — Локальный пример

Откройте index.html. В примере используются готовые переводы. Нет загрузки файлов,
сетевых запросов, учётной записи, ИИ, фоновой помощи и доступа к проектам.

Подключение в веб-проекте

```js
import {{label, expression}} from './wordbricks-local.mjs';
label("10", "ja", "Играть"); // プレイ
label("file.save_file", "de", "Сохранить файл"); // Datei speichern
expression("待って！", "ja", "ru"); // Подожди!
```

Языков в примере — {len(LANGUAGES)}. Встроено {labels} интерфейсных фраз, {len(json.loads((ROOT/"connect/games.json").read_bytes())["ui"])} игровых подписей и {len(json.loads((ROOT/"connect/expressions.json").read_bytes()))} записей для реплик и значений слов.
Если точного совпадения нет, expression возвращает undefined. Сохраните оригинал.
Для своего текста передайте одобренный перевод. ID и фразы находятся в uiPhrases.
Используйте textContent для показа текста. Условия кода и примеров в LICENSE.
Логотип и название WordBricks принадлежат разработчику Ветка.

Open index.html to try an offline example. This is a Web module with fixed
translations. No installer, model downloads, remote services or telemetry.
Keep the original for unknown text and review changes before publishing.
"""
    with ZipFile(archive,"w") as out:
        for name, data in (("index.html",html),("wordbricks-local.mjs",module.encode()),
                           ("README.md", readme.encode()),("LICENSE",(ROOT/"LICENSE").read_bytes())):
            item = ZipInfo(archive.stem+"/"+name)
            item.create_system = 3
            item.external_attr = 0o100644<<16
            out.writestr(item,data,compress_type=ZIP_DEFLATED)
    return archive, page


if __name__ == "__main__":
    build(Path(sys.argv[1]))
