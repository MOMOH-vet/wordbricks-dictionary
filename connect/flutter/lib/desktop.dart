/// Optional desktop authoring. Do not import this library on the web.
/// Only pass trusted local tool locations, never values read from content.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'wordbricks_connect.dart';

class DesktopTranslator {
  final String _node;
  final String _folder;
  Process? _worker;
  StreamIterator<String>? _lines;
  Future<void> _queue = Future.value();
  final _failed = <String>{};
  bool _closed = false;
  late final WordBricksConnect client = WordBricksConnect.offline(_infer);
  late final ContentSettings settings = ContentSettings.fromJson(
    jsonDecode(File('$_folder/settings.json').readAsStringSync()) as Map,
  );

  DesktopTranslator(String nodeExecutable, String engineDirectory)
    : _node = nodeExecutable,
      _folder = engineDirectory {
    if (!(Platform.isLinux || Platform.isMacOS || Platform.isWindows)) {
      throw UnsupportedError('Desktop authoring only');
    }
    if (!File(_node).isAbsolute ||
        !Directory(_folder).isAbsolute ||
        !File(_node).existsSync() ||
        !File('$_folder/worker.mjs').existsSync()) {
      throw ArgumentError(
        'Expected absolute paths to Node and a prepared WordBricks engine',
      );
    }
  }

  Future<String?> _infer(String text, String from, String to, String context) {
    final route = languagePair(from, to);
    if (_closed ||
        route == null ||
        route['modelBytes'] == 0 ||
        text.length > 8192 ||
        from.length != 2 ||
        to.length != 2) {
      return Future.value();
    }
    final next = _queue.then((_) async {
      if (_closed || _failed.contains(from + to)) return null;
      try {
        if (_worker == null) {
          final env = Map.of(Platform.environment)
            ..removeWhere(
              (key, _) => const {
                'NODE_OPTIONS',
                'NODE_PATH',
              }.contains(key.toUpperCase()),
            );
          final child = await Process.start(
            _node,
            ['./worker.mjs'],
            workingDirectory: _folder,
            environment: env,
            includeParentEnvironment: false,
          );
          _worker = child;
          unawaited(child.stderr.drain<void>());
          _lines = StreamIterator(
            child.stdout
                .transform(utf8.decoder)
                .transform(const LineSplitter()),
          );
        }
        return await _exchange(
          text,
          from,
          to,
        ).timeout(const Duration(seconds: 30));
      } catch (_) {
        // A broken runtime must not spawn a new process for every line.
        _failed.add(from + to);
        await _stop();
        return null;
      }
    });
    _queue = next.then<void>((_) {});
    return next;
  }

  Future<String?> _exchange(String text, String from, String to) async {
    final input = _worker!.stdin, lines = _lines!;
    input.writeln('$from\t$to\t${base64Encode(utf8.encode(text))}');
    await input.flush();
    if (!await lines.moveNext()) throw const ProcessException('Node', []);
    final answer = lines.current;
    return answer == '-' ? null : utf8.decode(base64Decode(answer));
  }

  Future<void> _stop() async {
    final child = _worker;
    _worker = null;
    if (child == null) return;
    child.kill();
    await _lines?.cancel();
    _lines = null;
    await child.exitCode;
  }

  Future<void> close() async {
    _closed = true;
    await _queue;
    await _stop();
  }
}
