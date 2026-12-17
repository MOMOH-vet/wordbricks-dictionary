part of 'lettering.dart';

/// Reviewed clockwise face and optional foreground polygon in page units.
class LetteringSurface {
  final List<(int, int)> quad, protect;
  final bool light, stacked, engraved;
  final double fringe;
  final int? inkLimit;
  final String? grain;
  final List<int>? curve;
  const LetteringSurface._(
    this.quad,
    this.light,
    this.stacked,
    this.engraved,
    this.fringe,
    this.inkLimit,
    this.grain,
    this.curve,
    this.protect,
  );

  static LetteringSurface? fromMap(Object? raw) {
    if (raw is! Map) return null;
    final points = raw['quad'];
    final polarity = raw.containsKey('polarity') ? raw['polarity'] : 'dark';
    final fringe = raw.containsKey('fringe') ? raw['fringe'] : 0;
    final limit = raw['inkLimit'];
    final grain = raw['grain'];
    List<int>? curve;
    if (raw.containsKey('curve')) {
      final samples = raw['curve'];
      if (raw.containsKey('flow') ||
          samples is! List ||
          samples.length < 3 ||
          samples.length > 17 ||
          samples.any((v) => v is! int || v < 0 || v > 60) ||
          !samples.contains(0) ||
          samples.every((v) => v == 0)) {
        return null;
      }
      curve = List<int>.unmodifiable(samples);
    }
    if (points is! List ||
        points.length != 4 ||
        (polarity != 'dark' && polarity != 'light') ||
        (raw.containsKey('flow') && raw['flow'] != 'stacked') ||
        (raw.containsKey('finish') && raw['finish'] != 'engraved') ||
        (raw.containsKey('grain') &&
            grain != 'horizontal' &&
            grain != 'vertical') ||
        fringe is! num ||
        !fringe.isFinite ||
        fringe < 0 ||
        fringe > .2 ||
        (raw.containsKey('inkLimit') &&
            (limit is! int || limit < 0 || limit > 255))) {
      return null;
    }
    final quad = _polygon(points);
    final protection = raw.containsKey('protect')
        ? _polygon(raw['protect'])
        : const <(int, int)>[];
    if (quad == null || protection == null || !_convex(quad)) return null;
    return LetteringSurface._(
      List.unmodifiable(quad),
      polarity == 'light',
      raw['flow'] == 'stacked',
      raw['finish'] == 'engraved',
      fringe.toDouble(),
      limit as int?,
      grain as String?,
      curve,
      List.unmodifiable(protection),
    );
  }

  List<int> get box {
    final xs = quad.map((e) => e.$1), ys = quad.map((e) => e.$2);
    final x = xs.reduce(math.min), y = ys.reduce(math.min);
    return [x, y, xs.reduce(math.max) - x, ys.reduce(math.max) - y];
  }
}

/// Non-overlapping interior faces in reading order. The outer box is a hit
/// target. Its pixels can never be used as a single rectangular erase mask.
class LetteringTiles {
  final List<LetteringSurface> surfaces;
  const LetteringTiles._(this.surfaces);

  static LetteringTiles? fromMaps(Object? raw, List<int> box) {
    if (raw is! List ||
        raw.length < 2 ||
        raw.length > 24 ||
        box.length != 4 ||
        box.any((n) => n < 0 || n > 10000) ||
        box[0] + box[2] > 10000 ||
        box[1] + box[3] > 10000) {
      return null;
    }
    const fields = {'quad', 'polarity', 'inkLimit', 'fringe', 'finish'};
    final surfaces = <LetteringSurface>[];
    final bounds = <List<int>>[];
    for (final tile in raw) {
      if (tile is! Map ||
          !tile.containsKey('polarity') ||
          tile.keys.any((key) => !fields.contains(key))) {
        return null;
      }
      final surface = LetteringSurface.fromMap(tile);
      if (surface == null) return null;
      final face = surface.box;
      final [x, y, w, h] = face;
      if (x < box[0] ||
          y < box[1] ||
          w < 10 ||
          h < 10 ||
          x + w > box[0] + box[2] ||
          y + h > box[1] + box[3] ||
          bounds.any(
            (b) =>
                x < b[0] + b[2] &&
                x + w > b[0] &&
                y < b[1] + b[3] &&
                y + h > b[1],
          )) {
        return null;
      }
      for (var i = 0; i < 4; i++) {
        if (_edge(surface.quad[i], surface.quad[(i + 1) % 4]) < 10) return null;
      }
      surfaces.add(surface);
      bounds.add(face);
    }
    return LetteringTiles._(List.unmodifiable(surfaces));
  }
}

/// Supply trimmed grapheme clusters (Flutter String.characters). Preserve
/// combining marks and glue a modifier apostrophe to the previous letter.
List<String>? splitTileText(Iterable<String> graphemes, int count) {
  if (count < 2 || count > 24) return null;
  final letter = RegExp(r'^[\p{L}\p{N}][\p{L}\p{M}\p{N}]*$', unicode: true);
  const marks = {"'", '‘', '’', 'ʻ', 'ʼ'};
  final letters = <String>[];
  var length = 0;
  for (final cluster in graphemes) {
    length += cluster.length;
    if (length > 128) return null;
    if (marks.contains(cluster)) {
      if (letters.isEmpty || marks.any(letters.last.endsWith)) return null;
      letters.last += cluster;
    } else if (letter.hasMatch(cluster) && letters.length < count * 2) {
      letters.add(cluster);
    } else {
      return null;
    }
  }
  if (letters.isEmpty) return null;
  final chunks = List.filled(count, '');
  var offset = 0;
  for (var i = math.max(0, (count - letters.length + 1) ~/ 2);
      offset < letters.length;
      i++) {
    final n = letters.length - offset > count - i ? 2 : 1;
    chunks[i] = letters.getRange(offset, offset + n).join();
    offset += n;
  }
  return chunks;
}

typedef LetteringTile = ({
  LetteringRegion region,
  LetteringPlane plane,
  int inkArgb,
});

/// Restore a group in one crop. Reject all faces if a single one is unsafe.
/// The result stays transparent in gaps. Draw it only after fitting every
/// occupied face at the same size with the application's font.
LetteringPatch? restoreTiles(
  LetteringTiles tiles,
  LetteringRegion region,
  Uint8List rgba,
  int pageWidth,
  int pageHeight,
) {
  final stride = region.width * 4;
  if (rgba.length != region.height * stride ||
      pageWidth < 1 ||
      pageHeight < 1 ||
      pageWidth > 65536 ||
      pageHeight > 65536) {
    return null;
  }
  final restored = Uint8List(rgba.length);
  final result = <LetteringTile>[];
  var left = pageWidth, top = pageHeight, right = 0, bottom = 0;
  var firstHeight = 0;
  for (final surface in tiles.surfaces) {
    final [x, y, w, h] = surface.box;
    final a = (x * pageWidth / 10000).round();
    final b = (y * pageHeight / 10000).round();
    final r = ((x + w) * pageWidth / 10000).round();
    final d = ((y + h) * pageHeight / 10000).round();
    final width = r - a, height = d - b;
    left = math.min(left, a);
    top = math.min(top, b);
    right = math.max(right, r);
    bottom = math.max(bottom, d);
    if (width < 4 ||
        height < 4 ||
        a < region.x ||
        b < region.y ||
        r > region.x + region.width ||
        d > region.y + region.height ||
        (right - left) * (bottom - top) > 262144) {
      return null;
    }
    final child = LetteringRegion._(a, b, width, height, 0, 0, width, height);
    final start = (b - region.y) * stride + (a - region.x) * 4;
    final row = width * 4;
    final part = Uint8List(row * height);
    for (var i = 0; i < height; i++) {
      part.setRange(i * row, (i + 1) * row, rgba, start + i * stride);
    }
    final patch = restoreSign(surface, child, part, pageWidth, pageHeight);
    if (patch == null || patch.plane == null) return null;
    if (result.isEmpty) firstHeight = patch.letterHeight;
    result.add((region: child, plane: patch.plane!, inkArgb: patch.inkArgb));
    for (var i = 0; i < height; i++) {
      final dest = start + i * stride;
      restored.setRange(dest, dest + row, patch.rgba, i * row);
    }
  }
  return LetteringPatch._(
    restored,
    result.first.inkArgb,
    firstHeight,
    Int32List(0),
    null,
    null,
    List.unmodifiable(result),
  );
}

List<(int, int)>? _polygon(Object? raw) {
  if (raw is! List || raw.length < 3 || raw.length > 24) return null;
  final polygon = <(int, int)>[];
  for (final p in raw) {
    if (p is! List ||
        p.length != 2 ||
        p.any((v) => v is! int || v < 0 || v > 10000)) {
      return null;
    }
    polygon.add((p[0] as int, p[1] as int));
  }
  int area = 0;
  for (var i = 0; i < polygon.length; i++) {
    final (x, y) = polygon[i];
    final (a, b) = polygon[(i + 1) % polygon.length];
    area += x * b - a * y;
  }
  return area == 0 ? null : polygon;
}

bool _inside(List<(int, int)> polygon, double x, double y) {
  bool inside = false;
  for (var i = 0; i < polygon.length; i++) {
    final (a, b) = polygon[i];
    final (u, v) = polygon[(i + 1) % polygon.length];
    if ((b > y) != (v > y) && x < (u - a) * (y - b) / (v - b) + a) {
      inside = !inside;
    }
  }
  return inside;
}

bool _convex(List<(int, int)> points) {
  for (var i = 0; i < 4; i++) {
    final (x, y) = points[i];
    final (u, v) = points[(i + 1) % 4];
    final (a, b) = points[(i + 2) % 4];
    if ((u - x) * (b - v) - (v - y) * (a - u) <= 0) return false;
  }
  return true;
}

// Shape-preserving cubic slopes keep the band inside the selected face.
// Match the browser sampling map even at a reversal of direction.
class _Curve {
  final List<int> samples;
  final List<double> tangent;
  final double span;

  _Curve(this.samples)
      : span = (100 - samples.reduce(math.max)) / 100,
        tangent = List.filled(samples.length, 0.0) {
    final end = samples.length - 1;
    final slopes = List.generate(end, (i) => samples[i + 1] - samples[i]);
    double edge(int a, int b) =>
        a == 0 ? 0 : a * ((3 - b / a) / 2).clamp(0.0, 3.0);
    tangent[0] = edge(slopes[0], slopes[1]);
    tangent[end] = edge(slopes[end - 1], slopes[end - 2]);
    for (int i = 1; i < end; i++) {
      final a = slopes[i - 1], b = slopes[i];
      if (a * b > 0) tangent[i] = 2 * a * b / (a + b);
    }
  }
  double offset(double u) {
    final end = samples.length - 1;
    final x = u * end, i = math.min(end - 1, x.floor()), t = x - i, r = 1 - t;
    return ((1 + 2 * t) * r * r * samples[i] +
            (1 + 2 * r) * t * t * samples[i + 1] +
            t * r * (r * tangent[i] - t * tangent[i + 1])) /
        100;
  }

  List<(double, double, double)> strip(int width, int height) {
    final steps = math.max(64, (samples.length - 1) * 8);
    final limit = width / steps * .45;
    final shifts = Float64List(steps + 1);
    for (int i = 1; i < steps; i++) {
      final slope = (offset((i + 1) / steps) - offset((i - 1) / steps)) *
          height *
          steps /
          (2 * width * span);
      final shift = height * .5 * slope / (1 + slope * slope),
          tail = (steps - i) * limit;
      shifts[i] = shift
          .clamp(shifts[i - 1] - limit, shifts[i - 1] + limit)
          .clamp(-tail, tail);
    }
    return List.unmodifiable([
      for (int i = 0; i <= steps; i++)
        (width * i / steps, height * offset(i / steps) / span, shifts[i]),
    ]);
  }
}

/// Translate to the crop origin and paint the restored bitmap first. Apply
/// [transform] to the canvas, then draw the [width] × [height] glyph layer
/// either as a rectangle or along the top edge described by [bend].
class LetteringPlane {
  final int width, height;
  final Float64List transform;

  /// For each (x,y,lean), map texture coordinates (x-lean,0) and
  /// (x+lean,height) to (x,y) and (x,y+height). Empty on a flat sign.
  final List<(double, double, double)> bend;
  final bool stacked;

  /// Estimated source softness in face pixels. Leave small glyphs sharp.
  final double softness;

  /// Optional estimate before cleanup. Hosts may supply their own type style.
  final int? capHeight;
  final bool bold;

  /// Subtract this polygon in crop pixels before applying [transform].
  final List<(int, int)> protect;
  const LetteringPlane._(
    this.width,
    this.height,
    this.transform,
    this.bend,
    this.stacked,
    this.softness,
    this.capHeight,
    this.bold,
    this.protect,
  );
}

double _edge((int, int) a, (int, int) b) {
  final dx = a.$1 - b.$1, dy = a.$2 - b.$2;
  return math.sqrt(dx * dx + dy * dy);
}

// Estimate the original cap height and weight before any mask dilation.
({int cap, bool bold})? _inkMetrics(List<int> points, Uint8List mask, int w,
    Float32List v, int width, int height, int core) {
  if (height < 16 || width < height || core < 96) return null;
  final rows = Uint32List(height), runs = Uint32List(w + 1);
  int count = 0, edges = 0;
  for (final p in points) {
    if (mask[p] != 2) continue;
    final x = p % w;
    rows[math.min(height - 1, (v[p] * height).floor())]++;
    if (x == 0 || mask[p - 1] != 2) {
      int q = p + 1;
      while (q < p + w - x && mask[q] == 2) {
        q++;
      }
      runs[q - p]++;
      count++;
      edges += 2;
    }
    if (p < w || mask[p - w] != 2) edges++;
    if (p + w >= mask.length || mask[p + w] != 2) edges++;
  }
  int first = 0, last = height - 1, n = 0;
  while (first < last && (n += rows[first]) <= core * .01) {
    first++;
  }
  n = 0;
  while (last > first && (n += rows[last]) <= core * .01) {
    last--;
  }
  final cap = last - first + 1;
  if (cap < 12 || count < cap * 2 || cap < height * .25) return null;
  int stroke = 0;
  n = 0;
  while (stroke < w && (n += runs[stroke]) < count * .45) {
    stroke++;
  }
  final ratio = 2 * core / (edges * cap), stem = stroke / cap;
  return (
    cap: cap,
    bold: ratio >= .15 && stem >= .17 || ratio >= .12 && stem >= .22
  );
}

/// Restore only the ink inside a reviewed sign. The same homography is used
/// for sample selection and text projection. Coordinates refer to the page
/// from which [region] was cropped, not the viewer's current zoom.
LetteringPatch? restoreSign(
  LetteringSurface surface,
  LetteringRegion region,
  Uint8List rgba,
  int pageWidth,
  int pageHeight,
) {
  final w = region.width, h = region.height, n = w * h;
  if (rgba.length != 4 * n ||
      pageWidth < 1 ||
      pageHeight < 1 ||
      pageWidth > 65536 ||
      pageHeight > 65536) {
    return null;
  }
  List<(int, int)> local(List<(int, int)> polygon) => [
        for (final (x, y) in polygon)
          (
            (x * pageWidth / 10000).round() - region.x,
            (y * pageHeight / 10000).round() - region.y,
          ),
      ];
  final quad = local(surface.quad), protect = local(surface.protect);
  if (!_convex(quad) ||
      quad.any((p) => p.$1 < 0 || p.$2 < 0 || p.$1 > w || p.$2 > h)) {
    return null;
  }
  final [a, b, c, d] = quad;
  final top = _edge(a, b),
      bottom = _edge(d, c),
      left = _edge(a, d),
      right = _edge(b, c);
  final width = ((top + bottom) / 2).round(),
      faceHeight = ((left + right) / 2).round();
  final band = surface.curve == null ? null : _Curve(surface.curve!);
  final span = band?.span ?? 1.0;
  final height = (faceHeight * span).round();
  if (width < 8 ||
      height < 6 ||
      width * height > 262144 ||
      math.max(width, faceHeight) > 4096 ||
      math.min(top, bottom) < width * .45 ||
      math.min(left, right) < faceHeight * .45) {
    return null;
  }
  final dx = b.$1 - c.$1, dy = b.$2 - c.$2, ex = d.$1 - c.$1, ey = d.$2 - c.$2;
  final sx = a.$1 - b.$1 + c.$1 - d.$1, sy = a.$2 - b.$2 + c.$2 - d.$2;
  final det = dx * ey - ex * dy;
  if (det == 0) return null;
  final g = (sx * ey - ex * sy) / det, k = (dx * sy - sx * dy) / det;
  final m00 = b.$1 - a.$1 + g * b.$1,
      m01 = d.$1 - a.$1 + k * d.$1,
      m02 = a.$1.toDouble();
  final m10 = b.$2 - a.$2 + g * b.$2,
      m11 = d.$2 - a.$2 + k * d.$2,
      m12 = a.$2.toDouble();
  final matrix = Float64List.fromList([
    m00 / width,
    m10 / width,
    0,
    g / width,
    m01 * span / height,
    m11 * span / height,
    0,
    k * span / height,
    0,
    0,
    1,
    0,
    m02,
    m12,
    0,
    1,
  ]);
  final sign = surface.light ? -1 : 1;
  final count = (width / math.max(12, height)).round().clamp(1, 32);
  final bands = List.generate(count * 2, (_) => <double>[]);
  final u = Float32List(n),
      v = Float32List(n),
      tone = Float32List(n),
      delta = Float32List(n);
  final points = <int>[];
  var excluded = 0;
  var mask = Uint8List(n)..fillRange(0, n, 3);
  for (var p = 0; p < n; p++) {
    final x = p % w + .5, y = p ~/ w + .5;
    final den = (m10 * k - m11 * g) * x +
        (m01 * g - m00 * k) * y +
        m00 * m11 -
        m01 * m10;
    final s =
        ((m11 - m12 * k) * x + (m02 * k - m01) * y + m01 * m12 - m02 * m11) /
            den;
    final rawT =
        ((m12 * g - m10) * x + (m00 - m02 * g) * y + m02 * m10 - m00 * m12) /
            den;
    if (!(s >= 0 && rawT >= 0 && s < 1 && rawT < 1)) continue;
    final t = band == null ? rawT : (rawT - band.offset(s)) / span;
    if (band != null && (t < 0 || t >= 1)) continue;
    if (protect.isNotEmpty && _inside(protect, x, y)) {
      excluded++;
      continue;
    }
    if (points.length >= 262144 || rgba[p * 4 + 3] != 255) return null;
    u[p] = s;
    v[p] = t;
    tone[p] = sign * (rgba[4 * p] + 2 * rgba[4 * p + 1] + rgba[4 * p + 2]) / 4;
    bands[(s * count).floor() * 2 + (t < .5 ? 0 : 1)].add(tone[p]);
    mask[p] = 0;
    points.add(p);
  }
  if (excluded > points.length * .6) return null;
  if (excluded != 0) {
    for (int i = 0; i < bands.length; i++) {
      if (bands[i].length < 6) bands[i] = bands[i ^ 1];
    }
  }
  if (points.length < 48 || bands.any((row) => row.length < 6)) return null;
  double quantile(List<double> row, double q) =>
      row[((row.length - 1) * q).floor()];
  final levels = [for (final row in bands) quantile(row..sort(), .72)];
  final residual = <double>[];
  for (final p in points) {
    final x = (u[p] * count - .5).clamp(0.0, count - 1.0);
    final i = x.floor(), j = math.min(i + 1, count - 1);
    final y = (v[p] * 2 - .5).clamp(0.0, 1.0);
    final l = levels[2 * i] * (1 - y) + levels[2 * i + 1] * y;
    final r = levels[2 * j] * (1 - y) + levels[2 * j + 1] * y;
    delta[p] = l * (1 - x + i) + r * (x - i) - tone[p];
    residual.add(delta[p]);
  }
  residual.sort();
  final peak = quantile(residual, .975),
      noise = math.max(1.0, -quantile(residual, .06));
  if (peak < 6 || peak < noise * 2.6) return null;
  final strong = math.max(peak * .43, noise * 1.9);
  final smooth = peak >= 55 && noise <= 2 && surface.inkLimit == null;
  final weak = smooth
      ? math.max(1.0, noise * 1.25)
      : math.max(1.5, math.max(peak * .105, noise * .88));
  final inks = <int>[];
  var core = 0, edge = 0;
  for (final p in points) {
    if (surface.inkLimit != null && tone[p] > sign * surface.inkLimit!) {
      delta[p] = 0;
      continue;
    }
    if (delta[p] >= strong) {
      mask[p] = 2;
      core++;
      if (math.min(
            math.min(u[p], 1 - u[p]) * width,
            math.min(v[p], 1 - v[p]) * height,
          ) <
          .9) {
        edge++;
      }
    }
    if (delta[p] >= peak) inks.add(p);
  }
  if (inks.isEmpty ||
      core < 4 ||
      core < points.length * .018 ||
      core > points.length * .52 ||
      edge > math.max(2, core * .02)) {
    return null;
  }
  final short = math.min(width, height);
  var softness = 0.0;
  if (short >= 12) {
    final slopes = <double>[];
    for (final p in points) {
      if (mask[p] != 2) continue;
      var slope = 0.0;
      for (final q in [p - 1, p + 1, p - w, p + w]) {
        if (q < 0 || q >= n || mask[q] != 0 || (q % w - p % w).abs() > 1) {
          continue;
        }
        slope = math.max(slope, delta[p] - delta[q]);
      }
      if (slope > 0) slopes.add(slope / peak);
    }
    if (slopes.length >= 12) {
      final edge = .39 / quantile(slopes..sort(), .83);
      if (edge >= .58) {
        softness = math.min(
          1.4,
          math.min(math.sqrt(edge * edge - .13), short * .047),
        );
      }
    }
  }
  final metrics = surface.stacked
      ? null
      : _inkMetrics(points, mask, w, v, width, height, core);
  final extra = (short * surface.fringe).round().clamp(1, 16);
  final rounds = extra + (short / 9).round().clamp(1, 4) - 1;
  for (var round = 0; round < rounds; round++) {
    final next = Uint8List.fromList(mask);
    for (final p in points) {
      if (mask[p] != 0 || (delta[p] < weak && round >= extra)) continue;
      final x = p % w, y = p ~/ w;
      for (var j = math.max(0, y - 1); j <= math.min(h - 1, y + 1); j++) {
        for (var i = math.max(0, x - 1); i <= math.min(w - 1, x + 1); i++) {
          if (mask[j * w + i] == 2) next[p] = 2;
        }
      }
    }
    mask = next;
  }
  final queue = Int32List(n), patch = Uint8List(n * 4);
  int tail = 0;
  for (final p in points) {
    if (mask[p] == 2) queue[tail++] = p;
  }
  if (surface.fringe > 0 || surface.grain != null) {
    if (surface.fringe > 0 && surface.engraved) {
      _cleanRelief(
        points, w, mask, queue, tail, tone, peak, surface.fringe, extra,
      );
    } else if (surface.fringe > 0 && extra <= 3 && surface.inkLimit == null) {
      _cleanHalo(points, w, mask, queue, tail, delta, peak, noise);
    }
    final profile = switch (surface.grain) {
      'vertical' => _grainProfile(rgba, mask, points, u, width),
      'horizontal' => _grainProfile(rgba, mask, points, v, height),
      _ => null,
    };
    if (!_fillShadow(rgba, patch, w, h, mask, points, profile)) return null;
  } else if (!_reconstruct(
    rgba,
    patch,
    w,
    mask,
    queue,
    tail,
    singleSide: true,
  )) {
    return null;
  }
  var ink = 255;
  for (var c = 0; c < 3; c++) {
    ink = (ink << 8) | _middle([for (final p in inks) rgba[4 * p + c]]);
  }
  return LetteringPatch._(
    patch,
    ink,
    (height * .68).round(),
    Int32List(0),
    LetteringPlane._(
      width,
      height,
      matrix,
      band?.strip(width, height) ?? const [],
      surface.stacked,
      softness,
      metrics?.cap,
      metrics?.bold ?? false,
      protect,
    ),
  );
}

// An engraved line has both a highlight and a shadow. Extend only into
// connected deviations from the median tone of the remaining material.
void _cleanRelief(
  List<int> points,
  int w,
  Uint8List mask,
  Int32List queue,
  int tail,
  Float32List tone,
  double peak,
  double fringe,
  int extra,
) {
  final limit = points.length - math.max(12, (points.length * .07).ceil());
  if (tail >= limit) return;
  final values = Float32List(points.length - tail);
  var i = 0;
  for (final p in points) {
    if (mask[p] == 0) values[i++] = tone[p];
  }
  final middle = (values.length - 1) ~/ 2;
  final mid = (values..sort())[middle];
  for (var k = 0; k < values.length; k++) {
    values[k] = (values[k] - mid).abs();
  }
  final spread = (values..sort())[middle];
  if (spread > 13) return;
  final threshold = math.max(6.0, math.max(spread * 1.65, peak * (.4 - fringe)));
  final start = tail, rings = math.min(6, (extra * 1.5).round());
  var head = 0;
  for (var pass = 0; pass < rings && head < tail; pass++) {
    final end = tail;
    while (head < end) {
      final p = queue[head++], x = p % w;
      for (var dy = -w; dy <= w; dy += w) {
        for (var dx = -1; dx <= 1; dx++) {
          final q = p + dy + dx;
          if (x + dx < 0 || x + dx >= w || q < 0 || q >= mask.length ||
              mask[q] != 0 || (tone[q] - mid).abs() < threshold) {
            continue;
          }
          if (tail + 1 >= limit) {
            while (tail > start) {
              mask[queue[--tail]] = 0;
            }
            return;
          }
          mask[q] = 2;
          queue[tail++] = q;
        }
      }
    }
  }
}

// Match the web mask. Treat small opposite-polarity deviations as ringing
// only if they are substantially more common next to the original ink.
void _cleanHalo(
  List<int> points,
  int w,
  Uint8List mask,
  Int32List queue,
  int tail,
  Float32List delta,
  double peak,
  double noise,
) {
  if (peak < 55 || noise > math.min(10, peak * .1)) return;
  final limit = math.min(32.0, peak * .22), floor = math.max(3.0, noise * .4);
  var near = 0, ring = 0, far = 0, rough = 0;
  final n = mask.length;
  for (final p in points) {
    if (mask[p] != 0) continue;
    final inverse = delta[p] < -floor && delta[p] >= -limit;
    final x = p % w;
    if ((x > 0 && mask[p - 1] == 2) ||
        (x < w - 1 && mask[p + 1] == 2) ||
        (p + w < n && mask[p + w] == 2) ||
        (p >= w && mask[p - w] == 2)) {
      near++;
      if (inverse) ring++;
    } else {
      far++;
      if (inverse) rough++;
    }
  }
  if (far < 24 ||
      ring < math.max(6, near * .06) ||
      ring * far <= 1.5 * rough * near) {
    return;
  }
  final max = points.length - math.max(12, (points.length * .07).ceil()),
      seed = tail;
  var head = 0;
  for (var pass = 0; pass < 2; pass++) {
    final end = tail;
    while (head < end) {
      final p = queue[head++], x = p % w;
      for (var dy = -w; dy <= w; dy += w) {
        for (var dx = -1; dx <= 1; dx++) {
          final q = p + dy + dx;
          if (q < 0 ||
              q >= n ||
              x + dx < 0 ||
              x + dx >= w ||
              mask[q] != 0 ||
              delta[q] < -limit ||
              delta[q].abs() < floor) {
            continue;
          }
          if (tail + 1 >= max) {
            while (tail > seed) {
              mask[queue[--tail]] = 0;
            }
            return;
          }
          mask[q] = 2;
          queue[tail++] = q;
        }
      }
    }
  }
}

// Estimate fine ridges across the grain in the rectified coordinate system.
// Restore the smoother residual first, then return the profile to the mask.
double Function(int, int) _grainProfile(
  Uint8List rgba,
  Uint8List mask,
  List<int> points,
  Float32List axis,
  int length,
) {
  final sample = Float32List(length * 4);
  for (final p in points) {
    if (mask[p] != 0) continue;
    final x = (axis[p] * length - .5).clamp(0.0, length - 1.0);
    final k = x.floor();
    for (var i = k; i <= math.min(k + 1, length - 1); i++) {
      final weight = 1 - (x - i).abs();
      for (var c = 0; c < 3; c++) {
        sample[4 * i + c] += weight * rgba[4 * p + c];
      }
      sample[4 * i + 3] += weight;
    }
  }
  for (var i = 0; i < length; i++) {
    final support = sample[4 * i + 3];
    if (support == 0) continue;
    for (var c = 0; c < 3; c++) {
      sample[4 * i + c] /= support;
    }
  }
  final profile = Float32List(length * 3);
  final radius = (length / 24).round().clamp(3, 9);
  for (var i = 0; i < length; i++) {
    final support = sample[4 * i + 3];
    if (support == 0) continue;
    for (var c = 0; c < 3; c++) {
      var total = 0.0, count = 0;
      for (var j = math.max(0, i - radius);
          j <= math.min(length - 1, i + radius);
          j++) {
        if (sample[4 * j + 3] == 0) continue;
        total += sample[4 * j + c];
        count++;
      }
      final detail = (sample[4 * i + c] - total / count).clamp(-45.0, 45.0);
      profile[3 * i + c] = detail * math.min(1.0, support / 4);
    }
  }
  return (p, c) {
    final x = (axis[p] * length - .5).clamp(0.0, length - 1.0);
    final i = x.floor(), j = math.min(length - 1, i + 1);
    return profile[i * 3 + c] * (i + 1 - x) + profile[j * 3 + c] * (x - i);
  };
}

// Outlined letters and their shadows can join into a single large stroke.
// Propagate nearby clean colours down a pyramid, smoothing missing samples.
bool _fillShadow(
  Uint8List rgba,
  Uint8List patch,
  int w,
  int h,
  Uint8List mask,
  List<int> points,
  double Function(int, int)? profile,
) {
  var values = Float32List(w * h * 4);
  var clean = 0;
  for (final p in points) {
    if (mask[p] == 2) continue;
    clean++;
    for (int c = 0; c < 3; c++) {
      values[p * 4 + c] = rgba[p * 4 + c] - (profile?.call(p, c) ?? 0.0);
    }
    values[p * 4 + 3] = 1;
  }
  if (clean < math.max(12, points.length * .045)) return false;
  final levels = <(Float32List, int, int)>[];
  while (w > 1 || h > 1) {
    levels.add((values, w, h));
    final nw = (w + 1) ~/ 2, nh = (h + 1) ~/ 2;
    final small = Float32List(nw * nh * 4);
    for (int y = 0; y < h; y++) {
      for (int x = 0; x < w; x++) {
        final p = (y * w + x) * 4, q = ((y >> 1) * nw + (x >> 1)) * 4;
        if (values[p + 3] == 0) continue;
        for (int c = 0; c < 4; c++) {
          small[q + c] += values[p + c];
        }
      }
    }
    w = nw;
    h = nh;
    values = small;
  }
  for (var c = 0; c < 3; c++) {
    values[c] /= values[3];
  }
  for (final (next, nw, nh) in levels.reversed) {
    for (int y = 0; y < nh; y++) {
      for (int x = 0; x < nw; x++) {
        final p = (y * nw + x) * 4;
        if (next[p + 3] > 0) {
          for (var c = 0; c < 3; c++) {
            next[p + c] /= next[p + 3];
          }
          continue;
        }
        final u = (x * .5 - .25).clamp(0.0, w - 1.0),
            v = (y * .5 - .25).clamp(0.0, h - 1.0);
        final l = u.floor(),
            t = v.floor(),
            a = (t * w + l) * 4,
            b = l == w - 1 ? a : a + 4;
        final step = t == h - 1 ? 0 : w * 4;
        for (var c = 0; c < 3; c++) {
          final top = values[a + c] * (1 + l - u) + values[b + c] * (u - l);
          final bottom = values[a + step + c] * (1 + l - u) +
              values[b + step + c] * (u - l);
          next[p + c] = top * (1 + t - v) + bottom * (v - t);
        }
      }
    }
    w = nw;
    h = nh;
    values = next;
    for (int pass = 0; pass < (profile == null ? 4 : 10); pass++) {
      for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
          final p = (y * w + x) * 4;
          if (values[p + 3] > 0) continue;
          final left = x == 0 ? p : p - 4, right = x == w - 1 ? p : p + 4;
          final up = y == 0 ? p : p - 4 * w, down = y == h - 1 ? p : p + 4 * w;
          for (var c = 0; c < 3; c++) {
            values[p + c] = (values[left + c] +
                    values[right + c] +
                    values[up + c] +
                    values[down + c]) *
                .25;
          }
        }
      }
    }
  }
  for (final p in points) {
    if (mask[p] != 2) continue;
    for (var c = 0; c < 3; c++) {
      final value = values[p * 4 + c] + (profile?.call(p, c) ?? 0.0);
      patch[p * 4 + c] = value.round().clamp(0, 255);
    }
    patch[p * 4 + 3] = 255;
  }
  return true;
}
