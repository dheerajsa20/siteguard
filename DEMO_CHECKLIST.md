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
- [ ] `.env` with the Telegram token; `python alerts.py` sends a test photo of each alert type to the phone.
- [ ] Phone hotspot ready for Telegram (exhibition Wi-Fi is often bad).

**Laptop**
- [ ] Charger packed. Power mode *Best performance*. Sleep and screen-off set to *Never* while plugged in.
- [ ] Windows Update paused; notifications off (Focus assist / Do not disturb).
- [ ] Full rehearsal: `run_console.bat`, leave it running **30 minutes**, check it is still smooth and the console updates
      (new incidents appear in the feed, the health pill says **Live**).
- [ ] Rehearse **offline**: Wi-Fi off, `run_console.bat` still works (only Telegram stops).
- [ ] Zones drawn on the console's **Zones** screen for the demo video and saved.
- [ ] Browser: Chrome or Edge, zoom 100%; decide dark or light theme for the room's lighting; turn the console's
      chime on (speaker icon) if you want a sound in the browser as well as the voice alerts.
- [ ] Decide the dashboard history: empty (`python -c "import db; print(db.clear_all())"`) or with example
      history (`python scripts\fake_data.py`, remove later with `--clear`).

## 10 minutes before

- [ ] Laptop on charger, speaker connected, volume up; close every other app.
- [ ] Start `run_console.bat`. The console opens at http://localhost:8000; press F11 for full screen.
- [ ] Health pill says **Live** and the live view's clock shows the current time (no "Detector stopped" banner).
- [ ] One alert happens and you hear it; it appears in the table and snapshots.
- [ ] Phone with Telegram unlocked on the table; hotspot on if needed.
- [ ] Know who explains what: detection, zones, falls, voice alerts, dashboard.

## Backup plan

| Problem | What to do |
| --- | --- |
| Webcam fails or no people to film | Stop both windows, run `run_console.bat` (plays `videos\demo.mp4` in a loop) |
| `demo.mp4` will not open | Copy the backup from the USB stick; or `run_console.bat videos\other.mp4` |
| Everything on the laptop fails | Play `backup_demo.mp4` in VLC and show dashboard screenshots |
| Very slow | `config.py`: `FRAME_SKIP = 3`, `IMGSZ = 320`; close other apps; plug in the charger |
| No sound | Check speaker/volume; switch to laptop speakers; explain the voice alerts with `audio\` files |
| No Telegram | Hotspot on; failed photos are retried every 60 s automatically. Otherwise show an earlier screenshot |
| Console empty or stuck | Reload the page (F5); if that fails, Ctrl+C in its window and `python -m console` again |
| Console will not start | Use the fallback: `run_demo.bat` (Streamlit dashboard) |
| Console needs data quickly | `python scripts\fake_data.py` (marked "Sample" in the console and SAMPLE DATA in the images); remove with `--clear` |
| `main.py` crashed | The console shows "Detector stopped". Close that window and run `run_console.bat` again; note the last lines of the error for later |
