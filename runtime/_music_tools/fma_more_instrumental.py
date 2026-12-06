"""Find CC0 / CC BY instrumental tracks on Free Music Archive.

FMA's search page does not expose license or the Instrumental flag, so each
hit's track page has to be probed. Results are filtered to licenses that allow
commercial use and modification, and to pages marked Instrumental: Yes.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
CAND = ROOT / "runtime" / "_music_candidates_2026-12-05"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) zhejiang-tourism-aigc/1.0"
TERMS = ["piano", "ambient", "cinematic", "orchestral", "strings", "guitar",
         "world", "nature", "river", "mountain", "travel", "peaceful"]


def fetch(url: str) -> str:
    done = subprocess.run(["curl", "-sL", "--max-time", "40", "-A", UA, url],
                          capture_output=True)
    return done.stdout.decode("utf-8", "replace")


def probe(url: str) -> dict:
    html = fetch(url)
    m = re.search(r"<title>([^<]*)</title>", html)
    title = m.group(1).replace(" - Free Music Archive", "").strip() if m else ""
    licenses = sorted(set(re.findall(r"https://creativecommons\.org/[a-z0-9/.\-]+", html)))
    names = sorted(set(
        re.sub(r"\s+", " ", n).strip()
        for n in re.findall(r"licensed under[^>]*>(?:<[^>]+>)*([^<]+)", html)
    ))
    inst = re.search(r"Instrumental\s*</span>\s*<span[^>]*>\s*([^<]+)", html)
    instrumental = inst.group(1).strip() if inst else "?"
    dur = re.search(r"\b(\d{1,2}):(\d{2})\b", html)
    duration = f"{dur.group(1)}:{dur.group(2)}" if dur else ""
    mp3 = ""
    for raw in re.findall(r"files\.freemusicarchive\.org[^\"'<> ]+", html):
        path = raw.replace(chr(92) + "/", "/").replace(chr(92), "")
        if path.endswith(".mp3"):
            mp3 = "https://" + path
            break
    return {"url": url, "title": title, "licenses": licenses, "license_names": names,
            "instrumental": instrumental, "duration": duration, "mp3": mp3}


def allowed(row: dict) -> bool:
    blob = " ".join(row["license_names"]).lower()
    if "noncommercial" in blob or "nonderivatives" in blob:
        return False
    return any(("/by/" in lic or "/zero/" in lic or "publicdomain" in lic)
               for lic in row["licenses"])


def main() -> int:
    rows: dict[str, dict] = {}
    for term in TERMS:
        url = ("https://freemusicarchive.org/search?quicksearch=" + term +
               "&pageSize=50&page=1&sort=_score&d=0")
        html = fetch(url)
        links = []
        for link in re.findall(r'href="(https://freemusicarchive\.org/music/[^"]+/[^"/]+/[^"/]+/)"', html):
            if link not in links and "/music/charts" not in link:
                links.append(link)
        print(f"[{term}] hits={len(links)}", flush=True)
        for link in links[:22]:
            if link in rows:
                continue
            row = probe(link)
            row["term"] = term
            rows[link] = row
            if allowed(row) and row["instrumental"].lower() == "yes":
                print(f"  OK {row['title'][:60]:<62} {row['duration']:>6} {row['license_names']}", flush=True)
            time.sleep(0.2)
    out = CAND / "fma_more_instrumental.json"
    out.write_text(json.dumps(list(rows.values()), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    good = [r for r in rows.values() if allowed(r) and r["instrumental"].lower() == "yes"]
    print(f"probed {len(rows)}, usable {len(good)} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
