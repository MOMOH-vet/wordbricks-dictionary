# WordBricks Dictionary · 0.3 developer preview

[Desktop checks](https://github.com/MOMOH-vet/wordbricks-dictionary/actions/workflows/pilot.yml) · [Dictionary](https://wordbricks.vet-ka.uz/dictionary) · [Русский](#проверка-на-windows)

Pick words by language, length and difficulty, or build small language packs for a game menu. Python 3.10+ with the standard library. The Unity client is independent of Python, GitHub and contributor jobs.

### [Copy a setup prompt · Скопировать промпт](PROMPT.md)

Open [Русский](PROMPT.md#русский) · [English](PROMPT.md#english) · [Français](PROMPT.md#français) · [O‘zbek](PROMPT.md), copy the block and paste it into an agent with terminal access. It verifies the preview archive, runs the dictionary and builds demo language packs. Contribution stays off. No GitHub login required.

### First run

Choose one demo ZIP attached to the [release](https://github.com/MOMOH-vet/wordbricks-dictionary/releases), verify **that file’s** SHA-256 and extract the whole archive into a new folder.

* **Windows x64** — download the ZIP ending in `-Windows-x64.zip` and double-click `Windows.cmd`. No installation or system Python needed. Test startup with `.\Windows.cmd doctor`. In all commands below replace `python` with `.\runtime\python.exe -B -X utf8`. For example, run `.\runtime\python.exe -B -X utf8 wordbricks.py check`.
* **macOS, Linux or your own Python** — use the smaller ZIP without the platform suffix. Run commands from that folder with Python 3.10+ (usually `python3` on macOS and Linux).

* Offline menu demo — `python wordbricks.py build examples/ru.arb examples/memory.json .work/packs`. No dictionary download.
* Desktop — `python launch.py` or `Windows.cmd`. Choose your own ARB and translation memory, build, then open “Мои пакеты” offline. “Демо с GitHub” uses the public example only. The desktop interface is currently Russian.
* Troubleshooting — `python wordbricks.py doctor` checks the current interpreter and opens a temporary Tk window. For a headless machine use the CLI. In the **source ZIP**, run `Windows.cmd doctor` to test Windows discovery. This launcher looks for installed Python with Tk and skips bare Store redirects. If Tk initialization fails, it can retry once with a temporary copy of the Tcl/Tk scripts shipped with the same interpreter. It does not install software or change system settings. Set WORDBRICKS_PYTHON to an absolute python.exe path for an alternative interpreter. No admin access needed for the SDK.
* Dictionary — In that folder run `python wordbricks.py check`. A single 4.1 MB ZIP is downloaded from WordBricks and verified against a pinned SHA-256. Keep the ZIP in `.work` for offline use. No account needed.

```python
from wordbricks import Dictionary

book = Dictionary()
print(book.pick("en", "ru", length=5, difficulty=1))
print(list(book.select("fr", "uz", word="maison")))
```

Version 2026.11.28.1.1 has 28,392 directed game pairs across English, French, Russian and Uzbek. Multiple senses can share spelling. Keep conceptId with the result. Length counts normalized Unicode code points. A query with no match returns None from pick. Difficulty classes are 1, 2 and 3.

### Localize one menu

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

1. На Windows x64 скачайте архив с окончанием `-Windows-x64.zip` из [выпуска](https://github.com/MOMOH-vet/wordbricks-dictionary/releases). Сверьте SHA-256 именно этого файла, распакуйте его целиком в новую папку и откройте `Windows.cmd`. Python и Tk уже внутри. Если распаковка неполная, проверьте архив и распакуйте заново. Устанавливать Python или изменять PATH не требуется.
2. Оставьте «Помочь словарю» выключенной, нажмите «Собрать пакеты» и откройте «Мои пакеты». Переключите язык. Этот пример работает без сети. Для диагностики в PowerShell выполните `.\Windows.cmd doctor`. Для проверки словаря выполните `.\runtime\python.exe -B -X utf8 wordbricks.py check`. В первый раз потребуется сеть.
3. «Демо с GitHub» загружает один язык по выбору и проверяет SHA-256. Повторный выбор доступен из кеша.
4. Для добровольной проверки выберите один блок или все 32 и нажмите «Включить». Пауза действует между блоками. Начатая загрузка может завершиться. «Выключить» отменяет оставшуюся проверку. После одного прохода работа останавливается. Пакеты игры собираются отдельно.
5. «Отчёт» показывает локальные результаты. Если открыть черновик, GitHub получит данные выбранного блока, показанные перед переходом. Публикация вручную.

### Фоновый режим · Menu bar and tray

На Mac с Tk 9 и в переносной версии Windows крестик скрывает окно. Щелчок по значку WordBricks возвращает его. Правая кнопка открывает управление проверкой. «Выйти» завершает программу. Если значок недоступен, кнопка «Скрыть» отсутствует, а крестик завершает работу.

On macOS with Tk 9 and portable Windows x64, closing the window hides it while the menu bar or tray icon is available. Click to restore, right-click to pause, resume, stop or quit. Without the icon, close exits. Contribution starts off each time. There is no automatic startup, background upload or repeated work after completion. Pause applies between blocks. A download in progress can finish.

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

A job is one of 32 deterministic reverse-pair audits of the pinned dataset. Run `python wordbricks.py contribute --block 0` or select the block under “Помочь словарю” and click “Включить”. No external models or arbitrary downloaded jobs. The report proves reproducibility of a checksum, not identity, work performed or correctness of a translation. No contributor logic runs in the game.

To propose a single word, create a public issue titled **WordBricks pilot v1**. Paste just JSON, no markup. Example for a German proposal for the English concept "able":

```json
{"version":"2026.11.28.1.1","conceptId":"able","language":"de","translation":"fähig","license":"CC-BY-SA-4.0"}
```

Use your own contributions that you can share under CC BY-SA 4.0. Keep attribution. Never submit credentials, private game files or copied proprietary dictionary text. Close an issue to withdraw it from the current tally.

Run `python contribute.py` to check open reports and tally proposals via the public GitHub API. One vote per GitHub user ID per sense and language. Conflicts from the same account invalidate that vote. A strict majority with at least three matching accounts creates a review candidate only. Accounts can collude or share a model. No automatic merge or release. Inspect independent sources and licensing before accepting a candidate. For corrections to existing entries you can also use comments on the dictionary website.

### Rebuild the Windows archive

From a clean checkout of the release tag, run the following with Git and Python. The packaging tool downloads the [official CPython Windows ZIP](https://www.python.org/ftp/python/3.14.11/) and checks its pinned SHA-256 before reading it. An optional second argument supplies a cached ZIP. The tool switches the launcher to portable mode, adds a restricted module path and keeps the original runtime license. No binary is checked into Git. The source ZIP, Unity client and game language packs do not contain the runtime.

```sh
git archive --format=zip --prefix=WordBricks/ -o WordBricks.zip HEAD
python tools/windows_portable.py WordBricks.zip
```

### Licenses

The optional Windows runtime (CPython, Tcl/Tk and bundled dependencies) retains its own licenses. See `runtime/LICENSE.txt` and `runtime/SOURCE.txt` inside the Windows ZIP.

This repository's code and original examples are MIT. The WordBricks name and artwork in `brand/` identify the product and are separate from the code license. The separate downloaded dictionary is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Credit WordBricks editors and Wiktionary contributors, processed via Wiktextract and Kaikki.org. Preserve licenses.json and license-references, including source-specific notices. Indicate changes and apply ShareAlike to shared adaptations.

Run `python -m unittest discover -s tests -v` to test the preview. Report suspected security problems privately via GitHub private vulnerability reporting when enabled. Do not post sensitive details in public issues.
