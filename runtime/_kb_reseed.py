# -*- coding: utf-8 -*-
"""Re-attach designation facts from the harvest seeds that actually state them.

The seeds in runtime/_kb_add carry the list-row quote (e.g.「公布时间：2008(第二批)」)
and the official URL; the KB lost those rows when duplicates were skipped at merge
time. This pass adds one designation record per entity whose level/batch has no
record supporting it, after verifying the row quote against its source page.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
ADD = ROOT / "runtime/_kb_add"
sys.path.insert(0, str(ROOT / "runtime"))
import _kb_merge as ver  # noqa: E402

BATCH = re.compile(r"第[一二三四五六七八九十0-9]{1,3}批")
DAY = "2026-12-05"


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def seed_ok(seed: dict, page: str) -> bool:
    quote = seed.get("row_quote") or ""
    q = norm(quote)
    if len(q) < 8 or not page:
        return False
    if q in page:
        return True
    cells = [c for c in re.split(r"[|\s]+", quote) if len(c.strip()) >= 2]
    return len(cells) >= 2 and all(norm(c) in page for c in cells)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    seeds = defaultdict(list)
    for f in sorted(ADD.glob("*.json")):
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and r.get("name") and r.get("row_quote") and r.get("source_url"):
                seeds[r["name"]].append(r)
    print("seed names", len(seeds), flush=True)
    from concurrent.futures import ThreadPoolExecutor
    urls = {s["source_url"] for rows in seeds.values() for s in rows}
    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(ver.page_text, urls))

    stats = Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            level = (e.get("level") or "").strip()
            if not level:
                continue
            recs = e.get("fact_records") or []
            batch = BATCH.search(level)
            tier = (e.get("level_tier") or "").strip()
            backed = any(
                r.get("fact_type") in {"designation", "intangible_heritage_designation"}
                and (
                    (batch and batch.group(0) in (r.get("evidence_quote") or ""))
                    or (tier and tier in (r.get("evidence_quote") or ""))
                )
                for r in recs
            )
            if backed:
                stats["already"] += 1
                continue
            cand = []
            for seed in seeds.get(e["name"], []):
                rq = seed.get("row_quote") or ""
                if batch and batch.group(0) not in rq:
                    continue
                if tier and tier not in rq and not (batch and batch.group(0) in rq):
                    continue
                if seed_ok(seed, ver.page_text(seed["source_url"])):
                    cand.append(seed)
            if not cand:
                stats["no_seed"] += 1
                continue
            seed = cand[0]
            idx = len(recs)
            recs.append({
                "text": f"{e['name']}的名录身份：{level}。",
                "fact_index": idx,
                "source_url": seed["source_url"],
                "source_title": seed.get("source_title", ""),
                "source_publisher": "官方名录/项目页",
                "source_id": "seed-resourced",
                "evidence_quote": seed["row_quote"],
                "fact_type": "designation",
                "retrieved_at": seed.get("retrieved_at", DAY),
                "checked_at": DAY,
                "valid_until": None,
                "license_status": "政府/官方站点公开信息；事实引用需注明来源",
                "reuse_status": "fact-only-public-source",
                "notes": "名录身份与批次取自官方名录行（重新溯源）",
            })
            e["fact_records"] = recs
            e.setdefault("facts", []).append(recs[-1]["text"])
            stats["added"] += 1
        if not dry:
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(dict(stats), "dry" if dry else "written")


if __name__ == "__main__":
    main()
