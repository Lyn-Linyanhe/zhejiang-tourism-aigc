# -*- coding: utf-8 -*-
"""Harvest a Pixabay photo pool for the same Zhejiang queries as the Pexels pass.

The API key is read from the PIXABAY_KEY environment variable and never stored
in this file or in the output index. Records keep tags/page URL so location can
be reviewed later; nothing is claimed as a verified view.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(r"D:\some-project\zhejiang-tourism-aigc")
OUT = ROOT / "runtime/image_db/_stock_pixabay"
FILES = OUT / "files"
INDEX = OUT / "index.json"
KEY = os.environ.get("PIXABAY_KEY", "").strip()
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

CITY_EN = {"杭州": "hangzhou", "宁波": "ningbo", "温州": "wenzhou", "嘉兴": "jiaxing",
           "湖州": "huzhou", "绍兴": "shaoxing", "金华": "jinhua", "衢州": "quzhou",
           "舟山": "zhoushan", "台州": "taizhou", "丽水": "lishui"}
STOP = {"lake", "mountain", "temple", "town", "river", "tea", "chinese", "ancient",
        "water", "west", "mount", "city", "forest", "field", "fields", "village",
        "cave", "island", "port", "studio", "film", "old", "bund", "pavilion", "terraced"}


def api(query):
    url = "https://pixabay.com/api/?" + urllib.parse.urlencode({
        "key": KEY, "q": query, "image_type": "photo", "orientation": "horizontal",
        "per_page": 20, "safesearch": "true", "order": "popular"})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:  # noqa: BLE001
            time.sleep(3 * (i + 1))
    return {}


def words_of(city, query):
    words = {city, query.lower(), CITY_EN.get(city, "")}
    for w in re.split(r"[^A-Za-z]+", query):
        if len(w) >= 4 and w.lower() not in STOP:
            words.add(w.lower())
    return {w for w in words if w}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if not KEY:
        raise SystemExit("PIXABAY_KEY missing")
    OUT.mkdir(parents=True, exist_ok=True)
    FILES.mkdir(parents=True, exist_ok=True)
    idx = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    seen = {r["pixabay_id"] for r in idx}
    added = skipped = 0
    for city, query in QUERIES:
        data = api(query)
        words = words_of(city, query)
        got = 0
        for hit in data.get("hits") or []:
            if got >= 4:
                break
            pid = hit.get("id")
            if pid in seen:
                continue
            w, h = hit.get("imageWidth") or 0, hit.get("imageHeight") or 0
            if w < 1600 or h < 900:
                continue
            src = hit.get("fullHDURL") or hit.get("largeImageURL") or hit.get("imageURL")
            if not src:
                continue
            tags = str(hit.get("tags") or "")
            blob = (tags + " " + str(hit.get("pageURL") or "")).lower()
            hit_ev = any(word in blob for word in words)
            slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:40]
            target = FILES / city / f"{pid}_{slug}.jpg"
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                req = urllib.request.Request(src, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60) as r:
                    target.write_bytes(r.read())
                with Image.open(target) as im:
                    rw, rh = im.size
            except Exception:  # noqa: BLE001
                skipped += 1
                continue
            idx.append({
                "pixabay_id": pid, "query": query, "city": city,
                "title": tags[:160], "tags": tags,
                "file": str(target.relative_to(ROOT)).replace("\\", "/"),
                "width": rw, "height": rh,
                "orientation": "landscape" if rw >= rh else "portrait",
                "artist": hit.get("user") or "",
                "page_url": hit.get("pageURL") or "",
                "source": "pixabay", "license": "Pixabay Content License",
                "license_url": "https://pixabay.com/service/license-summary/",
                "location_evidence": "tags-name-place" if hit_ev else "tags-generic",
                "views": hit.get("views", 0), "downloads": hit.get("downloads", 0),
                "retrieved_at": "2026-12-06",
            })
            seen.add(pid)
            added += 1
            got += 1
        print(f"{city:4s} {query:32s} +{got}", flush=True)
        INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(1.0)
    print("added", added, "skipped", skipped, "total", len(idx))


if __name__ == "__main__":
    main()
