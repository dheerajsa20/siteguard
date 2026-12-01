"""Score SiteGuard's alerts on footage it has never seen, and count WHERE the errors come from.

Two ways to use it:

A) Quick: after scripts/diagnose.py, open the alerts/ pictures and write y (correct) or n (false)
   in the 'correct' column of alerts.csv. Then:
     python scripts/score_alerts.py --diag diag_clip1 diag_clip2
   -> alert precision, and false alarms counted by cause (model / threshold / rule / tracking ...).

B) Complete (precision AND recall): write the real events of each clip once in a CSV
   (watch the clip; one row per worker per violation, with when it starts and ends):
     clip,condition,type,start_s,end_s,note
     site_day.mp4,day / side view,no_helmet,12,40,man in blue shirt
     site_night.mp4,night,zone,5,9,worker crosses the red line
     site_crowd.mp4,occlusion,no_vest,0,30,
   type is no_helmet, no_vest, zone or fall. condition is your own label (lighting, camera angle,
   occlusion ...; one condition per clip): results are also given per condition.
   Optional extra column track_id (the ID shown in diagnose.py's debug.mp4): then a missed event is
   explained from that worker's frames only, not from everybody in view.
     python scripts/score_alerts.py --diag diag_clip1 diag_clip2 --truth truth.csv
   An alert is correct if it has the same clip and type and comes between the start of the event and
   its end + PERSIST_SEC + 1 s. Several alerts for one event = duplicates (often a worker who got a
   new ID). For every missed event it says what the pipeline saw at that time.
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

WHY_COLUMN = {"no_helmet": "helmet_why", "no_vest": "vest_why"}


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def load_runs(folders):
    """-> {clip: {"alerts": [...], "trace": [...] }} from diagnose.py output folders."""
    runs = {}
    for folder in folders:
        with open(os.path.join(folder, "run.json")) as f:
            clip = json.load(f)["clip"]
        alerts = read_csv(os.path.join(folder, "alerts.csv"))
        for a in alerts:
            a["time_s"] = float(a["time_s"])
            a["folder"] = folder
        runs[clip] = {"alerts": alerts, "trace": read_csv(os.path.join(folder, "trace.csv"))}
    return runs


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return p, r, f


def fmt(x):
    return "  -  " if x is None else f"{x:.2f}"


# ------------------------------------------------------------------ A) user marked y / n
def score_marked(runs):
    alerts = [a for run in runs.values() for a in run["alerts"]]
    marked = [a for a in alerts if a["correct"].strip().lower() in ("y", "n")]
    lines = [f"A) Alerts marked by hand: {len(marked)} of {len(alerts)}"]
    if not marked:
        return lines + ["   (fill the 'correct' column of alerts.csv with y or n first)"]
    for vtype in sorted({a["type"] for a in marked}):
        sub = [a for a in marked if a["type"] == vtype]
        ok = sum(1 for a in sub if a["correct"].lower() == "y")
        lines.append(f"   {vtype:<10} {ok}/{len(sub)} correct  (precision {ok / len(sub):.2f})")
    false = [a for a in marked if a["correct"].lower() == "n"]
    lines += cause_table("False alarms by cause", false, marked)
    return lines


def cause_table(title, bad, all_alerts):
    """Count causes of the bad alerts; also how often the same cause appears in correct alerts
    (a cause that is just as common in correct alerts is not the problem)."""
    lines = [f"\n   {title} ({len(bad)}):"]
    if not bad:
        return lines + ["     none"]
    good = [a for a in all_alerts if a not in bad]
    stage = Counter(a["cause"].split(":")[0] for a in bad)
    lines.append("     by stage: " + ", ".join(f"{s} {n} ({100 * n / len(bad):.0f}%)" for s, n in stage.most_common()))
    for cause, n in Counter(a["cause"] for a in bad).most_common():
        in_good = sum(1 for a in good if a["cause"] == cause)
        lines.append(f"     {n:>3} x {cause}   (also in {in_good} correct alerts)")
    extra = Counter(part.split(":")[0].strip() for a in bad for part in a["detail"].split("; ")[1:])
    if extra:
        lines.append("     also noted: " + ", ".join(f"{k} {n}" for k, n in extra.most_common()))
    return lines


# ------------------------------------------------------------------ B) against real events
def score_truth(runs, truth):
    window_after = config.PERSIST_SEC + 1.0
    used = set()
    per_type, per_cond = defaultdict(Counter), defaultdict(Counter)
    missed, duplicates = [], []
    for ev in truth:
        clip, vtype = ev["clip"], ev["type"]
        start, end = float(ev["start_s"]), float(ev["end_s"])
        alerts = runs.get(clip, {}).get("alerts", [])
        hits = [i for i, a in enumerate(alerts) if a["type"] == vtype and start <= a["time_s"] <= end + window_after]
        for i in hits:
            used.add((clip, i))
        for key, table in ((vtype, per_type), (ev.get("condition", "") or "-", per_cond)):
            table[key]["tp" if hits else "fn"] += 1
        if len(hits) > 1:
            duplicates.append((ev, len(hits)))
        if not hits:
            missed.append((ev, why_missed(runs.get(clip), vtype, start, end, ev.get("track_id"))))
    false = []
    truth_by_clip = defaultdict(list)
    for ev in truth:
        truth_by_clip[ev["clip"]].append(ev)
    for clip, run in runs.items():
        for i, a in enumerate(run["alerts"]):
            if (clip, i) in used:
                continue
            overlapping = [e for e in truth_by_clip[clip] if e["type"] == a["type"]]
            if any(float(e["start_s"]) <= a["time_s"] <= float(e["end_s"]) + window_after for e in overlapping):
                continue                                 # a duplicate, counted above
            false.append(a)
            per_type[a["type"]]["fp"] += 1
            cond = next((e.get("condition") or "-" for e in truth_by_clip[clip]), "-")
            per_cond[cond]["fp"] += 1

    lines = ["\nB) Against the real events (truth file)"]
    for title, table in (("type", per_type), ("condition", per_cond)):
        lines.append(f"   {title:<22} {'found':>6} {'missed':>7} {'false':>6} {'precision':>10} {'recall':>7} {'F1':>6}")
        for k, c in sorted(table.items()):
            p, r, f = prf(c["tp"], c["fp"], c["fn"])
            lines.append(f"   {k:<22} {c['tp']:>6} {c['fn']:>7} {c['fp']:>6} {fmt(p):>10} {fmt(r):>7} {fmt(f):>6}")
        lines.append("")
    all_alerts = [a for run in runs.values() for a in run["alerts"]]
    lines += cause_table("False alarms by cause", false, all_alerts)
    lines.append(f"\n   Duplicate alerts for one event: {sum(n - 1 for _, n in duplicates)}"
                 + (" (usually a worker who got a new ID: tracking)" if duplicates else ""))
    lines.append(f"\n   Missed events ({len(missed)}):")
    for ev, reason in missed:
        lines.append(f"     {ev['clip']} {ev['type']} {ev['start_s']}-{ev['end_s']}s: {reason}")
    return lines


def why_missed(run, vtype, start, end, track_id=None):
    """What the pipeline saw while a real violation was going on (that worker only if track_id
    is given, otherwise every worker in view)."""
    if run is None:
        return "clip was not diagnosed"
    rows = [r for r in run["trace"] if start <= float(r["time_s"]) <= end
            and (not track_id or r["track_id"] == str(track_id).strip())]
    if not rows:
        return ("tracking: that ID was not seen then (new ID?)" if track_id
                else "detection/tracking: no worker detected at that time")
    if vtype in WHY_COLUMN:
        whys = Counter(r[WHY_COLUMN[vtype]] for r in rows)
        top = ", ".join(f"{w} {100 * n / len(rows):.0f}%" for w, n in whys.most_common(3))
        item = "helmet" if vtype == "no_helmet" else "vest"
        if whys[f"{item} seen"] >= 0.3 * len(rows):
            stage = f"model: saw a {item} that is not there (or on another worker)"
        elif sum(n for w, n in whys.items() if w in ("worker too small", "hidden by worker in front",
                                                       "head cut off by picture edge")
                 or "too small to be sure" in w) >= 0.5 * len(rows):
            stage = "camera / rules: the worker could not be judged (small, hidden or cut off)"
        else:
            stage = "rules: evidence was mixed, the vote did not reach VOTE_RATIO"
        return f"{stage}  [{top}]"
    if vtype == "zone":
        d = [float(r["zone_dist_px"]) for r in rows if r["zone_dist_px"]]
        return ("zone: feet never inside a zone" if d and max(d) < 0 else
                f"zone: feet inside for too short (max {max(d):.0f} px inside)" if d else "zone: no zones loaded")
    falls = sum(int(r["fall"]) for r in rows)
    return "fall: pose never showed a fall" if not falls else f"fall: seen in {falls} frames but not confirmed"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--diag", nargs="+", required=True, help="output folders of scripts/diagnose.py")
    ap.add_argument("--truth", help="CSV of real events: clip,condition,type,start_s,end_s,note")
    a = ap.parse_args()
    runs = load_runs(a.diag)
    out = score_marked(runs)
    if a.truth:
        out += score_truth(runs, read_csv(a.truth))
    print("\n".join(out))
