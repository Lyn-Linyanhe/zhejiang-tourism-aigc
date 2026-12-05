# -*- coding: utf-8 -*-
"""Fill keywords_en from English Wikipedia sitelinks.

english_query() feeds the stock-footage search; without keywords it returns ""
and the retrieval falls back to a Chinese query, which is exactly the bug the
field was added to fix. This batch-resolves zh→en sitelinks and writes
[english title, "<english title> <city>"] per entity.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
PROXY = "http://127.0.0.1:7890"
UA = "zhejiang-kb-kw/1.0 (research; local)"
_op = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))

CITY_EN = {"杭州": "Hangzhou", "宁波": "Ningbo", "温州": "Wenzhou", "嘉兴": "Jiaxing",
           "湖州": "Huzhou", "绍兴": "Shaoxing", "金华": "Jinhua", "衢州": "Quzhou",
           "舟山": "Zhoushan", "台州": "Taizhou", "丽水": "Lishui"}


def api(titles: list[str]) -> dict:
    url = "https://zh.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "titles": "|".join(titles), "prop": "langlinks",
        "lllang": "en", "lllimit": "max", "redirects": "1",
        "format": "json", "formatversion": "2"})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for i in range(4):
        try:
            return json.loads(_op.open(req, timeout=60).read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            time.sleep(8 * (i + 1))
    return {}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ents, holder, city_of = {}, {}, {}
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            ents[e["id"]] = e
            holder[e["id"]] = f
            city_of[e["id"]] = d["city"]
    texts = {}
    tp = ROOT / "runtime/_kb_texts.json"
    if tp.exists():
        texts = {k: v for k, v in json.loads(tp.read_text(encoding="utf-8")).items() if v}
    def wanted(e):
        if e.get("keywords_en"):
            return False
        n = e["name"]
        return n in texts or re.sub(r"(景区|风景区|旅游区|度假区|旅游景区)$", "", n) in texts
    todo = [e for e in ents.values() if wanted(e)]
    variants: dict[str, str] = {}
    for e in todo:
        for v in [e["name"], re.sub(r"(景区|风景区|旅游区|度假区|旅游景区)$", "", e["name"])]:
            if v:
                variants.setdefault(v, e["id"])
    print("entities", len(ents), "need keywords", len(todo), "titles", len(variants))
    got = {}
    titles = list(variants)
    for i in range(0, len(titles), 40):
        chunk = titles[i:i + 40]
        d = api(chunk)
        q = d.get("query") or {}
        norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
        redir = {r["from"]: r["to"] for r in q.get("redirects", [])}
        by_title = {p["title"]: p for p in q.get("pages", [])}
        for src in chunk:
            t = redir.get(norm.get(src, src), norm.get(src, src))
            page = by_title.get(t)
            if not page:
                continue
            links = page.get("langlinks") or []
            if links:
                en = links[0].get("title", "").strip()
                eid = variants.get(src)
                if en and eid and eid not in got:
                    got[eid] = en
        print(f"  {i + len(chunk)}/{len(titles)} resolved {len(got)}", flush=True)
        time.sleep(3)
    filled = Counter()
    for eid, en in got.items():
        e = ents[eid]
        city = CITY_EN.get(city_of.get(eid, ""), "")
        words = [en]
        if city and city.lower() not in en.lower():
            words.append(f"{en} {city}")
        e["keywords_en"] = words[:3]
        filled[e.get("type")] += 1
    for f in set(holder.values()):
        d = json.loads(f.read_text(encoding="utf-8"))
        d["entities"] = [ents[e["id"]] for e in d["entities"]]
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print("filled", sum(filled.values()), dict(filled))


if __name__ == "__main__":
    main()
