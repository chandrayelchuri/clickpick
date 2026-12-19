"""Update the ClickPick download page (index.html in the clickpick repo) for a new release:
version, sizes and SHA-256 checksums. Usage: python update_clickpick_site.py SITE_DIR VERSION"""
import hashlib, os, re, sys

site, version = sys.argv[1], sys.argv[2]
p = os.path.join(site, "index.html")
s = open(p, encoding="utf-8").read()
files = {"mac": "ClickPick-macOS.dmg", "win": "ClickPick-Windows-Setup.exe"}
info = {}
for k, name in files.items():
    data = open(os.path.join(site, "downloads", name), "rb").read()
    info[k] = (len(data), hashlib.sha256(data).hexdigest())
s = re.sub(r"Version \d+\.\d+\.\d+", f"Version {version}", s)
mb = lambda n: f"{round(n / 1e6)} MB"
# hero buttons: "<small>NN MB</small>" (Mac first, Windows second; the script swaps them on Windows)
s = re.sub(r"(Download for Mac <small>)[^<]*(</small>)", rf"\g<1>{mb(info['mac'][0])}\g<2>", s)
s = re.sub(r"(>Windows <small>)[^<]*(</small>)", rf"\g<1>{mb(info['win'][0])}\g<2>", s)
s = re.sub(r'(p.innerHTML = "Download for Windows <small>)[^<]*(</small>)', rf"\g<1>{mb(info['win'][0])}\g<2>", s)
s = re.sub(r'(s.innerHTML = "Mac <small>)[^<]*(</small>)', rf"\g<1>{mb(info['mac'][0])}\g<2>", s)
for k, name in files.items():
    s = re.sub(rf'({re.escape(name)}</a></td><td>)[^<]*(</td><td><code>)[0-9a-f]{{64}}',
               rf"\g<1>{mb(info[k][0])}\g<2>{info[k][1]}", s)
open(p, "w", encoding="utf-8").write(s)
print("updated", version, {k: (v[0], v[1][:12]) for k, v in info.items()})
