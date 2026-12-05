"""Same-task video revisions with an atomic version index and isolated artifacts."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from ..models import new_id, now_iso
from ..providers.video import MAX_DURATION, resolve_config
from ..storage import TaskBusyError
from . import knowledge
from .cost import billing_scope
from .library import library_asset_record
from .subject_review import reference_path
from .video_revision_render import probe_video, render_requirements, render_revision, source_span
from .visual_review import build_review, read_review, record_review, video_digest, write_json

if TYPE_CHECKING:
    from .orchestrator import Orchestrator


ACTIVE = {"queued", "running"}
PROVIDERS = {"ai-image", "ai-video", "ai-t2v"}
EFFECTS = {"zoom": (1, 2), "crop_x": (0, 1), "crop_y": (0, 1), "brightness": (-.25, .25)}
_INDEX_DIR = "video-revisions"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _suggest(note: str, media_type: str, providers: list[str]) -> dict:
    """Interpret common, bounded edits locally; leave unclear requests for confirmation."""
    if re.search(r"(?:不要|别|无需|不用|不必).{0,4}(?:重生成|生成|重做|裁切|放大|提亮|压暗|替换|换掉|调)", note):
        return {"action": "manual"}
    if re.search(r"重生成|重新生成|重做|去除|移除|抹掉|改成.{1,24}(场景|天气|时间)", note):
        provider = next((name for name in ("ai-t2v", "ai-video", "ai-image") if name in providers), "")
        return {"action": "regenerate", "provider": provider, "instruction": note} if provider else {"action": "manual"}
    if re.search(r"换成|换掉|换.{0,8}(素材|实拍|画面|镜头)|替换|换一个", note):
        return {"action": "replace"}
    change: dict = {}
    effects: dict = {}
    if re.search(r"太暗|偏暗|提亮|亮一点|调亮|提高亮度|增加亮度", note):
        effects["brightness"] = .08
    if re.search(r"太亮|偏亮|暗一点|压暗|过曝|降低亮度|调暗", note):
        effects["brightness"] = -.08
    if re.search(r"偏冷|暖一点|暖色|调暖|偏暖|冷一点|冷色|调冷", note):
        effects["tone"] = "warm" if re.search(r"偏冷|暖一点|暖色|调暖", note) else "cool"
    if re.search(r"裁切|放大|特写|拉近|构图|偏左|偏右|靠左|靠右", note):
        effects["zoom"] = 1.15
        if re.search(r"左|右", note):
            effects["crop_x"] = .2 if "左" in note else .8
        if re.search(r"上|下", note):
            effects["crop_y"] = .2 if "上" in note else .8
    start = re.search(r"(?:从|取段起点|起点|跳过)\s*(\d+(?:\.\d+)?)\s*秒", note)
    if start and media_type == "video":
        change["clip_start"] = float(start[1])
    if effects:
        change["effects"] = effects
    return {"action": "adjust", **change} if change else {"action": "manual"}


class VideoRevisions:
    def __init__(self, owner: Orchestrator) -> None:
        self.owner = owner

    def root(self, task_id: str) -> Path:
        return self.owner.settings.media_dir / task_id

    def directory(self, task_id: str, version_id: str) -> Path:
        root = self.root(task_id)
        return root if version_id == "original" else root / _INDEX_DIR / version_id

    def _index_path(self, task_id: str) -> Path:
        return self.root(task_id) / _INDEX_DIR / "index.json"

    def _index(self, task_id: str) -> dict:
        path = self._index_path(task_id)
        with self.owner._threads_lock:
            return _read(path) if path.is_file() else {"current": "original", "items": []}

    def _save(self, task_id: str, index: dict) -> None:
        path = self._index_path(task_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, index)

    def has_versions(self, task_id: str) -> bool:
        return bool(self._index(task_id)["items"])

    @staticmethod
    def _item(index: dict, version_id: str) -> dict:
        item = next((entry for entry in index["items"] if entry["id"] == version_id), None)
        if not item:
            raise KeyError("修订版本不存在")
        return item

    def _task(self, task_id: str) -> dict:
        task = self.owner.storage.get_task(task_id)
        if task is None:
            raise KeyError("任务不存在")
        return task

    def _version_task(self, task: dict, version_id: str) -> dict:
        if version_id == "original":
            return task
        version = _read(self.directory(task["id"], version_id) / "version.json")
        audio = {key: value for key, value in (task.get("audio") or {}).items() if key != "subject_reviews"}
        return {**task, **version, "visual_qa": {}, "audio": audio}

    def current(self, task: dict) -> tuple[dict, Path]:
        version_id = self._index(task["id"])["current"]
        return self._version_task(task, version_id), self.directory(task["id"], version_id)

    def with_billing(self, task: dict) -> dict:
        index = self._index(task["id"])
        events = [event for item in index["items"] for event in item["events"]]
        if not events:
            return task
        trace = task.get("trace") or {}
        return {**task, "trace": {**trace, "events": [*trace.get("events", []), *events]}}

    def media_ready(self, task_id: str, version_id: str) -> bool:
        if self.owner.storage.get_task(task_id) is None:
            return False
        try:
            return self._item(self._index(task_id), version_id)["status"] == "ready"
        except KeyError:
            return False

    def providers(self) -> list[dict]:
        available = {row["name"]: row for row in self.owner.registry.describe().get("asset", []) if row["available"]}
        return [available[name] for name in ("ai-image", "ai-t2v", "ai-video")
                if name in available and (name != "ai-video" or "ai-image" in available)]

    def _public(self, task_id: str, index: dict, task: dict | None = None, *, full: bool = True) -> dict:
        original = task if task is not None else self._task(task_id)
        if not full:
            return {"current": index["current"], "busy": any(item["status"] in ACTIVE for item in index["items"])}
        current = self._version_task(original, index["current"])
        missing = render_requirements(current, self.directory(task_id, index["current"]))
        items = []
        for item in index["items"]:
            row = {key: value for key, value in item.items() if key != "request"}
            if item["status"] == "ready":
                row["render"] = self._version_task(original, item["id"])["render"]
            items.append(row)
        return {
            "current": index["current"], "original": original.get("render"), "items": items, "missing": missing,
            "providers": self.providers() if current.get("input", {}).get("visual_usage") != "publication" else [],
        }

    def summary(self, task: dict, *, full: bool = True) -> dict:
        return self._public(task["id"], self._index(task["id"]), task, full=full)

    def version_review(self, task_id: str, version_id: str) -> dict | None:
        task = self._task(task_id)
        if version_id != "original":
            item = self._item(self._index(task_id), version_id)
            if item["status"] != "ready":
                raise ValueError("修订成片尚未完成")
        return read_review(self.directory(task["id"], version_id))

    def _checked_base(self, original: dict, index: dict, payload: dict) -> tuple[dict, Path, dict]:
        version_id = payload.get("base_version")
        if version_id != index["current"]:
            raise TaskBusyError("当前版本已变化，请重新打开修订")
        task = self._version_task(original, version_id)
        base = self.directory(task["id"], version_id)
        missing = render_requirements(task, base)
        if missing:
            raise ValueError("缺少修订资料：" + "、".join(missing))
        review = read_review(base)
        if (not review or review["video_sha256"] != payload.get("video_sha256")
                or video_digest(base / "final.mp4") != review["video_sha256"]):
            raise TaskBusyError("成片或核验证据已变化，请重新打开修订")
        return task, base, review

    def prepare_review(self, task_id: str) -> dict:
        with self.owner._threads_lock:
            original = self._task(task_id)
            task, base = self.current(original)
            missing = render_requirements(task, base)
            if missing:
                raise ValueError("缺少修订资料：" + "、".join(missing))
            worker = self.owner._threads.get(task_id)
            if worker and worker.is_alive():
                raise TaskBusyError("视频正在处理，请稍后重试")
            return read_review(base) or build_review(task, base, media_prefix=task["render"]["video_url"].rsplit("/", 1)[0])

    def save_review(self, task_id: str, payload: dict) -> dict:
        with self.owner._threads_lock:
            original = self._task(task_id)
            version_id = self._index(task_id)["current"]
            supplied_version = payload.get("base_version")
            if supplied_version is not None and supplied_version != version_id:
                raise TaskBusyError("核验对应的成片版本已变化，请重新打开核验")
            task = self._version_task(original, version_id)
            directory = self.directory(task_id, version_id)
            if task.get("status") != "completed":
                raise ValueError("请在成片完成后核验")
            return record_review(directory, payload)

    def plan(self, task_id: str, payload: dict) -> dict:
        original = self._task(task_id)
        task, _, review = self._checked_base(original, self._index(task_id), payload)
        ids = payload.get("shot_ids")
        if (not isinstance(ids, list) or not ids or not all(isinstance(key, str) for key in ids)
                or len(set(ids)) != len(ids) or len(ids) > len(task["shots"])):
            raise ValueError("请选择有核验意见的镜头")
        records = self._review_rows(review)
        shots = {shot["id"]: shot for shot in task["shots"]}
        providers = [] if task.get("input", {}).get("visual_usage") == "publication" else [
            row["name"] for row in self.providers()]
        edits = []
        for key in ids:
            if key not in records:
                raise ValueError("所选镜头缺少核验意见")
            decision = records[key]
            edit = _suggest(decision["note"], shots[key].get("asset_media_type", ""), providers)
            edits.append({"shot_id": key, **decision, **edit})
        return {"base_version": payload["base_version"], "video_sha256": review["video_sha256"], "edits": edits}

    @staticmethod
    def _review_rows(review: dict) -> dict:
        return {row["shot_id"]: row["decision"] for row in review["shots"] if row["decision"].get("note")}

    def _library_asset(self, task: dict, shot: dict, asset_id: str) -> dict:
        publication = task["input"].get("visual_usage") == "publication"
        allowed = self.owner.storage.list_library_assets(
            asset_id=asset_id, city=task["input"]["city"], usage="publication" if publication else "preview"
        )
        asset = allowed[0] if asset_id and allowed else None
        if (not asset or asset["id"] != asset_id or asset.get("review_status") == "rejected"
                or asset.get("license_status") == "rejected"
                or asset.get("entity_id") != shot.get("entity_id")
                or knowledge.canonical_city(asset["city"]) != knowledge.canonical_city(task["input"]["city"])
                or shot.get("shot_tag") not in (asset.get("shot_tags") or [])
                or not self.owner.storage.library_file_matches(asset, Path(asset["local_path"]))):
            raise ValueError(f"第 {shot['order']} 镜需要匹配城市、实体和镜头类型且文件有效的素材"
                             + ("，并通过发布授权审核" if publication else ""))
        return asset

    def _check_assets(self, task: dict) -> None:
        if task["input"].get("visual_usage") == "publication":
            self.owner.require_current_publication_assets(task)
            asset_paths = {record["shot_id"]: record["local_path"] for record in task["assets"]}
            for shot in task["shots"]:
                if Path(shot["asset_local_path"]).resolve() != Path(asset_paths[shot["id"]]).resolve():
                    raise ValueError(f"第 {shot['order']} 镜的渲染素材与授权记录不一致")
            return
        for shot in task["shots"]:
            if shot.get("library_asset_id"):
                asset = self._library_asset(task, shot, shot["library_asset_id"])
                if not self.owner.storage.library_file_matches(asset, Path(shot["asset_local_path"])):
                    raise ValueError(f"第 {shot['order']} 镜绑定的素材文件已变化")

    def _validate_edits(self, task: dict, base: Path, review: dict, edits: object) -> list[dict]:
        if not isinstance(edits, list) or not edits or len(edits) > len(task["shots"]):
            raise ValueError("请至少确认一个镜头的修改方案")
        decision_by_id = self._review_rows(review)
        shots = {shot["id"]: shot for shot in task["shots"]}
        allowed = {provider["name"] for provider in self.providers()}
        normalized = []
        seen = set()
        for edit in edits:
            if not isinstance(edit, dict) or not isinstance(edit.get("shot_id"), str):
                raise ValueError("修订镜头无效")
            key = edit["shot_id"]
            action = edit.get("action")
            decision = decision_by_id.get(key)
            if key in seen or key not in shots or action not in ("adjust", "replace", "regenerate"):
                raise ValueError("请选择不同镜头并确认每个镜头的操作")
            if not decision or edit.get("reviewed_at") != decision["reviewed_at"]:
                raise TaskBusyError("核验意见已变化，请重新生成修改方案")
            seen.add(key)
            shot = shots[key]
            entry = {"shot_id": key, "action": action, "review": decision, "effects": {}}
            effects = edit.get("effects", {})
            if not isinstance(effects, dict) or effects.keys() - (EFFECTS.keys() | {"tone"}):
                raise ValueError("画面调整参数无效")
            for name, (minimum, maximum) in EFFECTS.items():
                if name in effects:
                    entry["effects"][name] = self._number(effects[name], minimum, maximum)
            if "tone" in effects:
                if effects["tone"] not in ("neutral", "warm", "cool"):
                    raise ValueError("请选择有效的色调")
                entry["effects"]["tone"] = effects["tone"]
            if {"crop_x", "crop_y"} & effects.keys() and entry["effects"].get("zoom", 1) == 1:
                raise ValueError("调整裁切位置时请设定大于 1 的缩放")
            if entry["effects"].get("zoom") == 1:
                entry["effects"].pop("zoom")
            if entry["effects"].get("brightness") == 0:
                entry["effects"].pop("brightness")
            if entry["effects"].get("tone") == "neutral":
                entry["effects"].pop("tone")
            if action == "adjust" and not entry["effects"] and "clip_start" not in edit:
                raise ValueError(f"请为第 {shot['order']} 镜填写调整参数")
            actual = probe_video(base / f"{key}.mp4") if action != "adjust" or "clip_start" in edit else None
            asset = shot
            if action == "replace":
                asset_id = edit.get("asset_id")
                if not isinstance(asset_id, str) or not asset_id:
                    raise ValueError(f"请为第 {shot['order']} 镜选择替换素材")
                asset = self._library_asset(task, shot, asset_id)
                entry.update(asset_id=asset_id, asset_sha256=asset["sha256"])
            if action == "regenerate":
                instruction = edit.get("instruction")
                provider = edit.get("provider")
                if (task["input"].get("visual_usage") == "publication" or not isinstance(provider, str)
                        or provider not in allowed or provider not in PROVIDERS):
                    raise ValueError("此镜头需要可用的预览生成服务")
                if not isinstance(instruction, str) or not 1 <= len(instruction.strip()) <= 1000:
                    raise ValueError("请填写 1 至 1000 字的镜头生成要求")
                if provider != "ai-image" and math.ceil(actual["frames"] / actual["fps"] - 1e-6) > MAX_DURATION:
                    raise ValueError(f"第 {shot['order']} 镜含转场时长超出该视频服务上限，请选择替换素材")
                if "clip_start" in edit:
                    raise ValueError("请在新镜头生成后设置取段起点")
                entry.update(provider=provider, instruction=instruction.strip())
            else:
                kind = asset.get("asset_type") or asset.get("asset_media_type")
                if "clip_start" in edit:
                    if kind != "video":
                        raise ValueError("只有视频素材可以调整取段起点")
                    entry["clip_start"] = self._number(edit["clip_start"], 0, 86400)
                if kind == "video" and actual:
                    path = Path(asset.get("local_path") or asset.get("asset_local_path") or "")
                    source_span(path, entry.get("clip_start", 0), actual["frames"] / actual["fps"],
                                actual["fps"], shot["order"])
            normalized.append(entry)
        return normalized

    @staticmethod
    def _number(value: object, minimum: float, maximum: float) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not minimum <= value <= maximum:
            raise ValueError(f"数值必须在 {minimum} 至 {maximum} 之间")
        return float(value)

    def submit(self, task_id: str, payload: dict) -> dict:
        request_id = payload.get("request_id")
        if not isinstance(request_id, str) or not re.fullmatch(r"[\w-]{12,80}", request_id, re.ASCII):
            raise ValueError("无效的修订提交编号")
        with self.owner._threads_lock:
            original = self._task(task_id)
            index = self._index(task_id)
            found = next((item for item in index["items"] if item["request"] == request_id), None)
            if found:
                return {"id": found["id"], "status": found["status"]}
            self._require_idle(task_id, index)
            task, base, review = self._checked_base(original, index, payload)
            edits = self._validate_edits(task, base, review, payload.get("edits"))
            item = {
                "id": new_id("rev"), "request": request_id, "base_version": index["current"],
                "video_sha256": review["video_sha256"], "number": len(index["items"]) + 2,
                "status": "queued", "created_at": now_iso(), "progress": 0, "edits": edits, "events": [],
            }
            index["items"].append(item)
            self._save(task_id, index)
            self._start(task_id, item["id"])
            return {"id": item["id"], "status": item["status"]}

    def _require_idle(self, task_id: str, index: dict) -> None:
        worker = self.owner._threads.get(task_id)
        if (worker and worker.is_alive()) or any(item["status"] in ACTIVE for item in index["items"]):
            raise TaskBusyError("这个作品正在处理，请等待当前操作完成")

    def _start(self, task_id: str, version_id: str) -> None:
        worker = threading.Thread(target=self._run, args=(task_id, version_id), daemon=True)
        self.owner._threads[task_id] = worker
        worker.start()

    def retry(self, task_id: str, version_id: str) -> dict:
        with self.owner._threads_lock:
            original = self._task(task_id)
            index = self._index(task_id)
            item = self._item(index, version_id)
            if item["status"] in ACTIVE:
                return {"id": version_id, "status": item["status"]}
            self._require_idle(task_id, index)
            if item["status"] != "failed":
                raise ValueError("只能重试失败的修订")
            _, _, review = self._checked_base(original, index, item)
            decisions = self._review_rows(review)
            if any(decisions.get(edit["shot_id"]) != edit["review"] for edit in item["edits"]):
                raise TaskBusyError("核验意见已变化，请重新生成修改方案")
            item.update(status="queued", error="", progress=0)
            self._save(task_id, index)
            self._start(task_id, version_id)
        return {"id": version_id, "status": "queued"}

    def adopt(self, task_id: str, version_id: str) -> dict:
        with self.owner._threads_lock:
            original = self._task(task_id)
            index = self._index(task_id)
            item = self._item(index, version_id)
            if index["current"] == version_id:
                return {"current": version_id}
            self._require_idle(task_id, index)
            if item["status"] != "ready" or item["base_version"] != index["current"]:
                raise TaskBusyError("请采用基于当前版本且已完成的修订")
            self._checked_base(original, index, item)
            directory = self.directory(task_id, version_id)
            report = read_review(directory)
            if (not report or report["video_sha256"] != item.get("result_sha256")
                    or video_digest(directory / "final.mp4") != report["video_sha256"]):
                raise TaskBusyError("修订成片或核验证据已变化")
            self._check_assets(self._version_task(original, version_id))
            item["adopted_at"] = now_iso()
            index["current"] = version_id
            self._save(task_id, index)
            return {"current": version_id}

    def recover(self) -> None:
        for path in self.owner.settings.media_dir.glob(f"*/{_INDEX_DIR}/index.json"):
            try:
                index = _read(path)
                interrupted = [item for item in index["items"] if item["status"] in ACTIVE]
                if interrupted:
                    for item in interrupted:
                        item.update(status="failed", error="服务重启中断了修订，可以重试。", finished_at=now_iso())
                    write_json(path, index)
            except (OSError, ValueError, KeyError) as exc:
                print(f"视频版本恢复失败 {path.parent.parent.name}: {exc}")

    def _update(self, task_id: str, version_id: str, *, event: dict | None = None, **patch) -> None:
        with self.owner._threads_lock:
            index = self._index(task_id)
            item = self._item(index, version_id)
            item.update(patch)
            if event is not None:
                item["events"].append({**event, "revision_event_id": f"{version_id}:{len(item['events']) + 1}"})
            self._save(task_id, index)

    def _run(self, task_id: str, version_id: str) -> None:
        try:
            self._update(task_id, version_id, status="running", progress=5)
            index = self._index(task_id)
            item = self._item(index, version_id)
            task, base, _ = self._checked_base(self._task(task_id), index, item)
            updated = copy.deepcopy(task)
            directory = self.directory(task_id, version_id)
            directory.mkdir(parents=True, exist_ok=True)
            changes = {edit["shot_id"]: edit for edit in item["edits"]}
            shots = {shot["id"]: shot for shot in updated["shots"]}
            for count, edit in enumerate(item["edits"], 1):
                shot = shots[edit["shot_id"]]
                if edit["action"] == "replace":
                    asset = self._library_asset(updated, shot, edit["asset_id"])
                    if asset["sha256"] != edit["asset_sha256"]:
                        raise ValueError(f"第 {shot['order']} 镜替换素材已变化")
                    record = vars(library_asset_record(task_id, shot["id"], asset))
                    self._bind(updated, shot, record, asset["id"])
                elif edit["action"] == "regenerate":
                    self._generate(updated, shot, edit, base, directory, version_id)
                self._update(task_id, version_id, progress=10 + 45 * count // len(changes))
            self._check_assets(updated)
            prefix = f"/media/{task_id}/{_INDEX_DIR}/{version_id}"
            updated["render"] = render_revision(updated, base, directory, prefix, changes)
            self._update(task_id, version_id, progress=85)
            self._check_assets(updated)
            review = build_review(updated, directory, media_prefix=prefix)
            if any(row["technical"] in {"sample_error", "outside_final"} for row in review["shots"]):
                raise RuntimeError("修订成片的逐镜抽帧证据不完整")
            write_json(directory / "manifest.json", updated["render"])
            write_json(directory / "version.json", {key: updated[key] for key in ("shots", "assets", "render")})
            self._update(task_id, version_id, status="ready", progress=100,
                         finished_at=now_iso(), result_sha256=review["video_sha256"])
        except Exception as exc:
            self._update(task_id, version_id, status="failed", error=str(exc), finished_at=now_iso())

    @staticmethod
    def _bind(task: dict, shot: dict, record: dict, library_id: str = "") -> None:
        # provider 的 event 只用于实时事件流，不进素材档案：AssetRecord 没有该字段，
        # 二次修订重新加载版本时会因未知关键字崩溃。
        record = {key: value for key, value in record.items() if key != "event"}
        task["assets"] = [item for item in task["assets"] if item.get("shot_id") != shot["id"]] + [record]
        shot.update(
            asset_id=record["id"], asset_url=record["url"], asset_local_path=record["local_path"],
            asset_media_type=record["media_type"], library_asset_id=library_id,
            asset_model=record.get("model", ""), asset_seed=record.get("seed", 0),
            asset_first_frame_path=record.get("first_frame_path", ""), asset_first_frame_key="",
        )

    def _generate(self, task: dict, shot: dict, edit: dict, base: Path, directory: Path, version_id: str) -> None:
        identifier = task["id"]
        provider = edit["provider"]
        shot_dir = directory / "assets" / shot["id"]
        shot_dir.mkdir(parents=True, exist_ok=True)
        original = self.owner._task_from_dict(task)
        style = self.owner._asset_style(original)
        segment = probe_video(base / f"{shot['id']}.mp4")
        style["duration_sec"] = math.ceil(segment["frames"] / segment["fps"] - 1e-6)
        style["revision_id"] = version_id
        raw_visual = str(shot.get("visual_prompt") or "").strip()
        if raw_visual.startswith("本镜优先修订：") and "\n原始画面基础：" in raw_visual:
            base_visual = raw_visual.split("\n原始画面基础：", 1)[1].strip()
        else:
            base_visual = re.sub(r"\n+本镜修订要求：[\s\S]*$", "", raw_visual).strip()
        instruction = str(edit["instruction"]).strip()
        prompt = (
            f"本镜优先修订：{instruction}\n原始画面基础：{base_visual}"
            if base_visual
            else instruction
        )
        payload = {**shot, "visual_prompt": prompt, "composed_prompt": "",
                   "seed_override": int(version_id.removeprefix("rev_")[:7], 16)}
        reference = next((candidate.subject_reference for candidate in original.shots
                          if shot.get("subject_group") and candidate.subject_group == shot["subject_group"]
                          and candidate.subject_reference), "")
        if reference and provider != "ai-t2v":
            path = reference_path(self.root(identifier) / "references", reference)
            payload["reference_image_path"] = str(path)
            style["subject_reference_path"] = str(path)
        if provider == "ai-video":
            if reference:
                payload["first_frame_path"] = payload["reference_image_path"]
            else:
                first = self._generate_step(identifier, version_id, shot_dir / "first-frame", "ai-image",
                                            payload, style, "first_frame")
                payload["first_frame_path"] = first["local_path"]
        record = self._generate_step(identifier, version_id, shot_dir, provider, payload, style, "revision")
        record["id"] = f"{version_id}_{shot['id']}"
        record["task_id"] = identifier
        record["shot_id"] = shot["id"]
        record["url"] = self.owner._media_url(identifier, Path(record["local_path"]))
        if not record["url"]:
            raise RuntimeError("生成的镜头文件不在此作品的版本目录内")
        shot["visual_prompt"] = prompt
        shot["composed_prompt"] = record.get("prompt") or prompt
        self._bind(task, shot, record)

    def _generate_step(self, task_id: str, version_id: str, directory: Path, provider: str,
                       payload: dict, style: dict, purpose: str) -> dict:
        directory.mkdir(parents=True, exist_ok=True)
        state = directory / "asset.json"
        if state.is_file():
            record = _read(state)
            if Path(record["local_path"]).is_file():
                return record
            raise RuntimeError("已生成的镜头文件丢失，修订记录已保留")
        pending = directory / "submitting.json"
        config = resolve_config(self.owner.settings) if provider != "ai-image" else {}
        resume_key = hashlib.sha256(json.dumps(
            [provider, config.get("api_style"), config.get("base_url"), config.get("model")],
            ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        if pending.is_file():
            can_resume = (config.get("api_style") == "tokendance"
                          and _read(pending).get("resume_key") == resume_key
                          and (directory / f"{payload['id']}.remote-task.json").is_file())
            if not can_resume:
                raise RuntimeError("上次付费调用的结果未确认，请核对服务商记录后重新提交方案")
        self.owner.registry.create("asset", provider)
        write_json(pending, {"provider": provider, "resume_key": resume_key, "started_at": now_iso()})

        def log(event: dict) -> None:
            self._update(task_id, version_id, event={**event, "shot_id": payload["id"], "purpose": purpose,
                                                   "revision_id": version_id})

        with billing_scope(log):
            record = self.owner.registry.generate_asset(provider, task_id, payload, directory, style)
        if record.get("media_type") != ("image" if provider == "ai-image" else "video"):
            raise RuntimeError("画面服务返回了与确认方案不符的素材类型")
        if not Path(record["local_path"]).resolve().is_relative_to(directory.resolve()):
            raise RuntimeError("画面服务没有把素材写入该修订目录")
        write_json(state, record)
        event = record.get("event") or {}
        if event:
            log({"type": "asset", "slot": "asset", "provider": record["source"], **event})
        return record
