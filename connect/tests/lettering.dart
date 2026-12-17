import 'dart:typed_data';

import '../flutter/lib/wordbricks_connect.dart';

void main() {
  const size = 100;
  final region = LetteringRegion.fromBox([800, 800, 8400, 8400], size, size)!;
  assert(region.width == size && region.left == 8 && region.bottom == 92);
  assert(LetteringRegion.fromBox([0, 0, 8000, 9000], 5000, 5000) == null);
  assert(LetteringRegion.fromBox([9999, 0, 8000, 9000], 500, 500) == null);
  assert(LetteringRegion.fromBox([0, 0, -5, 1000], 500, 500) == null);
  assert(restoreLettering(region, Uint8List(8)) == null);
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
