"""Register verified CC BY tracks in runtime/music/catalog.json.

Only tracks whose files are complete (duration > 51.7 s) are registered.
Existing 47 tracks get an explicit rights label; their license/usage fields
stay untouched so the internal-only gate keeps working.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MUSIC = ROOT / "runtime" / "music"
CATALOG = MUSIC / "catalog.json"
CAND = ROOT / "runtime" / "_music_candidates_2026-12-05" / "tracks"

LICENSE = "CC BY 4.0（知识共享 署名 4.0；可商用、可改编、必须署名）"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
AUTHOR = "Kevin MacLeod (incompetech.com)"
EVIDENCE = "https://incompetech.com/music/royalty-free/pieces.json"
SOURCE = "https://incompetech.com/music/royalty-free/"
RIGHTS = "CC BY 4.0 · 需署名 · 可商用"

TRACKS = [
    {
        "slug": "guzheng-city", "title": "Guzheng City", "moods": ["轻快"],
        "styles": ["城市漫游", "国风雅韵", "节庆热烈"],
        "source_file": "Guzheng City.mp3", "bpm": 104,
        "instruments": "Guzheng, Percussion (Dhol)",
        "note": "古筝 + Dhol，104 BPM，偏现代的国风律动，适合城市/钱江新城段。",
    },
    {
        "slug": "cattails", "title": "Cattails", "moods": ["舒缓"],
        "styles": ["诗意纪实", "国风雅韵"],
        "source_file": "Cattails.mp3", "bpm": 77,
        "instruments": "Banjo, Accordion, Guitar, Erhu, Violins",
        "note": "二胡 + 吉他/班卓的漂浮感小调，77 BPM，适合雾、水、茶田等舒缓段。",
    },
    {
        "slug": "ripples", "title": "Ripples", "moods": ["舒缓"],
        "styles": ["诗意纪实", "国风雅韵"],
        "source_file": "Ripples.mp3", "bpm": 57,
        "instruments": "Koto",
        "note": "古筝/筝独奏，57 BPM；官方描述“如水流动、宁静”，适合水面与留白。",
    },
    {
        "slug": "shenyang", "title": "Shenyang", "moods": ["热烈"],
        "styles": ["节庆热烈", "国风雅韵"],
        "source_file": "Shenyang.mp3", "bpm": 130,
        "instruments": "Erhu, Pipa, Yangqin, Percussion",
        "note": "二胡/琵琶/扬琴 + 打击乐，130 BPM，适合潮水、节庆与收尾抬情绪。",
    },
    {
        "slug": "nu-flute", "title": "Nu Flute", "moods": ["雅致"],
        "styles": ["诗意纪实", "国风雅韵"],
        "source_file": "Nu Flute.mp3", "bpm": 60,
        "instruments": "Dizi, Strings",
        "note": "笛子 + 弦乐，60 BPM；最贴“江南”的一首，适合全程雅致底。",
    },
]


def duration(path: Path) -> float:
    if not path.is_file():
        return 0.0
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(done.stdout.strip())
    except ValueError:
        return 0.0


def main() -> int:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    tracks = catalog.get("tracks") or []

    # 旧曲目：把“没有授权凭证”的事实写进数据，前端不再靠猜。
    for record in tracks:
        if record.get("rights_label"):
            continue
        if record.get("authorization_basis") == "uploader_assertion":
            record["rights_label"] = "无授权凭证 · 仅限内部"
            record.setdefault("license_status", "uploader_assertion_only")
            record.setdefault("license_url", "")
            record.setdefault("source_url", "")

    items = list(TRACKS)
    for extra_name in ("batch2_tracks.json", "batch3_tracks.json", "batch4_tracks.json"):
        extra = CAND.parent / extra_name
        if extra.is_file():
            items += json.loads(extra.read_text(encoding="utf-8"))

    added = 0
    for item in items:
        source = CAND / item["source_file"]
        seconds = duration(source)
        if seconds < 51.7:
            print(f"[skip] {item['title']}: {seconds:.1f}s (download incomplete)")
            continue
        cc0 = item.get("authorization_basis") == "cc0_license"
        prefix = "cc0" if cc0 else "cc-by"
        target = MUSIC / f"{prefix}-{item['slug']}.mp3"
        if not target.is_file() or target.stat().st_size != source.stat().st_size:
            shutil.copy2(source, target)
        default_attribution = (
            f"{item['title']} — Kevin MacLeod (incompetech.com), "
            "Licensed under Creative Commons: By Attribution 4.0, "
            "https://creativecommons.org/licenses/by/4.0/"
        )
        record = {
            "id": f"{'cc0' if cc0 else 'ccby'}-{item['slug']}",
            "file": target.name,
            "source_file": item["source_file"],
            "title": item["title"],
            "moods": item["moods"],
            "styles": item["styles"],
            "license": item.get("license", LICENSE),
            "license_url": item.get("license_url", LICENSE_URL),
            "author": item.get("author", AUTHOR),
            "usage_scope": "允许公开发布",
            "approved": True,
            "authorization_basis": item.get("authorization_basis", "cc_by_license"),
            "authorization_ref": item.get("authorization_ref", EVIDENCE),
            "source_url": item.get("source_url", SOURCE),
            "license_status": item.get("license_status", "verified_cc_by"),
            "review_status": "approved",
            "rights_label": item.get("rights_label", RIGHTS),
            "attribution": item.get("attribution", default_attribution),
            "moods_source": "curated-from-catalog-metadata",
            "bpm": item.get("bpm"),
            "instruments": item.get("instruments", ""),
            "duration_sec": round(seconds, 1),
            "review_note": item.get("review_note") or (
                "2026-12-06 从 incompetech.com 官方曲库下载；站点许可证页与 FAQ "
                "明确 CC BY 4.0，可商用、可改编、需署名。未人工听审，情绪按 "
                f"BPM/乐器/官方描述初分。{item.get('note', '')}"
            ),
        }
        existing = next((row for row in tracks if row.get("id") == record["id"]), None)
        if existing:
            existing.update(record)
        else:
            tracks.append(record)
            added += 1
        print(f"[ok] {item['title']}: {seconds:.1f}s -> {target.name}")

    catalog["version"] = "music-catalog-v3-2026-12-06"
    catalog["note"] = (
        "原 47 首为制作者自备或上游自带，只有上传者自述、没有授权书，统一标注"
        "「无授权凭证·仅限内部」，正式发布模式会拒绝；新增曲目为 CC0 1.0 或 "
        "CC BY 4.0，标注「CC0·无需署名」或「CC BY·需署名」，正式发布只接受"
        "有授权凭证且 usage_scope=允许公开发布的曲目。"
    )
    CATALOG.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"catalog tracks={len(tracks)} added={added} -> {CATALOG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
