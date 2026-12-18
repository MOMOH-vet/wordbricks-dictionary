import {expressions,languageCues,languageRegistry,uiPhrases} from './expressions.mjs';
export {languageRegistry};

// Match %% first so that %%s does not turn into a substitution.
export const parameterPattern=/\{\{[\p{L}\p{N}_.-]+\}\}|\{[\p{L}\p{N}_.-]+\}|%%|%(?:\d+\$)?[-+#0']*(?:\d+|\*(?:\d+\$)?)?(?:\.(?:\d+|\*(?:\d+\$)?)?)?(?:hh|ll|[hljztL])?[diuoxXfFeEgGaAcCsSp@]/gu;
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
const languageCode=value=>{
  const code=typeof value==='string'?value.toLowerCase().split(/[-_]/,1)[0]:'';
  return codes.has(code)?code:null;
};

export function languagePair(from,to) {
  const a=languageCode(from),b=languageCode(to);
  return languageRegistry.pairs.find(row=>row.from===a && row.to===b)??null;
}

export function languagesFor(source,{feature='text'}={}) {
  if(!['ui','text','ocr'].includes(feature)) return [];
  return languageRegistry.languages.filter(({code})=>{
    const pair=languagePair(source,code);
    return pair && pair[feature]!=='none';
  });
}

const normalize=s=>s.trim().replace(/\s+/gu,' ').toLowerCase();
const word=/[\p{L}\p{M}]+/gu;
const contacts=/(?:https?:\/\/|www\.|mailto:|tel:)[^\s<>"']+|[\p{L}\p{N}_.%+-]{1,128}@[\p{L}\p{N}.-]+|@[\p{L}\p{N}_.-]+|(?:\+?\d|\(\d)[\d\s().-]{4,}\d|(?:[\p{L}\p{N}-]{1,63}\.)+[\p{L}]{2,24}(?:\/[^\s<>"']*)?/iu;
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
const uiIds=new Map([...codes].map(code=>[code,
  new Map(Object.entries(uiPhrases[code]).map(([id,s])=>[normalize(s),id]))]));
function exact(text,from,to) {
  const term=normalize(text);
  const id=uiIds.get(from)?.get(term);
  if(id) return uiPhrases[to][id];
  if(!term.includes('|')) return expressions[[from,to,'',term].join('|')];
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

export function editText(row,text) {
  if(row?.format!==textFormat || typeof text!=='string' || !row.source || row.source===row.target)
    throw new TypeError('Expected a translation');
  const result={...row,text,authored:true,approved:false,status:'authored'};
  delete result.approval;
  return result;
}
export function approveText(row) {
  if(row?.format!==textFormat || !row.source || row.source===row.target ||
      !['authored','draft','review'].includes(row.status) || !row.text?.trim())
    throw new TypeError('Expected translated text');
  return {...row,authored:true,status:'authored',approved:true,approval:textEdition(row)};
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
    const approved=current && previous.approved===true && previous.approval===textEdition(previous);
    const review=!current || previous.status==='review' || (previous.approved===true && !approved);
    return {...result,text:previous.text,status:review?'review':'authored',authored:true,approved,
      ...(approved?{approval:previous.approval}:{})};
  }
  const missing={...result,status:'unavailable'};
  const translated=[];
  // An exact local template can reorder parameters without exposing values.
  const whole=exact(text,from,to);
  if(whole && !names.length && !contacts.test(text)) {
    return {...result,text:text.replace(text.trim(),()=>whole),status:'draft'};
  }
  for(const [i,span] of spans.entries()) {
    if(i%2 || !/\p{L}/u.test(span)) {translated.push(span);continue;}
    const input=span.trim();
    let value=exact(input,from,to);
    if(value==null) {
      try {value=await translate?.(input,from,to,'');}
      catch(error) {if(error?.name==='AbortError') throw error;return missing;}
      if(typeof value==='object') value=value?.text;
      if(typeof value!=='string' || !value.trim() || normalize(value)===normalize(input) ||
          contacts.test(value) || value.match(parameterPattern)) return missing;
    }
    translated.push(span.replace(input,()=>value.trim()));
  }
  const output=translated.join('');
  return output===text?missing:{...result,text:output,status:'draft'};
}
