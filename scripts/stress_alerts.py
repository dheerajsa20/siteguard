"""Stress test for alerts.py: many alerts per second for a few minutes.

Checks that every alert() call returns in under 20 ms, that nothing crashes,
that every alert gets a database row and a snapshot, and that the number of
threads stays constant. Uses a temporary folder (the real database is not touched).

Usage:
  python scripts/stress_alerts.py                       # 5 alerts/s for 2 minutes
  python scripts/stress_alerts.py --duration 20 --rate 10
  python scripts/stress_alerts.py --offline-telegram    # pretend Telegram is set up but there is no internet
"""
import argparse
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import alerts  # noqa: E402
import config  # noqa: E402
import db      # noqa: E402

LIMIT_MS = 20.0
TYPES = ("no_helmet", "no_vest", "zone", "fall")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=120, help="seconds")
    ap.add_argument("--rate", type=float, default=5, help="alerts per second")
    ap.add_argument("--offline-telegram", action="store_true",
                    help="fake a Telegram token and make every send fail (tests the retry queue)")
    a = ap.parse_args(argv)

    tmp = tempfile.mkdtemp(prefix="siteguard_stress_")
    config.DB_PATH = os.path.join(tmp, "stress.db")
    config.SNAP_DIR = os.path.join(tmp, "snapshots")
    db.close()
    db.init_db()
    if a.offline_telegram:
        import requests

        def no_internet(*args, **kwargs):
            raise requests.ConnectionError("simulated: no internet")
        alerts._telegram = ("FAKE_TOKEN", "FAKE_CHAT")
        alerts.requests.post = no_internet
        config.TELEGRAM_RETRY_SEC = 5          # retry often so the retry path is exercised

    rng = np.random.default_rng(0)
    frames = [rng.integers(0, 255, (720, 1280, 3), dtype=np.uint8) for _ in range(4)]
    times = []
    errors = 0
    n_total = int(a.duration * a.rate)
    print(f"Sending {n_total} alerts ({a.rate}/s for {a.duration:.0f} s) into {tmp}")
    t_start = time.perf_counter()
    threads_after_first = None
    for i in range(n_total):
        target = t_start + i / a.rate                  # keep a steady rate
        delay = target - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        v = {"track_id": i % 50, "type": TYPES[i % 4], "box": (100, 100, 300, 600)}
        t0 = time.perf_counter()
        try:
            alerts.alert(v, frames[i % 4], "cam1")
        except Exception as e:  # noqa: BLE001  alert() should never raise
            errors += 1
            print("alert() raised:", e)
        times.append(1000 * (time.perf_counter() - t0))
        if i == 0:
            threads_after_first = threading.active_count()
        if (i + 1) % int(max(1, a.rate * 10)) == 0:
            print(f"  {i + 1}/{n_total} alerts, slowest call so far {max(times):.1f} ms, "
                  f"threads {threading.active_count()}")

    all_written = alerts.flush(30)
    rows = db.get_recent(n_total + 10)
    snaps = os.listdir(config.SNAP_DIR) if os.path.isdir(config.SNAP_DIR) else []
    t = np.array(times)
    slow = int((t >= LIMIT_MS).sum())
    print("\nResults (measured):")
    print(f"  alert() calls:         {len(t)}")
    print(f"  time per call:         mean {t.mean():.2f} ms, 99th percentile {np.percentile(t, 99):.2f} ms, "
          f"max {t.max():.2f} ms")
    print(f"  calls >= {LIMIT_MS:.0f} ms:         {slow}")
    print(f"  exceptions:            {errors}")
    print(f"  database rows:         {len(rows)}   snapshot files: {len(snaps)}")
    print(f"  threads:               {threads_after_first} after first alert, {threading.active_count()} at end")
    print(f"  sound working:         {alerts._sound_ready}")
    if a.offline_telegram:
        print(f"  Telegram retry queue:  {len(alerts._retry)} (max {config.TELEGRAM_RETRY_MAX})")
    ok = (slow == 0 and errors == 0 and all_written and len(rows) == n_total and len(snaps) == n_total
          and threading.active_count() == threads_after_first)
    print("PASS" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
