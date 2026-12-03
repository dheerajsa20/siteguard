import os
import subprocess
import wave

import pytest

from scripts import import_voice_clips as iv

FFMPEG = iv.find_ffmpeg()


def test_match_accepts_phone_style_names():
    assert iv.match("Helmet_KN.m4a") == "helmet_kn"
    assert iv.match("zone-hi.mp3") == "zone_hi"
    assert iv.match("fall hi.opus") == "fall_hi"
    assert iv.match("siren.wav") == "siren"
    assert iv.match("Recording 12.m4a") is None
    assert iv.match("helmet_xx.m4a") is None


@pytest.mark.skipif(not FFMPEG, reason="no ffmpeg (pip install imageio-ffmpeg)")
def test_quiet_phone_recording_is_trimmed_and_converted(tmp_path):
    src_dir, out = tmp_path / "phone", tmp_path / "audio"
    src_dir.mkdir()
    # 1 s silence, 2 s quiet tone, 1.5 s silence, stereo 44.1 kHz AAC: like a phone recording
    subprocess.run([FFMPEG, "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:d=2:r=44100",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=1.5",
                    "-filter_complex", "[1]volume=0.05,aformat=channel_layouts=stereo[s];[0][s][2]concat=n=3:v=0:a=1",
                    str(src_dir / "Helmet_KN.m4a")], check=True)
    (src_dir / "notes.txt").write_text("not audio")
    assert iv.main([str(src_dir), "--out", str(out)]) == 0
    assert sorted(os.listdir(out)) == ["helmet_kn.wav"]
    with wave.open(str(out / "helmet_kn.wav")) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 22050)
        assert 1.8 < w.getnframes() / w.getframerate() < 2.6     # the silence was cut off


def test_missing_folder(tmp_path):
    assert iv.main([str(tmp_path / "nope")]) == 1


@pytest.mark.skipif(not FFMPEG, reason="no ffmpeg (pip install imageio-ffmpeg)")
def test_mp4_from_phone_video_and_silent_video(tmp_path, capsys):
    src_dir, out = tmp_path / "phone", tmp_path / "audio"
    src_dir.mkdir()
    subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:r=15:d=2",
                    "-f", "lavfi", "-i", "sine=f=440:d=2", "-c:v", "libx264", "-c:a", "aac", "-shortest",
                    str(src_dir / "vest_hi.mp4")], check=True)
    subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:r=15:d=2",
                    "-c:v", "libx264", str(src_dir / "zone_kn.mp4")], check=True)
    assert iv.main([str(src_dir), "--out", str(out)]) == 0
    assert sorted(os.listdir(out)) == ["vest_hi.wav"]
    assert "zone_kn.mp4: FAILED - this file has no sound in it" in capsys.readouterr().out
