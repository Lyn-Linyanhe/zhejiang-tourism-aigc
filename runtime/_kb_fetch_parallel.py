# -*- coding: utf-8 -*-
"""Parallel page text fetcher via r.jina.ai (server-side reader).

Bypasses the local exit IP's Wikipedia rate limit: our request goes to
jina.ai, which fetches zh.wikipedia.org from its own infrastructure.
Text is cached per title in runtime/_kb_texts.json (whitespace-normalised).

Usage: python -I runtime/_kb_fetch_parallel.py --titles-file <json> [--workers 8]
"""
from __future__ import annotations

import json
import random
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_JSON = ROOT / "runtime/_kb_texts.json"
PROXY = "http://127.0.0.1:7890"
UA = "Mozilla/5.0 (compatible; zhejiang-kb/2.0)"
_opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
_lock = threading.Lock()
_cache: dict[str, str] = {}
_stats = {"ok": 0, "fail": 0, "cached": 0}


def load_cache() -> dict:
    if CACHE_JSON.exists():
        try:
            return json.loads(CACHE_JSON.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save_cache() -> None:
    with _lock:
        CACHE_JSON.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")


def jina_url(title: str) -> str:
    wiki = "https://zh.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
    return "https://r.jina.ai/" + wiki


def clean(md: str) -> str:
    # 去掉 jina 的元信息头、markdown 标记与图片语法，保留正文
    md = re.sub(r"^Title:.*?\n\n", "", md, flags=re.S)
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)
    md = re.sub(r"^[#>*\-\s]+", "", md, flags=re.M)
    return md


def variants(title: str) -> list[str]:
    outs = [title]
    for suf in ("景区", "风景区", "旅游区", "度假区", "旅游景区", "旅游度假区"):
        if title.endswith(suf) and len(title) > len(suf) + 1:
            outs.append(title[: -len(suf)])
    return list(dict.fromkeys(outs))


def fetch(title: str, retries: int = 3) -> str:
    if title in _cache:
        with _lock:
            _stats["cached"] += 1
        return _cache[title]
    for v in variants(title):
        url = jina_url(v)
        for i in range(retries):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "X-Return-Format": "text"})
                raw = _opener.open(req, timeout=45).read().decode("utf-8", "ignore")
                if "error 404" in raw[:600] or "error 403" in raw[:600]:
                    break
                text = re.sub(r"\s+", "", clean(raw))
                if len(text) < 200:
                    break
                with _lock:
                    _cache[title] = text
                    _stats["ok"] += 1
                return text
            except urllib.error.HTTPError as exc:
                if exc.code in (404, 410, 451):
                    break
                wait = 15 * (i + 1) + random.random() * 5
                with _lock:
                    print(f"    http{exc.code} {title[:12]} wait {wait:.0f}s", flush=True)
                time.sleep(wait)
            except Exception as exc:  # noqa: BLE001
                time.sleep(4 * (i + 1))
    with _lock:
        _cache[title] = ""
        _stats["fail"] += 1
    return ""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    global _cache
    _cache = load_cache()
    args = sys.argv[1:]
    workers = 8
    if "--workers" in args:
        workers = int(args[args.index("--workers") + 1])
    titles = json.loads(Path(args[args.index("--titles-file") + 1]).read_text(encoding="utf-8"))
    titles = [t for t in dict.fromkeys(titles) if t]
    print(f"titles {len(titles)} cached {sum(1 for t in titles if t in _cache)} workers {workers}")
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch, t): t for t in titles if t not in _cache}
        for n, fut in enumerate(as_completed(futures), 1):
            fut.result()
            if n % 20 == 0:
                save_cache()
                print(f"  {n}/{len(futures)} {time.time() - t0:.0f}s {_stats}", flush=True)
    save_cache()
    print(f"done {time.time() - t0:.0f}s {_stats} cache {len(_cache)}")


if __name__ == "__main__":
    main()
