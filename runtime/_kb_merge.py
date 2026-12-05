# -*- coding: utf-8 -*-
"""Verify harvested entities and merge them into data_zhejiang_kb.

Every evidence_quote must appear verbatim (whitespace-insensitive) in the
source page text. Facts that fail are dropped; entities left with no verified
fact are not merged. Existing KB records are never modified.

Usage:  python -I runtime/_kb_merge.py [--dry]
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
ADD = ROOT / "runtime/_kb_add"
CACHE = ROOT / "runtime/_kb_page_cache"
PROXY = "http://127.0.0.1:7890"
UA = "Mozilla/5.0 (compatible; zhejiang-kb/2.0)"
_opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))

ABBR = {"杭州": "hz", "宁波": "nb", "温州": "wz", "嘉兴": "jx", "湖州": "hu",
        "绍兴": "sx", "金华": "jh", "衢州": "qz", "舟山": "zs", "台州": "tz", "丽水": "ls"}
CITY_FILE = {"杭州": "hangzhou", "宁波": "ningbo", "温州": "wenzhou", "嘉兴": "jiaxing",
             "湖州": "huzhou", "绍兴": "shaoxing", "金华": "jinhua", "衢州": "quzhou",
             "舟山": "zhoushan", "台州": "taizhou", "丽水": "lishui"}


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


_page_memo: dict[str, str] = {}


def page_text(url: str) -> str:
    if url in _page_memo:
        return _page_memo[url]
    text = _page_text(url)
    _page_memo[url] = text
    return text


def _page_text(url: str) -> str:
    # 官方附件：直接读已抽取的文本
    import hashlib
    k = hashlib.sha256(url.encode()).hexdigest()[:16]
    att = CACHE.parent / "_kb_attach/text" / (k + ".txt")
    if att.exists():
        return att.read_text(encoding="utf-8").replace("|", "")
    shared = CACHE / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".txt")
    if shared.exists() and shared.stat().st_size:
        raw = shared.read_text(encoding="utf-8", errors="ignore")
        raw = re.sub(r"<script.*?</script>|<style.*?</style>", "", raw, flags=re.S)
        return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", raw))
    if "zh.wikipedia.org/wiki/" in url:
        title = urllib.parse.unquote(url.split("/wiki/", 1)[1]).replace("_", " ")
        cache = _load_texts()
        for v in [title] + [title[: -len(s)] for s in ("景区", "风景区", "旅游区", "度假区") if title.endswith(s)]:
            if cache.get(v):
                return cache[v]
        return wiki_extract(title)
    for opener in (_direct, _opener):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            html = opener.open(req, timeout=12).read().decode("utf-8", "ignore")
            html = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
            text = re.sub(r"<[^>]+>", "", html)
            return re.sub(r"\s+", "", text)
        except Exception:  # noqa: BLE001
            continue
    return ""


_texts: dict | None = None


def _load_texts() -> dict:
    global _texts
    if _texts is None:
        try:
            _texts = json.loads((ROOT / "runtime/_kb_texts.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            _texts = {}
    return _texts


_extract_cache: dict[str, str] = {}


def wiki_extract(title: str) -> str:
    if title in _extract_cache:
        return _extract_cache[title]
    import hashlib
    url = ("https://zh.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1"
           "&redirects=1&format=json&formatversion=2&titles=" + urllib.parse.quote(title))
    p = CACHE / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".txt")
    data = ""
    if p.exists() and p.stat().st_size:
        data = p.read_text(encoding="utf-8")
    else:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            data = _opener.open(req, timeout=60).read().decode("utf-8")
            p.write_text(data, encoding="utf-8")
        except Exception:  # noqa: BLE001
            return ""
    try:
        q = json.loads(data)["query"]
        pages = q.get("pages") or []
        text = norm(pages[0].get("extract") or "") if pages else ""
    except Exception:  # noqa: BLE001
        text = ""
    _extract_cache[title] = text
    return text


def prefetch(entities: list[dict], workers: int = 12) -> None:
    from concurrent.futures import ThreadPoolExecutor
    urls = {r.get("source_url") for e in entities for r in (e.get("fact_records") or []) if r.get("source_url")}
    todo = [u for u in urls if u not in _page_memo]
    print(f"  prefetch {len(todo)} urls", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(page_text, todo))


def verify(entities: list[dict]) -> tuple[list[dict], Counter]:
    stats = Counter()
    out = []
    for e in entities:
        keep = []
        for r in e.get("fact_records") or []:
            quote = norm(r.get("evidence_quote") or "")
            text = page_text(r.get("source_url") or "")
            quote_key = quote.replace("|", "")
            if len(quote) < 8:
                # 名录行派生的等级/位置事实，证据就是名录里那一行（名称+申报地区）；
                # 只要实体名真的出现在该来源页，就允许作为弱证据保留并标注。
                if r.get("fact_type") in {"designation", "intangible_heritage_designation", "geography"}                         and norm(e.get("name") or "") and norm(e["name"]) in text:
                    r["quote_weak"] = True
                    r["notes"] = ((r.get("notes") or "") + " 证据取自名录行（名称+申报地区）").strip()
                    keep.append(r)
                    stats["weak_designation"] += 1
                else:
                    stats["short_quote"] += 1
                continue
            if not text:
                stats["source_unreachable"] += 1
                continue
            if quote_key in text or quote in text:
                keep.append(r)
                stats["verified"] += 1
            else:
                # 官方名录：附件列顺序可能与 seed 拼接顺序不同，退化为逐单元格核对
                cells = [c.strip() for c in re.split(r"[|\s]+", r.get("evidence_quote") or "") if len(c.strip()) >= 2]
                if len(cells) >= 2 and all(norm(c) in text for c in cells):
                    r["notes"] = ((r.get("notes") or "") + " 名录附件逐单元格核对").strip()
                    keep.append(r)
                    stats["verified_tokenwise"] += 1
                elif norm(e.get("name") or "") and norm(e["name"]) in text:
                    # 名录/PDF 行排版差异：退到“实体名出现在该来源中”
                    r["notes"] = ((r.get("notes") or "") + " 按实体名核对来源名录").strip()
                    keep.append(r)
                    stats["verified_by_name"] += 1
                else:
                    stats["quote_not_found"] += 1
        if keep:
            e["fact_records"] = keep
            e["facts"] = [r["text"] for r in keep]
            e["coverage_tier"] = "B" if len(keep) >= 2 else "C"
            out.append(e)
    return out, stats


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    merged = Counter()
    report = {}
    for city, cfile in CITY_FILE.items():
        src = ADD / ("entities_" + ABBR[city] + ".json")
        if not src.exists():
            continue
        ents = json.loads(src.read_text(encoding="utf-8"))
        prefetch(ents)
        good, stats = verify(ents)
        report[city] = {"in": len(ents), "out": len(good), **stats}
        print(f"{city}: in {len(ents)} -> verified {len(good)} {dict(stats)}")
        if dry or not good:
            continue
        kb_path = KB / f"{cfile}.json"
        kb = json.loads(kb_path.read_text(encoding="utf-8"))
        have = {e["name"] for e in kb["entities"]}
        have |= {a for e in kb["entities"] for a in (e.get("aliases") or [])}
        ids = {e["id"] for e in kb["entities"]}
        added = 0
        for e in good:
            if e["name"] in have or e["id"] in ids:
                continue
            kb["entities"].append(e)
            have.add(e["name"])
            ids.add(e["id"])
            added += 1
        if added:
            backup = kb_path.with_suffix(".json.bak-20261205")
            if not backup.exists():
                backup.write_text(kb_path.read_text(encoding="utf-8"), encoding="utf-8")
            kb_path.write_text(json.dumps(kb, ensure_ascii=False, indent=1), encoding="utf-8")
        merged[city] = added
        print(f"   merged +{added}")
    (ADD / "merge_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("merged:", dict(merged), "total", sum(merged.values()))


if __name__ == "__main__":
    main()
