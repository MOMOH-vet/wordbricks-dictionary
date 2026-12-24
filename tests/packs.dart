import 'dart:async';
import 'dart:io';

import '../dart/wordbricks.dart';

Future<void> main() async {
  final cache = await Directory.systemTemp.createTemp('wb-');
  try {
    final complete = WordBricks(
      await File('.work/game/ui.json').readAsString(),
      cache,
    );
    assert(complete.locales.join(',') == 'ru,en,de,fr,ja,kk,uz');
    assert(!await complete.select('xx', fetch: (_) => throw StateError('Unexpected download')));
    for (final lang in ['en', 'de', 'fr', 'ja', 'kk', 'uz']) {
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
