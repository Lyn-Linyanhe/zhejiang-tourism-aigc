"""Probe FMA album pages: license, duration, direct mp3 URL.

Reads nothing but HTTP responses fetched via curl; writes JSON next to the
candidate directory passed on the command line.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) zhejiang-tourism-aigc/1.0"


def fetch(url: str) -> str:
    done = subprocess.run(
        ["curl", "-sL", "--max-time", "40", "-A", UA, url],
        capture_output=True,
    )
    return done.stdout.decode("utf-8", "replace")


def probe_track(url: str) -> dict:
    html = fetch(url)
    title = re.search(r"<title>([^<]*)</title>", html)
    title = title.group(1).replace(" - Free Music Archive", "").strip() if title else ""
    licenses = sorted(set(re.findall(r"https://creativecommons\.org/[a-z0-9/.\-]+", html)))
    license_names = sorted(set(
        re.sub(r"\s+", " ", name).strip()
        for name in re.findall(r"licensed under[^>]*>(?:<[^>]+>)*([^<]+)", html)
    ))
    if not license_names:
        for name in ("CC0 1.0 Universal License", "Attribution", "NonCommercial"):
            if name.lower() in html.lower():
                license_names.append(name)
    duration = ""
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", html)
    if m:
        duration = f"{int(m.group(1))}:{m.group(2)}"
    candidates = set()
    # FMA embeds JSON-escaped URLs ("https:\/\/files..."); take the host part
    # and normalise the escaped slashes instead of fighting the escaping level.
    for raw in re.findall(r"files\.freemusicarchive\.org[^\"'<> ]+", html):
        path = raw.replace(chr(92) + "/", "/").replace(chr(92), "")
        if path.endswith(".mp3"):
            candidates.add("https://" + path)
    return {
        "url": url,
        "title": title,
        "licenses": licenses,
        "license_names": license_names,
        "duration": duration,
        "mp3": sorted(candidates)[0] if candidates else "",
    }


def main() -> int:
    album_url = sys.argv[1]
    out_path = Path(sys.argv[2])
    html = fetch(album_url)
    album_title = re.search(r"<title>([^<]*)</title>", html)
    album_title = album_title.group(1).replace(" - Free Music Archive", "").strip() if album_title else album_url
    tracks = sorted(set(re.findall(
        r'href="(https://freemusicarchive\.org/music/[^"]+/[^"/]+/[^"/]+/)"', html
    )))
    print(f"album: {album_title} | tracks: {len(tracks)}", flush=True)
    rows = []
    for url in tracks:
        row = probe_track(url)
        row["album"] = album_title
        rows.append(row)
        print(f"  {row['title'][:70]:<72} {row['duration']:>6}  {row['license_names']}  mp3={'yes' if row['mp3'] else 'NO'}", flush=True)
        time.sleep(0.35)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
