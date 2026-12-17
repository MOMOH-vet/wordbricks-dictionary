import 'expressions.dart';

export 'lettering.dart';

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

  /// Pass neighbours in reading order from the same scene only.
  static String dialogueSense(
    String text,
    String from, {
    String before = '',
    String after = '',
  }) {
    if (from != 'ru') return '';
    final word = text.trim().toLowerCase();
    if (!RegExp(r'^[а-яё]+$').hasMatch(word)) return '';
    final matches = <String>{};
    for (final line in [before, after]) {
      final tokens = RegExp(r'[а-яё]+')
          .allMatches(line.toLowerCase())
          .map((m) => m[0]!)
          .toList();
      for (var i = 0; i < tokens.length; i++) {
        for (final cue in [
          tokens[i],
          if (i + 1 < tokens.length) tokens[i] + ' ' + tokens[i + 1],
        ]) {
          final hit = hints['$word|$cue'];
          if (hit != null) matches.add(hit);
        }
      }
    }
    return matches.length == 1 ? matches.first : '';
  }

  Future<String> translate(
    String text,
    String from,
    String to, {
    String context = '',
    String before = '',
    String after = '',
    String? authored,
  }) async {
    if (from == to) return text;
    final sense = context.isNotEmpty
        ? context
        : dialogueSense(text, from, before: before, after: after);
    final key = [
      from,
      to,
      sense,
      text.trim().replaceAll(RegExp(r'\s+'), ' ').toLowerCase(),
    ];
    return authored ??
        (context.isEmpty && from == "ru" ? (catalog[to]?[text]) : null) ??
        (key.any((v) => v.contains('|')) ? null : expressions[key.join('|')]) ??
        await device?.call(text, from, to, sense) ??
        await fallback?.call(text, from, to, sense) ??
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
    if (revision.isEmpty) return original;
    for (final entry in approved(pack, documentId, locale)) {
      if (entry['id'] == id && entry['revision'] == revision) {
        return entry['text'] as String;
      }
    }
    return original;
  }
}
