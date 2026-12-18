import 'expressions.dart';
import 'text.dart';

export 'expressions.dart' show languageRegistry;
export 'text.dart'
    show languagesFor, languagePair, detectSource, editText, approveText;

export 'lettering.dart';

typedef LocalTranslator = Future<String?> Function(
  String text,
  String from,
  String to,
  String context,
);

/// Pass the result of jsonDecode on the project's wordbricks.connect.json.
class ContentSettings {
  final String source;
  final List<String> languages;
  const ContentSettings._(this.source, this.languages);
  factory ContentSettings.fromJson(Map data) {
    final supported = (languageRegistry['languages'] as List)
        .map((l) => l['code'])
        .toSet();
    final source = data['source'], targets = data['languages'];
    if (data['format'] != 'wordbricks.connect.v1' ||
        data['platform'] != 'Flutter' ||
        data.length != 4 ||
        source is! String ||
        !supported.contains(source) ||
        targets is! List ||
        targets.isEmpty ||
        targets.length >= supported.length ||
        !targets.every(supported.contains) ||
        {source, ...targets}.length != targets.length + 1) {
      throw const FormatException('Invalid project content settings');
    }
    return ContentSettings._(source, List<String>.unmodifiable(targets));
  }
  bool supports(String locale) => languages.contains(locale);
  String read(
    Map? pack,
    String documentId,
    String locale,
    String id,
    String revision,
    String original,
  ) => supports(locale) && pack?['source'] == source
      ? WordBricksConnect.read(pack, documentId, locale, id, revision, original)
      : original;
}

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
    final word = text.trim().toLowerCase();
    if (from == 'ja') {
      if (!RegExp(r'^[ぁ-ヿ一-鿿]+$').hasMatch(word)) return '';
      final meanings = <String>{};
      for (final row in hints.entries) {
        final key = row.key.split('|');
        if (key.first == word &&
            (before.contains(key.last) || after.contains(key.last))) {
          meanings.add(row.value);
        }
      }
      return meanings.length == 1 ? meanings.single : '';
    }
    if (from != 'ru') return '';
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
          if (i + 1 < tokens.length) '${tokens[i]} ${tokens[i + 1]}',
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

  /// Only caller-supplied local providers can run, and only on unprotected spans.
  Future<Map<String, dynamic>> translateText({
    required String text,
    required String target,
    String? source,
    List<String> names = const [],
    Map? previous,
    String key = '',
  }) => translatePlainText(
    text: text,
    target: target,
    source: source,
    names: names,
    previous: previous,
    key: key,
    translate: (value, from, to) => translate(value, from, to),
  );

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
