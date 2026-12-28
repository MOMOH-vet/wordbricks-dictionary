import 'dart:convert';
import 'dart:io';
import 'package:crypto/crypto.dart';

import '../flutter/lib/wordbricks_connect.dart';

Future<void> main() async {
  final bytes = await File.fromUri(
    Platform.script.resolve('../../examples/reader.labels.json'),
  ).readAsBytes();
  const digest = '3288c86a637f4b7066d9bd4a936073461d6d327677872bad924c7f28f9d74993';
  final labels = SharedLabels(bytes, digest);
  assert(labels.source == 'ru' && labels.languages['zh-Hans'] == '简体中文');
  assert(labels.read('profile', 'Выйти', 'zh-Hans') == '退出登录');
  assert(labels.read('quit', 'Выйти', 'zh-Hans') == '退出游戏');
  assert(labels.read('counter', 'Страница {page} из {total}', 'zh-Hans') == '第{page}页，共{total}页');
  assert(labels.read('update', 'Обновить', 'en') == 'Update');
  assert(labels.read('refresh', 'Обновить', 'en') == 'Refresh');
  assert(labels.read('profile', 'Выйти', 'zh-Hant') == 'Выйти');
  assert(labels.read('profile', 'Уйти', 'en') == 'Уйти');
  assert(labels.read('profile', 'Выйти', 'en', meaning: 'catalog.47') == 'Выйти');
  assert(labels.read('castle', 'Замок', 'en', authored: 'Fortress') == 'Fortress');
  assert(labels.read('lock', 'Замок', 'ru') == 'Замок');
  assert(labels.read('unknown', 'Замок', 'en') == 'Замок');
  void rejects(List<int> data, String hash) {
    try {
      SharedLabels(data, hash);
      throw StateError('Invalid pack accepted');
    } on FormatException { /* expected */ }
  }
  rejects(bytes.sublist(1), digest);
  final invalid = jsonDecode(utf8.decode(bytes));
  invalid['entries'].add(invalid['entries'][0]);
  final duplicate = utf8.encode(jsonEncode(invalid));
  rejects(duplicate, sha256.convert(duplicate).toString());
  assert(labels.read('lock', 'Замок', 'en') == 'Lock');
  const wb = WordBricksConnect();
  Future<String> text(String value, String from, String to) async =>
      (await wb.translateText(text: value, source: from, target: to))['text'] as String;
  assert(await text('Страница {Page} из {TOTAL}', 'ru', 'ja') == '全{TOTAL}ページ中{Page}ページ');
  assert(await text('全{TOTAL}ページ中{Page}ページ', 'ja', 'ru') == 'Страница {Page} из {TOTAL}');
  assert(await text('Сохранить файл', 'ru', 'kk') == 'Файлды сақтау');
  assert(await text('Сохранить файл', 'ru', 'zh-Hans') == '保存文件');
  assert(await text('保存文件', 'zh_CN', 'ru') == 'Сохранить файл');
  assert(await text('消息', 'zh-Hans', 'en') == '消息');
  assert(await text('Add to favorites', 'en', 'zh-Hans-US') == '添加到收藏');
  assert(languageCode('uz_Latn_UZ') == 'uz');
  assert(languageCode('uz-Cyrl-UZ') == null);
  assert(languageCode('zh-Hant-CN') == null);
  assert(nativeLanguageNames['zh-Hans'] == '简体中文');
  assert(await text('Собери три ключа!', 'ru', 'zh-Hans') == '收集3把钥匙！');
  assert(await text('收集3把钥匙！', 'zh-Hans', 'ru') == 'Собери 3 ключа!');
  assert(await wb.translate('Как туда добраться?', 'ru', 'ja') == 'そこへはどう行けばいいですか？');
  assert(await wb.translate('Welcome, {Name}!', 'en', 'de') == 'Willkommen, {Name}!');
  assert(await wb.translate("Let's walk.", 'en', 'kk') == 'Жаяу барайық.');
  assert((await wb.translateText(text: 'Позвони Алия завтра', source: 'ru', target: 'kk',
      names: ['Алия']))['status'] == 'unavailable');
  const social = 'Спасибо за главу! 🌿 Когда продолжение?';
  assert(
    (await wb.translateText(text: social, target: 'uz'))['text'] ==
        'Bob uchun rahmat! 🌿 Davomi qachon chiqadi?',
  );
  assert(
    (await wb.translateText(text: social, target: 'en'))['text'] ==
        'Thanks for the chapter! 🌿 When will there be more?',
  );
  const mixed = 'Спасибо за главу! Малоизвестная книга.';
  assert((await wb.translateText(text: mixed, target: 'en'))['text'] == mixed);
  assert(
    (await wb.translateText(
          text: 'Спасибо за главу!',
          names: ['главу'],
          target: 'en',
        ))['text'] ==
        'Спасибо за главу!',
  );
  const tables = {
    'ru': {'n': '{a} + {b}'},
    'uz': {'n': '{b} va {a}'},
  };
  assert(
    WordBricksInterface('uz', tables).message('n', {'a': 'y', 'b': '{a}'}) ==
        '{a} va y',
  );
  assert(WordBricksInterface('missing', tables).localeName == 'ru');
  assert(await wb.translate('危ない！', 'ja', 'en') == 'Watch out!');
  assert(await wb.translate('はし', 'ja', 'ru', before: '川を渡ろう。') == 'Мост');
  assert(
    await wb.translate('はし', 'ja', 'ru', after: 'ご飯を食べよう。') ==
        'Палочки для еды',
  );
  assert(
    await wb.translate('はし', 'ja', 'ru', before: '川を渡ろう。', after: 'ご飯を食べよう。') ==
        'はし',
  );
  final settings = ContentSettings.fromJson({
    'format': 'wordbricks.connect.v1',
    'platform': 'Flutter',
    'source': 'ja',
    'languages': ['ru', 'en'],
  });
  assert(settings.supports('en') && !settings.supports('fr'));
  assert(settings.read(null, 'story', 'ru', 'a', 'revision', '危ない！') == '危ない！');
  try {
    ContentSettings.fromJson({
      'format': 'wordbricks.connect.v1',
      'platform': 'Flutter',
      'source': 'ja',
      'languages': ['ja'],
    });
    throw StateError('should reject duplicate language');
  } on FormatException {
    /* expected */
  }
  assert(await wb.translate('Привет, мир!', 'ru', 'en') == 'Hello, world!');
  assert(
    await wb.translate('Мир', 'ru', 'fr', before: 'Война закончилась') ==
        'Paix',
  );
  assert(await wb.translate('Замок', 'ru', 'en', after: 'Где ключ?') == 'Lock');
  assert(await wb.translate('Замок', 'ru', 'en', after: 'Рыцари!') == 'Castle');
  assert(
    await wb.translate('Мир', 'ru', 'en', before: 'Война', after: 'Планета') ==
        'Мир',
  );
  assert(
    await wb.translate('Мир', 'ru', 'en', authored: 'Gaia', before: 'Война') ==
        'Gaia',
  );
  assert(
    WordBricksConnect.read(null, 'book', 'en', 'a', 'abc', 'Текст') == 'Текст',
  );

  final file = File.fromUri(Platform.script.resolve('../web/languages.json'));
  assert(
    jsonEncode(languageRegistry) ==
        jsonEncode(jsonDecode(file.readAsStringSync())),
  );
  assert(languagePair('ru', 'kk')!['text'] == 'lookup');
  assert(languagePair('ru-RU', 'en')!['text'] == 'direct');
  assert(languagePair('fr', 'ru')!['text'] == 'via-en');
  assert(languagePair('ru', 'ru') == null);
  assert(
    languagesFor(
      'en',
      feature: 'text',
    ).any((l) => l['nativeName'] == 'Қазақша'),
  );
  assert(languagesFor('ru', feature: 'ui').map((l) => l['code']).join(',') == 'en,fr,uz,de,ja,kk,zh-Hans');
  assert(languagePair('zh_Hans', 'ru')!['ocr'] == 'none');
  assert(languagePair('ru', 'zh-Hant') == null);
  assert(languagePair('ru', 'kk')!['ui'] == 'catalog');
  assert(languagesFor('xx').isEmpty);
  assert(
    ContentSettings.fromJson({
      'format': 'wordbricks.connect.v1',
      'platform': 'Flutter',
      'source': 'kk',
      'languages': ['ru', 'en', 'uz'],
    }).supports('uz'),
  );
  assert(detectSource('Сәлем, әлем!') == 'kk');
  assert(detectSource('Привет, hello!') == null);
  assert(detectSource('東京') == null);
  final first = await wb.translateText(text: 'Привет, мир!', target: 'kk');
  assert(
    first['text'] == 'Сәлем, әлем!' &&
        first['status'] == 'draft' &&
        first['approved'] == false,
  );
  assert(
    (await wb.translateText(text: 'Настройки', target: 'kk'))['text'] ==
        'Баптаулар',
  );
  assert(
    (await wb.translateText(text: 'Сәлем, әлем!', target: 'ru'))['text'] ==
        'Привет, мир!',
  );
  assert(
    (await wb.translateText(text: '@vetka', target: 'ru'))['status'] ==
        'unknown',
  );
  assert(
    first['revision'] ==
        '79e720703f44e97927f24e498ba670259d245cc9518783bc83ba8ad13f0a5b5f',
  );
  final previous = approveText(editText(first, 'Сәлем, дүние!'));
  final stale = await wb.translateText(
    text: 'Доброе утро!',
    target: 'kk',
    previous: previous,
  );
  assert(
    stale['text'] == 'Сәлем, дүние!' &&
        stale['status'] == 'review' &&
        stale['approved'] == false,
  );
  final repeat = await wb.translateText(
    text: 'Привет, мир!',
    target: 'kk',
    previous: previous,
  );
  assert(repeat['approved'] == true && repeat['status'] == 'authored');
  final sent = <String>[];
  final client = WordBricksConnect(
    device: (text, from, to, context) async {
      sent.add(text);
      return 'Шақыр';
    },
  );
  const contacts =
      r'Алия, A+B, @handle, +7 (701) 123-45-67, a.b+tag@example.kz, https://example.kz/abc {name} %1$@ %.2f %02d';
  final protected = await client.translateText(
    text: 'Позови ' + contacts,
    target: 'kk',
    source: 'ru',
    names: ['Алия', 'A+B'],
  );
  assert(protected['text'] == 'Шақыр ' + contacts);
  assert(sent.single == 'Позови');
  final missing = await wb.translateText(
    text: 'Фраза отсутствует',
    target: 'kk',
    source: 'ru',
  );
  assert(missing['status'] == 'unavailable');
  final game = ContentSettings.fromJson({
    'format': 'wordbricks.connect.v1',
    'platform': 'Flutter',
    'source': 'ru',
    'languages': ['de', 'ja', 'kk', 'uz'],
  });
  const key = 'hero/🔑', words = 'Собери три ключа, Алиса!';
  final score = await wb.prepareText(
    game,
    text: 'У вас {count} монет',
    key: 'score',
    names: ['Алиса'],
  );
  assert(score['de']!['text'] == 'Münzen: {count}');
  assert(
    await wb.translate('У вас {Count} монет', 'ru', 'en') == 'Coins: {Count}',
  );
  assert(
    (await wb.translateText(
          text: 'Уровень {Level}',
          source: 'ru',
          target: 'en',
        ))['text'] ==
        'Level {Level}',
  );
  final rows = await wb.prepareText(
    game,
    text: words,
    key: key,
    names: ['Алиса'],
  );
  assert(rows.keys.join('/') == 'de/ja/kk/uz');
  assert(rows['de']!['text'] == 'Sammle 3 Schlüssel, Алиса!');
  assert(rows['kk']!['text'] == '3 кілт жина, Алиса!');
  assert(rows['uz']!['text'] == '3 ta kalit to‘pla, Алиса!');
  assert(rows['ja']!['text'] == '鍵を3個集める、 Алиса!');
  assert(
    rows['de']!['revision'] ==
        'faed55c2b435cfcf9de78e8e61391b6a3be964c7f678cee84e6dc87d60d3138e',
  );
  String read(Map data) =>
      game.readProjectText(data, text: words, key: key, target: 'de');
  assert(read(rows) == words);
  rows['de'] = approveText(
    editText(rows['de']!, 'Sammle drei Schlüssel, Алиса!'),
  );
  final saved = jsonDecode(jsonEncode(rows)) as Map;
  assert(read(saved) == rows['de']!['text']);
  final changed = await wb.prepareText(
    game,
    text: 'Собери четыре ключа, Алиса!',
    key: key,
    names: ['Алиса'],
    previous: saved,
  );
  assert(changed['de']!['text'] == rows['de']!['text']);
  assert(changed['de']!['status'] == 'review' && !changed['de']!['approved']);
  saved['de']['text'] = 'changed';
  assert(read(saved) == words);
  assert(
    await wb.translate('You have 21 coins', 'en', 'ru') == 'У вас 21 монета',
  );
  assert(
    await wb.translate('You have 112 coins', 'en', 'ru') == 'У вас 112 монет',
  );
  assert(languagePair('ru', 'de')!['modelBytes'] > 0);
  assert(languagePair('ja', 'ru')!['text'] == 'via-en');
  final selected = ContentSettings.fromJson({
    'format': 'wordbricks.connect.v1',
    'platform': 'Flutter',
    'source': 'ru',
    'languages': ['de'],
  });
  const marked = '<color=#00ff88>Собери 3 ключа</color> {0:N0}';
  const fields = {
    'game': marked,
    'new': 'Секретный уровень башни',
    'same': 'Тот же',
    'missing': 'Без ответа',
  };
  var calls = 0;
  final engine = WordBricksConnect.offline((text, from, to, context) async {
    calls++;
    return text == 'Секретный уровень башни'
        ? 'Geheime Turmetage'
        : text == 'Тот же'
        ? text
        : null;
  });
  final batch = await engine.prepareTexts(selected, fields);
  final gap = await engine.prepareTexts(
    ContentSettings.fromJson({
      'format': 'wordbricks.connect.v1',
      'platform': 'Flutter',
      'source': 'ru',
      'languages': ['kk', 'uz'],
    }),
    {'fresh': 'Секретный уровень башни'},
  );
  assert(
    gap.coverage['kk']!['missing'] == 1 &&
        gap.coverage['uz']!['missing'] == 1 &&
        calls == 3,
  );
  final stats = batch.coverage['de']!;
  final objective = batch.rows['game']!['de']!;
  assert(
    calls == 3 &&
        stats['fraction'] == .5 &&
        stats['library'] == 1 &&
        stats['model'] == 1,
  );
  assert(stats['missing'] == 1 && stats['original'] == 1);
  assert(
    objective['text'] == '<color=#00ff88>Sammle 3 Schlüssel</color> {0:N0}',
  );
  assert(
    objective['revision'] ==
        '693af739e918f6da63aad200946f2d5c577fe5789ff9dff797acaaaa5d9caf51',
  );
  String shown(Map row) => selected.readProjectText(
    {'de': approveText(row)},
    text: marked,
    target: 'de',
    key: 'game',
  );
  assert(shown(objective) == objective['text']);
  assert(shown(editText(objective, 'Sammle')) == marked);
  batch.rows['game']!['de'] = approveText(objective);
  batch.rows['game']!['de']!['notes'] = 'private';
  final archive = selected.exportTexts(fields, batch.rows);
  assert(
    archive['entries'].length == 1 && !jsonEncode(archive).contains('private'),
  );
  final opened = openTexts(jsonDecode(jsonEncode(archive)));
  String play() => selected.readProjectText(
    opened['game'],
    text: marked,
    target: 'de',
    key: 'game',
  );
  assert(play() == objective['text']);
  opened['game']!['de']!['text'] = 'changed';
  assert(play() == marked);
  try {
    openTexts({
      'entries': [...archive['entries'], ...archive['entries']],
    });
    throw StateError('duplicate accepted');
  } on FormatException {}
  final again = await engine.prepareTexts(
    selected,
    fields,
    previous: jsonDecode(jsonEncode(batch.rows)),
  );
  assert(
    calls == 5 &&
        again.coverage['de']!['authored'] == 1 &&
        again.coverage['de']!['reused'] == 1,
  );
  batch.rows['new']!['de']!['text'] = 'Changed';
  final repaired = await engine.prepareTexts(
    selected,
    fields,
    previous: batch.rows,
  );
  assert(calls == 8 && repaired.rows['new']!['de']!['text'] == 'Geheime Turmetage');
  final other = ContentSettings.fromJson({
    'format': 'wordbricks.connect.v1',
    'platform': 'Flutter',
    'source': 'ru',
    'languages': ['ja'],
  });
  final oldGame = openTexts(batch.forEditing());
  const subset = {'game': marked};
  final hidden = await engine.prepareTexts(other, subset, previous: oldGame);
  assert(!hidden.rows['game']!.containsKey('de'));
  assert(other.exportTexts(subset, hidden.rows)['entries'].isEmpty);
  final privateGame = hidden.forEditing(previous: oldGame);
  oldGame['game']!['de']!['text'] = 'changed after saving';
  final stored = openTexts(jsonDecode(jsonEncode(privateGame)));
  final restored = await engine.prepareTexts(
    selected,
    subset,
    previous: stored,
  );
  assert(restored.rows['game']!['de']!['approved'] == true && calls == 8);
  final review = await engine.prepareTexts(selected, {
    'game': 'Собери 4 ключа',
  }, previous: stored);
  assert(review.rows['game']!['de']!['status'] == 'review');
  assert(review.rows['game']!['de']!['approved'] == false && calls == 8);
}
