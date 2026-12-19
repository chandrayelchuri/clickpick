"""
Finding originals by how they look (for when a client sends back proofs or screenshots instead of numbers).

Each picture is reduced to a 256-bit "difference hash": a tiny grey version of the image and whether each pixel is
brighter than its neighbour. Resizing, re-compressing, watermark-free screenshots and colour shifts barely change it;
a different photo changes it a lot. RAW files are compared using the preview the camera embedded in them.
Honest limits: heavy crops, big overlays or near-identical burst shots can't be told apart reliably - those are
flagged for a person to check instead of guessed.
"""
import io, os
from PIL import Image, ImageChops, ImageOps

HASH = 16                         # 16x16 -> 256 bits
SURE, MAYBE, GAP = 24, 44, 10    # bit distances: <= SURE match, <= MAYBE needs a look; runner-up within GAP = ambiguous
RAW_PREVIEW_SCAN = 4 << 20

try:
    import pillow_heif            # optional: HEIC support
    pillow_heif.register_heif_opener()
except Exception:
    pass


def _largest_jpeg(path):
    with open(path, "rb") as f:
        buf = f.read(RAW_PREVIEW_SCAN)
    best, i = None, 0
    while True:
        i = buf.find(b"\xff\xd8\xff", i)
        if i < 0: break
        j = buf.find(b"\xff\xd9", i + 4)
        while 0 < j and j - i < 4096:
            j = buf.find(b"\xff\xd9", j + 2)
        if j < 0: break
        if not best or j + 2 - i > best[1] - best[0]:
            best = (i, j + 2)
        i = j + 2
    return buf[best[0]:best[1]] if best else None


def open_image(path, small=256):
    """Open any photo (JPEG/PNG/HEIC/TIFF or a RAW's built-in preview), quickly and upright."""
    ext = os.path.splitext(path)[1].upper()
    if ext in (".JPG", ".JPEG", ".PNG", ".TIF", ".TIFF", ".WEBP", ".HEIC", ".HEIF", ".HIF", ".BMP", ".GIF"):
        im = Image.open(path)
    else:
        data = _largest_jpeg(path)
        if not data:
            return None
        im = Image.open(io.BytesIO(data))
    try:
        im.draft("RGB", (small * 2, small * 2))     # JPEG: decode at reduced size - much faster
    except Exception:
        pass
    im = ImageOps.exif_transpose(im)
    im = im.convert("RGB")
    im.thumbnail((small * 2, small * 2))
    return im


def trim(im):
    """Cut plain borders (phone screenshots, letterboxing) so only the photo is compared."""
    bg = Image.new(im.mode, im.size, im.getpixel((0, 0)))
    diff = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 18 else 0)
    box = diff.getbbox()
    if box and (box[2] - box[0]) * (box[3] - box[1]) > 0.2 * im.size[0] * im.size[1]:
        return im.crop(box)
    return im


def dhash(im):
    g = im.convert("L").resize((HASH + 1, HASH), Image.LANCZOS)
    px = list(g.getdata())
    bits = 0
    for y in range(HASH):
        row = px[y * (HASH + 1):(y + 1) * (HASH + 1)]
        for x in range(HASH):
            bits = (bits << 1) | (row[x] > row[x + 1])
    return bits


def _center(im, fw, fh):
    w, h = im.size
    cw, ch = int(w * fw), int(h * fh)
    return im.crop(((w - cw) // 2, (h - ch) // 2, (w + cw) // 2, (h + ch) // 2))


def _aspect(im, ratio):
    """Largest centred crop with width/height = ratio (Instagram square 1.0, portrait 0.8)."""
    w, h = im.size
    if w / h > ratio:
        return _center(im, ratio * h / w, 1)
    return _center(im, 1, (w / ratio) / h)


def hash_file(path):
    """Hashes of an original: the whole frame plus the centred crops people usually make (zoom, square, 4:5)."""
    im = open_image(path)
    if im is None:
        return None
    views = [im, _center(im, .9, .9), _center(im, .8, .8), _aspect(im, 1.0), _aspect(im, 0.8)]
    return [dhash(v) for v in views]


def query_hashes(path):
    """Hashes of a picture someone sent, in all 4 orientations (proofs are often rotated differently)."""
    im = open_image(path, small=384)
    if im is None:
        return []
    out = []
    for v in {id(im): im, id(t := trim(im)): t}.values():   # with and without plain borders cut off
        out += [dhash(v.rotate(a, expand=True)) for a in (0, 90, 180, 270)]
    return out


def verdict(best, second):
    """'match' | 'check' | 'none' for a best distance and the runner-up's."""
    if best > MAYBE:
        return "none"
    if best <= SURE and second - best >= GAP:
        return "match"
    return "check"


def distance(a, b):
    return (a ^ b).bit_count()


def best_matches(qhashes, index):
    """index: [(shot_id, hash)]. Returns (best_id, best_dist, runner_up_dist)."""
    best = (None, 999, 999, [])
    scored = []
    for sid, h in index:
        if h is None: continue
        d = min(distance(q, x) for q in qhashes for x in (h if isinstance(h, list) else [h]))
        scored.append((d, sid))
    scored.sort()
    if not scored:
        return best
    second = scored[1][0] if len(scored) > 1 else 999
    return scored[0][1], scored[0][0], second, [s for d, s in scored[:3]]
