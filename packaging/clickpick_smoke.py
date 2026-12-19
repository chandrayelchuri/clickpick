"""Smoke test of the PACKAGED app's clean-up: a folder with a closed-eye group photo, a dark and a bright photo.
Usage: python packaging/clickpick_smoke.py PORT TOKEN   (needs CEW_DIR with real faces)"""
import glob, json, os, sys, tempfile, time, urllib.request
import cv2, numpy as np
port, tok = sys.argv[1], sys.argv[2]
B = f"http://127.0.0.1:{port}"


def call(path, body=None):
    req = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-Token": tok, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


cew = os.environ["CEW_DIR"]
op = sorted(glob.glob(os.path.join(cew, "OpenFace", "*")))[:4]; cl = sorted(glob.glob(os.path.join(cew, "ClosedFace", "*")))[:1]
assert len(op) == 4 and len(cl) == 1, f"test faces not found in {cew}"
d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "DCIM"))
g = cv2.GaussianBlur((np.random.default_rng(1).random((1400, 2200, 3)) * 60 + 90).astype(np.uint8), (0, 0), 20)
for i, f in enumerate(op + cl):
    g[500:720, 120 + i * 400:340 + i * 400] = cv2.resize(cv2.imread(f), (220, 220), interpolation=cv2.INTER_CUBIC)
cv2.imwrite(os.path.join(d, "DCIM", "DSC00001.JPG"), g)
cv2.imwrite(os.path.join(d, "DCIM", "DSC00002.JPG"), (g * 0.1).astype(np.uint8))
cv2.imwrite(os.path.join(d, "DCIM", "DSC00003.JPG"), np.clip(g.astype(np.float32) * 2.8 + 50, 0, 255).astype(np.uint8))
info = call("/api/info"); print("eyes available:", info["eyes"], info.get("eyes_note"))
assert info["eyes"], info
t = time.time()
call("/api/clean/start", dict(folder=d, exposure=True, eyes=True, level="normal"))
while True:
    j = call("/api/job")
    if not j["running"]: break
    time.sleep(1)
print("job:", j["msg"], j["error"] or "", f"{time.time() - t:.1f}s")
assert not j["error"], j["error"]
every = {it["name"]: it for it in call("/api/clean/results?all=1")["items"]}
for n, it in sorted(every.items()):
    print(n, it["reasons"], "faces:", [(f["score"], f["note"]) for f in it["faces"]], it.get("error"), it.get("eyes_error"))
items = {it["name"]: it for it in call("/api/clean/results")["items"]}
print({k: v["reasons"] for k, v in items.items()})
assert items["DSC00001"]["reasons"] == ["eyes"] and items["DSC00002"]["reasons"] == ["dark"] and items["DSC00003"]["reasons"] == ["bright"]
call("/api/clean/apply", dict(picks={v["id"]: v["primary"] for v in items.values()}, action="aside"))
while call("/api/job")["running"]: time.sleep(0.5)
assert sorted(os.listdir(os.path.join(d, "ClickPick - Set aside"))) == [".clickpick", ".clickpick-moves.json", "Closed eyes", "Too bright", "Too dark"]
call("/api/clean/undo", dict(folder=d))
while call("/api/job")["running"]: time.sleep(0.5)
assert sorted(os.listdir(os.path.join(d, "DCIM"))) == ["DSC00001.JPG", "DSC00002.JPG", "DSC00003.JPG"]


def run(**checks):
    call("/api/clean/start", dict(folder=d, level="normal", **checks))
    while True:
        j = call("/api/job")
        if not j["running"]: break
        time.sleep(0.5)
    assert not j["error"], j["error"]
    return {it["name"]: it["reasons"] for it in call("/api/clean/results")["items"]}


assert run(eyes=True, dark=True) == {"DSC00001": ["eyes"], "DSC00002": ["dark"]}          # bright not ticked
assert run(bright=True) == {"DSC00003": ["bright"]}
assert run(bright=True, dark=True) == {"DSC00002": ["dark"], "DSC00003": ["bright"]}
print("PASS packaged app: closed eyes, too dark, too bright found; set aside and put back; any combination of checks")
