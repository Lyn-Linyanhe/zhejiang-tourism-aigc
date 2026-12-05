from __future__ import annotations

import asyncio
import base64
import inspect
import json
import math
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from ..services.cost import provider_call, record_response
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .audio_runtime import AudioRuntimeClient


# edge-tts 的中文音色。这张表以实测 edge_tts.list_voices() 的 zh-CN 全集为准，
# 不要凭印象加音色名——写错会变成运行时的 404。
# 表里没有的字符串按 edge 的 ShortName 原样透传，所以直接填 zh-CN-* 也能跑。
EDGE_VOICES: dict[str, str] = {
    # 旧值保留为别名，历史任务的 voice 字段还要能跑
    "女声": "zh-CN-XiaoxiaoNeural",
    "男声": "zh-CN-YunxiNeural",
    "晓晓·温暖女声": "zh-CN-XiaoxiaoNeural",
    "晓伊·活泼女声": "zh-CN-XiaoyiNeural",
    "小北·东北女声": "zh-CN-liaoning-XiaobeiNeural",
    "小妮·陕西女声": "zh-CN-shaanxi-XiaoniNeural",
    "云希·清朗男声": "zh-CN-YunxiNeural",
    "云健·沉稳男声": "zh-CN-YunjianNeural",
    "云扬·播报男声": "zh-CN-YunyangNeural",
    "云夏·少年男声": "zh-CN-YunxiaNeural",
}

# 给前端下拉用的顺序：两位默认音色在前，其余按性别分组。
EDGE_VOICE_CHOICES: tuple[str, ...] = (
    "晓晓·温暖女声",
    "晓伊·活泼女声",
    "小北·东北女声",
    "小妮·陕西女声",
    "云希·清朗男声",
    "云健·沉稳男声",
    "云扬·播报男声",
    "云夏·少年男声",
)

# MiniMax Speech-2.8（TokenDance 网关）的中文系统音色。比 Edge 的神经音色
# 更接近真人：句间呼吸、语气词和情绪起伏由声学模型自己生成，不需要后期
# 拼静音。key 与同网关的 IMAGE/VIDEO 共用。
MINIMAX_VOICES: dict[str, str] = {
    "MiniMax·温暖女声": "Chinese (Mandarin)_Warm_Girl",
    "MiniMax·柔和女声": "Chinese (Mandarin)_Soft_Girl",
    "MiniMax·抒情女声": "Chinese (Mandarin)_Lyrical_Voice",
    "MiniMax·电台女声": "Chinese (Mandarin)_Radio_Host",
    "MiniMax·成熟女声": "Chinese (Mandarin)_Mature_Woman",
    "MiniMax·播报女声": "Chinese (Mandarin)_News_Anchor",
    "MiniMax·温润男声": "Chinese (Mandarin)_Gentleman",
    "MiniMax·清亮男声": "Chinese (Mandarin)_Pure-hearted_Boy",
    "MiniMax·青年男声": "male-qn-qingse",
}
MINIMAX_VOICE_CHOICES: tuple[str, ...] = tuple(MINIMAX_VOICES)
MINIMAX_DEFAULT_VOICE = "MiniMax·温暖女声"

# Turbo 与 HD 用同一套 voice_id，但下拉里必须是不同的 label，否则同名
# option 的 value 冲突，选中后无法区分模型。
MINIMAX_TURBO_VOICES: dict[str, str] = {
    f"MiniMax Turbo·{label.split('·', 1)[1]}": voice_id
    for label, voice_id in MINIMAX_VOICES.items()
}

# 豆包 Seed TTS 2.0（Ark）。网关当前只为这两个 uranus 音色开了端点，
# 其余官方音色会返回 no_endpoints_available，所以不要凭印象扩表。
DOUBAO_VOICES: dict[str, str] = {
    "豆包·Vivi（温暖女声）": "zh_female_vv_uranus_bigtts",
    "豆包·小何（清亮女声）": "zh_female_xiaohe_uranus_bigtts",
}
DOUBAO_DEFAULT_VOICE = "豆包·Vivi（温暖女声）"

# Qwen-Audio TTS 当前网关可用的公开音色；longanhuan_v3.1 是协议文档里的
# 示例音色，其他 CosyVoice 音色名会报 Engine error 411。
QWEN_VOICES: dict[str, str] = {
    "Qwen·龙安欢（女声）": "longanhuan_v3.1",
}
QWEN_DEFAULT_VOICE = "Qwen·龙安欢（女声）"

# MiMo TTS 走 OpenAI chat-completions：assistant 消息的 content 就是要读的
# 文本，user 消息是一句自然语言音色指令。没有固定 voice_id 表，所以这里
# 用三条稳定的描述当"音色"。
MIMO_VOICES: dict[str, str] = {
    "MiMo·温暖女声": "用温暖、自然的女声朗读，语速稍慢，句尾放松。",
    "MiMo·清亮男声": "用清亮、年轻的男声朗读，语速自然，吐字清楚。",
    "MiMo·沉稳男声": "用沉稳、低沉的男声朗读，语速稍慢，语气克制。",
}
MIMO_DEFAULT_VOICE = "MiMo·温暖女声"

# 各引擎实测的中文语速（speed=1.0、裁掉首尾静音）。旁白字数预算按这个
# 取值，否则同样 15 秒，MiMo 会把字读完还剩半镜，Qwen 却已经超时。
ENGINE_NARRATION_CHARS_PER_SECOND: dict[str, float] = {
    "minimax": 5.0,
    "minimax-turbo": 5.0,
    "doubao": 5.2,
    "qwen": 5.4,
    "mimo": 3.8,
    # 本地 Seed-TTS（Ark 同协议）与上游豆包共用 5.2 的实测语速；旧名兼容。
    "seed": 5.0,
    "seed-tts": 5.0,
    "ark-tts": 5.0,
    "kling": 5.0,
}


def _mapped_voice(voice: str, mapping: dict[str, str], default_label: str, prefixes: tuple[str, ...]) -> str:
    value = str(voice or "").strip()
    if value in mapping:
        return mapping[value]
    if value.startswith(prefixes):
        return value
    return mapping[default_label]


def doubao_voice_id(voice: str) -> str:
    return _mapped_voice(voice, DOUBAO_VOICES, DOUBAO_DEFAULT_VOICE, ("zh_",))


def qwen_voice_id(voice: str) -> str:
    return _mapped_voice(voice, QWEN_VOICES, QWEN_DEFAULT_VOICE, ("long", "Cherry", "Serena"))


def mimo_voice_instruction(voice: str) -> str:
    return MIMO_VOICES.get(str(voice or "").strip(), MIMO_VOICES[MIMO_DEFAULT_VOICE])


# 豆包 Seed-TTS（TokenDance Ark TTS 网关，支持 seed-tts-2.0 / seed-tts-3.0）。
SEED_VOICES: dict[str, str] = {
    "豆包·灵动女声": "zh_female_vv_uranus_bigtts",
    "豆包·温柔女声": "zh_female_xiaohe_uranus_bigtts",
    "豆包·清朗男声": "zh_male_m191_uranus_bigtts",
    "豆包·阳光男声": "zh_male_taocheng_uranus_bigtts",
}
SEED_VOICE_CHOICES: tuple[str, ...] = tuple(SEED_VOICES)
SEED_DEFAULT_VOICE = "豆包·灵动女声"


def seed_voice_id(voice: str) -> str:
    """把工作台音色名映射到 Seed-TTS speaker ID。"""
    value = str(voice or "").strip()
    if value in SEED_VOICES:
        return SEED_VOICES[value]
    if value.endswith("_bigtts") or value.startswith(("zh_", "en_", "multi_")):
        return value
    return SEED_VOICES[SEED_DEFAULT_VOICE]


def seed_tts_endpoint(base_url: str) -> str:
    """支持填网关根地址（.../gateway）、Ark 根地址或完整 TTS 路径。"""
    clean = str(base_url or "").strip().rstrip("/")
    if clean.endswith("/tts/unidirectional"):
        return clean
    if clean.endswith("/ark/v3"):
        return f"{clean}/tts/unidirectional"
    if clean.endswith("/gateway") or "tokendance.space" in clean.lower() and "/ark/" not in clean:
        return f"{clean}/ark/v3/tts/unidirectional"
    return f"{clean}/tts/unidirectional"


def minimax_tts_endpoint(base_url: str) -> str:
    """兼容网关根地址（.../gateway）与显式 /minimax/v1 地址。"""
    clean = str(base_url or "").strip().rstrip("/")
    if clean.endswith("/t2a_v2"):
        return clean
    if clean.endswith("/gateway"):
        return f"{clean}/minimax/v1/t2a_v2"
    return f"{clean}/t2a_v2"


def effective_minimax_api_key(settings: Any, *, allow_loopback: bool = True) -> str:
    """MiniMax 优先用自身 KEY；缺省时回落同网关图像/视频 Key（auto 模式跳过本地回环地址）。"""
    explicit = str(getattr(settings, "minimax_tts_api_key", "") or "").strip()
    if explicit:
        return explicit
    for url_attr, key_attr in (("image_base_url", "image_api_key"), ("video_base_url", "video_api_key")):
        candidate_key = str(getattr(settings, key_attr, "") or "").strip()
        if not candidate_key:
            continue
        if allow_loopback:
            return candidate_key
        candidate_url = str(getattr(settings, url_attr, "") or "").strip()
        host = (urlsplit(candidate_url).hostname or "").lower() if candidate_url else ""
        if host not in {"127.0.0.1", "localhost", "::1"}:
            return candidate_key
    return ""


def minimax_voice_id(voice: str) -> str:
    """把工作台里的中文音色名翻成 MiniMax 的 voice_id。

    认不出的值（例如切引擎时残留的 Edge 音色）回落到默认温暖女声：
    用户既然选了 MiniMax 引擎，给他一个能出声的自然音色，比直接报
    "voice_id 无效" 更有用；实际使用的 voice_id 会写进 trace。
    """
    value = str(voice or "").strip()
    if value in MINIMAX_VOICES:
        return MINIMAX_VOICES[value]
    if value in MINIMAX_TURBO_VOICES:
        return MINIMAX_TURBO_VOICES[value]
    if value.startswith(("Chinese (Mandarin)_", "male-qn-", "female-")):
        return value
    return MINIMAX_VOICES[MINIMAX_DEFAULT_VOICE]


def edge_voice_name(voice: str) -> str:
    """把用户选的音色名翻成 edge 的 ShortName；跨引擎中文别名按男女声安全回落。"""
    value = str(voice or "").strip()
    if value in EDGE_VOICES:
        return EDGE_VOICES[value]
    if value in SEED_VOICES or value in MINIMAX_VOICES or (value and not value.isascii()):
        return EDGE_VOICES["云希·清朗男声"] if "男" in value else EDGE_VOICES["晓晓·温暖女声"]
    return value


# 句读停顿。edge-tts 免费接口不吃 SSML，插停顿只能靠"分句合成 + 句间补静音"。
# 逗号短、句号长。数值是按中文播报习惯取的，改之前先听成片。
CLAUSE_PAUSE_SEC: dict[str, float] = {
    "。": 0.34, "！": 0.34, "？": 0.34, "…": 0.34,
    ".": 0.34, "!": 0.34, "?": 0.34,
    "，": 0.20, "、": 0.20, "；": 0.20,
    ",": 0.20, ";": 0.20,
}
DEFAULT_CLAUSE_PAUSE_SEC = 0.24

_CLAUSE_ENDINGS = "。！？…，、；.!?,;"


def split_clauses(text: str) -> list[str]:
    """按标点把一句话切成朗读片段，标点跟着前一段走。

    标点保留是有意的：edge-tts 靠句末标点决定降调，去掉标点会让每段听起来
    像被硬切断。返回值里不会出现纯标点或空白段。
    """
    clauses: list[str] = []
    current = ""
    for char in str(text or ""):
        current += char
        if char in _CLAUSE_ENDINGS:
            if current.strip(_CLAUSE_ENDINGS + " \t　"):
                clauses.append(current.strip())
            current = ""
    if current.strip():
        clauses.append(current.strip())
    return clauses


def clause_pause_sec(clause: str) -> float:
    """这一段读完后该停多久，看它的收尾标点。"""
    stripped = str(clause or "").rstrip()
    if stripped and stripped[-1] in CLAUSE_PAUSE_SEC:
        return CLAUSE_PAUSE_SEC[stripped[-1]]
    return DEFAULT_CLAUSE_PAUSE_SEC


@dataclass
class TTSResult:
    path: Path
    provider: str
    model: str
    event: dict[str, object]


class TTSProvider:
    name = "base"

    def synthesize(self, text: str, output_path: Path, voice: str, rate: float = 1.0) -> TTSResult:
        raise NotImplementedError


class OpenAICompatibleTTSProvider(TTSProvider):
    name = "openai-compatible-tts"

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    def synthesize(self, text: str, output_path: Path, voice: str, rate: float = 1.0) -> TTSResult:
        if not self.base_url or not self.api_key:
            raise RuntimeError("TTS provider 未配置 base_url 或 api_key")
        body = {"model": self.model, "input": text, "voice": voice, "response_format": "wav", "speed": rate}
        request = urllib.request.Request(
            f"{self.base_url}/audio/speech",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        with provider_call("audio", self.name, self.model) as billing:
            billing["usage"] = {"input_characters": len(text)}
            with urllib.request.urlopen(request, timeout=60) as response:
                record_response(billing, response)
                output_path.write_bytes(response.read())
        return TTSResult(
            path=output_path,
            provider=self.name,
            model=self.model,
            event={"type": "tts", "provider": self.name, "model": self.model, "ok": True,
                   "request_id": billing.get("request_id"), "billing_instrumented": True},
        )


# ---------------------------------------------------------------------------
# 函数式 TTS 实现（从原 media.py 拆出，归属声音线 P3）
#
# 上面的类式 provider 需要显式配置凭据；下面这两个是无凭据的兜底方案，
# 由 orchestrator 按顺序尝试。
#
# 注意：两者当前都只返回整段音频，不返回词级时间戳。要让字幕和画面真同步，
# 需要产出 cues（见 00_契约/CONTRACT.md 的 AudioResult）。
# ---------------------------------------------------------------------------


def _edge_tts_in_process(
    text: str, output_path: Path, voice_name: str, rate_arg: str, pitch_arg: str
) -> dict[str, Any]:
    """没有隔离音频运行时时，直接用主环境的 edge-tts 合成（强制 IPv4 + 重试）。

    edge-tts 只是网络请求 + 音频流，不需要 torch/whisper 那套 Python 3.11 环境。
    这条路径存在的意义：隔离环境缺失时，配音不该悄悄降级成 Windows SAPI 的
    机械音——那是用户能一耳朵听出来的质量断层。
    """
    try:
        import edge_tts
    except ImportError as exc:  # pragma: no cover - 依赖缺失时的兜底提示
        raise RuntimeError(
            "edge-tts 未安装且隔离音频运行时不可用：pip install edge-tts，"
            "或运行 scripts/setup-audio-runtime.ps1"
        ) from exc

    supports_connector = False
    try:
        sig = inspect.signature(edge_tts.Communicate)
        supports_connector = "connector" in sig.parameters
    except (TypeError, ValueError):
        supports_connector = False

    async def _save() -> None:
        if not supports_connector:
            communicate = edge_tts.Communicate(text, voice_name, rate=rate_arg, pitch=pitch_arg)
            await communicate.save(str(output_path))
            return
        import aiohttp

        last_error: Exception | None = None
        for attempt in range(1, 5):
            output_path.unlink(missing_ok=True)
            try:
                async with aiohttp.TCPConnector(family=socket.AF_INET) as connector:
                    communicate = edge_tts.Communicate(
                        text,
                        voice_name,
                        rate=rate_arg,
                        pitch=pitch_arg,
                        connector=connector,
                        connect_timeout=30,
                        receive_timeout=90,
                    )
                    await communicate.save(str(output_path))
                return
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, RuntimeError) as exc:
                if isinstance(exc, RuntimeError) and str(exc) != "Session is closed":
                    raise
                last_error = exc
                if attempt < 4:
                    await asyncio.sleep(attempt * 1.2)
        raise RuntimeError(f"edge-tts network failed after 4 attempts: {last_error}")

    def _run() -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(_save())
            return
        # 调用方线程里已经有事件循环时，另起线程跑，避免 asyncio.run 报错
        error: list[BaseException] = []

        def target() -> None:
            try:
                asyncio.run(_save())
            except BaseException as exc:  # noqa: BLE001 - 原样带回调用线程
                error.append(exc)

        thread = threading.Thread(target=target)
        thread.start()
        thread.join()
        if error:
            raise error[0]

    _run()
    if not output_path.is_file() or output_path.stat().st_size < 1000:
        raise RuntimeError("edge-tts 返回了空音频")
    return {
        "path": str(output_path),
        "provider": "edge-tts",
        "model": voice_name,
        "transport": "in-process",
    }


def generate_edge_tts(
    text: str,
    output_path: Path,
    voice: str,
    rate: float = 1.0,
    runtime: AudioRuntimeClient | None = None,
    pitch_hz: float = 0.0,
) -> dict[str, Any]:
    """Use Edge TTS, preferring the isolated runtime when it exists."""
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    voice_name = edge_voice_name(voice)
    if not voice_name:
        raise ValueError("edge TTS voice cannot be empty")
    rate_percent = round((float(rate) - 1.0) * 100)
    rate_arg = f"{rate_percent:+d}%"
    # edge 的音高按赫兹偏移给，0 表示不变调。神经音色做音高偏移容易发假，
    # 所以默认 0，只在用户显式调整时才动。
    pitch_arg = f"{round(float(pitch_hz)):+d}Hz"
    try:
        if runtime is not None and runtime.available():
            return runtime.synthesize_edge_tts(text, output_path, voice_name, rate_arg, pitch_arg)
        return _edge_tts_in_process(text, output_path, voice_name, rate_arg, pitch_arg)
    except Exception as exc:
        detail = str(exc)
        if "403" in detail or "Invalid response status" in detail:
            raise RuntimeError(
                "Edge TTS 403：当前 edge-tts 版本可能已过期，或网络被拒绝。"
                "请升级：python -m pip install -U edge-tts==7.4.2；"
                "也可以在页面把声音来源改成 Windows 系统语音或上传配音。"
            ) from exc
        raise


def generate_minimax_tts(
    text: str,
    output_path: Path,
    voice: str,
    rate: float = 1.0,
    *,
    base_url: str = "",
    api_key: str = "",
    model: str = "minimax-speech-2.8-hd",
    pitch_hz: float = 0.0,
) -> dict[str, Any]:
    """MiniMax T2A v2（TokenDance 网关）同步合成。

    走非流式：一次返回整段 mp3 的 hex。逐镜旁白很短，流式的额外复杂度
    换不来收益；音频交给 audio_sync 统一转 48 kHz 单声道 wav 后再切句。
    """
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    if not base_url or not api_key:
        raise RuntimeError(
            "MiniMax 语音未配置：需要 MINIMAX_TTS_API_KEY，"
            "或同网关的 IMAGE_API_KEY / VIDEO_API_KEY"
        )
    voice_id = minimax_voice_id(voice)
    # MiniMax 的 speed 是倍率，官方范围 0.5–2.0。超出范围直接夹住，
    # 避免上游 400 让整条配音线失败。
    speed = min(2.0, max(0.5, float(rate or 1.0)))
    # MiniMax 的 pitch 单位是半音（-12~12），工作台给的是赫兹偏移。
    # 以 200 Hz 作为中性基频换算，足够让用户听出高低变化，且不会超出范围。
    semitone = int(round(12 * math.log2(max(20.0, 200.0 + float(pitch_hz or 0.0)) / 200.0)))
    semitone = max(-12, min(12, semitone))
    body = {
        "model": model,
        "text": text,
        "voice_setting": {
            "voice_id": voice_id, "speed": round(speed, 3), "vol": 1, "pitch": semitone
        },
        "audio_setting": {"sample_rate": 32000, "bitrate": 128000, "format": "mp3", "channel": 1},
        "output_format": "hex",
    }
    request = urllib.request.Request(
        minimax_tts_endpoint(base_url),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with provider_call("audio", "minimax-tts", model) as billing:
        billing["usage"] = {"input_characters": len(text)}
        with urllib.request.urlopen(request, timeout=90) as response:
            payload = json.loads(response.read().decode("utf-8"))
    base_resp = payload.get("base_resp") or {}
    status_code = int(base_resp.get("status_code") or 0)
    if status_code != 0:
        raise RuntimeError(
            f"MiniMax TTS 失败（{status_code}）：{base_resp.get('status_msg') or 'unknown error'}"
        )
    audio_hex = (payload.get("data") or {}).get("audio")
    if not isinstance(audio_hex, str) or len(audio_hex) < 64:
        raise RuntimeError("MiniMax TTS 没有返回音频数据")
    output_path.write_bytes(bytes.fromhex(audio_hex))
    extra = payload.get("extra_info") or {}
    return {
        "path": str(output_path),
        "provider": "minimax-tts",
        "model": model,
        "voice_id": voice_id,
        "usage_characters": extra.get("usage_characters") or len(text),
        "pitch_semitone": semitone,
        "request_id": payload.get("request_id") or base_resp.get("session_id"),
    }


def _extract_seed_sse_audio(raw_text: str) -> tuple[bytes, dict[str, Any]]:
    chunks: list[bytes] = []
    usage: dict[str, Any] = {}
    for line in raw_text.splitlines():
        text = line.strip()
        if not text.startswith("data:"):
            continue
        payload_str = text[5:].strip()
        if not payload_str or payload_str == "[DONE]":
            continue
        obj = json.loads(payload_str)
        code = obj.get("code")
        if code not in (None, 0, 20000000):
            raise RuntimeError(f"Seed TTS 失败（{code}）：{obj.get('message') or 'unknown error'}")
        chunk = obj.get("data")
        if isinstance(chunk, str) and chunk:
            chunks.append(base64.b64decode(chunk))
        if isinstance(obj.get("usage"), dict):
            usage = obj["usage"]
    return b"".join(chunks), usage


def generate_seed_tts(
    text: str,
    output_path: Path,
    voice: str,
    rate: float = 1.0,
    *,
    base_url: str = "",
    api_key: str = "",
    model: str = "seed-tts-2.0",
) -> dict[str, Any]:
    """豆包 Seed-TTS（TokenDance Ark TTS /tts/unidirectional SSE 协议）。"""
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    if not base_url or not api_key:
        raise RuntimeError("Seed TTS 未配置：需要 SEED_TTS_BASE_URL 和 SEED_TTS_API_KEY")
    speaker = seed_voice_id(voice)
    speed = min(2.0, max(0.5, float(rate or 1.0)))
    speech_rate = max(-50, min(100, round((speed - 1.0) * 100)))
    body = {
        "user": {"uid": "zhejiang-tourism-aigc"},
        "req_params": {
            "text": text,
            "speaker": speaker,
            "audio_params": {
                "format": "mp3",
                "sample_rate": 24000,
                "speech_rate": speech_rate,
            },
        },
    }
    endpoint = seed_tts_endpoint(base_url)
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "X-Api-Resource-Id": model,
        },
        method="POST",
    )
    with provider_call("audio", "seed-tts", model) as billing:
        billing["usage"] = {"input_characters": len(text)}
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                raw_bytes = response.read()
                content_type = str(response.headers.get("Content-Type") or "").lower()
                request_id = response.headers.get("x-request-id") or response.headers.get("X-Tt-Logid")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise RuntimeError(f"Seed TTS HTTP {exc.code}：{detail}") from exc
    if "text/event-stream" in content_type or raw_bytes.lstrip().startswith((b"event:", b"data:")):
        audio_bytes, usage = _extract_seed_sse_audio(raw_bytes.decode("utf-8", errors="replace"))
    elif raw_bytes.lstrip().startswith(b"{"):
        obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        code = obj.get("code")
        if code not in (None, 0, 20000000):
            raise RuntimeError(f"Seed TTS 失败（{code}）：{obj.get('message') or 'unknown error'}")
        encoded = (obj.get("data") or "") if isinstance(obj.get("data"), str) else ""
        audio_bytes = base64.b64decode(encoded) if encoded else b""
        usage = obj.get("usage") or {}
    else:
        audio_bytes, usage = raw_bytes, {}
    if len(audio_bytes) < 64:
        raise RuntimeError("Seed TTS 没有返回有效音频数据")
    output_path.write_bytes(audio_bytes)
    return {
        "path": str(output_path),
        "provider": "seed-tts",
        "model": model,
        "voice_id": speaker,
        "usage_characters": usage.get("text_words") or len(text),
        "request_id": request_id,
    }


def generate_doubao_tts(
    text: str,
    output_path: Path,
    voice: str,
    rate: float = 1.0,
    *,
    base_url: str = "",
    api_key: str = "",
    resource_id: str = "seed-tts-2.0",
) -> dict[str, Any]:
    """豆包 Seed TTS 2.0（Ark 单向流式 SSE）。

    成功帧有两类：`code=0` 带 base64 音频片段，`code=20000000` 表示结束。
    把结束码当错误判断会让每次正常合成都被当成失败。
    """
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    if not base_url or not api_key:
        raise RuntimeError("豆包语音未配置：需要 TokenDance 网关 key")
    speaker = doubao_voice_id(voice)
    speech_rate = max(-50, min(100, int(round((float(rate) - 1.0) * 100))))
    body = {
        "req_params": {
            "text": text,
            "speaker": speaker,
            "audio_params": {"format": "mp3", "sample_rate": 24000, "speech_rate": speech_rate},
        }
    }
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/tts/unidirectional",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "X-Api-Resource-Id": resource_id,
        },
        method="POST",
    )
    audio = bytearray()
    with provider_call("audio", "doubao-tts", resource_id) as billing:
        billing["usage"] = {"input_characters": len(text)}
        with urllib.request.urlopen(request, timeout=90) as response:
            for raw_line in response:
                line = raw_line.strip()
                if not line.startswith(b"data: "):
                    continue
                frame = json.loads(line[6:])
                code = frame.get("code")
                if code == 20000000:
                    break
                if code not in (0, None):
                    raise RuntimeError(
                        f"豆包 TTS 失败（{code}）：{frame.get('message') or 'unknown error'}"
                    )
                chunk = frame.get("data")
                if chunk:
                    audio += base64.b64decode(chunk)
    if len(audio) < 200:
        raise RuntimeError("豆包 TTS 没有返回音频数据")
    output_path.write_bytes(bytes(audio))
    return {
        "path": str(output_path),
        "provider": "doubao-tts",
        "model": resource_id,
        "voice_id": speaker,
        "usage_characters": len(text),
        "request_id": None,
    }


def generate_qwen_tts(
    text: str,
    output_path: Path,
    voice: str,
    rate: float = 1.0,
    *,
    ws_url: str = "",
    api_key: str = "",
    model: str = "qwen-audio-3.1-tts-flash",
) -> dict[str, Any]:
    """Qwen-Audio TTS（DashScope WebSocket 分段合成）。

    websockets 是可选依赖：没装时给出明确提示，不把整个任务打成
    "没有可用 TTS" 的模糊错误。
    """
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    if not ws_url or not api_key:
        raise RuntimeError("Qwen 语音未配置：需要 TokenDance 网关 key")
    try:
        from websockets.sync.client import connect
    except ImportError as exc:  # pragma: no cover - 缺可选依赖
        raise RuntimeError("Qwen 语音需要 websockets：pip install 'websockets>=13'") from exc
    task_id = uuid.uuid4().hex
    speaker = qwen_voice_id(voice)

    def frame(action: str, payload: dict[str, Any]) -> str:
        return json.dumps(
            {"header": {"action": action, "task_id": task_id, "streaming": "duplex"}, "payload": payload}
        )

    audio = bytearray()
    deadline = time.monotonic() + 60
    with connect(
        ws_url, additional_headers={"Authorization": f"Bearer {api_key}"}, open_timeout=20
    ) as socket:
        socket.send(
            frame(
                "run-task",
                {
                    "task_group": "audio",
                    "task": "tts",
                    "function": "SpeechSynthesizer",
                    "model": model,
                    "parameters": {
                        "text_type": "PlainText",
                        "voice": speaker,
                        "format": "mp3",
                        "sample_rate": 22050,
                        # Qwen 接受 rate 倍率；实测 1.2 更快、0.8 更慢。
                        "rate": min(2.0, max(0.5, float(rate or 1.0))),
                    },
                    "input": {},
                },
            )
        )
        started = False
        while time.monotonic() < deadline:
            message = socket.recv(timeout=max(1.0, deadline - time.monotonic()))
            if isinstance(message, (bytes, bytearray)):
                audio.extend(message)
                continue
            event = json.loads(message)
            header = event.get("header") or {}
            kind = header.get("event")
            if kind == "task-started" and not started:
                started = True
                socket.send(frame("continue-task", {"input": {"text": text}}))
                socket.send(frame("finish-task", {"input": {}}))
            elif kind == "task-failed":
                raise RuntimeError(
                    f"Qwen TTS 失败：{header.get('error_message') or header.get('error_code') or 'unknown'}"
                )
            elif kind == "task-finished":
                break
    if len(audio) < 200:
        raise RuntimeError("Qwen TTS 没有返回音频数据")
    output_path.write_bytes(bytes(audio))
    return {
        "path": str(output_path),
        "provider": "qwen-tts",
        "model": model,
        "voice_id": speaker,
        "usage_characters": len(text),
        "request_id": task_id,
    }


def generate_mimo_tts(
    text: str,
    output_path: Path,
    voice: str,
    rate: float = 1.0,
    *,
    base_url: str = "",
    api_key: str = "",
    model: str = "mimo-v2.5-tts",
    pitch_hz: float = 0.0,
) -> dict[str, Any]:
    """小米 MiMo TTS（OpenAI chat-completions 协议）。

    assistant 消息的 content 是要朗读的文本，user 消息写音色/语速要求。
    返回的 `choices[0].message.audio.data` 是 base64 WAV。
    """
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    if not base_url or not api_key:
        raise RuntimeError("MiMo 语音未配置：需要 TokenDance 网关 key")
    instruction = mimo_voice_instruction(voice)
    if abs(float(rate) - 1.0) > 0.05:
        instruction += f" 语速约为正常语速的 {float(rate):.2f} 倍。"
    if abs(float(pitch_hz or 0.0)) >= 5:
        instruction += " 音调比默认" + ("高一些。" if float(pitch_hz) > 0 else "低一些。")
    body = {
        "model": model,
        "messages": [
            {"role": "user", "content": instruction},
            {"role": "assistant", "content": text},
        ],
        "stream": False,
    }
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with provider_call("audio", "mimo-tts", model) as billing:
        billing["usage"] = {"input_characters": len(text)}
        with urllib.request.urlopen(request, timeout=90) as response:
            payload = json.loads(response.read().decode("utf-8"))
    choices = payload.get("choices") or []
    audio_b64 = ((choices[0] if choices else {}).get("message") or {}).get("audio", {}).get("data")
    if not isinstance(audio_b64, str) or len(audio_b64) < 200:
        raise RuntimeError("MiMo TTS 没有返回音频数据")
    output_path.write_bytes(base64.b64decode(audio_b64))
    return {
        "path": str(output_path),
        "provider": "mimo-tts",
        "model": model,
        "voice_id": str(voice or MIMO_DEFAULT_VOICE),
        "usage_characters": len(text),
        "request_id": payload.get("id"),
    }


def generate_kling_tts(
    text: str,
    output_path: Path,
    voice_id: str,
    rate: float = 1.0,
    *,
    base_url: str = "",
    api_key: str = "",
) -> dict[str, Any]:
    """可灵 TTS：同步返回音频 URL，再下载到本地。

    可灵没有公开的系统音色表，voice_id 必须来自官方试听表或自定义音色，
    所以这条引擎只有在显式配置了 voice_id 时才会启用。
    """
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    if not base_url or not api_key or not voice_id:
        raise RuntimeError("可灵语音需要 KLING_TTS_VOICES 里配置的 voice_id")
    body = {
        "model_name": "kling-tts",
        "text": text,
        "voice_id": voice_id,
        "voice_language": "zh",
        "voice_speed": min(2.0, max(0.8, float(rate or 1.0))),
    }
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/audio/tts",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with provider_call("audio", "kling-tts", "kling-tts") as billing:
        billing["usage"] = {"input_characters": len(text)}
        with urllib.request.urlopen(request, timeout=90) as response:
            payload = json.loads(response.read().decode("utf-8"))
    data = payload.get("data") or {}
    status = str(data.get("task_status") or "").lower()
    if status and status != "succeed":
        raise RuntimeError(f"可灵 TTS 失败：{data.get('task_status_msg') or status}")
    audios = ((data.get("task_result") or {}).get("audios") or [])
    url = next((str(item.get("url")) for item in audios if isinstance(item, dict) and item.get("url")), "")
    if not url:
        raise RuntimeError("可灵 TTS 没有返回音频 URL")
    with urllib.request.urlopen(url, timeout=60) as response:
        payload_bytes = response.read()
    if len(payload_bytes) < 200:
        raise RuntimeError("可灵 TTS 下载到的音频为空")
    output_path.write_bytes(payload_bytes)
    return {
        "path": str(output_path),
        "provider": "kling-tts",
        "model": "kling-tts",
        "voice_id": voice_id,
        "usage_characters": len(text),
        "request_id": data.get("task_id"),
    }


def generate_system_speech(
    text: str,
    output_path: Path,
    voice: str = "女声",
    rate: float = 1.0,
    *,
    exact_voice: bool = False,
) -> dict[str, Any]:
    """Use an installed Windows speech voice without requiring another API key."""
    if not text.strip():
        raise ValueError("speech text cannot be empty")
    script = r"""
$ErrorActionPreference = "Stop"
$textPath = $env:ZJ_TTS_TEXT_PATH
$outputPath = $env:ZJ_TTS_OUTPUT_PATH
$voicePreference = $env:ZJ_TTS_VOICE
$rateValue = [int]$env:ZJ_TTS_RATE
$text = [System.IO.File]::ReadAllText($textPath, [System.Text.Encoding]::UTF8)
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $synth.GetInstalledVoices()
$zhVoices = @($voices | Where-Object { $_.VoiceInfo.Culture.Name -like "zh-CN*" })
$gender = if ($voicePreference -like "*男声*" -or $voicePreference -like "*Yun*") { "Male" } else { "Female" }
$zh = $zhVoices | Where-Object { $_.VoiceInfo.Gender.ToString() -eq $gender } | Select-Object -First 1
if ($null -eq $zh) { $zh = $zhVoices | Select-Object -First 1 }
if ($env:ZJ_TTS_EXACT_VOICE -eq "1") {
  $synth.SelectVoice($voicePreference)
} elseif ($null -ne $zh) {
  $synth.SelectVoice($zh.VoiceInfo.Name)
}
$synth.Rate = [Math]::Max(-10, [Math]::Min(10, $rateValue))
$synth.SetOutputToWaveFile($outputPath)
$synth.Speak($text)
$selectedVoice = $synth.Voice.Name
$synth.Dispose()
$selectedVoice
"""
    text_path = output_path.with_suffix(".txt")
    text_path.write_text(text, encoding="utf-8")
    environment = os.environ.copy()
    environment["ZJ_TTS_TEXT_PATH"] = str(text_path.resolve())
    environment["ZJ_TTS_OUTPUT_PATH"] = str(output_path.resolve())
    environment["ZJ_TTS_VOICE"] = voice
    environment["ZJ_TTS_EXACT_VOICE"] = "1" if exact_voice else "0"
    environment["ZJ_TTS_RATE"] = str(round((float(rate) - 1.0) * 5))
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env=environment,
            text=True,
            capture_output=True,
            check=False,
            timeout=90,
        )
    finally:
        text_path.unlink(missing_ok=True)
    if result.returncode != 0 or not output_path.exists() or output_path.stat().st_size < 1000:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(detail or "Windows system speech synthesis failed")
    return {
        "path": str(output_path),
        "provider": "windows-system-speech",
        "model": (result.stdout or "installed-system-voice").strip() or "installed-system-voice",
    }
