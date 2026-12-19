"""ClickPick desktop app: a native window around the local interface. Runs as you - no admin rights."""
import os, sys, tempfile, urllib.request

TITLE = "ClickPick"


def quit_server(url):
    try:
        token = url.split("#", 1)[1]
        req = urllib.request.Request(url.split("#")[0].rstrip("/") + "/api/quit", data=b"{}", method="POST",
                                     headers={"X-Token": token, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2)
    except Exception:
        pass


def _ensure_streams():
    if sys.stdout is None or sys.stderr is None:
        log = open(os.path.join(tempfile.gettempdir(), "clickpick.log"), "a", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log


def main():
    _ensure_streams()
    from . import server
    if "--server" in sys.argv:
        return server.main([a for a in sys.argv[1:] if a != "--server"])
    import webview
    url = server.start()
    win = webview.create_window(TITLE, url, width=1080, height=880, min_size=(780, 620))
    win.events.closed += lambda: quit_server(url)
    webview.start()
    quit_server(url)


if __name__ == "__main__":
    main()
