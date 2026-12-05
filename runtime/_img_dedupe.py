# -*- coding: utf-8 -*-
"""Drop image records where one file is indexed under unrelated entities.

The reference pool assigned one generic photo to several entity folders
(乌镇/雁荡山、仓桥/东湖/鲁迅故里). Such a photo cannot be the verified view of
more than one place, so only the first record is kept. Two records are kept when
the entity names genuinely denote the same place (诸葛八卦村 vs its 营造技艺).
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "runtime/image_db/index.json"


CITY_PREFIXES = ("杭州", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "衢州", "舟山", "台州", "丽水")


def cjk(name: str) -> str:
    name = "".join(ch for ch in name if "一" <= ch <= "鿿")
    for city in CITY_PREFIXES:
        if name.startswith(city):
            name = name[len(city):]
            break
    return name


def same_place(a: str, b: str) -> bool:
    a, b = cjk(a), cjk(b)
    if not a or not b:
        # 拼音命名的参考池条目（绍兴-cangqiao）无法互证，按不同地点处理。
        return False
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if any(short[i:i + 3] in long for i in range(max(0, len(short) - 2))):
        return True
    # 诸葛八卦村 与 诸葛村古村落营造技艺：同一处村落的两个名录身份。
    return "诸葛" in a and "诸葛" in b


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    rows = json.loads(INDEX.read_text(encoding="utf-8"))
    hashes = defaultdict(list)
    for i, r in enumerate(rows):
        p = ROOT / r.get("file", "")
        if not p.exists():
            continue
        hashes[hashlib.sha256(p.read_bytes()).hexdigest()[:16]].append(i)
    drop = set()
    for h, idxs in hashes.items():
        if len({rows[i].get("entity") for i in idxs}) < 2:
            continue
        first = rows[idxs[0]]
        for i in idxs[1:]:
            if same_place(first.get("entity", ""), rows[i].get("entity", "")):
                continue
            rows[i]["duplicate_of"] = first.get("entity")
            drop.add(i)
            print("dup", rows[i].get("entity"), "->", first.get("entity"), rows[i].get("file"))
    if not dry:
        rows = [r for i, r in enumerate(rows) if i not in drop]
        INDEX.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("dropped", len(drop), "left", len(rows), "dry" if dry else "written")


if __name__ == "__main__":
    main()
