import 'expressions.dart';
import 'text.dart';

export 'expressions.dart' show languageRegistry;
export 'text.dart'
    show
        languagesFor,
        languageCode,
        nativeLanguageNames,
        languagePair,
        detectSource,
        SharedLabels,
        TextBatch,
        openTexts,
        editText,
        approveText,
        readText;

export 'lettering.dart';

/// Compiled application labels only. Lookup is synchronous and never invokes a
/// translation model. Interpolate once so argument text cannot become a slot.
class WordBricksInterface {
  final String localeName;
  final Map<String, String> _rows;

  WordBricksInterface(String code, Map<String, Map<String, String>> tables)
    : this._(_resolve(code, tables), tables);

  WordBricksInterface._(String tag, Map<String, Map<String, String>> tables)
    : localeName = tag, _rows = tables[tag]!;

  static String _resolve(String code, Map<String, Map<String, String>> tables) {
    if (tables.containsKey(code)) return code;
    final tag = languageCode(code);
    return tag != null && tables.containsKey(tag) ? tag : tables.keys.first;
  }

  static final _slot = RegExp(r'\{([a-zA-Z][a-zA-Z0-9_]*)\}');

  String message(String key, [Map<String, Object>? arguments]) {
    final text = _rows[key];
    if (text == null) throw ArgumentError.value(key, 'key');
    if (arguments == null) return text;
    return text.replaceAllMapped(_slot, (m) => arguments[m[1]]!.toString());
  }
}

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
    final supported = nativeLanguageNames.keys;
    final source = data['source'], targets = data['languages'];
    final selection = data['languageSelection'];
    final manual = selection is Map ? selection['manual'] : null;
    final digest = data['adapterSha256'];
    if (data['format'] != 'wordbricks.connect.v1' ||
        data['platform'] != 'Flutter' ||
        source is! String ||
        !supported.contains(source) ||
        targets is! List ||
        targets.isEmpty ||
        targets.length >= supported.length ||
        !targets.every(supported.contains) ||
        {source, ...targets}.length != targets.length + 1 ||
        (data.length != 4 &&
            !(data.length == 6 &&
                selection is Map &&
                selection.length == 2 &&
                selection['mode'] == 'all' &&
                manual is List &&
                manual.toSet().length == manual.length &&
                manual.every(targets.contains) &&
                digest is String &&
                RegExp(r'^[a-f0-9]{64}$').hasMatch(digest)))) {
      throw const FormatException('Invalid project content settings');
    }
    return ContentSettings._(source, List<String>.unmodifiable(targets));
  }
  bool supports(String locale) => languages.contains(locale);
  String readProjectText(
    Map? rows, {
    required String text,
    required String target,
    String key = '',
  }) {
    final row = rows?[target];
    return supports(target) && row is Map
        ? readText(row, text: text, source: source, target: target, key: key)
        : text;
  }

  /// Export only the approved, current translations for this project.
  Map<String, dynamic> exportTexts(Map<String, String> fields, Map rows) {
    final entries = <Map<String, dynamic>>[];
    for (final field in fields.entries) {
      if (field.key.trim().isEmpty) throw ArgumentError('Missing text key');
      final targets = rows[field.key];
      if (targets is! Map) continue;
      for (final target in languages) {
        final row = targets[target];
        if (row is! Map || row['approved'] != true) continue;
        final text = readText(
          row,
          source: source,
          target: target,
          key: field.key,
          text: field.value,
        );
        if (text == field.value) continue;
        entries.add({
          for (final field in const [
            'format',
            'source',
            'target',
            'key',
            'revision',
            'text',
            'approval',
          ])
            field: row[field],
          'approved': true,
          'authored': true,
          'status': 'authored',
        });
      }
    }
    return {'entries': entries};
  }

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
  final bool _isModel;
  const WordBricksConnect({this.catalog = const {}, this.device, this.fallback})
    : _isModel = false;

  const WordBricksConnect.offline(LocalTranslator model)
    : device = model,
      fallback = null,
      catalog = const {},
      _isModel = true;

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
        (key.any((v) => v.contains('|'))
            ? null
            : templateValue(text, expressionValue(from, to, sense, key.last))) ??
        (sense.isEmpty ? gameQuantity(key.last, from, to) : null) ??
        await _device(text, from, to, sense) ??
        await fallback?.call(text, from, to, sense) ??
        text;
  }

  Future<String?>? _device(
    String text,
    String from,
    String to,
    String context,
  ) {
    if (_isModel && (languagePair(from, to)?['modelBytes'] ?? 0) == 0) {
      return null;
    }
    return device?.call(text, from, to, context);
  }

  // The plain-text helper already checked every built-in expression. A null
  // response means missing coverage, distinct from a supplied original.
  Future<String?> _plain(String value, String from, String to) async =>
      (from == 'ru' ? (catalog[to]?[value]) : null) ??
      await _device(value, from, to, '') ??
      await fallback?.call(value, from, to, '');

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
    translate: _plain,
  );

  /// Group all fields by language to keep one model warm through the chapter.
  Future<TextBatch> prepareTexts(
    ContentSettings settings,
    Map<String, String> fields, {
    List<String> names = const [],
    Map previous = const {},
  }) => preparePlainTexts(
    source: settings.source,
    languages: settings.languages,
    fields: Map.of(fields),
    names: List.of(names),
    previous: previous,
    translate: _plain,
    model: _isModel,
  );

  /// Prepare all selected languages once at import. Never call on a reader switch.
  Future<Map<String, Map<String, dynamic>>> prepareText(
    ContentSettings settings, {
    required String text,
    String key = '',
    List<String> names = const [],
    Map previous = const {},
  }) async {
    final rows = <String, Map<String, dynamic>>{};
    for (final target in settings.languages) {
      rows[target] = await translateText(
        source: settings.source,
        target: target,
        text: text,
        key: key,
        names: names,
        previous: previous[target] is Map ? previous[target] as Map : null,
      );
    }
    return rows;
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
