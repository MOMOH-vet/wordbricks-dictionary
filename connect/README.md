# WordBricks Connect

Use local packages from a reviewed checkout. No API key, desktop process or contributor account is required.

- Web — install the local path to `connect/web` with npm. Import `draft`, `read` and `phrase` from `@wordbricks/connect`. For a browser translator use `localTranslator` from `@wordbricks/connect/local`. Check device and language support at runtime.
- Flutter — add `wordbricks_connect` as a path dependency pointing to `connect/flutter`. Import `package:wordbricks_connect/wordbricks_connect.dart`.
- Unity — select Add package from disk in Package Manager and choose `connect/unity/package.json`. Deserialize a Pack using JsonUtility. The namespace is WordBricksConnect.
- [Native Android](#native-android) — generate a local Kotlin module for an Android application.

## Native Android

In the desktop SDK, open **Localization → Choose project** and select the Android Studio
root with a settings script and an `app` module. The wizard understands standard
Kotlin DSL and Groovy layouts. Select the translation directions, review the model
size and file paths, and click **Connect**. Check the changes before syncing Gradle.
**Project code** gives you a Kotlin example with your language pair.

~~~kotlin
import uz.vetka.wordbricks.connect.WordBricksTranslator

val translator = WordBricksTranslator(context)
// In a coroutine
val label = translator.translate("Claim all", "en", "ru", interfaceText = true)
// On the main thread when the session ends
translator.close()
~~~

Keep one instance for the session. The translator uses local catalog entries before
the selected models and returns the input when no translation is available.
Use **Configure → Update** to refresh an unmodified module. **Unlink** only removes
the desktop reference. For a nonstandard project use this command in a full SDK
checkout with a new module path under an existing project directory.

~~~sh
python3.12 -B android_connect.py /path/to/app/wordbricks --models enru deen fren
python3.12 -B android_connect.py /path/to/app/wordbricks --check --offline
~~~

Include `":wordbricks"` in Gradle settings and add `implementation(project(":wordbricks"))`
to the host. The root build must supply Android library and Kotlin Android plugins.
Use JDK 21, compile SDK 36, min SDK 26 or higher and Python 3 on the build machine.
Set the Gradle property `wordbricks.python` for a specific interpreter. On Windows the
default is the managed SDK runtime if installed, otherwise `python`. Other platforms
use `python3`. Tested with AGP 8.11.1, Kotlin 2.2.20 and Gradle 8.14.5.
The build verifies and packages the selected model assets. A fully cached build
can run with Gradle `--offline`. The phone needs no network for translation.

Import `WordBricksCatalog` and `WordBricksOffline` from `uz.vetka.wordbricks.connect`.
Open `WordBricksCatalog.open(context.assets)` off the main thread. Try
`catalog.lookup(text, "en", "ru")` first. For misses, keep one
`WordBricksOffline(context)` per session and call the suspending
`engine.translate(listOf(text), "en", "ru", interfaceText = true)`.
Omit `interfaceText` for ordinary prose. Keep the original on a null result.
The offline worker requires a working Android System WebView. It keeps at most
two model pairs loaded. Call the suspending `engine.unload()` during inactivity
to free model memory. The next request reloads its route. Close the engine
on the main thread at the end of the session. The host owns text extraction,
consent and display. Set `gameContext = true` or `businessCards = true` in
`catalog.lookup` for contextual labels. `engine.translate` processes a batch of up to
32 strings with a combined limit of 8,192 UTF-16 code units.

Keep the generated module, lock file and notices together. Update from a
reviewed SDK checkout with `android_connect.py /path/to/app/wordbricks --update`
and review the diff before rebuilding. The command retains the selected model
set unless `--models` is supplied and rejects local edits to managed files.
Model pairs through English need both legs. New SDK content reaches installed
apps in a new build.

## Interface and text coverage in the development version

For the app language picker, use the [compiled project languages](../CONNECT.md#поставка-интерфейса-и-повторное-использование). The Web and Flutter `languagesFor` UI query lists stable catalog pairs before project coverage checks. The full registry remains available to editors and to readers opening existing approved editions. The presence of a text pair does not imply a model on the device.

The Web and Flutter exact-match lookup also handles several known sentences in one span, up to 16 sentences and 1,024 UTF-16 units. It preserves separators and emoji. An unknown sentence prevents a partial dictionary translation. An optional local model can still provide a draft if the host configured one. Always retain the original and the author's reviewed text.

## One setup for Web, Flutter and Unity

Available in 0.26.0. [Choose a project](#desktop-installer), enable **Контент**, and set the source and targets. The host only needs an import hook and a reader hook. Keep its original, private working copies and approved editions separate. Each field needs a stable key, for example `quest/9/objective`. Calling the translator from a rendering loop is unnecessary.

**Library only.** Use `prepareTexts(settings, fields, {previous, names})` from the Web client, `const WordBricksConnect().prepareTexts(...)` on Flutter, or `new LocalTranslator().PrepareTexts(...)` in Unity. The library includes game commands and number forms for keys, chests, stars and coins. For example, `Собери 3 ключа` matches a whole objective. A missing translation keeps the original. [Export product UI labels](../CONNECT.md#интерфейс-игры-или-приложения) separately from content.

**New sentences.** Tick **Скачать модели для новых фраз** in the wizard and copy the kit path from **Код для проекта**. The command line offers the same option for an already configured project.

~~~sh
python offline_models.py /path/to/project
python offline_models.py /path/to/project --output /path/to/wordbricks-models
~~~

The first command only prints the plan. The second obtains the pinned [Bergamot runtime](https://github.com/browsermt/bergamot-translator) and [Mozilla models](https://github.com/mozilla/translations) without running npm scripts. Use `--offline` with `--output` to require valid files in the SDK cache. Use a new output directory per configuration. An unchanged, complete kit can be verified in place. Keep tool paths private and distribute the notices with the runtime. The kit contains language settings and public model files. No project text is uploaded.

Direct routes connect EN to RU, DE, FR and JA in either direction. Other combinations within these five languages use English as the intermediate language. RU to all four targets requires about 146 MB of unpacked weights, with the shared first step counted once. KK and UZ use the library, manual editions or a host-supplied provider. `modelBytes` describes a route in the registry. `hasModel(from,to)` on an opened browser or mobile kit checks the selection. A failed asset or runtime can still leave a gap. OCR data is independent.

### Browser import

Serve the Web kit at `./wordbricks-models/` on HTTPS or localhost, keeping `settings.json` and `engine/` together. Serve modules as JavaScript and WASM as `application/wasm`. No external model requests are required for the kit. This example receives the host's own map of original strings and any previous working rows.

~~~js
import {openProject} from './wordbricks-models/engine.mjs';
import {saveTexts, exportTexts, openTexts, readProjectText} from './wordbricks-models/connect.mjs';

async function onImport(fields, previous = {}) {
  const sdk = await openProject();
  try {
    return await sdk.prepareTexts(fields, {previous, names: ['Алиса']});
  } finally {
    await sdk.close();
  }
}
~~~

After an explicit review, replace the relevant row with the return value of `approveText` or `approveText(editText(row, correction))`. Save `saveTexts(batch.rows, {previous})` in private storage and pass `openTexts(saved)` as `previous` next time. Build the reader resource with `await exportTexts(settings, fields, batch.rows)`. Index it once with `const rows = openTexts(resource)` and read `await readProjectText(settings, rows[key], {key, text, target})`. Here `text` is the current original. A reader only needs the core client, settings and reviewed entries. Use the [chapter flow](#web-chapter-import-and-review) instead for pages and layout. `sdk.prepareChapter(book, {previous: work})` uses the selected local models with that flow.

### Flutter import

For Android, add `crypto: ^3.0.0` and a `wordbricks_offline` path dependency pointing to the generated Flutter kit. Use `wordbricks_connect/wordbricks_connect.dart` from the project installer, or the equivalent package import. Run after Flutter binding initialization. The optional local WebView starts lazily. This path was exercised on an Android emulator. iOS still needs device verification.

~~~dart
import 'wordbricks_connect/wordbricks_connect.dart';
import 'package:wordbricks_offline/wordbricks_offline.dart';

Future<TextBatch> onImport(Map<String, String> fields, Map previous) async {
  final sdk = await WordBricksOffline.open();
  try {
    final settings = ContentSettings.fromJson(sdk.settings);
    final client = WordBricksConnect.offline(sdk.translate);
    return await client.prepareTexts(settings, fields,
        names: ['Алиса'], previous: previous);
  } finally {
    await sdk.close();
  }
}
~~~

On a desktop, import `wordbricks_connect/desktop.dart` instead of the mobile package. Use `final sdk = DesktopTranslator(nodePath, kitPath)`, call `await sdk.client.prepareTexts(sdk.settings, fields, previous: previous)` and always `await sdk.close()`. The authoring machine needs Node.js 22. Supply trusted absolute paths from developer settings. Keep this adapter outside Web and mobile entry points.

Save `batch.forEditing(previous: previous)` privately and pass `openTexts(saved)` back to the importer. Use `settings.exportTexts(fields, batch.rows)` after author approval. Load `openTexts(resource)` once from the parsed JSON, then use `settings.readProjectText(rows[key], key: key, text: original, target: locale)`. No plugin is required for this reader.

### Unity game import

Use `WordBricksConnect` and `UnityEngine`. In an async Editor tool, take trusted absolute paths to Node.js 22 and the Unity kit from developer settings. Keep the model kit outside player assets. Here `fields` is a `Dictionary<string, string>`, and `previous` is a private `TextBatch` from `JsonUtility.FromJson<TextArchive>(savedJson).Open()` or `new TextBatch()` on the first run.

~~~cs
using (var sdk = new DesktopTranslator(nodePath, kitPath)) {
    var settings = JsonUtility.FromJson<ContentSettings>(sdk.SettingsJson);
    var work = await sdk.Client.PrepareTexts(settings, fields, new[] { "Алиса" }, previous.rows);
    var saved = JsonUtility.ToJson(work.ForEditing(previous.rows));
    // Persist saved in private author storage before returning from the tool.
}
~~~

`ForEditing()` flattens the dictionaries for JsonUtility. On explicit author confirmation use `work.rows[key][locale] = row.Edit(correction).Approve()` or `row.Approve()`. Save this updated work. Export `JsonUtility.ToJson(work.ForReader(settings, fields))` alongside the project settings. Once on game startup call `var lines = JsonUtility.FromJson<TextArchive>(asset.text).Open()`. Read `lines.Read(settings, locale, key, original)` after a language change. The player needs no Node.js process or model. Mobile and WebGL players have the library and reader only.

### What an import counts

The per-language `coverage` report separates `library`, `model`, optional `provider` and chapter `glossary` results. `original` counts responses that left the text unchanged and `missing` counts gaps. `authored` and `reused` are kept outside `attempted`. `fraction` is the share of attempted fields with a changed result, or null if nothing was attempted. This measures output availability. It cannot establish translation quality or authorize publication.

Rebuild the kit after changing the language selection. Pass the previous work of the same project to both the importer and the private save function. This preserves edits for disabled languages on retained keys with the same source language. Archive deleted keys separately if needed. A changed original invalidates the old approval. Retry failed imports with a fresh session after fixing missing assets. On malformed or duplicate reader entries reject the entire new resource and keep the last verified one or show the original.

## Separate Web OCR and on-demand assets

The separate browser installer defaults to OCR data for RU, EN and FR. In this checkout the on-demand translation models use the same routes as the offline kits. To install from a separate tooling directory, install the exact npm dependencies and copy the result to a public asset directory. Keep the worker paths and license files. Serve mjs as JavaScript and wasm as application/wasm. Use HTTPS or localhost.

```sh
npm install --ignore-scripts --save-exact @browsermt/bergamot-translator@0.4.9 tesseract.js@6.0.1 tesseract.js-core@6.1.2 @tesseract.js-data/rus@1.0.0 @tesseract.js-data/eng@1.0.0 @tesseract.js-data/fra@1.0.0
node /path/to/connect/web/install-models.mjs /path/to/public/wordbricks
```

To also recognize German, Uzbek, Japanese and Kazakh, add these packages in the same tooling directory and run the installer with the selected languages. Both Japanese models are included when selecting `ja`. The installer checks the expected SHA-256 of each compressed OCR model. Keep the license notices. A successful OCR installation does not add new neural translation directions.

```sh
npm install --ignore-scripts --save-exact @tesseract.js-data/deu@1.0.0 @tesseract.js-data/uzb@1.0.0 @tesseract.js-data/jpn@1.0.0 @tesseract.js-data/jpn_vert@1.0.0 @tesseract.js-data/kaz@1.0.0
node /path/to/connect/web/install-models.mjs /path/to/public/wordbricks --ocr=ru,en,fr,uz,de,ja,kk
```

Import `translator(catalog)` and `recognize(canvas, language)` from the exported engine.mjs on user request. Call `await engine.close()` when finished. The language files download on demand. Browser support and first-use downloads vary. No content is sent to the model host. The core clients are lightweight. To include offline models for Android or desktop authoring see [the setup above](#one-setup-for-web-flutter-and-unity).

## Language registry and plain text

Available since 0.24.0. The [generated JSON](web/languages.json), the Web package root and the Flutter package expose the same `wordbricks.languages.v1` registry. Its `version` identifies the schema and `revision` identifies the catalog data. Use the developer's enabled language set to filter the returned rows. Never enable more languages for a live project just because a new client is available.

~~~js
import {languageRegistry, languagesFor, languagePair, detectSource,
        translateText, editText, approveText} from './wordbricks-connect/connect.mjs';

const names = ['Алия'];
const choices = languagesFor('ru', {feature:'text'}); // rows with code and nativeName
const route = languagePair('ru', 'kk'); // lookup, no bundled general translation model
const key = 'story-7/title';
const draft = await translateText({text:'Привет, мир!', target:'kk', key, names});
// On explicit editor actions, persist the returned object privately.
const edited = editText(draft, 'Сәлем, дүние!');
const approved = approveText(edited);
const next = await translateText({text:'Доброе утро!', target:'kk', key, names, previous:approved});
// next.status === 'review', next.approved === false. The edit survives.
~~~

~~~dart
import 'package:wordbricks_connect/wordbricks_connect.dart';

Future<void> checkLanguages() async {
  final choices = languagesFor('ru', feature: 'text');
  final pair = languagePair('ru', 'kk');
  final source = detectSource('Сәлем, әлем!');
  const client = WordBricksConnect();
  final result = await client.translateText(
    text: 'Привет, мир!', target: 'kk', key: 'story-7/title', names: ['Алия'],
  );
  assert(choices.any((row) => row['code'] == 'kk'));
  assert(pair?['text'] == 'lookup' && source == 'kk');
  assert(result['text'] == 'Сәлем, әлем!' && result['approved'] == false);
}
~~~

For an installed Flutter source folder use `import 'wordbricks_connect/wordbricks_connect.dart';` from `lib/main.dart` and add `crypto: ^3.0.0` to the host dependencies. A local package dependency already declares it. Updating a client means updating the complete set of files. The desktop installer refuses to replace a different folder. Preserve any changes and compare the new client in a clean directory first.

- The three features are `ui`, `text` and `ocr`. All eight languages have UI status `catalog` in 0.34.0. Simplified Chinese uses `zh-Hans` for exact library lookup. It includes no OCR pack or model. An explicit choice of all languages expands the project on SDK update. Rebuild and publish the host application to deliver the new locales. The `pilot` value is reserved for editor-only experiments. The text field lists optional model routes. `direct` links EN with RU, DE, FR and JA in either direction. `via-en` uses two of those models. `lookup` covers local expressions and templates unless the host provides another translator. `ocr: optional` refers to the original language's Web recognition files. Flutter relies on its host for OCR. No entry asserts the model is installed on this device.
- Pass `source` when the original language is known. Otherwise `detectSource` uses exact entries, script and keyword clues. It may return null for short, mixed or ambiguous input. Use the original on `unknown`, `source` and `unavailable`. An unavailable provider, a missing phrase or partial output never produces a partially translated field.
- The built-in lookup runs offline. Optional local providers are `translate(text,from,to,context)` on Web and `WordBricksConnect(device: ...)` in Dart. Pass literal names in `names`. The helper splits around them, common emails, URLs, handles, phone numbers and template fields before calling the provider. This is a best-effort text rule. It cannot discover every name or secret. Do not connect it to a remote provider for private material.
- Store `wordbricks.text.v1` results by stable field `key` and target. `revision` covers source language, input, target and key. Pass the result back as `previous`. A machine draft starts unapproved. Only a reviewed version of the current input should reach a reader. `editText` and `approveText` return new objects. The app owns author authentication and write permissions. A private approval record is not a digital signature.

## Content v1

The authoring host supplies documentId, source language, and segments with unique stable id, text and optional context. draft() takes that document, locale, a local translation callback and an optional previous pack. It produces a UTF-8 JSON object with format wordbricks.content.v1, documentId, source, locale and entries. Each entry has id, revision (lowercase SHA-256 hex of UTF-8 JSON.stringify([source,text,context || ''])), text, approved and authored flags. Keep coordinates and media identity in the host. Mark human corrections authored. Only an explicit author decision may approve a translation. Publish only approved entries, verify source revision, keep drafts private, and invalidate cached translations when the source changes. The reader returns the original if no approved match exists. Never import reader content into the shared UI catalog.

### Desktop installer

Under **Локализация**, select **Контент** and optionally **Интерфейс**, choose a project, confirm the platform and choose the original and target languages. The desktop app copies a client and its license next to the project. It will not run project scripts, change package manifests or overwrite a diverging installation. Leave the option off to keep the current installation unchanged. For an upgrade, move the existing client aside first and review custom changes before merging them.

| Target | Entry point after installation |
| --- | --- |
| Web | `import {localTranslator} from './wordbricks-connect/local.mjs'` |
| Flutter | `import 'wordbricks_connect/wordbricks_connect.dart';` from lib/main.dart |
| Unity | Embedded package under `Packages/uz.vet-ka.wordbricks.connect`, namespace `WordBricksConnect` |

Applications provide their text or page elements and call the adapter. For Web OCR use the separate dependencies and asset export described above. The offline kit already includes the text runtime. Export into a separate public directory. With a custom runtime, keep the client and omit those assets. Browser model caching stores checksum-verified language files only.

### Choosing content languages

The developer controls the options in `wordbricks.connect.json` at the project root. A project can use different languages for its UI in `wordbricks.json`. For one shared setup choose both modules. To change the content languages independently edit just **Контент**. The app always owns the files, page rendering, selection and author review.

```json
{"format":"wordbricks.connect.v1","platform":"Web","source":"ja","languages":["en","fr"]}
```

- Web validates this object using `contentSettings`. Call `draftLanguages(document, settings, translate, previous)` once per import or revision in the authoring host. Keep previously approved packs separate from private drafts. Only publish after review. When a reader changes their language, call `readLanguage(settings, published, documentId, locale, segment)` with the segment revision calculated from the trusted original. This read performs no translation or network request. See the [working example](../CONNECT.md#пример-для-web).
- Flutter uses `platform: "Flutter"`. Bundle the JSON with the app and pass its decoded map to `ContentSettings.fromJson`. Use `settings.languages` to prepare editions, `settings.supports(locale)` to check the locale and `settings.read(pack, documentId, locale, id, revision, original)` when drawing the page.
- Unity uses `platform: "Unity"`. Include the settings as a TextAsset and parse with `JsonUtility.FromJson<WordBricksConnect.ContentSettings>(asset.text)`. Check `Supports(locale)`, then call `Read(pack, documentId, locale, id, revision, original)`. Validate the allowed fields at build time since JsonUtility can drop extra keys.

For a website the publisher can prepare every supported language ahead of time. For an app that accepts a user's PDF, the host can trigger private draft preparation when rendering the document. Connect does not watch directories, open PDFs, approve changes or export a replacement PDF automatically.

### Web chapter import and review

Use `@wordbricks/connect/author` in the editor or import job. Here is a complete offline example after installing the Web client. The source is one page with one known box. The application supplies the ID, immutable image revision and boxes in ten-thousandths of the page.

~~~js
import {prepareChapter, reviewChapter, editTranslation, approveTranslation} from './wordbricks-connect/author.mjs';
import {createPageReader} from './wordbricks-connect/reader.mjs';

const settings = {format:'wordbricks.connect.v1', platform:'Web', source:'ru', languages:['en']};
const chapter = {documentId:'demo', source:'ru', revision:'page-set-1',
  pages:[{lines:[{id:'hello', text:'Привет, мир!', box:[500,500,2000,500]}]}]};
const {work, review} = await prepareChapter(chapter, settings);
console.log(review.summary.blockers); // {unapproved: 1}
// In the app this is an explicit editor action after checking the original.
editTranslation(work, 'en', 'hello', 'Hi, world!');
approveTranslation(work, 'en', 'hello');
const {publication} = await reviewChapter(work);
const {manifest, bundles} = publication;
const reader = createPageReader({...manifest, load:locale => bundles[locale]});
await reader.select('en-US'); // the site's current locale
console.log(reader.lines(1)[0].text); // Hi, world!
reader.close();
~~~

The example above uses a known box and the lightweight review. For publication of illustrated pages, set `strict:true` at the first import and call the following before each publication.

~~~js
const checked = await reviewChapter(work, {strict:true, scanPage, inspectPage});
const {coverage, layout} = checked.review.checks;
if (coverage && layout && checked.review.languages.en.ready) {
  // Only checked.publication contains the reader's reviewed edition.
}
~~~

An independent scan must return lines, candidates or a confirmed blank for each page. Use `loadPage` with OCR in place of `scanPage` if needed. The checks report execution, while `ready` also accounts for blockers. Strict mode remains enabled in saved work and reimports. A new review without the required checks cannot issue a bundle. After any edit, call the explicit approval action again. The chapter helpers change the supplied work object. Persist the complete private JSON, including each approval record. Legacy flags alone are insufficient. The public content.v1 format remains unchanged.

**Export the model assets before running the next example.** The regular Web install creates `wordbricks-connect/`. Install the optional pinned npm dependencies at the top of this page. From that tooling directory run `node /path/to/site/wordbricks-connect/install-models.mjs /path/to/site/public/wordbricks --ocr=ru,en,fr`, adding the source OCR codes you installed. Serve the following layout over HTTPS or localhost.

~~~text
site/
  wordbricks-connect/        installed source client and install-models.mjs
  wordbricks.connect.json    project settings
  public/
    import.mjs               the example below
    wordbricks/              exported browser client
      author.mjs
      engine.mjs
      engine/                workers, OCR data and model registry
~~~

For page images, connect the host's import event to the following function. Use the installed model assets described above. The host's `loadPage(number, signal)` returns `{canvas, assetRevision, release}` for one decoded page, numbered from 1. `release()` can recycle the canvas after OCR. Pass the parsed `wordbricks.connect.json` as `settings`. Keep the returned `work` in private storage, including previous manual corrections.

~~~js
import {prepareChapter} from './wordbricks/author.mjs';
import {translator} from './wordbricks/engine.mjs';

async function onChapterImport({id, revision, pageCount, settings, previous, loadPage, signal}) {
  const engine = translator();
  try {
    return await prepareChapter(
      {documentId:id, source:settings.source, revision, pages:pageCount}, settings,
      {previous, loadPage, engine, signal, strict:true, ocr:{inscriptions:'multiscale'},
       glossary:{en:[{term:'Журнал', allowed:['Log']}]}});
  } finally {
    await engine.close();
  }
}
~~~

1. With a custom OCR service or embedded text, pass `scanPage(number, signal)` returning `{lines, candidates}` instead of `loadPage`. Keep stable line IDs through edits. Without IDs the importer derives them from page and box. Mark an intentionally empty page `{lines:[], blank:true}` only after checking it. Supply `translate(text, from, to, context, adjacent, id)` instead of `engine` for your own provider. Omitting both uses only exact local matches. A failed scan or translation stays visible in review. Cancellation stops further work. An optional `onProgress` callback receives `phase`, `done` and `total`.
2. To add a language, change **Контент** or run `python project.py /path/to/site ru en ja uz de kk --content-only Web` with the **complete** desired list. Run the same import hook with the new settings and `previous:work`. The same document, source, revision and page count reuse the private pages. Completed languages keep their edits. Removed languages remain private. A language choice alone supplies neither a model nor an approved edition. The UI has its own settings.
3. To migrate earlier `content.v1` drafts, pass `packs:{en:pack}` on the first import in place of `previous`. Match IDs and source revisions. Review placement before the first publication. A changed source, image or box clears the affected approval. Inspect `work.unmatched` for removed edits. A returning ID restores its edit for review. For source corrections, pass the edited `work.book` and `previous:work` to `prepareChapter`.
4. Inspect `review.pages`, `review.languages`, `review.issues` and `review.summary`. Counts of filled and approved lines cover known boxes only. An independent `reviewChapter(work, {scanPage})` or `{loadPage}` checks every page, even a previously blank one. It returns new readings in `review.pages[i].additional`. Compare them with the original. Correct the source or dismiss false positives in the editor. OCR can miss text in both passes.
5. For visual checks supply `inspectPage(number, signal)` to `reviewChapter`. Return `{image, overlay, assetRevision, readerWidth, style, release}` using the same loaded fonts and style as the reader, the target width in CSS pixels and a disposable, separate overlay canvas. The inspector clears it after each page. `checked` lists the languages actually rendered. Without this callback only text and geometry are checked. Use the same checks on the final review before publishing.
6. Keep drafts, private source and review notes on the author side. Publish only the selected complete `publication.manifest` and `publication.bundles` from that final review. A missing approval, unresolved gap, invalid placeholder or failed layout blocks the affected edition. Warning counts are advisory. Keep the previous published edition until the replacement is ready. Readers select a ready locale or see the original and never start OCR.

For a private proof, call `drawReview(work, review, {image, assetRevision, overlay, page, locale})` from the author module. Use a separate transparent canvas over the original. Pass the returned marks to `nearestLettering(marks, {x, y, width, height})` from the reader module in display coordinates. Each mark includes its state and issues. Green marks indicate checked wording, blue indicates a draft, amber a warning, red a blocker and dashed pink uncovered text. A hit identifies a line by `id`, a pending reading by `candidate`, or an independent reading by `additional`. The latter two indices are zero-based on this page. When accepting a suggestion, remove the `review` flag and move its checked text and box into `lines`. Keep declined suggestions out of `candidates`. Reprepare the chapter after editing its source.

The optional `domain:'games'` setting enables Russian to English gaming terms. `signWords` accepts rows from a host-verified dictionary with `sourceLanguage`, `targetLanguage`, `word`, `translation` and `conceptId`. Only isolated `kind:'sign'` labels with an unambiguous matching row are eligible. A dictionary suggestion needs review. A project glossary can correct unresolved suggestions without replacing manual edits. For an isolated two-line sign, mark both surfaces as `kind:'sign'` with a shared `group`. A matching project phrase can change word order while retaining both faces. Check the result with the actual fonts.

#### Matching pages, independent readings and dense text

Use the publisher's text layer and stable IDs where available. For a scan,
`groupReadings(rows, {flow:'ltr', prose:true, column:'body'})` in the author
module suggests paragraph groups. Rows contain `text`, a `box` in page
ten-thousandths and optional confidence from 0 to 100. Compare the member
indices with the original rows before adopting the suggested order. Choose
`rtl` for a page read right to left or `vertical-rl` and `join:''` for
vertical Japanese. Omit `column` for vertical text and dialogue. Review
gaps with `readingGaps` and conflicting single-line readings with
`readingConflicts` from the reader module. They can miss small or decorative
text. On macOS the optional `tools/recognize_pages.swift` reads a separate
Vision job per input line as JSON with `id`, base64 `image`, `languages`
and boolean `correction`. Keep the original and the independent output.

Japanese browser OCR supports `{review:true,writingMode:'auto'}` with both
Japanese recognition files. It checks likely vertical regions separately.
Inspect the vertical candidates and any overlapping horizontal readings in the
original before accepting the order. Use a bounded canvas up to 8,192 on
each axis and 16 × 1,024² pixels in total.

For mixed Japanese pages call `japaneseProposals(scan)` from the author module
on the result of that review. It groups adjacent text, including broken
baselines, and returns `readings`, `nearby` (weaker OCR continuations) and
`alternatives` (overlapping directions). Inspect all three. For a second
provider with its own horizontal groups on the exact same page use
`mixedReadings(horizontal, scan.candidates.filter(r => r.writingMode === 'vertical-rl'))`.
The caller checks image hashes and page order first. Only adjacent columns
in a shared `crop` may join. Their `box` is in normalized page coordinates.
The extra image pass looks for dark printed characters on light paper,
including isolated replies above illustrations. It may miss handwritten
words, shade, ruby or a caption touching the art. No mask modifies the
source image. Keep all readings private until reviewed.

To compare providers offline in a source checkout, import
`measureReadings` from `tools/reading_metrics.mjs`. Pass one page at a time,
with two reading-order arrays of `{box, text}` and optional `{threshold:0.5}`.
It pairs boxes one-to-one by intersection over union, without considering
spelling. Sum `counts` over pages before calculating rates. Divide matched
by reference for recall and by proposed for precision. Report zero
denominators as unavailable. `adjacent / neighbors` requires both consecutive
reference rows to survive next to each other in order. `ordered / paired`
also allows intervening proposals, and excludes missing pairs. `edits /
characters` counts Unicode code point edits on matched rows only, after
NFC and whitespace normalization. Inspect `lowerEdits / lowerCharacters`
separately for lettering in capitals. Indexes in `pairs`, `missing` and
`extra` start at zero. Use independent annotations for a quality claim.
Typesetting boxes can include extra space or deliberately omit logos.

For a separately paginated reference, `matchEditionPages` from
`@wordbricks/connect/edition` takes two ordered arrays of 24 × 32 grayscale
thumbnails, each a 768-byte Uint8Array on a white background. It returns
one-based `pairs`, `unmatched` and `skipped`. Inspect `mirrored` and
`uncertain` matches. Split editions into chapters before 2,048 pages per
side or 262,144 page pairs. A similar picture does not establish text
identity. Keep page addresses, progress and translations independent.

For consecutive paragraphs on plain paper, assign a common `column` name to
adjacent regions in reading order. Their enclosing box must be clear of other
regions. The Web reader reflows each language and retains paragraph selection.
Check every output width. Mixed artwork, rotated signs and tables need their
own regions. A separate `captionBox` on a `transcriptOnly` region can place
a translation on an unoccupied strip while preserving the original artwork.
Avoid tiles and groups on that region. Verify both the printed and translated
tap areas. The renderer bounds regular patch work and column area separately.
On dense pages it releases some reusable backgrounds to limit scratch space.
A failed check should leave the original and a transcript available.

### Scene translation in the Web authoring client

Use `translateScene` when your own local translator needs the full exchange.
Group consecutive rows using a string or integer `scene`. A scene may cross
page boundaries. Without an ID each page is separate. Pass an optional
`speaker` and `context` on each line. Keep private data out of those fields.
The hook gives a provider context. It does not install a new model.

~~~js
import {draftScenes, prepareChapter} from '@wordbricks/connect/author';

// The application supplies translateLocally. Only return requested IDs.
async function translateScene({scene, source, locale, lines, ids, signal}) {
  const result = await translateLocally({scene, source, locale, lines, ids, signal});
  return ids.map(id => ({id, text: result.get(id)}));
}

// Text only. Supply one ordered document per import.
const dialogue = {documentId:'tour', source:'en', segments:[
  {id:'guide', scene:'quay', speaker:'guide', text:'Which bank?'},
  {id:'guest', scene:'quay', speaker:'guest', text:'Across the river.'}
]};
const {pack, issues, unavailable} = await draftScenes(dialogue, 'fr', translateScene);
// On reimport use {previous: pack} as the fourth argument.

// Illustrated chapter. Use the chapter and settings from the earlier example.
const {work, review} = await prepareChapter(chapter, settings, {translateScene});
~~~

The callback receives the original lines in reading order, including context
rows that need no translation. Results can arrive in any order. Each requested
ID needs exactly one nonempty text of at most 1200 UTF-16 code units. A missing,
extra or repeated ID invalidates the whole response. Further provider calls for
that language stop until an explicit reimport with the previous work. Check
`unavailable` or the chapter report. An abort rejects the operation. Use just
one of `translateScene`, `translate` and `engine` per import.

For text without pages, segments without scene IDs form one continuous group.
Scope each group to a size your provider supports. Keep stable IDs and use the
entry revisions from a fresh `draftScenes` run to check earlier translations.
These revisions include the scene. For chapters, the scene participates in
the private placement check. Changes in speaker, wording or order require a
fresh review. Manual edits survive. Keep drafts private and resolve issues,
especially changed placeholders, before approving a translation.

For the built-in offline engine, `retrySentences: true` on `prepareChapter`
or `engine.draftLine` enables a separate recovery option for plain paragraphs.
When the first result has extreme length, a loop, residual source script or
broken text, the engine may try two to eight sentences separately. This needs
`Intl.Segmenter` and can add up to eight local calls. If any sentence fails
the checks, the first draft stays intact. A replacement carries the
`sentences` adjustment. Review the meaning of both short and long passages.
These checks cannot detect every mistranslation.

#### A complete text-only review

Use `prepareScenes` for dialogue, subtitles and prose without page coordinates.
Keep timing, branches and application data in the host, keyed by a stable segment
ID. The editor can work entirely offline with no provider installed. This example
simulates an explicit edit and review, then uses that review in a new document.

~~~js
import {prepareScenes, editTranslation, approveTranslation, reviewScenes,
  exportReviewSheet, importReviewSheet, reviewedMemory} from '@wordbricks/connect/author';
import {createProjectMemory} from '@wordbricks/connect/scenes';

const settings = {format:'wordbricks.connect.v1', platform:'Web',
  source:'en', languages:['fr']};
const line = {id:'a', text:'Right.', speaker:'Guide', context:'direction', scene:'quay'};
const original = {documentId:'trip-1', source:'en', segments:[line]};
const {work} = await prepareScenes(original, settings);
editTranslation(work, 'fr', 'a', 'À droite.');
// Run this action only after the editor has checked the original and wording.
approveTranslation(work, 'fr', 'a');
const {publication} = await reviewScenes(work);
if (!publication.bundles.fr) throw new Error('Check the review issues');

const project = 'tour';
const entries = await reviewedMemory(work, 'fr', {project});
const memory = createProjectMemory({project, entries});
const next = await prepareScenes({documentId:'trip-2', source:'en', segments:[
  {...line, id:'turn'}, {...line, id:'reply', context:'agreement'}
]}, settings);
const sheet = await exportReviewSheet(next.work, 'fr');
const result = await importReviewSheet(next.work, memory.suggest(sheet));
console.log(result.changed); // ['turn']. The reply stays empty.
const checked = await reviewScenes(result.work);
console.log(checked.review.languages.fr.translated); // 1. No new approval.
~~~

Store the returned `work` privately. Reimport the same document with
`{previous:work}` and fresh source segments. A changed scene invalidates its
review, even for unchanged words in a new context. Check `work.unmatched` for
removed edits. Publish only complete bundles from the final review. Web page
chapters support the same sheet and memory operations, with `reviewChapter`
for final checks. The reader still consumes `wordbricks.content.v1`. Interface
strings use the separate `wordbricks.text.v1` workflow.

Each private sheet is for one document revision and language. A reviewer can
return all rows or just edited ones. Edit only `text`, preserving `id`, `base`,
`original`, `draft` and context. A stale changed row, duplicate ID or damaged
parameter rejects the whole import. Save `result.work` after success. Changes
to other rows survive. A suggestion or imported edit always needs review.
Only current approvals enter `reviewedMemory`. The host chooses a project
boundary. Source and target languages, original wording in NFC, speaker, kind
and context must agree. Conflicting translations for the same key are left
unresolved. Use sense or speaker tags to distinguish them.

#### Optional local scene translator

The host supplies the inference function, trusted model identity and a private
cache. With the `project` and `memory` from the previous example, an adapter
can be created as follows.

~~~js
import {createSceneTranslator} from '@wordbricks/connect/scenes';
function translator(generate, model, cache, project, memory) {
  return createSceneTranslator({
    generate, model, project, memory, cache,
    instructions:'Use short, natural turns of dialogue.',
    terms:[{source:'en', locale:'fr', term:'bank', context:'river', allowed:['rive','berge']}],
    voices:[{source:'en', locale:'fr', speaker:'Guide', style:'Address the group formally.', avoid:['tu']}],
    splitParagraphsAt:240
  });
}
~~~

For an editor without inference, import `createSceneGuide` from
`@wordbricks/connect/scenes` with the same `{terms,voices}`. Use
`guide.review({source,locale,line,translation,script})` with an original
`line` containing `text`, `speaker` and `context`. Pass `{guide}` to
`prepareScenes` or `prepareChapter` to retain these checks in a saved
review. A guide supplies editorial checks only. With no explicit guide,
the scene translator supplies its own checks.

Pass the result of `translator(...)` as `translateScene` to `prepareChapter` or `prepareScenes`, or
as the third argument to `draftScenes`. The async
`generate({source,locale,messages,signal})` returns a JSON **string** containing
one numbered pair per requested line, for example `[[1,"Bonjour !"]]`.
Do not use untrusted text as an instruction. The adapter validates numbering,
lengths and parameters. Its default request has up to 8 lines, 1,800 source
characters, a neighbour on each side and a 90-second timeout. A provider
must observe the abort signal. It must also handle local costs and stop work
on cancellation. Only explicit translation calls use the provider. A failed call is never retried automatically.

Optional `splitParagraphsAt` (32–1,200) uses `Intl.Segmenter` to group natural
sentences. This may increase the number of calls. Single long sentences,
multiline text and strings with protected parameters stay together. Joined
text keeps the original ID. Terms and voices are scoped to each direction
and the current scene. Review warnings include unexpected terminology,
forms of address, possible lost negation, repeated words and a calendar year
substituted for elapsed years. These are prompts to inspect the original.
`reviewMeaning` checks selected patterns in EN, JA, RU and UZ. It cannot
establish semantic equivalence.

A private `cache` implements `get(key)` and `set(key, responseString)`.
Include the exact weights and inference settings in `model` and change it
when they change. Successful requests can resume without another call.
`onProgress` reports reuse and memory hits. Cache files contain manuscript
text and require the same protection as drafts. A host may omit the cache.
The separate source-tree helper `tools/scene_mlx.mjs` exports
`openMlx({python, weights, onMetrics})` for Node on Apple silicon. Supply an
isolated Python with `mlx_lm` and an existing trusted local safetensors
directory with a compatible chat template. Pass `worker.generate` to the
adapter and `await worker.close()` in `finally`. It accepts one job at a
time, disables downloads, constrains the numbered JSON envelope and rejects
incomplete or looping generations. Test tokenizer compatibility first.
Weights, Python and inference tools stay outside the reader.

#### Blind evaluation in the SDK checkout

Prepare a private JSON file with `{document, locale, candidates}`. Supply two
to eight `{name, pack}` entries from the same source revision. Use original
segments and include missing entries in the comparison. Keep reference
wording out of prompts, caches and memory for an independent experiment.

~~~sh
node tools/scene_review.mjs prepare input.json review-folder
node tools/scene_review.mjs queue review-folder/private-key.json first.json second-list.json
node tools/scene_review.mjs score review-folder/private-key.json first.json second.json
~~~

Keep `private-key.json` with the evaluator. Give each reviewer only their
own standalone HTML. The first reviewer checks all variants. The second
starts with an independently ordered sample of at least one fifth of the rows,
rounded up, excluding rows without any usable output to rate. Loading the
optional list from `queue` adds every first-pass critical case, with all
versions and without disclosing the first grades or notes. Ratings stay in
the tab until the reviewer saves JSON. Reload that file in the same form to
resume. For a preliminary score, omit `second.json`. The fraction uses the
first reviewer's usable and typography-only counts divided by every assigned
source row. Missing, invalid and unrated rows stay in the denominator.
Read both reviewers' critical flags, disagreements and outstanding checks
before making any decision. Scores never approve lines or change a release.

### Dialogue

The language definitions and column order are in `catalog/languages.json`. The model routes for all three clients come from `connect/web/engine/models.json`. The complete UI has 116 v1 keys and 998 additional keys in `catalog/ui.json`. Use `translateText` with a source language for labels. The 561 entries in `connect/expressions.json` supply whole expressions or explicitly disambiguated senses. To update the generated clients, edit those files or the game labels and templates in `connect/games.json` and run `python tools/build_expressions.py` from the source checkout. Each row contains Russian, English, French, Uzbek, German, Japanese, Kazakh and optionally an exact sense identifier, in that order. Keep each direction unambiguous. Punctuation matters. Whole lines match before device inference after project lookups. Pass `planet` or `ceasefire` for the two meanings of «мир». For Japanese, `はし` needs `bridge` or `chopsticks`. `光` can mean `light` or a name tagged `person`. An explicit sense takes priority. The Web draft helper may infer a single sense from the adjacent lines of the same scene. Supply stable scene IDs and reading order. With no unique match, `expression` returns undefined. The full translator may fall through to a device or a configured fallback. Keep unresolved lines as drafts. For exact local entries only, use `expression` directly. Author corrections belong to the host project's private drafts.

### Offline smoke test

After a desktop installation, run the corresponding example in your project. Each prints `Hello, world!` without an API key or model. In a Dart app import from lib/main.dart. Call the Unity example inside an async method.

~~~js
import {localTranslator} from './wordbricks-connect/local.mjs';
const wb = localTranslator();
console.log(await wb.translate('Привет, мир!', 'ru', 'en'));
wb.close();
~~~

~~~dart
import 'wordbricks_connect/wordbricks_connect.dart';
Future<void> main() async {
  print(await const WordBricksConnect().translate('Привет, мир!', 'ru', 'en'));
}
~~~

~~~cs
var wb = new WordBricksConnect.LocalTranslator();
UnityEngine.Debug.Log(await wb.Translate("Привет, мир!", "ru", "en"));
~~~

### Japanese text

A leading vowel mark before a kanji can be a misread 一. In review mode it stays in `candidates` with reason `glyph`. A known phrase may supply an `alternative` for the editor. Compare it with the image before accepting it.

For printed Japanese, crop one balloon or region at a time. The host supplies panel order, including any right-to-left page ordering. Use `horizontal-tb` for ordinary horizontal text and `vertical-rl` for vertical columns. The latter selects [Tesseract](https://github.com/tesseract-ocr/tessdata_best) `jpn_vert` with page segmentation mode 5. A single recognizer can handle both orientations sequentially.

~~~js
import {recognizer} from './wordbricks-connect/engine.mjs';
const ocr = recognizer('ja');
try {
  const result = await ocr.read(regionCanvas, {review:true, writingMode:'vertical-rl'});
  // The host previews the original region alongside every line and candidate.
  showForReview(result.lines, result.candidates);
} finally {
  await ocr.close();
}
~~~

Vertical groups follow right-to-left columns within one OCR block. Small side readings (`ruby`), possible column splits (`columns`), weak recognition and alternate results require inspection. Review may try a single smaller image for weak or empty results. It never treats the retry alone as approval. Check kana, names, punctuation and the order against the original before typesetting. Keep furigana separate from the dialogue. Russian balloon and sign heuristics are not applied to Japanese regions. Whole-page order, sound effects, handwriting, vertical typography and production translation quality require separate editorial tests. See [Requirements for Japanese Text Layout](https://www.w3.org/TR/jlreq/).

### Author review

The host renders a PDF page or image to a canvas. It supplies an empty container, a handler to add a draft and a handler to highlight a rectangle. Enable the optional browser assets first. Old calls without review mode still return an array. Only candidates already detected by OCR can be recovered here. Keep manual selection available for missing boxes.

~~~js
import {recognize, reviewPanel} from './wordbricks-connect/engine.mjs';
const {lines, candidates} = await recognize(canvas, 'ru', {
  review:true, balloons:true, inscriptions:true
});
for (const line of lines) addDraft(line);
reviewPanel(container, candidates, {locate:highlightBox, accept:addDraft});
~~~

The optional `balloons` pass looks for enclosed lettering on light or dark paper and reads each group together. It reuses the same local worker. Use a readable browser canvas and keep the page alive until recognition finishes. The pass inspects at most 1.8 million pixels and retries up to 20 regions per page. Dense art, vertical script, open outlines and very small lettering may require manual selection. Keep `review` enabled to see uncertain regions. A line with `balloon:true` is a proposed group. Flag `line.review` and low confidence scores (0 to 100) for human review. A recognised page can still have omissions. Track manual confirmation independently.

The optional `inscriptions` pass runs only in review mode. It looks for rows of similar strokes on a sign, device or other open background. It measures local contrast, estimates the slope and reads a straightened strip with the same OCR worker. With `inscriptions:true` each page gets a scan of up to four million pixels and at most 40 extra reads. Omit this option when only dialogue matters.

Use `inscriptions:'detailed'` for dense screens and perspective signs. This mode also checks fine strokes on crowded pages and can correct the tilt of individual letters after a failed read. It keeps the same pixel limit per pass, with at most two passes, 64 primary reads and 20 additional retries per page. After the first hints, any remaining retries can check a narrower or wider crop of small letters. The reader marks these additional suggestions with `review:true`. Show them individually with the source crop and exclude them from batch actions. Allow more time during authoring. Both modes keep uncertain lettering out of the automatic draft.

For difficult artwork opt into `inscriptions:'multiscale'`. After the detailed pass, large pages get an additional search at 60% of the detection scale for uncovered lettering, up to 24 more reads and 8 retries. The extra step skips pages whose shorter scaled side would be under 512 pixels. It reads the filtered image and fits the face on the original. Extra hints have `secondScale:true` and `review:true`. They never replace existing boxes.

In detailed mode, unused primary reads can check up to twelve small labels with touching letters, at up to two widths each. When the ink matches two independently read labels on this page, a suggestion can have `similar:true`, `confidence:0` and `review:true`. Tell authors that the wording comes from nearby examples. Show the original crop and require a separate decision for each occurrence. Only direct readings can provide examples.

Russian balloon OCR may use its remaining two attempts to check a suspicious word break on the original image. Both sizes must agree on the whole line and score at least 80 for the line and the word. A change sets `review:true` and keeps the first reading in `splitReading` for comparison.

With `balloons`, two high-confidence rows on the same plain background may form one caption even if they have no border. Up to four unused region reads can check clipped endings on open captions. This requires visible ink beyond the box, a clear rim and a second reading that keeps the full first reading and adds only an optional letter and final punctuation. Show the earlier text from `rawText` when `recoveredEnding:true`. A joined line has `review:true`. Check the sentence, the gap and its margin in the original. If only the optional inscription pass found these rows, the combined text stays in `candidates` with `reason:'caption'` and a rectangular box for review.

For Cyrillic dialogue containing Latin names, pass `{review:true, balloons:true, glossary:[{term:'ATLAS', allowed:['ATLAS']}]}` to Russian OCR. This may start an extra local English worker. It checks up to eight suspicious balloons per page against single-token source spellings from the first 100 glossary entries. Only exact confirmations at the same word position can change a new draft. A low-confidence hint consisting of a single name needs independent confirmation of the spelling and closing punctuation with at least 85 confidence to join a draft. It still requires review. Keep `rawText` and `matchedTerms` alongside any revised `text` for author review. A missing model leaves the original intact and sets `termCheck:'unavailable'` on affected lines. Include the source terms in any OCR cache key and never overwrite manual edits after a rescan.

To keep a logo on the artwork, also pass `preserveLabels:true` with these options. Only a single unchanged spelling such as `{term:'Blue Hill', allowed:['Blue Hill']}` qualifies. Include `preservedLabels(language, glossary)` in the cache key. After dialogue checks, the remaining English OCR budget can check stand-alone labels of one or two Latin words (4 to 40 characters including digits, spaces, underscores and hyphens). A complete match moves to `candidates` with `reason:'preserve'`. Show the original to the author for confirmation. The feature cannot guarantee detection of every logo.

Inspect candidates with `reason === 'inscription'`. They can include an estimated `surface` for the sign editor. Show the original and the proposed placement before saving it. If no surface is available, let the author set the four corners or dismiss the hint. Tiny lettering, steep angles, logos, foreign scripts and artwork that resembles text still need human review. The optional pass never adds its guesses to `lines`.

For accepted signs, import `inscriptionPairs` and `splitInscription` from `@wordbricks/connect/inscriptions`. Pass every row on the page to `inscriptionPairs(rows)`, including previously edited rows. Each row has a `surface` and `original` (or the OCR `text`). The helper suggests isolated pairs of uppercase words placed close together on parallel lines. It skips longer stacks, columns and ambiguous neighbours.

When **both** rows need an automatic draft, call `engine.draftLine(pair.original, from, to, {inscription:true, glossary})` once. A single spelling for the entire heading takes precedence over the catalogue. Call `splitInscription(pair, result.text)` to propose a word break for the two available widths. A null result needs independent layout or an author decision. Show the combined phrase for review. Keep each original, ID, revision and surface, and save the two changes together. Translated words can change order, so never reuse half a heading as a dictionary entry.

A glossary entry can also supply an entire punctuated line. For example, `{term:'Вперёд!', allowed:['Go!']}` returns “Go!” as written. A name on its own keeps the surrounding punctuation of the source. Offer glossary checks only as suggestions when revisiting a saved draft. Keep authored and approved text intact.

For Russian names, call `suggestNameForms(source, glossary, originals)` from `@wordbricks/connect/engine`. Pass an array of original lines. The helper looks for capitalized inflections of single-word entries with a single author translation. A result includes `term`, `form`, `translation` and the zero-based `index` of the first matching line. Show the sentence before adding the form. Keep existing spellings and ambiguous cases for the author. A spelling match alone cannot establish identity.

For Russian to English game vocabulary, opt in with `engine.draftLine(text, 'ru', 'en', {domain:'games', glossary})`. The browser helper `gameTerms(text, glossary)` from `@wordbricks/connect/engine` proposes up to eight glossary entries for one line. It covers common loanwords, alternative spellings and inflections such as скил, скилл and скиллами. For example, «нет билда» uses “build” and «два билда» uses “builds”. Conflicting counts in one line leave this spelling to the model. A missed game term can use the existing retry on a neutral Russian equivalent, such as «откат» for «реверт». It does not transliterate unknown words. A personal spelling for a member of a family disables that family. Author names, explicit context and exact catalogue results take priority. For review, pass `[...glossary, ...gameTerms(text, glossary, translation)]` to `reviewText` for single labels and dialogue. On an existing draft, an ambiguous word like «краш» can raise a review hint with multiple alternatives (“crash” or “crush”). Keep these suggestions out of bulk edits. The optional existing English draft also enables a check for a literal translation of «прокачать скилл». For example, “pump this skill” becomes “level up this skill”. This check requires the corresponding wording in both languages. Review the `game` adjustment and the sentence around it. The generated terms tolerate sentence capitalization inside dialogue (`ignoreCase:true`). Personal glossary entries still require exact case by default. An unchanged term or successful alignment cannot guarantee natural phrasing.

For a screen drawn inside a story, `menuLabels(rows)` from `@wordbricks/connect/engine` returns a set of small, similarly sized Russian capitals from a page with at least three distinct labels. A row has a `box` and `original` or OCR `text`. For a new automatic draft you can pass `{menuLabel:true, glossary}` to `draftLine` on those rows. The local Russian to English fallback can try one reading in menu context. It accepts only a single word with a recognized prefix, discards the prefix and restores capitals. Check the `label` adjustment against the art. Put names and abbreviations in the glossary to protect their spelling. You can pass `{known}` to `menuLabels` with a set of exact source labels from earlier pages of this chapter. The set is read-only. Clear it when the chapter or languages change. The same word can have another meaning in dialogue.

For a single Russian word in a new OCR draft, the local English fallback can repeat its answer twice. An exact duplicate with matching punctuation is reduced to one word and flagged with the `duplicate` adjustment. Check this against the original. Author names, explicit context, natural repetitions in the source and the basic `translate` method retain their normal behaviour.

For a new single menu label, try `suggestLabelSurface(canvas, box, translation, {avoid, style})` from `@wordbricks/connect/inscriptions`. Put the boxes of nearby lines and unconfirmed hints in `avoid`. The helper checks a small line of type inside the OCR selection. It suggests a `{box, surface}` with the measured tilt, ink polarity and extra edge cleanup if the label fits, or returns `undefined`. Keep the original frame for undo, mark the change for review and check layout for the entire page before saving. A menu item does not automatically form a heading with its neighbour.

When a new rectangular draft fails with `dense` or `overflow`, try `suggestLetteringBox(canvas, box, translation, {avoid, style})` from `@wordbricks/connect/inscriptions`. Use the original page canvas, a list of neighbouring boxes in `avoid` and the reader's typesetting options in `style`. A new box uses up to four extra source pixels per edge on clear paper. Recheck the page budget and show the changed frame to the author. Keep the original when there is no suggestion. Leave reviewed frames and sign geometry intact.

Each box holds x, y, width and height in ten-thousandths of the canvas dimensions. Review actions are local. Adding an OCR fragment does not approve its translation.

### Neighbouring lines

Use `draftDialogue(document, locale, translate, previous)` from connect.mjs in reading order. Set a scene ID on each segment to limit the two neighbours to the current scene. The client applies [small Russian cue lists](context.json) to the standalone words «мир» and «замок». Explicit context wins. Conflicting or missing clues leave the sense unspecified. The effective sense participates in the revision. Use `dialogueSegments(segments, source)` to compute the same context before calling `revision` in a reader. Keep the chosen sense with the source when sharing packs across platforms. Existing `draft` keeps its original revision rules.

For an individual line use `wb.translate('Замок','ru','en','',{before:'Где ключ?'})` in JavaScript or the named arguments `before` and `after` in Dart and C#. These hints are limited to the bundled meanings. The built-in neural translator still translates one line at a time. Keep names and uncommon terms in the host glossary. Never submit private text to the volunteer queue.

### Optional visual translation in browsers

Import `@wordbricks/connect/visual` or use the file installed alongside the Web adapter. Supply an opaque, readable canvas or decoded image and an OCR box in ten-thousandths of the page. A manual selection also works. The module makes no network requests. It leaves the source untouched.

~~~js
import {prepareLettering, typeset} from './wordbricks-connect/visual.mjs';

const region = prepareLettering(pageCanvas, line.box);
const result = typeset(region, translatedText);
if (result.canvas) {
  // The overlay canvas has the same intrinsic dimensions as the original page.
  overlayCanvas.getContext('2d').drawImage(result.canvas, region.x, region.y);
} else {
  showTranslationBesideOriginal(translatedText, result.reason);
}
~~~

Reuse the region for other languages while source pixels and selection are unchanged. Dispose of it after replacing the source. Keep it out of the content pack. `typeset` accepts optional `font`, `weight`, `colour` and `minSize` in source pixels for the minimum size. Wait for custom fonts to load. For manual retouching pass `{edits}` to `prepareLettering`, using an Int8Array of rounded selection width × height in source pixels. Each pixel uses 0 for automatic detection, 1 for erasure or -1 for protection.

Best suited to horizontal, contrasting dialogue on paper, simple gradients and lightly screened backgrounds. The module estimates ink colour and simple vertical colour transitions. It cannot recover hidden line art, recognize typefaces or reliably separate overlapping effects. Check the result before approval. Selections above one megapixel including padding, inconclusive analysis and text that does not fit return a reason for review. The base translation API and the content.v1 format are unchanged.

### Dialogue and signs in Flutter

Import the Flutter adapter above. Call `LetteringRegion.fromBox(box, pageWidth, pageHeight)` with the decoded page size. Read only that crop, including its padding, as opaque RGBA8888 bytes. Convert BGRA sources first. Run `restoreLettering(region, rgba)` in a worker isolate for large crops.

Draw the returned transparent patch at `region.x, region.y` in page pixels. Fit the translated text with the app's font and the sampled `inkArgb`. Use `letterHeight` to estimate a readable minimum. The suggested `fontCeiling` in source pixels also considers the full height of a row, including ascenders and descenders. Constrain every line to the intersection of `limits[2 * row]` and `limits[2 * row + 1]` across its rows, relative to the crop. Keep the original and offer a transcript if either call returns null or the text cannot fit. Discard the patch and text together on page or language changes. Run `dart --enable-asserts connect/tests/lettering.dart` for synthetic paper and border tests.

For a word spanning separate objects call `LetteringTiles.fromMaps(entry['tiles'], box)` and `splitTileText(text.trim().characters, faces.surfaces.length)` with Flutter graphemes. Call `restoreTiles(faces, region, rgba, pageWidth, pageHeight)` on the crop of the outer box. Use the individual region, plane and ink in each member of `patch.tiles` to fit its chunk, at most two letters. Use the smallest fitting size across occupied faces. Draw the combined restoration once at the outer crop origin, then draw each chunk at its own region origin. If any step fails, keep the full word accessible in the transcript and skip both restoration and lettering.

For a reviewed sign, parse `LetteringSurface.fromMap(entry['surface'])` and crop its `box` with the same helper. Use `restoreSign(surface, region, rgba, pageWidth, pageHeight)` in place of `restoreLettering`. Draw the patch at its page position. For text, save the canvas, translate to the same position, subtract `patch.plane!.protect` from the clip in crop pixels, apply `canvas.transform(plane.transform)` and clip to the plane width and height when `plane.bend` is empty. For a curved line, texture a triangle strip with the fitted transparent text bitmap. Each `(x, y, lean)` in `plane.bend` pairs vertices `(x, y)` and `(x, y + height)` with texture coordinates `(x - lean, 0)` and `(x + lean, height)` in bitmap pixels. Keep that mesh in the transformed canvas. Fit a single line or a column of graphemes when `plane.stacked` is set. Restore the canvas. A sign uses the plane instead of the per-row limits. Test corner mapping and foreground protection with `dart --enable-asserts connect/tests/surface.dart`.

To enlarge small print, pass visible captions to `nearestLettering<Caption>(rows, boxOf: (r) => r.box, surfaceOf: (r) => r.surface, x: point.dx, y: point.dy, width: page.width, height: page.height)`. Use local pointer coordinates and the size of the actual displayed page, excluding margins. It returns the original item or null. Set `radius: 0` for exact hits. The default tolerance is 12 display units. When projected signs overlap, distance to the face and then to its centre decide the hit.

### One original and reviewed language packs

For Web, install the adapter above or import `@wordbricks/connect/reader`. The reader uses reader.mjs, visual.mjs and surface.mjs. The host provides one readable image or PDF page canvas and a transparent overlay canvas with the same CSS size and position. Wait for image decoding and font loading. A PDF viewer still handles PDF decoding, navigation and export.

1. Assign stable segment IDs in reading order. Record the tight source boxes from [author review](#author-review). Use `revision(source,text,context)` from connect.mjs for each line. If using dialogue hints, use the same effective context as the draft.
2. Provide a trusted manifest with `{documentId, source, revision, locales, regions}`. Use a media release ID as the outer revision. List only available translations in locales. Each region has `{id, page, box, revision}` with a one-based page number and a line revision. Coordinates are integer ten-thousandths of page width and height. On a single sign, preview `suggestPlacement(image,box)` from reader.mjs. It estimates a straight tilt and available space on light textures. After visual review, add its optional `frame` and clockwise `angle` in degrees to the region. Only the original box is cleaned. A frame allows lettering across the whole rectangle, so check its corners and adjacent art. A reason means manual placement is needed.
3. For each language, wrap the reviewed content.v1 pack in `{revision, pack}` with the same media release ID. Only include approved entries. Keep private drafts separate. The host must verify the manifest, language files and the identity of the displayed page. For example, compare the page bytes with the page hash in your trusted release before passing its release ID as assetRevision. The reader only compares identifiers.

~~~js
import {createPageReader} from './wordbricks-connect/reader.mjs';

const reader = createPageReader({...manifest, load: async (locale, signal) => {
  const response = await fetch(packURLs[locale], {signal});
  if (!response.ok) throw Error('Translation unavailable');
  return response.json();
}});

async function show(preferences) {
  overlay.width = 0;
  transcript.replaceChildren();
  const choice = await reader.select(preferences);
  if (choice.status === 'superseded') return;
  const page = reader.render({page: pageNumber, image, overlay, assetRevision});
  transcript.lang = page.locale;
  transcript.textContent = page.lines.map(line => line.text).join('\n');
  transcript.hidden = page.status !== 'review' && !page.lines.some(line => line.transcriptOnly);
  return page.status;
}
await show(savedLanguage || navigator.languages);
~~~

Explicit selection takes priority. Regional preferences can fall back to a listed parent language. The original needs no translation request. Missing or stale lines leave their whole page in the source language. Invalid or unavailable bundles revert to the original. If safe lettering fails, the affected area stays original and its line includes a reason. Make the transcript accessible and provide an original toggle. Do not use innerHTML for translations.

For pages with many labels use `await reader.renderAsync({...options, signal})` in place of `reader.render(options)`. It yields between regions after roughly 12 ms of work. One large region may take longer. Set `sliceMs:0` to yield after every region. Keep the source alive until the promise settles. The layer remains empty while individual crops are prepared and is applied in one pass. A changed selection, closed reader, invalidated source, reused overlay or aborted signal returns status `superseded` with no lines. Ignore this return value so a newer render remains visible.

Hosts that draw their own overlays can use `nearestLettering(visibleRows, point)` from the reader module. It returns the nearest original row object or null using the same coordinate conventions. Supply only the visible page of the active, verified language. This geometry helper does not check editorial approval.

Use `letteringGroups(rows)` for a page transcript or `letteringGroups(rows, pageOf: (r) => r.page, groupOf: (r) => r.group)` in Dart. Pass rows of one edition in reading order. A group contains the original objects sharing a page and a nonblank group ID. Independent lines stay in separate groups. Join each group's text with line breaks for enlargement. Always restore and paint each row individually.

After rendering a page, call `reader.pick(pageNumber, {x,y,width,height,radius:12})` to enlarge a short line without rescaling the art. Use pointer offsets from the displayed image’s top left and its displayed dimensions in CSS pixels. The result is `{id,text,box}` for the nearest line or `null` outside the radius, on the original or on a stale page. Match the rendered asset and active language before showing the result. Dismiss it on a page, size or language change. Keep a keyboard-accessible transcript as well. To read several rows of one sign with one tap, set the same optional `group` string on those manifest regions. The result keeps the tapped ID and combines the text in manifest order with line breaks and a joint bounding box. Groups are page-local. Rendering and `reader.lines` still use separate rows.

If a word is part of the artwork, for example letters on game pieces, set `transcriptOnly:true` on its Web manifest region. The reader uses its box for taps and includes the translation in the transcript. It skips cleanup and drawing for that region. Leave out `outline`, `frame`, `angle` and `surface`, and keep other painted regions clear of the artwork. The flag is returned by `lines`, `render` and `pick` for that row. Use a matching version of the reader since older ones ignore this flag.

For a balloon with room around a short source line, set an optional `outline`
rectangle containing its `box`. Both use the source coordinate system. Pass
`{outline}` to `prepareLettering` when working without the reader. Only the box
can lose ink. The layout grows symmetrically on matching paper within the
outline, respecting the visible border. Omit angle, frame and surface when
using this option. `typeset` accepts a `lineLimit` from 1 to 24 and handles
Japanese line breaks without adding spaces. Always check legibility at target
display size and provide access to the transcript.

For short centred paragraphs the browser considers the full height of each source row, balances line widths and tries to keep katakana names together. It may reduce the type slightly to avoid a stranded word, within your size limits. Set `balance:false` to keep a greedy wrap. Explicit line breaks take precedence. Use a soft hyphen (`\u00ad`) at an approved break inside a long word or a zero-width space (`\u200b`) to permit a break without a visible dash. Nonbreaking spaces keep names and numbers together. Supply these hints in the display string or pass a list of whole words in the style, for example `{hyphenation: ['пут\u00adник', 'harakat\u00adlanyapti']}`. The list matches exact spelling and case for the current language. Up to 256 entries of 128 UTF-16 units each are considered. The original transcript stays unchanged. A font for a soft hyphen must include the visible dash.

For a private author workflow, explicitly use `createPagePreview(manifest)`
from reader.mjs. It accepts current entries with `approved: false` and reports
`draft` on success. This never writes approval or changes the public reader.
Keep preview packs out of public exports. The normal `createPageReader`
rejects drafts even if a preview flag is supplied in the manifest.

For a tilted sign, store one reviewed line at a time. Add
`surface: {quad: [[1100,2100],[2800,1970],[2780,2270],[1100,2390]], polarity: 'dark'}`
inside a region with e.g. `box: [1000,1900,1900,500]`. List the corners clockwise
from the top left in the same page units. Keep a small margin of the same
material around the letters and exclude borders, dividing rules and adjacent
lines. Use `light` for light ink. Omit frame and angle on these regions. The
reader samples local ink and texture and projects one fitted line onto the
face. It exposes uncertain contrast and overflow for review. The host can pass
`style: region => region.surface ? {font: 'ShopSign', weight: 400} : {font: 'Speech'}`
to render after loading its own fonts. To preview the reconstruction directly
use `prepareSurface(image, region.surface)` followed by
`typesetSurface(prepared, translation, style)` from `@wordbricks/connect/surface`.
For chat messages next to names, set `align: 'left'` or `align: 'right'` on
horizontal text. The default is `'center'`. Supply `maxSize` in source pixels
to give adjacent labels a common size ceiling. Scale it with each available
image resolution. Long lines still shrink as far as `minSize` and report
`overflow` when they cannot fit. Upright columns also respect the ceiling.
The host must inspect the result. The default assumes a locally smooth plane.
The renderer cannot recover hidden artwork or infer the words on a sign.

For a curved banner, enclose the whole line in the quad and add a reviewed
`surface.curve`. Supply 3 to 17 evenly spaced integer offsets for the top of
the usable band, from left to right. Each offset is 0–60 percent of the face
height. Include a zero and at least one positive value. The band uses the
remaining height after the largest offset. Use `[30, 0, 30]` for an arch,
`[0, 30, 0]` for a dip or `[8, 0, 18, 35, 27]` for a wave. The renderer
interpolates the guide, restores only ink within the band, and adjusts
letter tilt along it. Draw the two edges in the editor with
`surfaceBand(surface)`, an array of pairs of top and bottom points in
page units. Curves are for a single horizontal line. Tight turns, folds,
vertical columns and occlusion still require individual review. A bent
line can use a crop up to 524,288 pixels. The fitted bitmap and the number
of active samples are each limited to 262,144 pixels.

For words printed across separate objects, such as letter tiles, put `tiles` in reading order on a `transcriptOnly:true` manifest region. A reader without tile support shows just the transcript. A current reader can paint each face separately. Use 2 to 24 non-overlapping interior frames inside the region's `box`. Each frame has a clockwise `quad` and `polarity`, with optional `fringe`, `inkLimit` and `finish`. Leave margins around the old ink and keep the edges of the objects outside the frames.

For lettering on a set of tiles, call `suggestTileFaces(canvas, box, count, {vertical:false, polarity:'auto'})` from `@wordbricks/connect/inscriptions` on an opaque source canvas. The author supplies one selection around the whole word and the number of original faces. The hint looks for separated contrasting glyphs and tests the restoration of each proposed frame. It returns a complete set or `undefined`. Check the order on the original, especially on irregular paths. Broken strokes, touching glyphs or strongly shaded backgrounds may require manual frames. This helper does not identify the word or approve its translation.

Check `validTiles(tiles, box)` and `splitTileText(word, tiles.length)` from the surface module before approval. One word is split into at most two letters per tile. A modifier apostrophe stays with its letter. Short words leave clean empty faces. For custom editors call `prepareTiles(image, tiles)`, then `typesetTiles(prepared, word, style)`. The result uses one common size and keeps the gaps transparent. Unsupported text, overlong words, missing glyphs and unsafe surfaces fail for the entire word. Keep the original artwork and provide the complete translation through the transcript.

For a first estimate, call `suggestSurface(image, box, {quad, polarity})`
from the surface module with a single OCR line. Both options are optional.
The default looks for light or dark ink. With raw RGBA crops,
`detectSurface({width, height, data}, seed, polarity)` takes clockwise crop
pixel coordinates. It checks the estimate against the local material and
can retry with an interior band when a horizontal selection hits a rule.
Supply the rough OCR quadrilateral
when available. Review the returned `{box, surface}` against the original
before storing both together. A `reason` calls for manual placement.
The algorithm cannot tell a nearby icon from a character. For lettering
partly hidden behind an object, add a reviewed `surface.protect` polygon
of 3–24 points in page units around the foreground object. Its pixels
remain visible above the new text and cannot supply background samples.
Keep the polygon simple, check at every published resolution, and include
the full text in the transcript. Broad printed edges can soften the new
lettering. Set `matchInk: false` in the browser style to opt out. Explicit
colour or stroke overrides retain their authored edges. Flutter hosts can
apply `plane.softness` to the text paint and keep glyphs below 12 px sharp.

On a sufficiently large horizontal line, `prepareSurface` also estimates
`weight` (400 or 700) and `capHeight` from the original strokes. Flutter
exposes `plane.bold` and nullable `plane.capHeight`. These values are hints,
especially on mixed scripts and decorated type. The browser uses the estimates
for automatic fitting. Pass an explicit `weight` to keep your chosen font
weight and size range, or set `matchInk: false` to disable automatic styling.
No fonts are installed by the renderer.

For a single column of upright letters on a tall sign, use
`surface.flow = 'stacked'`. Keep natural spaces in the text. The renderer
groups graphemes, preserves Uzbek Oʻ and Gʻ, and spaces words apart.
This needs `Intl.Segmenter` and a suitable host font. Use horizontal
lettering or a separate layout for cursive scripts and vertical punctuation.

For outlined headings, `surface.fringe` sets extra cleanup as a fraction
of line height from 0 to 0.2. This opts into multiscale reconstruction of
shadowed areas. On smooth high-contrast signs the web and Flutter adapters
also check for faint compression halos immediately around the lettering.
This extra pass skips protected areas, strong outlines and explicit ink limits.
`surface.inkLimit` (0–255) restricts the initial ink samples
to pixels at least this bright for light ink or at most this bright for dark
ink. It can separate lettering from a midtone object. Keep important lines
outside the face. Use two faces on opposite sides of a divider. The optional
typesetting style `stroke` takes a CSS colour for a rounded outline.

For a relief with a highlight and an opposing shadow, set
`surface.finish = 'engraved'` and a positive `fringe`. The adapters follow
connected light and dark edges while protecting the foreground and
reserving clean samples. Preview the mask before accepting it. The browser
adds a contrasting rim unless the host specifies a custom stroke, colour
or `matchInk: false`. A Flutter host can use `surface.engraved` and
`surface.light` to style the outline inside its existing clip.

For repeated ridges, panel joints or wood grain, set `surface.grain` to
`'vertical'` or `'horizontal'` in the local axes of the face. The browser and
Flutter adapters sample the visible texture from the same row or column,
restore the background lighting separately and only paint the ink mask.
Leave clean material at both ends. Omit this option on random textures,
illustrations or when the direction changes within the face. A seam with
no visible samples still needs manual review.

Reuse the reader across pages in one release. Call `render` on a page change and `reader.invalidate(image)` before reusing a canvas with new pixels. Call `reader.close()` and clear the overlay on teardown. Create a new reader for a revised manifest. Use pages up to 16 megapixels, with up to two megapixels of padded source selections per page. For large catalogs, split by chapter. Cache verified immutable media and packs independently. This module does not migrate editions, straighten curved lettering or publish files.

### Importing an existing lettered edition

For an already translated book with matching page artwork, keep one original per resolution and import the changed pixels. This preserves the publisher's lettering, including custom fonts, as pixels. It also preserves existing mistakes. Retain the masters. Small details may change due to recompression or missed differences. This optional browser path provides no automatic translation or accessible transcript.

Run `python connect/edition.py original.webp translated.webp new-folder` on the author's machine with NumPy and opencv-python-headless in a separate environment. Use trusted, aligned, opaque, 8-bit colour pages of the same size and orientation. Check the pairing and compare the composite with the localized master before approval. A large change requires separate review. The tool writes page.json and, for changed pages, layer.webp. Do not publish drafts or grant access based on a hash alone.

Host each approved record under its page, resolution and language in a trusted manifest. The source and layer fields are SHA-256 of the exact original and atlas bytes. Rectangles contain atlas x, y, width, height and destination x, y in pixels. Keep the base hash independent of the selected translation. Supply Blobs without transcoding. Serve over HTTPS or localhost.

~~~js
import {openEditionPage} from './wordbricks-connect/edition.mjs';
const page = await openEditionPage(originalBlob, trustedSourceHash, canvas);
const status = await page.show(approvedRecord, () => fetchLayerBlob());
if (status === 'invalid' || status === 'unavailable') showOriginalNotice();
await page.show(null); // explicit original
page.close(); // before reusing the canvas
~~~

Draw into a dedicated canvas. An absent record, a failed load or an invalid rectangle leaves the original intact. An empty list of changes returns `unchanged`. A newer selection supersedes a pending request. Cache only verified published assets. Avoid downloading other languages or running OCR while reading.

### Author checks and custom fonts

Call `uncoveredLines(candidates, regions)` from reader.mjs separately for each page, using an independent OCR pass even on partially translated pages. Both lists use the same box units as the visual adapter. Lines less than 65% covered by any one region are candidates for review unless adjacent boxes fully cover the line after a split. Decorative lettering may be flagged and OCR can miss entire lines. Report pages with some text, unresolved candidates and author-reviewed pages separately.

For one balloon pass the author's selected lines in reading order to `mergeLines(lines)`. The new draft requires a new ID, source revision and approval. Keep previous lines for undo. Check the merged rectangle against the art. Use `reviewText({original, translation, confidence, layout, glossary})` for missing text, low OCR confidence, layout warnings and literal, case-sensitive glossary checks. Supply the typeset result as layout and a work-specific list such as `[{term:'Луна', allowed:['Luna']}]`. Check variants and inflections with the author. No automatic replacement or external calls occur.

For two balloons detected as one, use `splitLine(line, {axis, at, reverse, originalAt, textAt})` on a rectangular draft. Choose `x` to separate left and right or `y` to separate top and bottom. Supply the absolute cut position on the 0–10000 page scale. Use `reverse:true` to start on the right or bottom. Set independent UTF-16 offsets in `original` and `text` at grapheme boundaries with `Intl.Segmenter`. Start at 0 for a missing original. Give each result a new ID and review both boxes, including any empty translation. Keep the previous entry for undo.

For automatic drafts, pass `{original,translation,source,locale,automatic:true,glossary}` to `reviewText`. The optional checks flag changed numbers, fragments, suspicious capitalization and some Russian to English possessive changes. They cannot prove that the translation conveys the right meaning. Entries in the glossary use `{term,allowed}` where `allowed` is a list of approved spellings. `modelInput(ocrText,source,glossary)` can reduce stray Cyrillic capitals in the string sent to a local model. Preserve the unmodified text for author review and revision checks.

For new, automatic browser drafts, `await engine.draftLine(original, from, to, {ocr:true, glossary})` returns `{text, adjustments}`. Store the original unchanged. Show adjustments for review before approval. A single approved spelling can be used inside a line. Supply other inflections as separate entries. Multiple permitted spellings trigger checks only. Russian to English drafts can also preserve emphasis and avoid splitting a sentence at a pause. The engine can try one extra local inference for a missing name or a suspect possessive. Ambiguous alignment keeps the first translation. Continue checking fragments, names and meaning with the author. Never pass a manual translation through this step.

The usual `translate` callback remains available. A host that already manages a local Bergamot BatchTranslator can pass it as `translator(catalog, {bergamot})` and remains responsible for closing that instance. Use `platform:null` to disable the browser provider.

Use `reviewLettering(region, layout, {scale:360 / imageWidth})` from the visual module on the prepared region and its typeset result. The default 10 px font and 3 to 1 median contrast are adjustable review hints at that reader width. Pass `ink:[r,g,b]` if overriding the main RGB colour. The estimate omits outlines and cannot judge artistic intent. Inspect `edge-ink` for a protected letter-sized stroke crossing a dialogue border. A drawing can trigger this warning. An empty result is not a guarantee of complete removal. A failed layout returns its original reason.

For editable text, the app owns its fonts and licenses. Register local fonts with the browser, await font loading for the actual script and pass the CSS family list, weight and minimum size in the renderer's style. Test fallback glyphs and metrics before approval. No font downloads are required by the SDK.

For stricter checks pass `faces` instead of a CSS list to `typeset`, `typesetSurface` or the reader style. Provide up to 16 loaded families with synchronous grapheme coverage from your own font metadata. A single face covering all the text wins. Otherwise the browser gets the contributing families in order. If coverage is incomplete the layout returns `{reason:'glyphs', missing}` without painting. The helper checks the coverage you declare. A browser can still substitute fonts at render time.

~~~js
import {letteringFont, typeset} from './wordbricks-connect/visual.mjs';
const faces = loadedProjectFonts.map(({family, coverage}) => ({
  family, hasGlyph: cluster => coverage.has(cluster)
}));
const choice = letteringFont(text, faces);
if (choice.reason) showFontWarning(choice.reason, choice.missing);
else showPreview(typeset(region, text, {faces, minSize: 14}));
~~~
