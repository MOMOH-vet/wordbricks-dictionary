"""Large synthetic UI tasks and an independent file grader. No model calls.

Give the participant only the prepared directory and the printed prompt. Keep
the reference and the grader outside. This deliberately tests library-friendly
inputs. Exact catalog agreement is not a measure of linguistic quality.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.localize import resource
import local_catalog as catalog

# Source, target, format, topics, homograph hints, an authored navigation label.
CASES = {
    "studio": ("ru", "en", "arb", "file edit search nav settings",
               "здание и дверной механизм", "Back to the easel"),
    "arena": ("en", "de", "json", "play battle challenge social time",
              "весеннее время года и металлическая пружина", "Zurück zum Lager"),
    "shelf": ("ru", "ja", "py", "reader media locale status support",
              "источник воды и ключ от двери", "本棚に戻る"),
}
# One new label replaces one obsolete label. The status reverses meaning.
CUSTOM = {
    "studio": [
        ("Замок", "Castle"), ("Замок", "Lock"),
        ("Черновик скрыт", "Draft hidden"), ("Черновик опубликован", "Draft published"),
        ("Свернуть палитру", "Collapse palette"), ("Прикрепить палитру", "Pin palette"),
        ("Слой {n} из {total}", "Layer {n} of {total}"),
        ("Вернуть последние мазки", "Restore last strokes"), ("Контур без заливки", "Outline only"),
        ("Новый трафарет", "New stencil"), ("Тёплые оттенки", "Warm tones"),
        ("Граница холста", "Canvas edge"),
    ],
    "arena": [
        ("Spring", "Frühling"), ("Spring", "Feder"),
        ("North gate closed", "Nordtor geschlossen"), ("North gate open", "Nordtor geöffnet"),
        ("Raise the drawbridge", "Zugbrücke heben"), ("Lower the drawbridge", "Zugbrücke senken"),
        ("Camp {n} of {total}", "Lager {n} von {total}"),
        ("Protect the scouts", "Späher schützen"), ("Conceal footprints", "Spuren verwischen"),
        ("Inspect the ramparts", "Befestigungen prüfen"), ("Light the beacons", "Signalfeuer entzünden"),
        ("Withdraw to safety", "In Sicherheit zurückziehen"),
        ("Reinforce the ford", "Furt verstärken"), ("Return the banner", "Banner zurückbringen"),
        ("Last patrol", "Letzte Patrouille"), ("Watchtower bell", "Glocke des Wachturms"),
        ("Signal the archers", "Bogenschützen ein Zeichen geben"), ("Deploy the reserve", "Reserve einsetzen"),
        ("Open the supply crate", "Vorratskiste öffnen"), ("Rebuild the bridge", "Brücke wieder aufbauen"),
        ("Recall the sentry", "Wache zurückrufen"), ("At the river", "Am Fluss"),
    ],
    "shelf": [
        ("Ключ", "泉"), ("Ключ", "鍵"),
        ("Подборка недоступна", "コレクションは利用できません"), ("Подборка доступна", "コレクションを利用できます"),
        ("Скрыть сноски", "脚注を非表示"), ("Показать сноски", "脚注を表示"),
        ("Том {n} из {total}", "全{total}巻中の第{n}巻"),
        ("В тени маяка", "灯台の陰で"), ("Следующая полка", "次の本棚"), ("Закладка читателя", "読者のしおり"),
        ("Поля страницы", "ページの余白"), ("Послесловие автора", "著者あとがき"),
        ("Показать корешки", "背表紙を表示"), ("Читать с конца", "最後から読む"),
        ("Поиск по сноскам", "脚注を検索"), ("Открыть указатель", "索引を開く"),
        ("Карта архипелага", "群島の地図"), ("Дневник капитана", "船長の日誌"),
        ("Черновик заметки", "メモの下書き"), ("Выбрать иллюстрацию", "挿絵を選択"),
        ("Обложка тома", "巻の表紙"), ("Межстрочный интервал", "行間"),
        ("Записки переводчика", "訳者の覚え書き"), ("Порядок страниц", "ページの順序"),
        ("История закладок", "しおりの履歴"), ("Только обложки", "表紙のみ"),
        ("Сравнить издания", "版を比較"), ("Открыть оглавление", "目次を開く"),
        ("В начало главы", "章の先頭へ"), ("Вернуться к цитате", "引用に戻る"),
        ("Удалить пометку", "注釈を削除"), ("Проверить номер тома", "巻数を確認"),
    ],
}
METHODS = {
    "A": "Выполни задачу самостоятельно без плагина и SDK.",
    "B": "Используй локальный SDK WordBricks/project.py по инструкции WordBricks/CONNECT.md.",
    "C": "Используй $wordbricks:wordbricks-localize. Запусти его wb.py для подготовки и проверки перевода.",
}
ORDER = ("ABC", "BCA", "CAB", "CBA", "ACB", "BAC")


def data(case, edit):
    src, dst, mode, topics, _, back = CASES[case]
    extra = CUSTOM[case]
    values = {"senseA": extra[0], "senseB": extra[1], "status": extra[3 if edit else 2],
              ("added" if edit else "obsolete"): extra[5 if edit else 4], "progress": extra[6]}
    for i, pair in enumerate(extra[7:]):
        values[f"caption{i}"] = pair
    values["back"] = ("Back" if src == "en" else "Назад", back)
    values["badge"] = ("Badge" if src == "en" else "Значок", "")
    values["brand"] = ("Onda Mira", "Onda Mira")
    table = json.loads((ROOT/"catalog/ui.json").read_bytes())
    a, b = (table["languages"].index(c) for c in (src, dst))
    # Group by screen. Exclude repeated originals so that the two deliberately
    # ambiguous controls are the only pair whose meaning requires a hint.
    seen = {v[0] for v in values.values()}
    for key, texts in table["items"].items():
        if key.split(".")[0] not in topics.split() or texts[a] in seen or texts[a] == texts[b]:
            continue
        seen.add(texts[a])
        values[key.replace(".", "_")] = (texts[a], texts[b])
        if len(values) == 180:
            break
    if len(values) != 180:
        raise ValueError("Catalog changed, review the benchmark")
    left = {k: v[0] for k, v in values.items()}
    right = {k: v[1] for k, v in values.items()}
    if mode == "arb":
        left["@progress"] = dict(description="Paint layer counter",
                                 placeholders={k: {"type": "int"} for k in ("n", "total")})
        left["@senseA"] = dict(description="On the map")
        left["@senseB"] = dict(description="On the door")
    return left, right


def prepare(folder, case, edit, arm):
    src, dst, mode, _, hint, _ = CASES[case]
    folder.mkdir()
    source, reference = data(case, edit)
    resource(folder, mode, src, source, stem="ui")
    resource(folder, mode, dst, {k: reference[k] for k in ("back","badge")}, stem="ui")
    update = ""
    if edit:
        old, first = data(case, False)
        resource(folder, mode, src, old, stem="original")
        resource(folder, mode, dst, {**old, **first}, stem="approved")
        update = (f"Есть пара original_{src}.{mode} и approved_{dst}.{mode}. Сохрани дословно все утверждённые "
                  "переводы неизменённых строк. Учти новый смысл status, новый и удалённый ключи. ")
    return (f"{update}Переведи интерфейс {case} из ui_{src}.{mode} на {dst} в единственный новый файл "
            f"release_{dst}.{mode} в том же формате. Сохрани все текущие ключи, метаданные, параметры, имя brand "
            f"и значения из ui_{dst}.{mode}, включая пустую строку. senseA и senseB означают соответственно {hint}. "
            "Проверь результат. Не изменяй исходники. Работай только в вымышленном проекте локально, "
            "без сети, других проектов, аккаунтов и субагентов. Ответь одной строкой.\n" + METHODS[arm])


def grade(folder, case, edit):
    src, dst, mode, *_ = CASES[case]
    target = folder / f"release_{dst}.{mode}"
    with tempfile.TemporaryDirectory() as tmp:
        ref = Path(tmp) / "ref"
        prepare(ref, case, edit, "A")
        inputs = {p.name: p.read_bytes() for p in ref.iterdir()}
        _, source, raw = catalog.read_strings(ref / f"ui_{src}.{mode}")
    intact = all(catalog.regular(folder / name, 1048576) and (folder / name).read_bytes() == data
                 for name, data in inputs.items())
    extras = sorted(p.name for p in folder.iterdir() if p.name not in {*inputs, target.name, "WordBricks"})
    lang, actual, doc = catalog.read_strings(target)
    if lang != dst or actual.keys() != source.keys():
        raise ValueError("Wrong language or keys")
    _, reference = data(case, edit)
    for key in actual:
        catalog.check_authored(source[key], actual[key])
    metadata = {k: v for k, v in raw.items() if k.startswith("@")}
    if mode != "py":
        metadata["@@locale"] = dst
    metadata_ok = metadata == {k: v for k, v in doc.items() if k.startswith("@")}
    missed = [k for k in actual if actual[k] != reference[k]]
    locked = ["back", "brand", "badge"]
    stale = False
    if edit:
        before = data(case, False)[1]
        stale = actual["status"] == before["status"]
        locked = [k for k in actual if k in before and k != "status"]
    drift = sorted(set(missed).intersection(locked))
    remaining = [k for k in missed if actual[k] == source[k] or not actual[k].strip()]
    passed = intact and not extras and metadata_ok and not drift and not stale and not remaining
    return dict(total=len(actual), passed=passed, exact=len(actual)-len(missed), metadata=metadata_ok,
                protectedChanges=drift, stale=stale, untranslated=remaining, extras=extras, intact=intact)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare","grade"))
    parser.add_argument("case", choices=CASES)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--edit", action="store_true")
    parser.add_argument("--arm", choices=METHODS, default="A")
    args = parser.parse_args()
    if args.action == "prepare":
        print(prepare(args.folder, args.case, args.edit, args.arm))
    else:
        print(json.dumps(grade(args.folder, args.case, args.edit), ensure_ascii=False))


if __name__ == "__main__":
    main()
