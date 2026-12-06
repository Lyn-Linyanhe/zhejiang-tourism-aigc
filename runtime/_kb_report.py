# -*- coding: utf-8 -*-
"""Build a single-file, offline knowledge-base browser (runtime/kb_report.html).

Everything is embedded, so it opens from disk with no server. Includes a list
view (filters + search + evidence detail) and a map view built on simplified
Zhejiang district boundaries from DataV: entities with a full address land on
their district centroid, the rest are spread around their city centroid.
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
GEO = ROOT / "runtime/_kb_geo.json"

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>浙江文旅知识库</title>
<style>
:root{--bg:#f6f4ef;--card:#fffdf8;--ink:#233;--muted:#7a7a72;--line:#e3ddd2;--teal:#1f6f68;--gold:#a9853f;--red:#a4453d}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 "Segoe UI","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink)}
header{position:sticky;top:0;z-index:5;background:rgba(246,244,239,.96);border-bottom:1px solid var(--line);padding:12px 22px}
h1{margin:0 0 4px;font-size:19px;letter-spacing:.5px;color:var(--teal)}
.stats{color:var(--muted);font-size:12.5px}.stats b{color:var(--ink)}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;align-items:center}
select,input[type=search]{padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:#fff;font:inherit;color:inherit}
input[type=search]{flex:1;min-width:160px}
.tabs{display:flex;gap:6px;margin-left:auto}
.tabs button{padding:6px 14px;border:1px solid var(--line);background:#fff;border-radius:8px;cursor:pointer;font:inherit}
.tabs button.on{background:var(--teal);color:#fff;border-color:var(--teal)}
.wrap{display:grid;grid-template-columns:minmax(340px,40%) 1fr;height:calc(100vh - 112px)}
#left{overflow:auto;border-right:1px solid var(--line);padding:8px 10px;position:relative}
#detail{overflow:auto;padding:18px 22px;background:var(--card)}
.row{padding:9px 12px;border:1px solid transparent;border-radius:10px;cursor:pointer;margin-bottom:3px}
.row:hover{background:#fff}.row.on{background:#fff;border-color:var(--line);box-shadow:0 1px 4px rgba(0,0,0,.05)}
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
.pending{color:var(--red)}.ok{color:var(--teal)}
.gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:8px}
.gal figure{margin:0}.gal img{width:100%;height:110px;object-fit:cover;border-radius:8px;border:1px solid var(--line);background:#eee}
.gal figcaption{font-size:11px;color:var(--muted);margin-top:3px;line-height:1.3}
.empty{color:var(--muted);padding:24px}
#map{position:absolute;inset:0;display:none;background:#f2f5f4}
#map.on{display:block}
#map svg{width:100%;height:100%;display:block;cursor:grab}
#map svg.drag{cursor:grabbing}
.land{fill:#e9eeea;stroke:#c9d4cf;stroke-width:.6}
.dist{fill:none;stroke:#b9c7c1;stroke-width:.35;stroke-dasharray:1.5 1.5}
.dot{cursor:pointer;stroke:#fff;stroke-width:.3}
.dotA{fill:#1f6f68}.dotB{fill:#b08a3e}.dotC{fill:#9a9a92}
.maplabel{font-size:9px;fill:#7d8c86;pointer-events:none}
.maplegend{position:absolute;left:12px;bottom:12px;background:rgba(255,253,248,.92);border:1px solid var(--line);border-radius:8px;padding:8px 11px;font-size:11.5px;color:var(--muted);line-height:1.7}
.maplegend i{display:inline-block;width:8px;height:8px;border-radius:99px;margin-right:5px}
.maptip{position:absolute;pointer-events:none;background:#223;color:#fff;font-size:11.5px;padding:3px 8px;border-radius:6px;display:none;z-index:9}
@media(max-width:860px){.wrap{grid-template-columns:1fr;height:auto}#left{border-right:0;border-bottom:1px solid var(--line);max-height:60vh}#detail{height:auto}#map{min-height:60vh;position:relative}}
</style></head><body>
<header>
  <h1>浙江文旅知识库 <span class="k" id="ver"></span></h1>
  <div class="stats" id="stats"></div>
  <div class="bar">
    <select id="fCity"><option value="">全部城市</option></select>
    <select id="fType"><option value="">全部类型</option></select>
    <select id="fTier"><option value="">全部分级</option><option value="A">A（≥4 叙事事实）</option><option value="B">B（≥2 事实）</option><option value="C">C（1 条名录）</option></select>
    <select id="fBasis"><option value="">全部依据</option><option value="narrative">叙事型</option><option value="row">名录行</option></select>
    <input type="search" id="q" placeholder="搜实体名 / 别名 / 区县 / 事实关键词">
    <div class="tabs"><button id="tabList" class="on">列表</button><button id="tabMap">地图</button></div>
  </div>
</header>
<div class="wrap">
  <div id="left">
    <div id="list"><div class="pager" id="pagerTop"></div><div id="rows"></div><div class="pager" id="pagerBottom"></div></div>
    <div id="map"><svg id="svg"></svg>
      <div class="maplegend" id="legend"></div><div class="maptip" id="tip"></div></div>
  </div>
  <div id="detail"><div class="empty">左侧选一个实体查看事实、来源核验与配图。</div></div>
</div>
<script>
const DATA = __DATA__;
const IMGS = __IMGS__;
const GEO = __GEO__;
const VERSION = __VER__;
const TOTAL_RECORDS = __RECS__;
const TIERS = __TIERS__;
const BASIS = __BASIS__;
const byId = Object.fromEntries(DATA.map(e=>[e.id,e]));
const $ = s=>document.querySelector(s);
const pageSize = 80; let page = 0, filtered = [], mapMode=false;

function fill(el, values){ values.forEach(v=>{const o=document.createElement('option');o.value=v;o.textContent=v;el.appendChild(o);}); }
fill($('#fCity'), [...new Set(DATA.map(e=>e.city))]);
fill($('#fType'), [...new Set(DATA.map(e=>e.type))].sort());
$('#ver').textContent = `v${VERSION} · ${DATA.length} 实体`;
$('#stats').innerHTML = `实体 <b>${DATA.length}</b> · 事实记录 <b>${TOTAL_RECORDS}</b> · ` +
  `分级 <b>A ${TIERS.A||0}</b> / <b>B ${TIERS.B||0}</b> / <b>C ${TIERS.C||0}</b> · ` +
  `叙事型 <b>${BASIS.narrative||0}</b>`;

function match(e,q){ if(!q) return true;
  const hay=[e.name,e.city,e.type,e.county||'',(e.aliases||[]).join(' '),e.cultural_significance||'',e.micro_drama_hook||'',(e.facts||[]).join(' '),(e.imagery||[]).join(' ')].join(' ').toLowerCase();
  return hay.includes(q.toLowerCase()); }
function typeName(t){return {scenic:'景区/景观',intangible:'非遗',cuisine:'美食',festival:'节庆',legend:'传说',person:'人物'}[t]||t;}
function esc(s){return String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}

function apply(){
  const c=$('#fCity').value,t=$('#fType').value,tier=$('#fTier').value,basis=$('#fBasis').value,q=$('#q').value.trim();
  filtered = DATA.filter(e=> (!c||e.city===c)&&(!t||e.type===t)&&(!tier||e.tier===tier)&&(!basis||e.basis===basis)&&match(e,q));
  page=0; if(mapMode) drawMap(); else render();
}

function render(){
  const start=page*pageSize, slice=filtered.slice(start,start+pageSize);
  $('#rows').innerHTML = slice.map(e=>`<div class="row" data-id="${e.id}">
    <div class="n">${esc(e.name)}<span class="badge t${e.tier||'C'}">${e.tier||'-'}</span>${e.images?`<span class="badge">图 ${e.images}</span>`:''}</div>
    <div class="m">${esc(e.city)}${e.county&&e.county!==e.city?' · '+esc(e.county):''} · ${esc(typeName(e.type))} · ${esc(e.level||'未标级')} · ${e.rec} 条事实</div>
  </div>`).join('') || '<div class="empty">没有匹配的实体。</div>';
  document.querySelectorAll('.row').forEach(r=>r.onclick=()=>{document.querySelectorAll('.row').forEach(x=>x.classList.remove('on'));r.classList.add('on');show(byId[r.dataset.id]);});
  const pages=Math.max(1,Math.ceil(filtered.length/pageSize));
  const nav=`<span>共 ${filtered.length} 条 · 第 ${page+1}/${pages} 页</span>
    <button ${page<=0?'disabled':''} data-p="-1">上一页</button><button ${page>=pages-1?'disabled':''} data-p="1">下一页</button>`;
  $('#pagerTop').innerHTML=nav; $('#pagerBottom').innerHTML=nav;
  document.querySelectorAll('.pager button').forEach(b=>b.onclick=()=>{page=Math.max(0,Math.min(pages-1,page+Number(b.dataset.p)));render();$('#left').scrollTop=0;});
}

function show(e){
  const imgs = IMGS[e.id]||[];
  $('#detail').innerHTML = `
    <h2>${esc(e.name)}</h2>
    <div class="k">${esc(e.city)}${e.county&&e.county!==e.city?' · '+esc(e.county):''} · ${esc(typeName(e.type))} · ${esc(e.level||'未标级')} ·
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

/* ---------- map ---------- */
const NS='http://www.w3.org/2000/svg';
const svg=$('#svg');
let view={x:0,y:0,k:1}, W=1000, H=760, projected=false;
const bounds=(()=>{let a=[999,999,-999,-999];const scan=rings=>rings.forEach(r=>r.forEach(p=>{a[0]=Math.min(a[0],p[0]);a[1]=Math.min(a[1],p[1]);a[2]=Math.max(a[2],p[0]);a[3]=Math.max(a[3],p[1]);}));
  GEO.cities.forEach(c=>scan(c.rings));return {minLon:a[0],minLat:a[1],maxLon:a[2],maxLat:a[3]};})();
const ky = H/(bounds.maxLat-bounds.minLat);
function proj(lon,lat){return [(lon-bounds.minLon)*ky*0.92, (bounds.maxLat-lat)*ky];}
function pathOf(rings){return rings.map(r=>'M'+r.map(p=>{const [x,y]=proj(p[0],p[1]);return x.toFixed(1)+','+y.toFixed(1);}).join('L')+'Z').join('');}

function hash(id){let h=0;for(let i=0;i<id.length;i++)h=(h*31+id.charCodeAt(i))>>>0;return h;}

function drawMap(){
  if(!projected){ initMap(); projected=true; }
  const g=svg.querySelector('#dots'); if(!g) return;
  g.innerHTML='';
  const frag=document.createDocumentFragment();
  const shown=filtered.slice(0,4000);
  shown.forEach(e=>{
    const p=GEO.points[e.id]; if(!p) return;
    let [x,y]=proj(p.xy[0],p.xy[1]);
    const h=hash(e.id);
    if(p.p==='city'){ const a=(h%360)*Math.PI/180, r=4+(h%90)/4; x+=Math.cos(a)*r; y+=Math.sin(a)*r; }
    else { x+=(h%7-3)*0.9; y+=((h>>3)%7-3)*0.9; }
    const c=document.createElementNS(NS,'circle');
    c.setAttribute('cx',x.toFixed(1)); c.setAttribute('cy',y.toFixed(1));
    c.setAttribute('r', (e.tier==='A'?3.1:e.tier==='B'?2.1:1.6));
    c.setAttribute('class','dot dot'+(e.tier||'C'));
    c.setAttribute('data-id',e.id);
    const t=document.createElementNS(NS,'title'); t.textContent=`${e.name} · ${e.city} · ${e.tier}级`;
    c.appendChild(t);
    frag.appendChild(c);
  });
  g.appendChild(frag);
  g.querySelectorAll('.dot').forEach(d=>d.onclick=ev=>{ev.stopPropagation();show(byId[d.dataset.id]);});
  const legend=$('#legend');
  legend.innerHTML=`<div><i style="background:#1f6f68"></i>A ${filtered.filter(e=>e.tier==='A').length} 个</div>
    <div><i style="background:#b08a3e"></i>B ${filtered.filter(e=>e.tier==='B').length} 个</div>
    <div><i style="background:#9a9a92"></i>C ${filtered.filter(e=>e.tier==='C').length} 个</div>
    <div style="margin-top:4px">区县精度 ${Object.values(GEO.points).filter(p=>p.p==='district').length} 个，其余按城市中心散布</div>
    <div style="margin-top:2px;font-size:10.5px">边界：阿里云 DataV（简化示意，非测绘用途）</div>`;
}

function initMap(){
  svg.setAttribute('viewBox',`0 0 ${(bounds.maxLon-bounds.minLon)*ky*0.92} ${H}`);
  const land=document.createElementNS(NS,'g'); land.setAttribute('id','land');
  GEO.cities.forEach(c=>{const p=document.createElementNS(NS,'path');p.setAttribute('d',pathOf(c.rings));p.setAttribute('class','land');land.appendChild(p);});
  svg.appendChild(land);
  const dist=document.createElementNS(NS,'g');
  GEO.districts.forEach(d=>{const p=document.createElementNS(NS,'path');p.setAttribute('d',pathOf(d.rings));p.setAttribute('class','dist');dist.appendChild(p);});
  svg.appendChild(dist);
  const labels=document.createElementNS(NS,'g');
  GEO.cities.forEach(c=>{const [x,y]=proj(c.centroid[0],c.centroid[1]);const t=document.createElementNS(NS,'text');t.setAttribute('x',x.toFixed(0));t.setAttribute('y',(y-6).toFixed(0));t.setAttribute('class','maplabel');t.setAttribute('text-anchor','middle');t.textContent=c.name.replace('市','');labels.appendChild(t);});
  svg.appendChild(labels);
  const dots=document.createElementNS(NS,'g'); dots.setAttribute('id','dots'); svg.appendChild(dots);

  let drag=null;
  svg.addEventListener('mousedown',e=>{drag={x:e.clientX,y:e.clientY,vb:svg.viewBox.baseVal};svg.classList.add('drag');});
  window.addEventListener('mouseup',()=>{drag=null;svg.classList.remove('drag');});
  svg.addEventListener('mousemove',e=>{if(!drag)return;const dx=(e.clientX-drag.x)*(drag.vb.width/svg.clientWidth),dy=(e.clientY-drag.y)*(drag.vb.height/svg.clientHeight);
    svg.setAttribute('viewBox',`${drag.vb.x-dx} ${drag.vb.y-dy} ${drag.vb.width} ${drag.vb.height}`);});
  svg.addEventListener('wheel',e=>{e.preventDefault();const vb=svg.viewBox.baseVal;const f=e.deltaY>0?1.15:0.87;
    const nw=Math.min((bounds.maxLon-bounds.minLon)*ky*0.92*1.4,Math.max(80,vb.width*f)),nh=nw*vb.height/vb.width;
    const mx=vb.x+vb.width*0.5, my=vb.y+vb.height*0.5;
    svg.setAttribute('viewBox',`${mx-nw/2} ${my-nh/2} ${nw} ${nh}`);},{passive:false});
}

$('#tabList').onclick=()=>{mapMode=false;$('#tabList').classList.add('on');$('#tabMap').classList.remove('on');$('#list').style.display='block';$('#map').classList.remove('on');render();};
$('#tabMap').onclick=()=>{mapMode=true;$('#tabMap').classList.add('on');$('#tabList').classList.remove('on');$('#list').style.display='none';$('#map').classList.add('on');drawMap();};
$('#fCity').onchange=$('#fType').onchange=$('#fTier').onchange=$('#fBasis').onchange=apply;
let timer; $('#q').oninput=()=>{clearTimeout(timer);timer=setTimeout(apply,150);};
apply();
</script></body></html>"""


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    meta = json.loads((KB / "_meta.json").read_text(encoding="utf-8"))
    geo = json.loads(GEO.read_text(encoding="utf-8")) if GEO.exists() else {"districts": [], "cities": [], "points": {}}
    entities, recs, tiers, basis = [], 0, Counter(), Counter()
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in d["entities"]:
            records = []
            for r in e.get("fact_records") or []:
                records.append({
                    "quote": (r.get("evidence_quote") or "")[:220],
                    "url": r.get("source_url") or "",
                    "publisher": r.get("source_publisher") or "",
                    "type": r.get("fact_type") or "",
                    "pending": "待核" in (r.get("license_status") or ""),
                    "weak": bool(r.get("quote_weak")),
                    "note": (r.get("notes") or "")[:120],
                })
            recs += len(records)
            tiers[e.get("coverage_tier") or "-"] += 1
            basis[e.get("fact_basis") or "-"] += 1
            pt = geo["points"].get(e["id"]) or {}
            entities.append({
                "id": e["id"], "name": e["name"], "city": d["city"],
                "county": pt.get("county") or "",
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

    # 图片索引按实体名记录，但页面按实体 id 查图；这里把 name/city 映射回 id，
    # 优先用索引里的 entity_id（XHS 参考图那批为空）。
    by_name, by_city_name = {}, {}
    for e in entities:
        by_name.setdefault(e["name"], e["id"])
        by_city_name[(e["city"], e["name"])] = e["id"]
    imgs = {}
    if IMG_INDEX.exists():
        for r in json.loads(IMG_INDEX.read_text(encoding="utf-8")):
            f = r.get("file") or ""
            if not f:
                continue
            eid = r.get("entity_id") or by_city_name.get((r.get("city"), r.get("entity"))) \
                or by_name.get(r.get("entity"))
            if not eid:
                continue
            imgs.setdefault(eid, []).append({
                "file": "../" + f.replace("\\", "/"),
                "w": r.get("width"), "h": r.get("height"),
                "license": r.get("license") or "",
                "review": bool(r.get("license_review")),
            })
    for e in entities:
        e["images"] = len(imgs.get(e["id"], []))

    payload = (TEMPLATE
               .replace("__DATA__", json.dumps(entities, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
               .replace("__IMGS__", json.dumps(imgs, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
               .replace("__GEO__", json.dumps(geo, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
               .replace("__VER__", json.dumps(str(meta.get("version", ""))))
               .replace("__RECS__", str(recs))
               .replace("__TIERS__", json.dumps(dict(tiers)))
               .replace("__BASIS__", json.dumps(dict(basis))))
    OUT.write_text(payload, encoding="utf-8")
    print("entities", len(entities), "records", recs, "tiers", dict(tiers), "geo",
          len(geo.get("points", {})), "->", OUT, f"{OUT.stat().st_size/1024/1024:.1f} MB")


if __name__ == "__main__":
    main()
