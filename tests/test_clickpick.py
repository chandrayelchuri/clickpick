"""
ClickPick end-to-end without a screen: numbers parsing, folder index, look-alike matching (incl. RAW previews and
Instagram crops), copying (originals untouched, byte-identical), missing report, own folders skipped on rescan.
Run: python -m tests.test_clickpick
"""
import io, os, random, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFilter
from clickpick import engine, library, looks, select


def photo(seed):
    r = random.Random(seed)
    im = Image.new("RGB", (2400, 1600), tuple(r.randint(30, 220) for _ in range(3)))
    d = ImageDraw.Draw(im)
    for _ in range(35):
        x, y, s = r.randint(0, 2300), r.randint(0, 1500), r.randint(60, 500)
        d.ellipse([x, y, x + s, y + s], fill=tuple(r.randint(0, 255) for _ in range(3)))
    return im.filter(ImageFilter.GaussianBlur(3))


def fake_raw(im, path):
    b = io.BytesIO(); im.resize((1600, 1066)).save(b, "JPEG", quality=85)
    with open(path, "wb") as f:
        f.write(b"II*\x00\x08\x00\x00\x00" + bytes(4000) + b.getvalue() + bytes(9000))


def main():
    # 1. parsing
    lab = lambda t, o=False: [w.label for w in select.parse(t, o)]
    assert lab("PBC02417, 2420-2422, DSC_0012.JPG") == ["PBC02417", "2420", "2421", "2422", "DSC_0012.JPG"]
    assert lab("2420-22") == ["2420", "2421", "2422"]
    assert [w.key for w in select.parse("PBC0O2417 at 10:45 AM, call 8325551234, 12I4", True)] == ["PBC2417", "1214"]
    assert lab("photo 5 and 12") == ["5", "12"]
    print("PASS parsing")

    d = tempfile.mkdtemp()
    root = os.path.join(d, "Shoot")
    for sub in ("DCIM/100MSDCF", "DCIM/101MSDCF", "Backup"):
        os.makedirs(os.path.join(root, sub))
    P = {}
    for n in range(100, 130):
        P[n] = photo(n)
        P[n].save(f"{root}/DCIM/100MSDCF/DSC0{n}.JPG", quality=85)
        fake_raw(P[n], f"{root}/DCIM/100MSDCF/DSC0{n}.ARW")
    for n in range(130, 140):
        P[n] = photo(n); fake_raw(P[n], f"{root}/DCIM/101MSDCF/DSC0{n}.ARW")
    P[105].save(f"{root}/Backup/DSC0105.JPG", quality=85)
    lib = library.Library(root).scan()
    assert len(lib.shots) == 41, len(lib.shots)

    # 2. numbers
    rows = library.match(lib, select.parse("DSC00105, 110-112, 135, 9999"))
    st = [r["status"] for r in rows]
    assert st == ["several", "found", "found", "found", "found", "missing"], st
    assert sorted(rows[1]["shots"][0].kinds()) == ["ARW", "JPG"]
    print("PASS numbers: found, several places, missing")

    # 2b. letters first, then the last digits
    d2 = tempfile.mkdtemp()
    for nm in ["PBC02417.JPG", "PBC12417.JPG", "DSC02417.ARW", "IMG_0005.JPG", "PBC02420.JPG"]:
        open(os.path.join(d2, nm), "wb").write(b"x")
    l2 = library.Library(d2).scan()
    got = lambda q: sorted(s.stem for s in library.match(l2, select.parse(q))[0]["shots"])
    assert got("DSC2417") == ["DSC02417"]                       # letters first
    assert got("PBC2417") == ["PBC02417", "PBC12417"]           # then the last 4 digits
    assert got("2417") == ["DSC02417", "PBC02417", "PBC12417"]  # no letters: last 4 digits of any file
    assert got("20") == ["PBC02420"] and got("5") == ["IMG_0005"]
    assert got("XYZ2417") == []
    shutil.rmtree(d2)
    print("PASS letters-then-last-digits matching")

    # 3. looks
    idx = engine.hash_library(lib)
    q = os.path.join(d, "q.jpg")
    def look(im):
        im.save(q, quality=55)
        best, dist, second, _ = looks.best_matches(looks.query_hashes(q), idx)
        return next(s.stem for s in lib.shots if s.id == best), looks.verdict(dist, second)
    assert look(P[120].resize((900, 600))) == ("DSC0120", "match")
    assert look(P[133].crop((400, 0, 2000, 1600)).resize((1080, 1080))) == ("DSC0133", "match")    # Instagram square of a RAW
    sc = Image.new("RGB", (1170, 2532)); sc.paste(P[125].resize((1170, 780)), (0, 900))
    assert look(sc) == ("DSC0125", "match")                                                         # phone screenshot
    assert look(photo(424242).resize((900, 600)))[1] == "none"
    print("PASS looks: resized, Instagram crop of RAW, phone screenshot; unrelated photo rejected")

    # 4. copy
    want = [rows[1]["shots"][0], rows[4]["shots"][0]]
    before = {p: os.path.getsize(p) for s in lib.shots for p, _ in s.files}   # copy must leave these untouched
    dest = engine.new_folder(root, "Client picks")
    res = engine.copy_shots(want, dest, "all")
    assert [r["status"] for r in res] == ["copied"] * 3, res
    for r in res:
        assert open(r["src"], "rb").read() == open(r["dst"], "rb").read()
    engine.write_reports(dest, [dict(label="x", files=[])], res, ["9999"])
    assert open(os.path.join(dest, "Missing photos.txt")).read().strip().endswith("9999")
    after = {p: os.path.getsize(p) for s in lib.shots for p, _ in s.files}
    assert before == after
    assert engine.new_folder(root, "Client picks").endswith("Client picks (2)")
    jpg = engine.files_to_copy(rows[1]["shots"][0], "jpg")
    assert [os.path.basename(p) for p, _ in jpg] == ["DSC0110.JPG"]
    assert len(library.Library(root).scan().shots) == 41          # our own folders are skipped
    # 5. move (cut & paste): same drive, and across drives (copy, compare byte-for-byte, then delete)
    for cross in (False, True):
        shot = next(s for s in library.Library(root).scan().shots if s.stem == ("DSC0120" if cross else "DSC0121") and len(s.files) == 2)
        data = {os.path.basename(p): open(p, "rb").read() for p, _ in shot.files}
        orig_same = engine._same_drive
        if cross: engine._same_drive = lambda a, b: False
        mdest = engine.new_folder(root, "Moved")
        res = engine.copy_shots([shot], mdest, "all", mode="move")
        engine._same_drive = orig_same
        assert [r["status"] for r in res] == ["moved", "moved"], res
        for r in res:
            assert not os.path.exists(r["src"]) and open(r["dst"], "rb").read() == data[os.path.basename(r["src"])]
    # a move whose copy doesn't verify keeps the original
    shot = next(s for s in library.Library(root).scan().shots if s.stem == "DSC0122" and len(s.files) == 2)
    orig_same, orig_id = engine._same_drive, engine._identical
    engine._same_drive, engine._identical = (lambda a, b: False), (lambda a, b: False)
    res = engine.copy_shots([shot], engine.new_folder(root, "Moved"), "all", mode="move")
    engine._same_drive, engine._identical = orig_same, orig_id
    assert all(r["status"] == "kept" and os.path.exists(r["src"]) for r in res), res
    print("PASS move: same drive, across drives (verified before delete), failed check keeps the original")
    print("PASS copy: byte-identical, originals untouched, missing report, JPG-only, own folders skipped")
    shutil.rmtree(d)


if __name__ == "__main__":
    main()
