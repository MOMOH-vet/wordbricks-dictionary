import 'expressions.dart';

typedef LocalTranslator = Future<String?> Function(
  String text,
  String from,
  String to,
  String context,
);

class WordBricksConnect {
  static const format = 'wordbricks.content.v1';
  final Map<String, Map<String, String>> catalog;
  final LocalTranslator? device, fallback;
  const WordBricksConnect({
    this.catalog = const {},
    this.device,
    this.fallback,
  });

  String phrase(String locale, String original, {String? authored}) =>
      authored ?? catalog[locale]?[original] ?? original;

  Future<String> translate(
    String text,
    String from,
    String to, {
    String context = '',
    String? authored,
  }) async {
    if (from == to) return text;
    final key = [
      from,
      to,
      context,
      text.trim().replaceAll(RegExp(r'\s+'), ' ').toLowerCase(),
    ];
    return authored ??
        (context.isEmpty && from == "ru" ? (catalog[to]?[text]) : null) ??
        (key.any((v) => v.contains('|')) ? null : expressions[key.join('|')]) ??
        await device?.call(text, from, to, context) ??
        await fallback?.call(text, from, to, context) ??
        text;
  }

  static Iterable<Map> approved(
    Map? pack,
    String documentId,
    String locale,
  ) sync* {
    if (pack == null ||
        pack['format'] != format ||
        pack['documentId'] != documentId ||
        pack['locale'] != locale ||
        pack['entries'] is! List) {
      return;
    }
    for (final entry in (pack['entries'] as List).whereType<Map>()) {
      if (entry['approved'] == true &&
          entry['text'] is String &&
          (entry['text'] as String).trim().isNotEmpty) {
        yield entry;
      }
    }
  }

  static String read(
    Map? pack,
    String documentId,
    String locale,
    String id,
    String revision,
    String original,
  ) {
    for (final entry in approved(pack, documentId, locale)) {
      if (entry['id'] == id && entry['revision'] == revision) {
        return entry['text'] as String;
      }
    }
    return original;
  }
}
