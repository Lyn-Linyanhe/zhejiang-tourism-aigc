"""前端结构回归：防止三线合并类事故再次留在页面里。

2026-11-23 发现 index.html 残留一行 ``=======`` 及其后约 50 行旧版 DOM，
与新版形成重复 ID（create-form、view-projects、music-modal 等），
页面行为不可预测。本文件用静态检查守住两条底线：

1. 不得残留任何 git 合并冲突标记；
2. 同一 HTML 文档内 id 不得重复。
"""

import re
import unittest
from pathlib import Path

from backend.app.config import PROJECT_ROOT

FRONTEND_FILES = ("index.html",)


class FrontendStructureTests(unittest.TestCase):
    def _read(self, name: str) -> str:
        return (PROJECT_ROOT / "frontend" / name).read_text(encoding="utf-8")

    def test_no_conflict_markers(self):
        for name in FRONTEND_FILES:
            text = self._read(name)
            for marker in ("<<<<<<<", "=======", ">>>>>>>"):
                self.assertNotIn(
                    marker,
                    text,
                    msg=f"{name} 残留合并冲突标记 {marker}；若是有意输出请换写法",
                )

    def test_no_duplicate_ids(self):
        for name in FRONTEND_FILES:
            text = self._read(name)
            ids = re.findall(r'\bid="([^"]+)"', text)
            duplicated = sorted({value for value in ids if ids.count(value) > 1})
            self.assertEqual(
                duplicated,
                [],
                msg=f"{name} 存在重复 id：{duplicated}（会导致 DOM 行为不可预测）",
            )

    def test_scripts_mounted_once(self):
        text = self._read("index.html")
        self.assertEqual(text.count('src="/app.js"'), 1)
        self.assertEqual(text.count('src="/voice-studio.js"'), 1)
        self.assertEqual(text.count('src="/wizard.js"'), 1)
        self.assertEqual(text.count('src="/video-revisions.js"'), 1)
        self.assertLess(text.index('src="/video-revisions.js"'), text.index('src="/app.js"'))
        self.assertTrue(text.rstrip().endswith("</html>"))

    def test_wizard_defines_five_steps_and_loads_before_app(self):
        wizard = self._read("wizard.js")
        for label in ("需求", "选镜头", "审核脚本", "审核 prompt", "生成验收"):
            self.assertIn(label, wizard, f"wizard.js 缺少步骤 {label}")
        index = self._read("index.html")
        self.assertLess(
            index.index('src="/wizard.js"'), index.index('src="/app.js"'),
            "wizard.js 必须先于 app.js 加载",
        )

    def test_no_duplicate_music_library_loader_and_wizard_bindings_intact(self):
        app_js = self._read("app.js")
        wizard_js = self._read("wizard.js")
        voice_js = self._read("voice-studio.js")
        self.assertEqual(
            len(re.findall(r"\bfunction\s+loadMusicLibrary\b", app_js)),
            1,
            "app.js 不应存在重名 loadMusicLibrary 声明覆盖",
        )
        self.assertIn("loadSystemMusicLibrary", app_js)
        for token in (
            'data-shot-field="library_asset_id"',
            'data-shot-field="focus_x"',
            'data-shot-field="focus_y"',
            'data-shot-field="subject_group"',
            'data-shot-field="subject_reference"',
            "data-reference-file",
            "data-retry-stage",
            "data-browse-music",
            "data-clear-music-track",
            "data-narration-meter",
            "stageMarkup(",
            "taskRecordMarkup(",
            'creation_mode === "explore"',
        ):
            self.assertIn(token, wizard_js, f"wizard.js 缺少 {token}")
        self.assertIn('"minimax"', voice_js)
        self.assertNotIn("prompt(", app_js, "应使用结构化 dialog 替代原生 prompt() 弹窗")
        index = self._read("index.html")
        self.assertIn('id="billing-dialog"', index)
        self.assertIn('id="observation-dialog"', index)

    def test_music_library_shows_rights_labels(self):
        app_js = self._read("app.js")
        index = self._read("index.html")
        for token in ("rights_label", "musicRightsBadge", "rights-badge", "musicPickNote"):
            self.assertIn(token, app_js, f"app.js 缺少授权标注渲染：{token}")
        self.assertIn('id="music-filter-style"', index)
        self.assertIn('id="music-filter-rights"', index)
        self.assertIn("music-filter-rights", app_js)
        self.assertIn("无授权凭证 · 仅限内部", index)
        self.assertIn("CC BY", index)

    def test_no_legacy_draft_editor_selectors_and_dirty_sync_intact(self):
        app_js = self._read("app.js")
        wizard_js = self._read("wizard.js")
        voice_js = self._read("voice-studio.js")
        revisions_js = self._read("video-revisions.js")
        for name, content in (
            ("app.js", app_js),
            ("wizard.js", wizard_js),
            ("voice-studio.js", voice_js),
            ("video-revisions.js", revisions_js),
        ):
            self.assertNotIn(".draft-editor", content, f"{name} 不应保留失效的 .draft-editor 选择器")
        self.assertIn('draft: ".wizard-body"', app_js)
        self.assertIn("persistUploadedLibraryBinding", app_js)
        self.assertIn("syncVoiceControl", voice_js)
        self.assertGreaterEqual(voice_js.count("state.wizardDirty = true"), 2)
        self.assertGreaterEqual(app_js.count("state.wizardDirty = true"), 4)
        self.assertIn("voiceChoiceOptions", wizard_js)
        self.assertIn('Boolean(task.error)', wizard_js)

    def test_frontend_api_routes_exist_in_backend(self):
        main_py = (PROJECT_ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
        frontend_code = "\n".join(
            self._read(name) for name in ("app.js", "wizard.js", "voice-studio.js", "video-revisions.js")
        )
        # Extract literal /api/... prefixes called via fetch/api(...) or download anchors
        called_paths = set(re.findall(r'(/api/[a-zA-Z0-9_-]+)', frontend_code))
        for api_prefix in sorted(called_paths):
            self.assertIn(api_prefix, main_py, f"前端调用的接口 {api_prefix} 未在 main.py 找到")

    def test_wizard_step_and_attach_panel_logic(self):
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not installed")
        wizard_path = (PROJECT_ROOT / "frontend" / "wizard.js").as_posix()
        app_path = (PROJECT_ROOT / "frontend" / "app.js").as_posix()
        script = (
            "const fs = require('fs');\n"
            "const vm = require('vm');\n"
            "const wizardCode = fs.readFileSync(" + json.dumps(wizard_path) + ", 'utf8');\n"
            "let appCode = fs.readFileSync(" + json.dumps(app_path) + ", 'utf8');\n"
            "appCode = appCode.replace(/\\r?\\nboot\\(\\);\\s*$/, '\\n');\n"
            "const classes = () => {\n"
            "  const set = new Set();\n"
            "  return { toggle(name, force) { force ? set.add(name) : set.delete(name); }, has(name) { return set.has(name); } };\n"
            "};\n"
            "const controls = {\n"
            "  '.wizard-body [data-input-field=\"visual_usage\"]': { value: 'publication', dataset: {} },\n"
            "  '.wizard-body [data-input-field=\"asset_source\"]': { value: 'upload', disabled: false, dataset: { savedSource: 'pexels' } },\n"
            "  '#source-note': { textContent: '' },\n"
            "};\n"
            "const panels = [\n"
            "  { dataset: { when: 'asset-upload' }, classList: classes() },\n"
            "  { dataset: { when: 'voice-upload' }, classList: classes() },\n"
            "  { dataset: { when: 'music-upload' }, classList: classes() },\n"
            "];\n"
            "const ctx = vm.createContext({\n"
            "  window: {},\n"
            "  document: {\n"
            "    querySelector: (sel) => controls[sel] || null,\n"
            "    querySelectorAll: (sel) => (sel === '.wizard-body [data-when]' ? panels : []),\n"
            "  },\n"
            "  URLSearchParams,\n"
            "  CSS: { escape: (x) => x },\n"
            "});\n"
            "const output = vm.runInContext(wizardCode + '\\n' + appCode + '\\n' + `\n"
            "state.activeTask = { input: { voice: '无配音', music_mood: '无音乐' } };\n"
            "state.systemConfig = { providers: { asset: [{ name: 'local-library', label: '本地素材库', description: '本地素材库说明' }] } };\n"
            "syncAttachPanels();\n"
            "const failedCandidates = { id: 't1', creation_mode: 'explore', status: 'failed', error: 'fail', shot_candidates: [], shots: [] };\n"
            "const failedRender = { id: 't2', creation_mode: 'explore', status: 'failed', error: 'err', shots: [{ id: 's1' }], audio: {} };\n"
            "const timingBlock = { id: 't3', creation_mode: 'explore', status: 'draft', shots: [{ id: 's1' }], audio: { timing_block: { message: 'over' } } };\n"
            "JSON.stringify({\n"
            "  fc_step: wizardStepFor(failedCandidates),\n"
            "  fc_avail5: wizardStepAvailable(failedCandidates, 5),\n"
            "  fr_step: wizardStepFor(failedRender),\n"
            "  tb_step: wizardStepFor(timingBlock),\n"
            "});\n"
            "`, ctx);\n"
            "const parsed = JSON.parse(output);\n"
            "parsed.source_val = controls['.wizard-body [data-input-field=\"asset_source\"]'].value;\n"
            "parsed.source_disabled = controls['.wizard-body [data-input-field=\"asset_source\"]'].disabled;\n"
            "parsed.source_note = controls['#source-note'].textContent;\n"
            "parsed.hidden_panels = panels.filter(p => p.classList.has('is-hidden')).map(p => p.dataset.when);\n"
            "console.log(JSON.stringify(parsed));\n"
        )
        res = subprocess.run([node, "-"], input=script, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip())
        self.assertEqual(out["fc_step"], 5)
        self.assertTrue(out["fc_avail5"])
        self.assertEqual(out["fr_step"], 5)
        self.assertEqual(out["tb_step"], 3)
        self.assertEqual(out["source_val"], "local-library")
        self.assertTrue(out["source_disabled"])
        self.assertEqual(out["source_note"], "本地素材库说明")
        self.assertEqual(out["hidden_panels"], ["asset-upload", "voice-upload", "music-upload"])

    def test_ui_ux_guards_and_accessibility(self):
        html = self._read("index.html")
        css = self._read("styles.css")
        app_js = self._read("app.js")
        wizard_js = self._read("wizard.js")
        voice_js = self._read("voice-studio.js")
        revision_js = self._read("video-revisions.js")

        self.assertIn("id=\"clear-music-track\"", html)
        self.assertIn("id=\"preview-voice\"", html)
        self.assertIn("/api/voice-sample", app_js)
        self.assertIn("overflow-x:clip;", css)
        self.assertNotIn(".main { grid-column:2; min-width:0; padding:32px 48px 80px; overflow:hidden; }", css)
        self.assertIn(".toast { position:fixed;right:28px;bottom:28px;z-index:100;", css)
        self.assertIn(".field-note { display:block;", css)
        self.assertNotIn("  color:white;\n", css)
        self.assertNotIn("var(--accent)", css)
        self.assertIn(".modal-head .icon-button", css)
        self.assertIn(".primary-button:disabled", css)
        self.assertIn(".text-button:disabled", css)
        self.assertIn(".wizard-nav{flex-wrap:wrap", css)
        self.assertIn(".revision-comparison{grid-template-columns:1fr}", css)

        for token in (
            "closeMusicLibrary",
            '"Escape"',
            "submitCandidateSelection.busy",
            "saveDraft.busy",
            "generateTask.busy",
            "retryTask.busy",
            "refreshServiceStatus",
            "syncLatestButton",
            "clear-music-track",
            "正在通过审核…",
            "data-candidate-shift",
            "data-candidate-remove",
            '<select name="status" required>',
            "state.taskDetail = true;",
            "state.activeTask = null;",
        ):
            self.assertIn(token, app_js, f"frontend/app.js 缺少预期保护或交互: {token}")

        self.assertIn("data-visual-meter", wizard_js)
        self.assertIn("regenerateDetail.busy", wizard_js)
        self.assertIn("目标受众", wizard_js)
        self.assertIn("保存脚本与声音修改", wizard_js)
        self.assertIn('voice === "无配音"', voice_js)
        self.assertIn("refreshNarrationMeters(task)", voice_js)
        self.assertIn("data-voice-engine", voice_js)
        self.assertIn("loadedmetadata", revision_js)

    def test_ux_markup_helpers_in_node(self):
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not installed")
        wizard_path = (PROJECT_ROOT / "frontend" / "wizard.js").as_posix()
        voice_path = (PROJECT_ROOT / "frontend" / "voice-studio.js").as_posix()
        app_path = (PROJECT_ROOT / "frontend" / "app.js").as_posix()
        script = (
            "const fs = require('fs');\n"
            "const vm = require('vm');\n"
            "const voiceCode = fs.readFileSync(" + json.dumps(voice_path) + ", 'utf8');\n"
            "const wizardCode = fs.readFileSync(" + json.dumps(wizard_path) + ", 'utf8');\n"
            "let appCode = fs.readFileSync(" + json.dumps(app_path) + ", 'utf8');\n"
            "appCode = appCode.replace(/\\r?\\nboot\\(\\);\\s*$/, '\\n');\n"
            "const ctx = vm.createContext({\n"
            "  window: {},\n"
            "  document: { querySelector: () => null, querySelectorAll: () => [] },\n"
            "  URLSearchParams,\n"
            "  CSS: { escape: (x) => x },\n"
            "});\n"
            "const output = vm.runInContext(voiceCode + '\\n' + wizardCode + '\\n' + appCode + '\\n' + `\n"
            "state.catalog = {\n"
            "  shot_tags: { landmark: '地标全景' }, shot_tag_list: [{ id: 'landmark', label: '地标全景' }],\n"
            "  seed_voices: { '豆包·灵动女声': 'zh_female_vv_uranus_bigtts' },\n"
            "  voice_library: [{ voice: '豆包·灵动女声', engine: 'seed', style: 'natural', description: '豆包语音' }],\n"
            "  voice_styles: { natural: { label: '自然讲述' } },\n"
            "  default_voice_engine: 'seed', default_voice: '豆包·灵动女声',\n"
            "};\n"
            "state.systemConfig = { cities: [{ city: '杭州', entities: [{ id: 'west_lake', name: '西湖' }] }] };\n"
            "const task = {\n"
            "  id: 't_ux', creation_mode: 'explore', status: 'draft', narration: '测试旁白',\n"
            "  input: { city: '杭州', landmark: '西湖', theme: '江南画卷', audience: '亲子', style: '诗意纪实', duration: 20, shot_count: 2, output_resolution: '1080p', fps: 24, asset_source: 'ai-image', voice: '豆包·灵动女声', voice_engine: 'seed', music_mood: '舒缓', visual_usage: 'publication' },\n"
            "  shot_candidates: [{ id: 'c1', role: 'opening', title: '晨光西湖', hook: 'h1', imagery: [] }, { id: 'c2', role: 'closing', title: '夜泊断桥', hook: 'h2', imagery: [] }],\n"
            "  selection: [{ candidate_id: 'c1', order: 1 }, { candidate_id: 'c2', order: 2 }],\n"
            "  shots: [{ id: 's1', order: 1, entity_id: 'west_lake', shot_tag: 'landmark', visual_prompt: '一段测试画面描述。', intent_anchors: ['西湖'], must_avoid: ['现代路牌'], duration_sec: 10 }],\n"
            "  publication: { status: 'pending' },\n"
            "  visual_review: { video_sha256: 'abc', summary: { status: 'pending' }, shots: [{ shot_id: 's1', order: 1, title: '晨光西湖', technical: 'complete', narration: '测试旁白', visual_prompt: '画面', targets: [], samples: [], decision: { status: 'pending', note: '' } }] },\n"
            "};\n"
            "JSON.stringify({\n"
            "  brief: stepBriefMarkup(task),\n"
            "  candidates: candidateSelectionMarkup(task),\n"
            "  prompts: shotPromptEditors(task),\n"
            "  review: visualReviewMarkup(task),\n"
            "  voices: voiceChoiceOptions('豆包·灵动女声'),\n"
            "  studio: voiceStudioMarkup(task),\n"
            "});\n"
            "`, ctx);\n"
            "console.log(output);\n"
        )
        res = subprocess.run([node, "-"], input=script, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip())
        self.assertIn("亲子", out["brief"])
        self.assertIn("1080p / 24fps", out["brief"])
        self.assertIn("data-candidate-shift=\"c1:1\"", out["candidates"])
        self.assertIn("data-candidate-remove=\"c2\"", out["candidates"])
        self.assertIn("data-shot-field=\"entity_id\"", out["prompts"])
        self.assertIn("data-visual-meter=\"s1\"", out["prompts"])
        self.assertIn("is-warn", out["prompts"])
        self.assertIn('<details class="delivery-review" open>', out["review"])
        self.assertIn('<select name="status" required>', out["review"])
        self.assertIn('data-engine="seed" selected', out["voices"])
        self.assertIn('data-voice-engine="seed"', out["studio"])
        self.assertIn('<option value="seed" selected>', out["studio"])


if __name__ == "__main__":
    unittest.main()
