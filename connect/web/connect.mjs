// WordBricks Connect. No network or persistent storage in the core.
import {languageRegistry,readText,revision,translateText} from './text.mjs';
export * from './text.mjs';
import {dialogueSegments} from './local.mjs';
export {dialogueSegments};
export const format = 'wordbricks.content.v1';
export function phrase(catalog, locale, source, authored) {
  return authored ?? catalog[locale]?.[source] ?? source;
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
const supported = new Set(languageRegistry.languages.map(row=>row.code));
export function contentSettings(value) {
  const selected=value?.languageSelection;
  if(value?.format!=='wordbricks.connect.v1' || value.platform!=='Web' ||
     !supported.has(value.source) ||
     !Array.isArray(value.languages) || !value.languages.length ||
     value.languages.length>=supported.size ||
     value.languages.some(lang=>!supported.has(lang)) ||
     new Set([value.source,...value.languages]).size!==value.languages.length+1 ||
     (Object.keys(value).length!==4 && !(Object.keys(value).length===6 &&
       selected?.mode==='all' && Object.keys(selected).length===2 && Array.isArray(selected.manual) &&
       new Set(selected.manual).size===selected.manual.length &&
       selected.manual.every(code=>value.languages.includes(code)) &&
       typeof value.adapterSha256==='string' && /^[a-f0-9]{64}$/u.test(value.adapterSha256))))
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

// One field during ingestion. Never extend the developer's selection from the
// registry. A previous review belongs to its language and stable field key.
export async function prepareText(config,{text,key='',names=[],previous={},translate}) {
  const {source,languages}=contentSettings(config);
  const rows={};
  for(const target of languages)
    rows[target]=await translateText({text,key,names,source,target,previous:previous[target],translate});
  return rows;
}

export function readProjectText(config,rows,{text,target,key=''}) {
  const {source,languages}=contentSettings(config);
  return languages.includes(target) ? readText(rows?.[target],{text,source,target,key}) : Promise.resolve(text);
}

// A flat list of text.v1 entries also works with Unity's JsonUtility. Never
// publish an arbitrary project object or include missing or unreviewed rows.
export async function exportTexts(config,fields,rows) {
  const settings=contentSettings(config),entries=[];
  for(const [key,text] of Object.entries(fields)) {
    if(!key.trim() || typeof text!=='string') throw new TypeError('Invalid text field');
    if(!Object.hasOwn(rows,key)) continue;
    for(const target of settings.languages) {
      const row=rows[key]?.[target];
      if(!row?.approved) continue;
      const {format,source,revision,approval}=row;
      const item={format,source,target:row.target,key:row.key,revision,text:row.text,
        approval,approved:row.approved,authored:true,status:'authored'};
      if(await readText(item,{key,text,source:settings.source,target})!==text) entries.push(item);
    }
  }
  return {entries};
}

export function openTexts(archive) {
  if(!Array.isArray(archive?.entries)) throw new TypeError('Expected Connect text entries');
  const rows=Object.create(null);
  for(const row of archive.entries) {
    if(row?.format!=='wordbricks.text.v1' || typeof row.key!=='string' || !row.key.trim() ||
       typeof row.text!=='string' || !supported.has(row.source) || !supported.has(row.target) ||
       row.source===row.target) throw new TypeError('Invalid Connect text entry');
    const targets=rows[row.key]??=Object.create(null);
    if(Object.hasOwn(targets,row.target)) throw new TypeError('Duplicate Connect text entry');
    targets[row.target]={...row};
  }
  return rows;
}

// Private work only. Retain edits when the developer temporarily disables a
// language. The active batch and the reader export stay limited to the selection.
export function saveTexts(rows,{previous={}}={}) {
  const entries=[];
  for(const [key,targets] of Object.entries(rows)) {
    const source=Object.values(targets)[0]?.source;
    for(const [target,row] of Object.entries(targets)) {
      if(row?.source!==source || row?.key!==key || row?.target!==target)
        throw new TypeError('Mismatched Connect text entry');
      entries.push({...row});
    }
    if(!Object.hasOwn(previous,key)) continue;
    for(const [target,row] of Object.entries(previous[key]??{})) {
      if(!Object.hasOwn(targets,target) && row?.source===source && row?.key===key &&
         row?.target===target && (row.authored===true || row.approved===true))
        entries.push({...row});
    }
  }
  openTexts({entries});
  return {entries};
}

// Group fields by target so that the model is loaded once per chapter, not
// once per balloon. Statistics cover only this pass and contain no text.
export async function prepareTexts(config,fields,{names=[],previous={},translate,signal}={}) {
  const {source,languages}=contentSettings(config);
  if(!fields || typeof fields!=='object' || Array.isArray(fields) || !Array.isArray(names))
    throw new TypeError('Expected keyed fields and names');
  names=[...names];
  const items=Object.entries(fields);
  if(items.some(([k,v])=>!k.trim() || typeof v!=='string')) throw new TypeError('Invalid text field');
  const rows=Object.fromEntries(items.map(([k])=>[k,{}])),coverage={};
  const policy=JSON.stringify([languageRegistry.revision,...names]);
  for(const target of languages) {
    const count=coverage[target]={total:items.length,attempted:0,authored:0,reused:0,
      library:0,model:0,provider:0,original:0,missing:0};
    for(const [key,text] of items) {
      signal?.throwIfAborted();
      const old=Object.hasOwn(previous,key)?previous[key]?.[target]:null;
      const stamp=value=>revision(policy,JSON.stringify([source,target,key,text]),value);
      if(old?.format==='wordbricks.text.v1' && old.source===source && old.target===target && old.key===key &&
         old.status==='draft' && !old.approved && !old.authored && typeof old.text==='string' &&
         old.draftRevision===await stamp(old.text)) {
        rows[key][target]={...old};
        count.reused++;
        continue;
      }
      let method='library';
      const infer=async(...args)=>{
        const output=await translate?.(...args);
        method=output?.method==='model' ? 'model' : 'provider';
        return output;
      };
      const row=await translateText({source,target,text,key,names,previous:old,translate:infer});
      signal?.throwIfAborted();
      if(row.authored) count.authored++;
      else {
        count.attempted++;
        if(row.status==='draft') {
          row.draftRevision=await stamp(row.text);
          const clean=s=>s.trim().replace(/\s+/gu,' ').toLowerCase();
          if(clean(row.text)===clean(text)) count.original++;
          else count[method]++;
        } else count[row.unchanged?'original':'missing']++;
      }
      rows[key][target]=row;
    }
    count.fraction=count.attempted?(count.model+count.library+count.provider)/count.attempted:null;
  }
  return {rows,coverage};
}
