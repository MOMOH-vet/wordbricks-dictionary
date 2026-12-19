import test from 'node:test';
import assert from 'node:assert/strict';
import {draft,read,phrase} from '../web/connect.mjs';
import {localTranslator} from '../web/local.mjs';
test('reorder, edited source, context changes and author edits', async()=>{
  const requests=[];
  const translate=async (s,from,to,context)=>{requests.push(context);return context==='door'?'Lock':'Castle';};
  const map={id:'map',text:'Замок',context:'map'}, door={id:'door',text:'Замок',context:'door'};
  const book={documentId:'chapter',source:'ru',segments:[map,door]};
  const pack=await draft(book,'en',translate);
  Object.assign(pack.entries[0],{authored:true,approved:true,text:'Fortress'});
  assert.equal(read(pack,'chapter','en',{...map,revision:pack.entries[0].revision}),'Fortress');
  book.segments=[{...door,text:'Ключ'},map];
  const update=await draft(book,'en',translate,pack);
  assert.deepEqual(requests,['map','door','door']);
  assert.deepEqual(update.entries[1],pack.entries[0]);
  map.context='door';
  const stale=await draft(book,'en',translate,update);
  assert.equal(stale.entries[1].text,'Fortress');
  assert.equal(read(stale,'chapter','en',{...map,revision:stale.entries[1].revision}),'Замок');
  assert.equal(phrase({en:{a:'A'}},'en','a',''),'');
  await assert.rejects(draft({...book,segments:[door,door]},'en',translate));
});
test('local only fallback, platform selection and cleanup',async()=>{
 let closed=0;
 const provider=localTranslator({lookup:s=>s==='a'?'A':null, platform:{availability:async()=> 'available',
 create:async()=>({translate:async()=> 'device',destroy(){closed++}})}});
 assert.equal(await provider.translate('a','ru','en'),'A');
 assert.equal(await provider.translate('b','ru','en'),'device');
 provider.close();await Promise.resolve();assert.equal(closed,1);
 const offline=localTranslator({platform:null,fallback:async()=> 'fallback'});
 assert.equal(await offline.translate('b','ru','en'),'fallback');
});

import {likelyDialogue} from '../web/engine.mjs';
test('comic OCR ignores texture and retains confident short dialogue',()=>{
  assert(!likelyDialogue('…',90,'ru'));
  assert(!likelyDialogue('l I',91,'ru'));
  assert(!likelyDialogue('ян',40,'ru'));
  assert(likelyDialogue('Да!',92,'ru'));
  assert(likelyDialogue('Où est le chat ?',80,'fr'));
  assert(likelyDialogue('Hello!',88,'en'));
});

import {expression} from '../web/local.mjs';
test('expressions match complete dialogue, direction and explicit sense only', async()=>{
 const device=localTranslator({platform:null,fallback:async()=> 'fallback'});
 assert.equal(await device.translate(' Привет,   МИР! ','ru','en'),'Hello, world!');
 assert.equal(await device.translate('Мир','ru','en'),'fallback');
 assert.equal(await device.translate('Всем привет, мир!','ru','en'),'fallback');
 assert.equal(expression('Мир','ru','en','ceasefire'),'Peace');
 assert.equal(expression('Мир','ru','en','planet'),'World');
 assert.equal(expression('Мир','ru','en','unknown'),undefined);
 assert.equal(expression('Bonjour le monde !','fr','ru'),'Привет, мир!');
 assert.equal(expression('Ни пуха ни пера!','ru','en'),'Break a leg!');
 assert.equal(await localTranslator({lookup:()=> 'custom'}).translate('Привет, мир!','ru','en'),'custom');
});

import {recognizer} from '../web/engine.mjs';
test('single language lane is lazy, reusable, exclusive and disposed once',async()=>{
 let created=0,closed=0;
 const reader=recognizer('ru',async lang=>{
   assert.equal(lang,'ru');created++;
   return {recognize:async()=>({data:{blocks:[]}}),terminate:async()=>{closed++;}};
 });
 assert.equal(created,0);
 const first=reader.read({});
 await assert.rejects(reader.read({}),/busy/);
 await first;
 await reader.read({});
 await reader.close();await reader.close();
 assert.deepEqual([created,closed],[1,1]);
 await assert.rejects(reader.read({}),/Inactive/);
});

import {draftDialogue,dialogueSegments} from '../web/connect.mjs';
test('dialogue: same scene, conflicting hints, author priority and revision changes',async()=>{
  const engine=localTranslator({platform:null,fallback:async()=> 'unknown'});
  const book={documentId:'sample',source:'ru',segments:[
    {id:'a',text:'Война окончена.',scene:1},{id:'b',text:'Мир',scene:1},
    {id:'c',text:'Это планета.',scene:2}
  ]};
  const initial=await draftDialogue(book,'en',engine.translate);
  assert.equal(initial.entries[1].text,'Peace');
  Object.assign(initial.entries[1],{authored:true,approved:true,text:'Peace at last'});
  book.segments[0].text='Это наша планета.';
  const changed=await draftDialogue(book,'en',engine.translate,initial);
  assert.equal(changed.entries[1].approved,false);
  assert.equal(changed.entries[1].text,'Peace at last');
  assert.equal((await draftDialogue(book,'en',engine.translate)).entries[1].text,'World');
  assert.equal(dialogueSegments(book.segments,'ru')[1].adjacent.after,'');
  assert.equal(await engine.translate('Замок','ru','en','',{before:'Найди ключ!'}),'Lock');
  assert.equal(await engine.translate('Замок','ru','en','',{before:'Ключ!',after:'Рыцари!'}),'unknown');
  assert.equal(await engine.translate('Замок','ru','en','castle',{before:'Ключ!'}),'Castle');
  assert.equal(await engine.translate('Замок','ru','en','',{before:'Приключения!'}),'unknown');
  assert.equal(read({format:initial.format,documentId:'sample',locale:'en',entries:[{approved:true,id:'a',text:'stale'}]},
     'sample','en',{id:'a',text:'original'}),'original');
});

test('review mode separates uncertain OCR from default results and preserves coordinates',async()=>{
  const input=[['Да!',90],['Я?',99],['А!',89],['?!',92],['…',90],['Стой!',42],['//',91],['l I',91],['А',4]];
  const reader=recognizer('ru',async()=>({recognize:async()=>({data:{blocks:[{
    paragraphs:input.map(([text,confidence])=>({text,confidence,bbox:{x0:10,y0:20,x1:26,y1:56}}))
  }]}}),terminate:async()=>{}}));
  const canvas={width:100,height:200};
  const normal=await reader.read(canvas);
  const result=await reader.read(canvas,{review:true});
  assert.deepEqual(normal,result.lines);
  assert.deepEqual(normal.map(x=>x.text),['Да!']);
  assert.deepEqual(result.candidates.map(x=>x.text),['Я?','А!','?!','…','Стой!']);
  assert.deepEqual(result.candidates[0].box,[600,800,2400,2200]);
  await reader.close();
});

import {restoreRegion,prepareLettering,typeset,letteringFont} from '../web/visual.mjs';

test('local fonts use host coverage, preserve whole graphemes and report absent glyphs before painting',()=>{
  const letters={family:'Book',hasGlyph:x=>/^[A-Z-]$/.test(x)};
  const cjk={family:'Signs',hasGlyph:x=>x==='海'};
  const all={family:'Mixed',hasGlyph:()=>true};
  const faces=[letters,cjk];
  assert.deepEqual(letteringFont('A 海',faces),{font:'"Book", "Signs"'});
  assert.deepEqual(letteringFont('A 海',[...faces,all]),{font:'"Mixed"'});
  assert.deepEqual(letteringFont('A\u00adB',faces),{font:'"Book"'});
  assert.deepEqual(letteringFont('A海 И\u0306И\u0306 👩‍🚀',faces),{reason:'glyphs',missing:['И\u0306','👩‍🚀']});
  assert.equal(letteringFont('Hi',[]).reason,'font');
  assert.equal(letteringFont('Hi',[{...all,family:'"Bad'}]).reason,'font');
  assert.equal(typeset({height:80},'П',{faces}).reason,'glyphs');
});

function sample(background) {
  const width=88,height=46,data=new Uint8ClampedArray(4*width*height);
  const dot=(x,y,colour)=>data.set([...colour,255],4*(y*width+x));
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) dot(x,y,background(x,y));
  return {width,height,data,dot};
}

test('ascenders and descenders influence the font ceiling without raising the fit floor',()=>{
  const page=sample(()=>[230,210,191]);
  for(let x=19;x<72;x+=9) {
    for(let y=x===19?12:16;y<(x===46?32:28);y++) {
      for(let i=0;i<4;i++) page.dot(x+i,y,[24,20,21]);
    }
  }
  const region=restoreRegion(page,[8,6,72,34]);
  assert.equal(region.letterHeight,12);
  assert.equal(region.lineHeight,20);
});

test('visual cleanup leaves the page and a crossing bubble outline intact',()=>{
  const page=sample(()=>[245,231,202]);
  for(let y=0;y<46;y++) page.dot(11,y,[0,0,0]);
  for(let y=12;y<31;y++) {
    for(let x=24;x<28;x++) page.dot(x,y,[118,11,22]);
    page.dot(28,y,[196,160,145]);page.dot(29,y,[228,217,190]);
  }
  const before=page.data.slice();
  const restored=restoreRegion(page,[8,6,72,34]);
  assert.deepEqual(page.data,before);
  assert.deepEqual(restored.ink,[118,11,22]);
  const rgba=x=>[...restored.patch.slice((14*72+x-8)*4,(14*72+x-7)*4)];
  assert.deepEqual(rgba(11),[0,0,0,0]);
  assert.equal(restored.limits[14][0],4);
  for(let x=24;x<=29;x++) assert.deepEqual(rgba(x),[245,231,202,255]);
  assert.deepEqual(rgba(55),[0,0,0,0]);
});

test('visual cleanup preserves a gradient, light ink, and a repeating paper pattern',()=>{
  for(const background of [(x,y)=>[10+x,20+y,15],(x,y)=>[202+(x%4)*7,185+(y%4)*6,125]]) {
    const page=sample(background), light=background(0,0)[0]<100;
    const ink=light?[251,244,210]:[26,16,8];
    for(let y=12;y<31;y++) for(let x=32;x<38;x++) page.dot(x,y,ink);
    const r=restoreRegion(page,[8,6,72,34]);
    assert.equal(r.repeat,light?0:4);
    assert.deepEqual(r.ink,ink);
    for(let y=12;y<31;y++) for(let x=32;x<38;x++) {
      const offset=((y-6)*72+x-8)*4;
      assert.deepEqual([...r.patch.slice(offset,offset+4)],[...background(x,y),255]);
    }
  }
});

test('overlapping art, missing ink and invalid selections fail without erasure',()=>{
  const page=sample(()=>[240,240,240]);
  assert.equal(restoreRegion(page).reason,'no-ink');
  for(let y=0;y<46;y++) page.dot(44,y,[5,5,5]);
  const result=restoreRegion(page,[8,6,72,34]);
  assert.equal(typeset(result,'Hello').reason,'intersection');
  assert.throws(()=>restoreRegion(page,[0,0,89,46]),RangeError);
  assert.equal(prepareLettering(page,[9900,0,200,200]).reason,'box');
  assert.equal(prepareLettering({width:4000,height:4000},[0,0,10000,10000]).reason,'size');
  page.data[3]=0;
  assert.equal(restoreRegion(page).reason,'transparent');
});

test('manual protection and erase strokes override the detected mask locally',()=>{
  const page=sample(()=>[235,224,209]);
  for(let y=18;y<25;y++) page.dot(23,y,[20,20,20]);
  const edits=new Int8Array(72*34);
  edits[14*72+15]=-1;
  edits[14*72+50]=1;
  const r=restoreRegion(page,[8,6,72,34],edits);
  assert.equal(r.patch[4*(14*72+15)+3],0);
  assert.equal(r.patch[4*(14*72+50)+3],255);
});

test('lettering preserves the direction of smooth ink gradients',()=>{
  const page=sample(()=>[251,240,206]);
  for(let y=12;y<35;y++) for(let x=24;x<31;x++) page.dot(x,y,[50+3*y,5,30]);
  const r=restoreRegion(page,[8,6,72,34]);
  assert.equal(r.ramp.length,5);
  assert(r.ramp[4][0]>r.ramp[0][0]+40);
});

import {chooseLocale,createPageReader} from '../web/reader.mjs';

const chapter={
  documentId:'test',source:'ru',revision:'release-1',locales:['en','ja'],
  regions:['a','b','c'].map((id,i)=>({id,revision:id+'1',page:i===2?2:1,
    box:[500,i*1000,500,500]}))
};
function translation(locale) {
  return {revision:chapter.revision,pack:{format:'wordbricks.content.v1',
    documentId:chapter.documentId,source:chapter.source,locale,
    entries:chapter.regions.map(({id,revision})=>({id,revision,text:locale+id,approved:true}))}};
}
test('reader asks for one approved pack, handles locale preferences and clears obsolete overlays',async()=>{
  assert.equal(chooseLocale(['zh-Hant','en'],['zh-Hant-TW','en'],'ru'),'zh-Hant');
  assert.equal(chooseLocale(['en'],['invalid!','ru-RU','en'],'ru'),'ru');
  const calls=[];
  const reader=createPageReader({...chapter,load:async code=>{calls.push(code);return translation(code);}});
  assert.equal((await reader.select('fr')).status,'original');
  assert.equal((await reader.select(['de','en-US'])).status,'ready');
  await reader.select('en');
  assert.deepEqual(calls,['en']);
  assert.deepEqual(reader.lines(1),[{id:'a',text:'ena'},{id:'b',text:'enb'}]);
  const image={width:100,height:100},overlay={width:100};
  assert.equal(reader.render({image,overlay,page:1,assetRevision:'old'}).status,'original');
  assert.equal(overlay.width,0);
  assert.throws(()=>reader.render({image,overlay:image}));
  assert.equal(image.width,100);
  await reader.select('ru');
  assert.deepEqual(reader.lines(1),[]);
  assert.deepEqual(calls,['en']);
});
test('transcript-only labels keep artwork intact and still require current, approved text',async()=>{
  const regions=chapter.regions.map(r=>({...r,transcriptOnly:true}));
  const load=translation;
  const reader=createPageReader({...chapter,regions,load});
  const image={width:2048,height:3072};
  const overlay={width:9,getContext(){return {drawImage(){assert.fail('painted on the artwork');}};}};
  const args={page:1,image,overlay,assetRevision:chapter.revision,style(){assert.fail('measured a note');}};
  const point={width:1000,height:1000,x:60,y:120,radius:0};
  assert.equal((await reader.select('en')).status,'ready');
  const lines=[{id:'a',text:'ena',transcriptOnly:true},{id:'b',text:'enb',transcriptOnly:true}];
  for(const result of [reader.render(args),await reader.renderAsync({...args,sliceMs:0})]) {
    assert.deepEqual(result,{status:'translated',locale:'en',lines});
    assert.equal(overlay.width,2048);
    assert.equal(overlay.height,3072);
  }
  assert.deepEqual(reader.pick(1,point),{...lines[1],box:chapter.regions[1].box});
  await reader.select('ru');
  assert.equal(reader.pick(1,point),null);
  reader.close();
  for(const edit of [{revision:'old'},{approved:false}]) {
    const bundle=translation('en');
    Object.assign(bundle.pack.entries[0],edit);
    const held=createPageReader({...chapter,regions,load:async()=>bundle});
    await held.select('en');
    assert.equal(held.render(args).status,'original');
    assert.equal(overlay.width,0);
    assert.equal(held.pick(1,point),null);
    held.close();
  }
  for(const bad of [{transcriptOnly:'true'},{frame:regions[0].box},{outline:regions[0].box},
    {angle:0},{surface:{quad:[[500,0],[1000,0],[1000,500],[500,500]]}}])
    assert.throws(()=>createPageReader({...chapter,load,regions:[{...regions[0],...bad}]}),TypeError);
});
test('cooperative page rendering discards stale crops without clearing a newer result',async()=>{
  const image={width:60,height:60,currentSrc:'a'};
  const reader=createPageReader({...chapter,load:translation});
  const overlay={width:999,getContext(){return {};}};
  const options={page:1,assetRevision:chapter.revision,overlay,image,sliceMs:0};
  for(const action of ['language','source','invalidate','overlay','resize','abort','close']) {
    image.currentSrc='a';
    await reader.select('en');
    const controller=new AbortController();
    const job=reader.renderAsync({...options,signal:controller.signal});
    assert.equal(overlay.width,0);
    if(action==='language') await reader.select('ja');
    if(action==='source') image.currentSrc='b';
    if(action==='invalidate') reader.invalidate(image);
    if(action==='overlay') {
      const next=createPageReader({...chapter,load:translation});
      await next.select('ja');
      // The sample boxes are smaller than four pixels. Both rows need review.
      assert.equal(next.render(options).status,'review');
      next.close();
    }
    if(action==='resize') overlay.width=60;
    if(action==='abort') controller.abort();
    if(action==='close') reader.close();
    assert.equal((await job).status,'superseded',action);
    assert.equal(overlay.width,['resize','overlay'].includes(action)?60:0,action);
  }
  await reader.select('en');
  assert.deepEqual(await reader.renderAsync(options),reader.render(options));
  await assert.rejects(reader.renderAsync({...options,sliceMs:-1}),RangeError);
  await assert.rejects(reader.renderAsync({...options,overlay:image}),/separate overlay/);
  reader.close();
});

test('reader rejects a different edition, unreviewed lines, stale pages and ambiguous geometry',async()=>{
  for(const change of [b=>b.revision='old',b=>b.pack.source='ja',b=>b.pack.locale='ja',
      b=>b.pack.documentId='other',b=>b.pack.entries[1].approved=false,
      b=>b.pack.entries[1].id='a',b=>b.pack.entries[1]=null]) {
    const b=translation('en');change(b);
    const reader=createPageReader({...chapter,load:async()=>b});
    assert.equal((await reader.select('en')).status,'invalid');
    assert.deepEqual(reader.lines(1),[]);
  }
  for(const partial of [true,false]) {
    const b=translation('en');
    if(partial) b.pack.entries.shift();
    else b.pack.entries[0].revision='old';
    const reader=createPageReader({...chapter,load:async()=>b});
    await reader.select('en');
    assert.deepEqual(reader.lines(1),[]);
    assert.deepEqual(reader.lines(2),[{id:'c',text:'enc'}]);
  }
  for(const change of [{angle:Infinity},{frame:[1,2,3,10000]},{page:0},{box:[0,0,0,1]}]) {
    assert.throws(()=>createPageReader({...chapter,load:translation,
      regions:[{...chapter.regions[0],...change}]}),TypeError);
  }
});
test('slow responses never replace a later choice, including original or close',async()=>{
  let finish,signal;
  const reader=createPageReader({...chapter,load:(code,s)=>{
    if(code==='ja') return translation(code);
    signal=s;return new Promise(resolve=>{finish=()=>resolve(translation(code));});
  }});
  for(const choice of ['ja','ru','close']) {
    const pending=reader.select('en');
    if(choice==='close') reader.close();
    else await reader.select(choice);
    assert(signal.aborted);
    finish();
    assert.equal((await pending).status,'superseded');
    assert.equal(reader.lines(1).length,choice==='ja'?2:0);
  }
  const offline=createPageReader({...chapter,load:async()=>{throw Error('offline');}});
  assert.equal((await offline.select('ja')).status,'unavailable');
  assert.deepEqual(offline.lines(1),[]);
});

test('slightly noisy paper does not leave the grey fringe around a removed stroke',()=>{
  const page=sample((x,y)=>Array(3).fill(247+((x*17+y*23+x*y)%5)));
  for(let y=12;y<31;y++) {
    for(let x=25;x<29;x++) page.dot(x,y,[22,22,22]);
    page.dot(29,y,[212,212,212]);
    page.dot(30,y,[228,228,228]);
    page.dot(31,y,[237,237,237]);
  }
  const result=restoreRegion(page,[8,6,72,34]);
  for(let x=25;x<=31;x++) {
    const pos=4*(14*72+x-8);
    assert.deepEqual([...result.patch.slice(pos,pos+4)],[...result.background,255]);
  }
});

import {openEditionPage,validateRects} from '../web/edition.mjs';
import {reviewText} from '../web/reader.mjs';

test('author review flags OCR, layout and work-specific terms without changing text',()=>{
  const line={original:'Маяк',translation:'Tower',confidence:.3,
    glossary:[{term:'Маяк',allowed:['Beacon','Lighthouse']}]};
  assert.deepEqual(reviewText({...line,layout:{reason:'overflow'}}).map(x=>x.reason),
    ['ocr','overflow','term']);
  assert.equal(line.translation,'Tower');
  assert.deepEqual(reviewText({...line,translation:'The Lighthouse',confidence:1}),[]);
  assert.deepEqual(reviewText({original:'Маяк',translation:'Tower'}),[]);
  assert.deepEqual(reviewText({translation:' '}),[{reason:'missing-source'},{reason:'missing-translation'}]);
  assert.throws(()=>reviewText({...line,glossary:[{term:'',allowed:[]}]}),TypeError);
});

test('edition atlas rejects stale, corrupted and out-of-bounds data before drawing',async t=>{
  const source={width:80,height:100},layer={width:40,height:50};
  const rect=[4,4,36,46,44,54];
  assert(validateRects([rect],source,layer));
  for(const r of [[4,4,37,46,0,0],[4,4,36,46,44,55],[-1,0,10,8,0,0],[0,0,4.5,7,8,8]])
    assert.equal(validateRects([r],source,layer),false);
  const draws=[],closed=[];
  const prior=Object.getOwnPropertyDescriptor(globalThis,'createImageBitmap');
  t.after(()=>{if(prior) Object.defineProperty(globalThis,'createImageBitmap',prior);
    else delete globalThis.createImageBitmap;});
  globalThis.createImageBitmap=async blob=>({...blob.size===1?source:layer,close:()=>closed.push(blob.size)});
  const canvas={getContext:()=>({drawImage:(...args)=>draws.push(args.length)})};
  const original=new Blob(['a']),patch=new Blob(['bc']);
  const sha=async b=>Buffer.from(await crypto.subtle.digest('SHA-256',await b.arrayBuffer())).toString('hex');
  const rec={...source,source:await sha(original),layer:await sha(patch),rects:[rect]};
  await assert.rejects(openEditionPage(patch,rec.source,canvas));
  const page=await openEditionPage(original,rec.source,canvas);
  assert.equal(await page.show({...rec,source:'old'},()=>patch),'invalid');
  assert.equal(await page.show(rec,()=>original),'unavailable');
  assert.equal(await page.show({...rec,rects:[rect,[-1,0,10,8,0,0]]},()=>patch),'invalid');
  assert.equal(await page.show({...rec,rects:[]},()=>assert.fail()),'unchanged');
  let finish;
  const pending=page.show(rec,()=>new Promise(resolve=>{finish=resolve;}));
  assert.equal(await page.show(null),'original');
  finish(patch);
  assert.equal(await pending,'superseded');
  assert(!draws.includes(9));
  assert.equal(await page.show(rec,()=>patch),'translated');
  assert.equal(draws.filter(n=>n===9).length,1);
  page.close();page.close();
  assert.deepEqual(closed,[2,2,1]);
  assert.equal(await page.show(rec,()=>patch),'closed');
});

import {uncoveredLines,mergeLines,splitLine} from '../web/reader.mjs';
test('a page with a filled line can still have missing fragments, merge never approves',()=>{
  const first={page:5,box:[200,150,350,50],text:'First',approved:true};
  const last={page:5,box:[180,210,400,55],text:'second'};
  const outside={page:5,box:[550,200,200,65],text:'other'};
  const candidates=[first,last,outside];
  assert.deepEqual(uncoveredLines(candidates,[first]),[last,outside]);
  const combined=mergeLines([first,last]);
  assert.deepEqual(combined,{page:5,box:[180,150,400,115],text:'First second',approved:false});
  assert.deepEqual(uncoveredLines(candidates,[combined]),[outside]);
  assert.equal(first.approved,true);
  assert.throws(()=>mergeLines([first,{...last,page:6}]),TypeError);
});

import {balloonRegions,groupCaptions,termCheck,checkLatinTerms,scanBalloons} from '../web/balloons.mjs';
import {latinTerms} from '../web/engine.mjs';

test('a second alphabet can recover an author term but cannot rewrite the surrounding sentence',async()=>{
  const glossary=[{term:'COAST',allowed:['SHORE']},{term:'UI'},{term:'Имя'},{term:'New York'}];
  const terms=latinTerms('ru',glossary);
  assert.deepEqual(terms,['COAST','UI']);
  assert.deepEqual(latinTerms('en',glossary),[]);
  const check=termCheck(terms);
  const first={text:'Это «СОАСТ»!',box:[200,500,600,300],confidence:96,balloon:true};
  const scan=(token,confidence=93)=>async()=>[{text:'3To',confidence:99},{text:token,confidence}];
  const result=await checkLatinTerms(first,check,scan('COAST.'));
  assert.deepEqual(result,{...first,text:'Это «COAST»!',rawText:'Это «СОАСТ»!',review:true,
    matchedTerms:['COAST'],confidence:93});
  assert.equal(await checkLatinTerms(first,check,scan('SHORE')),first);
  assert.equal(await checkLatinTerms(first,check,scan('coast')),first);
  assert.equal(await checkLatinTerms(first,check,scan('COAST',32)),first);
  assert.equal(await checkLatinTerms(first,check,async()=>[{text:'COAST',confidence:99}]),first);
  const ordinary={...first,text:'Он не знает.'};
  assert.equal(await checkLatinTerms(ordinary,check,async()=>assert.fail('ordinary sentence')),ordinary);
  assert.equal(check.remaining,3);
  assert.equal(first.text,'Это «СОАСТ»!');
});

test('secondary OCR has a fixed page budget and degrades to a review on missing model',async()=>{
  const latin=termCheck(['API']);
  const line={text:'АРИ',confidence:80};
  let calls=0;
  for(let n=0;n<12;n++) await checkLatinTerms(line,latin,async()=>{calls++;return [];});
  assert.equal(calls,8);
  const offline=termCheck(['API']);
  for(let n=0;n<2;n++) {
    const result=await checkLatinTerms(line,offline,async()=>{calls++;throw Error('offline');});
    assert.deepEqual(result,{...line,review:true,termCheck:'unavailable'});
  }
  assert.equal(calls,9);
});
import {inscriptionRegions,inscriptionHints} from '../web/inscriptions.mjs';

test('estimate stroke weight before dilation and exclude faint edge donors on smooth signs',()=>{
  const width=230,height=88,quad=[[0,0],[width,0],[width,height],[0,height]];
  for(const [stem,weight] of [[5,400],[10,700]]) for(const light of [false,true]) {
    const data=new Uint8ClampedArray(4*width*height);
    const paper=light?40:215;
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const dx=(x+10)%30;
      const stroke=x>=15 && x<220 && dx>=10 && dx<10+stem && y>=22 && y<66;
      const rim=x>=15 && x<220 && dx>=8 && dx<12+stem && y>=20 && y<68;
      const v=paper+(light?1:-1)*(stroke?160:rim?12:0);
      data.set([v,v,v,255],4*(width*y+x));
    }
    const before=data.slice();
    const reg=restoreSurface({width,height,data},quad,light?'light':'dark');
    assert.equal(reg.weight,weight);
    assert.equal(reg.capHeight,44);
    let touched=0;
    for(let p=0;p<width*height;p++){
      if(reg.patch[4*p+3]){
        assert.equal(reg.patch[4*p],paper);
        touched++;
      } else assert.equal(data[4*p],paper);
    }
    assert.ok(touched>2200);
    assert.deepEqual(data,before);
  }
});

test('the curved band follows the arch through a face and excludes unrelated lettering',()=>{
  const width=240,height=100,quad=[[0,0],[240,0],[240,100],[0,100]],curve=[40,0,40];
  for(const bad of [null,'arc',[],[0,12],[10,10,10],[0,0,0],[-1,0,1],[0,1.5,0],[0,61,0],Array(18).fill(0)]) {
    assert.equal(validSurface({quad,curve:bad}),false);
  }
  assert.equal(validSurface({quad,curve,flow:'stacked'}),false);
  const guide=surfaceBand({quad,curve});
  assert.deepEqual(guide[0],[[0,40],[0,100]]);
  assert.deepEqual(guide[guide.length>>1],[[120,0],[120,60]]);
  const frame={quad:[[15,7],[226,1],[240,85],[0,100]],curve:[15,30,15,0,15]};
  assert.ok(surfaceBand(frame).every(pair=>pair.flat().every(Number.isFinite)));
  assert.deepEqual(surfaceBand({...frame,curve:null}),[]);
  const data=new Uint8ClampedArray(4*width*height);
  let strokes=0;
  for(let x=0;x<width;x++) for(let y=0;y<height;y++) {
    const shift=40*(2*(x+.5)/width-1)**2;
    const stroke=x>=20 && x<220 && x%23<8 && y+.5>shift+14 && y+.5<shift+46;
    const other=y+.5<shift-3 || y+.5>shift+63;
    const v=stroke || other ? 24 : 218;
    if(stroke) strokes++;
    data.set([v,v,v,255],4*(width*y+x));
  }
  const before=data.slice();
  const region=restoreSurface({width,height,data},quad,'dark',0,undefined,undefined,undefined,curve);
  assert.equal(region.reason,undefined);
  assert.deepEqual(data,before);
  assert.equal(region.height,60);
  const lean=region.lean;
  assert.ok(lean[16]<-5 && lean[48]>5 && Math.abs(lean[32])<1e-5);
  assert.ok(lean.every((v,i)=>!i || Math.abs(v-lean[i-1])<width/(lean.length-1)));
  let removed=0;
  for(let p=0;p<width*height;p++) {
    const x=p%width,y=Math.floor(p/width),shift=40*(2*(x+.5)/width-1)**2;
    if(region.patch[4*p+3]) {
      assert.ok(y+.5>=shift && y+.5<shift+60);
      assert.ok(region.patch[4*p]>=217);
      if(data[4*p]===24) removed++;
    }
    if(region.us[p]) assert.ok(Math.abs((y+.5-shift)/60-region.vs[p])<.00001);
  }
  assert.equal(removed,strokes);
});

test('a high-resolution ribbon is bounded by both crop and active strip pixel limits',()=>{
  const width=880,height=320;
  const quad=[[0,0],[width,0],[width,height],[0,height]];
  const data=new Uint8ClampedArray(width*height*4).fill(255);
  for(let x=85;x<810;x++) for(let y=0;y<height;y++) {
    const v=y/height-.35*(2*x/width-1)**2;
    if(x%76<22 && v>.18 && v<.48) data.fill(8,4*(y*width+x),4*(y*width+x)+3);
  }
  const run=curve=>restoreSurface({data,width,height},quad,'dark',0,undefined,undefined,undefined,curve);
  assert.equal(run([35,0,35]).height,208);
  assert.equal(run([2,0,2]).reason,'size');
  assert.throws(()=>run(undefined),RangeError);
  assert.throws(()=>restoreSurface({width,height:620,data:new Uint8ClampedArray(width*620*4)},
    quad,'dark',0,undefined,undefined,undefined,[35,0,35]),RangeError);
});

test('grain restoration follows the selected face axis and only changes the masked strokes',()=>{
  const width=180,height=96;
  const quad=[[3,3],[177,3],[177,93],[3,93]];
  assert.equal(validSurface({quad,grain:'diagonal'}),false);
  for(const grain of ['vertical','horizontal']) for(const light of [false,true]) {
    const data=new Uint8ClampedArray(4*width*height);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const axis=grain==='vertical'?x:y;
      const value=115+Math.round(15*Math.sin(axis*.56))-(axis%29<2?25:0);
      data.set([value+9,value,value-8,255],4*(y*width+x));
    }
    const truth=data.slice();
    for(let x=24;x<160;x+=23) for(let y=24;y<72;y++) for(let dx=0;dx<7;dx++) {
      const v=light?228:15;
      data.set([v,v,v,255],4*(y*width+x+dx));
    }
    const before=data.slice();
    let footprint;
    function error(mode) {
      const r=restoreSurface({data,width,height},quad,light?'light':'dark',.04,light?200:30,undefined,mode);
      assert.equal(r.reason,undefined);
      const mask=r.patch.filter((_,i)=>i%4===3);
      if(footprint) assert.deepEqual(mask,footprint);
      else footprint=mask;
      let count=0,total=0;
      for(let p=0;p<width*height;p++) {
        if(!r.patch[4*p+3]) continue;
        const x=p%width,y=Math.floor(p/width);
        assert.ok(x>=20 && x<151 && y>=20 && y<76);
        for(let c=0;c<3;c++) total+=Math.abs(r.patch[4*p+c]-truth[4*p+c]);
        count++;
      }
      assert.ok(count>1400);
      assert.deepEqual(data,before);
      return total/count/3;
    }
    assert.ok(error(grain)<error(undefined)*.45);
  }
});

function tiltedSigns() {
  const width=360,height=180,data=new Uint8ClampedArray(width*height*4);
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const value=60+Math.floor(x/64);
    data.set([value,value,value,255],(y*width+x)*4);
  }
  // Two disconnected rows of outlined glyphs with different inclinations.
  for(const [base,step,ink] of [[34,2,38],[113,-1,182]]) for(let i=0;i<8;i++) {
    for(let j=0;j<16;j++) for(let k=0;k<11;k++) {
      if(j>1 && j<14 && k>1 && k<9) continue;
      const y=base+step*i+j,x=85+17*i+k;
      data.set([ink,ink,ink,255],(y*width+x)*4);
    }
  }
  return {width,height,data};
}

test('the inscription pass finds slanted ink on open surfaces in both polarities',()=>{
  const {width,height,data}=tiltedSigns();
  const before=data.slice();
  const found=inscriptionRegions({width,height,data}).sort((a,b)=>a.box[1]-b.box[1]);
  assert.equal(found.length,2);
  assert.ok(found[0].slope>0 && found[1].slope<0);
  assert.deepEqual(found.map(r=>r.sign),[-1,1]);
  assert.ok(found.every(r=>validSurface({quad:r.quad},r.box)));
  assert.deepEqual(data,before);
  assert.deepEqual(inscriptionRegions({width:32000,height,data}),[]);
  data.fill(0);
  assert.deepEqual(inscriptionRegions({width,height,data}),[]);
});

function signCapture(t) {
  const page=tiltedSigns(),strips=[];
  const ownerDocument={createElement() {
    const ctx={
      setTransform(a,b,c) {ctx.shear=c;},fillRect(){},drawImage(){},putImageData(){},
      getImageData(x,y,width,height) {
        const data=new Uint8ClampedArray(width*height*4).fill(255);
        if(ctx.shear===0) for(let j=15;j<height-15;j++) for(let k=25;k<width-15;k+=22) {
          data.fill(0,4*(j*width+k-Math.round(j/4)),4*(j*width+k+3-Math.round(j/4)));
        }
        return {data,width,height};
      },
    };
    const strip={getContext:()=>ctx};
    strips.push(strip);
    return strip;
  }};
  const canvas={...page,ownerDocument,getContext:()=>({getImageData:()=>page})};
  const previous=globalThis.document;
  t.after(()=>{if(previous) globalThis.document=previous; else delete globalThis.document;});
  globalThis.document=ownerDocument;
  return {canvas,strips};
}

function joinedSigns(change) {
  const width=240,height=240,data=new Uint8ClampedArray(width*height*4).fill(255);
  for(let row=0;row<4;row++) {
    for(let y=0;y<12;y++) for(let x=0;x<30;x++) {
      const stroke=change && row===3 && x>=24 ? x>=28 || y>=10 : x%6<2 || (y===2 || y===9);
      if(stroke) data.set([13,13,13,255],((21+row*48+y)*width+19+x)*4);
    }
  }
  return {width,height,data};
}

test('joined strokes need a direct reading or two matching neighbours, never an automatic draft',async t=>{
  const {canvas,strips}=signCapture(t);
  const scan=async (words,change=false,options={})=>{
    const page=joinedSigns(change);
    Object.assign(canvas,page,{getContext:()=>({getImageData:()=>page})});
    assert.deepEqual(inscriptionRegions(page),[]);
    assert.equal(inscriptionRegions(page,{detailed:true}).filter(s=>s.joined).length,4);
    const original={lines:[],candidates:[],...options};
    const saved=structuredClone(original);
    const worker={recognize:async()=>{
      const result=words.shift();
      if(result instanceof Error) throw result;
      return {data:typeof result==='string'?{text:result,confidence:89}:result||{}};
    }};
    const hints=await inscriptionHints(worker,canvas,original,'ru',{detailed:true});
    assert.deepEqual(original,saved);
    assert(hints.every(h=>h.reason==='inscription' && h.review));
    assert(strips.every(strip=>!strip.width && !strip.height));
    return hints;
  };
  const hits=await scan(['ГОТОВО','ГОТОВО']);
  assert.equal(hits.length,4);
  assert.equal(hits.filter(h=>h.similar && h.confidence===0 && h.text==='ГОТОВО').length,2);
  assert.equal((await scan(['ГОТОВО'])).length,1);
  assert.equal((await scan(['ГОТОВО','ОТМЕНА'])).length,2);
  assert.equal((await scan(['ГОТОВО','ГОТОВО','ОТМЕНА'])).length,3);
  assert.equal((await scan([{text:'СЛОВА',confidence:60},'СЛОВ'])).length,0);
  assert.equal((await scan(['ГОТОВО','ГОТОВО'],false,{lines:[hits[0]],candidates:[hits[3]]})).length,2);
  // The final row has a different last glyph and is scanned first.
  const changed=await scan([null,null,'ГОТОВО','ГОТОВО'],true);
  assert.equal(changed.length,3);
  assert.equal(changed.filter(h=>h.similar).length,1);
  assert(changed.every(h=>h.box[1]<6000));
  await assert.rejects(scan([new Error('stop')]),/stop/);
  assert(strips.every(strip=>!strip.width && !strip.height));
});

test('detailed signs retry a failed line using the stem direction and keep both hints for review',async t=>{
  const {canvas,strips}=signCapture(t);
  for(const detailed of [false,true]) {
    const seen=[],original={lines:[],candidates:[]};
    const worker={recognize:async strip=>{
      const shear=strip.getContext().shear;
      seen.push(shear);
      return {data:{text:'ВЫХОД',confidence:seen.length===1 || shear>0 ? 94 : 30}};
    }};
    const hints=await inscriptionHints(worker,canvas,original,'ru',{detailed});
    assert.equal(hints.length,detailed?2:1);
    assert.deepEqual(seen.slice(0,2),[0,0]);
    assert.equal(seen.length,detailed?3:2);
    if(detailed) assert.ok(seen[2]>0);
    assert.ok(hints.every(h=>h.reason==='inscription' && h.text==='ВЫХОД'));
    assert.deepEqual(original,{lines:[],candidates:[]});
    assert.ok(strips.every(s=>!s.width && !s.height));
  }
  await assert.rejects(inscriptionHints({recognize:async()=>{throw new Error('stop');}},
    canvas,{lines:[],candidates:[]},'ru',{detailed:true}),/stop/);
  assert.ok(strips.every(s=>!s.width && !s.height));
});

test('a compressed sign needs agreement or strong letters and stays out of automatic drafts',async t=>{
  const {canvas,strips}=signCapture(t);
  const original={lines:[],candidates:[]};
  const normal=[];
  await inscriptionHints({recognize:async strip=>{
    normal.push(strip.width);
    return {data:{}};
  }},canvas,original,'ru');
  assert.equal(normal.length,2);
  const minWidth=Math.min(...normal);
  for(const [value,confidence,accepted] of [
    ['Магазин',56,true],['Витрина',56,false],['Витрина',86,true],
    ['SHOP_88',88,false],['Магазин_88',88,false],['МОСт',90,false],['ДОМ',90,false],
  ]) {
    let resized=0;
    const worker={recognize:async strip=>{
      const narrow=strip.width<minWidth;
      if(narrow) resized++;
      return {data:narrow?{text:value,confidence}:{text:'Магазин',confidence:34}};
    }};
    const hints=await inscriptionHints(worker,canvas,original,'ru',{detailed:true});
    assert.ok(resized>0);
    assert.equal(hints.length>0,accepted,value);
    assert.ok(hints.every(h=>h.reason==='inscription' && h.review && h.text===value));
    assert.deepEqual(original,{lines:[],candidates:[]});
  }
  await assert.rejects(inscriptionHints({recognize:async strip=>{
    if(strip.width<minWidth) throw Error('cancel');
    return {data:{}};
  }},canvas,original,'ru',{detailed:true}),/cancel/);
  assert.ok(strips.every(s=>!s.width && !s.height));
});

test('inscriptions are optional review candidates and never enter the automatic draft',async()=>{
  let scans=0;
  const reader=recognizer('ru',async()=>({
    recognize:async()=>{scans++;return {data:{blocks:[]}};},
    terminate:async()=>{},
  }));
  const canvas={width:240,height:170};
  assert.deepEqual(await reader.read(canvas,{inscriptions:true}),[]);
  assert.deepEqual(await reader.read(canvas,{review:true,inscriptions:true}),{lines:[],candidates:[]});
  assert.equal(scans,2);
  await reader.close();
});

test('a second scale finds missed signs, suppresses overlaps and frees the extra canvas',async t=>{
  const {canvas,strips}=signCapture(t);
  const create=canvas.ownerDocument.createElement;
  const full={width:1000,height:1000,data:new Uint8ClampedArray(4e6).fill(60)};
  Object.assign(canvas,full,{getContext:()=>({getImageData:()=>full})});
  const small={width:600,height:600,data:new Uint8ClampedArray(600*600*4).fill(60)};
  const tilted=tiltedSigns();
  for(let y=0;y<tilted.height;y++) small.data.set(
    tilted.data.subarray(4*tilted.width*y,4*tilted.width*(y+1)),4*small.width*y);
  let attempts=0;
  canvas.ownerDocument.createElement=()=>{
    const output=create(),ctx=output.getContext(),read=ctx.getImageData;
    output.ownerDocument=canvas.ownerDocument;
    ctx.getImageData=(x,y,w,h)=>{
      if(w===600 && h===600) {
        assert.equal(ctx.imageSmoothingQuality,'high');
        attempts++;
        return small;
      }
      return read(x,y,w,h);
    };
    return output;
  };
  let calls=0;
  const worker={recognize:async image=>{
    if(image===canvas) return {data:{blocks:[]}};
    calls++;
    return {data:{text:'МАГАЗИН',confidence:93}};
  },terminate:async()=>{}};
  const ocr=recognizer('ru',async()=>worker);
  const initial=await ocr.read(canvas,{review:true,inscriptions:'detailed'});
  assert.deepEqual(initial,{lines:[],candidates:[]});
  assert.equal(attempts,0);
  const result=await ocr.read(canvas,{review:true,inscriptions:'multiscale'});
  assert.equal(attempts,1);
  assert.equal(result.candidates.length,2);
  assert(result.candidates.every(row=>row.review && row.secondScale && row.text==='МАГАЗИН'));
  assert.deepEqual(result.lines,[]);
  assert.equal(calls,2);
  const duplicate=await inscriptionHints(worker,canvas,result,'ru',{multiscale:true});
  assert.deepEqual(duplicate,[]);
  assert.equal(calls,2);
  await assert.rejects(inscriptionHints({recognize:async()=>{throw Error('stop')}},
    canvas,initial,'ru',{multiscale:true}),/stop/);
  assert(strips.every(strip=>!strip.width && !strip.height));
  await ocr.close();
});

test('independent balloon geometry groups rows, keeps neighbours apart and ignores the panel border',()=>{
  const width=360,height=240,data=new Uint8ClampedArray(width*height*4);
  function rect(x,y,w,h,v) {
    for(let j=y;j<y+h;j++) for(let i=x;i<x+w;i++) data.set([v,v,v,255],4*(j*width+i));
  }
  rect(0,0,width,height,124);
  rect(5,5,width-10,height-10,248);
  rect(7,7,width-14,height-14,124);
  for(const [left,paper,ink] of [[20,250,5],[190,5,250]]) {
    rect(left,25,150,105,paper);
    for(const top of [48,84]) for(let x=left+24;x<left+129;x+=25) {
      rect(x,top,10,22,ink);
      rect(x+3,top+3,4,8,paper);
    }
  }
  const found=balloonRegions({data,width,height});
  assert.equal(found.length,2);
  assert.deepEqual(found.map(r=>r.inverse),[false,true]);
  assert.ok(found[0].box[0]+found[0].box[2]<found[1].box[0]);
  assert.ok(found.every(r=>r.box[1]<2000 && r.box[1]+r.box[3]>4400));
  assert.ok(found.every(r=>r.pixels.includes(0) && r.pixels.includes(250)));
  assert.deepEqual(balloonRegions({data:new Uint8Array(3),width,height}),[]);
  assert.deepEqual(balloonRegions({data,width:40000,height:30000}),[]);
  data.fill(0);
  assert.deepEqual(balloonRegions({data,width,height}),[]);
});

test('a narrow join separates captions but ordinary line spacing does not',()=>{
  const width=320,height=420,data=new Uint8ClampedArray(width*height*4);
  function fill(x,y,w,h,value) {
    for(let j=y;j<y+h;j++) for(let i=x;i<x+w;i++)
      data.set([value,value,value,255],4*(j*width+i));
  }
  fill(0,0,width,height,120);
  for(const top of [16,136,256]) {
    fill(30,top,158,108,206);
    for(const y of [top+22,top+60])
      for(let x=60;x<170;x+=20) fill(x,y,9,14,45);
  }
  fill(92,124,19,12,206);
  fill(92,244,19,12,206);
  const regions=balloonRegions({data,width,height});
  assert.equal(regions.length,3);
  assert.ok(regions.every(r=>r.characters===12 && r.height>48));
  for(let i=1;i<regions.length;i++) {
    const prev=regions[i-1];
    assert.ok(prev.box[1]+prev.box[3]<regions[i].box[1]);
    assert.ok(prev.outline[1]+prev.outline[3]<=regions[i].outline[1]+1);
  }
  // A continuous, wide column is one caption even when it has many lines.
  fill(30,124,158,12,206);
  fill(30,244,158,12,206);
  assert.equal(balloonRegions({data,width,height}).length,1);
});

test('single joined letters need flat paper and strong local contrast',()=>{
  const width=256,height=150,data=new Uint8ClampedArray(width*height*4);
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const i=x%120;
    const paper=i>12 && i<108 && y>=34 && y<118;
    const letter=i>=46 && i<75 && y>=66 && y<86 && (i<50 || i>=71 || (y>=74 && y<78));
    const v=letter ? (x<120?48:162) : paper?221:134;
    data.set([v,v,v,255],(y*width+x)*4);
  }
  const found=balloonRegions({data,width,height});
  assert.equal(found.length,1);
  assert.ok(found[0].box[0]<5000);
});

test('suspect Russian word splits need two clean source readings, including punctuation and word confidence',async()=>{
  const width=240,height=170,data=new Uint8ClampedArray(4*width*height);
  function rect(x,y,w,h,v) {
    for(let j=y;j<y+h;j++) for(let i=x;i<x+w;i++) data.set([v,v,v,255],4*(j*width+i));
  }
  rect(0,0,width,height,124);rect(20,25,150,105,250);
  for(const top of [48,84]) for(let x=44;x<149;x+=25) rect(x,top,10,22,5);
  const blank=(w,h)=>({width:w,height:h,data:new Uint8ClampedArray(4*w*h)});
  const run=async(raw,a,b,{word=93,total=90,language='ru'}={})=>{
    const crops=[],seen=[];
    const canvas={width,height,ownerDocument:{createElement() {
      const ctx={drawImage(){},putImageData(){},fillRect(){},createImageData:blank,
        getImageData:(x,y,w,h)=>w===width && h===height?{width,height,data}:blank(w,h)};
      const crop={getContext:()=>ctx};
      crops.push(crop);
      return crop;
    }}};
    const worker={async recognize(crop,params,output) {
      const text=[raw,a,b][seen.length];
      assert.ok(text);
      if(seen.length) assert.equal(output.blocks,true);
      seen.push(crop.width);
      const words=text.split(' ').map(text=>({text,confidence:word}));
      return {data:{text,confidence:seen.length===1?91:total,blocks:[{paragraphs:[{lines:[{words}]}]}]}};
    }};
    const result=await scanBalloons(worker,canvas,{lines:[],candidates:[]},language,()=>true);
    assert.equal(result.lines.length,1);
    assert.ok(crops.every(crop=>!crop.width && !crop.height));
    if(seen.length===3) assert.notEqual(seen[1],seen[2]);
    return [result.lines[0],seen.length];
  };
  for(const [raw,joined] of [['Уже работае г.','Уже работает.'],['Девят ъсот!','Девятьсот!']]) {
    const [line,calls]=await run(raw,joined,joined);
    assert.equal(calls,3);assert.equal(line.text,joined);assert.equal(line.confidence,90);
    assert.equal(line.splitReading,raw);assert.equal(line.review,true);
  }
  const raw='ID_2 работае г.',joined='ID_2 работает.';
  for(const [a,b,settings] of [[joined,'ID_2 работаем.'],['ID_3 работает.'],['ID_2 работает!'],
      ['ID_2 проходит.'],[joined,joined,{word:79}],[joined,joined,{total:79}]]) {
    const [line]=await run(raw,a,b,settings);
    assert.equal(line.text,raw);assert.equal(line.splitReading,undefined);
  }
  for(const line of ['Только я.','Было б.','Вот и всё.','Пункт А.','Дай мне 2 г.'])
    assert.equal((await run(line))[1],1);
  assert.equal((await run(raw,null,null,{language:'en'}))[1],1);
});

test('optional balloon recognition preserves the sparse API on non-DOM canvases',async()=>{
  const reader=recognizer('ru',async()=>({recognize:async()=>({data:{blocks:[{paragraphs:[
    {text:'Текст',confidence:90,bbox:{x0:23,y0:15,x1:75,y1:57}},
    {text:'Да',confidence:68,bbox:{x0:13,y0:90,x1:30,y1:120}},
  ]}]}}),terminate:async()=>{}}));
  const canvas={width:120,height:150};
  const normal=await reader.read(canvas,{review:true});
  assert.deepEqual(await reader.read(canvas,{review:true,balloons:true}),normal);
  await reader.close();
});

function captionPage(ink=[],paper=10) {
  return {width:1000,height:1000,getContext:()=>({
    getImageData(x,y,w,h) {
      const data=new Uint8ClampedArray(4*w*h).fill(paper);
      for(let p=3;p<data.length;p+=4) data[p]=255;
      for(const [a,b] of ink) if(a>=x && a<x+w && b>=y && b<y+h) {
        const i=4*((b-y)*w+a-x);
        data.fill(255-paper,i,i+3);
      }
      return {data,width:w,height:h};
    }
  })};
}

test('a weak isolated name needs its entire spelling and original punctuation independently confirmed',async()=>{
  const latin=termCheck(['BETA_2']);
  const line={text:'ВЕТА_2?',reason:'confidence',balloon:true,confidence:36};
  const scan=(text,confidence=90)=>async()=>[{text,confidence}];
  const result=await checkLatinTerms(line,latin,scan('BETA_2?'));
  assert.deepEqual(result,{...line,rawText:line.text,text:'BETA_2?',review:true,matchedTerms:['BETA_2']});
  for(const word of ['BETA_2','BETA_2!','BETA_3?','beta_2?']) {
    assert.equal(await checkLatinTerms(line,latin,scan(word)),line);
  }
  assert.equal(await checkLatinTerms(line,latin,scan('BETA_2?',83)),line);
  for(const text of ['ВЕТА_2','Это ВЕТА_2?']) {
    const other={...line,text};
    assert.equal(await checkLatinTerms(other,latin,async()=>assert.fail('no single name')),other);
  }
  assert.equal(latin.remaining,2);
});

test('an ending needs ink, a clear margin and a confident reread of the complete prefix',async()=>{
  const first={box:[1000,2000,1300,200],confidence:95,text:'I once saw'};
  const last={box:[1020,2290,1500,210],confidence:93,text:'a come'};
  const ink=[[253,239],[254,240],[257,247]];
  const crops=[];
  const check=async(text,confidence=94,marks=ink,nearby=[],paper=245)=>{
    const page=captionPage(marks,paper);
    page.ownerDocument={createElement(){
      const ctx={...page.getContext(),fillRect(){},drawImage(){},putImageData(){}};
      const crop={getContext:()=>ctx};
      crops.push(crop);
      return crop;
    }};
    const worker={recognize:async(crop,options)=>{
      assert(crop.width>0 && crop.height>0);
      assert.equal(options.tessedit_pageseg_mode,'7');
      if(text instanceof Error) throw text;
      return {data:{text,confidence}};
    }};
    const result=await scanBalloons(worker,page,{lines:[first,last,...nearby],candidates:[]},'en',()=>false);
    assert(crops.every(c=>!c.width && !c.height));
    return result.lines;
  };
  for(const paper of [245,10]) {
    const [line,...rest]=await check('a comet.',90,ink,[],paper);
    assert.equal(rest.length,0);
    assert.equal(line.text,'I once saw a comet.');
    assert.equal(line.rawText,'I once saw a come');
    assert(line.review && line.recoveredEnding);
    assert.equal(line.confidence,90);
  }
  for(const sample of ['A comet.','a comet now.','a comet','a comet. |']) {
    assert.deepEqual(await check(sample),[first,last]);
  }
  assert.deepEqual(await check('a comet.',65),[first,last]);
  const fail=new Error('aborted');
  assert.deepEqual(await check(fail,99,[]),[first,last]);
  assert.deepEqual(await check(fail,99,[[252,226]]),[first,last]);
  const label={box:[2590,2290,500,200],text:'Sign',confidence:87};
  assert.deepEqual(await check(fail,99,ink,[label]),[first,last,label]);
  await assert.rejects(check(fail),/aborted/);
  assert(crops.every(c=>!c.width && !c.height));
});

test('open captions link a continuation on clear paper without accepting review hints',()=>{
  const first={box:[1000,2000,1300,200],confidence:94,text:'I once saw'};
  const last={box:[1020,2250,1500,210],confidence:89,text:'a comet.'};
  const page=captionPage([[170,211],[180,235]]);
  const [joined]=groupCaptions(page,[last,first]);
  assert.deepEqual(joined,{box:[960,1960,1600,540],confidence:89,text:'I once saw a comet.',review:true});
  const hint={...first,reason:'inscription',surface:{quad:[[1000,2000],[2300,2010],[2300,2200],[1000,2190]]}};
  const hints=groupCaptions(page,[hint,{...last,reason:'inscription'}],[],{hints:true});
  assert.deepEqual(hints,[{...joined,reason:'caption'}]);
  assert.equal(hint.reason,'inscription');
  assert.equal(groupCaptions(page,[hint,last]).length,2);
  for(const change of [{confidence:72},{text:'A comet.'},{box:[1020,2390,1500,210]},{balloon:true}])
    assert.equal(groupCaptions(page,[first,{...last,...change}]).length,2);
  assert.equal(groupCaptions(captionPage([[126,222]]),[first,last]).length,2);
  assert.equal(groupCaptions(captionPage([],123),[first,last]).length,2);
  assert.equal(groupCaptions(page,[first,last],[{box:[1500,2200,240,40]}]).length,2);
});

test('admit clipped punctuation, but keep other ink out of single-line selections',()=>{
  const line={box:[1000,2000,1300,200],text:'Отойди туда.',confidence:84};
  const read=dots=>groupCaptions(captionPage(dots,250),[line])[0].box;
  assert.deepEqual(read([[229,216],[230,216],[231,216]]),[960,1960,1380,280]);
  assert.deepEqual(read([[231,216]]),line.box);
  assert.deepEqual(read([[229,216],[230,216],[231,216],[232,216],[233,216]]),line.box);
  assert.deepEqual(read([[230,204],[231,204]]),line.box);
});

import {modelInput} from '../web/reader.mjs';

test('automatic risk flags distinguish possessives, numbers, fragments and intentional names',()=>{
  const flags=(original,translation)=>reviewText({original,translation,source:'ru',locale:'en',automatic:true}).map(i=>i.reason);
  assert.deepEqual(flags('Верните мне мою книгу!','Give me your book!'),['possessive']);
  assert.deepEqual(flags('Верните мне мою книгу!','Give me my book!'),[]);
  assert.deepEqual(flags('Дай мне твою книгу','Give me your book'),[]);
  assert.deepEqual(flags('Нужно 27…','need 2…'),['numbers','fragment','capitalization']);
  assert.deepEqual(reviewText({original:'Маяк',translation:'Beaconhouse',
    glossary:[{term:'маяк',allowed:['Beacon']}]}),[{reason:'term',term:'маяк'}]);
  assert.deepEqual(reviewText({original:'Маяки',translation:'Towers',
    glossary:[{term:'Маяк',allowed:['Beacon']}]}),[]);
  assert.equal(modelInput('ТаК я их сКормил. ВЕТКА и iPhone 2К.','ru'),'Так я их скормил. ВЕТКА и iPhone 2К.');
  assert.equal(modelInput('иГра','ru',[{term:'иГра'}]),'иГра');
  assert.equal(modelInput('WordBricks','en'),'WordBricks');
});

import {validSurface,restoreSurface,letteringOverlap,surfaceBand} from '../web/surface.mjs';

test('overlap uses the lettering face on two closely stacked, inclined signs',()=>{
  const row=y=>({box:[10,y,200,100],surface:{quad:[
    [10,y+80],[210,y],[210,y+20],[10,y+100],
  ]}});
  const first=row(20),next=row(48),partial=row(30);
  const both={box:[0,0,240,160]};
  assert.equal(letteringOverlap(first,next,true),0);
  assert.equal(letteringOverlap(first,partial),.5);
  assert.equal(letteringOverlap(first,first),1);
  assert.equal(letteringOverlap(first,both),1);
  assert.equal(letteringOverlap(both,first,true),1);
  assert.ok(letteringOverlap(both,first)<.15);
  assert.deepEqual(uncoveredLines([first,next,partial],[first]),[next,partial]);
  assert.deepEqual(uncoveredLines([first,next,partial],[both]),[]);
});

test('a reviewed surface is strictly convex, inside the source box and exclusive of legacy placement',()=>{
  const quad=[[500,100],[1000,0],[990,390],[510,440]],region={...chapter.regions[0],surface:{quad}};
  const mount=r=>createPageReader({...chapter,load:async()=>translation('en'),regions:[r]});
  assert.doesNotThrow(()=>mount(region));
  assert.doesNotThrow(()=>mount({...region,surface:{quad,polarity:'light'}}));
  for(const bad of [null,{}, {quad,polarity:'auto'}, {quad:[quad[0],quad[1],quad[3],quad[2]]},
      {quad:[[499,100],...quad.slice(1)]},{quad:[quad[0],quad[0],...quad.slice(2)]},
      {quad:[[500,100.5],...quad.slice(1)]}])
    assert.throws(()=>mount({...region,surface:bad}),/Invalid page region/);
  for(const props of [{angle:0},{frame:region.box}]) assert.throws(()=>mount({...region,...props}));
});

test('low contrast ink and perspective stay inside the reviewed surface and leave ruling intact',()=>{
  const width=124,height=46,quad=[[3,10],[121,2],[117,30],[5,34]];
  const data=new Uint8ClampedArray(width*height*4);
  for(const polarity of ['dark','light']) {
    const sign=polarity==='dark'?-1:1;
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const rule=y===37;
      const ink=x>=19 && x<109 && x%13<3 && y>=15 && y<=26;
      const level=48+Math.floor(x/8)+(ink?sign*17:rule?-28:0);
      data.set([level+10,level,level-8,255],(y*width+x)*4);
    }
    const before=data.slice(),r=restoreSurface({data,width,height},quad,polarity);
    assert.equal(r.reason,undefined);
    assert.deepEqual(data,before);
    assert(r.coverage>.07 && r.coverage<.4);
    assert.deepEqual(reviewLettering(r,{size:15}).map(i=>i.reason),['low-contrast']);
    assert.ok(r.us[13*width+20]<r.us[13*width+80]);
    assert.ok(r.vs[13*width+20]<r.vs[13*width+80]);
    for(let p=0;p<width*height;p++) {
      const x=p%width,y=Math.floor(p/width);
      if(y===37 || x===0 || y===0) assert.equal(r.patch[p*4+3],0);
      if(x>=19 && x<109 && x%13<3 && y>=15 && y<=26) {
        assert.equal(r.patch[p*4+3],255);
        assert(Math.abs(r.patch[p*4+1]-48-Math.floor(x/8))<=1);
      }
    }
    assert.equal(validSurface({quad}),true);
  }
});

test('uncertain, transparent, clipped and overlarge surfaces are not erased',()=>{
  const width=64,height=16,quad=[[0,0],[64,0],[64,16],[0,16]];
  const data=new Uint8ClampedArray(width*height*4).fill(255);
  const restore=()=>restoreSurface({data,width,height},quad);
  assert.equal(restore().reason,'uncertain');
  data[3]=0;
  assert.equal(restore().reason,'transparent');
  data[3]=255;
  for(let x=0;x<64;x++) data.set([0,0,0,255],4*x);
  assert.equal(restore().reason,'intersection');
  assert.throws(()=>restoreSurface({data,width:100000,height},quad),RangeError);
});

import {createPagePreview} from '../web/reader.mjs';
test('only the separate author preview can render an explicit unapproved draft',async()=>{
  const b=translation('en');b.pack.entries[0].approved=false;
  const options={...chapter,preview:true,load:async()=>b};
  const reader=createPageReader(options),preview=createPagePreview(options);
  assert.equal((await reader.select('en')).status,'invalid');
  assert.deepEqual(reader.lines(1),[]);
  assert.equal((await preview.select('en')).status,'draft');
  assert.equal((await preview.select('en')).status,'draft');
  assert.equal(preview.lines(1)[0].text,'ena');
  assert.equal(b.pack.entries[0].approved,false);
  preview.close();
  delete b.pack.entries[0].approved;
  assert.equal((await preview.select('en')).status,'invalid');
  assert.deepEqual(preview.lines(1),[]);
});
test('a wider paper outline can only surround its source mask',()=>{
  const r=chapter.regions[0],valid=[0,0,1200,800];
  const check=props=>createPageReader({...chapter,load:async()=>translation('en'),regions:[{...r,...props}]});
  assert.doesNotThrow(()=>check({outline:valid}));
  for(const options of [{outline:[550,0,1200,800]},{outline:[0,0,750,750]},
      {outline:valid,angle:1},{outline:valid,frame:valid},{outline:[0,0,10001,800]}])
    assert.throws(()=>check(options),/Invalid page region/);
});
test('paper reconstruction rejects a compressed ink fringe as a colour sample',()=>{
  const page=sample((x,y)=>[218+x%11,214+y%8,210+x%9]);
  for(let y=11;y<36;y++) for(let x=10;x<74;x++){
    const d=x%10;
    const value=d<3?27:d<6?174:d===6?201:228;
    page.dot(x,y,[value,value-5,value-10]);
  }
  const result=restoreRegion(page,[5,3,78,40]);
  assert.equal(result.reason,undefined);
  for(let y=12;y<34;y++)for(let x=14;x<70;x++){
    if(x%10>=6)continue;
    const offset=4*((y-3)*78+x-5);
    assert.equal(result.patch[offset+3],255);
    assert(result.patch[offset]>=213);
  }
});

test('Japanese text wraps without inserted spaces or stranded punctuation, names stay intact',()=>{
  const oldDocument=globalThis.document,oldImageData=globalThis.ImageData;
  try {
    const ctx={measureText(text) {
      const width=Array.from(text).length*10;
      return {width,actualBoundingBoxLeft:0,actualBoundingBoxRight:width,
        actualBoundingBoxAscent:8,actualBoundingBoxDescent:2};
    },translate(){},putImageData(){},fillText(){}};
    globalThis.document={createElement:()=>({getContext:()=>ctx})};
    globalThis.ImageData=class {};
    const box={width:44,height:88,limits:Array(88).fill([0,44]),
      ink:[0,0,0],letterHeight:10,patch:new Uint8ClampedArray(4*44*88)};
    assert.equal(typeset({...box,lineHeight:17},'Hi').size,23);
    assert.equal(typeset({...box,lineHeight:17},'Hi',{maxSize:19}).size,19);
    assert.equal(typeset({...box,lineHeight:77},'Hi').size,16);
    const phrase='あの時、「エコー」と言った。';
    const {lines}=typeset(box,phrase);
    assert.equal(lines.map(x=>x.value).join(''),phrase);
    assert(lines.length>1 && lines.every(x=>!/[「]$|^[、。」ー]/u.test(x.value)));
    assert.equal(typeset(box,phrase,{lineLimit:1}).reason,'overflow');
    assert.equal(typeset(box,'LongName').reason,'overflow');
    assert.deepEqual(typeset(box,'путник!',{hyphenation:['пут\u00adник']}).lines.map(x=>x.value),['пут-','ник!']);
    assert.equal(typeset(box,'путник!',{hyphenation:['пут\u00adная']}).reason,'overflow');
    const hint={hyphenation:['пут\u00adник'],faces:[{family:'Test',hasGlyph:g=>g!=='-'}]};
    assert.deepEqual(typeset(box,'путник',hint),{reason:'glyphs',missing:['-']});
    assert.equal(typeset(box,'спутник',{hyphenation:['пут\u00adник']}).reason,'overflow');
    assert.equal(typeset(box,'ア/イ').lines.map(x=>x.value).join(''),'ア/イ');
    assert.ok(typeset(box,'私はモモン').lines.some(row=>row.value.includes('モモン')));
    assert.deepEqual(typeset(box,'I am\nMia').lines.map(x=>x.value),['I am','Mia']);
    assert.deepEqual(typeset(box,'пут\u00adник').lines.map(x=>x.value),['пут-','ник']);
    assert.deepEqual(typeset(box,'AB\u00adCD').lines.map(x=>x.value),['ABCD']);
    assert.equal(typeset(box,'путь\u00adник').reason,'overflow');
    assert.equal(typeset(box,'\u00ad\u200b').reason,'text');
    assert.deepEqual(typeset(box,'MOM\u200bON').lines.map(x=>x.value),['MOM','ON']);
    assert.equal(typeset(box,'Dr.\u00a0Li').reason,'overflow');
    assert.equal(typeset(box,'15\u202f000').reason,'overflow');
    const wider={...box,width:112,limits:Array(88).fill([0,112])};
    const linesOf=(text,style)=>typeset(wider,text,style).lines.map(row=>row.value);
    assert.match(typeset(wider,'Добро',{faces:[{family:'Title',hasGlyph:()=>true}]}).font,/"Title"/);
    assert.deepEqual(linesOf('See me from afar.'),['See me','from afar.']);
    assert.deepEqual(linesOf('See me from afar.',{balance:false}),['See me from','afar.']);
    assert.deepEqual(linesOf('See me from\nafar.'),['See me from','afar.']);
    assert.deepEqual(linesOf('See me from afar.',{align:'left'}),['See me from','afar.']);
  } finally {
    if(oldDocument===undefined) delete globalThis.document; else globalThis.document=oldDocument;
    if(oldImageData===undefined) delete globalThis.ImageData; else globalThis.ImageData=oldImageData;
  }
});

test('chat and menu text can keep a common ceiling and align within the safe interval',()=>{
  const oldDocument=globalThis.document,oldImageData=globalThis.ImageData;
  try {
    const ctx={measureText(text) {
      const width=text.length*Number.parseInt(this.font.split(' ')[1])*.5;
      return {width,actualBoundingBoxLeft:2,actualBoundingBoxRight:width,
        actualBoundingBoxAscent:7,actualBoundingBoxDescent:2};
    },translate(){},putImageData(){},fillText(){}};
    globalThis.document={createElement:()=>({getContext:()=>ctx})};
    globalThis.ImageData=class {};
    const box={width:140,height:30,limits:Array(30).fill([12,120]),
      ink:[0,0,0],letterHeight:17,patch:new Uint8ClampedArray(4*140*30)};
    const left=typeset(box,'Hi',{align:'left',maxSize:14.7});
    assert.equal(left.size,14);
    assert.equal(left.lines[0].x-2,13);
    assert.equal(typeset(box,'Hi',{align:'right',maxSize:14}).lines[0].x+14,119);
    assert.equal(typeset(box,'Hi',{maxSize:14}).lines[0].x,60);
    assert.ok(typeset(box,'Longer message',{maxSize:18,lineLimit:1}).size<18);
    assert.equal(typeset(box,'Hi',{maxSize:9,minSize:10}).reason,'overflow');
    assert.equal(typeset(box,'Hi',{maxSize:NaN}).reason,'size');
    assert.equal(typeset(box,'Hi',{align:'bogus'}).reason,'alignment');
    const wide={...box,height:120,limits:Array(120).fill([0,54]),letterHeight:17};
    const label=typeset(wide,'エコー。');
    assert.equal(label.lines.length,1);
    assert.equal(label.size,25);
    assert.equal(typeset(wide,'エコー。',{minSize:26}).lines.length,2);
    assert.equal(typeset(wide,'エコー。',{balance:false}).lines.length,2);
    const paragraph={...wide,letterHeight:11,limits:Array(120).fill([0,72])};
    const phrase=typeset(paragraph,'I promise');
    assert.equal(phrase.lines.length,1);
    assert.equal(phrase.size,15);
    assert.equal(typeset(paragraph,'I promise',{minSize:16}).lines.length,2);
    assert.equal(typeset(paragraph,'I promise',{balance:false}).size,17);
  } finally {
    if(oldDocument===undefined) delete globalThis.document; else globalThis.document=oldDocument;
    if(oldImageData===undefined) delete globalThis.ImageData; else globalThis.ImageData=oldImageData;
  }
});

test('engraved signs clean connected reverse shadows only inside the permitted face',()=>{
  const quad=[[0,0],[100,0],[100,60],[0,60]],width=100,height=60;
  assert.equal(validSurface({quad,finish:'wood'}),false);
  assert.equal(validSurface({quad,finish:null}),false);
  for(const light of [true,false]) {
    const data=new Uint8ClampedArray(width*height*4);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const u=x%20;
      const glyph=x>=20 && x<80 && u<8 && y>=14 && y<46;
      const shadow=x>=20 && x<80 && u>=8 && u<13 && y>=21 && y<38;
      const value=glyph?(light?239:17):shadow || x===94?(light?63:193):128;
      data.set([value,value,value,255],4*(y*width+x));
    }
    const original=data.slice(),protect=[[71,20],[74,20],[74,40],[71,40]];
    const clean=finish=>restoreSurface({width,height,data},quad,light?'light':'dark',.04,
      light?210:40,protect,undefined,undefined,finish);
    const without=clean(),withFinish=clean('engraved');
    assert.equal(withFinish.reason,undefined);
    assert.deepEqual(data,original);
    const pick=(result,x)=>[...result.patch.slice(4*(3000+x),4*(3001+x))];
    assert.equal(pick(without,32)[3],0);
    for(const x of [23,28,32,52,70]) assert.deepEqual(pick(withFinish,x),[128,128,128,255]);
    for(const x of [0,33,71,72,80,94]) assert.equal(pick(withFinish,x)[3],0);
  }
});

test('outlined light lettering restores the shadow and protects nearby midtone graphics',()=>{
  const page=sample(()=>[34,34,34]);
  for(let y=12;y<34;y++) for(let x=20;x<61;x++) {
    const value=x%12<4?0:x%12<9?249:34;
    page.dot(x,y,[value,value,value]);
    page.dot(72,y,[150,150,150]);
  }
  const quad=[[0,0],[88,0],[88,46],[0,46]],before=page.data.slice();
  const restored=restoreSurface(page,quad,'light',.1,210);
  assert.equal(restored.reason,undefined);
  assert.deepEqual(page.data,before);
  const rgba=x=>[...restored.patch.slice((20*88+x)*4,(20*88+x+1)*4)];
  assert.deepEqual(rgba(38),[34,34,34,255]);
  assert.deepEqual(rgba(42),[34,34,34,255]);
  assert.deepEqual(rgba(72),[0,0,0,0]);
  for(const extra of [{fringe:1},{fringe:-1},{fringe:NaN},{inkLimit:257},{inkLimit:1.5}]){
    assert.equal(validSurface({quad,...extra}),false);
  }
});

import {measureSurface,suggestSurface} from '../web/surface.mjs';

test('an OCR line yields a reviewable sign with the right ink polarity and tilt',()=>{
  const width=180,height=80,seed=[[14,16],[166,16],[166,64],[14,64]];
  for(const polarity of ['dark','light']) {
    const data=new Uint8ClampedArray(width*height*4);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const baseline=26+x*.145;
      const fill=x>=20 && x<161 && x%10<5 && y>=baseline-7 && y<baseline+7;
      const bg=(polarity==='dark'?187:38)+x*.08;
      const v=fill?(polarity==='dark'?94:184):bg;
      data.set([v,v,v,255],4*(x+y*width));
    }
    const patch={data,width,height},before=data.slice();
    const result=measureSurface(patch,seed);
    assert.equal(result.polarity,polarity);
    assert.equal(validSurface(result,[0,0,width,height]),true);
    const [a,b,c,d]=result.quad;
    assert.ok(b[1]-a[1]>=17 && c[1]-d[1]>=17);
    assert.ok(d[1]-a[1]<27);
    assert.equal(restoreSurface(patch,result.quad,result.polarity).reason,undefined);
    assert.deepEqual(data,before);
  }
});

test('a sign hint refuses blank, missing, clipped and unbounded inputs',()=>{
  const width=100,height=40,quad=[[2,6],[98,6],[98,29],[2,29]];
  const data=new Uint8ClampedArray(width*height*4).fill(255);
  const patch={width,height,data};
  assert.equal(measureSurface(patch,quad).reason,'uncertain');
  data[4*(17*width+50)+3]=5;
  assert.equal(measureSurface(patch,quad).reason,'transparent');
  assert.equal(measureSurface(patch,[[1,0],...quad.slice(1,3),[-3,32]]).reason,'box');
  assert.equal(suggestSurface({width:1400,height:1800},[1,1,16000,100]).reason,'box');
  assert.equal(suggestSurface({width:3200,height:4100},[0,0,10000,10000]).reason,'size');
  assert.equal(suggestSurface({width:0,height:0},[0,0,100,100]).reason,'size');
  assert.equal(validSurface(null),false);
});

test('a protected foreground cannot feed background samples or receive replacement lettering',()=>{
  const width=160,height=46,quad=[[1,1],[159,1],[159,45],[1,45]];
  const protect=[[0,8],[27,8],[43,23],[39,46],[0,46]];
  assert.ok(validSurface({quad,protect}));
  for(const bad of [null,[],[[1,2]],[[2,2],[3,3],[5,5]],[[0,0],[8,-4],[7,16]],Array(30).fill([1,2])])
    assert.equal(validSurface({quad,protect:bad}),false);
  const results=[];
  for(const colour of [0,255]) {
    const data=new Uint8ClampedArray(width*height*4);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const v=y>=13 && x<25?colour:
        y>=9 && y<36 && x>15 && x<149 && x%11<5?208:28;
      data.set([v,v,v,255],4*(y*width+x));
    }
    const result=restoreSurface({data,width,height},quad,'light',.05,undefined,protect);
    assert.equal(result.reason,undefined);
    for(const p of result.points) assert.ok(!(p%width<25 && Math.floor(p/width)>=13));
    for(let y=13;y<height;y++) for(let x=0;x<25;x++)
      assert.equal(result.patch[4*(y*width+x)+3],0);
    results.push(result);
  }
  assert.deepEqual(results[0].ink,results[1].ink);
  assert.deepEqual(results[0].patch,results[1].patch);
});

test('a glossary name can touch Japanese particles but cannot be a code prefix',()=>{
  const check=translation=>reviewText({original:'Луна.',translation,
    glossary:[{term:'Луна',allowed:['Luna']}]});
  assert.deepEqual(check('そしてLunaが来た。'),[]);
  for(const name of ['Luna2','Luna_Code','Lunar','ALuna','Lunaя'])
    assert.deepEqual(check(name),[{reason:'term',term:'Луна'}]);
});

import {typesetSurface} from '../web/surface.mjs';

test('a small relief allows one pixel for its automatic rim and honours explicit type limits',()=>{
  const oldDocument=globalThis.document,oldImageData=globalThis.ImageData;
  let strokes=0;
  try {
    const ctx={measureText(text) {
      const width=text.length*parseInt(this.font.split(' ')[1])*.7;
      return {width,actualBoundingBoxLeft:0,actualBoundingBoxRight:width,
        actualBoundingBoxAscent:6,actualBoundingBoxDescent:1};
    },getImageData:()=>({data:new Uint8ClampedArray(44*25*4)}),translate(){},
      putImageData(){},fillText(){},strokeText(){strokes++;}};
    globalThis.document={createElement:()=>({getContext:()=>ctx})};
    globalThis.ImageData=class {};
    const region={width:44,height:25,patchWidth:44,patchHeight:25,letterHeight:17,rim:'black',
      points:[],ink:[230,195,130],patch:new Uint8ClampedArray(44*25*4)};
    assert.equal(typesetSurface(region,'FOREST').size,9);
    assert.equal(strokes,1);
    assert.equal(typesetSurface(region,'FOREST',{minSize:10}).size,10);
    assert.equal(strokes,1);
    assert.equal(typesetSurface(region,'FOREST',{minSize:10,stroke:'black'}).reason,'overflow');
    assert.equal(typesetSurface(region,'FOREST',{minSize:11}).reason,'overflow');
  } finally {
    if(oldDocument===undefined) delete globalThis.document; else globalThis.document=oldDocument;
    if(oldImageData===undefined) delete globalThis.ImageData; else globalThis.ImageData=oldImageData;
  }
});

test('a stacked sign keeps graphemes upright, aligned and separated by word gaps',()=>{
  const quad=[[0,0],[22,0],[22,150],[0,150]];
  assert.equal(validSurface({quad,flow:'diagonal'}),false);
  assert.equal(validSurface({quad,flow:'stacked'}),true);
  const oldDocument=globalThis.document,oldImageData=globalThis.ImageData;
  try{
    const ctx={measureText() {
      return {width:13,actualBoundingBoxLeft:0,actualBoundingBoxRight:13,
        actualBoundingBoxAscent:10,actualBoundingBoxDescent:2};
    },getImageData(){return {data:new Uint8ClampedArray(22*150*4)};},putImageData(){},fillText(){}};
    globalThis.document={createElement:()=>({getContext:()=>ctx})};
    globalThis.ImageData=class {};
    const region={width:22,height:150,patchWidth:22,patchHeight:150,
      points:[],ink:[255,255,255],flow:'stacked',patch:new Uint8ClampedArray(22*150*4)};
    const {lines}=typesetSurface(region,'AИ\u0306 海');
    assert.deepEqual(lines.map(row=>row.value),['A','Й','海']);
    assert.ok(lines.every(row=>row.x===lines[0].x));
    assert.ok(lines[2].y-lines[1].y>lines[1].y-lines[0].y);
    assert.deepEqual(typesetSurface(region,'O‘Z Gʻ').lines.map(row=>row.value),['O‘','Z','Gʻ']);
    const faces=[{family:'Local',hasGlyph:c=>c==='海'}];
    assert.deepEqual(typesetSurface(region,'海文',{faces}),{reason:'glyphs',missing:['文']});
    assert.match(typesetSurface(region,'海',{faces}).font,/"Local"/);
    assert.equal(typesetSurface(region,'x'.repeat(100)).reason,'overflow');
    assert.equal(typesetSurface(region,' ').reason,'text');
    assert.equal(typesetSurface(region,'AAA',{minSize:120}).reason,'overflow');
    assert.equal(typesetSurface(region,'ABC',{maxSize:16}).size,16);
    assert.equal(typesetSurface(region,'ABC',{maxSize:4}).reason,'overflow');
  }finally {
    if(oldDocument===undefined) delete globalThis.document; else globalThis.document=oldDocument;
    if(oldImageData===undefined) delete globalThis.ImageData; else globalThis.ImageData=oldImageData;
  }
});

import {detectSurface} from '../web/surface.mjs';

test('recover a whole sign from its interior when tilted rules cross the selection corners',()=>{
  const width=196,height=90,seed=[[18,24],[178,24],[178,66],[18,66]];
  for(const slope of [.08,-.08,.12,-.12]) for(const light of [false,true]){
    const data=new Uint8ClampedArray(width*height*4);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++){
      const v=y-45-(x-98)*slope;
      const ink=(Math.abs(v)<=7 && x%9<5 && x>=36 && x<160) || Math.abs(Math.abs(v)-25)<1.5;
      const c=(ink===light)?78:37;
      data.set([c+12,c,c-12,255],4*(y*width+x));
    }
    const patch={data,width,height},before=data.slice(),result=detectSurface(patch,seed);
    assert.equal(result.polarity,light?'light':'dark');
    const [a,b,c,d]=result.quad;
    assert.equal(a[0],18);assert.equal(b[0],178);
    assert.ok(Math.abs(b[1]-a[1]-160*slope)<=2);
    assert.ok(Math.abs(c[1]-d[1]-160*slope)<=2);
    const restored=restoreSurface(patch,result.quad,result.polarity);
    assert(!restored.reason);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++){
      const v=y-45-(x-98)*slope,p=4*(y*width+x);
      if(Math.abs(Math.abs(v)-25)<1.5) assert.equal(restored.patch[p+3],0);
      if(Math.abs(v)<=7 && x%9<5 && x>=36 && x<160) assert.equal(restored.patch[p+3],255);
    }
    assert.deepEqual(data,before);
  }
});

test('match broad, soft ink while retaining hard edges and tiny lettering',()=>{
  for(const [height,soft] of [[44,false],[44,true],[11,true]]){
    const width=160,quad=[[0,0],[width,0],[width,height],[0,height]];
    const data=new Uint8ClampedArray(width*height*4);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++){
      const dist=Math.min(x-10,149-x,y-2,height-y-3,3-Math.abs(x%18-8));
      const coverage=soft ? Math.max(0,Math.min(1,(dist+1.5)/4)) : Number(dist>=0);
      const v=195-coverage*134;
      data.set([v,v,v,255],4*(y*width+x));
    }
    const result=restoreSurface({data,width,height},quad);
    assert.equal(result.reason,undefined);
    if(soft && height>12) assert.ok(result.softness>.5 && result.softness<=1.4);
    else assert.equal(result.softness,0);
  }
});

import {translator} from '../web/engine.mjs';

// Simulate the browser provider without fetching a model. Fail on any
// unplanned extra inference, including retries after an ordinary error.
async function withDraft(responses, check, catalog={}) {
  const called=[];
  const platform={availability:async()=>'available',create:async()=>({
    translate:async text=>{
      called.push(text);
      const result=responses.shift();
      if(result instanceof Error) throw result;
      assert.equal(typeof result,'string');
      return result;
    },
    destroy(){},
  })};
  const engine=translator(catalog,{platform});
  try {
    await check(engine,called);
    assert.equal(responses.length,0);
  } finally {
    await engine.close();
  }
}

test('draftLine preserves source, catalogue and intent while normalizing OCR before local inference',async()=>{
  await withDraft(['I told you!','I waited for the boat.','Raw','Raw'],async(engine,calls)=>{
    const draft=(text,ocr=true)=>engine.draftLine(text,'ru','en',{ocr});
    const shout=await draft('Я ТЕБЕ СКАЗАЛА!');
    assert.equal(shout.text,'I TOLD YOU!');
    assert(shout.adjustments.includes('case'));
    assert.equal((await draft('Я ждала... лодку.')).text,'I waited for the boat.');
    await draft('ООН И ЕС!');
    await draft('Я ТЕБЕ СКАЗАЛА!',false);
    assert.equal((await draft('ВЕРНИТЕ МНЕ КЛЮЧИ!')).text,'My keys, please!');
    assert.equal((await draft('ПРИВЕТ, МИР!')).text,'Hello, world!');
    assert.deepEqual(calls,['Я тебе сказала!','Я ждала… лодку.','ООН И ЕС!','Я ТЕБЕ СКАЗАЛА!']);
  },{en:{'ВЕРНИТЕ МНЕ КЛЮЧИ!':'My keys, please!'}});
});

test('a suspect possessive allows only one checked local alternative',async()=>{
  const bad='give me back your keys!';
  for(const [alternate,expected] of [
    ['Return my keys !','Return my keys!'],['Return keys !',bad],['Return my 2 keys !',bad],
    ['Return your keys !',bad],['My keys?',bad],['',bad],
  ]) await withDraft([bad,alternate],async(engine,calls)=>{
    const result=await engine.draftLine('Верните мне ключи!','ru','en',{ocr:true});
    assert.equal(result.text,expected);
    assert.deepEqual(result.adjustments,expected===bad?[]:['possessive']);
    assert.deepEqual(calls,['Верните мне ключи!','Верните мне ключи !']);
  });
});

test('only single-choice names are protected, and only intact placeholders may return',async()=>{
  const glossary=[{term:'Руна',allowed:['Rune']},{term:'Маяк',allowed:['Beacon']}];
  const original='Руна, Руна! Где Маяк?';
  const base='Run, run! Where is the lighthouse?';
  for(const [alternative,expected] of [
    ['[[WB0]], [[WB1]]! Where is [[WB2]]?','Rune, Rune! Where is Beacon?'],
    ['[[WB0]], [[WB0]]! Where is [[WB2]]?',base],
    ['[[WB0]], [[WB1]]! Where is [[WB1]] [[WB2]]?',base],
    ['[[WB0]], [[WB1]]! Where is [[WB2]] [[WB3]]?',base],
    ['[[WB0]], [[WB1]]! Where is WB2?',base],
    ['[[WB0]], [[WB1]]! Where is the lighthouse?',base],
    ['[[WB0]], [[WB1]]! Where is 1 [[WB2]]?',base],
  ]) await withDraft([base,alternative],async(engine,calls)=>{
    const result=await engine.draftLine(original,'ru','en',{glossary});
    assert.equal(result.text,expected);
    assert.deepEqual(result.adjustments,expected===base?[]:['glossary']);
    assert.deepEqual(calls,[original,'[[WB0]], [[WB1]]! Где [[WB2]]?']);
  });
  await withDraft(['Towers','Tower.','A marker.','Hi, Rune!'],async(engine,calls)=>{
    await engine.draftLine('Маяки','ru','en',{glossary});
    await engine.draftLine('Маяк.','ru','en',{glossary:[{term:'Маяк',allowed:['Beacon','Lighthouse']}]});
    await engine.draftLine('Руна [[WB0]].','ru','en',{glossary});
    await engine.draftLine('Привет, Руна!','ru','en',{glossary});
    assert.equal(calls.length,4);
  });
});

test('a complete glossary line keeps its own punctuation and ordinary names keep the original context',async()=>{
  const glossary=[{term:'Спаси меня!',allowed:['Save me!']},{term:'Я не...',allowed:['I can’t…']},
    {term:'Мира',allowed:['Mira']},{term:'Мира?',allowed:['Mira, is that you?']}];
  const engine=translator({}, {platform:null,bergamot:{async translate(){assert.fail('local glossary needs no model');}}});
  for(const [text,translation] of [['Спаси меня!','Save me!'],['Я не...','I can’t…'],['Мира?','Mira, is that you?'],
    ['«Мира!»','«Mira!»'],['— Мира!','— Mira!'],[' Спаси меня! ',' Save me! ']]) {
    const line=await engine.draftLine(text,'ru','en',{glossary,ocr:true});
    assert.deepEqual(line,{text:translation,adjustments:['glossary']});
  }
  for(const [original,translation] of [['Спаси меня!','Save me!!'],['Я не...','I can’t…...']]) {
    const issues=reviewText({original,translation,glossary,automatic:true});
    assert(issues.some(i=>i.reason==='term' && i.term===original));
    assert(!reviewText({original,translation,glossary}).some(i=>i.reason==='term'));
  }
});

test('local alignment keeps prepositions and punctuation and rejects malformed spans without parsing markup',async()=>{
  const glossary=[{term:'Луне',allowed:['Luna']},{term:'Руна',allowed:['Rune']}];
  const source='Я отдал книгу Луне.';
  const base='I gave the book to the moon.';
  for(const [answer,expected] of [
    ['I gave the book <span data-i="0">to the moon.</span>','I gave the book to Luna.'],
    ['I gave the book <span data-i="0">to Luna</span> .','I gave the book to Luna.'],
    ['I gave the book <span data-i="0">to Luna</span> <span data-i="0">again</span>.',base],
    ['I gave the book <span data-i="1">to Luna</span>.',base],
    ['I gave the book <span data-i="0"><img src=x></span>.',base],
    ['I gave <i>the book</i> <span data-i="0">to Luna.</span>',base],
    ['I gave the book to Luna.',base],
    [null,base],
  ]) {
    const called=[];
    const bergamot={translate:async request=>{
      called.push(request);
      if(request.html && answer===null) throw Error('local alignment unavailable');
      return {target:{text:request.html?answer:base}};
    }};
    const t=translator({},{platform:null,bergamot});
    const result=await t.draftLine(source,'ru','en',{glossary});
    assert.equal(result.text,expected);
    assert.deepEqual(called.map(r=>[r.html,r.text]),[
      [false,source],[true,'Я отдал книгу <span data-i="0">Луне</span>.']]);
    assert.equal((await t.draftLine('«Руна?!»','ru','en',{glossary})).text,'«Rune?!»');
    assert.equal(called.length,2);
    await t.close();
  }
});

test('device abort, source language and lookup never trigger another provider',async()=>{
  const abort=new Error('cancelled');abort.name='AbortError';
  await withDraft([abort],async(engine,calls)=>{
    await assert.rejects(engine.draftLine('Не говори ему!','ru','en'),{name:'AbortError'});
    assert.equal((await engine.draftLine('Север!','ru','ru')).text,'Север!');
    assert.equal((await engine.draftLine('Замок','ru','en',{context:'lock'})).text,'Lock');
    assert.deepEqual(calls,['Не говори ему!']);
  });
});

test('an optional device retry does not download a fallback model on failure',async()=>{
  let fallback=false,attempts=0;
  const platform={availability:async()=>'available', create:async()=>({
    async translate(){
      if(++attempts===1) return 'give me back your bag!';
      throw Error('device busy');
    },
    destroy(){},
  })};
  const engine=translator({},{platform,bergamot:{translate(){fallback=true;}}});
  const result=await engine.draftLine('Верни мне сумку!','ru','en');
  assert.equal(result.text,'give me back your bag!');
  assert.equal(attempts,2);
  assert.equal(fallback,false);
  await engine.close();
});

test('split keeps text in reading order, independent language offsets and no inherited approvals',()=>{
  const line={page:7,box:[105,122,605,301],original:'Бегите! Сюда…',text:'Run! Over here…',
    id:'a',approved:true,revision:'old'};
  const halves=splitLine(line,{axis:'x',at:405,reverse:true,originalAt:7,textAt:4});
  assert.deepEqual(halves,[
    {page:7,box:[405,122,305,301],original:'Бегите!',text:'Run!',approved:false},
    {page:7,box:[105,122,300,301],original:'Сюда…',text:'Over here…',approved:false}
  ]);
  assert.deepEqual(line.box,[105,122,605,301]);
  assert.deepEqual(uncoveredLines([line],halves),[]);
  assert.deepEqual(uncoveredLines([line],halves.slice(0,1)),[line]);
  // Two duplicates or a gap between boxes still merit a review.
  assert.deepEqual(uncoveredLines([line],[halves[0],halves[0]]),[line]);
  assert.deepEqual(uncoveredLines([line],[halves[0],{box:[105,122,295,301]}]),[line]);
  const vertical=splitLine({...line,original:'',text:'先終'},{axis:'y',at:275,originalAt:0,textAt:1});
  assert.deepEqual(vertical.map(e=>e.box),[[105,122,605,153],[105,275,605,148]]);
  assert.deepEqual(vertical.map(e=>e.text),['先','終']);
  assert.deepEqual(uncoveredLines([line],vertical),[]);
});

test('split rejects invalid geometry, signs and breaks inside a grapheme',()=>{
  const line={page:1,box:[1,1,500,300],original:'🤝о́к',text:'✍️ok'};
  const split={axis:'x',at:200,textAt:2,originalAt:2};
  for(const change of [{axis:'z'},{at:1},{at:501},{at:90.5},{originalAt:1},
    {originalAt:3},{textAt:-1},{textAt:5},{textAt:1},{reverse:1}])
    assert.throws(()=>splitLine(line,{...split,...change}),TypeError);
  assert.throws(()=>splitLine({...line,surface:{}},split),TypeError);
  assert.deepEqual(splitLine(line,split).map(e=>e.original),['🤝','о́к']);
});

import {reviewLettering} from '../web/visual.mjs';

test('local lettering review estimates contrast and legibility at reader width, not source width',()=>{
  const page=sample(()=>[234,232,230]);
  for(let y=12;y<31;y++) for(let x=24;x<28;x++) page.dot(x,y,[12,14,16]);
  const region=restoreRegion(page,[8,6,72,34]);
  const before=region.patch.slice();
  assert.deepEqual(reviewLettering(region,{size:24},{scale:.5}),[]);
  const warnings=reviewLettering(region,{size:24},{scale:.35,ink:[202,195,190]});
  assert.deepEqual(warnings.map(i=>i.reason),['small-type','low-contrast']);
  assert.ok(warnings[1].ratio<2 && warnings[1].ratio>1);
  assert.deepEqual(reviewLettering(region,{size:24},{scale:.35,minSize:8}),[]);
  assert.deepEqual(reviewLettering(region,{reason:'overflow'}),[{reason:'overflow'}]);
  assert.throws(()=>reviewLettering(region,{size:24},{scale:0}),RangeError);
  assert.deepEqual(region.patch,before);
});

test('warn if a protected glyph-sized stroke enters the selection without erasing it',()=>{
  const page=sample(()=>[250,250,250]);
  for(let y=14;y<32;y++) for(let x=24;x<28;x++) page.dot(x,y,[0,0,0]);
  for(let y=15;y<32;y++) for(let x=6;x<12;x++) page.dot(x,y,[5,5,5]);
  const region=restoreRegion(page,[8,6,72,34]);
  assert.equal(region.patch[4*(12*72+1)+3],0);
  assert.deepEqual(reviewLettering(region,{size:22}),[{reason:'edge-ink'}]);
  for(let y=0;y<46;y++) page.dot(8,y,[5,5,5]);
  assert.deepEqual(reviewLettering(restoreRegion(page,[8,6,72,34]),{size:22}),[]);
});

test('a balloon arc leaving both edges of a crop is protected without a false leftover warning',()=>{
  const page=sample(()=>[255,255,255]);
  for(let y=13;y<33;y++) for(let x=34;x<39;x++) page.dot(x,y,[12,12,12]);
  for(let x=0;x<=24;x++) for(let a=0;a<3;a++) page.dot(x,21-Math.round(x*.875)+a,[5,5,5]);
  const region=restoreRegion(page,[8,6,72,34]);
  assert.equal(region.edgeInk,false);
  assert.equal(region.patch[4*(6*72+3)+3],0);
});

test('a tap returns the nearest visible translation only in the currently selected verified edition',async()=>{
  const reader=createPageReader({...chapter,load:async code=>translation(code)});
  const point={x:30,y:97,width:400,height:600};
  assert.equal(reader.pick(1,point),null);
  await reader.select('en');
  const second=reader.pick(1,point);
  assert.deepEqual(second,{id:'b',text:'enb',box:[500,1000,500,500]});
  second.box[0]=0;
  assert.equal(reader.pick(1,point).box[0],500);
  assert.equal(reader.pick(2,point),null);
  assert.equal(reader.pick(1,{...point,radius:0}),null);
  assert.equal(reader.pick(1,{...point,x:-1}),null);
  assert.equal(reader.pick(1,{...point,width:0}),null);
  assert.equal(reader.pick(1,{...point,y:Infinity}),null);
  assert.equal(reader.pick(1,{...point,x:320}),null);
  await reader.select('ja');
  assert.equal(reader.pick(1,point).text,'jab');
  reader.close();
  assert.equal(reader.pick(1,point),null);
});

test('tap checks the actual angled sign, not an empty corner of its bounding box',async()=>{
  const s={...chapter.regions[0],box:[0,0,6000,6000],
    surface:{quad:[[0,0],[6000,5000],[6000,6000],[0,1000]]}};
  const reader=createPageReader({...chapter,regions:[s,...chapter.regions.slice(1)],
    load:async code=>translation(code)});
  await reader.select('en');
  assert.equal(reader.pick(1,{x:200,y:200,width:400,height:400}).id,'a');
  assert.equal(reader.pick(1,{x:210,y:25,width:400,height:400}),null);
  const bad=translation('en');
  bad.pack.entries[1].revision='stale';
  const stale=createPageReader({...chapter,load:async()=>bad});
  await stale.select('en');
  assert.equal(stale.pick(1,{x:30,y:20,width:400,height:600}),null);
});

test('a tap can read a whole sign in author order without merging paint boxes or adjacent pages',async()=>{
  const regions=chapter.regions.map(r=>({...r,group:'notice'}));
  const reader=createPageReader({...chapter,regions,load:async code=>translation(code)});
  await reader.select('en');
  assert.deepEqual(reader.pick(1,{x:30,y:71,width:400,height:600}),
    {id:'b',text:'ena\nenb',box:[500,0,500,1500]});
  assert.equal(reader.lines(1).length,2);
  assert.equal(reader.pick(2,{x:30,y:130,width:400,height:600}).text,'enc');
  assert.throws(()=>createPageReader({...chapter,regions:[{...regions[0],group:''}],load:async()=>{}}));
});

test('an opposite-colour compression halo is removed only around strong lettering on smooth paper',()=>{
  const width=132,height=32,quad=[[0,0],[132,0],[132,32],[0,32]];
  for(const polarity of ['light','dark']) {
    const data=new Uint8ClampedArray(width*height*4);
    const step=polarity==='light'?1:-1;
    const bg=step===1?50:205;
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const dx=Math.abs((x%16)-8);
      const bar=dx<=1 && y>=8 && y<=23;
      const ring=dx===3 && y>=8 && y<=23;
      const rule=x===4 && y<5;
      const shade=bg+step*(bar?140:ring?-8:rule?-47:0);
      data.set([shade,shade,shade,255],4*(y*width+x));
    }
    const input={data,width,height},before=data.slice();
    const recovered=restoreSurface(input,quad,polarity,.04);
    assert.equal(recovered.reason,undefined);
    const pixel=(x,y)=>4*(y*width+x);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const i=pixel(x,y);
      if(x===4 && y<5) assert.equal(recovered.patch[i+3],0);
      else assert.equal(recovered.patch[i+3]?recovered.patch[i]:data[i],bg);
    }
    const plain=restoreSurface(input,quad,polarity,0);
    assert.equal(plain.patch[pixel(5,15)+3],0);
    assert.deepEqual(data,before);
  }
});

import {inscriptionPairs,splitInscription} from '../web/inscriptions.mjs';

test('only isolated, tightly aligned lines on the same sign form a draft phrase',()=>{
  const line=(original,y,w=400,x=2500-w/2)=>({page:2,original,surface:{
    polarity:'light',quad:[[x,y],[x+w,y-12],[x+w+4,y+88],[x+4,y+100]]}});
  const top=line('БЕЛЫЙ',1400),bottom=line('ПАРУС',1516,520);
  const [pair]=inscriptionPairs([bottom,top]);
  assert.deepEqual(pair.rows,[top,bottom]);
  assert.equal(pair.original,'БЕЛЫЙ ПАРУС');
  assert.deepEqual(splitInscription(pair,'WHITE SAIL'),['WHITE','SAIL']);
  assert.deepEqual(splitInscription(pair,'A LONE WHITE SAIL'),['A LONE','WHITE SAIL']);
  for(const phrase of ['','BOAT','西洋帆船','ONE /',null]) assert.equal(splitInscription(pair,phrase),null);
  for(const other of [
    {...bottom,page:3},line('ПАРУС',1650),line('ПАРУС',1510,500,2600),line('2018',1510),
    line('ОТКРЫТО!',1510),line('ООО',1510),line('парус',1510),line('ПАРУС',1510,1200),
    {...bottom,surface:{...bottom.surface,polarity:'dark'}},
    {...bottom,surface:{...bottom.surface,flow:'stacked'}},
    {...bottom,surface:{quad:[]}}, {...bottom,surface:undefined},
  ]) assert.deepEqual(inscriptionPairs([top,other]),[]);
  assert.deepEqual(inscriptionPairs([top,bottom,line('МОРЯ',1632)]),[]);
  assert.deepEqual(inscriptionPairs([top,bottom,{...bottom}]),[]);
  assert.equal(inscriptionPairs([top,bottom,line('ЦЕНА 45',1632)]).length,1);
  assert.equal(inscriptionPairs([top,bottom].map(({original,...other})=>({...other,text:original}))).length,1);
});

test('draft inscriptions use a single inference with normal capitalization, respecting author choices',async()=>{
  await withDraft(['White sail','FIRST: STORM'],async(engine,calls)=>{
    const options={ocr:true,inscription:true};
    const name='БЕЛЫЙ ПАРУС';
    const draft=await engine.draftLine(name,'ru','en',options);
    assert.equal(draft.text,'WHITE SAIL');
    assert.deepEqual(draft.adjustments,['case']);
    await engine.draftLine('ПЕРВЫЙ: ШТОРМ','ru','en',options);
    assert.deepEqual(calls,['Белый парус','ПЕРВЫЙ: ШТОРМ']);
    const glossary=[{term:'КРАСНЫЙ ПАРУС',allowed:['Red Sail']},{term:'Замок',allowed:['Fortress']}];
    for(const [source,expected] of [['КРАСНЫЙ ПАРУС','Red Sail'],['Замок','Fortress']]) {
      assert.deepEqual(await engine.draftLine(source,'ru','en',{...options,glossary}),
        {text:expected,adjustments:['glossary']});
    }
  },{en:{'КРАСНЫЙ ПАРУС':'CRIMSON CANVAS','Замок':'Castle'}});
});

import {letteringGroups} from '../web/reader.mjs';
test('transcript groups preserve source objects, page identity and explicit order',()=>{
  const a={group:'panel',page:1}, b={group:'panel',page:2}, c={group:'panel',page:1};
  const d={id:'panel',page:1},e={group:' ',page:1},f={group:' ',page:1};
  const groups=letteringGroups([a,d,b,c,e,f]);
  assert.deepEqual(groups,[[a,c],[d],[b],[e],[f]]);
  assert.equal(groups[0][1],c);
  assert.deepEqual(letteringGroups([]),[]);
});
import {nearestLettering} from '../web/reader.mjs';

test('hosts rendering their own page can enlarge a valid line without a second text pack',()=>{
  const sign={box:[0,0,6000,6000],surface:{quad:[[0,0],[6000,5000],[6000,6000],[0,1000]]}};
  const b={box:[5000,300,1200,500]};
  const hit=(x,y)=>nearestLettering([null,{},sign,b],{x,y,width:400,height:400});
  assert.equal(hit(200,200),sign);
  assert.equal(hit(210,25),b);
  assert.equal(hit(120,25),null);
  assert.equal(hit(NaN,12),null);
  assert.equal(nearestLettering([],{x:100,y:11,width:400,height:400}),null);
});

test('compressed rows can span a whole caption or meet a dark frame through a weak bridge',()=>{
  for(const attached of [false,true]) {
    const page=sample(()=>[240,240,240]),ink=[20,20,20],fringe=[170,170,170];
    for(let x=20;x<62;x+=9) for(let y=9;y<17;y++) page.dot(x,y,ink);
    // Joined through antialiasing. The lower line has seven distinct stems.
    for(let x=12;x<=75;x++) {
      page.dot(x,31,fringe);
      if((x-12)%10<3) for(let y=26;y<35;y++) page.dot(x,y,ink);
    }
    if(attached) {
      for(let y=0;y<46;y++) page.dot(78,y,ink);
      for(let x=76;x<78;x++) page.dot(x,31,fringe);
    }
    const result=restoreRegion(page,[8,6,72,34]);
    const pixel=(x,y)=>[...result.patch.slice(4*((y-6)*72+x-8),4*((y-6)*72+x-7))];
    for(let x=12;x<=75;x++) assert.deepEqual(pixel(x,31),[240,240,240,255]);
    if(attached) assert.equal(pixel(78,31)[3],0);
  }
});

test('a solid rule or a single mark touching the frame must stay protected',()=>{
  const page=sample(()=>[240,240,240]),ink=[20,20,20];
  for(let x=20;x<62;x+=9) for(let y=9;y<17;y++) page.dot(x,y,ink);
  for(let x=11;x<=75;x++) page.dot(x,32,ink);
  for(let y=25;y<=32;y++) page.dot(12,y,ink);
  const result=restoreRegion(page,[8,6,72,34]);
  assert.equal(result.patch[4*((32-6)*72+18)+3],0);
  assert.equal(result.edgeInk,false);
});

test('warn the reviewer about a letter-sized row that cannot be separated safely',()=>{
  const page=sample(()=>[240,240,240]),ink=[20,20,20];
  for(let x=20;x<62;x+=9) for(let y=9;y<17;y++) page.dot(x,y,ink);
  for(let x=12;x<=75;x++) {
    page.dot(x,35,ink);
    if((x-12)%10<3) for(let y=31;y<39;y++) page.dot(x,y,ink);
  }
  const result=restoreRegion(page,[8,6,72,34]);
  assert.equal(result.patch[4*((35-6)*72+18)+3],0);
  assert.deepEqual(reviewLettering(result,{size:22}),[{reason:'edge-ink'}]);
});

test('a weak compression ring fades into flat paper but a neighbouring line remains intact',()=>{
  const page=sample(()=>[240,240,240]);
  for(let y=10;y<38;y++) for(let x=18;x<43;x++){
    const d=Math.abs(x-30);
    const value=d<2?24:d<=4?188:d===5?219:d===6?247:240;
    page.dot(x,y,[value,value,value]);
  }
  for(let y=0;y<46;y++) page.dot(11,y,[18,18,18]);
  const result=restoreRegion(page,[8,6,72,34]);
  const pixel=x=>result.patch[4*((23-6)*72+x-8)];
  for(const x of [24,25,35,36]) assert(Math.abs(pixel(x)-240)<5);
  assert.equal(result.patch[4*((23-6)*72+3)+3],0);
});

test('small groups of different capitals suggest menu labels, never a repeated line or cross-page dialogue',async()=>{
  const {menuLabels}=await import('../web/engine.mjs');
  const label=(text,h=120,page=1)=>({text,box:[100,200,970,h],page});
  const a=label('РЕЗУЛЬТАТ'),b=label('ЭКРАН'),c=label('ПАРОЛЬ',150);
  const no=[label('Продолжить'),label('ПОДОЖДИ!'),label('МИР'),label('НПВС'),label('ГЛАВА',430),
    label('ВХОД',75),label('СКАЧАТЬ',120,2),label('BUTTON')];
  assert.deepEqual([...menuLabels([a,b,{...a},...no])],[]);
  assert.deepEqual([...menuLabels([a,b,c,...no])],[a,b,c]);
  const draft={...a,original:'СКАЧАТЬ',text:'Download'};
  assert.deepEqual([...menuLabels([draft,b,c])],[draft,b,c]);
});

test('optional local UI context keeps a single clean word, never the carrier or an ambiguous name',async()=>{
  for(const [alternative,expected] of [
    ['Menu: Password','PASSWORD'],['Menu: Back-up','BACK-UP'],['Menu: Pass word','RAW'],
    ['Other: Secret','RAW'],['Menu: 4','RAW'],['Menu:','RAW'],['Menu: <b>Word</b>','RAW'],
    ['Menu: • New','RAW'],[new Error('optional model failure'),'RAW'],
  ]) {
    const calls=[];
    const engine=translator({}, {platform:null,bergamot:{async translate({text}) {
      calls.push(text);
      if(calls.length>1 && alternative instanceof Error) throw alternative;
      return {target:{text:calls.length===1?'RAW':alternative}};
    }}});
    const result=await engine.draftLine('ПАРОЛЬ','ru','en',{menuLabel:true});
    assert.deepEqual(calls,['ПАРОЛЬ','Меню: Пароль']);
    assert.deepEqual(result,{text:expected,adjustments:expected==='RAW'?[]:['label']});
  }
  const calls=[];
  const engine=translator({en:{'ПРОФИЛЬ':'Account'}},{platform:null,bergamot:{async translate({text}) {
    calls.push(text);
    return {target:{text:'RAW'}};
  }}});
  const draft=(s,options={})=>engine.draftLine(s,'ru','en',{menuLabel:true,...options});
  await draft('ПАРОЛЬ',{context:'phrase'});
  await draft('ГЛАВА',{glossary:[{term:'Глава',allowed:['RAW','Leader']}]});
  await draft('СКАЧАТЬ',{menuLabel:false});
  await draft('СТОП!');
  await draft('ООН');
  await draft('КАРТА',{adjacent:{before:'На столе'}});
  assert.equal((await draft('ПРОФИЛЬ')).text,'Account');
  assert.equal((await draft('ЭКРАН',{glossary:[{term:'Экран',allowed:['Monitor']}]})).text,'Monitor');
  assert.deepEqual(calls,['ПАРОЛЬ','ГЛАВА','СКАЧАТЬ','СТОП!','ООН','КАРТА']);
  await withDraft(['Device result'],async(engine,calls)=>{
    await engine.draftLine('ПАРОЛЬ','ru','en',{menuLabel:true});
    assert.deepEqual(calls,['ПАРОЛЬ']);
  });
});

test('tight OCR boxes may use blank paper, never an adjacent stroke, a neighbour, or a working box',async t=>{
  const {suggestLetteringBox}=await import('../web/inscriptions.mjs');
  const prior=globalThis.document,oldImage=globalThis.ImageData;
  t.after(()=>{
    if(prior) globalThis.document=prior; else delete globalThis.document;
    if(oldImage) globalThis.ImageData=oldImage; else delete globalThis.ImageData;
  });
  const page={width:100,height:100,data:new Uint8ClampedArray(40000).fill(255)};
  const dot=(x,y,v=0)=>page.data.fill(v,4*(y*100+x),4*(y*100+x)+3);
  for(let x=33;x<68;x+=7) for(let y=43;y<=56;y++) for(let k=0;k<2;k++) dot(x+k,y);
  const crop=(a,b,w,h)=>{
    const data=new Uint8ClampedArray(w*h*4);
    for(let i=0;i<h;i++) data.set(page.data.subarray(4*((b+i)*100+a),4*((b+i)*100+a+w)),4*i*w);
    return {width:w,height:h,data};
  };
  page.getContext=()=>({getImageData:crop});
  globalThis.document={createElement:()=>{
    let x=0,y=0;
    const ctx={drawImage(_,a,b){x=-a;y=-b;},getImageData(a,b,w,h){return crop(x+a,y+b,w,h);},
      measureText(text){return {width:text.length*11,actualBoundingBoxLeft:0,actualBoundingBoxRight:text.length*11,
        actualBoundingBoxAscent:8,actualBoundingBoxDescent:2};},
      translate(){},putImageData(){},fillText(){}};
    return {getContext:()=>ctx};
  }};
  globalThis.ImageData=class {};
  const original=[3000,4000,4000,2000],copy=page.data.slice();
  assert.equal(typeset(prepareLettering(page,original),'Test').reason,'overflow');
  const box=suggestLetteringBox(page,original,'Test');
  assert.ok(box && box[2]>=4400 && box[2]<=4800);
  assert.deepEqual(original,[3000,4000,4000,2000]);
  assert.deepEqual(page.data,copy);
  assert.equal(suggestLetteringBox(page,original,'Hi'),undefined);
  assert.equal(suggestLetteringBox(page,original,'Test',{avoid:[[7000,4900,25,25]]}),undefined);
  assert.equal(suggestLetteringBox(page,original,'Longer'),undefined);
  dot(70,50,190);
  assert.equal(suggestLetteringBox(page,original,'Test'),undefined);
  dot(70,50,255);
  for(let y=28;y<77;y++) dot(50,y);
  assert.equal(suggestLetteringBox(page,original,'Test'),undefined);
});

test('a glossary can keep standalone artwork names out of a Russian automatic draft',async()=>{
  const {preservedLabels}=await import('../web/engine.mjs');
  const {checkLabelNames}=await import('../web/balloons.mjs');
  const glossary=['Bright Lane','NewTown','Mix_08','new-four'].map(term=>({term,allowed:[term]}));
  glossary.push({term:'Town',allowed:['Town','City']},{term:'One',allowed:['Два']},
    {term:'Город',allowed:['Город']},{term:'AT',allowed:['AT']});
  const names=preservedLabels('ru',glossary);
  assert.deepEqual(names,['Bright Lane','NewTown','Mix_08','new-four']);
  assert.deepEqual(preservedLabels('fr',glossary),[]);
  const line={box:[1200,300,2700,350],text:'МехТопн',confidence:94};
  const source=[line,{...line,text:'Брифт Лане'},{...line,text:'Мы придём?'},
    {...line,text:'Mix_08'},{...line,text:'NewTown!'}];
  const candidates=[{...line,text:'Мик_08',confidence:30,reason:'confidence'}];
  const scan={lines:source,candidates},copy=structuredClone(scan);
  const created=[],ownerDocument={createElement:()=>{
    const part={getContext:()=>({drawImage(){}})};
    created.push(part);return part;
  }};
  const canvas={width:1200,height:2000,ownerDocument};
  const latin={...termCheck([]),read:async(part,mode)=>{
    assert.equal(mode,'7');
    assert.equal(part.height,40);
    return (created.length===1?['NewTown']:created.length===2?['Bright','Lane']:['Mix_08']).map(text=>({text,confidence:94}));
  }};
  const result=await checkLabelNames(canvas,scan,latin,names);
  assert.deepEqual(scan,copy);
  assert.deepEqual(result.lines.map(row=>row.text),['Мы придём?','NewTown!']);
  assert.deepEqual(result.candidates.filter(e=>e.reason==='preserve').map(e=>[e.text,e.rawText]),
    [['NewTown','МехТопн'],['Bright Lane','Брифт Лане'],['Mix_08',undefined],['Mix_08','Мик_08']]);
  assert.equal(latin.remaining,5);
  assert.ok(created.every(r=>r.width===0 && r.height===0));
  for(const [text,confidence] of [['NEWTOWN',96],['NewTown',71],['Town',95],['NewTown!',95]]) {
    const weak={...termCheck([]),read:async()=>[{text,confidence}]};
    const one={lines:[line],candidates:[]};
    assert.deepEqual(await checkLabelNames(canvas,one,weak,names),one);
  }
  const limited={...termCheck([]),remaining:1,read:async()=>{throw Error('offline')}};
  const restored=await checkLabelNames(canvas,{lines:[line,line],candidates:[]},limited,names);
  assert.equal(restored.lines.length,2);
  assert.equal(restored.lines[0].termCheck,'unavailable');
  assert.equal(limited.remaining,0);
  assert.equal(created.at(-1).height,0);
});

test('automatic display faces stay inside the selection and reject a neighbouring frame or cut stroke',async t=>{
  const {suggestLabelSurface}=await import('../web/inscriptions.mjs');
  const previous=globalThis.document,oldImage=globalThis.ImageData;
  t.after(()=>{
    if(previous) globalThis.document=previous; else delete globalThis.document;
    if(oldImage) globalThis.ImageData=oldImage; else delete globalThis.ImageData;
  });
  const width=500,height=1000;
  function sample(x,y,w,h) {
    const data=new Uint8ClampedArray(w*h*4);
    for(let j=0;j<h;j++) for(let i=0;i<w;i++) {
      const left=x+i-104,top=y+j-204-Math.floor(left/18);
      const mark=left>=0 && left<92 && left%10<=2 && top>=0 && top<15;
      const c=mark?210:18;
      data.set([c,c,c,255],4*(j*w+i));
    }
    return {width:w,height:h,data};
  }
  globalThis.ImageData=class {};
  globalThis.document={createElement:()=>{
    let x=0,y=0;
    const ctx={drawImage(_,a,b){x=-a;y=-b;},getImageData(a,b,w,h){return sample(x+a,y+b,w,h);},
      measureText(text){return {width:text.length*10,actualBoundingBoxLeft:0,actualBoundingBoxRight:text.length*10,
        actualBoundingBoxAscent:8,actualBoundingBoxDescent:2};},
      translate(){},putImageData(){},fillText(){}};
    return {getContext:()=>ctx};
  }};
  const page={width,height,getContext:()=>({getImageData:sample})};
  const box=[2000,2000,2000,260];
  const hint=suggestLabelSurface(page,box,'EXIT');
  assert.ok(hint && validSurface(hint.surface,box));
  assert.equal(hint.surface.polarity,'light');
  assert.equal(hint.surface.fringe,.08);
  assert.ok(hint.surface.quad[1][1]>hint.surface.quad[0][1]);
  assert.deepEqual(box,[2000,2000,2000,260]);
  assert.equal(suggestLabelSurface(page,box,'EXIT',{avoid:[[2700,2010,250,80]]}),undefined);
  assert.equal(suggestLabelSurface(page,box,'far too long to fit'),undefined);
  assert.equal(suggestLabelSurface(page,[2080,2000,1600,260],'EXIT'),undefined);
  assert.equal(suggestLabelSurface(page,[2000,2000,2000,160],'EXIT'),undefined);
  assert.equal(suggestLabelSurface(page,box,'EXIT',{avoid:[null]}),undefined);
});

test('a second screen size or a known chapter label can supply context, never an arbitrary sentence',async()=>{
  const {menuLabels}=await import('../web/engine.mjs');
  const row=(text,height)=>({text,box:[0,0,1300,height],page:1});
  const small=row('НАСТРОЙКИ',100),wide=row('ВЫБРАТЬ',176),other=row('ВЫХОД',108);
  assert.equal(menuLabels([small,wide,other]).size,0);
  const list=[small,{...small},wide,{...wide},other];
  assert.deepEqual([...menuLabels(list)],list);
  const alternate=row('ВЫХОД',260);
  assert.equal(menuLabels([...list,alternate]).has(alternate),true);
  const known=new Set(['ВЫБРАТЬ','ПЕРЕЙТИ']);
  assert.deepEqual([...menuLabels([small,wide,other,row('ПЕРЕЙТИ',350),row('ВЫБРАТЬ!',160)],{known})],[wide]);
  assert.deepEqual([...known],['ВЫБРАТЬ','ПЕРЕЙТИ']);
  assert.equal(menuLabels([wide]).size,0);
});

test('only exact one-word duplication in an automatic local draft is collapsed, preserving punctuation',async()=>{
  for(const [input,raw,expected,options={ocr:true}]of [
    ['Гранит','Granite Granite','Granite'],['Трудно?','Difficult? Difficult?','Difficult?'],
    ['Синица.','Tit. Tit.','Tit.'],['БЕРЕГ','SHORE SHORE','SHORE',{ocr:true,menuLabel:true}],
    ['БЕРЕГ','SHORE SHORE','SHORE SHORE',{ocr:false}],['Ворон','Raven Raven','Raven Raven',{ocr:true,context:'name'}],
    ['Ворон','Raven Raven','Raven Raven',{ocr:true,glossary:[{term:'ворон',allowed:['Raven','Crow']}]}],
    ['Ворон','Raven Raven','Raven Raven',{ocr:true,adjacent:{before:'Name'}}],
    ['Трудно?','Difficult Difficult?','Difficult Difficult?'],['Гранит','Granite granite','Granite granite'],
    ['Ворон, ворон','Raven Raven','Raven Raven'],['Гранит','Grey granite','Grey granite'],
    ['Синица.','Tit! Tit!','Tit! Tit!'],['Кто?','Who? Who? Who?','Who? Who? Who?'],
  ]) {
    const engine=translator({}, {platform:null,bergamot:{async translate(){return {target:{text:raw}};}}});
    const result=await engine.draftLine(input,'ru','en',options);
    assert.deepEqual(result,{text:expected,adjustments:raw===expected?[]:['duplicate']},input);
    assert.equal(await engine.translate(input,'ru','en'),raw);
    await engine.close();
  }
  await withDraft(['Raven Raven'],async engine=>{
    const r=await engine.draftLine('Ворон','ru','en',{ocr:true});
    assert.deepEqual(r,{text:'Raven Raven',adjustments:[]});
  });
});

test('name forms are observed, unique, reversible suggestions and respect explicit variants',async()=>{
  const {suggestNameForms}=await import('../web/engine.mjs');
  const names=['Белый','Анна','Алексей','Илья','Никита','Марк','Юрий','Юлия','Ночь','Аркадий'];
  const terms=names.map(term=>({term,allowed:[term+' EN']}));
  const rows=['Я позвал Белого. Увидел Анну.','Отдал Белому и Алексею.','Ильёй и Никитой','Белому и Марку',
    'Вместе с Юрием','Скажи Юлии', 'Помнишь АРКАДИЯ?','к белому, НеБелый, супер-Белому, Марка_2.'];
  const saved=structuredClone(terms);
  const suggestions=suggestNameForms('ru',terms,rows);
  assert.deepEqual(suggestions.map(s=>s.form),['Белого','Анну','Белому','Алексею','Ильёй','Никитой','Марку','Юрием','Юлии','АРКАДИЯ']);
  assert.deepEqual(suggestions[2],{term:'Белый',form:'Белому',translation:'Белый EN',index:1});
  assert.deepEqual(terms,saved);
  assert.deepEqual(suggestNameForms('en',terms,rows),[]);
  assert.deepEqual(suggestNameForms('ru',terms,[rows.at(-1)]),[]);
  assert.deepEqual(suggestNameForms('ru',[...terms,{term:'Белому',allowed:['White']}],['Белому']),[]);
  assert.deepEqual(suggestNameForms('ru',[{term:'Анна',allowed:['Anne','Anna']}],['Анну']),[]);
  assert.deepEqual(suggestNameForms('ru',[{term:'Анна',allowed:['Anna']},{term:'Анн',allowed:['Ann']}],['Анну']),[]);
  assert.deepEqual(suggestNameForms('ru',[{term:'Билд',allowed:['Loadout']}],['Билду']),[]);
  assert.deepEqual(suggestNameForms('ru',Array(100).fill(terms[0]),rows),[]);
});

test('game vocabulary covers exact borrowed nouns in context and respects an author spelling for the whole family',async()=>{
  const {gameTerms}=await import('../web/engine.mjs');
  const terms=(text,manual)=>gameTerms(text,manual).map(g=>[g.term,g.allowed[0]]);
  assert.deepEqual(terms('БИЛДЫ'),[['БИЛДЫ','BUILDS']]);
  assert.deepEqual(terms('«Скилл!»'),[['Скилл','Skill']]);
  assert.deepEqual(terms('Между билдами, билдом и билдами.'),[['билдами','builds'],['билдом','build']]);
  assert.deepEqual(terms('Используй скил, скиллом и скилами'),[['скил','skill'],['скиллом','skill'],['скилами','skills']]);
  assert.deepEqual(terms('Нет билда, дай два скила и 24 патча.'),[['билда','build'],['скила','skills'],['патча','patches']]);
  assert.deepEqual(terms('Три скилла, четыре бафа, 102 билда.'),[['скилла','skills'],['бафа','buffs'],['билда','builds']]);
  assert.deepEqual(terms('Нет билда. Выбери два билда.'),[]);
  assert.deepEqual(terms('112 билда, ID3 скилла'),[['билда','build'],['скилла','skill']]);
  assert.deepEqual(terms('О патчах, патчем, апдейте и квесте.'),[['патчах','patches'],['патчем','patch'],['апдейте','update'],['квесте','quest']]);
  assert.deepEqual(terms('билеты, лук, хилый, билд2, билд_4, скилловый, дамба, старыйбилд, Билд-старший'),[]);
  assert.deepEqual(terms('билды и скилы',[{term:'Билд',allowed:['Bill']},{term:'Скилл',allowed:['Power','Ability']}]),[]);
  assert.deepEqual(terms('Выбери скилл героя',[{term:'скилл героя',allowed:['ultimate']}]),[]);
  assert.deepEqual(terms('Скилы скиллы и баги'),[['Скилы','skills'],['скиллы','skills'],['баги','bugs']]);
});

test('a game draft fixes literal pumping only when both languages identify the same action',async()=>{
  const {gameTerms}=await import('../web/engine.mjs');
  let response;
  const engine=translator({en:{'Прокачай скил.':'Authored'}},{platform:null,bergamot:{
    async translate(){return {target:{text:response}};}
  }});
  const run=async(text,value,options={})=>{
    response=value;
    return engine.draftLine(text,'ru','en',{domain:'games',...options});
  };
  const mixed='Прокачай этот скил!',literal='pump this skill!';
  assert.deepEqual(await run(mixed,literal),{text:'Level up this skill!',adjustments:['game']});
  assert.equal((await run('Я прокачал скилл.','I pumped a skill.')).text,'I leveled up a skill.');
  assert.equal((await run('Пора прокачать скиллы.','Time to pump up the skills.')).text,'Time to level up the skills.');
  assert.equal((await run('ПРОКАЧАЙ СКИЛЛЫ!','PUMP SKILLS!')).text,'LEVEL UP SKILLS!');
  assert.equal((await run(mixed,'Upgrade this skill!')).text,'Upgrade this skill!');
  assert.equal((await run('Прокачай скил.',literal)).text,'Authored');
  assert.equal((await run(mixed,literal,{domain:undefined})).text,literal);
  for(const term of ['Скилл','прокачать'])
    assert.equal((await run(mixed,literal,{glossary:[{term,allowed:['Other']}]})).text,literal);
  assert.equal((await run('Насос и скилл.','Pump and skill.')).text,'Pump and skill.');
  assert.equal((await run(mixed,'pump water and test this skill!')).text,'pump water and test this skill!');
  assert.deepEqual(gameTerms('Сейв, сейвы, сейф, краш').map(t=>t.allowed[0]),['save','saves']);
  assert.equal(gameTerms(mixed,[],literal).at(-1).allowed[0],'Level up');
  assert.equal(gameTerms(mixed,[],'Level up this skill!').length,1);
});

test('game retries use an ordinary noun only for a missing term and reject losses or changed numbers',async()=>{
  const run=async(original,base,retry,options={})=>{
    const calls=[];
    const engine=translator({}, {platform:null,bergamot:{async translate({text,html}) {
      calls.push([text,html]);
      return {target:{text:calls.length===1?base:retry}};
    }}});
    const result=await engine.draftLine(original,'ru','en',{domain:'games',...options});
    await engine.close();
    assert.deepEqual(calls[0],[original,false]);assert.ok(calls.length<=2);
    return [result,calls[1]];
  };
  const start='Реверт прошёл.',wrong='The Rev was gone.',right='The rollback is done.';
  assert.deepEqual(await run(start,wrong,right),[{text:right,adjustments:['game']},['Откат выполнен.',false]]);
  assert.deepEqual(await run(start,right,wrong),[{text:right,adjustments:[]},undefined]);
  for(const tail of ['не прошёл.','прошёл проверку.','прошёл быстро.','прошёл…']) {
    const [,second]=await run('Реверт '+tail,wrong,right);
    assert.deepEqual(second,['Откат '+tail,false]);
  }
  const custom={glossary:[{term:'реверт',allowed:['Rev']}]};
  assert.deepEqual(await run(start,wrong,right,custom),[{text:wrong,adjustments:[]},undefined]);
  const count='Открой 3 скила!',fail='Open 3 squids!',ok='Open 3 skills!';
  assert.deepEqual(await run(count,fail,ok),[{text:ok,adjustments:['game']},['Открой 3 навыка!',false]]);
  for(const rejected of ['Open 4 skills!','Open 3 skills.','Open 3 squid!',''])
    assert.deepEqual((await run(count,fail,rejected))[0],{text:fail,adjustments:[]});
  assert.deepEqual(await run(count,fail,ok,{domain:undefined}),[{text:fail,adjustments:[]},undefined]);
});

test('a game noun keeps the article, owner and modifiers inside its aligned span',async()=>{
  const run=async(original,html,base='Unknown.')=>{
    const engine=translator({}, {platform:null,bergamot:{async translate(request) {
      return {target:{text:request.html?html:base}};
    }}});
    const result=await engine.draftLine(original,'ru','en',{domain:'games'});
    await engine.close();
    return result.text;
  };
  assert.equal(await run('Сравни билд мага и билд лучника.',
    'Compare the <span data-i="0">sorcerer’s bild</span> and the <span data-i="1">archer’s bil.</span>'),
    'Compare the sorcerer’s build and the archer’s build.');
  assert.equal(await run('Билд воина лучше.', '<span data-i="0">The warrior’s bild</span> is better.'),
    'The warrior’s build is better.');
  assert.equal(await run('Прочти сейв лучника.', 'Read <span data-i="0">the archer’s the vy.</span>'),
    'Read the archer’s save.');
  assert.equal(await run('Тестируем билд поддержки.', 'Testing the <span data-i="0">support bild</span>.'),
    'Testing the support build.');
  assert.equal(await run('Дай билд героя.', 'Give me <span data-i="0">the hero’s</span>.'),'Unknown.');
  assert.equal(await run('Возьми два билда.', 'Take two <span data-i="0">archer’s bils</span>.'),
    'Take two archer’s builds.');
  assert.equal(await run('Покажи 4 скилла.',null,'Show me four skills.'),'Show me 4 skills.');
  assert.equal(await run('Уже 2 бага и 4 квеста.',null,'Already two bugs and four quests.'),
    'Already 2 bugs and 4 quests.');
  assert.equal(await run('Три билда и два скила.',
    'Three <span data-i="0">bils</span> and two <span data-i="1">sce cy for.</span>'),'Three builds and two skills.');
  assert.equal(await run('Найди два билда.', 'Find two <span data-i="0">titles for</span>.'),'Unknown.');
  for(const text of ['Show me three skills.','Show me twenty-four skills.','Show me four skills and four skills.','Show me four skills on bus 17.'])
    assert.equal(await run('Покажи 4 скилла.',null,text),text);
});

test('an ambiguous game loanword only offers alternatives during review',async()=>{
  const {gameTerms}=await import('../web/engine.mjs');
  const original='Краш сервера.',translation='Cranch server.';
  assert.deepEqual(gameTerms(original),[]);
  const glossary=gameTerms(original,[],translation);
  assert.deepEqual(glossary,[{term:'Краш',allowed:['crash','crush'],ignoreCase:true}]);
  assert.deepEqual(reviewText({original,translation,glossary}),[{reason:'term',term:'Краш'}]);
  assert.deepEqual(reviewText({original,translation:'Server crash.',glossary}),[]);
  assert.deepEqual(reviewText({original:'Мой краш.',translation:'My crush.',glossary}),[]);
  assert.deepEqual(gameTerms('Я крашу стену. Ты краше. Краш-2',[],translation),[]);
  assert.deepEqual(gameTerms(original,[{term:'Краш',allowed:['Kraś']}],translation),[]);
  assert.equal(gameTerms('Краш и билд',Array(99).fill({term:'Лис',allowed:['Fox']}),translation).length,1);
});

test('the game lexicon is optional and keeps catalogue, author, other language and ordinary translation choices',async()=>{
  const calls=[],engine=translator({en:{'ЛУТ':'Spoils'}},{platform:null,bergamot:{async translate({text,html}) {
    calls.push([text,html]);
    if(html) return {target:{text:'Try <span data-i="0">a bill</span>.'}};
    return {target:{text:'RAW'}};
  }}});
  const game={domain:'games',ocr:true};
  assert.deepEqual(await engine.draftLine('СКИЛ','ru','en',game),{text:'SKILL',adjustments:['game']});
  assert.equal((await engine.draftLine('билды','ru','en',game)).text,'builds');
  assert.equal((await engine.draftLine('ЛУТ','ru','en',game)).text,'Spoils');
  assert.equal((await engine.draftLine('Билд','ru','en',{...game,glossary:[{term:'билд',allowed:['Loadout']}]})).text,'Loadout');
  assert.equal(calls.length,0);
  assert.equal((await engine.draftLine('СКИЛ','ru','en',{ocr:true})).text,'RAW');
  assert.equal((await engine.draftLine('СКИЛ','ru','fr',game)).text,'RAW');
  assert.equal((await engine.draftLine('СКИЛ','ru','en',{...game,context:'name'})).text,'RAW');
  assert.equal(await engine.translate('СКИЛ','ru','en'),'RAW');
  assert.equal(calls.length,4);
  const result=await engine.draftLine('Попробуй билд.','ru','en',game);
  assert.deepEqual(result,{text:'Try a build.',adjustments:['game']});
  assert.deepEqual(calls.at(-1),['Попробуй <span data-i="0">билд</span>.',true]);
});

test('one word across tile faces distributes whole letters with a two-letter limit and no truncation',async()=>{
  const {splitTileText}=await import('../web/surface.mjs');
  assert.deepEqual(splitTileText('ELEPHANT',4),['EL','EP','HA','NT']);
  assert.deepEqual(splitTileText('ABCDE',3),['AB','CD','E']);
  assert.deepEqual(splitTileText(' DO‘ST ',4),['D','O‘','S','T']);
  assert.deepEqual(splitTileText('DOʻST',4),['D','Oʻ','S','T']);
  assert.deepEqual(splitTileText('FİL',3),['F','İ','L']);
  assert.deepEqual(splitTileText('A\u0301路',4),['','Á','路','']);
  assert.deepEqual(splitTileText('風',3),['','風','']);
  assert.deepEqual(splitTileText('光年',3),['','光','年']);
  for(const [word,n] of [['TOOLONG',3],['ABC',1],['Z',25],['',2],['A B',2],['🍀',3],['7',2.1]])
    assert.equal(splitTileText(word,n),undefined);
});

test('tile geometry requires independent, contained faces and a safe fallback for older readers',async()=>{
  const {validTiles,typesetTiles}=await import('../web/surface.mjs');
  const tile=x=>({quad:[[x,100],[x+300,120],[x+300,400],[x,380]],polarity:'light',finish:'engraved',fringe:.1});
  const tiles=[tile(100),tile(455)];
  const entry={...chapter.regions[0],box:[100,100,660,320],transcriptOnly:true,tiles};
  const book=change=>createPageReader({...chapter,load:translation,regions:[{...entry,...change}]});
  assert(validTiles(tiles,entry.box));
  book({}).close();
  for(const bad of [null,[],[tiles[0]],Array(25).fill(tiles[0]),[tile(90),tile(410)],[tile(100),tile(350)],
    [tile(100),{...tile(455),flow:'stacked'}],[tile(100),{...tile(455),fringe:2}],[tile(100),null]]) {
    assert.equal(validTiles(bad,entry.box),false);
    assert.throws(()=>book({tiles:bad}));
  }
  for(const bad of [{transcriptOnly:false},{outline:entry.box},{group:'pair'}]) assert.throws(()=>book(bad));
  assert.deepEqual(typesetTiles({reason:'intersection'},'WORD'),{reason:'intersection'});
  assert.equal(typesetTiles({tiles:[{},{}]},'EXCESS').reason,'overflow');
});

test('review identifies the weakest occupied tile and ignores empty faces',()=>{
  const face=value=>({patch:new Uint8ClampedArray([value,value,value,255]),ink:[210,210,210]});
  const tiles=[face(210),face(30),face(116),face(156)];
  const issues=reviewLettering({tiles},{chunks:['','SE','A','T'],size:8});
  assert.deepEqual(issues.map(flag=>[flag.reason,flag.tile]),[['small-type',1],['low-contrast',3]]);
  assert.deepEqual(reviewLettering({tiles},{chunks:['','S','',''],size:14}),[]);
});

test('only automatic game terms tolerate legitimate target capitalization inside dialogue',async()=>{
  const {gameTerms}=await import('../web/engine.mjs');
  const original='Готово! Крафт работает.',translation='Done! Craft works.';
  const glossary=gameTerms(original);
  assert.deepEqual(reviewText({original,translation,glossary}),[]);
  assert.deepEqual(reviewText({original,translation,glossary:[{term:'крафт',allowed:['craft']}]}),
    [{reason:'term',term:'крафт'}]);
  const calls=[];
  const engine=translator({}, {platform:null,bergamot:{async translate({text}) {
    calls.push(text);return {target:{text:translation}};
  }}});
  assert.deepEqual(await engine.draftLine(original,'ru','en',{ocr:true,domain:'games'}),{text:translation,adjustments:[]});
  assert.deepEqual(calls,[original]);
  await engine.close();
});

test('tile restoration samples only faces and fits all chunks before painting',async t=>{
  const {prepareTiles,typesetTiles}=await import('../web/surface.mjs');
  const originals={document:globalThis.document,ImageData:globalThis.ImageData};
  t.after(()=>{for(const [key,value] of Object.entries(originals))
    if(value===undefined) delete globalThis[key]; else globalThis[key]=value;});
  const crops=[],painted=[];
  globalThis.ImageData=class {constructor(data,width,height){Object.assign(this,{data,width,height});}};
  globalThis.document={createElement:()=>{
    let source;
    const ctx={drawImage(image,x,y) {
      if(image.page) source={image,left:-x,top:-y};
      else painted.push([image.fontSize,x,y]);
    },getImageData(x,y,w,h) {
      const data=new Uint8ClampedArray(w*h*4);
      if(source) {
        crops.push([source.left,source.top,w,h]);
        for(let j=0;j<h;j++) for(let i=0;i<w;i++) {
          const v=source.image.missing!==source.left && i>=9 && i<16 && j>8 && j<h-9 ? 20 : 219;
          data.set([v,v,v,255],4*(j*w+i));
        }
      }
      return {width:w,height:h,data};
    },measureText(value) {
      const size=parseFloat(this.font.split(' ')[1]),width=value.length*size*.63;
      return {width,actualBoundingBoxLeft:0,actualBoundingBoxRight:width,
        actualBoundingBoxAscent:size*.7,actualBoundingBoxDescent:size*.2};
    },translate(){},putImageData(){},fillText(){canvas.fontSize=parseFloat(this.font.split(' ')[1]);}};
    const canvas={getContext:()=>ctx};
    return canvas;
  }};
  const page={page:true,width:100,height:100};
  const face=(x,w)=>({quad:[[x,2000],[x+w,2000],[x+w,8000],[x,8000]],polarity:'dark'});
  const tiles=[face(1000,3800),face(6000,2400)];
  const region=prepareTiles(page,tiles);
  assert.deepEqual(crops,[[10,20,38,60],[60,20,24,60]]);
  assert(region.bytes>0);
  const copy=typesetTiles(region,'DOOR');
  assert.deepEqual(copy.chunks,['DO','OR']);
  assert.ok(copy.size>=5);
  assert.deepEqual(painted,[[copy.size,0,0],[copy.size,50,0]]);
  assert.equal(copy.canvas.width,74);
  assert.equal(copy.canvas.height,60);
  assert.equal(typesetTiles(region,'DOOR',{minSize:30}).reason,'overflow');
  assert.equal(prepareTiles({...page,missing:60},tiles).tiles,undefined);
  assert.equal(painted.length,2);

  // Check the actual render, including the two-letter limit and the
  // weakest occupied face at the reader's display scale.
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[{id:'sign',kind:'sign',box:[980,1900,7500,6500],
    text:'ДОМ',transcriptOnly:true,tiles}]}]);
  let loads=0,releases=0;
  const inspectPage=()=>{loads++;return {image:page,overlay:document.createElement('canvas'),
    assetRevision:'v1',readerWidth:20,release(){releases++}}};
  const {work,review}=await prepareChapter(doc,webProject('en','ja'),{
    inspectPage,translate:(s,from,to)=>to==='en'?'DOOR':'家'
  });
  assert.equal(loads,1);
  assert.equal(releases,1);
  assert.deepEqual(review.pages[0].checked,['en','ja']);
  assert(review.issues.some(i=>i.reason==='small-type' && i.id==='sign' && i.locale==='en'));
  for(const pack of Object.values(work.drafts)) pack.entries[0].approved=true;
  const ok=await reviewChapter(work,{inspectPage});
  assert.deepEqual(ok.publication.manifest.locales,['en','ja']);
  const strictWork=structuredClone(work);
  const verified=await reviewChapter(strictWork,{strict:true,scanPage:()=>doc.pages[0],inspectPage});
  assert.deepEqual(verified.review.checks,{strict:true,coverage:true,layout:true});
  assert.deepEqual(verified.publication.manifest.locales,['en','ja']);
  assert.deepEqual((await reviewChapter(strictWork)).publication.manifest.locales,[]);
  const failed=await reviewChapter(work,{inspectPage:()=>({...inspectPage(),image:{...page,missing:60}})});
  assert.deepEqual(failed.publication.manifest.locales,[]);
  assert(failed.review.issues.some(i=>i.blocking && i.id==='sign'));
  const stale=await reviewChapter(work,{inspectPage:()=>({...inspectPage(),assetRevision:'old'})});
  assert.deepEqual(stale.publication.manifest.locales,[]);
  assert(stale.review.issues.some(i=>i.reason==='stale-image'));
  assert.equal(loads,releases);
  work.drafts.en.entries[0].text='EXCESS';
  const overflow=await reviewChapter(work);
  assert.deepEqual(overflow.publication.manifest.locales,['ja']);
  assert(overflow.review.issues.some(i=>i.reason==='overflow' && i.locale==='en'));
});

test('tile hints count isolated glyphs in reading order, reject partial and ambiguous rows',async t=>{
  const {suggestTileFaces}=await import('../web/inscriptions.mjs');
  const previous=globalThis.document;
  t.after(()=>{if(previous) globalThis.document=previous;else delete globalThis.document;});
  function sample(w,h,ink,glyphs,show=true) {
    function read(x,y,width,height) {
      const data=new Uint8ClampedArray(width*height*4);
      for(let j=0;j<height;j++) for(let i=0;i<width;i++) {
        const mark=glyphs.some(([u,v])=>x+i>=u && x+i<u+12 && y+j>=v && y+j<v+23);
        const tone=mark?ink:123;
        data.set([tone,tone,tone,show?255:0],(j*width+i)*4);
      }
      return {width,height,data};
    }
    return {width:w,height:h,getContext:()=>({getImageData:read})};
  }
  globalThis.document={createElement:()=>{
    let read;
    const context={drawImage(image,a,b) {
      read=(x,y,w,h)=>image.getContext().getImageData(x-a,y-b,w,h);
    },getImageData:(...args)=>read(...args)};
    return {getContext:()=>context};
  }};
  const box=[0,0,10000,10000];
  for(const ink of [22,215]) {
    const page=sample(100,100,ink,[[14,13],[18,57],[69,66]]);
    const faces=suggestTileFaces(page,box,3);
    assert.equal(faces.length,3);
    assert(faces.every(f=>f.polarity===(ink===215?'light':'dark')));
    const [a,b,c]=faces.map(f=>f.quad[0]);
    assert(a[1]<b[1] && b[0]<c[0]);
    for(const n of [1,2,4,25,3.1]) assert.equal(suggestTileFaces(page,box,n),undefined);
    assert.equal(suggestTileFaces(page,box,3,{polarity:ink===215?'dark':'light'}),undefined);
    const column=sample(60,161,ink,[[20,18],[19,68],[24,120]]);
    const vertical=suggestTileFaces(column,box,3,{vertical:true});
    assert.equal(vertical.length,3);
    assert(vertical[0].quad[0][1]<vertical[1].quad[0][1]);
    assert(vertical[1].quad[0][1]<vertical[2].quad[0][1]);
  }
  assert.equal(suggestTileFaces(sample(100,100,123,[]),box,2),undefined);
  assert.equal(suggestTileFaces(sample(100,100,23,[[13,13],[66,12]],false),box,2),undefined);
  assert.equal(suggestTileFaces({width:601,height:647,getContext:()=>assert.fail('huge crop')},box,3),undefined);
  const tainted={width:200,height:100,getContext:()=>({getImageData(){throw new DOMException('denied','SecurityError');}})};
  assert.equal(suggestTileFaces(tainted,box,2),undefined);
});

test('Japanese pilot works in all seven languages and keeps ambiguous homophones for review', async()=>{
  const {dialogueSense}=await import('../web/local.mjs');
  const wb=localTranslator({platform:null,fallback:async()=> 'review'});
  const line={ja:'危ない！',ru:'Осторожно!',en:'Watch out!',fr:'Attention !',de:'Vorsicht!',uz:'Ehtiyot bo‘ling!',kk:'Абайла!'};
  for(const [src,input] of Object.entries(line))
    for(const [dst,result] of Object.entries(line)) assert.equal(await wb.translate(input,src,dst),result);
  assert.equal(await wb.translate('ただいま。','ja','ru'),'Я дома.');
  assert.equal(await wb.translate('はし','ja','en'),'review');
  assert.equal(await wb.translate('はし','ja','en','',{after:'川を渡ろう。'}),'Bridge');
  assert.equal(await wb.translate('はし','ja','en','',{before:'ご飯を食べよう。'}),'Chopsticks');
  assert.equal(await wb.translate('はし','ja','en','bridge',{after:'ご飯を食べよう。'}),'Bridge');
  assert.equal(dialogueSense('はし','ja',{before:'川を渡ろう。',after:'ご飯を食べよう。'}),'');
  assert.equal(dialogueSense('はしる','ja',{after:'ご飯を食べよう。'}),'');
  assert.equal(dialogueSense('はし','ru',{after:'川を渡ろう。'}),'');
  assert.equal(await wb.translate('箸','ja','ru'),'Палочки для еды');
  assert.equal(await wb.translate('橋','ja','ru'),'Мост');
  assert.equal(await wb.translate('光','ja','ru'),'review');
  assert.equal(await wb.translate('光','ja','ru','person'),'Хикару');
  assert.equal(await wb.translate('光','ja','ru','light'),'Свет');
  assert.equal(expression('「危ない！」','ja','ru'),undefined);
  wb.close();
});

test('a project sets its content languages, prepares local drafts once and never shows unapproved work',async()=>{
  const {contentSettings, draftLanguages, readLanguage}=await import('../web/connect.mjs');
  const options={format:'wordbricks.connect.v1',platform:'Web',source:'ja',languages:['en','fr']};
  const doc={documentId:'a',source:'ja',segments:[{id:'a1',text:'危ない！',scene:'p1'}]};
  const calls=[];
  const translate=async(t,src,dst)=>{calls.push(dst);return expression(t,src,dst)};
  const settings=contentSettings(options);
  const editions=await draftLanguages(doc,settings,translate);
  assert.deepEqual(calls,['en','fr']);
  assert.deepEqual(Object.keys(editions),['en','fr']);
  const segment={...doc.segments[0],revision:editions.en.entries[0].revision};
  assert.equal(readLanguage(settings,editions,'a','en',segment),'危ない！');
  Object.assign(editions.en.entries[0],{authored:true,approved:true,text:'Careful!'});
  assert.equal(readLanguage(settings,editions,'a','en',segment),'Careful!');
  assert.equal(readLanguage(settings,editions,'a','de',segment),'危ない！');
  assert.equal(readLanguage(settings,editions,'b','en',segment),'危ない！');
  const again=await draftLanguages(doc,settings,translate,editions);
  assert.equal(again.en.entries[0].text,'Careful!');
  assert.deepEqual(calls,['en','fr']);
  for(const change of [{source:'xx'},{platform:'Unity'},{languages:['en','en']},{languages:['ja']},
      {languages:['xx']},{languages:[]},{languages:['en'],model:'https://invalid.test'}])
    assert.throws(()=>contentSettings({...options,...change}));
  await assert.rejects(draftLanguages({...doc,source:'en'},settings,translate));
  assert.deepEqual(calls,['en','fr']);
});

test('Japanese OCR routes vertical columns right to left inside each region; small kana require review',async()=>{
  const seen=[],options=[],closed=[];
  const item=(text,x,y,width=32,height=100)=>({text,confidence:96,bbox:{x0:x,y0:y,x1:x+width,y1:y+height}});
  const reader=recognizer('ja',async (lang,mode)=>{
    seen.push([lang,mode]);
    return {terminate:async()=>closed.push(mode),recognize:async(_canvas,opts)=>{
      options.push(opts);
      return {data:{blocks:[
        {paragraphs:[item('ま た 明 日 ！',66,20),item('あした',102,40,12,54),item('待 っ て ！',160,20)]},
        {paragraphs:[item('え？',250,160),item('第 2 話 SDK API',52,170)]}
      ]}};
    }};
  });
  const page={width:340,height:320};
  const scan=await reader.read(page,{review:true,writingMode:'vertical-rl'});
  assert.deepEqual(scan.lines.map(l=>l.text),['待って！','また明日！','第 2 話 SDK API']);
  assert.deepEqual(scan.candidates.map(l=>[l.text,l.reason]),[['あした','ruby'],['え？','short']]);
  assert.ok(scan.lines[0].box[0]>scan.lines[1].box[0]);
  assert.equal(options[0].tessedit_pageseg_mode,'5');
  assert.deepEqual(await reader.read(page,{writingMode:'vertical-rl'}),scan.lines);
  await reader.read(page);
  await reader.close();
  assert.deepEqual(seen,[['ja','vertical-rl'],['ja','horizontal-tb']]);
  assert.equal(closed.length,2);
  await assert.rejects(recognizer('en',async()=>{}).read(page,{writingMode:'vertical-rl'}),/writing mode/);
  assert(!likelyDialogue('ABC',99,'ja'));
  assert(likelyDialogue('本当？',93,'ja'));
});

test('vertical Japanese OCR combines a paragraph only and retains its bounding box',async()=>{
  const part=(text,x0,y0)=>({text,bbox:{x0,y0,x1:x0+30,y1:y0+40}});
  const para={text:'した。 昨日、 会いま',confidence:94,bbox:{x0:12,y0:10,x1:112,y1:130},
    lines:[part('した。',12,10),part('会いま',82,80),part('昨日、',82,10)]};
  const lane=recognizer('ja',async()=>({recognize:async()=>({data:{blocks:[{paragraphs:[para]}]}}),
    terminate:async()=>{}}));
  const [line]=await lane.read({width:200,height:200},{writingMode:'vertical-rl'});
  assert.equal(line.text,'昨日、会いました。');
  assert.deepEqual(line.box,[400,300,5400,6400]);
  await lane.close();
});

test('Japanese review retries an empty region once and never approves the second reading',async()=>{
  const page={width:500,height:360,ownerDocument:{createElement:()=>({getContext:()=>({drawImage(){}})})}};
  const calls=[];
  const lane=recognizer('ja',async()=>({recognize:async(source)=>{
    calls.push(source.width);
    const line={text:'危な い !',confidence:93,bbox:{x0:16,y0:16,x1:80,y1:90}};
    return {data:{blocks:source===page?[]:[{paragraphs:[line]}]}};
  },terminate:async()=>{}}));
  assert.deepEqual(await lane.read(page),[]);
  const {lines,candidates}=await lane.read(page,{review:true,writingMode:'vertical-rl'});
  assert.deepEqual(calls,[500,500,375]);
  assert.equal(lines.length,0);
  assert.equal(candidates[0].reason,'retry');
  assert.equal(candidates[0].text,'危ない！');
  assert.equal(expression(candidates[0].text,'ja','en'),'Watch out!');
  await lane.close();
});

test('OCR does not hide disagreements or promote a dubious Japanese reading',async()=>{
  const page={width:320,height:200,ownerDocument:{createElement:()=>({getContext:()=>({drawImage(){}})})}};
  const lane=recognizer('ja',async()=>({recognize:async(source)=>{
    const original=page===source;
    const line={text:original?'橋を渡るろう':'橋を渡ろう',confidence:original?76:94,
      bbox:{x0:0,y0:0,x1:source.width,y1:source.height}};
    return {data:{blocks:[{paragraphs:[line]}]}};
  },terminate:async()=>{}}));
  const result=await lane.read(page,{review:true});
  assert.equal(result.lines.length,0);
  assert.equal(result.candidates[0].text,'橋を渡るろう');
  assert.equal(result.candidates[0].alternative,'橋を渡ろう');
  await lane.close();
});

const webProject=(...languages)=>({format:'wordbricks.connect.v1',platform:'Web',source:'ru',languages});
const sampleBook=pages=>({documentId:'private/book',source:'ru',revision:'v1',pages});
const greeting={id:'hello',text:'Привет, мир!',box:[100,100,2500,350]};

test('chapter import scans once, adds a language, and publishes only the reviewed edition',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const scans=[],calls=[];
  const scanPage=async page=>{
    scans.push(page);
    return page===1 ? {lines:[{...greeting,notes:'private memo'}]} : {lines:[],blank:true};
  };
  const translate=(text,from,to)=>{calls.push(to);return expression(text,from,to)};
  const first=await prepareChapter(sampleBook(2),webProject('en'),{scanPage,translate});
  assert.deepEqual(scans,[1,2]);
  assert.equal(first.work.drafts.en.entries[0].text,'Hello, world!');
  assert.deepEqual(first.publication.manifest.locales,[]);
  assert.deepEqual(first.publication.bundles,{});
  Object.assign(first.work.drafts.en.entries[0],{authored:true,text:'Hi, world!',approved:true,notes:'private edit'});
  const previous=JSON.parse(JSON.stringify(first.work));
  const second=await prepareChapter(sampleBook(2),webProject('en','ja'),{previous,scanPage,translate});
  assert.deepEqual(scans,[1,2]);
  assert.deepEqual(calls,['en','ja']);
  assert(!previous.drafts.ja);
  assert.deepEqual(second.publication.manifest.locales,['en']);
  assert.equal(second.work.drafts.ja.entries[0].approved,false);
  assert.equal(second.review.languages.en.ready,true);
  assert.equal(second.review.languages.ja.ready,false);
  assert(!JSON.stringify(second.publication).includes('private memo'));
  assert(!JSON.stringify(second.publication).includes('private edit'));
  assert(!JSON.stringify(second.publication).includes('こんにちは'));
  second.work.drafts.ja.entries[0].approved=true;
  const {publication:{manifest,bundles}}=await reviewChapter(second.work);
  const reader=createPageReader({...manifest,load:locale=>bundles[locale]});
  assert.equal((await reader.select(['ja-JP'])).status,'ready');
  assert.equal(reader.lines(1)[0].text,'こんにちは、世界！');
  assert.deepEqual(reader.lines(2),[]);
  await reader.select('en-US');
  assert.equal(reader.lines(1)[0].text,'Hi, world!');
  second.work.drafts.en.entries[0].text='later edit';
  assert.equal(reader.lines(1)[0].text,'Hi, world!');
  reader.close();
});

test('chapter coverage counts unboxed fragments separately from filled and approved rows',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const other={text:'Я те…',box:[300,2000,500,200],confidence:30,reason:'confidence'};
  const pages=[{lines:[greeting],candidates:[{...greeting},other]},
    {lines:[{...greeting,id:'sign',box:other.box}]},{lines:[]}];
  const {work}=await prepareChapter(sampleBook(pages),webProject('en'));
  for(const entry of work.drafts.en.entries) entry.approved=true;
  const {review,publication}=await reviewChapter(work);
  assert.equal(review.languages.en.approved,2);
  assert.equal(review.languages.en.total,2);
  assert.deepEqual(review.pages.map(p=>p.uncovered),[1,0,0]);
  assert.deepEqual(review.issues.filter(i=>i.reason==='uncovered').map(i=>[i.page,i.box]),[[1,other.box]]);
  assert(review.issues.some(i=>i.page===3 && i.reason==='empty-page'));
  assert.deepEqual(publication.manifest.locales,[]);
  work.book.pages[0].candidates=[];
  work.book.pages[2].blank=true;
  assert.deepEqual((await reviewChapter(work)).publication.manifest.locales,['en']);
});

test('a missing local model leaves drafts editable, retries only gaps and never runs on a reader',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[greeting,{id:'end',text:'Дверь 4',box:[0,5000,500,800]}]}]);
  const settings=webProject('en','ja');
  const first=await prepareChapter(doc,settings,{translate:(s,from,to)=>{
    if(to==='en' && s==='Дверь 4') throw new Error('private details');
    return to==='ja'?'ページ':'Hello!';
  }});
  assert.equal(first.review.languages.ja.translated,2);
  assert.equal(first.review.languages.en.translated,1);
  assert(first.review.issues.some(i=>i.reason==='unavailable' && i.id==='end' && i.locale==='en'));
  assert(!JSON.stringify(first.review).includes('private details'));
  const calls=[];
  const next=await prepareChapter(doc,settings,{previous:first.work,translate:(s,from,to)=>{
    calls.push([s,to]);return 'Door 5';
  }});
  assert.deepEqual(calls,[['Дверь 4','en']]);
  assert(next.review.issues.some(i=>i.reason==='numbers' && i.locale==='en'));
  assert(!next.review.issues.some(i=>i.reason==='unavailable'));
  assert.deepEqual(next.publication.manifest.locales,[]);
});

test('chapter changes preserve author text for review and never silently reapprove it',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const settings=webProject('en'),doc=sampleBook([{lines:[greeting]}]);
  const {work}=await prepareChapter(doc,settings);
  Object.assign(work.drafts.en.entries[0],{text:'Author!',approved:true,authored:true});
  for(const change of [{text:'Открой!'},{context:'door'},{box:[110,100,2400,350]}]){
    const copy=sampleBook([{lines:[{...greeting,...change}]}]);
    const next=await prepareChapter(copy,settings,{previous:work});
    assert.equal(next.work.drafts.en.entries[0].text,'Author!');
    assert.equal(next.work.drafts.en.entries[0].approved,false);
    assert.equal(next.review.languages.en.ready,false);
  }
  const revision=await prepareChapter({...doc,revision:'v2'},settings,{previous:work});
  assert.equal(revision.work.drafts.en.entries[0].approved,false);
  const other=await prepareChapter({...doc,documentId:'other'},settings,{previous:work});
  assert.equal(other.work.drafts.en.entries[0].text,'Hello, world!');
  assert.equal(work.drafts.en.entries[0].approved,true);
  work.book.pages[0].lines[0].text='Другая реплика';
  assert.deepEqual((await reviewChapter(work)).publication.manifest.locales,[]);
  assert.equal(greeting.text,'Привет, мир!');
});

test('chapter checks run before models, abort stops further work and review-only readings stay private',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  let calls=0;
  const settings=webProject('en','ja'),translate=()=>{calls++;return 'oops'};
  for(const lines of [[greeting,greeting],[{...greeting,box:[0,0,10001,2]}]]){
    await assert.rejects(prepareChapter(sampleBook([{lines}]),settings,{translate}));
  }
  await assert.rejects(prepareChapter(sampleBook(2),{...settings,platform:'Flutter'},{scanPage:translate}));
  const source=await prepareChapter(sampleBook(1),settings,{scanPage:()=>({
    lines:[{...greeting,review:true}],candidates:[]}),translate});
  assert.equal(calls,0);
  assert.equal(source.review.pages[0].uncovered,1);
  assert.equal(source.work.drafts.en.entries.length,0);
  const controller=new AbortController();
  await assert.rejects(prepareChapter(sampleBook([{lines:[greeting]}]),settings,{
    signal:controller.signal,translate(){calls++;controller.abort();return 'cancelled'}
  }),{name:'AbortError'});
  assert.equal(calls,1);
});

test('chapter exact lookup respects project terms, gaming labels and dialogue context without a model',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const lines=['БИЛДЫ','МАЯК','Краш','Навык {hero}'].map((text,i)=>({
    text,id:'w'+i,kind:'sign',box:[400,400+i*740,1800,390]
  }));
  const doc=sampleBook([{lines}]);
  const glossary={en:[{term:'Маяк',allowed:['Beacon']}]};
  const {work}=await prepareChapter(doc,webProject('en'),{glossary,domain:'games'});
  assert.deepEqual(work.drafts.en.entries.map(e=>e.text),['BUILDS','Beacon','','']);
  const next=await prepareChapter(doc,webProject('en','ja'),{previous:work});
  assert.equal(next.work.domain,'games');
  assert.deepEqual(next.work.glossary,glossary);
  for(const [i,text] of ['BILLS','Lighthouse','Cranch','Skill'].entries())
    Object.assign(next.work.drafts.en.entries[i],{text,approved:true});
  const {review,publication}=await reviewChapter(next.work);
  assert.deepEqual(review.issues.filter(i=>i.reason==='term').map(i=>i.id),['w0','w1','w2']);
  assert(review.issues.some(i=>i.reason==='placeholders' && i.id==='w3'));
  assert.deepEqual(publication.manifest.locales,[]);
});

test('chapter scan failure is visible and only failed pages need rescanning',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const settings=webProject('en'),scanned=[];
  const scanPage=async n=>{
    scanned.push(n);
    if(n===2 && scanned.length===2) throw new Error('model not installed');
    return {lines:[{text:'Привет, мир!',box:greeting.box}]};
  };
  const first=await prepareChapter(sampleBook(3),settings,{scanPage});
  assert(first.review.issues.some(i=>i.page===2 && i.reason==='scan-failed'));
  const second=await prepareChapter(sampleBook(3),settings,{scanPage,previous:first.work});
  assert.deepEqual(scanned,[1,2,3,2]);
  assert.equal(second.review.languages.en.translated,3);
  assert.equal(new Set(second.work.drafts.en.entries.map(e=>e.id)).size,3);
});

test('a verified word list helps isolated labels only, never a competing sense or an authored line',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const row=(word,translation,conceptId=translation)=>({
    sourceLanguage:'ru',targetLanguage:'en',word,translation,conceptId
  });
  const words=[row('слон','elephant'),row('лев','lion'),row('лев','lev'),
    row('мир','peace'),row('дом','house'),row('игра','game'),row('руна','rune')];
  const lines=['СЛОН','ЛЕВ','Мир','ДОМ','СЛОН','ИГРА','РУНА','слон'].map((text,i)=>({
    text,kind:'sign',id:'s'+i,box:[500,200+i*680,1500,300]
  }));
  lines[4].kind='dialogue';
  lines[5].group='two rows';
  lines[6].context='person';
  const doc=sampleBook([{lines}]),settings=webProject('en','ja');
  const glossary={en:[{term:'дом',allowed:['HOME']}]};
  const first=await prepareChapter(doc,settings,{glossary,signWords:words});
  const entries=first.work.drafts.en.entries;
  assert.deepEqual(entries.map(e=>e.text),['ELEPHANT','','','HOME','','','','elephant']);
  assert.deepEqual(entries[0].adjustments,['dictionary']);
  assert.equal(first.work.drafts.ja.entries[0].text,'');
  assert(!JSON.stringify(first.work).includes('conceptId'));
  assert(!JSON.stringify(first.publication).includes('ELEPHANT'));
  assert.equal((await prepareChapter(doc,settings)).work.drafts.en.entries[0].text,'');
  Object.assign(entries[0],{text:'TUSKER',authored:true,approved:true});
  const again=await prepareChapter(doc,settings,{previous:first.work,signWords:words});
  assert.equal(again.work.drafts.en.entries[0].text,'TUSKER');
});

test('the project catalogue and author terms take precedence over a sign suggestion',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const engine=translator({en:{'МАГАЗИН':'STORE'}},{platform:null,bergamot:{
    translate(){throw new Error('No local inference expected')}
  }});
  const signWords=['слон','магазин'].map((word,i)=>({word,translation:['elephant','shop'][i],
    sourceLanguage:'ru',targetLanguage:'en',conceptId:'concept'+i}));
  const doc=sampleBook([{lines:signWords.map(({word},i)=>({
    text:word.toUpperCase(),kind:'sign',box:[600,200+i*800,2400,600]
  }))}]);
  const {work}=await prepareChapter(doc,webProject('en'),{engine,signWords});
  assert.deepEqual(work.drafts.en.entries.map(e=>e.text),['ELEPHANT','STORE']);
  await engine.close();
});

test('a new project choice replaces only unresolved machine wording, never an approved or hand-edited spelling',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const signWords=[{sourceLanguage:'ru',targetLanguage:'en',word:'журнал',translation:'magazine',conceptId:'magazine'}];
  const lines=['a','b','c'].map((id,i)=>({id,text:'Журнал',kind:'sign',box:[500,500+i*500,2000,400]}));
  const doc=sampleBook([{lines}]),language=webProject('en');
  const {work,review}=await prepareChapter(doc,language,{signWords});
  assert.equal(review.summary.warnings.dictionary,3);
  assert.equal(review.summary.blockers.unapproved,3);
  const [,second,third]=work.drafts.en.entries;
  Object.assign(second,{text:'Ledger',authored:true});
  third.approved=true;
  const glossary={en:[{term:'Журнал',allowed:['Log']}]};
  const revised=await prepareChapter(doc,language,{previous:work,glossary});
  assert.deepEqual(revised.work.drafts.en.entries.map(e=>e.text),['Log','Ledger','magazine']);
  assert.equal(revised.review.summary.warnings.term,2);
  assert.equal(work.drafts.en.entries[0].text,'magazine');
});

test('a previous content.v1 pack keeps edits but requires a first layout approval',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const prior=await draft({documentId:'private/book',source:'ru',segments:[greeting]},'en',()=> 'Original edit');
  Object.assign(prior.entries[0],{authored:true,approved:true});
  const book=sampleBook([{lines:[greeting]}]),settings=webProject('en');
  const {work,publication}=await prepareChapter(book,settings,{packs:{en:prior}});
  assert.equal(work.drafts.en.entries[0].text,'Original edit');
  assert.equal(work.drafts.en.entries[0].approved,false);
  assert.equal(prior.entries[0].approved,true);
  assert.deepEqual(publication.manifest.locales,[]);
  await assert.rejects(prepareChapter(book,settings,{packs:{en:{...prior,documentId:'other'}}}));
  await assert.rejects(prepareChapter(book,settings,{previous:work,packs:{en:prior}}));
});

test('reviewed two-row signs use a full project phrase on distinct faces',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const lines=['АРХИВ','ПРОЕКТА'].map((text,i)=>{
    const y=2000+i*325;
    return {id:'s'+i,text,kind:'sign',group:'notice',box:[4980,y-20,1830,350],
      surface:{quad:[[5000,y],[6800,y],[6800,y+300],[5000,y+300]]}};
  });
  const glossary={en:[{term:'Архив проекта',allowed:['PROJECT ARCHIVE']}]};
  const book=sampleBook([{lines}]),settings=webProject('en');
  const {work}=await prepareChapter(book,settings,{glossary});
  assert.deepEqual(work.drafts.en.entries.map(e=>e.text),['PROJECT','ARCHIVE']);
  assert.equal(work.drafts.en.entries[0].approved,false);
  assert.deepEqual(work.book.pages[0].lines,lines);
  Object.assign(work.drafts.en.entries[0],{authored:true,approved:true,text:'PRIVATE'});
  const next=await prepareChapter(book,settings,{previous:work});
  assert.equal(next.work.drafts.en.entries[0].text,'PRIVATE');
  assert.equal(next.review.summary.warnings.term,1);
  const changed=structuredClone(book);
  changed.pages[0].lines[1].text='ДОКУМЕНТОВ';
  const fresh=await prepareChapter(changed,settings,{previous:work});
  assert.equal(fresh.work.drafts.en.entries[0].approved,false);
  assert.equal(fresh.work.drafts.en.entries[0].text,'PRIVATE');
  assert.notEqual(fresh.work.drafts.en.entries[1].text,'ARCHIVE');
  const separate=structuredClone(book);
  separate.pages[0].lines[1].group='other';
  const apart=await prepareChapter(separate,settings,{glossary});
  assert.notEqual(apart.work.drafts.en.entries[0].text,'PROJECT');
});

test('chapter review can independently scan already translated pages without disturbing their boxes',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const book=sampleBook([{lines:[greeting]},{lines:[],blank:true}]);
  const {work}=await prepareChapter(book,webProject('en'));
  work.drafts.en.entries[0].approved=true;
  const before=structuredClone(work),seen=[];
  const missed={text:'Вход',box:[1100,2400,1200,300]};
  const {review,publication}=await reviewChapter(work,{scanPage:page=>{
    seen.push(page);
    return page===1?{lines:[greeting,missed]}:{lines:[],candidates:[missed]};
  }});
  assert.deepEqual(seen,[1,2]);
  assert.equal(review.languages.en.approved,1);
  assert.equal(review.summary.blockers.uncovered,2);
  assert.deepEqual(review.pages.map(p=>p.additional.map(r=>r.text)),[['Вход'],['Вход']]);
  assert(!publication.bundles.en);
  assert.deepEqual(work,before);
  const offline=await reviewChapter(work,{scanPage:()=>{throw new Error('private failure')}});
  assert.equal(offline.review.summary.blockers['scan-failed'],2);
  assert(!offline.publication.bundles.en);
  assert(!JSON.stringify(offline).includes('private failure'));
});

test('chapter OCR refuses a different asset, releases its page and respects cancellation',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  let drops=0;
  const loadPage=()=>({assetRevision:'out-of-date',canvas:{},release(){drops++;}});
  const book=sampleBook(1),settings=webProject('en');
  await assert.rejects(prepareChapter(book,settings,{scanPage:()=>({lines:[]}),loadPage}));
  const result=await prepareChapter(book,settings,{loadPage});
  assert.equal(result.review.summary.blockers['scan-failed'],1);
  assert.equal(drops,1);
  const controller=new AbortController();
  await assert.rejects(prepareChapter(book,settings,{
    loadPage:()=>{controller.abort();return loadPage()},signal:controller.signal
  }),{name:'AbortError'});
  assert.equal(drops,2);
});

test('chapter reimport retains orphaned edits privately until a failed or moved source is reconciled',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const settings=webProject('en');
  const {work}=await prepareChapter(sampleBook([{lines:[greeting]}]),settings);
  Object.assign(work.drafts.en.entries[0],{authored:true,approved:true,text:'A private correction'});
  const book={...sampleBook(1),revision:'v2'};
  const failed=await prepareChapter(book,settings,{previous:work,scanPage:()=>{throw Error('offline')}});
  assert.equal(failed.work.unmatched.en[0].text,'A private correction');
  assert.equal(failed.work.unmatched.en[0].approved,false);
  assert.deepEqual(failed.work.drafts.en.entries,[]);
  assert.equal(failed.review.summary.warnings.unmatched,1);
  assert(!JSON.stringify(failed.publication).includes('private correction'));
  const restored=await prepareChapter(book,settings,{previous:JSON.parse(JSON.stringify(failed.work)),
    scanPage:()=>({lines:[greeting]})});
  assert.equal(restored.work.drafts.en.entries[0].text,'A private correction');
  assert.equal(restored.work.drafts.en.entries[0].approved,false);
  assert.deepEqual(restored.work.unmatched.en,[]);
  assert.deepEqual(restored.publication.manifest.locales,[]);
});

test('chapter falls back to project words after model failure and accepts Japanese one-character nouns',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  let calls=0;
  const engine=translator({en:{'МАГАЗИН':'STORE'}},{platform:null,bergamot:{
    translate(){calls++;throw Error('unavailable');}
  }});
  const signWords=[['en','магазин','shop'],['ja','слон','象'],['en','слон','x']].map(
    ([targetLanguage,word,translation])=>({targetLanguage,word,translation,
      sourceLanguage:'ru',conceptId:word}));
  const lines=['Недоступная фраза','МАГАЗИН','СЛОН'].map((text,i)=>({
    id:'w'+i,text,kind:'sign',box:[200,200+i*400,2000,300]
  }));
  const {work,review}=await prepareChapter(sampleBook([{lines}]),webProject('en','ja'),{engine,signWords});
  assert.equal(calls,2);
  assert.deepEqual(work.drafts.en.entries.map(e=>e.text),['','STORE','']);
  assert.equal(work.drafts.ja.entries[2].text,'象');
  assert.equal(review.summary.warnings.dictionary,1);
  await engine.close();
});

test('chapter review counts blank and stale pages in progress and releases stale images',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const {work}=await prepareChapter(sampleBook([{lines:[greeting]},{lines:[],blank:true}]),webProject('en'));
  const steps=[];
  let released=0;
  work.drafts.en.entries[0].approved=true;
  const result=await reviewChapter(work,{
    onProgress:event=>steps.push(event),
    inspectPage:()=>({assetRevision:'v0',release(){released++;}})
  });
  assert.deepEqual(steps,[1,2].map(done=>({phase:'layout',done,total:2})));
  assert.equal(released,1);
  assert.equal(result.review.summary.blockers['stale-image'],1);
  assert.deepEqual(result.publication.manifest.locales,[]);
});

test('chapter switches keep inactive translations private and restore approved work without inference',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[greeting]}]);
  const start=await prepareChapter(doc,webProject('en','ja'));
  const line=start.work.drafts.en.entries[0];
  Object.assign(line,{text:'Private wording',authored:true,approved:true});
  const reduced=await prepareChapter(doc,webProject('ja'),{previous:start.work});
  assert(!JSON.stringify(reduced.publication).includes('Private wording'));
  let calls=0;
  const added=await prepareChapter(doc,webProject('ja','en'),{previous:reduced.work,translate:()=>{calls++;}});
  assert.equal(calls,0);
  assert.deepEqual(added.publication.manifest.locales,['en']);
  assert.equal(added.publication.bundles.en.pack.entries[0].text,'Private wording');
});

test('chapter proof highlights missing readings and locale-specific issues on a separate tappable overlay',async()=>{
  const {prepareChapter,reviewChapter,drawReview}=await import('../web/author.mjs');
  const {nearestLettering}=await import('../web/reader.mjs');
  const sign={id:'store',kind:'sign',text:'МАГАЗИН',box:[300,1000,1900,420],
    surface:{quad:[[320,1020],[2050,1100],[2020,1390],[306,1320]]}};
  const lost={box:[500,1800,2000,480],text:'ВХОД'};
  const {work}=await prepareChapter(sampleBook([{lines:[greeting,sign],candidates:[lost]}]),
    webProject('en','ja'),{translate:(text,from,to)=>to==='ja'?'こんにちは':text===sign.text?'STORE':'Hello, world!'});
  work.drafts.en.entries[0].approved=true;
  const {review}=await reviewChapter(work,{scanPage:()=>({lines:[lost,{text:'Ещё',box:[100,3000,1500,360]}]})});
  const image={width:1000,height:1400},shapes=[],strokes=[];
  const ctx={beginPath(){},closePath(){},rect(){shapes.push('box')},moveTo(){shapes.push('quad')},
    lineTo(){},setLineDash(a){this.dash=a},stroke(){strokes.push(this.dash)}};
  const overlay={getContext:()=>ctx},args={image,overlay,assetRevision:'v1',page:1,locale:'en'};
  const marks=drawReview(work,review,args);
  assert.deepEqual(marks.map(m=>m.state),['ready','draft','uncovered','uncovered']);
  assert.deepEqual(shapes,['box','quad','box','box']);
  assert(strokes.some(x=>x.length));
  assert.equal(nearestLettering(marks,{width:1000,height:1400,x:75,y:285,radius:0}).candidate,0);
  assert.equal(marks[3].additional,0);
  assert.equal(drawReview(work,review,{...args,locale:'ja'})[0].state,'draft');
  assert.throws(()=>drawReview(work,review,{...args,overlay:image}));
  assert.deepEqual(image,{width:1000,height:1400});
  assert.throws(()=>drawReview(work,review,{...args,assetRevision:'old'}));
  assert.equal(overlay.width,0);
});

test('approved snapshots cannot be mutated through the host cache or original manifest',async()=>{
  const bundle=translation('en'),manifest=structuredClone(chapter);
  const reader=createPageReader({...manifest,load:()=>bundle});
  assert.equal((await reader.select('en')).status,'ready');
  Object.assign(bundle.pack.entries[0],{approved:false,text:'private draft'});
  assert.equal(reader.lines(1)[0].text,'ena');
  manifest.regions[0].revision='changed';
  manifest.locales.length=0;
  assert.equal(reader.lines(1)[0].text,'ena');
  await reader.select('ru');
  assert.equal((await reader.select('en')).status,'invalid');
  assert.deepEqual(reader.lines(1),[]);
  reader.close();
});

test('chapter binds approval to exact wording, edition and placement through JSON and reimport',async()=>{
  const {prepareChapter,reviewChapter,approveTranslation,editTranslation}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[greeting]}]),settings=webProject('en');
  const {work}=await prepareChapter(doc,settings);
  const row=work.drafts.en.entries[0];
  row.approved=true;
  row.text='Private draft';
  assert.deepEqual((await reviewChapter(work)).publication.manifest.locales,[]);
  editTranslation(work,'en','hello','Author wording');
  assert.equal(row.authored,true);
  assert.equal(row.approved,false);
  approveTranslation(work,'en','hello');
  const previous=JSON.parse(JSON.stringify(work));
  const accepted=await prepareChapter(doc,settings,{previous});
  assert.equal(accepted.publication.bundles.en.pack.entries[0].text,'Author wording');
  assert(!JSON.stringify(accepted.publication).includes('approval'));
  previous.drafts.en.entries[0].text='New private edit';
  assert.deepEqual((await reviewChapter(previous)).publication.manifest.locales,[]);
  const result=await prepareChapter(doc,settings,{previous});
  assert.equal(result.work.drafts.en.entries[0].text,'New private edit');
  assert.equal(result.work.drafts.en.entries[0].approved,false);
  assert.deepEqual(result.publication.manifest.locales,[]);
  delete previous.drafts.en.entries[0].approval;
  assert.deepEqual((await reviewChapter(previous)).publication.manifest.locales,[]);
  approveTranslation(previous,'en','hello');
  assert.equal((await reviewChapter(previous)).publication.bundles.en.pack.entries[0].text,'New private edit');
  editTranslation(previous,'en','hello','');
  assert.throws(()=>approveTranslation(previous,'en','hello'));
  assert.throws(()=>editTranslation(work,'de','hello','Hi'));
  assert.throws(()=>editTranslation(work,'en','missing','Hi'));
  assert.throws(()=>editTranslation(work,'en','hello','x'.repeat(1201)));
});

test('strict review requires fresh coverage and layout checks on every publication attempt',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[greeting]}]),settings=webProject('en');
  const {work}=await prepareChapter(doc,settings);
  work.drafts.en.entries[0].approved=true;
  const first=await reviewChapter(work,{strict:true});
  assert.deepEqual(first.publication.manifest.locales,[]);
  assert.equal(first.review.summary.blockers['coverage-required'],1);
  assert.equal(first.review.summary.blockers['layout-required'],1);
  const second=await reviewChapter(work,{scanPage:()=>({lines:[greeting]})});
  assert.equal(second.review.checks.coverage,true);
  assert.equal(second.review.checks.layout,false);
  assert.deepEqual(second.publication.manifest.locales,[]);
  const restored=await prepareChapter(doc,settings,{previous:JSON.parse(JSON.stringify(work))});
  assert.deepEqual(restored.publication.manifest.locales,[]);
  const failed=await reviewChapter(restored.work,{scanPage:()=>{throw Error('offline')}});
  assert.equal(failed.review.checks.coverage,false);
  assert.deepEqual(failed.publication.manifest.locales,[]);
});

test('format parameters preserve position, precision, padding and multiplicity, ignoring escaped percent',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const tokens=['%1$@','%.2f','%02d','%3$08.2f','%lld','{{name}}','%02d'];
  const doc=sampleBook([{lines:[{...greeting,text:'Процент %%s '+tokens.join(' ')}]}]);
  for(const missing of [0,1,2,3,4,5,-1]){
    const {work}=await prepareChapter(doc,webProject('en'),{
      translate:()=> 'Percent '+tokens.filter((_,i)=>i!==missing).reverse().join(' ')
    });
    work.drafts.en.entries[0].approved=true;
    const result=await reviewChapter(work);
    assert.equal(result.review.summary.blockers.placeholders??0,missing<0?0:1,tokens[missing]);
    assert.equal(!!result.publication.bundles.en,missing<0);
  }
});

test('Web registry is complete, immutable and distinguishes lookup, optional OCR and installed models',async()=>{
  const {languageRegistry:reg,languagesFor,languagePair,contentSettings}=await import('../web/connect.mjs');
  const {readFileSync}=await import('node:fs');
  assert.equal(reg.format,'wordbricks.languages.v1');
  assert.deepEqual(reg,JSON.parse(readFileSync(new URL('../web/languages.json',import.meta.url))));
  assert.equal(reg.version,1);
  assert.equal(reg.pairs.length,reg.languages.length*(reg.languages.length-1));
  for(const {code,nativeName} of reg.languages) {
    assert.ok(nativeName);
    const targets=languagesFor(code,{feature:'text'}).map(l=>l.code);
    assert.deepEqual(targets,reg.languages.filter(l=>l.code!==code).map(l=>l.code));
    assert.deepEqual(contentSettings({...webProject(...targets),source:code}).languages,targets);
    for(const to of targets) assert.equal(languagePair(code,to).to,to);
  }
  assert.throws(()=>reg.languages[0].code='bogus');
  assert.equal(languagePair('ru-RU','EN').text,'direct');
  assert.equal(languagePair('fr','ru').text,'via-en');
  assert.equal(languagePair('kk','ru').text,'lookup');
  assert.equal(languagePair('ja','kk').ui,'pilot');
  assert.equal(languagePair('kk','en').ocr,'optional');
  assert.equal(reg.languages.find(l=>l.code==='kk').nativeName,'Қазақша');
  assert.equal(languagePair('ru','ru'),null);
  assert.deepEqual(languagesFor('xx'),[]);
  assert.deepEqual(languagesFor('ru',{feature:'invalid'}),[]);
});

test('plain text is conservative, versioned, masks protected spans and never approves automatically',async()=>{
  const {translateText,detectSource,editText,approveText}=await import('../web/connect.mjs');
  for(const [code,t] of Object.entries({ru:'Привет, мир!',en:'Hello, world!',kk:'Сәлем, әлем!',
        uz:'Salom, dunyo!',de:'Guten Morgen!',fr:'Bonjour le monde !',ja:'こんにちは、世界！'}))
    assert.equal(detectSource(t),code,t);
  for(const t of ['123','Hiromi','@vetka','Привет, hello!', 'https://example.com/ru', '東京']) {
    assert.equal(detectSource(t),null,t);
    assert.equal((await translateText({text:t,target:'kk',translate:()=>assert.fail()})).status,'unknown');
  }
  assert.equal(detectSource('Сәлем, Alex!',{names:['Alex']}),'kk');
  const line={text:'Привет, мир!',target:'kk'};
  const first=await translateText(line);
  assert.equal(first.format,'wordbricks.text.v1');
  assert.equal(first.status,'draft');
  assert.equal(first.text,'Сәлем, әлем!');
  assert.equal(first.approved,false);
  assert.equal(first.registryVersion,1);
  assert.match(first.revision,/^[a-f0-9]{64}$/);
  assert.equal((await translateText({text:'Настройки',target:'kk'})).text,'Баптаулар');
  assert.equal((await translateText({text:first.text,target:'ru'})).text,line.text);
  assert.equal((await translateText({...line,target:'ru'})).status,'source');
  const names=['Алия','A+B'], calls=[];
  const contacts='Алия, A+B, @handle, +7 (701) 123-45-67, a.b+tag@example.kz, https://example.kz/abc {name} %1$@ %.2f %02d';
  const value=await translateText({text:'Позови '+contacts,source:'ru',target:'kk',names,
    translate:async(...args)=>{calls.push(args);return 'Шақыр'}});
  assert.equal(value.text,'Шақыр '+contacts);
  assert.deepEqual(calls.map(args=>args.slice(0,3)),[['Позови','ru','kk']]);
  assert(!JSON.stringify(calls).includes('Алия'));
  const changed=editText(first,'Сәлем, дүние!');
  const approved=approveText(changed);
  const retained=await translateText({...line,previous:JSON.parse(JSON.stringify(approved))});
  assert.equal(retained.approved,true);
  assert.equal(retained.status,'authored');
  const stale=await translateText({...line,text:'Доброе утро!',previous:approved});
  assert.equal(stale.text,changed.text);
  assert.equal(stale.status,'review');
  assert.equal(stale.approved,false);
  assert.equal((await translateText({...line,previous:{...approved,text:'Edited'}})).approved,false);
  assert.equal((await translateText({...line,target:'en',previous:approved})).text,'Hello, world!');
  const unavailable={text:'Нет перевода этой фразы',source:'ru',target:'kk'};
  for(const translate of [undefined,()=>null,s=>s,()=>{throw Error('private')}]) {
    const result=await translateText({...unavailable,translate});
    assert.equal(result.text,unavailable.text);
    assert.equal(result.status,'unavailable');
  }
});

test('Kazakh source and target work with project settings, author corrections and OCR alphabet',async()=>{
  const {likelyDialogue}=await import('../web/engine.mjs');
  const {prepareChapter,editTranslation,approveTranslation}=await import('../web/author.mjs');
  assert(likelyDialogue('ӘҒҚҢӨҰҮҺІ',90,'kk'));
  const doc=sampleBook([{lines:[greeting]}]);
  const {work}=await prepareChapter(doc,webProject('kk'));
  assert.equal(work.drafts.kk.entries[0].text,'Сәлем, әлем!');
  editTranslation(work,'kk','hello','Сәлем, дүние!');
  approveTranslation(work,'kk','hello');
  const next=await prepareChapter(doc,webProject('uz','kk'),{previous:work});
  assert.equal(next.publication.bundles.kk.pack.entries[0].text,'Сәлем, дүние!');
  assert.equal(next.work.drafts.uz.entries[0].text,'Salom, dunyo!');
});

test('Japanese OCR flags an initial vowel mark before kanji and offers a verified alternative',async()=>{
  const {recognizer}=await import('../web/engine.mjs');
  const lines=['ー緒に行こう。','ー人で行く。','コーヒー','一緒に行こう。'];
  const reader=recognizer('ja',async()=>({
    recognize:async()=>({data:{blocks:[{paragraphs:lines.map((text,i)=>({
      text,confidence:98,bbox:{x0:5,y0:100*i+5,x1:420,y1:100*i+70}
    }))}]}}),terminate:async()=>{}
  }));
  const page={width:500,height:400};
  const {lines:accepted,candidates}=await reader.read(page,{review:true});
  assert.deepEqual(accepted.map(r=>r.text),lines.slice(2));
  assert.deepEqual(candidates.map(r=>[r.text,r.reason,r.alternative]),[
    ['ー緒に行こう。','glyph','一緒に行こう。'],['ー人で行く。','glyph',undefined]]);
  assert.deepEqual((await reader.read(page)).map(r=>r.text),lines.slice(2));
  await reader.close();
});

test('strict review treats an empty unconfirmed rescan as incomplete coverage',async()=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const {work}=await prepareChapter(sampleBook([{lines:[greeting]}]),webProject('en'),{strict:true});
  const row=work.drafts.en.entries[0];
  row.approved=true;
  const result=await reviewChapter(work,{scanPage:()=>({lines:[]})});
  assert.equal(result.review.checks.coverage,false);
  assert.equal(result.review.summary.blockers['coverage-required'],1);
  const original=row.text;
  row.text='Other';
  row.text=original;
  assert.equal(row.approved,false);
});

test('optional Web models reject missing pins, corrupted weights and absent crypto before use',async()=>{
  const {modelBytes}=await import('../web/engine.mjs');
  const url='https://example.invalid/model',bytes=new TextEncoder().encode('test');
  const digest='9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08';
  let requests=0;
  const download=async()=>{requests++;return bytes.buffer};
  await assert.rejects(modelBytes(url,undefined,download));
  assert.equal(requests,0);
  const cryptoDescriptor=Object.getOwnPropertyDescriptor(globalThis,'crypto');
  try {
    Object.defineProperty(globalThis,'crypto',{value:undefined,configurable:true});
    await assert.rejects(modelBytes(url,digest,download));
    assert.equal(requests,0);
  } finally { Object.defineProperty(globalThis,'crypto',cryptoDescriptor); }
  await assert.rejects(modelBytes(url,'0'.repeat(64),download));
  assert.equal(await modelBytes(url,digest,download),bytes.buffer);
});

test('plain text uses the Dart revision vector, avoids partial fallback and scopes edits by key',async()=>{
  const {translateText,approveText,editText}=await import('../web/connect.mjs');
  const line={text:'Привет, мир!',target:'kk'};
  const base=await translateText(line);
  assert.equal(base.revision,'79e720703f44e97927f24e498ba670259d245cc9518783bc83ba8ad13f0a5b5f');
  const previous=approveText(editText(base,'Сәлем, оқырман!'));
  const other=await translateText({...line,key:'book2',previous});
  assert.equal(other.text,base.text);
  assert(!other.approved);
  const source='Позвони Алия завтра';
  const result=await translateText({text:source,source:'ru',target:'kk',names:['Алия'],
    translate:v=>v==='Позвони'?'Қоңырау шал':null});
  assert.equal(result.status,'unavailable');
  assert.equal(result.text,source);
});

test('project draft handles game objectives, protected names, and reviewed reader switch with no model',async()=>{
  const {prepareText,readText,editText,approveText,translateText,languagePair}=await import('../web/connect.mjs');
  const settings=webProject('de','ja','kk','uz');
  let calls=0;
  const input={text:'Собери три ключа, Алиса!',key:'hero/🔑',names:['Алиса'],translate:()=>{calls++;}};
  const score=await prepareText(settings,{...input,text:'У вас {count} монет'});
  assert.equal(score.de.text,'Münzen: {count}');
  assert.equal((await prepareText(settings,{...input,text:'У вас {Count} монет'})).de.text,'Münzen: {Count}');
  assert.equal((await translateText({text:'Уровень {Level}',source:'ru',target:'en'})).text,'Level {Level}');
  assert.equal((await translateText({text:'Ваш ход',source:'ru',target:'de',names:['Ход']})).text,'Ваш ход');
  const rows=await prepareText(settings,input);
  assert.deepEqual(Object.keys(rows),settings.languages);
  assert.equal(calls,0);
  assert.equal(rows.de.text,'Sammle 3 Schlüssel, Алиса!');
  assert.equal(rows.de.revision,'faed55c2b435cfcf9de78e8e61391b6a3be964c7f678cee84e6dc87d60d3138e');
  assert.equal(rows.kk.text,'3 кілт жина, Алиса!');
  assert.equal(rows.uz.text,'3 ta kalit to‘pla, Алиса!');
  assert.equal(rows.ja.text,'鍵を3個集める、 Алиса!');
  const query={...input,source:'ru',target:'de'};
  assert.equal(await readText(rows.de,query),input.text);
  rows.de=approveText(editText(rows.de,'Sammle drei Schlüssel, Алиса!'));
  const next=await prepareText(webProject('de','fr'),{...input,previous:structuredClone(rows)});
  assert.equal(await readText(next.de,query),rows.de.text);
  for(const bad of [{text:'Neue Aufgabe'}, {key:'other'}, {source:'en'}, {target:'fr'}]) {
    const changed={...query,...bad};
    assert.equal(await readText(next.de,changed),changed.text);
  }
  assert.equal(await readText({...next.de,text:'changed'},query),query.text);
  for(const [n,word] of [[0,'монет'],[1,'монета'],[2,'монеты'],[4,'монеты'],[11,'монет'],[14,'монет'],
      [21,'монета'],[112,'монет'],[131,'монета'],[12345,'монет']]) {
    const value=await translateText({source:'en',target:'ru',text:'You have '+n+(n===1?' coin':' coins')});
    assert.equal(value.text,'У вас '+n+' '+word);
  }
  assert.equal((await translateText({text:'鍵を24個集める。',source:'ja',target:'ru'})).text,'Собери 24 ключа.');
  assert.equal((await translateText({text:'A guard said collect 3 keys',source:'en',target:'kk'})).status,'unavailable');
  assert.equal((await translateText({text:'Collect 22 keys #',source:'en',target:'kk'})).status,'unavailable');
  assert.equal(languagePair('ru','de').text,'via-en');
  assert.equal(languagePair('ja','en').text,'direct');
  assert.equal(languagePair('ru','uz').modelBytes,0);
  assert(languagePair('de','ja').modelBytes>0);
});

test('model download limits, HTTP failure, cancellation, and post-inflate SHA',async t=>{
  const {downloadModel}=await import('../web/engine.mjs');
  const {createHash}=await import('node:crypto');
  const {gzipSync}=await import('node:zlib');
  const bytes=new TextEncoder().encode('test model');
  const pin=createHash('sha256').update(bytes).digest('hex');
  const url='https://example.invalid/models%2Ftest.gz?alt=media';
  let response;
  const calls=t.mock.method(globalThis,'fetch',async(address,options)=>{
    assert.equal(address,url);
    assert.equal(options.credentials,'omit');
    assert.equal(options.referrerPolicy,'no-referrer');
    assert.equal(options.redirect,'error');
    return response;
  });
  const get=options=>downloadModel(url,bytes.length,pin,options);
  await assert.rejects(get({signal:AbortSignal.abort()}));
  assert.equal(calls.mock.callCount(),0);
  response=new Response(bytes,{status:403});
  await assert.rejects(get(),/Missing/);
  response=new Response(new Uint8Array(70000));
  await assert.rejects(get(),/Oversized/);
  response=new Response(new Uint8Array(bytes.length));
  await assert.rejects(get(),/checksum/);
  response=new Response(gzipSync(bytes));
  assert.deepEqual(new Uint8Array(await get()),bytes);
});

test('Japanese weights are bounded after unpacking and an unsuccessful pair releases the worker',async()=>{
  const {modelSession,unpackModel}=await import('../web/engine.mjs');
  const {gzipSync}=await import('node:zlib');
  const data=new TextEncoder().encode('unit test'), gzip=Uint8Array.from(gzipSync(data));
  assert.deepEqual(new Uint8Array(await unpackModel(gzip.buffer,data.length)),data);
  assert.equal(await unpackModel(data.buffer,data.length),data.buffer);
  for(const size of [0,1,data.length+1,2**30]) await assert.rejects(unpackModel(gzip.buffer,size));
  const events=[];
  let active=0, broken=true;
  const model=modelSession(async(from,to)=>{
    assert.equal(++active,1);
    events.push('open '+to);
    return {
      async translate(request) {
        await new Promise(resolve=>setTimeout(resolve,3));
        if(to==='ja' && broken) {broken=false;throw Error('interrupted');}
        return request.text;
      },
      async delete() {events.push('close '+to);active--;}
    };
  });
  const send=(to,text)=>model.translate({from:'ru',to,text});
  assert.deepEqual(await Promise.all([send('de','A'),send('de','B')]),['A','B']);
  await assert.rejects(send('ja','C'));
  assert.equal(await send('ja','D'),'D');
  await model.delete();
  await assert.rejects(send('de','E'));
  assert.equal(active,0);
  assert.deepEqual(events,['open de','close de','open ja','close ja','open ja','close ja']);
});

test('chapter coverage distinguishes new drafts from original text, missing and re-used edits',async()=>{
  const {prepareChapter,editTranslation}=await import('../web/author.mjs');
  const {exactDraft}=await import('../web/engine.mjs');
  const settings=webProject('de');
  const book=sampleBook([{lines:['Собери 3 ключа','Незнакомая фраза','Без изменений','Нет ответа','Ручная правка'].map(
    (text,i)=>({id:'line'+i,text,box:[100,100+i*1400,3900,1150]}))}]);
  const engine={isLocalModel:true,exactLine:exactDraft,draftLine(text){
    if(text==='Без изменений')return text;
    if(text==='Нет ответа')return '';
    return {text:'Eine neue Zeile'};
  }};
  const first=await prepareChapter(book,settings,{engine});
  assert.deepEqual(first.coverage.de,{total:5,attempted:5,authored:0,reused:0,library:1,glossary:0,model:2,provider:0,
    original:1,missing:1,fraction:3/5});
  editTranslation(first.work,'de','line4','Vom Autor');
  const second=await prepareChapter(book,settings,{engine,previous:structuredClone(first.work)});
  assert.deepEqual(second.coverage.de,{total:5,attempted:1,authored:1,reused:3,library:0,glossary:0,model:0,provider:0,
    original:0,missing:1,fraction:0});
  assert(!Object.hasOwn(second.work,'coverage'));
  assert.deepEqual(second.publication.manifest.locales,[]);
});

test('a saved chapter gains FR, KK and DE without rescanning or editing EN, UZ and JA',async()=>{
  const {prepareChapter,editTranslation,approveTranslation}=await import('../web/author.mjs');
  const {exactDraft}=await import('../web/engine.mjs');
  const doc=sampleBook(2), prior=['en','uz','ja'];
  let scans=0;
  const scanPage=p=>{
    scans++;
    return {lines:[{id:'page'+p,text:p===1?'Открыть сундук':'Фонарь оказался за башней.',
      transcriptOnly:true,box:[100,1400,8500,750]}]};
  };
  const {work}=await prepareChapter(doc,webProject(...prior),{scanPage});
  for(const lang of prior) for(const id of ['page1','page2']) {
    editTranslation(work,lang,id,'Reviewed '+lang+' '+id);
    approveTranslation(work,lang,id);
  }
  const calls=[];
  const engine={isLocalModel:true,exactLine:exactDraft,draftLine(text,from,to){
    calls.push([text,to]);
    if(to==='kk')throw new Error('no weights');
    return {text:to==='fr'?'La lanterne était derrière la tour.':'Die Laterne war hinter dem Turm.'};
  }};
  const saved=JSON.parse(JSON.stringify(work));
  const next=await prepareChapter(doc,webProject(...prior,'fr','kk','de'),{previous:saved,scanPage,engine});
  assert.equal(scans,2);
  assert.deepEqual(calls.map(([,to])=>to),['fr','kk','de']);
  assert.deepEqual(next.publication.manifest.locales,prior);
  for(const lang of prior) {
    assert.equal(next.coverage[lang].authored,2);
    assert.equal(next.coverage[lang].attempted,0);
    assert.equal(next.coverage[lang].fraction,null);
    assert.deepEqual(next.work.drafts[lang].entries,saved.drafts[lang].entries);
  }
  assert.equal(next.coverage.kk.library,1);
  assert.equal(next.coverage.kk.missing,1);
  assert.equal(next.coverage.kk.fraction,0.5);
  assert.equal(next.coverage.de.model,1);
  assert.equal(next.coverage.fr.model,1);
  assert.equal(next.coverage.de.fraction,1);
  assert.equal(next.coverage.fr.fraction,1);
});

test('temporary language removal keeps private edits without exposing them to the reader',async()=>{
  const {prepareTexts,saveTexts,openTexts,exportTexts,approveText,editText}=await import('../web/connect.mjs');
  const fields={game:'Собери 3 ключа'}, a=webProject('de','fr'), b=webProject('ja');
  const approved=await prepareTexts(a,fields);
  approved.rows.game.de=approveText(approved.rows.game.de);
  approved.rows.game.fr=editText(approved.rows.game.fr,'Trouve les trois clés');
  const previous=openTexts(saveTexts(approved.rows));
  const hidden=await prepareTexts(b,fields,{previous});
  assert.deepEqual(Object.keys(hidden.rows.game),['ja']);
  assert.deepEqual((await exportTexts(b,fields,hidden.rows)).entries,[]);
  const archive=saveTexts(hidden.rows,{previous});
  previous.game.fr.text='changed after saving';
  const saved=openTexts(JSON.parse(JSON.stringify(archive)));
  const restored=await prepareTexts(a,fields,{previous:saved});
  assert.equal(restored.rows.game.fr.text,'Trouve les trois clés');
  assert.equal(restored.rows.game.fr.approved,false);
  assert.equal(restored.rows.game.de.approved,true);
  assert.equal(restored.coverage.de.attempted,0);
  const changed=await prepareTexts(a,{game:'Собери 4 ключа'},{previous:saved});
  assert.equal(changed.rows.game.de.status,'review');
  assert.equal(changed.rows.game.de.approved,false);
  assert.equal((await exportTexts(a,fields,changed.rows)).entries.length,0);
  assert.throws(()=>saveTexts({other:hidden.rows.game}));
});

test('bulk preparation is grouped by language, validates formatted text and retries only gaps',async()=>{
  const {prepareTexts,readProjectText,editText,approveText,exportTexts,openTexts}=await import('../web/connect.mjs');
  const text='<color=#00ff88>Собери 3 ключа</color> {0:N0}';
  const fields={game:text,new:'Новый уровень',same:'Тот же',missing:'Без ответа'};
  const calls=[];
  const translate=(input,from,to)=>{
    calls.push(to);
    return input==='Новый уровень'?{text:'Neues Level',method:'model'}:input==='Тот же'?input:null;
  };
  const settings=webProject('de','ja');
  const {rows,coverage}=await prepareTexts(settings,fields,{translate});
  assert.deepEqual(calls,['de','de','de','ja','ja','ja']);
  assert.deepEqual(coverage.de,{total:4,attempted:4,authored:0,reused:0,library:1,model:1,
    provider:0,original:1,missing:1,fraction:.5});
  const objective=rows.game.de;
  assert.equal(objective.text,'<color=#00ff88>Sammle 3 Schlüssel</color> {0:N0}');
  assert.equal(objective.revision,'693af739e918f6da63aad200946f2d5c577fe5789ff9dff797acaaaa5d9caf51');
  const show=(row,config=settings)=>readProjectText(config,{de:approveText(row)},{text,key:'game',target:'de'});
  assert.equal(await show(objective),objective.text);
  assert.equal(await show(objective,webProject('ja')),text);
  assert.equal(await show(editText(objective,'Sammle')),text);
  assert.equal(await show(editText(objective,'</color>Hinter<color=#00ff88> {0:N0}')),text);
  rows.game.de=approveText(objective);
  rows.game.de.notes='private';
  const archive=await exportTexts(settings,fields,rows);
  assert.equal(archive.entries.length,1);
  assert.ok(!JSON.stringify(archive).includes('private'));
  const saved=openTexts(JSON.parse(JSON.stringify(archive)));
  const query={text,target:'de',key:'game'};
  const showing=readProjectText(settings,saved.game,query);
  saved.game.de.text='tampered';
  assert.equal(await showing,objective.text);
  assert.equal(await readProjectText(settings,saved.game,query),text);
  assert.equal((await exportTexts(webProject('ja'),fields,rows)).entries.length,0);
  assert.equal((await exportTexts(settings,{game:'changed'},rows)).entries.length,0);
  assert.throws(()=>openTexts({entries:archive.entries.concat(archive.entries)}));
  assert.throws(()=>openTexts({entries:[null]}));
  const again=await prepareTexts(webProject('de'),fields,{translate,previous:structuredClone(rows)});
  assert.equal(calls.length,8);
  assert.equal(again.coverage.de.reused,1);
  assert.equal(again.coverage.de.authored,1);
  rows.new.de.text='Changed';
  const repaired=await prepareTexts(webProject('de'),fields,{translate,previous:rows});
  assert.equal(calls.length,11);
  assert.equal(repaired.rows.new.de.text,'Neues Level');
  const renamed=await prepareTexts(webProject('de'),{new:fields.new},{names:['Новый уровень'],previous:repaired.rows});
  assert.equal(renamed.rows.new.de.text,fields.new);
  assert.equal(renamed.coverage.de.original,1);
  await assert.rejects(prepareTexts(settings,{' ':text}));
  await assert.rejects(prepareTexts(settings,fields,{signal:AbortSignal.abort()}),{name:'AbortError'});
});
