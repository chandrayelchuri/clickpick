# ClickPick

**A free, open-source desktop app for photographers.** Pull the photos a client picked into a new folder, and set aside shots with closed eyes, overexposure or underexposure. It works on Mac and Windows, and everything runs on your own computer.

[**⬇️ Download for Mac or Windows**](https://chandrayelchuri.github.io/clickpick/) · [Report a problem](https://github.com/chandrayelchuri/clickpick/issues) · MIT licence

![ClickPick home screen](screen-tools.png)

## What it does

### ✅ Pick a client's photos
A client sends back their selection, and ClickPick gathers it for you.
- **By photo numbers:** type or paste them in any style (`DSC_1234`, `IMG 0045`, `1234`, `1201-1210`, or a whole WhatsApp message).
- **By screenshot:** drop in a screenshot of their list, and ClickPick reads the numbers with the text recognition built into Mac or Windows.
- **By look-alike photos:** if the client sends back small, cropped or edited copies, ClickPick finds the original files that match them.

It finds every file that belongs to a shot (RAW + JPG + XMP), then **copies or moves** them into a new folder. Any numbers it can't find are **highlighted** and listed in `Missing photos.txt`.

**Matching rule.** If a number has letters in front (`DSC_`, `IMG`), the letters must match first and then the digits. If there are no letters, ClickPick matches the last 4 digits.

### 🧹 Clean up a shoot
Tick any combination of these three checks:

| Check | How |
|---|---|
| 👁️ **Closed eyes** | Finds every face, then scores how closed each eye is. Tiny background faces and people turned away are skipped. |
| ☀️ **Too bright** | Looks at blown-out highlights and overall brightness. |
| 🌑 **Too dark** | Finds underexposed shots. Night scenes with a well-lit subject are kept. |

You review the results with face close-ups, then either **set the photos aside** into `ClickPick - Set aside/Closed eyes | Too bright | Too dark` or move them to the Trash. **Nothing is deleted**, and **Put everything back** undoes it with one click.

![Choosing checks](docs/screen-checks.png)

## How accurate is it?

On the public *Closed Eyes in the Wild* test set (300 closed-eye and 300 open-eye faces), ClickPick caught **94.6 % of closed eyes** and wrongly flagged **4.7 % of open eyes**. The results were the same on Mac, Windows and Linux. You always review the results before anything is moved, and a strictness setting (relaxed, normal or strict) lets you trade catching more against flagging less.

## Is it AI?

Partly:
- **Closed eyes** uses two small on-device models: YuNet to find faces, and MediaPipe Face Landmarker to score the eyes.
- **Screenshots** are read by the operating system's own text recognition.
- **Look-alike matching** uses perceptual hashing (image fingerprints).
- **Number matching and exposure** use plain, predictable rules.

## Privacy

ClickPick runs a small local server bound to `127.0.0.1`, which is protected by a random per-session token, inside a native window. Your photos never leave your computer. There's no account, no tracking and no upload.

## Run from source

Requires Python 3.10+.

```bash
git clone https://github.com/chandrayelchuri/clickpick.git
cd clickpick
pip install -r requirements.txt
python scripts/download_models.py      # face-landmark model for the closed-eyes check (~3.6 MB)

python packaging/clickpick_entry.py    # desktop window
# or
python -m clickpick                    # opens in your web browser
```

On Linux, screenshot reading uses `tesseract` if it's installed (`sudo apt install tesseract-ocr`).

## Tests

```bash
python -m tests.test_clickpick         # number parsing, matching, look-alikes, copy and move
python -m tests.test_clickpick_clean   # exposure, any-combination checks, set aside / put back, Trash
python -m tests.test_clickpick_ocr     # screenshot reading on this OS
```

The closed-eye accuracy gate (at least 88 % caught, at most 7 % wrongly flagged) runs when `CEW_DIR` points to a copy of the CEW dataset. Without it, that test is skipped.

## Build the installers

```bash
pip install pyinstaller
# Windows (then compile packaging/clickpick_installer.iss with Inno Setup 6)
pyinstaller --noconfirm --onedir --windowed --name ClickPick --icon packaging/clickpick.ico --paths . ^
  --add-data "clickpick/static;clickpick/static" --add-data "clickpick/models;clickpick/models" ^
  --collect-all mediapipe --hidden-import send2trash packaging/clickpick_entry.py
# Mac
pyinstaller --noconfirm --onedir --windowed --name ClickPick --icon packaging/clickpick.icns --paths . \
  --hidden-import Vision --hidden-import Foundation \
  --add-data "clickpick/static:clickpick/static" --add-data "clickpick/models:clickpick/models" \
  --collect-all mediapipe --hidden-import send2trash packaging/clickpick_entry.py
```

The official downloads are built the same way, and the Mac app is signed and notarized by Apple.

## Project layout

```
clickpick/
  select.py     reads photo numbers from typed text or screenshot text
  library.py    scans folders, groups RAW/JPG/XMP into shots, matches numbers
  looks.py      look-alike matching (perceptual hashes, crops, rotations)
  ocr.py        screenshot reading: Apple Vision / Windows OCR / tesseract
  cull.py       clean-up: exposure, closed eyes, set aside, Trash, undo
  engine.py     copy / move with verification, reports
  server.py     local API for the interface
  desktop.py    native window
  static/       the interface (one HTML file)
  models/       face detector (face-landmark model is downloaded)
tests/          automated tests
packaging/      icons, installer script, build helpers
index.html, downloads/   the download page (GitHub Pages)
```

## Contributing

Bug reports and pull requests are welcome. If a photo was matched or flagged wrongly, please open an [issue](https://github.com/chandrayelchuri/clickpick/issues) with the camera make and the file name pattern. If you can, include a sample photo you're happy to share.

## Licence

[MIT](LICENSE). Bundled and downloaded models keep their own licences; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---
*Sister app:* [**SnapRescue**](https://chandrayelchuri.github.io/snaprescue/) recovers deleted photos and video clips from SD cards.
