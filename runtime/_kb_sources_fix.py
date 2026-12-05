# -*- coding: utf-8 -*-
"""Fix publisher/licence labels that the list harvest blanket-assigned as 维基百科.

6384 records point at gov/ihchina pages but carry 维基百科 as publisher and a
CC BY-SA licence line. The engine prints these in the 核对来源 row, so wrong
attribution is a correctness bug, not cosmetics. Wikipedia records are untouched.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"

KNOWN = {
    "ct.zj.gov.cn": "浙江省文化和旅游厅",
    "www.zj.gov.cn": "浙江省人民政府",
    "jst.zj.gov.cn": "浙江省住房和城乡建设厅",
    "www.mohurd.gov.cn": "住房和城乡建设部",
    "www.ihchina.cn": "中国非物质文化遗产网",
    "www.minzunet.cn": "中国民族文化资源库",
    "zjich.cn": "浙江非遗网",
    "www.zjich.cn": "浙江非遗网",
}

PUB_LICENSE = "政府/官方站点公开信息；引用许可待核"
PUB_REUSE = "fact-only-pending-license-review"


def host_of(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dry = "--dry" in sys.argv
    fixed = Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        changed = 0
        for e in d["entities"]:
            for r in e.get("fact_records") or []:
                url = r.get("source_url") or ""
                host = host_of(url)
                if not host or "wikipedia.org" in host:
                    continue
                if (r.get("source_publisher") or "") != "维基百科":
                    continue
                publisher = KNOWN.get(host)
                if not publisher:
                    if host.endswith(".gov.cn"):
                        publisher = f"政府网站（{host}）"
                    elif host.endswith(".cn") or host.endswith(".com"):
                        publisher = host
                    else:
                        continue
                r["source_publisher"] = publisher
                r["source_id"] = "src-" + host
                old_license = r.get("license_status") or ""
                if "CC BY-SA" in old_license:
                    r["license_status"] = PUB_LICENSE
                if (r.get("reuse_status") or "").startswith(("fact-only-cc-by-sa", "fact-only-public-source")):
                    r["reuse_status"] = PUB_REUSE
                fixed[publisher] += 1
                changed += 1
        if changed and not dry:
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print("fixed", sum(fixed.values()), dict(fixed.most_common(10)), "dry" if dry else "written")


if __name__ == "__main__":
    main()
