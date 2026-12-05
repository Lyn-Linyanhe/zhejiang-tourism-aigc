# -*- coding: utf-8 -*-
"""Repair records that were imported without an evidence quote.

Nine 宁波 intangible-heritage entries arrived with a source URL and title but no
quote. The official 宁波非遗名录 pages do contain each name, so the quote becomes
the verbatim segment around the name; it is flagged quote_weak because a name in
a directory list supports the designation, not a narrative claim.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
sys.path.insert(0, str(ROOT / "runtime"))
import _kb_merge as ver  # noqa: E402


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    fixed = dropped = 0
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        kept = []
        for e in d["entities"]:
            recs = []
            for r in e.get("fact_records") or []:
                if (r.get("evidence_quote") or "").strip():
                    recs.append(r)
                    continue
                page = ver.page_text(r.get("source_url") or "")
                name = e["name"]
                idx = page.find(name)
                if idx >= 0:
                    seg = page[max(0, idx - 20): idx + len(name) + 20]
                    r["evidence_quote"] = seg
                    r["quote_weak"] = True
                    r["notes"] = ((r.get("notes") or "") + " 按实体名在官方名录页中核对").strip()
                    recs.append(r)
                    fixed += 1
                else:
                    dropped += 1
            if recs:
                for i, r in enumerate(recs):
                    r["fact_index"] = i
                e["fact_records"] = recs
                e["facts"] = [r.get("text", "") for r in recs]
                kept.append(e)
        if kept:
            d["entities"] = kept
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print("repaired", fixed, "dropped", dropped)


if __name__ == "__main__":
    main()
