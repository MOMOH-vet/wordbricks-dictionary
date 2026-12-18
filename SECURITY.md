# WordBricks SDK 0.23.0 / Ветка (Vetka)

## До первого запуска

[Релиз v0.23.0](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v0.23.0) — единственная версия для этой инструкции. До публикации и успешных проверок ниже рассматривайте файлы как кандидаты. Не запускайте их, в том числе `doctor`, на основании одного хеша или этой инструкции. Исходники можно читать без установки. Права администратора, отключение защиты системы и ввод платёжных данных не требуются. Для работы используйте отдельный компьютер без доступа к закрытым данным.

1. В списке **Assets** найдите нужный ZIP или HTML и файлы `WordBricks-release.txt`, `WordBricks-release.sig` и `SHA256SUMS`. Не используйте автоматически созданные GitHub архивы **Source code**. Не открывайте скачанный HTML до проверки.
2. Проверьте подпись Ветки по инструкции ниже. Сверьте версию `0.23.0` и полные 40 знаков `commit` с тегом. Каждая строка `source`, `windows` и `checksums` задаёт SHA-256 соответствующего ZIP или файла `SHA256SUMS`. Только после проверки последнего сравнивайте по нему остальные файлы.
3. Проверьте закреплённый выпуск GitHub и происхождение выбранного файла. Если отсутствует подпись, издатель неизвестен, проверка недоступна или данные расходятся, остановитесь. Не запускайте дополнительный «проверяющий» из этого же архива.

### Подпись Ветки

Для первой проверки нужен заранее доверенный открытый ключ. Его [копия](tools/publisher.pem) соответствует ключу обновлений прежних версий SDK. Отпечаток SHA-256 ключа в DER SubjectPublicKeyInfo равен
`6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db`.
Сверьте его по ранее сохранённой доверенной копии или с разработчиком через независимый канал. Архив и ключ, полученные из одного нового источника, сами по себе доверия не устанавливают.

В примере используются уже установленные OpenSSL и shasum. Для macOS и Linux замените имя ZIP на `WordBricks-0.23.0.zip`. Первая команда сохраняет только открытый ключ.

```sh
openssl pkey -pubin -in publisher.pem -outform DER -out publisher.der
shasum -a 256 publisher.der
openssl dgst -sha256 -verify publisher.pem -signature WordBricks-release.sig WordBricks-release.txt
shasum -a 256 SHA256SUMS WordBricks-Windows-x64.zip
```

Проверка подписи должна вернуть `Verified OK`. На Windows с PowerShell 7.2+ те же действия для ZIP можно выполнить без Python. Используйте только доверенный открытый ключ и отдельный каталог для проверок.

```powershell
$ErrorActionPreference = 'Stop'
$rsa = [System.Security.Cryptography.RSA]::Create()
$pem = (Get-Content -LiteralPath publisher.pem) -notmatch '^-----'
$der = [Convert]::FromBase64String(($pem -join ''))
$key = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($der))
if ($key -ne '6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db') { throw 'Unknown key' }
$params = [Security.Cryptography.RSAParameters]::new()
$params.Modulus = [byte[]]$der[33..416]
$params.Exponent = [byte[]](1,0,1)
$rsa.ImportParameters($params)
$body = [IO.File]::ReadAllBytes((Resolve-Path WordBricks-release.txt).Path)
$sig = [IO.File]::ReadAllBytes((Resolve-Path WordBricks-release.sig).Path)
if (!$rsa.VerifyData($body,$sig,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)) { throw 'Bad signature' }
$text = [Text.Encoding]::ASCII.GetString($body)
$zip = (Get-FileHash -LiteralPath WordBricks-Windows-x64.zip).Hash
$sums = (Get-FileHash -LiteralPath SHA256SUMS).Hash
$lines = $text.Split([char]10)
if ('sdk 0.23.0' -notin $lines -or "windows $zip" -notin $lines -or "checksums $sums" -notin $lines) { throw 'Wrong files' }
$text
$rsa.Dispose()
```

### Происхождение файлов

Для независимой проверки в [GitHub CLI](https://cli.github.com/manual/gh_release_verify-asset) используйте адрес репозитория целиком. В последней команде замените `COMMIT` полным идентификатором из проверенного файла. Укажите одно и то же локальное имя в обеих проверках файла.

```sh
gh release verify v0.23.0 -R MOMOH-vet/wordbricks-dictionary
gh release verify-asset v0.23.0 WordBricks-Windows-x64.zip -R MOMOH-vet/wordbricks-dictionary
gh attestation verify WordBricks-Windows-x64.zip --repo MOMOH-vet/wordbricks-dictionary --signer-workflow MOMOH-vet/wordbricks-dictionary/.github/workflows/windows-setup.yml --source-digest COMMIT --source-ref refs/heads/main --deny-self-hosted-runners
```

[Подтверждение сборки](https://cli.github.com/manual/gh_attestation_verify) предназначено для двух ZIP SDK, `WordBricks-Local-0.23.0.zip` и двух HTML. Локально подписанные WBU, контрольные суммы и подтверждение издателя проверяйте по подписи Ветки и закреплённому выпуску. Подпись подтверждает происхождение байтов. Она не устанавливает отсутствие ошибок, не заменяет Windows Authenticode и не гарантирует одобрение SmartScreen. В 0.23.0 отдельный установщик EXE не распространяется.

## Что меняется на устройстве

- На первом полном запуске `launch.py`, `install.py` или `wordbricks.py` сначала загружаются интерпретатор, стандартная библиотека и `first_run.py`. При отказе они завершаются с кодом 3 до импорта модулей приложения. Согласие записывает хеш предупреждения в `notice-0.23.0` в профиле WordBricks. Запуск других скриптов, импорт библиотек и загрузчики прежних версий такой проверки не гарантируют.
- На Windows профиль находится в `%LOCALAPPDATA%\WordBricks`, на macOS и Linux в `~/.wordbricks`. Установщик заменяет только управляемый каталог `SDK` и проверяет его файлы, версию и загруженную DLL Python. Используйте чистую распаковку. Каталог `.work` содержит локальные настройки, пути, рабочие материалы и отложенные ответы. Не прикладывайте его к обращению.
- `WordBricks-desktop.wbu` обновляет приложение. Базовый загрузчик и Python остаются прежними. Узнать версию Python можно в **Обновить**. Для смены среды нужна полная проверенная установка. В клиентской поставке Windows 0.23.0 используется CPython 3.14.11 без SQLite и LZMA. По сетевым ответам SDK дополнительно проверяет размер и согласованность заголовков. Это ограничение приложения, оно не обновляет сторонний Python.
- Перед удалением SDK остановите помощь через **Выключить**, проверьте автозапуск и **Данные помощи**, затем нажмите **Выйти**. Сохраните важные переводы и квитанции. Удаление приложения не отзывает уже переданные ответы. [Сроки, доступ и удаление](WEEKLY.md#хранение-и-удаление).
- Для работы с меню и репликами не требуются автозапуск, участие в сборе и доступ к ИИ. Изучите [сетевые обращения и согласия](README.md#фоновый-режим--menu-bar-and-tray) до включения. Вопросы о данных можно направить в [поддержку Ветки](https://wordbricks.vet-ka.uz/support).

## Before running any code

Use a separate device without sensitive access. Choose only the named assets from v0.23.0. Obtain the public key fingerprint independently. Verify the detached RSA signature and compare the signed SDK version, commit, ZIP and checksum list hashes. Check the immutable GitHub release, its asset and the exact build workflow as shown above. Stop on any missing, unavailable or mismatching evidence, including before running `doctor`. Never bypass OS protection. The signed desktop update keeps the existing runtime and bootstrap. Install a verified full archive to replace them. Participation is optional. Confirm the CLI billing account yourself before allowing any paid checks.

## Security reports / Сообщения об уязвимостях

[Report a vulnerability privately](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories/new). Sign in to GitHub and submit the form to the WordBricks maintainers. You can also open [Security → Advisories](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories) and select **Report a vulnerability**.

Include the affected SDK version, OS, impact and a minimal example using invented data. Keep reports out of public issues, branches and pull requests. Do not include access tokens, private project files, participant identifiers or raw logs.

[Сообщить об уязвимости приватно](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories/new). Войдите в GitHub и отправьте форму разработчикам WordBricks. Её также можно открыть в разделе [Security → Advisories](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories) кнопкой **Report a vulnerability**.

Укажите версию SDK, ОС, возможные последствия и минимальный пример на вымышленных данных. Не публикуйте подробности в открытых ветках, обсуждениях и PR. Не прикладывайте токены, личные файлы, идентификаторы участников или полные журналы.
