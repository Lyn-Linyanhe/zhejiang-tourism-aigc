# -*- coding: utf-8 -*-
"""Build entity coordinates for the map view (district centroids + simplified bounds).

Matches each KB entity's `location` text against Zhejiang district/county names
(longest match wins); falls back to the city centroid. Polygons are simplified
(RDP, ~1 km) and rounded to 3 decimals so the offline HTML stays small.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data_zhejiang_kb"
GEO = ROOT / "runtime/_geo"
OUT = ROOT / "runtime/_kb_geo.json"
CITY_FILES = ["330100", "330200", "330300", "330400", "330500", "330600",
              "330700", "330800", "330900", "331000", "331100"]


def rdp(points: list[list[float]], eps: float) -> list[list[float]]:
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dmax, idx = 0.0, 0
    for i in range(1, len(points) - 1):
        x0, y0 = points[i]
        den = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        d = abs((x2 - x1) * (y1 - y0) - (x1 - x0) * (y2 - y1)) / den if den else 0.0
        if d > dmax:
            dmax, idx = d, i
    if dmax > eps:
        return rdp(points[: idx + 1], eps)[:-1] + rdp(points[idx:], eps)
    return [points[0], points[-1]]


def rings(geom: dict) -> list[list[list[float]]]:
    out = []
    if geom["type"] == "Polygon":
        polys = [geom["coordinates"]]
    else:
        polys = geom["coordinates"]
    for poly in polys:
        for ring in poly:
            simplified = rdp([list(p) for p in ring], 0.008)
            if len(simplified) < 4:
                continue
            out.append([[round(p[0], 3), round(p[1], 3)] for p in simplified])
    return out


def _ring_center(geom: dict) -> list[float]:
    ring = geom["coordinates"][0] if geom["type"] == "Polygon" else geom["coordinates"][0][0]
    xs = [p[0] for p in ring]; ys = [p[1] for p in ring]
    return [sum(xs) / len(xs), sum(ys) / len(ys)]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    districts, cities = [], []
    for code in CITY_FILES:
        d = json.loads((GEO / f"{code}.json").read_text(encoding="utf-8"))
        for f in d["features"]:
            p = f["properties"]
            cen = p.get("centroid") or p.get("center") or _ring_center(f["geometry"])
            item = {
                "name": p.get("name"), "adcode": p.get("adcode"),
                "centroid": [round(cen[0], 3), round(cen[1], 3)],
                "city": code, "rings": rings(f["geometry"]),
            }
            districts.append(item)
    top = json.loads((GEO / "330000.json").read_text(encoding="utf-8"))
    for f in top["features"]:
        p = f["properties"]
        cen = p.get("centroid") or p.get("center") or _ring_center(f["geometry"])
        cities.append({
            "name": p.get("name"),
            "centroid": [round(cen[0], 3), round(cen[1], 3)],
            "rings": rings(f["geometry"]),
        })

    # 名称匹配：先长后短，避免「上城区」被「城区」误配
    names = sorted({d["name"] for d in districts if d["name"]}, key=len, reverse=True)
    centroid = {d["name"]: d["centroid"] for d in districts}
    city_centroid = {c["name"]: c["centroid"] for c in cities}
    points = {}
    stats = {"district": 0, "city": 0, "none": 0}
    for f in sorted(p for p in KB.glob("*.json") if not p.name.startswith("_")):
        d = json.loads(f.read_text(encoding="utf-8"))
        city = d["city"]
        for e in d["entities"]:
            loc = (e.get("location") or "") + " " + e["name"]
            hit = next((n for n in names if n in loc), "")
            if hit:
                points[e["id"]] = {"xy": centroid[hit], "county": hit, "p": "district"}
                stats["district"] += 1
            elif city + "市" in city_centroid:
                points[e["id"]] = {"xy": city_centroid[city + "市"], "county": city, "p": "city"}
                stats["city"] += 1
            else:
                stats["none"] += 1
    OUT.write_text(json.dumps({"districts": districts, "cities": cities, "points": points},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("districts", len(districts), "cities", len(cities), "points", len(points), stats,
          f"{OUT.stat().st_size/1024:.0f} KB")


if __name__ == "__main__":
    main()
