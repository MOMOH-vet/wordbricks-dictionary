"""Interactive manual setup. The distributed CONNECT.md is also the source for copyable examples."""
from pathlib import Path
import json
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from desktop_style import PAPER, CLOUD, MUTED, INK, PRIMARY, RED, language_flag
import project
import game_project
import connect_install
import offline_models
import desktop_update

SDK_ROOT = Path(__file__).resolve().parent
PLAY = "10"  # The catalog ID for the play action, shared by all languages.
PLATFORMS = {
    "Сайт на JavaScript": ("js", "web/wordbricks.mjs",
        "Сохраните файл рядом с wordbricks.json на HTTPS-сайте. Создайте кнопку с id=play. "
        "Вставьте код в модуль JavaScript на этой странице."),
    "Unity (C#)": ("cs", "unity/WordBricks.cs",
        "Сохраните файл в Assets. Конфигурация должна лежать в Assets/Resources. "
        "Вставьте код в async-метод компонента с полем playButton для текста кнопки."),
    "Flutter (Dart)": ("dart", "dart/wordbricks.dart",
        "Сохраните файл в lib и импортируйте его и flutter/services.dart. Добавьте crypto и "
        "ресурс wordbricks.json в pubspec.yaml. В async-метод передайте папку кэша как Directory."),
    "Python": ("python", "python/wordbricks_game.py",
        "Сохраните файл SDK и пример example.py рядом с wordbricks.json."),
    "Unreal (C++17)": ("cpp", None,
        "В проекте с .uproject файл Source/WordBricksLanguages.h уже создан. Подключите его "
        "в начале .cpp, остальные строки вставьте в функцию. Выбранные языки работают без сети."),
}
WORDS = {
    "Поиск на Python": ("LOOKUP", "Встроенный Core работает без сети. Смотрите match, чтобы отличить "
                       "перевод формы от начального слова или примера. Смысл выбирайте по conceptId."),
    "Кроссворд на Python": ("PAIRS", "Для генерации уровней используйте игровые пары. Сохраните conceptId "
                            "загаданного слова, чтобы показать верный перевод. Пары уже есть в SDK."),
    "JSON для других движков": ("EXPORT", "Скопируйте level.json в ресурсы игры. В массиве pairs читайте word "
                                  "и translation по conceptId. Сохраните редакцию и сведения об источниках из sources."),
}

GAME_CLIENTS = {
    "Сайт на JavaScript": "Сохраните модуль рядом с наборами. Вызовите из модуля на HTTPS-сайте. "
                          "Для работы без сети включите файлы в кэш сайта.",
    "Unity (C#)": "Сохраните адаптер в Assets. Вызовите при подготовке уровня. "
                  "Список и файлы наборов уже находятся в Assets/Resources.",
    "Flutter (Dart)": "Добавьте crypto и файлы наборов со списком в flutter.assets. Импортируйте адаптер, "
                      "dart:typed_data и package:flutter/services.dart. Вставьте в async-метод.",
    "Python": "Сохраните адаптер и example.py рядом с wordbricks.game.json.",
}


def game_example(choice, item):
    syntax, adapter, _ = PLATFORMS[choice]
    key = game_project.pack_id(item["selection"])
    return (GAME_CLIENTS[choice], block("<!-- GAME_CLIENT -->", syntax).replace("en-ru-l5-d1", key), adapter)


# Keep installed content adapters separate from the UI renderer examples.
CONTENT = {
    "Connect для Web": ("Web", "Вставьте в модуль рядом с папкой wordbricks-connect. Откройте консоль браузера.",
        '''import {localTranslator} from './wordbricks-connect/local.mjs';
const wb = localTranslator();
console.log(await wb.translate('Привет, мир!', 'ru', 'en'));
wb.close();'''),
    "Connect для Flutter": ("Flutter", "Добавьте crypto ^3.0.0 в pubspec.yaml. В lib/main.dart добавьте импорт и функцию, вызовите checkConnect() из main().",
        '''import 'wordbricks_connect/wordbricks_connect.dart';

Future<void> checkConnect() async {
  const wb = WordBricksConnect();
  print(await wb.translate('Привет, мир!', 'ru', 'en'));
}'''),
    "Connect для Unity": ("Unity", "Вставьте код в async-метод компонента. Откройте Console в Unity.",
        '''var wb = new WordBricksConnect.LocalTranslator();
var text = await wb.Translate("Привет, мир!", "ru", "en");
UnityEngine.Debug.Log(text);'''),
}


def installed_content(folder):
    if not folder:
        return []
    return [choice for choice, (platform, _, _) in CONTENT.items()
            if connect_install.present(folder, platform)]


def block(section, syntax):
    text = (SDK_ROOT / "CONNECT.md").read_text(encoding="utf-8")
    part = text.split(section, 1)[1].split("```" + syntax + "\n", 1)[1]
    return part.split("\n```", 1)[0].strip()


def agent_prompt(words, interface, content):
    if words:
        return block("<!-- WORDS -->","text")
    prompts = []
    if interface or not content:
        prompts.append(block("<!-- PHRASES -->","text"))
    if content:
        prompts.append(block("<!-- CONTENT -->","text"))
    return "\n\n".join(prompts)


def sample(config):
    source = config["source"] if config else "ru"
    target = config["languages"][0]["locale"] if config else "en"
    return source, target, project.phrases(source)[0][PLAY], project.phrases(target)[0][PLAY]


def content_sample(settings=None):
    locales = tuple(project.NAMES)
    row = json.loads((SDK_ROOT/"connect/expressions.json").read_text(encoding="utf-8"))[0]
    source = settings["source"] if settings else "ru"
    target = settings["languages"][0] if settings else "en"
    return source, target, row[locales.index(source)], row[locales.index(target)]


def model_example(platform, original):
    # Use placeholders for tool paths. Never include a local profile path or a
    # project name in a snippet that could be pasted into a public repository.
    if platform == "Web":
        return ("Разместите комплект в wordbricks-models рядом с модулем на HTTPS или localhost. "
                "Вызывайте подготовку при импорте.",
                """import {openProject} from './wordbricks-models/engine.mjs';
const sdk = await openProject();
try {
  const rows = await sdk.prepareText({key:'demo', text:'ORIGINAL'});
  console.log(rows[sdk.settings.languages[0]].text);
} finally { await sdk.close(); }""".replace("ORIGINAL", original))
    if platform == "Flutter":
        return ("В зависимости pubspec.yaml добавьте crypto ^3.0.0 и wordbricks_offline с path к комплекту. "
                "Для Android вызовите checkConnect после запуска Flutter.",
                """import 'wordbricks_connect/wordbricks_connect.dart';
import 'package:wordbricks_offline/wordbricks_offline.dart';
Future<void> checkConnect() async {
  final sdk = await WordBricksOffline.open();
  try {
    final settings = ContentSettings.fromJson(sdk.settings);
    final wb = WordBricksConnect.offline(sdk.translate);
    final rows = await wb.prepareText(settings, key:'demo', text:'ORIGINAL');
    print(rows[settings.languages.first]!['text']);
  } finally { await sdk.close(); }
}""".replace("ORIGINAL", original))
    return ("В async-методе редактора Unity укажите полные пути к Node.js 22 и комплекту SDK "
            "в переменных nodePath и kitPath. Не берите пути из контента.",
            """using (var sdk = new WordBricksConnect.DesktopTranslator(nodePath, kitPath)) {
  var settings = UnityEngine.JsonUtility.FromJson<WordBricksConnect.ContentSettings>(sdk.SettingsJson);
  var rows = await sdk.Client.PrepareText(settings, "ORIGINAL", "demo");
  UnityEngine.Debug.Log(rows[settings.languages[0]].text);
}""".replace("ORIGINAL", original))


def model_folder(choice, content):
    if not content or choice not in CONTENT or content.get("platform") != CONTENT[choice][0]:
        return None
    try:
        kit = offline_models.location(content)
        path = kit / "settings.json"
        if (connect_install.safe(kit) and path.exists() and project.regular(path, 4096)
                and json.loads(path.read_bytes()) == content):
            return kit
    except (OSError, ValueError):
        pass
    return None


def example(choice, config=None, content=None):
    if choice in CONTENT:
        platform, note, code = CONTENT[choice]
        source, target, original, result = content_sample(content)
        if model_folder(choice, content):
            note, code = model_example(platform, original)
        quote = '"' if choice == "Connect для Unity" else "'"
        def arguments(*values):
            return ", ".join(quote + text + quote for text in values)
        code = code.replace(arguments("Привет, мир!", "ru", "en"), arguments(original, source, target))
        return note + f" Проверочный перевод без сети — {result}", code, None
    if choice in WORDS:
        section, note = WORDS[choice]
        return note, block("<!-- " + section + " -->", "python"), None
    syntax, path, note = PLATFORMS[choice]
    _, target, original, _ = sample(config)
    code = block("## Runtime adapters", syntax)
    code = code.replace('"en"', '"' + target + '"').replace("'en'", "'" + target + "'")
    return note, code.replace("Играть", original), path


def console_python():
    # pythonw starts the UI without a console. The example needs its console sibling.
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        executable = executable.with_name("python.exe")
    return str(executable)


def review_prompt(folder, source):
    command = [console_python(), "-B", "-X", "utf8", str(desktop_update.ENTRY), "--project-cli", str(folder)]
    if source:
        command.extend(["--json" if source.suffix.lower()==".json" else "--arb", str(source)])
    return block("<!-- REVIEW -->", "text") + "\n" + json.dumps(command, ensure_ascii=False)


def python_command():
    if sys.platform != "win32":
        return "python3 -B example.py"
    path = console_python()
    if any(ch in path for ch in "\r\n‘’‚‛"):
        return None
    return "& '" + path.replace("'", "''") + "' -B -X utf8 .\\example.py"


def save_adapter(source, folder):
    """Only write a new copy of the selected bundled adapter. Never change existing project code."""
    target = folder / Path(source).name
    data = (SDK_ROOT / source).read_bytes()
    with target.open("xb") as out:
        out.write(data)


def open_guide(app, topic, initial=0):
    words = topic == "words"
    ui, p = app.ui, app.ui.px
    win, body = app.dialogue("Как подключить " + ("словарь" if words else "локализацию"))
    steps = tk.Frame(body, bg=PAPER)
    steps.pack(fill="x")
    panel = tk.Frame(body, bg=PAPER, width=p(520))
    panel.pack(fill="both", expand=True, pady=p(16))
    divider = tk.Frame(body, bg=CLOUD, height=p(2))
    divider.pack(fill="x")
    footer = tk.Frame(body, bg=PAPER)
    footer.pack(fill="x", pady=(p(12), 0))
    tabs = []
    selected = {}
    selected_games = {}

    def line(text, *, size=14, color=MUTED, bold=False, gap=9):
        label = ui.label(panel, text, size, color, bold, justify="left", wraplength=p(510))
        label.pack(anchor="w", pady=(0, p(gap)))
        return label

    def copy(button, text):
        app.root.clipboard_clear()
        app.root.clipboard_append(text)
        button.configure(text="Скопировано")

    def copy_prompt():
        copy(agent, agent_prompt(words,app.ui_module.get(),app.content_module.get()))

    def listed_folder():
        if not words:
            return app.folder
        pos = app.word_list.current()
        return app.word_folders[pos] if 0 <= pos < len(app.word_folders) else None

    def folder():
        if not words:
            return app.folder if app.config or app.content else None
        path = listed_folder()
        return None if path in app.missing_words else path

    def illustration():
        if words:
            src, dest, first, last = "ru", "en", "лодка", "boat"
        elif app.content and (not app.config or selected.get(folder()) in CONTENT):
            src, dest, first, last = content_sample(app.content)
        else:
            src, dest, first, last = sample(app.config)
        row = ui.card(panel, gap=14, fill=CLOUD, radius=12, inset=(16, 16))
        row.columnconfigure((0, 2), weight=1, uniform="values")
        for i, code, value in ((0, src, first), (2, dest, last)):
            cell = tk.Frame(row, bg=CLOUD)
            cell.grid(row=0, column=i)
            label = ("Слово" if words else "Исходный язык") if i == 0 else "Перевод"
            flag = language_flag(win, code, p(21))
            tag = ui.label(cell, f"  {label}   {code.upper()}", 13, MUTED, True, image=flag, compound="left")
            tag.flag = flag
            tag.pack()
            ui.label(cell, value, 20, INK, True).pack(pady=(p(5), 0))
        ui.label(row, "→", 22, PRIMARY, True).grid(row=0, column=1)

    def connect(game_folder=None):
        win.withdraw()
        if game_folder:
            selected_games.pop(game_folder, None)
            form = app.game_export_window(game_folder, lambda: render(1))
        else:
            form = (app.choose_words if words else app.choose)(lambda: render(1))
        if form is True:
            if app.folder in app.embedded:
                win.destroy()
                app.embedded_status(details=True)
            else:
                win.deiconify()
                render(1)
            return
        if form is None:
            win.deiconify()
            return

        def restore(event):
            if event.widget is form and win.winfo_exists():
                win.deiconify()

        form.bind("<Destroy>", restore, add="+")

    def start():
        illustration()
        current = folder()
        listed = listed_folder()
        line("Папка проекта" if current else "Выберите папку проекта", size=17, color=INK, bold=True)
        if words:
            line("Выберите два языка, длину слова и сложность. В ресурсах проекта появятся "
                 "слова для игры без сети и список наборов wordbricks.game.json. "
                 "Повторите подключение, чтобы добавить другой набор.")
        else:
            line("Интерфейс переводит меню и кнопки. Подключите ARB или JSON для сверки своих строк "
                 "или добавьте замены в «Переводах».")
            line("Контент работает с репликами через Connect. Вы задаёте языки, приложение "
                 "показывает одобренный текст. Для разных наборов настройте модули по очереди.")
        if current:
            line("Выбран проект   " + current.name[:44], color=PRIMARY, bold=True)
        elif listed:
            line("Проверьте проект   " + listed.name[:44], color=RED, bold=True)
        row = tk.Frame(panel, bg=PAPER)
        row.pack(fill="x")
        ui.button(row, "Другой проект" if current else "Выбрать проект", connect,
                  "Light" if current else "Action").pack(side="left")
        if current and not words:
            ui.button(row, "Языки", lambda: app.configure(completed=lambda: render(0))).pack(side="left", padx=p(8))
        if current and not words and app.config:
            def support():
                try:
                    counts = project.support_report(current, app.source)
                except (OSError, ValueError):
                    messagebox.showerror("WordBricks", "Проверьте настройки и исходный файл", parent=win)
                    return
                report, box = ui.dialogue(win, "Данные для поддержки")
                report.grab_set()
                ui.label(box, "Только версия, исходный язык и счётчики. Отправки нет.",
                         14, MUTED).pack(anchor="w", pady=(0,p(9)))
                payload = json.dumps(counts, indent=2, ensure_ascii=False)
                text = tk.Text(box, width=56, height=12, bg=CLOUD, fg=INK, font=ui.font(14), bd=0,
                               padx=p(8), pady=p(8), highlightthickness=0)
                text.pack(fill="both", expand=True, pady=(0,p(10)))
                text.insert("1.0", payload)
                text.configure(state="disabled")
                control = ui.form_actions(box, report, "Скопировать", lambda: copy(control, payload))
                ui.fit(report)
            ui.button(row, "Для поддержки", support, "Link").pack(side="left")
        if listed:
            def forget():
                if not messagebox.askyesno("Убрать проект из списка?",
                        f"{listed}\n\nЗапись исчезнет из обоих разделов. Файлы и переводы проекта сохранятся.",
                        parent=win, default="no"):
                    return
                try:
                    project.forget(listed)
                except (OSError, ValueError):
                    messagebox.showerror("WordBricks", "Не удалось обновить список проектов", parent=win)
                    return
                app.restore_project()
                render(0)
            ui.button(row, "Убрать из списка", forget, "Link").pack(side="right")

    def fit():
        # Code samples, platform notes and their wrapping differ by OS and DPI.
        # Leave the entire footer visible, including after switching platforms.
        win.update_idletasks()
        old_width, old_height = win.minsize()
        width = max(old_width, p(590), win.winfo_reqwidth())
        height = max(old_height, p(488), win.winfo_reqheight())
        if (width, height) != (old_width, old_height):
            win.minsize(width, height)

    def integrate():
        tools = tk.Frame(panel, bg=PAPER)
        tools.pack(fill="x", pady=(0, p(10)))
        current = folder()
        caption = "Пример для проекта" if words else "Платформа"
        if current:
            caption = current.name if len(current.name) <= 20 else current.name[:19] + "…"
        ui.label(tools, caption, 16, INK, True, wraplength=p(234), justify="left").pack(side="left")
        installed = [] if words else installed_content(current)
        packs = app.game_packs.get(current) if words else None
        options = list(GAME_CLIENTS if packs else WORDS if words else PLATFORMS) + installed
        if not words and installed and not app.config:
            options = installed
        picker = ttk.Combobox(tools, state="readonly", values=options, width=23,
                              style="W.TCombobox", font=ui.font(14))
        picker.pack(side="right")
        index = 0
        if current and (not words or packs):
            if (current / "Assets").is_dir() and (current / "ProjectSettings").is_dir():
                index = 1
            elif (current / "pubspec.yaml").is_file():
                index = 2
            elif (current / "pyproject.toml").is_file():
                index = 3
            elif not words and any(current.glob("*.uproject")):
                index = 4
        if installed:
            index = options.index(installed[0])
        picker.current(options.index(selected[current]) if selected.get(current) in options else index)
        if packs:
            row = tk.Frame(panel, bg=PAPER)
            row.pack(fill="x", pady=(0, p(10)))
            choices = [item["id"] for item in packs]
            latest, key = getattr(app, "latest_game_pack", (None, None))
            key = selected_games.get(current, key if latest == current else None)
            pack_picker = ttk.Combobox(row, state="readonly", width=28, style="W.TCombobox", font=ui.font(14),
                        values=[item["id"] + "    " + app.t("gamePairs", count=item["pairCount"]) for item in packs])
            pack_picker.pack(side="left")
            pack_picker.current(choices.index(key) if key in choices else 0)
            ui.button(row, "Добавить набор", lambda: connect(current), "Link").pack(side="right")
        note = line("")
        code_box = ui.card(panel, gap=10, fill=CLOUD, radius=11, inset=(13, 10))
        font = {"darwin": "Menlo", "win32": "Consolas"}.get(sys.platform, "DejaVu Sans Mono")
        code = tk.Text(code_box, height=6, width=54, font=(font, -p(12)), wrap="char", bd=0, relief="flat",
                       highlightthickness=0, bg=CLOUD, fg=INK, padx=0, pady=0, spacing3=p(2))
        scroll = ttk.Scrollbar(code_box, command=code.yview)
        code.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        code.pack(side="left", fill="x", expand=True)
        actions = tk.Frame(panel, bg=PAPER)
        actions.pack(fill="x")
        actions.columnconfigure((0, 1), weight=1, uniform="actions")
        snippet = ui.button(actions, "Скопировать код", lambda: copy(snippet, code.get("1.0", "end-1c")), "Action")
        snippet.grid(row=0, column=1, sticky="ew", padx=(p(4), 0))
        feedback = tk.Frame(panel, bg=PAPER)
        feedback.pack(fill="x")
        launch = ui.button(feedback, "Команда запуска", lambda: copy(launch, python_command()), "Link")
        status = ui.label(feedback, "", 13, MUTED, wraplength=p(320), justify="left")
        status.pack(side="left")

        def save():
            path = PLATFORMS[picker.get()][1]
            start_dir = current
            if current:
                subdir = {"cs": "Assets", "dart": "lib"}.get(PLATFORMS[picker.get()][0])
                if subdir and (current / subdir).is_dir():
                    start_dir = current / subdir
            dest = filedialog.askdirectory(parent=win, mustexist=True, initialdir=str(start_dir or SDK_ROOT),
                                           title="Куда сохранить " + Path(path).name)
            if dest:
                try:
                    save_adapter(path, Path(dest))
                    status.configure(text="Сохранён " + Path(path).name, fg=PRIMARY)
                except FileExistsError:
                    status.configure(text="Файл уже есть. Оставили его без изменений.", fg=RED)
                except OSError:
                    status.configure(text="Проверьте доступ к папке.", fg=RED)

        install = ui.button(actions, "Сохранить файл SDK", save)

        def select(event=None):
            selected[current] = picker.get()
            if packs:
                item = packs[pack_picker.current()]
                selected_games[current] = item["id"]
                instructions, source, path = game_example(picker.get(), item)
            else:
                instructions, source, path = example(picker.get(), app.config, app.content)
            is_python = picker.get() in WORDS or picker.get() == "Python"
            launch.pack_forget()
            kit = model_folder(picker.get(), app.content)
            if kit:
                launch.configure(text="Скопировать путь к моделям", command=lambda: copy(launch, str(kit)))
                launch.pack(side="right")
            elif is_python:
                if words and not packs:
                    instructions += " Сохраните example.py в папке SDK."
                shell = "PowerShell" if sys.platform == "win32" else "терминал"
                place = "SDK" if words and not packs else "проекта"
                if python_command():
                    instructions += f" Скопируйте команду и вставьте в {shell} в папке {place}."
                    launch.configure(text="Команда запуска", command=lambda: copy(launch, python_command()))
                    launch.pack(side="right")
                else:
                    instructions += " Команда запуска приведена в CONNECT.md."
            code.configure(height=8 if picker.get() == "Python" else 6)
            note.configure(text=instructions)
            snippet.configure(text="Скопировать код")
            status.configure(text="")
            if path:
                install.grid(row=0, column=0, sticky="ew", padx=(0, p(4)))
            else:
                install.grid_remove()
            code.configure(state="normal")
            code.delete("1.0", "end")
            code.insert("1.0", source)
            code.configure(state="disabled")
            if event:
                fit()

        picker.bind("<<ComboboxSelected>>", select)
        if packs:
            pack_picker.bind("<<ComboboxSelected>>", select)
        select()

    def verify():
        if words and folder() in app.game_packs:
            current = folder()
            line("Проверка игровых наборов", size=17, color=INK, bold=True)
            line("SDK заново соберёт каждый набор из встроенного Core и сверит содержимое файлов без сети.")
            line(str(current), bold=True)
            check = ui.button(panel, "Проверить наборы", lambda: app.check_game_packs(current, check, status), "Action")
            check.pack(anchor="w", pady=(0, p(8)))
            status = line("")
            line("Запустите игру без сети. Проверьте чтение нужного набора и возврат к сохранённой партии. "
                 "Сохраняйте редакцию, версию каталога, идентификатор набора и conceptId каждой пары.")
            return
        if not words and (selected.get(folder()) in CONTENT or app.content and not app.config):
            line("Проверьте Connect", size=17, color=INK, bold=True)
            expected = content_sample(app.content)[3]
            line(f"Запустите пример без сети. В консоли ожидается «{expected}».")
            line("Замените фразу текстом проекта. Для новых реплик выберите модели при настройке контента. "
                 "Распознавание изображений подключается отдельно в Web.")
            line("Перед публикацией проверьте перевод и сохраните правки автора. "
                 "В читалке оставляйте оригинал, пока перевод не одобрен.")
            return
        illustration()
        line("Проверьте результат", size=17, color=INK, bold=True)
        if words:
            line("Проверьте «лодка» и «лодки». Затем найдите слово в своём проекте. "
                 "Для выбранного значения сравните перевод и проверьте, что будет без совпадений.")
            ui.button(panel, "Найти «лодка»", lambda: app.search_window("лодка"), "Action").pack(anchor="w")
        else:
            line("Откройте «Переводы» и переключите язык. Затем повторите это в своём приложении. "
                 "При смене языка загружается выбранный пакет. В C++ языки уже встроены.")
            if app.source:
                line("«Перевести» предложит локальные черновики с Node.js 22. Проверьте и сохраните их "
                     "перед экспортом JSON. Для одной строки нажмите «Изменить».")
            else:
                line("Выберите строку и нажмите «Изменить». Для разных значений одного слова передавайте ключ "
                     "и оригинал через ui.get или ui.Get. Обновите файл SDK и конфигурацию в приложении.")
            ui.button(panel, "Переводы", app.preview, "Action").pack(anchor="w")

    def render(page):
        for child in panel.winfo_children():
            child.destroy()
        for i, tab in enumerate(tabs):
            tab.configure(style="Action.TButton" if page == i else "Light.TButton")
        (start, integrate, verify)[page]()
        chosen = words or app.ui_module.get() or app.content_module.get()
        agent.configure(state="normal" if chosen else "disabled")
        back.configure(state="normal" if page else "disabled", command=lambda: render(page-1))
        forward.configure(text="Готово" if page == 2 else "Далее",
                          command=win.destroy if page == 2 else lambda: render(page+1))
        fit()

    for i, caption in enumerate(("1   Проект", "2   Код", "3   Проверка")):
        tab = ui.button(steps, caption, lambda n=i: render(n))
        steps.columnconfigure(i, weight=1, uniform="steps")
        tab.grid(row=0, column=i, padx=p(3), sticky="ew")
        tabs.append(tab)
    agent = ui.button(footer, "Скопировать промпт для агента", copy_prompt, "Link")
    agent.pack(side="left")
    forward = ui.button(footer, "Далее", None, "Action")
    forward.configure(width=9)
    forward.pack(side="right")
    back = ui.button(footer, "Назад", None)
    back.configure(width=9)
    back.pack(side="right", padx=p(8))
    render(initial)
    return win
