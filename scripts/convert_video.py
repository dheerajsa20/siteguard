"""Convert a video SiteGuard cannot open (iPhone HEVC/H.265, .mov, ...) into a normal H.264 MP4.

Usage:
  python scripts/convert_video.py videos/video4.mp4          -> videos/video4_h264.mp4
  python scripts/convert_video.py videos/clip.mov --out videos/clip.mp4

The result is at most 1280 pixels wide (720p): 4K frames only make detection slower.
Sound is dropped (SiteGuard does not use it). Needs ffmpeg: pip install imageio-ffmpeg
"""
import argparse
import os
import shutil
import subprocess
import sys


def find_ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return shutil.which("ffmpeg")


def out_name(src):
    root, _ = os.path.splitext(src)
    return root + "_h264.mp4"


def convert(ffmpeg, src, dst, max_width=1280):
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-stats", "-i", src, "-an",
           "-vf", f"scale='min({max_width},iw)':-2", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", dst]
    return subprocess.run(cmd).returncode == 0 and os.path.exists(dst)


def main(argv=None):
    p = argparse.ArgumentParser(description="Convert a video to H.264 MP4 that SiteGuard can open.")
    p.add_argument("video", help="the video to convert")
    p.add_argument("--out", help="output file (default: NAME_h264.mp4 next to it)")
    p.add_argument("--max-width", type=int, default=1280, help="shrink wider videos to this width (default 1280)")
    a = p.parse_args(argv)
    if not os.path.isfile(a.video):
        print(f"Not found: {a.video}")
        return 1
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("ffmpeg not found. Install it with:  pip install imageio-ffmpeg   then run this again.")
        return 1
    dst = a.out or out_name(a.video)
    print(f"Converting {a.video} -> {dst} ...")
    if not convert(ffmpeg, a.video, dst, a.max_width):
        print("Conversion failed (see the message above). Is the file a complete, playable video?")
        return 1
    try:
        import cv2
        cap = cv2.VideoCapture(dst)
        ok = cap.isOpened() and cap.read()[0]
        cap.release()
    except Exception:  # noqa: BLE001
        ok = True                       # no OpenCV here: trust ffmpeg
    if not ok:
        print(f"Converted, but OpenCV still cannot read {dst}.")
        return 1
    print(f"Done. Play it with:  python main.py --source \"{dst}\" --loop --no-display")
    return 0


if __name__ == "__main__":
    sys.exit(main())
