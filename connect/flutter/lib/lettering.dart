import 'dart:math' as math;
import 'dart:typed_data';

part 'surface.dart';

/// Group approved rows of one edition for an accessible transcript. The first
/// row fixes the position of a group. Keep each original row for hit testing.
List<List<T>> letteringGroups<T extends Object>(
  Iterable<T> rows, {
  required int Function(T) pageOf,
  required String? Function(T) groupOf,
}) {
  final result = <List<T>>[];
  final groups = <(int, String), List<T>>{};
  for (final row in rows) {
    final key = groupOf(row);
    if (key == null || key.trim().isEmpty) {
      result.add([row]);
      continue;
    }
    final group = groups.putIfAbsent((pageOf(row), key), () {
      final list = <T>[];
      result.add(list);
      return list;
    });
    group.add(row);
  }
  return result;
}

/// Find a visible caption in displayed page coordinates, after removing the
/// viewport's scale and offset. Use only the current page and language.
/// A sign uses its projected edges. Overlaps favour the nearest centre.
T? nearestLettering<T extends Object>(
  Iterable<T> items, {
  required List<int> Function(T) boxOf,
  LetteringSurface? Function(T)? surfaceOf,
  required double x,
  required double y,
  required double width,
  required double height,
  double radius = 12,
}) {
  if (!x.isFinite ||
      !y.isFinite ||
      !width.isFinite ||
      !height.isFinite ||
      !radius.isFinite ||
      radius < 0 ||
      width <= 0 ||
      height <= 0 ||
      x < 0 ||
      y < 0 ||
      x > width ||
      y > height) {
    return null;
  }
  double squared(double a, double b) => a * a + b * b;
  T? winner;
  var best = radius * radius, tie = double.infinity;
  for (final item in items) {
    final b = boxOf(item);
    if (b.length != 4 ||
        b[0] < 0 ||
        b[1] < 0 ||
        b[2] <= 0 ||
        b[3] <= 0 ||
        b[0] + b[2] > 10000 ||
        b[1] + b[3] > 10000) {
      continue;
    }
    final hw = b[2] * width / 20000, hh = b[3] * height / 20000;
    final u = x - b[0] * width / 10000 - hw;
    final v = y - b[1] * height / 10000 - hh;
    var distance = squared(
      math.max(0, u.abs() - hw),
      math.max(0, v.abs() - hh),
    );
    final face = surfaceOf?.call(item);
    if (face != null) {
      bool outside = false;
      distance = double.infinity;
      for (var i = 0; i < 4; i++) {
        final (a, b) = face.quad[i];
        final (c, d) = face.quad[(i + 1) % 4];
        final px = x - a * width / 10000, py = y - b * height / 10000;
        final dx = (c - a) * width / 10000, dy = (d - b) * height / 10000;
        if (dx * py < dy * px) outside = true;
        final f = ((px * dx + py * dy) / squared(dx, dy)).clamp(0.0, 1.0);
        distance = math.min(distance, squared(px - f * dx, py - f * dy));
      }
      if (!outside) distance = 0;
    }
    final center = squared(u, v);
    if (distance < best || (distance == best && center < tie)) {
      best = distance;
      tie = center;
      winner = item;
    }
  }
  return winner;
}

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
  final int? lineHeight;

  /// Suggested upper bound in source pixels, independent of the fit floor.
  int get fontCeiling {
    final line = lineHeight ?? 0;
    final band = line <= 2.15 * letterHeight
        ? math.min(line.toDouble(), 1.7 * letterHeight)
        : 0.0;
    return math.max(letterHeight * 1.54, band * 1.34).ceil();
  }

  final Int32List limits;
  final LetteringPlane? plane;

  /// One projected plane per reviewed face, including unoccupied faces.
  final List<LetteringTile> tiles;
  const LetteringPatch._(
    this.rgba,
    this.inkArgb,
    this.letterHeight,
    this.limits, [
    this.plane,
    this.lineHeight,
    this.tiles = const [],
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

(int, int, int, int, int) _component(
  Uint8List mask,
  Int32List queue,
  int w,
  int h,
  int p,
  int label,
) {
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
        if (mask[next] != label) continue;
        mask[next] = 3;
        queue[tail++] = next;
      }
    }
  }
  return (minX, minY, maxX, maxY, tail);
}

// See splitFusedInk in the browser reader. Confirm a group of detached
// stems at the neighbouring letter size before undoing a weak ink bridge.
void _splitFusedInk(
  Uint8List mask,
  Uint8List distance,
  Int32List queue,
  Int32List pixels,
  LetteringRegion box,
  int size,
) {
  final w = box.width, h = box.height;
  final x = box.left, y = box.top, r = box.right, b = box.bottom;
  for (final p in pixels) {
    if (distance[p] >= 96) mask[p] = 4;
  }
  var strokes = 0, left = r, right = x, top = b, bottom = y;
  for (final p in pixels) {
    if (mask[p] != 4) continue;
    final (minX, minY, maxX, maxY, tail) = _component(mask, queue, w, h, p, 4);
    if (minX <= x || minY <= y || maxX >= r - 1 || maxY >= b - 1) continue;
    final height = maxY - minY + 1;
    if (height > size * 1.8 || maxX - minX > size * 5) continue;
    if (tail >= 4 && height >= size * .5) strokes++;
    left = math.min(left, minX);
    top = math.min(top, minY);
    right = math.max(right, maxX);
    bottom = math.max(bottom, maxY);
    for (var i = 0; i < tail; i++) {
      mask[queue[i]] = 5;
    }
  }
  final word =
      strokes >= 4 && right - left >= size * 2 && bottom - top <= size * 1.85;
  for (final p in pixels) {
    if (mask[p] == 5) mask[p] = word ? 2 : 3;
  }
  if (!word) return;
  for (var pass = 0; pass < 4; pass++) {
    for (final p in pixels) {
      if (mask[p] != 3 || distance[p] >= 96) continue;
      final i = p % w, j = p ~/ w;
      if (i <= x || j <= y || i >= r - 1 || j >= b - 1) continue;
      if (mask[p - 1] == 2 ||
          mask[p + 1] == 2 ||
          mask[p - w] == 2 ||
          mask[p + w] == 2 ||
          mask[p - w + 1] == 2 ||
          mask[p - w - 1] == 2 ||
          mask[p + w + 1] == 2 ||
          mask[p + w - 1] == 2) {
        mask[p] = 5;
      }
    }
    for (final p in pixels) {
      if (mask[p] == 5) mask[p] = 2;
    }
  }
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
  final fused = <Int32List>[];
  // 0 paper, 1 unvisited, 2 letters, 3 protected drawing.
  for (var p = 0; p < n; p++) {
    if (mask[p] != 1) continue;
    final (minX, minY, maxX, maxY, tail) = _component(mask, queue, w, h, p, 1);
    if (minX < x ||
        minY < y ||
        maxX >= r ||
        maxY >= b ||
        maxX - minX > bw * .84 ||
        (maxY - minY > bh * .88 && maxX - minX > bw * .42) ||
        tail > area * .36) {
      if (paper > area * .48 &&
          tail >= 24 &&
          maxX - minX >= 14 &&
          fused.length < 32) {
        var entering = 0;
        for (var k = 0; k < tail; k++) {
          final i = queue[k] % w, j = queue[k] ~/ w;
          if (i > x && i < r - 1 && j > y && j < b - 1) entering++;
        }
        if (entering >= 24) fused.add(queue.sublist(0, tail));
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
  if (fused.isNotEmpty && sizes.length >= 3) {
    final size = _middle(sizes);
    for (final pixels in fused) {
      _splitFusedInk(mask, distance, queue, pixels, region, size);
    }
  }
  for (var j = (bh * .28).floor() + 1; j < bh * .72; j++) {
    for (var i = (bw * .22).floor() + 1; i < bw * .78; i++) {
      if (mask[(j + y) * w + i + x] == 3) return null;
    }
  }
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
  final runs = <int>[];
  int run = 0;
  var tail = 0;
  for (var j = y; j < b; j++) {
    bool inked = false;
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
      if (mask[p] == 2) inked = true;
    }
    if (inked) {
      run++;
    } else {
      if (run >= 3) runs.add(run);
      run = 0;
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
    paper: flat ? _paperField(region, rgba, patch, filled, distance, bg) : null,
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
  if (run >= 3) runs.add(run);
  return LetteringPatch._(patch, ink, _middle(sizes), limits, null,
      runs.isEmpty ? null : _middle(runs));
}

// Low-variation paper only. Estimate colour from clean samples in a coarse
// grid and interpolate across each stroke. The immediate neighbours of a
// compressed letter can carry a visible halo several pixels wide.
void Function(int, int) _paperField(
  LetteringRegion box,
  Uint8List rgba,
  Uint8List patch,
  Uint8List mask,
  Uint8List distance,
  List<int> bg,
) {
  const cell = 14;
  final cols = (box.right - box.left + cell - 1) ~/ cell;
  final rows = (box.bottom - box.top + cell - 1) ~/ cell;
  final grid = Uint32List(cols * rows * 4);
  for (var j = box.top; j < box.bottom; j++) {
    for (var i = box.left; i < box.right; i++) {
      final p = j * box.width + i;
      if (mask[p] != 0 || distance[p] > 15) continue;
      final k = 4 * ((j - box.top) ~/ cell * cols + (i - box.left) ~/ cell);
      final weight = distance[p] < 6 ? 2 : 1;
      for (var c = 0; c < 3; c++) {
        grid[k + c] += rgba[4 * p + c] * weight;
      }
      grid[k + 3] += weight;
    }
  }
  final field = Float64List(cols * rows * 3);
  final total = Uint32List(4);
  for (var k = 0; k < cols * rows; k++) {
    total.fillRange(0, 4, 0);
    for (var v = -1; v <= 1; v++) {
      for (var u = -1; u <= 1; u++) {
        final a = k + v * cols + u;
        if (k % cols + u < 0 ||
            k % cols + u >= cols ||
            a < 0 ||
            a >= rows * cols) {
          continue;
        }
        final weight = v == 0 && u == 0 ? 5 : 1;
        for (var c = 0; c < 4; c++) {
          total[c] += grid[4 * a + c] * weight;
        }
      }
    }
    for (var c = 0; c < 3; c++) {
      field[3 * k + c] = total[3] == 0 ? bg[c].toDouble() : total[c] / total[3];
    }
  }
  return (p, rim) {
    final col = p % box.width, row = p ~/ box.width;
    if (rim > 0 &&
        (distance[p] > 32 ||
            col < box.left ||
            col >= box.right ||
            row < box.top ||
            row >= box.bottom)) {
      patch.setRange(4 * p, 4 * p + 4, rgba, 4 * p);
      return;
    }
    final x = ((p % box.width - box.left + .5) / cell - .5).clamp(
      0.0,
      cols - 1.0,
    );
    final y = ((p ~/ box.width - box.top + .5) / cell - .5).clamp(
      0.0,
      rows - 1.0,
    );
    final l = x.floor(), t = y.floor();
    final a = (t * cols + l) * 3, b = l == cols - 1 ? a : a + 3;
    final dy = t == rows - 1 ? 0 : cols * 3;
    final fu = x - l, fv = y - t;
    for (var c = 0; c < 3; c++) {
      final upper = field[a + c] * (1 - fu) + field[b + c] * fu;
      final lower = field[a + dy + c] * (1 - fu) + field[b + dy + c] * fu;
      final value = upper * (1 - fv) + lower * fv;
      final amount = rim > 1 ? (rim - 1) / 4 : 0.0;
      patch[4 * p + c] = (value + amount * (rgba[4 * p + c] - value)).round();
    }
    patch[4 * p + 3] = 255;
  };
}

bool _reconstruct(
  Uint8List rgba,
  Uint8List patch,
  int w,
  Uint8List filled,
  Int32List queue,
  int tail, {
  int period = 0,
  void Function(int, int)? paper,
  bool singleSide = false,
}) {
  final n = filled.length;
  const dirs = [(1, 0), (0, 1), (1, 1), (-1, 1)];
  // Preserve screen dots in phase. Otherwise interpolate across the shortest
  // unbroken bridge, never through a protected contour.
  for (var k = 0; k < tail; k++) {
    final p = queue[k], i = p % w, out = p * 4;
    if (paper != null) {
      paper(p, 0);
      continue;
    }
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
    if (span == 0) return false;
    for (var c = 0; c < 3; c++) {
      patch[out + c] =
          ((rgba[a + c] * (span - l) + rgba[z + c] * l) / span).round();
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
            filled[q] == 3 ||
            patch[q * 4 + 3] != 0) {
          continue;
        }
        if (paper != null && pass < 4) {
          paper(q, pass + 1);
        } else {
          patch.setRange(4 * q, 4 * q + 4, rgba, 4 * q);
        }
        queue[tail++] = q;
      }
    }
  }
  return true;
}
