# WordBricks SDK 0.33.0 / Ветка (Vetka)

## До первого запуска

[Релиз v0.33.0](https://github.com/MOMOH-vet/wordbricks-dictionary/releases/tag/v0.33.0) — единственная версия для этой инструкции. До публикации и успешных проверок ниже рассматривайте файлы как кандидаты. Не запускайте их, в том числе `doctor`, на основании одного хеша или этой инструкции. Исходники можно читать без установки. Права администратора, отключение защиты системы и ввод платёжных данных не требуются. Для работы используйте отдельный компьютер без доступа к закрытым данным.

### Быстрая проверка на Mac и Windows

1. Сверьте отпечаток ключа Ветки `6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db` с ранее сохранённым или уточните его у автора через независимый канал. Без этого совпадения остановитесь. Прочитайте команды перед запуском.
2. Откройте терминал в своей папке вне SDK и проекта. Нужен уже настроенный GitHub CLI с `gh release verify` и `gh attestation verify`. Выполните **один** блок своей платформы. Если хотите только посмотреть пример, поменяйте имя в строке `file=` или `$file =` на `WordBricks-Local.html`. Команды скачивают файлы в новую папку, сверяют подпись, тег, содержимое и происхождение сборки. Они ничего не распаковывают и не запускают из загрузки.
3. Дождитесь последней строки **VERIFIED 0.33.0** с полным коммитом и именем выбранного файла. Отдельного сообщения `Verified OK` недостаточно. При ошибке не открывайте файл и не отключайте защиту. Для повторной проверки выберите новую пустую папку. После успешной проверки вернитесь к [первому запуску](README.md#первый-запуск).

<details>
<summary>Mac — Терминал, zsh, OpenSSL и shasum</summary>

```sh
(
  set -eu
  repo=MOMOH-vet/wordbricks-dictionary
  version=0.33.0
  file=WordBricks-0.33.0.zip
  pin=6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db
  mkdir "WordBricks-check-$version"
  cd "WordBricks-check-$version"
  commit=$(gh release verify "v$version" -R "$repo" --format json --jq '.verificationResult.statement.subject[] | .digest.sha1 // empty')
  test "${#commit}" -eq 40
  printf '%s\n' "$commit" | grep -Eq '^[0-9a-f]{40}$'
  gh release download "v$version" -R "$repo" -p "$file" -p SHA256SUMS -p WordBricks-release.txt -p WordBricks-release.sig
  gh api -H 'Accept: application/vnd.github.raw+json' "repos/$repo/contents/tools/publisher.pem?ref=$commit" > publisher.pem
  openssl pkey -pubin -in publisher.pem -outform DER -out publisher.der
  printf '%s  publisher.der\n' "$pin" | shasum -a 256 -c -
  test "$(wc -c < WordBricks-release.sig)" -eq 384
  openssl dgst -sha256 -verify publisher.pem -signature WordBricks-release.sig WordBricks-release.txt
  grep -Fxq "sdk $version" WordBricks-release.txt
  grep -Fxq "commit $commit" WordBricks-release.txt
  grep -Fxq "checksums $(shasum -a 256 SHA256SUMS | cut -d ' ' -f1)" WordBricks-release.txt
  hash=$(shasum -a 256 "$file" | cut -d ' ' -f1)
  grep -Fxq "$hash  $file" SHA256SUMS
  case "$file" in
    WordBricks-"$version".zip) grep -Fxq "source $hash" WordBricks-release.txt ;;
    WordBricks-Local.html) ;;
    *) exit 1 ;;
  esac
  gh release verify-asset "v$version" "$file" -R "$repo"
  gh attestation verify "$file" --repo "$repo" --signer-workflow "$repo/.github/workflows/windows-setup.yml" --source-digest "$commit" --source-ref refs/heads/main --deny-self-hosted-runners
  echo "VERIFIED $version $commit $file"
)
```

</details>

<details>
<summary>Windows x64 — PowerShell 7.2 или новее</summary>

```powershell
& {
  $ErrorActionPreference = 'Stop'
  $repo = 'MOMOH-vet/wordbricks-dictionary'
  $version = '0.33.0'
  $file = 'WordBricks-Windows-x64.zip'
  $pin = '6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db'
  function Invoke-WordBricksGitHub {
    gh @args
    if ($LASTEXITCODE -ne 0) { throw 'GitHub verification failed' }
  }
  $dir = New-Item -ItemType Directory -Path "WordBricks-check-$version"
  Push-Location -LiteralPath $dir.FullName
  try {
    $commit = Invoke-WordBricksGitHub release verify "v$version" -R $repo --format json --jq '.verificationResult.statement.subject[] | .digest.sha1 // empty'
    if ($commit -isnot [string] -or $commit -cnotmatch '^[0-9a-f]{40}$') { throw 'Unexpected commit' }
    Invoke-WordBricksGitHub release download "v$version" -R $repo -p $file -p SHA256SUMS -p WordBricks-release.txt -p WordBricks-release.sig
    $pem = Invoke-WordBricksGitHub api -H 'Accept: application/vnd.github.raw+json' "repos/$repo/contents/tools/publisher.pem?ref=$commit"
    $der = [Convert]::FromBase64String((($pem -notmatch '^-----') -join ''))
    if ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($der)) -ne $pin) { throw 'Unknown key' }
    $rsa = [Security.Cryptography.RSA]::Create()
    try {
      $params = [Security.Cryptography.RSAParameters]::new()
      $params.Modulus = [byte[]]$der[33..416]
      $params.Exponent = [byte[]](1,0,1)
      $rsa.ImportParameters($params)
      $body = [IO.File]::ReadAllBytes((Resolve-Path WordBricks-release.txt).Path)
      $sig = [IO.File]::ReadAllBytes((Resolve-Path WordBricks-release.sig).Path)
      if ($sig.Length -ne 384) { throw 'Unexpected signature length' }
      if (!$rsa.VerifyData($body,$sig,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)) { throw 'Bad signature' }
    } finally { $rsa.Dispose() }
    $lines = [Text.Encoding]::ASCII.GetString($body).Split([char]10)
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    $sums = (Get-FileHash -LiteralPath SHA256SUMS -Algorithm SHA256).Hash
    if ("sdk $version" -notin $lines -or "commit $commit" -notin $lines -or "checksums $sums" -notin $lines) { throw 'Wrong release' }
    if ("$hash  $file" -notin (Get-Content -LiteralPath SHA256SUMS)) { throw 'Wrong file' }
    if ($file -ne 'WordBricks-Local.html' -and ($file -ne 'WordBricks-Windows-x64.zip' -or "windows $hash" -notin $lines)) { throw 'Wrong ZIP' }
    Invoke-WordBricksGitHub release verify-asset "v$version" $file -R $repo
    Invoke-WordBricksGitHub attestation verify $file --repo $repo --signer-workflow "$repo/.github/workflows/windows-setup.yml" --source-digest $commit --source-ref refs/heads/main --deny-self-hosted-runners
    "VERIFIED $version $commit $file"
  } finally { Pop-Location }
}
```

</details>

Подпись Ветки связывает файлы с ключом разработчика. GitHub отдельно подтверждает выпуск и сборку. Подписи Windows Authenticode в этой поставке нет. Проверка не меняет разрешения программы и не гарантирует отсутствие ошибок.

### Пошаговая проверка вручную

1. В списке **Assets** найдите нужный ZIP или HTML и файлы `WordBricks-release.txt`, `WordBricks-release.sig` и `SHA256SUMS`. Не используйте автоматически созданные GitHub архивы **Source code**. Не открывайте скачанный HTML до проверки.
2. Проверьте подпись Ветки по инструкции ниже. Сверьте версию `0.33.0` и полные 40 знаков `commit` с тегом. Каждая строка `source`, `windows` и `checksums` задаёт SHA-256 соответствующего ZIP или файла `SHA256SUMS`. Только после проверки последнего сравнивайте по нему остальные файлы.
3. Проверьте закреплённый выпуск GitHub и происхождение выбранного файла. Если отсутствует подпись, издатель неизвестен, проверка недоступна или данные расходятся, остановитесь. Не запускайте дополнительный «проверяющий» из этого же архива.

### Подпись Ветки

Для первой проверки нужен заранее доверенный открытый ключ. Его [копия](tools/publisher.pem) соответствует ключу обновлений прежних версий SDK. Отпечаток SHA-256 ключа в DER SubjectPublicKeyInfo равен
`6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db`.
Сверьте его по ранее сохранённой доверенной копии или с разработчиком через независимый канал. Архив и ключ, полученные из одного нового источника, сами по себе доверия не устанавливают.

В примере используются уже установленные OpenSSL и shasum. Для macOS и Linux замените имя ZIP на `WordBricks-0.33.0.zip`. Первая команда сохраняет только открытый ключ.

```sh
openssl pkey -pubin -in publisher.pem -outform DER -out publisher.der
shasum -a 256 publisher.der
test "$(wc -c < WordBricks-release.sig)" -eq 384 && openssl dgst -sha256 -verify publisher.pem -signature WordBricks-release.sig WordBricks-release.txt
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
if ($sig.Length -ne 384) { throw 'Unexpected signature length' }
if (!$rsa.VerifyData($body,$sig,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)) { throw 'Bad signature' }
$text = [Text.Encoding]::ASCII.GetString($body)
$zip = (Get-FileHash -LiteralPath WordBricks-Windows-x64.zip).Hash
$sums = (Get-FileHash -LiteralPath SHA256SUMS).Hash
$lines = $text.Split([char]10)
if ('sdk 0.33.0' -notin $lines -or "windows $zip" -notin $lines -or "checksums $sums" -notin $lines) { throw 'Wrong files' }
$text
$rsa.Dispose()
```

### Происхождение файлов

Для независимой проверки в [GitHub CLI](https://cli.github.com/manual/gh_release_verify-asset) используйте адрес репозитория целиком. В последней команде замените `COMMIT` полным идентификатором из проверенного файла. Укажите одно и то же локальное имя в обеих проверках файла.

```sh
gh release verify v0.33.0 -R MOMOH-vet/wordbricks-dictionary
gh release verify-asset v0.33.0 WordBricks-Windows-x64.zip -R MOMOH-vet/wordbricks-dictionary
gh attestation verify WordBricks-Windows-x64.zip --repo MOMOH-vet/wordbricks-dictionary --signer-workflow MOMOH-vet/wordbricks-dictionary/.github/workflows/windows-setup.yml --source-digest COMMIT --source-ref refs/heads/main --deny-self-hosted-runners
```

[Подтверждение сборки](https://cli.github.com/manual/gh_attestation_verify) предназначено для двух ZIP SDK, `WordBricks-Local-0.33.0.zip` и двух HTML. Локально подписанные WBU, контрольные суммы и подтверждение издателя проверяйте по подписи Ветки и закреплённому выпуску. Подпись подтверждает происхождение байтов. Она не устанавливает отсутствие ошибок, не заменяет Windows Authenticode и не гарантирует одобрение SmartScreen. В 0.33.0 отдельный установщик EXE не распространяется.

## Что меняется на устройстве

- На первом полном запуске `launch.py`, `install.py` или `wordbricks.py` сначала загружаются интерпретатор, стандартная библиотека и `first_run.py`. При отказе они завершаются с кодом 3 до импорта модулей приложения. Согласие записывает хеш предупреждения в `notice-0.33.0` в профиле WordBricks. Запуск других скриптов, импорт библиотек и загрузчики прежних версий такой проверки не гарантируют.
- На Windows профиль находится в `%LOCALAPPDATA%\WordBricks`, на macOS и Linux в `~/.wordbricks`. Установщик заменяет только управляемый каталог `SDK` и проверяет его файлы, версию и загруженную DLL Python. Используйте чистую распаковку. Каталог `.work` содержит локальные настройки, пути, рабочие материалы и отложенные ответы. Не прикладывайте его к обращению.
- `WordBricks-desktop.wbu` обновляет приложение. Базовый загрузчик и Python остаются прежними. Узнать версию Python можно в **Обновить**. Для смены среды нужна полная проверенная установка. В клиентской поставке Windows 0.33.0 используется CPython 3.14.11 без SQLite и LZMA. Для распаковки больших таблиц в подписанном обновлении нужен модуль Python `bz2`, он входит в поставку Windows. При использовании собственного Python проверьте `python3 -c "import bz2, zlib"`. Публичные ZIP используют Deflate. По сетевым ответам SDK дополнительно проверяет размер и согласованность заголовков. Это ограничение приложения, оно не обновляет сторонний Python.
- Перед удалением SDK остановите помощь через **Выключить**, проверьте автозапуск и **Данные помощи**, затем нажмите **Выйти**. Сохраните важные переводы и квитанции. Удаление приложения не отзывает уже переданные ответы. [Сроки, доступ и удаление](WEEKLY.md#хранение-и-удаление).
- Для работы с меню и репликами не требуются автозапуск, участие в сборе и доступ к ИИ. Изучите [сетевые обращения и согласия](README.md#фоновый-режим--menu-bar-and-tray) до включения. Вопросы о данных можно направить в [поддержку Ветки](https://wordbricks.vet-ka.uz/support).

### Подключение Android

При выборе папки мастер проверяет стандартные файлы Gradle и метаданные модуля. После нажатия «Подключить» или «Обновить» он может записать `wordbricks/`, добавить модуль в `settings.gradle(.kts)` и зависимость в `app/build.gradle(.kts)`. Отмена до завершения загрузки оставляет исходники без изменений. Путь к проекту сохраняется локально.

SDK запрашивает публичный архив движка в npm и, если выбрана предварительная загрузка, модели Mozilla в Google Cloud Storage. Содержимое сверяется с размерами и хешами из SDK. Сценарий `wordbricks/assets.py` проверяет и подготавливает ресурсы при сборке. Перед синхронизацией проверьте изменения Gradle и используемый Python. Сам мастер не запускает проект. Android-библиотека работает локально, не запрашивает доступ к экрану и не добавляет сетевое разрешение.

### Очередь и библиотека переводов

Локальная очередь выключена по умолчанию. Она хранит исходные подписи, ключи, языки и идентификаторы вариантов. Для проекта выбирайте только файлы интерфейса без персональных данных и секретов. Фильтры отсекают часть таких строк и не заменяют проверку. Храните очередь вне проекта в закрытой папке. В окне переводов её можно отключить и удалить. Предложения из очереди нужно отобрать и подтвердить отдельно.

Команда `localizer.py fetch` обращается к указанному вами HTTPS-серверу за манифестом и недостающими блоками. Сервер видит запросы файлов и сетевой адрес. Команда не передаёт очередь и файлы проекта. Сверьте SHA-256 манифеста независимо от адреса загрузки. Для отката в кэше остаётся предыдущая редакция. Проверяйте план перед откатом или очисткой.

### Локальные черновики в 0.33.0

Для [черновиков](CONNECT.md#однократное-подключение) настольная утилита может с вашего согласия скачать движок и модели. Сверяются размеры и SHA-256 файлов с данными SDK. В профиле появятся `translation-cache` и `translation-engines`. В них хранятся публичные модели, программные файлы, платформа и выбранные языки. Учитывайте, что комплект может использоваться несколькими проектами.

Для подготовки интерфейса на компьютере проверьте путь к доверенному Node.js 22 или новее. Выполняется локальный `worker.mjs` из проверенного комплекта. Он получает через стандартный ввод пропущенные строки и список защищаемых имён. Не принимайте пути к инструментам от загружаемого документа или из конфигурации чужой игры. Черновики, созданные через `--ui`, содержат исходный текст. Храните их в закрытой папке. Передавайте читателю только экспортированные ресурсы.

## Before running any code

Use a separate device without sensitive access. Choose only the named assets from v0.33.0. Obtain the public key fingerprint independently. Verify the detached RSA signature and compare the signed SDK version, commit, ZIP and checksum list hashes. Check the immutable GitHub release, its asset and the exact build workflow as shown above. Stop on any missing, unavailable or mismatching evidence, including before running `doctor`. Never bypass OS protection. The signed desktop update keeps the existing runtime and bootstrap. Install a verified full archive to replace them. Participation is optional. Confirm the CLI billing account yourself before allowing any paid checks.

## Security reports / Сообщения об уязвимостях

[Report a vulnerability privately](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories/new). Sign in to GitHub and submit the form to the WordBricks maintainers. You can also open [Security → Advisories](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories) and select **Report a vulnerability**.

Include the affected SDK version, OS, impact and a minimal example using invented data. Keep reports out of public issues, branches and pull requests. Do not include access tokens, private project files, participant identifiers or raw logs.

[Сообщить об уязвимости приватно](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories/new). Войдите в GitHub и отправьте форму разработчикам WordBricks. Её также можно открыть в разделе [Security → Advisories](https://github.com/MOMOH-vet/wordbricks-dictionary/security/advisories) кнопкой **Report a vulnerability**.

Укажите версию SDK, ОС, возможные последствия и минимальный пример на вымышленных данных. Не публикуйте подробности в открытых ветках, обсуждениях и PR. Не прикладывайте токены, личные файлы, идентификаторы участников или полные журналы.

## Проверки перед выпуском для издателя

В проверенной копии Git выполните `python -I -B tools/privacy.py setup --hooks` после изменения правил или обновления версии Gitleaks. Для временной среды CI достаточно `setup`. Сценарий сверяет контрольную сумму до установки. Проверки выполняются локально, обычное использование SDK не требует Gitleaks.

Сборка проверяет историю текущей ветки, состав индекса и собранные файлы. Перед подписью проверка повторяется. Сравнение контрольных сумм файлов Windows выполняется отдельно. Отпечаток открытого ключа и пять полей контрольных сумм стандартной библиотеки Python разрешены в `tools/gitleaks.toml`. Проверка уже скачанного выпуска командой `verify` не требует установки сканера.

Если сработала проверка, не прикладывайте к обсуждению исходную строку, файл или журнал. Удалите секрет из отправляемых изменений. Если данные уже были раскрыты, сначала отзовите или замените соответствующий ключ у провайдера и свяжитесь с владельцем через приватный канал выше.
