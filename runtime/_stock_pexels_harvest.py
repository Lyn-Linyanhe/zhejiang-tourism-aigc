# -*- coding: utf-8 -*-
"""Harvest a Pexels photo pool for Zhejiang queries (license-clear, location-flagged).

Writes to runtime/image_db/_stock_pexels/ so it does not touch the audited
image_db index. Every record keeps the query, alt text and whether the alt
actually names the city/landmark — location remains the reviewer's call.
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, r"D:\some-project\zhejiang-tourism-aigc")
from backend.app.config import settings  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = Path(r"D:\some-project\zhejiang-tourism-aigc")
OUT = ROOT / "runtime/image_db/_stock_pexels"
FILES = OUT / "files"
INDEX = OUT / "index.json"
KEY = settings.pexels_api_key
BASE = (settings.pexels_base_url or "https://api.pexels.com/v1").rstrip("/")
UA = "zj-stock-harvest/1.0 (research; local)"

QUERIES = [
    ("杭州", "Hangzhou West Lake"), ("杭州", "Leifeng Pagoda Hangzhou"),
    ("杭州", "Lingyin Temple Hangzhou"), ("杭州", "Longjing tea plantation"),
    ("杭州", "Qiantang River Hangzhou"), ("杭州", "Xixi Wetland Hangzhou"),
    ("杭州", "Hefang Street Hangzhou"),
    ("宁波", "Ningbo Tianyi Pavilion"), ("宁波", "Ningbo old bund"),
    ("宁波", "Dongqian Lake Ningbo"),
    ("温州", "Yandang Mountain"), ("温州", "Wenzhou Jiangxin Island"),
    ("嘉兴", "Wuzhen water town"), ("嘉兴", "Xitang water town"),
    ("嘉兴", "Nanhu Jiaxing"),
    ("湖州", "Nanxun ancient town"), ("湖州", "Moganshan"),
    ("绍兴", "Shaoxing Lu Xun former residence"), ("绍兴", "Shaoxing canal"),
    ("绍兴", "East Lake Shaoxing"),
    ("金华", "Hengdian film studio"), ("金华", "Jinhua Shuanglong cave"),
    ("衢州", "Quzhou ancient city"), ("衢州", "Jianglang Mountain"),
    ("舟山", "Putuoshan"), ("舟山", "Zhoushan fishing port"),
    ("台州", "Tiantai Mountain"), ("台州", "Shenxianju Taizhou"),
    ("丽水", "Lishui terraced fields"), ("丽水", "Songyang ancient village"),
    ("浙江", "Chinese water town"), ("浙江", "misty lake China boats"),
    ("浙江", "Chinese pagoda"), ("浙江", "tea ceremony China"),
    ("浙江", "bamboo forest China"), ("浙江", "Chinese ancient bridge"),
]


def api(query):
    url = BASE + "/search?" + urllib.parse.urlencode(
        {"query": query, "per_page": 15, "orientation": "landscape"})
    req = urllib.request.Request(url, headers={"Authorization": KEY, "User-Agent": UA})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:  # noqa: BLE001
            time.sleep(3 * (i + 1))
    return {}


def anchors(city, query):
    words = {city, query.lower()}
    for city_en, city_zh in [("hangzhou", "杭州"), ("ningbo", "宁波"), ("wenzhou", "温州"),
                             ("jiaxing", "嘉兴"), ("huzhou", "湖州"), ("shaoxing", "绍兴"),
                             ("jinhua", "金华"), ("quzhou", "衢州"), ("zhoushan", "舟山"),
                             ("taizhou", "台州"), ("lishui", "丽水")]:
        if city_zh == city:
            words.add(city_en)
    stop = {"lake", "mountain", "temple", "town", "river", "tea", "chinese",
            "ancient", "water", "west", "mount", "city", "forest", "field",
            "fields", "village", "cave", "island", "port", "studio", "film",
            "old", "bund", "pavilion", "terraced"}
    for w in re.split(r"[^A-Za-z]+", query):
        if len(w) >= 4 and w.lower() not in stop:
            words.add(w.lower())
    return {w for w in words if w}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    FILES.mkdir(parents=True, exist_ok=True)
    idx = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    seen = {r["pexels_id"] for r in idx}
    added = skipped = 0
    for city, query in QUERIES:
        data = api(query)
        words = anchors(city, query)
        got = 0
        for photo in data.get("photos") or []:
            if got >= 4:
                break
            pid = photo.get("id")
            if pid in seen:
                continue
            w, h = photo.get("width") or 0, photo.get("height") or 0
            if w < 1600 or h < 900:
                continue
            src = (photo.get("src") or {}).get("large2x") or (photo.get("src") or {}).get("original")
            if not src:
                continue
            alt = str(photo.get("alt") or "")
            blob = (alt + " " + str(photo.get("url") or "")).lower()
            hit = any(word in blob for word in words)
            slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:40]
            target = FILES / city / f"{pid}_{slug}.jpg"
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                req = urllib.request.Request(src, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60) as r:
                    target.write_bytes(r.read())
                with Image.open(target) as im:
                    real_w, real_h = im.size
            except Exception:  # noqa: BLE001
                skipped += 1
                continue
            idx.append({
                "pexels_id": pid, "query": query, "city": city,
                "title": alt[:160], "file": str(target.relative_to(ROOT)).replace("\\", "/"),
                "width": real_w, "height": real_h,
                "orientation": "landscape" if real_w >= real_h else "portrait",
                "artist": photo.get("photographer") or "",
                "artist_url": photo.get("photographer_url") or "",
                "page_url": photo.get("url") or "",
                "source": "pexels", "license": "Pexels License",
                "license_url": "https://www.pexels.com/license/",
                "location_evidence": "alt-names-place" if hit else "alt-generic",
                "retrieved_at": "2026-12-06",
            })
            seen.add(pid)
            added += 1
            got += 1
        print(f"{city:4s} {query:32s} +{got}", flush=True)
        INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(0.4)
    print("added", added, "skipped", skipped, "total", len(idx))


if __name__ == "__main__":
    main()
