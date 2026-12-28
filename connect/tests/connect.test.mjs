import test from 'node:test';
import assert from 'node:assert/strict';
import {draft,read,phrase,openLabels} from '../web/connect.mjs';
import {localTranslator} from '../web/local.mjs';
test('verified library subset, exact script and different meanings of the same label', async()=>{
  const {readFile}=await import('node:fs/promises');
  const {createHash}=await import('node:crypto');
  const bytes=await readFile(new URL('../../examples/reader.labels.json',import.meta.url));
  const digest='3288c86a637f4b7066d9bd4a936073461d6d327677872bad924c7f28f9d74993';
  const labels=await openLabels(bytes,digest);
  assert.equal(labels.source,'ru');
  assert.deepEqual(labels.languages.map(v=>v.locale),['en','uz','zh-Hans']);
  assert.equal(labels.read('profile','Выйти','zh-Hans'),'退出登录');
  assert.equal(labels.read('quit','Выйти','zh-Hans'),'退出游戏');
  assert.equal(labels.read('counter','Страница {page} из {total}','zh-Hans'),'第{page}页，共{total}页');
  assert.equal(labels.read('profile','Выйти','zh-Hant'),'Выйти');
  assert.equal(labels.read('profile','Уйти','en'),'Уйти');
  assert.equal(labels.read('profile','Выйти','en',{meaning:'catalog.47'}),'Выйти');
  assert.equal(labels.read('castle','Замок','en',{authored:'Fortress'}),'Fortress');
  assert.equal(labels.read('lock','Замок','ru'),'Замок');
  assert.equal(labels.read('unknown','Замок','en'),'Замок');
  await assert.rejects(openLabels(bytes.subarray(1),digest),/checksum/);
  for(const mutate of [
    d=>d.entries.push(d.entries[0]), d=>d.languages[0].locale='ru',
    d=>d.entries[0].values.pop(), d=>d.entries.find(r=>r.key==='counter').values[1]='lost',
  ]) {
    const doc=JSON.parse(bytes);
    mutate(doc);
    const bad=Buffer.from(JSON.stringify(doc));
    await assert.rejects(openLabels(bad,createHash('sha256').update(bad).digest('hex')));
  }
  assert.equal(labels.read('lock','Замок','en'),'Lock');
});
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
test('all eight columns survive Web export, including case-sensitive variables and explicit senses',async()=>{
  const {readFileSync}=await import('node:fs');
  const {translateText}=await import('../web/connect.mjs');
  const read=path=>JSON.parse(readFileSync(new URL(path,import.meta.url)));
  const {languages,items}=read('../../catalog/ui.json');
  const lines=read('../expressions.json');
  const column=read('../../catalog/zh-Hans.json');
  for(const [key,row] of Object.entries(items)) row.push(column.ui[key]);
  lines.forEach((row,i)=>row.splice(languages.length,0,column.expressions[i]));
  languages.push(column.locale);
  const ids=languages.map(code=>new Map(read('../../catalog/v1/'+code+'.json').items
    .filter(r=>/^\d+$/.test(r.id)).map(r=>[r.id,r.value])));
  const labels=[...Object.values(items),...[...ids[0].keys()].map(id=>ids.map(col=>col.get(id)))];
  assert.equal(languages.length,8);
  assert(labels.length>=1000 && lines.length>=500);
  let calls=0;
  for(const [i,source] of languages.entries()) for(const [j,target] of languages.entries()) {
    if(i===j) continue;
    for(const row of lines) assert.equal(expression(row[i],source,target,row[languages.length]),row[j]);
    for(const row of labels) {
      if(source==='zh-Hans' && ['文件','消息'].includes(row[i])) {
        const entry=await translateText({source,target,text:row[i]});
        assert.equal(entry.status,'unavailable');
        assert.equal(entry.text,row[i]);
        continue;
      }
      const entry=await translateText({source,target,text:row[i],translate:()=>{calls++;}});
      assert.equal(entry.text,row[j],source+' → '+target+': '+row[i]);
      assert.equal(entry.approved,false);
      assert.equal(entry.status,'draft');
    }
  }
  assert.equal(calls,0);
  assert.equal(expression("Let's walk.",'en','kk'),'Жаяу барайық.');
  assert.equal(expression('Welcome, {Name}!','en','de'),'Willkommen, {Name}!');
  assert.equal((await translateText({text:'Страница {Page} из {TOTAL}',source:'ru',target:'ja'})).text,
    '全{TOTAL}ページ中{Page}ページ');
  assert.equal((await translateText({text:'全{TOTAL}ページ中{Page}ページ',source:'ja',target:'ru'})).text,
    'Страница {Page} из {TOTAL}');
});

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
    const outlined=clean('outlined');
    assert.deepEqual(outlined.patch,without.patch);
    assert.equal(outlined.rim,light?'rgba(0,0,0,.68)':'rgba(255,255,255,.68)');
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

test('a paragraph on textured paper estimates one line before restoring the entire block',()=>{
  const width=140,height=70,quad=[[1,1],[139,1],[139,69],[1,69]];
  const data=new Uint8ClampedArray(width*height*4);
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const v=x>8 && x<125 && (x%9)<4 && y>6 && y<60 && y%18<9?22:205+x%3;
    data.set([v,v-6,v-9,255],4*(y*width+x));
  }
  const flow='paragraph';
  assert.ok(validSurface({quad,flow}));
  assert.equal(validSurface({quad,flow,protect:[[5,4],[15,4],[10,14]]}),false);
  assert.equal(validSurface({quad,flow,finish:'engraved'}),false);
  const restored=restoreSurface({data,width,height},quad,'dark',.04,90,
    undefined,undefined,undefined,undefined,flow);
  assert.equal(restored.reason,undefined);
  assert.equal(restored.flow,flow);
  assert.ok(restored.letterHeight>=8 && restored.letterHeight<=10);
  assert.equal(restored.patch[(20*width+19)*4+3],255);
  const outlined=restoreSurface({data,width,height},quad,'dark',.04,90,
    undefined,undefined,undefined,'outlined',flow);
  assert.equal(outlined.flow,flow);
  assert.equal(outlined.rim,'rgba(255,255,255,.68)');
  assert.deepEqual(outlined.patch,restored.patch);
});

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
    const paragraph={...region,flow:'paragraph',letterHeight:8,rim:undefined};
    assert.deepEqual(typesetSurface(paragraph,'PINE\nWOOD').lines.map(l=>l.value),['PINE','WOOD']);
    assert.equal(typesetSurface(paragraph,'PINE\nWOOD',{lineLimit:1}).reason,'overflow');
    assert.equal(typesetSurface({...paragraph,flow:undefined},'PINE\nWOOD').reason,'overflow');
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
  await t.test('the downsampling rim must not repaint the previous or next translated line',()=>{
    for(const y of [36,63]) for(let x=30;x<70;x++) dot(x,y);
    const above=[3100,2900,3800,1100],below=[3100,6000,3800,1100];
    const a=prepareLettering(page,original),b=prepareLettering(page,original,{avoid:[above,original,below]});
    assert.equal(b.reason,undefined);
    const alpha=(region,x,y)=>region.patch[4*((y-region.y)*region.patchWidth+x-region.x)+3];
    for(const y of [36,63]) {
      assert.ok(Array.from({length:38},(_,i)=>alpha(a,i+31,y)).some(Boolean));
      for(let x=31;x<69;x++) assert.equal(alpha(b,x,y),0);
    }
    for(let y=40;y<60;y++) for(let x=30;x<70;x++) assert.equal(alpha(a,x,y),alpha(b,x,y));
    page.data.set(copy);
  });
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

test('an isolated dot in prose is a source hint even when OCR agrees with itself',async()=>{
  const {sourceMarkers}=await import('../web/reader.mjs');
  const {prepareChapter}=await import('../web/author.mjs');
  const line={id:'story',text:'• реке рассказывают разные истории.',box:[800,700,7000,900],confidence:100};
  const expected={region:0,id:'story',reason:'isolated-marker',start:0,end:1,current:'•'};
  assert.deepEqual(sourceMarkers([line]),[expected]);
  const {review}=await prepareChapter(sampleBook([{lines:[line]}]),webProject('en'));
  const issue=review.issues.find(r=>r.reason==='isolated-marker');
  assert.deepEqual(issue.hint,expected);
  assert.equal(issue.blocking,false);
  assert.equal(sourceMarkers([{text:'🗺\n  '+line.text}])[0].start,5);
  for(const rows of [[line,line],[{text:'Items： '},line],[{text:line.text+'\n▪ далее'}],
    [{text:'• Title of the first chapter'}],[{text:'• red'}],[{text:'О реке рассказывают разные истории.'}]])
    assert.deepEqual(sourceMarkers(rows),[]);
});

test('physical line endings call attention to lost compound hyphens without guessing',async()=>{
  const {readingConflicts}=await import('../web/reader.mjs');
  const box=[500,200,7800,2500],prefix='🦊 Ну же, скажите, кто',suffix='нибудь дома?';
  const check=(text,observed=prefix+'-')=>readingConflicts(
    [{text:observed,box,confidence:100}],[{text,box}]);
  const start=prefix.length;
  for(const current of ['',' ','- ']) {
    const [hint]=check(prefix+current+suffix);
    assert.deepEqual(hint,{index:0,region:0,reason:'source-disagreement',start,end:start+current.length,
      current,observed:'-',digits:false,wrap:true});
  }
  assert.deepEqual(check(prefix+'-'+suffix),[]);
  assert.deepEqual(check(prefix+'‑'+suffix),[]);
  assert.deepEqual(check(prefix+'!'),[]);
  assert.deepEqual(check(prefix+suffix+' '+prefix+suffix),[]);
  const repeated='Лодка плыла далекодалеко';
  assert.equal(check(repeated,'Лодка плыла далеко-')[0].start,repeated.lastIndexOf('далеко'));
  assert.deepEqual(check(prefix+suffix,prefix+' —'),[]);
  assert.deepEqual(check(prefix+suffix,'Сегодня кот-'),[]);
});

test('covered OCR disagreements are anchored to the selected words, never applied',async()=>{
  const {readingConflicts}=await import('../web/reader.mjs');
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const box=[800,700,7000,900];
  const line={id:'gate',text:'🗺 Встреча у входа 3-7 в конце улицы.',box};
  const scan={text:'У входа З-7 в конце улицы',box:[1200,1080,5100,390],confidence:100};
  const [change]=readingConflicts([scan],[line]);
  const start=line.text.indexOf('3');
  assert.deepEqual(change,{index:0,region:0,id:'gate',reason:'source-disagreement',start,end:start+1,
    current:'3',observed:'З',digits:true});
  assert.deepEqual(readingConflicts([scan],[line,{...line,id:'other'}]),[]);
  assert.deepEqual(readingConflicts([{...scan,box:[0,8000,800,100]}],[line]),[]);
  assert.deepEqual(readingConflicts([{...scan,text:'У ВХОДА 3 — 7 В КОНЦЕ'}],[line]),[]);
  const read=(text,other)=>readingConflicts([{text:other,box}],[{text,box}]);
  assert.equal(read('please bring one coat along','please bring one red coat along')[0].observed,'red');
  assert.equal(read('空は今日も青くて気持ちがいい','空は今日も白くて気持ちがいい')[0].current,'青');
  assert.deepEqual(read('abcde7fghij abcde7fghij','abcde9fghij'),[]);
  assert.deepEqual(read('an entirely different string','there is no match at all'),[]);
  assert.deepEqual(read('local café around here','Local cafe\u0301 around here'),[]);
  assert.deepEqual(read('foo',''),[]);
  const {work}=await prepareChapter(sampleBook([{lines:[line]}]),webProject('en'));
  const saved=structuredClone(work);
  const {review}=await reviewChapter(work,{scanPage:()=>({lines:[scan]})});
  assert.equal(review.summary.warnings['source-disagreement'],1);
  assert.equal(review.issues.find(r=>r.reason==='source-disagreement').blocking,false);
  assert.equal(review.pages[0].uncovered,0);
  assert.deepEqual(saved,work);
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
      translate:()=> 'Percent '+[5,3,1,2,0,4,6].filter(i=>i!==missing).map(i=>tokens[i]).join(' ')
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
  assert.equal(languagePair('ja','kk').ui,'catalog');
  assert.equal(languagePair('kk','en').ocr,'optional');
  assert.equal(reg.languages.find(l=>l.code==='kk').nativeName,'Қазақша');
  assert.equal(languagePair('ru','ru'),null);
  assert.deepEqual(languagesFor('ru',{feature:'ui'}).map(row=>row.code),['en','fr','uz','de','ja','kk','zh-Hans']);
  assert.equal(reg.pairs.length,56);
  assert.equal(languagePair('zh_Hans','ru').ocr,'none');
  assert.equal(languagePair('ru','zh-CN').text,'lookup');
  assert.equal(languagePair('zh-SG','ru').from,'zh-Hans');
  assert.equal(languagePair('zh-TW','ru'),null);
  assert.equal(languagePair('zh-Hant','ru'),null);
  assert.equal(expression('Собери три ключа!','ru','zh-Hans'),'收集3把钥匙！');
  assert.equal(expression('收集3把钥匙！','zh-Hans','ru'),'Собери 3 ключа!');
  assert.equal(languagePair('ru','kk').ui,'catalog');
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
  const fields={game:text,new:'Секретный уровень башни',same:'Тот же',missing:'Без ответа'};
  const calls=[];
  const translate=(input,from,to)=>{
    calls.push(to);
    return input==='Секретный уровень башни'?{text:'Geheime Turmetage',method:'model'}:input==='Тот же'?input:null;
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
  assert.equal(repaired.rows.new.de.text,'Geheime Turmetage');
  const renamed=await prepareTexts(webProject('de'),{new:fields.new},{names:['Секретный уровень башни'],previous:repaired.rows});
  assert.equal(renamed.rows.new.de.text,fields.new);
  assert.equal(renamed.coverage.de.original,1);
  await assert.rejects(prepareTexts(settings,{' ':text}));
  await assert.rejects(prepareTexts(settings,fields,{signal:AbortSignal.abort()}),{name:'AbortError'});
});


test('local comments combine complete matches without inventing a partial translation',async()=>{
  const {translateText}=await import('../web/connect.mjs');
  const text='Спасибо за главу! 🌿 Когда продолжение?';
  assert.equal((await translateText({text,target:'uz'})).text,'Bob uchun rahmat! 🌿 Davomi qachon chiqadi?');
  assert.equal((await translateText({text,target:'en'})).text,'Thanks for the chapter! 🌿 When will there be more?');
  for(const input of ['Спасибо за главу! Малоизвестная книга.','Спасибо за главу! Hello!']) {
    assert.equal((await translateText({text:input,target:'en'})).text,input);
  }
  const name='Спасибо за главу!';
  assert.equal((await translateText({text:name,target:'en',names:['главу']})).text,name);
});

test('scene provider receives ordered, private context, never OCR notes or other translations',async()=>{
  const {prepareChapter,reviewChapter,approveTranslation,editTranslation}=await import('../web/author.mjs');
  const line=(id,scene,text,speaker)=>({id,text,scene,speaker,box:[10,1000*id.length,500,400],notes:'private note'});
  const doc=sampleBook([
    {lines:[line('a','shop','Добрый день!','Guest'),line('bb','shop','Ваш заказ?','Clerk')]},
    {lines:[line('ccc','shop','Чай','Guest'),line('dddd','exit','Спасибо!','Guest')]}
  ]);
  const calls=[];
  const translateScene=({lines,scene,ids,locale})=>{
    calls.push([scene,lines.map(r=>r.id),[...ids]]);
    assert.equal(locale,'en');
    assert(!JSON.stringify(lines).includes('private note'));
    assert.equal(lines[0].speaker,'Guest');
    lines[0].text='mutated';
    return ids.reverse().map(id=>({id,text:'Translated '+id}));
  };
  const settings=webProject('en');
  const {work,coverage}=await prepareChapter(doc,settings,{translateScene,
    glossary:{en:[{term:'Чай',allowed:['Tea']}]}});
  assert.deepEqual(calls,[['shop',['a','bb','ccc'],['a','bb']],['exit',['dddd'],['dddd']]]);
  assert.equal(coverage.en.provider,3);
  assert.equal(coverage.en.glossary,1);
  assert.equal(work.book.pages[0].lines[0].text,'Добрый день!');
  assert.deepEqual(work.drafts.en.entries.map(e=>e.text),['Translated a','Translated bb','Tea','Translated dddd']);
  editTranslation(work,'en','bb','Your order?');
  for(const e of work.drafts.en.entries) approveTranslation(work,'en',e.id);
  const {publication}=await reviewChapter(work);
  assert(publication.bundles.en);
  for(const privateValue of ['Guest','shop','sceneHash','private note','Добрый день!'])
    assert(!JSON.stringify(publication).includes(privateValue));
  calls.length=0;
  const previous=JSON.parse(JSON.stringify(work));
  const repeat=await prepareChapter(doc,settings,{translateScene,previous});
  assert.deepEqual(calls,[]);
  assert(repeat.publication.bundles.en);
  previous.book.pages[1].lines[0].speaker='New guest';
  const stale=await reviewChapter(previous);
  assert.deepEqual(stale.review.issues.filter(x=>x.reason==='stale').map(x=>x.id),['a','bb','ccc']);
  assert(!stale.publication.bundles.en);
  doc.pages[1].lines[0].text='Кофе';
  const changed=await prepareChapter(doc,settings,{translateScene,previous:work});
  assert.equal(changed.work.drafts.en.entries[1].text,'Your order?');
  assert.equal(changed.work.drafts.en.entries[1].approved,false);
  assert.deepEqual(calls,[['shop',['a','bb','ccc'],['ccc']]]);
  assert.equal(changed.work.drafts.en.entries[3].approved,true);
});

test('scene failures are atomic and resumable without repeating successful work',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const item=(id,y)=>({id,text:'Hello '+id,box:[100,y,300,200]});
  const doc={documentId:'guided-tour',revision:'1',source:'en',pages:[
    {lines:[item('start',10)]},{lines:[item('a',10),item('b',500)]},{lines:[item('end',10)]}
  ]};
  const settings={...webProject('fr'),source:'en'};
  const result=id=>({id,text:'Bonjour '+id});
  for(const invalid of [[result('a')],[result('a'),result('a')],[result('end'),result('b')],
    [result('a'),{id:'b',text:' '}],null]) {
    const calls=[];
    const {work,review,publication}=await prepareChapter(doc,settings,{translateScene:({scene,ids})=>{
      calls.push(scene);
      return scene===2?invalid:ids.map(result);
    }});
    assert.deepEqual(calls,[1,2]);
    assert.deepEqual(work.drafts.fr.entries.map(e=>e.text),['Bonjour start','','','']);
    assert.equal(review.summary.blockers.unavailable,3);
    assert(!publication.bundles.fr);
    const retry=await prepareChapter(doc,settings,{previous:work,translateScene:({scene,ids})=>{
      calls.push(scene);return ids.map(result);
    }});
    assert.deepEqual(calls,[1,2,2,3]);
    assert.equal(retry.coverage.fr.reused,1);
    assert.equal(retry.coverage.fr.provider,3);
  }
  await assert.rejects(prepareChapter(doc,settings,{translateScene:()=>[],translate:()=>''}),TypeError);
  const controller=new AbortController();
  await assert.rejects(prepareChapter(doc,settings,{signal:controller.signal,
    translateScene:()=>{controller.abort();return []}}),{name:'AbortError'});
});

test('scene changes refresh automatic suggestions and keep page boundaries independent',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[{...greeting,id:'a',scene:2}]},
    {lines:[{...greeting,id:'b'},{...greeting,id:'c',box:[100,2000,2500,350]}]}]);
  const settings=webProject('ja');
  const calls=[];
  const translateScene=({ids})=>{calls.push(ids);return ids.map(id=>({id,text:'こんにちは'}))};
  const {work}=await prepareChapter(doc,settings,{translateScene});
  doc.pages[1].lines[0].text='Добрый вечер.';
  await prepareChapter(doc,settings,{previous:work,translateScene});
  assert.deepEqual(calls,[['a'],['b','c'],['b','c']]);
});

test('automatic review flags extreme length, loops and residual source script conservatively',()=>{
  const flags=(original,translation,locale='uz',source='ru',automatic=true)=>
    reviewText({original,translation,source,locale,automatic}).map(i=>i.reason);
  assert(flags('Ура!','Bu juda uzun va mutlaqo keraksiz yangi jumla.').includes('translation-long'));
  assert(flags('Please select the folder where your files should be stored.','Oui.','fr','en').includes('translation-short'));
  assert(flags('Выбери файл','Open file open file open file','en').includes('repetition'));
  assert(flags('Снова три слова','Снова три слова','en').includes('source-script'));
  assert.deepEqual(flags('Ура!','Ura!'),[]);
  assert.deepEqual(flags('Доброе утро','Хайрли тонг'),[]);
  assert.deepEqual(flags('Ха ха ха ха ха ха','Ha ha ha ha ha ha','en'),[]);
  assert.deepEqual(flags('Ура!','Go go go go go go go go go go go','en','ru',false),[]);
  assert.deepEqual(flags('風','The wind','en','ja'),[]);
});

test('review flags mixed OCR alphabets once, and new replacement characters per language',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[{...greeting,text:'Экcпорт отчёта'}]}]); // Latin c.
  const {review}=await prepareChapter(doc,webProject('en','fr'),{
    translate:(_,from,to)=>to==='fr'?'Exporter le rapport':'Export \ufffd'});
  assert.equal(review.summary.warnings['mixed-script'],1);
  assert.equal(review.summary.warnings['broken-text'],1);
  assert.equal(review.issues.find(i=>i.reason==='broken-text').locale,'en');
  assert(!reviewText({original:'A ............... B',translation:'C ............... D',automatic:true})
    .some(i=>i.reason==='repetition'));
});

test('paragraph recovery is opt-in, bounded and keeps the entire first answer on a failed retry',async()=>{
  const one='Les visiteurs peuvent emprunter le sentier.',two='Le jardin ferme à six heures.';
  const full=one+' '+two, first='Visitors can take the path.',second='The garden closes at six.';
  const calls=[];
  let last=second;
  const engine=translator({}, {platform:null,bergamot:{async translate({text}) {
    calls.push(text);
    return {target:{text:text===one?first:text===two?last:'Bad\ufffd'}};
  }}});
  assert.equal((await engine.draftLine(full,'fr','en')).text,'Bad\ufffd');
  assert.deepEqual(calls,[full]);
  const draft=(s,options={})=>engine.draftLine(s,'fr','en',{retrySentences:true,...options});
  assert.deepEqual(await draft(full),{text:first+' '+second,adjustments:['sentences']});
  assert.deepEqual(calls.splice(0),[full,full,one,two]);
  for(const bad of ['','The garden 42.', 'Bad\ufffd','<br>','Go go go go go go.']) {
    last=bad;
    assert.deepEqual(await draft(full),{text:'Bad\ufffd',adjustments:[]});
  }
  calls.length=0;
  for(const s of [full+' {name}',full+' <b>!','Une seule phrase.',full.repeat(9).replaceAll('.Les','. Les')]) {
    assert.equal((await draft(s)).text,'Bad\ufffd');
    assert.deepEqual(calls.splice(0),[s]);
  }
  await assert.rejects(draft(full,{signal:AbortSignal.abort()}),{name:'AbortError'});
  await engine.close();
});

test('text-only scene drafts work for an interactive story without pages or image coordinates',async()=>{
  const {draftScenes}=await import('../web/author.mjs');
  const doc={documentId:'quest',source:'en',segments:[
    {id:'one',text:'North or south, {name}?',scene:'crossroads',speaker:'guide'},
    {id:'two',text:'Left.',scene:'crossroads',speaker:'traveller'},
    {id:'three',text:'Left.',scene:'inventory'}
  ]};
  const calls=[];
  const translateScene=({ids,lines,scene})=>{
    calls.push(ids);
    assert(!JSON.stringify(lines).includes('box'));
    return ids.map(id=>({id,text:id==='one'?'Nord ou sud ?':scene==='inventory'?'Restant':'À gauche.'}));
  };
  const {pack,issues}=await draftScenes(doc,'fr',translateScene);
  assert.deepEqual(calls,[['one','two'],['three']]);
  assert.deepEqual(issues,[{id:'one',reason:'placeholders'}]);
  assert.deepEqual(pack.entries.map(e=>e.text),['Nord ou sud ?','À gauche.','Restant']);
  assert(pack.entries.every(e=>!e.approved));
  Object.assign(pack.entries[0],{text:'Nord ou sud, {name} ?',authored:true,approved:true});
  const previous=JSON.parse(JSON.stringify(pack));
  const again=await draftScenes(doc,'fr',translateScene,{previous});
  assert.deepEqual(again.pack,previous);
  assert.deepEqual(again.issues,[]);
  doc.segments[1].speaker='merchant';
  const changed=await draftScenes(doc,'fr',translateScene,{previous});
  assert.deepEqual(calls,[['one','two'],['three'],['two']]);
  assert.equal(changed.pack.entries[0].text,previous.entries[0].text);
  assert.equal(changed.pack.entries[0].approved,false);
  assert.notEqual(changed.pack.entries[0].revision,previous.entries[0].revision);
  assert.equal(changed.pack.entries[2].revision,previous.entries[2].revision);
  assert.equal(read(previous,'quest','fr',{...doc.segments[0],revision:changed.pack.entries[0].revision}),
    doc.segments[0].text);
  const broken=await draftScenes(doc,'fr',()=>[]);
  assert.deepEqual(broken.unavailable,['one','two','three']);
  await assert.rejects(draftScenes({...doc,segments:[...doc.segments,doc.segments[0]]},'fr',translateScene),/Duplicate/);
});

test('local scene adapter keeps roles, glossary and bounded context separate from requested IDs',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const calls=[];
  const translate=createSceneTranslator({model:'test-v1',project:'one',maxLines:2,maxCharacters:25,
    terms:[{term:'key',source:'en',locale:'fr',allowed:['clé']},
      {term:'Key',source:'en',locale:'ja',allowed:['鍵']},
      {term:'sea',source:'en',locale:'fr',allowed:['mer']}],
    generate:({messages})=>{
      const data=JSON.parse(messages[1].content);
      calls.push(data);
      assert(!JSON.stringify(messages).includes('private'));
      return data.lines.map(row=>JSON.stringify([row.number,'Traduit '+row.number])).reverse().join('\n');
    }});
  const lines=['Previous','A key','Yes','No','After'].map((text,i)=>({
    id:'private'+i,text,kind:'dialogue',speaker:'Guard',context:'Door',image:'private photo'
  }));
  const answer=await translate({source:'en',locale:'fr',lines,ids:lines.slice(1,-1).map(r=>r.id)});
  assert.deepEqual(answer.map(r=>r.text),['Traduit 1','Traduit 2','Traduit 1']);
  assert.deepEqual(calls[0].glossary,[{term:'key',allowed:['clé']}]);
  assert.equal(calls[0].before[0].text,'Previous');
  assert.equal(calls[0].after[0].text,'No');
  assert.equal(calls[1].glossary,undefined);
  assert.equal(calls[1].before[0].text,'Yes');
  assert.equal(calls[1].after[0].text,'After');
  assert.equal(calls[1].lines[0].speaker,'Guard');
  await assert.rejects(translate({source:'en',locale:'fr',lines,ids:['private0','unknown']}));
  assert.equal(calls.length,2);
});

test('local generation validates the whole answer including slots, order and response size',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const lines=[{id:'a',text:'Hello {name}'},{id:'b',text:'<b>%s %d</b>'}];
  const run=value=>createSceneTranslator({model:'test',project:'one',generate:()=>value})({
    source:'en',locale:'fr',lines,ids:['a','b']
  });
  const valid=[[2,'<b>%s %d</b>'],[1,'Salut {name}']];
  assert.deepEqual((await run(JSON.stringify(valid))).map(r=>r.text),['Salut {name}','<b>%s %d</b>']);
  for(const bad of [
    [],[valid[0],valid[0]],[valid[0],['1','Salut {name}']],[valid[0],valid[1],[3,'!']],
    [valid[0],[1,'No name']],[valid[0],[1,'{other}']],[[2,'<b>%d %s</b>'],valid[1]],
    [[2,'<b>%s %d</b><br>'],valid[1]],[valid[0],[1,'{name}\u0000']],
    [valid[0],[1,'{name}\ud800']],[valid[0],[1,'{name}','extra']],
    [valid[0],[1,'{name}'+'x'.repeat(1200)]]
  ]) await assert.rejects(run(JSON.stringify(bad)),TypeError);
  await assert.rejects(run('Here is my response.\n'+JSON.stringify(valid)));
  await assert.rejects(run('[]'.repeat(5000)));
});

test('scene checkpoints resume exact private chunks and only changed terminology evicts a draft',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const {draftScenes}=await import('../web/author.mjs');
  const cache=new Map(),requests=[];
  let fail=true;
  const translator=(options={})=>createSceneTranslator({model:'tiny',project:'one',cache,maxLines:1,
    generate:({messages})=>{
      const {lines,glossary}=JSON.parse(messages[1].content);
      const name=lines[0].text;
      requests.push(name);
      if(fail && name==='Blue') throw new Error('Private detail');
      return JSON.stringify([1,glossary?.[0].allowed[0]??'Traduit']);
    },...options});
  const doc={source:'en',documentId:'dialogue',segments:[
    {id:'a',text:'Red',scene:'flags'},{id:'b',text:'Blue',scene:'flags'},{id:'c',text:'Gold',scene:'wallet'}
  ]};
  const stopped=await draftScenes(doc,'fr',translator());
  assert.deepEqual(stopped.unavailable,['a','b','c']);
  assert(stopped.pack.entries.every(row=>!row.text));
  assert.equal(cache.size,1);
  fail=false;
  const resumed=await draftScenes(doc,'fr',translator(),{previous:stopped.pack});
  assert.deepEqual(requests,['Red','Blue','Blue','Gold']);
  assert.equal(resumed.unavailable.length,0);
  Object.assign(resumed.pack.entries[1],{text:'Azur',authored:true,approved:true});
  const terms=[{term:'Red',source:'en',locale:'fr',allowed:['Rouge']}];
  const edited=await draftScenes(doc,'fr',translator({terms}),{previous:resumed.pack});
  assert.deepEqual(requests.slice(4),['Red']);
  assert.deepEqual(edited.pack.entries.map(e=>e.text),['Rouge','Azur','Traduit']);
  const next=await draftScenes(doc,'fr',translator({terms,model:'new'}),{previous:edited.pack});
  assert.deepEqual(requests.slice(5),['Red','Gold']);
  assert.equal(next.pack.entries[1].approved,true);
  await draftScenes(doc,'fr',translator({project:'two'}));
  assert.deepEqual(requests.slice(7),['Red','Blue','Gold']);
  assert([...cache.keys()].every(k=>/^[a-f0-9]{64}$/.test(k)));
});

test('chapter generation refreshes only automatic proposals and hides private model metadata',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const {prepareChapter,approveTranslation,reviewChapter}=await import('../web/author.mjs');
  const calls=[];
  const provider=model=>createSceneTranslator({model,project:'private',generate:({messages})=>{
    const {lines}=JSON.parse(messages[1].content);
    calls.push(lines.map(row=>row.text));
    return JSON.stringify(lines.map(row=>[row.number,'Hello '+model]));
  }});
  const doc=sampleBook([{lines:[greeting,{...greeting,text:'Мир',id:'world',box:[100,2000,2500,350]}]}]);
  const settings=webProject('en');
  const {work}=await prepareChapter(doc,settings,{translateScene:provider('v1')});
  approveTranslation(work,'en','hello');
  const repeat=await prepareChapter(doc,settings,{previous:work,translateScene:provider('v1')});
  assert.equal(repeat.coverage.en.attempted,0);
  const changed=await prepareChapter(doc,settings,{previous:work,translateScene:provider('v2')});
  assert.deepEqual(calls[1],['Мир']);
  assert.equal(changed.work.drafts.en.entries[0].text,'Hello v1');
  assert.equal(changed.work.drafts.en.entries[0].approved,true);
  approveTranslation(changed.work,'en','world');
  const {publication}=await reviewChapter(changed.work);
  assert(publication.bundles.en);
  assert(!JSON.stringify(publication).includes('providerHash'));
});

test('a stuck local scene generator times out once and an explicit abort propagates',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const query={source:'en',locale:'fr',lines:[{id:'a',text:'Hello'}],ids:['a']};
  let calls=0;
  const translate=createSceneTranslator({model:'test',project:'one',timeoutMs:10,
    generate:({signal})=>new Promise(()=>signal.addEventListener('abort',()=>calls++))});
  await assert.rejects(translate(query),{name:'TimeoutError'});
  assert.equal(calls,1);
  const controller=new AbortController();
  controller.abort();
  await assert.rejects(translate({...query,signal:controller.signal}),{name:'AbortError'});
  assert.equal(calls,1);
});

test('dense pages trade reusable patches for a bounded one-pass overlay',async()=>{
  const oldDocument=globalThis.document,oldImageData=globalThis.ImageData;
  const image={width:1600,height:3000};
  const ctx={drawImage(){},putImageData(){},translate(){},fillText(){},
    measureText(s){return {width:s.length*8,actualBoundingBoxRight:s.length*8,
      actualBoundingBoxLeft:0,actualBoundingBoxAscent:10,actualBoundingBoxDescent:2};},
    getImageData(x,y,width,height){
      const data=new Uint8ClampedArray(width*height*4).fill(255);
      for(let j=40;j<56;j++) for(let i=40;i<100;i++) if(i%10<6) {
        const p=4*(j*width+i);
        data.fill(0,p,p+3);
      }
      return {width,height,data};
    }};
  globalThis.document={createElement:()=>({getContext:()=>ctx})};
  globalThis.ImageData=class {};
  try {
    // Each crop including margins costs 1456 x 496 pixels. Three exceed
    // the former 2 Mi-pixel cache. A fifth would exceed the working budget.
    const regions=Array.from({length:6},(_,i)=>({id:String(i),revision:'r',page:1,box:[500,i*1650,9000,1600]}));
    const reader=createPageReader({...chapter,regions,load:locale=>({
      revision:chapter.revision,pack:{...translation(locale).pack,
        entries:regions.map(({id,revision})=>({id,revision,text:'Hi',approved:true}))}
    })});
    await reader.select('en');
    const seen=[];
    const overlay={getContext:()=>({drawImage:canvas=>seen.push(canvas)})};
    const result=reader.render({image,overlay,page:1,assetRevision:chapter.revision});
    assert.deepEqual(result.lines.map(r=>r.reason),[undefined,undefined,undefined,undefined,'size','size']);
    assert.equal(seen.length,4);
    assert(seen.every(canvas=>canvas.width===0));
    assert.equal(overlay.width,image.width);
    reader.close();
  } finally {globalThis.document=oldDocument;globalThis.ImageData=oldImageData;}
});

test('a contents row measures the letters instead of the median dot leader',()=>{
  const width=320,height=44;
  const raster={width,height,data:new Uint8ClampedArray(width*height*4).fill(255)};
  function ink(x,y,w,h){
    for(let i=y;i<y+h;i++)for(let j=x;j<x+w;j++) {
      const p=4*(i*width+j);
      raster.data.fill(0,p,p+3);
    }
  }
  for(let i=12;i<98;i+=12) ink(i,11,7,19);
  for(let i=116;i<266;i+=6) ink(i,26,3,4);
  ink(285,11,8,19);
  const region=restoreRegion(raster,[6,5,302,32]);
  assert(!region.reason);
  assert.equal(region.lineHeight,19);
  assert.equal(region.letterHeight,19);
});

test('handwritten words on two lines are not sized like their ellipses',()=>{
  const width=200,height=100;
  const raster={width,height,data:new Uint8ClampedArray(width*height*4).fill(255)};
  for(const top of [15,55]) for(let y=0;y<18;y++) for(let x=30;x<164;x++){
    if(x<116 ? x%12>=4 && y!==7 : x<123 || (x-123)%14>=4 || y<14) continue;
    const p=4*((top+y)*width+x);
    raster.data.fill(0,p,p+3);
  }
  const result=restoreRegion(raster,[5,5,190,90]);
  assert.equal(result.lineHeight,18);
  assert.equal(result.letterHeight,18);
});

test('an additive caption samples only reserved paper and never erases embedded artwork',async()=>{
  const {prepareCaption,reviewLettering}=await import('../web/visual.mjs');
  const saved=globalThis.document,oldImageData=globalThis.ImageData;
  const image={width:1000,height:1000},box=[400,500,3000,700],captionBox=[500,1300,2300,450];
  let paper=250,occupied=false,alpha=255,samples=0;
  const ctx={
    drawImage(source,x,y){assert.equal(source,image);assert.equal(x,-50);assert.equal(y,-130);samples++;},
    getImageData(x,y,w,h) {
      assert.deepEqual([w,h],[230,45]);
      const data=new Uint8ClampedArray(w*h*4).fill(paper);
      for(let i=3;i<data.length;i+=4) data[i]=alpha;
      if(occupied) data[1080]=5;
      return {data};
    },
    measureText(s){return {width:s.length*8,actualBoundingBoxRight:s.length*8,
      actualBoundingBoxLeft:0,actualBoundingBoxAscent:10,actualBoundingBoxDescent:2};},
    putImageData(p){assert(!p.data.some(Boolean));},translate(){},fillText(){}
  };
  globalThis.document={createElement:()=>({getContext:()=>ctx})};
  globalThis.ImageData=class {constructor(data){this.data=data;}};
  try {
    const row={...chapter.regions[0],box,captionBox,transcriptOnly:true};
    const start=regions=>createPageReader({...chapter,regions,load:locale=>({
      revision:chapter.revision,pack:{...translation(locale).pack,entries:translation(locale).pack.entries.slice(0,1)}
    })});
    for(const wrong of [{captionBox:box},{captionBox:[1,2,3,-1]},{transcriptOnly:false},{group:'a'}])
      assert.throws(()=>start([{...row,...wrong}]),TypeError);
    assert.throws(()=>start([row,{...chapter.regions[1],box:captionBox}]),/overlaps/);
    const reader=start([row]);
    await reader.select('en');
    const overlay={getContext:()=>({drawImage(c,x,y){assert.equal(x,50);assert.equal(y,130);}})};
    const args={page:1,assetRevision:chapter.revision,image,overlay};
    assert.equal(reader.render(args).status,'translated');
    assert.equal(samples,1);
    for(const [y,expected] of [[70,box],[140,captionBox]])
      assert.deepEqual(reader.pick(1,{x:100,y,width:1000,height:1000}).box,expected);
    reader.invalidate(image);
    occupied=true;
    const result=reader.render(args);
    assert.equal(result.status,'review');
    assert.equal(result.lines[0].reason,'occupied');
    assert.equal(result.lines[0].text,'ena');
    reader.close();
    occupied=false;
    paper=159;
    assert.deepEqual(prepareCaption(image,captionBox).ink,[15,15,15]);
    paper=120;
    assert.equal(prepareCaption(image,captionBox).reason,'no-background');
    paper=4;
    const dark=prepareCaption(image,captionBox);
    assert.deepEqual(dark.ink,[255,255,255]);
    assert.deepEqual(reviewLettering(dark,{size:20}),[]);
    alpha=0;
    assert.equal(prepareCaption(image,captionBox).reason,'transparent');
  } finally {globalThis.document=saved;globalThis.ImageData=oldImageData;}
});

test('reviewed memory can propose a partial sheet without a translator, weights or approval',async()=>{
  const {createProjectMemory}=await import('../web/scenes.mjs');
  const {prepareScenes,exportReviewSheet,importReviewSheet,editTranslation,reviewScenes}=await import('../web/author.mjs');
  const doc={documentId:'new',source:'en',segments:[
    {id:'a',text:'Right.',context:'agreement'}, {id:'b',text:'Right.',context:'direction'},
    {id:'c',text:'Right.',context:'agreement'}, {id:'d',text:'Right.',context:'agreement'},
    {id:'e',text:'Right.',context:'agreement'}, {id:'f',text:'Right.',context:'conflict'}]};
  const config={format:'wordbricks.connect.v1',source:'en',languages:['fr'],platform:'Web'};
  const base={project:'series',source:'en',locale:'fr',original:'Right.',context:'agreement',text:'Oui.',approved:true};
  const memory=createProjectMemory({project:'series',entries:[base,{...base,context:'conflict'},
    {...base,context:'conflict',text:'D’accord.'},{...base,context:'direction',approved:false}]});
  const {work}=await prepareScenes(doc,config);
  editTranslation(work,'fr','c','Entendu !');
  editTranslation(work,'fr','d','À revoir');
  const sheet=await exportReviewSheet(work,'fr');
  sheet.rows[3].text='';
  sheet.rows[4].text='Très bien.';
  const proposed=memory.suggest(sheet);
  assert.deepEqual(proposed.rows.map(r=>r.text),['Oui.','','Entendu !','','Très bien.','']);
  assert.equal(sheet.rows[0].text,'');
  assert.deepEqual(memory.suggest(proposed),proposed);
  assert.throws(()=>memory.suggest({rows:[]}));
  const edits=await importReviewSheet(work,{...proposed,rows:proposed.rows.slice(0,3)});
  assert.deepEqual(edits.changed,['a']);
  assert.equal(edits.work.drafts.fr.entries[0].approved,false);
  assert.equal(work.drafts.fr.entries[0].text,'');
  assert(!(await reviewScenes(edits.work)).publication.bundles.fr);
  editTranslation(work,'fr','a','Nouvelle correction');
  await assert.rejects(importReviewSheet(work,proposed),/Stale review/);
});

test('reviewed memory never sends accepted wording to the model and never grants approval',async()=>{
  const {createProjectMemory,createSceneTranslator}=await import('../web/scenes.mjs');
  const {draftScenes}=await import('../web/author.mjs');
  const doc={documentId:'private',source:'en',segments:[
    {id:'one',text:'Right.',speaker:'Guide',context:'direction'},
    {id:'two',text:'Right.',speaker:'Guide',context:'agreement'},
    {id:'three',text:'Right.',speaker:'Driver',context:'direction'},
    {id:'four',text:'Right.',speaker:'Guide',context:'direction'}
  ]};
  const approved={project:'game',original:'Right.',source:'en',locale:'fr',
    speaker:'Guide',context:'direction',text:'À droite.',approved:true};
  const memory=createProjectMemory({project:'game',entries:[approved,{...approved},
    {...approved,approved:false,text:'Ignore'},
    {...approved,locale:'es',text:'Derecha.'},{...approved,project:'another',text:'Secret'}]});
  const calls=[],events=[];
  const generate=({messages})=>{
    const {lines}=JSON.parse(messages[1].content);
    assert(!JSON.stringify(messages).includes('À droite.'));
    calls.push(lines);
    return JSON.stringify(lines.map(({number})=>[number,'Oui.']));
  };
  const options={project:'game',generate,model:'demo',onProgress:e=>events.push(e)};
  assert.throws(()=>createSceneTranslator({...options,project:'another',memory}));
  const provider=createSceneTranslator({...options,memory});
  const initial=await draftScenes(doc,'fr',provider);
  assert.deepEqual(initial.pack.entries.map(x=>x.text),['À droite.','Oui.','Oui.','À droite.']);
  assert(initial.pack.entries.every(x=>!x.authored && !x.approved));
  assert.equal(calls.length,1);
  assert.deepEqual(calls[0].map(x=>x.speaker),['Guide','Driver']);
  assert.deepEqual(events.map(e=>e.done),[2,4]);
  const later=await draftScenes(doc,'fr',provider,{previous:initial.pack});
  assert.equal(calls.length,1);
  assert.deepEqual(later.pack,initial.pack);
  const conflict=createProjectMemory({project:'game',entries:[approved,{...approved,text:'Tournez à droite.'}]});
  const changed=await draftScenes(doc,'fr',createSceneTranslator({...options,memory:conflict}),{previous:later.pack});
  assert(changed.pack.entries.every(x=>x.text==='Oui.'));
  assert.throws(()=>createProjectMemory({project:'game',entries:[{...approved,text:'%s'}]}));
  const saved=await draftScenes({...doc,segments:doc.segments.slice(0,1)},'fr',provider);
  assert.equal(calls.length,2);
  assert.equal(saved.pack.entries[0].text,'À droite.');
});

test('script and terminology checks report suspicious drafts without changing the wording',async()=>{
  const {draftScenes,prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const row={source:'ru',locale:'uz',original:'Замок',translation:'Қулф',automatic:true};
  assert.deepEqual(reviewText(row),[]);
  assert.deepEqual(reviewText({...row,script:'Latn'}),[{reason:'target-script'}]);
  assert.deepEqual(reviewText({...row,translation:'Qulф'}),[{reason:'mixed-script'}]);
  assert.deepEqual(reviewText({...row,translation:'O‘g‘il',glossary:[{term:'Замок',allowed:["O'g'il"]}]}),[]);
  assert.deepEqual(reviewText({...row,locale:'ja',translation:'今天我们就要出发了。'}),[{reason:'target-script'}]);
  assert.deepEqual(reviewText({...row,locale:'ja',translation:'出発しましょう。'}),[]);
  const terms=[{term:'Замок',source:'ru',locale:'uz',speaker:'guard',allowed:['Qulf']}];
  const provider=createSceneTranslator({model:'demo',project:'game',terms,
    generate:()=>JSON.stringify([[1,'Saroy'],[2,'Saroy']])});
  const doc={documentId:'door',source:'ru',segments:[
    {id:'first',text:'Замок',speaker:'guard'}, {id:'second',text:'Замок',speaker:'king'}
  ]};
  const result=await draftScenes(doc,'uz',provider);
  assert.deepEqual(result.issues,[{id:'first',reason:'term',term:'Замок'}]);
  assert.deepEqual(result.pack.entries.map(e=>e.text),['Saroy','Saroy']);
  const input=sampleBook([{lines:[greeting]}]);
  const {work}=await prepareChapter(input,webProject('uz'),{scripts:{uz:'Latn'},translate:()=>row.translation});
  const {review}=await reviewChapter(JSON.parse(JSON.stringify(work)));
  assert(review.issues.some(i=>i.locale==='uz' && i.reason==='target-script' && !i.blocking));
});

test('scene response rows must be complete regardless of outer list delimiters',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const lines=[{id:'a',text:'Yes'},{id:'b',text:'No'}];
  const run=value=>createSceneTranslator({model:'test',project:'one',generate:()=>value})({
    source:'en',locale:'fr',lines,ids:['a','b']
  });
  for(const good of ['[1,"Oui"],\n[2,"Non"]','[1,"Oui"],[2,"Non"]]','[1,"Oui"]\n[2,"Non"]'])
    assert.deepEqual((await run(good)).map(row=>row.text),['Oui','Non']);
  for(const bad of ['[1,"Oui"],[2,"Non"','[1,"Oui"],[2,"Non"] and','[1,"Oui"],[2,"Non"],',
    '[1,"Oui"],[2,"Non"]]]','[[1,"Oui"],[2,"Non"]','[1,"Oui"],[1,"Non"]'])
    await assert.rejects(run(bad),TypeError);
});

test('one-language editorial hand-off binds context and fails atomically on stale edits',async()=>{
  const {prepareChapter,editTranslation,approveTranslation,exportReviewSheet,
    importReviewSheet,reviewedMemory}=await import('../web/author.mjs');
  const doc=sampleBook([{lines:[{...greeting,speaker:'Guard',scene:'door',kind:'dialogue'},
    {...greeting,text:'Мир {key}',id:'world',scene:'door',box:[100,2000,2500,350]}]}]);
  const config=webProject('en','fr');
  const {work}=await prepareChapter(doc,config,{translateScene:({locale,ids})=>ids.map(id=>({
    id,text:(locale==='en'?'Hello':'secret')+(id==='world'?' {key}':'')
  }))});
  approveTranslation(work,'en','hello');
  approveTranslation(work,'en','world');
  const sheet=JSON.parse(JSON.stringify(await exportReviewSheet(work,'en')));
  assert(!JSON.stringify(sheet).includes('secret'));
  assert.equal(sheet.rows[0].speaker,'Guard');
  assert.equal(sheet.rows[0].scene,'door');
  assert.equal((await reviewedMemory(work,'en')).length,2);
  const fromReview=structuredClone(sheet);
  Object.assign(fromReview.rows[0],{text:'Hi!',approved:true});
  editTranslation(work,'en','world','World {key}');
  const before=JSON.stringify(work);
  const updated=await importReviewSheet(work,fromReview);
  assert.equal(JSON.stringify(work),before);
  assert.deepEqual(updated.changed,['hello']);
  assert.equal(updated.work.drafts.en.entries[1].text,'World {key}');
  assert.equal(updated.work.drafts.en.entries[0].approved,false);
  assert.equal(updated.work.drafts.en.entries[0].authored,true);
  assert.equal((await reviewedMemory(updated.work,'en')).length,0);
  await assert.rejects(importReviewSheet(updated.work,fromReview),/Stale/);
  const mine=await exportReviewSheet(work,'en');
  const [first,second]=mine.rows;
  const good={...first,text:'Welcome'};
  for(const bad of [{...second,text:'Missing slot'},{...second,original:'Changed',text:'Planet {key}'},
    {...second,base:'another',text:'Planet {key}'},{...first,text:'Repeat'}])
    await assert.rejects(importReviewSheet(work,{...mine,rows:[good,bad]}));
  await assert.rejects(importReviewSheet(work,{...mine,revision:'old'}));
  assert.equal(JSON.stringify(work),before);
  const moved=structuredClone(work);
  moved.book.pages[0].lines[0].box[1]++;
  await assert.rejects(importReviewSheet(moved,fromReview),/Stale/);
  await assert.rejects(reviewedMemory(moved,'en'),/Stale/);
});

test('reading suggestions retain every source fragment and respect page direction',async()=>{
  const {groupReadings,prepareChapter}=await import('../web/author.mjs');
  const rows=[
    {text:'there!',box:[100,242,400,100],confidence:65},
    {text:'?',box:[1000,80,100,125],confidence:5},
    {text:'Hi',box:[120,100,380,100],confidence:96},
  ];
  const hints=groupReadings(rows);
  assert.deepEqual(hints.map(r=>r.text),['Hi there!','?']);
  assert.deepEqual(hints[0],{text:'Hi there!',box:[100,100,400,242],members:[2,0],confidence:65,review:true});
  assert.deepEqual(groupReadings(rows,{flow:'rtl'}).map(r=>r.text),['?','Hi there!']);
  assert.equal(groupReadings(rows,{maxCharacters:6}).length,3);
  const columns=[{text:'へ',box:[110,100,100,400]},{text:'空',box:[240,100,100,400]}];
  assert.equal(groupReadings(columns,{flow:'vertical-rl',join:''})[0].text,'空へ');
  const paragraph=[{text:'One',box:[160,100,900,100]},{text:'two.',box:[20,270,620,100]},
    {text:'Next',box:[160,440,900,100]}];
  assert.deepEqual(groupReadings(paragraph,{prose:true}).map(r=>r.text),['One two.','Next']);
  assert.throws(()=>groupReadings([{text:'X',box:[10,0,1,0]}]),/index 0/);
  const {work,review}=await prepareChapter(sampleBook([{lines:hints}]),webProject('en'));
  assert.equal(work.book.pages[0].lines.length,0);
  assert.equal(review.pages[0].uncovered,2);
});

test('private OCR metrics count missed text and duplicates, independent of wording',async()=>{
  const {measureReadings}=await import('../../tools/reading_metrics.mjs');
  const line=(x,text)=>({box:[x,500,100,200],text});
  const rows=[line(0,'élan'),line(140,'yes?'),line(300,'yes?'),line(500,'👀')];
  const found=[line(140,'yes!'),line(0,'e\u0301lan'),line(140,'yes?'),line(500,'A')];
  const result=measureReadings(rows,found);
  assert.deepEqual(result.counts,{reference:4,proposed:4,matched:3,exact:1,characters:9,edits:2,
    lowerExact:1,lowerCharacters:9,lowerEdits:2,
    neighbors:3,paired:1,ordered:0,adjacent:0});
  assert.deepEqual(result.missing,[2]);
  assert.deepEqual(result.extra,[2]);
  assert(!JSON.stringify(result).includes('élan'));
  const caps=measureReadings([line(0,'Кто?')],[line(0,'КТО?')]).counts;
  assert.equal(caps.exact,0);
  assert.equal(caps.lowerExact,1);
  const moved=measureReadings([line(30,'A'),line(0,'B')],[line(30,'B'),line(55,'A')]);
  assert.deepEqual(moved.pairs.map(p=>p.proposed),[1,0]);
  assert.equal(moved.counts.exact,2);
  const gap=measureReadings(rows,[rows[0],line(900,'extra'),...rows.slice(1)]);
  assert.equal(gap.counts.ordered,3);
  assert.equal(gap.counts.adjacent,2);
  assert.equal(measureReadings([],[]).counts.neighbors,0);
  assert.equal(measureReadings([line(1,'A')],[line(2,'A')],{threshold:1}).counts.matched,0);
  assert.throws(()=>measureReadings([line(-1,'A')],[]),TypeError);
  assert.throws(()=>measureReadings([],[],{threshold:0}),TypeError);
});

test('mixed readings group a shared crop only, retain competing words and never approve a direction',async()=>{
  const {mixedReadings}=await import('../web/author.mjs');
  const crop=[500,50,700,3700];
  const row=(x,text)=>({writingMode:'vertical-rl',confidence:95,text,box:[x,100,200,3200],crop});
  const vertical=[row(520,'また。'),row(780,'では、')];
  const title={box:[500,10,3200,40],text:'来年'};
  const horizontal=[title,{box:[580,500,340,80],text:'来な'}];
  const result=mixedReadings(horizontal,vertical);
  assert.equal(result.alternatives[0].selected,'existing');
  assert.equal(result.alternatives[0].vertical.text,'では、また。');
  assert.deepEqual(result.readings.map(r=>r.text),['来年','来な']);
  const v=[row(520,'行きましょう。'),row(780,'それでは、')];
  const combined=mixedReadings(horizontal,v);
  assert.deepEqual(combined.readings.map(r=>r.text),['来年','それでは、行きましょう。']);
  assert(combined.readings.every(r=>r.review && !r.approved));
  assert.deepEqual(combined.readings[1].box,[520,100,460,3200]);
  assert.equal(combined.alternatives[0].horizontal[0].text,'来な');
  assert.equal(combined.alternatives[0].selected,'vertical');
  assert.equal(mixedReadings([],v.map(r=>({...r,crop:undefined}))).readings.length,2);
  assert.equal(mixedReadings([],[{...v[0],crop:[500,50,250,3700]},v[1]]).readings.length,2);
  assert.equal(mixedReadings([],[{...v[0],text:'字'.repeat(1200)},v[1]]).readings.length,2);
  assert.throws(()=>mixedReadings([],[row(100,'外')]),TypeError);
  assert.throws(()=>mixedReadings([title],[title]),TypeError);
  assert.equal(v[0].text,'行きましょう。');
  assert.equal(horizontal[1].text,'来な');
});

test('Japanese proposals repair a broken baseline and flag only immediate uncertain continuations',async()=>{
  const {japaneseProposals}=await import('../web/author.mjs');
  const row=(x,y,w,text)=>({text,box:[x,y,w,200],confidence:95});
  const strong=[row(490,105,800,'空へ'),row(100,100,400,'今、')];
  const maybe=(y,reason='confidence')=>({...row(100,y,1180,'飛び立とう。'),confidence:65,reason});
  const input={lines:strong,candidates:[maybe(320),maybe(540),maybe(100),maybe(320,'ruby')]};
  const copy=structuredClone(input);
  const result=japaneseProposals(input);
  assert.deepEqual(result.nearby,[maybe(320)]);
  assert.equal(result.readings.length,1);
  assert.equal(result.readings[0].text,'今、空へ飛び立とう。');
  assert.equal(result.readings[0].confidence,65);
  assert(result.readings[0].review);
  assert.deepEqual(input,copy);
  assert.equal(japaneseProposals({lines:[strong[0],row(1600,110,800,'別')],candidates:[]}).readings.length,2);
  assert.throws(()=>japaneseProposals({lines:strong,candidates:[{}]}),TypeError);
});

test('automatic Japanese review adds tall columns as alternatives on the original canvas only',async()=>{
  const {verticalTextRegions}=await import('../web/balloons.mjs');
  const width=360,height=270;
  const data=new Uint8ClampedArray(width*height*4).fill(255);
  const image={width,height,data};
  assert.deepEqual(verticalTextRegions(image),[]);
  for(const x of [35,55]) for(let j=25;j<218;j++) {
    if(j%17>11) continue;
    for(let i=0;i<13;i++) if(i%3===j%3 || i%3===(j+1)%3) data.fill(0,4*(j*width+x+i),4*(j*width+x+i)+3);
  }
  for(let j=0;j<height;j++) data.fill(0,4*(j*width+140),4*(j*width+160));
  const [region]=verticalTextRegions(image);
  assert.equal(region.columns,2);
  const [x,y,w,h]=region.box;
  assert(x>=25 && x<35 && y>0 && x+w<90 && y+h<height);
  const calls=[],closed=[];
  const ctx={drawImage(){},getImageData(){return image;}};
  const canvas={width,height,getContext:()=>ctx,ownerDocument:{createElement:()=>({getContext:()=>ctx})}};
  const reader=recognizer('ja',async(_,mode)=>({
    async terminate(){closed.push(mode);},
    async recognize(input){
      calls.push([mode,input.width]);
      const column=mode==='vertical-rl';
      const bbox=column?{x0:4,x1:w-4,y0:4,y1:h-4}:{x0:180,x1:340,y0:120,y1:140};
      const rows=[{text:column?'出発する時間です':'また明日',confidence:96,bbox}];
      if(!column) rows.push({text:'ておの',confidence:98,bbox:{x0:36,y0:45,x1:61,y1:55}});
      return {data:{blocks:[{paragraphs:rows}]}};
    }
  }));
  const result=await reader.read(canvas,{writingMode:'auto',review:true});
  assert.deepEqual(result.lines.map(l=>l.text),['また明日']);
  assert.equal(result.candidates.length,1);
  const [v]=result.candidates;
  assert.equal(v.reason,'vertical');
  assert.equal(v.text,'出発する時間です');
  assert.equal(v.horizontalAlternatives[0].text,'ておの');
  assert.equal(v.box[0],Math.round(x*10000/width));
  assert.equal(v.crop[0],Math.round(x*10000/width));
  assert.equal(v.crop[1],Math.round(y*10000/height));
  assert.equal(v.box[1],Math.round(y*10000/height));
  assert.deepEqual(calls,[['horizontal-tb',width],['vertical-rl',w]]);
  await assert.rejects(reader.read(canvas,{writingMode:'auto'}));
  await reader.close();
  assert.equal(closed.length,2);
});

test('Japanese review separates upper captions from the illustration and retains an isolated reply',async()=>{
  const {verticalTextRegions}=await import('../web/balloons.mjs');
  const width=480,height=560;
  function page(tone) {
    const data=new Uint8ClampedArray(width*height*4).fill(255);
    for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
      const at=(y*width+x)*4;
      if(y>=240) data.set([187,41,33],at);
      else data.fill(tone,at,at+3);
    }
    for(const x of [36,51,170,185,330]) for(let y=35;y<(x===330?65:213);y++) {
      if((y-35)%10>7) continue;
      for(let i=0;i<9;i++) if(i%3===y%3) data.fill(0,4*(y*width+x+i),4*(y*width+x+i)+3);
    }
    return {data,width,height};
  }
  const pixels=page(255);
  assert.deepEqual(verticalTextRegions(page(180)),[]);
  const regions=verticalTextRegions(pixels);
  assert.deepEqual(regions.map(row=>row.columns),[1,2,2]);
  assert(regions.every(r=>r.box[1]+r.box[3]<240));
  const draws=[];
  const ctx={getImageData:()=>pixels,fillRect(){},drawImage(_image,...args){draws.push(args);}};
  const canvas={width,height,getContext:()=>ctx,ownerDocument:{createElement:()=>({getContext:()=>ctx})}};
  const engine=recognizer('ja',async(_,mode)=>({
    async terminate(){},
    async recognize(surface){
      const isColumn=mode==='vertical-rl';
      const bbox=isColumn?{x0:1,y0:2,x1:surface.width-1,y1:surface.height-2}:{x0:330,y0:40,x1:340,y1:52};
      const rows=isColumn && surface.width<16?[]:[{text:isColumn?'行きましょう':'残す',confidence:94,bbox}];
      return {data:{blocks:[{paragraphs:rows}]}};
    }
  }));
  try {
    const result=await engine.read(canvas,{writingMode:'auto',review:true});
    assert.equal(result.lines[0].text,'残す');
    assert.equal(result.candidates.filter(row=>row.crop).length,2);
    assert.equal(draws.length,5);
    assert(draws.every(([x,y,w,h])=>x>=0 && x+w<=width && y>=0 && y+h<240));
    assert.deepEqual(pixels,page(255));
  } finally {await engine.close();}
});

test('an author can preserve line art inside a paragraph at either resolution', async()=>{
  const {preservedPixels,validPreserve,restoreRegion}=await import('../web/visual.mjs');
  const {prepareChapter}=await import('../web/author.mjs');
  const box=[200,300,1800,1400],preserve=[[18,1540,480,1540,1410,1430,1490]];
  const region={...chapter.regions[0],box,preserve};
  for(const bad of [[],null,[[2,200,300]],[[1,500,500,100,800]],[[0,400,400,500,500]],
    [[1,250,300,350,NaN]],[[1,450,400,800,500,600]],Array(33).fill(preserve[0])]) {
    assert.equal(validPreserve(bad,box),false);
    assert.throws(()=>createPageReader({...chapter,regions:[{...region,preserve:bad}],load:()=>{}}),/region/);
  }
  for(const conflict of [{transcriptOnly:true},{frame:box},{angle:0}])
    assert.throws(()=>createPageReader({...chapter,regions:[{...region,...conflict}],load:()=>{}}),/region/);
  for(const width of [960,1600]) {
    const height=Math.round(width*1.45),w=Math.round(.18*width),h=Math.round(.14*height);
    const {pixels}=preservedPixels(preserve,box,width,height);
    assert.equal(pixels.length,w*h);
    const data=new Uint8ClampedArray(w*h*4).fill(255);
    const index=(x,y)=>Math.floor(y*h)*w+Math.floor(x*w);
    const line=index(.744,.41),text=index(.23,.41);
    for(let i=0;i<w*h;i++) {
      const x=i%w,y=Math.floor(i/w);
      if(y>h*.25 && y<h*.6 && ((x>w*.2 && x<w*.26) || x===line%w)) data[4*i]=data[4*i+1]=data[4*i+2]=0;
    }
    const img={data,width:w,height:h};
    const normal=restoreRegion(img),guarded=restoreRegion(img,undefined,undefined,pixels);
    assert.equal(normal.patch[4*line+3],255);
    assert.equal(guarded.patch[4*line+3],0);
    assert.equal(guarded.patch[4*text+3],255);
    assert(guarded.limits[Math.floor(line/w)][1]<line%w);
    assert.equal(data[4*line],0);
  }
  const doc=sampleBook([{lines:[{...greeting,box,preserve}]}]);
  const {publication}=await prepareChapter(doc,webProject('en'),{translate:()=> 'Hello!'});
  assert.deepEqual(publication.manifest.regions[0].preserve,preserve);
});

test('reading gaps retain short and uncertain words and put possible continuations before folios',async()=>{
  const {readingGaps}=await import('../web/reader.mjs');
  const row={id:'line',box:[1250,1200,1800,480]};
  const candidates=[
    {text:'17',box:[4000,9710,160,160]},
    {text:'?',box:[7240,3312,150,180]},
    {text:'Thе',confidence:.12,box:[1500,1050,610,140]},
    {text:'done',box:row.box},
    {text:'!',box:[1790,1660,160,100]},
    {text:'9',box:[4700,4700,140,90]},
  ];
  const snapshot=structuredClone(candidates);
  const hints=readingGaps(candidates,[row]);
  assert.deepEqual(hints,[
    {index:2,reason:'adjacent',id:'line',region:0,position:'before',box:[1250,1050,1800,630]},
    {index:4,reason:'adjacent',id:'line',region:0,position:'after',box:[1250,1200,1800,560]},
    {index:1,reason:'separate'},{index:5,reason:'separate'},{index:0,reason:'margin-number'},
  ]);
  assert.deepEqual(candidates,snapshot);
  assert.deepEqual(row.box,[1250,1200,1800,480]);
  assert.throws(()=>readingGaps(candidates,[],{flow:'bad'}),TypeError);
});

test('author hints respect vertical text, ambiguous neighbours and protected geometry',async()=>{
  const {readingGaps}=await import('../web/reader.mjs');
  const region={box:[3030,1100,400,1250]};
  const item={text:'風',box:[2880,1500,110,310]};
  const hint=(...regions)=>readingGaps([item],regions,{flow:'vertical-rl'})[0];
  assert.deepEqual(hint(region),{index:0,reason:'adjacent',region:0,position:'after',box:[2880,1100,550,1250]});
  assert.equal(readingGaps([{...item,writingMode:'vertical-rl'}],[region])[0].position,'after');
  assert.equal(hint({...region,preserve:[[2,3100,1800,3100,2000]]}).box,undefined);
  assert.equal(hint(region,{box:[2890,1150,34,145]}).box,undefined);
  assert.equal(hint(region,{box:[30,80,100,100],captionBox:[2890,1150,34,145]}).box,undefined);
  assert.deepEqual(hint(region,{box:[2600,1540,250,275]}),{index:0,reason:'adjacent'});
});

test('coloured type on neutral drawings leaves line art, highlights and other hues alone',()=>{
  const width=160,height=80,quad=[[0,0],[160,0],[160,80],[0,80]];
  const data=new Uint8ClampedArray(width*height*4);
  const inkColour=[245,90,30];
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const grey=x<60?250:x<90?0:125;
    const rgb=x>=140?[45,170,234]:[grey,grey,grey];
    const ink=(y>=12 && y<=29 || y>=46 && y<=64) && x>7 && x<130 && x%15<4;
    data.set([...(ink?inkColour:rgb),255],(y*width+x)*4);
  }
  const before=data.slice();
  const recover=colour=>restoreSurface({data,width,height},quad,'light',.012,undefined,
    undefined,undefined,undefined,undefined,'paragraph',colour);
  const layer=recover(inkColour);
  assert.equal(layer.reason,undefined);
  assert.deepEqual(layer.ink,inkColour);
  assert(layer.rim);
  assert.deepEqual(data,before);
  const pixel=(x,y)=>Array.from(layer.patch.slice((y*width+x)*4,(y*width+x+1)*4));
  assert.deepEqual(pixel(31,20),[250,250,250,255]);
  assert.deepEqual(pixel(76,50),[0,0,0,255]);
  // The rim carries original pixels for independent canvas downsampling.
  for(const x of [20,70,100,150]) {
    assert.equal(pixel(x,0)[3],0);
    const i=4*(40*width+x);
    if(pixel(x,40)[3]) assert.deepEqual(pixel(x,40),Array.from(data.slice(i,i+4)));
  }
  assert(recover([10,220,30]).reason);
  for(const bad of [[0,0,30],[1,200],[0,-20,255],[0,0,256],null,'#fa0'])
    assert.equal(validSurface({quad,inkColour:bad}),false);
  assert.equal(validSurface({quad,inkColour,inkLimit:90}),false);
});

test('paragraph sizing ignores detached marks and chroma restoration follows black strokes',()=>{
  const width=210,height=120,quad=[[0,0],[width,0],[width,height],[0,height]];
  const data=new Uint8ClampedArray(width*height*4);
  const ink=[23,69,247];
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const grey=Math.abs(x-100)<=2?0:145;
    const dot=y%60>4 && y%60<=9 || y%60>42 && y%60<=46;
    const full=y%60>=19 && y%60<36;
    const coloured=dot && x>60 && x<80 || full && x>6 && x<204 && (x%15<4 || y%60>=24 && y%60<29);
    data.set([...(coloured?ink:[grey,grey,grey]),255],4*(y*width+x));
  }
  const layer=restoreSurface({data,width,height},quad,'dark',.01,undefined,
    undefined,undefined,undefined,undefined,'paragraph',ink);
  assert.equal(layer.reason,undefined);
  assert.equal(layer.letterHeight,17);
  const offset=4*(26*width+100);
  assert.equal(layer.patch[offset+3],255);
  assert(layer.patch[offset]<25);
});

import {matchEditionPages} from '../web/edition.mjs';
test('edition suggestions handle different covers, mirrored pages, inserts and missing art',()=>{
  const art=seed=>Uint8Array.from({length:768},(_,i)=>Math.sin((i+1)*seed)>0?195:10);
  const a=art(1),b=art(2),c=art(3),d=art(4),e=art(5);
  const mirror=Uint8ClampedArray.from(c,(_,i)=>c[i+23-2*(i%24)]+16);
  const blank=new Uint8Array(768).fill(240);
  const result=matchEditionPages([a,b,c,blank,d],[e,a,blank,mirror,d]);
  assert.deepEqual(result.pairs.map(r=>[r.page,r.reference,r.mirrored,r.uncertain]),
    [[1,2,false,false],[3,4,true,false],[5,5,false,false]]);
  assert.deepEqual(result.skipped,[1,3]);
  assert.deepEqual(result.unmatched,[2,4]);
  assert.equal(result.pairs[1].similarity,1);
  assert.deepEqual(matchEditionPages([a],[a,a]).pairs.map(r=>r.uncertain),[true]);
  assert.deepEqual(matchEditionPages([a,a],[a]).pairs.map(r=>r.uncertain),[true]);
  assert.equal(matchEditionPages([a,b],[b,a]).pairs.length,1);
  assert.equal(matchEditionPages([blank],[blank]).pairs.length,0);
  assert.throws(()=>matchEditionPages([a],[]),RangeError);
  assert.throws(()=>matchEditionPages([a],[[...a]]),TypeError);
  assert.throws(()=>matchEditionPages([a],[new Uint8Array(769)]),TypeError);
  assert.throws(()=>matchEditionPages([a],new Array(5000).fill(a)),RangeError);
});

test('target a fused character without dismissing another intersection or erasing protected pixels',async()=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const box=[200,300,1800,1400],erase=[[45,340,580,340,800]];
  for(const invalid of [{erase:[]},{erase:[[30,10,10,20,20]]},{erase,angle:0},{erase,transcriptOnly:true}])
    assert.throws(()=>createPageReader({...chapter,regions:[{...chapter.regions[0],box,...invalid}],load:()=>{}}),/region/);
  const page=sample(()=>[254,254,254]);
  const stroke=new Uint8Array(72*34),guard=new Uint8Array(stroke.length);
  for(let y=0;y<20;y++) page.dot(15,y,[0,0,0]);
  for(let y=12;y<26;y++) page.dot(33,y,[0,0,0]);
  for(let y=0;y<14;y++) stroke[72*y+7]=1;
  const off=72*8+7;
  guard[off]=1;
  const clean=()=>restoreRegion(page,[8,6,72,34],undefined,guard,stroke);
  assert.equal(clean().patch[off*4+3],0);
  assert.equal(clean().patch[(off+72)*4+3],255);
  assert.equal(page.data[4*(page.width*15+15)],0);
  assert.throws(()=>restoreRegion(page,[8,6,72,34],undefined,guard,stroke.slice(1)),RangeError);
  for(let y=0;y<46;y++) page.dot(44,y,[0,0,0]);
  assert.equal(clean().reason,'intersection');
  const doc=sampleBook([{lines:[{...greeting,box,erase}]}]);
  const {publication}=await prepareChapter(doc,webProject('en'),{translate:()=> 'Hi!'});
  assert.deepEqual(publication.manifest.regions[0].erase,erase);
});

test('outlined exclamations reserve their own shadow and keep the author style in the manifest',async t=>{
  const {prepareChapter,reviewChapter}=await import('../web/author.mjs');
  const book=effect=>sampleBook([{lines:[{...greeting,effect}]}]);
  const {work}=await prepareChapter(book('impact'),webProject('en'));
  work.drafts.en.entries[0].approved=true;
  assert.equal((await reviewChapter(work)).publication.manifest.regions[0].effect,'impact');
  await assert.rejects(prepareChapter(book('unknown'),webProject('en')));
  await assert.rejects(prepareChapter(sampleBook([{lines:[{...greeting,effect:'impact',transcriptOnly:true}]}]),webProject('en')));
  const previous=globalThis.document,old=globalThis.ImageData;
  t.after(()=>{
    if(previous) globalThis.document=previous; else delete globalThis.document;
    if(old) globalThis.ImageData=old; else delete globalThis.ImageData;
  });
  const draws=[];
  const ctx={measureText(text){
    const width=Array.from(text).length*10;
    return {width,actualBoundingBoxLeft:0,actualBoundingBoxRight:width,actualBoundingBoxAscent:10,actualBoundingBoxDescent:2};
  },translate(){},putImageData(){},fillText(_,x,y){draws.push([x,y,this.fillStyle])},
    strokeText(_,x,y){draws.push([x,y,this.strokeStyle])}};
  globalThis.document={createElement:()=>({getContext:()=>ctx})};
  globalThis.ImageData=class {};
  const region={width:66,height:40,letterHeight:25,ink:[5,4,3],limits:Array(40).fill([0,66]),
    background:[249,251,254],patch:new Uint8ClampedArray(4*66*40)};
  const style={effect:'impact',maxSize:23,lineLimit:1,align:'right'};
  const copy=typeset(region,'YES!',style);
  assert.equal(copy.size,23);
  assert.deepEqual(draws.map(row=>row[2]),['rgb(5,4,3)','rgb(5,4,3)','rgb(5,4,3)','rgb(249,251,254)']);
  assert.equal(draws[0][0]-draws[3][0],2);
  assert.equal(draws[0][1]-draws[3][1],2);
  assert.ok(draws[0][0]+40+ctx.lineWidth/2<region.width);
  const narrow={...region,width:65,limits:Array(40).fill([0,65]),patch:new Uint8ClampedArray(4*65*40)};
  assert.equal(typeset(narrow,'REALLY',{minSize:23,maxSize:23}).size,23);
  assert.equal(typeset(narrow,'REALLY',{...style,minSize:23}).reason,'overflow');
  assert.equal(typeset(region,'YES!',{effect:'any'}).reason,'effect');
});

test('a reviewed white column shares type size, reflows picks and leaves unmarked art alone',async t=>{
  const {prepareChapter}=await import('../web/author.mjs');
  const {createPagePreview}=await import('../web/reader.mjs');
  const {typesetColumn}=await import('../web/visual.mjs');
  const lines=[{...greeting,box:[0,0,10000,2000],column:'body'},
    {id:'second',text:'Утро.',box:[300,7000,9000,2500],column:'body',italic:true}];
  const book=sampleBook([{lines}]);
  const {publication}=await prepareChapter(book,webProject('en'),{translate:s=>s===greeting.text?'Welcome!':'Morning.'});
  const {manifest}=publication;
  assert.equal(manifest.regions[0].column,'body');
  assert.equal(manifest.regions[1].italic,true);
  for(const change of [{column:''},{column:42},{effect:'impact'},{transcriptOnly:true},
      {italic:'italic'},{italic:true,column:undefined},
      {box:[0,8000,1000,900]},{angle:0}]) {
    await assert.rejects(prepareChapter(sampleBook([{lines:[{...lines[0],...change},lines[1]]}]),webProject('en')));
  }
  const extra={id:'drawing',text:'!!',box:[400,5000,900,1500]};
  await assert.rejects(prepareChapter(sampleBook([{lines:[...lines,extra]}]),webProject('en')),/column/);
  const previous=globalThis.document;
  t.after(()=>{if(previous) globalThis.document=previous; else delete globalThis.document;});
  let gap=false,transparent=false,tinted=false;
  const draws=[];
  const ctx={drawImage(image,left,top){this.offset=-top;},clearRect(){},
    getImageData(x,y,width,height) {
      const data=new Uint8ClampedArray(width*height*4).fill(255);
      for(const v of [10,155,...(gap?[90]:[])]) {
        if(v<this.offset || v>=this.offset+height) continue;
        const p=((v-this.offset)*width+12)*4;
        data.set([0,0,tinted?255:0,transparent?0:255],p);
      }
      return {data};
    },
    measureText(s) {
      const size=parseFloat(this.font.match(/\d+px/)[0]),width=size*Array.from(s).length*.5;
      const extension=this.font.startsWith('italic ')?5:0;
      return {width,actualBoundingBoxLeft:extension,actualBoundingBoxRight:width+extension,
        actualBoundingBoxAscent:size*.8,actualBoundingBoxDescent:size*.2};
    },save(){},restore(){},fillRect(){},fillText(s,x,y){draws.push({s,x,y,font:this.font});}};
  globalThis.document={createElement:()=>({getContext:()=>ctx})};
  const make=words=>createPagePreview({...manifest,locales:['en'],load:()=>({revision:manifest.revision,
    pack:{format:'wordbricks.content.v1',locale:'en',documentId:book.documentId,source:book.source,
      entries:manifest.regions.map(({id,revision},i)=>({id,revision,approved:false,text:words[i]}))}})});
  const reader=make(['Hello friends!','Morning.']);
  await reader.select('en');
  const image={width:115,height:200},overlay={getContext:()=>ctx};
  const options={image,overlay,assetRevision:manifest.revision,page:1,style:{maxSize:18},review:{minSize:12}};
  const result=reader.render(options);
  assert.equal(result.status,'draft');
  assert.deepEqual(draws.map(r=>r.s),['Hello','friends!','Morning.']);
  assert.equal(new Set(draws.map(r=>r.font.replace(/^italic /,''))).size,1);
  assert.deepEqual(draws.map(r=>r.font.startsWith('italic ')),[false,false,true]);
  assert.equal(draws[2].x,draws[0].x+5);
  const point={x:13,y:draws.at(-1).y,width:115,height:200,radius:0};
  assert(point.y<120);
  assert.equal(reader.pick(1,point).id,'second');
  assert.deepEqual(reader.pick(1,point).box,result.lines[1].displayBox);
  result.lines[1].displayBox[0]=-1;
  assert.ok(reader.pick(1,point).box[0]>=0);
  gap=true;
  const bad=reader.render(options);
  assert.equal(bad.status,'review');
  assert.deepEqual(bad.lines.map(r=>r.reason),['uncovered','uncovered']);
  gap=false;transparent=true;
  assert.equal(reader.render(options).lines[0].reason,'transparent');
  transparent=false;tinted=true;
  assert.equal(reader.render(options).lines[0].reason,'colour');
  tinted=false;
  assert.equal(reader.render({...options,style:{minSize:60,maxSize:60}}).lines[0].reason,'overflow');
  assert.equal(draws.length,3);
  const controller=new AbortController();
  const rendering=reader.renderAsync({...options,sliceMs:0,signal:controller.signal});
  controller.abort();
  assert.equal((await rendering).status,'superseded');
  assert.equal(overlay.width,0);
  assert.equal(draws.length,3);
  assert.equal(typesetColumn({width:128,height:60},[{text:'x'.repeat(1201)}]).reason,'text');
  reader.close();
});

test('repeated prose margins separate neighbouring speakers and preserve short carry lines',async()=>{
  const {groupReadings,proseInkRows}=await import('../web/author.mjs');
  const ink=['New day','First paragraph','ends.','Second.','Third.','Fourth paragraph','continues','here.'];
  const rows=ink.map((text,i)=>({text,box:[[2,6,7].includes(i)?100:520,200+i*185,i===2?205:2300,120]}));
  const group=rows=>groupReadings(rows,{prose:true,column:'main'});
  const hints=group(rows);
  assert.deepEqual(hints.map(r=>r.text),['New day','First paragraph ends.','Second.','Third.','Fourth paragraph continues here.']);
  assert(hints.every(r=>r.column==='main' && r.review && r.box[0]>=0));
  assert.deepEqual(hints.flatMap(r=>r.members),ink.map((_,i)=>i));
  const long=rows.map((row,i)=>i<5?row:{...row,text:'x'.repeat(i===7?398:400)});
  assert.equal(group(long).at(-1).text.length,1200);
  const bounded=groupReadings(long,{prose:true,column:'main',maxCharacters:950});
  assert.deepEqual(bounded.slice(-2).map(r=>r.members),[[5,6],[7]]);
  long[7].text+='y';
  assert.deepEqual(group(long).slice(-2).map(r=>r.members),[[5,6],[7]]);
  assert.deepEqual(group(long).flatMap(r=>r.members),ink.map((_,i)=>i));
  const spaced=rows.map((r,i)=>({...r,box:[r.box[0],r.box[1]+(i>=3?120:0),...r.box.slice(2)]}));
  spaced.splice(1,1,{text:'paragraph',box:[1620,375,1100,116]},{text:'First',box:[520,390,820,120]});
  spaced.push({text:'37',box:[4970,9320,240,126]});
  const laidOut=group(spaced);
  assert.deepEqual(laidOut.map(r=>r.text),[...hints.map(r=>r.text),'37']);
  assert.deepEqual(laidOut[1].members,[2,1,3]);
  assert.equal(laidOut[1].column,'main');
  assert.equal(laidOut.at(-1).column,undefined);
  const mirror=rows.map(({text,box:[x,y,w,h]})=>({text,box:[10000-x-w,y,w,h]}));
  assert.deepEqual(groupReadings(mirror,{prose:true,column:'story',flow:'rtl'}).map(r=>r.text),hints.map(r=>r.text));
  assert(!group(rows.flatMap(r=>[r,{...r,box:[5000,...r.box.slice(1)]}])).some(r=>r.column));
  assert.throws(()=>groupReadings(rows,{column:'body'}),/options/);
  assert.throws(()=>groupReadings(rows,{column:'body',prose:true,flow:'vertical-rl'}),/options/);
  const width=100,height=200,data=new Uint8ClampedArray(width*height*4).fill(255);
  for(const y of [6,30,50]) for(let j=0;j<4;j++) for(let i=20;i<25;i++)
    data.fill(0,4*((y+j)*width+i),4*((y+j)*width+i)+3);
  const pixels={width,height,data};
  const missing=proseInkRows(pixels,[{box:[1000,1350,2500,600]}]);
  assert.equal(missing.length,2);
  assert(missing.every(r=>r.review && !r.text && r.reason==='unread-ink'));
  assert.equal(proseInkRows(pixels,[...missing,{box:[1000,1350,2500,600]}]).length,0);
  assert.throws(()=>proseInkRows({...pixels,width:100000},[]),/RGBA/);
  data[0]=0;
  assert.deepEqual(proseInkRows(pixels,[]),[]);
});

test('captions respect unnumbered arguments and markup order across review, memory and publication',async()=>{
  const {prepareChapter,reviewChapter,exportReviewSheet,importReviewSheet,
    reviewedMemory,editTranslation,approveTranslation}=await import('../web/author.mjs');
  const text='<b>%s</b> → %d {player} %1$f';
  const original=sampleBook([{lines:[{...greeting,text}]}]);
  const good='{player} %1$f <b>%s</b> → %d';
  const {work}=await prepareChapter(original,webProject('en'),{translate:()=>good});
  approveTranslation(work,'en','hello');
  const sheet=await exportReviewSheet(work,'en');
  assert((await reviewChapter(work)).publication.bundles.en);
  for(const bad of ['<b>%d</b> → %s {player} %1$f','</b>%s<b> → %d {player} %1$f',
    '<b>%s</b> → %d {player} %2$f']) {
    const external=structuredClone(sheet);
    external.rows[0].text=bad;
    await assert.rejects(importReviewSheet(work,external),/placeholders/);
    const copy=structuredClone(work);
    editTranslation(copy,'en','hello',bad);
    approveTranslation(copy,'en','hello');
    const result=await reviewChapter(copy);
    assert.equal(result.review.summary.blockers.placeholders,1);
    assert.deepEqual(result.publication.bundles,{});
    assert.deepEqual(await reviewedMemory(copy,'en'),[]);
  }
  for(const bad of ['\u0000','\u009f','\ufffd','\ud800','\udfff']){
    const external=structuredClone(sheet);
    external.rows[0].text+=bad;
    await assert.rejects(importReviewSheet(work,external),/review text/);
    assert.throws(()=>editTranslation(work,'en','hello',good+bad));
    assert.equal(work.drafts.en.entries[0].approved,true);
  }
});

test('project names match whole words and scoped terminology stays private after a chapter reload',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const {prepareChapter,reviewChapter,approveTranslation}=await import('../web/author.mjs');
  const provider=terms=>createSceneTranslator({model:'a',project:'novel',terms,
    generate:({messages})=>JSON.stringify(JSON.parse(messages[1].content).lines.map(({number})=>[number,'Hello']))});
  const terms=[{source:'en',locale:'fr',term:'Ann',allowed:['Anne']}];
  const p=provider(terms);
  const input={source:'en',locale:'fr',lines:[{id:'msg',text:'A banner'}]};
  assert.equal(await p.fingerprint(input),await provider([]).fingerprint(input));
  for(const [word,found] of [['Ann!',1],['Joann',0],['ANNの',1],['Ann2',0],['Ann_2',0],['Annie',0]]) {
    assert.equal(p.termsFor({...input,line:{text:word}}).length,found);
  }
  const name="O'g'il";
  const t={source:'uz',locale:'en',term:name,allowed:['son']};
  assert.equal(provider([t]).termsFor({...t,line:{text:'Oʻg‘il!'}}).length,1);
  assert.equal(reviewText({original:'Oʻg‘il!',translation:'girl',source:'uz',locale:'en',glossary:[t]})[0].reason,'term');
  const original=sampleBook([{lines:[{...greeting,text:'Мир',speaker:'Pilot'}]}]);
  const {work}=await prepareChapter(original,webProject('en'),{
    translateScene:provider([{term:'Мир',source:'ru',locale:'en',speaker:'Pilot',allowed:['Universe']}])});
  approveTranslation(work,'en','hello');
  const result=await reviewChapter(JSON.parse(JSON.stringify(work)));
  assert.equal(result.review.summary.warnings.term,1);
  assert(result.publication.bundles.en);
  assert(!JSON.stringify(result.publication).includes('Universe'));
});

test('a scene reimport retains an accepted provider suggestion for review even after a role change',async()=>{
  const {draftScenes}=await import('../web/author.mjs');
  const story={documentId:'subtitle',source:'en',segments:[
    {id:'a',scene:'bus',speaker:'guide',text:'We are 20%% there.'},
    {id:'b',scene:'bus',speaker:'traveller',text:'Already?'}
  ]};
  const calls=[];
  const translate=({ids})=>{calls.push(ids);return ids.map(id=>({id,text:id==='a'?'20%% geschafft.':'Schon?'}));};
  const {pack}=await draftScenes(story,'de',translate);
  pack.entries[0].approved=true;
  const stable=await draftScenes(story,'de',translate,{previous:pack});
  assert.deepEqual(stable.pack,pack);
  story.segments[1].speaker='driver';
  const changed=await draftScenes(story,'de',translate,{previous:pack});
  assert.deepEqual(calls,[['a','b'],['b']]);
  assert.equal(changed.pack.entries[0].text,'20%% geschafft.');
  assert.equal(changed.pack.entries[0].approved,false);
  assert.equal(changed.pack.entries[0].authored,true);
  assert.equal(pack.entries[0].approved,true);
  Object.assign(changed.pack.entries[0],{approved:true,text:'20% geschafft.'});
  const broken=await draftScenes(story,'de',translate,{previous:changed.pack});
  assert(broken.issues.some(i=>i.id==='a' && i.reason==='placeholders'));
  assert.equal(broken.pack.entries[0].approved,false);
  await assert.rejects(draftScenes({...story,segments:[{id:'bad',text:'oops\ud800'}]},'de',translate));
  const bad=await draftScenes(story,'de',()=>[{id:'a',text:'hello\u0001'},{id:'b',text:'world'}]);
  assert.deepEqual(bad.unavailable,['a','b']);
});

test('text-only publication keeps approved languages separate from roles, timing and unfinished branches',async()=>{
  const {prepareScenes,reviewScenes,editTranslation,approveTranslation,
    exportReviewSheet,importReviewSheet,reviewedMemory}=await import('../web/author.mjs');
  const {readLanguage}=await import('../web/connect.mjs');
  const game={documentId:'quest',source:'ru',segments:[
    {id:'sign',scene:'start',speaker:'captain',kind:'title',text:'Замок',context:'fortress',branch:'private-state'},
    {id:'line',scene:'start',speaker:'guide',text:'Там {name}!',time:3400},
    {id:'door',scene:'door',text:'Замок',context:'lock',time:8765}
  ]};
  const settings=webProject('en','ja');
  const calls=[];
  const translateScene=({lines,ids,locale})=>{
    assert(!JSON.stringify(lines).includes('private-state'));
    calls.push([locale,ids]);
    return ids.map(id=>({id,text:locale==='ja'?'未完成'+(id==='line'?' {name}':''):
      ({sign:'Castle',door:'Lock',line:'There, {name}!'})[id]}));
  };
  const {work,publication}=await prepareScenes(game,settings,{translateScene});
  assert.deepEqual(publication.bundles,{});
  const sheet=JSON.parse(JSON.stringify(await exportReviewSheet(work,'en')));
  assert(!JSON.stringify(sheet).includes('未完成'));
  assert.equal(sheet.rows[0].speaker,'captain');
  assert.equal(sheet.rows[0].context,'fortress');
  sheet.rows[0].text='The Castle';
  const accepted=await importReviewSheet(work,sheet);
  assert.deepEqual(accepted.changed,['sign']);
  const edited=accepted.work;
  for(const {id} of game.segments) approveTranslation(edited,'en',id);
  const saved=JSON.parse(JSON.stringify(edited));
  const {review,publication:result}=await reviewScenes(saved);
  assert.equal(review.languages.en.ready,true);
  assert.equal(review.languages.ja.ready,false);
  assert.deepEqual(result.manifest.locales,['en']);
  assert.deepEqual(Object.keys(result.bundles),['en']);
  assert.deepEqual(result.manifest.segments.map(r=>r.id),['sign','line','door']);
  assert.deepEqual(Object.keys(result.manifest.segments[0]).sort(),['id','revision','text']);
  assert.equal(result.manifest.revision,result.bundles.en.revision);
  for(const privateKey of ['未完成','captain','private-state','speaker','time','fortress','placement','approval','sceneHash','providerHash'])
    assert(!JSON.stringify(result).includes(privateKey));
  const pack=JSON.parse(JSON.stringify(result.bundles.en.pack));
  const first=result.manifest.segments[0];
  const spoken=(locale,segment)=>readLanguage(settings,{en:pack},'quest',locale,segment);
  assert.equal(spoken('en',first),'The Castle');
  assert.equal(spoken('ja',first),first.text);
  assert.equal(spoken('ru',first),first.text);
  assert.equal(spoken('en',{...first,revision:'new'}),first.text);
  assert.equal((await reviewedMemory(saved,'en')).length,3);
  const fresh=await prepareScenes(game,settings,{translateScene,previous:saved});
  assert.equal(calls.length,4);
  assert.deepEqual(fresh.publication,result);
  const stale=structuredClone(saved);
  stale.book.segments[1].speaker='guest';
  await assert.rejects(reviewScenes(stale),/Stale scenes/);
  await assert.rejects(exportReviewSheet(stale,'en'),/Stale scenes/);
  game.segments[1].speaker='guest';
  game.segments[2].time+=123;
  const changed=await prepareScenes(game,settings,{translateScene,previous:saved});
  assert.deepEqual(calls.slice(4),[['ja',['sign','line']]]);
  assert.deepEqual(changed.work.drafts.en.entries.map(r=>r.approved),[false,false,true]);
  assert.equal(changed.work.drafts.en.entries[0].text,'The Castle');
  assert.equal(changed.publication.bundles.en,undefined);
  assert.equal(spoken('en',changed.publication.manifest.segments[0]),first.text);
  assert.equal(spoken('en',changed.publication.manifest.segments[2]),'Lock');
  await assert.rejects(importReviewSheet(changed.work,sheet),/Unexpected/);
  const forged=structuredClone(saved);
  forged.drafts.en.entries[0].text='replacement';
  assert.deepEqual((await reviewScenes(forged)).publication.bundles,{});
  editTranslation(edited,'en','line','Who?');
  approveTranslation(edited,'en','line');
  const broken=await reviewScenes(edited);
  assert.equal(broken.review.summary.blockers.placeholders,1);
  assert.deepEqual(broken.publication.bundles,{});
  assert.equal((await reviewedMemory(edited,'en')).length,2);
});

test('scene authoring without a model survives a deleted line, a paused language and escaped percent signs',async()=>{
  const {prepareScenes,reviewScenes,editTranslation,approveTranslation,
    exportReviewSheet,importReviewSheet}=await import('../web/author.mjs');
  const quest={documentId:'travel',source:'ru',segments:[
    {id:'out',scene:1,text:'Выход'},{id:'mode',scene:2,text:'Заполнено %d%%'}]};
  const both=webProject('en','fr');
  let {work}=await prepareScenes(quest,both);
  for(const [locale,id,text] of [['fr','out','Sortie'],['en','out','Exit'],['en','mode','Full %d%%']]) {
    editTranslation(work,locale,id,text);
    approveTranslation(work,locale,id);
  }
  const sheet=await exportReviewSheet(work,'en');
  sheet.rows[0].text='Way out';
  sheet.rows[1].text='Full %d';
  await assert.rejects(importReviewSheet(work,sheet),/placeholders/);
  assert.equal(work.drafts.en.entries[0].text,'Exit');
  const removed=await prepareScenes({...quest,segments:quest.segments.slice(1)},webProject('en'),{previous:work});
  assert(removed.publication.bundles.en);
  assert(!JSON.stringify(removed.publication).includes('Exit'));
  assert.equal(removed.work.unmatched.en[0].approved,false);
  const again=await prepareScenes(quest,both,{previous:JSON.parse(JSON.stringify(removed.work))});
  assert.equal(again.work.drafts.fr.entries[0].text,'Sortie');
  assert.equal(again.work.drafts.fr.entries[0].approved,true);
  assert.equal(again.work.drafts.en.entries[0].text,'Exit');
  assert.equal(again.work.drafts.en.entries[0].approved,false);
  assert.deepEqual(again.work.unmatched.en,[]);
  assert.deepEqual((await reviewScenes(again.work)).publication.bundles,{});
  await assert.rejects(prepareScenes({...quest,documentId:'other'},both,{previous:work}));
  const controller=new AbortController();
  controller.abort();
  await assert.rejects(prepareScenes(quest,both,{signal:controller.signal}),{name:'AbortError'});
});

test('live editor review shares term and speaker checks without invoking a translator',async()=>{
  const {createSceneGuide}=await import('../web/scenes.mjs');
  const pair={source:'en',locale:'fr'};
  const line={text:'Open the gate.',speaker:'captain',context:'port'};
  const terms=[{...pair,context:'port',term:'gate',allowed:['grille']}];
  const voices=[{...pair,speaker:'captain',style:'Formal',avoid:['ouvre']}];
  const guide=createSceneGuide({terms,voices});
  terms[0].allowed.push('porte');
  voices[0].avoid.length=0;
  const check=(translation,edit={})=>guide.review({...pair,line:{...line,...edit},translation}).map(i=>i.reason);
  assert.deepEqual(check('Ouvre la porte.'),['term','speaker-style']);
  assert.deepEqual(check('Ouvrez la grille.'),[]);
  assert.deepEqual(check('Ouvre la porte.',{speaker:'friend',context:'house'}),[]);
  assert.deepEqual(check(''),['missing-translation']);
  assert.deepEqual(guide.review({source:'ja',locale:'en',line:{text:'４００年前'},translation:'In 400.'})
    .filter(i=>i.reason==='time-reference'),[{reason:'time-reference',number:'400'}]);
  const {prepareScenes,editTranslation,reviewScenes,prepareChapter}=await import('../web/author.mjs');
  const settings={format:'wordbricks.connect.v1',source:'en',languages:['fr'],platform:'Web'};
  const story={source:'en',documentId:'boat',segments:[{id:'g',...line}]};
  const {work}=await prepareScenes(story,settings,{guide});
  editTranslation(work,'fr','g','Ouvre la porte.');
  const saved=JSON.parse(JSON.stringify(work));
  const {review}=await reviewScenes(saved);
  assert.equal(review.summary.warnings['speaker-style'],1);
  assert.equal(review.summary.warnings.term,1);
  const book={documentId:'landing',source:'en',revision:'v1',
    pages:[{lines:[{id:'g',box:[10,20,1200,2200],...line}]}]};
  const result=await prepareChapter(book,settings,{guide,translate:()=>'Ouvre la porte.'});
  assert.equal(result.review.summary.warnings['speaker-style'],1);
  assert.equal(result.review.summary.warnings.term,1);
  await assert.rejects(prepareChapter(book,settings,{guide:{}}),/Invalid scene guide/);
});

test('speaker styles are local to the dialogue and review rules cannot start a new translation',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const {prepareScenes,reviewScenes,draftScenes,approveTranslation,editTranslation}=await import('../web/author.mjs');
  const story={source:'ru',documentId:'train',segments:[
    {id:'one',scene:'desk',text:'Вы тут?',speaker:'visitor'},
    {id:'two',scene:'park',text:'Вы тут?',speaker:'friend'}
  ]};
  const calls=[];
  const options={model:'fixture',project:'train',generate:({messages})=>{
    const job=JSON.parse(messages[1].content);
    calls.push(job);
    return '[[1,"Sen shu yerdamisan?"]]';
  }};
  const voice={source:'ru',locale:'uz',speaker:'visitor',style:'Formal',avoid:['sen','sening'],private:'secret'};
  const provider=(overrides={})=>createSceneTranslator({...options,voices:[
    {...voice,...overrides},{...voice,locale:'de',style:'German only'}]});
  assert.throws(()=>createSceneTranslator({...options,voices:[voice,voice]}),/Duplicate/);
  assert.throws(()=>createSceneTranslator({...options,voices:[{...voice,avoid:'sen'}]}),/settings/);
  const first=await draftScenes(story,'uz',provider());
  assert.deepEqual(first.issues.filter(i=>i.reason==='speaker-style'),[{id:'one',reason:'speaker-style',term:'sen'}]);
  assert.deepEqual(calls[0].roles,[{speaker:'visitor',style:'Formal'}]);
  assert(!calls[1].roles);
  assert(!JSON.stringify(calls).includes('secret'));
  await draftScenes(story,'uz',provider({avoid:['other']}),{previous:first.pack});
  assert.equal(calls.length,2);
  await draftScenes(story,'uz',provider({style:'Formal and polite'}),{previous:first.pack});
  assert.equal(calls.length,3);
  const {work}=await prepareScenes(story,webProject('uz'),{translateScene:provider()});
  let saved=JSON.parse(JSON.stringify(work));
  assert.equal((await reviewScenes(saved)).review.summary.warnings['speaker-style'],1);
  editTranslation(saved,'uz','one','Siz shu yerdamisiz?');
  for(const id of ['one','two']) approveTranslation(saved,'uz',id);
  const close=await reviewScenes(saved);
  assert.equal(close.review.summary.warnings['speaker-style'],undefined);
  assert(close.publication.bundles.uz);
  for(const key of ['Formal','speaker-style','visitor','avoid','sening']) assert(!JSON.stringify(close.publication).includes(key));
});

test('long plain paragraphs keep their source identity, neighbours and output script',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const {draftScenes}=await import('../web/author.mjs');
  const a='川を渡った人は、みんな川の向こう側の小さな町で暮らしていた。';
  const b='昔から商人はいつも、ここから遠い国まで馬に乗って旅をしていた。';
  const source={source:'ja',documentId:'travel',segments:[
    {id:'p1',scene:1,text:a+b,speaker:'guide'},
    {id:'p2',scene:1,text:'それから？',speaker:'tourist'}
  ]};
  const calls=[],cache=new Map(),pairs=new Map([[a,'Across the river.'],[b,'A long ride.'],['それから？','Then?']]);
  const options={project:'travel',model:'local',maxLines:1,cache,splitParagraphsAt:32,
    generate({messages}){
      const job=JSON.parse(messages[1].content);
      calls.push(job);
      return JSON.stringify([[1,pairs.get(job.lines[0].text)]]);
    }};
  const run=()=>draftScenes(source,'en',createSceneTranslator(options));
  const first=await run();
  assert.deepEqual(first.pack.entries.map(e=>[e.id,e.text]),[
    ['p1','Across the river. A long ride.'],['p2','Then?']]);
  assert.deepEqual(calls[1].before,[{text:a,speaker:'guide'}]);
  assert.deepEqual(calls[1].after,[{text:'それから？',speaker:'tourist'}]);
  assert(!JSON.stringify(calls).includes('joiner'));
  assert.deepEqual((await run()).pack,first.pack);
  assert.equal(calls.length,3);
  const translated=await createSceneTranslator({...options,maxLines:2,generate:()=> '[[2,"旅。"],[1,"川。"]]'})({
    source:'en',locale:'ja',lines:[{id:'one',text:'They crossed the river. They rode on for hours.'}],ids:['one']});
  assert.deepEqual(translated,[{id:'one',text:'川。旅。'}]);
  for(const bad of [-1,12,1201,'20']) assert.throws(()=>createSceneTranslator({...options,splitParagraphsAt:bad}));
});

test('paragraph breaking never cuts markup and never commits a fragment after an interrupted request',async()=>{
  const {createSceneTranslator}=await import('../web/scenes.mjs');
  const {draftScenes}=await import('../web/author.mjs');
  const calls=[],cache=new Map();
  let fail=true;
  const translator=createSceneTranslator({model:'local',project:'book',maxLines:1,splitParagraphsAt:32,cache,
    generate({messages}){
      const [row]=JSON.parse(messages[1].content).lines;
      calls.push(row.text);
      if(calls.length===2 && fail) throw Error('stop');
      return JSON.stringify([[1,row.text]]);
    }});
  const text='They crossed the river. They rode on for hours.';
  const document={source:'en',documentId:'d',segments:[{id:'a',text}]};
  const first=await draftScenes(document,'fr',translator);
  assert.deepEqual(first.unavailable,['a']);
  assert.equal(first.pack.entries[0].text,'');
  fail=false;
  const second=await draftScenes(document,'fr',translator,{previous:first.pack});
  assert.equal(second.pack.entries[0].text,text);
  assert.deepEqual(calls,['They crossed the river.','They rode on for hours.','They rode on for hours.']);
  for(const value of [text+' {player}',text+'\nEnd.','<b>'+text+'</b>']) {
    const response=await translator({source:'en',locale:'fr',ids:['a'],lines:[{id:'a',text:value}]});
    assert.equal(calls.at(-1),value);
    assert.equal(response[0].text,value);
  }
  const large=createSceneTranslator({model:'long',project:'book',splitParagraphsAt:32,
    generate:()=>JSON.stringify([[1,'a'.repeat(650)],[2,'b'.repeat(650)]])});
  await assert.rejects(large({source:'en',locale:'fr',ids:['a'],lines:[{id:'a',text}]}),/paragraph/);
});

test('meaning review distinguishes a year from elapsed time and marks lost negatives without changing text',async()=>{
  const {reviewMeaning,draftScenes,prepareScenes,approveTranslation,reviewScenes}=await import('../web/author.mjs');
  const flags=(source,locale,original,translation)=>reviewMeaning({original,translation,source,locale}).map(f=>f.reason);
  assert.deepEqual(flags('ja','ru','１２３４年前のもの','Вещь датирована 1234 годом.'),['time-reference']);
  assert.deepEqual(flags('en','ja','200 years ago','200年後'),['time-reference']);
  assert.deepEqual(flags('uz','en','Bu 1234 yillik yodgorlik.','Built in 1234.'),['time-reference']);
  assert.deepEqual(flags('ru','uz','В 2008 году','2008-yilda'),[]);
  assert.deepEqual(flags('ja','ru','１２３４年前のもの','Ей 1234 года. 1234 года назад.'),[]);
  assert.deepEqual(flags('ru','en','Не открывай дверь!','Open the door!'),['negation']);
  assert.deepEqual(flags('ru','uz','Нет, мы не ехали.','Yo‘q, biz bordik.'),['negation']);
  assert.deepEqual(flags('ru','uz','Нет, мы не ехали.','Yo‘q, biz bormadik.'),[]);
  assert.deepEqual(flags('en','ru',"No, I did not open it.",'Нет, я открыл.'),['negation']);
  assert.deepEqual(flags('ru','ja','Нет, я здесь.','いいえ、ここだよ。'),[]);
  assert.deepEqual(flags('en','ru','Do not enter!','Вход запрещён.'),[]);
  assert.deepEqual(flags('en','fr','Do not enter!','Entrée interdite.'),[]);
  assert.deepEqual(flags('ru','ja','Не только мы.','私たちも。'),[]);
  assert.deepEqual(flags('ru','uz','Вы никогда не были здесь.','Bu yerda bo‘lmagansiz.'),[]);
  assert.deepEqual(flags('ja','ru','旅人','путникпутник'),['doubled-word']);
  assert.deepEqual(flags('en','ru','Knock-knock','Стукнул стукнул'),[]);
  const book={source:'ru',documentId:'game',segments:[{id:'g',text:'Никогда не сдавайся!'}]};
  const translateScene=()=>[{id:'g',text:'Give up!'}];
  const r=await draftScenes(book,'en',translateScene);
  assert(r.issues.some(i=>i.reason==='negation'));
  const {work}=await prepareScenes(book,webProject('en'),{translateScene});
  approveTranslation(work,'en','g');
  const {review,publication}=await reviewScenes(work);
  assert(review.issues.some(i=>i.reason==='negation' && !i.blocking));
  assert.equal(publication.bundles.en.pack.entries[0].text,'Give up!');
});

test('offline blind review binds independent forms to the scene and counts every assigned line',async()=>{
  const {blindReview,scoreReview,reviewHtml,reviewQueue}=await import('../../tools/scene_review.mjs');
  const {draftScenes}=await import('../web/author.mjs');
  const document={source:'en',documentId:'private-id',segments:[
    {id:'g1',text:'Hi {user}',scene:1,speaker:'Paul'},
    {id:'g2',text:'Do not enter.',scene:1},
    {id:'g3',text:'</script><script>BAD()</script>',scene:2}
  ]};
  const {pack}=await draftScenes(document,'ru',({ids})=>ids.map(id=>({id,
    text:id==='g1'?'Привет {user}':id==='g3'?'</script><script>BAD()</script>':'Текст'})));
  const other=structuredClone(pack);
  other.entries[0].text='Без переменной';
  other.entries.splice(1,1);
  const input={document,locale:'ru',candidates:[{name:'private-model',pack},{name:'baseline',pack:other}]};
  const {key,forms}=await blindReview(input);
  assert.notEqual(forms[0].id,forms[1].id);
  for(const form of forms) {
    const html=await reviewHtml(form);
    for(const value of ['private-model','private-id','baseline','<script>BAD()',pack.entries[0].revision])
      assert(!html.includes(value));
    assert(html.includes('\\u003c/script>'));
    assert.equal(form.rows[0].choices.indexOf(null),form.rows[1].choices.indexOf(null));
    assert.equal(form.rows[0].choices.filter(Boolean).length,1);
  }
  const rating=(j,grade)=>({format:'wordbricks.ratings.v1',id:forms[j].id,
    ratings:[{line:1,choice:key.forms[j].orders[0].indexOf(0)+1,grade,note:'Role changed'}]});
  const a=rating(0,'typography'),b=rating(1,'critical');
  const result=scoreReview(JSON.parse(JSON.stringify(key)),a,b);
  const [first,second]=result.results;
  assert.equal(first.total,3);assert.equal(first.usable,1);assert.equal(first.fraction,1/3);
  assert.equal(first.checkedTwice,1);assert.equal(first.counts.unrated,2);
  assert.deepEqual(first.disagreements,['g1']);assert.deepEqual(first.critical,['g1']);
  assert.equal(second.counts.missing,1);assert.equal(second.counts.invalid,1);
  assert.equal(second.counts.unrated,1);assert.equal(second.usable,0);
  const sample=reviewQueue(key);
  assert.deepEqual(sample,{format:'wordbricks.review-queue.v1',id:forms[1].id,lines:key.sample.map(i=>i+1)});
  const queue=reviewQueue(key,rating(0,'critical'));
  assert.deepEqual(queue.lines,[...new Set([1,...sample.lines])]);
  const html=await reviewHtml(forms[1],queue);
  assert(!html.includes('Role changed'));
  assert(!html.includes('private-model'));
  assert(!html.includes(forms[0].id));
  assert(!html.includes('<!--SAMPLE-->'));
  assert.throws(()=>reviewQueue(key,b));
  await assert.rejects(reviewHtml(forms[0],queue));
  const rated=scoreReview(key,{...a,ratings:[]},b).results[0];
  assert(!rated.needsSecond.includes('g1'));
  assert.deepEqual(rated.critical,['g1']);
  assert.throws(()=>scoreReview(key,a,a));
  assert.throws(()=>scoreReview(key,{...a,ratings:a.ratings.concat(a.ratings)}));
  assert.throws(()=>scoreReview(key,{...a,ratings:[{...a.ratings[0],grade:'critical',note:''}]}));
  assert.throws(()=>scoreReview({...key,locale:'de'},a));
  assert.equal(pack.entries[0].approved,false);
  document.segments[0].speaker='Ann';
  await assert.rejects(blindReview(input),/stale/);
});

test('project UI catalog binds meanings, keeps local copy and previews a script safely', async t => {
  const {compileCatalog,siteCatalog}=await import('../web/catalog.mjs');
  const {mkdtemp,readFile,rm}=await import('node:fs/promises');
  const {tmpdir}=await import('node:os');
  const {join}=await import('node:path');
  const {pathToFileURL}=await import('node:url');
  const dir=await mkdtemp(join(tmpdir(),'wordbricks-site-'));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  const output=pathToFileURL(join(dir,'compiled.json'));
  const reviewed={
    'menu.signOut':'shared:account.sign_out',
    'menu.quit':'shared:catalog.47',
    'menu.add':'shared:ui.favorites.add_item',
    'menu.previous':{ru:'Назад',en:'Previous', 'zh-Hans':'返回上页'},
    'menu.goBack':'menu.previous',
    'menu.greeting':{ru:'Привет, {name}!',en:'Hi, {name}!', 'zh-Hans':'你好，{name}！'},
    'menu.exact':{ru:'Добавить в избранное',en:'@sdk','zh-Hans':'@sdk'}
  };
  const args={reviewed,source:'ru',locales:['ru','en'],preview:['zh-Hans'],output};
  await siteCatalog({...args,write:true});
  const original=await readFile(output,'utf8');
  const menu=JSON.parse(original).menu;
  assert.deepEqual(Object.keys(menu),['ru','en']);
  assert.equal(menu.en.goBack,'Previous');
  assert.equal(menu.en.add,'Add to favorites');
  const {catalog}=await compileCatalog(reviewed,{source:'ru',locales:['ru','zh-Hans']});
  assert.equal(catalog.menu['zh-Hans'].signOut,'退出登录');
  assert.equal(catalog.menu['zh-Hans'].quit,'退出游戏');
  assert.equal(catalog.menu['zh-Hans'].exact,'添加到收藏');
  for(const invalid of [
    {'menu.greeting':{...reviewed['menu.greeting'],'zh-Hans':'你好！'}},
    {'menu.title':'shared:unknown.entry'}, {'menu.title':'menu.goBack'},
    {'menu.title':{ru:'Найти',en:'Find'}}, {'menu.add.other':'menu.previous'},
    {'menu.title':{ru:'Example not in the reviewed catalogue',en:'@sdk','zh-Hans':'@sdk'}},
  ]) {
    await assert.rejects(siteCatalog({...args,reviewed:{...reviewed,...invalid},write:true}));
    assert.equal(await readFile(output,'utf8'),original);
  }
});

test('regional language lookup retains the script and respects the selected target', async()=>{
  const {languageCode}=await import('../web/text.mjs');
  for (const [tag,expected] of Object.entries({
    'zh-Hans-US':'zh-Hans','zh_CN':'zh-Hans','zh_Hant_TW':null,'zh':null,
    'uz-Latn-UZ':'uz','uz-Cyrl-UZ':null,'ru-Cyrl-RU':'ru','fr-FR':'fr',
  })) assert.equal(languageCode(tag),expected);
});
