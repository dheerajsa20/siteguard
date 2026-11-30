"""Make placeholder sounds so voice alerts work before real recordings exist.

Creates in audio/:
  siren.wav                       a short rising/falling siren
  {kind}_{lang}.wav               a beep pattern for every kind and language
                                  (kind = helmet, vest, zone, fall; lang = config.LANGS)

Each kind has its own pattern, so you can tell them apart by ear:
  helmet = 1 long beep, vest = 2 beeps, zone = 3 fast beeps, fall = low falling tone
Each language uses a different pitch.

Existing files are NOT overwritten (so real recordings are safe) unless --force.

Usage:
  python scripts/make_placeholder_audio.py
  python scripts/make_placeholder_audio.py --langs kn hi ta or
"""
import argparse
import os
import sys
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402

RATE = 22050                  # samples per second
KINDS = ("helmet", "vest", "zone", "fall")
PITCH = {"kn": 880, "hi": 660, "ta": 990, "or": 740}    # Hz per language; others get 800


def tone(freq, seconds, volume=0.5):
    """A sine tone with short fade-in/out (no clicks). freq may be an array (a sweep)."""
    n = int(RATE * seconds)
    freq = np.broadcast_to(np.asarray(freq, dtype=np.float64), (n,))
    phase = 2 * np.pi * np.cumsum(freq) / RATE
    wave_ = volume * np.sin(phase)
    fade = min(n // 2, int(0.01 * RATE))
    if fade:
        ramp = np.linspace(0, 1, fade)
        wave_[:fade] *= ramp
        wave_[-fade:] *= ramp[::-1]
    return wave_


def silence(seconds):
    return np.zeros(int(RATE * seconds))


def siren():
    """1.6 s: two up-and-down sweeps between 600 and 1200 Hz."""
    up = np.linspace(600, 1200, int(RATE * 0.4))
    sweep = np.concatenate([up, up[::-1]])
    return np.concatenate([tone(sweep, 0.8, 0.6), tone(sweep, 0.8, 0.6)])


def pattern(kind, lang):
    f = PITCH.get(lang, 800)
    if kind == "helmet":
        parts = [tone(f, 0.6)]
    elif kind == "vest":
        parts = [tone(f, 0.2), silence(0.12), tone(f, 0.2)]
    elif kind == "zone":
        parts = [tone(f, 0.1), silence(0.06), tone(f, 0.1), silence(0.06), tone(f, 0.1)]
    else:  # fall
        parts = [tone(np.linspace(f, f / 2, int(RATE * 0.8)), 0.8)]
    return np.concatenate(parts + [silence(0.25)])


def write_wav(path, samples):
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)               # 16-bit
        w.setframerate(RATE)
        w.writeframes(data.tobytes())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=config.AUDIO_DIR)
    ap.add_argument("--langs", nargs="+", default=config.LANGS)
    ap.add_argument("--force", action="store_true", help="overwrite existing files (careful: real recordings!)")
    a = ap.parse_args(argv)

    os.makedirs(a.out, exist_ok=True)
    files = {"siren": siren()}
    for kind in KINDS:
        for lang in a.langs:
            files[f"{kind}_{lang}"] = pattern(kind, lang)
    made = kept = 0
    for name, samples in files.items():
        path = os.path.join(a.out, name + ".wav")
        if os.path.exists(path) and not a.force:
            kept += 1
            continue
        write_wav(path, samples)
        made += 1
    print(f"Created {made} placeholder clip(s) in {a.out}/, kept {kept} existing file(s).")
    return made


if __name__ == "__main__":
    main()
