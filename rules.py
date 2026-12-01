"""Rule engine (owner: Dheeraj).

Turns raw detections into confirmed violations:
  - PPE:  is there a helmet on the head region / a vest on the torso region?
  - Zone: are the worker's feet inside a danger polygon?
  - Fall: does fall.is_fallen() say this worker fell?
A violation is reported only after it has lasted long enough (persistence)
and only once per cooldown period per worker, so alerts do not repeat.
"""
import time
from collections import deque

import config

try:                                   # Shapely is the main zone check
    from shapely.geometry import Point, Polygon
    HAVE_SHAPELY = True
except ImportError:                    # fallback so the project still runs without it
    import numpy as np
    import cv2
    HAVE_SHAPELY = False

try:                                   # fall detection is optional
    import fall as fall_module
except Exception as e:                 # noqa: BLE001
    print(f"[rules] fall detection disabled: {e}")
    fall_module = None

# state, keyed by (track_id, violation_type)
_first_seen = {}    # when the violation started
_last_alert = {}    # when we last reported it
_last_seen_id = {}  # track_id -> last time this worker was seen
_poly_cache = {}    # zone list id -> prepared polygons
_votes = {}         # (track_id, "no_helmet"/"no_vest") -> deque of (time, evidence)
_confirmed = {}     # (track_id, type) -> True while the violation is confirmed (for the video overlay)
_last_frame = {}    # what current_violations() said in the last check() (read by scripts/diagnose.py)


# ---------------------------------------------------------------- geometry
def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _intersection(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    return _area((x1, y1, x2, y2))


def _centre(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def head_region(p):
    x1, y1, x2, y2 = p
    h, w = y2 - y1, x2 - x1
    pad = 0.10 * w                     # allow helmets slightly wider than the body box
    # helmets often stick out above the person box, so the head region starts a little higher
    return (x1 - pad, y1 - 0.10 * h, x2 + pad, y1 + config.HEAD_FRAC * h)


def torso_region(p):
    x1, y1, x2, y2 = p
    h = y2 - y1
    top, bottom = config.TORSO_FRAC
    return (x1, y1 + top * h, x2, y1 + bottom * h)


def _inside(pt, box):
    return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]


def has_helmet(person, helmets):
    head = head_region(person)
    return any(_inside(_centre(h[:4]), head) for h in helmets)


def has_vest(person, vests):
    """A vest belongs to this worker if most of the vest box lies on the worker's body
    (between 10% and 90% of the box height). Unlike "covers 30% of a fixed torso band",
    this still works when the worker bends, crouches, carries something or spreads the arms."""
    x1, y1, x2, y2 = person
    h = y2 - y1
    body = (x1, y1 + 0.10 * h, x2, y1 + 0.90 * h)
    for v in vests:
        va = _area(v[:4])
        if va > 0 and _intersection(v[:4], body) / va >= config.VEST_MIN_INSIDE:
            return True
    return False


def flagged(person, boxes):
    """True if a no_helmet / no_vest box sits inside this person's box."""
    return any(_inside(_centre(b[:4]), person) for b in boxes)


def _covered_by_others(region, box, others):
    """Largest share of `region` covered by another worker standing IN FRONT (0..1).
    With a camera looking down at a site, the worker whose feet are lower in the picture is
    closer to the camera, so only those can hide this one."""
    ra = _area(region)
    if ra <= 0:
        return 0.0
    return max((_intersection(region, o) / ra for o in others if o != box and o[3] > box[3]), default=0.0)


def ppe_evidence(box, others, helmets, vests, no_h, no_v, frame_shape=None):
    """What this frame says about one worker's helmet and vest.
    Returns {"no_helmet": e, "no_vest": e} with e = -1 not wearing, +1 wearing, 0 unknown.
    Unknown when the worker is too small, the head is cut off by the top edge of the picture,
    or the head/torso is hidden behind another worker. A helmet/vest that is simply not seen
    counts as "not wearing" only for workers tall enough to see it (ABSENCE_MIN_HEIGHT);
    smaller workers need an explicit no-helmet / no-vest detection."""
    detail = ppe_evidence_detail(box, others, helmets, vests, no_h, no_v, frame_shape)
    return {vtype: e for vtype, (e, _) in detail.items()}


def ppe_evidence_detail(box, others, helmets, vests, no_h, no_v, frame_shape=None):
    """Same decision as ppe_evidence(), plus the reason: {"no_helmet": (e, why), "no_vest": (e, why)}.
    The reasons are used by scripts/diagnose.py to find where errors come from."""
    h = box[3] - box[1]
    if h < config.MIN_PERSON_HEIGHT:
        return {"no_helmet": (0, "worker too small"), "no_vest": (0, "worker too small")}
    big_enough = {"no_helmet": h >= config.ABSENCE_MIN_HEIGHT, "no_vest": h >= config.VEST_ABSENCE_MIN_HEIGHT}
    head_cut = frame_shape is not None and box[1] <= config.EDGE_MARGIN
    out = {}
    for vtype, region, seen, explicit in (
            ("no_helmet", head_region(box), has_helmet(box, helmets), flagged(box, no_h)),
            ("no_vest", torso_region(box), has_vest(box, vests), flagged(box, no_v))):
        item = "helmet" if vtype == "no_helmet" else "vest"
        if seen:
            out[vtype] = (+1, f"{item} seen")
        elif explicit:
            out[vtype] = (-1, f"model says no {item}")
        elif vtype == "no_helmet" and head_cut:
            out[vtype] = (0, "head cut off by picture edge")      # cannot judge from this frame
        elif _covered_by_others(region, box, others) >= config.OCCLUSION_FRAC:
            out[vtype] = (0, "hidden by worker in front")
        elif not big_enough[vtype]:
            out[vtype] = (0, f"no {item} found, worker too small to be sure")
        else:
            out[vtype] = (-1, f"no {item} found")                 # clearly visible and nothing found
    return out


def feet_point(p):
    return ((p[0] + p[2]) / 2, p[3])


def in_any_zone(pt, zones):
    if not zones:
        return False
    key = id(zones)
    if key not in _poly_cache:
        if HAVE_SHAPELY:
            _poly_cache[key] = [Polygon(z) for z in zones if len(z) >= 3]
        else:
            _poly_cache[key] = [np.array(z, dtype=np.int32) for z in zones if len(z) >= 3]
    for poly in _poly_cache[key]:
        if HAVE_SHAPELY:
            if poly.contains(Point(pt)):
                return True
        elif cv2.pointPolygonTest(poly, (float(pt[0]), float(pt[1])), False) > 0:
            return True
    return False


# ---------------------------------------------------------------- raw checks
def current_violations(detections, frame=None, zones=None, now=None):
    """What is wrong in THIS frame, before persistence/cooldown.
    now: the clock check() uses (video time for files), passed on to fall.py.
    Returns {track_id: {"box", "types": set of types, "evidence": {type: -1/0/+1}, "why": {type: reason}}}."""
    helmets = detections.get("helmets", [])
    vests = detections.get("vests", [])
    no_h = detections.get("no_helmets", [])
    no_v = detections.get("no_vests", [])
    ppe_model = bool(helmets or vests or no_h or no_v or detections.get("ppe_model"))
    frame_shape = frame.shape if frame is not None else None
    boxes = [(int(p[1]), int(p[2]), int(p[3]), int(p[4])) for p in detections.get("persons", [])]
    out = {}
    for tid, x1, y1, x2, y2 in detections.get("persons", []):
        if tid is None:
            continue
        box = (int(x1), int(y1), int(x2), int(y2))
        types, evidence, why = set(), {"no_helmet": 0, "no_vest": 0}, {"no_helmet": "", "no_vest": ""}
        if ppe_model:
            detail = ppe_evidence_detail(box, boxes, helmets, vests, no_h, no_v, frame_shape)
            evidence = {t: e for t, (e, _) in detail.items()}
            why = {t: w for t, (_, w) in detail.items()}
            types.update(t for t, e in evidence.items() if e < 0)
        if in_any_zone(feet_point(box), zones):
            types.add("zone")
        # A box cut off by the top or bottom edge of the picture is short and wide, which looks
        # like a fall: only judge falls for workers fully inside the picture.
        cut_off = frame is not None and (box[1] <= config.EDGE_MARGIN or box[3] >= frame.shape[0] - config.EDGE_MARGIN)
        if fall_module is not None and frame is not None and not cut_off:
            crop = frame[max(0, box[1]):box[3], max(0, box[0]):box[2]]
            try:
                fallen = crop.size and (fall_module.is_fallen(tid, crop) if now is None
                                        else fall_module.is_fallen(tid, crop, now=now))
                if fallen:
                    types.add("fall")
            except NotImplementedError:
                pass
            except Exception as e:        # noqa: BLE001  never let fall.py crash the loop
                print(f"[rules] fall check error: {e}")
        out[tid] = {"box": box, "types": types, "evidence": evidence, "why": why}
    return out


def _vote(key, now, evidence):
    """Add this frame's evidence and decide: True when, over the last PERSIST_SEC seconds,
    at least VOTE_RATIO of the usable (not unknown) frames said "not wearing"."""
    dq = _votes.setdefault(key, deque())
    dq.append((now, evidence))
    while dq and now - dq[0][0] > config.PERSIST_SEC + 1.0:
        dq.popleft()
    if not dq or now - dq[0][0] < config.PERSIST_SEC:
        return False                             # not watched long enough yet
    usable = [e for t, e in dq if now - t <= config.PERSIST_SEC and e != 0]
    if len(usable) < config.VOTE_MIN_SAMPLES:
        return False
    return sum(1 for e in usable if e < 0) / len(usable) >= config.VOTE_RATIO


def _needed(vtype):
    if vtype == "zone":
        return config.ZONE_PERSIST_SEC
    if vtype == "fall":
        return 0.0
    return config.PERSIST_SEC


# ---------------------------------------------------------------- contract
def check(detections, frame, zones, now=None):
    """Contract: returns [{'track_id', 'type', 'box'}, ...] for violations that
    lasted long enough and are not in cooldown."""
    now = time.time() if now is None else now
    current = current_violations(detections, frame, zones, now)
    _last_frame.clear()
    _last_frame.update(current)
    alerts = []

    for tid, info in current.items():
        _last_seen_id[tid] = now
        for vtype in ("no_helmet", "no_vest", "zone", "fall"):
            key = (tid, vtype)
            if vtype in ("no_helmet", "no_vest"):
                # PPE: decided by voting over the last few seconds, not by one frame
                confirmed = _vote(key, now, info.get("evidence", {}).get(vtype, 0))
                _confirmed[key] = confirmed
                if not confirmed:
                    continue
                if now - _last_alert.get(key, -1e9) < config.COOLDOWN_SEC:
                    continue
                _last_alert[key] = now
                alerts.append({"track_id": tid, "type": vtype, "box": info["box"]})
                continue
            if vtype not in info["types"]:
                _first_seen.pop(key, None)          # violation stopped: reset its timer
                _confirmed[key] = False
                continue
            start = _first_seen.setdefault(key, now)
            _confirmed[key] = now - start >= _needed(vtype)
            if now - start < _needed(vtype):
                continue
            if now - _last_alert.get(key, -1e9) < config.COOLDOWN_SEC:
                continue
            _last_alert[key] = now
            alerts.append({"track_id": tid, "type": vtype, "box": info["box"]})

    # forget workers we have not seen for a while
    for tid in [t for t, seen in _last_seen_id.items() if now - seen > config.FORGET_SEC]:
        _last_seen_id.pop(tid, None)
        for d in (_first_seen, _last_alert, _votes, _confirmed):
            for k in [k for k in d if k[0] == tid]:
                d.pop(k, None)
    return alerts


def confirmed_types(track_id):
    """Violations currently CONFIRMED for a worker (after voting / persistence). The video overlay
    shows these, not one frame's raw guess, so labels do not flicker."""
    return {t for (tid, t), on in _confirmed.items() if tid == track_id and on}


def last_frame():
    """{track_id: {"box", "types", "evidence", "why"}} from the last check() (for diagnosis)."""
    return dict(_last_frame)


def vote_share(track_id, vtype, now):
    """Share of usable frames in the voting window that said "not wearing" (0..1), or None if no
    usable frame yet. An alert needs at least VOTE_RATIO (for diagnosis)."""
    usable = [e for t, e in _votes.get((track_id, vtype), ()) if now - t <= config.PERSIST_SEC and e != 0]
    return sum(1 for e in usable if e < 0) / len(usable) if usable else None


def zones_changed():
    """Call after loading new zones (forgets the prepared polygons)."""
    _poly_cache.clear()


def reset():
    """Clear all state (used by tests and the self-test)."""
    for d in (_first_seen, _last_alert, _last_seen_id, _poly_cache, _votes, _confirmed, _last_frame):
        d.clear()
    if fall_module is not None and hasattr(fall_module, "reset"):
        fall_module.reset()


if __name__ == "__main__":
    # Self-test: a worker without a helmet for 5 seconds, then walking into a danger zone.
    reset()
    worker = (7, 100, 100, 200, 400)
    vest = (100, 180, 200, 290, 0.9)
    zone = [[90, 380], [400, 380], [400, 450], [90, 450]]
    t = 0.0
    for step in range(50):                     # 10 checks per second
        det = {"persons": [worker], "helmets": [], "vests": [vest], "ppe_model": True}
        for v in check(det, None, [zone] if step >= 30 else [], t):
            print(f"t={t:4.1f}s  ALERT {v['type']:<9} worker {v['track_id']}")
        t += 0.1
    print("Expected: no_helmet at about t=3.0 s, zone at about t=3.5 s (0.5 s after entering).")
    print(f"Shapely in use: {HAVE_SHAPELY}, fall detection module: {fall_module is not None}")
