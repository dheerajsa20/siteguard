# SiteGuard exhibition checklist

## The night before

**Software**
- [ ] `git pull` on the demo laptop, then `venv\Scripts\activate`.
- [ ] `python -m pytest tests -q`: everything passes.
- [ ] `python config.py`: every line `[OK]` except the ones you expect (for example `.env` if there is no Telegram).
- [ ] `models\ppe.pt` is the final trained model: `python detector.py --source videos\demo.mp4` shows helmet and vest boxes.
- [ ] `python fall.py` prints `Pose backend: solutions` or `tasks` (not `none`).

**Video and zones**
- [ ] `videos\demo.mp4` is there, plus a **backup copy on a USB stick** and on Google Drive.
- [ ] Danger zones drawn on the demo video: `python draw_zones.py --source videos\demo.mp4`, then
      `python draw_zones.py --source videos\demo.mp4 --list` says `zones OK`.
- [ ] If you show the webcam: draw zones for the webcam too (`--source 0`), from the exact place the camera will stand.
- [ ] Record a backup: `python main.py --source videos\demo.mp4 --save backup_demo.mp4` and check it plays in VLC.

**Sound and phone**
- [ ] Real voice recordings in `audio\` (not beeps): `python alerts.py` plays siren + Kannada + Hindi.
- [ ] Speaker charged, cable/Bluetooth paired, volume tested in a noisy room.
- [ ] `.env` with the Telegram token; `python alerts.py` sends the zone and fall photos to the phone.
- [ ] Phone hotspot ready for Telegram (exhibition Wi-Fi is often bad).

**Laptop**
- [ ] Charger packed. Power mode *Best performance*. Sleep and screen-off set to *Never* while plugged in.
- [ ] Windows Update paused; notifications off (Focus assist / Do not disturb).
- [ ] Full rehearsal: `run_demo.bat`, leave it running **30 minutes**, check it is still smooth and the dashboard updates.
- [ ] Rehearse **offline**: Wi-Fi off, `run_demo.bat` still works (only Telegram stops).
- [ ] Decide the dashboard history: empty (`python -c "import db; print(db.clear_all())"`) or with example
      history (`python scripts\fake_data.py`, remove later with `--clear`).

## 10 minutes before

- [ ] Laptop on charger, speaker connected, volume up; close every other app.
- [ ] Start `run_demo.bat`. The dashboard opens at http://localhost:8501; press F11 for full screen.
- [ ] Live view shows "Last update" with the current time (no "No new data" warning).
- [ ] One alert happens and you hear it; it appears in the table and snapshots.
- [ ] Phone with Telegram unlocked on the table; hotspot on if needed.
- [ ] Know who explains what: detection, zones, falls, voice alerts, dashboard.

## Backup plan

| Problem | What to do |
| --- | --- |
| Webcam fails or no people to film | Close the window, run `run_demo.bat` (plays `videos\demo.mp4` in a loop) |
| `demo.mp4` will not open | Copy the backup from the USB stick; or `run_demo.bat videos\other.mp4` |
| Everything on the laptop fails | Play `backup_demo.mp4` in VLC and show dashboard screenshots |
| Very slow | `config.py`: `FRAME_SKIP = 3`, `IMGSZ = 320`; close other apps; plug in the charger |
| No sound | Check speaker/volume; switch to laptop speakers; explain the voice alerts with `audio\` files |
| No Telegram | Hotspot on; failed photos are retried every 60 s automatically. Otherwise show an earlier screenshot |
| Dashboard empty or stuck | Close its window and run `streamlit run dashboard.py` again; reload the browser page |
| Dashboard needs data quickly | `python scripts\fake_data.py` (clearly marked FAKE DATA in the images) |
| `main.py` crashed | Run `run_demo.bat` again; note the last lines of the error for later |
