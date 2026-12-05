# -*- coding: utf-8 -*-
"""Re-source the depth-derived「名录身份」records instead of dropping them.

_kb_depth.py used the entity's level field as the claim but kept an unrelated
narrative sentence as evidence, so 2165 records were unsupported. The official
pages do state the batch (e.g. ihchina「公布时间：2021(第五批)」), so this pass
replaces the quote with a verbatim segment that actually contains the batch and
drops the record only when the page says nothing about it.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
sys.path.insert(0, str(ROOT / "runtime"))
import _kb_merge as ver  # noqa: E402

BATCH = re.compile(r"第[一二三四五六七八九十0-9]{1,3}批")
LEVEL_WORDS = ("国家级", "省级", "市级", "世界遗产", "名镇", "名村", "传统村落", "非遗")


def tokens_of(text: str) -> list[str]:
    m = BATCH.search(text or "")
    out = [m.group(0)] if m else []
    for word in LEVEL_WORDS:
        if word in (text or ""):
            out.append(word)
    return out


def find_segment(page: str, name: str, toks: list[str]) -> str:
    if not page:
        return ""
    # 先按句切，找同时包含批次与等级词/实体名的句子。
    for seg in re.split(r"[。！？；]", page):
        if len(seg) < 6 or len(seg) > 160:
            continue
        if toks and all(t in seg for t in toks[:1]):
            if name in seg or any(w in seg for w in ("名录", "非遗", "公布")):
                return seg
    # 名录行：整行不按句号断开，取批次词附近的一小段。
    m = BATCH.search(page)
    if m:
        start, end = max(0, m.start() - 30), min(len(page), m.end() + 30)
        seg = page[start:end]
        if name in page[max(0, m.start() - 80):m.end() + 80]:
            return seg
    return ""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    stats = Counter()
    files = [f for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_"))]
    data = {f.name: json.loads(f.read_text(encoding="utf-8")) for f in files}
    urls = {
        r.get("source_url")
        for d in data.values() for e in d["entities"] for r in e.get("fact_records") or []
        if "名录身份取自" in (r.get("notes") or "") and r.get("source_url")
    }
    print("pages to fetch", len(urls), flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(ver.page_text, urls))
    for fname, d in data.items():
        for e in d["entities"]:
            for r in e.get("fact_records") or []:
                if "名录身份取自" not in (r.get("notes") or ""):
                    continue
                stats["loose"] += 1
                url = r.get("source_url") or ""
                lvl = (r.get("text") or "").split("：", 1)[-1].rstrip("。")
                toks = tokens_of(lvl)
                page = ver.page_text(url)
                seg = find_segment(page, e["name"], toks)
                if seg and (toks[0] in seg if toks else True):
                    r["evidence_quote"] = seg
                    r["notes"] = "名录身份与批次取自官方项目页/名录页原文"
                    stats["resourced"] += 1
                else:
                    r["_drop"] = True
                    stats["drop"] += 1
        d["entities"] = [
            {**e, "fact_records": [r for r in (e.get("fact_records") or []) if not r.pop("_drop", False)]}
            for e in d["entities"]
        ]
        d["entities"] = [e for e in d["entities"] if e.get("fact_records")]
        for e in d["entities"]:
            for i, r in enumerate(e["fact_records"]):
                r["fact_index"] = i
            e["facts"] = [r.get("text", "") for r in e["fact_records"]]
        if not dry:
            (KB / fname).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(dict(stats), "dry" if dry else "written")


if __name__ == "__main__":
    main()
