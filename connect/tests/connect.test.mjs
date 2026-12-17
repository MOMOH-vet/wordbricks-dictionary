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
