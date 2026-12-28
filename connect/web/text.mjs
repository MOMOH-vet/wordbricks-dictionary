import {parameterSource,contactSource,expressionValue,spelling,languageCues,languageRegistry,languageAliases,uiPhrases} from './expressions.mjs';
import {quantity,templateValue} from './local.mjs';
export {languageRegistry};

// Match %% first so that %%s does not turn into a substitution.
export const parameterPattern=new RegExp(parameterSource,'gu');
export async function revision(source, text, context = '') {
  const bytes = new TextEncoder().encode(JSON.stringify([source, text, context]));
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    b => b.toString(16).padStart(2,'0')).join('');
}

// The registry lists capabilities of the SDK, never what a device installed.
function immutable(value) {
  if(value && typeof value==='object') {
    Object.values(value).forEach(immutable);
    Object.freeze(value);
  }
}
immutable(languageRegistry);
const codes=new Set(languageRegistry.languages.map(row=>row.code));
const tags=new Map(Object.entries(languageAliases));
export function languageCode(value) {
  const tag=typeof value==='string'?value.toLowerCase().replaceAll('_','-'):'';
  const regional=/^([a-z]{2,3}(?:-[a-z]{4})?)-(?:[a-z]{2}|[0-9]{3})$/u.exec(tag);
  return tags.get(tag) ?? (regional && tags.get(regional[1])) ?? null;
}

export function languagePair(from,to) {
  const a=languageCode(from),b=languageCode(to);
  return languageRegistry.pairs.find(row=>row.from===a && row.to===b)??null;
}

export function languagesFor(source,{feature='text'}={}) {
  if(!['ui','text','ocr'].includes(feature)) return [];
  return languageRegistry.languages.filter(({code})=>{
    const pair=languagePair(source,code);
    return pair && (feature==='ui' ? pair.ui==='catalog' : pair[feature]!=='none');
  });
}

const normalize=s=>s.trim().replace(/\s+/gu,' ').toLowerCase();
const word=/[\p{L}\p{M}]+/gu;
const contacts=new RegExp(contactSource,'iu');
function parts(text,names) {
  if(typeof text!=='string' || !Array.isArray(names) || names.length>512 ||
      names.some(v=>typeof v!=='string' || !v.trim() || v.length>128))
    throw new TypeError('Expected text and a list of protected names');
  const patterns=[contacts.source,parameterPattern.source,...[...new Set(names)]
    .sort((a,b)=>b.length-a.length).map(s=>s.replace(/[.*+?^$()|[\]{}\\]/g,'\\$&'))];
  // Only a translatable span can reach the caller's local provider. This
  // avoids relying on a model to echo a special token, name or phone number.
  return text.split(new RegExp('('+patterns.join('|')+')','giu'));
}

const cues=Object.entries(languageCues).map(([code,line])=>[code,new Set(line.split(' '))]);
const uiIds=new Map([...codes].map(code=>{
  const ids=new Map();
  for(const [id,text] of Object.entries(uiPhrases[code])) {
    const key=spelling(normalize(text));
    ids.set(key,ids.has(key)?null:id);
  }
  return [code,ids];
}));
function single(text,from,to,allowUI) {
  const term=normalize(text);
  const id=allowUI && uiIds.get(from)?.get(spelling(term));
  if(id) return templateValue(text,uiPhrases[to][id]);
  if(!term.includes('|')) return templateValue(text,expressionValue(from,to,'',term))??quantity(term,from,to);
}

// Mirror Flutter. Only combine complete library matches and preserve the
// separators (including emoji). Never produce a partially translated span.
function exact(text,from,to,allowUI=true) {
  const first=single(text,from,to,allowUI);
  if(first!=null || text.length>1024 || !/[.!?。！？\n]/u.test(text) ||
      /[{}|@<>\/%]/u.test(text)) return first;
  const input=text.trim();
  let output='',pos=0,count=0;
  for(const match of input.matchAll(/[\p{L}\p{N}][^.!?。！？\n]*[.!?。！？]?/gu)) {
    const sentence=match[0].replace(/[^\p{L}\p{M}\p{N}.!?。！？]+$/u,'');
    if(sentence===input || ++count>16) return;
    const value=single(sentence,from,to,false);
    if(value==null) return;
    output+=input.slice(pos,match.index)+value;
    pos=match.index+sentence.length;
  }
  if(count) return output+input.slice(pos);
}

// Unknown and mixed inputs stay original. Script alone cannot distinguish
// Latin languages or Japanese from a Chinese-only title.
function identify(spans) {
  const text=normalize(spans.filter((_,i)=>i%2===0).join(' '));
  if(!text || !/\p{L}/u.test(text)) return null;
  const matching=[...codes].filter(code=>exact(text,code,code==='ru'?'en':'ru')!=null);
  if(matching.length) return matching.length===1?matching[0]:null;
  const latin=/\p{Script=Latin}/u.test(text), cyrillic=/\p{Script=Cyrillic}/u.test(text);
  const kana=/[ぁ-ヿ]/u.test(text);
  if(Number(latin)+Number(cyrillic)+Number(kana)>1) return null;
  if(kana) return 'ja';
  if(/\p{Script=Han}/u.test(text)) return null;
  const tokens=new Set(text.match(word)??[]);
  const hits=new Set(cues.filter(([,values])=>[...tokens].some(t=>values.has(t))).map(([code])=>code));
  if(/[әғқңөұүһі]/u.test(text)) hits.add('kk');
  if(/[ёыэъ]/u.test(text) && !hits.has('kk')) hits.add('ru');
  if(/[äöüß]/u.test(text)) hits.add('de');
  if(/[àâçèéêëîïôœùûÿ]/u.test(text)) hits.add('fr');
  if(/[og]['‘’ʻʼ]/u.test(text)) hits.add('uz');
  return hits.size===1?[...hits][0]:null;
}
export function detectSource(text,{names=[]}={}) {
  return identify(parts(text,names));
}

const textFormat='wordbricks.text.v1';
function textEdition(row) {
  return JSON.stringify([row.format,row.source,row.target,row.key,row.revision,row.text]);
}

// Named slots may move. The order of markup and positional arguments matters.
function formatting(text,{ignoreLiteralPercent=false}={}) {
  const fixed=[],movable=[];
  for(const slot of text.match(parameterPattern)??[]) {
    if(ignoreLiteralPercent && slot==='%%') continue;
    (slot.startsWith('{') || /^%[0-9]+\$/.test(slot)?movable:fixed).push(slot);
  }
  return JSON.stringify([fixed,movable.sort()]);
}
export {formatting as parameterLayout};

// Allow tabs and line breaks in prose and subtitles. Reject damaged Unicode
// before producing revisions, approvals or a request to a local provider.
export const invalidContent=text=>typeof text!=='string' ||
  /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\ufffd\p{Cs}]/u.test(text);

// The app pins the digest of a complete Localizer subset. It can include a
// script-specific language even if no translation model exists for that pair.
export async function openLabels(bytes, expectedSha256) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength > 4194304)
    throw new TypeError('Invalid label bytes');
  const raw = new Uint8Array(bytes);
  const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', raw)),
    b => b.toString(16).padStart(2, '0')).join('');
  if (hash !== expectedSha256) throw new Error('Label pack checksum mismatch');
  const doc = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
  const text = value => !invalidContent(value) && value.trim();
  if (doc?.format !== 'wordbricks.labels.v1' || !text(doc.source) ||
      !Array.isArray(doc.languages) || !doc.languages.length ||
      !Array.isArray(doc.entries) || !doc.entries.length) throw new Error('Invalid label pack');
  const languages = new Map(), rows = new Map();
  for (const item of doc.languages) {
    if (!text(item?.locale) || !text(item.nativeName) || item.locale === doc.source ||
        languages.has(item.locale)) throw new Error('Invalid label language');
    languages.set(item.locale, languages.size);
  }
  for (const row of doc.entries) {
    if (!text(row?.key) || !text(row.id) || !text(row.original) || rows.has(row.key) ||
        !Array.isArray(row.values) || row.values.length !== languages.size ||
        !row.values.every(value => text(value) && formatting(value) === formatting(row.original)))
      throw new Error('Incomplete label pack');
    rows.set(row.key, row);
  }
  immutable(doc.languages);
  return Object.freeze({
    source: doc.source, languages: doc.languages,
    read(key, original, target, {meaning, authored} = {}) {
      if (authored != null) return authored;
      const row = rows.get(key);
      if (!row || row.original !== original || (meaning != null && row.id !== meaning)) return original;
      return languages.has(target) ? row.values[languages.get(target)] : original;
    },
  });
}

export function editText(row,text) {
  if(row?.format!==textFormat || typeof text!=='string' || !row.source || row.source===row.target)
    throw new TypeError('Expected a translation');
  const result={...row,text,authored:true,approved:false,status:'authored'};
  delete result.approval;
  delete result.unchanged;
  delete result.draftRevision;
  return result;
}
export function approveText(row) {
  if(row?.format!==textFormat || !row.source || row.source===row.target ||
      !['authored','draft','review'].includes(row.status) || !row.text?.trim())
    throw new TypeError('Expected translated text');
  return {...editText(row,row.text),approved:true,approval:textEdition(row)};
}

// Reading an edition never starts a translator. Bind the result to the original,
// project languages and stable key, even after a JSON round trip.
export async function readText(row,{text,source,target,key=''}) {
  if(row) row={...row};
  if(!row || row.format!==textFormat || !languagePair(source,target) ||
     row.source!==source || row.target!==target || row.key!==key ||
     row.approved!==true || typeof row.text!=='string' || !row.text.trim() ||
     row.approval!==textEdition(row) || formatting(row.text)!==formatting(text)) return text;
  return row.revision===await revision(source,text,JSON.stringify([textFormat,target,key]))
    ? row.text : text;
}

export async function translateText({text,target,source,names=[],key='',previous,translate}) {
  const spans=parts(text,names);
  const from=source==null?identify(spans):languageCode(source),to=languageCode(target);
  if(!to || typeof key!=='string' || (source!=null && !from) ||
     (translate!=null && typeof translate!=='function')) throw new TypeError('Invalid text settings');
  const rev=await revision(from,text,JSON.stringify([textFormat,to,key]));
  const result={format:textFormat,source:from,target:to,key,revision:rev,text,
    status:'unknown',authored:false,approved:false,registryVersion:languageRegistry.version,
    registryRevision:languageRegistry.revision};
  if(!from) return result;
  if(from===to) return {...result,status:'source'};
  if(previous?.format===textFormat && previous.source===from && previous.target===to &&
     previous.key===key && typeof previous.text==='string' &&
     (previous.authored===true || previous.approved===true)) {
    const current=previous.revision===rev;
    const approved=current && previous.approved===true && previous.approval===textEdition(previous) &&
      formatting(previous.text)===formatting(text);
    const review=!current || previous.status==='review' || (previous.approved===true && !approved);
    return {...result,text:previous.text,status:review?'review':'authored',authored:true,approved,
      ...(approved?{approval:previous.approval}:{})};
  }
  const missing={...result,status:'unavailable'};
  const translated=[];
  // An exact local template can reorder parameters without exposing values.
  const whole=exact(text,from,to);
  if(whole && !contacts.test(text) &&
     !names.some(name=>text.toLowerCase().includes(name.toLowerCase()))) {
    return {...result,text:text.replace(text.trim(),()=>whole),status:'draft'};
  }
  for(const [i,span] of spans.entries()) {
    if(i%2 || !/\p{L}/u.test(span)) {translated.push(span);continue;}
    const input=span.trim();
    // A fragment beside a protected name or parameter is not a UI label.
    let value=exact(input,from,to,false);
    if(value==null) {
      try {value=await translate?.(input,from,to,'');}
      catch(error) {if(error?.name==='AbortError') throw error;return missing;}
      if(typeof value==='object') value=value?.text;
      if(typeof value==='string' && normalize(value)===normalize(input)) return {...missing,unchanged:true};
      if(typeof value!=='string' || !value.trim() ||
          contacts.test(value) || value.match(parameterPattern)) return missing;
    }
    translated.push(span.replace(input,()=>value.trim()));
  }
  const output=translated.join('');
  return output===text?{...missing,unchanged:true}:{...result,text:output,status:'draft'};
}
