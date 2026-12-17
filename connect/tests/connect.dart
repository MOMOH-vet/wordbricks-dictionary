import '../flutter/lib/wordbricks_connect.dart';

Future<void> main() async {
  const wb = WordBricksConnect();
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
