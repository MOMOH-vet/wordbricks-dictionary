// The registry describes capabilities, not the models installed on a device.
import 'dart:convert';

import 'package:crypto/crypto.dart' show sha256;

import 'expressions.dart';

final _languages = (languageRegistry['languages'] as List)
    .cast<Map<String, dynamic>>();
final _pairs = (languageRegistry['pairs'] as List).cast<Map<String, dynamic>>();
final _codes = _languages.map((row) => row['code'] as String).toSet();
String? _languageCode(String value) {
  final code = value.toLowerCase().split(RegExp('[-_]')).first;
  return _codes.contains(code) ? code : null;
}

Map<String, dynamic>? languagePair(String from, String to) {
  final a = _languageCode(from), b = _languageCode(to);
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
        return pair != null && pair[feature] != 'none';
      })
      .toList(growable: false);
}

String _normalize(String value) =>
    value.trim().replaceAll(RegExp(r'\s+'), ' ').toLowerCase();
final _letter = RegExp(r'\p{L}', unicode: true);
final _word = RegExp(r'[\p{L}\p{M}]+', unicode: true);
final _contacts = RegExp(
  r'''(?:https?:\/\/|www\.|mailto:|tel:)[^\s<>"']+|[\p{L}\p{N}_.%+-]{1,128}@[\p{L}\p{N}.-]+|@[\p{L}\p{N}_.-]+|(?:\+?\d|\(\d)[\d\s().-]{4,}\d|(?:[\p{L}\p{N}-]{1,63}\.)+[\p{L}]{2,24}(?:\/[^\s<>"']*)?''',
  unicode: true,
  caseSensitive: false,
);
final _parameter = RegExp(
  r'''\{\{[\p{L}\p{N}_.-]+\}\}|\{[\p{L}\p{N}_.-]+\}|%%|%(?:\d+\$)?[-+#0']*(?:\d+|\*(?:\d+\$)?)?(?:\.(?:\d+|\*(?:\d+\$)?)?)?(?:hh|ll|[hljztL])?[diuoxXfFeEgGaAcCsSp@]''',
  unicode: true,
);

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

final _uiIds = {
  for (final code in _codes)
    code: {
      for (final row in uiPhrases[code]!.entries)
        _normalize(row.value): row.key,
    },
};

String? _exact(String text, String from, String to) {
  final term = _normalize(text);
  final id = _uiIds[from]?[term];
  if (id != null) return uiPhrases[to]?[id];
  return term.contains('|')
      ? null
      : expressions[[from, to, '', term].join('|')];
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
  return Map<String, dynamic>.from(row)..addAll({
    'authored': true,
    'approved': true,
    'status': 'authored',
    'approval': _edition(row),
  });
}

Future<Map<String, dynamic>> translatePlainText({
  required String text,
  required String target,
  required List<String> names,
  required String key,
  required Future<String> Function(String, String, String) translate,
  String? source,
  Map? previous,
}) async {
  final spans = _parts(text, names);
  final from = source == null ? _identify(spans) : _languageCode(source);
  final to = _languageCode(target);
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
        previous['approval'] == _edition(previous);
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
  if (whole != null && names.isEmpty && !_contacts.hasMatch(text)) {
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
    var value = _exact(input, from, to);
    if (value == null) {
      try {
        value = await translate(input, from, to);
      } catch (_) {
        return missing;
      }
      if (value.trim().isEmpty ||
          _normalize(value) == _normalize(input) ||
          _contacts.hasMatch(value) ||
          _parameter.hasMatch(value)) {
        return missing;
      }
    }
    output.write(span.replaceFirst(input, value.trim()));
  }
  final translated = output.toString();
  return translated == text
      ? missing
      : {...result, 'text': translated, 'status': 'draft'};
}
