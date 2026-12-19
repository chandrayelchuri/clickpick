"""
Indexing a folder of photos and matching wanted photo numbers against it.
Nothing here ever changes the source files.
"""
import os, re, time

PHOTO = {".JPG", ".JPEG", ".HEIC", ".HEIF", ".HIF", ".PNG", ".TIF", ".TIFF", ".DNG", ".ARW", ".SR2", ".SRF", ".CR2",
         ".CR3", ".CRW", ".NEF", ".NRW", ".RAF", ".ORF", ".RW2", ".PEF", ".SRW", ".3FR", ".IIQ", ".X3F", ".GPR", ".WEBP"}
VIDEO = {".MP4", ".MOV", ".MTS", ".M2TS", ".AVI", ".MXF", ".MKV", ".3GP", ".INSV", ".LRV"}
SIDECAR = {".XMP", ".THM", ".AAE", ".XML"}
RAW = PHOTO - {".JPG", ".JPEG", ".HEIC", ".HEIF", ".HIF", ".PNG", ".TIF", ".TIFF", ".WEBP"}
SKIP_DIRS = {".Trashes", ".Spotlight-V100", ".fseventsd", ".TemporaryItems", "$RECYCLE.BIN", "System Volume Information",
             "node_modules", "Library"}
STEM = re.compile(r"^(.*?)(\d+)(\D*)$")
OUT_MARK = ".clickpick"   # file placed in every folder ClickPick creates; such folders are never searched


def split_stem(stem):
    """'PBC02417' -> ('PBC', 2417); 'DSC_0012' -> ('DSC', 12); 'IMG_0012-Edit' -> ('IMG', 12)."""
    m = STEM.match(stem)
    if not m:
        return None, None
    return re.sub(r"[^A-Z]", "", m.group(1).upper()), int(m.group(2))


class Shot:
    """One photo moment: all files sharing a folder and file name (PBC02417.ARW + PBC02417.JPG + .XMP)."""
    __slots__ = ("id", "folder", "stem", "prefix", "num", "files", "mtime")

    def __init__(self, id, folder, stem, prefix, num):
        self.id, self.folder, self.stem, self.prefix, self.num = id, folder, stem, prefix, num
        self.files, self.mtime = [], 0

    @property
    def size(self):
        return sum(f[1] for f in self.files)

    def preview_file(self):
        """Best file to show/hash: a JPEG/HEIC if there is one, else the RAW (its built-in preview is used)."""
        order = [".JPG", ".JPEG", ".PNG", ".HEIC", ".HIF", ".HEIF", ".TIF", ".TIFF", ".WEBP"]
        by_ext = {os.path.splitext(p)[1].upper(): p for p, _ in self.files}
        for e in order:
            if e in by_ext: return by_ext[e]
        for e, p in by_ext.items():
            if e in RAW: return p
        return None

    def kinds(self):
        return sorted({os.path.splitext(p)[1].upper().lstrip(".") for p, _ in self.files})


class Library:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.shots, self.by_num, self.files = [], {}, 0

    def scan(self, progress=lambda n: None, cancel=lambda: False):
        groups = {}
        n = 0
        for dp, dn, fn in os.walk(self.root):
            dn[:] = [d for d in dn if not d.startswith(".") and d not in SKIP_DIRS
                     and not os.path.exists(os.path.join(dp, d, OUT_MARK))]
            if cancel(): break
            for name in fn:
                if name.startswith("._") or name.startswith("."):
                    continue
                stem, ext = os.path.splitext(name)
                E = ext.upper()
                if E not in PHOTO and E not in VIDEO and E not in SIDECAR:
                    continue
                prefix, num = split_stem(stem)
                if num is None:
                    continue
                p = os.path.join(dp, name)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                key = (dp, stem.upper())
                s = groups.get(key)
                if s is None:
                    s = groups[key] = Shot(f"s{len(groups)}", dp, stem, prefix, num)
                s.files.append((p, st.st_size))
                s.mtime = max(s.mtime, st.st_mtime)
                n += 1
                if n % 500 == 0:
                    progress(n)
        # a shot made only of sidecars (.XMP without the photo) is not a photo
        self.shots = [s for s in groups.values()
                      if any(os.path.splitext(p)[1].upper() not in SIDECAR for p, _ in s.files)]
        self.by_num = {}
        for s in self.shots:
            self.by_num.setdefault(s.num, []).append(s)
        self.files = sum(len(s.files) for s in self.shots)
        progress(n)
        return self

    def find(self, w):
        """Shots matching one Wanted, the way photographers read numbers:
        1. Letters first: if the request has letters (PBC, DSC, IMG) only files starting with them are considered.
        2. Then the digits are compared from the end: the last 2-4 digits that were typed must match the end of the
           file number, so 2417 finds PBC02417 and PBC12417, and 417 finds ...0417, ...1417, ...2417.
           With letters, all typed digits are compared; without letters, at most the last 4.
           A single digit (5) means that exact number (0005).
        Exact whole-number matches come first."""
        d, n = max(1, w.width), w.num
        if w.prefix:
            pool = [s for s in self.shots if s.prefix == w.prefix] or \
                   [s for s in self.shots if s.prefix and (s.prefix.endswith(w.prefix) or w.prefix.endswith(s.prefix))]
            k = 4 if d == 1 else d
        else:
            pool = self.shots
            k = 4 if d == 1 else min(d, 4)
        mod = 10 ** k
        c = [s for s in pool if s.num % mod == n % mod]
        return sorted(c, key=lambda s: (s.num != n, s.folder, s.stem))

    def how(self, w):
        """Plain description of the rule used for a request, for the screen."""
        d = max(1, w.width)
        k = 4 if d == 1 else (d if w.prefix else min(d, 4))
        return (f"files starting with {w.prefix}, " if w.prefix else "any file, ") + f"last {k} digits"


MAX_SHOWN = 12


def match(lib, wanted):
    """[{want, status: found|several|missing, shots:[Shot]}] in the order asked."""
    rows = []
    for w in wanted:
        shots = lib.find(w)
        rows.append(dict(want=w, shots=shots[:MAX_SHOWN], more=max(0, len(shots) - MAX_SHOWN), how=lib.how(w),
                         status="missing" if not shots else "found" if len(shots) == 1 else "several"))
    return rows
