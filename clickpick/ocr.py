"""
Reading text from a screenshot with the computer's own built-in text recognition (free, offline, private):
  macOS 10.15+: Apple Vision.   Windows 10/11: Windows.Media.Ocr.
"""
import os, subprocess, sys


class Unavailable(Exception):
    pass


def _mac(path):
    try:
        import Vision
        from Foundation import NSURL
    except Exception as e:
        raise Unavailable(f"Apple Vision not available ({e})")
    url = NSURL.fileURLWithPath_(os.path.abspath(path))
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(0)              # accurate
    req.setUsesLanguageCorrection_(False)    # keep "PBC02417" as written
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"Text recognition failed: {err}")
    lines = []
    for obs in req.results() or []:
        c = obs.topCandidates_(1)
        if c and len(c):
            lines.append(str(c[0].string()))
    return "\n".join(lines)


PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:CP_IMG)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($eng -eq $null) { throw 'No OCR language installed' }
$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$res.Lines | ForEach-Object { $_.Text }
"""


def _win(path):
    env = dict(os.environ, CP_IMG=os.path.abspath(path))
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", PS], capture_output=True,
                       env=env, timeout=120, creationflags=0x08000000)
    if r.returncode != 0:
        raise Unavailable("Windows text recognition failed: " + r.stderr.decode("utf-8", "replace")[-300:])
    return r.stdout.decode("utf-8", "replace")


def read_text(path):
    """Text found in an image. Raises Unavailable when this computer has no built-in text recognition."""
    if sys.platform == "darwin":
        return _mac(path)
    if sys.platform == "win32":
        return _win(path)
    try:   # Linux / development: tesseract if installed
        r = subprocess.run(["tesseract", path, "-", "--psm", "6"], capture_output=True, timeout=120)
        if r.returncode == 0:
            return r.stdout.decode("utf-8", "replace")
    except FileNotFoundError:
        pass
    raise Unavailable("No text recognition on this computer")
