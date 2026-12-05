"""旁白文风约束与画面 prompt 精修的单元测试（阶段一文本质量）。

覆盖三层：
1. 词表扫描（copy_quality）：词/句式命中、脚本聚合、去重；
2. 五要素门（consistency.visual_prompt_elements）：完备/缺项；
3. llm.py 的两条改写回路与精修校验：用桩替换网络层，验证循环与事件。
"""

import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from backend.app.config import Settings
from backend.app.models import Shot, Task, TaskInput, TraceRecord
from backend.app.providers.llm import (
    COPY_STYLE_RULES,
    FEWSHOT_EXAMPLES,
    STYLE_VOICES,
    OpenAICompatibleLLMProvider,
    _refine_instruction,
    narration_chars_per_second,
    plan_narration_budget,
)
from backend.app.services import copy_quality
from backend.app.services.consistency import (
    missing_visual_prompt_elements,
    visual_prompt_elements,
)
from backend.app.services.orchestrator import PIPELINE, Orchestrator
from backend.app.storage import Storage


class CopyScanTests(unittest.TestCase):
    def test_banned_words_and_patterns_hit(self):
        hits = copy_quality.scan_text("走进绍兴，仿佛走进了一幅水墨画卷，让我们一起邂逅绝美时光。")
        terms = copy_quality.hit_terms(hits)
        self.assertIn("绝美", terms)
        self.assertIn("邂逅", terms)
        self.assertIn("让我们一起", terms)
        pattern_terms = [hit["term"] for hit in hits if hit["label"] != "AI 腔词"]
        self.assertTrue(any("水墨画" in term for term in pattern_terms), pattern_terms)

    def test_clean_text_passes(self):
        self.assertEqual(
            copy_quality.scan_text("晨雾还没散，断桥的石拱先醒了。石栏上的雨珠滑下去。"),
            [],
        )

    def test_scan_script_aggregates_fields(self):
        script = {
            "title": "绝美西湖",
            "summary": "",
            "cta": "",
            "shots": [
                {
                    "id": "shot_1",
                    "narration": "让我们一起走进西湖。",
                    "subtitle": "让我们一起走进西湖",
                    "visual_prompt": "湖面如画",
                },
            ],
        }
        scan = copy_quality.scan_script(script)
        self.assertFalse(scan["ok"])
        fields = {hit["field"] for hit in scan["hits"]}
        self.assertIn("title", fields)
        self.assertIn("narration", fields)
        self.assertIn("subtitle", fields)
        # visual_prompt 的命中只记录，不触发改写
        self.assertEqual(len(scan["prompt_hits"]), 0)

    def test_banned_terms_file_parses(self):
        terms = copy_quality.load_banned_terms()
        self.assertTrue(terms["words"], "词表不能为空")
        self.assertTrue(terms["patterns"], "句式正则不能为空")
        for entry in terms["patterns"]:
            self.assertIn("regex", entry)

    def test_hit_fields_format(self):
        hits = [{"field": "narration", "term": "绝美", "excerpt": "绝美西湖"}]
        text = copy_quality.format_hit_fields(hits)
        self.assertIn("narration", text)
        self.assertIn("绝美西湖", text)


class FiveElementTests(unittest.TestCase):
    RICH_PROMPT = (
        "主体：青灰色石拱断桥，石面有凿痕；环境与光线：清晨薄雾，散射光；"
        "构图与景别：中景平视，桥栏占下半；色彩：冷灰调，主色青灰；"
        "画面内动态：晨雾贴湖面流动。"
    )

    def test_complete_prompt_passes_all(self):
        elements = visual_prompt_elements(self.RICH_PROMPT)
        self.assertTrue(all(elements.values()), elements)
        self.assertEqual(missing_visual_prompt_elements(self.RICH_PROMPT), [])

    def test_bare_prompt_missing_most(self):
        missing = missing_visual_prompt_elements("西湖断桥")
        self.assertIn("环境与光线（时段/天气/光源方向）", missing)
        self.assertIn("构图与景别（景别/机位/前后景）", missing)
        self.assertIn("画面内动态", missing)

    def test_empty_prompt_only_subject_false(self):
        elements = visual_prompt_elements("")
        self.assertFalse(elements["subject"])

    def test_ambiguous_words_do_not_falsely_pass_five_elements(self):
        elements = visual_prompt_elements("杭州风光景色值得推荐，走过桥面。")
        self.assertFalse(elements["light"], elements)
        self.assertFalse(elements["color"], elements)
        self.assertFalse(elements["motion"], elements)


class StyleRulesTests(unittest.TestCase):
    def test_style_voices_cover_frontend_options(self):
        for style in ("诗意纪实", "城市漫游", "国风雅韵", "青春活力", "节庆热烈"):
            self.assertIn(style, STYLE_VOICES)

    def test_rules_and_fewshot_content(self):
        self.assertIn("绝美", COPY_STYLE_RULES)
        self.assertIn("让我们一起", COPY_STYLE_RULES)
        self.assertIn("反例", FEWSHOT_EXAMPLES)
        self.assertIn("正例", FEWSHOT_EXAMPLES)

    def test_banned_terms_stay_synced_with_rules_and_detail_prompt(self):
        from backend.app.services import shot_detail as sd

        terms = copy_quality.load_banned_terms()
        detail_prompt = sd.build_detail_instruction(
            selected=[{"candidate_id": "c1", "imagery": ["石栏", "晨雾"]}],
            task_input={"style": "诗意纪实", "audience": "年轻游客"},
            knowledge_context="",
            narration_budget={"total_chars": 60, "per_shot_floor": 10, "per_shot_chars": 15},
            per_shot_seconds=[5.0],
        )
        for word in terms["words"]:
            self.assertIn(word, COPY_STYLE_RULES)
            self.assertIn(word, detail_prompt)
        for entry in terms["patterns"]:
            label_or_display = entry.get("display") or entry["pattern"]
            self.assertIn(label_or_display, COPY_STYLE_RULES)
            self.assertIn(label_or_display, detail_prompt)

    def test_fewshot_covers_all_five_styles_and_visual_prompt(self):
        for style in ("诗意纪实", "城市漫游", "国风雅韵", "青春活力", "节庆热烈", "visual_prompt"):
            self.assertIn(style, FEWSHOT_EXAMPLES)

    def test_brief_fields_reach_the_script_instruction(self):
        # 第一步的每个"内容型"选项都必须能影响脚本，不做假选项。
        budget = plan_narration_budget(15, 4, narration_chars_per_second("minimax"))
        instruction = OpenAICompatibleLLMProvider._build_instruction(
            "杭州西湖，春日漫游",
            {
                "city": "杭州", "landmark": "西湖", "theme": "春日漫游",
                "culture": "江南水乡", "festival": "春季文旅推广", "audience": "亲子家庭",
                "style": "诗意纪实",
            },
            shot_count=4,
            duration=15,
            budget=budget,
            subject_lock="同一座断桥的青灰石栏",
            knowledge_context="",
            custom_brief="开场先出橹声",
        )
        for expected in ("亲子家庭", "江南水乡", "春季文旅推广", "开场先出橹声", "同一座断桥的青灰石栏"):
            self.assertIn(expected, instruction)
        self.assertIn("5.0 字", instruction)


class _StubChatProvider(OpenAICompatibleLLMProvider):
    """替换网络层：按脚本顺序返回预置 JSON；同时记录调用次数。"""

    def __init__(self, responses: list[str]) -> None:
        super().__init__("https://stub", "key", "stub-model")
        self.responses = list(responses)
        self.calls = 0

    def _complete(self, messages):
        self.calls += 1
        return self.responses.pop(0)


def _script_payload(narrations, visual="湖面，竖屏构图"):
    return {
        "title": "西湖春日",
        "summary": "三十秒走过西湖。",
        "cta": "来西湖走一走。",
        "tags": ["西湖"],
        "narration": "".join(narrations),
        "knowledge": {"fact": "", "color": "#24526a", "accent": "#d6ad60", "aliases": []},
        "shots": [
            {
                "id": f"shot_{index}",
                "order": index,
                "duration_sec": 5,
                "title": f"镜头{index}",
                "visual_prompt": visual,
                "narration": text,
                "subtitle": text,
                "transition": "fade",
            }
            for index, text in enumerate(narrations, start=1)
        ],
    }


class CopyRewriteLoopTests(unittest.TestCase):
    def test_hit_triggers_rewrite_and_clean_result(self):
        # 第一版：字数达标但命中词表；第二版：干净且字数不变。
        budget = plan_narration_budget(30, 2)
        target = int(budget["per_shot_chars"])
        dirty = _script_payload(["绝美的西湖" + "风" * (target - 5), "苏堤春晓" + "柳" * (target - 4)])
        clean = _script_payload([("晨雾没散，" + "桥" * (target - 5)), ("苏堤柳色" + "柳" * (target - 4))])
        provider = _StubChatProvider(
            [json.dumps(dirty, ensure_ascii=False), json.dumps(clean, ensure_ascii=False)]
        )
        result = provider.generate("生成脚本", {"duration": 30, "shot_count": 2, "city": "杭州"})
        self.assertEqual(provider.calls, 2, "词表命中应触发一轮改写")
        scan = copy_quality.scan_script(result.data)
        self.assertTrue(scan["ok"])
        self.assertTrue(result.event["copy_scan"]["ok"])
        self.assertEqual(result.event["copy_scan"]["rewrite_attempts"], 1)
        self.assertEqual(result.event["prompt_version"], "zj-tourism-prompt-v3")

    def test_clean_first_pass_no_rewrite(self):
        budget = plan_narration_budget(30, 2)
        target = int(budget["per_shot_chars"])
        clean = _script_payload([("晨雾没散，" + "桥" * (target - 5)), ("苏堤柳色" + "柳" * (target - 4))])
        provider = _StubChatProvider([json.dumps(clean, ensure_ascii=False)])
        result = provider.generate("生成脚本", {"duration": 30, "shot_count": 2, "city": "杭州"})
        self.assertEqual(provider.calls, 1)
        self.assertTrue(result.event["copy_scan"]["ok"])

    def test_post_copy_rewrite_repairs_budget_and_fact_density(self):
        budget = plan_narration_budget(20, 3)
        per_shot = int(budget["per_shot_chars"])
        dirty_and_fact_heavy = _script_payload([
            ("绝美西湖，2011年列入遗产。" + "风" * max(0, per_shot - 14))[:per_shot],
            ("南宋题名成景。" + "水" * max(0, per_shot - 7))[:per_shot],
            ("苏堤春晓风缓行。" + "柳" * max(0, per_shot - 8))[:per_shot],
        ])
        clean_but_too_short = _script_payload(["断桥。", "湖水。", "柳梢。"])
        fixed_all = _script_payload([
            ("晨雾漫过石栏，" + "波" * max(0, per_shot - 7))[:per_shot],
            ("柳枝轻扫湖面，" + "水" * max(0, per_shot - 7))[:per_shot],
            ("行人缓步过桥，" + "影" * max(0, per_shot - 7))[:per_shot],
        ])
        provider = _StubChatProvider([
            json.dumps(dirty_and_fact_heavy, ensure_ascii=False),
            json.dumps(clean_but_too_short, ensure_ascii=False),
            json.dumps(fixed_all, ensure_ascii=False),
        ])
        result = provider.generate("生成脚本", {"duration": 20, "shot_count": 3, "city": "杭州"})
        self.assertEqual(provider.calls, 3)
        self.assertTrue(result.event["copy_scan"]["ok"])
        self.assertTrue(result.event["narration_issues"]["ok"])
        self.assertGreaterEqual(result.event["narration_chars"], 3 * int(budget["per_shot_floor"]))
        self.assertLessEqual(result.event["narration_chars"], int(budget["total_chars"]))


class RefineLoopTests(unittest.TestCase):
    def test_validated_refined_passes(self):
        provider = _StubChatProvider([])
        payload = {
            "shots": [
                {
                    "id": "shot_1",
                    "visual_prompt": "完整 prompt",
                    "search_queries": ["West Lake", "主查询", "备选1", "多余"],
                },
            ]
        }
        refined = provider._validated_refined(payload, [{"id": "shot_1"}])
        self.assertEqual(refined[0]["visual_prompt"], "完整 prompt")
        self.assertEqual(len(refined[0]["search_queries"]), 3, "search_queries 截到 3 条")

    def test_validated_refined_rejects_mismatch(self):
        provider = _StubChatProvider([])
        with self.assertRaises(RuntimeError):
            provider._validated_refined({"shots": []}, [{"id": "shot_1"}])
        with self.assertRaises(RuntimeError):
            provider._validated_refined(
                {"shots": [{"id": "shot_x", "visual_prompt": "p"}]}, [{"id": "shot_1"}]
            )

    def test_refine_retry_on_missing_elements(self):
        provider = _StubChatProvider([])
        # 画面里有光线与动态，但没有构图与色彩 → 第一轮不过，打回后仍不过，
        # 事件如实记录 pass_rate < 1，不抛错（精修是增强不是关卡）。
        provider._complete = lambda messages: json.dumps(
            {
                "shots": [
                    {
                        "id": "shot_1",
                        "visual_prompt": "西湖断桥，晨雾贴着湖面流动，桥面石栏有水痕。",
                        "search_queries": ["West Lake Hangzhou"],
                    }
                ]
            },
            ensure_ascii=False,
        )
        outcome = provider.refine_prompts(
            [{"id": "shot_1", "visual_prompt": "断桥", "narration": "晨雾"}],
            {"city": "杭州", "landmark": "西湖", "style": "诗意纪实"},
        )
        self.assertEqual(outcome["event"]["refined"], 1)
        self.assertFalse(outcome["event"]["ok"])
        self.assertLess(outcome["event"]["five_element_pass_rate"], 1.0)
        self.assertEqual(outcome["event"]["element_rewrite_attempts"], 1)

    def test_refine_instruction_carries_lock_and_elements(self):
        text = _refine_instruction(
            [{"id": "shot_1", "visual_prompt": "断桥", "narration": "n"}],
            "诗意纪实",
            "同一座断桥",
            knowledge_context="参考事实：西湖石桥",
            city="杭州",
            landmark="西湖",
        )
        self.assertIn("主体锁定：同一座断桥", text)
        self.assertIn("五要素", text)
        self.assertIn("search_queries", text)
        self.assertIn("城市=杭州", text)
        self.assertIn("参考事实：西湖石桥", text)
        self.assertIn("绝美", text)

    def test_refine_prompts_injects_kb_and_rejects_ai_cliches(self):
        seen_prompts: list[str] = []
        responses = [
            json.dumps(
                {
                    "shots": [
                        {
                            "id": "shot_1",
                            "visual_prompt": (
                                "杭州西湖断桥绝美晨雾，青灰石栏有水痕，清晨散射光斜照，"
                                "中景平视居中留白，冷灰色调，晨雾缓慢流动。"
                            ),
                            "search_queries": ["West Lake Hangzhou morning fog"],
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "shots": [
                        {
                            "id": "shot_1",
                            "visual_prompt": (
                                "杭州西湖断桥青灰石栏与水痕，清晨薄雾笼罩湖面，"
                                "低角度散射光斜照，中景平视居中留白，冷灰主调，晨雾贴水面缓慢流动。"
                            ),
                            "search_queries": ["West Lake Broken Bridge morning mist"],
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        ]
        provider = _StubChatProvider(responses)
        orig_complete = provider._complete

        def spy_complete(messages):
            seen_prompts.append(messages[-1]["content"])
            return orig_complete(messages)

        provider._complete = spy_complete
        outcome = provider.refine_prompts(
            [{"id": "shot_1", "visual_prompt": "断桥", "narration": "晨雾"}],
            {"city": "杭州", "landmark": "西湖", "theme": "西湖春游", "style": "诗意纪实"},
        )
        self.assertIn("杭州", seen_prompts[0])
        self.assertIn("西湖", seen_prompts[0])
        self.assertEqual(outcome["event"]["element_rewrite_attempts"], 1)
        self.assertTrue(outcome["event"]["ok"])
        self.assertEqual(outcome["event"]["ai_tone_hits"], {})

    def test_direct_and_refine_instructions_reflect_engine_rate_and_resolution(self):
        budget = plan_narration_budget(30, 4, 5.0)
        direct = OpenAICompatibleLLMProvider._build_instruction(
            json.dumps(
                {
                    "city": "宁波",
                    "landmark": "天一阁",
                    "theme": "书香江南",
                    "voice_engine": "seed-tts",
                    "music_ducking": True,
                    "output_resolution": "1920x1080",
                },
                ensure_ascii=False,
            ),
            {"city": "宁波", "landmark": "天一阁", "theme": "书香江南", "output_resolution": "1920x1080", "style": "国风雅韵"},
            shot_count=4,
            duration=30,
            budget=budget,
            subject_lock="天一阁黑漆竹丝门",
            knowledge_context="",
            custom_brief="多拍藏书阁细节",
        )
        self.assertIn("横屏（16:9）", direct)
        self.assertIn("÷ 5.0 +", direct)
        self.assertNotIn("music_ducking", direct)
        self.assertNotIn("voice_engine", direct)

        refine = _refine_instruction(
            [{"id": "shot_1", "visual_prompt": "书阁庭院", "narration": "推开竹门"}],
            "国风雅韵",
            "天一阁黑漆竹丝门",
            output_resolution="1920x1080",
        )
        self.assertIn("16:9 横屏宽幅构图", refine)

    def test_prompt_refine_updates_composed_prompt(self):
        class _FakeRefineProvider:
            def refine_prompts(self, shots, context):
                return {
                    "refined": [
                        {
                            "id": "shot_1",
                            "visual_prompt": (
                                "杭州西湖断桥青灰石栏，清晨散射光与薄雾，"
                                "中景平视构图留白，冷灰色调，雾气缓慢流动。"
                            ),
                            "search_queries": ["West Lake Broken Bridge"],
                        }
                    ],
                    "event": {"type": "prompt_refine", "ok": True},
                }

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(data_dir=Path(tmp), default_provider="fake")
            storage = Storage(settings.db_path)
            orchestrator = Orchestrator(settings, storage)
            orchestrator.registry.create = lambda kind, name: _FakeRefineProvider()
            task = Task(
                id="task_refine_refresh",
                input=TaskInput.from_dict({"city": "杭州", "landmark": "西湖", "theme": "西湖", "duration": 10, "asset_source": "ai-video"}),
            )
            task.trace = TraceRecord(provider="fake", model="m", prompt_version="v3", fallback_used=False)
            task.shots = [
                Shot(
                    id="shot_1", order=1, duration_sec=5, title="断桥",
                    visual_prompt="初稿短句", narration="晨雾还没散", subtitle="晨雾还没散",
                    composed_prompt="旧组合：初稿短句",
                )
            ]
            orchestrator._prompt_refine(task)
            self.assertIn("杭州西湖断桥青灰石栏", task.shots[0].composed_prompt)
            self.assertNotEqual(task.shots[0].composed_prompt, "旧组合：初稿短句")


class PipelineWiringTests(unittest.TestCase):
    def test_prompt_refine_stage_positioned(self):
        names = [stage.name for stage in PIPELINE]
        self.assertIn("prompt_refine", names)
        self.assertEqual(names.index("prompt_refine"), names.index("scripting") + 1)
        progresses = [(stage.started_progress, stage.completed_progress) for stage in PIPELINE]
        self.assertEqual(progresses, sorted(progresses, key=lambda item: item[0]))

    def test_offline_source_skips_refine(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings(data_dir=Path(tmp))
            storage = Storage(settings.db_path)
            orchestrator = Orchestrator(settings, storage)
            task = Task(
                id="task_refine_skip",
                input=TaskInput.from_dict(
                    {
                        "city": "杭州",
                        "theme": "测试",
                        "duration": 15,
                        "asset_source": "offline",
                        "shot_count": 2,
                    }
                ),
            )
            task.trace = TraceRecord(provider="offline", model="", prompt_version="", fallback_used=False)
            task.shots = [
                Shot(id="shot_1", order=1, duration_sec=5, title="t", visual_prompt="p", narration="n", subtitle="n"),
                Shot(id="shot_2", order=2, duration_sec=5, title="t", visual_prompt="p", narration="n", subtitle="n"),
            ]
            orchestrator._prompt_refine(task)
            self.assertEqual(task.shots[0].visual_prompt, "p", "离线来源不应改写 prompt")
            self.assertEqual(task.shots[0].search_queries, [])
            skipped = [
                event
                for event in task.trace.events
                if event.get("stage") == "prompt_refine" and event.get("status") == "skipped"
            ]
            self.assertTrue(skipped)


class ShotRoundtripTests(unittest.TestCase):
    def test_search_queries_survive_roundtrip(self):
        shot = Shot(
            id="shot_1", order=1, duration_sec=5, title="t",
            visual_prompt="p", narration="n", subtitle="n",
            search_queries=["West Lake Hangzhou", "Broken Bridge"],
        )
        restored = Shot(**asdict(shot))
        self.assertEqual(restored.search_queries, ["West Lake Hangzhou", "Broken Bridge"])

    def test_legacy_task_dict_without_field(self):
        # 旧任务 JSON 没有 search_queries 字段，Shot(**shot) 仍可反序列化
        data = asdict(
            Shot(
                id="shot_1", order=1, duration_sec=5, title="t",
                visual_prompt="p", narration="n", subtitle="n",
            )
        )
        data.pop("search_queries")
        restored = Shot(**data)
        self.assertEqual(restored.search_queries, [])


if __name__ == "__main__":
    unittest.main()
