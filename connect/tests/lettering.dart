import 'dart:typed_data';

import '../flutter/lib/wordbricks_connect.dart';

void main() {
  {
    final rows = [(1, 'sign'), (1, ''), (2, 'sign'), (1, 'sign'), (1, '')];
    final groups = letteringGroups(
      rows,
      pageOf: (r) => r.$1,
      groupOf: (r) => r.$2,
    );
    assert(groups.length == 4);
    assert(groups.first.length == 2);
    assert(groups[1].single == rows[1]);
    assert(groups[2].single == rows[2]);
    assert(groups.last.single == rows.last);
  }
  {
    // The nearest label can be outside a slanted sign while remaining
    // inside the sign's bounding box. Compare in display pixels.
    final sign = LetteringSurface.fromMap({
      'quad': [
        [1000, 1000],
        [9000, 5000],
        [9000, 8000],
        [1000, 4000],
      ],
    })!;
    final rows = [
      sign.box,
      [7500, 1700, 900, 600],
      [2000, 2000, -10, 400],
    ];
    List<int>? pick(double x, double y, {double radius = 12}) =>
        nearestLettering<List<int>>(
          rows,
          boxOf: (r) => r,
          surfaceOf: (r) => identical(r, rows.first) ? sign : null,
          x: x,
          y: y,
          width: 200,
          height: 500,
          radius: radius,
        );
    assert(identical(pick(159, 100), rows[1]));
    assert(identical(pick(158, 220), rows.first));
    assert(pick(148, 100, radius: 1) == null);
    assert(identical(pick(148, 100, radius: 2), rows[1]));
    assert(pick(159, 480) == null);
    assert(pick(-1, 100) == null);
    assert(pick(double.nan, 100) == null);
    assert(pick(159, 100, radius: -1) == null);
    assert(pick(154, 130, radius: 0) == null);
    final nested = [
      [0, 0, 10000, 10000],
      [510, 510, 1000, 1000],
    ];
    assert(
      identical(
        nearestLettering<List<int>>(
          nested,
          boxOf: (r) => r,
          x: 10,
          y: 10,
          width: 100,
          height: 100,
        ),
        nested[1],
      ),
    );
  }
  const size = 100;
  final region = LetteringRegion.fromBox([800, 800, 8400, 8400], size, size)!;
  assert(region.width == size && region.left == 8 && region.bottom == 92);
  assert(LetteringRegion.fromBox([0, 0, 8000, 9000], 5000, 5000) == null);
  assert(LetteringRegion.fromBox([9999, 0, 8000, 9000], 500, 500) == null);
  assert(LetteringRegion.fromBox([0, 0, -5, 1000], 500, 500) == null);
  assert(restoreLettering(region, Uint8List(8)) == null);
  {
    final data = Uint8List(size * size * 4)..fillRange(0, size * size * 4, 255);
    for (int x = 19; x < 72; x += 9) {
      for (int y = x == 19 ? 12 : 16; y < (x == 46 ? 32 : 28); y++) {
        for (int i = 0; i < 4; i++) {
          data.setAll(4 * (size * y + x + i), [24, 20, 21, 255]);
        }
      }
    }
    final result = restoreLettering(region, data)!;
    assert(result.letterHeight == 12);
    assert(result.lineHeight == 20);
    assert(result.fontCeiling == 27);
  }
  // A compressed caption can be nearly as wide as its selection, with
  // an antialiased link to the outline. Never erase the actual frame.
  for (final attached in [false, true]) {
    final input = Uint8List(size * size * 4);
    for (int j = 0; j < size; j++) {
      for (int i = 0; i < size; i++) {
        int v = 240;
        if (i >= 20 && i <= 64 && i % 9 == 0 && j >= 20 && j < 32) v = 18;
        if (i >= 12 && i <= 87 && j == 77) v = 170;
        if ((i - 12) % 9 < 3 && i >= 12 && i <= 87 && j >= 72 && j < 83) v = 18;
        if (attached && j == 77 && i >= 88 && i < 90) v = 170;
        if (attached && i == 90) v = 18;
        input.setRange((j * size + i) * 4, (j * size + i) * 4 + 4, [
          v,
          v,
          v,
          255,
        ]);
      }
    }
    final copy = restoreLettering(region, input)!;
    for (int x = 12; x <= 87; x++) {
      final offset = 4 * (77 * size + x);
      assert(copy.rgba[offset] == 240 && copy.rgba[offset + 3] == 255);
    }
    if (attached) assert(copy.rgba[4 * (77 * size + 90) + 3] == 0);
  }
  // The fourth pixel of a lossy halo is unsuitable as a paper sample.
  for (final inverse in [false, true]) {
    final pixels = Uint8List(size * size * 4);
    for (var y = 0; y < size; y++) {
      for (var x = 0; x < size; x++) {
        final d = (x - 48).abs();
        var value = 220 + (x ~/ 10);
        if (y >= 18 && y < 79 && d <= 5)
          value = d < 2
              ? 26
              : d <= 4
                  ? 178
                  : 201;
        if (inverse) value = 255 - value;
        final k = (y * size + x) * 4;
        pixels.setRange(k, k + 4, [value, value, value, 255]);
      }
    }
    final clean = restoreLettering(region, pixels)!;
    final color = clean.rgba[(50 * size + 48) * 4];
    assert((color - (inverse ? 31 : 224)).abs() <= 3);
    final rim = clean.rgba[(50 * size + 53) * 4];
    assert((rim - (inverse ? 30 : 225)).abs() <= 4);
  }
  for (final inverted in [false, true]) {
    final data = Uint8List(size * size * 4);
    void pixel(int i, int j, List<int> color) {
      final p = (j * size + i) * 4;
      data.setRange(p, p + 3, color);
      data[p + 3] = 255;
    }

    final ink = inverted ? [223, 230, 255] : [16, 47, 101];
    for (var j = 0; j < size; j++) {
      for (var i = 0; i < size; i++) {
        final v = (inverted ? 20 : 200) + (i % 4 < 2 && j % 4 < 2 ? 25 : 0);
        pixel(i, j, [v, v + 4, v + 12]);
      }
    }
    final paper = Uint8List.fromList(data);
    assert(restoreLettering(region, data) == null);
    for (var j = 0; j < size; j++) {
      pixel(10, j, ink);
      if (j >= 35 && j < 55) {
        for (var i = 33; i < 70; i += 14) {
          for (var d = 0; d < 5; d++) {
            pixel(i + d, j, ink);
          }
        }
      }
    }
    final before = Uint8List.fromList(data);
    final result = restoreLettering(region, data)!;
    assert(result.letterHeight == 20);
    assert(
      result.inkArgb == 0xff000000 + ink[0] * 65536 + ink[1] * 256 + ink[2],
    );
    assert(result.limits[40 * 2] == 11 && result.limits[40 * 2 + 1] == 92);
    assert(result.rgba[4 * (40 * size + 10) + 3] == 0);
    assert(result.rgba[4 * (40 * size + 34) + 3] == 255);
    for (var i = 0; i < data.length; i++) {
      assert(data[i] == before[i]);
      if (result.rgba[i ~/ 4 * 4 + 3] != 0) assert(result.rgba[i] == paper[i]);
    }
    for (var i = 0; i < size; i++) {
      pixel(i, 40, ink);
    }
    assert(restoreLettering(region, data) == null);
    data[3] = 0;
    assert(restoreLettering(region, data) == null);
  }
}
