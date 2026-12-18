"""Extract frames from a screen recording (GIF or MP4) for step-by-step review.

Usage:
    python extract_frames.py <recording> [--out DIR] [--max N] [--fps N]

- GIF: frames sampled evenly across the animation (Pillow).
- MP4 (and other video files): frames sampled evenly across the duration
  (OpenCV). With --fps N, sample at a fixed N frames per second instead.
- --max N caps the number of extracted frames (default 30).

Prints one line per saved frame. Output dir is created if missing.
"""

import argparse
import sys
from pathlib import Path


def pick_indices(total, max_frames):
    if total <= 0:
        return []
    if total <= max_frames:
        return list(range(total))
    step = total / max_frames
    return [min(total - 1, round(i * step)) for i in range(max_frames)]


def extract_gif(src: Path, out: Path, max_frames: int):
    from PIL import Image

    im = Image.open(src)
    total = getattr(im, "n_frames", 1)
    saved = []
    for i in pick_indices(total, max_frames):
        im.seek(i)
        frame = im.convert("RGB")
        dest = out / f"frame_{i:04d}.png"
        frame.save(dest)
        saved.append(dest)
    return saved


def extract_video(src: Path, out: Path, max_frames: int, fps: float):
    import cv2

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise SystemExit(f"cannot open video: {src}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    if fps and fps > 0:
        step = max(1, round(src_fps / fps))
        idxs = list(range(0, total, step))
        if len(idxs) > max_frames:
            idxs = pick_indices(len(idxs), max_frames)
            idxs = [round(i * step) for i in idxs]
    else:
        idxs = pick_indices(total, max_frames)
    saved = []
    for i in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, frame = cap.read()
        if not ok:
            break
        t = i / src_fps
        dest = out / f"frame_{i:06d}_{t:.1f}s.png"
        cv2.imwrite(str(dest), frame)
        saved.append(dest)
    cap.release()
    return saved


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("recording", help="path to a GIF or video file")
    ap.add_argument("--out", default=None, help="output dir (default: <recording>_frames)")
    ap.add_argument("--max", type=int, default=30, help="max frames to extract (default 30)")
    ap.add_argument("--fps", type=float, default=0, help="fixed sampling rate for video (default: even sampling)")
    args = ap.parse_args()

    src = Path(args.recording)
    if not src.exists():
        raise SystemExit(f"not found: {src}")
    out = Path(args.out) if args.out else src.with_suffix("") .as_posix() + "_frames"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    if src.suffix.lower() == ".gif":
        saved = extract_gif(src, out, args.max)
    else:
        saved = extract_video(src, out, args.max, args.fps)

    for p in saved:
        print(p)
    print(f"-- {len(saved)} frame(s) -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
