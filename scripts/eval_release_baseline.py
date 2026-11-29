"""Reproduce the local script comparison without cloud calls or production data."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.providers.offline import OfflineLLMProvider
from backend.app.services import knowledge
from backend.app.services.shot_detail import plan_detail_durations


BRIEFS = (
    ("杭州", "西湖", "西湖六景", "宋韵"),
    ("绍兴", "兰亭", "曲水与墨香", "书法"),
    ("宁波", "天一阁", "一把锁与一座藏书楼", "藏书文化"),
)
ROLES = ("opening", "subject", "detail", "closing")


def create_script(provider: OfflineLLMProvider, brief: dict, mode: str) -> tuple[list[dict], dict]:
    if mode == "direct":
        return provider.generate(brief["theme"], brief).data["shots"], {}
    candidates = provider.candidates(brief).data["candidates"]
    selected = []
    for role in ROLES:
        candidate = next(row for row in candidates if row["role"] == role)
        selected.append({**candidate, "candidate_id": candidate["id"]})
    outcome = provider.detail({
        "task_input": brief, "selected": selected, "style_ctx": brief,
        "per_shot_seconds": plan_detail_durations([row["duration_hint"] for row in selected], brief["duration"]),
    })
    return outcome["shots"], outcome["gate"]


def run() -> dict:
    provider = OfflineLLMProvider()
    results = []
    for city, landmark, theme, culture in BRIEFS:
        brief = {"city": city, "landmark": landmark, "theme": theme, "culture": culture,
                 "duration": 30, "shot_count": 4, "style": "诗意纪实"}
        for mode in ("direct", "explore"):
            for inject in (False, True):
                start = perf_counter()
                with ExitStack() as stack:
                    if not inject:
                        for name, empty in (("resolve_entity", None), ("topic_entities", [])):
                            stack.enter_context(patch.object(knowledge, name, return_value=empty))
                    shots, gate = create_script(provider, brief, mode)
                seconds = perf_counter() - start
                for shot in shots:
                    shot["fact_evidence"] = knowledge.narration_evidence(city, shot["narration"])
                results.append({
                    "brief": brief, "mode": mode, "knowledge_injection": inject, "seconds": round(seconds, 4),
                    "script_structure_ok": len(shots) == brief["shot_count"]
                    and all(shot["narration"] and shot["visual_prompt"] and shot["subtitle"] == shot["narration"] for shot in shots),
                    "evidence_matched_shots": sum(bool(shot["fact_evidence"]) for shot in shots),
                    "unique_source_facts": len({fact["fact_record_id"] for shot in shots for fact in shot["fact_evidence"]}),
                    "shots": shots, "detail_gate": gate,
                })
    return {
        "provider": provider.name, "model": provider.model,
        "scope": "离线脚本预览，不含画面、渲染或人工事实评定；证据匹配只统计可逐条定位的原句",
        "samples": len(results), "p50_script_seconds": median(item["seconds"] for item in results),
        "structure_passes": sum(item["script_structure_ok"] for item in results),
        "cost_status": "local-no-external-charge", "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "runtime-eval" / "release-text-baseline.json")
    args = parser.parse_args()
    report = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{report['structure_passes']}/{report['samples']} 条脚本结构通过，报告 {args.out}")


if __name__ == "__main__":
    main()
