import {readFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
import {WordBricks} from '../web/wordbricks.mjs';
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
assert.equal(await ui.select('ru'), true);
assert.equal(ui.name('Шнырь'), 'Шнырь');
if (process.env.WB_LIVE_PACK) {
  assert.equal(await ui.select('fr'), true);
  assert.equal(ui.text('Играть'), 'Jouer');
}
console.log('PASS JavaScript, selected packs, tamper, race, fallback');
