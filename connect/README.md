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
