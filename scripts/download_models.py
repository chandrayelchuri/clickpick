"""Download the face-landmark model used by the closed-eyes check (Google MediaPipe, Apache-2.0).
It is ~3.6 MB, so it is fetched instead of kept in git. The face *detector* (YuNet) is already in clickpick/models/.
Run: python scripts/download_models.py"""
import hashlib, os, sys, urllib.request

URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
DEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "clickpick", "models", "face_landmarker.task")

if os.path.exists(DEST) and hashlib.sha256(open(DEST, "rb").read()).hexdigest() == SHA256:
    sys.exit(print("face_landmarker.task is already there"))
data = urllib.request.urlopen(URL, timeout=60).read()
if hashlib.sha256(data).hexdigest() != SHA256:
    sys.exit("Downloaded file doesn't match the expected checksum - not saved")
with open(DEST, "wb") as f:
    f.write(data)
print("saved", DEST)
