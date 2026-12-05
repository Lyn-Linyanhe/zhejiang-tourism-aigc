"""六个镜头共用同一个风格前缀，种子稳定且彼此不同。不访问网络。"""

import tempfile
import unittest
from pathlib import Path

from backend.app.services import consistency


class ConsistencyPlanTests(unittest.TestCase):
    def test_six_shots_share_prefix_and_distinct_stable_seeds(self):
        shots = [
            {"id": f"shot_{order}", "order": order, "visual_prompt": f"西湖镜头{order}"}
            for order in range(1, 7)
        ]
        style_ctx = {"style": "雅致", "color": "#24526a", "accent": "#d6ad60"}

        first = consistency.plan("task_westlake", shots, style_ctx)
        second = consistency.plan("task_westlake", shots, style_ctx)

        planned = first["shots"]
        self.assertEqual(len(planned), 6)
        prefix = first["style_prefix"]
        self.assertTrue(prefix)
        self.assertEqual(prefix, second["style_prefix"])
        seeds = [item["seed"] for item in planned]
        self.assertEqual(len(set(seeds)), 6)
        self.assertEqual(seeds, [item["seed"] for item in second["shots"]])
        for item in planned:
            self.assertTrue(item["prompt"].startswith(prefix))
            self.assertEqual(item["style_prefix"], prefix)
            self.assertEqual(item["negative_prompt"], first["negative_prompt"])
        self.assertEqual(first["seed_base"], second["seed_base"])

    def test_subject_lock_and_reference_are_machine_verifiable(self):
        with tempfile.TemporaryDirectory() as directory:
            reference = Path(directory) / "subject.png"
            reference.write_bytes(b"same-subject-reference")
            shots = [
                {"id": f"shot_{order}", "order": order, "visual_prompt": f"断桥第{order}个机位"}
                for order in range(1, 5)
            ]
            plan = consistency.plan(
                "task_lock",
                shots,
                {
                    "city": "杭州",
                    "landmark": "西湖",
                    "subject_lock": "同一座断桥，石栏缺口和青灰石材保持一致",
                    "subject_reference_path": str(reference),
                },
            )
            result = consistency.validate_plan(plan)
            self.assertTrue(result["passed"], result["failures"])
            self.assertEqual(result["anchored_shot_count"], 4)
            lock = plan["subject_lock"]
            self.assertTrue(lock["id"].startswith("subject_"))
            self.assertEqual(len(lock["reference_sha256"]), 64)
            for index, item in enumerate(plan["shots"]):
                self.assertIn(lock["id"], item["prompt"])
                self.assertIn("同一座断桥", item["prompt"])
                self.assertIn(f"断桥第{index + 1}个机位", item["prompt"])
                self.assertEqual(item["reference_sha256"], lock["reference_sha256"])

            plan["shots"][2]["reference_sha256"] = "tampered"
            self.assertFalse(consistency.validate_plan(plan)["passed"])


class ShotNegativePromptTests(unittest.TestCase):
    def test_must_avoid_is_appended_and_not_duplicated(self):
        merged = consistency.negative_prompt_for_shot(
            {}, {"must_avoid": ["现代广告牌", "文字"]}
        )
        self.assertIn("现代广告牌", merged)
        self.assertEqual(merged.count("文字"), 1, "全局负向词已有的词不应重复拼接")

    def test_empty_must_avoid_keeps_the_global_prompt(self):
        self.assertEqual(
            consistency.negative_prompt_for_shot({}, {}),
            consistency.negative_prompt({}),
        )


class PromptFramingAndMarkerTests(unittest.TestCase):
    def test_landscape_and_square_framing_override_vertical_defaults(self):
        landscape_ctx = {"style": "国风雅韵", "output_resolution": "1920x1080"}
        shot_with_spec = {"id": "shot_1", "order": 1, "prompt_spec": {"motion": {"camera": "静止"}}}
        composed = consistency.compose_prompt("湖岸石阶特写", landscape_ctx, shot=shot_with_spec, modality="video")
        self.assertIn("国风雅韵", composed)
        self.assertIn("横屏", composed)
        self.assertNotIn("竖屏", composed)

        img_prompt = consistency.compose_prompt("湖岸石阶特写", {"output_resolution": "1080x1080"}, modality="image")
        self.assertIn("方形纪实定格画面", img_prompt)
        self.assertIn("1:1 方形均衡构图", img_prompt)

    def test_expanded_markers_and_truncate_prompt(self):
        rich = "古宅黑漆木门与原木立柱，自然光漫射光从广角低角度斜照，竹枝微动。"
        elements = consistency.visual_prompt_elements(rich)
        self.assertTrue(all(elements.values()), elements)

        long_prompt = "画面主体描写" * 280 + "\n\n不要出现以下内容：" + "，".join(f"禁词{i}" for i in range(60))
        clipped = consistency.truncate_prompt(long_prompt, max_chars=1800)
        self.assertLessEqual(len(clipped), 1800)
        self.assertTrue(clipped.startswith("画面主体描写"))
        self.assertIn("不要出现以下内容：", clipped)


if __name__ == "__main__":
    unittest.main()
