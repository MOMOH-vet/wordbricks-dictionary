import {languageRegistry} from './expressions.mjs';
import {localTranslator,expression,dialogueSense} from './local.mjs';
import {contentSettings,parameterPattern,prepareText,prepareTexts,readProjectText} from './connect.mjs';

const file = name => new URL('./engine/'+name, import.meta.url).href;

const ocrLanguage = new Map(languageRegistry.languages.map(row=>[row.code,row.ocr[0]]));
const alphabet = code=>code==='ja' ? /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/gu
  : code==='kk' ? /[а-яёәғқңөұүһі]/giu : code==='ru' ? /[а-яё]/giu : /\p{Script=Latin}/gu;

// Only collapse OCR-inserted spaces between Japanese units. Keep foreign
// names and digits intact. Canonicalize OCR variants of Japanese ! and ?.
function japaneseText(text) {
  return text.normalize('NFC').trim().replace(/\s+/gu,' ')
    .replace(/([\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}ー々]) ?([!?])/gu,
      (_,last,mark)=>last+(mark==='!'?'！':'？'))
    .replace(/([\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}ー々「」『』！？、。…]) (?=[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}ー々「」『』！？、。…])/gu,'$1');
}

// The caller chooses the region/panel order. Order columns only within one
// detected block. Split pieces at nearly the same x are read top to bottom.
function columns(rows) {
  const groups=[];
  for(const row of [...rows].sort((a,b)=>b.bbox.x1-a.bbox.x1)) {
    const {x0,x1}=row.bbox;
    const last=groups.at(-1);
    if(last && Math.min(x1,last.x1)-Math.max(x0,last.x0)>.6*Math.max(x1-x0,last.x1-last.x0))
      last.rows.push(row);
    else groups.push({x0,x1,rows:[row]});
  }
  return groups.flatMap(g=>g.rows.sort((a,b)=>a.bbox.y0-b.bbox.y0));
}

function possibleRuby(line, rows) {
  if(!/^[ぁ-ゖァ-ヺー]+$/u.test(japaneseText(line.text))) return false;
  const {x0,x1,y0,y1}=line.bbox;
  return rows.some(other=>{
    const b=other.bbox,w=b.x1-b.x0;
    return other!==line && x1-x0<=.6*w && x0>=b.x1-.15*w && x0<=b.x1+.65*w &&
      Math.min(y1,b.y1)-Math.max(y0,b.y0)>.6*(y1-y0) && /\p{Script=Han}/u.test(other.text);
  });
}

// Sparse OCR often reads cross-hatching as isolated punctuation or letters.
// Keep short interjections only with strong evidence. Drawn regions can always
// be entered by hand, including lettering and sound effects in another script.
export function likelyDialogue(text, confidence, language) {
  const letters = text.match(alphabet(language)) || [];
  const symbols = text.replace(/\s/g,'').length;
  if (!Number.isFinite(confidence) || letters.length<2) return false;
  if (language==='ja' && confidence<85) return false;
  if (language==='ja' && confidence>=90 && /^[\p{L}\p{N}\sー、。！？]+$/u.test(text)) return true;
  if (letters.length*2<symbols) return false;
  if (letters.length<=3) return confidence>=78;
  return confidence>=45;
}

const labelWord=text=>typeof text==='string' && /^[А-ЯЁ]{4,24}$/u.test(text) &&
  /[АЕЁИОУЫЭЮЯ]/u.test(text) && /[БВГДЖЗЙКЛМНПРСТФХЦЧШЩ]/u.test(text);

// A small group of distinct, similarly sized words can be a menu in the
// artwork. This is only a hint for an author. Do not change the OCR result.
export function menuLabels(rows,{known}={}) {
  const candidates=rows.filter(({original,text,box})=>labelWord(original??text) &&
    Array.isArray(box) && box.length===4 && box.every(Number.isInteger) &&
    box[3]>0 && box[3]<=320 && box[2]>1.7*box[3]);
  const pages=new Map();
  for(const row of candidates) {
    const page=pages.get(row.page) || {rows:[],labels:new Set()};
    page.rows.push(row);
    pages.set(row.page,page);
  }
  for(const {rows,labels} of pages.values()) for(const row of rows) {
    const key=row.original??row.text;
    if(labels.has(key) || known?.has(key)) continue;
    const close=new Set(),wide=new Set(),repeated=new Set();
    for(const peer of rows) {
      const a=row.box[3],b=peer.box[3];
      const ratio=Math.min(a,b)/Math.max(a,b);
      if(ratio<.55) continue;
      const word=peer.original??peer.text;
      if(ratio>=.65) close.add(word);
      if(wide.has(word)) repeated.add(word);
      wide.add(word);
      // Screens often have two sizes of type. Require two different
      // repeated labels before accepting the wider size range.
      if(close.size>=3 || (wide.size>=3 && repeated.size>=2)) {labels.add(key);break;}
    }
  }
  return new Set(candidates.filter(row=>{
    const key=row.original??row.text;
    return known?.has(key) || pages.get(row.page).labels.has(key);
  }));
}

async function createReader(language, mode) {
  const data = mode==='vertical-rl' ? 'jpn_vert' : ocrLanguage.get(language);
  if(!data) throw new TypeError('Unsupported OCR language');
  const {default:Tesseract} = await import('./engine/tesseract.esm.min.js');
  const worker = await Tesseract.createWorker(data, 1, {
    workerPath:file('worker.min.js'), workerBlobURL:false,
    corePath:file('tesseract-core-lstm.wasm.js'), langPath:file('').slice(0,-1),
  });
  try {
    await worker.setParameters({tessedit_pageseg_mode:'11'});
    return worker;
  } catch(error) {
    await worker.terminate();
    throw error;
  }
}

// Restrict the optional Latin pass to exact single-token spellings supplied
// by the author. The translated form is never used as source evidence.
export function latinTerms(language,glossary) {
  if(language!=='ru' || !Array.isArray(glossary)) return [];
  return glossary.slice(0,100).map(entry=>entry?.term).filter(term=>
    typeof term==='string' && /^[A-Za-z][A-Za-z0-9_-]{1,39}$/.test(term));
}

// Preserving a stand-alone name requires the author to supply the same
// spelling in both columns. A translated name is not an instruction to skip.
export function preservedLabels(language,glossary) {
  if(language!=='ru' || !Array.isArray(glossary)) return [];
  return glossary.slice(0,100).filter(g=>typeof g?.term==='string' && g.term.length>=4 &&
    g.term.length<=40 && /^[A-Za-z][A-Za-z0-9_-]*(?: [A-Za-z][A-Za-z0-9_-]*)?$/u.test(g.term) &&
    Array.isArray(g.allowed) && g.allowed.length===1 && g.allowed[0]===g.term).map(g=>g.term);
}

// Each lane is owned by one sequential caller for one source language.
// Workers are created lazily, including when the whole document is cached.
export function recognizer(language, create=createReader) {
  let worker, vertical, english, latinUnavailable=false, busy=false, closed=false;
  async function latinWords(page,mode='6') {
    try {
      english??=await create('en');
      const {data}=await english.recognize(page,{tessedit_pageseg_mode:mode},{blocks:true});
      return (data.blocks||[]).flatMap(b=>b.paragraphs.flatMap(p=>p.lines.flatMap(l=>l.words)));
    } catch(error) {
      latinUnavailable=true;
      throw error;
    }
  }
  return {
    async read(canvas, {review=false,balloons=false,inscriptions=false,glossary,preserveLabels=false,
                       writingMode='horizontal-tb'}={}) {
      if (closed || busy) throw new Error('Inactive or busy recognizer');
      busy=true;
      try {
        if(writingMode==='vertical-rl' && language==='ja') {
          vertical ??= await create(language,writingMode);
          return await japaneseScan(vertical,canvas,review,true);
        }
        if(writingMode==='auto' && language==='ja' && review) {
          worker ??= await create(language,'horizontal-tb');
          const result=await japaneseScan(worker,canvas,true,false);
          const {width,height}=canvas;
          if(!canvas.ownerDocument || width>8192 || height>8192 || width*height>16*1024*1024)
            throw new TypeError('Expected a bounded review canvas');
          const {verticalTextRegions}=await import('./balloons.mjs');
          const regions=verticalTextRegions(canvas.getContext('2d').getImageData(0,0,width,height));
          if(regions.length) {
            vertical ??= await create(language,'vertical-rl');
            await verticalReadings(vertical,canvas,regions,result);
          }
          return result;
        }
        if(writingMode!=='horizontal-tb') throw new TypeError('Unsupported OCR writing mode');
        worker ??= await create(language,writingMode);
        if(language==='ja') return await japaneseScan(worker,canvas,review,false);
        const sparse=await scan(worker,canvas,language,review || balloons);
        if(!balloons && !(review && inscriptions)) return sparse;
        let result=sparse,checkNames;
        if(balloons) {
          const {scanBalloons,termCheck,checkLabelNames}=await import('./balloons.mjs');
          const terms=review?latinTerms(language,glossary):[];
          const names=review && preserveLabels?preservedLabels(language,glossary):[];
          const latin=terms.length || names.length?{...termCheck(terms),read:latinWords,unavailable:latinUnavailable}:null;
          result=await scanBalloons(worker,canvas,sparse,language,likelyDialogue,latin);
          if(names.length) checkNames=scan=>checkLabelNames(canvas,scan,latin,names);
        }
        if(review && inscriptions) {
          const {inscriptionHints}=await import('./inscriptions.mjs');
          const hints=await inscriptionHints(worker,canvas,result,language,
            {detailed:inscriptions==='detailed',multiscale:inscriptions==='multiscale'});
          if(balloons && hints.length>=2) {
            const {groupCaptions}=await import('./balloons.mjs');
            result.candidates.push(...groupCaptions(canvas,hints,result.lines.concat(result.candidates),{hints:true}));
          } else result.candidates.push(...hints);
        }
        if(checkNames) result=await checkNames(result);
        return review?result:result.lines;
      } finally {busy=false;}
    },
    async close() {
      if (busy) throw new Error('Wait for the current page before closing');
      if (!closed) {
        closed=true;
        try {await worker?.terminate();}
        finally {
          try {await vertical?.terminate();}
          finally {await english?.terminate();}
        }
      }
    },
  };
}

// An opt-in second reading. Crops may contain headings, art or text from
// the horizontal pass. Keep them as private alternatives, even at 100%.
async function verticalReadings(worker,canvas,regions,review) {
  const sample=canvas.ownerDocument.createElement('canvas');
  const unit=(n,size)=>Math.max(0,Math.min(10000,Math.round(n*10000/size)));
  try {
    for(const {box:[x,y,w,h],columns,strips} of regions) {
      const l=unit(x,canvas.width),t=unit(y,canvas.height);
      const crop=[l,t,unit(x+w,canvas.width)-l,unit(y+h,canvas.height)-t];
      sample.width=w;
      sample.height=h;
      const ctx=sample.getContext('2d',{willReadFrequently:true});
      if(!strips) ctx.drawImage(canvas,-x,-y);
      else {
        // Isolate print from the artwork between columns on the temporary
        // OCR sample only. All coordinates stay relative to the source.
        ctx.fillStyle='#fff';
        ctx.fillRect(0,0,w,h);
        for(const [a,b,c,d] of strips) ctx.drawImage(canvas,a,b,c,d,a-x,b-y,c,d);
      }
      const result=await japaneseScan(worker,sample,true,true);
      const readings=[];
      for(const line of [...result.lines,...result.candidates]) {
        const [u,v,a,b]=line.box;
        const left=unit(x+w*u/10000,canvas.width),top=unit(y+h*v/10000,canvas.height);
        const right=unit(x+w*(u+a)/10000,canvas.width),bottom=unit(y+h*(v+b)/10000,canvas.height);
        if(right<=left || bottom<=top) continue;
        readings.push({...line,box:[left,top,right-left,bottom-top],writingMode:'vertical-rl',
          columns,crop,reason:line.reason??'vertical'});
      }
      // A high-confidence horizontal OCR result may be a few unrelated
      // glyphs from adjacent vertical columns. Preserve the evidence, but
      // don't pass either interpretation directly to a translator.
      const conflicts=({box:[u,v,a,b],writingMode})=>{
        if(writingMode==='vertical-rl') return false;
        const dx=Math.min(u+a,unit(x+w,canvas.width))-Math.max(u,unit(x,canvas.width));
        const dy=Math.min(v+b,unit(y+h,canvas.height))-Math.max(v,unit(y,canvas.height));
        return dx>0 && dy>0 && dx*dy>=a*b*.65;
      };
      if(strips && !readings.some(r=>r.confidence>=50 && r.text.length>=2)) {
        review.candidates.push(...readings);
        continue;
      }
      const competing=review.lines.filter(conflicts);
      review.lines=review.lines.filter(line=>!conflicts(line));
      const other=competing.map(line=>({...line,reason:'direction'}));
      if(readings.some(row=>row.text.length>=8 && row.confidence>=50)) {
        other.push(...review.candidates.filter(conflicts));
        review.candidates=review.candidates.filter(row=>!conflicts(row));
        if(other.length) readings[0].horizontalAlternatives=other;
      } else review.candidates.push(...other);
      review.candidates.push(...readings);
    }
  } finally {sample.width=sample.height=0;}
}

export async function recognize(canvas, language, options) {
  const reader=recognizer(language);
  try {return await reader.read(canvas, options);}
  finally {await reader.close();}
}

function reviewReason(text,confidence,language) {
  if (!Number.isFinite(confidence) || confidence < 20) return;
  if (/^[?!….！？。]{1,5}$/u.test(text)) return 'punctuation';
  const count=(text.match(alphabet(language))||[]).length;
  if (!count || count*2<text.replace(/\s/g,'').length && count>1) return;
  if (count===1) return /^[\p{L}][.!?…！？。]{0,3}$/u.test(text) ? 'short' : undefined;
  return 'confidence';
}

// One bounded retry on a smaller copy. The source canvas is never modified.
// A second reading may help an editor but cannot automatically clear an area.
async function japaneseScan(worker,canvas,review,vertical) {
  const result=await scan(worker,canvas,'ja',review,vertical);
  if(!review || !canvas.ownerDocument || Math.min(canvas.width,canvas.height)<64 ||
     canvas.width*canvas.height>4*1024*1024) return result;
  const {lines,candidates}=result;
  const empty=!lines.length && !candidates.length;
  if(!empty && !candidates.some(c=>c.reason==='confidence')) return result;
  const sample=canvas.ownerDocument.createElement('canvas');
  sample.width=Math.round(canvas.width*.75);
  sample.height=Math.round(canvas.height*.75);
  try {
    const ctx=sample.getContext('2d');
    if(!ctx) return result;
    ctx.imageSmoothingQuality='high';
    ctx.drawImage(canvas,0,0,sample.width,sample.height);
    const retry=await scan(worker,sample,'ja',true,vertical);
    if(empty) {
      candidates.push(...retry.lines.map(row=>({...row,reason:'retry'})),...retry.candidates);
    } else {
      for(const row of candidates) {
        if(row.reason!=='confidence') continue;
        const [x,y,w,h]=row.box;
        const matches=retry.lines.filter(({box:[a,b,c,d]})=>{
          const overlap=Math.max(0,Math.min(a+c,x+w)-Math.max(a,x))*Math.max(0,Math.min(b+d,y+h)-Math.max(b,y));
          return overlap>.75*Math.max(w*h,c*d);
        });
        if(matches.length===1 && matches[0].text!==row.text) row.alternative=matches[0].text;
      }
    }
  } finally {
    sample.width=sample.height=0;
  }
  return result;
}

async function scan(worker,canvas,language,review,vertical=false) {
  const options=vertical ? {tessedit_pageseg_mode:'5'} : {};
  const {data} = await worker.recognize(canvas, options, {blocks:true});
  const lines = [], candidates = [];
  for (const block of data.blocks || []) {
    const rows=vertical?columns(block.paragraphs):block.paragraphs;
    for (const p of rows) {
      const raw=vertical && p.lines?.length ? columns(p.lines).map(l=>l.text).join(' ') : p.text;
      const text=language==='ja'?japaneseText(raw):raw.trim().replace(/\s+/g,' ');
      const ruby=vertical && (possibleRuby(p,rows) || p.lines?.some(l=>possibleRuby(l,p.lines)));
      const split=vertical && p.lines?.length>1 && p.confidence<90;
      // A printed 一 can be mistaken for the visually similar vowel mark ー.
      // Never rewrite a name or the source, even when the OCR confidence is high.
      const glyph=language==='ja' && /^ー\p{Script=Han}/u.test(text);
      const certain = !ruby && !split && !glyph && likelyDialogue(text,p.confidence,language);
      const reason = !certain && review && (ruby ? 'ruby' : split ? 'columns' :
        glyph ? 'glyph' : reviewReason(text,p.confidence,language));
      if (!certain && !reason) continue;
      const {x0,y0,x1,y1} = p.bbox;
      const x = Math.max(0,x0-4), y = Math.max(0,y0-4);
      const a = Math.min(canvas.width,x1+4), b = Math.min(canvas.height,y1+4);
      if (![x,y,a,b].every(Number.isFinite) || a<=x || b<=y) continue;
      const line={text,confidence:p.confidence,box:[x,y,a-x,b-y].map((v,i)=>Math.floor(10000*v/(i%2?canvas.height:canvas.width)))};
      if(reason==='glyph') {
        const alternative='一'+text.slice(1);
        if(expression(alternative,'ja','ru')) line.alternative=alternative;
      }
      if (certain) lines.push(line);
      else candidates.push({...line,reason});
    }
  }
  return review ? {lines,candidates} : lines;
}

// Only public, checksum-pinned model weights belong here. No page or user data.
export async function modelBytes(url, checksum, download) {
  if (typeof checksum!=='string' || !/^[a-f0-9]{64}$/.test(checksum) || !globalThis.crypto?.subtle)
    throw new Error('Model verification unavailable');
  let cache;
  try {cache=await globalThis.caches?.open('wordbricks-models-v1');} catch { /* private mode */ }
  const valid=async bytes=>{
    const hash=await crypto.subtle.digest('SHA-256',bytes);
    return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('')===checksum;
  };
  try {
    const stored=await cache?.match(url);
    if(stored) {
      const bytes=await stored.arrayBuffer();
      if(await valid(bytes)) return bytes;
      await cache.delete(url);
    }
  } catch { /* storage is optional */ }
  const bytes=await download();
  if(!await valid(bytes)) throw new Error('Model checksum mismatch');
  try {await cache?.put(url,new Response(bytes));} catch { /* quota */ }
  return bytes;
}

const gameCounts={два:'2',три:'3',четыре:'4',two:'2',three:'3',four:'4'};
function gameCount(prefix) {
  const key=prefix.match(/(?:^|[^\p{L}\p{M}\p{N}_.,-])(два|три|четыре|two|three|four|(?:\d*[02-9])?[234])\s+$/iu)?.[1]?.toLowerCase();
  return gameCounts[key]||key;
}

// Restore the source's digit style only for an unambiguous number + noun
// pair. A different number, identifier or unrelated word stays visible
// to the usual number and terminology checks.
function gameDigits(input,translation,terms) {
  if(!terms.length || !/[234]/u.test(input) || translation.length>4096) return translation;
  if(/\b(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)\b/iu.test(translation))
    return translation;
  const counts=new Set();
  for(const hit of input.matchAll(/(?:^|[^\p{L}\p{M}\p{N}_.,-])([234])\s+([а-яё]+)(?![\p{L}\p{M}\p{N}_'’‐‑-])/giu)) {
    const term=terms.find(g=>g.term.toLowerCase()===hit[2].toLowerCase());
    if(term) counts.add(hit[1]+' '+term.allowed[0].toLowerCase());
  }
  if(!counts.size) return translation;
  const candidate=translation.replace(/(^|[^\p{L}\p{M}\p{N}_-])(two|three|four)(\s+[a-z]+)(?![\p{L}\p{M}\p{N}_-])/giu,(all,pre,number,rest)=>{
    const digit=gameCounts[number.toLowerCase()];
    return counts.has(digit+' '+rest.trim().toLowerCase())?pre+digit+rest:all;
  });
  const digits=s=>(s.match(/\p{N}+/gu)||[]).join(',');
  return digits(input)===digits(candidate)?candidate:translation;
}

// Bergamot can align a span with its translated inflection. Never parse
// author text or model output as DOM. Accept a small, exact token grammar.
function alignedTokens(result,nouns) {
  const tokens=result.replace(/<span data-i="(\d+)">([^<>]{1,180})<\/span>/gu,(_,index,value,offset)=>{
    const span=value.trim().match(/^((?:(?:to|from|with|for|by|in|at|of|about|on|into|near|under|over)\s+)?)([\p{L}\p{M}'’ -]+)([.,!?:;…]*)$/iu);
    if(!span || !/\p{L}/u.test(span[2]) || span[2].split(/\s+/u).length>6) return '<invalid>';
    let prefix=span[1];
    // One game noun can align to the entire English noun phrase, e.g.
    // "the archer's bild". Keep its owner, article and adjectives. An
    // unresolved connector at the end is not a safe noun boundary.
    const noun=nouns[index];
    if(noun) {
      const words=span[2].trim().split(/\s+/u);
      const head=words.pop();
      if(!/\p{L}/u.test(head) || /(?:['’]s|s['’])$/iu.test(head)) return '<invalid>';
      if(/^(?:and|or|to|from|with|for|by|in|at|of|on|the|a|an)$/iu.test(head)) {
        // Only a bare inventory (count + noun) has no other words to
        // preserve. Require the same count outside the translated span.
        if(!noun.count || gameCount(result.slice(0,offset))!==noun.count ||
           /['’]|\b(?:my|his|her|our|your|their)\b/iu.test(span[2])) return '<invalid>';
        words.length=0;
      }
      if(/^(?:the|an?)$/iu.test(words.at(-1)) && /(?:['’]s|s['’])$/iu.test(words.at(-2))) words.pop();
      if(words.length) prefix+=words.join(' ')+' ';
    }
    return prefix+'[[WB'+index+']]'+span[3];
  });
  return /[<>&]/u.test(tokens)?undefined:tokens;
}

// Protect only unambiguous names requested by this author. Give each match
// its own token, even when a character is addressed repeatedly.
function protectNames(input,glossary,issues,aligned,games) {
  if(input.length>4096 || glossary.length>100 || /[\[\]]|\bWB\d/iu.test(input)) return;
  const terms=new Map();
  for(const issue of issues) {
    if(issue.reason!=='term') continue;
    const {term,allowed}=glossary.find(e=>e.term===issue.term);
    const key=term.trim().toLowerCase();
    if(allowed.length!==1 || terms.has(key) || key.length>120) return;
    terms.set(key,allowed[0].trim());
  }
  if(!terms.size) return;
  const escaped=[...terms.keys()].sort((a,b)=>b.length-a.length)
    .map(term=>term.replace(/[.*+?^$(){}|[\]\\]/g,'\\$&'));
  const part=/[\p{Script=Latin}\p{Script=Cyrillic}\p{M}\p{N}_]/u;
  const inventory=games.length && input.replace(/[.!?…]$/u,'').split(/\s+(?:и|или)\s+|\s*,\s*/iu).every(item=>{
    const parts=item.trim().split(/\s+/u);
    return parts.length===2 && gameCount(parts[0]+' ') && games.some(g=>g.term.toLowerCase()===parts[1].toLowerCase());
  });
  const names=[],originals=[],nouns=[];
  const text=input.replace(new RegExp(escaped.join('|'),'giu'),(term,i)=>{
    if(part.test(term) && (part.test(input[i-1]||'') || part.test(input[i+term.length]||''))) return term;
    const name=terms.get(term.toLowerCase());
    if(!name) return term;
    originals.push(term);
    const game=games.some(g=>g.term.toLowerCase()===term.toLowerCase());
    nouns.push(game?{count:inventory && gameCount(input.slice(0,i))}:null);
    return '[[WB'+(names.push(name)-1)+']]';
  });
  if(!names.length || names.length>8) return;
  const marked=aligned ? text.replace(/\[\[WB(\d+)\]\]/g,(_,i)=>
    '<span data-i="'+i+'">'+originals[i]+'</span>') : text;
  return {text:marked,restore(result) {
    if(aligned) result=alignedTokens(result,nouns);
    if(!result) return;
    const tokens=/\[\[WB(\d+)\]\]/g;
    const rest=result.replace(tokens,'');
    if(/[\[\]]|\bWB\s*\d/iu.test(rest) || names.some(name=>rest.includes(name)) ||
       (/\p{L}/u.test(text.replace(tokens,'')) && !/\p{L}/u.test(rest))) return;
    const remaining=new Set(names.map((_,i)=>String(i)));
    let invalid=false;
    const line=result.replace(tokens,(_,index)=>{
      if(!remaining.delete(index)) invalid=true;
      return names[index] || '';
    });
    if(!invalid && !remaining.size) return line;
  }};
}

// A small, opt-in game vocabulary, independent of the expression catalogue.
// Only enumerate familiar hard-stem Russian borrowings. Guessing a Latin
// spelling for arbitrary Cyrillic words can turn names into common nouns.
const gameForms=new Map();
for(const [stems,singular,plural] of [
  ['билд','build','builds'],['скил скилл','skill','skills'],['квест','quest','quests'],
  ['патч','patch','patches'],['апдейт','update','updates'],['перк','perk','perks'],
  ['баф бафф','buff','buffs'],['дебаф дебафф','debuff','debuffs'],['босс','boss','bosses'],
  ['баг','bug','bugs'],['скин','skin','skins'],['стрим','stream','streams'],
  ['крафт','craft'],['крафтинг','crafting'],['лут','loot'],['хил','heal','heals'],
  ['кулдаун','cooldown','cooldowns'],['респаун','respawn','respawns'],
  ['реверт','rollback','rollbacks'],
  ['ивент','event','events'],['энкаунтер','encounter','encounters'],['сейв','save','saves'],
]) for(const stem of stems.split(' ')) {
  const soft=stem.endsWith('ч');
  const add=(endings,word)=>{
    for(const ending of endings) gameForms.set(stem+ending,{family:singular,word});
  };
  add(['','а','у','е',soft?'ем':'ом'],singular);
  if(plural) {
    add([/[гч]$/u.test(stem)?'и':'ы',soft?'ей':'ов','ам','ами','ах'],plural);
    // A genitive singular also follows counts ending in 2–4 (except 12–14).
    gameForms.get(stem+'а').counted=plural;
  }
}

// Offer only observed Russian name forms to an author. The pattern can
// also match ordinary words, so no inferred form joins the glossary until
// a person approves the spelling in context.
export function suggestNameForms(source,glossary,originals) {
  if(source!=='ru' || !Array.isArray(originals) || !Array.isArray(glossary) ||
      !glossary.length || glossary.length>=100) return [];
  const known=new Set(glossary.filter(g=>typeof g?.term==='string').map(g=>g.term.toLowerCase()));
  const matches=new Map();
  for(const entry of glossary) {
    if(typeof entry?.term!=='string') continue;
    const {term,allowed}=entry;
    if(!/^[А-ЯЁ][а-яё]{2,39}$/u.test(term) || gameForms.has(term.toLowerCase()) ||
       !Array.isArray(allowed) || allowed.length!==1 || typeof allowed[0]!=='string' || !allowed[0].trim()) continue;
    const add=(cut,suffixes)=>{
      const stem=term.slice(0,term.length-cut).toLowerCase();
      for(const suffix of suffixes.split(' ')) {
        const key=stem+suffix;
        if(known.has(key)) continue;
        const previous=matches.get(key);
        if(previous?.term===term) continue;
        matches.set(key,matches.has(key)?null:{term,translation:allowed[0]});
      }
    };
    if(/(?:ый|ой)$/u.test(term)) add(2,'ого ому ым ом');
    else if(term.endsWith('ий')) {
      add(2,'его ему им ем ого ому ом');
      add(1,'я ю ем и');
    } else if(term.endsWith('а')) add(1,'ы и е у ой ою');
    else if(term.endsWith('я')) add(1,'и е ю ей ёй ею ёю');
    else if(/[ьй]$/u.test(term)) add(1,'я ю ем ём е и');
    else if(/[бвгджзклмнпрстфхцчшщ]$/u.test(term)) add(0,'а у ом е');
  }
  if(!matches.size) return [];
  const forms=[];
  for(const [index,text] of originals.entries()) {
    if(typeof text!=='string' || text.length>4096) continue;
    for(const word of text.matchAll(/[\p{L}\p{M}\p{N}_'’‐‑-]+/gu)) {
      const form=word[0],key=form.toLowerCase(),name=matches.get(key);
      if(!name || !/^[А-ЯЁ](?:[а-яё]+|[А-ЯЁ]+)$/u.test(form)) continue;
      forms.push({...name,form,index});
      matches.delete(key);
      if(forms.length===100-glossary.length || !matches.size) return forms;
    }
  }
  return forms;
}

// Use the ordinary Russian noun for a *missing* game term on the
// existing retry. No source revisions, custom terms or identifiers change.
function gameRetry(input,issues,terms,glossary) {
  if(!terms.length || input.length>4096) return;
  const aliases=new Map();
  for(const {term,allowed} of terms) {
    if(!issues.some(i=>i.reason==='term' && i.term===term)) continue;
    const key=term.toLowerCase();
    // Sentence-initial «Реверт» is often mistaken for a person's name.
    // Elsewhere span alignment is safer («сделал реверт» vs «дал откат»).
    if(key==='реверт' && /^реверт\s/iu.test(input)) aliases.set(key,'откат');
    if(/^скилл?а$/u.test(key) && allowed[0].toLowerCase()==='skills') aliases.set(key,'навыка');
  }
  if(!aliases.size || issues.some(i=>i.reason==='term' && !aliases.has(i.term.toLowerCase()))) return;
  let retry=input.replace(/[\p{L}\p{M}\p{N}_'’‐‑-]+/gu,word=>{
    const alias=aliases.get(word.toLowerCase());
    if(!alias) return word;
    return word===word.toUpperCase()?alias.toUpperCase():
      /\p{Lu}/u.test(word[0])?alias[0].toUpperCase()+alias.slice(1):alias;
  });
  // Only a complete affirmative predicate. Keep negation, qualifiers
  // and an author's verb untouched, including «прошёл проверку».
  if(aliases.has('реверт') && !glossary.some(g=>/прош[её]л/iu.test(g.term)))
    retry=retry.replace(/^(откат\s+)(прош[её]л)(?=[!?]|\.(?!\.)|$)/iu,
      (_,noun,verb)=>noun+(verb===verb.toUpperCase()?'ВЫПОЛНЕН':'выполнен'));
  if(retry!==input) return retry;
}

// Correct one literal verb only when the source and the draft agree on
// the action and its object. A different translation can be intentional.
function literalSkill(text,translation,terms,glossary) {
  if(typeof translation!=='string' || !translation || translation.length>4096 ||
     !terms.some(t=>gameForms.get(t.term.toLowerCase())?.family==='skill') ||
     glossary.some(g=>/прокач/iu.test(g?.term))) return;
  const verb=/(?:^|[^\p{L}\p{M}\p{N}_-])(прокач(?:а(?:ть|й(?:те)?|л[аио]?)|ива(?:ть|й(?:те)?|л[аио]?)))\s+(?:(?:этот|эти|свой|свои|мой|мои|твой|твои|его|её|ее|их|все|новый|новые)\s+)?скилл?ы?(?![\p{L}\p{M}\p{N}_-])/giu;
  const source=[...text.matchAll(verb)];
  if(source.length!==1) return;
  const literal=/\bpump(?:s|ed|ing)?(?: up)?(?= (?:(?:this|these|my|your|his|her|their|a|the|all|new) )?(?:[a-z]+['’]s )?skills?\b)/gi;
  const target=[...translation.matchAll(literal)];
  if(target.length!==1) return;
  const [{index}]=target,current=target[0][0],term=source[0][1];
  const action=current.toLowerCase().split(' ')[0];
  let word=({pumped:'leveled',pumping:'leveling',pumps:'levels',pump:'level'})[action]+' up';
  if(current===current.toUpperCase()) word=word.toUpperCase();
  else if(current[0]==='P' || (index===0 && term[0]==='П')) word='L'+word.slice(1);
  return {term,word,text:translation.slice(0,index)+word+translation.slice(index+current.length)};
}

// A possible server crash or a romantic crush needs an author's
// decision. Only flag an existing draft. Never force either meaning.
// «крашу» and «краше» are also ordinary Russian words.
function gameChoice(text,glossary) {
  const match=/(?:^|[^\p{L}\p{M}\p{N}_'’‐‑-])(краш)(?![\p{L}\p{M}\p{N}_'’‐‑-])/iu.exec(text);
  if(!match || glossary.some(e=>/краш/iu.test(e?.term))) return;
  return {term:match[1],allowed:['crash','crush'],ignoreCase:true};
}

// Return ordinary glossary entries for just this line. Keep game and name
// policy separate. An author's alternative for any inflection wins.
export function gameTerms(text,glossary=[],translation='') {
  if(typeof text!=='string' || text.length>4096 || !Array.isArray(glossary) || glossary.length>=100) return [];
  const hits=new Map();
  for(const match of text.matchAll(/[А-Яа-яЁё]+/gu)) {
    const term=match[0],key=term.toLowerCase(),form=gameForms.get(key);
    if(!form) continue;
    const part=/[\p{L}\p{M}\p{N}_'’‐‑-]/u;
    if(part.test(text[match.index-1]||'') || part.test(text[match.index+term.length]||'')) continue;
    const count=form.counted && gameCount(text.slice(0,match.index));
    const word=count?form.counted:form.word;
    // A line-level glossary cannot safely force two senses of one spelling.
    if(!hits.has(key)) hits.set(key,{term,family:form.family,word});
    else if(hits.get(key)?.word!==word) hits.set(key,null);
  }
  const choice=typeof translation==='string' && translation && gameChoice(text,glossary);
  if(!hits.size && !choice) return [];
  const skip=new Set();
  for(const entry of glossary) if(typeof entry?.term==='string') {
    for(const word of entry.term.toLowerCase().match(/[а-яё]+/gu)||[]) {
      const rule=gameForms.get(word);
      if(rule) skip.add(rule.family);
    }
  }
  const out=choice?[choice]:[],limit=Math.min(8,100-glossary.length);
  if(out.length===limit) return out;
  for(const hit of hits.values()) {
    if(!hit) continue;
    const {term,family,word}=hit;
    if(skip.has(family)) continue;
    const alone=!/[\p{L}\p{N}]/u.test(text.replace(term,''));
    const display=term===term.toUpperCase()?word.toUpperCase():
      alone && /\p{Lu}/u.test(term[0])?word[0].toUpperCase()+word.slice(1):word;
    out.push({term,allowed:[display],ignoreCase:!alone});
    if(out.length>=limit) break;
  }
  const fix=out.length<limit && literalSkill(text,translation,out,glossary);
  if(fix) out.push({term:fix.term,allowed:[fix.word],ignoreCase:true});
  return out;
}

export function glossaryDraft(original,glossary=[]) {
  if(!glossary.length || original.length>256) return;
  // A full author phrase owns its punctuation. Only fall back to
  // surrounding a name with the source marks if no full entry exists.
  for(const literal of [original.match(/^(\s*)(.*?)(\s*)$/u),
      original.match(/^([\s«"“‘(—–-]*)(.*?)([?!.,:;…»"”’)\s]*)$/u)]) {
    if(!literal?.[2]) continue;
    const key=literal[2].toLowerCase();
    const terms=glossary.filter(e=>e.term.trim().toLowerCase()===key);
    if(!terms.length) continue;
    if(terms.length===1 && terms[0].allowed.length===1 && terms[0].allowed[0].trim())
      return {text:literal[1]+terms[0].allowed[0].trim()+literal[3],adjustments:['glossary']};
    return;
  }
}

// A local model may drop the end of a paragraph or get stuck in a loop.
// Retry only plain prose. Do not splice fragments into an existing draft.
async function retryParagraph(input,from,to,retry,reviewText,check,signal) {
  if(!globalThis.Intl?.Segmenter || input.length>1200 || /[<>&\r\n]/u.test(input) ||
     input.match(parameterPattern)) return;
  const parts=Array.from(new Intl.Segmenter(from,{granularity:'sentence'}).segment(input),
    item=>item.segment.trim()).filter(Boolean);
  if(parts.length<2 || parts.length>8 || parts.some(s=>!/[\p{L}]/u.test(s))) return;
  const translated=[];
  for(const original of parts) {
    signal?.throwIfAborted();
    const value=await retry(original);
    signal?.throwIfAborted();
    if(!value?.trim() || value.length>1200 || value.trim()===original ||
       value.match(parameterPattern) || /[<>&\r\n]/u.test(value) ||
       reviewText({original,translation:value,source:from,locale:to,automatic:true})
         .some(f=>!['fragment','capitalization'].includes(f.reason))) return;
    translated.push(value.trim());
  }
  const candidate=translated.join(to==='ja'?'':' ');
  if(candidate.length<=1200 && !check(candidate).some(f=>!['fragment','capitalization'].includes(f.reason)))
    return candidate;
}

// This is an opt-in authoring operation. It never changes the source used
// for revision hashing. The ordinary translate() method still runs once.
async function localDraft(engine,align,original,from,to,{ocr=false,inscription=false,menuLabel=false,glossary=[],context='',adjacent,retrySentences=false,signal}={},terms=[]) {
  const {modelInput,reviewText}=await import('./reader.mjs');
  const adjustments=[];
  const pair=from==='ru' && to==='en';
  let input=ocr?modelInput(original,from,glossary):original;
  const label=inscription && pair && /^[А-ЯЁ]{4,}(?: [А-ЯЁ]{4,})$/u.test(input);
  const shout=label || (ocr && pair && /^[А-ЯЁ !?,.…-]+$/u.test(input) &&
    /[А-ЯЁ]{6}/u.test(input) && /(?:^| )(?:Я|ТЫ|МНЕ|МЫ|ОН|ОНА|ВЫ|НЕ)(?:[ ,!?]|$)/u.test(input));
  const named=shout && glossary.some(e=>input.includes(e.term.toUpperCase()));
  if(shout) {
    input=input.replace(/[А-ЯЁ]+/gu,word=>
      glossary.find(e=>e.term.toUpperCase()===word)?.term ?? word.toLowerCase());
    input=input.replace(/[А-ЯЁа-яё]/u,x=>x.toUpperCase());
    adjustments.push('case');
  }
  if(ocr && pair) {
    const joined=input.replace(/([а-яё])\.{3}(?=\s+[а-яё])/gu,'$1…');
    if(joined!==input) adjustments.push('pause');
    input=joined;
  }
  // Preserve the author's exact case in names, even inside a shout.
  const display=line=>shout && !named?line.toUpperCase():line;
  const first=await engine.infer(input,from,to,context,adjacent);
  if(first.provider==='lookup') return {text:first.text,adjustments};
  const initial=display(first.text),text=gameDigits(input,initial,terms);
  if(text!==initial) adjustments.push('game');
  let base={text,adjustments};
  // Some local models echo a short input. Do not rewrite emphasis,
  // alternate punctuation, names, dialogue context or provider overrides.
  if(ocr && pair && first.provider==='fallback' && !context && !adjacent &&
     /^[А-ЯЁа-яё]{3,40}[.!?]?$/u.test(input) &&
     !glossary.some(e=>e.term.trim().toUpperCase()===input.replace(/[.!?]$/u,'').toUpperCase())) {
    const echo=text.trim().match(/^([A-Za-z]{3,40})([.!?]?) \1\2$/u);
    if(echo && echo[2]===(input.match(/[.!?]$/u)?.[0]||''))
      base={text:echo[1]+echo[2],adjustments:[...adjustments,'duplicate']};
  }
  // All-caps labels in isolation can be read as names or arbitrary
  // acronyms. Try one contextual reading on the same local model. Only
  // one word with the expected prefix may replace the original draft.
  if(menuLabel && pair && first.provider==='fallback' && !context && !adjacent && labelWord(input) &&
     !glossary.some(e=>e.term.trim().toUpperCase()===input)) {
    const word=input[0]+input.slice(1).toLowerCase();
    try {
      const alternative=await first.retry('Меню: '+word);
      const match=alternative?.trim().match(/^Menu: ([a-z]{2,24}(?:-[a-z]{1,12})?)$/i);
      if(match && match[1].toUpperCase()!==text)
        return {text:match[1].toUpperCase(),adjustments:['label']};
    } catch(error) {
      if(error.name==='AbortError') throw error;
    }
    return base;
  }
  const check=translation=>reviewText({original,translation,glossary,source:from,locale:to,automatic:true});
  const issues=check(text);
  const has=reason=>issues.some(i=>i.reason===reason);
  if(retrySentences===true && first.provider==='fallback' && !inscription && !menuLabel && !terms.length &&
     ['translation-short','translation-long','broken-text','repetition','source-script'].some(has)) {
    try {
      const candidate=await retryParagraph(input,from,to,first.retry,reviewText,check,signal);
      if(candidate) return {text:candidate,adjustments:[...adjustments,'sentences']};
    } catch(error) {
      signal?.throwIfAborted();
      if(error?.name==='AbortError') throw error;
    }
    return base;
  }
  const aligned=first.provider==='fallback' && pair && !/[<>&\r\n]/u.test(input);
  const retry=has('term') && gameRetry(input,issues,terms,glossary);
  const names=!retry && has('term') && protectNames(input,glossary,issues,aligned,terms);
  const possessive=has('possessive') && /[^\s.!?][.!?]$/u.test(input);
  if(!retry && !names && !possessive) return base;
  // One optional second inference on the same local provider. Keep the
  // first result when the model fails or introduces another visible issue.
  let candidate;
  try {
    if(retry) candidate=await first.retry(retry);
    else if(names && aligned) candidate=await align(names.text,from,to);
    else {
      const next=names?names.text:input.slice(0,-1)+' '+input.slice(-1);
      candidate=await first.retry(next);
    }
  } catch(error) {
    if(error.name==='AbortError') throw error;
    return base;
  }
  if(names) candidate=names.restore(candidate);
  if(!candidate?.trim()) return base;
  if(to==='en') candidate=candidate.replace(/\s+([!?,.])/gu,'$1');
  candidate=gameDigits(input,display(candidate.trim()),terms);
  const flags=check(candidate);
  if(flags.some(i=>!has(i.reason) || ['numbers','term','possessive'].includes(i.reason))) return base;
  if((retry || names) && /[!?]$/u.test(input) && !candidate.endsWith(input.slice(-1))) return base;
  if(has('possessive')) {
    const expected=/\byour\b/i.test(text)?/\bmy\b/i:/\byour\b/i;
    if(!expected.test(candidate) || !candidate.endsWith(input.slice(-1))) return base;
  }
  const adjustment=retry?'game':names?'glossary':'possessive';
  if(!adjustments.includes(adjustment)) adjustments.push(adjustment);
  return {text:candidate,adjustments};
}

// The author can prepare a first pass using exact local data alone.
// Share precedence with the full translator, including the game's signs.
export function exactDraft(text,from,to,options={},lookup) {
  if(from===to || !text.trim()) return {text,adjustments:[]};
  const name=glossaryDraft(text,options.glossary);
  if(name) return name;
  const sense=options.context || dialogueSense(text,from,options.adjacent);
  const exact=lookup?.(text,from,to,options.context) ?? expression(text,from,to,sense);
  if(exact!=null) return {text:exact,adjustments:[]};
  if(options.domain==='games' && from==='ru' && to==='en' && !sense) {
    const direct=glossaryDraft(text,gameTerms(text,options.glossary));
    if(direct) return {text:direct.text,adjustments:['game']};
  }
  if(options.inscription && !sense && typeof options.signWord==='string' && options.signWord.trim())
    return {text:options.signWord,adjustments:['dictionary']};
}

// The host may share an existing local Bergamot instance. It retains
// ownership and closes that instance when all of its editors are finished.
// A single WASM heap cannot safely retain every pivot and Japanese model.
// Serialize calls including failed loads. Reuse the current pair for all its lines.
export function modelSession(open) {
  let current, pair, closing=false, pending=Promise.resolve();
  async function release() {
    const previous=current;
    current=undefined;
    await previous?.delete();
  }
  async function run(request) {
    if(closing) throw new Error('Translator closed');
    const next=request.from+'>'+request.to;
    if(pair!==next) await release();
    try {
      current??=await open(request.from,request.to);
      pair=next;
      return await current.translate(request);
    } catch(error) {
      await release();
      throw error;
    }
  }
  return {
    translate(request) {
      const result=pending.then(()=>run(request));
      pending=result.catch(()=>{});
      return result;
    },
    delete() {
      closing=true;
      return pending.then(release);
    },
  };
}

function checkModelSize(limit) {
  if(!Number.isSafeInteger(limit) || limit<=0 || limit>64*1024*1024)
    throw new Error('Invalid model size');
}

async function boundedBytes(stream,limit) {
  const reader=stream.getReader(), result=new Uint8Array(limit);
  let offset=0;
  try {
    for(;;) {
      const {done,value}=await reader.read();
      if(done) break;
      if(offset+value.length>limit) throw new Error('Oversized model');
      result.set(value,offset);
      offset+=value.length;
    }
  } finally {await reader.cancel();}
  return offset===limit?result.buffer:result.buffer.slice(0,offset);
}

// Mozilla serves raw .gz files. A self-hosted kit already contains the
// decoded bytes. Both cases share the desktop size and SHA-256 pins.
export async function unpackModel(bytes,limit) {
  checkModelSize(limit);
  const view=new Uint8Array(bytes);
  if(view[0]===31 && view[1]===139) {
    const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    bytes=await boundedBytes(stream,limit);
  }
  if(bytes.byteLength!==limit) throw new Error('Unexpected model size');
  return bytes;
}

export async function downloadModel(url,size,checksum,{signal}={}) {
  checkModelSize(size);
  signal?.throwIfAborted();
  return modelBytes(url,checksum,async()=>{
    const controller=new AbortController();
    const abort=()=>controller.abort();
    const timer=setTimeout(()=>controller.abort(new Error('Translation model timed out')),90000);
    try {
      signal?.throwIfAborted();
      signal?.addEventListener('abort',abort);
      const response=await fetch(url,{credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',
        signal:controller.signal});
      if(!response.ok || !response.body) throw new Error('Missing translation model');
      const bytes=await boundedBytes(response.body,size+(url.endsWith(checksum)?0:65536));
      return unpackModel(bytes,size);
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort',abort);
    }
  });
}

async function browserModel(from,to) {
  const route=languageRegistry.pairs.find(row=>row.from===from && row.to===to);
  if(!route?.modelBytes) throw new Error('No packaged model for this language pair');
  const {BatchTranslator,TranslatorBacking}=await import('./engine/translator.js');
  class CachedModels extends TranslatorBacking {
    async fetch(url,checksum,options) {
      const files=(await this.registry).flatMap(row=>Object.values(row.files));
      const asset=files.find(item=>item.name===url && item.expectedSha256Hash===checksum);
      if(!asset) throw new Error('Unexpected model file');
      const address=new URL(url,file('models.json')).href;
      return downloadModel(address,asset.size,checksum,options);
    }
  }
  const options={registryUrl:file('models.json'),workers:1,downloadTimeout:90000};
  return new BatchTranslator(options,new CachedModels(options));
}

export function translator(catalog={}, {platform,bergamot}={}) {
  const model=bergamot??modelSession(browserModel);
  const lookup=(text,from,to,context)=>from==='ru' && !context && Object.hasOwn(catalog[to] || {},text)
    ? catalog[to][text] : undefined;
  const align=async(text,from,to)=>(await model.translate({text,from,to,html:true})).target.text;
  const engine = localTranslator({
    lookup,platform,
    async fallback(text,from,to) {
      const result = await model.translate({text,from,to,html:false});
      return result.target.text;
    },
  });
  const exactLine=(text,from,to,options={})=>exactDraft(text,from,to,options,lookup);
  return {
    isLocalModel:!bergamot && !(platform===undefined?globalThis.Translator:platform),
    translate:engine.translate,
    exactLine,
    async draftLine(text,from,to,options={}) {
      options.signal?.throwIfAborted();
      const exact=exactLine(text,from,to,options);
      if(exact) return exact;
      if(options.domain==='games' && from==='ru' && to==='en' && !options.context && !options.inscription) {
        const custom=options.glossary||[],terms=gameTerms(text,custom);
        if(terms.length) {
          const answer=await localDraft(engine,align,text,from,to,{...options,glossary:[...custom,...terms]},terms);
          if(answer.adjustments.includes('glossary')) {
            const edits=custom.length?answer.adjustments:answer.adjustments.filter(tag=>tag!=='glossary');
            answer.adjustments=[...new Set([...edits,'game'])];
          }
          const fix=literalSkill(text,answer.text,terms,custom);
          if(fix) return {text:fix.text,adjustments:[...new Set([...answer.adjustments,'game'])]};
          return answer;
        }
      }
      return localDraft(engine,align,text,from,to,options);
    },
    close(){engine.close();if(!bergamot) return model?.delete();}
  };
}

// For the self-hosted kit generated by the SDK. Only the public settings file
// is read here. The first unmatched span starts the packaged model lazily.
export async function openProject() {
  const response=await fetch(new URL('./settings.json',import.meta.url),{credentials:'omit',redirect:'error'});
  if(!response.ok) throw new Error('Missing WordBricks project settings');
  const settings=contentSettings(await response.json());
  const engine=translator({}, {platform:null});
  const hasModel=(from,to)=>from===settings.source && settings.languages.includes(to) &&
    languageRegistry.pairs.some(row=>row.from===from && row.to===to && row.modelBytes>0);
  // A missing weight should not cause thousands of identical download
  // attempts. Retry the route on the next explicit import, keeping lookups.
  function translationPass() {
    const unavailable=new Set();
    return async(text,from,to)=>{
      if(!hasModel(from,to) || unavailable.has(to)) return null;
      try {return {method:'model',text:await engine.translate(text,from,to)};}
      catch(error) {
        if(error?.name==='AbortError') throw error;
        unavailable.add(to);
        return null;
      }
    };
  }
  return {
    settings,hasModel,
    prepareText:options=>prepareText(settings,{...options,translate:translationPass()}),
    prepareTexts:(fields,options)=>prepareTexts(settings,fields,{...options,translate:translationPass()}),
    readText:(rows,query)=>readProjectText(settings,rows,query),
    async prepareChapter(book,options={}) {
      const {prepareChapter}=await import('./author.mjs');
      return prepareChapter(book,settings,options.translateScene?options:{...options,engine});
    },
    close:()=>engine.close(),
  };
}

// Optional author control. Use text/value only: OCR output is untrusted.
export function reviewPanel(container, candidates, {accept, locate, dismiss}={}) {
  if (typeof accept !== 'function') throw new TypeError('Provide an accept callback');
  const doc=container.ownerDocument;
  const list=doc.createElement('details');
  const heading=doc.createElement('summary');
  list.append(heading);
  function count() {
    const n=list.childElementCount-1;
    heading.textContent='Проверить пропуски ('+n+')';
    list.hidden=n===0;
  }
  for (const candidate of candidates) {
    const row=doc.createElement('div');
    const input=doc.createElement('input');
    input.value=candidate.text;
    const caution={
      ruby:'Возможно, фуригана. Проверьте чтение и границы области.',
      retry:'Текст найден только при повторном чтении. Сверьте его с оригиналом.',
      columns:'Проверьте текст и порядок вертикальных колонок.'
    }[candidate.reason];
    if(caution || candidate.alternative) {
      const note=doc.createElement('span');
      note.textContent=caution || 'Другое чтение при смене масштаба — '+candidate.alternative;
      row.append(note);
    }
    if(candidate.similar) {
      const note=doc.createElement('span');
      note.textContent='Предложено по похожим надписям. Сверьте с оригиналом.';
      row.append(note);
    }
    input.setAttribute('aria-label',candidate.similar?'Текст по похожим надписям':'Текст реплики');
    input.addEventListener('focus',()=>locate?.(candidate.box));
    row.append(input);
    function button(label, action) {
      const btn=doc.createElement('button');
      btn.type='button';
      btn.textContent=label;
      btn.onclick=action;
      row.append(btn);
    }
    button('Добавить',()=>{
      const text=input.value.trim();
      if (!text) return input.focus();
      accept({...candidate,text});
      row.remove();
      count();
    });
    button(candidate.reason==='preserve'?'Оставить оригинал':'Пропустить',()=>{
      dismiss?.(candidate);
      row.remove();
      count();
    });
    list.append(row);
  }
  count();
  container.replaceChildren(list);
  return list;
}
