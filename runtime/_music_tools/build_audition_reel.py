"""Build a labeled 12 s-per-track audition reel for every CC BY track.

Output: runtime/_music_candidates_2026-12-05/compare/audition_reel.mp4
Each segment shows title, BPM/instruments/duration and the CC BY credit.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "runtime" / "music" / "catalog.json"
MUSIC = ROOT / "runtime" / "music"
OUT = ROOT / "runtime" / "_music_candidates_2026-12-05" / "compare" / "audition_reel.mp4"
_ARGS = sys.argv[1:]
if "--out" in _ARGS:
    OUT = Path(_ARGS[_ARGS.index("--out") + 1])
_TITLE_FILTER = []
if "--titles" in _ARGS:
    _TITLE_FILTER = [t.strip() for t in _ARGS[_ARGS.index("--titles") + 1].split(",") if t.strip()]
SEG_SECONDS = 12.0
W, H, FPS = 1280, 720, 24
FONT = r"C\:/Windows/Fonts/msyh.ttc"


def run(args: list[str]) -> None:
    done = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
                          text=True, capture_output=True)
    if done.returncode:
        raise RuntimeError(" ".join(args[:12]) + "\n" + (done.stderr or "")[-1500:])


def lufs(path: Path) -> float:
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        text=True, capture_output=True, encoding="utf-8", errors="replace",
    )
    values = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", done.stderr or "")
    return float(values[-1]) if values else -70.0


def mmss(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def drawtext(textfile: Path, size: int, y: str, color: str = "white") -> str:
    # 绝对路径里的 `C:` 会被 filter 解析器当成选项分隔符；必须转义冒号。
    path = textfile.as_posix().replace(":", chr(92) + ":")
    return (
        f"drawtext=textfile='{path}':fontfile='{FONT}':"
        f"fontcolor={color}:fontsize={size}:x=(w-text_w)/2:y={y}"
    )


def main() -> int:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    tracks = [
        t for t in catalog["tracks"]
        if t.get("authorization_basis") in ("cc_by_license", "cc0_license")
    ]
    # 先按曲名排序，方便索引；完整视频对比仍按文件名。
    if _TITLE_FILTER:
        tracks = [t for t in tracks if t.get("title") in _TITLE_FILTER]
    tracks.sort(key=lambda t: t.get("title", ""))
    if not tracks:
        print("no CC BY tracks")
        return 1
    work = Path(tempfile.mkdtemp(prefix="audition-reel-"))
    segments: list[Path] = []
    for index, track in enumerate(tracks, 1):
        source = MUSIC / track["file"]
        duration = float(track.get("duration_sec") or 0)
        if duration < SEG_SECONDS + 1:
            print(f"skip {track['title']}: too short")
            continue
        start = min(30.0, max(5.0, duration * 0.12), duration - SEG_SECONDS - 0.5)
        seg_dir = work / f"{index:02d}"
        seg_dir.mkdir(parents=True, exist_ok=True)
        excerpt = seg_dir / "excerpt.wav"
        run(["-ss", f"{start:.2f}", "-t", f"{SEG_SECONDS:.2f}", "-i", str(source),
             "-af", "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
             "-c:a", "pcm_s16le", str(excerpt)])
        measured = lufs(excerpt)
        if measured <= -55.0:
            print(f"  WARN {track['title']}: excerpt looks silent ({measured:.1f} LUFS); gain=0", flush=True)
            gain = 0.0
        else:
            gain = max(-18.0, min(12.0, -20.0 - measured))
        (seg_dir / "title.txt").write_text(track["title"], encoding="utf-8")
        bpm = track.get("bpm")
        bpm_text = f"{bpm} BPM" if bpm else "BPM 未标注"
        (seg_dir / "sub.txt").write_text(
            f"{bpm_text} · {track.get('instruments') or '—'} · {mmss(duration)}",
            encoding="utf-8",
        )
        if track.get("authorization_basis") == "cc0_license":
            credit = "CC0 1.0 · 无需署名 · Free Music Archive"
        elif "incompetech" in str(track.get("source_url", "")):
            credit = "CC BY 4.0 · 需署名 · Kevin MacLeod (incompetech.com)"
        else:
            credit = "CC BY 4.0 · 需署名 · Free Music Archive"
        (seg_dir / "bottom.txt").write_text(credit, encoding="utf-8")
        (seg_dir / "header.txt").write_text(
            f"《一水间》配乐候选  {index:02d}/{len(tracks):02d}", encoding="utf-8"
        )
        vf = ",".join([
            drawtext(seg_dir / "header.txt", 22, "50", "white@0.65"),
            drawtext(seg_dir / "title.txt", 56, "(h-text_h)/2-70"),
            drawtext(seg_dir / "sub.txt", 26, "(h-text_h)/2+10", "white@0.85"),
            drawtext(seg_dir / "bottom.txt", 18, "h-70", "white@0.55"),
        ])
        segment = seg_dir / "segment.mp4"
        run([
            "-f", "lavfi", "-i", f"color=c=0x14201d:s={W}x{H}:d={SEG_SECONDS}:r={FPS}",
            "-i", str(excerpt),
            "-vf", vf,
            "-af", f"volume={gain:.2f}dB,afade=t=in:st=0:d=0.4,afade=t=out:st={SEG_SECONDS - 1.2:.2f}:d=1.2",
            "-map", "0:v:0", "-map", "1:a:0",
            "-t", f"{SEG_SECONDS:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-shortest", str(segment),
        ])
        segments.append(segment)
        print(f"  {index:02d}/{len(tracks):02d} {track['title']:<28} start={start:.1f}s gain={gain:+.1f}dB", flush=True)

    list_file = work / "list.txt"
    list_file.write_text(
        "".join(f"file '{seg.as_posix()}'\n" for seg in segments), encoding="utf-8"
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    run(["-f", "concat", "-safe", "0", "-i", str(list_file),
         "-c", "copy", "-movflags", "+faststart", str(OUT)])
    print(f"wrote {OUT} ({len(segments)} tracks, {len(segments) * SEG_SECONDS:.0f}s)")
    shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
