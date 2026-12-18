# SiteGuard

**Watches a construction site camera and shouts (in Kannada and Hindi) when a worker is missing a helmet or vest, walks into a danger zone, or falls.**

![SiteGuard web console, overview screen](docs/screenshots/overview-dark-1920x1080.png)

Picture a site supervisor with forty workers and one pair of eyes. They can't watch everyone all day, and the worker who took off his helmet ten minutes ago won't read an English warning on a screen anyway. That gap is what we wanted to close. SiteGuard runs on an ordinary Windows laptop connected to the site's CCTV. It catches the violations as they happen, plays a spoken alarm in the workers' own language, and sends the supervisor a photo on Telegram.

It's a team project from five of us, and we showed it at **Protatva'26**.

## What it does

- **PPE check:** flags workers without a helmet or safety vest, using a YOLOv8n model fine-tuned on a PPE dataset (`models/ppe.pt`)
- **Danger zones:** the supervisor draws polygons on the camera picture, and an alert fires when a worker's *feet* enter one
- **Fall detection:** body angle from MediaPipe Pose, with the bounding box shape as a backup signal
- **Voice alarms:** a siren, then the warning in Kannada and Hindi (Tamil and Odia are just a recording away). A worker missing both helmet and vest gets one alarm that names both
- **Telegram:** a snapshot of each violation goes to the supervisor's phone. Without internet, failed sends wait in a queue and are retried every 60 s
- **Incident log:** every violation is saved to SQLite with a snapshot
- **Web console:** live view, incident feed, a daily safety score, an Acknowledge/Resolve workflow for each incident, a zone editor, printable daily reports and settings

Everything except Telegram works offline.

## How it works

```
camera / video / RTSP
        │
        ▼
detector.detect()   YOLOv8 + ByteTrack: people, helmets, vests, each person with a track ID
        │
        ▼
rules.check()       PPE, danger zone (feet point in polygon), fall.is_fallen()
        │           + timers, voting and cooldown so one bad frame never rings the alarm
        ▼
alerts.alert()  ──▶ snapshot + SQLite row ──▶ web console (python -m console)
        │
        ├──▶ voice alarm on the laptop speaker
        └──▶ Telegram photo (with retry queue)
```

The five modules talk through a fixed contract (`detector.detect(frame)`, `rules.check(detections, frame, zones, now)`, `alerts.alert(violation, frame, camera)` and so on). That let five people work in parallel without breaking each other's code. All the thresholds, languages and paths live in `config.py`.

### My part: turning detections into alarms you can trust

I wrote `main.py` (the main loop), `rules.py` (the rules engine), `draw_zones.py` and `config.py`. The hard part wasn't detecting a helmet. It was deciding when a missing one is real, because the model flickers. A helmet disappears for three frames when a worker bends over, and a raw detector would ring the alarm every few seconds. Nobody keeps an alarm switched on after a day of that.

So `rules.py` doesn't trust any single frame:

- A missing helmet or vest has to persist for `PERSIST_SEC` (1 s) before it counts. If the detector loses it for under `PPE_GAP_SEC` (0.7 s), the timer keeps running instead of restarting.
- When the model is very sure (a bare head at ≥ 0.75 confidence, two checks in a row), the alarm fires at once. No point making a clear violation wait.
- Head scarves and cloth caps were a real problem: to the model they're neither a helmet nor a bare head, so those workers never got flagged. I added an "absence vote". A worker big enough to judge, with no sign of a helmet in 80% of checks over 2.5 s, is flagged. Someone whose helmet was clearly seen recently is never flagged just because the camera lost it for a moment.
- Each worker gets at most one alert per violation type every 60 s (`COOLDOWN_SEC`).
- Danger-zone entry uses the bottom-centre of the person's box (their feet), not the box itself. A worker standing *next to* a zone with an arm over it isn't inside it.

`draw_zones.py` lets you click out zone polygons on a frame from the video, or on a photo taken from the camera position. Later we added a zone editor to the web console, which writes the same `zones.json`.

## Running it (Windows)

1. Install **Python 3.11** from python.org and tick *Add Python to PATH*.
2. Run `setup.bat`. It needs internet once: it creates the venv, installs `requirements.txt`, downloads the YOLO and pose models, makes placeholder sounds and runs a health check.
3. Put a video in `videos\`.
4. Run `run_console.bat`. It starts the detector on the newest video in `videos\` (looping) and opens the console at http://localhost:8000.
5. Draw your danger zones on the **Zones** screen. They apply within a second.

Other sources:

```
run_console.bat videos\other.mp4
run_console.bat 0                                                    # laptop webcam
run_console.bat "rtsp://admin:PASSWORD@192.168.1.64:554/Streaming/Channels/101"   # Hikvision camera
```

Without the console, `python main.py --source videos\demo.mp4` shows the annotated video in a window (`--loop`, `--save out.mp4` and `--no-display` work too).

To demo the console with no camera, `python scripts\fake_data.py` adds sample incidents (marked "Sample"), and `--clear` removes them.

### Tests

```
python -m pytest tests -q
```

The tests need no camera, speaker or internet. `tests/fake_detector.py` stands in for YOLO, and `scripts/make_test_video.py` generates a synthetic clip. `python config.py` is a health check that reports on packages, models, voice clips, zones and `.env`.

## Team

| Who | What they built |
| --- | --- |
| Dheeraj | `main.py`, `rules.py`, `draw_zones.py`, `config.py`: main loop, rules engine, zones |
| Vedh | `detector.py`, PPE model training notebook, benchmark and evaluation scripts |
| Yashwanth ([@Yashwanth-devspec](https://github.com/Yashwanth-devspec)) | `alerts.py`, `db.py`, voice clips, Telegram, alert stress test |
| Shashank | `dashboard.py` (Streamlit fallback), sample data script |
| Shantanu | `fall.py`: fall detection |

The web console and the tests were shared work.

## Known limitations and what's next

- Fall detection has only been tested on synthetic sequences and staged falls. It needs proper testing with people actually falling (onto a mattress), and some camera angles still misfire. It can be switched off on the Settings screen.
- The voice clips in the repo are placeholders. Real recordings from native speakers go in `audio\` (see *Voice clips* below).
- There's no login on the console. Keep it on `127.0.0.1`, or only use `--host 0.0.0.0` on a trusted network.
- It runs one camera per detector process. Several cameras would need a process per camera and a camera picker in the console.
- On a CPU-only laptop, frame rate is the main constraint. `scripts\bench.py` measures it, and `FRAME_SKIP` / `IMGSZ` in `config.py` trade accuracy for speed.

---

# Reference

Everything below is the detailed manual we used while building and demoing SiteGuard.

## Live CCTV camera

`run_console.bat` takes a live camera instead of a video file. The laptop must be on the **same network** as the
camera (same Wi-Fi / switch as the camera or its recorder). Put the address in quotes:

| Camera | Command |
| --- | --- |
| Laptop webcam (a USB camera is usually `1`) | `run_console.bat 0` |
| Phone as a camera: Android app **IP Webcam**, tap *Start server*, use the address it shows | `run_console.bat "http://192.168.1.20:8080/video"` |
| Hikvision camera or recorder (channel 1, main stream) | `run_console.bat "rtsp://admin:PASSWORD@192.168.1.64:554/Streaming/Channels/101"` |
| Dahua / CP Plus | `run_console.bat "rtsp://admin:PASSWORD@192.168.1.108:554/cam/realmonitor?channel=1&subtype=0"` |
| Other brands | the camera's manual or web page lists its "RTSP URL" |

- For a slow laptop use the camera's smaller second stream: Hikvision `.../Channels/102`, Dahua `subtype=1`.
- A password with `@`, `:` or `#` must be written as `%40`, `%3A`, `%23` in the address.
- Test the address first in **VLC** (Media -> Open Network Stream). If VLC shows the picture, SiteGuard can read it.
- The Live view title shows `cam1 · IP camera 192.168.1.64` (never the password). If the stream drops (Wi-Fi blip,
  camera reboot), the detector reconnects by itself every 2 seconds.
- Draw the danger zones again for the camera's view (Zones screen).

## Web console

`python -m console` (or `run_console.bat`, which also starts the detector) serves the console at
http://localhost:8000 and opens the browser. It works fully offline: the font and every script are in
`console/static/`. It only reads the database, snapshots and live frame that `main.py` writes, so it does not
slow detection down. The supervisor's actions (incident status, zones, settings) are the only things it writes.

| Screen | What it shows |
| --- | --- |
| **Overview** | Safety score and today's counts with the change vs yesterday, live camera with zone overlay, live incident feed, violations per hour by type. A critical incident (zone entry, fall) shows a pop-up with the snapshot, outlines the live panel in red and, if sound is on, plays a chime in the browser. |
| **Incidents** | Filterable, sortable table (type, status, date range, worker search; camera from the top bar) with pages. Click a row for the detail drawer: large snapshot, details, Acknowledge / Resolve with a note, previous / next. |
| **Zones** | The current camera picture: draw, move, edit, name and delete danger-zone polygons, then save. Replaces `draw_zones.py` for normal use (the script still works). |
| **Reports** | Daily summary for a date (score, counts, statuses, timeline, top risks, snapshots); Print / save as PDF, Download CSV. |
| **Settings** | Seconds before alarms, cooldown, confidence, voice languages and their order, Telegram on/off (the token stays in `.env` and is never shown). Saved in `settings.json`; they apply the next time `main.py` starts. |

Top bar: camera, date, light/dark theme
(remembered), alert chime on/off. If the console server cannot be reached, a banner says so.

Notes
- To show the console without a camera: `python scripts\fake_data.py` adds realistic **sample** incidents over
  today and yesterday (marked "Sample" everywhere); `python scripts\fake_data.py --clear` removes only those.
- Other options: `python -m console --port 8001` (if 8000 is busy), `--no-browser`. `--host 0.0.0.0` lets other
  devices on the same network open it: only do this on a trusted network, there is no login.
- The live frame no longer has zones drawn into it (the console draws them). For the Streamlit dashboard, set
  `LIVE_SHOW_ZONES = True` in `config.py`.
- API docs: http://localhost:8000/api/docs.

## Setup in detail

| Python | What works |
| --- | --- |
| **3.11** (recommended) | Everything. Fall detection with MediaPipe Pose. |
| 3.12 | Everything (same as 3.11). |
| 3.13 | Everything runs. MediaPipe installs as version 1.x, which needs the pose model file `models/pose_landmarker_lite.task` (`setup.bat` downloads it). If MediaPipe does not work on your machine, fall detection still runs using the box shape only (it prints a message once). |

`setup.bat` does all of this:

```
py -3.11 -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python -c "import detector; detector.load_model()"    # downloads yolov8n.pt once
python fall.py --download-model                        # pose model for MediaPipe 1.x
python scripts\make_placeholder_audio.py               # beep placeholders for voice clips
python config.py                                        # health check
```

### Fall detection: switching to a Python 3.11 venv

If you made the venv with Python 3.13 and fall detection prints
`[fall] MediaPipe ... using the box aspect ratio only`, make a Python 3.11 venv instead:

```
py -3.11 --version
```
If that says Python 3.11 was not found, install Python 3.11 from python.org first. Then, in the project folder:

```
rmdir /s /q venv
```
(in PowerShell: `Remove-Item -Recurse -Force venv`)

```
py -3.11 -m venv venv
venv\Scripts\activate
python --version
python -m pip install --upgrade pip
pip install -r requirements.txt
python fall.py --download-model
python fall.py
```

`python fall.py` must print `Pose backend: solutions` or `Pose backend: tasks`. On Python 3.11/3.12 you can also
install the classic MediaPipe, which needs no model file: `pip install "mediapipe==0.10.21"`.
The first run of the classic version downloads a small model, so run `python fall.py` once with internet.

## How to run each part

| Command | What it does |
| --- | --- |
| `python draw_zones.py --source videos\demo.mp4` | Draw danger zones: click points, `n` closes a zone, `u` undo, `c` clear, `s` save, `q` quit |
| `python draw_zones.py --source site_photo.jpg` | Same, on a photo taken from the camera position |
| `python draw_zones.py --source videos\demo.mp4 --list` | Print and check the saved zones (no window) |
| `python main.py --source videos\demo.mp4` | Run SiteGuard on a video (`q` or closing the window quits) |
| `python main.py --source 0` | Webcam (try `1` for a USB camera) |
| `python main.py --source rtsp://user:pass@ip:554/stream1 --camera cam2` | IP camera |
| `python main.py --source videos\demo.mp4 --loop` | Replay the video forever (exhibition) |
| `python main.py --source videos\demo.mp4 --save out.mp4` | Also save the annotated video |
| `python main.py --source videos\demo.mp4 --no-display` | No window (testing) |
| `python -m console` | Web console at http://localhost:8000 (opens the browser) |
| `run_console.bat` / `run_console.bat videos\other.mp4` / `run_console.bat 0` | Detector + web console together |
| `streamlit run dashboard.py` | Simple fallback dashboard at http://localhost:8501 |
| `run_demo.bat` / `run_demo.bat videos\other.mp4` / `run_demo.bat 0` | Dashboard + main loop together |
| `python config.py` | Health check: packages, models, clips, zones, `.env` |
| `python -m pytest tests -q` | All automatic tests (no camera, speaker or internet needed) |

Self-tests of each module:

| Command | Checks |
| --- | --- |
| `python detector.py --source videos\demo.mp4` | Boxes, IDs and FPS (`--save out.mp4`, `--no-display`) |
| `python rules.py` | A worker without a helmet, then in a zone: prints the alerts |
| `python fall.py` / `python fall.py --image photo.jpg` | Fall logic on synthetic sequences / body angle in a photo |
| `python alerts.py` | One alert of each type: snapshot, database row, sound, Telegram (if `.env` set) |
| `python db.py` | Database functions on a temporary database |
| `python dashboard.py` | Prints today's numbers without a browser |
| `python -m console.server` | Calls every console API route once and prints the status codes |

Helper scripts in `scripts/`:

| Command | What it does |
| --- | --- |
| `python scripts\make_test_video.py` | Synthetic 10 s test video `videos\synthetic.mp4` (coloured boxes as workers) |
| `python scripts\bench.py --source videos\demo.mp4` | Measures real `detect()` FPS at image size 480 and 640, CPU and GPU |
| `python scripts\evaluate.py --data path\to\data.yaml` | Precision, recall, mAP50, mAP50-95 per class for `models\ppe.pt` |
| `python scripts\extract_frames.py --every 15` | Saves frames from `videos\` to `frames\` for labelling (skips near-duplicates) |
| `python scripts\fake_data.py` / `--clear` | 40 fake violations for showing the dashboard / remove only the fake ones |
| `python scripts\stress_alerts.py` | 5 alerts per second for 2 minutes; checks `alert()` never takes 20 ms or more |
| `python scripts\make_placeholder_audio.py` | Beep placeholders for every voice clip (never overwrites real recordings) |

To empty the database (for example before the exhibition): `python -c "import db; print(db.clear_all())"`.

## Training the PPE model

1. Open `notebooks/train_ppe.ipynb` in Google Colab (Runtime -> Change runtime type -> T4 GPU).
2. Fill in your Roboflow API key, workspace, project and version (keep the key private, never commit it).
3. Run the cells in order. Training saves to Google Drive; if Colab disconnects, run cells 1-4 again and then the
   **Resume** cell.
4. Note the per-class precision, recall, mAP50 and mAP50-95 from the validation cell for the report.
5. Download `best.pt`, rename it to **`models\ppe.pt`** (do not commit it; share it on Google Drive).
6. Check it on the laptop:
   ```
   python detector.py --source videos\demo.mp4
   python scripts\evaluate.py --data path\to\data.yaml
   python scripts\bench.py --source videos\demo.mp4
   ```
   `detector.py` prints the model's class names and warns about any name not in `CLASS_MAP` in `config.py`.
   Add those names to `CLASS_MAP` (lower-case) if they mean person, helmet, vest, no-helmet or no-vest.

### How "no helmet" / "no vest" is decided (`PPE_RULE` in `config.py`)

- **Models with "NO-..." classes** (`NO-Hardhat`, `NO-Construction-Hat`, `NO-Safety-Vest`, ...): a worker is flagged
  only when the model **sees** a bare head or a missing vest on them, with at least `NO_PPE_CONF` (0.6) confidence.
  A helmet the model simply misses (worker bent over, hidden behind rebar) is not a violation. This gives far fewer
  false alarms.
- **Models without them** (helmet and vest classes only): a worker is flagged when no helmet / vest box is found on
  their head / torso.

`PPE_RULE = "auto"` (the default) picks the first when the model has "NO-..." classes. `detector.py` prints which rule
is used. Models trained on Roboflow's construction-site-safety style datasets (classes such as `Construction-Hat`,
`NO-Construction-Hat`, `Safety-Vest`, `NO-Safety-Vest`, `Person`) work without changes: put the `.pt` file at
`models\ppe.pt`. Only use weights and videos you have the right to use.

**Far-away workers and head scarves:**
- *Second look* (`PPE_CROP_PASS`): every worker is cut out of the frame, enlarged to `CROP_IMGSZ` (320) and checked
  again. On a wide frame a distant head is only a few pixels after shrinking to `IMGSZ`; in the crop it is big enough.
  A bare head in a crop counts from `CROP_NO_PPE_CONF` (0.4). Costs about one extra detection per frame.
- *Helmet not seen* (`ABSENCE_TYPES`): a head scarf or cloth cap is neither a helmet nor a bare head to the model, so
  it never reported those workers. Now a worker at least `ABSENCE_MIN_HEIGHT` (120 px) tall with **no sign of a helmet**
  (not even a weak one, `ABSENCE_SEEN_CONF` 0.2) in 80% of the checks over 2.5 s is flagged too. A worker whose helmet
  was clearly seen in 20% of the last 30 s is a helmet wearer and is never flagged just because the camera lost the
  helmet for a moment. `ABSENCE_TYPES = []` switches this off.
- If the model sees both a helmet and a bare head on the same worker, the surer of the two wins.

**How fast the alarm comes:** when the model sees a bare head or a missing vest with at least `INSTANT_CONF` (0.75)
confidence in two checks in a row, the alarm goes off **at once**. Less sure detections (and the "absence" rule)
must last `PERSIST_SEC` (1 s); if the detector loses them for less than `PPE_GAP_SEC` (0.7 s), the time keeps
running instead of starting again. Both are on the **Settings** screen (restart `run_console.bat` after saving).
If a saved `settings.json` still says 3 seconds, change it there.

More training data from our own cameras: `python scripts\extract_frames.py`, upload `frames\` to Roboflow, label,
make a new dataset version and train again.

## Voice clips

`audio\` must contain `siren.wav` and `{helmet,vest,zone,fall}_{lang}.wav` for every language in `LANGS`
(`config.py`). The placeholders from `scripts\make_placeholder_audio.py` are beeps. **Replace them with real
recordings by native speakers**: the file names, phrases and recording tips are in `audio\README.txt`.
Recorded on a phone? Rename the files to the clip names (`helmet_kn.m4a`, `vest_hi.mp3`, ...), put them in one
folder and run `python scripts\import_voice_clips.py C:\path\to\folder`: it converts any phone format to WAV,
cuts the silence at both ends and makes all clips equally loud. Then `python alerts.py` plays them.
To add Tamil or Odia, record the four clips (`helmet_ta.wav`, ... / `helmet_or.wav`, ...) and add `"ta"` or `"or"`
to `LANGS`. Test with `python alerts.py`.

One alert plays the siren, then the clip in each language. While it plays, new alerts are still recorded but
their sound is skipped, so alarms never pile up. `SOUND_ENABLED = False` in `config.py` turns sound off.

## Telegram alerts

1. In Telegram, talk to **@BotFather**, send `/newbot`, and copy the **token**.
2. Send any message to your new bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and
   copy the number after `"chat":{"id":` (the **chat id**). For a group, add the bot to the group first.
3. Create a file called `.env` in the project folder (it is in `.gitignore`; never commit it):
   ```
   TELEGRAM_TOKEN=123456789:ABCdef...
   TELEGRAM_CHAT_ID=987654321
   ```
4. Test: `python alerts.py` (one test alert of each type is sent to the phone).

The types in `TELEGRAM_TYPES` are sent: all four by default (missing helmet, missing vest, danger zone, fall), each worker at most once per `COOLDOWN_SEC` for the same thing. Choose them on the **Settings** screen (Phone alerts). Without `.env` or internet, SiteGuard prints one message
and continues; failed photos are kept (at most 20) and retried every 60 seconds.

## Troubleshooting

**What the boxes mean** (`DRAW_STYLE = "labels"` in `config.py`): every detection shows its class name and confidence,
e.g. `0.94 Construction-Hat`. Workers are blue (`0.99 Person`), safety gear green, missing gear (`NO-Safety-Vest`) and
workers with a violation red, and **Attention!** appears bottom-right while anything is wrong. Tracking IDs are hidden
(`SHOW_IDS = True` shows them); `DRAW_STYLE = "ids"` brings back the older style. To make a smooth annotated video of a
clip (every frame processed, no live view): `python main.py --source videos\clip.mp4 --save out.mp4 --no-display`.

**The console still says "Connection lost" or shows old screens after an update**: an older console (e.g. from another
copy of the project) was still running on port 8000, or the browser used old cached files. The console now closes an
older SiteGuard console on its port when it starts, and loads its files from a new address after every update.

**The console shows an old video / jumps between two videos**: an older detector was still running. `run_console.bat`
now closes it first, and `main.py` refuses to start while another one runs ("Another SiteGuard detector ... is
already running"): close the old "SiteGuard detector" window. The Live view title shows which file is playing.

**The alarm beeps too often**: after an alarm sound, the speaker stays quiet for **Quiet time after an alarm sound**
(Settings screen, `ALARM_GAP_SEC`, default 20 s = at most 3 alarms a minute). Alerts in between are still saved and
shown. The browser chime rings at most once every 15 s.

**Each alarm plays 3 times**: siren, then every language, repeated **Play each alarm** times (Settings screen,
`ALARM_REPEAT`, default 3) with a short pause, so workers do not miss it. Set it to 1 for a single round.
Violations found together (a worker with no helmet **and** no vest) make **one** alarm that names both in each
language ("helmet ... vest" in Kannada, then in Hindi), not two alarms one after the other. A violation found while
an alarm plays joins its next round.

**`venv\Scripts\activate` does not work**
- In **cmd**: `venv\Scripts\activate` (or `venv\Scripts\activate.bat`).
- In **PowerShell**: `venv\Scripts\Activate.ps1`. If it says *running scripts is disabled on this system*, run once:
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then try again. Or simply use cmd.
- In VS Code: Ctrl+Shift+P -> *Python: Select Interpreter* -> choose `.\venv\Scripts\python.exe`.
- After activating, the prompt starts with `(venv)`. Check with `python --version`.

**`py` is not recognised**
- `py` is the Python launcher installed by the python.org installer. Re-run the installer, choose *Modify* and tick
  *py launcher*, or use `python -m venv venv` instead of `py -3.11 -m venv venv`.
- If `python` opens the Microsoft Store: Settings -> Apps -> Advanced app settings -> App execution aliases ->
  turn off *python.exe* and *python3.exe*, then install Python from python.org.
- `py --list` shows the installed Python versions.

**MediaPipe on Python 3.13**: see *Fall detection: switching to a Python 3.11 venv* above. Without MediaPipe,
everything else works and falls are detected from the box shape only.

**False fall alarms**: a fall now needs the back **and** the legs to go flat within about a second and stay down for
1.5 s (`FALL_HOLD_SEC`), so a worker bending over to shovel or tie rebar no longer counts. Without MediaPipe, the box
must turn wide **and** shrink to 60% of its standing height (`FALL_HEIGHT_RATIO`). Run `python config.py`: if MediaPipe
is not working, only the box shape is used and false alarms are more likely (fix: README, *Fall detection*). If a camera
angle still misfires, switch fall alarms off on the **Settings** screen (Fall detection); everything else keeps working.

**Slow (low FPS)**
- Measure first: `python scripts\bench.py --source videos\demo.mp4`.
- In `config.py`: `FRAME_SKIP = 3` (detect on every 3rd frame), `IMGSZ = 416` or `320` (faster, but small/far
  workers are missed).
- Fall detection runs MediaPipe on every worker's crop; with many people it is the slowest part. Fewer people in the
  view or a higher `FRAME_SKIP` helps.
- Plug in the charger and set Windows power mode to *Best performance*; close Chrome tabs, Teams and games.
- An NVIDIA GPU is used automatically when PyTorch with CUDA is installed (`detector.py` prints `GPU`).
- On an Apple Silicon Mac (M1, M2, ...) the Mac's GPU is used automatically (`detector.py` prints
  `Apple GPU (MPS)`). If that ever fails, it switches to the CPU by itself; `USE_MPS = False` in `config.py` skips it.
- The console's live view shows only frames the detector has just checked, at most `LIVE_FPS` (15) a second, so a
  faster detector means a smoother live view.
- Use a 720p source, not 4K (resizing 4K frames costs time).

**Poor camera quality / missed detections**
- Light: avoid the sun or a window behind the workers (backlight); add light at night.
- Mount the camera 3-4 m high, angled down 30-45 degrees, so heads and feet are both visible (feet decide zone entry).
- Workers smaller than `MIN_PERSON_HEIGHT` (60 px) are not checked for PPE: move the camera closer or zoom in.
- Clean the lens, fix the camera firmly (a shaking camera moves the zones), use 720p or 1080p.
- Redraw the zones whenever the camera moves.
- If helmets of a certain colour are missed, add your own frames (`extract_frames.py`) to the dataset and retrain.

**Webcam does not open**: try `--source 1`; close Zoom/Teams/Camera app; allow camera access in Windows privacy settings.

**No sound**: check the speaker/volume and that `audio\` has the `.wav` files (`python config.py`).
`python alerts.py` prints `sound disabled (...)` if Windows has no audio output.

**Console: "Port 8000 is already in use"**: the console is already running (look for its window), or start it on
another port: `python -m console --port 8001`.

**Console: the browser did not open**: open http://localhost:8000 yourself. Use Chrome or Edge (a recent version).

**Console: "Detector stopped"**: `main.py` is not running or not producing frames. Start it (or use
`run_console.bat`). The banner disappears within 5 seconds of the first new frame.

**Console: live view stays black**: check that `snapshots\latest.jpg` changes while `main.py` runs; reload the
page (F5). Only one camera's live view is shown (the one `main.py` runs on).

**Dashboard shows nothing / old data**: is `main.py` running? The live view warns after 2 minutes without a new
frame. Run the dashboard from the project folder. If port 8501 is busy: `streamlit run dashboard.py --server.port 8502`.

**`lap` / "requirements not found" messages from Ultralytics**: run `pip install -r requirements.txt` again
(the tracker needs `lap`).
