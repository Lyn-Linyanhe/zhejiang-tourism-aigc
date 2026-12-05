# -*- coding: utf-8 -*-
"""Collect lead images (Wikipedia pageimages) for KB entities.

The lead image of a Wikipedia article is curated per subject, so precision is
far better than Commons full-text search (which returns airports and hotels).
Licence is read from Commons extmetadata and only CC0/PD/CC-BY(-SA) is kept.

Usage: python -I runtime/_img_lead.py [--limit N]
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
DB = ROOT / "runtime/image_db"
FILES = DB / "files"
INDEX = DB / "index.json"
PROXY = "http://127.0.0.1:7890"
UA = "zhejiang-kb-img/2.0 (research; local)"
_op = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
OK_LIC = ("cc0", "public domain", "cc by", "cc-by", "attribution", "pd-")


def api(base: str, params: dict) -> dict:
    url = base + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(4):
        try:
            return json.loads(_op.open(req, timeout=60).read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            time.sleep(6 * (i + 1))
    return {}


def batch(seq, n=40):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def slug(name: str) -> str:
    return hashlib.md5(name.encode("utf-8")).hexdigest()[:10]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 0
    ents = []
    for f in KB.glob("*.json"):
        if f.name.startswith("_"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            e = dict(e)
            e["city"] = d["city"]
            ents.append(e)
    ents.sort(key=lambda e: (e.get("type") != "scenic", e["name"]))
    if limit:
        ents = ents[:limit]
    def variants(e):
        n = e["name"]
        out = [n, re.sub(r"(景区|风景区|旅游区|度假区|旅游景区|旅游度假区)$", "", n)]
        out += [a for a in (e.get("aliases") or []) if a][:2]
        return list(dict.fromkeys([v for v in out if v]))
    wanted = {}
    for e in ents:
        for v in variants(e):
            wanted.setdefault(v, e["name"])
    names = list(wanted)
    print("entities", len(ents), "titles", len(names))

    # 1) batch pageimages
    img_of = {}
    for chunk in batch(names, 40):
        d = api("https://zh.wikipedia.org/w/api.php", {
            "action": "query", "titles": "|".join(chunk), "prop": "pageimages",
            "piprop": "name", "format": "json", "formatversion": "2", "redirects": "1"})
        q = d.get("query") or {}
        norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
        redir = {r["from"]: r["to"] for r in q.get("redirects", [])}
        by_title = {p["title"]: p.get("pageimage") for p in q.get("pages", [])}
        for src in chunk:
            t = redir.get(norm.get(src, src), norm.get(src, src))
            owner = wanted.get(src)
            if by_title.get(t) and owner and owner not in img_of:
                img_of[owner] = by_title[t]
        time.sleep(2)
    print("entities with lead image", len(img_of))

    # 2) imageinfo on Commons
    files = list(dict.fromkeys(img_of.values()))
    info = {}
    for chunk in batch(files, 40):
        titles = ["File:" + f for f in chunk]
        d = api("https://commons.wikimedia.org/w/api.php", {
            "action": "query", "titles": "|".join(titles), "prop": "imageinfo",
            "iiprop": "url|size|extmetadata", "iiurlwidth": "2600",
            "format": "json", "formatversion": "2"})
        for p in (d.get("query") or {}).get("pages", []):
            ii = (p.get("imageinfo") or [{}])[0]
            if ii:
                info[p["title"].replace("File:", "", 1)] = ii
        time.sleep(3)
    print("resolved imageinfo", len(info))

    index = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    have = {r["entity"] for r in index}
    added = 0
    for e in ents:
        name = e["name"]
        fn = img_of.get(name)
        if not fn or name in have:
            continue
        ii = info.get(fn)
        if not ii:
            continue
        md = ii.get("extmetadata") or {}
        lic = (md.get("LicenseShortName") or {}).get("value", "")
        low = lic.lower()
        if not any(k in low for k in OK_LIC) or "nc" in low or "nd" in low:
            continue
        w, h = int(ii.get("width") or 0), int(ii.get("height") or 0)
        if w < 1200 or h < 700:
            continue
        url = ii.get("thumburl") or ii.get("url") or ""
        ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png"):
            continue
        dest = FILES / e["city"] / (slug(name) + "-lead") / ("img" + ext)
        try:
            if not dest.exists():
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(_op.open(req, timeout=120).read())
            size = dest.stat().st_size
        except Exception:  # noqa: BLE001
            continue
        if size < 40000:
            continue
        artist = re.sub(r"<[^>]+>", "", (md.get("Artist") or {}).get("value", "") or "")
        index.append({
            "entity": name, "entity_id": e.get("id", ""), "city": e["city"],
            "type": e.get("type", ""), "level": e.get("level", ""),
            "file": str(dest.relative_to(ROOT)).replace("\\", "/"),
            "width": w, "height": h, "bytes": size,
            "orientation": "landscape" if w >= h else "portrait",
            "title": "File:" + fn, "source": "wikipedia-lead-image",
            "source_url": "https://commons.wikimedia.org/wiki/File:" + urllib.parse.quote(fn.replace(" ", "_")),
            "license": lic,
            "license_url": (md.get("LicenseUrl") or {}).get("value", "") or "",
            "artist": re.sub(r"\s+", " ", artist).strip()[:120],
            "description": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", (md.get("ImageDescription") or {}).get("value", "") or "")).strip()[:200],
            "watermark": False, "usable_as": ["reference", "first_frame"],
            "location_verified": "lead-image",
            "retrieved_at": "2026-12-05",
        })
        have.add(name)
        added += 1
        if added % 20 == 0:
            INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"  +{added}", flush=True)
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print("added", added, "total", len(index))


if __name__ == "__main__":
    main()
