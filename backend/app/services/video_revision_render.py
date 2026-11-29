"""Rebuild only the affected picture intervals of a rendered work."""
from __future__ import annotations

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..models import now_iso
from ..providers.media_ffmpeg import (
    AIGC_LABEL_TEXT, XFADE_PRESETS, aigc_label_filter, run_ffmpeg,
)
from .renderer import VIDEO_CRF, VIDEO_PRESET, VideoRenderer


def probe_video(path: Path) -> dict:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,width,height,avg_frame_rate,nb_frames,duration:format=duration",
             "-of", "json", str(path)], check=True, capture_output=True, timeout=20,
        )
        data = json.loads(result.stdout)
        video = next(stream for stream in data["streams"] if stream["codec_type"] == "video")
        duration = float(video.get("duration", data["format"].get("duration", 0)))
        fps = float(Fraction(video["avg_frame_rate"])) if video.get("avg_frame_rate") not in (None, "0/0") else 0
        return {**video, "fps": fps, "seconds": duration,
                "frames": int(video.get("nb_frames", round(duration * fps))),
                "audio": any(stream["codec_type"] == "audio" for stream in data["streams"])}
    except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as exc:
        raise ValueError(f"无法读取视频规格：{path.name}") from exc


def source_span(path: Path, start: float, duration: float, fps: float, order: int) -> None:
    if probe_video(path)["seconds"] + 1 / fps + 1e-6 < start + duration:
        raise ValueError(f"第 {order} 镜的素材余量不足，需要 {duration:.2f} 秒（含转场）")


def render_requirements(task: dict, directory: Path) -> list[str]:
    render = task.get("render") or {}
    shots = task.get("shots") or []
    missing = []
    if task.get("status") != "completed" or not (directory / "final.mp4").is_file():
        missing.append("可播放的成片")
    timeline = render.get("shot_timeline") or []
    transitions = render.get("transitions") or []
    focus_points = render.get("focus_points") or []
    ids = [shot["id"] for shot in shots]
    if (not ids or [row.get("shot_id") for row in timeline] != ids
            or len(transitions) != len(ids) - 1
            or [row.get("id") for row in render.get("shots", [])] != ids
            or [row.get("shot_id") for row in focus_points] != ids
            or not render.get("resolution") or not render.get("total_duration")
            or not task.get("input", {}).get("fps")):
        missing.append("精确镜头时间轴、转场或渲染参数")
    if not (directory / "subtitles.srt").is_file():
        missing.append("原字幕文件")
    if render.get("has_burned_subtitles") and not (directory / "subtitles.ass").is_file():
        missing.append("原字幕烧录样式")
    font = render.get("aigc_label_font")
    if render.get("has_burned_aigc_label") and (not font or not Path(font).is_file()):
        missing.append("原 AIGC 标识字体")
    unavailable = [str(index) for index, key in enumerate(ids, 1)
                   if not (directory / f"{key}.mp4").is_file()]
    if unavailable:
        missing.append("逐镜片段（第 " + "、".join(unavailable) + " 镜）")
    return missing


def _ffmpeg(args: list[str], message: str, *, cwd: Path | None = None) -> None:
    result = run_ffmpeg(args, cwd=cwd)
    if result.returncode:
        raise RuntimeError(f"{message}：{result.stderr.strip()}")


def _copy_segment(source: Path, target: Path) -> None:
    if target.is_file():
        return
    try:
        target.hardlink_to(source)
    except OSError:
        shutil.copy2(source, target)


def _effect_filters(effects: list[dict], width: int, height: int) -> list[str]:
    filters = []
    for effect in effects:
        zoom, x, y = (effect.get(key, default) for key, default in (
            ("zoom", 1), ("crop_x", .5), ("crop_y", .5),
        ))
        if zoom != 1:
            crop_width = int(width / zoom) // 2 * 2
            crop_height = int(height / zoom) // 2 * 2
            filters.extend([
                f"crop={crop_width}:{crop_height}:(in_w-out_w)*{x:.6f}:(in_h-out_h)*{y:.6f}",
                f"scale={width}:{height}:flags=bicubic",
            ])
        brightness = effect.get("brightness", 0)
        if brightness:
            filters.append(f"eq=brightness={brightness:.6f}")
        tone = effect.get("tone", "neutral")
        if tone != "neutral":
            shift = .08 if tone == "warm" else -.08
            filters.append(f"colorbalance=rm={shift:.2f}:bm={-shift:.2f}")
    return filters


def render_revision(
    task: dict, base: Path, directory: Path, media_prefix: str, changes: dict[str, dict],
) -> dict[str, Any]:
    render = task["render"]
    shots = task["shots"]
    fps = int(task["input"]["fps"])
    width, height = map(int, render["resolution"].split("x"))
    baseline = probe_video(base / "final.mp4")
    if (baseline["width"], baseline["height"], baseline["fps"]) != (width, height, fps):
        raise ValueError("原成片的实际画幅或帧率与渲染记录不一致")
    total = baseline["frames"]
    if not total or total != round(float(render["total_duration"]) * fps):
        raise ValueError("原成片的总帧数与渲染记录不一致")
    timeline = render["shot_timeline"]
    boundaries = [round(row["start"] * fps) for row in timeline[1:]]
    transitions = render["transitions"]
    fades = [round(row["duration_sec"] * fps) for row in transitions]
    ends = [*boundaries, total]
    starts = [0, *boundaries]
    offsets = [boundary - fade // 2 for boundary, fade in zip(boundaries, fades)]
    ranges = []
    segments = []
    directory.mkdir(parents=True, exist_ok=True)
    renderer = VideoRenderer(directory.parent)
    recipes = dict(render.get("revision_recipes") or {})
    for index, (shot, focus) in enumerate(zip(shots, render["focus_points"])):
        key = shot["id"]
        source = base / f"{key}.mp4"
        target = directory / f"{key}.mp4"
        segments.append(target)
        change = changes.get(key)
        if not change:
            _copy_segment(source, target)
            continue
        segment = probe_video(source)
        segment_frames = segment["frames"]
        if segment_frames <= 0 or segment["fps"] != fps:
            raise ValueError(f"第 {shot['order']} 镜的原片段帧率或帧数不一致")
        recipe = recipes.get(key, {})
        effect = change["effects"]
        effects = [*recipe.get("effects", []), effect] if effect else list(recipe.get("effects", []))
        replace = change["action"] in {"replace", "regenerate"}
        clip_start = change.get("clip_start", 0 if replace else recipe.get("clip_start", 0))
        if replace or "clip_start" in change:
            raw = Path(shot["asset_local_path"])
            duration = segment_frames / fps
            if shot["asset_media_type"] == "video":
                source_span(raw, clip_start, duration, fps, shot["order"])
            normalized = directory / f"{key}-normalized.mp4"
            motion = focus.get("motion")
            if motion not in {"push", "pull", "gentle"}:
                saved_motion = str(shot.get("motion") or "auto")
                motion = ("push", "pull", "gentle")[index % 3] if saved_motion == "auto" else saved_motion
            renderer._render_shot(
                raw, normalized, duration, render["resolution"], fps, media_type=shot["asset_media_type"],
                clip_start=clip_start, focus=(focus.get("x", .5), focus.get("y", .5)),
                motion=motion, grade=render.get("shot_grade", task.get("audio", {}).get("grade")),
            )
            source = normalized
            filters = _effect_filters(effects, width, height)
        else:
            filters = _effect_filters([effect], width, height)
        if filters:
            _ffmpeg(["-i", str(source), "-vf", ",".join(filters), "-an", "-c:v", "libx264",
                     "-pix_fmt", "yuv420p", "-preset", VIDEO_PRESET, "-crf", VIDEO_CRF,
                     str(target)], f"第 {shot['order']} 镜调整失败")
        else:
            shutil.copy2(source, target)
        if probe_video(target)["frames"] != segment_frames:
            raise RuntimeError(f"第 {shot['order']} 镜的修订片段帧数发生变化")
        recipes[key] = {"effects": effects, "clip_start": clip_start}
        left = offsets[index - 1] if index else starts[index]
        right = (offsets[index] + fades[index]) if index < len(offsets) else ends[index]
        ranges.append((max(0, left), min(total, right)))

    graph = []
    current = "0:v"
    for index, (row, offset, fade) in enumerate(zip(transitions, offsets, fades), 1):
        if row["from"] != shots[index - 1]["id"] or row["to"] != shots[index]["id"]:
            raise ValueError("转场记录与镜头顺序不一致")
        style = row["style"]
        if style not in XFADE_PRESETS.values() or fade < 1 or offset < 0:
            raise ValueError("原转场参数不可复用")
        graph.append(f"[{current}][{index}:v]xfade=transition={style}:duration={fade/fps:.9f}:"
                     f"offset={offset/fps:.9f}[x{index}]")
        current = f"x{index}"
    graph.append(f"[{current}]tpad=stop_mode=clone:stop_duration={total/fps:.3f},"
                 f"fps={fps},trim=end_frame={total},setpts=PTS-STARTPTS[v]")
    silent = directory / "silent.mp4"
    inputs = [arg for segment in segments for arg in ("-i", str(segment))]
    video_encoding = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", VIDEO_PRESET, "-crf", VIDEO_CRF]
    _ffmpeg([*inputs, "-filter_complex_threads", "1", "-filter_complex", ";".join(graph), "-map", "[v]",
             "-an", *video_encoding, str(silent)], "镜头合成失败")
    shutil.copy2(base / "subtitles.srt", directory / "subtitles.srt")
    overlays = []
    if render.get("has_burned_subtitles"):
        shutil.copy2(base / "subtitles.ass", directory / "subtitles.ass")
        overlays.append("subtitles=subtitles.ass")
    if render.get("has_burned_aigc_label"):
        overlays.append(aigc_label_filter(AIGC_LABEL_TEXT, width, height, Path(render["aigc_label_font"])))
    assembled = silent
    if overlays:
        assembled = directory / "overlaid.mp4"
        renderer._burn_overlays(directory, silent, assembled, overlays)

    # Frames outside the edited ranges come directly from the prior delivery.
    # The half-frame margin makes the enable expression independent of timebase rounding.
    enable = "+".join(f"gte(t,{(left-.5)/fps:.9f})*lt(t,{(right-.5)/fps:.9f})" for left, right in ranges)
    clock = f"settb=AVTB,setpts=N/({fps}*TB)"
    graph = f"[0:v]{clock}[old];[1:v]{clock}[new];[old][new]overlay=enable='{enable}'[v]"
    picture = directory / "picture.mp4"
    _ffmpeg(["-i", str(base / "final.mp4"), "-i", str(assembled), "-filter_complex_threads", "1",
             "-filter_complex", graph, "-map", "[v]", "-frames:v", str(total),
             "-an", *video_encoding, str(picture)], "局部画面替换失败")
    final = directory / "final.mp4"
    _ffmpeg(["-i", str(picture), "-i", str(base / "final.mp4"), "-map", "0:v:0", "-map", "1:a?",
             "-map_metadata", "1", "-c", "copy", "-movflags", "+faststart", str(final)], "复制原混合音轨失败")
    delivery = probe_video(final)
    if any(delivery[key] != baseline[key] for key in ("width", "height", "fps", "frames", "audio")):
        raise RuntimeError("修订成片的画幅、帧率、总帧数或音轨与原片不一致")
    picture.unlink()
    cover = run_ffmpeg(["-i", str(final), "-frames:v", "1", "-q:v", "3", str(directory / "cover.jpg")])
    revised = {key: value for key, value in render.items() if key != "visual_qa"}
    assets = {record["shot_id"]: record for record in task["assets"]}
    revised.update(
        video_url=f"{media_prefix}/final.mp4", video_local_path=str(final),
        subtitle_url=f"{media_prefix}/subtitles.srt",
        cover_url=f"{media_prefix}/cover.jpg" if cover.returncode == 0 else "",
        revision_recipes=recipes, affected_frames=ranges, frame_count=total, rendered_at=now_iso(),
        shots=[{**row, "library_asset_id": shot.get("library_asset_id", ""),
                "provenance": assets.get(shot["id"], {}).get("provenance", {})}
               for row, shot in zip(render["shots"], shots)],
    )
    return revised
