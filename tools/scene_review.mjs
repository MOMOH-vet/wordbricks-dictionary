// Local, author-side evaluation. Reviewer files contain unpublished text.
// No model calls, automatic ratings, changes to drafts or publication.
import {createHash,randomInt,randomUUID} from 'node:crypto';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {prepareScenes} from '../connect/web/author.mjs';
import {invalidContent,parameterLayout} from '../connect/web/text.mjs';

const sha = data => createHash('sha256').update(JSON.stringify(data)).digest('hex');
const scale = ['ok','typography','meaning','critical'];
const clean = (value,max) => !invalidContent(value) && value.trim() && value.length<=max;
const check = (ok,message) => { if(!ok) throw new TypeError(message); };
function shuffled(items) {
  const a=[...items];
  for(let i=a.length-1;i>0;--i) {
    const j=randomInt(i+1);
    [a[i],a[j]]=[a[j],a[i]];
  }
  return a;
}

// Each method supplies a content.v1 pack referring to the same original.
// Missing rows stay in the denominator. A different scene or role makes
// the comparison invalid, even when the visible source text is unchanged.
export async function blindReview({document,locale,candidates}) {
  check(Array.isArray(candidates) && candidates.length>=2 && candidates.length<=8,
    'Expected two to eight candidates');
  const {source,documentId}=document;
  const {work}=await prepareScenes(document,{format:'wordbricks.connect.v1',platform:'Web',source,languages:[locale]});
  const rows=work.book.segments;
  check(rows.length>0,'Empty document');
  const assigned=new Map(work.drafts[locale].entries.map(entry=>[entry.id,entry.revision]));
  const names=candidates.map(c=>c.name);
  check(new Set(names).size===names.length && names.every(n=>clean(n,120)),'Expected unique private names');
  const methods=candidates.map(({pack})=>{
    check(pack?.format==='wordbricks.content.v1' && pack.documentId===documentId &&
      pack.source===source && pack.locale===locale && Array.isArray(pack.entries),'Incompatible candidate');
    const lookup=new Map();
    for(const row of pack.entries) {
      check(assigned.has(row.id) && assigned.get(row.id)===row.revision && !lookup.has(row.id),
        'Unknown, duplicate or stale segment');
      lookup.set(row.id,row.text);
    }
    return rows.map(({id,text})=>{
      const value=lookup.get(id);
      if(value==null || value==='') return {failure:'missing'};
      if(!clean(value,1200) || parameterLayout(value)!==parameterLayout(text)) return {failure:'invalid'};
      return {text:value};
    });
  });
  const groups=[];
  let scene=0;
  for(const [i,row] of rows.entries()){
    if(i>0 && row.scene!==rows[i-1].scene) ++scene;
    groups.push(scene);
  }
  const indices=names.map((_,i)=>i);
  const key={format:'wordbricks.review-key.v1',source,locale,revision:work.book.revision,
    methods:names.map((name,i)=>({name,digest:sha(methods[i]),failures:methods[i].map(v=>v.failure??null)})),
    ids:rows.map(r=>r.id),groups,forms:[]};
  // Each reviewer receives an independent mapping. Keep a consistent
  // order within each exchange so that voices can be judged in context.
  const forms=Array.from({length:2},()=>{
    const orders=Array.from({length:scene+1},()=>shuffled(indices));
    const form={nonce:randomUUID(),source,locale,scale,rows:rows.map(({text,speaker,context},i)=>({
      scene:groups[i]+1,text,speaker,context,choices:orders[groups[i]].map(m=>methods[m][i].text??null)
    }))};
    const id=sha(form);
    key.forms.push({id,orders});
    return {id,...form};
  });
  // Choose the independent sample before either reviewer sees a variant.
  key.sample=shuffled(rows.map((_,i)=>i)).slice(0,Math.ceil(rows.length/5)).sort((a,b)=>a-b);
  return {key:{...key,checksum:sha(key)},forms};
}

function decode(key,report,index) {
  const ratings=key.methods.map(()=>new Map());
  if(!report) return ratings;
  const form=key.forms[index];
  check(report.format==='wordbricks.ratings.v1' && report.id===form.id && Array.isArray(report.ratings),
    'Wrong or repeated review form');
  for(const {line,choice,grade,note=''} of report.ratings) {
    check(Number.isSafeInteger(line) && line>=1 && line<=key.ids.length &&
      Number.isSafeInteger(choice) && choice>=1 && choice<=key.methods.length,'Invalid rating position');
    const i=line-1,m=form.orders[key.groups[i]][choice-1];
    check(!key.methods[m].failures[i] && !ratings[m].has(i),'Duplicate rating or absent translation');
    check(scale.includes(grade) && !invalidContent(note) && note.length<=800 &&
      (grade!=='critical' || note.trim()),'Invalid grade or missing critical note');
    ratings[m].set(i,grade);
  }
  return ratings;
}

export function scoreReview({checksum,...key},first,second) {
  check(key.format==='wordbricks.review-key.v1' && checksum===sha(key) && first,'Changed review key or missing ratings');
  const a=decode(key,first,0),b=decode(key,second,1);
  const total=key.ids.length;
  return {source:key.source,locale:key.locale,revision:key.revision,
    results:key.methods.map(({name,digest,failures},m)=>{
      const counts={missing:0,invalid:0,unrated:0,ok:0,typography:0,meaning:0,critical:0};
      const critical=[],disagreements=[],needsSecond=[],required=new Set(key.sample);
      let checkedTwice=0;
      for(const [i,id] of key.ids.entries()) {
        const x=a[m].get(i),y=b[m].get(i);
        ++counts[failures[i]??x??'unrated'];
        if(failures[i]) continue;
        if(x==='critical'||y==='critical') critical.push(id);
        if(x && y) {
          ++checkedTwice;
          if(x!==y) disagreements.push(id);
        } else if(!y && (required.has(i)||x==='critical')) needsSecond.push(id);
      }
      const usable=counts.ok+counts.typography;
      // Report the first editor's judgement separately from disagreements.
      // The result never carries an approval or picks a winning method.
      return {name,digest,total,counts,usable,fraction:usable/total,checkedTwice,critical,disagreements,needsSecond};
    })};
}

// Ask the second reviewer to check every method on selected lines. Never
// reveal which method, grade or note caused a line to enter the queue.
export function reviewQueue({checksum,...key},first) {
  check(key.format==='wordbricks.review-key.v1' && checksum===sha(key),'Changed review key');
  const selected=new Set(key.sample);
  for(const grades of decode(key,first,0))
    for(const [i,grade] of grades) if(grade==='critical') selected.add(i);
  const lines=[...selected].filter(i=>key.methods.some(m=>!m.failures[i])).sort((a,b)=>a-b).map(i=>i+1);
  return {format:'wordbricks.review-queue.v1',id:key.forms[1].id,lines};
}

export async function reviewHtml(form,queue) {
  const html=await readFile(new URL('./scene_review.html',import.meta.url),'utf8');
  if(queue!==undefined) check(queue?.id===form.id && Array.isArray(queue.lines) &&
    queue.lines.every(n=>Number.isSafeInteger(n)&&n>=1&&n<=form.rows.length),'Wrong sample');
  // No manuscript data is evaluated as JavaScript or inserted as HTML.
  return html.replace('<!--SAMPLE-->',()=>JSON.stringify(queue?.lines??null))
    .replace('<!--FORM-->',()=>JSON.stringify(form).replaceAll('<','\\u003c'));
}

const json=async path=>JSON.parse(await readFile(path,'utf8'));
export async function saveBlindReview(input,output) {
  const {forms,key}=await blindReview(input);
  const html=await Promise.all([reviewHtml(forms[0]),reviewHtml(forms[1],reviewQueue(key))]);
  await mkdir(output,{mode:0o700});
  const options={mode:0o600,flag:'wx'};
  await writeFile(join(output,'private-key.json'),JSON.stringify(key,null,2),options);
  for(const [i,page] of html.entries()) await writeFile(join(output,'review-'+(i+1)+'.html'),page,options);
}

async function main([cmd,file,output,...args]) {
  if(cmd==='prepare' && file && output && !args.length) {
    await saveBlindReview(await json(file),output);
    console.log('Two private offline forms created. Keep the key separate.');
  } else if(cmd==='score' && file && output && args.length<=1) {
    console.log(JSON.stringify(scoreReview(await json(file),await json(output),args[0] && await json(args[0])),null,2));
  } else if(cmd==='queue' && file && output && args.length===1) {
    const queue=reviewQueue(await json(file),await json(output));
    await writeFile(args[0],JSON.stringify(queue,null,2),{mode:0o600,flag:'wx'});
    console.log('Lines for the second review:',queue.lines.length);
  } else throw new TypeError('Usage: prepare INPUT NEW_DIRECTORY | queue KEY RATINGS_1 NEW_FILE | score KEY RATINGS_1 [RATINGS_2]');
}

if(process.argv[1] && import.meta.url===pathToFileURL(resolve(process.argv[1])).href)
  main(process.argv.slice(2)).catch(error=>{
    console.error(error instanceof SyntaxError?'Invalid review JSON':error.message);
    process.exitCode=1;
  });
