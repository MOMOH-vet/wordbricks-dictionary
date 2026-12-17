// WordBricks Connect. No network or persistent storage in the core.
export const format = 'wordbricks.content.v1';
export function phrase(catalog, locale, source, authored) {
  return authored ?? catalog[locale]?.[source] ?? source;
}
export async function revision(source, text, context = '') {
  const bytes = new TextEncoder().encode(JSON.stringify([source, text, context]));
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    b => b.toString(16).padStart(2,'0')).join('');
}
export function read(pack, documentId, locale, segment) {
  if (pack?.format !== format || pack.documentId !== documentId || pack.locale !== locale)
    return segment.text;
  const item = pack.entries.find(x => x.id === segment.id);
  return item?.approved === true && item.revision === segment.revision &&
    item.text?.trim() ? item.text : segment.text;
}
// A changed manual edit is retained for review, never silently overwritten.
export async function draft({documentId, source, segments}, locale, translate, previous) {
  const old = new Map();
  if (previous?.format === format && previous.documentId === documentId &&
      previous.source === source && previous.locale === locale) {
    for (const entry of previous.entries) old.set(entry.id, entry);
  }
  const entries = [], seen = new Set();
  for (const s of segments) {
    if (!s.id || seen.has(s.id)) throw new Error('Duplicate or missing segment ID');
    seen.add(s.id);
    const rev = await revision(source, s.text, s.context);
    const prior = old.get(s.id);
    if (prior?.revision === rev) entries.push({...prior});
    else if (prior?.authored) entries.push({...prior, revision:rev, approved:false});
    else entries.push({id:s.id, revision:rev, approved:false, authored:false,
      text:source === locale ? s.text : await translate(s.text,source,locale,s.context)});
  }
  return {format, documentId, source, locale, entries};
}
