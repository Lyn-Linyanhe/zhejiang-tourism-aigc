"""Parallel range download for Incompetech MP3s.

Apache here throttles each connection to ~5 KB/s and drops long transfers, so
one connection per file crawls. Range requests are supported; split each file
into N chunks, download them concurrently, then concatenate in order.
"""
from __future__ import annotations

import concurrent.futures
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
PARTS = CAND / "_parts"

WANTED = sys.argv[1:] or [
    "Guzheng City", "Cattails", "Ripples", "Shenyang",
    "Eastminster", "Senbazuru", "Finding Movement",
]
WORKERS = 6


def curl(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["curl", "-sL", "--max-time", "300",
                           "--retry", "3", "--retry-delay", "1",
                           "-A", "Mozilla/5.0", *args],
                          capture_output=True)


def content_length(url: str) -> int:
    done = curl(["-I", url])
    for line in done.stdout.decode("latin-1").splitlines():
        if line.lower().startswith("content-length:"):
            return int(line.split(":", 1)[1].strip())
    return 0


def duration(path: Path) -> float:
    if not path.is_file() or path.stat().st_size < 1024:
        return 0.0
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(done.stdout.strip())
    except ValueError:
        return 0.0


def fetch_range(url: str, start: int, end: int, part: Path) -> bool:
    part.parent.mkdir(parents=True, exist_ok=True)
    expected = end - start + 1
    if part.is_file() and part.stat().st_size == expected:
        return True
    part.unlink(missing_ok=True)
    done = curl(["-r", f"{start}-{end}", url, "-o", str(part)])
    ok = part.is_file() and part.stat().st_size == expected
    if not ok:
        print(f"    range {start}-{end}: got {part.stat().st_size if part.is_file() else 0}/{expected}",
              flush=True)
    return ok


def download(title: str, piece: dict) -> None:
    url = ("https://incompetech.com/music/royalty-free/mp3-royaltyfree/"
           + urllib.parse.quote(piece["filename"]))
    size = content_length(url)
    dest = OUT / piece["filename"]
    print(f"[{title}] size={size} current={dest.stat().st_size if dest.exists() else 0}", flush=True)
    if not size:
        print(f"[{title}] no content-length, skip", flush=True)
        return
    if dest.is_file() and dest.stat().st_size == size:
        print(f"[{title}] already complete", flush=True)
        return

    part_dir = PARTS / title.replace(" ", "_")
    chunk = (size + WORKERS - 1) // WORKERS
    ranges = [(i * chunk, min(size - 1, (i + 1) * chunk - 1)) for i in range(WORKERS)]
    for attempt in range(1, 6):
        pending = [(s, e, part_dir / f"{i:02d}.part") for i, (s, e) in enumerate(ranges)
                   if not (part_dir / f"{i:02d}.part").is_file()
                   or (part_dir / f"{i:02d}.part").stat().st_size != e - s + 1]
        if not pending:
            break
        print(f"[{title}] round {attempt}: {len(pending)} parts pending", flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(pool.map(lambda item: fetch_range(url, item[0], item[1], item[2]), pending))
        if all(results):
            break
        time.sleep(1)

    parts = [part_dir / f"{i:02d}.part" for i in range(WORKERS)]
    if not all(p.is_file() and p.stat().st_size == e - s + 1
               for p, (s, e) in zip(parts, ranges)):
        print(f"[{title}] incomplete parts, skip concat", flush=True)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as out:
        for part in parts:
            out.write(part.read_bytes())
    print(f"[{title}] concatenated {dest.stat().st_size} bytes, duration={duration(dest):.1f}s",
          flush=True)


def main() -> int:
    pieces = {p["title"]: p for p in json.loads(PIECES.read_text(encoding="utf-8"))}
    for title in WANTED:
        piece = pieces.get(title)
        if not piece:
            print(f"[{title}] not in catalog", flush=True)
            continue
        download(title, piece)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
