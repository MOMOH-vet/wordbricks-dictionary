import 'dart:math' as math;
import 'dart:typed_data';

part 'surface.dart';

/// Padded crop in source pixels. The four input coordinates are the same
/// ten-thousandths of the full page as Connect's approved content pack.
class LetteringRegion {
  final int x, y, width, height;
  final int left, top, right, bottom;
  const LetteringRegion._(
    this.x,
    this.y,
    this.width,
    this.height,
    this.left,
    this.top,
    this.right,
    this.bottom,
  );

  static LetteringRegion? fromBox(List<int> box, int width, int height) {
    if (box.length != 4 ||
        box.any((n) => n < 0 || n > 10000) ||
        box[0] + box[2] > 10000 ||
        box[1] + box[3] > 10000 ||
        width <= 0 ||
        height <= 0 ||
        width > 65536 ||
        height > 65536) {
      return null;
    }
    final x = (box[0] * width / 10000).round();
    final y = (box[1] * height / 10000).round();
    final w = math.min(width - x, (box[2] * width / 10000).round());
    final h = math.min(height - y, (box[3] * height / 10000).round());
    final a = math.max(0, x - 8), b = math.max(0, y - 8);
    final sw = math.min(x + w + 8, width) - a;
    final sh = math.min(y + h + 8, height) - b;
    if (w < 4 || h < 4 || sw > 4096 || sh > 4096 || sw * sh > 512 * 1024) {
      return null;
    }
    return LetteringRegion._(a, b, sw, sh, x - a, y - b, x + w - a, y + h - b);
  }
}

/// RGBA overlay. Transparent outside restored strokes and their sampling rim.
/// [limits] contains a left and exclusive right bound per crop row. Typeset
/// inside those bounds with the host's font, or discard the whole patch.
class LetteringPatch {
  final Uint8List rgba;
  final int inkArgb;
  final int letterHeight;
  final Int32List limits;
  final LetteringPlane? plane;
  const LetteringPatch._(
    this.rgba,
    this.inkArgb,
    this.letterHeight,
    this.limits, [
    this.plane,
  ]);
}

int _middle(List<int> values) {
  values.sort();
  return values[values.length ~/ 2];
}

int _repetition(Uint8List data, Uint8List mask, int w, int h) {
  final stride = math.max(1, mask.length ~/ 1200);
  double first = 0, best = 4;
  int step = 0;
  for (var d = 1; d <= math.min(20, math.min(w, h) ~/ 3); d++) {
    int diff = 0, n = 0;
    for (var base = 0; base < mask.length; base += stride) {
      final p = base + ((base + 1) * 2654435761 & 65535) * stride ~/ 65536;
      if (p + d * w >= mask.length ||
          p % w + d >= w ||
          mask[p] != 0 ||
          mask[p + d] != 0 ||
          mask[p + d * w] != 0) {
        continue;
      }
      for (var c = 0; c < 3; c++) {
        final i = p * 4 + c;
        diff += (data[i] - data[i + 4 * d]).abs() +
            (data[i] - data[i + 4 * d * w]).abs();
      }
      n++;
    }
    final score = n >= 32 ? diff / (6 * n) : double.infinity;
    if (d == 1) {
      first = score;
      if (!first.isFinite || first < 2) return 0;
    } else if (score < best && score < first * .3) {
      best = score;
      step = d;
    }
  }
  return step;
}

/// Restore one opaque dialogue crop without touching the source. Pass only
/// the padded region from [LetteringRegion.fromBox], in RGBA byte order.
/// Null means "keep the original and offer the transcript". Suitable for
/// batching in a background isolate. For a reviewed sign use [restoreSign].
LetteringPatch? restoreLettering(LetteringRegion region, Uint8List rgba) {
  final w = region.width, h = region.height, n = w * h;
  if (rgba.length != n * 4) return null;
  final x = region.left, y = region.top, r = region.right, b = region.bottom;
  final bw = r - x, bh = b - y, area = bw * bh;
  final step = math.max(1, math.sqrt(area / 1600).floor());
  final bg = [
    for (var c = 0; c < 3; c++)
      _middle([
        for (var j = y; j < b; j += step)
          for (var i = x; i < r; i += step) rgba[(j * w + i) * 4 + c],
      ]),
  ];
  final distance = Uint8List(n), mask = Uint8List(n), queue = Int32List(n);
  var paper = 0;
  for (var p = 0; p < n; p++) {
    if (rgba[p * 4 + 3] != 255) return null;
    int delta = 0;
    for (var c = 0; c < 3; c++) {
      delta = math.max(delta, (rgba[4 * p + c] - bg[c]).abs());
    }
    distance[p] = delta;
    if (delta >= 62) mask[p] = 1;
    if (delta <= 15 && p % w >= x && p % w < r && p ~/ w >= y && p ~/ w < b) {
      paper++;
    }
  }
  final sizes = <int>[], samples = <int>[];
  // 0 paper, 1 unvisited, 2 letters, 3 protected drawing.
  for (var p = 0; p < n; p++) {
    if (mask[p] != 1) continue;
    var minX = w, minY = h, maxX = 0, maxY = 0, tail = 1;
    queue[0] = p;
    mask[p] = 3;
    for (var k = 0; k < tail; k++) {
      final q = queue[k], i = q % w, j = q ~/ w;
      minX = math.min(minX, i);
      maxX = math.max(maxX, i);
      minY = math.min(minY, j);
      maxY = math.max(maxY, j);
      for (var v = math.max(0, j - 1); v <= math.min(h - 1, j + 1); v++) {
        for (var u = math.max(0, i - 1); u <= math.min(w - 1, i + 1); u++) {
          final next = v * w + u;
          if (mask[next] != 1) continue;
          mask[next] = 3;
          queue[tail++] = next;
        }
      }
    }
    if (minX < x ||
        minY < y ||
        maxX >= r ||
        maxY >= b ||
        maxX - minX > bw * .84 ||
        (maxY - minY > bh * .88 && maxX - minX > bw * .42) ||
        tail > area * .36) {
      for (var k = 0; k < tail; k++) {
        final i = queue[k] % w - x, j = queue[k] ~/ w - y;
        if (i > bw * .22 && i < bw * .78 && j > bh * .28 && j < bh * .72) {
          return null;
        }
      }
      continue;
    }
    if (tail >= 3) sizes.add(maxY - minY + 1);
    if (sizes.length > math.max(100, area ~/ 60)) return null;
    for (var k = 0; k < tail; k++) {
      final q = queue[k];
      mask[q] = 2;
      if (distance[q] > 90 &&
          samples.length < 8192 &&
          k % math.max(1, tail ~/ 64) == 0) {
        samples.add(q);
      }
    }
  }
  if (samples.isEmpty || sizes.isEmpty) return null;
  final period = _repetition(rgba, mask, w, h);
  final flat = period == 0 && paper > area * .48;
  var filled = mask;
  for (var pass = 0; pass < (flat ? 3 : 1); pass++) {
    final next = Uint8List.fromList(filled);
    for (var j = y; j < b; j++) {
      for (var i = x; i < r; i++) {
        final p = j * w + i;
        if (filled[p] != 0 || distance[p] <= (pass == 0 ? 2 : 4)) continue;
        for (var v = math.max(0, j - 1); v <= math.min(h - 1, j + 1); v++) {
          for (var u = math.max(0, i - 1); u <= math.min(w - 1, i + 1); u++) {
            if (filled[v * w + u] == 2) next[p] = 2;
          }
        }
      }
    }
    filled = next;
  }
  final limits = Int32List(h * 2), patch = Uint8List(n * 4);
  var tail = 0;
  for (var j = y; j < b; j++) {
    var left = x, right = r;
    for (var i = x; i < r; i++) {
      final p = j * w + i;
      if (filled[p] == 3) {
        if (i < x + bw / 2) {
          left = i + 1;
        } else {
          right = math.min(right, i);
        }
      }
      if (filled[p] == 2) queue[tail++] = p;
    }
    limits[j * 2] = left;
    limits[j * 2 + 1] = right;
  }
  if (tail > area * .72) return null;
  if (!_reconstruct(
    rgba,
    patch,
    w,
    filled,
    queue,
    tail,
    period: period,
    fallback: flat ? bg : null,
  )) {
    return null;
  }
  samples.sort((a, b) => distance[b].compareTo(distance[a]));
  var ink = 255;
  for (var c = 0; c < 3; c++) {
    ink = (ink << 8) |
        _middle([
          for (final p in samples.take((samples.length + 2) ~/ 3))
            rgba[4 * p + c],
        ]);
  }
  return LetteringPatch._(patch, ink, _middle(sizes), limits);
}

bool _reconstruct(
  Uint8List rgba,
  Uint8List patch,
  int w,
  Uint8List filled,
  Int32List queue,
  int tail, {
  int period = 0,
  List<int>? fallback,
  bool singleSide = false,
}) {
  final n = filled.length;
  const dirs = [(1, 0), (0, 1), (1, 1), (-1, 1)];
  // Preserve screen dots in phase. Otherwise interpolate across the shortest
  // unbroken bridge, never through a protected contour.
  for (var k = 0; k < tail; k++) {
    final p = queue[k], i = p % w, out = p * 4;
    if (period > 0) {
      donor:
      for (var radius = period; radius <= 48; radius += period) {
        for (final (dx, dy) in dirs) {
          for (final d in [radius, -radius]) {
            final q = p + d * (dy * w + dx);
            if (q < 0 ||
                q >= n ||
                i + dx * d < 0 ||
                i + dx * d >= w ||
                filled[q] != 0) {
              continue;
            }
            patch.setRange(out, out + 4, rgba, q * 4);
            break donor;
          }
        }
      }
      if (patch[out + 3] != 0) continue;
    }
    double best = double.infinity;
    int a = 0, z = 0, l = 0, span = 0;
    for (final (dx, dy) in dirs) {
      final step = dy * w + dx;
      var u = 1, v = 1;
      while (u <= 48 &&
          i - dx * u >= 0 &&
          i - dx * u < w &&
          p - step * u >= 0 &&
          filled[p - step * u] == 2) {
        u++;
      }
      while (v <= 48 &&
          i + dx * v >= 0 &&
          i + dx * v < w &&
          p + step * v < n &&
          filled[p + step * v] == 2) {
        v++;
      }
      if (u > 48 ||
          v > 48 ||
          i - dx * u < 0 ||
          i - dx * u >= w ||
          i + dx * v < 0 ||
          i + dx * v >= w ||
          p - step * u < 0 ||
          p + step * v >= n ||
          filled[p - step * u] != 0 ||
          filled[p + step * v] != 0) {
        continue;
      }
      final score = (u + v) * (dx != 0 && dy != 0 ? 1.414 : 1.0);
      if (score < best) {
        best = score;
        a = (p - step * u) * 4;
        z = (p + step * v) * 4;
        l = u;
        span = u + v;
      }
    }
    if (span == 0 && singleSide) {
      // A projected edge can have paper on just one side.
      donor:
      for (var distance = 1; distance <= 24; distance++) {
        for (final (dx, dy) in dirs) {
          for (final t in [distance, -distance]) {
            final q = p + t * (dy * w + dx);
            if (q < 0 ||
                q >= n ||
                i + dx * t < 0 ||
                i + dx * t >= w ||
                filled[q] != 0) {
              continue;
            }
            a = z = 4 * q;
            span = 1;
            break donor;
          }
        }
      }
    }
    if (span == 0 && fallback == null) return false;
    for (var c = 0; c < 3; c++) {
      patch[out + c] = span == 0
          ? fallback![c]
          : ((rgba[a + c] * (span - l) + rgba[z + c] * l) / span).round();
    }
    patch[out + 3] = 255;
  }
  // Keep a narrow unchanged rim. Independent resampling of the base and
  // overlay at small zoom levels would otherwise reveal the old strokes.
  var start = 0;
  for (var pass = 0; pass < 6; pass++) {
    final end = tail;
    for (; start < end; start++) {
      final p = queue[start];
      for (final q in [p - 1, p + 1, p - w, p + w]) {
        if (q < 0 ||
            q >= n ||
            (q % w - p % w).abs() > 1 ||
            (singleSide && filled[q] == 3) ||
            patch[q * 4 + 3] != 0) {
          continue;
        }
        patch.setRange(4 * q, 4 * q + 4, rgba, 4 * q);
        queue[tail++] = q;
      }
    }
  }
  return true;
}
