// Desktop authoring only. No sockets, shell commands, project files or remote weights.
// One UTF-8 span per request (language codes + base64). The desktop --ui
// mode accepts a JSON batch with plain labels for explicit author review.
import {readFile,stat} from 'node:fs/promises';
import {createInterface} from 'node:readline';
import {createHash} from 'node:crypto';
import {BatchTranslator,TranslatorBacking} from './engine/translator.js';
import {modelSession} from './engine.mjs';
import {translateText} from './text.mjs';

const readJson=async path=>JSON.parse(await readFile(new URL(path,import.meta.url),'utf8'));
const config=await readJson('./settings.json');
const registry=await readJson('./engine/models.json');
const allowed=new Set(config.languages);
const unavailable=new Set();
const weights=new Map();
for(const pair of Object.values(registry)) for(const asset of Object.values(pair))
  weights.set(asset.expectedSha256Hash,asset);

class Disk extends TranslatorBacking {
  async loadModelRegistery() {
    return Object.entries(registry).map(([pair,files])=>({from:pair.slice(0,2),to:pair.slice(2),files}));
  }
  async fetch(name,pin) {
    const file=weights.get(pin);
    if(!file || !/^[0-9a-f]{64}$/.test(pin) || name!=='weights/'+pin ||
       !Number.isSafeInteger(file.size) || file.size<1 || file.size>64*1024*1024)
      throw new Error('Invalid local model');
    const url=new URL('./engine/'+name,import.meta.url);
    if((await stat(url)).size!==file.size) throw new Error('Wrong model size');
    const data=await readFile(url);
    if(createHash('sha256').update(data).digest('hex')!==pin) throw new Error('Wrong model');
    return data.buffer.slice(data.byteOffset,data.byteOffset+data.byteLength);
  }
}

const model=modelSession(()=>{
  const options={workers:1,batchSize:1};
  return new BatchTranslator(options,new Disk(options));
});
async function infer(text,from,to) {
  if(from!==config.source || !allowed.has(to) || unavailable.has(to) ||
     !text.trim() || text.length>8192) return null;
  try {
    const row=await model.translate({text,from,to,html:false});
    return row.target.text.trim()?row.target.text:null;
  } catch {
    unavailable.add(to); // Retry on the next authoring session.
    return null;
  }
}

// The optional desktop UI sends only missing labels and protected names.
// Use the same span splitter and exact matches as the other Connect clients.
async function uiDrafts(line) {
  const {names,items}=JSON.parse(line);
  const results=[];
  for(const [target,text] of items) {
    if(!allowed.has(target)) throw new Error('Unselected language');
    const row=await translateText({source:config.source,target,text,names,translate:infer});
    results.push(row.status==='draft' && row.text.length<=1000?row.text:null);
  }
  return JSON.stringify(results);
}
const decoder=new TextDecoder('utf-8',{fatal:true});
const reader=createInterface({input:process.stdin,crlfDelay:Infinity});
try {
  for await(const line of reader) {
    if(process.argv[2]==='--ui') {
      if(Number(process.versions.node.split('.')[0])<22) throw new Error('Node.js 22 required');
      process.stdout.write(await uiDrafts(line)+'\n');
      continue;
    }
    let result='-';
    try {
      const [from,to,body,extra]=line.split('\t');
      if(extra===undefined && body && body.length<=65536 && /^[a-zA-Z0-9+/]+={0,2}$/.test(body)) {
        const text=decoder.decode(Buffer.from(body,'base64'));
        const answer=await infer(text,from,to);
        if(answer) result=Buffer.from(answer).toString('base64');
      }
    } catch { /* An unavailable model must not expose partial text or input. */ }
    process.stdout.write(result+'\n');
  }
} finally {await model.delete();}
