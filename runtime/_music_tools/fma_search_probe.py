"""Search Free Music Archive and probe each hit for license/duration/MP3.

Usage: python -I fma_search_probe.py <out.json> <term> [<term> ...]
Only tracks whose license page names CC0 / public domain are reported as
CC0 candidates; everything else is kept with its license so we can reject it.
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

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) zhejiang-tourism-aigc/1.0"
SKIP_HOSTS = ("freemusicarchive.org/music/charts",)


def fetch(url: str) -> str:
    done = subprocess.run(["curl", "-sL", "--max-time", "40", "-A", UA, url], capture_output=True)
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
    if not names:
        if "CC0 1.0" in html:
            names = ["CC0 1.0 Universal License"]
    duration = ""
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", html)
    if m:
        duration = f"{int(m.group(1))}:{m.group(2)}"
    mp3 = ""
    for raw in re.findall(r"files\.freemusicarchive\.org[^\"'<> ]+", html):
        path = raw.replace(chr(92) + "/", "/").replace(chr(92), "")
        if path.endswith(".mp3"):
            mp3 = "https://" + path
            break
    return {"url": url, "title": title, "licenses": licenses,
            "license_names": names, "duration": duration, "mp3": mp3}


def main() -> int:
    out = Path(sys.argv[1])
    terms = sys.argv[2:]
    rows: dict[str, dict] = {}
    for term in terms:
        url = ("https://freemusicarchive.org/search?quicksearch="
               + term + "&pageSize=50&page=1&sort=_score&d=0")
        html = fetch(url)
        links = []
        for link in re.findall(r'href="(https://freemusicarchive\.org/music/[^"]+/[^"/]+/[^"/]+/)"', html):
            if link not in links and not any(h in link for h in SKIP_HOSTS):
                links.append(link)
        print(f"[{term}] search hits: {len(links)}", flush=True)
        for link in links[:18]:
            if link in rows:
                continue
            row = probe(link)
            row["term"] = term
            rows[link] = row
            flag = "CC0" if any("cc0" in n.lower() or "public domain" in n.lower() for n in row["license_names"]) else "   "
            print(f"  {flag} {row['title'][:66]:<68} {row['duration']:>6} {row['license_names']}", flush=True)
            time.sleep(0.3)
    out.write_text(json.dumps(list(rows.values()), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    cc0 = [r for r in rows.values() if any("cc0" in n.lower() or "public domain" in n.lower() for n in r["license_names"])]
    print(f"\nprobed {len(rows)} tracks, CC0/public-domain: {len(cc0)} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
