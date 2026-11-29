# SiteGuard

AI safety monitoring for construction sites: detects missing helmets and vests, danger-zone entry and falls from CCTV or a webcam, plays voice alerts, logs violations and shows them on a dashboard. Runs offline on a laptop.

## Who owns what

| File | Owner | State now |
| --- | --- | --- |
| `main.py`, `rules.py`, `draw_zones.py`, `config.py` | Dheeraj | Working, tested |
| `detector.py` | Vedh | Starter: works with `yolov8n.pt` (persons only) until `models/ppe.pt` exists |
| `alerts.py`, `db.py` | Yashwanth | Starter: saves snapshot + database row; no sound or Telegram yet |
| `dashboard.py` | Shashank | Starter: score, counts, live view, table, snapshots |
| `fall.py` | Shantanu | Placeholder: always returns False |

Only edit your own files. Keep the function names and arguments exactly as they are (the shared contract), so everything keeps working together.

## Setup (Windows, once)

1. Install Python 3.10 or 3.11 from python.org (tick "Add Python to PATH").
2. Clone the repo, open the folder in a terminal and run `setup.bat`.
3. Every time after: `venv\Scripts\activate`

## Run

```
python draw_zones.py --source videos/test1.mp4     # draw danger zones, press s to save, q to quit
python main.py --source videos/test1.mp4           # run the system (q to quit)
python main.py --source 0                           # webcam
streamlit run dashboard.py                          # dashboard, in a second terminal
python -m pytest tests -q                           # rule tests
```

Test videos go in `videos/` (shared on Google Drive, not GitHub). The trained model goes in `models/ppe.pt`. Voice clips go in `audio/` as `siren.wav`, `helmet_kn.wav`, `vest_hi.wav`, `zone_kn.wav`, `fall_hi.wav`, etc.

## How it fits together

```
frame -> detector.detect() -> rules.check() -> alerts.alert() -> db + snapshot (+ sound, Telegram)
                                                     dashboard.py reads siteguard.db and snapshots/latest.jpg
```

All settings (thresholds, languages, paths, class names) are in `config.py`.

## Notes

- Until `models/ppe.pt` exists, the system only tracks people and checks danger zones; helmet and vest checks start automatically once the trained model is in place. If its class names differ, add them to `CLASS_MAP` in `config.py`.
- For video files the 3-second rule uses the video's own clock, so results are the same at any processing speed.
- Never commit `.env` (Telegram token), videos, snapshots or the database.
