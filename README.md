# WordBricks Dictionary SDK 0.21.0

[Desktop checks](https://github.com/MOMOH-vet/wordbricks-dictionary/actions/workflows/pilot.yml) · [Dictionary](https://wordbricks.vet-ka.uz/dictionary) · [Roadmap / Долгосрочный план](ROADMAP.md) · [Приёмка утилиты](ROADMAP.md#приёмка-утилиты) · [For agents / Агентам](AGENTS.md) · [Русский](#проверка-на-windows)

[Connect apps, sites and games](CONNECT.md) · [Подключить вручную](CONNECT.md#как-подключить-вручную) · [Слова в локализации](CONNECT.md#слова-из-словаря)

Choose a project, original language and translation languages. Connect the game's text renderer once. The game can switch languages without running the desktop app or rebuilding a translation pack for each text edit. Adapters for C#, Dart, Python, JavaScript and offline C++17. Shared UI phrases and a switchable set of [reviewed object labels](CONNECT.md#слова-из-словаря). Unrecognized strings stay in the original language. [Project names](CONNECT.md#proper-names) support explicit aliases and optional Cyrillic transliteration.

For word games, the same manifest also describes the separate dictionary with word pairs, senses and difficulty. Players never run contributor jobs.

**New in 0.21.0**  Select **WordBricks Connect** when adding a project, then copy the [offline example](connect/README.md) for Web, Flutter or Unity. The optional browser engine can flag short OCR fragments for review. A small set of Russian dialogue cues helps distinguish specific meanings. Approve each translation in your editor. Keep author drafts private.

**Новое в 0.21.0**  В разделе «Локализация» выберите проект, отметьте **WordBricks Connect** и скопируйте пример для Web, Flutter или Unity. [Как подключить](CONNECT.md#wordbricks-connect-для-перевода-контента). В браузере можно отдельно проверить короткие реплики с изображений. Подсказки из соседних реплик помогают различать значения «мира» и «замка». Содержимое проектов и правки авторов остаются вне очереди добровольцев.

### Before installing · До установки

Не устанавливайте SDK и не запускайте установочный промпт на устройствах с доступом к банковским системам или клиентским базам. Используйте отдельный личный компьютер без рабочих данных, VPN и учётных записей организации. Приложение работает с правами пользователя. Выбор проекта позволяет читать и изменять его файлы, в том числе при повторном открытии ранее подключённого проекта. Для помощи подключение проекта не нужно. [Сетевой обмен и ограничения](WEEKLY.md#облачная-очередь).

Use a separate personal device without access to confidential data or restricted networks. The SDK runs with your OS user permissions. A project connection can access project files. Contributions do not require a project. Check the source and the archive before running any program or setup agent. A matching checksum alone does not establish that the publisher or build pipeline is trustworthy.

### Помощь в браузере · Browser volunteer

[Скачать WordBricks-Volunteer.html](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/latest/download/WordBricks-Volunteer.html) · [Проверить SHA-256 в выпуске](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/latest)

Для базовой помощи достаточно одного файла. Сверьте контрольную сумму, откройте файл в современном браузере, нажмите **Проверить связь**, затем **Начать**. Закройте вкладку или нажмите **Остановить** для завершения работы. Свёрнутую вкладку браузер может приостановить. Хранилище браузера должно быть доступно. Не запускайте одновременно несколько копий. На служебном устройстве сначала уточните правила организации.

Сценарий работает внутри изолированного фрейма. В нём нет выбора файлов, загрузки проектов, подключения ИИ, автозапуска или установки обновлений. Внешняя страница хранит один случайный номер. В очередь уходят меняющийся по партиям идентификатор, время, данные задания и сверенные значения. Wikidata получает английские заголовки и коды языков. Оба сервиса видят IP. Код и список разрешённых слов находятся в файле. Сервер выбирает задание из этого списка. Счётчик учитывает сверенные позиции после подтверждения сервера. Это ещё не публикация слов. При потере связи неподтверждённое задание может вернуться в очередь. Получите новый файл из выпуска при изменении каталога.

Download and verify the standalone HTML above. Open it in a modern browser and press **Начать**. Keep the tab open. **Остановить** stops work. No native installation, AI, file picker or project access. The outer page stores a random browser ID. WordBricks receives a derived queue ID, timestamp, assignments and results. Wikidata receives public titles and language codes. Both see your IP. Follow organizational policy before using a work computer. To reproduce the file after fetching the pinned dictionary, run `python tools/volunteer.py WordBricks-Volunteer.html`.

### Только помощь · Contribute only

**Только для сбора слов** откройте `HelpOnly.cmd` из распакованного архива Windows или запустите `python3 -E -s launch.py --contribute-only` на Mac или Linux. Сначала выйдите из обычной версии через значок. Нажмите **Включить**. Программа пропускает восстановление проектов и не ищет ИИ. При входе в систему возобновится этот же режим. Для отмены нажмите **Выключить**. Это режим приложения с обычными правами пользователя.

**Optional collection only.** Quit the regular app. Run `HelpOnly.cmd` from the extracted Windows ZIP or `python3 -E -s launch.py --contribute-only` on macOS or Linux. Click **Включить** to begin. The app skips project restoration and AI discovery in this mode. This does not restrict OS permissions.

**Windows Sandbox** (optional). On a compatible personal PC with [Windows Sandbox](https://learn.microsoft.com/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file) already available, inspect and open `WordBricks.wsb`. No host folders are mapped, redirection of audio input, camera, printers and clipboard is disabled, and no command runs automatically. Inside the sandbox, open the official GitHub release in the browser, verify and extract the Windows ZIP there, then run `HelpOnly.cmd`. Networking is needed and may reach your local network. Closing the sandbox discards its profile, receipts and unfinished work. Do not use it on a sensitive network or to obtain a new contributor identity.

Для отдельной пробной сессии в Windows Sandbox откройте проверенный файл `WordBricks.wsb` на личном ПК с уже доступной песочницей. В браузере **внутри песочницы** скачайте и проверьте архив выпуска, распакуйте и запустите `HelpOnly.cmd`. Общих папок и автозапуска нет. Сеть остаётся доступной, включая возможный доступ к локальной сети. При закрытии песочницы её данные исчезнут. Для постоянной помощи нужен постоянный профиль.

### First run

Choose one ZIP attached to the [release](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/latest), verify **that file’s** SHA-256 and extract the whole archive into a new folder.

* **Windows x64** — download the ZIP ending in `-Windows-x64.zip` and double-click `Install.cmd`. The installer opens the managed copy. No system Python needed. Test startup with `.\Windows.cmd doctor`. In all commands below replace `python` with `.\runtime\python.exe -B -X utf8`. For example, run `.\runtime\python.exe -B -X utf8 wordbricks.py check`.
* **macOS, Linux or your own Python** — use the smaller ZIP without the platform suffix. Run commands from that folder with Python 3.10+ (usually `python3` on macOS and Linux).

* Offline menu demo — `python wordbricks.py build examples/ru.arb examples/memory.json .work/packs`. No dictionary download.
* Desktop — `python launch.py` or `Windows.cmd`. Select your project folder, source language and target languages. ARB is optional for preview. Follow [the integration guide](CONNECT.md) for the one-time call from your game. The desktop interface is currently Russian.
* Troubleshooting — `python wordbricks.py doctor` checks the current interpreter and opens a temporary Tk window. For a headless machine use the CLI. In the **source ZIP**, run `Windows.cmd doctor` to test Windows discovery. This launcher looks for installed Python with Tk and skips bare Store redirects. If Tk initialization fails, it can retry once with a temporary copy of the Tcl/Tk scripts shipped with the same interpreter. It does not install software or change system settings. Set WORDBRICKS_PYTHON to an absolute python.exe path for an alternative interpreter. No admin access needed for the SDK.
* Dictionary — In that folder run `python wordbricks.py check`. A single 4.1 MB ZIP is downloaded from WordBricks and verified against a pinned SHA-256. Keep the ZIP in `.work` for offline use. No account needed.

```python
from wordbricks import Dictionary

book = Dictionary()
print(book.pick("en", "ru", length=5, difficulty=1))
print(list(book.select("fr", "uz", word="maison")))
```

Version 2026.11.28.1.1 has 28,392 directed game pairs across English, French, Russian and Uzbek. Multiple senses can share spelling. Keep conceptId with the result. Length counts normalized Unicode code points. A query with no match returns None from pick. Difficulty classes are 1, 2 and 3.

For full dictionary lookup try `python wordbricks.py lookup ru лодки`. To link a project's word data use `python project.py /path/to/project --words`. See [connection options](CONNECT.md#full-word-lookup).

### Optional custom packs for private game texts

```sh
python wordbricks.py build examples/ru.arb examples/memory.json .work/packs
```

The ARB contains original strings. The demo memory contains English, French and Uzbek translations of a Russian account settings screen and a placeholder example. Only exact key and source matches are used. For new text add a reviewed translation to the memory. Missing translations fall back to the original. Plain text and simple {name} placeholders only. ICU plurals, markup and general machine translation are outside this preview. Add locales in languages and the corresponding message entries.

Bundle the source strings and trusted manifest with the same game build. Host generated language JSON files over HTTPS under a versioned path. Copy [Languages](unity/WordBricks.cs) into a C# project. Pass a downloader limited to that path, 4 MiB and a finite timeout. Select on the UI thread and redraw labels after selection. The SHA-256 keyed cache can work offline. Use Reset for the source language. See [the runnable test](tests/Packs.cs).

```cs
var ui = new WordBricks.Languages(bundledManifestBytes, cacheDirectory);
await ui.Select("en", downloadSelectedFile);
var title = ui.Get("accountSettings", "Настройки аккаунта");
```

### Проверка на Windows

1. На Windows x64 скачайте архив с окончанием `-Windows-x64.zip` из [выпуска](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/latest). Сверьте SHA-256 именно этого файла, распакуйте его целиком в новую папку и откройте `Install.cmd`. Python и Tk уже внутри. Если распаковка неполная, проверьте архив и распакуйте заново. Устанавливать Python или изменять PATH не требуется.
2. Для пробы создайте пустую папку. В разделе «Локализация» нажмите «Выбрать проект», укажите папку, исходный язык и языки перевода. Нажмите «Подключить» и откройте «Переводы». Для своего проекта один раз [подключите код игры](CONNECT.md). Можно добавить несколько проектов и переключаться между ними. Каждый хранит свои настройки. В разделе «Словарь» кнопка «Подключить к проекту» подключает игровой набор и полный словарь со словоформами. Для проверки откройте «Найти слово» и введите «лодки». Кнопки «?» открывают [пошаговую инструкцию](CONNECT.md#как-подключить-вручную) с примерами кода. По желанию можно скопировать [промпт для агента](CONNECT.md#подключение-с-агентом).
3. Для диагностики в PowerShell выполните `.\Windows.cmd doctor`. Для проверки словаря выполните `.\runtime\python.exe -B -X utf8 wordbricks.py check`. В первый раз потребуется сеть.

### Обновление программы · Desktop updates

В блоке **Помощь словарю** выберите **Усилие**. По умолчанию действует ×1. Режим ×10 запрашивает до 10 партий за цикл, ×100 до 100 партий в несколько заходов. «Авто» выбирает нагрузку самостоятельно. [Как устроены сбор и проверки](WEEKLY.md#облачная-очередь).

В версиях 0.16–0.18.1 нажмите **Обновить**, чтобы получить первый подписанный выпуск с автоматической проверкой. Чтобы получать обновления автоматически, поставьте галочку **Автообновление**. По умолчанию она снята. С этой настройкой WordBricks при запуске и каждые 6 часов запрашивает у GitHub сведения о последнем стабильном выпуске, даже если помощь словарю выключена. При ошибке сети повторяет запрос через 15 минут. В запросе нет файлов проекта, слов или настроек.

Когда доступна новая версия, кнопка **Обновить** подсвечивается и показывает номер выпуска. Если выпуск вышел до запуска WordBricks или время публикации определить не удалось, нажмите её для установки. Ручная проверка работает в любое время.

Если выпуск вышел во время работы программы, через 30 секунд после уведомления WordBricks начнёт загрузку. Перед перезапуском программа проверит подпись и версию пакета, выполнит пробный запуск, дождётся окончания задания и закрытия диалогов. Чтобы устанавливать все обновления вручную, снимите галочку **Автообновление**. WordBricks запомнит выбор и остановит фоновые проверки. Отменить ручную установку можно кнопкой **Отмена**.

После перезапуска останутся выбранные проекты, очередь, пауза, режим «Только помощь», «Турбо» и действующие разрешения на ИИ. Изменение пути или файла агента требует повторного разрешения.

Первый переход с 0.15 и старше выполняется по инструкции [First run](#first-run). Для Windows x64 используйте `Install.cmd` после выхода из трея. Управляемая установка открывается через `%LOCALAPPDATA%\WordBricks\SDK\Windows.cmd`. Её данные лежат в `%LOCALAPPDATA%\WordBricks\.work`. Для macOS и Linux сохраняйте старую папку и данные `.work`. При переезде в новый каталог проверьте список проектов и снова разрешите участие. Переносные папки и Git не перезаписываются.

**Desktop 0.16–0.18.1**. Click **Обновить** to get the first signed release with automatic checks. Enable **Автообновление** to opt in. It is off by default. With this option on, WordBricks checks public GitHub release metadata at startup and every six hours, even when contribution is off. It retries network failures after 15 minutes. The request contains no project files, words or preferences.

The highlighted **Обновить** button shows the available version. Click to install releases published before launch or with uncertain publication times. For releases published during this session, the app waits 30 seconds after highlighting the button, downloads and tests the signed package, then restarts once jobs finish and dialogs close. Clear **Автообновление** to stop background checks and install manually. This choice persists.

Launch via the same `launch.py`, Windows shortcut or Finder launcher. The runtime, bootstrap, command-line sources and files already copied into your own projects stay unchanged. Use a full verified release for changes to Python, the bootstrap or the signing key. Installed updates work offline. Installation requires a fresh signed package (90 days). Downloading a new package never grants contribution or AI consent.

**Release maintainers**. Build a clean prefixed `WordBricks-<version>.zip` from the tagged commit and run `python3 tools/desktop_release.py PATH_TO_ZIP` on the signing Mac. Publish `WordBricks-desktop.wbu` alongside both ZIPs and the browser file. The dedicated signer in `~/Library/Application Support/WordBricks Release/sign-v1` uses the original Keychain key. Do not initialize a replacement key for an existing channel. The stable launcher checks the exact signed version, timestamp and SHA-256 before extraction and rechecks the signature each launch. Failed probes leave the previous package active. A broken local package falls back to the previous verified package or the base installation. The release does not support remote revocation of installed versions. Remove a bad release from distribution and publish a corrective version. A compromised signing key requires a separately verified replacement installation.

Старые переносные версии до 0.11 запускаются независимо. Завершите их через трей. До переноса и проверки списка проектов, результатов и очереди сохраните их папки. Установщик не импортирует их данные автоматически. Для переноса отдельной партии используйте [проверяемый импорт](WEEKLY.md). В версиях с общей блокировкой повторный запуск показывает уже открытое окно.

### [Copy a setup prompt · Скопировать промпт](PROMPT.md)

Open [Русский](PROMPT.md#русский) · [English](PROMPT.md#english) · [Français](PROMPT.md#français) · [O‘zbek](PROMPT.md), copy the block and paste it into an agent with terminal access. It checks the latest stable release and opens the desktop app. Choose whether to contribute yourself. No GitHub login required.

### Фоновый режим · Menu bar and tray

На Mac с Tk 9 и в переносной версии Windows крестик и кнопка «Скрыть» оставляют SDK в фоне. Значок доступен до выхода из приложения. Щелчок возвращает окно. Правая кнопка открывает меню управления. «Выйти» в окне или в меню завершает сеанс. Без поддержки значка закрытие завершает приложение.

Помощь по умолчанию выключена. **Включить** запускает сбор и добавляет WordBricks в автозапуск текущего пользователя. **Выключить** отменяет оба действия. **Пауза** сохраняется после перезагрузки. **Выйти** завершает текущий сеанс, настройки сохраняются. Перед удалением или переносом SDK выключите помощь. После перехода со старого режима запоминания нажмите «Выключить» и «Включить», чтобы разрешить запуск при входе.

При входе в учётную запись восстановятся подтверждённый ИИ и «Турбо», в том числе работа без лимита WordBricks, если вы её разрешили. Снимите галочку ИИ для отмены платных проверок. Если изменился агент, потребуется повторное согласие. В режиме «Только помощь» ИИ недоступен. Настройки Windows, macOS или Linux могут ограничивать автозапуск. До входа в систему утилита не работает.

На новой установке **Включить** запускает облачный сбор. Для дополнительной проверки отметьте **Мой ИИ**. Программа найдёт установленные Codex CLI, Claude Code и Gemini CLI. Если их несколько, выберите один. Если подходящего агента нет, галочка останется пустой. Кнопка **?** рядом с галочкой открывает справку. Если раньше у вас был номер, при выключенной помощи выберите в **?** пункт **Облачная очередь**. Утилита ищет переводы открытых слов в Wikidata, сверяет короткие реплики из открытого каталога SDK и отправляет ответы в WordBricks. Тексты и файлы проектов остаются у вас. [Как это работает](WEEKLY.md).

On Mac with Tk 9 and packaged Windows, close hides the window. Restore or quit from the icon. No tray means close exits. Contribution defaults to off. Enabling it also registers WordBricks for this user's login. Disable it to remove the entry before uninstalling or moving the SDK. Enable it to look up public titles on Wikidata and submit answers with a weekly routing pseudonym and a pseudonym scoped to each batch to WordBricks. Local project files are never part of tasks. Help pauses under load. Pause, Turbo and approved AI checks persist across exits and logins. The optional checkbox also enables collection and uses the installed CLI you choose (Codex CLI, Claude Code or Gemini CLI) to independently review public words and short public dialogue from the SDK catalog at your own expense (40 attempts per day per local profile, reset at midnight in Tashkent, optional Turbo removes the SDK limit after confirmation, uncheck AI or disable help to revoke). Only proposals reach the queue. No direct publication.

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

### Windows setup

For Windows x64 the optional `WordBricks-Setup-x64.exe` contains the same ZIP, runs the existing per-user installer and opens the managed app. Quit the tray app before updating. Reopen it from **Start → WordBricks SDK**. It does not enable contribution, AI or startup. This distribution has no Authenticode signature. Keep OS protections enabled. The browser helper needs no installer.

Чтобы установить утилиту на личный ПК с Windows x64, откройте скачанный `WordBricks-Setup-x64.exe`. Дождитесь открытия окна. Затем используйте меню «Пуск» → WordBricks SDK. Установщик без подписи Authenticode. Если запуск заблокирован, оставьте защиту включённой. Для помощи в браузере установка не требуется.

Maintainers can run **Package and test Windows setup** on main with the published tag and Windows ZIP SHA-256. Publish the tested EXE and its digest alongside that release. For a local build put the released ZIP at `.work/WordBricks-Windows-x64.zip` and run `./tools/windows_setup.ps1 -Sha256 <published-digest>` in PowerShell. The setup is a separate wrapper and does not change the tagged SDK.

### Rebuild the Windows archive

From a clean checkout of the release tag, run the following with Git and Python. The packaging tool downloads the [official CPython Windows ZIP](https://www.python.org/ftp/python/3.14.11/) and checks its pinned SHA-256 before reading it. An optional second argument supplies a cached ZIP. The tool switches the launcher to portable mode, adds a restricted module path and keeps the original runtime license. No binary is checked into Git. The source ZIP, Unity client and game language packs do not contain the runtime.

```sh
version=$(git describe --tags --exact-match HEAD | sed 's/^v//')
git archive --format=zip --prefix="WordBricks-$version/" -o "WordBricks-$version.zip" HEAD
python tools/windows_portable.py "WordBricks-$version.zip"
```

### Licenses

The task catalogs in `catalog/cloud-v2.json` and `catalog/discovery-v1.json` contain a filtered and reordered selection of spelling, inflection and sense data. © WordBricks editors and [Wiktionary contributors](https://en.wiktionary.org/wiki/Wiktionary:Copyrights), processed with Wiktextract via [Kaikki](https://kaikki.org/dictionary/English/) on 2026-07-20, adapted under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The source hash identifies the English spelling snapshot. Full WordBricks publication and notices are linked below. Candidate words do not ship as approved translations in game packs.

The optional Windows runtime (CPython, Tcl/Tk and bundled dependencies) retains its own licenses. See `runtime/LICENSE.txt` and `runtime/SOURCE.txt` inside the Windows ZIP.

This repository's code and original examples are MIT. The WordBricks name and artwork in `brand/`, including both Echo cursors, identify the product and are separate from the code license. The separate downloaded dictionary and the selected dictionary labels in the language files and generated output are [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Credit WordBricks editors and Wiktionary contributors, processed via Wiktextract and Kaikki.org. Preserve licenses.json and license-references, including source-specific notices. Indicate changes and apply ShareAlike to shared adaptations.

Run `python -m unittest discover -s tests -v` to test the SDK.

**[Report a vulnerability privately · Сообщить об уязвимости приватно](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories/new)**

Keep sensitive details out of public issues and pull requests. [Security policy · Что указать в отчёте](SECURITY.md)

The word entries (`w.` and `t.` IDs) are an adapted selection with additional capitalization from the pinned basic dataset. [Source data and attribution](https://wordbricks.vet-ka.uz/dictionary) · [license and source references in the original dataset](https://wordbricks.vet-ka.uz/data/dictionary/2026.11.28.1.1/wordbricks-basic.zip). Keep the wordSource credit, notices, license and source references with these data. For projects that only require the original UI phrases, turn off «Слова из словаря» or use `--no-word-labels`.

Run `python tools/word_labels.py --check` to verify that the reviewed set can be rebuilt from the pinned dictionary. Updating the source version requires a new review of senses. The compiler checks both input and output spellings across directions, rejects conflicts with UI strings, and never reads local weekly contributions or game files.
