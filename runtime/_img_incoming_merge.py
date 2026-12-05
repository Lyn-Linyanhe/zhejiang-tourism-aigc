# -*- coding: utf-8 -*-
"""Merge agent-collected images into the image database index.

Reads runtime/_img_incoming/*.json, checks the file really exists and opens,
records a content hash to catch the same photo reused for several entities,
and appends to runtime/image_db/index.json.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "runtime/image_db"
INDEX = DB / "index.json"
INCOMING = ROOT / "runtime/_img_incoming"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    idx = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    have_file = {r["file"] for r in idx}
    hashes = {}
    for r in idx:
        p = ROOT / r["file"]
        if p.exists():
            hashes[hashlib.sha256(p.read_bytes()).hexdigest()[:16]] = r["entity"]
    added = dup = bad = 0
    for src in sorted(INCOMING.glob("*.json")):
        rows = json.loads(src.read_text(encoding="utf-8"))
        for r in rows:
            rel = (r.get("file") or "").replace("\\", "/")
            p = ROOT / rel
            if not rel or rel in have_file or not p.exists() or p.stat().st_size < 40000:
                bad += 1
                continue
            try:
                im = Image.open(p)
                w, h = im.size
            except Exception:  # noqa: BLE001
                bad += 1
                continue
            hh = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            if hh in hashes and hashes[hh] != r.get("entity"):
                r["duplicate_of"] = hashes[hh]
                dup += 1
            hashes[hh] = r.get("entity")
            rec = {
                "entity": r.get("entity", ""), "entity_id": r.get("entity_id", ""),
                "city": r.get("city", ""), "type": r.get("type", "scenic"),
                "level": r.get("level", ""), "file": rel,
                "width": w, "height": h, "bytes": p.stat().st_size,
                "orientation": "landscape" if w >= h else "portrait",
                "title": r.get("title", p.name),
                "source": r.get("source", ""), "source_url": r.get("source_url", ""),
                "license": r.get("license", ""), "license_url": r.get("license_url", ""),
                "artist": r.get("artist", ""), "description": r.get("description", ""),
                "watermark": bool(r.get("watermark", False)),
                "usable_as": r.get("usable_as") or ["in_film_pending_license"],
                "location_verified": r.get("location_verified", "unverified"),
                "retrieved_at": r.get("retrieved_at", "2026-12-05"),
            }
            if r.get("license_review") or "官网" in (r.get("license") or ""):
                rec["license_review"] = "required"
            idx.append(rec)
            have_file.add(rel)
            added += 1
    INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    print("added", added, "duplicate", dup, "skipped", bad, "total", len(idx))


if __name__ == "__main__":
    main()
