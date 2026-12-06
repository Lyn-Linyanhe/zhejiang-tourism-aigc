"""Rebuild the 《一水间》 52 s soundtrack with a different music bed.

Keeps the approved narration / SFX stems and their timings, replaces only the
music, then muxes the new audio onto the existing picture (stream copy).

Usage:
  python -I remix_promo.py <music.mp3> <out.mp4> <h|v> [--start 0] [--credit]
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STEMS = Path(r"C:\Users\lenovo\AppData\Local\Temp\hangzhou-promo-production-20261203\audio_tests")
H_BASE = ROOT / "runtime" / "_promo_preview" / "hangzhou_promo_52s_final_1080p.mp4"
V_BASE = ROOT / "runtime" / "_promo_preview" / "hangzhou_promo_52s_vertical_1080x1920.mp4"
FONT = Path(r"C:\Windows\Fonts\msyh.ttc")

TOTAL = 51.667
MUSIC_TARGET_LUFS = -20.5
FINAL_TARGET_LUFS = -16.8
FINAL_TRUE_PEAK = -1.5

VO = [
    ("vo1_fog_trim.wav", 0.80),
    ("vo2_incense_trim.wav", 16.40),
    ("vo4_trim.wav", 20.90),
    ("vo5_trim.wav", 30.20),
    ("vo6_trim.wav", 39.80),
    ("vo7_trim.wav", 48.88),
]
SFX = [
    ("sfx_bell_norm.wav", 16.30),
    ("sfx_tea_norm.wav", 20.80),
    ("sfx_canal_norm.wav", 30.10),
    ("sfx_tide_norm.wav", 39.70),
]


def run(args: list[str], capture: bool = True) -> subprocess.CompletedProcess:
    done = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
                          text=True, capture_output=capture,
                          encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError("ffmpeg failed: " + " ".join(args[:14]) + "\n" + (done.stderr or "")[-1800:])
    return done


def loudness(path: Path) -> float:
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        text=True, capture_output=True, encoding="utf-8", errors="replace",
    )
    values = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", done.stderr or "")
    return float(values[-1]) if values else -70.0


def prepare_music(music: Path, start: float, workdir: Path) -> tuple[Path, float]:
    """Trim the first 51.667 s of music and return (wav, gain_db)."""
    trimmed = workdir / "music_trim.wav"
    run(["-ss", f"{start:.3f}", "-t", f"{TOTAL:.3f}", "-i", str(music),
         "-af", "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
         "-c:a", "pcm_s16le", str(trimmed)])
    measured = loudness(trimmed)
    if measured <= -55.0:
        raise RuntimeError(f"{music.name}: trimmed music looks silent ({measured:.1f} LUFS)")
    gain = MUSIC_TARGET_LUFS - measured
    print(f"  music: {music.name} start={start:.2f}s trimmed_lufs={measured:.1f} gain={gain:+.1f} dB", flush=True)
    return trimmed, gain


def build_mix(music: Path, start: float, out_wav: Path, workdir: Path) -> None:
    trimmed, gain = prepare_music(music, start, workdir)

    inputs = ["-i", str(trimmed)]
    for name, _ in VO + SFX:
        inputs += ["-i", str(STEMS / name)]

    fc: list[str] = []
    # music bed: gain to target, gentle in/out fades
    fc.append(
        f"[0:a]volume={gain:.2f}dB,"
        f"afade=t=in:st=0:d=1.2,afade=t=out:st={TOTAL - 2.067:.3f}:d=2.0[music]"
    )
    voice_labels = []
    for index, (name, at) in enumerate(VO + SFX, start=1):
        delay = int(round(at * 1000))
        label = f"d{index}"
        fc.append(
            f"[{index}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay={delay}|{delay}[{label}]"
        )
        voice_labels.append(f"[{label}]")
    fc.append(
        "".join(voice_labels)
        + "amix=inputs=" + str(len(voice_labels)) + ":duration=longest:normalize=0,"
          "volume=4.0dB,"
          f"apad=whole_dur={TOTAL:.3f}[dialogue]"
    )
    # A filter output label can only feed one input: split the dialogue bus
    # into (a) the compressor key and (b) the mix input.
    fc.append("[dialogue]asplit=2[dialogue_sc][dialogue_mix]")
    # duck the bed under narration/SFX, then sum without dynamic re-levelling
    fc.append(
        "[music][dialogue_sc]sidechaincompress=threshold=0.018:ratio=5:"
        "attack=25:release=650:makeup=1[bed]"
    )
    fc.append(
        "[bed][dialogue_mix]amix=inputs=2:duration=first:normalize=0,"
        "aresample=48000[premix]"
    )
    run([*inputs, "-filter_complex", ";".join(fc), "-map", "[premix]",
         "-t", f"{TOTAL:.3f}", "-c:a", "pcm_s16le", str(workdir / "premix.wav")])

    # Fixed master gain (not dynamic loudnorm, which audibly re-balances a
    # sparse-VO mix: it lifts the music bed between lines and ducks the VO).
    premix = workdir / "premix.wav"
    measured = loudness(premix)
    if measured <= -45.0:
        raise RuntimeError(f"premix looks silent ({measured:.1f} LUFS)")
    master_gain = FINAL_TARGET_LUFS - measured
    print(f"  premix {measured:.1f} LUFS, master gain {master_gain:+.1f} dB", flush=True)
    run(["-i", str(premix),
         "-af", f"volume={master_gain:.2f}dB,alimiter=limit=0.75:level=false,aresample=48000",
         "-c:a", "pcm_s16le", str(out_wav)])
    print(f"  mix loudness={loudness(out_wav):.1f} LUFS -> {out_wav.name}", flush=True)


def write_credit(text: str, workdir: Path) -> Path:
    path = workdir / "credit.txt"
    path.write_text(text, encoding="utf-8")
    return path


def mux(base: Path, audio: Path, out: Path, vertical: bool, credit: str = "") -> None:
    if not credit:
        run(["-i", str(base), "-i", str(audio),
             "-map", "0:v:0", "-map", "1:a:0",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
             "-t", f"{TOTAL:.3f}", "-movflags", "+faststart", str(out)])
    else:
        textfile = write_credit(credit, out.parent)
        size = 24 if vertical else 20
        y = "h-330" if vertical else "h-58"
        vf = (
            f"drawtext=textfile='{textfile.as_posix()}':fontfile='{FONT.as_posix()}':"
            f"fontcolor=white@0.88:fontsize={size}:line_spacing=6:"
            f"box=1:boxcolor=black@0.45:boxborderw=9:"
            f"x=(w-text_w)/2:y={y}:enable='between(t,49.0,51.6)'"
        )
        run(["-i", str(base), "-i", str(audio),
             "-map", "0:v:0", "-map", "1:a:0",
             "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "18",
             "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1",
             "-color_primaries", "bt709", "-color_trc", "bt709",
             "-colorspace", "bt709", "-color_range", "tv",
             "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
             "-t", f"{TOTAL:.3f}", "-movflags", "+faststart", str(out)])
    print(f"  wrote {out}", flush=True)


def main() -> int:
    music = Path(sys.argv[1])
    out = Path(sys.argv[2])
    orient = sys.argv[3] if len(sys.argv) > 3 else "h"
    start = 0.0
    credit = ""
    if "--start" in sys.argv:
        start = float(sys.argv[sys.argv.index("--start") + 1])
    if "--credit" in sys.argv:
        credit = sys.argv[sys.argv.index("--credit") + 1]
    base = V_BASE if orient == "v" else H_BASE
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="promo-remix-") as tmp:
        workdir = Path(tmp)
        mix = workdir / "mix.wav"
        build_mix(music, start, mix, workdir)
        mux(base, mix, out, orient == "v", credit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
