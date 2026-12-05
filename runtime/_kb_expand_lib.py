"""Shared helpers for the 7-city KB expansion scripts.

Every record's evidence_quote is checked verbatim (whitespace-stripped,
ellipsis-split) against the locally cached source page BEFORE the KB file is
written — a quote that does not appear on the page aborts the write.

Run a city script:  python -I runtime/_wenzhou_expand.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8")

ROOT = pathlib.Path(__file__).resolve().parents[1]
CACHE = ROOT / "runtime/_kb_page_cache"
KB_DIR = ROOT / "data_zhejiang_kb"

W = "https://zh.wikipedia.org/wiki/"
LIC_W = "维基百科文本为 CC BY-SA 4.0；仅摘短事实并署名来源，商业使用需评估相同方式共享义务"
REU_W = "fact-only-cc-by-sa-attribution"
LIC_I = "中国非物质文化遗产网未发现开放数据再分发许可；仅摘短事实并保留链接，许可待核"
REU_I = "fact-only-pending-license-review"

DAY = "2026-11-22"
ELLIPSIS = re.compile(r"…+|\.{3,}")


def wurl(title: str) -> str:
    return W + urllib.parse.quote(title.replace(" ", "_"))


def iurl(pid: int) -> str:
    return f"https://www.ihchina.cn/project_details/{pid}.html"


def _page(url: str) -> str:
    path = CACHE / (hashlib_key(url) + ".txt")
    if not path.exists() or path.stat().st_size == 0:
        raise RuntimeError(f"页面未预抓：{url}")
    return path.read_text(encoding="utf-8")


def hashlib_key(url: str) -> str:
    import hashlib
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def wrec(text, title, quote, ftype, index=0, notes=None):
    return {
        "text": text, "fact_index": index, "source_url": wurl(title),
        "source_title": f"维基百科：{title}", "source_publisher": "维基百科",
        "source_id": "zhwiki-" + title,
        "evidence_quote": quote, "fact_type": ftype,
        "retrieved_at": DAY, "checked_at": DAY,
        "valid_until": None, "license_status": LIC_W, "reuse_status": REU_W,
        **({"notes": notes} if notes else {}),
    }


def irec(text, pid, cname, quote, ftype, index=0, notes=None):
    return {
        "text": text, "fact_index": index, "source_url": iurl(pid),
        "source_title": f"中国非物质文化遗产网·{cname}", "source_publisher": "中国非物质文化遗产网",
        "source_id": f"ihchina-{pid}",
        "evidence_quote": quote, "fact_type": ftype,
        "retrieved_at": DAY, "checked_at": DAY,
        "valid_until": None, "license_status": LIC_I, "reuse_status": REU_I,
        **({"notes": notes} if notes else {}),
    }


def ent(eid, etype, name, aliases, level, location, facts, records,
        sig, kw, imagery, season, hook, tags):
    assert len(facts) == len(records), f"{eid}: facts={len(facts)} records={len(records)}"
    for i, r in enumerate(records):
        assert r["fact_index"] == i, f"{eid}: record#{i} fact_index={r['fact_index']}"
    return {
        "id": eid, "type": etype, "name": name, "aliases": aliases,
        "level": level, "location": location, "facts": facts,
        "fact_records": records, "cultural_significance": sig,
        "keywords_en": kw, "imagery": imagery, "best_season": season,
        "micro_drama_hook": hook, "scenario_tags": tags,
    }


def check_quotes(ents) -> list[str]:
    problems: list[str] = []
    for e in ents:
        for i, r in enumerate(e["fact_records"]):
            page = _page(r["source_url"])
            quote = re.sub(r"\s+", "", str(r["evidence_quote"]))
            for seg in [s for s in ELLIPSIS.split(quote) if s.strip()]:
                if seg not in page:
                    problems.append(f"{e['id']} record#{i} 引文未命中：{seg[:60]}")
    return problems


def write_city(fname: str, ents: list[dict]) -> int:
    problems = check_quotes(ents)
    if problems:
        print("FAILED — 引文自检未通过，文件未写入：")
        for p in problems:
            print(" -", p)
        return 1
    path = KB_DIR / fname
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        have = {e["id"] for e in data["entities"]}
        data["entities"].extend(e for e in ents if e["id"] not in have)
    else:
        data = {"city": ents[0]["location"].split("、")[0].split("省")[0], "entities": ents}
    # city 字段按文件名约定显式写入，避免从 location 推断出错
    CN = {"wenzhou": "温州", "jiaxing": "嘉兴", "jinhua": "金华", "quzhou": "衢州",
          "zhoushan": "舟山", "taizhou": "台州", "lishui": "丽水"}
    data["city"] = CN[fname.removesuffix(".json")]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "file": fname, "entities": len(data["entities"]),
        "facts": sum(len(e["facts"]) for e in data["entities"]),
        "records": sum(len(e["fact_records"]) for e in data["entities"]),
    }, ensure_ascii=False))
    return 0
