"""Turn voice recordings from a phone into SiteGuard's alert clips.

1. Copy the recordings from the phone into one folder on the laptop.
2. Rename each one to the clip it is, keeping its own extension, e.g.
     helmet_kn.m4a  vest_kn.m4a  zone_kn.m4a  fall_kn.m4a
     helmet_hi.m4a  vest_hi.m4a  zone_hi.m4a  fall_hi.m4a
   (any format the phone makes works: .mp4 .m4a .mp3 .aac .ogg .opus .amr .3gp .wav ...;
    a video .mp4 works too: only its sound is used)
3. Run:  python scripts\\import_voice_clips.py C:\\path\\to\\that\\folder

Each file is converted to audio/<name>.wav: mono, 16-bit, 22050 Hz, silence at the
start and end cut off, and made equally loud. The beep placeholders are replaced.
Then test with:  python alerts.py

Needs ffmpeg: comes with  pip install imageio-ffmpeg  (or an ffmpeg on the PATH).
"""
import argparse
import os
import shutil
import subprocess
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

KINDS = ("helmet", "vest", "zone", "fall")
MAX_SEC = 3.5          # longer clips work, but new alerts are skipped while one plays
# after raising the loudest part to -1 dB: cut quiet parts (below -35 dB) at the start, then
# (reversed) at the end, then make every clip equally loud
FILTER = ("volume={gain:.1f}dB,"
          "silenceremove=start_periods=1:start_threshold=-35dB:start_silence=0.05,areverse,"
          "silenceremove=start_periods=1:start_threshold=-35dB:start_silence=0.1,areverse,"
          "loudnorm=I=-14:TP=-1.5:LRA=11")


def clip_names():
    """Every clip name SiteGuard can use: siren and kind_lang for each known language."""
    return ["siren"] + [f"{k}_{lang}" for k in KINDS for lang in config.LANG_NAMES]


def find_ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001  not installed, or no binary for this computer
        return shutil.which("ffmpeg")


def match(filename):
    """'Helmet_KN.m4a' -> 'helmet_kn'; None if the name is not a clip name."""
    stem = os.path.splitext(filename)[0].strip().lower().replace(" ", "_").replace("-", "_")
    return stem if stem in clip_names() else None


def peak_db(ffmpeg, src):
    """Loudest point of a recording in dB (0 = maximum), so quiet recordings can be raised."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", src, "-vn", "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    if "Audio:" not in r.stderr and "Invalid data" not in r.stderr:
        raise RuntimeError("this file has no sound in it")
    for line in r.stderr.splitlines():
        if "max_volume:" in line:
            return float(line.split("max_volume:")[1].split()[0])
    raise RuntimeError((r.stderr or "could not read the file").strip().splitlines()[-1])


def convert(ffmpeg, src, dst):
    """Convert one recording. Returns the clip length in seconds."""
    peak = peak_db(ffmpeg, src)
    if peak < -60:
        raise RuntimeError("the recording is silent")
    tmp = dst + ".tmp.wav"
    r = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-vn",
                        "-af", FILTER.format(gain=min(40.0, -1.0 - peak)), "-ac", "1", "-ar", "22050", "-sample_fmt", "s16", tmp],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp):
        if os.path.exists(tmp):
            os.remove(tmp)
        raise RuntimeError((r.stderr or "ffmpeg failed").strip().splitlines()[-1])
    with wave.open(tmp) as w:
        seconds = w.getnframes() / w.getframerate()
    if seconds < 0.2:
        os.remove(tmp)
        raise RuntimeError("almost nothing left after cutting silence: is the recording empty or very quiet?")
    os.replace(tmp, dst)
    return seconds


def main(argv=None):
    p = argparse.ArgumentParser(description="Convert phone voice recordings into audio/*.wav alert clips.")
    p.add_argument("folder", help="folder with the renamed recordings (helmet_kn.m4a, ...)")
    p.add_argument("--out", default=config.AUDIO_DIR, help="where the .wav clips go (default: audio)")
    a = p.parse_args(argv)

    if not os.path.isdir(a.folder):
        print(f"Folder not found: {a.folder}")
        return 1
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("ffmpeg not found. Install it with:  pip install imageio-ffmpeg   then run this again.")
        return 1

    os.makedirs(a.out, exist_ok=True)
    done, skipped = set(), []
    for name in sorted(os.listdir(a.folder)):
        src = os.path.join(a.folder, name)
        if not os.path.isfile(src):
            continue
        clip = match(name)
        if clip is None:
            skipped.append(name)
            continue
        if clip in done:
            print(f"  {name}: skipped, {clip} was already made from another file")
            continue
        try:
            seconds = convert(ffmpeg, src, os.path.join(a.out, clip + ".wav"))
        except Exception as e:  # noqa: BLE001
            print(f"  {name}: FAILED - {e}")
            continue
        done.add(clip)
        note = f"  (long: while it plays, new alarms are skipped; 3 s is best)" if seconds > MAX_SEC else ""
        print(f"  {name} -> {a.out}/{clip}.wav  {seconds:.1f} s{note}")

    if skipped:
        print("Not used (name is not a clip name, e.g. helmet_kn.m4a):", ", ".join(skipped))
    needed = [f"{k}_{lang}" for k in KINDS for lang in config.LANGS]
    missing = [c for c in needed if c not in done and not os.path.exists(os.path.join(a.out, c + ".wav"))]
    still_beeps = [c for c in needed if c not in done and c not in missing]
    print(f"\nConverted {len(done)} clip(s).")
    if still_beeps:
        print("Not replaced (still the old/placeholder sound):", ", ".join(still_beeps))
    if missing:
        print("Missing:", ", ".join(missing))
    print("Test them with:  python alerts.py")
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
