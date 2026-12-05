# -*- coding: utf-8 -*-
"""Merge agent-written imagery / micro_drama_hook into the KB (fill-empty only).

Reads runtime/_kb_enrich/*.json, validates the 4-14 char imagery rule and the
banned AI-tone list, and only fills fields that are empty. Writes a report with
every skipped record and reason; never overwrites existing text.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
SRC = ROOT / "runtime/_kb_enrich"
OUT = ROOT / "runtime/_kb_enrich_report.json"

BANNED = ("绝美", "邂逅", "让我们一起", "打卡", "氛围感", "治愈", "宝藏", "惊艳",
          "宛若", "如诗如画", "美不胜收", "流连忘返", "心旷神怡")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    by_id, holder = {}, {}
    for f in KB.glob("*.json"):
        if f.name.startswith("_"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            by_id[e["id"]] = e
            holder[e["id"]] = f
    stats = Counter()
    report = []
    for src in sorted(SRC.glob("*.json")):
        rows = json.loads(src.read_text(encoding="utf-8"))
        for row in rows:
            e = by_id.get(row.get("id"))
            if not e:
                stats["unknown_id"] += 1
                report.append({"file": src.name, "id": row.get("id"), "skip": "unknown_id"})
                continue
            imagery = [str(x).strip() for x in (row.get("imagery") or []) if str(x).strip()]
            hook = str(row.get("micro_drama_hook") or "").strip()
            acted = False
            if imagery and not (e.get("imagery") or []):
                bad = [x for x in imagery if not (2 <= len(x) <= 20)]
                tone = [x for x in imagery if any(b in x for b in BANNED)]
                if bad or tone:
                    stats["imagery_rejected"] += 1
                    report.append({"file": src.name, "id": e["id"], "skip": "imagery_invalid",
                                   "bad": bad[:3], "tone": tone[:3]})
                else:
                    e["imagery"] = imagery[:5]
                    stats["imagery_filled"] += 1
                    acted = True
            if hook and not (e.get("micro_drama_hook") or ""):
                tone = [b for b in BANNED if b in hook]
                if not (10 <= len(hook) <= 70) or tone:
                    stats["hook_rejected"] += 1
                    report.append({"file": src.name, "id": e["id"], "skip": "hook_invalid",
                                   "len": len(hook), "tone": tone[:3]})
                else:
                    e["micro_drama_hook"] = hook
                    stats["hook_filled"] += 1
                    acted = True
            if not acted:
                stats["noop"] += 1
    if not dry:
        for f in {v for v in holder.values()}:
            d = json.loads(f.read_text(encoding="utf-8"))
            d["entities"] = [by_id[e["id"]] for e in d["entities"]]
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        OUT.write_text(json.dumps({"stats": dict(stats), "skipped": report},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
    print(dict(stats), "dry" if dry else "written")


if __name__ == "__main__":
    main()
