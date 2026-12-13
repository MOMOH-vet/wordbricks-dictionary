# WordBricks Dictionary · game developer preview

[Windows checks](https://github.com/MOMOH-vet/wordbricks-dictionary/actions/workflows/pilot.yml) · [Dictionary](https://wordbricks.vet-ka.uz/dictionary) · [Русский](#проверка-на-windows)

Pick words by language, length and difficulty, or build small language packs for a game menu. Python 3.10+ with the standard library. The Unity client is independent of Python, GitHub and contributor jobs.

### [Copy a setup prompt · Скопировать промпт](PROMPT.md)

Open [Русский](PROMPT.md#русский) · [English](PROMPT.md#english) · [Français](PROMPT.md#français) · [O‘zbek](PROMPT.md), copy the block and paste it into an agent with terminal access. It verifies the preview archive, runs the dictionary and builds demo language packs. Contribution stays off. No GitHub login required.

### First run

Download and extract the source archive. In that folder run `python wordbricks.py check`. A single 4.1 MB ZIP is downloaded from WordBricks and verified against a pinned SHA-256. Keep the ZIP in `.work` for offline use. No account needed.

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
2. Запустите Windows.cmd. В первый раз оставьте галочку выключенной и нажмите «Собрать пакеты». Проверьте три языка в .work/packs. Исходный файл остаётся локально.
3. Кнопка «Демо языков» открывает экран настроек. Выберите EN, FR или UZ, затем повторите выбор без сети. Каждый язык загружается отдельно с GitHub и проверяется по SHA-256.
4. Для добровольной проверки включите «Помочь словарю», выберите блок 0 и нажмите ту же кнопку. Ожидаются 822 направленные пары и 16 случаев без обратной пары. Асимметрия может быть намеренной. Для сравнения запишите время первого запуска и повторного с кешем.
5. Можно открыть черновик отчёта. GitHub получит только версию, номер блока и хеш при открытии ссылки. Проверьте и отправьте Issue, если хотите поделиться результатом публично со своего аккаунта. Без этого шага работа остаётся локальной.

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
