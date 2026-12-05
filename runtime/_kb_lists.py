# -*- coding: utf-8 -*-
"""Harvest bulk candidate entities for the Zhejiang KB from Wikipedia list pages.

Discovery only: emits runtime/_kb_seeds.json with (name, city, type, level,
source_url, row_quote). Enrichment/verification happens in _kb_harvest.py.

zh.wikipedia.org is only reachable through the local proxy 127.0.0.1:7890 on
this machine; pages are cached under runtime/_kb_page_cache.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "runtime/_kb_page_cache"
OUT = ROOT / "runtime/_kb_seeds.json"
PROXY = "http://127.0.0.1:7890"
UA = "zhejiang-kb/2.0 (research; local)"

CITIES = ["杭州", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "衢州", "舟山", "台州", "丽水"]

LISTS = [
    ("国家5A级旅游景区", "scenic", "5A"),
    ("国家4A级旅游景区", "scenic", "4A"),
    ("国家级非物质文化遗产代表性项目名录", "intangible", "国家级"),
    ("中国历史文化名镇", "scenic", "中国历史文化名镇"),
    ("中国历史文化名村", "scenic", "中国历史文化名村"),
]

_opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})
)

LINK = re.compile(r"\[\[([^\]|#]+)(?:\|([^\]]+))?\]\]")
REF = re.compile(r"<ref[^>]*>.*?</ref>|<ref[^>]*/>", re.S)
TAG = re.compile(r"<[^>]+>")
SECTION_HEAD = re.compile(r"\n==+[^=\n]*浙江省[^=\n]*==+[^=\n]*\n")
ANY_HEAD = re.compile(r"\n==+[^=\n]+==+[^\n]*\n")


def cache_path(url: str) -> Path:
    return CACHE / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".txt")


def api(params: dict) -> dict:
    url = "https://zh.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)
    p = cache_path(url)
    if p.exists() and p.stat().st_size > 0:
        return json.loads(p.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    data = _opener.open(req, timeout=90).read().decode("utf-8")
    CACHE.mkdir(parents=True, exist_ok=True)
    p.write_text(data, encoding="utf-8")
    return json.loads(data)


def wikitext(title: str) -> str:
    d = api({"action": "parse", "page": title, "prop": "wikitext",
             "format": "json", "formatversion": "2"})
    return d["parse"]["wikitext"]


def plain(cell: str) -> str:
    cell = REF.sub("", cell)
    cell = LINK.sub(lambda m: m.group(2) or m.group(1), cell)
    cell = TAG.sub("", cell)
    cell = re.sub(r'rowspan="?\d+"?\s*\|', "", cell)
    return re.sub(r"\s+", " ", cell).strip(" |-{}")


def first_link_all(line: str):
    for m in LINK.finditer(REF.sub("", line)):
        yield (m.group(2) or m.group(1)).strip()


def city_of(text: str) -> str:
    for c in CITIES:
        if c in text:
            return c
    return ""


def zhejiang_section(wt: str) -> str:
    m = SECTION_HEAD.search(wt)
    if not m:
        return wt
    rest = wt[m.end():]
    nxt = ANY_HEAD.search(rest)
    return rest[:nxt.start()] if nxt else rest


def parse_rows(wt: str):
    for block in re.split(r"\n\|-", wt):
        cells, depth, cur = [], 0, ""
        for ch in block:
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth = max(0, depth - 1)
            if ch == "\n" and depth == 0:
                if cur.strip():
                    cells.append(cur)
                cur = ""
                continue
            cur += ch
        if cur.strip():
            cells.append(cur)
        if cells and any("[[" in c for c in cells):
            yield pieces(cells)


def pieces(cells: list[str]) -> list[str]:
    out = []
    for c in cells:
        c = c.lstrip("|").strip()
        out.extend(x.strip() for x in re.split(r"\|\||\n\|", c) if x.strip())
    return out


def harvest_a_level(title: str, level: str) -> list[dict]:
    wt = wikitext(title)
    has_section = bool(SECTION_HEAD.search(wt))
    wt = zhejiang_section(wt)
    seeds, last_city, province = [], "", ""
    for cells in parse_rows(wt):
        if not cells:
            continue
        joined = " | ".join(plain(c) for c in cells)
        if not has_section:
            # 单表按省分组：任何省级链接出现就切换当前省
            m = re.search(r"\[\[([^\]|]{2,8}?(?:省|自治区|北京市|上海市|天津市|重庆市))\]\]", " | ".join(cells))
            if m:
                province = m.group(1)
                last_city = ""
            if "浙江" not in province:
                continue
        name = plain(cells[0])
        city = city_of(joined)
        if city:
            last_city = city
        elif last_city:
            city = last_city
        else:
            continue
        if not name or len(name) < 2 or name in CITIES or "浙江省" in name or name.startswith("|"):
            continue
        seeds.append({
            "name": name, "city": city, "type": "scenic", "level": level,
            "source_url": "https://zh.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
            "source_title": "维基百科：" + title,
            "row_quote": joined[:300],
        })
    return seeds


def harvest_intangible(title: str) -> list[dict]:
    wt = wikitext(title)
    seeds = []
    for cells in parse_rows(wt):
        if len(cells) < 4:
            continue
        joined = " | ".join(plain(c) for c in cells)
        if "浙江" not in joined:
            continue
        name = plain(cells[2])
        if not name or len(name) < 2:
            continue
        seeds.append({
            "name": name, "city": city_of(plain(cells[3])), "type": "intangible",
            "level": "国家级",
            "source_url": "https://zh.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
            "source_title": "维基百科：" + title,
            "row_quote": joined[:300],
        })
    return seeds


def harvest_town(title: str, level: str) -> list[dict]:
    wt = zhejiang_section(wikitext(title))
    seeds, cur_city = [], ""
    for line in wt.split("\n"):
        line = line.strip()
        if not line.startswith("*"):
            continue
        names = list(first_link_all(line))
        if not names:
            continue
        for n in names:
            c = city_of(n)
            if c:
                cur_city = c
        if not cur_city:
            continue
        seeds.append({
            "name": names[-1], "city": cur_city, "type": "scenic", "level": level,
            "source_url": "https://zh.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
            "source_title": "维基百科：" + title,
            "row_quote": plain(line)[:300],
        })
    return seeds


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    all_seeds = []
    for title, kind, level in LISTS:
        try:
            if kind == "intangible":
                seeds = harvest_intangible(title)
            elif "名" in title:
                seeds = harvest_town(title, level)
            else:
                seeds = harvest_a_level(title, level)
            all_seeds.extend(seeds)
            print(f"{title}: {len(seeds)}")
        except Exception as exc:  # noqa: BLE001
            print(f"{title}: ERR {type(exc).__name__}: {exc}")

    seen, uniq = set(), []
    for s in all_seeds:
        if not s["city"]:
            continue
        k = (s["name"], s["city"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(s)

    OUT.write_text(json.dumps(uniq, ensure_ascii=False, indent=1), encoding="utf-8")
    from collections import Counter
    print("unique seeds:", len(uniq))
    print("by city:", dict(Counter(s["city"] for s in uniq)))
    print("by type:", dict(Counter(s["type"] for s in uniq)))
    print("->", OUT)


if __name__ == "__main__":
    main()
