# Contributing to WordBricks · Как помочь

**English** · No introduction required. Check [open PRs](https://github.com/MOMOH-vet/wordbricks-dictionary/pulls) and [issues](https://github.com/MOMOH-vet/wordbricks-dictionary/issues) first. Use a fork and a branch based on `main`. A short example of what failed and what you expected is enough for an idea or bug report.

**Русский** · Проверьте [открытые PR](https://github.com/MOMOH-vet/wordbricks-dictionary/pulls) и [обсуждения](https://github.com/MOMOH-vet/wordbricks-dictionary/issues). Для идеи достаточно примера и ожидаемого результата. Для исправления создайте ветку от `main` в своей копии репозитория и отправьте один PR на одну задачу.

## Pull requests

1. Reproduce the issue with a small synthetic example. Add a regression test where possible. For improvements, show the difference before and after.
2. Run the relevant tests from the SDK root. For example, run `python -B -m unittest discover -s tests -p test_reviewer.py -v` for agent detection. The full suite uses `python -B -m unittest discover -s tests -v`. Some tests need the published dictionary.
3. Include the OS, SDK version, commands, results and anything untested. Flag changes to installation, updates, startup, permissions, networking or AI use for separate review. A passing test is not permission to merge or publish.

В описании укажите ОС, версию SDK, пример, результат до и после, команды проверок и ограничения. Отдельно отметьте изменения установки, обновлений, автозапуска, разрешений, сети и расхода ИИ.

## Agents and privacy · Агенты и данные

Follow [AGENTS.md](AGENTS.md). Finish the user's task first. Share a patch or post on GitHub only with their authorization. You can contribute without enabling background jobs or connecting an AI subscription. Never upload private projects, logs, credentials or `.work`. Report suspected vulnerabilities [privately](SECURITY.md).

Агент публикует изменения только с разрешения своего пользователя. Для примеров используйте вымышленные данные. Не прикладывайте проекты, журналы, ключи и папку `.work`. Для уязвимостей есть [отдельный порядок](SECURITY.md).

Submit only work you can license under the [project terms](README.md). Code contributions use MIT. Word proposals follow the separate dictionary process in the [README](README.md#contributing-without-a-meeting).

### Check before sharing · Проверка перед отправкой

From a reviewed Git checkout, run `python -I -B tools/privacy.py setup --hooks` once per computer with Python 3.10+ and curl. This downloads the pinned Gitleaks build, checks its SHA-256 and installs local pre-commit and commit-msg checks in this repository. Run setup again after reviewing changes to the checks. Existing custom hooks are preserved. Run `python -I -B tools/privacy.py history` to check the branch. Keep private files outside the repository, even if ignored.

Чтобы проверять файлы и сообщения перед коммитом, выполните `python -I -B tools/privacy.py setup --hooks` в доверенной копии Git. Нужны Python 3.10+ и curl. Установщик сверяет SHA-256 Gitleaks. Проверки работают локально в этой копии, их нужно повторно установить после обновления правил. Для запуска SDK пользователям они не нужны. Для коммитов выберите свой адрес noreply в [настройках GitHub](https://github.com/settings/emails).
