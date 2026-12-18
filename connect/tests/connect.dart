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
}
