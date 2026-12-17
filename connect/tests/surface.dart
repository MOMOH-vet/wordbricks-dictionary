import 'dart:math' as math;
import 'dart:typed_data';

import '../flutter/lib/wordbricks_connect.dart';

void testTiles() {
  String? groups(String word, int count) =>
      splitTileText(word.split(''), count)?.join('|');
  assert(groups('ELEPHANT', 4) == 'EL|EP|HA|NT');
  assert(groups('ABCDE', 3) == 'AB|CD|E');
  assert(groups('DO‘ST', 4) == 'D|O‘|S|T');
  assert(groups('DOʻST', 4) == 'D|Oʻ|S|T');
  assert(groups('風', 3) == '|風|');
  assert(groups('光年', 3) == '|光|年');
  assert(splitTileText(['A\u0301', 'B'], 2)!.first == 'A\u0301');
  for (final word in ['', ' ', 'A B', 'MORE!', 'EXTRA', '🍀', "'A", "A''"]) {
    assert(groups(word, 2) == null);
  }
  assert(groups('A', 1) == null);
  assert(groups('K', 25) == null);
  const box = [1000, 1000, 8000, 8000];
  Map<String, Object> tile(int x) => {
        'quad': [
          [x, 2000],
          [x + 3000, 2100],
          [x + 3000, 7900],
          [x, 8000]
        ],
        'polarity': 'dark',
      };
  final first = tile(1300), last = tile(5400);
  for (final bad in [
    null,
    [],
    [first],
    [first, first],
    [first, tile(3500)],
    [first, tile(6100)],
    [
      first,
      {
        ...last,
        'curve': [0, 1, 0]
      }
    ],
    [
      first,
      {'quad': last['quad']}
    ],
    [
      first,
      {...last, 'polarity': 'auto'}
    ],
    [
      first,
      {...last, 'inkLimit': 256}
    ],
    [
      first,
      {...last, 'fringe': .21}
    ],
    [first, null],
  ]) {
    assert(LetteringTiles.fromMaps(bad, box) == null);
  }
  final tiles = LetteringTiles.fromMaps([first, last], box)!;
  final region = LetteringRegion.fromBox(box, 100, 100)!;
  final rgba = Uint8List(region.width * region.height * 4);
  int index(int x, int y) => 4 * ((y - region.y) * region.width + x - region.x);
  for (var y = region.y; y < region.y + region.height; y++) {
    for (var x = region.x; x < region.x + region.width; x++) {
      final k = index(x, y);
      final v = x == 49 ||
              (x >= 22 && x <= 28 || x >= 63 && x <= 69) && y > 31 && y < 67
          ? 20
          : 219;
      rgba.setRange(k, k + 4, [v, v, v, 255]);
    }
  }
  final before = rgba.toList();
  final result = restoreTiles(tiles, region, rgba, 100, 100)!;
  assert(result.tiles.length == 2 && result.plane == null);
  assert(result.tiles.first.region.x == 13 && result.tiles.last.region.x == 54);
  assert(result.tiles.every((p) => p.plane.width == 30 && p.region.y == 20));
  for (final x in [25, 66]) {
    assert(result.rgba[index(x, 47)] == 219);
    assert(result.rgba[index(x, 47) + 3] == 255);
  }
  for (var i = 0; i < rgba.length; i++) assert(rgba[i] == before[i]);
  for (var y = 20; y < 80; y++) {
    for (var x = 43; x < 54; x++) assert(result.rgba[index(x, y) + 3] == 0);
    for (var x = 54; x < 84; x++) {
      final k = index(x, y);
      rgba.setRange(k, k + 4, [219, 219, 219, 255]);
    }
  }
  assert(restoreTiles(tiles, region, rgba, 100, 100) == null);
  assert(restoreTiles(tiles, region, Uint8List(2), 100, 100) == null);
}

void main() {
  testTiles();
  const quad = [
    [800, 1600],
    [9200, 800],
    [9000, 8400],
    [1000, 9200],
  ];
  const protected = [
    [0, 0],
    [2200, 0],
    [2200, 10000],
    [0, 10000],
  ];
  final sign = {
    'quad': quad,
    'polarity': 'light',
    'fringe': .06,
    'inkLimit': 180,
    'protect': protected,
    'flow': 'stacked',
  };
  for (final patch in [
    {'quad': null},
    {
      'quad': [
        [0, 0],
        [2, 2],
        [2, 5],
        [7, 2],
      ],
    },
    {'polarity': 'auto'},
    {'inkLimit': 256},
    {'fringe': .21},
    {'grain': 'diagonal'},
    {'grain': null},
    {'finish': 'wood'},
    {'finish': null},
    {'flow': 'inverse'},
    {
      'protect': [
        [1, 1],
        [2, 2],
        [3, 3],
      ],
    },
    {
      'protect': [
        [1, 1],
        [2, 2],
        [10001, 1],
      ],
    },
  ]) {
    assert(LetteringSurface.fromMap({...sign, ...patch}) == null);
  }
  for (final light in [false, true]) {
    const w = 100, h = 60;
    final data = Uint8List(w * h * 4);
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        final u = x % 20;
        final core = x >= 20 && x < 80 && u < 8 && y >= 14 && y < 46;
        final edge = x >= 20 && x < 80 && u >= 8 && u < 13 && y >= 21 && y < 38;
        final luma = core ? (light ? 239 : 17)
            : edge || x == 94 ? (light ? 63 : 193) : 128;
        final p = (y * w + x) * 4;
        data.setRange(p, p + 4, [luma, luma, luma, 255]);
      }
    }
    Uint8List clean(bool embossed) {
      final surface = LetteringSurface.fromMap({
        'quad': [[0, 0], [10000, 0], [10000, 10000], [0, 10000]],
        'protect': [[7100, 3333], [7400, 3333], [7400, 6667], [7100, 6667]],
        'polarity': light ? 'light' : 'dark',
        'inkLimit': light ? 210 : 40,
        'fringe': .04,
        if (embossed) 'finish': 'engraved',
      })!;
      final r = LetteringRegion.fromBox(surface.box, w, h)!;
      return restoreSign(surface, r, data, w, h)!.rgba;
    }
    final patch = clean(true);
    assert(clean(false)[4 * 3032 + 3] == 0);
    for (final x in [23, 28, 32, 52, 70]) {
      assert(patch[(3000 + x) * 4] == 128);
      assert(patch[(3000 + x) * 4 + 3] == 255);
    }
    for (final x in [0, 33, 71, 72, 80, 94]) {
      assert(patch[(3000 + x) * 4 + 3] == 0);
    }
  }
  for (final curve in [
    null,
    'arc',
    [0, 0, 0],
    [-1, 0, 1],
    [0, 61, 0],
    [0, 1.5, 0],
    [1, 2, 3],
    [0, 1],
  ]) {
    assert(LetteringSurface.fromMap({'quad': quad, 'curve': curve}) == null);
  }
  assert(
    LetteringSurface.fromMap({
          ...sign,
          'curve': [40, 0, 40],
        }) ==
        null,
  );
  {
    const w = 240, h = 100;
    final data = Uint8List(w * h * 4);
    final surface = LetteringSurface.fromMap({
      'quad': [
        [0, 0],
        [10000, 0],
        [10000, 10000],
        [0, 10000],
      ],
      'curve': [40, 0, 40],
    })!;
    final area = LetteringRegion.fromBox(surface.box, w, h)!;
    var strokes = 0;
    for (int x = 0; x < w; x++) {
      final shift = 40 * math.pow(2 * (x + .5) / w - 1, 2);
      for (int y = 0; y < h; y++) {
        final stroke = x >= 20 &&
            x < 220 &&
            x % 23 < 8 &&
            y + .5 > shift + 14 &&
            y + .5 < shift + 46;
        final other = y + .5 < shift - 3 || y + .5 > shift + 63;
        final tone = stroke || other ? 24 : 218;
        if (stroke) strokes++;
        data.setAll(4 * (w * y + x), [tone, tone, tone, 255]);
      }
    }
    final before = Uint8List.fromList(data);
    final restored = restoreSign(surface, area, data, w, h)!;
    final plane = restored.plane!;
    assert(plane.height == 60 && plane.width == 240);
    assert(plane.bend.first == (0.0, 40.0, 0.0));
    assert(plane.bend.last == (240.0, 40.0, 0.0));
    assert(plane.bend[plane.bend.length ~/ 2] == (120.0, 0.0, 0.0));
    for (int i = 1; i < plane.bend.length; i++) {
      final (x, _, lean) = plane.bend[i];
      final (last, _, prior) = plane.bend[i - 1];
      assert((lean - prior).abs() < x - last);
      if (x == 60) assert(lean < -5);
      if (x == 180) assert(lean > 5);
    }
    var removed = 0;
    for (int p = 0; p < w * h; p++) {
      final x = p % w, y = p ~/ w;
      assert(data[4 * p] == before[4 * p]);
      if (restored.rgba[4 * p + 3] > 0) {
        final shift = 40 * math.pow(2 * (x + .5) / w - 1, 2);
        assert(y + .5 >= shift && y + .5 < shift + 60);
        assert(restored.rgba[4 * p] >= 217);
        if (data[4 * p] == 24) removed++;
      }
    }
    assert(removed == strokes);
  }
  for (final stem in [5, 10]) {
    const w = 230, h = 88;
    final surface = LetteringSurface.fromMap({
      'quad': [
        [0, 0],
        [10000, 0],
        [10000, 10000],
        [0, 10000]
      ],
    })!;
    final data = Uint8List(w * h * 4);
    for (int y = 0; y < h; y++) {
      for (int x = 0; x < w; x++) {
        final dx = (x + 10) % 30;
        final stroke = x >= 15 &&
            x < 220 &&
            dx >= 10 &&
            dx < 10 + stem &&
            y >= 22 &&
            y < 66;
        final rim = x >= 15 &&
            x < 220 &&
            dx >= 8 &&
            dx < 12 + stem &&
            y >= 20 &&
            y < 68;
        final value = stroke
            ? 55
            : rim
                ? 203
                : 215;
        data.setAll(4 * (w * y + x), [value, value, value, 255]);
      }
    }
    final region = LetteringRegion.fromBox(surface.box, w, h)!;
    final restored = restoreSign(surface, region, data, w, h)!;
    assert(restored.plane!.capHeight == 44);
    assert(restored.plane!.bold == (stem == 10));
    for (int i = 0; i < w * h; i++) {
      assert((restored.rgba[4 * i + 3] == 0
              ? data[4 * i]
              : restored.rgba[4 * i]) ==
          215);
    }
  }
  for (final grain in ['horizontal', 'vertical']) {
    const w = 180, h = 96;
    final truth = Uint8List(4 * w * h);
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        final axis = grain == 'vertical' ? x : y;
        final value = 115 +
            (15 * math.sin(axis * .56)).round() -
            (axis % 29 < 2 ? 25 : 0);
        truth.setAll(4 * (y * w + x), [value + 9, value, value - 8, 255]);
      }
    }
    final data = Uint8List.fromList(truth);
    for (int x = 24; x < 160; x += 23) {
      for (int y = 24; y < 72; y++) {
        for (int dx = 0; dx < 7; dx++) {
          data.setAll(4 * (y * w + x + dx), [15, 15, 15, 255]);
        }
      }
    }
    final before = Uint8List.fromList(data);
    int error(String? mode) {
      final surface = LetteringSurface.fromMap({
        'quad': [
          [167, 313],
          [9833, 313],
          [9833, 9688],
          [167, 9688],
        ],
        'inkLimit': 30,
        'fringe': .04,
        if (mode != null) 'grain': mode,
      })!;
      final region = LetteringRegion.fromBox(surface.box, w, h)!;
      final patch = restoreSign(surface, region, data, w, h)!.rgba;
      int total = 0, count = 0;
      for (int p = 0; p < w * h; p++) {
        if (patch[4 * p + 3] == 0) continue;
        final x = p % w, y = p ~/ w;
        assert(x >= 20 && x < 151 && y >= 20 && y < 76);
        for (int c = 0; c < 3; c++) {
          total += (patch[4 * p + c] - truth[4 * p + c]).abs();
        }
        count++;
      }
      assert(count > 1400);
      return total;
    }

    assert(error(grain) < error(null) * .45);
    for (int i = 0; i < data.length; i++) assert(data[i] == before[i]);
  }
  for (final hasFringe in [true, false]) {
    final surface = LetteringSurface.fromMap({
      ...sign,
      'fringe': hasFringe ? .06 : 0,
    })!;
    assert(surface.box.join(',') == '800,800,8400,8400');
    final region = LetteringRegion.fromBox(surface.box, 100, 100)!;
    final data = Uint8List(40000);
    for (var y = 0; y < 100; y++) {
      for (var x = 0; x < 100; x++) {
        final stroke = x % 14 < 4 && x > 12 && x < 78 && y >= 31 && y < 66;
        data.setRange(
          (100 * y + x) * 4,
          (100 * y + x) * 4 + 4,
          stroke ? [210, 216, 238, 255] : [50, 52, 59, 255],
        );
      }
    }
    final before = Uint8List.fromList(data);
    final patch = restoreSign(surface, region, data, 100, 100)!;
    assert(patch.inkArgb == 0xffd2d8ee);
    assert(patch.rgba[(100 * 44 + 14) * 4 + 3] == 0);
    assert(patch.rgba[(100 * 44 + 28) * 4 + 3] == 255);
    assert(patch.rgba[(100 * 44 + 28) * 4] == 50);
    assert(patch.rgba[(100 * 5 + 28) * 4 + 3] == 0);
    final plane = patch.plane!, m = plane.transform;
    assert(plane.stacked && plane.protect.length == 4);
    assert(plane.softness == 0);
    for (int i = 0; i < 4; i++) {
      final x = i == 1 || i == 2 ? plane.width : 0;
      final y = i >= 2 ? plane.height : 0;
      final w = m[3] * x + m[7] * y + m[15];
      assert(
        ((m[0] * x + m[4] * y + m[12]) / w - quad[i][0] / 100).abs() < .0001,
      );
      assert(
        ((m[1] * x + m[5] * y + m[13]) / w - quad[i][1] / 100).abs() < .0001,
      );
    }
    for (var p = 0; p < data.length; p++) assert(data[p] == before[p]);
    assert(restoreSign(surface, region, Uint8List(2), 100, 100) == null);
    data[(100 * 44 + 28) * 4 + 3] = 0;
    assert(restoreSign(surface, region, data, 100, 100) == null);
  }
  for (final light in [true, false]) {
    final surface = LetteringSurface.fromMap({
      'quad': [
        [0, 0],
        [10000, 0],
        [10000, 10000],
        [0, 10000],
      ],
      'polarity': light ? 'light' : 'dark',
      'fringe': .04,
    })!;
    const w = 132, h = 32;
    final step = light ? 1 : -1, bg = light ? 50 : 205;
    final region = LetteringRegion.fromBox(surface.box, w, h)!;
    final data = Uint8List(4 * w * h);
    for (var y = 0; y < h; y++)
      for (var x = 0; x < w; x++) {
        final dx = (x % 16 - 8).abs();
        final bar = dx <= 1 && y >= 8 && y <= 23;
        final ring = dx == 3 && y >= 8 && y <= 23;
        final rule = x == 4 && y < 5;
        final shade = bg +
            step *
                (bar
                    ? 140
                    : ring
                        ? -8
                        : rule
                            ? -47
                            : 0);
        data.setAll(4 * (y * w + x), [shade, shade, shade, 255]);
      }
    final patch = restoreSign(surface, region, data, w, h)!.rgba;
    for (var y = 0; y < h; y++)
      for (var x = 0; x < w; x++) {
        final i = 4 * (y * w + x);
        if (x == 4 && y < 5) {
          assert(patch[i + 3] == 0);
        } else {
          assert((patch[i + 3] == 0 ? data[i] : patch[i]) == bg);
        }
      }
  }
}
