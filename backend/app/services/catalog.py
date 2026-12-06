from __future__ import annotations

from typing import Any

from ..providers.offline import CITY_KNOWLEDGE
from ..providers.tts import (
    EDGE_VOICE_CHOICES,
    MINIMAX_VOICES,
    SEED_DEFAULT_VOICE,
    SEED_VOICES,
    effective_minimax_api_key,
)
from ..providers.tts import (
    DOUBAO_VOICES,
    EDGE_VOICE_CHOICES,
    ENGINE_NARRATION_CHARS_PER_SECOND,
    MINIMAX_TURBO_VOICES,
    MINIMAX_VOICES,
    MIMO_VOICES,
    QWEN_VOICES,
)
from . import knowledge as zhejiang_kb
from .voice_studio import SEED_VOICE_LIBRARY, STYLES, VOICE_LIBRARY
import json
from ..config import settings


def bank_voices(config=settings):
    try:
        voices = json.loads(config.tts_voice_catalog)
    except (TypeError, ValueError):
        return {}
    return {key: label for key, label in voices.items()
            if isinstance(key, str) and 0 < len(key) <= 80 and isinstance(label, str) and label.strip()} if isinstance(voices, dict) else {}


def default_voice_selection(config=settings) -> tuple[str, str]:
    seed_ready = bool(getattr(config, "seed_tts_base_url", "") and getattr(config, "seed_tts_api_key", ""))
    minimax_ready = bool(getattr(config, "minimax_tts_base_url", "") and effective_minimax_api_key(config, allow_loopback=False))
    pref = str(getattr(config, "tts_provider", "auto") or "auto").strip().lower()
    if pref in {"seed", "seed-tts", "ark-tts"} or (pref == "auto" and seed_ready):
        return ("seed", SEED_DEFAULT_VOICE) if seed_ready else ("edge", "晓晓·温暖女声")
    if pref in {"minimax", "minimax-tts"} or (pref == "auto" and minimax_ready):
        return ("minimax", "MiniMax·温暖女声") if minimax_ready else ("edge", "晓晓·温暖女声")
    if pref in {"windows", "windows-system-speech"}:
        return "windows", "Windows 系统语音"
    if pref in {"voicebank", "openai", "openai-compatible-tts"}:
        bank = bank_voices(config)
        return "voicebank", next(iter(bank), "晓晓·温暖女声")
    return "edge", "晓晓·温暖女声"


def kling_voices(config=settings) -> dict[str, str]:
    """可灵音色表，格式 {"显示名":"voice_id"}；没配就整组隐藏。"""
    try:
        voices = json.loads(config.kling_tts_voices)
    except (TypeError, ValueError):
        return {}
    if not isinstance(voices, dict):
        return {}
    return {
        key: value
        for key, value in voices.items()
        if isinstance(key, str) and key.strip() and isinstance(value, str) and value.strip()
    }


def voice_engine_groups(config=settings) -> list[dict[str, Any]]:
    """所有可选的自然语音引擎及其音色，供前端按引擎分组渲染。

    引擎 key 必须与 models.TaskInput 的 voice_engine 白名单、audio_sync 的
    provider 分派保持一致；缺一边会出现"选了但保存失败/合成报错"。
    """
    gateway_key = (
        config.minimax_tts_api_key or config.image_api_key or config.video_api_key
    )
    seed_ready = bool(
        getattr(config, "seed_tts_base_url", "") and getattr(config, "seed_tts_api_key", "")
    )
    if not gateway_key and not seed_ready:
        return []
    def group(engine: str, label: str, voices: dict[str, str]) -> dict[str, Any]:
        return {
            "engine": engine,
            "label": label,
            "voices": dict(voices),
            "chars_per_second": ENGINE_NARRATION_CHARS_PER_SECOND.get(engine, 4.5),
        }

    groups = []
    if seed_ready:
        # 本地 Seed-TTS 有自己的 key，不依赖图像/视频网关，单独成组。
        groups.append(group("seed", "豆包 Seed-TTS（默认）", SEED_VOICES))
    if gateway_key:
        groups += [
            group("minimax", "MiniMax Speech-2.8 HD", MINIMAX_VOICES),
            group("minimax-turbo", "MiniMax Speech-2.8 Turbo", MINIMAX_TURBO_VOICES),
            group("doubao", "豆包 Seed TTS 2.0", DOUBAO_VOICES),
            group("qwen", "Qwen-Audio TTS Flash", QWEN_VOICES),
            group("mimo", "小米 MiMo TTS", MIMO_VOICES),
        ]
    kling = kling_voices(config)
    if kling:
        groups.append(group("kling", "可灵 TTS", kling))
    return groups


def get_catalog(config=settings) -> dict[str, Any]:
    groups = voice_engine_groups(config)
    seed_ready = bool(getattr(config, "seed_tts_base_url", "") and getattr(config, "seed_tts_api_key", ""))
    minimax_ready = bool(getattr(config, "minimax_tts_base_url", "") and effective_minimax_api_key(config, allow_loopback=False))
    default_engine, default_voice = default_voice_selection(config)
    return {
        "cities": [
            {
                "name": city,
                "landmark": data["landmark"],
                "aliases": data["aliases"],
                "culture": data["culture"],
                "color": data["color"],
                "accent": data["accent"],
                "fact": data["fact"],
            }
            for city, data in CITY_KNOWLEDGE.items()
        ],
        "styles": ["诗意纪实", "城市漫游", "国风雅韵", "青春活力", "节庆热烈"],
        "voices": [*EDGE_VOICE_CHOICES, "无配音"],
        "voice_library": [*SEED_VOICE_LIBRARY, *VOICE_LIBRARY] if seed_ready else list(VOICE_LIBRARY),
        "voice_styles": STYLES,
        "bank_voices": bank_voices(config),
        "seed_voices": dict(SEED_VOICES) if seed_ready else {},
        "seed_ready": seed_ready,
        "seed_model": getattr(config, "seed_tts_model", "seed-tts-2.0") if seed_ready else "",
        "default_voice_engine": default_engine,
        "default_voice": default_voice,
        # 有网关 key 才把 MiniMax 自然音色放进下拉；否则前端展示一组点不响
        # 的选项，用户会以为配音坏了。
        # 所有自然语音引擎按组下发；前端用 optgroup 渲染，引擎与音色
        # 一起提交，避免"只换音色不换引擎"。
        "voice_groups": groups,
        "minimax_voices": dict(MINIMAX_VOICES) if minimax_ready else {},
        "minimax_ready": minimax_ready,
        "music_moods": ["舒缓", "热烈", "雅致", "轻快", "无音乐"],
        # 旁白出现时 BGM 的处理方式，默认不压低
        "music_ducking": ["不压低", "轻微", "标准"],
        # 时长是自由输入（5–180 秒），这里给的是常用快捷档，不是可选上限。
        "durations": [15, 30, 60],
        "duration_range": [6, 180],
        "duration_default": 15,
        "shot_count_range": [2, 12],
        "shot_count_default": 0,
        "resolutions": [
            {"value": "720x1280", "label": "竖屏 9:16 · 720P（抖音/小红书）"},
            {"value": "1080x1920", "label": "竖屏 9:16 · 1080P"},
            {"value": "1920x1080", "label": "横屏 16:9 · 1080P（B站/官网）"},
            {"value": "1080x1080", "label": "方形 1:1"},
        ],
        "festivals": ["春季文旅推广", "端午民俗体验", "暑期亲子旅行", "中秋团圆主题", "国庆城市漫游", "非遗主题周"],
        "audiences": ["年轻游客", "亲子家庭", "文化爱好者", "摄影旅行者", "城市品牌受众"],
    }


def get_music_library(catalog_path: str | Any = "", music_dir: str | Any = "") -> dict[str, Any]:
    """列出曲库里可用于选曲的曲目，供前端"浏览曲库"使用。

    只返回已授权（approved）的曲目；未授权的曲子不暴露给用户选择，
    避免选到不能进成片的素材。字段裁剪到 UI 需要的最小集。
    """
    import json
    from pathlib import Path

    from ..config import settings

    path = Path(catalog_path or settings.music_catalog_path)
    base = Path(music_dir or settings.music_dir)
    if not path.is_file():
        return {"tracks": [], "moods": [], "styles": [], "total": 0}

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"tracks": [], "moods": [], "styles": [], "total": 0}

    tracks: list[dict[str, Any]] = []
    moods: set[str] = set()
    styles: set[str] = set()
    for record in payload.get("tracks") or []:
        if not isinstance(record, dict) or not record.get("approved"):
            continue
        file_name = str(record.get("file") or "")
        if not file_name or not (base / file_name).is_file():
            continue
        track_moods = [str(m) for m in (record.get("moods") or [])]
        track_styles = [str(s) for s in (record.get("styles") or [])]
        moods.update(track_moods)
        styles.update(track_styles)
        tracks.append({
            "id": str(record.get("id") or file_name),
            "file": file_name,
            "name": str(record.get("title") or Path(file_name).stem),
            "moods": track_moods,
            "styles": track_styles,
            "usage_scope": str(record.get("usage_scope") or ""),
            "moods_source": str(record.get("moods_source") or ""),
            "author": str(record.get("author") or ""),
            "license": str(record.get("license") or ""),
            "license_url": str(record.get("license_url") or ""),
            "source_url": str(record.get("source_url") or ""),
            "license_status": str(record.get("license_status") or ""),
            "attribution": str(record.get("attribution") or ""),
            # 没有 rights_label 的旧条目按上传者自述兜底；有凭证的曲目
            # 必须由 catalog 显式写入标签，避免 UI 把“能选”当成“能公开”。
            "rights_label": str(record.get("rights_label") or (
                "无授权凭证 · 仅限内部"
                if record.get("authorization_basis") == "uploader_assertion" else ""
            )),
        })

    return {
        "tracks": tracks,
        "moods": sorted(moods),
        "styles": sorted(styles),
        "total": len(tracks),
    }


def resolve_music_track(file_name: str, catalog_path: str | Any = "", music_dir: str | Any = "") -> Any:
    """把曲库里的文件名解析成磁盘路径，只允许 catalog 里已授权曲目。

    试听接口靠这个把请求限制在曲库白名单内，避免用 `../` 之类的路径读到别处文件。
    """
    import json
    from pathlib import Path

    from ..config import settings

    name = Path(str(file_name or "")).name
    if not name:
        return None
    path = Path(catalog_path or settings.music_catalog_path)
    base = Path(music_dir or settings.music_dir).resolve()
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    for record in payload.get("tracks") or []:
        if not isinstance(record, dict) or not record.get("approved"):
            continue
        if Path(str(record.get("file") or "")).name != name:
            continue
        target = (base / name).resolve()
        if target.is_relative_to(base) and target.is_file():
            return target
        return None
    return None

