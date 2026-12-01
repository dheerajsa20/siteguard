# SiteGuard: feature map and accuracy audit

This document maps every part of SiteGuard, how each works, how it was verified, the bugs found in
the accuracy audit, and what still limits accuracy. Numbers are measured, not estimated; where
something was not measured, it says so.

## 1. How a frame flows through the system

```
camera / video
  └─ main.py ───────────── reads frames, runs detection on every FRAME_SKIP-th frame
       ├─ detector.detect()      STAGE 1  YOLOv8 (models/ppe.pt) + BoT-SORT/ReID tracker, PEOPLE ONLY, at IMGSZ 640
       │                         STAGE 2  each worker cut out, resized to CROP_SIZE, untracked PPE detection on the crop
       ├─ rules.check()          per worker, per frame: helmet / vest = wearing | not wearing | unknown
       │                         voting over PERSIST_SEC  ->  confirmed violation  ->  cooldown
       │                         zone: feet point inside a polygon for ZONE_PERSIST_SEC
       │                         fall: fall.is_fallen() (pose angle, box-shape backup)
       ├─ alerts.alert()         snapshot + database row (thread) · siren + voice (thread) · Telegram (thread)
       └─ snapshots/latest.jpg   live frame, LIVE_FPS times a second (atomic write)
console (python -m console) ──── reads siteguard.db, snapshots, live frame; writes only status, zones, settings
dashboard.py (fallback) ──────── reads the same, read-only
```

## 2. Feature map

| Feature | Where | How it works | How it was verified | Status |
| --- | --- | --- | --- | --- |
| Person detection + tracking | `detector.py`, `siteguard_botsort.yaml` | `ppe.pt` or a stock COCO model (`PERSON_MODEL`) at 640; tracker follows people only; BoT-SORT with re-identification keeps a worker's ID after short losses | real model on a 4-person clip (IDs 1-5, camera pans); user's demo video (ID stayed the same) | ✅ |
| Helmet / vest detection | `detector.refine_with_crops()` | every worker (up to 8, closest first) cut out with a margin, resized to 320 px, PPE model run on the crop without tracking; boxes mapped back and de-duplicated | unit tests with a fake second-stage model; timing with a same-size model | ✅ (accuracy on user footage: see §4) |
| Helmet / vest decision | `rules.ppe_evidence()`, `rules._vote()` | wearing / not wearing / unknown per frame; unknown if too small, head cut off by the picture edge, or hidden by a worker in front (feet lower); "not seen" counts only for workers ≥120 px (helmet) / ≥200 px (vest); alert when ≥80% of usable frames in 3 s say "not wearing" | `tests/test_accuracy.py` (flicker, occlusion, small workers, crouching, neighbours' vests) | ✅ |
| On-screen labels | `main.py`, `rules.confirmed_types()` | the overlay shows the same confirmed decision as the alerts, not one frame's raw guess | unit test | ✅ |
| Danger zones | `rules.in_any_zone()`, console Zones editor, `zones.json` | feet point (bottom centre of the box) inside a polygon for 0.5 s; zones in pixel coordinates; main.py reloads zones within 1 s of saving | unit + pipeline tests; live check by user | ✅ fixed cameras only (§5) |
| Fall detection | `fall.py` | MediaPipe Pose body angle (upright → lying in ≤1 s, held 1 s); box-shape backup only when pose is not visible; no fall check for boxes cut off by the picture edge | unit tests; real clip (false fall found and fixed, §3) | ✅ not tested with real falls |
| Alerts | `alerts.py` | queues + worker threads; alert() returns in ≤3 ms (measured, 600 calls) | stress test, unit tests | ✅ |
| Voice | `alerts.py`, `audio/` | siren + clip per language, one alert at a time | dummy audio driver | ⚠️ needs real recordings |
| Telegram | `alerts.py` | zone and fall photos; 20-item retry queue | mocked | ⚠️ needs token |
| Storage | `db.py` + `incident_status` table | SQLite WAL; never raises | 5-thread write test; 5,000-row console test | ✅ |
| Web console | `console/` | FastAPI + SSE + MJPEG; overview, incidents, zones, reports, settings | API tests; headless browser at 3 sizes × 2 themes | ✅ |
| Training | `notebooks/train_ppe.ipynb` | YOLOv8n, Roboflow "construction safety" v2 (2,599 train images), 100 epochs | user run on Kaggle (results §4) | ✅ |

## 3. Bugs found in this audit (and fixed)

1. **Helmets and vests were dropped by the tracker.** All classes went through `model.track()`. Ultralytics
   then keeps only *confirmed* tracks: a detection must be at least `new_track_thresh` (0.5) confident and
   be seen again on the next processed frame. Helmets/vests at 0.3–0.5 never reached the rules, so
   workers wearing them were reported as not wearing them. **Fix:** the tracker follows people only;
   PPE comes from an untracked detection on each worker's crop.
2. **Detection ran at 480 px, the model was trained at 640.** Small helmets became even smaller.
   **Fix:** `IMGSZ = 640`.
3. **The overlay showed raw single-frame guesses.** Labels such as "no vest" flickered on workers who
   were never alerted, making the system look less accurate than its alerts. **Fix:** the overlay
   shows confirmed violations only.
4. **"Not seen" was treated as "not worn"** for every worker, including tiny, hidden or cut-off ones.
   **Fix:** three evidence states and voting (§2).
5. **Vest test failed for bending / crouching workers** (a vest had to cover 30% of a fixed torso
   band). **Fix:** a vest belongs to a worker when most of the vest box lies on the body.
6. **False falls:** a worker cut off by the picture edge has a short, wide box, which looked like a
   fall (one false fall on a clip with no falls). **Fix:** no fall check for cut-off boxes; the
   box-shape backup is ignored while the pose model sees the body upright.
7. Earlier: person IDs changed often (tracker forgot workers after ~1-2 s) → patient tracker + ReID.

All fixes have tests (`python -m pytest tests -q`).

## 4. What the accuracy depends on (measured)

Model `ppe.pt`, test split of 74 images it never saw (Roboflow "construction safety" v2):

| Class | Precision | Recall | mAP50 |
| --- | --- | --- | --- |
| Hardhat | 0.97 | 0.84 | 0.91 |
| Safety Vest | 0.89 | 0.89 | 0.91 |
| NO-Safety Vest | 0.93 | 0.76 | 0.81 |
| Person | 0.79 | 0.78 | 0.86 |
| NO-Hardhat | 0.79 | 0.56 | 0.52 |

Speed (this audit's 4-core cloud CPU, not the demo laptops; YOLOv8n-size model, 4.5 workers per frame):
full two-stage pipeline 112 ms per detection at 640. `PPE_CROP_PASS = False` (one untracked full-frame
PPE pass instead of crops) is faster but worse for small workers.

### Which model should find the people? (measured)

People and their IDs can come from `ppe.pt` (default, `PERSON_MODEL = ""`) or from a stock COCO model
(`PERSON_MODEL = "yolov8n.pt"`, `"yolo11s.pt"`, ...); helmets and vests always come from `ppe.pt`.
`scripts/compare_people_models.py` measures this on any video. Result on the only real clip available
in this environment (Ultralytics' public crowd clip: 62 frames, 640x360, camera looking straight down,
~38 people; 4-core CPU, tracker `siteguard_botsort.yaml`):

| Person model | People per frame (tracked) | Distinct IDs | IDs living < 2 s | ms per frame |
| --- | --- | --- | --- | --- |
| yolov8n.pt | 26.4 | 33 | 14 | 62 |
| yolov8s.pt | 25.1 | 29 | 10 | 126 |
| yolo11n.pt | 11.4 | 13 | 5 | 64 |
| yolo11s.pt | 16.4 | 19 | 5 | 109 |
| yolo11m.pt | 9.9 | 12 | 5 | 236 |

On this clip the **bigger models found fewer people**, not more (raw boxes at confidence 0.25 on
the same frame: yolov8n 32, yolo11s 25, yolo11m 15). Fewer IDs here mostly means fewer people found,
not steadier tracking. The clip is short, grey and seen from above, so it does not predict a
construction camera; `ppe.pt` could not be tested here (not in the repository). **Choose with your
own video:** `python scripts/compare_people_models.py --source videos/<clip>.mp4`.

**Not measured yet: alert accuracy on the team's own footage.** The model and videos are not in this
repository. To measure it: run one clip, open every alert in the console, and count correct vs false
alerts (alert precision); then watch the clip and count missed violations (alert recall).

## 5. Finding where the errors come from (before changing the architecture)

Every false or missed alert has one cause in one stage. These tools separate the stages so the fix
goes to the right place:

| Stage | Question | Tool | What to look at |
| --- | --- | --- | --- |
| Dataset | Are the labels right, balanced, without copies? | `scripts/audit_dataset.py` (notebook step 5b) | class balance, label errors, tiny boxes, duplicates / train-test leaks, people with no helmet label |
| Detection model | Which class is weak, and why? | `scripts/evaluate.py` (notebook step 8) | per-class P / R / F1 at SiteGuard's threshold, recall by object size, confusion (bare head called "helmet"?) |
| Model size / augmentation | Does a bigger model or more augmentation help on OUR data? | notebook step 11 (+ 12 tuning) | per-class F1 side by side, one change per run, same seed |
| People + IDs | Which model finds the people and keeps IDs? | `scripts/compare_people_models.py` | people per frame, distinct IDs, short IDs |
| Whole pipeline | At which stage does each alert go wrong? | `scripts/diagnose.py` | `alerts/` pictures and `alerts.csv` cause: model / threshold / rule / tracking / camera / zone / fall; `trace.csv` per worker per frame |
| Unseen CCTV | How good are the alerts on new footage, per lighting / angle / occlusion? | `scripts/score_alerts.py` with a truth CSV | precision / recall / F1 per type and condition; false alarms by cause; why each event was missed |

How `diagnose.py` names the cause of a helmet/vest alert (from the worker's frames in the voting
window): a "no-helmet" box in most frames → **model** (says no helmet); a helmet found only below the
threshold (0.10–0.30) in ≥30% of frames → **threshold**; a helmet next to the head but outside the head
area → **rule**; nothing at any confidence → **model** (does not recognise it: dataset). It also notes
**tracking** (the ID appeared less than PERSIST_SEC + 1 s before the alert) and **camera** (worker
small in the picture). Zone alerts: feet within 15 px of the line, or feet cut off by the picture
edge. Falls: decided by the pose angle or by the box shape only.

The cause is a pointer, not a verdict: it says what the pipeline saw; whether the alert was right is
decided by a person (the `correct` column, or the truth CSV). `score_alerts.py` then shows which
causes are common in false alarms but rare in correct alerts: that is where to work.

Tested here with planted problems (`tests/test_diagnostics.py`) and run on COCO8 (8 images) and a
public 2-second crowd clip; **not yet run on the PPE dataset or the team's footage** (neither is in
this environment).

## 6. Remaining limits (honest)

- **The model is the ceiling.** It was trained on 2,599 public images. Orange vests, unusual helmets,
  night scenes, rain and fisheye cameras are under-represented. NO-Hardhat is the weakest class (0.52).
  The biggest single improvement is **retraining with frames from your own cameras**
  (`scripts/extract_frames.py` → label in Roboflow → train again).
- **Camera placement matters more than any setting.** Workers should be at least ~120 px tall; mount
  cameras 3-4 m high, angled down, no fisheye, no backlight.
- **Zones assume a fixed camera.** With a moving camera, zones stay on the same pixels, not on the
  same ground. (Future work: anchor zones to the scene with feature matching / homography.)
- **Crowds:** at most 8 workers per frame are judged for PPE (closest first); others are "unknown".
- **Falls:** tested on synthetic sequences and one real clip without falls; not yet on real falls.
- **Speed on CPU:** the two-stage pipeline does ~8 detections per second here; a GPU or a laptop with
  Apple Silicon is faster.

## 7. Settings that control accuracy (`config.py`)

| Setting | Default | Effect |
| --- | --- | --- |
| `IMGSZ` | 640 | detection size; lower = faster, misses small people |
| `PPE_CROP_PASS` | True | two-stage PPE detection on worker crops |
| `CROP_SIZE` / `CROP_MAX_PER_FRAME` | 320 / 8 | crop resolution / workers judged per frame |
| `CROP_CONF` / `CONF` | 0.30 / 0.4 | minimum confidence for PPE in crops / full frame |
| `MIN_PERSON_HEIGHT` | 60 | smaller workers are never judged for PPE |
| `ABSENCE_MIN_HEIGHT` / `VEST_ABSENCE_MIN_HEIGHT` | 120 / 200 | "not seen" counts as missing only above these heights |
| `OCCLUSION_FRAC` | 0.35 | head/torso this much hidden by a worker in front → unknown |
| `VOTE_RATIO` / `PERSIST_SEC` | 0.8 / 3.0 | share of "not wearing" frames needed / voting window |
| `PERSON_MODEL` | "" (ppe.pt) | which model finds people + IDs; pick with `scripts/compare_people_models.py` |
| `TRACKER` | siteguard_botsort.yaml | BoT-SORT + ReID (steady IDs); `siteguard_tracker.yaml` is faster |
