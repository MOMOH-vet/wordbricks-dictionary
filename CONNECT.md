# One game, one connection

Choose the game folder in the desktop app, then the original and target languages. ARB is optional. Use **Переводы** to preview supported phrases. Or run the equivalent command from the SDK folder.

```sh
python project.py /path/to/game ru en fr
```

The SDK writes a small trusted `wordbricks.json` file to your game. Connect the game's shared UI text function once, then keep editing your original strings. A language change must refresh existing widgets. Select the translation **before** substituting placeholders. Never pass chat, player names, secrets or user-generated text. No project text is uploaded.

## Подключение с агентом

Выберите папку игры и языки в WordBricks. Скопируйте этот текст в чат агента, открытого в проекте игры.

```text
Подключи WordBricks к текущей игре. Найди созданный в проекте wordbricks.json, проверь формат wordbricks.phrases.v1. Исходный язык и список переводов возьми из него. Изучи существующую локализацию и единую точку вывода строк. Сохрани мои правки. Официальный SDK и инструкция находятся на https://github.com/MOMOH-vet/wordbricks-dictionary в CONNECT.md. Используй проверенный выпуск, совместимый с полем catalog. Проверь контрольную сумму архива из релиза. Для Unreal проверь также Source/WordBricksLanguages.h.
Подключи подходящий клиент один раз в коде игры. Сохрани существующие переводы с приоритетом, передавай в WordBricks исходную фразу до подстановки переменных, неизвестные фразы оставляй как есть. Добавь языки в существующие настройки, сохраняй выбор, обновляй уже открытый экран. Проверь смену языка, повторный запуск без сети, неизвестную фразу и новую знакомую строку без повторного экспорта. Не отправляй тексты игры, не включай фоновую помощь, не подключай платные сервисы и не публикуй сборки. Если движок использует другой язык программирования, реализуй тонкий клиент по описанному в CONNECT.md формату. Сообщи, что проверено на настоящем клиенте, а что осталось проверить.
```

## Runtime adapters

The SDK configures a game. It cannot intercept arbitrary text drawing. The following calls belong at your game's existing localization boundary. Run the network request outside the render loop. Keep the selected locale in the game's own preferences. On failure, display the original. The desktop tool is optional after setup.

### Unity and C#

Copy [WordBricks.cs](unity/WordBricks.cs) into the game. For Unity projects with Assets and ProjectSettings, the manifest is generated in `Assets/Resources`. In other C# hosts pass the file bytes directly. Unity 2020.2+ uses UnityWebRequest on the main thread. For a custom transport use the overload taking a fetch callback. For AOT builds preserve the serialized types. Check these paths in your target player.

```cs
var ui = new WordBricks.Languages(Resources.Load<TextAsset>("wordbricks").bytes,
    Path.Combine(Application.persistentDataPath, "WordBricks"));
// Menu options are ui.Source and ui.Locales.
await ui.Select("en");
playButton.text = ui.Text("Играть");
```

### Flutter and Dart

Copy [wordbricks.dart](dart/wordbricks.dart) into lib. Include wordbricks.json as a Flutter asset and add the crypto package. On desktop and mobile use a private cache directory. For web use the browser adapter.

```dart
final ui = WordBricks(await rootBundle.loadString('wordbricks.json'), cacheDirectory);
await ui.select('en');
// ui.locales includes the source. Trigger a rebuild when selection completes.
final title = ui.text('Новая игра');
```

### Python

Copy [wordbricks_game.py](python/wordbricks_game.py) beside your application. Use a worker for blocking downloads.

```python
from wordbricks_game import Languages
ui = Languages("wordbricks.json", ".language-cache")
ui.select("en")
print(ui.text("Играть"))
```

### Web and JavaScript

Serve [wordbricks.mjs](web/wordbricks.mjs) and the config from your own HTTPS origin. Allow HTTPS connections to raw.githubusercontent.com or supply a transport for the verified pack bytes. Render plain text.

```js
import {WordBricks} from './wordbricks.mjs';
const ui = new WordBricks(await (await fetch('./wordbricks.json')).json());
await ui.select('fr');
playButton.textContent = ui.text('Играть');
```

### Unreal Engine and C++17

A folder with a .uproject file gets `Source/WordBricksLanguages.h` and `Content/WordBricks/wordbricks.json`. For another C++ game add `--cpp` to the setup command. Include the generated header from the game's C++ module. It embeds the selected languages offline. Only the header is needed at runtime. Regenerate it when changing the enabled locales or catalog. The standalone C++ test covers UTF-8. A packaged Unreal game and Blueprint integration require engine testing.

```cpp
#include "WordBricksLanguages.h"
WordBricks::Languages ui;
ui.Select("en");
auto value = ui.Text("Играть"); // UTF-8 std::string_view
```

When passing an FString, keep its UTF-8 conversion alive until the result is copied. On an unknown phrase the view references the original. In Blueprint-only projects expose the calls through a game module.

## Contract for other languages

1. Read the bundled manifest, require format `wordbricks.phrases.v1` and revision `v1`. List source and only the configured language codes. Index originals by exact UTF-8 value, keeping the corresponding string ID.
2. On selection, clear the old translations. For the source language return immediately. For other languages verify the locale is listed, matches two or three lowercase ASCII letters, and catalog is 40 lowercase hexadecimal characters.
3. Load only `https://raw.githubusercontent.com/MOMOH-vet/wordbricks-dictionary/{catalog}/catalog/v1/{locale}.json`. Omit credentials and project identifiers. Limit time and size to 12 seconds and 4 MiB. Reject redirects. Verify SHA-256 over raw bytes against the bundled language hash before parsing or reusing any cache. Cache by hash. Network providers can observe ordinary request metadata including IP address and locale.
4. Require matching revision and locale. Match the original phrase's ID to items[].id and display its value. Discard stale responses after selection changes. Never execute translations. Keep unknown, altered and unsupported ICU messages in the original. There is no arbitrary sentence translation or live modification of an installed game's source. A new catalog requires a trusted manifest update.

## Optional dictionary for word games

The dictionary field describes the public basic ZIP independently of UI translation. A host in any language can fetch it once. Validate the pinned SHA-256 before reading the named members, limit the download to 32 MiB, and avoid unpacking untrusted paths. Validate dataset.json version, counts and languages. Stream pairs.jsonl or read pairs.csv. Use conceptId to distinguish senses and sourceLanguage, targetLanguage, word, translation and generationClass to pick words. Keep licenses.json and license-references when sharing the data. See [licenses](README.md#licenses). Menu-only clients never need this download. No contribution code belongs in a game.
