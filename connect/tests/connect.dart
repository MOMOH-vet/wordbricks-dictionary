import 'dart:convert';
import 'dart:io';

import '../flutter/lib/wordbricks_connect.dart';

Future<void> main() async {
  const wb = WordBricksConnect();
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
}
