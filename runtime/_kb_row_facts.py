# -*- coding: utf-8 -*-
"""Derive a second, verified fact from the single list-row a C entity owns.

A row like「杭州市建德市三都镇乌祥村」in an official 传统村落名录 notice supports
two statements without inventing anything: where it sits (the admin path is in
the row) and which list it belongs to (the page title names the list, the row
supplies the entity). Both keep the row as evidence; the designation keeps the
page title in notes because the row itself only carries the location.

Only entities with exactly one record are touched, and the row must still be
found on its source page.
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

DAY = "2026-12-05"
ADMIN_MARK = re.compile(r"(县|区|市|镇|乡|街道|村)")
LIST_MARK = ("名录", "名单", "通知", "公布", "公告", "批次")


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def designation_text(name: str, level: str) -> str:
    if re.search(r"[1-5]A", level.upper()):
        return f"{name}的景区等级为{level}。"
    if "传统村落" in level:
        return f"{name}列入{level}名录。"
    if "历史文化名" in level:
        return f"{name}列入{level}。"
    if "非遗" in level or "非物质" in level:
        return f"{name}的名录身份：{level}。"
    return f"{name}列入{level}。"


def loc_of(q: str, name: str) -> str:
    """从名录行里取出行政区位，去掉实体名和等级词。"""
    cells = [c.strip() for c in re.split(r"[|\s]+", q) if c.strip()]
    cells = [c for c in cells if norm(c) != norm(name)]
    cells = [c for c in cells if not re.fullmatch(r"[1-5]A|第.{1,3}批|.{0,8}(非遗|非物质文化遗产)", c)]
    admin = [c for c in cells if ADMIN_MARK.search(c)]
    loc = "".join(admin)
    if loc.endswith(name):
        loc = loc[: -len(name)]
    return loc if len(norm(loc)) >= 4 else ""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    files = [f for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_"))]
    data = {f.name: json.loads(f.read_text(encoding="utf-8")) for f in files}
    urls = set()
    for d in data.values():
        for e in d["entities"]:
            recs = e.get("fact_records") or []
            if len(recs) == 1 and recs[0].get("source_url"):
                urls.add(recs[0]["source_url"])
    print("pages to check", len(urls), flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(ver.page_text, urls))

    stats = Counter()
    for fname, d in data.items():
        changed = False
        for e in d["entities"]:
            recs = e.get("fact_records") or []
            if len(recs) != 1:
                continue
            base = recs[0]
            q = (base.get("evidence_quote") or "").strip()
            name = e["name"]
            if len(norm(q)) < 8 or not base.get("source_url"):
                stats["no_quote"] += 1
                continue
            page = ver.page_text(base["source_url"])
            if norm(q) not in page:
                stats["quote_not_on_page"] += 1
                continue
            added = 0
            # 1) 行政区位：行内路径（去掉实体名与等级词）
            loc = loc_of(q, name)
            if loc:
                text = f"{name}位于{loc}。"
                if text not in e.get("facts", []):
                    recs.append({
                        "text": text, "fact_index": len(recs),
                        "source_url": base.get("source_url", ""),
                        "source_title": base.get("source_title", ""),
                        "source_publisher": base.get("source_publisher", ""),
                        "source_id": base.get("source_id", ""),
                        "evidence_quote": q, "fact_type": "geography",
                        "retrieved_at": base.get("retrieved_at", DAY), "checked_at": DAY,
                        "valid_until": None,
                        "license_status": base.get("license_status", ""),
                        "reuse_status": base.get("reuse_status", ""),
                        "notes": "行政区位取自名录行原文",
                    })
                    added += 1
            # 2) 名录身份：来源页标题必须是名单/通知页
            level = (e.get("level") or "").strip()
            title = base.get("source_title") or ""
            if level and any(mark in title for mark in LIST_MARK):
                text = designation_text(name, level)
                if text not in e.get("facts", []):
                    recs.append({
                        "text": text, "fact_index": len(recs),
                        "source_url": base.get("source_url", ""),
                        "source_title": title,
                        "source_publisher": base.get("source_publisher", ""),
                        "source_id": base.get("source_id", ""),
                        "evidence_quote": q, "fact_type": "designation",
                        "retrieved_at": base.get("retrieved_at", DAY), "checked_at": DAY,
                        "valid_until": None,
                        "license_status": base.get("license_status", ""),
                        "reuse_status": base.get("reuse_status", ""),
                        "notes": f"名录身份由来源页标题「{title[:40]}」与行内实体名共同支撑；引文为行内区位",
                    })
                    added += 1
            if added:
                e["fact_records"] = recs
                e.setdefault("facts", []).extend(r["text"] for r in recs[-added:])
                stats["entities_lifted"] += 1
                stats["records_added"] += added
                changed = True
        if changed and not dry:
            (KB / fname).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(dict(stats), "dry" if dry else "written")


if __name__ == "__main__":
    main()
