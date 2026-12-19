"""Run on macOS / Windows: the built-in text recognition reads photo numbers from a chat screenshot."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFont
from clickpick import ocr, select


def font(size):
    for p in ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf", "C:\\Windows\\Fonts\\arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def main():
    im = Image.new("RGB", (1170, 800), (236, 229, 221)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([60, 100, 1100, 520], 30, fill=(220, 248, 198))
    for i, t in enumerate(["Hi! Our favourites please:", "PBC02417, PBC02420 - PBC02423", "2445 and 2450", "10:45 AM"]):
        d.text((100, 140 + i * 90), t, fill=(20, 20, 20), font=font(46))
    p = os.path.join(tempfile.mkdtemp(), "chat.png"); im.save(p)
    text = ocr.read_text(p)
    print("read:", text.replace("\n", " | "))
    keys = [w.key for w in select.parse(text, True)]
    print("numbers:", keys)
    want = ["PBC2417", "PBC2420", "PBC2421", "PBC2422", "PBC2423", "2445", "2450"]
    assert keys == want, keys
    print("PASS: built-in text recognition read every photo number and nothing else")


if __name__ == "__main__":
    main()
