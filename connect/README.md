# WordBricks Connect

Use local packages from a reviewed checkout. No API key, desktop process or contributor account is required.

- Web — install the local path to `connect/web` with npm. Import `draft`, `read` and `phrase` from `@wordbricks/connect`. For a browser translator use `localTranslator` from `@wordbricks/connect/local`. Check device and language support at runtime.
- Flutter — add `wordbricks_connect` as a path dependency pointing to `connect/flutter`. Import `package:wordbricks_connect/wordbricks_connect.dart`.
- Unity — select Add package from disk in Package Manager and choose `connect/unity/package.json`. Deserialize a Pack using JsonUtility. The namespace is WordBricksConnect.

The optional browser engine includes OCR and a fallback for ru, en and fr. To install from a separate tooling directory, install the exact npm dependencies and copy the result to a public asset directory. Keep the worker paths and license files. Serve mjs as JavaScript and wasm as application/wasm. Use HTTPS or localhost.

```sh
npm install --ignore-scripts --save-exact @browsermt/bergamot-translator@0.4.9 tesseract.js@6.0.1 tesseract.js-core@6.1.2 @tesseract.js-data/rus@1.0.0 @tesseract.js-data/eng@1.0.0 @tesseract.js-data/fra@1.0.0
node /path/to/connect/web/install-models.mjs /path/to/public/wordbricks
```

Import `translator(catalog)` and `recognize(canvas, language)` from the exported engine.mjs on user request. Call `await engine.close()` when finished. The language files download on demand. Browser support and first-use downloads vary. No content is sent to the model host. Use the browser workflow on mobile or supply local Device and Fallback callbacks in Dart and C#. Native clients do not bundle neural models.

## Content v1

The authoring host supplies documentId, source language, and segments with unique stable id, text and optional context. draft() takes that document, locale, a local translation callback and an optional previous pack. It produces a UTF-8 JSON object with format wordbricks.content.v1, documentId, source, locale and entries. Each entry has id, revision (lowercase SHA-256 hex of UTF-8 JSON.stringify([source,text,context || ''])), text, approved and authored flags. Keep coordinates and media identity in the host. Mark human corrections authored. Only an explicit author decision may approve a translation. Publish only approved entries, verify source revision, keep drafts private, and invalidate cached translations when the source changes. The reader returns the original if no approved match exists. Never import reader content into the shared UI catalog.

### Desktop installer

Under **Локализация → Выбрать проект**, enable **WordBricks Connect** and check the detected platform. The desktop app copies a client and its license next to the project. It will not run project scripts, change package manifests or overwrite a diverging installation. Leave the option off to keep the current installation unchanged. For an upgrade, move the existing client aside first and review custom changes before merging them.

| Target | Entry point after installation |
| --- | --- |
| Web | `import {localTranslator} from './wordbricks-connect/local.mjs'` |
| Flutter | `import 'wordbricks_connect/wordbricks_connect.dart';` from lib/main.dart |
| Unity | Embedded package under `Packages/uz.vet-ka.wordbricks.connect`, namespace `WordBricksConnect` |

Applications provide their text or page elements and call the adapter. The optional Web OCR and Bergamot files still require the dependencies and asset export described above. Export into a separate public directory. With a custom runtime, keep the client and omit those assets. Browser model caching stores checksum-verified language files only.

### Dialogue

Edit `connect/expressions.json` and run `python tools/build_expressions.py` from the source checkout. Rows contain Russian, English, French and optionally an exact sense identifier. Keep each direction unambiguous. Punctuation matters. Whole lines match before device inference after project lookups. Pass `planet` or `ceasefire` for the two meanings of «мир». Missing context falls through to the local provider. Author corrections belong to the host project's private drafts.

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

### Author review

The host renders a PDF page or image to a canvas. It supplies an empty container, a handler to add a draft and a handler to highlight a rectangle. Enable the optional browser assets first. Old calls without review mode still return an array. Only candidates already detected by OCR can be recovered here. Keep manual selection available for missing boxes.

~~~js
import {recognize, reviewPanel} from './wordbricks-connect/engine.mjs';
const {lines, candidates} = await recognize(canvas, 'ru', {review:true});
for (const line of lines) addDraft(line);
reviewPanel(container, candidates, {locate:highlightBox, accept:addDraft});
~~~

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
