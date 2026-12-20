"""
ClickPick workflow: index a folder, work out which photos were asked for (numbers and/or look-alike pictures),
then COPY them into a new folder. Originals are never moved, renamed or deleted.
"""
import csv, datetime, json, os, shutil, sys, tempfile
from . import library, looks
from .library import RAW, SIDECAR

if sys.platform == "darwin":
    CACHE = os.path.join(os.path.expanduser("~"), "Library", "Caches", "ClickPick")
elif sys.platform == "win32":
    CACHE = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "ClickPick")
else:
    CACHE = os.path.join(os.path.expanduser("~"), ".cache", "clickpick")


class Cancelled(Exception):
    pass


class HashCache:
    """Look fingerprints of originals, remembered between runs (keyed by path, size and date)."""
    def __init__(self):
        self.path = os.path.join(CACHE, "looks-v2.json")
        try:
            with open(self.path) as f:
                self.d = json.load(f)
        except Exception:
            self.d = {}
        self.dirty = 0

    def key(self, p):
        st = os.stat(p)
        return f"{p}|{st.st_size}|{int(st.st_mtime)}"

    def get(self, p):
        v = self.d.get(self.key(p))
        return [int(x, 16) for x in v] if v else None

    def put(self, p, h):
        self.d[self.key(p)] = [format(x, "x") for x in h]
        self.dirty += 1
        if self.dirty >= 200:
            self.save()

    def save(self):
        if not self.dirty:
            return
        try:
            os.makedirs(CACHE, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.d, f)
            os.replace(tmp, self.path)
            self.dirty = 0
        except OSError:
            pass


def hash_library(lib, progress=lambda done, total: None, cancel=lambda: False):
    """[(shot_id, hashes)] for every shot that has a picture to compare."""
    cache = HashCache()
    shots = [s for s in lib.shots if s.preview_file()]
    out = []
    for i, s in enumerate(shots):
        if cancel():
            cache.save(); raise Cancelled()
        p = s.preview_file()
        h = None
        try:
            h = cache.get(p)
            if h is None:
                h = looks.hash_file(p)
                if h: cache.put(p, h)
        except Exception:
            h = None
        out.append((s.id, h))
        if i % 25 == 0:
            progress(i, len(shots))
    cache.save()
    progress(len(shots), len(shots))
    return out


def files_to_copy(shot, what="all"):
    """what: all | jpg | raw. Sidecars (.XMP edits) travel with RAW files."""
    out = []
    for p, size in shot.files:
        e = os.path.splitext(p)[1].upper()
        if what == "jpg" and (e in RAW or e in SIDECAR):
            continue
        if what == "raw" and e not in RAW and e not in SIDECAR:
            continue
        out.append((p, size))
    if not out:                       # e.g. "RAW only" but this shot is JPG-only: copy what exists
        out = list(shot.files)
    return out


def new_folder(base, name):
    name = "".join(c for c in name if c not in '\\/:*?"<>|').strip() or "Client picks"
    path, k = os.path.join(base, name), 2
    while os.path.exists(path):
        path = os.path.join(base, f"{name} ({k})"); k += 1
    os.makedirs(path)
    with open(os.path.join(path, library.OUT_MARK), "w") as f:
        f.write("Made by ClickPick. This folder is skipped when ClickPick searches for photos.\n")
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(os.path.join(path, library.OUT_MARK), 2)   # hidden
        except Exception:
            pass
    return path


def _same_drive(a, b):
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def _identical(a, b, chunk=1 << 20):
    with open(a, "rb") as f, open(b, "rb") as g:
        while True:
            x, y = f.read(chunk), g.read(chunk)
            if x != y:
                return False
            if not x:
                return True


def copy_shots(shots, dest, what="all", progress=lambda done, total, name: None, cancel=lambda: False, owner=None,
               mode="copy"):
    """Copy (or move) every file of the chosen shots into dest. Returns [{file, src, dst, size, status, detail}].
    mode="move" (cut & paste): on the same drive the file is simply moved (instant, nothing is duplicated);
    across drives it is copied, compared byte-for-byte with the original, and only then is the original deleted.
    If anything doesn't check out, the original is kept."""
    jobs = []
    for s in shots:
        for p, size in files_to_copy(s, what):
            jobs.append((s, p, size))
    total = sum(j[2] for j in jobs) or 1
    names, used, done, results = {}, set(), 0, []
    for s, p, size in jobs:
        if cancel():
            raise Cancelled()
        name = os.path.basename(p)
        stem, ext = os.path.splitext(name)
        tag = os.path.basename(s.folder) or "copy"
        if name.upper() in names and names[name.upper()] != s.folder:   # same file name from another folder
            name = f"{stem} ({tag}){ext}"
        # never overwrite: not a file already in the destination, not a name given earlier in this run
        k = 2
        while name.upper() in used or os.path.lexists(os.path.join(dest, name)):
            name = f"{stem} ({tag}){ext}" if k == 2 and name == os.path.basename(p) else f"{stem} ({tag} {k}){ext}"
            k += 1
        names.setdefault(os.path.basename(p).upper(), s.folder)
        used.add(name.upper())
        target = os.path.join(dest, name)
        progress(done, total, name)
        r = dict(file=name, src=p, dst=target, size=size, status="error", detail="")
        try:
            if os.path.lexists(target):                    # appeared since the name was chosen: never overwrite
                raise FileExistsError(target)
            if mode == "move" and _same_drive(p, dest):
                os.rename(p, target)                       # same drive: a real move, nothing to verify
                r.update(status="moved")
            else:
                with open(p, "rb") as src, open(target, "xb") as out:   # 'x': fails rather than overwrite
                    shutil.copyfileobj(src, out, 1 << 20)
                shutil.copystat(p, target)
                if os.path.getsize(target) != size:
                    r.update(detail="size differs after copying")
                elif mode != "move":
                    r.update(status="copied")
                elif not _identical(p, target):
                    r.update(status="kept", detail="copy didn't match the original byte-for-byte - original kept")
                else:
                    try:
                        os.remove(p)
                        r.update(status="moved")
                    except OSError as e:
                        r.update(status="kept", detail=f"copied, but the original couldn't be removed ({e.strerror})")
            if owner and hasattr(os, "chown") and r["status"] != "error":
                try: os.chown(target, *owner)
                except OSError: pass
        except OSError as e:
            r.update(detail=str(e))
        results.append(r)
        done += size
    progress(total, total, "")
    return results


DONE = ("copied", "moved", "kept")


def write_reports(dest, rows, results, missing):
    """'ClickPick report.csv' (every requested item and file) and 'Missing photos.txt' (only if something is missing)."""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(os.path.join(dest, "ClickPick report.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Asked for", "Result", "Copied file", "From"])
        by_src = {r["src"]: r for r in results}
        for row in rows:
            if not row["files"]:
                w.writerow([row["label"], "MISSING - not found", "", ""])
            for src in row["files"]:
                r = by_src.get(src)
                w.writerow([row["label"], (r or {}).get("status", "skipped"), (r or {}).get("file", ""), src])
    if missing:
        with open(os.path.join(dest, "Missing photos.txt"), "w", encoding="utf-8") as f:
            f.write(f"ClickPick - {stamp}\nThese were asked for but not found in the folder that was searched:\n\n")
            f.write("\n".join(missing) + "\n")
