import {readFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
import {WordBricks} from '../web/wordbricks.mjs';
const complete = new WordBricks(JSON.parse(await readFile('.work/game/ui.json')));
const offline = ()=>{throw Error('Unexpected download');};
assert.deepEqual(complete.locales,['ru','en','de','fr','ja','kk','uz']);
assert.equal(await complete.select('xx',offline),false);
for(const lang of ['en','de','fr','ja','kk','uz']) {
  assert(await complete.select(lang,offline));
  assert.notEqual(complete.get('open','Открыть сундук'),'Открыть сундук');
  assert.notEqual(complete.get('level','Выбрать уровень'),'Выбрать уровень');
  assert.match(complete.get('balance','У вас {count} монет'),/\{count\}/);
  assert.notEqual(complete.get('play','Играть'),'Играть');
  assert.notEqual(complete.get('file','Сохранить файл'),'Сохранить файл');
  assert.notEqual(complete.get('ask','Как туда добраться?'),'Как туда добраться?');
  assert.equal(complete.get('ask','Как туда добраться?!'),'Как туда добраться?!');
  assert.match(complete.get('greeting','Привет, {Name}!'),/\{Name\}/u);
  if(lang==='ja') assert.equal(complete.get('page','Страница {Page} из {TOTAL}'),'全{TOTAL}ページ中{Page}ページ');
  if(lang==='en') assert.equal(complete.get('open','Открыть сундук'),'Unlock chest');
}
assert(await complete.select('ru',offline));
assert.equal(complete.get('open','Открыть сундук'),'Открыть сундук');
const ui = new WordBricks(JSON.parse(await readFile('.work/game/wordbricks.json')));
const calls = [];
async function get(url, options) {
  calls.push(url);
  assert.equal(options.credentials, 'omit');
  assert.equal(options.referrerPolicy, 'no-referrer');
  return new Response(await readFile('catalog/v1/' + url.split('/').pop()));
}
assert.deepEqual(ui.locales, ['ru','en','fr']);
assert.equal(await ui.select('uz', get), false);
assert.equal(await ui.select('en', get), true);
assert.equal(calls.length, 1);
assert.equal(ui.name('Шнырь'), 'Shnyr');
assert.equal(ui.name('Пазузу'), 'Pazuzu');
assert.equal(ui.text('Шнырь'), 'Шнырь');
assert.equal(ui.text('Играть'), 'Play');
assert.equal(ui.text('Лодка'), 'Boat');
assert.equal(ui.text('лодка'), 'boat');
assert.equal(ui.text('Лодка', 'Skiff'), 'Skiff');
assert.equal(ui.text('Играть', 'Start now'), 'Start now');
assert.equal(ui.text('Замок'), 'Замок');
assert.equal(ui.get('doorLock', 'Замок'), 'Lock');
assert.equal(ui.get('mapCastle', 'Замок'), 'Castle');
assert.equal(ui.get('doorLock', 'Играть'), 'Play');
assert.equal(ui.get('nickname', 'Брыкля'), 'Bryk');
assert.equal(ui.text('Брыкля'), 'Bryklia');
assert.equal(ui.text('Брыкля', 'Mine'), 'Mine');
assert.equal(ui.text('Лодка {n}'), 'Лодка {n}');
assert.equal(ui.text('Новая игра'), 'New game');
assert.equal(ui.text('Неизвестная строка'), 'Неизвестная строка');
assert.equal(await ui.select('fr', async () => new Response('bad')), false);
assert.equal(ui.text('Лодка', 'Skiff'), 'Лодка');
assert.equal(ui.text('Играть'), 'Играть');
let release;
const waiting = new Promise(resolve => { release = resolve; });
let started;
const ready = new Promise(resolve => { started = resolve; });
const old = ui.select('fr', async (...args) => { started(); await waiting; return get(...args); });
await ready;
assert.equal(await ui.select('en', get), true);
release();
assert.equal(await old, false);
assert.equal(ui.text('Играть'), 'Play');
assert.equal(await ui.select('fr', get), true);
assert.equal(ui.name('Шнырь'), 'Chnyr');
assert.equal(ui.get('doorLock', 'Замок'), 'Замок');
assert.equal(await ui.select('ru'), true);
assert.equal(ui.name('Шнырь'), 'Шнырь');
if (process.env.WB_LIVE_PACK) {
  assert.equal(await ui.select('fr'), true);
  assert.equal(ui.text('Играть'), 'Jouer');
}
console.log('PASS JavaScript, selected packs, tamper, race, fallback');
const japanese = new WordBricks(JSON.parse(await readFile('.work/game/ja/wordbricks.json')));
for (const [lang, play] of Object.entries({ru:'Играть',en:'Play',fr:'Jouer',uz:'Oʻynash',de:'Spielen',ja:'プレイ'})) {
  assert.ok(await japanese.select(lang,get));
  assert.equal(japanese.text('プレイ'),play);
  assert.equal(japanese.text('未登録'), '未登録');
}
const noDownload=()=>{ throw Error('Requested an unpublished catalog'); };
assert.ok(await japanese.select('kk',noDownload));
assert.equal(japanese.text('プレイ'),'Ойнау');
const changed=JSON.parse(await readFile('.work/game/ja/wordbricks.json'));
changed.languages.find(row=>row.locale==='kk').bundled+=' ';
assert.equal(await new WordBricks(changed).select('kk',noDownload),false);
assert.ok(!await japanese.select('es',get));
assert.equal(japanese.text('プレイ'),'プレイ');
