"""Run with python connect/tests/edition_test.py in the optional author environment."""
from pathlib import Path
import sys
import unittest
import cv2 as cv
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import edition


def encode(image):
    ok, data = cv.imencode(".webp", image, [cv.IMWRITE_WEBP_QUALITY, 101])
    assert ok
    return data.tobytes()


class Edition(unittest.TestCase):
    def setUp(self):
        self.image = np.full((480, 320, 3), 225, np.uint8)
        self.original = encode(self.image)

    def test_unchanged_does_not_duplicate_the_page(self):
        record, layer = edition.build(self.original, self.original)
        self.assertEqual(record['rects'], [])
        self.assertFalse(layer)

    def test_changed_regions_recover_ink_and_keep_surroundings(self):
        target = self.image.copy()
        for x, y in [(20, 35), (156, 235)]:
            cv.putText(target, "OPEN", (x, y), cv.FONT_HERSHEY_SIMPLEX, .8, (34, 28, 40), 2)
        record, layer = edition.build(self.original, encode(target))
        self.assertEqual(record['source'], edition.digest(self.original))
        self.assertEqual(record['layer'], edition.digest(layer))
        self.assertGreaterEqual(len(record['rects']), 2)
        atlas = cv.imdecode(np.frombuffer(layer, np.uint8), cv.IMREAD_COLOR)
        output = self.image.copy()
        for x, y, w, h, left, top in record['rects']:
            output[top:top+h, left:left+w] = atlas[y:y+h, x:x+w]
        self.assertLess(cv.absdiff(output, target).mean(), .5)
        np.testing.assert_array_equal(output[300:], self.image[300:])

    def test_review_incompatible_or_mostly_changed_pages(self):
        for other in (b"bad", encode(self.image[10:]), encode(255-self.image)):
            with self.assertRaises(ValueError):
                edition.build(self.original, other)


if __name__ == '__main__':
    unittest.main()
