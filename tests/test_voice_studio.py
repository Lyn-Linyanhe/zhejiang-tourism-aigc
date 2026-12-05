import copy
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from backend.app.config import settings
from backend.app.models import Shot, Task, TaskInput
from backend.app.services.audio_sync import PerShotAudioBuilder, probe_audio
from backend.app.services.orchestrator import Orchestrator
from backend.app.services.voice_studio import plan_segments, split_sentences, phrase_parameters, validate_clip
from backend.app.providers.media_ffmpeg import generate_tone
from backend.app.storage import Storage


class VoiceStudioTests(unittest.TestCase):
    def test_preserves_comma_context_decimal_and_quotes(self):
        text = '走过断桥，看看湖面、远山。这里有3.5公里，去看看吗？”'
        self.assertEqual(split_sentences(text), ['走过断桥，看看湖面、远山。', '这里有3.5公里，去看看吗？”'])
        self.assertEqual(''.join(split_sentences(text)), text)

    def test_caption_mismatch_keeps_whole_text(self):
        self.assertEqual(plan_segments('甲。乙。', '画面摘要'), [('甲。乙。', '画面摘要')])

    def test_zero_strength_and_manual_overrides(self):
        shot = Shot('s', 1, 4, '', '', '你好！', '', voice_rate_scale=1.1, voice_pitch_offset=3)
        params = phrase_parameters(shot.narration, style='bright', strength=0, rate=1, pitch=2, clip=shot)
        self.assertEqual(params['rate'], 1.1)
        self.assertEqual(params['pitch_hz'], 5)
        shot.voice_style = 'neutral'
        self.assertEqual(phrase_parameters(shot.narration, style='bright', strength=1, rate=1, pitch=2, clip=shot)['pitch_hz'], 5)

    def test_question_and_statement_receive_different_small_offsets(self):
        shot = Shot('s', 1, 4, '', '', '', '')
        args = dict(style='natural', strength=0.5, rate=1, pitch=0, clip=shot)
        self.assertGreater(phrase_parameters('一起去吗？', **args)['pitch_hz'], phrase_parameters('一起去。', **args)['pitch_hz'])

    def test_reject_invalid_clip_settings(self):
        for raw in ({'voice_rate_scale': float('nan')}, {'voice_pitch_offset': 90}, {'voice_pause_after': -1}, {'voice_style': 'unknown'}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_clip(raw)

    def test_old_inputs_load_with_defaults(self):
        task_input = TaskInput.from_dict({'city': '杭州', 'theme': '漫游'})
        self.assertEqual(task_input.voice_engine, 'configured')
        self.assertEqual(task_input.voice_style, 'natural')

    def test_old_xstudio_source_migrates_to_generic_upload(self):
        value = TaskInput.from_dict({'city':'杭州', 'theme':'漫游', 'voice_engine':'xstudio', 'voice':'洛天依（X Studio 导入）'})
        self.assertEqual(value.voice_engine, 'upload')
        self.assertEqual(value.voice, '上传配音音频')

    def test_historical_input_requires_reselection(self):
        value = TaskInput.from_dict({'city': '杭州', 'theme': '漫游', 'voice_engine': 'tianyi'})
        self.assertEqual(value.voice_engine, 'reselect')

    def test_retired_voice_never_substitutes_another_engine(self):
        with tempfile.TemporaryDirectory() as directory:
            config = replace(settings, data_dir=Path(directory))
            builder = PerShotAudioBuilder(config, None)
            with (
                patch("backend.app.services.audio_sync.generate_edge_tts") as edge,
                patch("backend.app.services.audio_sync.generate_system_speech") as system,
                self.assertRaisesRegex(ValueError, "重新选择"),
            ):
                builder._synthesize_cached("你好。", "旧音色", 1, "reselect")
            edge.assert_not_called()
            system.assert_not_called()

    def test_configured_bank_id_is_preserved_in_cache_and_request(self):
        def synthesize(text, path, voice, rate):
            self.assertEqual(voice, 'guide-02')
            generate_tone(path, 0.3, 440, 0.1)
            return Mock(model='local-test')
        with tempfile.TemporaryDirectory() as directory:
            cfg = replace(settings, data_dir=Path(directory), tts_base_url='http://localhost/v1',
                          tts_api_key='test', tts_voice_catalog='{"guide-02":"导览"}')
            builder = PerShotAudioBuilder(cfg, None)
            with patch('backend.app.services.audio_sync.OpenAICompatibleTTSProvider.synthesize', side_effect=synthesize) as synth:
                path, first = builder._synthesize_cached('测试。','guide-02',1,'voicebank')
                _, cached = builder._synthesize_cached('测试。','guide-02',1,'voicebank')
                self.assertEqual(synth.call_count,1)
                self.assertEqual(cached['voice_id'],'guide-02')
                self.assertTrue(cached['cache_hit'])
                self.assertFalse(first['cache_hit'])
                self.assertEqual(probe_audio(path)['sample_rate'],48000)

    def test_minimax_engine_reuses_gateway_key_and_persists_voice_id(self):
        def synthesize(text, path, voice, rate, **kwargs):
            self.assertEqual(voice, "MiniMax·温暖女声")
            self.assertEqual(kwargs["api_key"], "gateway-key")
            self.assertEqual(kwargs["base_url"], "https://gateway.example/minimax/v1")
            self.assertEqual(kwargs["model"], "minimax-speech-2.8-hd")
            subprocess.run(
                ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                 "-i", "sine=frequency=440:sample_rate=32000", "-t", "0.3", str(path)],
                check=True,
            )
            return {"model": kwargs["model"], "voice_id": "Chinese (Mandarin)_Warm_Girl"}

        with tempfile.TemporaryDirectory() as directory:
            # 只配 IMAGE_API_KEY：MiniMax 应复用它，不要求另配一份 key。
            cfg = replace(
                settings, data_dir=Path(directory),
                minimax_tts_api_key="", minimax_tts_base_url="https://gateway.example/minimax/v1",
                minimax_tts_model="minimax-speech-2.8-hd", image_api_key="gateway-key",
            )
            builder = PerShotAudioBuilder(cfg, None)
            with patch("backend.app.services.audio_sync.generate_minimax_tts", side_effect=synthesize):
                path, info = builder._synthesize_cached("西湖的清晨。", "MiniMax·温暖女声", 1, "minimax")
            self.assertEqual(info["provider"], "minimax-tts")
            self.assertEqual(info["voice_id"], "Chinese (Mandarin)_Warm_Girl")
            self.assertEqual(probe_audio(path)["sample_rate"], 48000)

    def test_gateway_voice_engines_survive_task_input_validation(self):
        # 回归：白名单漏掉新引擎时，选 MiniMax 的任务保存会报"未知的配音来源"。
        for engine in ("minimax", "minimax-turbo", "doubao", "qwen", "mimo", "kling"):
            with self.subTest(engine=engine):
                value = TaskInput.from_dict({
                    "city": "杭州", "theme": "漫游", "voice_engine": engine, "voice": "测试音色",
                })
                self.assertEqual(value.voice_engine, engine)

    def test_voice_engine_groups_expose_gateway_providers(self):
        from backend.app.services.catalog import get_catalog

        cfg = replace(settings, image_api_key="gateway-key", kling_tts_voices="{}")
        groups = {group["engine"]: group for group in get_catalog(cfg)["voice_groups"]}
        self.assertEqual(
            set(groups), {"minimax", "minimax-turbo", "doubao", "qwen", "mimo"}
        )
        self.assertNotIn("kling", groups)
        cfg = replace(cfg, kling_tts_voices='{"可灵·女声":"voice_abc"}')
        groups = {group["engine"]: group for group in get_catalog(cfg)["voice_groups"]}
        self.assertEqual(groups["kling"]["voices"], {"可灵·女声": "voice_abc"})

    def test_gateway_engines_dispatch_to_their_provider(self):
        cases = [
            ("doubao", "generate_doubao_tts", "doubao-tts", ".mp3"),
            ("qwen", "generate_qwen_tts", "qwen-tts", ".mp3"),
            ("mimo", "generate_mimo_tts", "mimo-tts", ".wav"),
        ]
        for engine, patch_name, provider, suffix in cases:
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as directory:
                def synthesize(text, path, voice, rate, **kwargs):
                    subprocess.run(
                        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                         "-i", "sine=frequency=440:sample_rate=32000", "-t", "0.3", str(path)],
                        check=True,
                    )
                    return {"model": kwargs.get("model") or kwargs.get("resource_id") or provider,
                            "voice_id": voice}
                cfg = replace(
                    settings, data_dir=Path(directory), image_api_key="gateway-key",
                    minimax_tts_api_key="",
                )
                builder = PerShotAudioBuilder(cfg, None)
                with patch(f"backend.app.services.audio_sync.{patch_name}", side_effect=synthesize):
                    path, info = builder._synthesize_cached("西湖的清晨。", "测试音色", 1, engine)
                self.assertEqual(info["provider"], provider)
                self.assertEqual(probe_audio(path)["sample_rate"], 48000)

    def test_minimax_voice_names_map_to_ids_and_unknown_falls_back(self):
        from backend.app.providers.tts import (
            MINIMAX_DEFAULT_VOICE,
            MINIMAX_TURBO_VOICES,
            MINIMAX_VOICES,
            minimax_voice_id,
        )

        self.assertEqual(minimax_voice_id("MiniMax·温润男声"), MINIMAX_VOICES["MiniMax·温润男声"])
        self.assertEqual(
            minimax_voice_id("MiniMax Turbo·温润男声"),
            MINIMAX_TURBO_VOICES["MiniMax Turbo·温润男声"],
        )
        self.assertEqual(minimax_voice_id("Chinese (Mandarin)_Radio_Host"), "Chinese (Mandarin)_Radio_Host")
        # 切引擎时残留的 Edge 音色不能让整条配音线报错。
        self.assertEqual(minimax_voice_id("晓晓·温暖女声"), MINIMAX_VOICES[MINIMAX_DEFAULT_VOICE])

    def test_existing_mono_tts_cache_is_upgraded_without_resynthesis(self):
        with tempfile.TemporaryDirectory() as directory:
            config = replace(settings, data_dir=Path(directory), tts_provider='windows')
            builder = PerShotAudioBuilder(config, None)
            key = builder._cache_key('windows-system-speech', 'installed-system-voice', '女声', 1, '测试。', 0)
            cached = builder.cache_dir / f'{key}.wav'
            cached.parent.mkdir(parents=True)
            subprocess.run(
                ['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                 '-i', 'sine=frequency=440:sample_rate=48000', '-t', '0.3',
                 '-ac', '1', str(cached)], check=True,
            )
            with patch('backend.app.services.audio_sync.generate_system_speech') as synthesize:
                path, trace = builder._synthesize_cached('测试。', '女声', 1, 'windows')
            synthesize.assert_not_called()
            self.assertTrue(trace['cache_hit'])
            # 合并后逐段保持 48kHz 单声道（PR #3 响度口径），立体声在拼接层统一转换；
            # mono 旧缓存必须能直接命中，不允许重新计费合成。
            self.assertEqual(probe_audio(path)['channels'], 1)

    def test_upload_never_silently_substitutes_voice(self):
        with tempfile.TemporaryDirectory() as directory:
            config = replace(settings, data_dir=Path(directory))
            builder = PerShotAudioBuilder(config, None)
            shot = Shot('s',1,4,'','','你好。','你好。')
            with patch.object(builder, '_synthesize_cached') as synthesize, self.assertRaisesRegex(ValueError, '尚未绑定配音音频'):
                builder.build('t', [shot], voice='上传配音音频', rate=1, target_duration=10, force_provider='upload')
            synthesize.assert_not_called()

    def test_imported_audio_and_custom_gap_keep_measured_sync(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audio = root/'import.wav'
            generate_tone(audio, 0.6, 440, 0.1)
            config = replace(settings, data_dir=root)
            shots = [Shot(f's{i}',i,1,'','','测试','测试',audio_local_path=str(audio),voice_pause_after=0.4,voice_pitch_offset=15) for i in (1,2)]
            result = PerShotAudioBuilder(config,None).build('t',shots,voice='上传配音音频',rate=1,target_duration=5,force_provider='upload')
            self.assertAlmostEqual(result.cues[1].start-result.cues[0].end,0.4,places=3)
            self.assertAlmostEqual(result.total_duration,sum(s.duration_sec for s in shots),places=3)
            self.assertFalse(result.provider_trace[0]['prosody']['applied'])
            self.assertEqual(probe_audio(Path(result.voice_path))['sample_rate'],48000)

    def test_unsaved_preview_and_plan_do_not_mutate_task(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = replace(settings, data_dir=root)
            storage = Storage(root/'test.sqlite3')
            task = Task(id='test', input=TaskInput.from_dict({'city':'杭州','theme':'漫游'}), status='draft',
                        shots=[Shot('s',1,30,'','','旧旁白。','旧旁白。')])
            storage.save_task(task)
            before = copy.deepcopy(storage.get_task('test'))
            orchestrator = Orchestrator(config, storage)
            payload = {'input':{'voice_style':'warm'}, 'shots':[{'id':'s','narration':'新旁白，连着读。','subtitle':'新旁白，连着读。','voice_pitch_offset':2}]}
            plan = orchestrator.voice_preview('test',payload,synthesize=False)
            self.assertEqual(plan['clips'][0]['phrases'][0]['text'], '新旁白，连着读。')
            audio = root/'tone.wav'
            generate_tone(audio,0.7,440,0.1)
            with patch.object(orchestrator.audio_builder, '_synthesize_cached', return_value=(audio, {'provider':'test-tone','model':'test-only'})):
                result = orchestrator.voice_preview('test',payload,synthesize=True)
            self.assertEqual(result['timing'],'measured')
            self.assertIn('/voice-previews/',result['audio_url'])
            self.assertEqual(storage.get_task('test'),before)
            with self.assertRaises(ValueError):
                orchestrator.voice_preview('test',{'shot_id':'missing'},synthesize=False)

    def test_explicit_neural_failure_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            builder = PerShotAudioBuilder(replace(settings,data_dir=Path(directory)),None)
            with patch('backend.app.services.audio_sync.generate_edge_tts',side_effect=RuntimeError('network unavailable')), patch('backend.app.services.audio_sync.generate_system_speech') as system:
                with self.assertRaisesRegex(RuntimeError,'network unavailable'):
                    builder._synthesize_cached('测试','晓晓·温暖女声',1,'edge')
                system.assert_not_called()


if __name__ == '__main__':
    unittest.main()
