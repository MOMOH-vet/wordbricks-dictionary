# WordBricks Dictionary SDK 0.34.0

Бесплатные инструменты для локализации приложений, игр и сайтов. Разработчик — [Ветка](https://project.vet-ka.uz/).

[Подключить вручную](CONNECT.md#как-подключить-вручную) | [Подлинность и безопасность](SECURITY.md) | [Словарь](https://wordbricks.vet-ka.uz/dictionary) | [Проверки](https://github.com/MOMOH-vet/wordbricks-dictionary/actions/workflows/pilot.yml) | [План развития](ROADMAP.md)

| Задача | С чего начать |
| --- | --- |
| Использовать один перевод в разных проектах | [Общая библиотека и Локализатор](CONNECT.md#общая-библиотека-и-локализатор) в SDK 0.34.0. Включает локальную проверку нового языка, просмотр и перенос авторских правок. |
| Переводить текст в Android-приложении | В **Локализации** нажмите **Выбрать проект**, укажите корень проекта Android Studio и отметьте языки. [Инструкция и пример Kotlin](CONNECT.md#android-и-kotlin) |
| Перевести интерфейс с Codex | [WordBricks Localization 1.1.0](PLUGIN.md#установка) · [English](PLUGIN.md#install). Бесплатный плагин на GitHub для ARB, JSON и Python. Встроены библиотеки восьми языков. Нужен Python 3.10+. В официальный каталог плагин ещё не подан. |
| Попробовать без установки | После [проверки](SECURITY.md) откройте `WordBricks-Local.html`. На примере японской страницы можно переключать язык меню и реплик отдельно. Демонстрация работает без сети, доступа к проекту, автозапуска и ИИ. |
| Взять только веб-модуль | В `WordBricks-Local-0.34.0.zip` лежат пример и модуль JS с готовыми строками. Не требует Python, аккаунта или загрузки моделей. |
| Перевести проект | В **Локализации** отметьте **Интерфейс**, **Контент** или оба модуля. Выберите проект и языки. Для разных наборов настройте модули по очереди. После сохранения откройте **Код для проекта**. |
| Найти слово | В разделе **Словарь** введите слово и выберите язык. Поиск в Core работает без сети. Для точных словоформ можно установить язык или загрузить нужную часть по запросу. |
| Помочь добровольно | В браузере используйте отдельный `WordBricks-Volunteer.html` или включите помощь в утилите. [Что получает сервер](WEEKLY.md#хранение-и-удаление). |

**Что изменилось в 0.34.0**

- В библиотеке теперь 1 137 подписей, включая 60 новых фраз для избранного, уведомлений, контактов и других задач. Доступны все 56 направлений между восемью языками.
- Web, Flutter, Unity и Android используют общие правила языков. Устройства с `zh-CN` и `zh-SG` получают `zh-Hans`, если проект его поддерживает. Традиционная письменность и неопределённый `zh` сохраняют резервный язык проекта.
- [Снимки Connect](CONNECT.md#снимок-для-сборки) позволяют обновлять проверенные файлы сайта и Flutter отдельно от игровых пакетов. Для обновления программного кода старого адаптера повторите подключение проекта. Фоновая проверка меняет только совместимые таблицы.

**Что изменилось в 0.33.0**

- [Локальная очередь](CONNECT.md#локальная-очередь) собирает пропуски и неоднозначные подписи только по вашему выбору. Учитывайте смысл на конкретном экране. Приёмка для общей библиотеки остаётся отдельным действием.
- [Проверка обновлений](CONNECT.md#проверка-обновлений) показывает новые языки, отличия файлов Connect и необходимость пересборки интерфейса. В автоматическом режиме исправленные таблицы обновляются и при прежнем списке языков. Модули сохраняют собственные ручные настройки.
- Кэш переводов сохраняет предыдущую редакцию для [отката без сети](CONNECT.md#перенос-одобренных-строк-и-частичные-обновления). Добавление понятия в Core допускает отложенный перевод в дополнительной колонке.
- Настольное обновление содержит автономный пример в обычном разрешении. Для больших экранов утилита использует проверенный комплект HD из полной установки или предыдущего подписанного обновления, если он доступен. Повторно скачивать графику не нужно. Существующие загрузчики сохраняют ограничение 4 МиБ.

**Что изменилось в 0.31.0**

- Упрощённый китайский (`zh-Hans`, 简体中文) доступен локально в восьмиязычной библиотеке. Для каждого из 56 направлений доступны 1 077 подписей, 561 реплика или выражение, 5 114 понятий и 717 словоформ. Ещё 329 примеров употребления глаголов выводятся отдельно. Китайские переводы подготовлены с помощью ИИ. Перед выпуском проверьте их в контексте.
- В мастере проекта можно включить **Использовать все языки**. После обновления SDK расширяет список языков этого проекта. Снятие флажка возвращает ручной выбор. Для доставки нового языка запустите [сборку проекта](CONNECT.md#выбор-языков-проекта) и выпустите приложение или сайт. Существующие проекты сохраняют прежний список.
- В локализаторе и плагине можно закрепить разные смыслы за одинаковым текстом. Например, «Обновить» даёт 刷新 для списка и 更新 для приложения.
- Формат публичного Core v1, игровые пары, модели перевода и распознавания не изменились.

**Что изменилось в 0.30.0**

Для локализации хватает библиотек фраз и выбранных языков. `Dictionary()` собирает игровые пары из встроенного Core без загрузки ZIP. Для точного разбора подключите [модуль нужного языка](CONNECT.md#модули-core). Полное издание и прежние ссылки сохранены для совместимости.

В редакторе переводов откройте **Варианты Core**. Проверьте смысл слова по описанию строки и сохраните перевод для нужного ключа. В терминале добавьте `--core` к проверке `project.py --review` с исходным файлом.

Для нового проекта откройте **Словарь → Подключить к проекту** или выполните `python3 project.py ./MyGame --game en ru --length 5 --difficulty 1`. Выберите нужные [наборы для игры](CONNECT.md#подключение-слов-к-проекту). Они работают автономно. Для [отдельного файла](CONNECT.md#экспорт-слов-для-игры) используйте **Слова для игры**.

**Что изменилось в 0.29.0**

- Настольный мастер подключает [модуль Android](connect/README.md#native-android). Вы выбираете направления и до записи видите размер моделей и пути изменяемых файлов. Можно заранее загрузить модели для автономной сборки.
- В Kotlin один вызов `WordBricksTranslator.translate` ищет подпись в словаре и при необходимости переводит её на устройстве. Приложение само выбирает текст и показывает результат. В модули других платформ ничего копировать не нужно.
- В Android-модуль вошли 512 строк для интерфейсов и игр, включая контекстные варианты английских надписей на русском. Готовые фразы и словарь доступны на семи языках. Для новых фраз есть модели EN ↔ RU, DE, FR и JA. Пары без английского используют два этапа.

**Что изменилось в 0.28.0**

- [WordBricks Core](CONNECT.md#wordbricks-core) хранит 5 114 понятий и 1 046 словоформ с переводами или примерами. Введите «замок» и выберите смысл. Вкладка **Словарь** позволяет сохранить семиязычный JSON. Тот же файл можно [скачать отдельно](https://wordbricks.vet-ka.uz/dictionary#dictionary-downloads).
- Для интерфейса доступны 1 114 ключей, для реплик и выражений — 561 запись. При подготовке проекта SDK использует полные совпадения, сохраняет имена переменных и отдаёт приоритет вашим переводам. В [примерах](CONNECT.md#библиотеки-строк) показано, как проверить результат и объём входного текста.
- У всех семи языков есть каталог для экспорта, доступны 42 направления. При подготовке данных использовался ИИ. Независимой вычитки носителями по всем направлениям ещё не было. Проверяйте смысл, грамматику и стиль в контексте проекта.

**Что изменилось в 0.27.0**

После обрыва связи SDK повторяет сверку с постепенно растущим интервалом. В обновлённом приложении каталог заданий хранится в папке сеанса рядом с проверенным пакетом. [Подробнее о восстановлении](WEEKLY.md).

**Что изменилось в 0.26.0**

- В **Локализации** потяните границу на рисунке или используйте стрелки, Home и End. Слева японский оригинал, справа выбранный перевод. Снимите **Контент**, чтобы оставить реплики и надпись на зонте на японском. Снимите **Интерфейс**, чтобы оставить исходные кнопки. В примере готовые переводы, сеть и ИИ не нужны.
- Флаг внизу переключает язык основных экранов SDK. Флаги под рисунком меняют только пример. Состав языков проекта меняется при сохранении настройки. Часть технической справки и сообщений об ошибках остаётся на русском.
- Во вкладке **Словарь** можно искать слова без проекта, открывать подробные результаты и скачивать оба ZIP напрямую. Переключение вкладок сохраняет запрос.
- В **Помощи словарю** выберите доступную программу в списке **Мой ИИ** и проверьте аккаунт перед подтверждением. **Выключено** останавливает новые вызовы ИИ. Обычная помощь управляется отдельно.
- Возвращены курсоры «Эхо». На Mac улучшено восстановление значка после запуска из Finder и обновления.

**Языки проекта и Connect** — русский, английский, французский, узбекский, немецкий, японский и казахский. Сохранены прежние наборы v1 со 116 базовыми фразами и 80 словарными понятиями. В расширенный экспорт попадают нужные проекту строки. Игровые пары и подробные ZIP остаются четырёхъязычными. [Возможности языков](CONNECT.md#возможности-языков) показывают, где доступны готовые фразы, локальные модели и распознавание текста.

В 0.34.0 доступна [проверка языков и повторное использование переводов](CONNECT.md#поставка-интерфейса-и-повторное-использование). Для экспорта интерфейса SDK проверяет стабильность языка, покрытие от 50%, полноту и параметры строк. Flutter может получать готовый автономный каталог при сборке.

**В версии 0.25.0** появился [общий сценарий для Web, Flutter и Unity](CONNECT.md#однократное-подключение). Можно подготовить локальные черновики для меню и новых реплик, проверить их и собрать автономный интерфейс по своим ключам. Приложение вызывает SDK при импорте, а при смене языка читает готовый перевод.

**English** — SDK 0.34.0 supports all 56 localization directions among Russian, English, French, Uzbek, German, Japanese, Kazakh and Simplified Chinese. [Connect](connect/README.md) and UI export can use 1,114 interface labels and 561 expressions and context entries. Offline Core includes 5,114 concepts and 1,046 translated forms or examples. The new data is AI-assisted and needs human review. The four-language game dictionary stays compatible. Readers see approved content or the original. Try the verified standalone HTML to switch languages locally. Model downloads and volunteer work are optional.

### Первый запуск

1. [Скачайте и проверьте один файл](SECURITY.md#быстрая-проверка-на-mac-и-windows) одним блоком команд для вашей системы. Остановитесь при предупреждении ОС, ошибке или отсутствии итогового `VERIFIED`. Отдельной системной подписи Windows Authenticode нет.
2. **Для знакомства** откройте проверенный `WordBricks-Local.html` и переключите язык. Установка, интернет и учётная запись для работы примера не нужны.
3. **Для приложения** после проверки выйдите из старой копии через **Выйти**. Распакуйте ZIP в новую папку отдельно от исходников и проектов. Работайте на личном устройстве без доступа к закрытым системам.

| Система | Как открыть | Если окно не открылось |
| --- | --- | --- |
| Windows x64 | В распакованном `WordBricks-Windows-x64.zip` дважды нажмите `Install.cmd`. Python уже внутри | В PowerShell из этой папки выполните `.\Windows.cmd doctor` |
| macOS | В папке из `WordBricks-0.34.0.zip` выполните `python3 -E -s launch.py` | `python3 -E -s launch.py doctor`. Для окна нужен Python 3.10+ с Tkinter, для значка в строке меню нужен Tk 9 |
| Linux | В той же поставке выполните `python3 -E -s launch.py` из графического сеанса | Проверьте `python3 -E -s -m tkinter` в той же среде и пакет Tk для выбранного Python |

При первом запуске прочитайте предупреждение. Отказ завершит запуск. Согласие не включает помощь, автозапуск или ИИ. Если диагностика показывает только `CLI ready`, консоль доступна. Для приложения дождитесь `GUI ready` и запускайте SDK тем же интерпретатором. Для пробы подключения используйте пустую папку.

### Before installing / До установки

[Инструкция проверки](SECURITY.md) относится к [выпуску v0.34.0](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v0.34.0). Проверьте архив до распаковки и диагностики. Не устанавливайте рабочую версию из ветки разработки поверх стабильной копии. Отдельного установщика EXE в этой версии нет.

Не устанавливайте SDK и не запускайте установочный промпт на устройствах с доступом к банковским системам или клиентским базам. Используйте отдельный личный компьютер без рабочих данных, VPN и учётных записей организации. Приложение работает с правами пользователя. Выбор проекта позволяет читать и изменять его файлы, в том числе при повторном открытии ранее подключённого проекта. Для помощи подключение проекта не нужно. [Сетевой обмен и ограничения](WEEKLY.md#облачная-очередь).

Use a separate personal device without access to confidential data or restricted networks. The SDK runs with your OS user permissions. A project connection can access project files. Contributions do not require a project. Check the source and the archive before running any program or setup agent. A matching checksum alone does not establish that the publisher or build pipeline is trustworthy.

### Помощь в браузере / Browser volunteer

[Файлы v0.34.0](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v0.34.0) | [Проверить подпись и SHA-256](SECURITY.md). Выберите `WordBricks-Volunteer.html`. Для этой страницы нужна сеть.

Для базовой помощи достаточно одного файла. Проверьте файл по инструкции выше, откройте его в современном браузере, нажмите **Проверить связь**, затем **Начать**. Закройте вкладку или нажмите **Остановить** для завершения работы. Свёрнутую вкладку браузер может приостановить. Хранилище браузера должно быть доступно. Не запускайте одновременно несколько копий. На служебном устройстве сначала уточните правила организации.

Сценарий работает внутри изолированного фрейма. В нём нет выбора файлов, загрузки проектов, подключения ИИ, автозапуска или установки обновлений. Внешняя страница хранит один случайный номер. В очередь уходят меняющийся по партиям идентификатор, время, данные задания и сверенные значения. Wikidata получает английские заголовки и коды языков. Оба сервиса видят IP. Код и список разрешённых слов находятся в файле. Сервер выбирает задание из этого списка. Счётчик учитывает сверенные позиции после подтверждения сервера. Это ещё не публикация слов. При потере связи неподтверждённое задание может вернуться в очередь. Получите новый файл из выпуска при изменении каталога.

Download and verify the standalone HTML above. Open it in a modern browser and press **Начать**. Keep the tab open. **Остановить** stops work. No native installation, AI, file picker or project access. The outer page stores a random browser ID. WordBricks receives a derived queue ID, timestamp, assignments and results. Wikidata receives public titles and language codes. Both see your IP. Follow organizational policy before using a work computer. To reproduce the file after fetching the pinned dictionary, run `python tools/volunteer.py WordBricks-Volunteer.html`.

### Только помощь | Contribute only

**Только для сбора слов** откройте `HelpOnly.cmd` из распакованного архива Windows или запустите `python3 -E -s launch.py --contribute-only` на Mac или Linux. Сначала выйдите из обычной версии через значок. Нажмите **Включить**. Программа пропускает восстановление проектов и не ищет ИИ. Для возобновления при входе в систему отдельно выберите **Автозапуск**. Для отмены нажмите **Выключить**. Это режим приложения с обычными правами пользователя.

**Optional collection only.** Quit the regular app. Run `HelpOnly.cmd` from the extracted Windows ZIP or `python3 -E -s launch.py --contribute-only` on macOS or Linux. Click **Включить** to begin. The app skips project restoration and AI discovery in this mode. This does not restrict OS permissions.

**Windows Sandbox** (optional). On a compatible personal PC with [Windows Sandbox](https://learn.microsoft.com/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file) already available, inspect and open `WordBricks.wsb`. No host folders are mapped, redirection of audio input, camera, printers and clipboard is disabled, and no command runs automatically. Inside the sandbox, open the official GitHub release in the browser, verify and extract the Windows ZIP there, then run `HelpOnly.cmd`. Networking is needed and may reach your local network. Closing the sandbox discards its profile, receipts and unfinished work. Do not use it on a sensitive network or to obtain a new contributor identity.

Для отдельной пробной сессии в Windows Sandbox откройте проверенный файл `WordBricks.wsb` на личном ПК с уже доступной песочницей. В браузере **внутри песочницы** скачайте и проверьте архив выпуска, распакуйте и запустите `HelpOnly.cmd`. Общих папок и автозапуска нет. Сеть остаётся доступной, включая возможный доступ к локальной сети. При закрытии песочницы её данные исчезнут. Для постоянной помощи нужен постоянный профиль.

### First run

Choose a named ZIP from [v0.34.0](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v0.34.0). [Verify its signature, commit and build](SECURITY.md) before extraction. Stop if evidence is missing. Quit the old app using **Выйти**. Extract into a fresh folder outside any existing install, development checkout or project. On first launch the SDK asks you to acknowledge the device restrictions. Declining stops installation and diagnosis. Acknowledgment alone grants no participation or AI permission.

* **Windows x64** — download the ZIP ending in `-Windows-x64.zip` and double-click `Install.cmd`. The installer opens the managed copy. No system Python needed. Test startup with `.\Windows.cmd doctor`. In all commands below replace `python` with `.\runtime\python.exe -B -X utf8`. For example, run `.\runtime\python.exe -B -X utf8 wordbricks.py check`.
* **macOS, Linux or your own Python** — use `WordBricks-0.34.0.zip`. Run commands from that folder with Python 3.10+ (usually `python3` on macOS and Linux).

* Offline menu demo — `python wordbricks.py build examples/ru.arb examples/memory.json .work/packs`. No dictionary download.
* Desktop — `python launch.py` or `Windows.cmd`. Select your project folder, source language and target languages. For a preview, optionally choose an ARB or a flat JSON file. Follow [the integration guide](CONNECT.md) for the one-time call from your game. Use **Use all languages** to include future catalog languages when you update the SDK and rebuild your project. The desktop utility itself has seven UI languages. Some advanced tools and diagnostics are in Russian.
* Troubleshooting — `python wordbricks.py doctor` checks the current interpreter and opens a temporary Tk window. For a headless machine use the CLI. In the **source ZIP**, run `Windows.cmd doctor` to test Windows discovery. This launcher looks for installed Python with Tk and skips bare Store redirects. If Tk initialization fails, it can retry once with a temporary copy of the Tcl/Tk scripts shipped with the same interpreter. It does not install software or change system settings. Set WORDBRICKS_PYTHON to an absolute python.exe path for an alternative interpreter. No admin access needed for the SDK.
* Dictionary — Run `python wordbricks.py check`. The SDK builds the fixed game profile from bundled Core data offline. Use `project.py MyGame --game en ru` to attach a language pair and `project.py MyGame --check-game` to verify it.

```python
from wordbricks import Dictionary

book = Dictionary()
print(book.pick("en", "ru", length=5, difficulty=1))
print(list(book.select("fr", "uz", word="maison")))
```

In the current source tree, `python project.py ./MyGame --game en ru --length 5 --difficulty 1` attaches a local game pack. Add `--plan` for a preview. Run `python project.py ./MyGame --check-game` to reproduce and verify all packs offline. For a standalone resource, run `python wordbricks.py export-game en ru level.json --length 5 --difficulty 1`. Use the same command with `--check` to verify the file later. The resource includes stable sense IDs, game rules for the selected pairs and attribution. Existing files are preserved.

Version 2026.11.28.1.1 has 28,392 directed game pairs across English, French, Russian and Uzbek. Multiple senses can share spelling. Keep conceptId with the result. Length counts normalized Unicode code points. A query with no match returns None from pick. Difficulty classes are 1, 2 and 3.

Try `python wordbricks.py lookup ru замок --core --to kk --concept castle` for an offline sense, or `python wordbricks.py phrase en "Save file" --to ja` for an exact interface match. A linked form can return a lemma or an example. Check `match` before using a value. Core data is never substituted into prose automatically.

In this source tree, add `--forms DIR` to `python wordbricks.py lookup ru лодки --to en` for a precise local reading. Use `--all-readings DIR` for the full four-language game profile, including reverse translations. Network distribution of the new modules requires a separate release. Existing projects can still attach the archived index with `python project.py /path/to/project --words`. See [connection options](CONNECT.md#full-word-lookup).

### Optional custom packs for private game texts

```sh
python wordbricks.py build examples/ru.arb examples/memory.json .work/packs
```

The ARB contains original strings. The demo memory contains English, French and Uzbek translations of a Russian account settings screen and a placeholder example. Only exact key and source matches are used. For new text add a reviewed translation to the memory. Missing translations fall back to the original. Plain text and simple {name} placeholders only. ICU plurals, markup and general machine translation are outside this preview. Add locales in languages and the corresponding message entries.

Private memory packs require at least half of the source keys to have a different translation. Registry pilots are excluded. This demo supports custom locales and individual fallback keys. Use the project UI exporter for complete application catalogs.

Bundle the source strings and trusted manifest with the same game build. Host generated language JSON files over HTTPS under a versioned path. Copy [Languages](unity/WordBricks.cs) into a C# project. Pass a downloader limited to that path, 4 MiB and a finite timeout. Select on the UI thread and redraw labels after selection. The SHA-256 keyed cache can work offline. Use Reset for the source language. See [the runnable test](tests/Packs.cs).

```cs
var ui = new WordBricks.Languages(bundledManifestBytes, cacheDirectory);
await ui.Select("en", downloadSelectedFile);
var title = ui.Get("accountSettings", "Настройки аккаунта");
```

### Проверка на Windows

1. [Проверьте](SECURITY.md) `WordBricks-Windows-x64.zip` из [v0.34.0](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v0.34.0). Выйдите из прежней версии через значок. Распакуйте ZIP в новую папку. Запустите `Install.cmd`, прочтите предупреждение и решите, продолжать ли установку. Повторный запуск через `%LOCALAPPDATA%\WordBricks\SDK\Windows.cmd`. Системный Python не нужен.
2. Для пробы создайте пустую папку. В разделе «Локализация» нажмите «Выбрать проект», укажите папку, исходный язык и языки перевода. Нажмите «Подключить» и откройте «Переводы». Для своего проекта один раз [подключите код игры](CONNECT.md). Можно добавить несколько проектов и переключаться между ними. Каждый хранит свои настройки. В разделе «Словарь» кнопка «Подключить к проекту» подключает игровой набор и полный словарь со словоформами. Для проверки откройте «Найти слово» и введите «лодки». Кнопки «?» открывают [пошаговую инструкцию](CONNECT.md#как-подключить-вручную) с примерами кода. По желанию можно скопировать [промпт для агента](CONNECT.md#подключение-с-агентом).
3. Для диагностики в PowerShell выполните `.\Windows.cmd doctor`. Для проверки словаря выполните `.\runtime\python.exe -B -X utf8 wordbricks.py check`. В первый раз потребуется сеть.

### Обновление программы / Desktop updates

Кнопка **Обновить** проверяет наличие выпуска и показывает версии SDK и запущенного Python. В уже доверенном SDK можно дополнительно проверить ZIP **той же версии**. Сохраните рядом с ним `WordBricks-release.txt` и `WordBricks-release.sig` и нажмите **Проверить ZIP**. Проверка подписи выполняется локально. Открытие окна также запускает проверку обновлений на GitHub. Для первой установки используйте [независимую проверку](SECURITY.md).

В версиях 0.16–0.18.1 нажмите **Обновить**, чтобы получить первый подписанный выпуск с автоматической проверкой. Чтобы получать обновления автоматически, поставьте галочку **Автообновление**. По умолчанию она снята. С этой настройкой WordBricks при запуске и каждые 6 часов запрашивает у GitHub сведения о последнем стабильном выпуске, даже если помощь словарю выключена. При ошибке сети повторяет запрос через 15 минут. В запросе нет файлов проекта, слов или настроек.

Когда доступна новая версия, кнопка **Обновить** подсвечивается и показывает номер выпуска. Если выпуск вышел до запуска WordBricks или время публикации определить не удалось, нажмите её для установки. Ручная проверка работает в любое время.

Если выпуск вышел во время работы программы, через 30 секунд после уведомления WordBricks начнёт загрузку. Перед перезапуском программа проверит подпись и версию пакета, выполнит пробный запуск, дождётся окончания задания и закрытия диалогов. Чтобы устанавливать все обновления вручную, снимите галочку **Автообновление**. WordBricks запомнит выбор и остановит фоновые проверки. Отменить ручную установку можно кнопкой **Отмена**.

**macOS.** Для значка в строке меню нужен Tk 9. Если после обновления значок пропал, выполните `python3 -E -s launch.py` в папке установленного SDK. Команда откроет уже работающее окно или запустит приложение. Если окно открылось без значка, нажмите **Выйти** и повторите команду. Проекты и настройки сохранятся. Обновление поддерживает старые ярлыки Finder и оставляет сам файл `.app` на месте.

Подписанное обновление `WordBricks-desktop.wbu` меняет настольное приложение. Сохраняются проекты, файлы очереди и настройки автоматического входа. Без автозапуска разовая помощь завершается при выходе. Разрешение на ИИ каждый раз даётся заново. Для обновления Python, загрузчика или исходников, используемых отдельно из терминала, установите полный проверенный архив. Уже подключённые к проекту файлы заменяйте отдельно после сравнения.

Первый переход с 0.15 и старше выполняется по инструкции [First run](#first-run). Для Windows x64 используйте `Install.cmd` после выхода из трея. Управляемая установка открывается через `%LOCALAPPDATA%\WordBricks\SDK\Windows.cmd`. Её данные лежат в `%LOCALAPPDATA%\WordBricks\.work`. Для macOS и Linux сохраняйте старую папку и данные `.work`. При переезде в новый каталог проверьте список проектов и снова разрешите участие. Переносные папки и Git не перезаписываются.

**Desktop 0.16–0.18.1**. Click **Обновить** to get the first signed release with automatic checks. Enable **Автообновление** to opt in. It is off by default. With this option on, WordBricks checks public GitHub release metadata at startup and every six hours, even when contribution is off. It retries network failures after 15 minutes. The request contains no project files, words or preferences.

The highlighted **Обновить** button shows the available version. Click to install releases published before launch or with uncertain publication times. For releases published during this session, the app waits 30 seconds after highlighting the button, downloads and tests the signed package, then restarts once jobs finish and dialogs close. Clear **Автообновление** to stop background checks and install manually. This choice persists.

**macOS.** The menu bar icon requires Tk 9. If the icon is missing after an update, run `python3 -E -s launch.py` in the installed SDK directory to show the existing window or start the app. If the window opens without an icon, click **Выйти** (Quit) and repeat the command. Your projects and settings stay in place. Desktop updates support older Finder shortcuts and leave the existing `.app` file untouched.

Launch via the same `launch.py`, Windows shortcut or Finder launcher. The runtime, bootstrap, command-line sources and files already copied into your own projects stay unchanged. Use a full verified release for changes to Python, the bootstrap or the signing key. Installed updates work offline. Installation requires a fresh signed package (90 days). Downloading a new package never grants contribution or AI consent.

Перед переносом сохраните старую папку и `.work`. Установщик не импортирует данные прежних переносных копий. В версиях с общей блокировкой повторный запуск показывает уже открытое окно. Если обнаружено изменение управляемой папки, установщик остановится.

### [Copy a setup prompt | Скопировать промпт](PROMPT.md)

Optional prompts for [Русский](PROMPT.md#русский), [English](PROMPT.md#english), [Français](PROMPT.md#français), [O‘zbek](PROMPT.md#ozbek), [Deutsch](PROMPT.md#deutsch), [日本語](PROMPT.md#日本語) and [Қазақша](PROMPT.md#қазақша) check version 0.34.0 only. Review the evidence and decide whether to install before the agent runs any downloaded code.

### Фоновый режим / Menu bar and tray

В версии 0.26.0 [локальные черновики](CONNECT.md#однократное-подключение) запускаются отдельно от помощи словарю. Для получения недостающих файлов утилита по вашему выбору обращается к `registry.npmjs.org` и `storage.googleapis.com`. Имена файлов моделей указывают языковое направление. Текст проекта и файлы переводов остаются на устройстве. Опция «Мой ИИ» для локальных моделей не нужна.

На Mac с Tk 9 и в переносной версии Windows крестик и кнопка «Скрыть» оставляют SDK в фоне. Значок доступен до выхода из приложения. Щелчок возвращает окно. Правая кнопка открывает меню управления. «Выйти» в окне или в меню завершает сеанс. Без поддержки значка закрытие завершает приложение.

- **Включить** запускает добровольную помощь до выхода. **Автозапуск** включается отдельно. С ним сохраняются участие, ручная пауза, усилие и «Турбо». Прежнее разрешение на возобновление помощи из 0.22.0 может сохраниться. Чтобы его отозвать, нажмите **Выключить**.
- **Пауза** останавливает новые задания. **Выключить** также снимает автозапуск и разрешение ИИ. Дождитесь завершения текущей операции и проверьте результат. В разделе **Отложенные данные** можно удалить неотправленные пакеты или сбросить номер участника. Принятые ответы остаются на сервере. [Хранение и удаление](WEEKLY.md#хранение-и-удаление).
- **Усилие** задаёт число партий за цикл. **Турбо** ускоряет сбор. При высокой нагрузке утилита ждёт. [Причины ожидания и сроки повторов](WEEKLY.md#облачная-очередь).
- **Мой ИИ** разрешает запуск выбранного Codex CLI, Claude Code или Gemini CLI под вашей учётной записью. Это может стоить денег. Проверьте аккаунт до согласия. SDK не видит плательщика. Перед сменой аккаунта выберите **Выключено**. Уже начатый запрос может завершиться. [Суточные лимиты](WEEKLY.md#лимиты-ии) зависят от усилия. Для «Авто» и ×1 это 40 попыток и 1 280 позиций, для ×100 до 160 попыток и 4 000 позиций. Действует первый достигнутый предел. «Турбо» его не повышает. Стоимость и расход токенов определяет провайдер. После перезапуска требуется новое разрешение.
- Для заданий используются открытые данные. Wikidata получает публичные слова, WordBricks — результаты, сведения о задании и псевдонимы. Проекты в сборе не используются. Автообновление обращается к GitHub отдельно. При использовании словаря или загрузке языков клиенты обращаются за соответствующими пакетами.

On supported Mac and Windows desktops closing hides the window. Without a tray icon closing quits. Help is off by default. Login startup is a separate choice. **Выключить** revokes startup, **Выйти** ends this session. Paid CLI checks need fresh approval each session. Check the provider account before granting it. Daily limits per OS profile range from 40 attempts and 1,280 positions (Auto or ×1) to 160 attempts and 4,000 positions (×100). Checks stop at either limit until midnight in Tashkent. Turbo does not raise the limits. Provider charges can vary. [Data and retention](WEEKLY.md#хранение-и-удаление).

On Mac, run `python3 tools/mac_app.py` with a Tk 9 interpreter for an optional local **WordBricks SDK.app** Finder shortcut. It uses that Python and this directory. Recreate the shortcut after moving them. The source ZIP does not include a standalone macOS runtime.

В компактном архиве с исходниками нужен свой Python 3.10+ с Tcl/Tk. Если он уже есть, но команда `python` открывает магазин, укажите полный путь к доверенному python.exe через `WORDBRICKS_PYTHON` только в текущем процессе перед запуском `Windows.cmd`. В переносной версии этот параметр игнорируется.

### Review an actual direction

Run `python wordbricks.py contribute --all` for a single-pass local audit and .work/audit.json. It runs once, using one process. Choose a block with missing inverses. For example:

```sh
python wordbricks.py review --block 0
python wordbricks.py review --block 0 --item 0 --decision unsure
```

Read the proposed reverse direction and the sense. Choose allow if valid for this game sense, exclude if unsuitable, or unsure to flag uncertainty. The command prints a link. Opening it passes the displayed answer and public task metadata to GitHub. Inspect the draft and submit only if you want a public record. A free GitHub account is needed to submit. Use `python wordbricks.py verify 123` with the actual issue number to check the open submission against the local release. This verifies eligibility only. `python contribute.py` counts open issues. Matching votes from at least three distinct accounts and a strict majority (including unsure in the denominator) create a candidate for editorial checks. The same account cannot vote twice. Conflicting open votes cancel each other. Missing inverse directions can be intentional. Do not automate votes or include project text. Anyone can copy a checksum. Independent evidence remains necessary.

### Diagnostics and privacy

For a project support request, open **Локализация → Код для проекта → 1 Проект → Для поддержки**. Preview and copy only if appropriate. The CLI equivalent is `python project.py /path/to/project --support`. It outputs the SDK version, source language and counts. Full reviews, comparison history and plans may contain paths or deleted text. Keep those private.

Failures in the launcher, desktop build or CLI may overwrite .work/last-error.json locally. It contains only SDK version, OS family, Python major/minor, stage and a fixed error category. No device IDs, logs, paths, ARB strings or exception messages are collected in that report. No background uploads. Review it before sharing. If needed, open a public Issue titled “SDK failure” with only that JSON. Do not post screenshots, stack traces, private inputs or secret keys. Offline use and opting out of reports are supported.

Maintainers can rehearse a private snapshot using [the isolated staging format](STAGING.md). Keep private material outside the SDK directory.

### Contributing without a meeting

Found a bug or a useful improvement while integrating WordBricks? Developers and their coding agents are welcome to [send a focused pull request](CONTRIBUTING.md). For an idea without code, [open an issue](https://github.com/MOMOH-vet/wordbricks-dictionary/issues). Follow the [private reporting guide](SECURITY.md) for security concerns.

Нашли ошибку при подключении или придумали улучшение? [Присылайте исправление](CONTRIBUTING.md) сами или через своего агента. Договариваться заранее не нужно. Для агентов есть [короткая инструкция](AGENTS.md).

A job is one of 32 deterministic reverse-pair audits of the pinned dataset. Run `python wordbricks.py contribute --block 0` for one block or `python wordbricks.py contribute --all` for the local audit. The desktop instead defaults to cloud collection after opt-in, with an optional independent AI review. The report proves reproducibility of a checksum, not identity, work performed or correctness of a translation. No contributor logic runs in the game.

To propose a single word, create a public issue titled **WordBricks pilot v1**. Paste just JSON, no markup. Example for a German proposal for the English concept "able":

```json
{"version":"2026.11.28.1.1","conceptId":"able","language":"de","translation":"fähig","license":"CC-BY-SA-4.0"}
```

Use your own contributions that you can share under CC BY-SA 4.0. Keep attribution. Never submit credentials, private game files or copied proprietary dictionary text. Close an issue to withdraw it from the current tally.

Run `python contribute.py` to check open reports and tally proposals via the public GitHub API. One vote per GitHub user ID per sense and language. Conflicts from the same account invalidate that vote. A strict majority with at least three matching accounts creates a review candidate only. Accounts can collude or share a model. No automatic merge or release. Inspect independent sources and licensing before accepting a candidate. For corrections to existing entries you can also use comments on the dictionary website.

### Rebuild and verify a release

Build from a clean commit using `python3 tools/release_assets.py build .work/out`. Optionally pass `--runtime PATH_TO_ORIGINAL_ZIP`. The builder checks the pinned [official CPython archive](https://www.python.org/ftp/python/3.14.11/) before reading it. The desktop runtime excludes SQLite and LZMA. Private coordinator and staging tools require your own Python with SQLite.

For a candidate, check the exact main commit with **Build and verify SDK release files**. Leave `publish_attestations` off. Download the five files and run `python3 tools/release_assets.py compare DIRECTORY` to compare a local rebuild without signing or publishing.

For an authorized release, wait for desktop checks on the exact main commit. Run **Build and verify SDK release files** for that SHA with `publish_attestations` enabled. Download only the five workflow artifacts. On the signing Mac use `python3 tools/release_assets.py sign DIRECTORY`. The tool checks GitHub attestations, compares a local rebuild, signs the WBU and statement with the existing key and verifies all nine files. Never initialize a replacement key for this channel. Upload all files to a draft on the same commit, verify the draft and repository protection, then publish. Confirm release immutability, re-download, check `python3 tools/release_assets.py verify DIRECTORY` and follow [the independent checks](SECURITY.md). Keep development and live installs separate.

### Licenses

The offline [Core data](catalog/core.json) and [game profile](catalog/core-game.json) include an index of observed forms, additions and multilingual sense translations. The exported JSON carries attribution, changes, status and source links under `sources`. Credit WordBricks editors and Wiktionary contributors, processed via Wiktextract and Kaikki.org. Preserve the [source notices](https://wordbricks.vet-ka.uz/data/dictionary/2026.11.28.1.1/licenses.json), identify your modifications and share adaptations under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The original UI and expression tables in `catalog/ui.json` and `connect/expressions.json` use this repository’s MIT license.

The task catalogs in `catalog/cloud-v2.json` and `catalog/discovery-v1.json` contain a filtered and reordered selection of spelling, inflection and sense data. © WordBricks editors and [Wiktionary contributors](https://en.wiktionary.org/wiki/Wiktionary:Copyrights), processed with Wiktextract via [Kaikki](https://kaikki.org/dictionary/English/) on 2026-07-20, adapted under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The source hash identifies the English spelling snapshot. Full WordBricks publication and notices are linked below. Candidate words do not ship as approved translations in game packs.

The optional Windows runtime (CPython, Tcl/Tk and bundled dependencies) retains its own licenses. See `runtime/LICENSE.txt` and `runtime/SOURCE.txt` inside the Windows ZIP.

This repository's code and original examples are MIT. The WordBricks name and artwork in `brand/`, including both Echo cursors, identify the product and are separate from the code license. The separate downloaded dictionary and the selected dictionary labels in the language files and generated output are [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Credit WordBricks editors and Wiktionary contributors, processed via Wiktextract and Kaikki.org. Preserve licenses.json and license-references, including source-specific notices. Indicate changes and apply ShareAlike to shared adaptations.

Run `python -m unittest discover -s tests -v` to test the SDK.

**[Report a vulnerability privately | Сообщить об уязвимости приватно](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories/new)**

Keep sensitive details out of public issues and pull requests. [Security policy | Что указать в отчёте](SECURITY.md)

The word entries (`w.` and `t.` IDs) are an adapted selection with additional capitalization from the pinned basic dataset. [Source data and attribution](https://wordbricks.vet-ka.uz/dictionary) | [license and source references in the original dataset](https://wordbricks.vet-ka.uz/data/dictionary/2026.11.28.1.1/wordbricks-basic.zip). Keep the wordSource credit, notices, license and source references with these data. For projects that only require the original UI phrases, turn off «Слова из словаря» or use `--no-word-labels`.

Run `python tools/word_labels.py --check` to verify that the reviewed set can be rebuilt from the pinned dictionary. Updating the source version requires a new review of senses. The compiler checks both input and output spellings across directions, rejects conflicts with UI strings, and never reads local weekly contributions or game files.
