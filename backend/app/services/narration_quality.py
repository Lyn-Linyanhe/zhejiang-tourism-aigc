"""旁白质量检查：事实密度与跨镜重复。

文旅短片的主线是风光、现场感和人的感受，事实是插叙。知识库注入很容易把
模型推成“每镜一条年份/荣誉”的百科词条，所以在生成门里加一层确定性检查：

- 全片事实句超过上限时，只回炉含事实的镜头；
- 同一事实短语跨镜重复时，回炉涉及的镜头。

检查只看旁白，不看 visual_prompt；它不替代 knowledge 的来源校验。
"""

from __future__ import annotations

import difflib
import re
from typing import Any

# 一个句子只要出现这些标记，就按“事实句”计数。指标偏保守：宁可把
# “南宋题名”这类背景句算进去，也不放过“2011 年列入世界遗产”这种硬事实。
FACT_MARKER = re.compile(
    r"(?:\d{3,4}\s*年|公元|始建于|得名于|列入|入选|始于|疏浚|御题|"
    r"南宋|北宋|唐代|宋代|元代|明代|清代)"
)
SENTENCE_RE = re.compile(r"[。！？!?]+")


def fact_sentences(text: str) -> list[str]:
    return [
        sentence.strip()
        for sentence in SENTENCE_RE.split(str(text or ""))
        if sentence.strip() and FACT_MARKER.search(sentence)
    ]


def fact_count(text: str) -> int:
    return len(fact_sentences(text))


def repeated_fact_phrases(shots: list[dict[str, Any]], size: int = 4) -> dict[str, list[str]]:
    """Return the longest shared phrases (>= size chars) in fact sentences.

    Comparing n-grams would report every 4-char window of the same overlap
    ("南宋题名", "宋题名的", "题名的十"...). Find the longest common substring
    per sentence pair instead, then drop phrases contained in a longer one.
    """
    entries = [
        (str(shot.get("id") or ""), sentence)
        for shot in shots
        for sentence in fact_sentences(str(shot.get("narration") or ""))
    ]
    found: dict[str, set[str]] = {}
    for index, (left_id, left) in enumerate(entries):
        for right_id, right in entries[index + 1:]:
            if left_id == right_id:
                continue
            match = difflib.SequenceMatcher(None, left, right, autojunk=False).find_longest_match(
                0, len(left), 0, len(right)
            )
            if match.size < size:
                continue
            phrase = left[match.a:match.a + match.size].strip()
            if phrase:
                found.setdefault(phrase, set()).update((left_id, right_id))
    kept: dict[str, list[str]] = {}
    for phrase in sorted(found, key=len, reverse=True):
        if any(phrase != longer and phrase in longer for longer in kept):
            continue
        kept[phrase] = sorted(found[phrase])
    return kept


def narration_issues(
    shots: list[dict[str, Any]], *, max_facts: int = 2
) -> dict[str, list[str]]:
    """Per-shot issues for fact density and repeated fact phrases.

    A script-level overrun is attached to every fact-bearing shot so the existing
    selective-rewrite loop knows which shots to send back. Shots without facts
    are left alone.
    """
    issues: dict[str, list[str]] = {
        str(shot.get("id") or ""): [] for shot in shots
    }
    counts = {
        str(shot.get("id") or ""): fact_count(str(shot.get("narration") or ""))
        for shot in shots
    }
    total = sum(counts.values())
    if total > max_facts:
        for shot_id, count in counts.items():
            if count:
                issues[shot_id].append(
                    f"全片旁白事实 {total} 条，超过上限 {max_facts} 条；"
                    "请把部分镜头改为画面、动作或声音叙述，最多保留 1–2 条事实"
                )
    for gram, shot_ids in repeated_fact_phrases(shots).items():
        for shot_id in shot_ids:
            issues[shot_id].append(
                f"旁白与其他镜头重复使用事实短语「{gram}」，请换表达或删去重复信息"
            )
    return {shot_id: items for shot_id, items in issues.items() if items}
