SiteGuard voice alert clips
===========================

The .wav files made by  python scripts/make_placeholder_audio.py  are
PLACEHOLDERS (beeps). Before the exhibition the team MUST replace them with real
recordings by native speakers. Keep exactly these file names:

  siren.wav          short siren played before every alert (the placeholder is fine)

  helmet_kn.wav      Kannada  - missing helmet
  vest_kn.wav        Kannada  - missing safety vest
  zone_kn.wav        Kannada  - danger zone
  fall_kn.wav        Kannada  - worker fell

  helmet_hi.wav      Hindi    - missing helmet
  vest_hi.wav        Hindi    - missing safety vest
  zone_hi.wav        Hindi    - danger zone
  fall_hi.wav        Hindi    - worker fell

Later languages (add the code to LANGS in config.py after recording them):
  helmet_ta.wav  vest_ta.wav  zone_ta.wav  fall_ta.wav     Tamil
  helmet_or.wav  vest_or.wav  zone_or.wav  fall_or.wav     Odia

Phrases to record (say the MEANING naturally in each language, the way a site
supervisor would say it; short and clear, at most 3 seconds):

  helmet : "Worker, put on your helmet now."
  vest   : "Worker, put on your safety vest now."
  zone   : "Danger! You are in a restricted area. Step back now."
  fall   : "Emergency! A worker has fallen. Supervisor, help immediately."

Recorded on a PHONE? (.m4a, .mp3, .opus from WhatsApp, ...)
  1. Copy the recordings to one folder on the laptop (USB cable, Google Drive,
     or WhatsApp/Telegram "send to yourself" as a document).
  2. Rename each to its clip name, keeping the extension: helmet_kn.m4a, vest_hi.mp3, ...
  3. python scripts\import_voice_clips.py C:\path\to\that\folder
     (converts to WAV here, cuts the silence, makes them equally loud)

Recording tips
  - Record on a phone in a quiet room, 20-30 cm from the mouth, loud and clear.
  - Cut the silence at the start and end (Audacity is free).
  - Export as WAV, mono, 16-bit, 22050 or 44100 Hz.
  - Each clip at most 3 seconds: while an alert plays, new alerts are skipped.
  - Make all clips about equally loud (Audacity: Effect > Normalize).

Test a clip:  python alerts.py   (plays the siren and the clips for one alert)

Order of playback for one alarm: siren, then the clip(s) in each language of
LANGS in config.py, in that order (now: Kannada, then Hindi), all of it
ALARM_REPEAT times (default 3). If several problems happen together, one alarm
names all of them: siren, helmet_kn, vest_kn, helmet_hi, vest_hi.
