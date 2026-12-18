// WordBricks Connect. No network or persistent storage in the core.
import {dialogueSegments} from './local.mjs';
export {dialogueSegments};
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
  if (!Array.isArray(pack.entries) || typeof segment.revision!=='string' || !segment.revision) return segment.text;
  const item = pack.entries.find(x => x?.id === segment.id);
  return item?.approved === true && item.revision === segment.revision &&
    typeof item.text==='string' && item.text.trim() ? item.text : segment.text;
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
    if (typeof s.id!=='string' || !s.id || seen.has(s.id)) throw new Error('Duplicate or missing segment ID');
    seen.add(s.id);
    const rev = await revision(source, s.text, s.context);
    const prior = old.get(s.id);
    if (prior?.revision === rev) entries.push({...prior});
    else if (prior?.authored) entries.push({...prior, revision:rev, approved:false});
    else entries.push({id:s.id, revision:rev, approved:false, authored:false,
      text:source === locale ? s.text : await translate(s.text,source,locale,s.context,s.adjacent)});
  }
  return {format, documentId, source, locale, entries};
}

// Opt in to ordering by scene. The effective sense participates in content.v1 revisions.
export async function draftDialogue(document, locale, translate, previous) {
  const segments=dialogueSegments(document.segments,document.source);
  return draft({...document,segments},locale,translate,previous);
}

// The host reads the developer's local sidecar. No page data or model download
// is needed when a reader changes language.
const supported = new Set(['ru','en','fr','uz','de','ja']);
export function contentSettings(value) {
  if(value?.format!=='wordbricks.connect.v1' || value.platform!=='Web' ||
     Object.keys(value).length!==4 || !supported.has(value.source) ||
     !Array.isArray(value.languages) || !value.languages.length ||
     value.languages.length>=supported.size ||
     value.languages.some(lang=>!supported.has(lang)) ||
     new Set([value.source,...value.languages]).size!==value.languages.length+1)
    throw new TypeError('Invalid project content settings');
  return Object.freeze({format:value.format, platform:'Web', source:value.source,
    languages:Object.freeze([...value.languages])});
}

// Explicit authoring hook, e.g. once after selecting a document. Do not start
// model work on page views. Publish only after review by the author.
export async function draftLanguages(document, config, translate, previous={}) {
  const {source,languages}=contentSettings(config);
  if(document.source!==source) throw new TypeError('Unexpected source language');
  const result={};
  for(const locale of languages)
    result[locale]=await draftDialogue(document,locale,translate,previous[locale]);
  return result;
}

export function readLanguage(config, editions, documentId, locale, segment) {
  const {source,languages}=contentSettings(config);
  if(!languages.includes(locale) || editions?.[locale]?.source!==source) return segment.text;
  return read(editions[locale],documentId,locale,segment);
}
