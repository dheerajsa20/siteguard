"""Start the SiteGuard web console:  python -m console

Options:
  --port 8000        another port if 8000 is busy
  --host 0.0.0.0     let other computers on the network open it (default: this laptop only)
  --no-browser       do not open the browser automatically
"""
import argparse
import os
import socket
import sys
import threading
import time
import webbrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)                    # config.py paths (siteguard.db, snapshots/...) are relative to the project
sys.path.insert(0, ROOT)

import config  # noqa: E402


def port_free(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1" if host == "0.0.0.0" else host, port)) != 0


def open_browser_when_ready(url, host, port):
    for _ in range(50):                                   # wait up to 10 s for the server to answer
        if not port_free(host, port):
            webbrowser.open(url)
            return
        time.sleep(0.2)


def main():
    ap = argparse.ArgumentParser(description="SiteGuard web console")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=config.CONSOLE_PORT)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    try:
        import uvicorn
        import fastapi  # noqa: F401
    except ImportError as e:
        raise SystemExit(f"Missing package ({e.name}). Run:  pip install -r requirements.txt")
    if not port_free(a.host, a.port):
        raise SystemExit(f"Port {a.port} is already in use (is the console already running?). "
                         f"Try:  python -m console --port {a.port + 1}")
    url = f"http://localhost:{a.port}"
    print(f"SiteGuard console: {url}   (Ctrl+C to stop)")
    if not a.no_browser:
        threading.Thread(target=open_browser_when_ready, args=(url, a.host, a.port), daemon=True).start()
    # the live stream and live events never end by themselves: without a time limit, Ctrl+C would
    # wait for every open browser tab to close before the server stops
    uvicorn.run("console.server:app", host=a.host, port=a.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
