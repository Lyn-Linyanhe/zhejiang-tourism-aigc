# -*- coding: utf-8 -*-
"""Index the local reference image pools into the image database.

These images are reference-only: Xiaohongshu photos carry watermarks and have
no clear licence, official photos are not licensed for redistribution.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "runtime/image_db"
INDEX = DB / "index.json"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    idx = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    have = {r["file"] for r in idx}
    added = 0

    def add(p: Path, city: str, subject: str, source: str, usage: list, wm: bool):
        nonlocal added
        try:
            rel = str(p.relative_to(ROOT)).replace("\\", "/")
        except ValueError:
            import shutil
            dest = DB / "files/_refs" / p.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.copy2(p, dest)
            p = dest
            rel = str(p.relative_to(ROOT)).replace("\\", "/")
        if rel in have:
            return
        try:
            im = Image.open(p)
            w, h = im.size
        except Exception:  # noqa: BLE001
            return
        if w < 600:
            return
        idx.append({
            "entity": subject, "entity_id": "", "city": city, "type": "scenic", "level": "",
            "file": rel, "width": w, "height": h, "bytes": p.stat().st_size,
            "orientation": "landscape" if w >= h else "portrait", "title": p.name,
            "source": source, "source_url": "",
            "license": "unknown-ugc" if wm else "unknown",
            "license_url": "", "artist": "",
            "description": "本地参考池，授权未核实",
            "watermark": wm, "usable_as": usage, "location_verified": "unverified",
            "retrieved_at": "2026-11-22",
        })
        have.add(rel)
        added += 1

    xhs = ROOT / "runtime/_xhs_images"
    if xhs.exists():
        for city_dir in [d for d in xhs.iterdir() if d.is_dir() and d.name != "contact_sheets"]:
            for sub in [s for s in city_dir.iterdir() if s.is_dir()]:
                for p in sub.rglob("*"):
                    if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                        add(p, city_dir.name, city_dir.name + "-" + sub.name, "xiaohongshu", ["reference_only"], True)
        for p in (xhs / "contact_sheets").glob("*"):
            if p.suffix.lower() in (".jpg", ".png"):
                m = re.match(r"(.+?)-(.+)", p.stem)
                add(p, m.group(1) if m else "浙江", p.stem, "xiaohongshu-sheet", ["reference_only"], True)

    refs = Path(r"C:/Users/lenovo/AppData/Local/Temp/hangzhou-promo-production-20261203/references_v3")
    if refs.exists():
        for p in refs.rglob("*"):
            if p.suffix.lower() in (".jpg", ".jpeg", ".png"):
                m = re.match(r"(\d+)_(.+)", p.stem)
                add(p, "浙江", (m.group(2).replace("_", " ") if m else p.stem),
                    "official-photo-ref", ["reference_only"], False)

    INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    print("added", added, "total", len(idx))


if __name__ == "__main__":
    main()
