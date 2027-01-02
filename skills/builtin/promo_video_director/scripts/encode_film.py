#!/usr/bin/env python3
"""通用成片合成器：渲染帧 + 原创 BGM → H.264/AAC MP4（EBU R128 响度归一）。

示例：
  # 有配乐
  python scripts/encode_film.py --frames-dir /tmp/promo_frames/frames \\
    --fps 30 --audio /tmp/promo_bgm.wav --out out.mp4 --duration 60

  # 纯画面（无音频）
  python scripts/encode_film.py --frames-dir /tmp/promo_frames/frames \\
    --fps 30 --out out.mp4 --no-audio
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description="Encode rendered JPEG frames (+ optional BGM) to MP4")
    ap.add_argument("--frames-dir", default="/tmp/promo_frames/frames")
    ap.add_argument("--pattern", default="f_%05d.jpg", help="ffmpeg image2 pattern inside --frames-dir")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--audio", default=None, help="optional BGM WAV/MP3 path")
    ap.add_argument("--no-audio", action="store_true", help="explicitly encode silent video")
    ap.add_argument("--out", default="out.mp4")
    ap.add_argument("--duration", type=float, default=0.0, help="expected duration seconds (only used for frame-count check)")
    ap.add_argument("--expect-frames", type=int, default=0, help="expected frame count (default: derive from --duration*fps)")
    ap.add_argument("--crf", type=int, default=17)
    ap.add_argument("--preset", default="slow")
    ap.add_argument("--loudness", type=float, default=-14.0, help="target integrated LUFS")
    ap.add_argument("--true-peak", type=float, default=-1.2)
    ap.add_argument("--lra", type=float, default=9.0)
    ap.add_argument("--audio-bitrate", default="192k")
    ap.add_argument("--allow-missing", action="store_true", help="skip contiguous frame-number check")
    args = ap.parse_args()

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("错误：未找到 ffmpeg，请先安装并在 PATH 中可用。", file=sys.stderr)
        return 2

    frames_dir = Path(args.frames_dir).expanduser().resolve()
    if not frames_dir.is_dir():
        print(f"错误：帧目录不存在：{frames_dir}", file=sys.stderr)
        return 2

    # 找到实际文件，检查连续帧号（按 printf 风格的 %05d 匹配，不直接 glob）
    m = re.search(r"%0?(\d*)d", args.pattern)
    files: list[str] = []
    start_number = 0
    if m:
        width = int(m.group(1) or 5)
        prefix, suffix = args.pattern.split(m.group(0), 1)
        rx = re.compile(r"^" + re.escape(prefix) + r"(\d{" + str(width) + r",})" + re.escape(suffix) + r"$")
        numbers: list[int] = []
        for pth in sorted(frames_dir.iterdir()):
            if not pth.is_file():
                continue
            hit = rx.match(pth.name)
            if hit:
                files.append(str(pth))
                numbers.append(int(hit.group(1)))
        if not files:
            print(f"错误：未找到帧文件：{frames_dir / args.pattern}", file=sys.stderr)
            return 2
        start_number = min(numbers)
        end_number = max(numbers)
        expected = end_number - start_number + 1
        if not args.allow_missing and len(numbers) != expected:
            missing = sorted(set(range(start_number, end_number + 1)) - set(numbers))
            print(
                f"错误：帧号不连续，共 {len(numbers)} 张，区间 {start_number}..{end_number} 缺 {len(missing)} 帧"
                f"（例如 {missing[:10]}）。请重渲染缺失区间，或加 --allow-missing。",
                file=sys.stderr,
            )
            return 2
    else:
        files = sorted(glob.glob(str(frames_dir / args.pattern)))
        if not files:
            print(f"错误：未找到帧文件：{frames_dir / args.pattern}", file=sys.stderr)
            return 2

    expect_frames = args.expect_frames or (int(round(args.duration * args.fps)) if args.duration > 0 else 0)
    if expect_frames and len(files) != expect_frames:
        print(f"错误：帧数 {len(files)} 与期望 {expect_frames} 不符（duration×fps）。", file=sys.stderr)
        return 2

    audio_path = None
    if not args.no_audio and args.audio:
        audio_path = Path(args.audio).expanduser().resolve()
        if not audio_path.exists():
            print(f"错误：音频文件不存在：{audio_path}", file=sys.stderr)
            return 2

    out_path = Path(args.out).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    input_pattern = str(frames_dir / args.pattern)
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "warning", "-framerate", str(args.fps)]
    if m:
        cmd += ["-start_number", str(start_number)]
    cmd += ["-i", input_pattern]

    if audio_path:
        cmd += ["-i", str(audio_path)]
        audio_filter = (
            f"[1:a]loudnorm=I={args.loudness:g}:TP={args.true_peak:g}:LRA={args.lra:g},"
            "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a]"
        )
        cmd += [
            "-filter_complex", audio_filter,
            "-map", "0:v:0", "-map", "[a]",
            "-c:a", "aac", "-b:a", args.audio_bitrate,
            "-shortest",
        ]
    else:
        cmd += ["-c:a", "copy"]

    cmd += [
        "-c:v", "libx264", "-preset", args.preset, "-crf", str(args.crf),
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_path),
    ]
    print(f"frames={len(files)} start={start_number} fps={args.fps} audio={'yes' if audio_path else 'no'}")
    print("ffmpeg " + " ".join(cmd[1:]))
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        print(f"错误：ffmpeg 失败（退出码 {proc.returncode}）。", file=sys.stderr)
        return proc.returncode
    size_mb = out_path.stat().st_size / 1024 / 1024
    print(f"✅ 已输出：{out_path}（{size_mb:.2f} MB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
