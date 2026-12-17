"""Build compact lettering layers for aligned, already localized, opaque WebP pages."""
import hashlib
import json
from pathlib import Path
import cv2 as cv
import numpy as np


def digest(data):
    return hashlib.sha256(data).hexdigest()


def changed_areas(original, edition):
    # Compare low frequencies separately to ignore differences in WebP compression.
    def luminance(image):
        return cv.cvtColor(image, cv.COLOR_BGR2GRAY)
    a, b = luminance(original), luminance(edition)
    h, w = a.shape
    scale = min(1, 960 / w)
    if scale < 1:
        a, b = [cv.resize(i, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) for i in (a, b)]
    smooth = [cv.GaussianBlur(i, (7, 7), 1.35) for i in (a, b)]
    def difference(a, b):
        # Tolerate registration shifts up to one pixel in either direction.
        kernel = np.ones((3, 3), np.uint8)
        return cv.max(cv.subtract(a, cv.dilate(b, kernel)), cv.subtract(cv.erode(b, kernel), a))
    low = cv.max(difference(*smooth), difference(*smooth[::-1]))
    raw = cv.max(difference(a, b), difference(b, a))
    # A few coherent strokes, a strong edge or a change of fill.
    high = cv.boxFilter((low > 17).astype(np.uint8), cv.CV_16U, (9, 9), normalize=False)
    mask = ((high >= 14) | (low > 49) | (raw > 105)).astype(np.uint8)
    # Include punctuation and similar glyphs close to a changed line.
    nearby = cv.dilate(mask, np.ones((73, 73), np.uint8))
    extra = cv.absdiff(*smooth) > 26
    if scale < 1:
        fine = [cv.GaussianBlur(luminance(i), (9, 9), 2) for i in (original, edition)]
        strong = cv.absdiff(*fine)
        residual = cv.resize(cv.dilate(strong, np.ones((3, 3), np.uint8)),
                             (a.shape[1], a.shape[0]), interpolation=cv.INTER_NEAREST)
        extra |= residual > 42
        mask[residual > 50] = 1
    mask[extra & (nearby > 0)] = 1
    # A change of ink colour can leave luminance unchanged.
    def colour(image):
        if scale < 1:
            image = cv.resize(image, (a.shape[1], a.shape[0]), interpolation=cv.INTER_AREA)
        return cv.GaussianBlur(cv.cvtColor(image, cv.COLOR_BGR2YCrCb)[:, :, 1:], (5, 5), 1)
    mask[np.max(cv.absdiff(colour(original), colour(edition)), axis=2) > 30] = 1
    mask = cv.dilate(mask, np.ones((15, 15), np.uint8))
    areas = cv.connectedComponentsWithStats(mask)[2][1:]
    boxes = []
    for x, y, width, height, _ in areas:
        left, top = max(0, int((x-2)/scale)), max(0, int((y-2)/scale))
        right = min(w, int(np.ceil((x+width+2)/scale)))
        bottom = min(h, int(np.ceil((y+height+2)/scale)))
        boxes.append([left, top, right-left, bottom-top])
    return boxes


def pack(image, boxes):
    # Pad all sides so lossy compression cannot sample an unrelated block.
    pad = 4
    width = max(max(r[2] for r in boxes)+2*pad, 512)
    x = y = bottom = 0
    copies = []
    for left, top, w, h in sorted(boxes, key=lambda r: -r[3]):
        if x+w+2*pad > width:
            x, y = 0, bottom
        copies.append([x+pad, y+pad, w, h, left, top])
        x += w+2*pad
        bottom = max(bottom, y+h+2*pad)
    if width * bottom > 16 * 1024 * 1024 or max(width, bottom) > 8192:
        raise ValueError("Atlas too large")
    atlas = np.zeros((bottom, width, 3), np.uint8)
    for x, y, w, h, left, top in copies:
        tile = image[top:top+h, left:left+w]
        atlas[y-pad:y+h+pad, x-pad:x+w+pad] = cv.copyMakeBorder(
            tile, pad, pad, pad, pad, cv.BORDER_REPLICATE)
    ok, data = cv.imencode('.webp', atlas, [cv.IMWRITE_WEBP_QUALITY, 94])
    if not ok:
        raise ValueError("WebP encoding failed")
    return data.tobytes(), copies


def build(original, edition):
    a, b = [cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_UNCHANGED) for data in (original, edition)]
    if a is None or b is None or a.shape != b.shape or a.ndim != 3 or a.shape[2] != 3 or a.dtype != np.uint8 or b.dtype != np.uint8:
        raise ValueError("Require aligned pages of identical size")
    h, w = a.shape[:2]
    if w * h > 16 * 1024 * 1024 or max(w, h) > 8192 or min(w, h) < 32:
        raise ValueError("Unsupported page dimensions")
    boxes = changed_areas(a, b)
    if len(boxes)>256 or sum(r[2]*r[3] for r in boxes)>w*h*.55:
        raise ValueError("Check page alignment and layout")
    atlas, rects = pack(b, boxes) if boxes else (b'', [])
    record = dict(width=w, height=h, source=digest(original), layer=digest(atlas), rects=rects)
    return record, atlas


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("edition", type=Path)
    parser.add_argument("output", type=Path, help="A new folder for one reviewed page pair")
    args = parser.parse_args()
    record, data = build(args.original.read_bytes(), args.edition.read_bytes())
    args.output.mkdir(parents=True, exist_ok=False)
    if data:
        (args.output / "layer.webp").write_bytes(data)
    (args.output / "page.json").write_text(json.dumps(record, separators=(',', ':')), encoding="utf-8")
