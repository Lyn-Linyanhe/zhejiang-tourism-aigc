# -*- coding: utf-8 -*-
"""Download and text-extract official list attachments referenced by seeds.

Supports .xlsx/.xls (pandas), .docx (python-docx), .doc (antiword), and the
jpaas file-download wrapper used by ct.zj.gov.cn.
Writes runtime/_kb_attach/text/<hash>.txt, and a map url->text file.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ATT = ROOT / "runtime/_kb_attach"
TXT = ATT / "text"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def download(url: str) -> Path | None:
    ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
    if "jpaas" in url:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        real = (q.get("fileUrl") or [""])[0]
        if real:
            url = "https://ct.zj.gov.cn" + real
            ext = Path(real).suffix.lower()
    ATT.mkdir(parents=True, exist_ok=True)
    dest = ATT / (key(url) + ext)
    if dest.exists() and dest.stat().st_size:
        return dest
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            data = DIRECT.open(req, timeout=60).read()
        except Exception:
            import urllib.request as ur
            prox = ur.build_opener(ur.ProxyHandler({"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}))
            data = prox.open(req, timeout=90).read()
        dest.write_bytes(data)
        return dest
    except Exception as exc:  # noqa: BLE001
        print(f"  download fail {url[:80]} {type(exc).__name__}")
        return None


def extract(path: Path) -> str:
    suf = path.suffix.lower()
    try:
        if suf in (".xlsx", ".xls"):
            import pandas as pd
            parts = []
            for sheet in pd.ExcelFile(path).sheet_names:
                df = pd.read_excel(path, sheet_name=sheet, header=None, dtype=str)
                for row in df.itertuples(index=False):
                    cells = [str(c).strip() for c in row if str(c) != "nan" and str(c).strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            return "\n".join(parts)
        if suf == ".docx":
            import docx
            d = docx.Document(path)
            parts = [p.text for p in d.paragraphs if p.text.strip()]
            for t in d.tables:
                for row in t.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            return "\n".join(parts)
        if suf == ".doc":
            raw = path.read_bytes()
            if raw[:200].lstrip().lower().startswith(b"<") or b"<html" in raw[:800].lower():
                html = raw.decode("utf-8", "ignore")
                html = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
                return re.sub(r"<[^>]+>", " ", html)
            out = subprocess.run(["antiword", str(path)], capture_output=True)
            text = out.stdout.decode("gb18030", "ignore") if out.stdout else ""
            bad = sum(1 for ch in text if "" <= ch <= "" or ch == "�")
            if text.strip() and bad < max(5, len(text) * 0.002):
                return text
            # antiword 对 UTF-16/WPS 存盘失败，交给 LibreOffice
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                subprocess.run(["soffice", "--headless", "--convert-to", "txt:Text (encoded):UTF8",
                                "--outdir", td, str(path)],
                               capture_output=True, timeout=180)
                outs = list(Path(td).glob("*.txt"))
                return outs[0].read_text(encoding="utf-8", errors="ignore") if outs else ""
    except Exception as exc:  # noqa: BLE001
        print(f"  extract fail {path.name} {type(exc).__name__}: {exc}")
    return ""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    TXT.mkdir(parents=True, exist_ok=True)
    urls = set()
    for f in (ROOT / "runtime/_kb_add").glob("*.json"):
        if f.name.startswith("entities_"):
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for s in data if isinstance(data, list) else []:
            u = s.get("source_url") or ""
            if u and "zh.wikipedia.org" not in u:
                urls.add(u)
    print(f"attachments {len(urls)}")
    for u in sorted(urls):
        dest = download(u)
        if not dest:
            continue
        text = extract(dest)
        if not text and dest.suffix.lower() in (".html", ".htm"):
            # 页面正文没有表，抓页面里挂的附件
            html = dest.read_text(encoding="utf-8", errors="ignore")
            links = re.findall(r'href="([^"]+\.(?:xlsx|xls|docx|doc))"', html, flags=re.I)
            for link in dict.fromkeys(links):
                full = urllib.parse.urljoin(u, link.replace("&amp;", "&"))
                sub = download(full)
                if sub:
                    text += chr(10) + extract(sub)
        if not text:
            print(f"  empty {u[:70]}")
            continue
        norm = re.sub(r"\s+", "", text)
        (TXT / (key(u) + ".txt")).write_text(norm, encoding="utf-8")
        print(f"  ok {dest.name} {len(norm)} chars")
    print("done")


if __name__ == "__main__":
    main()
