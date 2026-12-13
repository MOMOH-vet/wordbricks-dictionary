# WordBricks Dictionary · 0.2 developer preview

[Desktop checks](https://github.com/MOMOH-vet/wordbricks-dictionary/actions/workflows/pilot.yml) · [Dictionary](https://wordbricks.vet-ka.uz/dictionary) · [Русский](#проверка-на-windows)

Pick words by language, length and difficulty, or build small language packs for a game menu. Python 3.10+ with the standard library. The Unity client is independent of Python, GitHub and contributor jobs.

### [Copy a setup prompt · Скопировать промпт](PROMPT.md)

Open [Русский](PROMPT.md#русский) · [English](PROMPT.md#english) · [Français](PROMPT.md#français) · [O‘zbek](PROMPT.md), copy the block and paste it into an agent with terminal access. It verifies the preview archive, runs the dictionary and builds demo language packs. Contribution stays off. No GitHub login required.

### First run

Download the demo ZIP attached to the [release](https://github.com/MOMOH-vet/wordbricks-dictionary/releases), verify the asset SHA-256 and extract into a new folder. Run commands from there.

* Offline menu demo — `python wordbricks.py build examples/ru.arb examples/memory.json .work/packs`. No dictionary download.
* Desktop — `python launch.py` or `Windows.cmd`. Choose your own ARB and translation memory, build, then open “Мои пакеты” offline. “Демо GitHub” uses the public example only. The desktop interface is currently Russian.
* Troubleshooting — `python wordbricks.py doctor` checks the current interpreter and opens a temporary Tk window. For a headless machine use the CLI. Run `Windows.cmd doctor` to test Windows discovery. The launcher looks for installed Python with Tk and skips bare Store redirects. If Tk initialization fails, it can retry once with a temporary copy of the Tcl/Tk scripts shipped with the same interpreter. It does not install software or change system settings. Set WORDBRICKS_PYTHON to an absolute python.exe path for an alternative interpreter. No admin access needed for the SDK.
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

1. Установите [Python 3.12](https://www.python.org/downloads/windows/) с Tcl/Tk и Python Launcher. Распакуйте весь архив в отдельную папку.
2. Запустите Windows.cmd. Для проверки автоматического выбора Python запустите `Windows.cmd doctor`. При ошибке запуска Tk возможна одна повторная попытка с временной копией скриптов Tcl/Tk установленного Python. Если нужно указать конкретный python.exe, задайте WORDBRICKS_PYTHON для текущего процесса. В первый раз оставьте галочку выключенной и нажмите «Собрать пакеты». Проверьте три языка в .work/packs. Исходный файл остаётся локально.
3. Кнопка «Демо GitHub» открывает экран настроек. Выберите EN, FR или UZ, затем повторите выбор без сети. Каждый язык загружается отдельно с GitHub и проверяется по SHA-256.
4. Для добровольной проверки включите «Помочь словарю», выберите блок 0 и нажмите ту же кнопку. Сравните результат с соответствующим блоком в .work/audit.json после полной проверки. Асимметрия может быть намеренной. Для сравнения запишите время первого запуска и повторного с кешем.
5. Можно открыть черновик отчёта. GitHub получит только версию, номер блока и хеш при открытии ссылки. Проверьте и отправьте Issue, если хотите поделиться результатом публично со своего аккаунта. Без этого шага работа остаётся локальной.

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

A job is one of 32 deterministic reverse-pair audits of the pinned dataset. Run `python wordbricks.py contribute --block 0` or use the opt-in Windows checkbox. No resident process, external models or arbitrary downloaded jobs. The report proves reproducibility of a checksum, not identity, work performed or correctness of a translation. No contributor logic runs in the game.

To propose a single word, create a public issue titled **WordBricks pilot v1**. Paste just JSON, no markup. Example for a German proposal for the English concept "able":

```json
{"version":"2026.11.28.1.1","conceptId":"able","language":"de","translation":"fähig","license":"CC-BY-SA-4.0"}
```

Use your own contributions that you can share under CC BY-SA 4.0. Keep attribution. Never submit credentials, private game files or copied proprietary dictionary text. Close an issue to withdraw it from the current tally.

Run `python contribute.py` to check open reports and tally proposals via the public GitHub API. One vote per GitHub user ID per sense and language. Conflicts from the same account invalidate that vote. A strict majority with at least three matching accounts creates a review candidate only. Accounts can collude or share a model. No automatic merge or release. Inspect independent sources and licensing before accepting a candidate. For corrections to existing entries you can also use comments on the dictionary website.

### Licenses

This repository's code and original examples are MIT. The separate downloaded dictionary is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Credit WordBricks editors and Wiktionary contributors, processed via Wiktextract and Kaikki.org. Preserve licenses.json and license-references, including source-specific notices. Indicate changes and apply ShareAlike to shared adaptations.

Run `python -m unittest discover -s tests -v` to test the preview. Report suspected security problems privately via GitHub private vulnerability reporting when enabled. Do not post sensitive details in public issues.
