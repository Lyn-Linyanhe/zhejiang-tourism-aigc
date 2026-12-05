from __future__ import annotations

import re
import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from .providers.contract import AssetProvenance, VISUAL_USAGES


STAGES = ("scripting", "storyboard", "audio", "assets", "rendering", "review")
TERMINAL_STATUSES = ("completed", "failed")
# 时长与镜头数原本写死成 (15,30,60) 和 (0,4,6,8)，用户选 20 秒就整条被拒。
# 那只是常用档位，不是能力边界：真正的硬约束在下游——图生视频单镜 4–15 秒，
# 所以只要保证「每镜 ≥ MIN_SHOT_SECONDS」就能跑。这里改成范围校验，
# 默认值仍走 15 秒 / 自动镜头数，前端保留快捷档。
DEFAULT_DURATION = 15
DURATION_RANGE = (6, 180)
DURATION_PRESETS = (15, 30, 60)
SHOT_COUNT_RANGE = (2, 12)
# 0 表示交给 LLM 按脚本自己定，是默认值。
SHOT_COUNT_AUTO = 0
# 图生视频模型的下限是 4 秒；给 1 秒余量避免分镜时长四舍五入后踩线。
MIN_SHOT_SECONDS = 3.0
MAX_SHOT_SECONDS = 15.0
ALLOWED_RESOLUTIONS = {
    "720x1280": (720, 1280),
    "1080x1920": (1080, 1920),
    "1920x1080": (1920, 1080),
    "1080x1080": (1080, 1080),
}
# 画幅的显示名，供前端与文档统一口径。
RESOLUTION_LABELS = {
    "720x1280": "竖屏 9:16（720P）",
    "1080x1920": "竖屏 9:16（1080P）",
    "1920x1080": "横屏 16:9（1080P）",
    "1080x1080": "方形 1:1",
}
ALLOWED_STYLES = ("诗意纪实", "城市漫游", "国风雅韵", "青春活力", "节庆热烈")
ALLOWED_VOICES = ("女声", "男声", "无配音")
ALLOWED_MUSIC_MOODS = ("舒缓", "热烈", "雅致", "轻快", "无音乐")
ALLOWED_MUSIC_DUCKING = ("不压低", "轻微", "标准")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class TaskInput:
    city: str
    landmark: str
    theme: str
    culture: str
    festival: str
    audience: str
    duration: int
    style: str
    voice: str
    music_mood: str
    include_ai_label: bool = True
    custom_brief: str = ""
    shot_count: int = 0
    include_subtitles: bool = True
    asset_source: str = "configured"
    output_resolution: str = "1080x1920"
    fps: int = 30
    voice_rate: float = 1.0
    voice_volume: float = 1.0
    music_volume: float = 0.18
    # 新增参数置于旧参数之后，保留历史位置构造的音量语义。
    voice_pitch: float = 0.0
    voice_style: str = "natural"
    voice_expressiveness: float = 0.5
    voice_engine: str = "configured"
    music_ducking: str = "不压低"
    visual_usage: str = "preview"
    # 主体锁定（PR #2）置于末尾：位置参数契约（shot_count 起的既有位置）不受影响，
    # from_dict 与前端表单都按关键字传入，不受字段顺序影响。
    subject_lock: str = ""
    subject_reference_path: str = ""
    # 用户在曲库里点选的具体曲目 id（可空）。非空时生成阶段优先用它，
    # 不再按「情绪 + 风格」从同类里随机挑——这解决"选了某首却放了同类的另一首"。
    music_track_id: str = ""

    def __post_init__(self) -> None:
        # b89698f briefly exposed the new voice controls before the legacy
        # volume fields. Accept that positional shape while keeping the
        # original volume positions used by older callers.
        if (
            isinstance(self.voice_volume, (int, float))
            and isinstance(self.music_volume, str)
            and self.music_volume in {"natural", "warm", "story", "bright", "neutral"}
            and isinstance(self.voice_pitch, (int, float))
            and isinstance(self.voice_style, str)
            and self.voice_style in {"configured", "edge", "windows", "upload", "tianyi"}
            and isinstance(self.voice_expressiveness, (int, float))
            and isinstance(self.voice_engine, (int, float))
        ):
            old_pitch = self.voice_volume
            old_style = self.music_volume
            old_expressiveness = self.voice_pitch
            old_engine = self.voice_style
            old_voice_volume = self.voice_expressiveness
            old_music_volume = self.voice_engine
            self.voice_pitch = old_pitch
            self.voice_style = old_style
            self.voice_expressiveness = old_expressiveness
            self.voice_engine = old_engine
            self.voice_volume = old_voice_volume
            self.music_volume = old_music_volume

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, saved: bool = False) -> "TaskInput":
        values = {
            "city": str(raw.get("city", "")).strip(),
            "landmark": str(raw.get("landmark", "")).strip(),
            "theme": str(raw.get("theme", "")).strip(),
            "culture": str(raw.get("culture", "")).strip(),
            "festival": str(raw.get("festival", "")).strip(),
            "audience": str(raw.get("audience", "")).strip(),
            "duration": int(raw.get("duration", 30)),
            "style": str(raw.get("style", "诗意纪实")).strip(),
            "voice": str(raw.get("voice", "女声")).strip(),
            # 缺省「无音乐」：曲库当前无已授权曲目，默认挑一个情绪会让
            # 所有未显式指定音乐的 API 任务在音频阶段失败。前端默认项也是「无音乐」。
            "music_mood": str(raw.get("music_mood") or "无音乐").strip(),
            "music_track_id": str(raw.get("music_track_id") or "").strip(),
            "include_ai_label": bool(raw.get("include_ai_label", True)),
            "custom_brief": str(raw.get("custom_brief", "")).strip(),
            "subject_lock": str(raw.get("subject_lock", "")).strip(),
            "subject_reference_path": str(raw.get("subject_reference_path", "")).strip(),
            "shot_count": int(raw.get("shot_count", 0)),
            "include_subtitles": bool(raw.get("include_subtitles", True)),
            "asset_source": str(raw.get("asset_source", "configured")).strip().lower(),
            "output_resolution": str(raw.get("output_resolution", cls.output_resolution)).strip().lower(),
            "fps": int(raw.get("fps", cls.fps)),
            "voice_rate": float(raw.get("voice_rate", 1.0)),
            "voice_pitch": float(raw.get("voice_pitch", 0.0)),
            "voice_style": str(raw.get("voice_style", "natural")),
            "voice_expressiveness": float(raw.get("voice_expressiveness", 0.5)),
            "voice_engine": str(raw.get("voice_engine", "configured")),
            "voice_volume": float(raw.get("voice_volume", 1.0)),
            "music_volume": float(raw.get("music_volume", 0.18)),
            "music_ducking": str(raw.get("music_ducking", "不压低")).strip(),
            "visual_usage": str(raw.get("visual_usage", "preview")).strip(),
        }
        if values["visual_usage"] not in VISUAL_USAGES:
            raise ValueError(f"visual_usage must be one of {VISUAL_USAGES}")
        # Retired source: preserve its upload-only behavior for historical drafts.
        if values["voice_engine"] == "xstudio":
            values["voice_engine"] = "upload"
            values["voice"] = "上传配音音频"
        if values["voice_engine"] == "tianyi":
            values.update(voice_engine="reselect", voice="请选择新音色")
        if not values["city"]:
            raise ValueError("city 不能为空")
        if not values["theme"]:
            raise ValueError("theme 不能为空")
        if len(values["theme"]) > 80:
            raise ValueError("theme 长度不能超过 80 个字符")
        if len(values["custom_brief"]) > 500:
            raise ValueError("custom_brief 长度不能超过 500 个字符")
        if len(values["subject_lock"]) > 500:
            raise ValueError("subject_lock 长度不能超过 500 个字符")
        if len(values["subject_reference_path"]) > 1000:
            raise ValueError("subject_reference_path 长度不能超过 1000 个字符")
        if len(values["music_track_id"]) > 200:
            raise ValueError("music_track_id 长度不能超过 200 个字符")
        shot_count = values["shot_count"]
        if shot_count != SHOT_COUNT_AUTO and not (
            SHOT_COUNT_RANGE[0] <= shot_count <= SHOT_COUNT_RANGE[1]
        ):
            raise ValueError(
                f"shot_count 只能是 {SHOT_COUNT_AUTO}（自动）或 "
                f"{SHOT_COUNT_RANGE[0]}–{SHOT_COUNT_RANGE[1]} 之间的整数"
            )
        duration = values["duration"]
        if not ((5 if saved else DURATION_RANGE[0]) <= duration <= DURATION_RANGE[1]):
            raise ValueError(
                f"duration 必须在 {DURATION_RANGE[0]}–{DURATION_RANGE[1]} 秒之间"
            )
        # 每镜时长决定图生视频能不能跑：模型只接受 4–15 秒。
        # 这里只在用户显式给了镜头数时校验；自动模式由分镜阶段按范围切分。
        if shot_count:
            per_shot = duration / shot_count
            if per_shot < MIN_SHOT_SECONDS:
                raise ValueError(
                    f"{duration} 秒分 {shot_count} 个镜头，每镜只有 {per_shot:.1f} 秒，"
                    f"低于单镜下限 {MIN_SHOT_SECONDS:.0f} 秒；请减少镜头数或延长时长"
                )
        if values["asset_source"] not in {
            "configured", "offline", "upload", "pexels", "pixabay", "stock",
            "local-library", "library",
            "ai-image", "ai-video", "ai-t2v",
            # P2 注册表使用的旧名称，作为别名一并接受
            "cloud-i2v", "cloud-t2i", "cloud-t2v", "ai", "cloud",
        }:
            raise ValueError("asset_source must be a registered asset provider")
        if values["output_resolution"] not in ALLOWED_RESOLUTIONS:
            raise ValueError(f"output_resolution must be one of {tuple(ALLOWED_RESOLUTIONS)}")
        if values["fps"] not in (24, 25, 30, 60):
            raise ValueError("fps must be 24, 25, 30, or 60")
        if not 0.5 <= values["voice_rate"] <= 2.0:
            raise ValueError("voice_rate must be between 0.5 and 2.0")
        if not -50.0 <= values["voice_pitch"] <= 50.0:
            raise ValueError("voice_pitch must be between -50 and 50 Hz")
        if values["voice_style"] not in {"natural", "warm", "story", "bright", "neutral"}:
            raise ValueError("未知的配音语气")
        if not math.isfinite(values["voice_expressiveness"]) or not 0 <= values["voice_expressiveness"] <= 1:
            raise ValueError("语气强度必须在 0 到 1 之间")
        if values["voice_engine"] not in {
            "configured", "seed", "edge", "windows", "upload", "voicebank", "reselect",
            # TokenDance 网关上的自然语音引擎。新增引擎时必须同步这里，
            # 否则任务保存/确认会被判成"未知的配音来源"。
            "minimax", "minimax-turbo", "doubao", "qwen", "mimo", "kling",
        }:
            raise ValueError("未知的配音来源")
        if not 0.0 <= values["voice_volume"] <= 2.0:
            raise ValueError("voice_volume must be between 0 and 2")
        if not 0.0 <= values["music_volume"] <= 1.0:
            raise ValueError("music_volume must be between 0 and 1")
        if values["music_ducking"] not in ALLOWED_MUSIC_DUCKING:
            raise ValueError(f"music_ducking 只能是 {ALLOWED_MUSIC_DUCKING}")
        for field_name in ("style", "voice", "music_mood"):
            if not values[field_name] or len(values[field_name]) > 80:
                raise ValueError(f"{field_name} must be non-empty and no longer than 80 characters")
        return cls(**values)


@dataclass
class Shot:
    id: str
    order: int
    duration_sec: float
    title: str
    visual_prompt: str
    narration: str
    subtitle: str
    transition: str = "fade"
    motion: str = "auto"
    focus_x: float | None = None
    focus_y: float | None = None
    asset_url: str = ""
    asset_id: str = ""
    asset_local_path: str = ""
    asset_media_type: str = ""
    asset_model: str = ""
    subject_group: str = ""
    subject_reference: str = ""
    asset_seed: int = 0
    asset_first_frame_path: str = ""
    audio_url: str = ""
    audio_local_path: str = ""
    voice_style: str = "inherit"
    voice_rate_scale: float = 1.0
    voice_pitch_offset: float = 0.0
    voice_pause_after: float | None = None
    entity_id: str = ""
    shot_tag: str = ""
    library_asset_id: str = ""
    # 精修阶段产出的英文素材检索查询（主查询 + 备选）；空列表表示未精修，
    # 素材阶段退回知识库 keywords_en 检索。
    search_queries: list[str] = field(default_factory=list)
    # —— 候选池流程（explore 模式）——
    # 用户选中的候选；为空表示本镜不是从候选池来的（direct 模式或旧任务）。
    candidate_id: str = ""
    # 结构化画面规格（主体/环境光线/构图/色彩/动态/锚点），详述阶段产出。
    prompt_spec: dict[str, Any] = field(default_factory=dict)
    # 意图锚点：候选继承 + 本镜补充，语义验收按它算覆盖率。
    intent_anchors: list[str] = field(default_factory=list)
    # 本镜特有的回避项，渲染时并入负向词。
    must_avoid: list[str] = field(default_factory=list)
    # 详述阶段渲染出的最终 prompt（与生成时同一组合逻辑），供前端预览与追溯。
    composed_prompt: str = ""
    fact_evidence: list[dict[str, Any]] = field(default_factory=list)
    asset_first_frame_key: str = ""


@dataclass
class ShotCandidate:
    """候选池里的一个大方向镜头。

    候选是"用户选择即意图"的载体：imagery 锚点会被强制继承到详述阶段，
    防止第二轮生成把用户选中的方向漂移掉。
    """

    id: str
    role: str          # opening / subject / detail / person / closing
    title: str
    hook: str
    imagery: list[str] = field(default_factory=list)
    entity_id: str = ""
    place: str = ""
    time_of_day: str = ""
    shot_size: str = ""
    motion: str = ""
    why: str = ""
    duration_hint: float = 5.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AssetRecord:
    id: str
    task_id: str
    shot_id: str
    name: str
    url: str
    source: str
    license: str
    author: str
    usage_scope: str
    is_ai_generated: bool
    grantor: str = ""
    authorization_ref: str = ""
    selection_key: str = ""
    external_id: str = ""
    page_url: str = ""
    location_evidence: str = ""
    search_query: str = ""
    local_path: str = ""
    media_type: str = ""
    model: str = ""
    seed: int = 0
    prompt: str = ""
    # 画面描述快照（sha256）：改脚本重跑时判断素材是否该重新生成
    visual_fingerprint: str = ""
    first_frame_path: str = ""
    cost: float = 0.0
    created_at: str = field(default_factory=now_iso)
    provenance: AssetProvenance = field(default_factory=dict)


@dataclass
class TraceRecord:
    provider: str
    model: str
    prompt_version: str
    fallback_used: bool
    created_at: str = field(default_factory=now_iso)
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Task:
    id: str
    input: TaskInput
    status: str = "queued"
    stage: str = "queued"
    progress: int = 0
    title: str = ""
    summary: str = ""
    cta: str = ""
    tags: list[str] = field(default_factory=list)
    narration: str = ""
    shots: list[Shot] = field(default_factory=list)
    assets: list[AssetRecord] = field(default_factory=list)
    # —— 候选池流程 ——
    # creation_mode: "direct"（一次出脚本，旧流程）| "explore"（10 选 4 → 详述）
    creation_mode: str = "direct"
    shot_candidates: list[ShotCandidate] = field(default_factory=list)
    # 用户提交的选择与排序：[{"candidate_id": "...", "order": 1}, ...]
    selection: list[dict[str, Any]] = field(default_factory=list)
    candidates_arc: dict[str, str] = field(default_factory=dict)
    # 用户计划拍的镜头数（候选池 2.5 倍放大的基数）；实际镜数以用户选择为准
    candidate_target: int = 0
    audio: dict[str, Any] = field(default_factory=dict)
    render: dict[str, Any] = field(default_factory=dict)
    visual_qa: dict[str, Any] = field(default_factory=dict)
    trace: TraceRecord | None = None
    error: str = ""
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    initial_input: dict[str, Any] | None = None
    billing_records: list[dict[str, Any]] = field(default_factory=list)
    publication_observations: list[dict[str, Any]] = field(default_factory=list)
    execution_runs: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", value, flags=re.UNICODE)
    return cleaned.strip("-")[:50] or "tourism-video"
