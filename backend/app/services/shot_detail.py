"""逐镜详述：把用户选中的候选升级为"详尽齐全"的结构化画面规格 + 连贯旁白。

与候选池的分工：
- 候选池回答"拍什么方向"，粒度是大方向 + 2–4 个锚点；
- 详述回答"这一镜具体长什么样"，粒度是五要素齐全的结构化规格。

校验门是本模块的重点：字段完整、锚点继承、五要素、内部自洽（时段↔光线）、
长度预算、禁词、事实溯源、旁白连贯，逐条对应提示词里的硬约束。不合格时
**只把出问题的镜头打回重写**，不动已合格的镜头——收敛快、成本低。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .consistency import framing_spec, missing_visual_prompt_elements, visual_prompt_elements
from .copy_quality import format_banned_terms_summary, scan_text
from .narration_quality import narration_issues

# —— 长度预算 ——
# 正文（visual_prompt）：低于下限说明"又是一句话"，高于上限会被生成模型摊薄。
BODY_MIN_CHARS = 110
BODY_MAX_CHARS = 180
# 组合后完整 prompt（正文 + 风格前缀 + 主体锁定 + 生成约束）。实测无上限时
# 会到 300+ 且信息密度下降，这里两头都拦。
COMPOSED_MIN_CHARS = 220
COMPOSED_MAX_CHARS = 340

DETAIL_REWRITE_ATTEMPTS = 2

MIN_SUBJECT_DETAILS = 2
MAX_SUBJECT_DETAILS = 4
MIN_MUST_INCLUDE = 3
MAX_MUST_INCLUDE = 5
MIN_MUST_AVOID = 2
MAX_MUST_AVOID = 5

ROLE_KEYS = ("opening", "subject", "detail", "person", "closing")
TIMES = ("清晨", "正午", "黄昏", "夜")
SIZES = ("远景", "全景", "中景", "近景", "特写")

# 时段与光线的自洽表：某时段下允许出现的光线关键词。
LIGHT_COMPAT: dict[str, tuple[str, ...]] = {
    "清晨": ("晨", "低角度", "散射", "柔", "薄雾", "冷", "逆光", "侧光", "朝", "微光", "自然"),
    "正午": ("顶光", "硬光", "强烈", "直射", "高对比", "短影", "烈日", "明亮", "日光"),
    "黄昏": ("夕", "暖", "侧光", "逆光", "低角度", "金色", "长影", "落日", "暮", "余晖"),
    "夜": ("夜", "月光", "灯", "低照度", "暗", "蓝调", "暖光点", "霓虹", "烛", "火光"),
}
# 明显冲突的组合：出现即判不自洽。
LIGHT_CONFLICTS: dict[str, tuple[str, ...]] = {
    "清晨": ("顶光", "正午阳光", "强烈直射"),
    "正午": ("夜色", "月光", "夕照", "黄昏"),
    "黄昏": ("正午", "顶光", "晨雾未散"),
    "夜": ("正午", "顶光", "强烈直射", "晨光"),
}

DETAIL_SCHEMA = (
    '{"title":"string","summary":"string","cta":"string",'
    '"shots":[{"candidate_id":"c1","duration_sec":5,'
    '"subject":{"name":"","material":"","details":["2-4条"],"scale":""},'
    '"environment":{"place":"","season":"","weather":"","time":"清晨|正午|黄昏|夜"},'
    '"lighting":{"direction":"","quality":"","contrast":"低|中|高"},'
    '"composition":{"shot_size":"远景|全景|中景|近景|特写","angle":"","framing":"","negative_space":""},'
    '"palette":{"temperature":"冷|中性|暖","dominant":["主色1","主色2"]},'
    '"motion":{"in_frame":["1-3条画面内动态"],"camera":"静止|缓慢推近|缓慢拉远|横向平移"},'
    '"must_include":["3-5条"],"must_avoid":["2-5条"],'
    '"search_queries":["1-3条英文检索词"],'
    '"continuity":{"same_subject":true,"same_palette":true,"relation_to_prev":""},'
    f'"visual_prompt":"正文{BODY_MIN_CHARS}-{BODY_MAX_CHARS}字","narration":"string","subtitle":"string"}}]'
    + "}"
)


def build_detail_instruction(
    *,
    selected: list[dict[str, Any]],
    task_input: dict[str, Any],
    knowledge_context: str,
    narration_budget: dict[str, float],
    per_shot_seconds: list[float],
) -> str:
    """详述指令：逐镜给候选信息与配额，要求输出结构化规格 + 连贯旁白。"""
    payload = json.dumps(selected, ensure_ascii=False)
    durations = "、".join(f"{value:.1f}" for value in per_shot_seconds)
    city = str(task_input.get("city") or "未指定")
    landmark = str(task_input.get("landmark") or "未指定")
    theme = str(task_input.get("theme") or "未指定")
    culture = str(task_input.get("culture") or "").strip()
    festival = str(task_input.get("festival") or "").strip()
    style = str(task_input.get("style") or "未指定")
    audience = str(task_input.get("audience") or "未指定")
    custom_brief = str(task_input.get("custom_brief") or "").strip()
    subject_lock = str(task_input.get("subject_lock") or "").strip()
    framing = framing_spec(task_input)
    total_chars = int(narration_budget["total_chars"])
    floor = int(narration_budget["per_shot_floor"])
    cap = int(narration_budget["per_shot_chars"])
    max_facts = 2 if total_chars <= 260 else 3
    extra_lines = "".join(
        part
        for part in (
            f"文化线索：{culture}；" if culture else "",
            f"节庆节点：{festival}；" if festival else "",
            f"\n全片主体锁定：{subject_lock}（每镜均需保持同一主体外观、材质与标志性细节）。" if subject_lock else "",
            f"\n用户补充要求：{custom_brief}。" if custom_brief else "",
        )
    )
    return (
        "为已选定的镜头写「可直接发给生成模型」的完整画面规格，并按用户选择的顺序写连贯旁白。\n"
        f"创作主题：城市={city}；核心地标={landmark}；主题={theme}；{extra_lines}\n"
        f"全片风格：{style}；受众：{audience}；画幅与构图：{framing['composition']}（{framing['ratio']}）；"
        f"镜头数 {len(selected)}，各镜时长依次为 {durations} 秒（旁白按此时长写）。\n"
        f"用户选择的镜头（顺序即成片顺序）：{payload}\n\n"
        "必须遵守（任何一条不满足都会被打回重写）：\n"
        "1. 继承锚点：每镜的 must_include 必须包含该候选 imagery 的全部锚点，"
        f"再补 1–2 个本镜特有的具体细节；总数 {MIN_MUST_INCLUDE}–{MAX_MUST_INCLUDE} 条。\n"
        f"2. 五要素齐全：主体（材质+痕迹，details {MIN_SUBJECT_DETAILS}–{MAX_SUBJECT_DETAILS} 条）、"
        "环境光线（时段+光源方向）、构图（景别+机位+主体在画面中的位置+留白）、"
        "色彩（色温+两个主色）、画面内动态。缺任何一项即为不合格。\n"
        "3. 具体到能拍：写「青灰石栏内侧的缺口和雨水冲出的浅槽」，不写「古老的石桥」；"
        "写「雾贴着水面缓慢向东流」，不写「雾气缭绕」。\n"
        "4. 时段与光线自洽：清晨配低角度散射光，正午配顶光硬光，黄昏配暖侧光，夜配低照度与灯光；"
        "不得出现「夜」配「正午顶光」这类矛盾。\n"
        "5. 色彩全片统一：所有镜头同一色温基调，只允许因时段产生的合理偏移（palette.temperature）。\n"
        "6. 画面内不得出现文字、水印、logo、字幕（字幕后期烧录）；must_avoid 要写本镜特有的风险项。\n"
        f"7. 事实只用给定资料：年代、数字、工艺名必须有来源；全片最多 1–{max_facts} 条事实，"
        "放在最需要解释画面的镜头，不要每镜都写年代、荣誉称号；不确定就不写。\n"
        f"8. visual_prompt 是 {BODY_MIN_CHARS}–{BODY_MAX_CHARS} 字的连续中文描述，"
        f"体现 {framing['composition']}，按 主体→环境光线→构图→色彩→画面内动态（来自 motion.in_frame）顺序写，"
        "不要分点、不要标题，也不要把镜头推拉摇移写进正文（运镜单独填在 motion.camera）。"
        "同时提供 1–3 条英文图库检索词 search_queries（地名+景观/动作）。\n"
        f"9. 旁白按顺序连读成一篇：每镜 {floor}–{cap} 字（含标点，这是硬上限，超了直接不合格），"
        f"全片总字数不超过 {total_chars} 字。每镜最多两个分句："
        "第一句 6–8 字，只写画面里看得见的一个景物或动作；"
        "第二句 5–7 字，补一个声音、材质或人的反应；写完数字数，超了就删形容词，"
        "不要加第三句。例如「雾锁断桥，石栏还湿着。」。"
        "subtitle 与 narration 逐字对应。"
        "旁白以画面、动作、声音和人的感受为主，事实是插叙，不是每镜的结尾；"
        "不要每镜写成一个独立知识点。\n"
        f"10. 禁用 AI 腔：{format_banned_terms_summary()}。\n"
        f"{knowledge_context}\n"
        "只输出 JSON，不要 Markdown，不要解释。结构必须符合："
        f"{DETAIL_SCHEMA}"
    )


@dataclass
class DetailGateResult:
    problems: list[str]
    per_shot: dict[str, list[str]]
    composed_lengths: dict[str, int]

    @property
    def ok(self) -> bool:
        return not self.problems


def _text(value: Any) -> str:
    return str(value or "").strip()


def _caption_key(value: Any) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", str(value or "")).casefold()


def _require(obj: dict[str, Any], *keys: str) -> list[str]:
    return [key for key in keys if not _text(obj.get(key))]


def normalize_detail(
    payload: dict[str, Any],
    *,
    selected: list[dict[str, Any]],
    per_shot_seconds: list[float],
) -> list[dict[str, Any]]:
    """把模型输出归一化为按选择顺序排列的镜头规格列表。

    数量不符或 candidate_id 对不上直接抛错（结构性问题没法靠补默认值救）；
    字段级缺失保留空值，交给 validate_detail 精确报出。
    """
    items = payload.get("shots")
    if not isinstance(items, list) or len(items) != len(selected):
        count = len(items) if isinstance(items, list) else 0
        raise RuntimeError(f"详述返回 {count} 个镜头，应为 {len(selected)} 个")
    expected_ids = [str(row["candidate_id"]) for row in selected]
    by_candidate: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            raise RuntimeError("详述返回的镜头不是对象")
        key = str(item.get("candidate_id") or "").strip()
        if key not in expected_ids:
            raise RuntimeError(f"详述返回了未选择的候选：{key}")
        if key in by_candidate:
            raise RuntimeError(f"详述重复返回候选 {key}")
        by_candidate[key] = item
    shots: list[dict[str, Any]] = []
    for index, (row, seconds) in enumerate(zip(selected, per_shot_seconds), start=1):
        item = by_candidate[str(row["candidate_id"])]
        sections = ("subject", "environment", "lighting", "composition", "palette", "motion", "continuity")
        spec = {key: dict(item[key]) if isinstance(item.get(key), dict) else {} for key in sections}
        if isinstance(item.get("continuity"), str):
            spec["continuity"]["relation_to_prev"] = _text(item["continuity"])
        include = item.get("must_include")
        avoid = item.get("must_avoid")
        queries = item.get("search_queries")
        shots.append(
            {
                "id": f"shot_{index}",
                "order": index,
                "candidate_id": str(row["candidate_id"]),
                "duration_sec": round(float(seconds), 3),
                "title": _text(item.get("title")) or _text(row.get("title")) or f"镜头{index}",
                "visual_prompt": _text(item.get("visual_prompt")),
                "narration": _text(item.get("narration")),
                "subtitle": _text(item.get("subtitle")),
                "prompt_spec": spec,
                "intent_anchors": [
                    _text(anchor) for anchor in (include if isinstance(include, list) else []) if _text(anchor)
                ],
                "must_avoid": [
                    _text(anchor) for anchor in (avoid if isinstance(avoid, list) else []) if _text(anchor)
                ],
                "search_queries": [
                    _text(query) for query in (queries if isinstance(queries, list) else []) if _text(query)
                ][:3],
            }
        )
    return shots


def validate_detail(
    shots: list[dict[str, Any]],
    *,
    selected: list[dict[str, Any]],
    theme: str = "",
    city: str = "",
    narration_budget: dict[str, float],
    composed: dict[str, str] | None = None,
) -> DetailGateResult:
    """全套校验门。返回逐镜问题与汇总问题，composed 传入组合后的 prompt 以查长度。"""
    per_shot: dict[str, list[str]] = {}
    composed_lengths: dict[str, int] = {}
    floor = int(narration_budget["per_shot_floor"])
    cap = int(narration_budget["per_shot_chars"])
    candidate_by_id = {str(row["candidate_id"]): row for row in selected}
    for shot in shots:
        issues: list[str] = []
        candidate = candidate_by_id.get(str(shot.get("candidate_id")), {})
        spec = shot.get("prompt_spec") or {}
        subject = spec.get("subject") or {}
        environment = spec.get("environment") or {}
        lighting = spec.get("lighting") or {}
        composition = spec.get("composition") or {}
        palette = spec.get("palette") or {}
        motion = spec.get("motion") or {}
        continuity = spec.get("continuity") or {}
        body = str(shot.get("visual_prompt") or "")
        # 1. 字段完整
        for label, missing in (
            ("主体", _require(subject, "name", "material", "scale")),
            ("环境", _require(environment, "place", "season", "weather", "time")),
            ("光线", _require(lighting, "direction", "quality", "contrast")),
            ("构图", _require(composition, "shot_size", "angle", "framing", "negative_space")),
            ("色彩", _require(palette, "temperature")),
            ("动态", _require(motion, "camera")),
        ):
            if missing:
                issues.append(f"{label}缺字段：{'/'.join(missing)}")
        details = [str(value).strip() for value in (subject.get("details") or []) if str(value).strip()]
        if not (MIN_SUBJECT_DETAILS <= len(details) <= MAX_SUBJECT_DETAILS):
            issues.append(
                f"subject.details 应为 {MIN_SUBJECT_DETAILS}–{MAX_SUBJECT_DETAILS} 条，实际 {len(details)} 条"
            )
        dominant = [str(value).strip() for value in (palette.get("dominant") or []) if str(value).strip()]
        if len(dominant) < 2:
            issues.append("palette.dominant 至少两个主色")
        in_frame = [str(value).strip() for value in (motion.get("in_frame") or []) if str(value).strip()]
        if not in_frame:
            issues.append("motion.in_frame 至少一条画面内动态")
        if str(environment.get("time") or "") and environment["time"] not in TIMES:
            issues.append(f"environment.time 必须是 {'/'.join(TIMES)}")
        if str(composition.get("shot_size") or "") and composition["shot_size"] not in SIZES:
            issues.append(f"composition.shot_size 必须是 {'/'.join(SIZES)}")
        shot_size_val = _text(composition.get("shot_size"))
        if shot_size_val in SIZES and body and shot_size_val not in body:
            conflicting_sizes = [other for other in SIZES if other != shot_size_val and other in body]
            if conflicting_sizes:
                issues.append(
                    f"composition.shot_size 为「{shot_size_val}」，但 visual_prompt 写了「{'/'.join(conflicting_sizes)}」"
                )
        # 2. 锚点继承
        anchors = [str(value) for value in (shot.get("intent_anchors") or [])]
        for imagery in candidate.get("imagery") or []:
            if imagery not in anchors:
                issues.append(f"未继承候选锚点「{imagery}」")
        if not (MIN_MUST_INCLUDE <= len(anchors) <= MAX_MUST_INCLUDE):
            issues.append(
                f"must_include 应为 {MIN_MUST_INCLUDE}–{MAX_MUST_INCLUDE} 条，实际 {len(anchors)} 条"
            )
        avoid = [str(value) for value in (shot.get("must_avoid") or [])]
        if not (MIN_MUST_AVOID <= len(avoid) <= MAX_MUST_AVOID):
            issues.append(
                f"must_avoid 应为 {MIN_MUST_AVOID}–{MAX_MUST_AVOID} 条，实际 {len(avoid)} 条"
            )
        # 3. 五要素与正文长度
        if not visual_prompt_elements(body)["subject"]:
            issues.append("visual_prompt 为空")
        else:
            missing = missing_visual_prompt_elements(body)
            if missing:
                issues.append("visual_prompt 缺要素：" + "、".join(missing))
            if len(body) < BODY_MIN_CHARS:
                issues.append(f"visual_prompt 只有 {len(body)} 字，低于 {BODY_MIN_CHARS} 字（不够详尽）")
            if len(body) > BODY_MAX_CHARS:
                issues.append(f"visual_prompt {len(body)} 字，超过 {BODY_MAX_CHARS} 字")
        # 4. 时段↔光线自洽
        time_value = str(environment.get("time") or "")
        light_blob = f"{lighting.get('direction','')}{lighting.get('quality','')}{lighting.get('contrast','')}"
        had_conflict = False
        for conflict in LIGHT_CONFLICTS.get(time_value, ()):
            if conflict in light_blob:
                issues.append(f"时段「{time_value}」与光线「{conflict}」矛盾")
                had_conflict = True
        if not had_conflict and time_value in LIGHT_COMPAT and light_blob.strip():
            compat_terms = LIGHT_COMPAT[time_value]
            if not any(term in light_blob for term in compat_terms):
                issues.append(
                    f"时段「{time_value}」缺少匹配的光线描述（建议体现 {'/'.join(compat_terms[:4])} 等特征）"
                )
        # 5. 地点与城市
        place = str(environment.get("place") or "")
        if city and (place or str(candidate.get("place") or "").strip()):
            from .knowledge import place_matches_city

            if not place_matches_city(city, place, str(candidate.get("place") or "")):
                issues.append(f"地点「{place}」不在所选城市 {city}")
        # 6. 禁词（旁白/字幕/正文）
        for label, value in (("旁白", shot.get("narration")), ("字幕", shot.get("subtitle")),
                             ("画面描述", body)):
            hits = scan_text(str(value or ""))
            if hits:
                terms = "、".join(sorted({hit["term"] for hit in hits}))
                issues.append(f"{label}命中 AI 腔词表：{terms}")
        # 7. 字幕与旁白逐字对应
        if _caption_key(shot.get("subtitle")) != _caption_key(shot.get("narration")):
            issues.append("subtitle 与 narration 不逐字对应")
        # 7b. 旁白长度必须达到本镜下限。只卡全片总数时，模型会把字数摊给
        # 个别镜头，剩下的镜头只剩一句景物短语，听感就是"没介绍完就切了"。
        # 上限不在这里逐镜卡：单镜略长可由整片语速吸收，逐镜卡会把"两句
        # 具体描述"误判成废稿；真正的硬上限在全片总数（见第 10 条）。
        narration_length = len(str(shot.get("narration") or "").strip())
        if narration_length < floor:
            issues.append(
                f"旁白只有 {narration_length} 字，低于本镜下限 {floor} 字"
                "（成片会留下没有解说的空档）"
            )
        # 8. 连贯性
        if int(shot.get("order") or 1) > 1 and not _text(continuity.get("relation_to_prev")):
            issues.append("continuity.relation_to_prev 未填写（从第二镜起必填）")
        # 9. 组合长度
        if composed is not None:
            full = composed.get(str(shot.get("id")), "")
            composed_lengths[str(shot.get("id"))] = len(full)
            if full and len(full) < COMPOSED_MIN_CHARS:
                issues.append(f"组合后 prompt 只有 {len(full)} 字，低于 {COMPOSED_MIN_CHARS} 字")
            if full and len(full) > COMPOSED_MAX_CHARS:
                issues.append(f"组合后 prompt {len(full)} 字，超过 {COMPOSED_MAX_CHARS} 字")
        per_shot[str(shot.get("id"))] = issues
    # 事实密度与跨镜重复：只回炉含事实的镜头，避免整片重写。
    max_facts = 2 if int(narration_budget["total_chars"]) <= 260 else 3
    for shot_id, extra in narration_issues(shots, max_facts=max_facts).items():
        per_shot.setdefault(shot_id, []).extend(extra)
    problems: list[str] = []
    # 10. 旁白预算
    total = sum(len(str(shot.get("narration") or "")) for shot in shots)
    total_target = int(narration_budget["total_chars"])
    # 下限是每镜 floor 的合计。floor 已经是可交付底线，再乘 0.9 会与
    # "13–15 字区间"自相矛盾：写到 13 字仍被判全片不足。
    min_total = len(shots) * floor
    # 配音构建器会把语速提到 MAX_RATE_SCALE(1.25) 兜住时长；按当前引擎基准语速
    # 动态换算可吸收的最高字数比，避免高语速引擎仍按旧 4.5 系数硬算。
    rate = float(narration_budget.get("chars_per_second") or 4.5)
    headroom = 6 / 5 if rate >= 4.9 else 7 / 6
    hard_limit = int(total_target * headroom)
    budget_problem = ""
    if total > hard_limit:
        budget_problem = (
            f"全片旁白 {total} 字，超过可交付上限 {hard_limit} 字"
            f"（预算 {total_target} 字，配音会来不及）"
        )
    elif total < min_total:
        budget_problem = f"全片旁白 {total} 字，低于下限 {min_total} 字（成片会留空档）"
    if budget_problem:
        # 选择性重写只读 per_shot；整片字数问题必须挂到镜头上才有回炉目标，
        # 否则 gate 报错但 rewrite 拿到空列表，旁白就一直短着交付。
        hint = f"{budget_problem}；请把本镜调整到 {floor}–{cap} 字"
        for shot_id in per_shot:
            per_shot[shot_id].append(hint)
    for shot_id, issues in per_shot.items():
        problems.extend(f"{shot_id}: {issue}" for issue in issues)
    if budget_problem:
        problems.append(budget_problem)
    if theme and not any(theme in str(shot.get("narration") or "") for shot in shots):
        # 只做提醒级别的软校验：主题词不出现不一定是错（可能用同义表达）
        pass
    return DetailGateResult(problems=problems, per_shot=per_shot, composed_lengths=composed_lengths)


def failing_shot_ids(gate: DetailGateResult) -> list[str]:
    return [shot_id for shot_id, issues in gate.per_shot.items() if issues]


def build_selective_rewrite_instruction(
    *,
    failing: list[dict[str, Any]],
    per_shot: dict[str, list[str]],
) -> str:
    """只回炉出问题的镜头：给出镜头当前内容与逐条问题，要求原样返回其他字段。"""
    payload = json.dumps(
        [
            {
                "shot_id": shot["id"],
                "candidate_id": shot["candidate_id"],
                "visual_prompt": shot["visual_prompt"],
                "narration": shot["narration"],
                "must_include": shot.get("intent_anchors") or [],
                "must_avoid": shot.get("must_avoid") or [],
            }
            for shot in failing
        ],
        ensure_ascii=False,
    )
    report = "；".join(
        f"{shot_id}：" + "；".join(issues[:6]) for shot_id, issues in per_shot.items() if issues
    )
    return (
        f"以下镜头的详述不合格：{report}\n"
        f"待修正的镜头：{payload}\n"
        "请只输出这些镜头的修正版，JSON 结构为 {\"shots\":[...]}，"
        "每个镜头保留原来的 candidate_id，其他字段（subject/environment/lighting/"
        "composition/palette/motion/must_include/must_avoid/continuity/visual_prompt/"
        "narration/subtitle）必须完整；同时保持旁白与前后镜的衔接。"
        "字段硬要求：subject.details 2–4 条；palette.dominant 至少 2 个主色；"
        "motion.in_frame 至少 1 条画面内动态（不要自创 subject_motion/environment_motion）；"
        "environment.time 只能是 清晨/正午/黄昏/夜；visual_prompt 110–180 字。"
        "旁白以画面、动作、声音和人的感受为主，全片事实最多 1–3 条，"
        "不要每镜用年份、荣誉称号或“列入…”收尾。"
        "每镜旁白最多两个分句：第一句 6–8 字写一个具体景物或动作，第二句 5–7 字补声音、"
        "材质或人的反应；必须落在问题里给出的字数区间内——超了先删形容词，不要加第三句；"
        "短了补一个具体信息点，不要用重复句、空话或感叹词凑数。"
        "只输出 JSON。"
    )


def merge_rewritten(
    shots: list[dict[str, Any]],
    rewritten_payload: dict[str, Any],
    *,
    selected: list[dict[str, Any]],
    per_shot_seconds: list[float],
) -> list[dict[str, Any]]:
    """把回炉结果按 candidate_id 合并回原列表，未改动的镜头保持原样。"""
    items = rewritten_payload.get("shots")
    if not isinstance(items, list):
        raise RuntimeError("回炉响应缺少 shots 数组")
    by_candidate = {
        str(item.get("candidate_id")): item for item in items if isinstance(item, dict)
    }
    if not by_candidate:
        raise RuntimeError("回炉响应没有可合并的镜头")
    items = []
    for shot in shots:
        original = _shot_to_detail_item(shot)
        rewrite = by_candidate.get(str(shot.get("candidate_id")))
        # 回炉模型经常只返回要改的字段。整条替换会把没返回的 subject /
        # environment 等结构清空，下一次校验反而报"缺字段"——按字段合并，
        # 只覆盖回炉真正给出的值。
        items.append(_merge_detail_rewrite(original, rewrite) if rewrite else original)
    merged = normalize_detail(
        {"shots": items},
        selected=selected,
        per_shot_seconds=per_shot_seconds,
    )
    return merged


def _merge_detail_rewrite(
    original: dict[str, Any], rewrite: dict[str, Any]
) -> dict[str, Any]:
    """把回炉结果覆盖到原镜头上；空值视为"未修改"，不覆盖已有内容。"""
    merged = dict(original)
    for key, value in rewrite.items():
        if key == "candidate_id":
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            nested = dict(merged[key])
            for sub_key, sub_value in value.items():
                if sub_value not in (None, "", [], {}):
                    nested[sub_key] = sub_value
            merged[key] = nested
        elif value not in (None, "", [], {}):
            merged[key] = value
    return merged


def _shot_to_detail_item(shot: dict[str, Any]) -> dict[str, Any]:
    """把已有镜头还原成详述响应格式，供合并时占位。"""
    spec = shot.get("prompt_spec") or {}
    return {
        "candidate_id": shot.get("candidate_id"),
        "visual_prompt": shot.get("visual_prompt"),
        "narration": shot.get("narration"),
        "subtitle": shot.get("subtitle"),
        "must_include": shot.get("intent_anchors") or [],
        "must_avoid": shot.get("must_avoid") or [],
        "search_queries": shot.get("search_queries") or [],
        **spec,
    }


def plan_detail_durations(hints: list[float], total_duration: float) -> list[float]:
    """按候选的建议时长等比缩放到用户选择的总时长，最后一镜吸收舍入误差。"""
    count = len(hints)
    if count == 0:
        return []
    ticks = round(total_duration * 100)
    reserved = 300 * count
    if ticks < reserved:
        raise ValueError("所选总时长无法分配到这些镜头，每镜至少 3 秒")
    weights = [max(0.1, float(value or 5.0)) for value in hints]
    # Preserve normal proportion when it fits. Otherwise distribute the spare
    # time above the guaranteed minimum by the original weights.
    weights_total = sum(weights)
    if all(ticks * weight / weights_total >= 300 for weight in weights):
        reserved = 0
    available = ticks - reserved
    durations = []
    cumulative_weight, assigned = 0.0, 0
    for weight in weights:
        cumulative_weight += weight
        end = round(available * cumulative_weight / weights_total)
        durations.append((reserved // count + end - assigned) / 100)
        assigned = end
    return durations


def build_composed_prompts(
    shots: list[dict[str, Any]], style_ctx: dict[str, Any]
) -> dict[str, str]:
    """用真实组合逻辑渲染每镜最终 prompt，用于长度校验与前端预览。

    与生成时用的是同一个 compose_prompt，避免"预览一套、实际发另一套"。
    """
    from .consistency import compose_prompt

    return {
        str(shot.get("id")): compose_prompt(
            str(shot.get("visual_prompt") or ""), style_ctx, shot=shot, index=int(shot.get("order") or 1)
        )
        for shot in shots
    }
