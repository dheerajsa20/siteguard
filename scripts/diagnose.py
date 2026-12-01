"""Find WHERE SiteGuard's errors come from, before changing anything.

Runs the real pipeline on one video (same detector, tracker and rules as main.py, video time,
no sound / database / Telegram) and records every stage separately:

  DETECTION  people per frame; helmet/vest boxes above the threshold AND weak ones below it
  TRACKING   how many IDs, how many short-lived, how many look like a worker re-numbered
  EVIDENCE   per worker per frame: wearing / not wearing / can't tell, and WHY
  RULES      voting share, zone check (distance of the feet to the zone line), fall decision
  ALERTS     every alert with its most likely cause:
               model      the detection model said so (no helmet found at any confidence, or a
                          "no-helmet" box)  -> dataset / training problem
               threshold  the model DID see a helmet/vest, but below the confidence threshold
               rule       a helmet/vest was found but not on this worker's head/body (geometry)
               tracking   the alert came from a brand-new ID (worker possibly re-numbered)
               camera     the worker is small in the picture
               zone/fall  feet near the zone line, feet cut off, fall decided by box shape only ...

Outputs in --out:
  summary.txt  the printed summary
  trace.csv    one row per worker per processed frame (every stage's numbers)
  alerts.csv   every alert, its cause, and an empty 'correct' column for you to fill (y / n)
  alerts/      one picture per alert showing what each stage saw
  debug.mp4    with --video: the whole clip with every stage drawn

Usage (from the siteguard folder):
  python scripts/diagnose.py --source videos/demo.mp4 --out diag_demo
  python scripts/diagnose.py --source videos/demo.mp4 --out diag_demo --video --max-seconds 60
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config    # noqa: E402
import detector  # noqa: E402
import rules     # noqa: E402

PROBE_CONF = 0.05      # look for helmets/vests down to this confidence, to see "almost found" ones
WEAK_MIN = 0.10        # a weak box at least this confident counts as "the model almost saw it"
NEAR_ZONE_PX = 15      # feet closer than this to a zone line = borderline zone decision
YOUNG_ID_SEC = config.PERSIST_SEC + 1.0   # an alert this soon after an ID appeared: check tracking


# ------------------------------------------------------------------ detection with a weak-box probe
def detect_with_probe(frame):
    """detector.detect(), but helmets/vests are searched down to PROBE_CONF. Returns
    (detections exactly as SiteGuard uses them, weak boxes below the real threshold)."""
    real = config.CROP_CONF
    if detector.PPE_MODEL and config.PPE_CROP_PASS:
        config.CROP_CONF = PROBE_CONF
    try:
        d = detector.detect(frame)
    finally:
        config.CROP_CONF = real
    weak = {k: [b for b in d[k] if b[4] < real] for k in detector.PPE_KEYS}
    for k in detector.PPE_KEYS:
        d[k] = [b for b in d[k] if b[4] >= real]
    return d, weak


# ------------------------------------------------------------------ small geometry helpers
def _centre(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _inside(pt, r):
    return r[0] <= pt[0] <= r[2] and r[1] <= pt[1] <= r[3]


def best_conf(boxes, region):
    """Highest confidence of the boxes whose centre is inside region, or 0."""
    return max((b[4] for b in boxes if _inside(_centre(b), region)), default=0.0)


def near_head(box):
    """A wider area around the head: a helmet here but not in rules.head_region() points at the
    matching rule, not the model."""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return (x1 - 0.5 * w, y1 - 0.4 * h, x2 + 0.5 * w, y1 + 0.5 * h)


def near_body(box):
    """Next to the worker: a vest here that does not count for this worker points at the rule."""
    x1, y1, x2, y2 = box
    w = x2 - x1
    return (x1 - 0.5 * w, y1, x2 + 0.5 * w, y2)


def body(box):
    x1, y1, x2, y2 = box
    h = y2 - y1
    return (x1, y1 + 0.1 * h, x2, y1 + 0.9 * h)


def zone_distance(pt, zones):
    """Distance in pixels from a point to the nearest zone line (positive inside, negative
    outside), or None without zones."""
    best = None
    for z in zones or []:
        if len(z) < 3:
            continue
        d = cv2.pointPolygonTest(np.array(z, np.float32), (float(pt[0]), float(pt[1])), True)
        best = d if best is None or abs(d) < abs(best) else best
    return best


def pose_info(tid, now):
    """(lowest, highest) pose angle fall.py saw for this worker in the last 2 s, or None."""
    fm = rules.fall_module
    if fm is None or not hasattr(fm, "_tracker"):
        return None
    angles = [a for t, a, _ in fm._tracker.history.get(tid, ()) if a is not None and now - t <= 2.0]
    return (min(angles), max(angles)) if angles else None


# ------------------------------------------------------------------ explaining one alert
def explain(alert, rows, first_seen, now):
    """Most likely cause of one alert from the trace rows of that worker before it.
    Returns (cause, detail). cause starts with the stage: model / threshold / rule / tracking /
    camera / zone / fall."""
    vtype = alert["type"]
    window = [r for r in rows if now - r["t"] <= config.PERSIST_SEC + 0.01]
    h = alert["box"][3] - alert["box"][1]
    extra = []
    if vtype in ("no_helmet", "no_vest") and now - first_seen <= YOUNG_ID_SEC:
        extra.append(f"tracking: ID {alert['track_id']} appeared only {now - first_seen:.1f} s before")
    if vtype in ("no_helmet", "no_vest"):
        item = "helmet" if vtype == "no_helmet" else "vest"
        n = len(window) or 1
        whys = Counter(r[f"{item}_why"] for r in window)
        weak = [r[f"{item}_weak"] for r in window if r[f"{item}_weak"] >= WEAK_MIN]
        near = sum(1 for r in window if r.get(f"{item}_near"))
        if whys[f"model says no {item}"] >= n / 2:
            cause = (f"model: says NO {item}", f"{whys[f'model says no {item}']} of {n} frames had a "
                     f"no-{item} box")
        elif len(weak) >= 0.3 * n:
            cause = (f"threshold: {item} seen weakly", f"in {len(weak)} of {n} frames, best "
                     f"{max(weak):.2f} < threshold {config.CROP_CONF}")
        elif near >= 0.3 * n:
            cause = (f"rule: {item} found but not on this worker", f"in {near} of {n} frames a {item} "
                     "was next to the worker, outside the head/body area")
        else:
            cause = (f"model: no {item} found at any confidence", f"0 boxes >= {WEAK_MIN} in {n} frames")
        if h < 1.5 * (config.ABSENCE_MIN_HEIGHT if item == "helmet" else config.VEST_ABSENCE_MIN_HEIGHT):
            extra.append(f"camera: worker only {h} px tall")
    elif vtype == "zone":
        d = window[-1]["zone_dist"] if window else None
        if window and window[-1]["box"][3] >= window[-1]["frame_h"] - config.EDGE_MARGIN:
            cause = ("zone: feet cut off by picture edge", "the box bottom is not the feet")
        elif d is not None and d < NEAR_ZONE_PX:
            cause = ("zone: feet near the zone line", f"{d:.0f} px inside")
        else:
            cause = ("zone: clearly inside", f"{d:.0f} px inside" if d is not None else "")
    else:  # fall
        pi = pose_info(alert["track_id"], now)
        if pi:
            cause = ("fall: pose angle", f"body angle {pi[0]:.0f} -> {pi[1]:.0f} degrees")
        else:
            cause = ("fall: box shape only (no pose found)", f"box {alert['box'][2] - alert['box'][0]} wide x {h} tall")
    return cause[0], "; ".join([cause[1]] + extra)


# ------------------------------------------------------------------ tracking analysis
def tracking_report(tracks, fps_processed):
    """tracks: {tid: {"first", "last", "first_box", "last_box", "frames"}}.
    Returns (distinct IDs, short IDs (< 2 s), suspected re-numberings [(old, new, gap)])."""
    short = [t for t, v in tracks.items() if v["last"] - v["first"] < 2.0]
    switches = []
    for new, b in tracks.items():
        for old, a in tracks.items():
            gap = b["first"] - a["last"]
            if old == new or not 0 < gap <= 1.5:
                continue
            (ax, ay), (bx, by) = _centre(a["last_box"]), _centre(b["first_box"])
            size = max(a["last_box"][2] - a["last_box"][0], b["first_box"][2] - b["first_box"][0])
            if ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5 < 0.75 * size:
                switches.append((old, new, round(gap, 1)))
                break
    return len(tracks), short, switches


# ------------------------------------------------------------------ drawing
COLOURS = {"helmets": (255, 200, 0), "vests": (0, 160, 255), "no_helmets": (0, 0, 255), "no_vests": (0, 0, 180)}
MARK = {1: "+", 0: "?", -1: "-"}


def draw_stages(frame, det, weak, info, zones):
    out = frame.copy()
    for z in zones or []:
        cv2.polylines(out, [np.array(z, np.int32)], True, (0, 0, 255), 2)
    for k, col in COLOURS.items():
        for x1, y1, x2, y2, c in det[k]:
            cv2.rectangle(out, (x1, y1), (x2, y2), col, 2)
        for x1, y1, x2, y2, c in weak[k]:
            if c >= WEAK_MIN:
                cv2.rectangle(out, (x1, y1), (x2, y2), col, 1)
                cv2.putText(out, f"{c:.2f}", (x1, y2 + 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, col, 1)
    for tid, i in info.items():
        x1, y1, x2, y2 = i["box"]
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 200, 0), 1)
        ev = i.get("evidence", {})
        text = f"ID{tid} H{MARK[ev.get('no_helmet', 0)]} V{MARK[ev.get('no_vest', 0)]} {y2 - y1}px"
        cv2.putText(out, text, (x1, max(12, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 200, 0), 1)
    return out


# ------------------------------------------------------------------ main
def load_zones(path, camera):
    try:
        with open(path) as f:
            return json.load(f).get(camera, [])
    except (OSError, ValueError):
        return []


def run(source, out_dir, zones, save_video=False, max_seconds=0):
    os.makedirs(os.path.join(out_dir, "alerts"), exist_ok=True)
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise SystemExit(f"Could not open {source}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    detector.load_model()
    rules.reset()
    writer = None
    trace_f = open(os.path.join(out_dir, "trace.csv"), "w", newline="")
    trace = csv.writer(trace_f)
    trace.writerow(["time_s", "track_id", "x1", "y1", "x2", "y2", "height_px", "helmet", "helmet_why",
                    "helmet_weak_conf", "vest", "vest_why", "vest_weak_conf", "helmet_vote", "vest_vote",
                    "zone_dist_px", "fall", "confirmed"])
    rows = defaultdict(list)          # tid -> trace rows (for explaining alerts)
    tracks = {}
    alerts_out = []
    stats = Counter()
    whys = {"helmet": Counter(), "vest": Counter()}
    n = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        n += 1
        now = n / fps
        if max_seconds and now > max_seconds:
            break
        if n % config.FRAME_SKIP:
            continue
        det, weak = detect_with_probe(frame)
        alerts = rules.check(det, frame, zones, now)
        info = rules.last_frame()
        stats["frames"] += 1
        stats["people"] += len(det["persons"])
        for k in detector.PPE_KEYS:
            stats[k] += len(det[k])
            stats["weak " + k] += sum(1 for b in weak[k] if b[4] >= WEAK_MIN)
        for tid, i in info.items():
            box = i["box"]
            t = tracks.setdefault(tid, {"first": now, "first_box": box, "frames": 0})
            t.update(last=now, last_box=box, frames=t["frames"] + 1)
            head = rules.head_region(box)
            r = {"t": now, "box": box, "frame_h": frame.shape[0],
                 "helmet_why": i["why"]["no_helmet"], "vest_why": i["why"]["no_vest"],
                 "helmet_weak": best_conf(weak["helmets"], head),
                 "vest_weak": best_conf(weak["vests"], body(box)),
                 "helmet_near": any(_inside(_centre(b), near_head(box)) and not _inside(_centre(b), head)
                                    for b in det["helmets"]),
                 "vest_near": any(_inside(_centre(b), near_body(box)) and not rules.has_vest(box, [b])
                                  for b in det["vests"]),
                 "zone_dist": zone_distance(((box[0] + box[2]) / 2, box[3]), zones)}
            rows[tid].append(r)
            if len(rows[tid]) > 200:
                rows[tid] = rows[tid][-100:]
            for item, vtype in (("helmet", "no_helmet"), ("vest", "no_vest")):
                if i["why"][vtype]:
                    whys[item][i["why"][vtype]] += 1
            hv, vv = rules.vote_share(tid, "no_helmet", now), rules.vote_share(tid, "no_vest", now)
            trace.writerow([f"{now:.2f}", tid, *box, box[3] - box[1],
                            i["evidence"]["no_helmet"], i["why"]["no_helmet"], f"{r['helmet_weak']:.2f}",
                            i["evidence"]["no_vest"], i["why"]["no_vest"], f"{r['vest_weak']:.2f}",
                            "" if hv is None else f"{hv:.2f}", "" if vv is None else f"{vv:.2f}",
                            "" if r["zone_dist"] is None else f"{r['zone_dist']:.0f}",
                            int("fall" in i["types"]), " ".join(sorted(rules.confirmed_types(tid)))])
        picture = draw_stages(frame, det, weak, info, zones) if (alerts or save_video) else None
        for a in alerts:
            cause, detail = explain(a, rows[a["track_id"]], tracks[a["track_id"]]["first"], now)
            name = f"{len(alerts_out):03d}_{now:07.1f}s_{a['type']}_id{a['track_id']}.jpg"
            pic = picture.copy()
            x1, y1, x2, y2 = a["box"]
            cv2.rectangle(pic, (x1, y1), (x2, y2), (0, 0, 255), 3)
            cv2.putText(pic, f"{a['type']} ID{a['track_id']} t={now:.1f}s: {cause}", (10, 25),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            cv2.imwrite(os.path.join(out_dir, "alerts", name), pic)
            alerts_out.append({"clip": os.path.basename(source), "time_s": round(now, 1),
                               "track_id": a["track_id"], "type": a["type"], "cause": cause,
                               "detail": detail, "picture": "alerts/" + name, "correct": ""})
        if save_video:
            if writer is None:
                h, w = frame.shape[:2]
                writer = cv2.VideoWriter(os.path.join(out_dir, "debug.mp4"), cv2.VideoWriter_fourcc(*"mp4v"),
                                         fps / config.FRAME_SKIP, (w, h))
            writer.write(picture)
    cap.release()
    trace_f.close()
    if writer:
        writer.release()
    with open(os.path.join(out_dir, "alerts.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["clip", "time_s", "track_id", "type", "cause", "detail", "picture",
                                          "correct"])
        w.writeheader()
        w.writerows(alerts_out)
    with open(os.path.join(out_dir, "run.json"), "w") as f:
        json.dump({"clip": os.path.basename(source), "fps": fps, "frame_skip": config.FRAME_SKIP,
                   "ppe_model": detector.PPE_MODEL, "frames": n}, f)
    report = summary(source, stats, whys, tracks, alerts_out, fps)
    with open(os.path.join(out_dir, "summary.txt"), "w") as f:
        f.write(report)
    print(report)
    return alerts_out, stats, tracks


def summary(source, stats, whys, tracks, alerts, fps):
    f = max(1, stats["frames"])
    n_ids, short, switches = tracking_report(tracks, fps / config.FRAME_SKIP)
    lines = [f"SiteGuard diagnosis of {source}: {stats['frames']} processed frames "
             f"(every {config.FRAME_SKIP}. frame), PPE model: {detector.PPE_MODEL}", ""]
    lines.append("1. DETECTION (per processed frame)")
    lines.append(f"   people {stats['people'] / f:.2f}")
    for k in detector.PPE_KEYS:
        lines.append(f"   {k:<11} {stats[k] / f:.2f} above threshold, {stats['weak ' + k] / f:.2f} weak "
                     f"({WEAK_MIN}-{config.CROP_CONF})")
    lines.append("")
    lines.append("2. TRACKING")
    lines.append(f"   distinct IDs {n_ids}, short-lived (< 2 s) {len(short)}, "
                 f"suspected re-numbering {len(switches)}" + (f" e.g. {switches[:5]}" if switches else ""))
    lines.append("")
    lines.append("3. EVIDENCE per worker per frame (why the rules said wearing / not / can't tell)")
    for item in ("helmet", "vest"):
        if not whys[item]:
            lines.append(f"   {item}: not checked (no PPE model)")
            continue
        total = sum(whys[item].values())
        lines.append(f"   {item}: " + ", ".join(f"{w} {100 * c / total:.0f}%" for w, c in whys[item].most_common()))
    lines.append("")
    lines.append(f"4. ALERTS {len(alerts)}: " + ", ".join(f"{t} {c}" for t, c in Counter(a["type"] for a in alerts).items()))
    for cause, c in Counter(a["cause"] for a in alerts).most_common():
        lines.append(f"   {c:>3}  {cause}")
    lines.append("")
    lines.append("Next: open alerts/, write y (correct) or n (false) in the 'correct' column of alerts.csv,")
    lines.append("then: python scripts/score_alerts.py --diag <this folder>   (counts false alarms by cause)")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="video file")
    ap.add_argument("--out", default="diagnosis", help="output folder")
    ap.add_argument("--zones", default=config.ZONES_FILE)
    ap.add_argument("--camera", default=config.CAMERA)
    ap.add_argument("--video", action="store_true", help="also write debug.mp4 with every stage drawn")
    ap.add_argument("--max-seconds", type=float, default=0, help="stop after this much video (0 = all)")
    a = ap.parse_args()
    run(a.source, a.out, load_zones(a.zones, a.camera), a.video, a.max_seconds)
