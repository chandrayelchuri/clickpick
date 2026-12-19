"""
ClickPick local app server. Listens on 127.0.0.1 only; every API call needs the random session token and a
local Host header. Runs as the normal user - no admin rights needed. Source photos are only ever read.
"""
import argparse, io, json, os, secrets, shutil, subprocess, sys, tempfile, threading, time, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, cull, engine, library, looks, ocr, select

BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATIC = os.path.join(BASE, "clickpick", "static")
UPLOADS = tempfile.mkdtemp(prefix="clickpick-")
LAST_PING = [time.time()]
IMG_EXT = {".JPG", ".JPEG", ".PNG", ".HEIC", ".HEIF", ".WEBP", ".TIF", ".TIFF", ".BMP", ".GIF"}


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.lib = None            # library.Library
        self.hashes = None         # [(shot_id, hashes)]
        self.uploads = {}          # id -> dict(path, name, kind, text, numbers, status)
        self.rows = []             # last "find" result
        self.clean = dict(lib=None, results={}, root="", checks={})   # clean-up (exposure / closed eyes)
        self.cancel = False
        self.job = dict(kind=None, running=False, pct=0, msg="", error=None, t0=0, t1=0, result=None)

    def set(self, **kw):
        with self.lock:
            if kw.get("running") is False:
                kw.setdefault("t1", time.time())
            self.job.update(kw)

    def shot(self, sid):
        return next((s for s in (self.lib.shots if self.lib else []) if s.id == sid), None)


S = State()


def run_bg(kind, fn, *a):
    if S.job["running"]:
        raise RuntimeError("Busy - wait for the current step to finish")
    S.cancel = False
    S.set(kind=kind, running=True, pct=0, msg="Starting...", error=None, t0=time.time(), t1=0, result=None)

    def go():
        try:
            fn(*a)
        except engine.Cancelled:
            S.set(running=False, msg="Stopped.")
        except Exception as e:
            traceback.print_exc()
            S.set(running=False, error=str(e))
    threading.Thread(target=go, daemon=True).start()


# ------------------------------------------------------------------ steps

def do_scan(folder):
    lib = library.Library(folder)
    S.set(msg="Looking through the folder...")
    lib.scan(progress=lambda n: S.set(msg=f"Looking through the folder... {n:,} files so far"), cancel=lambda: S.cancel)
    S.lib, S.hashes = lib, None
    folders = len({s.folder for s in lib.shots})
    S.set(running=False, pct=100, msg=f"{len(lib.shots):,} photos and videos in {folders:,} folder{'s' * (folders != 1)}",
          result=dict(shots=len(lib.shots), files=lib.files, folders=folders, root=lib.root))


def read_upload(uid):
    u = S.uploads[uid]
    try:
        text = ocr.read_text(u["path"])
        nums = select.parse(text, from_ocr=True)
        u.update(text=text, numbers=[w.label for w in nums], status="read")
        # a picture full of text with photo numbers is a list; otherwise it is a photo to find by look
        u["kind"] = "list" if nums else "photo"
    except ocr.Unavailable as e:
        u.update(text="", numbers=[], status="read", kind="photo", note=str(e))
    except Exception as e:
        traceback.print_exc()
        u.update(text="", numbers=[], status="read", kind="photo", note=f"Couldn't read text: {e}")


def do_find(text, photo_ids):
    lib = S.lib
    rows = []
    for row in library.match(lib, select.parse(text)):
        w = row["want"]
        shots = row["shots"]
        # same number in several places (a backup copy, a second card): pre-tick the one with the most versions
        # several matches: pre-tick one only when it's clearly the one (exact whole number, then most versions)
        best = max(shots, key=lambda s: (s.num == w.num, len(s.files), s.mtime)) if shots else None
        exact = [s for s in shots if s.num == w.num]
        pick = [best.id] if best and (len(shots) == 1 or exact) else []
        rows.append(dict(id=f"r{len(rows)}", source="number", label=w.label, status=row["status"], how=row["how"],
                         more=row["more"], shots=[s.id for s in shots], pick=pick))
    photos = [S.uploads[i] for i in photo_ids if i in S.uploads]
    if photos:
        if S.hashes is None:
            S.set(msg="Comparing looks: reading every photo in the folder once (remembered for next time)...")
            S.hashes = engine.hash_library(lib, progress=lambda d, t: S.set(
                pct=100 * d / max(t, 1), msg=f"Comparing looks: {d:,} of {t:,} photos"), cancel=lambda: S.cancel)
        for u in photos:
            q = looks.query_hashes(u["path"])
            best, d, second, top = looks.best_matches(q, S.hashes) if q else (None, 999, 999, [])
            v = looks.verdict(d, second) if best else "none"
            status = {"match": "found", "check": "check", "none": "missing"}[v]
            cands = top[:3] if v == "check" else ([best] if v == "match" else [])
            rows.append(dict(id=f"r{len(rows)}", source="photo", upload=u["id"], label=u["name"], status=status,
                             shots=cands, pick=cands if v == "match" else [], distance=d))
    S.rows = rows
    n = {k: sum(1 for r in rows if r["status"] == k) for k in ("found", "several", "check", "missing")}
    S.set(running=False, pct=100, result=dict(rows=len(rows), **n),
          msg=f"{n['found'] + n['several']} found, {n['check']} to check, {n['missing']} missing")


def do_copy(picks, what, base, name, mode="copy"):
    shots = []
    seen = set()
    for rid, sids in picks.items():
        for sid in sids:
            s = S.shot(sid)
            if s and sid not in seen:
                seen.add(sid); shots.append(s)
    dest = engine.new_folder(base, name)
    t0 = time.time()

    def prog(done, total, fname):
        S.set(pct=100 * done / total, msg=(f"Moving {fname}" if mode == "move" else f"Copying {fname}") if fname else "Finishing...",
              done=done, total=total, elapsed=time.time() - t0)
    results = engine.copy_shots(shots, dest, what, progress=prog, cancel=lambda: S.cancel, mode=mode)
    other = {"jpg": "JPG", "raw": "RAW"}.get(what)
    notes = []
    if other:
        lack = [s.stem for s in shots if not any(
            (os.path.splitext(p)[1].upper() in library.RAW) == (what == "raw") for p, _ in s.files)]
        if lack:
            notes.append(f"{len(lack)} had no {other} version, so the file that exists was copied instead: "
                         + ", ".join(lack[:30]) + ("..." if len(lack) > 30 else ""))
    copied_src = {r["src"] for r in results if r["status"] in engine.DONE}
    report_rows, missing = [], []
    for r in S.rows:
        chosen = picks.get(r["id"], [])
        files = [p for sid in chosen for p, _ in (S.shot(sid).files if S.shot(sid) else [])]
        if not chosen:
            missing.append(r["label"] + ("" if r["status"] == "missing" else "  (not ticked)"))
        report_rows.append(dict(label=r["label"], files=[f for f in files if f in copied_src] or files))
    engine.write_reports(dest, report_rows, results, missing)
    errors = [r for r in results if r["status"] not in engine.DONE or r["status"] == "kept"]
    ok = sum(1 for r in results if r["status"] in engine.DONE)
    verb = "Moved" if mode == "move" else "Copied"
    if mode == "move":   # the moved photos are no longer where they were: look through the folder again
        try:
            S.lib.scan(); S.hashes = None
        except Exception:
            traceback.print_exc()
        S.rows = []
    S.set(running=False, pct=100, msg=f"{verb} {len(shots)} photo{'s' * (len(shots) != 1)} ({ok} files) into {os.path.basename(dest)}",
          result=dict(dest=dest, photos=len(shots), files=ok, errors=errors[:50], missing=missing, notes=notes, mode=mode,
                      kept=sum(1 for r in results if r["status"] == "kept")))


def do_clean(folder, kinds, do_eyes, level):
    do_exp = bool(kinds)
    lib = library.Library(folder)
    S.set(msg="Looking through the folder...")
    lib.scan(progress=lambda n: S.set(msg=f"Looking through the folder... {n:,} files"), cancel=lambda: S.cancel)
    t0 = time.time()
    what = " and ".join(x for x, on in (("brightness" if len(kinds) == 2 else "too bright" if "bright" in kinds else "too dark", do_exp),
                                       ("eyes", do_eyes)) if on)

    def prog(d, t):
        el = time.time() - t0
        S.set(pct=100 * d / max(t, 1), done=d, total=t,
              msg=f"Checking {what}: {d:,} of {t:,} photos" + (f" - about {max(1, round(el / d * (t - d) / 60))} min left" if d > 10 and t - d > 20 else ""))
    res = cull.analyse(lib, do_exp, do_eyes, level, progress=prog, cancel=lambda: S.cancel, kinds=kinds)
    S.clean = dict(lib=lib, results=res, root=lib.root, checks=dict(bright="bright" in kinds, dark="dark" in kinds,
                                                                     eyes=do_eyes, level=level))
    n = {k: sum(1 for r in res.values() if k in r["reasons"]) for k in ("bright", "dark", "eyes")}
    maybe = sum(1 for r in res.values() if r.get("maybe") and not r["reasons"])
    S.set(running=False, pct=100, result=dict(checked=len(res), maybe=maybe, **n),
          msg=f"Checked {len(res):,} photos: " + ", ".join(t for t, on in ((f"{n['eyes']} closed eyes", do_eyes),
                (f"{n['bright']} too bright", "bright" in kinds), (f"{n['dark']} too dark", "dark" in kinds)) if on)
              + (f", {maybe} to check" if maybe else ""))


def clean_shot(sid):
    lib = S.clean.get("lib")
    return next((s for s in (lib.shots if lib else []) if s.id == sid), None)


def do_clean_apply(picks, action):
    shots = [(clean_shot(sid), reason) for sid, reason in picks.items()]
    shots = [(s, r if r in cull.REASONS else "eyes") for s, r in shots if s]
    prog = lambda d, t, n: S.set(pct=100 * d / max(t, 1), msg=f"Moving {n}" if n else "Finishing...")
    if action == "trash":
        out = cull.to_trash([s for s, _ in shots], progress=prog)
        dest = ""
    else:
        out, dest = cull.set_aside(shots, S.clean["root"], progress=prog)
    errors = [o for o in out if o["status"] == "error"]
    for s, _ in shots:                       # those photos are gone from the list
        S.clean["results"].pop(s.id, None)
    S.set(running=False, pct=100, result=dict(action=action, photos=len(shots), files=len(out) - len(errors), dest=dest,
                                              errors=errors[:50], undo=cull.has_undo(S.clean["root"])),
          msg=("Moved {n} photo{s} to the Trash" if action == "trash" else "Set aside {n} photo{s}").format(
              n=len(shots), s="s" * (len(shots) != 1)))


def do_clean_undo(root):
    n, problems = cull.undo(root)
    S.clean["results"] = {}
    S.set(running=False, pct=100, result=dict(restored=n, problems=problems[:50]),
          msg=f"Put back {n} file{'s' * (n != 1)} where they were")


# ------------------------------------------------------------------ helpers

def drive_roots():
    out = []
    if sys.platform == "darwin":
        for n in sorted(os.listdir("/Volumes")) if os.path.isdir("/Volumes") else []:
            p = os.path.join("/Volumes", n)
            if os.path.ismount(p) and os.path.realpath(p) != "/":
                out.append(p)
    elif sys.platform == "win32":
        import string
        out = [f"{L}:\\" for L in string.ascii_uppercase if os.path.isdir(f"{L}:\\")]
    return out


def places():
    home = os.path.expanduser("~")
    res = []
    for label, p in [("Pictures", os.path.join(home, "Pictures")), ("Desktop", os.path.join(home, "Desktop")),
                     ("Downloads", os.path.join(home, "Downloads"))] + [(os.path.basename(r.rstrip("\\/")) or r, r) for r in drive_roots()]:
        if os.path.isdir(p):
            res.append(dict(label=label, path=p))
    return res


def pick_folder(start):
    try:
        import webview
        if webview.windows:
            kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
            r = webview.windows[0].create_file_dialog(kind, directory=start or os.path.expanduser("~"))
            return (r[0] if isinstance(r, (list, tuple)) and r else (r or "")).rstrip("/\\") or ""
    except Exception:
        traceback.print_exc()
    if sys.platform == "darwin":
        r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose the folder with the photos")'],
                           capture_output=True, text=True, timeout=600)
        return r.stdout.strip().rstrip("/") if r.returncode == 0 else ""
    return ""


def thumb(path, size=360):
    im = looks.open_image(path, small=size // 2)
    if im is None:
        return None
    im.thumbnail((size, size))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=82)
    return b.getvalue()


def open_path(p):
    if sys.platform == "darwin":
        subprocess.Popen(["open", p])
    elif sys.platform == "win32":
        os.startfile(p)
    else:
        subprocess.Popen(["xdg-open", p])


def shot_dict(s, root=None):
    root = root or (S.lib.root if S.lib else None)
    return dict(id=s.id, name=s.stem, folder=s.folder, rel=os.path.relpath(s.folder, root) if root else s.folder,
                kinds=s.kinds(), size=s.size, files=[os.path.basename(p) for p, _ in s.files],
                date=time.strftime("%Y-%m-%d %H:%M", time.localtime(s.mtime)), thumb=bool(s.preview_file()))


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    token = ""
    port = 0

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                    "script-src 'self' 'unsafe-inline'; img-src 'self' blob: data:")
        self.end_headers()
        self.wfile.write(data)

    def _guard(self, api=True):
        if self.headers.get("Host", "") not in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            self._send(403, {"error": "forbidden host"}); return False
        if api and not secrets.compare_digest(self.headers.get("X-Token", ""), self.token):
            self._send(403, {"error": "bad token"}); return False
        return True

    def _q(self):
        from urllib.parse import parse_qs, urlparse
        return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            if not self._guard(api=False): return
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if not path.startswith("/api/") or not self._guard():
            return
        LAST_PING[0] = time.time()
        q = self._q()
        if path == "/api/info":
            ok, why = cull.eyes_available()
            return self._send(200, dict(version=__version__, places=places(), platform=sys.platform, eyes=ok, eyes_note=why))
        if path == "/api/ping":
            return self._send(200, {"ok": True})
        if path == "/api/job":
            with S.lock:
                j = dict(S.job)
            j["elapsed"] = round((j.get("t1") or time.time()) - j["t0"], 1) if j.get("t0") else 0
            return self._send(200, j)
        if path == "/api/uploads":
            return self._send(200, [{k: v for k, v in u.items() if k != "path"} for u in S.uploads.values()])
        if path == "/api/rows":
            shots = {}
            for r in S.rows:
                for sid in r["shots"]:
                    s = S.shot(sid)
                    if s: shots[sid] = shot_dict(s)
            return self._send(200, dict(rows=S.rows, shots=shots))
        if path == "/api/clean/results":
            res, out = S.clean.get("results") or {}, []
            show_all = q.get("all") == "1"      # diagnostics: every checked photo, with what was seen in it
            for sid, r in res.items():
                if not show_all and not r["reasons"] and not r.get("maybe"):
                    continue
                sh = clean_shot(sid)
                if not sh:
                    continue
                d = shot_dict(sh, S.clean.get("root"))
                d.update(reasons=r["reasons"], maybe=bool(r.get("maybe")) and not r["reasons"], stats=r.get("stats", {}),
                         faces=[dict(i=i, score=f["score"], note=f["note"]) for i, f in enumerate(r.get("faces", []))],
                         error=r.get("error", ""), eyes_error=r.get("eyes_error", ""),
                         primary=cull.primary_reason(r))
                out.append(d)
            out.sort(key=lambda d: (d["rel"], d["name"]))
            return self._send(200, dict(items=out, checked=len(res), root=S.clean.get("root", ""),
                                        undo=bool(S.clean.get("root")) and cull.has_undo(S.clean["root"])))
        if path == "/api/clean/face":
            sh = clean_shot(q.get("id", ""))
            r = (S.clean.get("results") or {}).get(q.get("id", ""))
            try:
                f = r["faces"][int(q.get("i", 0))]
                img = cull.load(sh.preview_file())
                x, y, w, h = f["box"]
                if r.get("size") and img is not None and r["size"][0] != img.shape[1]:
                    k = img.shape[1] / r["size"][0]; x, y, w, h = x * k, y * k, w * k, h * k
                import cv2
                cx, cy, side = x + w / 2, y + h * 0.45, max(w, h) * 1.25
                H, W = img.shape[:2]
                x0, y0 = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
                crop = img[y0:int(min(H, cy + side / 2)), x0:int(min(W, cx + side / 2))]
                crop = cv2.resize(crop, (220, 220), interpolation=cv2.INTER_AREA if crop.shape[0] > 220 else cv2.INTER_CUBIC)
                ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
                return self._send(200, buf.tobytes(), "image/jpeg")
            except Exception:
                return self._send(404, {"error": "no face picture"})
        if path == "/api/clean/undoable":
            folder = os.path.abspath(os.path.expanduser(q.get("folder", "")))
            return self._send(200, {"undo": bool(q.get("folder")) and cull.has_undo(folder)})
        if path == "/api/thumb":
            p = None
            if q.get("shot"):
                s = S.shot(q["shot"]); p = s.preview_file() if s else None
            elif q.get("cshot"):
                s = clean_shot(q["cshot"]); p = s.preview_file() if s else None
            elif q.get("up") in S.uploads:
                p = S.uploads[q["up"]]["path"]
            if not p:
                return self._send(404, {"error": "no picture"})
            try:
                data = thumb(p, 720 if q.get("big") else 360)
            except Exception:
                data = None
            return self._send(200, data, "image/jpeg") if data else self._send(404, {"error": "no picture"})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if not self._guard():
            return
        LAST_PING[0] = time.time()
        n = int(self.headers.get("Content-Length") or 0)
        if path == "/api/upload":
            if n > 60 << 20:
                return self._send(413, {"error": "Picture is too large (60 MB max)"})
            from urllib.parse import unquote
            name = os.path.basename(unquote(self.headers.get("X-Filename", "picture.jpg")))[:120] or "picture.jpg"
            ext = os.path.splitext(name)[1].upper()
            if ext not in IMG_EXT:
                return self._send(400, {"error": f"{name}: please drop a picture (JPG, PNG, HEIC, screenshot)"})
            uid = f"u{len(S.uploads)}"
            p = os.path.join(UPLOADS, uid + ext.lower())
            with open(p, "wb") as f:
                f.write(self.rfile.read(n))
            S.uploads[uid] = dict(id=uid, name=name, path=p, status="reading", kind=None, numbers=[], text="")
            threading.Thread(target=read_upload, args=(uid,), daemon=True).start()
            return self._send(200, {"id": uid})
        b = json.loads(self.rfile.read(min(n, 4 << 20)) or b"{}")
        try:
            if path == "/api/pickfolder":
                return self._send(200, {"path": pick_folder(b.get("start"))})
            if path == "/api/scan":
                folder = os.path.abspath(os.path.expanduser(b.get("folder") or ""))
                if not os.path.isdir(folder):
                    return self._send(400, {"error": "That folder doesn't exist"})
                run_bg("scan", do_scan, folder)
                return self._send(200, {"ok": True})
            if path == "/api/parse":
                return self._send(200, [w.as_dict() for w in select.parse(b.get("text", ""))])
            if path == "/api/setkind":
                u = S.uploads.get(b.get("id"))
                if u: u["kind"] = "list" if b.get("kind") == "list" else "photo"
                return self._send(200, {"ok": True})
            if path == "/api/remove":
                S.uploads.pop(b.get("id"), None)
                return self._send(200, {"ok": True})
            if path == "/api/find":
                if not S.lib:
                    return self._send(400, {"error": "Choose the folder with the photos first"})
                run_bg("find", do_find, b.get("text", ""), b.get("photos", []))
                return self._send(200, {"ok": True})
            if path == "/api/copy":
                if not S.rows:
                    return self._send(400, {"error": "Find the photos first"})
                base = os.path.abspath(os.path.expanduser(b.get("base") or (S.lib.root if S.lib else "")))
                if not os.path.isdir(base):
                    return self._send(400, {"error": "The place to create the new folder doesn't exist"})
                picks = {k: list(v) for k, v in (b.get("picks") or {}).items()}
                need = sum(sz for sids in picks.values() for sid in sids if S.shot(sid)
                           for _, sz in engine.files_to_copy(S.shot(sid), b.get("what", "all")))
                free = shutil.disk_usage(base).free
                mode = "move" if b.get("mode") == "move" else "copy"
                if mode == "move":   # moving within the same drive needs no extra space
                    try:
                        same = all(os.stat(p).st_dev == os.stat(base).st_dev
                                   for sids in picks.values() for sid in sids if S.shot(sid) for p, _ in S.shot(sid).files)
                    except OSError:
                        same = False
                    if same:
                        need = 0
                if need + (100 << 20) > free:
                    return self._send(400, {"error": f"Not enough free space there: needs {need/1e9:.1f} GB, "
                                                     f"{free/1e9:.1f} GB free. Choose another place for the new folder."})
                run_bg("copy", do_copy, picks, b.get("what", "all"), base, b.get("name") or "Client picks", mode)
                return self._send(200, {"ok": True})
            if path == "/api/clean/start":
                folder = os.path.abspath(os.path.expanduser(b.get("folder") or ""))
                if not os.path.isdir(folder):
                    return self._send(400, {"error": "That folder doesn't exist"})
                kinds = tuple(k for k in ("bright", "dark") if b.get(k) or b.get("exposure"))   # "exposure" = both
                do_eyes = bool(b.get("eyes"))
                if not (kinds or do_eyes):
                    return self._send(400, {"error": "Choose at least one check"})
                if do_eyes:
                    ok, why = cull.eyes_available()
                    if not ok:
                        return self._send(400, {"error": why})
                level = b.get("level") if b.get("level") in cull.LEVELS else "normal"
                run_bg("clean", do_clean, folder, kinds, do_eyes, level)
                return self._send(200, {"ok": True})
            if path == "/api/clean/apply":
                picks = {k: v for k, v in (b.get("picks") or {}).items() if clean_shot(k)}
                if not picks:
                    return self._send(400, {"error": "Tick at least one photo"})
                action = "trash" if b.get("action") == "trash" else "aside"
                run_bg("clean-apply", do_clean_apply, picks, action)
                return self._send(200, {"ok": True})
            if path == "/api/clean/undo":
                folder = os.path.abspath(os.path.expanduser(b.get("folder") or S.clean.get("root") or ""))
                if not cull.has_undo(folder):
                    return self._send(400, {"error": "Nothing was set aside in this folder"})
                run_bg("clean-undo", do_clean_undo, folder)
                return self._send(200, {"ok": True})
            if path == "/api/cancel":
                S.cancel = True
                return self._send(200, {"ok": True})
            if path == "/api/open":
                p = b.get("path", "")
                if p and os.path.exists(p):
                    open_path(p)
                return self._send(200, {"ok": True})
            if path == "/api/quit":
                self._send(200, {"ok": True})
                threading.Thread(target=shutdown, daemon=True).start()
                return
        except RuntimeError as e:
            return self._send(409, {"error": str(e)})
        return self._send(404, {"error": "not found"})


def shutdown():
    shutil.rmtree(UPLOADS, ignore_errors=True)
    os._exit(0)


def start(port=0, url_file=None, idle_exit=900):
    Handler.token = secrets.token_urlsafe(24)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    Handler.port = srv.server_address[1]
    url = f"http://127.0.0.1:{Handler.port}/#{Handler.token}"
    if url_file:
        with open(url_file, "w") as f:
            f.write(url)

    def watchdog():
        while True:
            time.sleep(30)
            if not S.job["running"] and idle_exit and time.time() - LAST_PING[0] > idle_exit:
                shutdown()
    threading.Thread(target=watchdog, daemon=True).start()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return url


def main(argv=None):
    ap = argparse.ArgumentParser(prog="clickpick")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--url-file")
    ap.add_argument("--idle-exit", type=int, default=900)
    a = ap.parse_args(argv)
    url = start(a.port, a.url_file, a.idle_exit)
    print(f"ClickPick {__version__} is running: {url}", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        shutdown()


if __name__ == "__main__":
    main()
