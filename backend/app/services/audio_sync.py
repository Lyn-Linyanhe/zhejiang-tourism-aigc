"""Measured per-shot narration assembly and cue generation."""

from __future__ import annotations

import math

import hashlib
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from ..providers.audio_runtime import AudioRuntimeClient
from ..providers.contract import AudioResult, Cue
from ..providers.media_ffmpeg import run_ffmpeg, validate_audio_file
from ..providers.tts import (
    OpenAICompatibleTTSProvider,
    effective_minimax_api_key,
    generate_doubao_tts,
    generate_edge_tts,
    generate_kling_tts,
    generate_mimo_tts,
    generate_minimax_tts,
    generate_seed_tts,
    generate_qwen_tts,
    generate_system_speech,
    edge_voice_name,
)
from .voice_studio import plan_segments, phrase_parameters
from .catalog import bank_voices, kling_voices


SILENCE_BETWEEN_SHOTS = 0.150

# 神经 TTS 每条合成音频首尾都自带 0.2~0.6 秒静音，长度还随句尾标点变化。
# 原样拼接时这段内边距会让语流拖沓、节奏不可控，所以合成后先裁掉首尾静音
# （各留 50ms 防削掉气口），再用下面的常量显式补停顿。上传音频不裁不补。
TRIM_EDGE_PADDING_SEC = 0.05
TRIM_THRESHOLD_DB = -45
SENTENCE_GAP_SEC = 0.220
SHOT_GAP_TTS_SEC = 0.300

_TRIM_FILTER = (
    "silenceremove=start_periods=1:start_threshold="
    f"{TRIM_THRESHOLD_DB}dB:start_silence={TRIM_EDGE_PADDING_SEC}:detection=peak,"
    "areverse,"
    "silenceremove=start_periods=1:start_threshold="
    f"{TRIM_THRESHOLD_DB}dB:start_silence={TRIM_EDGE_PADDING_SEC}:detection=peak,"
    "areverse"
)

# 为了把旁白压进用户选的秒数，最多把语速提这么多倍。再快就不像人说话了，
# 宁可留一点裁切，也不要交付一个念得像按了快进的配音。
MAX_RATE_SCALE = 1.25


class NarrationTimingError(ValueError):
    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.details = details


def require_narration_fit(
    cues: list[dict[str, Any]], shot_ids: list[str], target: float
) -> None:
    if not cues:
        raise NarrationTimingError("缺少实测旁白时间戳，请重新生成配音。")
    seen: list[str] = []
    previous_end = 0.0
    for cue in cues:
        shot_id = str(cue.get("shot_id") or "")
        start, end = float(cue["start"]), float(cue["end"])
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
            raise NarrationTimingError("旁白时间戳无效，请重新生成配音。")
        if start < previous_end - 0.001:
            raise NarrationTimingError("旁白时间戳重叠，请重新生成配音。")
        if not seen or seen[-1] != shot_id:
            seen.append(shot_id)
        previous_end = end
    if seen != shot_ids:
        raise NarrationTimingError("实测旁白与分镜顺序或覆盖范围不一致，请重新生成配音。")
    if previous_end > target + 0.001:
        affected = list(dict.fromkeys(
            str(cue["shot_id"]) for cue in cues if float(cue["end"]) > target + 0.001
        ))
        orders = "、".join(str(shot_ids.index(shot_id) + 1) for shot_id in affected)
        overrun = round(previous_end - target, 3)
        minimum = math.ceil(previous_end)
        raise NarrationTimingError(
            f"旁白超出目标 {overrun:.3f} 秒，涉及第 {orders} 镜。"
            f"请缩短这些镜头的旁白、替换录音，或将成片时长调整到至少 {minimum} 秒。",
            affected_shots=affected, overrun_sec=overrun, target_sec=target,
            last_cue_sec=round(previous_end, 3), suggested_duration=minimum,
        )


def probe_audio(path: Path) -> dict[str, Any]:
    completed = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate,channels,codec_name:format=duration",
            "-of",
            "json",
            path.name,
        ],
        cwd=path.parent,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or f"ffprobe failed: {path}")
    payload = json.loads(completed.stdout)
    stream = (payload.get("streams") or [{}])[0]
    return {
        "duration": float(payload.get("format", {}).get("duration", 0.0)),
        "sample_rate": int(stream.get("sample_rate", 0) or 0),
        "channels": int(stream.get("channels", 0) or 0),
        "codec_name": str(stream.get("codec_name", "")),
    }


def _trim_segment_edges(path: Path) -> dict[str, Any]:
    """裁掉合成片段首尾的引擎静音，返回裁剪后的音频信息。

    只对 TTS 片段调用；上传音频是用户原始素材，不做处理。裁完比原长还短很多
    说明这段本来就没几句人声（或者检测阈值不合适），此时保留原样更安全。
    """
    before = probe_audio(path)
    temporary = path.with_name(path.stem + ".trim" + path.suffix)
    completed = run_ffmpeg(
        [
            "-i", str(path),
            "-af", _TRIM_FILTER,
            "-ac", "1",
            "-ar", "48000",
            "-sample_fmt", "s16",
            "-c:a", "pcm_s16le",
            str(temporary),
        ]
    )
    if completed.returncode != 0 or not temporary.is_file():
        temporary.unlink(missing_ok=True)
        return before
    after = probe_audio(temporary)
    if after["duration"] < 0.08 or after["duration"] < before["duration"] * 0.25:
        temporary.unlink(missing_ok=True)
        return before
    os.replace(temporary, path)
    return after


def _atomic_normalize(source: Path, output: Path) -> dict[str, Any]:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".tmp" + output.suffix)
    result = run_ffmpeg(
        [
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-sample_fmt",
            "s16",
            "-c:a",
            "pcm_s16le",
            str(temporary),
        ]
    )
    if result.returncode != 0:
        temporary.unlink(missing_ok=True)
        raise RuntimeError(result.stderr.strip() or "Audio normalization failed")
    validate_audio_file(temporary)
    info = probe_audio(temporary)
    if info["sample_rate"] != 48000 or info["channels"] != 1:
        temporary.unlink(missing_ok=True)
        raise RuntimeError("Normalized shot audio is not 48 kHz mono")
    os.replace(temporary, output)
    return info


class PerShotAudioBuilder:
    def __init__(self, settings: Any, runtime: AudioRuntimeClient) -> None:
        self.settings = settings
        self.runtime = runtime
        self.cache_dir = settings.data_dir / "audio-cache"
        self._cache_lock = threading.RLock()

    @staticmethod
    def _cache_key(
        provider: str, model: str, voice: str, rate: float, text: str, pitch: float = 0.0
    ) -> str:
        text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        payload = json.dumps(
            {
                "provider": provider,
                "version": "voice-studio-v1",
                "model": model,
                "voice": voice,
                "rate": round(float(rate), 4),
                # 音高必须进缓存键：只改音高时若键不变，会命中旧音频，
                # 用户看到"改了没效果"。
                "pitch": round(float(pitch), 2),
                "text_sha256": text_hash,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _synthesize_cached(
        self, text: str, voice: str, rate: float, force_provider: str = "", pitch: float = 0.0,
    ) -> tuple[Path, dict[str, Any]]:
        # Previews and rendering share files; avoid simultaneous partial writes.
        with self._cache_lock:
            return self._synthesize_cached_locked(text, voice, rate, force_provider, pitch)

    def _synthesize_cached_locked(
        self,
        text: str,
        voice: str,
        rate: float,
        force_provider: str = "",
        pitch: float = 0.0,
    ) -> tuple[Path, dict[str, Any]]:
        attempts: list[tuple[str, str]] = []
        preference = force_provider or str(getattr(self.settings, "tts_provider", "windows"))
        if preference in {"tianyi", "reselect"}:
            raise ValueError("原声库已停用，请重新选择音色后合成")
        if preference == "voicebank" and voice not in bank_voices(self.settings):
            raise ValueError("该音色已从服务端声库移除，请重新选择")
        minimax_key = effective_minimax_api_key(self.settings)
        minimax_base = str(getattr(self.settings, "minimax_tts_base_url", "") or "").strip()
        minimax_model = str(getattr(self.settings, "minimax_tts_model", "minimax-speech-2.8-hd") or "minimax-speech-2.8-hd").strip()
        seed_base = str(getattr(self.settings, "seed_tts_base_url", "") or "").strip()
        seed_key = str(getattr(self.settings, "seed_tts_api_key", "") or "").strip()
        seed_model = str(getattr(self.settings, "seed_tts_model", "seed-tts-2.0") or "seed-tts-2.0").strip()
        tts_base = str(getattr(self.settings, "tts_base_url", "") or "").strip()
        tts_key = str(getattr(self.settings, "tts_api_key", "") or "").strip()
        tts_model = str(getattr(self.settings, "tts_model", "") or "").strip()
        gateway_key = (
            self.settings.minimax_tts_api_key
            or self.settings.image_api_key
            or self.settings.video_api_key
        )
        # 引擎 → (provider, model, base_url)。新增引擎时三处要同步：
        # 这里、models.py 的 voice_engine 白名单、catalog.voice_engine_groups。
        gateway_engines: dict[str, tuple[str, str, str]] = {
            "minimax": ("minimax-tts", self.settings.minimax_tts_model, self.settings.minimax_tts_base_url),
            "minimax-tts": ("minimax-tts", self.settings.minimax_tts_model, self.settings.minimax_tts_base_url),
            "minimax-turbo": ("minimax-tts", "minimax-speech-2.8-turbo", self.settings.minimax_tts_base_url),
            "doubao": ("doubao-tts", self.settings.doubao_tts_resource_id, self.settings.doubao_tts_base_url),
            "qwen": ("qwen-tts", "qwen-audio-3.1-tts-flash", self.settings.qwen_tts_ws_url),
            "mimo": ("mimo-tts", "mimo-v2.5-tts", self.settings.mimo_tts_base_url),
            "kling": ("kling-tts", "kling-tts", self.settings.kling_tts_base_url),
        }
        if preference in {"windows", "windows-system-speech"}:
            attempts.append(("windows-system-speech", "installed-system-voice"))
        elif preference in {"seed", "seed-tts", "ark-tts"}:
            if not seed_base or not seed_key:
                raise RuntimeError("Seed TTS 未配置：需要 SEED_TTS_BASE_URL 和 SEED_TTS_API_KEY")
            attempts.append(("seed-tts", seed_model))
        elif preference in gateway_engines:
            provider_name, model_name, base_url = gateway_engines[preference]
            # MiniMax 走 effective key（允许本机网关的环回默认值），其余引擎共用网关 key。
            engine_key = minimax_key if provider_name == "minimax-tts" else gateway_key
            if not engine_key:
                raise RuntimeError(
                    "联网语音未配置：需要 MINIMAX_TTS_API_KEY，"
                    "或同网关的 IMAGE_API_KEY / VIDEO_API_KEY"
                )
            if not base_url:
                raise RuntimeError(f"{preference} 语音缺少服务地址")
            if provider_name == "kling-tts" and not kling_voices(self.settings):
                raise RuntimeError(
                    "可灵语音需要先在 KLING_TTS_VOICES 里配置 voice_id"
                    "（从可灵官方音色试听表获取）"
                )
            attempts.append((provider_name, model_name))
        elif preference in {"voicebank", "openai", "openai-compatible-tts"}:
            if not tts_base or not tts_key:
                raise RuntimeError("TTS_PROVIDER=openai requires TTS_BASE_URL and TTS_API_KEY")
            attempts.append(("openai-compatible-tts", tts_model))
        elif preference == "edge":
            edge_voice = edge_voice_name(voice)
            attempts.append(("edge-tts", edge_voice))
        elif preference == "auto":
            auto_minimax_key = effective_minimax_api_key(self.settings, allow_loopback=False)
            if tts_base and tts_key:
                attempts.append(("openai-compatible-tts", tts_model))
            elif seed_base and seed_key:
                attempts.append(("seed-tts", seed_model))
            elif minimax_base and auto_minimax_key:
                minimax_key = auto_minimax_key
                attempts.append(("minimax-tts", minimax_model))
            attempts.extend(
                [
                    ("edge-tts", edge_voice_name(voice)),
                    ("windows-system-speech", "installed-system-voice"),
                ]
            )
        else:
            raise ValueError(f"Unsupported TTS_PROVIDER: {preference}")

        errors: list[str] = []
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        for provider, model in attempts:
            cache_model = (
                f"{tts_base}|{model}|voice-id-v2"
                if provider == "openai-compatible-tts"
                else f"{seed_base}|{model}|voice-id-v1"
                if provider == "seed-tts"
                else f"{gateway_engines.get(preference, ('', '', ''))[2]}|{model}|voice-id-v2"
                if provider in {"minimax-tts", "doubao-tts", "qwen-tts", "mimo-tts", "kling-tts"}
                else model
            )
            key = self._cache_key(provider, cache_model, voice, rate, text, pitch)
            cached = self.cache_dir / f"{key}.wav"
            metadata = cached.with_suffix(".json")
            if cached.is_file():
                try:
                    info = probe_audio(cached)
                    if info["sample_rate"] == 48000 and info["channels"] == 1:
                        saved = json.loads(metadata.read_text(encoding="utf-8")) if metadata.exists() else {}
                        return cached, {
                            "provider": provider,
                            "model": model,
                            "cache_key": key,
                            "cache_hit": True,
                            **saved,
                            "fallback_errors": errors.copy(),
                        }
                except Exception:
                    cached.unlink(missing_ok=True)

            raw_suffix = (
                ".mp3"
                if provider in {"edge-tts", "minimax-tts", "seed-tts", "doubao-tts", "qwen-tts", "kling-tts"}
                else ".wav"
            )
            raw = self.cache_dir / f"{key}.raw{raw_suffix}"
            billing = {}
            voice_id = voice
            try:
                if provider == "openai-compatible-tts":
                    result = OpenAICompatibleTTSProvider(
                        tts_base,
                        tts_key,
                        tts_model,
                    ).synthesize(text, raw, voice if preference == "voicebank" else {"女声": "alloy", "男声": "onyx"}.get(voice, voice), rate=rate)
                    model = result.model
                    billing = {key: result.event.get(key) for key in ("request_id", "billing_instrumented")}
                elif provider == "seed-tts":
                    speech = generate_seed_tts(
                        text, raw, voice, rate,
                        base_url=seed_base,
                        api_key=seed_key,
                        model=model,
                    )
                    model = str(speech.get("model", model))
                    voice_id = str(speech.get("voice_id") or voice)
                    billing = {"request_id": speech.get("request_id")}
                elif provider == "minimax-tts":
                    speech = generate_minimax_tts(
                        text, raw, voice, rate,
                        base_url=minimax_base,
                        api_key=minimax_key,
                        model=model,
                        pitch_hz=pitch,
                    )
                    model = str(speech.get("model", model))
                    voice_id = str(speech.get("voice_id") or voice)
                    billing = {"request_id": speech.get("request_id")}
                    if speech.get("pitch_semitone") is not None:
                        billing["pitch_semitone"] = speech["pitch_semitone"]
                elif provider == "doubao-tts":
                    speech = generate_doubao_tts(
                        text, raw, voice, rate,
                        base_url=self.settings.doubao_tts_base_url,
                        api_key=gateway_key,
                        resource_id=model,
                    )
                    model = str(speech.get("model", model))
                    voice_id = str(speech.get("voice_id") or voice)
                elif provider == "qwen-tts":
                    speech = generate_qwen_tts(
                        text, raw, voice, rate,
                        ws_url=self.settings.qwen_tts_ws_url,
                        api_key=gateway_key,
                        model=model,
                    )
                    model = str(speech.get("model", model))
                    voice_id = str(speech.get("voice_id") or voice)
                    billing = {"request_id": speech.get("request_id")}
                elif provider == "mimo-tts":
                    speech = generate_mimo_tts(
                        text, raw, voice, rate,
                        base_url=self.settings.mimo_tts_base_url,
                        api_key=gateway_key,
                        model=model,
                        pitch_hz=pitch,
                    )
                    model = str(speech.get("model", model))
                    voice_id = str(speech.get("voice_id") or voice)
                    billing = {"request_id": speech.get("request_id")}
                elif provider == "kling-tts":
                    voice_map = kling_voices(self.settings)
                    resolved = voice_map.get(voice) or (voice if voice in voice_map.values() else "")
                    if not resolved:
                        raise RuntimeError("可灵音色不在 KLING_TTS_VOICES 配置里")
                    speech = generate_kling_tts(
                        text, raw, resolved, rate,
                        base_url=self.settings.kling_tts_base_url,
                        api_key=gateway_key,
                    )
                    model = str(speech.get("model", model))
                    voice_id = str(speech.get("voice_id") or resolved)
                    billing = {"request_id": speech.get("request_id")}
                elif provider == "edge-tts":
                    edge = generate_edge_tts(
                        text, raw, voice, rate, self.runtime, pitch_hz=pitch
                    )
                    model = str(edge.get("model", model))
                else:
                    windows = generate_system_speech(text, raw, voice, rate)
                    model = str(windows.get("model", model))
                info = _atomic_normalize(raw, cached)
                raw.unlink(missing_ok=True)
                details = {
                    "model": model,
                    "pitch_applied": provider in {"edge-tts", "minimax-tts", "mimo-tts"},
                }
                details["voice_id"] = voice_id
                metadata.write_text(json.dumps(details, ensure_ascii=False), encoding="utf-8")
                return cached, {
                    "provider": provider,
                    "model": model,
                    "cache_key": key,
                    "cache_hit": False,
                    "duration_sec": info["duration"],
                    **details,
                    **billing,
                    "fallback_errors": errors.copy(),
                }
            except Exception as exc:
                raw.unlink(missing_ok=True)
                errors.append(f"{provider}: {exc}")
                if force_provider or provider == "openai-compatible-tts":
                    break
        raise RuntimeError("No usable per-shot TTS provider: " + " | ".join(errors))

    @staticmethod
    def _plan_segments(text: str, subtitle: str) -> list[tuple[str, str]]:
        """按完整句子配对字幕，逗号/顿号保留在同一次合成中。"""
        return plan_segments(text, subtitle)

    def _silence_file(self, output_dir: Path, seconds: float) -> Path:
        """按时长生成（并复用）一段静音。文件名带毫秒数，便于分辨句间/镜间停顿。"""
        key = int(round(seconds * 1000))
        target = output_dir / f"silence-{key}ms.wav"
        if target.is_file():
            try:
                info = probe_audio(target)
                if info["sample_rate"] == 48000 and info["channels"] == 1:
                    return target
            except Exception:
                pass
        temporary = output_dir / f"silence-{key}ms.tmp.wav"
        generated = run_ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000:cl=mono",
                "-t",
                f"{seconds:.3f}",
                "-c:a",
                "pcm_s16le",
                str(temporary),
            ]
        )
        if generated.returncode != 0:
            temporary.unlink(missing_ok=True)
            raise RuntimeError(generated.stderr.strip() or "Cannot create silence segment")
        os.replace(temporary, target)
        return target

    def _assemble_voice(
        self,
        entries: list[tuple[Path, float]],
        output_dir: Path,
        expected_duration: float,
    ) -> Path:
        """按 (片段, 片段之后的停顿秒数) 顺序拼接成人声轨。"""
        concat_entries: list[Path] = []
        for index, (segment, gap) in enumerate(entries):
            concat_entries.append(segment)
            if gap > 0 and index < len(entries) - 1:
                concat_entries.append(self._silence_file(output_dir, gap))
        concat = output_dir / "voice-concat.txt"
        concat.write_text(
            "\n".join(
                f"file '{path.relative_to(output_dir).as_posix().replace(chr(39), chr(39) + chr(92) + chr(39))}'"
                for path in concat_entries
            ),
            encoding="utf-8",
        )
        output = output_dir / "voice.wav"
        temporary = output_dir / "voice.tmp.wav"
        result = run_ffmpeg(
            [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                concat.name,
                "-t",
                f"{expected_duration:.6f}",
                "-c:a",
                "pcm_s16le",
                "-ar",
                "48000",
                "-ac",
                "2",
                temporary.name,
            ],
            cwd=output_dir,
        )
        if result.returncode != 0:
            temporary.unlink(missing_ok=True)
            raise RuntimeError(result.stderr.strip() or "Per-shot voice concat failed")
        validate_audio_file(temporary)
        os.replace(temporary, output)
        return output

    def _synthesize_timeline(
        self,
        shots: list[Any],
        voice: str,
        rate: float,
        pitch: float,
        force_provider: str,
        segment_dir: Path,
        style: str = "natural",
        expressiveness: float = 0.5,
    ) -> dict[str, Any]:
        """按镜头逐句合成，返回整条人声时间轴。

        单独成方法是因为超时长时要换一档语速重跑：合成之前量不出真实总长，
        必须先跑一轮才知道该不该提速。
        """
        cues: list[Cue] = []
        traces: list[dict[str, Any]] = []
        entries: list[tuple[Path, float]] = []
        elapsed = 0.0
        speech_total = 0.0
        synthesized = 0
        for index, shot in enumerate(shots):
            shot_id = str(getattr(shot, "id", f"shot_{index + 1}"))
            text = str(getattr(shot, "narration", "") or "").strip()
            subtitle = str(getattr(shot, "subtitle", "") or text).strip()
            if not text:
                raise ValueError(f"Shot {shot_id} narration is empty")
            uploaded_value = str(getattr(shot, "audio_local_path", "") or "").strip()
            uploaded = Path(uploaded_value) if uploaded_value else None
            # 完整句子由引擎连读，避免逗号处重启韵律；上传音频不切分。
            use_upload = bool(uploaded and uploaded.is_file())
            if force_provider in {"upload", "xstudio"} and not use_upload:
                raise ValueError(f"镜头 {shot_id} 尚未绑定配音音频；请在上传配音区域选择该镜头并上传音频。")
            plan = [(text, subtitle)] if use_upload else self._plan_segments(text, subtitle)
            shot_start = elapsed
            for piece_index, (speech, cue_text) in enumerate(plan):
                is_last_piece = piece_index == len(plan) - 1
                params = phrase_parameters(speech, style=style, strength=expressiveness, rate=rate, pitch=pitch, clip=shot)
                if use_upload:
                    source = uploaded
                    trace = {
                        "provider": "local-upload",
                        "model": "uploaded-shot-audio",
                        "cache_hit": False,
                    }
                else:
                    source, trace = self._synthesize_cached(
                        speech, voice, params["rate"], force_provider, params["pitch_hz"]
                    )
                    synthesized += 1
                trace["source_path"] = str(source.resolve())
                normalized = segment_dir / (
                    f"{shot_id}.wav" if len(plan) == 1 else f"{shot_id}-{piece_index + 1}.wav"
                )
                info = _atomic_normalize(source, normalized)
                if not use_upload:
                    # 引擎自带的句尾静音长短不一，裁掉后统一由 gap 控制节奏
                    info = _trim_segment_edges(normalized)
                duration = float(info["duration"])
                cue = Cue(
                    shot_id=shot_id,
                    start=round(elapsed, 6),
                    end=round(elapsed + duration, 6),
                    text=cue_text,
                )
                cue.validate()
                cues.append(cue)
                trace.update(
                    {
                        "shot_id": shot_id,
                        "piece": piece_index + 1,
                        "segment_path": str(normalized),
                        "segment_duration": duration,
                        "sample_rate": info["sample_rate"],
                        "channels": info["channels"],
                        "text": speech,
                        "start": cue.start,
                        "end": cue.end,
                        "prosody": params if not use_upload else {"source": "imported", "applied": False},
                    }
                )
                traces.append(trace)
                if is_last_piece:
                    requested_gap = getattr(shot, "voice_pause_after", None)
                    default_gap = SILENCE_BETWEEN_SHOTS if use_upload else SHOT_GAP_TTS_SEC
                    gap = (default_gap if requested_gap is None else requested_gap) if index < len(shots) - 1 else 0.0
                else:
                    # 每条片段已经裁掉了引擎内边距，句间停顿必须自己补，
                    # 否则两句会连成一个没有换气的长句。
                    gap = SENTENCE_GAP_SEC
                entries.append((normalized, gap))
                speech_total += duration
                elapsed = cue.end + gap
            # 镜头时长必须**含**镜后的停顿：各镜时长之和要等于人声轨总长，
            # 画面时间轴才和人声时间轴严丝合缝。少算这一段，每过一个镜头边界
            # 画面就会比声音超前 150ms，八镜累计超过一秒。
            shot.duration_sec = round(elapsed - shot_start, 3)
        return {
            "cues": cues,
            "traces": traces,
            "entries": entries,
            "elapsed": elapsed,
            # 语速只作用在说话的那部分，镜间静音不会跟着缩短，
            # 所以提速比例要按"语音时长"算，不能按总时长算。
            "speech_total": speech_total,
            "synthesized_count": synthesized,
        }

    def build(
        self,
        task_id: str,
        shots: list[Any],
        *,
        voice: str,
        rate: float,
        target_duration: float,
        output_dir: Path | None = None,
        force_provider: str = "",
        pitch: float = 0.0,
        style: str = "natural",
        expressiveness: float = 0.5,
    ) -> AudioResult:
        output_dir = output_dir or self.settings.media_dir / task_id
        output_dir.mkdir(parents=True, exist_ok=True)
        if voice == "无配音":
            return AudioResult(
                voice_path="",
                music_path="",
                cues=[],
                total_duration=float(target_duration),
                target_duration=float(target_duration),
                timing_source="nominal-no-voice",
                event={"type": "audio", "voice_provider": "none"},
            )

        segment_dir = output_dir / "voice-segments"
        segment_dir.mkdir(parents=True, exist_ok=True)

        timeline = self._synthesize_timeline(
            shots, voice, rate, pitch, force_provider, segment_dir, style, expressiveness
        )
        rate_scale = 1.0
        # 中文 TTS 实测在 3.4~3.9 字/秒之间浮动，prompt 里的字数预算压不住这 12% 的
        # 波动。实测总长一旦超出用户选的秒数，超出的部分会被渲染器裁掉——最后一句
        # 听着就是断的。语速是手边唯一能压时长的旋钮，按比值提一档再合成一次。
        # 上传的整段音频提不了速（那是用户给的原始录音），这种情况不重跑。
        silence_total = timeline["elapsed"] - timeline["speech_total"]
        speech_budget = float(target_duration) - silence_total
        if (
            timeline["synthesized_count"] > 0
            and target_duration > 0
            and speech_budget > 0.1
            and timeline["speech_total"] > speech_budget + 0.05
        ):
            scale = min(MAX_RATE_SCALE, timeline["speech_total"] / speech_budget)
            if scale > 1.001:
                rate_scale = scale
                timeline = self._synthesize_timeline(
                    shots, voice, rate * scale, pitch, force_provider, segment_dir, style, expressiveness
                )

        cues: list[Cue] = timeline["cues"]
        traces: list[dict[str, Any]] = timeline["traces"]
        entries: list[tuple[Path, float]] = timeline["entries"]
        elapsed: float = timeline["elapsed"]

        voice_path = self._assemble_voice(entries, output_dir, elapsed)
        measured_total = probe_audio(voice_path)["duration"]
        if abs(measured_total - elapsed) > 0.05:
            raise RuntimeError(
                f"Assembled voice duration differs from measured cues by {abs(measured_total - elapsed):.3f}s"
            )
        if shots:
            shots[-1].duration_sec += measured_total - elapsed
        uploaded_any = any(bool(str(getattr(shot, "audio_local_path", "") or "")) for shot in shots)
        # 编排层从 event 里读 voice_provider / voice_model，缺了会显示成 "none"，
        # 让已经合成好的配音看起来像没生成。这里按段汇总实际用到的 provider。
        result = AudioResult(
            voice_path=str(voice_path),
            music_path="",
            cues=cues,
            total_duration=measured_total,
            target_duration=float(target_duration),
            timing_source="measured-shot-audio",
            provider_trace=traces,
            event={
                "type": "audio",
                "silence_between_shots_ms": round(
                    (SILENCE_BETWEEN_SHOTS if uploaded_any else SHOT_GAP_TTS_SEC) * 1000
                ),
                "sentence_gap_ms": round(SENTENCE_GAP_SEC * 1000),
                "edge_silence_trimmed": not uploaded_any,
                "segment_count": len(entries),
                "clause_level_cues": False,
                "sentence_level_cues": True,
                "prosody_style": style,
                "expressiveness": expressiveness,
                # >1 表示因为超出用户选的秒数而提过语速，值就是实际倍数。
                # 留档是为了以后回看"这段配音为什么比平时快"。
                "rate_scale": round(rate_scale, 3),
                "voice_provider": ",".join(
                    dict.fromkeys(
                        str(item["provider"]) for item in traces if item.get("provider")
                    )
                )
                or "none",
                "voice_model": ",".join(
                    dict.fromkeys(
                        str(item["model"]) for item in traces if item.get("model")
                    )
                )
                or "none",
            },
        )
        result.validate()
        return result
