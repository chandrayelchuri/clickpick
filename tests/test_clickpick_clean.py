"""
ClickPick clean-up: exposure checks, closed-eye checks, set aside -> put back, Trash.
The closed-eye quality gate uses real faces from the "Closed Eyes in the Wild" research set when it is available
(set CEW_DIR to the folder holding OpenFace/ and ClosedFace/); CI downloads it, local runs skip it if absent.
Run: python -m tests.test_clickpick_clean
"""
import glob, os, random, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2, numpy as np
from clickpick import cull, library


def scene(seed):
    r = np.random.default_rng(seed)
    img = cv2.GaussianBlur((r.random((1200, 1800, 3)) * 150 + 50).astype(np.uint8), (0, 0), 18)
    for _ in range(30):
        c = tuple(int(x) for x in r.integers(0, 255, 3))
        cv2.circle(img, (int(r.integers(0, 1800)), int(r.integers(0, 1200))), int(r.integers(30, 200)), c, -1)
    return img


def test_exposure():
    good = scene(1)
    assert cull.exposure(good)[0] is None
    assert cull.exposure((good * 0.12).astype(np.uint8))[0] == "dark"                          # ~3 stops under
    assert cull.exposure(np.clip(good.astype(np.float32) * 2.6 + 40, 0, 255).astype(np.uint8))[0] == "bright"
    night = (good * 0.35).astype(np.uint8); cv2.rectangle(night, (700, 400), (1100, 800), (235, 235, 250), -1)
    assert cull.exposure(night)[0] is None                                                     # dark scene, lit subject
    assert cull.exposure((good * 0.3).astype(np.uint8), "strict")[0] == "dark"
    assert cull.exposure((good * 0.3).astype(np.uint8), "relaxed")[0] is None
    print("PASS exposure: dark, bright, night scene with a lit subject kept, strictness levels")


def test_choose_checks():
    """Each problem is flagged only when its box is ticked, in any combination."""
    d = tempfile.mkdtemp(); root = os.path.join(d, "Shoot"); os.makedirs(root)
    good = scene(3)
    imgs = dict(good=good, dark=(good * 0.12).astype(np.uint8),
                bright=np.clip(good.astype(np.float32) * 2.6 + 40, 0, 255).astype(np.uint8))
    stems = {}
    for n, (k, im) in enumerate(imgs.items(), 1):
        cv2.imwrite(os.path.join(root, f"DSC0000{n}.JPG"), im); stems[f"DSC0000{n}"] = k
    lib = library.Library(root).scan()
    name = {s.id: stems[s.stem] for s in lib.shots}
    assert len(name) == 3
    for kinds, want in ((("bright", "dark"), {"bright": ["bright"], "dark": ["dark"]}),
                        (("bright",), {"bright": ["bright"]}), (("dark",), {"dark": ["dark"]}), ((), {})):
        res = cull.analyse(lib, do_eyes=False, kinds=kinds, workers=1)
        got = {name[i]: r["reasons"] for i, r in res.items() if r["reasons"]}
        assert got == want, (kinds, got)
    assert {name[i]: r["reasons"] for i, r in cull.analyse(lib, True, False, workers=1).items() if r["reasons"]} == \
        {"bright": ["bright"], "dark": ["dark"]}                                  # old "exposure" switch = both
    shutil.rmtree(d)
    print("PASS choose checks: too bright / too dark / both / neither flagged only when ticked")


def test_set_aside_and_undo():
    d = tempfile.mkdtemp(); root = os.path.join(d, "Shoot")
    for sub in ("DCIM/100MSDCF", "DCIM/101MSDCF"):
        os.makedirs(os.path.join(root, sub))
    for n in range(1, 6):
        for ext in (".JPG", ".ARW"):
            with open(f"{root}/DCIM/100MSDCF/DSC0000{n}{ext}", "wb") as f: f.write(os.urandom(500 + n))
    with open(f"{root}/DCIM/101MSDCF/DSC00001.JPG", "wb") as f: f.write(b"other card")   # same name, other folder
    before = {p: open(p, "rb").read() for p in glob.glob(root + "/**/*.*", recursive=True)}
    lib = library.Library(root).scan()
    pick = [(s, r) for s, r in zip(sorted(lib.shots, key=lambda s: (s.folder, s.stem)), ["eyes", "dark", "bright", "eyes", None, "eyes"]) if r]
    out, base = cull.set_aside(pick, root)
    assert all(o["status"] == "moved" for o in out) and len(out) == 9, out
    assert sorted(os.listdir(os.path.join(base, "Closed eyes"))) == ["DSC00001 (2).JPG", "DSC00001.ARW", "DSC00001.JPG", "DSC00004.ARW", "DSC00004.JPG"]
    assert len(library.Library(root).scan().shots) == 1                     # set-aside folder is skipped by searches
    n, problems = cull.undo(root)
    assert n == 9 and not problems, (n, problems)
    after = {p: open(p, "rb").read() for p in glob.glob(root + "/**/*.*", recursive=True)}
    assert before == after, "every file is back, byte for byte"
    assert not os.path.exists(base) and not cull.has_undo(root)
    shutil.rmtree(d)
    print("PASS set aside: RAW+JPG together, sorted by reason, name clashes, skipped by searches; put back byte-for-byte")


def test_trash():
    import send2trash
    d = tempfile.mkdtemp(); bin_ = os.path.join(d, "Trash"); os.makedirs(bin_)
    root = os.path.join(d, "S"); os.makedirs(root)
    for ext in (".JPG", ".ARW"):
        open(os.path.join(root, "IMG_0001" + ext), "wb").write(b"x")
    real = send2trash.send2trash
    send2trash.send2trash = lambda p: shutil.move(p, os.path.join(bin_, os.path.basename(p)))
    try:
        out = cull.to_trash(library.Library(root).scan().shots)
    finally:
        send2trash.send2trash = real
    assert [o["status"] for o in out] == ["trashed", "trashed"] and sorted(os.listdir(bin_)) == ["IMG_0001.ARW", "IMG_0001.JPG"]
    shutil.rmtree(d)
    print("PASS trash: all files of the photo go to the Trash")


def test_eyes():
    ok, why = cull.eyes_available()
    if not ok:
        print("SKIP eyes:", why); return
    cew = os.environ.get("CEW_DIR")
    if not cew:
        print("SKIP eyes quality gate: CEW_DIR not set"); return
    assert os.path.isdir(cew), f"CEW_DIR does not exist: {cew}"
    rnd = random.Random(7)
    O = rnd.sample(sorted(glob.glob(os.path.join(cew, "OpenFace", "*"))), 300)
    C = rnd.sample(sorted(glob.glob(os.path.join(cew, "ClosedFace", "*"))), 300)
    T = cull.LEVELS["normal"]["closed"]

    def judged(files):
        res = []
        for f in files:   # each face on its own, as a "photo" with some surroundings
            face = cv2.resize(cv2.imread(f), (220, 220), interpolation=cv2.INTER_CUBIC)
            img = cv2.copyMakeBorder(face, 160, 160, 220, 220, cv2.BORDER_REPLICATE)
            st, fs = cull.check_eyes(img)
            sc = [x["score"] for x in fs if x["score"] is not None]
            res.append(max(sc) if sc else None)
        return res
    o, c = judged(O), judged(C)
    o_seen = [x for x in o if x is not None]; c_seen = [x for x in c if x is not None]
    wrong = sum(x >= T for x in o_seen) / len(o_seen); caught = sum(x >= T for x in c_seen) / len(c_seen)
    print(f"eyes on {len(O)}+{len(C)} real faces: faces judged {len(o_seen)}/{len(O)} open, {len(c_seen)}/{len(C)} closed; "
          f"closed caught {caught*100:.1f}%, open wrongly flagged {wrong*100:.1f}%")
    assert len(o_seen) > 0.85 * len(O) and len(c_seen) > 0.85 * len(C)
    assert caught >= 0.88 and wrong <= 0.07
    # a group photo: four open faces and one closed -> flagged; same people all open -> not flagged
    faces = [cv2.resize(cv2.imread(f), (220, 220), interpolation=cv2.INTER_CUBIC) for f in O[:4] + C[:1]]
    def group(fs):
        g = cv2.GaussianBlur((np.random.default_rng(1).random((1400, 2200, 3)) * 60 + 90).astype(np.uint8), (0, 0), 20)
        for i, f in enumerate(fs):
            g[500:720, 120 + i * 400:340 + i * 400] = f
        return g
    closed_idx = [i for i, x in enumerate(c[:1])]
    assert cull.check_eyes(group(faces))[0] == "eyes"
    assert cull.check_eyes(group(faces[:4]))[0] in (None, "maybe")
    print("PASS eyes: quality gate met; group photo with one closed-eye person flagged")


if __name__ == "__main__":
    test_exposure(); test_choose_checks(); test_set_aside_and_undo(); test_trash(); test_eyes()
