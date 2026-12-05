"""Video review, revision, version adoption and publication through real HTTP/FFmpeg."""
import hashlib
import http.client
import importlib
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from backend.app.config import Settings
from backend.app.models import Shot, Task, TaskInput, TraceRecord
from backend.app.providers.media_ffmpeg import find_cjk_font, generate_tone, run_ffmpeg
from backend.app.providers.registry import ProviderSpec
from backend.app.services.library import library_asset_record
from backend.app.services.orchestrator import Orchestrator
from backend.app.services.video_revision_render import probe_video
from backend.app.services.visual_review import build_review, video_digest
from backend.app.storage import Storage


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class VideoRevisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = Settings(data_dir=self.root, audio_model_cache=self.root / "models",
                                 default_provider="offline", render_provider="ffmpeg")
        self.settings.ensure_dirs()
        self.storage = Storage(self.settings.db_path)
        self.owner = Orchestrator(self.settings, self.storage)
        with patch("backend.app.config.settings", self.settings):
            self.app = importlib.import_module("backend.app.main")
        for key, value in (("settings", self.settings), ("storage", self.storage), ("orchestrator", self.owner)):
            active = patch.object(self.app, key, value)
            active.start()
            self.addCleanup(active.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.app.AppHandler)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self._wait)
        self.task_id = "task_revision"
        self.base = self.owner.video_revisions.root(self.task_id)
        self.path = f"/api/tasks/{self.task_id}"
        self.revisions = self.path + "/video-revisions"

    def _wait(self):
        worker = self.owner._threads.get(self.task_id)
        if worker:
            worker.join(timeout=45)
            self.assertFalse(worker.is_alive(), "修订线程超时")

    def request(self, method, path, data=None, expected=200, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=15)
        try:
            connection.request(method, path, body=json.dumps(data).encode() if data is not None else None,
                               headers={"Content-Type": "application/json", **(headers or {})})
            response = connection.getresponse()
            body = response.read()
            result = json.loads(body) if "json" in response.getheader("Content-Type", "") else body
            self.assertEqual(response.status, expected, result if isinstance(result, dict) else body[:100])
            return result
        finally:
            connection.close()

    def make_video(self, file, content="testsrc2", duration=6):
        result = run_ffmpeg(["-f", "lavfi", "-i", f"{content}{':' if '=' in content else '='}size=192x128:rate=25", "-t", str(duration),
                             "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(file)])
        self.assertEqual(result.returncode, 0, result.stderr)

    def library_video(self, name, filter_spec, duration=6):
        path = self.root / f"{name}.mp4"
        self.make_video(path, filter_spec, duration)
        return self.storage.register_library_asset({
            "local_path": str(path), "name": name, "asset_type": "video",
            "entity_id": "hz-leifengta", "city": "杭州", "shot_tags": ["wide"],
            "source_url": "https://example.org/tower", "author": "Test",
            "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "review_status": "approved", "license_status": "approved", "allowed_usages": ["preview", "publication"],
        })

    def make_work(self, *, publication=False):
        font = find_cjk_font()
        if publication and not font:
            self.skipTest("Formal video requires CJK fonts")
        task = Task(self.task_id, TaskInput.from_dict({
            "city": "杭州", "theme": "雷峰塔", "duration": 9, "fps": 25, "output_resolution": "720x1280",
            "visual_usage": "publication" if publication else "preview", "voice": "无配音", "music_mood": "无音乐",
            "include_subtitles": True, "include_ai_label": bool(font),
        }), status="completed", stage="review", progress=100, trace=TraceRecord("offline", "test", "v1", False))
        for order, pattern in enumerate(("color=c=navy", "testsrc2", "color=c=green"), 1):
            key = f"shot_{order}"
            asset = self.library_video(key, pattern)
            record = library_asset_record(task.id, key, asset)
            task.assets.append(record)
            task.shots.append(Shot(
                key, order, 3, "雷峰塔", "塔景", "旁白", "雷峰塔", transition="fade" if order == 2 else "slideright",
                entity_id="hz-leifengta", shot_tag="wide", library_asset_id=asset["id"],
                asset_local_path=asset["local_path"], asset_media_type="video", asset_id=record.id,
            ))
        wav = self.root / "tone.wav"
        generate_tone(wav, 9)
        task.audio = {"voice_local_path": str(wav), "requested_duration": 9}
        renderer = self.owner.registry.create("render", "ffmpeg")
        task.render = renderer.render(task.id, [vars(shot) for shot in task.shots], task.audio, bool(font), True, "192x128", 25)
        # This tiny fixture uses FFmpeg's actual dimensions; user-facing input stays on a supported preset.
        build_review(task.to_dict(), self.base)
        self.storage.save_task(task)
        return task

    def note(self, task, key, note, status="mismatch"):
        return self.request("POST", self.path + "/visual-review", {
            "shot_id": key, "video_sha256": task["visual_review"]["video_sha256"],
            "base_version": task["video_revisions"]["current"], "status": status, "note": note,
            "reviewer": "验收人", "overlays_checked": True,
        })

    def plan(self, task, *keys):
        return self.request("POST", self.revisions + "/plan", {
            "base_version": task["video_revisions"]["current"], "video_sha256": task["visual_review"]["video_sha256"],
            "shot_ids": list(keys),
        })

    def submit(self, plan, request_id="fixture_request_1"):
        return self.request("POST", self.revisions, {**plan, "request_id": request_id}, expected=202)["id"]

    def item(self, job):
        versions = self.request("GET", self.revisions)
        return next(row for row in versions["items"] if row["id"] == job)

    def audio_hash(self, path):
        result = run_ffmpeg(["-i", str(path), "-map", "0:a:0", "-c", "copy", "-f", "hash", "-"])
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def frame(self, path, second):
        result = run_ffmpeg(["-ss", str(second), "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                             "-pix_fmt", "gray", str(self.root / "frame.gray")])
        self.assertEqual(result.returncode, 0, result.stderr)
        return (self.root / "frame.gray").read_bytes()

    def test_adjust_then_replace_keep_audio_subtitles_and_timeline(self):
        self.make_work()
        original = self.request("GET", self.path)
        digest = video_digest(self.base / "final.mp4")
        self.note(original, "shot_2", "从1秒开始，画面偏暗，请提亮并向右裁切")
        plan = self.plan(original, "shot_2")
        self.assertEqual(plan["edits"][0]["clip_start"], 1)
        self.assertGreater(plan["edits"][0]["effects"]["brightness"], 0)
        job = self.submit(plan)
        self.assertEqual(self.submit(plan), job)
        self._wait()
        result = self.item(job)
        self.assertEqual(result["status"], "ready", result.get("error"))
        self.assertEqual(self.request("GET", self.path)["video_revisions"]["current"], "original")
        base_video = self.base / "final.mp4"
        revised = Path(result["render"]["video_local_path"])
        self.assertEqual(probe_video(base_video), probe_video(revised))
        self.assertEqual(self.audio_hash(base_video), self.audio_hash(revised))

        def audio_timestamps(path):
            return subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                                            "packet=pts_time,duration_time", "-of", "csv=p=0", str(path)])

        self.assertEqual(audio_timestamps(base_video), audio_timestamps(revised))
        self.assertEqual((self.base / "subtitles.srt").read_bytes(), revised.with_name("subtitles.srt").read_bytes())
        self.assertEqual(video_digest(base_video), digest)
        self.assertEqual(result["render"]["transitions"], original["render"]["transitions"])
        self.assertEqual(result["render"]["affected_frames"], [[68, 157]])
        for second in (1, 8):
            left, right = self.frame(base_video, second), self.frame(revised, second)
            self.assertLess(sum(abs(a - b) for a, b in zip(left, right)) / len(left), 2)
        for second in (2.96, 4, 6.04):
            self.assertNotEqual(hashlib.sha256(self.frame(base_video, second)).digest(),
                                hashlib.sha256(self.frame(revised, second)).digest())
        self.assertEqual(len(self.request("GET", result["render"]["video_url"], headers={"Range": "bytes=0-63"},
                                          expected=206)), 64)
        self.request("POST", f"{self.revisions}/{job}/adopt", {})
        active = self.request("GET", self.path)
        self.assertEqual(active["render"]["video_url"], result["render"]["video_url"])
        self.assertEqual(active["visual_review"]["summary"]["status"], "pending")
        previous = self.request("GET", self.revisions + "/original/visual-review")
        self.assertIn("提亮", previous["shots"][1]["decision"]["note"])
        replacement = self.library_video("replacement", "color=c=purple")
        self.note(active, "shot_1", "换一个实拍素材")
        plan2 = self.plan(active, "shot_1")
        self.assertEqual(plan2["edits"][0]["action"], "replace")
        plan2["edits"][0]["asset_id"] = replacement["id"]
        job2 = self.submit(plan2, "fixture_request_2")
        self._wait()
        second = self.item(job2)
        self.assertEqual(second["status"], "ready", second.get("error"))
        self.assertEqual(second["base_version"], job)
        self.assertEqual(second["render"]["revision_recipes"]["shot_2"], result["render"]["revision_recipes"]["shot_2"])
        self.request("POST", f"{self.revisions}/{job2}/adopt", {})
        ledger = self.request("GET", self.path + "/ledger")
        self.assertEqual(ledger["video_revisions"]["current"], job2)
        self.assertEqual(ledger["render"]["video_url"], second["render"]["video_url"])
        self.assertEqual(ledger["visual_review"]["video_sha256"], second["result_sha256"])
        self.assertTrue(any(row["provenance"]["library_asset_id"] == replacement["id"]
                            for row in ledger["visual_assets"]))

    def test_regenerate_isolated_provider_and_stale_notes(self):
        self.make_work()
        registered = ProviderSpec("asset", "ai-t2v", "Fake t2v", object)
        self.owner.registry.register(registered, replace=True)
        task = self.request("GET", self.path)
        self.note(task, "shot_2", "重新生成，移除人群")
        stale = self.plan(task, "shot_2")
        self.note(task, "shot_2", "重新生成，改为清晨")
        self.request("POST", self.revisions, {**stale, "request_id": "request_stale"}, expected=409)
        plan = self.plan(task, "shot_2")
        self.assertEqual(plan["edits"][0]["provider"], "ai-t2v")

        def generate(name, task_id, shot, directory, style):
            self.assertEqual((name, task_id, shot["id"]), ("ai-t2v", self.task_id, "shot_2"))
            self.assertIn("改为清晨", shot["visual_prompt"])
            self.assertIn("塔景", shot["visual_prompt"])
            file = directory / "fake.mp4"
            self.make_video(file, "color=c=orange")
            return {"source": "fake", "id": "fake", "name": "Test output", "url": "", "local_path": str(file),
                    "model": "fake", "prompt": shot["visual_prompt"], "media_type": "video",
                    "license": "preview", "author": "test", "usage_scope": "preview", "is_ai_generated": True,
                    "event": {"remote_task_id": "fake_1"}}

        with patch.object(self.owner.registry, "generate_asset", side_effect=generate) as provider:
            job = self.submit(plan)
            self._wait()
            provider.assert_called_once()
        result = self.item(job)
        self.assertEqual(result["status"], "ready", result.get("error"))
        self.assertEqual(result["events"][0]["remote_task_id"], "fake_1")
        # 连续二次修订时只保留原始画面基础，不堆叠冲突修订指令
        self.request("POST", f"{self.revisions}/{job}/adopt", {})
        active = self.request("GET", self.path)
        self.note(active, "shot_2", "重新生成，改为黄昏暖照")
        plan2 = self.plan(active, "shot_2")

        def generate_second(name, task_id, shot, directory, style):
            self.assertIn("改为黄昏暖照", shot["visual_prompt"])
            self.assertIn("塔景", shot["visual_prompt"])
            self.assertNotIn("改为清晨", shot["visual_prompt"])
            file = directory / "fake2.mp4"
            self.make_video(file, "color=c=yellow")
            return {"source": "fake", "id": "fake", "name": "Test output", "url": "", "local_path": str(file),
                    "model": "fake", "prompt": shot["visual_prompt"], "media_type": "video",
                    "license": "preview", "author": "test", "usage_scope": "preview", "is_ai_generated": True,
                    "event": {"remote_task_id": "fake_2"}}

        with patch.object(self.owner.registry, "generate_asset", side_effect=generate_second) as provider2:
            job2 = self.submit(plan2, "fixture_request_re_rev")
            self._wait()
            provider2.assert_called_once()
        self.assertEqual(self.item(job2)["status"], "ready")

    def test_failure_recovery_and_missing_prerequisites(self):
        self.make_work()
        task = self.request("GET", self.path)
        self.note(task, "shot_2", "提亮")
        plan = self.plan(task, "shot_2")
        with patch.object(self.owner.video_revisions, "_start"):
            job = self.submit(plan)
        staged = self.owner.video_revisions.directory(self.task_id, job)
        staged.mkdir()
        shutil.copy2(self.base / "final.mp4", staged / "final.mp4")
        self.request("GET", f"/media/{self.task_id}/video-revisions/{job}/final.mp4", expected=404)
        self.owner.recover_interrupted_tasks()
        self.assertIn("重启", self.item(job)["error"])
        with patch("backend.app.services.video_revisions.render_revision", side_effect=RuntimeError("forced error")):
            self.request("POST", f"{self.revisions}/{job}/retry", {}, expected=202)
            self._wait()
        self.assertIn("forced error", self.item(job)["error"])
        self.assertEqual(self.request("GET", self.path)["video_revisions"]["current"], "original")
        self.request("POST", f"{self.revisions}/{job}/retry", {}, expected=202)
        self._wait()
        self.assertEqual(self.item(job)["status"], "ready")
        (self.base / "shot_1.mp4").unlink()
        self.assertTrue(self.request("GET", self.path)["video_revisions"]["missing"])
        self.request("POST", self.revisions + "/plan", plan, expected=400)
        self.request("GET", f"/media/{self.task_id}/final.mp4")

    def test_formal_reapproval_and_revoked_replacement(self):
        self.make_work(publication=True)
        task = self.request("GET", self.path)
        replacement = self.library_video("approved", "color=c=orange")
        self.note(task, "shot_2", "替换素材")
        plan = self.plan(task, "shot_2")
        plan["edits"][0]["asset_id"] = replacement["id"]
        job = self.submit(plan)
        self._wait()
        self.assertEqual(self.item(job)["status"], "ready", self.item(job).get("error"))
        self.request("POST", f"{self.revisions}/{job}/adopt", {})
        self.request("GET", self.path + "/delivery", expected=409)
        active = self.request("GET", self.path)
        for shot in active["shots"]:
            self.note(active, shot["id"], "画面和标识吻合", "match")
        self.request("GET", self.path + "/delivery")
        self.storage.update_library_asset(replacement["id"], {"review_status": "rejected"})
        self.request("GET", self.path + "/delivery", expected=409)
