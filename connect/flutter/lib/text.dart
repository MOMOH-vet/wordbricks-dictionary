// The registry describes capabilities, not the models installed on a device.
import 'dart:convert';

import 'package:crypto/crypto.dart' show sha256;

import 'expressions.dart';

final _languages = (languageRegistry['languages'] as List)
    .cast<Map<String, dynamic>>();
final _pairs = (languageRegistry['pairs'] as List).cast<Map<String, dynamic>>();
final nativeLanguageNames = Map<String, String>.unmodifiable({
  for (final row in _languages) row['code'] as String: row['nativeName'] as String,
});
final _codes = nativeLanguageNames.keys.toSet();

/// Canonical SDK tag, preserving script distinctions (including ARB underscores).
String? languageCode(String value) {
  final tag = value.toLowerCase().replaceAll('_', '-');
  if (languageAliases.containsKey(tag)) return languageAliases[tag];
  final region = RegExp(r'^([a-z]{2,3}(?:-[a-z]{4})?)-(?:[a-z]{2}|[0-9]{3})$').firstMatch(tag);
  return region == null ? null : languageAliases[region[1]];
}

Map<String, dynamic>? languagePair(String from, String to) {
  final a = languageCode(from), b = languageCode(to);
  for (final row in _pairs) {
    if (row['from'] == a && row['to'] == b) return row;
  }
  return null;
}

List<Map<String, dynamic>> languagesFor(
  String source, {
  String feature = 'text',
}) {
  if (!const {'ui', 'text', 'ocr'}.contains(feature)) return const [];
  return _languages
      .where((lang) {
        final pair = languagePair(source, lang['code']);
        if (pair == null) return false;
        return feature == 'ui' ? pair['ui'] == 'catalog' : pair[feature] != 'none';
      })
      .toList(growable: false);
}

String _normalize(String value) =>
    value.trim().replaceAll(RegExp(r'\s+'), ' ').toLowerCase();
final _letter = RegExp(r'\p{L}', unicode: true);
final _word = RegExp(r'[\p{L}\p{M}]+', unicode: true);
final _contacts = RegExp(contactSource, unicode: true, caseSensitive: false);
final _parameter = RegExp(parameterSource, unicode: true);

List<String> _parts(String text, List<String> names) {
  if (names.length > 512 ||
      names.any((name) => name.trim().isEmpty || name.length > 128)) {
    throw ArgumentError('Expected a list of protected names');
  }
  final unique = names.toSet().toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  final pattern = RegExp(
    [
      _contacts.pattern,
      _parameter.pattern,
      ...unique.map(RegExp.escape),
    ].join('|'),
    unicode: true,
    caseSensitive: false,
  );
  final spans = <String>[];
  int pos = 0;
  for (final match in pattern.allMatches(text)) {
    spans
      ..add(text.substring(pos, match.start))
      ..add(match[0]!);
    pos = match.end;
  }
  return spans..add(text.substring(pos));
}

Map<String, String?> _labelIds(String code) {
  final ids = <String, String?>{};
  for (final row in uiPhrases[code]!.entries) {
    final key = spelling(_normalize(row.value));
    ids[key] = ids.containsKey(key) ? null : row.key;
  }
  return ids;
}

final _uiIds = {for (final code in _codes) code: _labelIds(code)};

String? gameQuantity(String term, String from, String to) {
  if (term.contains('#') || term.contains('|')) return null;
  final pos = term.isEmpty ? -1 : quantityMarks.indexOf(term[term.length - 1]);
  final base = pos < 0 ? term : term.substring(0, term.length - 1);
  String? token = RegExp(r'[0-9]+').firstMatch(base)?[0];
  if (token == null && numberWords.containsKey(from)) {
    for (final part in RegExp(r'\p{L}+', unicode: true).allMatches(base)) {
      if (quantityWords.containsKey(part[0])) {
        token = part[0];
        break;
      }
    }
  }
  if (token == null) return null;
  final digits = quantityWords[token] ?? token;
  if (!RegExp(r'^(0|[1-9][0-9]{0,8})$').hasMatch(digits)) return null;
  final id = quantityKeys['$from|${base.replaceFirst(token, '#')}'];
  final forms = quantityForms['$id|$to']?.split('|');
  if (forms == null) return null;
  final n = int.parse(digits), last = n % 10;
  final teens = n % 100 >= 11 && n % 100 <= 14;
  var index = n == 1 || (cardinalRules[to] == 'zeroOne' && n == 0) ? 0 : 1;
  if (cardinalRules[to] == 'oneFewMany') {
    index = teens
        ? 2
        : last == 1
        ? 0
        : last >= 2 && last <= 4
        ? 1
        : 2;
  }
  final end = pos < 0 ? '' : punctuation[to]![pos % 4];
  return forms[forms.length == 1 ? 0 : index].replaceFirst('#', digits) + end;
}

String? templateValue(String text, String? value) {
  if (value == null || !value.contains('{')) return value;
  final pattern = RegExp(r'\{[a-zA-Z0-9_]+\}');
  final slots = {
    for (final m in pattern.allMatches(text)) m[0]!.toLowerCase(): m[0]!,
  };
  if (pattern.allMatches(value).any((m) => !slots.containsKey(m[0]))) {
    return null;
  }
  return value.replaceAllMapped(pattern, (m) => slots[m[0]]!);
}

String? _single(String text, String from, String to, bool allowUI) {
  final term = _normalize(text);
  final id = allowUI ? (_uiIds[from]?[spelling(term)]) : null;
  if (id != null) return templateValue(text, uiPhrases[to]?[id]);
  return term.contains('|')
      ? null
      : templateValue(text, expressionValue(from, to, '', term)) ??
            gameQuantity(term, from, to);
}

// A post can contain several known sentences. Translate the entire span or
// leave it alone. Do not mix translated fragments with an unknown sentence.
final _sentence = RegExp(r'[\p{L}\p{N}][^.!?。！？\n]*[.!?。！？]?', unicode: true);
final _tail = RegExp(r'[^\p{L}\p{M}\p{N}.!?。！？]+$', unicode: true);

final _separator = RegExp(r'[.!?。！？\n]');
final _literal = RegExp(r'[{}|@<>/%]');

String? _exact(String text, String from, String to, {bool allowUI = true}) {
  final single = _single(text, from, to, allowUI);
  if (single != null ||
      text.length > 1024 ||
      !_separator.hasMatch(text) ||
      _literal.hasMatch(text)) {
    return single;
  }
  final input = text.trim();
  final output = StringBuffer();
  var pos = 0, count = 0;
  for (final m in _sentence.allMatches(input)) {
    final sentence = m[0]!.replaceFirst(_tail, '');
    if (sentence == input || ++count > 16) return null;
    final value = _single(sentence, from, to, false);
    if (value == null) return null;
    output
      ..write(input.substring(pos, m.start))
      ..write(value);
    pos = m.start + sentence.length;
  }
  if (count == 0) return null;
  return (output..write(input.substring(pos))).toString();
}

final _cues = languageCues.map((k, v) => MapEntry(k, v.split(' ').toSet()));
String? _identify(List<String> spans) {
  final text = _normalize(
    [for (int i = 0; i < spans.length; i += 2) spans[i]].join(' '),
  );
  if (!_letter.hasMatch(text)) return null;
  final matching = _codes
      .where((code) => _exact(text, code, code == 'ru' ? 'en' : 'ru') != null)
      .toList();
  if (matching.isNotEmpty) return matching.length == 1 ? matching.single : null;
  bool has(String pattern) => RegExp(pattern, unicode: true).hasMatch(text);
  final kana = has('[ぁ-ヿ]');
  if ([
        has(r'\p{Script=Latin}'),
        has(r'\p{Script=Cyrillic}'),
        kana,
      ].where((v) => v).length >
      1) {
    return null;
  }
  if (kana) return 'ja';
  if (has(r'\p{Script=Han}')) return null;
  final tokens = _word.allMatches(text).map((match) => match[0]!).toSet();
  final hits = _cues.keys
      .where((code) => tokens.any(_cues[code]!.contains))
      .toSet();
  if (has('[әғқңөұүһі]')) hits.add('kk');
  if (has('[ёыэъ]') && !hits.contains('kk')) hits.add('ru');
  if (has('[äöüß]')) hits.add('de');
  if (has('[àâçèéêëîïôœùûÿ]')) hits.add('fr');
  if (has("[og]['‘’ʻʼ]")) hits.add('uz');
  return hits.length == 1 ? hits.single : null;
}

String? detectSource(String text, {List<String> names = const []}) =>
    _identify(_parts(text, names));

const _textFormat = 'wordbricks.text.v1';
String _formatting(String text) {
  final fixed = <String>[], movable = <String>[];
  for (final match in _parameter.allMatches(text)) {
    final token = match[0]!;
    (token.startsWith('{') || RegExp(r'^%[0-9]+\$').hasMatch(token)
            ? movable
            : fixed)
        .add(token);
  }
  return jsonEncode([fixed, movable..sort()]);
}

String _edition(Map row) => jsonEncode([
  row['format'],
  row['source'],
  row['target'],
  row['key'],
  row['revision'],
  row['text'],
]);

Map<String, dynamic> editText(Map row, String text) {
  if (row['format'] != _textFormat ||
      row['source'] == null ||
      row['source'] == row['target']) {
    throw ArgumentError('Expected a translation');
  }
  return Map<String, dynamic>.from(row)
    ..remove('approval')
    ..remove('unchanged')
    ..remove('draftRevision')
    ..addAll({
      'text': text,
      'authored': true,
      'approved': false,
      'status': 'authored',
    });
}

Map<String, dynamic> approveText(Map row) {
  if (row['format'] != _textFormat ||
      row['source'] == null ||
      row['source'] == row['target'] ||
      !const {'authored', 'draft', 'review'}.contains(row['status']) ||
      row['text'] is! String ||
      (row['text'] as String).trim().isEmpty) {
    throw ArgumentError('Expected translated text');
  }
  return editText(row, row['text'])
    ..addAll({'approved': true, 'approval': _edition(row)});
}

/// Localizer subsets can opt into a script-specific pilot without enabling a
/// model, OCR, or the whole app locale. Keep the current reader if this fails.
class SharedLabels {
  final String source;
  final Map<String, String> languages;
  final Map<String, Map> _rows;

  SharedLabels._(this.source, this.languages, this._rows);

  factory SharedLabels(List<int> data, String expectedSha256) {
    if (data.length > 4194304 ||
        sha256.convert(data).toString() != expectedSha256) {
      throw const FormatException('Label pack checksum mismatch');
    }
    final doc = jsonDecode(utf8.decode(data));
    bool text(dynamic v) => v is String && v.trim().isNotEmpty;
    if (doc is! Map ||
        doc['format'] != 'wordbricks.labels.v1' ||
        !text(doc['source']) ||
        doc['languages'] is! List ||
        doc['languages'].isEmpty ||
        doc['entries'] is! List ||
        doc['entries'].isEmpty) {
      throw const FormatException('Invalid label pack');
    }
    final languages = <String, String>{};
    for (final item in doc['languages']) {
      if (item is! Map ||
          !text(item['locale']) ||
          !text(item['nativeName']) ||
          item['locale'] == doc['source'] ||
          languages.containsKey(item['locale'])) {
        throw const FormatException('Invalid label language');
      }
      languages[item['locale']] = item['nativeName'];
    }
    final rows = <String, Map>{};
    for (final row in doc['entries']) {
      if (row is! Map ||
          !text(row['key']) ||
          !text(row['original']) ||
          !text(row['id']) ||
          rows.containsKey(row['key']) ||
          row['values'] is! List ||
          row['values'].length != languages.length ||
          !(row['values'] as List).every(
            (v) => text(v) && _formatting(v) == _formatting(row['original']),
          )) {
        throw const FormatException('Incomplete label pack');
      }
      rows[row['key']] = {
        'id': row['id'],
        'original': row['original'],
        'values': Map.fromIterables(languages.keys, row['values']),
      };
    }
    return SharedLabels._(doc['source'], Map.unmodifiable(languages), rows);
  }

  String read(
    String key,
    String original,
    String target, {
    String? meaning,
    String? authored,
  }) {
    if (authored != null) return authored;
    final row = _rows[key];
    if (row == null ||
        row['original'] != original ||
        (meaning != null && row['id'] != meaning)) {
      return original;
    }
    return row['values'][target] ?? original;
  }
}

String readText(
  Map? row, {
  required String text,
  required String source,
  required String target,
  String key = '',
}) {
  if (row == null ||
      row['format'] != _textFormat ||
      languagePair(source, target) == null ||
      row['source'] != source ||
      row['target'] != target ||
      row['key'] != key ||
      row['approved'] != true ||
      row['text'] is! String ||
      (row['text'] as String).trim().isEmpty ||
      row['approval'] != _edition(row) ||
      _formatting(row['text']) != _formatting(text)) {
    return text;
  }
  final context = jsonEncode([_textFormat, target, key]);
  final digest = sha256.convert(
    utf8.encode(jsonEncode([source, text, context])),
  );
  return row['revision'] == digest.toString() ? row['text'] as String : text;
}

Future<Map<String, dynamic>> translatePlainText({
  required String text,
  required String target,
  required List<String> names,
  required String key,
  required Future<String?> Function(String, String, String) translate,
  String? source,
  Map? previous,
}) async {
  final spans = _parts(text, names);
  final from = source == null ? _identify(spans) : languageCode(source);
  final to = languageCode(target);
  if (to == null || (source != null && from == null)) {
    throw ArgumentError('Invalid text settings');
  }
  final context = jsonEncode([_textFormat, to, key]);
  final revision = sha256
      .convert(utf8.encode(jsonEncode([from, text, context])))
      .toString();
  final result = <String, dynamic>{
    'format': _textFormat,
    'source': from,
    'target': to,
    'key': key,
    'revision': revision,
    'text': text,
    'status': 'unknown',
    'authored': false,
    'approved': false,
    'registryVersion': languageRegistry['version'],
    'registryRevision': languageRegistry['revision'],
  };
  if (from == null) return result;
  if (from == to) return {...result, 'status': 'source'};
  if (previous != null &&
      previous['format'] == _textFormat &&
      previous['source'] == from &&
      previous['target'] == to &&
      previous['key'] == key &&
      previous['text'] is String &&
      (previous['authored'] == true || previous['approved'] == true)) {
    final current = previous['revision'] == revision;
    final approved =
        current &&
        previous['approved'] == true &&
        previous['approval'] == _edition(previous) &&
        _formatting(previous['text']) == _formatting(text);
    final review =
        !current ||
        previous['status'] == 'review' ||
        (previous['approved'] == true && !approved);
    return {
      ...result,
      'text': previous['text'],
      'status': review ? 'review' : 'authored',
      'authored': true,
      'approved': approved,
      if (approved) 'approval': previous['approval'],
    };
  }
  final missing = {...result, 'status': 'unavailable'};
  final whole = _exact(text, from, to);
  if (whole != null &&
      !_contacts.hasMatch(text) &&
      !names.any((name) => text.toLowerCase().contains(name.toLowerCase()))) {
    return {
      ...result,
      'text': text.replaceFirst(text.trim(), whole),
      'status': 'draft',
    };
  }
  final output = StringBuffer();
  for (int i = 0; i < spans.length; i++) {
    final span = spans[i];
    if (i.isOdd || !_letter.hasMatch(span)) {
      output.write(span);
      continue;
    }
    final input = span.trim();
    var value = _exact(input, from, to, allowUI: false);
    if (value == null) {
      try {
        value = await translate(input, from, to);
      } catch (_) {
        return missing;
      }
      if (value == null) return missing;
      if (_normalize(value) == _normalize(input)) {
        return {...missing, 'unchanged': true};
      }
      if (value.trim().isEmpty ||
          _contacts.hasMatch(value) ||
          _parameter.hasMatch(value)) {
        return missing;
      }
    }
    output.write(span.replaceFirst(input, value.trim()));
  }
  final translated = output.toString();
  return translated == text
      ? {...missing, 'unchanged': true}
      : {...result, 'text': translated, 'status': 'draft'};
}

/// Index a flat Unity/Web/Flutter archive once. Reading still checks the
/// selected language, approval and original before showing a translation.
Map<String, Map<String, Map<String, dynamic>>> openTexts(Map archive) {
  final rows = <String, Map<String, Map<String, dynamic>>>{};
  if (archive['entries'] is! List) {
    throw const FormatException('Expected Connect text entries');
  }
  for (final row in archive['entries'] as List) {
    if (row is! Map ||
        row['format'] != _textFormat ||
        row['key'] is! String ||
        (row['key'] as String).trim().isEmpty ||
        row['text'] is! String ||
        !_codes.contains(row['source']) ||
        !_codes.contains(row['target']) ||
        row['source'] == row['target']) {
      throw const FormatException('Invalid Connect text entry');
    }
    final targets = rows[row['key'] as String] ??= {};
    final locale = row['target'] as String;
    if (targets.containsKey(locale)) {
      throw const FormatException('Duplicate Connect text entry');
    }
    targets[locale] = Map<String, dynamic>.from(row);
  }
  return rows;
}

/// Keep rows in private project storage. Coverage is per import, not cumulative.
class TextBatch {
  final rows = <String, Map<String, Map<String, dynamic>>>{};
  final coverage = <String, Map<String, num?>>{};

  /// Private author storage only. Keep edits for temporarily hidden languages
  /// out of the active batch, while retaining them for the next import.
  Map<String, dynamic> forEditing({Map previous = const {}}) {
    final entries = <Map<String, dynamic>>[];
    for (final field in rows.entries) {
      final targets = field.value;
      if (targets.isEmpty) continue;
      final source = targets.values.first['source'];
      for (final entry in targets.entries) {
        final row = entry.value;
        if (row['source'] != source ||
            row['key'] != field.key ||
            row['target'] != entry.key) {
          throw const FormatException('Mismatched Connect text entry');
        }
        entries.add({...row});
      }
      final old = previous[field.key];
      if (old is! Map) continue;
      for (final entry in old.entries) {
        final row = entry.value;
        if (!targets.containsKey(entry.key) &&
            row is Map &&
            row['source'] == source &&
            row['key'] == field.key &&
            row['target'] == entry.key &&
            (row['authored'] == true || row['approved'] == true)) {
          entries.add(Map<String, dynamic>.from(row));
        }
      }
    }
    final archive = {'entries': entries};
    openTexts(archive);
    return archive;
  }
}

Future<TextBatch> preparePlainTexts({
  required String source,
  required List<String> languages,
  required Map<String, String> fields,
  required List<String> names,
  required Map previous,
  required bool model,
  required Future<String?> Function(String, String, String) translate,
}) async {
  final batch = TextBatch();
  final policy = jsonEncode([languageRegistry['revision'], ...names]);
  for (final key in fields.keys) {
    if (key.trim().isEmpty) throw ArgumentError('Missing text key');
    batch.rows[key] = {};
  }
  for (final target in languages) {
    final counts = <String, int>{
      'total': fields.length,
      'attempted': 0,
      'authored': 0,
      'reused': 0,
      'library': 0,
      'model': 0,
      'provider': 0,
      'original': 0,
      'missing': 0,
    };
    void add(String kind) => counts[kind] = counts[kind]! + 1;
    for (final field in fields.entries) {
      final key = field.key, text = field.value;
      final prior = previous[key];
      final old = prior is Map && prior[target] is Map
          ? prior[target] as Map
          : null;
      String stamp(String value) => sha256
          .convert(
            utf8.encode(
              jsonEncode([
                policy,
                jsonEncode([source, target, key, text]),
                value,
              ]),
            ),
          )
          .toString();
      if (old != null &&
          old['format'] == _textFormat &&
          old['source'] == source &&
          old['target'] == target &&
          old['key'] == key &&
          old['status'] == 'draft' &&
          old['authored'] == false &&
          old['approved'] == false &&
          old['text'] is String &&
          old['draftRevision'] == stamp(old['text'])) {
        batch.rows[key]![target] = Map<String, dynamic>.from(old);
        add('reused');
        continue;
      }
      var method = 'library';
      final row = await translatePlainText(
        source: source,
        target: target,
        text: text,
        key: key,
        names: names,
        previous: old,
        translate: (value, from, to) {
          method = model ? 'model' : 'provider';
          return translate(value, from, to);
        },
      );
      if (row['authored'] == true) {
        add('authored');
      } else {
        add('attempted');
        if (row['status'] == 'draft') {
          row['draftRevision'] = stamp(row['text']);
          add(
            _normalize(row['text']) == _normalize(text) ? 'original' : method,
          );
        } else {
          add(row['unchanged'] == true ? 'original' : 'missing');
        }
      }
      batch.rows[key]![target] = row;
    }
    final n = counts['attempted']!;
    batch.coverage[target] = {
      ...counts,
      'fraction': n == 0
          ? null
          : (counts['library']! + counts['model']! + counts['provider']!) / n,
    };
  }
  return batch;
}
