# -*- coding: utf-8 -*-
"""Turn seed lists into KB entities with verbatim-verified facts.

Input : runtime/_kb_seeds.json  (bulk lists)  and runtime/_kb_add/*.json (agents)
Output: runtime/_kb_add/entities_<city>.json  (not merged into the KB)

A fact is only kept when its evidence_quote is a literal substring of the
fetched page text. Any seed without usable text still yields an entity at
tier C backed by its list row, but never with an invented fact.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "runtime/_kb_page_cache"
KB = ROOT / "data_zhejiang_kb"
ADD = ROOT / "runtime/_kb_add"
PROXY = "http://127.0.0.1:7890"
UA = "zhejiang-kb/2.0 (research; local)"
DAY = "2026-12-05"

ABBR = {"杭州": "hz", "宁波": "nb", "温州": "wz", "嘉兴": "jx", "湖州": "hu",
        "绍兴": "sx", "金华": "jh", "衢州": "qz", "舟山": "zs", "台州": "tz", "丽水": "ls"}
LIC_W = "维基百科文本为 CC BY-SA 4.0；仅摘短事实并署名来源，商业使用需评估相同方式共享义务"
REU_W = "fact-only-cc-by-sa-attribution"
CUE = re.compile(r"(年|建于|始建于|位于|列入|列为|面积|海拔|被誉为|是中国|全国重点|省级|国家级|世界遗产|发源|得名)")
VAGUE = re.compile(r"(至今已有|据传|具体起源时间无明确记载|相传|据说)")
_opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))


def cache_path(url: str) -> Path:
    return CACHE / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".txt")


def api(params: dict) -> dict:
    url = "https://zh.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)
    p = cache_path(url)
    if p.exists() and p.stat().st_size > 0:
        return json.loads(p.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    data = None
    for attempt in range(6):
        try:
            data = _opener.open(req, timeout=120).read().decode("utf-8")
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            wait = 30 * (attempt + 1)
            print(f"    429, wait {wait}s", flush=True)
            time.sleep(wait)
        except Exception as exc:  # SSL/代理抖动
            print(f"    net err {type(exc).__name__}, retry", flush=True)
            time.sleep(10 * (attempt + 1))
    if data is None:
        raise RuntimeError("429 persisted: " + url[:120])
    CACHE.mkdir(parents=True, exist_ok=True)
    p.write_text(data, encoding="utf-8")
    return json.loads(data)


def extracts(titles: list[str]) -> dict[str, str]:
    """Batch plain-text extracts, 50 titles per request."""
    out = {}
    for i in range(0, len(titles), 20):
        chunk = titles[i:i + 20]
        d = api({"action": "query", "prop": "extracts", "explaintext": "1",
                 "redirects": "1", "titles": "|".join(chunk),
                 "format": "json", "formatversion": "2"})
        q = d.get("query", {})
        norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
        redir = {r["from"]: r["to"] for r in q.get("redirects", [])}
        for page in q.get("pages", []):
            t = page.get("title", "")
            ex = page.get("extract")
            if not ex:
                continue
            out[t] = ex
        for src in chunk:
            t = redir.get(norm.get(src, src), norm.get(src, src))
            if t in out:
                out.setdefault(src, out[t])
        print(f"  extracts {i + len(chunk)}/{len(titles)}", flush=True)
        time.sleep(20)
    return out


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    parts = re.split(r"(?<=[。！？])", text)
    return [p.strip() for p in parts if p.strip()]


def pick_facts(name: str, text: str, limit: int = 3) -> list[str]:
    core = name.replace("景区", "").replace("风景区", "")
    picked, seen = [], set()
    for s in sentences(text):
        if len(s) < 12 or len(s) > 160:
            continue
        if core not in s and name not in s:
            continue
        if not CUE.search(s):
            continue
        if VAGUE.search(s):
            continue
        key = s[:24]
        if key in seen:
            continue
        seen.add(key)
        picked.append(s)
        if len(picked) >= limit:
            break
    return picked


def fact_type(s: str) -> str:
    if re.search(r"列入|列为|公布|名录|重点文物|非遗|遗产", s):
        return "designation"
    if re.search(r"位于|地处|面积|海拔|全长|流域", s):
        return "geography"
    if re.search(r"始建于|建于|年|朝代|宋|元|明|清", s):
        return "history"
    return "reference"


def slug(name: str) -> str:
    return hashlib.md5(name.encode("utf-8")).hexdigest()[:6]


def build_entity(seed: dict, text: str | None) -> dict | None:
    city = seed.get("city") or ""
    if city not in ABBR:
        return None
    name = (seed.get("name") or "").strip()
    if not name:
        return None
    etype = seed.get("type") or "scenic"
    eid = f"{ABBR[city]}-{etype[:3]}-{slug(name)}"
    facts, records = [], []
    if text:
        for i, s in enumerate(pick_facts(name, text)):
            if s not in re.sub(r"\s+", " ", text):
                continue  # 逐字校验
            facts.append(s)
            records.append({
                "text": s, "fact_index": i,
                "source_url": seed["source_url"], "source_title": seed.get("source_title", ""),
                "source_publisher": "维基百科", "source_id": "zhwiki-" + name,
                "evidence_quote": s, "fact_type": fact_type(s),
                "retrieved_at": DAY, "checked_at": DAY, "valid_until": None,
                "license_status": LIC_W, "reuse_status": REU_W,
            })
    if not facts and seed.get("row_quote"):
        q = seed["row_quote"].strip()
        facts = [q[:160]]
        records = [{
            "text": q[:160], "fact_index": 0,
            "source_url": seed["source_url"], "source_title": seed.get("source_title", ""),
            "source_publisher": "维基百科", "source_id": "zhwiki-list",
            "evidence_quote": q, "fact_type": "designation",
            "retrieved_at": DAY, "checked_at": DAY, "valid_until": None,
            "license_status": LIC_W, "reuse_status": REU_W,
            "notes": "来源为名录列表页，非独立条目；仅保留名录层面的归属/批次事实",
        }]
    if not facts:
        return None
    return {
        "id": eid, "type": etype, "name": name,
        "aliases": [], "level": seed.get("level") or "",
        "location": city + "市",
        "facts": facts,
        "cultural_significance": facts[0][:80],
        "keywords_en": [], "imagery": [], "best_season": "",
        "micro_drama_hook": "", "scenario_tags": [],
        "coverage_tier": "B" if len(facts) >= 2 else "C",
        "fact_records": records,
    }


def load_seeds() -> list[dict]:
    seeds = []
    # 维基列表页解析出的 _kb_seeds.json 噪声大（会混进县名、栏目名），
    # 只在官方附件与子代理种子都缺席时兜底。
    p = ROOT / "runtime/_kb_seeds.json"
    if p.exists() and not any(ADD.glob("*.json")):
        seeds += json.loads(p.read_text(encoding="utf-8"))
    for f in sorted(ADD.glob("*.json")):
        if f.name.startswith("entities_"):
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, list):
            seeds += data
    return seeds


def existing_names() -> dict[str, set]:
    out = defaultdict(set)
    for f in KB.glob("*.json"):
        if f.name.startswith("_"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d.get("entities", []):
            out[d["city"]].add(e["name"])
            for a in e.get("aliases") or []:
                out[d["city"]].add(a)
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ADD.mkdir(parents=True, exist_ok=True)
    seeds, seen, todo = load_seeds(), set(), []
    have = existing_names()
    for s in seeds:
        city, name = s.get("city") or "", (s.get("name") or "").strip()
        if not city or not name or city not in ABBR:
            continue
        if name in have.get(city, set()):
            continue
        k = (city, name)
        if k in seen:
            continue
        seen.add(k)
        todo.append(s)
    print("seeds", len(seeds), "new", len(todo))
    cache = {}
    tpath = ROOT / "runtime/_kb_texts.json"
    if tpath.exists():
        cache = json.loads(tpath.read_text(encoding="utf-8"))
    names = sorted({s["name"] for s in todo})
    texts = {n: cache[n] for n in names if cache.get(n)}
    missing = [n for n in names if n not in cache]
    print(f"text cache hit {len(texts)}/{len(names)} missing {len(missing)}")
    if missing and len(missing) < 120:
        texts.update(extracts(missing))
    by_city = defaultdict(list)
    for s in todo:
        ent = build_entity(s, texts.get(s["name"]))
        if ent:
            by_city[s["city"]].append(ent)
    total = 0
    for city, ents in by_city.items():
        out = ADD / f"entities_{ABBR[city]}.json"
        out.write_text(json.dumps(ents, ensure_ascii=False, indent=1), encoding="utf-8")
        c = Counter(e["type"] for e in ents)
        tiers = Counter(e["coverage_tier"] for e in ents)
        total += len(ents)
        print(f"{city}: {len(ents)} {dict(c)} tier={dict(tiers)} -> {out.name}")
    print("total entities", total)


if __name__ == "__main__":
    main()
