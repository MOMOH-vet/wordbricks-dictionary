// Author-side only. The application owns the original, storage and approval.
// Only explicit import and review calls can start an optional OCR worker.
import {contentSettings,dialogueSegments,draft,format,parameterPattern,revision} from './connect.mjs';
import {exactDraft,gameTerms,glossaryDraft,recognizer} from './engine.mjs';
import {expressions} from './expressions.mjs';
import {inscriptionPairs,splitInscription} from './inscriptions.mjs';
import {createPagePreview,reviewText,uncoveredLines,validBox} from './reader.mjs';
import {letteringOverlap,splitTileText,validSurface} from './surface.mjs';

const nonempty=s=>typeof s==='string' && s.trim().length>0;
const validText=s=>nonempty(s) && s.length<=1200;
const abort=(signal,error)=>{
  signal?.throwIfAborted();
  if(error?.name==='AbortError') throw error;
};

// Keep OCR proposals private. A stable box-based ID for a newly scanned
// line survives reordering. Once accepted it travels with the edited line.
function sourcePage(value,page) {
  if(!Array.isArray(value?.lines) || !Array.isArray(value.candidates??[]))
    throw new TypeError('Expected page lines and optional candidates');
  const {lines,candidates=[],blank=false,scanFailed=false}=structuredClone(value);
  const accepted=[];
  for(const line of lines) {
    if(line.review) {candidates.push(line);continue;}
    if(!nonempty(line.text) || !Array.isArray(line.box) ||
       (line.context!==undefined && typeof line.context!=='string'))
      throw new TypeError('Invalid source line');
    line.id??='p'+page+':'+line.box.join('-');
    accepted.push(line);
  }
  if(blank && (accepted.length || candidates.length || scanFailed))
    throw new TypeError('A blank page cannot have pending readings');
  return {lines:accepted,candidates,blank:blank===true,scanFailed:scanFailed===true};
}

async function collect(book,cached,options) {
  const {scanPage,loadPage,ocr}=options;
  if(loadPage===undefined) return readPages(book,cached,options);
  if(scanPage!==undefined || typeof loadPage!=='function')
    throw new TypeError('Choose a canvas loader or a page scanner');
  const reader=recognizer(book.source);
  async function scan(page,signal) {
    const view=await loadPage(page,signal);
    try {
      abort(signal);
      if(view.assetRevision!==book.revision || !view.canvas) throw new Error('Unexpected page');
      return await reader.read(view.canvas,{balloons:true,inscriptions:'detailed',...ocr,review:true});
    } finally {await view?.release?.();}
  }
  try {return await readPages(book,cached,{...options,scanPage:scan});}
  finally {await reader.close();}
}

async function readPages(book,cached,{scanPage,signal,onProgress}) {
  const supplied=Array.isArray(book.pages);
  const count=supplied?book.pages.length:book.pages;
  if(!Number.isSafeInteger(count) || count<1 || count>10000)
    throw new RangeError('Expected 1 to 10000 pages per chapter');
  const reuse=!supplied && cached?.revision===book.revision && cached.pages.length===count;
  const pages=[];
  for(let i=0;i<count;i++) {
    abort(signal);
    let value=supplied?book.pages[i]:reuse?cached.pages[i]:null;
    if(!value || value.scanFailed) {
      if(typeof scanPage!=='function') throw new TypeError('Provide a page scanner or source lines');
      try {value=await scanPage(i+1,signal);}
      catch(error) {
        abort(signal,error);
        value={lines:[],scanFailed:true};
      }
    }
    abort(signal);
    pages.push(sourcePage(value,i+1));
    onProgress?.({phase:'pages',done:i+1,total:count});
  }
  return pages;
}

// Explicit projection, including the nested surface. Never spread an OCR
// result or an author entry into a reader manifest.
function face({quad,polarity,fringe,inkLimit,protect,flow,grain,curve,finish}) {
  return {quad,polarity,fringe,inkLimit,protect,flow,grain,curve,finish};
}
function geometry(line,page) {
  const {id,box,frame,angle,outline,group,transcriptOnly,surface,tiles,kind,align,maxSize}=line;
  if((align!==undefined && !['left','center','right'].includes(align)) ||
     (maxSize!==undefined && (!Number.isFinite(maxSize) || maxSize<=0)))
    throw new TypeError('Invalid lettering style');
  return {id,page,box,frame,angle,outline,group,transcriptOnly,align,maxSize,
    kind:['title','sign','caption','dialogue'].includes(kind)?kind:undefined,
    surface:surface===undefined?undefined:face(surface),
    tiles};
}

function pairedSigns(segments,pages) {
  const pairs=new Map();
  let offset=0;
  for(const {lines} of pages) {
    const rows=segments.slice(offset,offset+lines.length);
    offset+=lines.length;
    if(!rows.some(s=>s.group && s.kind==='sign')) continue;
    // Require both the author's grouping and an unambiguous pair of faces.
    for(const pair of inscriptionPairs(rows)) {
      const [a,b]=pair.rows;
      if(!a.group || a.group!==b.group || pair.rows.some(s=>s.kind!=='sign' || s.context)) continue;
      for(const row of pair.rows) pairs.set(row.id,pair);
    }
  }
  return pairs;
}

async function indexBook(book,settings,signal) {
  const {documentId,source,revision:media,pages}=book;
  if(!nonempty(documentId) || !nonempty(media) || source!==settings.source || !pages.length)
    throw new TypeError('Expected a document and media revision for this source');
  const segments=dialogueSegments(pages.flatMap(({lines},i)=>lines.map(line=>({
    ...line,original:line.text,page:i+1,scene:line.scene??i+1
  }))),source);
  const regions=[],placements=new Map(),pairs=pairedSigns(segments,pages);
  for(const line of segments) {
    abort(signal);
    const region=geometry(line,line.page);
    region.revision=await revision(source,line.text,line.context);
    // A new image or move needs another visual check even for identical text.
    const pair=pairs.get(line.id)?.rows.map(r=>[r.id,r.text,r.surface]);
    placements.set(line.id,await revision(source,JSON.stringify([documentId,media,region,pair])));
    regions.push(region);
  }
  const manifest={documentId,source,revision:media,regions,locales:[]};
  // Use exactly the reader's validation for IDs, inclined surfaces and tiles.
  createPagePreview({...manifest,load:()=>null}).close();
  return {manifest,segments,placements,pairs};
}

function entries(pack,book,locale) {
  if(pack?.format!==format || pack.documentId!==book.documentId ||
     pack.source!==book.source || pack.locale!==locale || !Array.isArray(pack.entries))
    throw new TypeError('Unexpected chapter language pack');
  const rows=new Map();
  for(const entry of pack.entries) {
    if(!nonempty(entry?.id) || rows.has(entry.id)) throw new TypeError('Duplicate or missing entry ID');
    rows.set(entry.id,entry);
  }
  return rows;
}

// Optional rows from the host's already verified dictionary. Restrict the
// index to this project and these labels. A dictionary may have only one
// row for a word with several known meanings in the dialogue catalogue.
function signIndex(words,segments,{source,languages}) {
  if(!words) return;
  const single=(s,locale)=>typeof s==='string' && (/^\p{L}[\p{L}\p{M}'’‘ʻʼ-]{1,63}$/u.test(s) ||
    (locale==='ja' && /^\p{Script=Han}$/u.test(s)));
  const key=s=>s.normalize('NFC').toLowerCase();
  const labels=new Set(segments.filter(s=>s.kind==='sign' && !s.group && !s.context && single(s.text,source))
    .map(s=>key(s.text)));
  for(const name of Object.keys(expressions)) {
    const [from,,sense,word]=name.split('|');
    if(from===source && sense) labels.delete(word);
  }
  const choices=new Map();
  for(const {sourceLanguage,targetLanguage,word,translation,conceptId} of words) {
    if(sourceLanguage!==source || !languages.includes(targetLanguage) || !single(word,source) ||
       !labels.has(key(word))) continue;
    const id=targetLanguage+'|'+key(word);
    const prior=choices.get(id);
    if(!nonempty(conceptId) || !single(translation,targetLanguage) ||
       (choices.has(id) && (prior?.conceptId!==conceptId || prior?.translation!==translation)))
      choices.set(id,null);
    else choices.set(id,{translation,conceptId});
  }
  return (line,locale,glossary)=>{
    if(line.kind!=='sign' || line.group || line.context) return;
    const spelling=key(line.text),word=choices.get(locale+'|'+spelling)?.translation;
    if(!word || glossary?.some(row=>key(row.term.trim())===spelling)) return;
    return line.text===line.text.toUpperCase() && line.text!==spelling?word.toUpperCase():word;
  };
}

// Private editorial state. This records which wording was accepted, not who
// authorised it. The host still controls access to the private work object.
function edition(pack,entry) {
  return JSON.stringify([pack.documentId,pack.source,pack.locale,entry.id,entry.revision,
    entry.placement,entry.text]);
}

function isApproved(pack,entry) {
  return entry.approved===true && entry.approval===edition(pack,entry);
}

// Preserve the legacy in-memory setter. On JSON reload the corresponding
// record must match too. A lone imported boolean never grants approval.
function editable(pack,entry) {
  if(!isApproved(pack,entry)) delete entry.approval;
  let text=entry.text;
  Object.defineProperty(entry,'text',{
    enumerable:true,configurable:true,
    get(){return text;},
    set(value){
      if(value!==text) delete entry.approval;
      text=value;
    }
  });
  Object.defineProperty(entry,'approved',{
    enumerable:true,configurable:true,
    get(){return entry.approval!==undefined && entry.approval===edition(pack,entry);},
    set(value){
      if(value===true && validText(entry.text)) entry.approval=edition(pack,entry);
      else delete entry.approval;
    }
  });
}

function translationRow(work,locale,id) {
  if(!work.settings.languages.includes(locale)) throw new TypeError('Inactive language');
  const pack=work.drafts[locale];
  const entry=entries(pack,work.book,locale).get(id);
  if(!entry) throw new TypeError('Unknown translation');
  return {pack,entry};
}

export function editTranslation(work,locale,id,text) {
  if(typeof text!=='string' || text.length>1200) throw new TypeError('Invalid translation');
  const {entry}=translationRow(work,locale,id);
  delete entry.approval;
  delete entry.unavailable;
  entry.approved=false;
  entry.text=text;
  entry.authored=true;
  return entry;
}

export function approveTranslation(work,locale,id) {
  const {pack,entry}=translationRow(work,locale,id);
  if(!validText(entry.text) || !nonempty(entry.revision) || !nonempty(entry.placement))
    throw new TypeError('Cannot approve an empty or unplaced translation');
  entry.approval=edition(pack,entry);
  entry.approved=true;
  return entry;
}

async function prepareLanguage(book,locale,previous,index,options) {
  const {source,documentId}=book;
  const {segments,placements,pairs}=index;
  const {signal,translate,engine,domain,glossary}=options;
  const old=previous?entries(previous,book,locale):new Map();
  const preferred=new Map();
  const terms=glossary[locale]??[];
  const locked=e=>e?.authored || e?.approved;
  if(terms.length) {
    for(const pair of new Set(pairs.values())) {
      if(pair.rows.some(r=>locked(old.get(r.id)))) continue;
      const phrase=glossaryDraft(pair.original,terms);
      const chunks=splitInscription(pair,phrase?.text);
      if(chunks) pair.rows.forEach((row,i)=>preferred.set(row.id,
        {text:chunks[i],adjustments:['glossary','inscription']}));
    }
    for(const {id,text} of segments) {
      if(locked(old.get(id)) || preferred.has(id)) continue;
      const name=glossaryDraft(text,terms);
      if(name) preferred.set(id,name);
    }
  }
  // Missing machine output can be retried. Never retry a completed or
  // hand-edited entry just because another language was added.
  if(previous) {
    previous={...previous,entries:[...old.values()].filter(e=>{
      if(e.authored) return true;
      if(e.adjustments?.includes('inscription') && e.placement!==placements.get(e.id)) return false;
      return validText(e.text) && !preferred.has(e.id);
    })};
  }
  const byContext=new Map(segments.map(s=>[s.adjacent,s]));
  const failed=new Set(),changes=new Map();
  // This pass only, never persisted in a book or a reader's publication.
  const methods=new Map();
  let unavailable=false;
  async function infer(text,from,to,context,adjacent) {
    abort(signal);
    const line=byContext.get(adjacent);
    methods.set(line.id,'missing');
    const hints={context,adjacent,domain,glossary:terms,ocr:true,
      signWord:options.lookupSign?.(line,locale,terms),
      inscription:line.kind==='sign'};
    try {
      let result=preferred.get(line.id), method=result?'glossary':'library';
      if(!result && unavailable) {
        if(!translate) result=(engine?.exactLine??exactDraft)(text,from,to,hints);
        if(!result) {failed.add(line.id);return '';}
      } else if(!result && translate) {
        method='provider';
        result=await translate(text,from,to,context,adjacent,line.id);
      } else if(!result && engine) {
        result=engine.exactLine?.(text,from,to,hints);
        if(!result) {
          method=engine.isLocalModel===true?'model':'provider';
          result=await engine.draftLine(text,from,to,hints);
        }
      } else if(!result) result=exactDraft(text,from,to,hints);
      abort(signal);
      if(Array.isArray(result?.adjustments)) changes.set(line.id,[...result.adjustments]);
      const value=typeof result==='string'?result:typeof result?.text==='string'?result.text:'';
      if(validText(value)) {
        const clean=s=>s.trim().replace(/\s+/gu,' ').toLowerCase();
        methods.set(line.id,clean(value)===clean(text)?'original':method);
      }
      return value;
    } catch(error) {
      abort(signal,error);
      // Stop this provider for this language. The next explicit import can
      // resume the empty rows. Do not log a provider's private error text.
      unavailable=true;
      failed.add(line.id);
      return '';
    }
  }
  const pack=await draft({documentId,source,segments},locale,infer,previous);
  const coverage={total:pack.entries.length,attempted:methods.size,authored:0,reused:0,
    library:0,glossary:0,model:0,provider:0,original:0,missing:0};
  for(const entry of pack.entries) {
    const method=methods.get(entry.id)??(entry.authored || entry.approved?'authored':'reused');
    coverage[method]++;
    const placement=placements.get(entry.id);
    if(entry.placement!==placement) entry.approved=false;
    entry.placement=placement;
    editable(pack,entry);
    if(failed.has(entry.id)) entry.unavailable=true;
    if(changes.has(entry.id)) entry.adjustments=changes.get(entry.id);
  }
  const translated=coverage.attempted-coverage.original-coverage.missing;
  coverage.fraction=coverage.attempted?translated/coverage.attempted:null;
  return {pack,coverage};
}

// Invoke on the author's import or when the developer changes the project
// languages. The returned work object can round-trip through private JSON.
export async function prepareChapter(input,config,options={}) {
  const settings=contentSettings(config);
  const {previous,translate,engine,signal,onProgress}=options;
  const {documentId,source,revision:media}=input;
  if(!nonempty(documentId) || !nonempty(media) || source!==settings.source ||
     (translate!==undefined && typeof translate!=='function') ||
     (engine!==undefined && typeof engine?.draftLine!=='function') || (engine && translate))
    throw new TypeError('Invalid chapter or translation provider');
  if(previous && (!previous.book || !previous.drafts || options.packs))
    throw new TypeError('Provide previous chapter work or language packs, not both');
  const prior=previous?.book?.documentId===documentId && previous.book.source===source?previous:null;
  const drafts=structuredClone(prior?.drafts??options.packs??{});
  const unmatched=structuredClone(prior?.unmatched??{});
  if(options.packs) {
    for(const [locale,pack] of Object.entries(drafts)) {
      for(const entry of entries(pack,input,locale).values()) {
        // Older pack approvals cover wording, not its placement on this asset.
        delete entry.placement;
        delete entry.approval;
        entry.approved=false;
      }
    }
  }
  const book={documentId,source,revision:media,pages:await collect(input,prior?.book,options)};
  const index=await indexBook(book,settings,signal);
  const glossary=structuredClone(options.glossary??prior?.glossary??{});
  const domain=options.domain??prior?.domain;
  const lookupSign=signIndex(options.signWords,index.segments,settings);
  const coverage={};
  for(const [i,locale] of settings.languages.entries()) {
    abort(signal);
    // Keep removed or temporarily unreadable edits outside active packs.
    // Only a stable ID can bring one back, and it must be reviewed again.
    const pack=drafts[locale],retained=unmatched[locale]??[];
    if(pack) {
      const lost=pack.entries.filter(e=>e.authored || e.approved);
      pack.entries=pack.entries.concat(retained);
      unmatched[locale]=lost.concat(retained).filter(e=>!index.placements.has(e.id))
        .map(e=>({...e,approved:false}));
    }
    const prepared=await prepareLanguage(book,locale,drafts[locale],index,{...options,domain,glossary,lookupSign});
    drafts[locale]=prepared.pack;
    coverage[locale]=prepared.coverage;
    onProgress?.({phase:'drafts',locale,done:i+1,total:settings.languages.length});
  }
  const strict=options.strict===true || prior?.strict===true;
  const work={book,settings,drafts,glossary,domain,unmatched,strict};
  return {work,coverage,...await evaluate(work,index,options)};
}

// Recompute source revisions from the original. An approval alone cannot
// restore a stale or partial translation. An optional independent scan can
// reveal gaps on any page. It never replaces the source or calls a translator.
export async function reviewChapter(work,options={}) {
  // Opt-in survives saving, reopening and accidentally omitted callbacks.
  if(options.strict===true && !work.strict) work.strict=true;
  work=structuredClone(work);
  const settings=contentSettings(work.settings);
  const book={...work.book,pages:work.book.pages.map((p,i)=>sourcePage(p,i+1))};
  const index=await indexBook(book,settings,options.signal);
  const checks=options.scanPage || options.loadPage
    ? await collect({...book,pages:book.pages.length},null,options) : undefined;
  return evaluate({...work,book,settings},index,options,checks);
}

function pageReview({lines,candidates,blank,scanFailed},page,issues,check) {
  const uncovered=uncoveredLines(candidates,lines);
  const additional=check ? uncoveredLines([...check.lines,...check.candidates],[...lines,...candidates]) : [];
  if(scanFailed || check?.scanFailed)
    issues.push({page,reason:'scan-failed',blocking:true});
  else if(!blank && !lines.length && !candidates.length)
    issues.push({page,reason:'empty-page',blocking:true});
  for(const item of uncovered)
    issues.push({page,reason:'uncovered',candidate:candidates.indexOf(item),box:item.box,blocking:true});
  for(const [i,item] of additional.entries())
    issues.push({page,reason:'uncovered',additional:i,box:item.box,blocking:true});
  for(const [i,line] of lines.entries()) {
    if(line.transcriptOnly) continue;
    for(let j=0;j<i;j++) {
      const peer=lines[j];
      if(!peer.transcriptOnly && letteringOverlap(line,peer,true)>.65)
        issues.push({page,id:line.id,other:peer.id,reason:'overlap',blocking:false});
    }
  }
  return {page,regions:lines.length,uncovered:uncovered.length+additional.length,additional,blank,checked:[]};
}

function placeholders(text) {
  return (text.match(parameterPattern)??[]).filter(token=>token!=='%%').sort().join(' ');
}

function languageReview(work,index,locale,issues) {
  const {book,drafts,domain}=work;
  const {manifest,segments,placements}=index;
  const {documentId,source}=book;
  const rows=entries(drafts[locale],book,locale);
  const glossary=work.glossary[locale]??[];
  const pack={format,documentId,source,locale,entries:[]};
  for(const entry of work.unmatched?.[locale]??[])
    issues.push({id:entry.id,locale,reason:'unmatched',blocking:false});
  let approved=0;
  for(const [i,line] of segments.entries()) {
    const {id,page,text:original,tiles}=line;
    const region=manifest.regions[i],entry=rows.get(id);
    const current=entry?.revision===region.revision && entry.placement===placements.get(id);
    const text=current?entry.text:'';
    const issue=(reason,blocking=true)=>issues.push({page,id,locale,reason,blocking});
    if(entry && !current) issue('stale');
    if(entry?.unavailable && !text) issue('unavailable');
    if(!entry?.approved && !entry?.authored && entry?.adjustments?.includes('dictionary'))
      issue('dictionary',false);
    const terms=domain==='games' && source==='ru' && locale==='en'
      ? [...glossary,...gameTerms(original,glossary,text)] : glossary;
    // The Web recognizer returns confidence on a 0 to 100 scale.
    const flags=reviewText({original,translation:text,source,locale,glossary:terms,
      automatic:!entry?.authored,confidence:line.confidence===undefined?undefined:line.confidence/100});
    for(const flag of flags)
      issues.push({page,id,locale,...flag,blocking:['missing-source','missing-translation'].includes(flag.reason)});
    if(!validText(text)) {
      if(nonempty(text)) issue('length');
      continue;
    }
    if(tiles && !splitTileText(text,tiles.length)) issue('overflow');
    if(placeholders(original)!==placeholders(text)) issue('placeholders');
    const accepted=isApproved(drafts[locale],entry);
    if(accepted) approved++;
    else issue('unapproved');
    pack.entries.push({id,revision:region.revision,text,approved:accepted,authored:entry.authored===true});
  }
  for(const pair of new Set(index.pairs.values())) {
    const terms=glossary.filter(t=>t.term.trim().toLowerCase()===pair.original.toLowerCase());
    if(!terms.length) continue;
    const {page,id}=pair.rows[0];
    const translation=pair.rows.map(s=>rows.get(s.id)?.text).join(' ');
    for(const flag of reviewText({original:pair.original,translation,glossary:terms}))
      if(flag.reason==='term') issues.push({page,id,locale,...flag,blocking:false});
  }
  return {pack,counts:{total:segments.length,translated:pack.entries.length,approved}};
}

// Decode one original at a time and share its prepared regions between
// languages. No preview pixels, review notes or source text enter the pack.
async function inspect(manifest,candidates,pages,issues,{inspectPage,signal,onProgress}) {
  const locales=Object.keys(candidates);
  const preview=createPagePreview({...manifest,locales,load:locale=>candidates[locale]});
  try {
    for(const row of pages) {
      abort(signal);
      const {page}=row;
      const progress=()=>onProgress?.({phase:'layout',done:page,total:pages.length});
      if(!row.regions) {progress();continue;}
      const view=await inspectPage(page,signal);
      const {image,overlay,assetRevision,style,readerWidth}=view;
      try {
        abort(signal);
        if(assetRevision!==manifest.revision) {
          issues.push({page,reason:'stale-image',blocking:true});
          progress();
          continue;
        }
        if(!image || !overlay || image===overlay || !Number.isFinite(readerWidth) || readerWidth<=0)
          throw new TypeError('Expected a source image, separate overlay and reader width');
        for(const locale of locales) {
          abort(signal);
          const selected=await preview.select(locale);
          if(selected.status!=='draft') throw new TypeError('Invalid preview pack');
          // Never partially erase a page if a single line is missing.
          if(!preview.lines(page).length) continue;
          const review={...view.review,scale:readerWidth/(image.naturalWidth??image.width)};
          const result=await preview.renderAsync({page,image,overlay,assetRevision,style,signal,review});
          abort(signal);
          if(result.status!=='draft' && result.status!=='review') {
            issues.push({page,locale,reason:'image-unavailable',blocking:true});
            continue;
          }
          row.checked.push(locale);
          for(const line of result.lines) {
            const where={page,locale,id:line.id};
            if(line.reason) issues.push({...where,reason:line.reason,blocking:true});
            for(const warning of line.warnings||[]) issues.push({...where,...warning,blocking:false});
          }
        }
      } finally {
        preview.invalidate(image);
        if(overlay && overlay!==image) overlay.width=0;
        await view.release?.();
      }
      progress();
    }
  } finally {preview.close();}
}

async function evaluate(work,index,options,checks) {
  abort(options.signal);
  const {book,settings}=work;
  const manifest=structuredClone(index.manifest);
  const issues=[],languages={},bundles={};
  const pages=book.pages.map((p,i)=>pageReview(p,i+1,issues,checks?.[i]));
  const candidates={};
  for(const locale of settings.languages) {
    const {pack,counts}=languageReview(work,index,locale,issues);
    languages[locale]=counts;
    candidates[locale]={revision:book.revision,pack};
  }
  if(options.inspectPage) await inspect(manifest,candidates,pages,issues,options);
  abort(options.signal);
  const coverage=!!checks && checks.length===pages.length && checks.every((p,i)=>
    !p.scanFailed && (p.lines.length || p.candidates.length || (p.blank && pages[i].blank)));
  if(work.strict && !coverage) issues.push({reason:'coverage-required',blocking:true});
  for(const locale of settings.languages) {
    const layout=!!options.inspectPage && pages.every(p=>!p.regions || p.checked.includes(locale));
    languages[locale].layout=layout;
    if(work.strict && !layout) issues.push({locale,reason:'layout-required',blocking:true});
    const ready=languages[locale].total>0 && !issues.some(i=>i.blocking && (!i.locale || i.locale===locale));
    languages[locale].ready=ready;
    if(ready) {
      manifest.locales.push(locale);
      bundles[locale]=candidates[locale];
    }
  }
  const summary={blockers:{},warnings:{}};
  for(const {blocking,reason} of issues) {
    const counts=blocking?summary.blockers:summary.warnings;
    counts[reason]=(counts[reason]??0)+1;
  }
  // The host persists work privately and may deliver the publication alone.
  const layout=Object.values(languages).every(language=>language.layout);
  return {review:{pages,languages,issues,summary,checks:{strict:work.strict===true,coverage,layout}},
    publication:{manifest,bundles}};
}

// Outline the source positions only. The host can pass the returned marks
// to nearestLettering(), including an individual face on a tiled word.
export function drawReview(work,review,{image,assetRevision,overlay,page,locale}) {
  if(!overlay || !image || image===overlay) throw new TypeError('Use a separate review canvas');
  overlay.width=0;
  const width=image.naturalWidth??image.width,height=image.naturalHeight??image.height;
  const source=work.book.pages[page-1],report=review.pages[page-1];
  if(assetRevision!==work.book.revision || !work.settings.languages.includes(locale) ||
     !Number.isSafeInteger(page) || !source || report?.page!==page ||
     !Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
     width<1 || height<1 || width*height>16*1024*1024)
    throw new TypeError('Unexpected page or language');
  const flags=review.issues.filter(i=>i.page===page && (!i.locale || i.locale===locale));
  const marks=[];
  function add(row,details,surface=row.surface) {
    const box=row.box;
    if(!validBox(box)) return;
    marks.push({...details,box,surface:validSurface(surface,box)?surface:undefined});
  }
  for(const row of source.lines) {
    const id=row.id;
    const issues=flags.filter(i=>i.id===id || i.other===id);
    const state=issues.some(i=>i.blocking && i.reason!=='unapproved')?'blocked':
      issues.some(i=>!i.blocking)?'warning':issues.length?'draft':'ready';
    if(row.tiles) row.tiles.forEach((face,tile)=>add(row,{id,tile,state,issues},face));
    else add(row,{id,state,issues});
  }
  for(const item of flags) if(item.reason==='uncovered') {
    const {candidate,additional}=item;
    const row=candidate===undefined?report.additional[additional]:source.candidates[candidate];
    add(row,{candidate,additional,state:'uncovered',issues:[item]});
  }
  overlay.height=height;
  overlay.width=width;
  const ctx=overlay.getContext('2d');
  const colors={ready:'#0d926a',draft:'#2771c9',warning:'#ce7700',blocked:'#b42433',uncovered:'#c32273'};
  for(const {box:[x,y,w,h],surface,state} of marks) {
    const unit=Math.max(.8,Math.min(width/920,h*height/240000,w*width/240000));
    ctx.beginPath();
    if(surface) {
      surface.quad.forEach(([u,v],i)=>{
        if(i) ctx.lineTo(u*width/10000,v*height/10000);
        else ctx.moveTo(u*width/10000,v*height/10000);
      });
      ctx.closePath();
    } else ctx.rect(x*width/10000,y*height/10000,w*width/10000,h*height/10000);
    ctx.setLineDash(state==='uncovered'?[6*unit,3*unit]:[]);
    ctx.lineWidth=unit*2.8;
    ctx.strokeStyle='rgba(255,255,255,.85)';
    ctx.stroke();
    ctx.lineWidth=unit*1.6;
    ctx.strokeStyle=colors[state];
    ctx.stroke();
  }
  return marks;
}
