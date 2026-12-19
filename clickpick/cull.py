"""
ClickPick clean-up: find photos that are too bright, too dark, or where someone's eyes are closed, and set them aside
(move them into a folder next to the shoot, or to the Trash). Nothing is ever deleted outright, and set-aside moves
can be undone with "Put everything back".

How the checks work
  Exposure  - a small copy of the photo is measured: overall brightness, and how much of it is pure white (no detail
              left) or pure black. RAW files without a JPG are judged on the preview the camera stored inside them.
  Eyes      - every face is found with OpenCV's YuNet face detector (also finds small faces in group photos), then each
              face is examined by Google's MediaPipe Face Landmarker, which scores how closed each eye is (0..1).
              Measured on the "Closed Eyes in the Wild" research set (2,400 real faces): at the normal setting about
              95% of closed-eye faces are caught and about 4% of open-eye faces are wrongly flagged. Faces that are
              tiny, far in the background or turned away are not judged.
Everything runs on this computer; no photo leaves it.
"""
import datetime, json, os, shutil, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import library
from .library import RAW

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELS = os.path.join(BASE, "clickpick", "models")
YUNET = os.path.join(MODELS, "face_detection_yunet_2023mar.onnx")
LANDMARKER = os.path.join(MODELS, "face_landmarker.task")
SET_ASIDE = "ClickPick - Set aside"
MANIFEST = ".clickpick-moves.json"

# strictness -> thresholds
LEVELS = {
    "relaxed": dict(closed=0.50, maybe=0.40, over_mean=225, over_clip=0.18, dark_mean=32, dark_p90=95),
    "normal":  dict(closed=0.40, maybe=0.30, over_mean=212, over_clip=0.10, dark_mean=45, dark_p90=120),
    "strict":  dict(closed=0.33, maybe=0.25, over_mean=200, over_clip=0.06, dark_mean=58, dark_p90=145),
}
REASONS = {"dark": "Too dark", "bright": "Too bright", "eyes": "Closed eyes"}


class Cancelled(Exception):
    pass


# ------------------------------------------------------------------ images

def load(path, max_side=3200):
    """BGR uint8 image of a photo (RAW: its embedded preview), reduced for speed, with EXIF rotation applied."""
    import cv2
    from .looks import _largest_jpeg
    ext = os.path.splitext(path)[1].upper()
    data = None
    if ext in RAW:
        data = _largest_jpeg(path)
        if data is None:
            return None
    elif ext in (".HEIC", ".HEIF", ".HIF"):
        try:
            from PIL import Image, ImageOps
            im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
            im.thumbnail((max_side, max_side))
            return np.ascontiguousarray(np.asarray(im)[:, :, ::-1])
        except Exception:
            return None
    else:
        with open(path, "rb") as f:
            data = f.read()
    buf = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)           # applies EXIF orientation
    if img is None:
        return None
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    if s < 1:
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    return img


# ------------------------------------------------------------------ exposure

def exposure(img, level="normal"):
    """('bright'|'dark'|None, stats). Measured on a ~600px copy, on perceived brightness."""
    import cv2
    L = LEVELS[level]
    h, w = img.shape[:2]
    s = 600 / max(h, w)
    small = cv2.resize(img, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else img
    y = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    mean = float(y.mean())
    clip_hi = float((y >= 250).mean())
    clip_lo = float((y <= 6).mean())
    p90 = float(np.percentile(y, 90))
    stats = dict(mean=round(mean, 1), white=round(clip_hi * 100, 1), black=round(clip_lo * 100, 1), p90=round(p90))
    if mean >= L["over_mean"] or (clip_hi >= L["over_clip"] and mean >= L["over_mean"] - 45):
        return "bright", stats
    if (mean <= L["dark_mean"] and p90 <= L["dark_p90"]) or mean <= L["dark_mean"] * 0.65:
        return "dark", stats
    return None, stats


# ------------------------------------------------------------------ eyes

_local = threading.local()


def _skip_unused():
    """MediaPipe imports matplotlib (for drawing face outlines) and sounddevice (for its audio tasks) at start-up.
    ClickPick uses neither, and leaves them out of the app to keep the download small; empty stand-ins let the
    import succeed. If they are installed, the real ones are used."""
    import importlib.machinery, importlib.util, types
    for name in ("matplotlib", "matplotlib.pyplot", "sounddevice"):
        top = name.split(".")[0]
        if name in sys.modules:
            continue
        if top in sys.modules or importlib.util.find_spec(top) is None:
            if top in sys.modules and getattr(sys.modules[top], "__clickpick_stub__", False) is False:
                continue                                  # the real package is loaded
            mod = types.ModuleType(name)
            mod.__path__ = []
            mod.__spec__ = importlib.machinery.ModuleSpec(name, None, is_package=True)
            mod.__clickpick_stub__ = True
            sys.modules[name] = mod


def _models():
    """One face detector + landmarker per worker thread (they are not thread-safe)."""
    if not hasattr(_local, "det"):
        _skip_unused()
        import cv2
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision
        _local.cv2, _local.mp = cv2, mp
        _local.det = cv2.FaceDetectorYN.create(YUNET, "", (320, 320), 0.7, 0.3, 300)
        with open(LANDMARKER, "rb") as f:
            buf = f.read()
        _local.lm = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=buf), output_face_blendshapes=True, num_faces=1,
            min_face_detection_confidence=0.3, min_face_presence_confidence=0.3))
    return _local


def eyes_available():
    if not (os.path.exists(YUNET) and os.path.exists(LANDMARKER)):
        return False, "The face models are missing from this copy of ClickPick."
    try:
        _skip_unused()
        import cv2  # noqa: F401
        from mediapipe.tasks.python import vision  # noqa: F401
        return True, ""
    except Exception as e:
        return False, f"Face checking isn't available on this computer ({e})."


def faces(img):
    """[(x, y, w, h, score, eye_dist)] in img coordinates. Detection runs on a copy at most 2048px wide."""
    m = _models()
    cv2 = m.cv2
    h, w = img.shape[:2]
    s = min(1.0, 2048 / max(h, w))
    det_img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img
    m.det.setInputSize((det_img.shape[1], det_img.shape[0]))
    _, out = m.det.detect(det_img)
    res = []
    for r in out if out is not None else []:
        x, y, fw, fh = (r[:4] / s).tolist()
        eye_dist = float(np.hypot(r[4] - r[6], r[5] - r[7]) / s)   # right eye (4,5) to left eye (6,7)
        res.append((x, y, fw, fh, float(r[14]), eye_dist))
    return res


def eye_score(img, box):
    """How closed the eyes are (0 open .. 1 closed) for one face, or None if it can't be judged."""
    m = _models()
    cv2, mp = m.cv2, m.mp
    x, y, fw, fh = box[:4]
    cx, cy, side = x + fw / 2, y + fh / 2, max(fw, fh) * 1.7
    x0, y0 = int(cx - side / 2), int(cy - side / 2)
    x1, y1 = int(cx + side / 2), int(cy + side / 2)
    H, W = img.shape[:2]
    crop = img[max(0, y0):min(H, y1), max(0, x0):min(W, x1)]
    if crop.size == 0:
        return None
    crop = cv2.copyMakeBorder(crop, max(0, -y0), max(0, y1 - H), max(0, -x0), max(0, x1 - W), cv2.BORDER_REPLICATE)
    crop = cv2.resize(crop, (256, 256), interpolation=cv2.INTER_AREA if crop.shape[0] > 256 else cv2.INTER_CUBIC)
    r = m.lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(crop[:, :, ::-1])))
    if not r.face_blendshapes:
        return None
    d = {c.category_name: c.score for c in r.face_blendshapes[0]}
    return round((d["eyeBlinkLeft"] + d["eyeBlinkRight"]) / 2, 3)


def _face_light(img, f):
    import cv2
    x, y, fw, fh = (int(v) for v in f[:4])
    H, W = img.shape[:2]
    crop = img[max(0, y):min(H, y + fh), max(0, x):min(W, x + fw)]
    return float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).mean()) if crop.size else 0.0


def check_eyes(img, level="normal"):
    """('eyes'|'maybe'|None, [face dicts]). A photo is flagged when any judged face has closed eyes.
    Faces are not judged when tiny (< 40 px), much smaller than the main faces (background people), or turned away."""
    L = LEVELS[level]
    fs = faces(img)
    if not fs:
        return None, []
    biggest = max(f[2] for f in fs)
    out, worst = [], 0.0
    for f in sorted(fs, key=lambda f: -f[2]):
        x, y, fw, fh, conf, eye_dist = f
        d = dict(box=[round(x), round(y), round(fw), round(fh)], score=None, note="")
        if fw < 40:
            d["note"] = "too small to judge"
        elif fw < 0.35 * biggest:
            d["note"] = "in the background"
        elif eye_dist < 0.22 * fw:
            d["note"] = "turned away"
        elif not (28 <= _face_light(img, f) <= 228):
            d["note"] = "face too bright or too dark to judge"     # washed-out eyes look 'closed' to the model
        else:
            sc = eye_score(img, f)
            if sc is None:
                d["note"] = "couldn't read the eyes"
            else:
                d["score"] = sc
                worst = max(worst, sc)
        out.append(d)
        if len(out) >= 60:
            break
    status = "eyes" if worst >= L["closed"] else "maybe" if worst >= L["maybe"] else None
    return status, out


# ------------------------------------------------------------------ whole folder

class Cache:
    """Results remembered between runs (keyed by file, size, date, settings)."""
    def __init__(self):
        from .engine import CACHE
        self.path = os.path.join(CACHE, "cull-v1.json")
        try:
            with open(self.path) as f:
                self.d = json.load(f)
        except Exception:
            self.d = {}

    def key(self, p, what):
        st = os.stat(p)
        return f"{p}|{st.st_size}|{int(st.st_mtime)}|{what}"

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.d, f)
            os.replace(tmp, self.path)
        except OSError:
            pass


def analyse(lib, do_exposure=True, do_eyes=True, level="normal", progress=lambda d, t: None, cancel=lambda: False,
            workers=None, kinds=None):
    """Check every photo in a scanned library. Returns {shot_id: result} for every photo checked.
    kinds: which exposure problems to flag - any of {"bright", "dark"}; default both when do_exposure is on."""
    kinds = set(kinds if kinds is not None else (("bright", "dark") if do_exposure else ()))
    do_exposure = bool(kinds)
    shots = [s for s in lib.shots if s.preview_file()]
    cache = Cache()
    what = f"{''.join(sorted(kinds)) or '-'}{int(do_eyes)}{level}"
    results, lock, done = {}, threading.Lock(), [0]

    def one(s):
        if cancel():
            return
        p = s.preview_file()
        try:
            k = cache.key(p, what)
        except OSError:
            return
        r = cache.d.get(k)
        if r is None:
            r = dict(reasons=[], faces=[], stats={}, maybe=False, error="")
            img = load(p)
            if img is None:
                r["error"] = "couldn't open"
            else:
                r["size"] = [img.shape[1], img.shape[0]]
                if do_exposure:
                    e, r["stats"] = exposure(img, level)
                    if e in kinds:
                        r["reasons"].append(e)
                if do_eyes and not r["reasons"]:   # a badly exposed photo is already flagged; its eyes can't be judged
                    try:
                        st, r["faces"] = check_eyes(img, level)
                    except Exception as e:      # keep going; the photo is reported as not checked
                        st, r["eyes_error"] = None, f"{type(e).__name__}: {e}"
                    if st == "eyes":
                        r["reasons"].append("eyes")
                    elif st == "maybe":
                        r["maybe"] = True
            with lock:
                cache.d[k] = r
        with lock:
            results[s.id] = r
            done[0] += 1
            if done[0] % 5 == 0 or done[0] == len(shots):
                progress(done[0], len(shots))
                if done[0] % 200 == 0:
                    cache.save()

    n = workers or max(1, min(4, (os.cpu_count() or 2) - 1))
    with ThreadPoolExecutor(n) as ex:
        list(ex.map(one, shots))
    cache.save()
    if cancel():
        raise Cancelled()
    progress(len(shots), len(shots))
    return results


def primary_reason(r):
    for k in ("dark", "bright", "eyes"):
        if k in r["reasons"]:
            return k
    return "eyes" if r.get("maybe") else None


# ------------------------------------------------------------------ set aside / trash / undo

def set_aside(shots_with_reason, root, progress=lambda d, t, n: None):
    """Move each photo (all its files: RAW, JPG, edits) into <root>/ClickPick - Set aside/<reason>/.
    Same drive -> instant move. Records every move so it can be undone."""
    base = os.path.join(root, SET_ASIDE)
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, library.OUT_MARK), "w") as f:
        f.write("Made by ClickPick. Photos set aside by the clean-up. 'Put everything back' in ClickPick undoes it.\n")
    mpath = os.path.join(base, MANIFEST)
    try:
        with open(mpath) as f:
            manifest = json.load(f)
    except Exception:
        manifest = []
    files = [(s, reason, p) for s, reason in shots_with_reason for p, _ in s.files]
    out = []
    for i, (s, reason, p) in enumerate(files):
        dest_dir = os.path.join(base, REASONS[reason])
        os.makedirs(dest_dir, exist_ok=True)
        name = os.path.basename(p)
        target = os.path.join(dest_dir, name)
        k = 2
        while os.path.exists(target):
            stem, ext = os.path.splitext(name)
            target = os.path.join(dest_dir, f"{stem} ({k}){ext}"); k += 1
        progress(i, len(files), name)
        try:
            shutil.move(p, target)       # rename on the same drive; copy + delete across drives
            manifest.append(dict(src=p, dst=target, reason=reason, at=datetime.datetime.now().isoformat(timespec="seconds")))
            out.append(dict(file=name, status="moved", reason=reason, dst=target))
        except OSError as e:
            out.append(dict(file=name, status="error", reason=reason, detail=str(e)))
        with open(mpath + ".tmp", "w") as f:       # keep the undo list current even if something stops halfway
            json.dump(manifest, f, indent=1)
        os.replace(mpath + ".tmp", mpath)
    progress(len(files), len(files), "")
    return out, base


def to_trash(shots, progress=lambda d, t, n: None):
    """Move each photo's files to the computer's Trash / Recycle Bin (restorable from there)."""
    from send2trash import send2trash
    files = [p for s in shots for p, _ in s.files]
    out = []
    for i, p in enumerate(files):
        progress(i, len(files), os.path.basename(p))
        try:
            send2trash(p)
            out.append(dict(file=os.path.basename(p), status="trashed"))
        except Exception as e:
            out.append(dict(file=os.path.basename(p), status="error", detail=str(e)))
    progress(len(files), len(files), "")
    return out


def undo(root):
    """Put every set-aside photo back where it was. Returns (restored, problems)."""
    base = os.path.join(root, SET_ASIDE)
    mpath = os.path.join(base, MANIFEST)
    try:
        with open(mpath) as f:
            manifest = json.load(f)
    except Exception:
        return 0, ["Nothing to put back in this folder."]
    restored, problems, left = 0, [], []
    for m in reversed(manifest):
        try:
            if not os.path.exists(m["dst"]):
                problems.append(f"{os.path.basename(m['dst'])}: no longer in the set-aside folder"); continue
            if os.path.exists(m["src"]):
                problems.append(f"{os.path.basename(m['src'])}: a file with that name is back in the original place"); left.append(m); continue
            os.makedirs(os.path.dirname(m["src"]), exist_ok=True)
            shutil.move(m["dst"], m["src"])
            restored += 1
        except OSError as e:
            problems.append(f"{os.path.basename(m['src'])}: {e}"); left.append(m)
    if left:
        with open(mpath, "w") as f:
            json.dump(list(reversed(left)), f, indent=1)
    else:
        try:
            os.remove(mpath)
            os.remove(os.path.join(base, library.OUT_MARK))
            for d in sorted((os.path.join(base, x) for x in os.listdir(base)), reverse=True):
                if os.path.isdir(d) and not os.listdir(d):
                    os.rmdir(d)
            if not os.listdir(base):
                os.rmdir(base)
        except OSError:
            pass
    return restored, problems


def has_undo(root):
    return os.path.exists(os.path.join(root, SET_ASIDE, MANIFEST))
