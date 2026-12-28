// Flutter mobile/desktop. Load the bundled wordbricks.json as a string once.
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

/// Use the trusted game index and read only the selected local asset.
Future<Map<String, dynamic>> loadGame(
  String manifest,
  String id,
  Future<List<int>> Function(String name) read,
) async {
  if (manifest.length > 262144 ||
      !RegExp(r'^[a-z]{2}-[a-z]{2}(?:-l[1-9][0-9]{0,2})?(?:-d[123])?$').hasMatch(id)) {
    throw const FormatException('Invalid game index');
  }
  final index = jsonDecode(manifest);
  if (index is! Map || index['format'] != 'wordbricks.game.project.v1' ||
      index['packs'] is! List || (index['packs'] as List).length > 512) {
    throw const FormatException('Invalid game index');
  }
  final matches = (index['packs'] as List).whereType<Map>().where((p) => p['id'] == id);
  if (matches.length != 1) {
    throw const FormatException('Missing or duplicate game pack');
  }
  final item = matches.single;
  final name = 'wordbricks-' + id + '.json';
  final size = item['byteCount'];
  final selected = item['selection'];
  if (selected is! Map) throw const FormatException('Missing game selection');
  final expected = [
    selected['source'], selected['target'],
    if (selected['length'] != null) 'l${selected["length"]}',
    if (selected['difficulty'] != null) 'd${selected["difficulty"]}',
  ].join('-');
  if (expected != id || item['file'] != name || size is! int || size <= 0 || size > 4194304) {
    throw const FormatException('Invalid game resource');
  }
  final raw = await read(name);
  if (raw.length != size || sha256.convert(raw).toString() != item['sha256']) {
    throw const FormatException('Game pack checksum mismatch');
  }
  final data = jsonDecode(utf8.decode(raw));
  if (data is! Map<String, dynamic> ||
      data['format'] != 'wordbricks.game.v1' ||
      data['edition'] == null || data['edition'] != index['edition'] ||
      data['catalogVersion'] == null || data['catalogVersion'] != index['catalogVersion'] ||
      data['selection'] is! Map ||
      ['source', 'target', 'length', 'difficulty'].any((k) => data['selection'][k] != selected[k]) ||
      data['pairs'] is! List || (data['pairs'] as List).isEmpty ||
      data['pairCount'] != item['pairCount'] || data['pairCount'] != data['pairs'].length) {
    throw const FormatException('Wrong game pack');
  }
  return data;
}

class WordBricks {
  final Directory cache;
  final String source;
  final String _catalog;
  final Map<String, String> _index;
  final Map<String, String> _hashes;
  final Map<String, String> _bundled;
  List<String> get locales => [source, ..._hashes.keys];
  Map<String, String> _active = const {};
  final Map<String, Map<String, String>> _names;
  final Map<(String, String, String), String> _edits;
  String? _locale;
  int _selection = 0;
  static const _limit = 4194304;

  WordBricks._(
    this.cache,
    this.source,
    this._catalog,
    this._index,
    this._hashes,
    this._bundled,
    this._names,
    this._edits,
  );
  factory WordBricks(String manifest, Directory cache) {
    final config = jsonDecode(manifest);
    final catalog = config['catalog'] as String;
    if (config['format'] != 'wordbricks.phrases.v1' ||
        config['revision'] != 'v1' ||
        !RegExp(r'^[a-f0-9]{40}$').hasMatch(catalog)) {
      throw const FormatException('Invalid WordBricks catalog');
    }
    return WordBricks._(
      cache,
      config['source'],
      catalog,
      {for (final item in config['originals']) item['value']: item['id']},
      {for (final lang in config['languages']) lang['locale']: lang['sha256']},
      {
        for (final lang in config['languages'])
          if (lang['bundled'] != null) lang['locale']: lang['bundled'],
      },
      {
        for (final lang in config['languages'])
          lang['locale']: {
            for (final row in lang['names'] ?? []) row['id']: row['value'],
          },
      },
      {
        for (final row in config['overrides'] ?? [])
          if (row['source'] == config['source'])
            (
              row['locale'] as String,
              row['id'] as String,
              row['original'] as String,
            ): row['value'],
      },
    );
  }

  String name(String original) =>
      _edits[(_locale, '', original)] ?? _names[_locale]?[original] ?? original;

  String get(String id, String original) =>
      _edits[(_locale, id, original)] ??
      (id.startsWith('name_') ? name(original) : text(original));

  String text(String original, [String? authored]) {
    if (_locale != null && authored != null) return authored;
    return _edits[(_locale, '', original)] ??
        _active[_index[original]] ??
        original;
  }

  Future<List<int>> _download(String file) async {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
    Future<List<int>> read() async {
      final uri = Uri.https(
        'raw.githubusercontent.com',
        '/MOMOH-vet/wordbricks-dictionary/$_catalog/catalog/v1/$file',
      );
      final request = await client.getUrl(uri);
      request.followRedirects = false;
      final response = await request.close();
      if (response.statusCode != 200 || response.contentLength > _limit) {
        throw const HttpException('Pack unavailable');
      }
      final buffer = BytesBuilder(copy: false);
      await for (final chunk in response) {
        if (buffer.length + chunk.length > _limit) {
          throw const FormatException('Oversize pack');
        }
        buffer.add(chunk);
      }
      return buffer.takeBytes();
    }

    try {
      return await read().timeout(const Duration(seconds: 12));
    } finally {
      client.close(force: true);
    }
  }

  Future<bool> select(
    String locale, {
    Future<List<int>> Function(String file)? fetch,
  }) async {
    final ticket = ++_selection;
    _active = const {};
    _locale = null;
    if (locale == source) return true;
    final hash = _hashes[locale];
    if (hash == null ||
        !RegExp(r'^[a-f0-9]{64}$').hasMatch(hash) ||
        !RegExp(r'^[a-z]{2,3}(?:-[A-Z][a-z]{3})?$').hasMatch(locale))
      return false;
    final file = File('${cache.path}/$hash.json');
    bool verified(List<int> bytes) =>
        bytes.length <= _limit && sha256.convert(bytes).toString() == hash;
    try {
      List<int>? bytes;
      final bundled = _bundled[locale];
      if (bundled != null) {
        if (bundled.length > _limit) return false;
        bytes = utf8.encode(bundled);
        if (!verified(bytes)) return false;
      } else {
        try {
          if (await file.length() <= _limit) bytes = await file.readAsBytes();
        } on FileSystemException {
          /* cache miss */
        }
      }
      if (ticket != _selection) return false;
      if (bytes == null || !verified(bytes)) {
        bytes = await (fetch ?? _download)('$locale.json');
        if (ticket != _selection || !verified(bytes)) return false;
        try {
          await cache.create(recursive: true);
          await file.writeAsBytes(bytes);
        } on FileSystemException {
          /* cache is optional */
        }
      }
      if (ticket != _selection) return false;
      final pack = jsonDecode(utf8.decode(bytes));
      if (pack['locale'] != locale || pack['revision'] != 'v1') return false;
      _active = {for (final item in pack['items']) item['id']: item['value']};
      _locale = locale;
      return true;
    } on Exception {
      return false;
    }
  }
}
