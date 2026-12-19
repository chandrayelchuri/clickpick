"""
Turning what a person typed (or what was read from a screenshot) into a list of wanted photos.

Understands:  PBC02417   2417   DSC_0012.JPG   2420-2430   PBC02420 - PBC02430   2420 to 2430
"""
import re

# a camera prefix is glued to the number (PBC02417, DSC_0012, _DSC0012, GOPR0123) - never separated by a space,
# so ordinary words in a message ("send 2417", "photo 5") are not mistaken for prefixes
PFX = r"(?<![A-Za-z0-9])(_?[A-Za-z]{1,6}[_\-]?)?"
TOKEN = re.compile(PFX + r"(\d+)(?:\.[A-Za-z0-9]{2,5})?(?![0-9])", re.A)
RANGE = re.compile(PFX + r"(\d+)\s*(?:-|–|—|\bto\b|\bthru\b|\bthrough\b|\btill\b|\buntil\b)\s*" + PFX.replace("(?<![A-Za-z0-9])", "") +
                   r"(\d+)(?![0-9])", re.I | re.A)
MAX_RANGE = 3000


class Wanted:
    __slots__ = ("key", "label", "prefix", "num", "width")

    def __init__(self, prefix, num, width, label):
        self.prefix = norm_prefix(prefix)
        self.num, self.width, self.label = num, width, label
        self.key = f"{self.prefix}{num}"

    def as_dict(self):
        return dict(key=self.key, label=self.label, prefix=self.prefix, num=self.num)


def norm_prefix(p):
    return re.sub(r"[^A-Z]", "", (p or "").upper())


def parse(text, from_ocr=False):
    """Return a de-duplicated, ordered list of Wanted. from_ocr=True ignores times, dates and short stray numbers."""
    found = []   # (position, Wanted)

    def add(prefix, num, width, label, pos):
        found.append((pos, Wanted(prefix, num, width, label)))

    text = text or ""
    if from_ocr:   # common text-recognition mix-ups inside numbers: O/0, I/l/1, S/5, B/8
        text = re.sub(r"(?<=\d)[OoDQ](?=\d)", "0", text)
        text = re.sub(r"(?<=[A-Za-z_])[Oo](?=\d{2,})", "0", text)
        text = re.sub(r"(?<=\d)[Il|](?=\d)", "1", text)
        text = re.sub(r"(?<=\d)S(?=\d)", "5", text)
        text = re.sub(r"(?<=\d)B(?=\d)", "8", text)
    if from_ocr:   # drop things that are obviously not photo numbers
        text = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:am|pm|AM|PM)?", " ", text)          # times
        text = re.sub(r"\b\d{1,4}[/.]\d{1,2}[/.]\d{2,4}\b", " ", text)                       # dates
        text = re.sub(r"\b\d{1,3}%", " ", text)                                               # battery %
    used = []
    for m in RANGE.finditer(text):
        p1, a, p2, b = m.group(1), m.group(2), m.group(3), m.group(4)
        if p2 and p1 and norm_prefix(p1) != norm_prefix(p2):
            continue
        lo, hi = int(a), int(b)
        if len(b) < len(a) and hi < lo:            # "2420-30" shorthand
            hi = int(a[:len(a) - len(b)] + b)
        if hi < lo or hi - lo > MAX_RANGE or (from_ocr and not p1 and len(a) < 3):
            continue
        for n in range(lo, hi + 1):
            add(p1 or p2, n, len(a), f"{(p1 or p2 or '')}{str(n).zfill(len(a))}", m.start() + (n - lo) / 1e4)
        used.append(m.span())
    rest = "".join(" " if any(s <= i < e for s, e in used) else c for i, c in enumerate(text))
    for m in TOKEN.finditer(rest):
        prefix, digits = m.group(1), m.group(2)
        if from_ocr and not prefix and len(digits) < 3:
            continue
        if not prefix and len(digits) > 7:          # phone numbers, order numbers and the like
            continue
        add(prefix, int(digits), len(digits), m.group(0).strip(), m.start())
    out, seen = [], set()
    for _, w in sorted(found, key=lambda x: x[0]):
        if w.key not in seen:
            seen.add(w.key); out.append(w)
    return out
