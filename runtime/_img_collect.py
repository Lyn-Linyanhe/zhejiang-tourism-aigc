# -*- coding: utf-8 -*-
"""Collect a licensed image database for the Zhejiang tourism KB.

Primary source: Wikimedia Commons (CC0 / PD / CC BY / CC BY-SA), searched per
entity. Images land in runtime/image_db/files/<city>/<slug>/ and every row is
indexed in runtime/image_db/index.json with license and attribution.

Usage:
  python -I runtime/_img_collect.py --limit 20 --per 3
  python -I runtime/_img_collect.py --levels 5A,4A,国家级 --per 3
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
UA = "zhejiang-kb-img/1.0 (research; local)"
_op = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))

OK_LIC = ("cc0", "public domain", "cc by", "cc-by", "pd-", "pdm")
BAD_WORDS = re.compile(r"(map|locator|logo|coat of arms|diagram|icon|svg|flag|seal|chart|plan of|banner|map of)", re.I)
NON_SUBJECT = re.compile(r"(大厦|大楼|酒店|宾馆|银行|车站|机场|医院|学校|学院|办公楼|小区|商场|超市|工厂|派出所|收费站)")


def api(params: dict) -> dict:
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(4):
        try:
            return json.loads(_op.open(req, timeout=60).read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            if i == 3:
                return {}
            time.sleep(3 * (i + 1))
    return {}


def search(name: str, limit: int = 8) -> list[dict]:
    d = api({"action": "query", "generator": "search", "gsrsearch": name + " filetype:bitmap",
             "gsrnamespace": "6", "gsrlimit": str(limit), "prop": "imageinfo",
             "iiprop": "url|size|extmetadata", "iiurlwidth": "2400", "prop": "imageinfo|categories",
             "format": "json", "formatversion": "2"})
    return (d.get("query") or {}).get("pages", []) or []


def license_of(md: dict) -> tuple[str, str]:
    lic = (md.get("LicenseShortName") or {}).get("value", "") or ""
    url = (md.get("LicenseUrl") or {}).get("value", "") or ""
    return lic, url


def artist_of(md: dict) -> str:
    raw = (md.get("Artist") or {}).get("value", "") or ""
    raw = re.sub(r"<[^>]+>", "", raw)
    return re.sub(r"\s+", " ", raw).strip()[:120]


def desc_of(md: dict) -> str:
    raw = (md.get("ImageDescription") or {}).get("value", "") or ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", raw)).strip()[:200]


def slug(name: str) -> str:
    return hashlib.md5(name.encode("utf-8")).hexdigest()[:10]


def download(url: str, dest: Path) -> int:
    if dest.exists() and dest.stat().st_size > 0:
        return dest.stat().st_size
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    data = _op.open(req, timeout=120).read()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return len(data)


def collect_entity(e: dict, per: int = 3) -> list[dict]:
    name = e["name"]
    city = e.get("city", "")
    core = re.sub(r"(景区|风景区|旅游区|度假区|旅游景区)$", "", name)
    rows, seen = [], set()
    terms = [f"{city} {core}", core]
    for a in (e.get("aliases") or [])[:3]:
        if a and a != core:
            terms.append(a)
    for k in (e.get("keywords_en") or [])[:2]:
        if k:
            terms.append(k)
    pages = []
    for term in dict.fromkeys(terms):
        pages += search(term, limit=8)
    for p in pages:
        if p.get("pageid") in seen:
            continue
        seen.add(p.get("pageid"))
        ii = (p.get("imageinfo") or [{}])[0]
        if not ii:
            continue
        md = ii.get("extmetadata") or {}
        lic, licurl = license_of(md)
        if lic.lower().startswith("cc by-nc") or lic.lower().startswith("cc by-nd"):
            continue
        if not any(k in lic.lower() for k in OK_LIC):
            continue
        w, h = int(ii.get("width") or 0), int(ii.get("height") or 0)
        if w < 1200 or h < 700:
            continue
        title = p.get("title", "")
        if BAD_WORDS.search(title) or BAD_WORDS.search(desc_of(md)):
            continue
        probe = [core[:2]] + [a for a in (e.get("aliases") or []) if len(a) >= 3][:2]
        if not any(t.lower() in (title + " " + desc_of(md)).lower() for t in probe):
            continue
        # 短名易撞车（东湖、西湖），必须同时出现城市名
        if NON_SUBJECT.search(title) or NON_SUBJECT.search(desc_of(md)):
            continue
        rows.append({"pageid": p.get("pageid"), "title": title, "w": w, "h": h,
                     "src": ii.get("url") or "", "thumb": ii.get("thumburl") or "",
                     "license": lic, "license_url": licurl,
                     "artist": artist_of(md), "desc": desc_of(md)})
        if len(rows) >= per * 2:
            break
    out = []
    for n, r in enumerate(rows[:per]):
        ext = Path(urllib.parse.urlparse(r["src"]).path).suffix.lower() or ".jpg"
        if ext not in (".jpg", ".jpeg", ".png", ".webp"):
            continue
        dest = FILES / e["city"] / (slug(name) + "-" + str(n)) / ("img" + ext)
        url = r["thumb"] or r["src"]
        try:
            size = download(url, dest)
        except Exception:  # noqa: BLE001
            continue
        if size < 40000:
            continue
        out.append({
            "entity": name, "entity_id": e.get("id", ""), "city": e["city"],
            "type": e.get("type", ""), "level": e.get("level", ""),
            "file": str(dest.relative_to(ROOT)).replace("\\", "/"),
            "width": r["w"], "height": r["h"], "bytes": size,
            "orientation": "landscape" if r["w"] >= r["h"] else "portrait",
            "title": r["title"], "source": "wikimedia-commons",
            "source_url": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(r["title"].replace(" ", "_")),
            "license": r["license"], "license_url": r["license_url"],
            "artist": r["artist"], "description": r["desc"],
            "watermark": False, "usable_as": ["reference", "first_frame"],
            "location_verified": "pending", "retrieved_at": "2026-12-05",
        })
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    per = int(args[args.index("--per") + 1]) if "--per" in args else 3
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 0
    levels = set(args[args.index("--levels") + 1].split(",")) if "--levels" in args else set()
    DB.mkdir(parents=True, exist_ok=True)
    index = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    have = {(r["entity"], r["file"]) for r in index}

    ents = []
    for f in KB.glob("*.json"):
        if f.name.startswith("_"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            e = dict(e)
            e["city"] = d["city"]
            ents.append(e)
    if levels:
        ents = [e for e in ents if (e.get("level") or "") in levels]
    ents.sort(key=lambda e: (e.get("type") != "scenic", e["name"]))
    if limit:
        ents = ents[:limit]
    print(f"entities {len(ents)} target {per}/entity")

    added = 0
    for i, e in enumerate(ents, 1):
        rows = collect_entity(e, per)
        for r in rows:
            if (r["entity"], r["file"]) in have:
                continue
            index.append(r)
            added += 1
        if i % 10 == 0:
            INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"  {i}/{len(ents)} +{added}", flush=True)
        time.sleep(0.5)
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print("total images", len(index), "added", added)


if __name__ == "__main__":
    main()
