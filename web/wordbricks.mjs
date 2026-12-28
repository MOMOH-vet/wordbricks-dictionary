// Web, WebView and JavaScript games. Static data only. Call from a secure context.
const sha256 = async data => {
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
};

// The game bundles its own trusted manifest. No requests are made by this adapter.
export async function loadGame(index, id, read) {
  if (index?.format !== 'wordbricks.game.project.v1' || !Array.isArray(index.packs) ||
      !index.packs.length || index.packs.length > 512 || typeof id !== 'string' ||
      !/^[a-z]{2}-[a-z]{2}(?:-l[1-9][0-9]{0,2})?(?:-d[123])?$/.test(id)) throw Error('Invalid game index');
  const items = index.packs.filter(p => p?.id === id);
  if (items.length !== 1) throw Error('Missing or duplicate game pack');
  const {byteCount, sha256: hash, pairCount, file} = items[0];
  const selection = {...items[0].selection};
  const expected = selection.source + '-' + selection.target +
    (selection.length == null ? '' : '-l' + selection.length) +
    (selection.difficulty == null ? '' : '-d' + selection.difficulty);
  const {edition, catalogVersion} = index;
  if (expected !== id || file !== 'wordbricks-' + id + '.json' || !Number.isInteger(byteCount) ||
      byteCount <= 0 || byteCount > 4194304) throw Error('Invalid game resource');
  const raw = await read(file);
  if (!(raw instanceof ArrayBuffer || raw instanceof Uint8Array) ||
      raw.byteLength !== byteCount) throw Error('Wrong game pack size');
  const bytes = new Uint8Array(raw instanceof ArrayBuffer ? raw.slice(0) : raw);
  if (await sha256(bytes) !== hash) throw Error('Game pack checksum mismatch');
  const data = JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(bytes));
  if (data?.format !== 'wordbricks.game.v1' || !edition || data.edition !== edition ||
      !catalogVersion || data.catalogVersion !== catalogVersion || !data.selection ||
      ['source','target','length','difficulty'].some(k => data.selection[k] !== selection[k]) ||
      !Array.isArray(data.pairs) || !pairCount || data.pairCount !== pairCount ||
      data.pairs.length !== pairCount) throw Error('Wrong game pack');
  return data;
}

export class WordBricks {
  #ticket = 0;
  #active = new Map();
  #catalog;
  #keys;
  #hashes;
  #bundled;
  #names;
  #edits = new Map();
  #selected;
  constructor(config) {
    if (config.format !== 'wordbricks.phrases.v1' || config.revision !== 'v1' ||
        !/^[a-f0-9]{40}$/.test(config.catalog)) throw Error('Invalid WordBricks catalog');
    this.source = config.source;
    for (const row of config.overrides ?? []) {
      if (row.source === this.source)
        this.#edits.set(JSON.stringify([row.locale, row.id, row.original]), row.value);
    }
    this.#catalog = config.catalog;
    this.#keys = new Map(config.originals.map(row => [row.value, row.id]));
    this.#hashes = new Map(config.languages.map(row => [row.locale, row.sha256]));
    this.#bundled = new Map(config.languages.filter(row => row.bundled != null)
      .map(row => [row.locale, row.bundled]));
    this.#names = new Map(config.languages.map(row =>
      [row.locale, new Map((row.names ?? []).map(n => [n.id, n.value]))]));
    this.locales = [this.source, ...this.#hashes.keys()];
  }
  text(original, authored) {
    if (this.#selected != null && authored != null) return authored;
    return this.get('', original);
  }
  get(id, original) {
    const edit = this.#edits.get(JSON.stringify([this.#selected, id, original]));
    if (edit != null) return edit;
    if (id.startsWith('name_')) return this.name(original);
    return (id ? this.get('', original) : this.#active.get(this.#keys.get(original))) ?? original;
  }
  name(original) {
    return this.#edits.get(JSON.stringify([this.#selected, '', original]))
      ?? this.#names.get(this.#selected)?.get(original) ?? original;
  }
  async select(locale, download = globalThis.fetch) {
    const ticket = ++this.#ticket;
    this.#active.clear();
    this.#selected = null;
    if (locale === this.source) return true;
    const hash = this.#hashes.get(locale);
    if (!/^[a-z]{2,3}(?:-[A-Z][a-z]{3})?$/.test(locale) || !/^[a-f0-9]{64}$/.test(hash)) return false;
    const url = 'https://raw.githubusercontent.com/MOMOH-vet/wordbricks-dictionary/'
      + this.#catalog + '/catalog/v1/' + locale + '.json';
    const valid = async response => {
      if (!response?.ok || !response.body) return null;
      const reader = response.body.getReader();
      const parts = [];
      let size = 0;
      for (;;) {
        const {done, value} = await reader.read();
        if (done) break;
        size += value.length;
        if (size > 4194304) { await reader.cancel(); return null; }
        parts.push(value);
      }
      const data = await new Blob(parts).arrayBuffer();
      return await sha256(data) === hash ? data : null;
    };
    try {
      let cache, data;
      if (this.#bundled.has(locale)) {
        const raw = this.#bundled.get(locale);
        if (typeof raw !== 'string' || raw.length > 4194304) return false;
        data = await valid(new Response(raw));
        if (!data) return false;
      } else try {
        cache = await globalThis.caches?.open('wordbricks-phrases-v1');
        data = await valid(await cache?.match(url));
      } catch { /* private browsing */ }
      if (ticket !== this.#ticket) return false;
      if (!data) {
        const response = await download(url, {credentials: 'omit', redirect: 'error',
          referrerPolicy: 'no-referrer', signal: AbortSignal.timeout(12000)});
        data = await valid(response);
        if (!data) return false;
        try { await cache?.put(url, new Response(data)); } catch { /* full cache */ }
      }
      if (ticket !== this.#ticket) return false;
      const pack = JSON.parse(new TextDecoder().decode(data));
      if (pack.revision !== 'v1' || pack.locale !== locale) return false;
      this.#active = new Map(pack.items.map(row => [row.id, row.value]));
      this.#selected = locale;
      return true;
    } catch { return false; }
  }
}
