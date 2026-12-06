# -*- coding: utf-8 -*-
"""Build a single-file, offline knowledge-base browser (runtime/kb_report.html).

Everything is embedded, so it opens from disk with no server. The list is
filtered/paged client-side; entity detail shows facts with their quote and
source link, licence state, imagery/hook and local image thumbnails.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
OUT = ROOT / "runtime/kb_report.html"
IMG_INDEX = ROOT / "runtime/image_db/index.json"

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>浙江文旅知识库</title>
<style>
:root{--bg:#f6f4ef;--card:#fffdf8;--ink:#233;--muted:#7a7a72;--line:#e3ddd2;--teal:#1f6f68;--gold:#a9853f;--red:#a4453d}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 "Segoe UI","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink)}
header{position:sticky;top:0;z-index:5;background:rgba(246,244,239,.96);border-bottom:1px solid var(--line);padding:14px 22px}
h1{margin:0 0 6px;font-size:19px;letter-spacing:.5px;color:var(--teal)}
.stats{color:var(--muted);font-size:12.5px}.stats b{color:var(--ink)}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
select,input[type=search]{padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:#fff;font:inherit;color:inherit}
input[type=search]{flex:1;min-width:180px}
.wrap{display:grid;grid-template-columns:minmax(340px,42%) 1fr;gap:0;height:calc(100vh - 116px)}
#list{overflow:auto;border-right:1px solid var(--line);padding:10px 12px}
#detail{overflow:auto;padding:18px 22px;background:var(--card)}
.row{padding:10px 12px;border:1px solid transparent;border-radius:10px;cursor:pointer;margin-bottom:4px}
.row:hover{background:#fff} .row.on{background:#fff;border-color:var(--line);box-shadow:0 1px 4px rgba(0,0,0,.05)}
.row .n{font-weight:600}.row .m{color:var(--muted);font-size:12px;margin-top:2px}
.badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:99px;border:1px solid var(--line);margin-left:6px;vertical-align:1px}
.tA{background:#e7f2ee;border-color:#bcd8cf;color:#1f6f68}.tB{background:#f7f1e3;border-color:#e6d7b4;color:#8a6a2c}.tC{background:#f3f1ee;color:#777}
.k{color:var(--muted);font-size:12px}
.pager{display:flex;gap:8px;align-items:center;padding:8px 4px;color:var(--muted);font-size:12px}
.pager button{padding:4px 10px;border:1px solid var(--line);background:#fff;border-radius:7px;cursor:pointer}
h2{margin:0 0 4px;font-size:22px} h3{margin:18px 0 6px;font-size:13px;letter-spacing:.08em;color:var(--teal);text-transform:uppercase}
.chips{display:flex;gap:6px;flex-wrap:wrap}.chip{background:#eef3f1;border:1px solid #d5e4df;border-radius:99px;padding:2px 9px;font-size:12px}
.fact{border-left:3px solid var(--line);padding:6px 0 6px 12px;margin:8px 0}
.fact .q{font-size:12px;color:var(--muted);margin-top:3px}
.fact a{color:var(--teal);text-decoration:none;font-size:12px}.fact a:hover{text-decoration:underline}
.pending{color:var(--red)} .ok{color:var(--teal)}
.gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:8px}
.gal figure{margin:0}.gal img{width:100%;height:110px;object-fit:cover;border-radius:8px;border:1px solid var(--line);background:#eee}
.gal figcaption{font-size:11px;color:var(--muted);margin-top:3px;line-height:1.3}
.empty{color:var(--muted);padding:24px}
@media(max-width:860px){.wrap{grid-template-columns:1fr;height:auto}#list{border-right:0;border-bottom:1px solid var(--line);max-height:44vh}#detail{height:auto}}
</style></head><body>
<header>
  <h1>浙江文旅知识库 <span class="k" id="ver"></span></h1>
  <div class="stats" id="stats"></div>
  <div class="bar">
    <select id="fCity"><option value="">全部城市</option></select>
    <select id="fType"><option value="">全部类型</option></select>
    <select id="fTier"><option value="">全部分级</option><option value="A">A（≥4 叙事事实）</option><option value="B">B（≥2 事实）</option><option value="C">C（1 条名录）</option></select>
    <select id="fBasis"><option value="">全部依据</option><option value="narrative">叙事型</option><option value="row">名录行</option></select>
    <input type="search" id="q" placeholder="搜实体名 / 别名 / 事实关键词">
  </div>
</header>
<div class="wrap">
  <div id="list"><div class="pager" id="pagerTop"></div><div id="rows"></div><div class="pager" id="pagerBottom"></div></div>
  <div id="detail"><div class="empty">左侧选一个实体查看事实、来源核验与配图。</div></div>
</div>
<script>
const DATA = __DATA__;
const IMGS = __IMGS__;
const VERSION = __VER__;
const TOTAL_RECORDS = __RECS__;
const TIERS = __TIERS__;
const BASIS = __BASIS__;
const byId = Object.fromEntries(DATA.map(e=>[e.id,e]));
const $ = s=>document.querySelector(s);
const pageSize = 80; let page = 0, filtered = [];
function fill(el, values, label){
  values.forEach(v=>{ const o=document.createElement('option'); o.value=v; o.textContent=v; el.appendChild(o); });
}
fill($('#fCity'), [...new Set(DATA.map(e=>e.city))], '');
fill($('#fType'), [...new Set(DATA.map(e=>e.type))].sort(), '');
$('#ver').textContent = `v${VERSION} · ${DATA.length} 实体`;
$('#stats').innerHTML = `实体 <b>${DATA.length}</b> · 事实记录 <b>${TOTAL_RECORDS}</b> · ` +
  `分级 <b>A ${TIERS.A||0}</b> / <b>B ${TIERS.B||0}</b> / <b>C ${TIERS.C||0}</b> · ` +
  `叙事型 <b>${BASIS.narrative||0}</b>`;
function match(e, q){
  if(!q) return true;
  const hay = [e.name, e.city, e.type, (e.aliases||[]).join(' '), e.cultural_significance||'', e.micro_drama_hook||'',
               (e.facts||[]).join(' '), (e.imagery||[]).join(' ')].join(' ').toLowerCase();
  return hay.includes(q.toLowerCase());
}
function apply(){
  const c=$('#fCity').value, t=$('#fType').value, tier=$('#fTier').value, basis=$('#fBasis').value, q=$('#q').value.trim();
  filtered = DATA.filter(e=> (!c||e.city===c) && (!t||e.type===t) && (!tier||e.tier===tier) && (!basis||e.basis===basis) && match(e,q));
  page = 0; render();
}
function render(){
  const start=page*pageSize, slice=filtered.slice(start,start+pageSize);
  $('#rows').innerHTML = slice.map(e=>`<div class="row" data-id="${e.id}">
    <div class="n">${esc(e.name)}<span class="badge t${e.tier||'C'}">${e.tier||'-'}</span>${e.images?`<span class="badge">图 ${e.images}</span>`:''}</div>
    <div class="m">${esc(e.city)} · ${esc(typeName(e.type))} · ${esc(e.level||'未标级')} · ${e.rec} 条事实</div>
  </div>`).join('') || '<div class="empty">没有匹配的实体。</div>';
  document.querySelectorAll('.row').forEach(r=>r.onclick=()=>{document.querySelectorAll('.row').forEach(x=>x.classList.remove('on'));r.classList.add('on');show(byId[r.dataset.id]);});
  const pages=Math.max(1,Math.ceil(filtered.length/pageSize));
  const nav=`<span>共 ${filtered.length} 条 · 第 ${page+1}/${pages} 页</span>
    <button ${page<=0?'disabled':''} data-p="-1">上一页</button><button ${page>=pages-1?'disabled':''} data-p="1">下一页</button>`;
  $('#pagerTop').innerHTML=nav; $('#pagerBottom').innerHTML=nav;
  document.querySelectorAll('.pager button').forEach(b=>b.onclick=()=>{page=Math.max(0,Math.min(pages-1,page+Number(b.dataset.p)));render();$('#list').scrollTop=0;});
}
function typeName(t){return {scenic:'景区/景观',intangible:'非遗',cuisine:'美食',festival:'节庆',legend:'传说',person:'人物'}[t]||t;}
function esc(s){return String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}
function show(e){
  const imgs = IMGS[e.id]||[];
  $('#detail').innerHTML = `
    <h2>${esc(e.name)}</h2>
    <div class="k">${esc(e.city)} · ${esc(typeName(e.type))} · ${esc(e.level||'未标级')} ·
      <span class="badge t${e.tier}">${e.tier}</span> ${e.basis==='narrative'?'叙事型':'名录行'} · ${e.rec} 条事实</div>
    ${e.location?`<p><span class="k">位置：</span>${esc(e.location)}</p>`:''}
    ${e.cultural_significance?`<p><b>文化定位：</b>${esc(e.cultural_significance)}</p>`:''}
    ${e.best_season?`<p><span class="k">最佳季节：</span>${esc(e.best_season)}</p>`:''}
    ${(e.imagery||[]).length?`<h3>画面提示</h3><div class="chips">${e.imagery.map(x=>`<span class="chip">${esc(x)}</span>`).join('')}</div>`:''}
    ${e.micro_drama_hook?`<h3>叙事切口</h3><p>${esc(e.micro_drama_hook)}</p>`:''}
    ${(e.keywords_en||[]).length?`<h3>英文检索词</h3><div class="chips">${e.keywords_en.map(x=>`<span class="chip">${esc(x)}</span>`).join('')}</div>`:''}
    <h3>事实与来源（${e.facts.length}）</h3>
    ${(e.facts||[]).map((f,i)=>{const r=(e.records||[])[i]||{};return `<div class="fact">
      <div>${esc(f)}</div>
      <div class="q">引文：${esc(r.quote||'（无）')}</div>
      <div class="k">${esc(r.type||'')}${r.publisher?` · ${esc(r.publisher)}`:''}
      ${r.url?` · <a href="${esc(r.url)}" target="_blank" rel="noreferrer">来源页</a>`:''}
      ${r.pending?' · <span class="pending">许可待核</span>':''}${r.weak?' · <span class="pending">弱证据（名录行）</span>':''}
      ${r.note?` · ${esc(r.note)}`:''}</div></div>`;}).join('')}
    ${imgs.length?`<h3>配图（${imgs.length}，本地文件）</h3><div class="gal">${imgs.map(m=>`<figure>
      <img loading="lazy" src="${esc(m.file)}" alt="${esc(e.name)}">
      <figcaption>${m.w}×${m.h} · ${esc(m.license||'')}${m.review?' · 待授权':''}</figcaption></figure>`).join('')}</div>`:`<h3>配图</h3><p class="k">暂无可核验配图。</p>`}
  `;
}
$('#fCity').onchange=$('#fType').onchange=$('#fTier').onchange=$('#fBasis').onchange=apply;
let timer; $('#q').oninput=()=>{clearTimeout(timer);timer=setTimeout(apply,150);};
apply();
</script></body></html>"""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    meta = json.loads((KB / "_meta.json").read_text(encoding="utf-8"))
    entities, recs, tiers, basis = [], 0, Counter(), Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            records = []
            for r in e.get("fact_records") or []:
                note = r.get("notes") or ""
                records.append({
                    "quote": (r.get("evidence_quote") or "")[:220],
                    "url": r.get("source_url") or "",
                    "publisher": r.get("source_publisher") or "",
                    "type": r.get("fact_type") or "",
                    "pending": "待核" in (r.get("license_status") or ""),
                    "weak": bool(r.get("quote_weak")),
                    "note": note[:120],
                })
            recs += len(records)
            tiers[e.get("coverage_tier") or "-"] += 1
            basis[e.get("fact_basis") or "-"] += 1
            entities.append({
                "id": e["id"], "name": e["name"], "city": d["city"],
                "type": e.get("type") or "", "level": e.get("level") or "",
                "tier": e.get("coverage_tier") or "", "basis": e.get("fact_basis") or "",
                "location": e.get("location") or "",
                "cultural_significance": e.get("cultural_significance") or "",
                "imagery": e.get("imagery") or [], "best_season": e.get("best_season") or "",
                "micro_drama_hook": e.get("micro_drama_hook") or "",
                "keywords_en": e.get("keywords_en") or [],
                "aliases": e.get("aliases") or [],
                "facts": e.get("facts") or [], "records": records,
                "rec": len(records),
            })

    imgs = {}
    if IMG_INDEX.exists():
        for r in json.loads(IMG_INDEX.read_text(encoding="utf-8")):
            f = r.get("file") or ""
            if not f:
                continue
            imgs.setdefault(r.get("entity"), []).append({
                "file": "../" + f.replace("\\", "/"),
                "w": r.get("width"), "h": r.get("height"),
                "license": r.get("license") or "",
                "review": bool(r.get("license_review")),
            })
    for e in entities:
        e["images"] = len(imgs.get(e["name"], []))

    payload = (TEMPLATE
               .replace("__DATA__", json.dumps(entities, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
               .replace("__IMGS__", json.dumps(imgs, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
               .replace("__VER__", json.dumps(str(meta.get("version", ""))))
               .replace("__RECS__", str(recs))
               .replace("__TIERS__", json.dumps(dict(tiers)))
               .replace("__BASIS__", json.dumps(dict(basis))))
    OUT.write_text(payload, encoding="utf-8")
    print("entities", len(entities), "records", recs, "tiers", dict(tiers), "->", OUT,
          f"{OUT.stat().st_size/1024/1024:.1f} MB")


if __name__ == "__main__":
    main()
