"""Resume-download Incompetech tracks until the full duration arrives.

The host closes long transfers early; resuming with `curl -C -` in a loop is
what actually completes them. Expected length comes from pieces.json.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CAND = ROOT / "runtime" / "_music_candidates_2026-12-05"
PIECES = CAND / "incompetech_pieces.json"
OUT = CAND / "tracks"

WANTED = [
    "Nu Flute", "Cattails", "Guzheng City", "Ripples", "Shenyang",
    "Eastminster", "Senbazuru", "Finding Movement",
]


def duration(path: Path) -> float:
    if not path.is_file() or path.stat().st_size < 1024:
        return 0.0
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(done.stdout.strip())
    except ValueError:
        return 0.0


def parse_length(text: str) -> float:
    parts = [int(p) for p in text.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def main() -> int:
    pieces = {p["title"]: p for p in json.loads(PIECES.read_text(encoding="utf-8"))}
    OUT.mkdir(parents=True, exist_ok=True)
    for title in WANTED:
        piece = pieces.get(title)
        if not piece:
            print(f"[{title}] not in catalog", flush=True)
            continue
        expected = parse_length(piece["length"])
        dest = OUT / piece["filename"]
        url = ("https://incompetech.com/music/royalty-free/mp3-royaltyfree/"
               + urllib.parse.quote(piece["filename"]))
        for attempt in range(1, 16):
            have = duration(dest)
            if have >= expected - 1.0:
                break
            print(f"[{title}] attempt {attempt}: {have:.1f}/{expected:.0f}s "
                  f"({dest.stat().st_size if dest.exists() else 0} bytes)", flush=True)
            cmd = ["curl", "-sL", "--max-time", "100", "--retry", "2",
                   "--retry-delay", "1", "-A", "Mozilla/5.0"]
            if dest.is_file() and dest.stat().st_size > 0:
                cmd += ["-C", "-"]
            cmd += [url, "-o", str(dest)]
            subprocess.run(cmd, check=False)
            time.sleep(0.5)
        print(f"[{title}] final {duration(dest):.1f}/{expected:.0f}s "
              f"({dest.stat().st_size if dest.exists() else 0} bytes)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
