# WordBricks Localization

**[Установка и пример на русском](#установка)** · [GitHub release 1.1.0](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/wordbricks-plugin-v1.1.0) · [Privacy](#privacy) · [Support](#support)

**Keep approved UI translations when your game, app or website changes.** WordBricks checks the current text against a built-in library, keeps manual choices and shows which strings still need context. Write a draft to a new file and verify it before merging.

| Works with | What to expect |
| --- | --- |
| Resources | ARB, flat JSON string maps and Python modules containing only a literal `UI_TEXT` dictionary |
| Languages | English, French, German, Japanese, Kazakh, Russian, Simplified Chinese and Uzbek, in any direction |
| Requirements | A local Codex client with plugin support and Python 3.10 or newer. The helper uses the standard library. |
| Cost | The plugin is free. Model usage counts against your own plan. [Measurements and limits](LOCALIZATION_PLAN.md#бета-030-на-проектах-по-180-строк) |
| Publisher | [MOMOH-vet](https://github.com/MOMOH-vet) · [WordBricks by Vetka](https://wordbricks.vet-ka.uz/dictionary) |

This is a GitHub release. The SDK release and the OpenAI directory review are separate. No desktop SDK, API key, WordBricks account or MCP server is needed for the helper.

## Shared meanings and context

**1.1.0** adds 60 UI labels in all eight languages, including Simplified Chinese (`zh-Hans`). Existing 1.0.0 bindings and reviewed translations still work. Run `meanings ru "Выйти" --to en` to compare “Sign out” and “Quit”, or add `--core` for words and translated forms. The [Localizer example](CONNECT.md#общая-библиотека-и-локализатор) includes project bindings, a reviewed library format and an optional extra language for offline tests.

В **1.1.0** добавили 60 подписей на восьми языках, включая упрощённый китайский. Привязки и одобренные переводы из 1.0.0 сохраняются. Для файла с двумя кнопками «Выйти» карта `{"profile":"account.sign_out","quit":"catalog.47"}` задаёт смысл каждой кнопки. Добавьте одинаковые `--bindings keys.json` и при необходимости `--library approved.json` к командам `preview`, `prepare`, `draft` и `verify`. Для ARB с описаниями используйте поле `binding` из `localizer.py suggest`. Для упрощённого китайского используйте `--to zh-Hans`. Для остальных языков за пределами встроенного набора нужна своя библиотека. Языки подключённого проекта не меняются.

## Install

Check `codex plugin add --help` and `python3 --version`. On Windows use `py -3 --version`. In the Codex profile where you want the plugin, run the following commands once. They add a marketplace and install a pinned release.

```sh
codex plugin marketplace add MOMOH-vet/wordbricks-dictionary --ref wordbricks-plugin-v1.1.0 --sparse .agents/plugins --sparse plugins/wordbricks
codex plugin add wordbricks@wordbricks-local --json
```

Save `installedPath` from the second command. Start a new session. Before changing any files, select **WordBricks Localization** from the skills menu or type the full skill name.

> Use $wordbricks:wordbricks-localize. Run wb.py lookup for the Russian word Замок in English. Show both meanings and leave files untouched.

Look for an actual `wb.py lookup` command and the two senses **castle** and **lock**. If Codex translates independently, give it the absolute path `<installedPath>/skills/wordbricks-localize/SKILL.md` and ask it to run the adjacent `scripts/wb.py`. A fluent answer alone does not prove that the library ran.

### Install from a download

If you have no Git client, download [WordBricks-Marketplace-1.1.0.zip](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/download/wordbricks-plugin-v1.1.0/WordBricks-Marketplace-1.1.0.zip) and [SHA256SUMS](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/download/wordbricks-plugin-v1.1.0/SHA256SUMS) from the same release. Compare the archive's SHA-256 with its entry before extracting. Use `shasum -a 256 WordBricks-Marketplace-1.1.0.zip` on macOS, `sha256sum` on Linux or `Get-FileHash .\WordBricks-Marketplace-1.1.0.zip` in PowerShell. If the digest differs, stop.

Extract into a new folder. Keep the hidden `.agents` directory and `plugins` together. Replace the first install command with `codex plugin marketplace add "/absolute/path/to/extracted-folder"`. Keep this folder until you remove the marketplace.

The **WordBricks-Localization-1.1.0.zip** has `plugin.json` at its root. It is the portable package for compatible importers. The two ZIPs contain the same plugin.

## Try a real resource

Put [context_ru.arb](examples/context_ru.arb) in an empty project. Run a read-only check first.

In 1.1.0, add `--core` to `prepare` or to `preview --pending 20` to see offline meanings for missing labels. Compare the sense with the description for each key. The answer template stays empty until you make a choice.

> Use $wordbricks:wordbricks-localize and its wb.py preview to check context_ru.arb for English. Show the missing keys and hints. Keep files unchanged.

The example has five labels. One has a library match. Four need a decision. Two say “Замок” and mean different things. For a separate draft, try this follow-up.

> Run wb.py prepare, draft and verify for context_ru.arb. Save a new draft_en.arb. Use prepare --out - and draft --answers - so only the new resource is written. Use Lock on the door and Castle on the map. Keep the character's nickname, the {name} parameter and ARB notes. Report the verification result.

For a later update, provide the approved **previous source and translation** as a pair with `--reuse`. Use `--authored` only for choices that must stay fixed, even when the original changes. [Commands for all three steps](CONNECT.md#что-происходит-в-проекте) · [Run the helper directly](#прямой-запуск)

Check wording on screen. A dictionary match alone cannot choose a sense. Complex ICU expressions, markup, plural forms and unsupported resource formats need the project's own tools and human review. The draft is an ordinary resource. Your app can use it after the plugin is removed.

## Установка

**WordBricks Localization 1.1.0** — бесплатный плагин для Codex на компьютере. Внутри есть библиотека для восьми языков и помощник на Python 3.10+. Он работает с ARB, плоским JSON и словарём `UI_TEXT` из строковых литералов Python. Отдельно устанавливать SDK не требуется. Вызовы модели расходуют лимит вашего тарифа. [Проверка расхода](LOCALIZATION_PLAN.md#бета-030-на-проектах-по-180-строк) показала, что для коротких правок помогает повторное использование, но общий вход с кэшем может вырасти.

1. Выполните [две команды установки](#install) в профиле Codex, где хотите использовать плагин. Без Git можно распаковать [архив Marketplace](#install-from-a-download) и указать путь к папке с `.agents` и `plugins`.
2. Сохраните путь `installedPath` из ответа. Откройте новый чат в папке проекта. Выберите **WordBricks Localization** в списке навыков.
3. Для первого опыта положите [context_ru.arb](examples/context_ru.arb) в пустую папку. Попросите сначала показать покрытие.

> Используй $wordbricks:wordbricks-localize. Запусти wb.py preview для context_ru.arb на английский. Покажи пропуски с подсказками. Ничего не меняй.

Из пяти строк «Играть» берётся из библиотеки. Остаются два значения слова «Замок», имя и приветствие. Если в истории нет запуска `wb.py`, укажите точный путь к навыку из `installedPath`.

> Открой навык по точному пути `<installedPath>/skills/wordbricks-localize/SKILL.md`. Запусти его scripts/wb.py с prepare, draft и verify. Переведи context_ru.arb в новый draft_en.arb. На двери нужен Lock, на карте Castle. Сохрани прозвище, {name} и описания. Для работы без временного файла используй `prepare --out -` и `draft --answers -`. Покажи результат проверки.

Когда появится новая редакция, передайте предыдущий оригинал и утверждённый перевод вместе. Для `--authored` оставьте только фиксированные варианты автора. Они сохраняются даже после изменения оригинала. Проверьте перевод на экране, особенно имена, контекст и формы множественного числа. [Как обновлять перевод](CONNECT.md#что-происходит-в-проекте)

### Прямой запуск

Флаг `--core` показывает варианты для пропусков в `prepare` и `preview --pending 20`. У слова «замок» проверьте описание ключа. Для двери подходит `lock`, а для здания на карте — `castle`. Выбор сохраняется только после вашего решения. В подключённом проекте действует настройка «Слова из словаря».

Проверить библиотеку можно и без запроса к модели. В распакованном **Marketplace** откройте терминал в папке с `plugins`. В Windows замените `python3` на `py -3`.

```sh
python3 -I -B -S plugins/wordbricks/skills/wordbricks-localize/scripts/wb.py lookup ru "Замок" --to en
```

## Remove or change versions

Remove the plugin first. Remove its marketplace only if you no longer use it. To change a pinned Git version, repeat the install with the desired tag in a fresh session. Keep your project resources.

```sh
codex plugin remove wordbricks@wordbricks-local
codex plugin marketplace remove wordbricks-local
```

## Privacy

WordBricks Localization by MOMOH-vet reads the local resources you specify and its bundled tables. Preview, lookup and verification return results without writing project files. Preparation and drafting create new files at the paths you select. Keep review files private and remove them when finished. The helper has no telemetry, background service, volunteer collection or network calls. It sends no project data to the publisher. The publisher stores no session data from this helper.

Codex can read project content, send context and command output to the model, and edit files under your session's permissions. Installation from GitHub, Codex sessions and voluntary support requests use the respective providers' services. Keep secrets and private strings out of prompts and public reports. Use the direct offline command above if your data must stay on your machine.

**Конфиденциальность.** Помощник читает выбранные ресурсы и встроенные таблицы. Поиск, предварительная проверка и сверка не записывают файлы проекта. Подготовка и экспорт создают новые файлы по указанным путям. Храните черновики локально. В плагине нет телеметрии, фонового сбора или передачи данных издателю. Codex может отправлять модели содержимое проекта и результаты команд в рамках сеанса. Для полностью локальной проверки используйте [прямой запуск](#прямой-запуск). Обращения в GitHub Issues публичны.

## Support

[Report a problem / Сообщить об ошибке](https://github.com/MOMOH-vet/wordbricks-dictionary/issues) with the plugin version, OS, language pair and a minimal fictional example. Keep real projects, logs, account details and credentials private. [Security reports / Уязвимости](SECURITY.md#security-reports--сообщения-об-уязвимостях)

[MIT license for code](plugins/wordbricks/LICENSE) · [Dictionary credits, CC BY-SA 4.0 and source references](plugins/wordbricks/assets/NOTICES.md) · [Reproduce the build](CONNECT.md#сборка-и-проверка)
