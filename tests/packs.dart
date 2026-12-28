import 'dart:async';
import 'dart:convert';
import 'dart:io';

import '../dart/wordbricks.dart';
import '../connect/flutter/lib/wordbricks_connect.dart' show ContentSettings;

Future<void> main() async {
  final automatic = jsonDecode(
    await File('.work/game/Flutter/wordbricks.connect.json').readAsString(),
  ) as Map;
  assert(ContentSettings.fromJson(automatic).supports('zh-Hans'));
  try {
    ContentSettings.fromJson({...automatic, 'adapterSha256': 'invalid'});
    throw StateError('should reject changed adapter metadata');
  } on FormatException {
    /* expected */
  }
  final index = await File('.work/game/wordbricks.game.json').readAsString();
  final seen = <String>[];
  Future<List<int>> readGame(String file) {
    seen.add(file);
    return File('.work/game/$file').readAsBytes();
  }
  final pack = await loadGame(index, 'en-ru-l5-d1', readGame);
  assert(seen.single == 'wordbricks-en-ru-l5-d1.json');
  assert(pack['pairs'].length == 232);
  assert(pack['pairs'].first['translation'] == 'актёр');
  assert(pack['pairs'].last['conceptId'] == 'zebra');
  assert((await loadGame(index, 'fr-uz', readGame))['pairs'].length == 2158);
  try {
    await loadGame(index, 'en-ru-l5-d1', (file) async {
      final bytes = await readGame(file);
      bytes[0] ^= 1;
      return bytes;
    });
    throw StateError('Accepted altered game data');
  } on FormatException catch (e) {
    assert(e.message.contains('checksum'));
  }
  try {
    await loadGame(index.replaceAll('wordbricks-fr-uz.json', '../a'), 'fr-uz', readGame);
    throw StateError('Accepted altered game reference');
  } on FormatException catch (_) {
    assert(seen.length == 3);
  }
  final cache = await Directory.systemTemp.createTemp('wb-');
  try {
    final complete = WordBricks(
      await File('.work/game/ui.json').readAsString(),
      cache,
    );
    assert(complete.locales.join(',') == 'ru,en,de,fr,ja,kk,uz,zh-Hans');
    assert(!await complete.select('xx', fetch: (_) => throw StateError('Unexpected download')));
    for (final lang in ['en', 'de', 'fr', 'ja', 'kk', 'uz', 'zh-Hans']) {
      assert(
        await complete.select(
          lang,
          fetch: (_) => throw StateError('Unexpected download'),
        ),
      );
      assert(complete.get('level', 'Выбрать уровень') != 'Выбрать уровень');
      assert(complete.get('play', 'Играть') != 'Играть');
      assert(complete.get('file', 'Сохранить файл') != 'Сохранить файл');
      assert(complete.get('ask', 'Как туда добраться?') != 'Как туда добраться?');
      assert(complete.get('ask', 'Как туда добраться?!') == 'Как туда добраться?!');
      assert(complete.get('greeting', 'Привет, {Name}!').contains('{Name}'));
      if (lang == 'zh-Hans') assert(complete.get('file', 'Сохранить файл') == '保存文件');
      if (lang == 'ja') {
        assert(complete.get('page', 'Страница {Page} из {TOTAL}') == '全{TOTAL}ページ中{Page}ページ');
      }
      assert(
        complete.get('balance', 'У вас {count} монет').contains('{count}'),
      );
      if (lang == 'en') {
        assert(complete.get('open', 'Открыть сундук') == 'Unlock chest');
      }
    }
    final ui = WordBricks(
      await File('.work/game/wordbricks.json').readAsString(),
      cache,
    );
    var calls = 0;
    Future<List<int>> fetch(String file) {
      calls++;
      return File('catalog/v1/$file').readAsBytes();
    }

    assert(ui.locales.join(',') == 'ru,en,fr');
    assert(!await ui.select('uz', fetch: fetch) && calls == 0);
    assert(await ui.select('en', fetch: fetch) && calls == 1);
    assert(ui.text('Играть') == 'Play' && ui.text('Новая игра') == 'New game');
    assert(ui.name('Шнырь') == 'Shnyr' && ui.text('Шнырь') == 'Шнырь');
    assert(ui.name('Пазузу') == 'Pazuzu');
    assert(ui.text('Имя героя') == 'Имя героя');
    assert(ui.text('Лодка') == 'Boat' && ui.text('лодка') == 'boat');
    assert(ui.text('Лодка', 'Skiff') == 'Skiff');
    assert(ui.text('Играть', 'Start now') == 'Start now');
    assert(ui.text('Замок') == 'Замок' && ui.text('Лодка {n}') == 'Лодка {n}');
    assert(ui.get('doorLock', 'Замок') == 'Lock');
    assert(ui.get('mapCastle', 'Замок') == 'Castle');
    assert(ui.get('doorLock', 'Играть') == 'Play');
    assert(ui.get('nickname', 'Брыкля') == 'Bryk');
    assert(
      ui.text('Брыкля') == 'Bryklia' && ui.text('Брыкля', 'Mine') == 'Mine',
    );
    assert(!await ui.select('fr', fetch: (_) async => [0]));
    assert(ui.get('doorLock', 'Замок') == 'Замок');
    assert(ui.text('Играть') == 'Играть');
    final pending = Completer<List<int>>();
    final started = Completer<void>();
    final old = ui.select(
      'fr',
      fetch: (_) {
        started.complete();
        return pending.future;
      },
    );
    await started.future;
    assert(await ui.select('en', fetch: fetch) && calls == 1);
    pending.complete(await fetch('fr.json'));
    assert(!await old && ui.text('Играть') == 'Play');
    if (Platform.environment['WB_LIVE_PACK'] == '1') {
      assert(await ui.select('fr') && ui.text('Играть') == 'Jouer');
    }
    assert(await ui.select('ru') && ui.text('Играть') == 'Играть');
    final japanese = WordBricks(
      await File('.work/game/ja/wordbricks.json').readAsString(),
      cache,
    );
    assert(await japanese.select('kk', fetch: (_) => throw StateError('Offline')));
    assert(japanese.text('プレイ') == 'Ойнау');
    for (final pair in {
      'ru': 'Играть',
      'en': 'Play',
      'fr': 'Jouer',
      'uz': 'Oʻynash',
      'de': 'Spielen',
      'ja': 'プレイ',
    }.entries) {
      assert(await japanese.select(pair.key, fetch: fetch));
      assert(japanese.text('プレイ') == pair.value);
      assert(japanese.text('未登録') == '未登録');
    }
    print('PASS Dart languages, cache, mismatch, stale selection, fallback');
  } finally {
    await cache.delete(recursive: true);
  }
}
