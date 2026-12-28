// Build-time only. The product chooses its source, target locales and reviewed references.
import { sharedTerms, uiPhrases } from './expressions.mjs';
import { translateText, editText, approveText, readText, invalidContent, parameterLayout, languageRegistry } from './text.mjs';

const supported = new Set(languageRegistry.languages.filter(row => row.ui === 'catalog').map(row => row.code));
const record = row => row && typeof row === 'object' && !Array.isArray(row);

function terms(id) {
  if (Object.hasOwn(sharedTerms, id)) return sharedTerms[id];
  const key = /^catalog\.\d+$/u.test(id) ? id.slice(8) : id.startsWith('ui.') ? id.slice(3) : '';
  if (key && [...supported].every(code => Object.hasOwn(uiPhrases[code], key))) {
    return Object.fromEntries([...supported].map(code => [code, uiPhrases[code][key]]));
  }
  throw new Error('Unknown shared meaning: ' + id);
}

export async function compileCatalog(reviewed, {source, locales}) {
  if (!record(reviewed) || !Array.isArray(locales) || !locales.includes(source) ||
      locales.length !== new Set(locales).size || locales.some(code => !supported.has(code))) {
    throw new Error('Expected unique supported languages including the original');
  }
  const catalog = Object.create(null);
  const cache = new Map();
  let matches = 0, authored = 0;
  async function resolve(key, item) {
    // Local references point directly to authored rows. Only an explicit
    // shared: ID may read an SDK meaning, never a similarly spelled caption.
    if (typeof item === 'string' && !item.startsWith('shared:')) {
      if (!Object.hasOwn(reviewed, item) || !record(reviewed[item])) throw new Error('Missing local reference: ' + item);
      return resolve(item, reviewed[item]);
    }
    const ref = typeof item === 'string';
    if (ref && cache.has(item)) {
      matches += locales.length - 1;
      return cache.get(item);
    }
    const row = ref ? terms(item.slice(7)) : item;
    const text = row?.[source];
    if (!record(row) || typeof text !== 'string' || invalidContent(text) || !text.trim()) {
      throw new Error('Missing or invalid source: ' + key);
    }
    const result = { [source]: text };
    for (const target of locales) {
      if (target === source) continue;
      const input = { key, source, target, text };
      const suggestion = await translateText(input);
      const exact = row[target] === '@sdk';
      const label = key + '/' + target;
      if (exact && suggestion.status !== 'draft') throw new Error('Missing SDK phrase: ' + label);
      const value = exact ? suggestion.text : row[target];
      if (typeof value !== 'string' || invalidContent(value) || !value.trim() ||
          parameterLayout(text) !== parameterLayout(value)) {
        throw new Error('Missing translation or incompatible parameters: ' + label);
      }
      const approved = approveText(exact ? suggestion : editText(suggestion, value));
      if (await readText(approved, input) !== value) throw new Error('Connect rejected: ' + label);
      result[target] = value;
      if (ref || exact) matches++;
      else authored++;
    }
    if (ref) cache.set(item, result);
    return result;
  }
  for (const [key, item] of Object.entries(reviewed)) {
    if (!/^[a-zA-Z]\w*(?:\.[a-zA-Z]\w*(?:-\w+)*)+$/u.test(key)) throw new Error('Invalid key: ' + key);
    const translations = await resolve(key, item);
    const [group, ...path] = key.split('.');
    const section = catalog[group] ??= Object.create(null);
    for (const code of locales) {
      let node = section[code] ??= Object.create(null);
      for (const part of path.slice(0, -1)) {
        node = node[part] ??= Object.create(null);
        if (!record(node)) throw new Error('Key collision: ' + key);
      }
      if (Object.hasOwn(node, path.at(-1))) throw new Error('Key collision: ' + key);
      node[path.at(-1)] = translations[code];
    }
  }
  return { catalog, matches, authored };
}

/** Offline, build-time validation. A preview never changes the site's public locales. */
export async function siteCatalog({ reviewed, source, locales, preview = [], output, write = false }) {
  const { readFile, writeFile, rename, unlink } = await import('node:fs/promises');
  const result = await compileCatalog(reviewed, { source, locales });
  if (preview.length) {
    await compileCatalog(reviewed, { source, locales: [source, ...preview.filter(tag => !locales.includes(tag))] });
  }
  const bytes = JSON.stringify(result.catalog, null, 2) + '\n';
  if (write) {
    const tmp = new URL(output.href + '.' + process.pid + '.tmp');
    await writeFile(tmp, bytes, { flag: 'wx' });
    try { await rename(tmp, output); } catch (error) { await unlink(tmp); throw error; }
  } else if ((await readFile(output, 'utf8')).replaceAll('\r\n', '\n') !== bytes) {
    throw new Error('Stale WordBricks catalog. Run npm run i18n:update and review the diff.');
  }
  console.log('WordBricks', locales.join('/'), { keys: Object.keys(reviewed).length,
    matches: result.matches, authored: result.authored, preview });
}
