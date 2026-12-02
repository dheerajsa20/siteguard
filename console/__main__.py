"""Start the SiteGuard web console:  python -m console

Options:
  --port 8000        another port if 8000 is busy
  --host 0.0.0.0     let other computers on the network open it (default: this laptop only)
  --no-browser       do not open the browser automatically
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import urllib.request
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


def is_siteguard_console(port):
    """True if the program on this port answers like a SiteGuard console (any version)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as r:
            return "detector_running" in json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001  not a web server, not ours, or not answering
        return False


def listening_pids(port):
    """Windows: process ids listening on this port (from netstat)."""
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10).stdout
    except Exception:  # noqa: BLE001
        return set()
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].rsplit(":", 1)[-1] == str(port):
            if parts[4].isdigit() and int(parts[4]) not in (0, os.getpid()):
                pids.add(int(parts[4]))
    return pids


def close_old_console(host, port):
    """An older SiteGuard console (e.g. from another copy of the project) still holds the port:
    it would keep serving OLD code. Close it (only if it really is a SiteGuard console)."""
    if not is_siteguard_console(port):
        return False
    pids = listening_pids(port) if os.name == "nt" else set()
    if not pids:
        return False
    print(f"[console] closing an older SiteGuard console on port {port} (process {', '.join(map(str, pids))})")
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    for _ in range(25):                                      # wait up to 5 s for the port to free up
        if port_free(host, port):
            return True
        time.sleep(0.2)
    return False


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
    if not port_free(a.host, a.port) and not close_old_console(a.host, a.port):
        if is_siteguard_console(a.port):
            raise SystemExit(f"Another SiteGuard console is already running on port {a.port}, maybe from another "
                             f"copy of the project. Close its window, then start again.")
        raise SystemExit(f"Port {a.port} is used by another program. "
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
