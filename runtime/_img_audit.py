# -*- coding: utf-8 -*-
"""Audit the image database: licence, attribution, duplicates, linkage, size."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "runtime/image_db"
INDEX = DB / "index.json"
KB = ROOT / "data_zhejiang_kb"
OUT = ROOT / "runtime/_img_audit_report.json"

OK = ("cc0", "public domain", "cc by", "cc-by", "attribution", "pd-")
BAD = ("nc", "nd", "noncommercial", "no derivative")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    rows = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    ents = {}
    for f in KB.glob("*.json"):
        if f.name.startswith("_"):
            continue
        for e in json.loads(f.read_text(encoding="utf-8"))["entities"]:
            ents[e["name"]] = e
    issues = defaultdict(list)
    lic = Counter()
    per_city = Counter()
    per_type = Counter()
    hashes = defaultdict(list)
    for r in rows:
        lic[r.get("license", "?")] += 1
        per_city[r.get("city", "?")] += 1
        per_type[r.get("type", "?")] += 1
        low = (r.get("license") or "").lower()
        licensed = "reference_only" not in (r.get("usable_as") or [])
        pending = bool(r.get("license_review")) or "待核" in (r.get("license") or "")
        if pending:
            lic["pending-review"] = lic.get("pending-review", 0) + 1
        elif licensed and (not any(k in low for k in OK) or any(b in low for b in BAD)):
            issues["license_not_ok"].append(r.get("file"))
        if not licensed:
            lic["reference-only"] = lic.get("reference-only", 0) + 1
        if licensed and not r.get("artist") and not pending and not r.get("source_url"):
            issues["missing_attribution"].append(r.get("file"))
        if licensed and not r.get("source_url"):
            issues["missing_source"].append(r.get("file"))
        if licensed and r.get("entity") not in ents:
            issues["entity_not_in_kb"].append(r.get("entity"))
        p = ROOT / r.get("file", "")
        if not p.exists():
            issues["file_missing_or_small"].append(r.get("file"))
            continue
        if p.stat().st_size < 10000:
            # 几十 KB 的 webp/jpg 是正常的小图；低于 10KB 基本是坏文件。
            issues["file_missing_or_small"].append(r.get("file"))
            continue
        data = p.read_bytes()
        h = hashlib.sha256(data).hexdigest()[:16]
        hashes[h].append(r.get("entity"))
        if licensed and (r.get("width", 0) < 1200 or r.get("height", 0) < 700):
            issues["low_res"].append(r.get("file"))
        title = r.get("title", "")
        for other in ("杭州", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "衢州", "舟山", "台州", "丽水"):
            if other != r.get("city") and other in title:
                issues["title_other_city"].append((r.get("city"), r.get("entity"), title[:40]))
                break
    dup = {h: v for h, v in hashes.items() if len(set(v)) > 1}
    report = {
        "images": len(rows),
        "entities_with_image": len({r["entity"] for r in rows}),
        "licenses": dict(lic),
        "per_city": dict(per_city),
        "per_type": dict(per_type),
        "duplicate_files": {k: v for k, v in list(dup.items())[:20]},
        "duplicate_count": len(dup),
        "issues": {k: v[:50] for k, v in issues.items()},
        "issue_counts": {k: len(v) for k, v in issues.items()},
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("images", "entities_with_image", "licenses", "per_type", "issue_counts")},
                     ensure_ascii=False, indent=1))
    print("duplicate files across entities:", report["duplicate_count"])
    print("->", OUT)


if __name__ == "__main__":
    main()
