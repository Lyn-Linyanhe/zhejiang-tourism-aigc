# 开发指南

> 更新日期：2026-11-29（对应 `main@4cf703a`）
> 面向要改这个仓库代码的人。运维部署见 `docs/operations.md`，架构见 `docs/architecture.md`。

## 1. 环境准备

### 依赖

运行时**只用 Python 标准库**（`requirements.txt` 只有 `pillow` 一个可选依赖，用于登记图片尺寸）。这样设计是为了离线可验收。

- Windows 10/11
- Python 3.11+（CI 与本地实测用 3.12）
- FFmpeg + FFprobe 在 PATH 上（渲染与音频测试需要）

```bash
python -m pip install -r requirements.txt
```

### 启动

```bash
# 方式一：双击 START.cmd（会自动补 Edge TTS 和 FFmpeg）
# 方式二：直接起服务
python -m backend.app.main
```

服务默认监听 `127.0.0.1:8790`（`config.py:49` 的 `APP_PORT`）。浏览器打开 <http://127.0.0.1:8790/>。

> **注意端口分工**：8790 是后端应用，8787 是聚合网关。打后端 `/api/*` 的脚本不要指向 8787。

### 环境变量

复制 `.env.example` 为 `.env` 再改。关键项：

| 变量 | 默认 | 作用 |
|---|---|---|
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8790` | 服务监听地址 |
| `DATA_DIR` | `runtime` | 数据根目录（SQLite、媒体、缓存） |
| `DEFAULT_PROVIDER` | `offline` | LLM 默认 provider（`offline` 或 `openai-compatible`） |
| `ALLOW_PROVIDER_FALLBACK` | `false` | LLM 失败是否降级到 offline |
| `LLM_BASE_URL` / `LLM_API_KEY` | 空 | OpenAI 兼容文本模型地址与密钥 |
| `LLM_MODEL` | `gpt-4o-mini` | 文本模型名（实际使用请改成 `deepseek-chat` 等） |
| `ASSET_PROVIDER` | `ai-video` | 素材来源默认档 |
| `ASSET_CONCURRENCY` | `4` | 逐镜素材并发生成数 |
| `IMAGE_*` / `VIDEO_*` | — | 图像/视频 provider 配置 |
| `VISION_MODEL` | 空 | 视觉验收模型；空则不启用语义验收 |
| `SEMANTIC_QA_STRICT` | `false` | 语义验收不过时是否让整任务失败 |
| `MUSIC_DIR` / `MUSIC_CATALOG_PATH` | `runtime/music` | 曲库目录与清单 |

完整清单见 `backend/app/config.py`。

> 表里的默认值是 `config.py` 的代码默认值。`.env.example` 里 `DEFAULT_PROVIDER` 写的是 `deepseek`（更接近实际使用），两者不同是刻意的：代码默认保证无 `.env` 也能离线跑，示例文件引导你接真实模型。

**环境变量优先级**：`_load_dotenv()`（`config.py:25`）用 `if name not in os.environ` 判断——**系统环境变量优先，`.env` 只补空缺**。`_env()`（`config.py:32`）本身只做 `os.getenv` 取值。本地调试时如果改了 `.env` 不生效，先查系统环境变量。

## 2. 代码结构

```
backend/app/
├── main.py              HTTP 路由与请求处理（无框架，手写分发）
├── config.py            设置（env → Settings dataclass）
├── models.py            领域模型：TaskInput / Task / Shot / AssetRecord
├── storage.py           SQLite 持久化
├── providers/           外部能力适配（LLM / 图像 / 视频 / TTS / 曲库 / 渲染）
│   ├── contract.py      跨模块契约（AssetResult / AssetProvenance / SHOT_TAGS）
│   ├── registry.py      provider 注册表与降级链
│   └── ...
└── services/            业务逻辑（编排 / 知识库 / 验收 / 导出 / 台账）
    ├── orchestrator.py  六阶段流水线总控
    ├── knowledge.py     知识库查询
    ├── semantic_qa.py   语义验收
    └── ...
frontend/                原生 HTML/CSS/JS，无构建工具
tests/                   43 个测试文件（含视频修订回归）
scripts/                 采集、核验、评测、验收脚本
data_zhejiang_kb/        11 城知识库 JSON
docs/                    文档
```

### 两条修改边界

1. **`providers/contract.py` 是全项目唯一耦合点**。改它需要全员同步，且 `CONTRACT_VERSION` 要跟着改。
2. **素材与音视频按维护职责拆成多个文件**，避免多人改同一个文件：`media.py`（素材检索）、`media_ffmpeg.py`（FFmpeg 调用）、`tts.py`、`music.py`。

## 3. 测试

```bash
# 全量
python -m pytest tests/

# 单个文件
python -m pytest tests/test_knowledge.py

# 单个用例
python -m pytest tests/test_reference_images.py::ReferenceImageTests::test_cross_city_never_leaks
```

**当前基线：368 通过 / 1 跳过。**

### 测试分组

| 关注点 | 文件 |
|---|---|
| 领域模型与存储 | `test_domain.py`、`test_storage.py` |
| 知识库 | `test_knowledge.py` |
| 脚本生成与文风 | `test_script_generation.py`、`test_copy_quality.py`、`test_script_export.py` |
| explore 流程 | `test_explore_flow.py`、`test_explore_http.py` |
| 素材与参考图 | `test_reference_images.py`、`test_entity_assets.py`、`test_external_assets.py`、`test_asset_reuse.py` |
| 媒体网关 | `test_media_gateway.py`、`test_cloud_payloads.py`、`test_video_resolution.py`、`test_media_optimization.py`、`test_tokendance_recovery.py` |
| 图库素材 | `test_pexels_media.py`、`test_music_catalog.py` |
| 音频 | `test_audio_sync.py`、`test_mix_loudness.py`、`test_tts_naturalness.py`、`test_music_coverage.py`、`test_audio_runtime.py`、`test_voice_studio.py` |
| 渲染与字幕 | `test_rendering.py`、`test_subtitles.py`、`test_render_request.py`、`test_focus.py` |
| 验收 | `test_visual_qa.py`、`test_semantic_qa.py` |
| 一致性 | `test_consistency_plan.py` |
| API 契约与配置 | `test_api_contracts.py`、`test_library_http.py`、`test_provider_settings.py` |
| 指标与台账 | `test_metrics.py` |
| 端到端 | `test_end_to_end_sync.py` |
| 工程 | `test_pipeline_wiring.py`、`test_restart_recovery.py`、`test_frontend_structure.py`、`test_review_regressions.py`、`test_mpt_adapter.py` |

### 素材缺失时的跳过

部分测试依赖本地素材文件（原曲库 47 首 + 新增 CC0/CC BY 曲目、参考图 322 张）。缺素材时这些用例**跳过并说明原因**，有素材时照常严格断言。这是刻意的：不把「没下载素材」当成代码缺陷。

### CI

`.github/workflows/tests.yml`：windows-latest + Python 3.12 + FFmpeg，push 到 `main` 和 PR 时自动跑全量测试。

> CI 环境的 FFmpeg 与本地版本不同，个别像素级阈值有差异。遇到这类失败先看是不是阈值问题，不要急着改业务代码（参考 `92ccefe` 放宽转场亮度阈值）。

## 4. 常用调试手法

### 看任务状态

```bash
curl -s http://127.0.0.1:8790/api/tasks/<task_id> | python -m json.tool
```

关注字段：`status`、`stage`、`progress`、`error`、`trace.events`、`metrics`、`visual_qa`。

### 从某个阶段重跑

```bash
curl -X POST http://127.0.0.1:8790/api/tasks/<task_id>/retry \
  -H 'Content-Type: application/json' -d '{"from_stage":"assets"}'
```

阶段名见 `docs/architecture.md` 的流水线表。

### 只出脚本不生成

```bash
curl -X POST http://127.0.0.1:8790/api/previews \
  -H 'Content-Type: application/json' \
  -d '{"city":"杭州","landmark":"西湖","theme":"春日漫游","duration":15,"shot_count":4}'
```

### 端到端驱动脚本

`runtime/run_full_ai.py`、`runtime/resume_full_ai.py`、`runtime/run_generation_attempt.py` 会走完整链路。

> **注意**：`main` 上这三个脚本的 `BASE` 常量硬编码为 `http://127.0.0.1:8787`（网关端口），但它们调的是后端 `/api/*`，实测会返回 401。本地分支 `fix/app-base-port`（`b018d8a`）把端口改成 8790 并支持 `APP_BASE` 覆盖，尚未合入 main。用之前先确认端口对得上，或直接改脚本里的 `BASE` 常量。

### 知识库引文核验

```bash
# 全部城市
python scripts/verify_kb_quotes.py

# 指定城市
python scripts/verify_kb_quotes.py --city huzhou shaoxing
```

会联网逐条比对 `evidence_quote` 与来源页面，带页面缓存与退避。当前 633/633 通过（杭州 163、湖州 108 全部核验）。

### 文案质量评测

```bash
python scripts/copy_quality_eval.py
# 与基线对比
python scripts/copy_quality_eval.py --baseline runtime/old_script.json
```

## 5. 常见坑

**改 `.env` 不生效**
系统环境变量会盖住 `.env`（`config.py` 用 `if name not in os.environ`）。先 `echo $LLM_BASE_URL` 确认。

**视频任务重复计费**
`providers/video_gateway.py` 的 `submit()` **只发一次不重试**。不要给它加重试逻辑——失败了会重复计费。要重试由调用方人工决定。

**参考图对视频 provider 无效**
参考图只对 `kind == "image"` 生效。视频 provider 拿到参考图必须忽略走 `generate`，否则整条链会被打断（`test_reference_images.py:140` 的 `test_video_provider_ignores_reference` 锁住）。图生视频的首帧由 `_ensure_first_frame` 单独生成。

**语义验收没跑**
检查 `VISION_MODEL` 是否配置。未配置时 `visual_qa.semantic.status` 会是 `unconfigured`——这是明确的状态，不是通过。

**素材库发布模式拒绝素材**
`visual_usage=publication` 要求素材已审核、许可有效、文件未变。渲染前会重新校验城市、绑定、审核状态和 SHA-256。改过文件或改过元数据都会导致拒绝。

**跨城参考图配错**
`reference_images.find_reference` 不做跨城市兜底，查不到就返回空串退回纯文生图。这是刻意的——配错构图比没有参考更糟。

## 6. 提交前检查

1. `python -m pytest tests/` 全绿
2. 新增的文档/注释里的 `file:line` 是否还对得上
3. 如果改了 `providers/contract.py`，同步更新 `team/CONTRACT.md` 和 `CONTRACT_VERSION`
4. 确认没有把密钥、cookies、会话 token 提交进去：

```bash
git diff --cached | grep -nE 'agg-[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|xsec_token=[A-Za-z0-9_%+=-]{10,}'
```

5. 知识库改动后跑 `python scripts/verify_kb_quotes.py` 确认引文仍能核对上

## 7. 相关文档

| 文档 | 内容 |
|---|---|
| `docs/architecture.md` | 运行拓扑、流水线、provider 回退链、质量闭环 |
| `docs/api.md` | HTTP 接口契约与错误码 |
| `docs/data-model.md` | 任务、镜头、素材、知识库的数据结构 |
| `docs/operations.md` | 部署、验收、恢复、运维 |
| `docs/需求分析.md` | 需求现状、差距、路线图 |
| `IMPROVEMENTS.md` | 版本改进记录与已知限制 |
