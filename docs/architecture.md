# 架构说明

> 更新日期：2026-11-29（对应 `main@4cf703a`）
> 本文描述系统当前的真实结构，所有 `file:line` 均对应当前代码。改动架构时请同步更新本文。

## 1. 运行拓扑

```mermaid
flowchart LR
    U[浏览器创作工作台] -->|JSON / 轮询| API[Python HTTP API<br/>backend/app/main.py]
    API --> O[Orchestrator<br/>services/orchestrator.py]
    O --> L[LLM provider]
    O --> K[知识库<br/>services/knowledge.py]
    O --> A[素材 provider]
    O --> T[TTS / 曲库 provider]
    O --> V[视觉验收<br/>providers/vision.py]
    O --> R[FFmpeg 渲染器]
    O --> S[(SQLite)]
    A --> F[(runtime/media)]
    T --> F
    R --> F
```

单机单进程：`ThreadingHTTPServer` + 后台线程执行生成。没有消息队列，没有独立 worker 进程。

## 2. 生成流水线

流水线定义在 `services/orchestrator.py:61` 的 `PIPELINE`，六个阶段按序执行，可从中途 `retry`：

| 阶段 | 标签 | 进度区间 | 主要工作 | 入口 |
|---|---|---|---|---|
| `scripting` | 脚本 | 12→27 | 调 LLM 出标题/摘要/CTA/旁白/分镜 | `_scripting` (orchestrator.py:645) |
| `prompt_refine` | 画面精修 | 28→31 | 把一句话画面升级为五要素 prompt + 英文检索词 | `_prompt_refine` (orchestrator.py:702) |
| `storyboard` | 分镜 | 32→36 | 分镜由脚本一并产出，此阶段为空操作 | `_storyboard` (orchestrator.py:841) |
| `audio` | 配音 | 48→58 | 逐镜分句 TTS + 曲库匹配 + 拼接 | `_audio` (orchestrator.py:1629) |
| `assets` | 画面 | 67→76 | 逐镜并发生成/检索素材 + 语义验收 | `_assets` (orchestrator.py:854) |
| `rendering` | 渲染 | 84→96 | FFmpeg 合成字幕、音频、MP4 | `_render` (orchestrator.py:1771) |

阶段调度在 `_run` (orchestrator.py:587)：从 `from_stage` 开始依次执行剩余阶段，异常写入 `task.error` 并置 `failed`。

**另有几个不在这条链上的 stage 值**，代表草稿态而非生成阶段：

- `preview` — `POST /api/previews` 直出脚本后停在草稿（orchestrator.py:160）
- `candidates` — explore 模式生成候选池后（orchestrator.py:194）
- `selection` — 用户完成选择后（orchestrator.py:248）
- `review` — 全部完成后（orchestrator.py:622）

## 3. Provider 注册与回退链

注册表在 `providers/registry.py:721` 起，按 slot 分组：`llm` / `asset` / `tts` / `music` / `render`。

### 素材回退链

`_SOURCE_CHAINS` (registry.py:315) 把用户选的素材来源映射成一条降级链：

| 用户选择 | 回退链 |
|---|---|
| `ai` / `cloud` / `ai-video` / `cloud-i2v` | `ai-video → ai-image → local-library → offline` |
| `ai-t2v` / `cloud-t2v` | `ai-t2v`（不降级，纯文本直出视频） |
| `ai-image` / `cloud-t2i` | `ai-image → local-library → offline` |
| `library` / `local-library` | `local-library → offline` |
| `upload` / `pexels` / `pixabay` / `stock` / `offline` | 单档，不降级 |

### 严格来源不降级

`STRICT_ASSET_SOURCES` (orchestrator.py:46) 里的来源**只走第一档**：生成失败直接报错，不退回本地占位图。这是刻意的——用 AI 的意图不能被静默替换成占位图。

### `_CloudAssetAdapter` 的三个方法

`_CloudAssetAdapter` 是云 provider 的统一包装（`registry.py:206`），只有两个对外方法：

- `create_or_find(task_id, shot, ...)`（`registry.py:240`）— 统一入口。内部按 `kind` 分派：`kind == "image"` 且有参考图时调被包装 provider 的 `edit()`，否则调它的 `generate()`，都没有才回落 `create_or_find()`
- `edit(shot, reference_path, output_dir, ctx)`（`registry.py:284`）— 显式转发图生图。adapter 必须暴露这个方法，否则 `generate_asset` 里的 `hasattr(provider, "edit")` 永远为假，参考图会被静默忽略

`generate` 不是 adapter 的方法，是**被包装的 provider** 的能力。

**关键约束**：参考图只对静帧生成有意义。视频 provider 必须忽略参考图走 `generate`，否则整条链会被打断（`tests/test_reference_images.py:140` 的 `test_video_provider_ignores_reference` 锁住这点）。

## 4. 参考图链路

`services/reference_images.py` 从 `docs/research/xhs-zhejiang-image-index.csv`（322 张 / 38 点位 / 11 城）挑图。

匹配策略按可靠度从高到低（reference_images.py:63 `find_reference`）：

1. 城市 + 点位都对上，且 `shot_tag` 与图片角度一致
2. 城市 + 点位对上（tag 只作偏好，不强制）
3. 都对不上 → 返回空串，调用方退回纯文生图

**不做跨城市兜底**：给杭州镜头配绍兴参考图，构图会把人带偏，比没有参考更糟（`test_reference_images.py:47` 的 `test_cross_city_never_leaks` 锁住）。

`seed` 用镜头 id：同一进程内同一镜挑同一张、不同镜挑不同张（避免全片雷同）。

> **已知限制**：`reference_images.py:82` 用内置 `hash(seed)`，受 `PYTHONHASHSEED` 随机化影响，**跨进程重跑可能挑到不同图**。需要严格复现时应改用稳定哈希（如 sha256）。

接入点在 `orchestrator._ensure_first_frame` (orchestrator.py:1545)：查到参考图后写入 `payload["reference_image_path"]`，并在 trace 记一条 `reference` 事件，标注「reference-only：仅作图片生图输入，不输出原图」。

**版权边界**：参考图仅作图生图输入，生成的是新图；原图不进素材库、不进成片。索引里 322 张全部标 `reference-only / unreviewed`。

## 5. 知识库

`services/knowledge.py` 是知识注入的唯一入口。核心 API：

| 函数 | 作用 |
|---|---|
| `stats()` | 覆盖统计：城市数、实体数、事实数 |
| `canonical_city(name)` | 去空白与「市」后缀（不做别名映射；`normalize_city` 额外剥离「浙江省」前缀） |
| `get_entity(entity_id, city=)` | 按 ID 取实体 |
| `resolve_entity(...)` | 按名称/别名/场景标签解析实体 |
| `english_query(...)` | 给画面检索的英文关键词 |
| `build_generation_context(...)` | 组装注入 prompt 的事实上下文 |

**城市过滤是硬约束**：`build_generation_context` 只注入目标城市的事实，不跨城（`tests/test_knowledge.py` 锁住）。

### 数据 schema

`data_zhejiang_kb/<city>.json` 结构：

```
{
  "city": "湖州",
  "city_meta": { ... },
  "entities": [
    {
      "id": "huzhou-nanxun",
      "name": "南浔古镇",
      "type": "scenic",
      "aliases": [...],
      "location": "...",
      "facts": ["事实一", "事实二"],        // 供注入的正文
      "fact_records": [                     // 逐条来源记录
        {
          "text": "事实原文",
          "source_url": "...",
          "source_title": "...",
          "source_publisher": "维基百科",
          "source_id": "zhwiki-nanxunzhen",
          "evidence_quote": "原文摘录（用于核验）",
          "fact_type": "history",
          "retrieved_at": "2026-11-22",
          "checked_at": "2026-11-22",
          "valid_until": null,
          "license_status": "维基百科文本为 CC BY-SA 4.0；...",
          "reuse_status": "..."
        }
      ],
      "keywords_en": [...],
      "imagery": [...],
      "scenario_tags": [...],
      "micro_drama_hook": "...",
      "cultural_significance": "...",
      "best_season": "...",
      "level": "..."
    }
  ]
}
```

**当前规模**：11 城 / 181 实体 / 688 条事实 / 642 条来源记录，其中 633 条有 `evidence_quote` + `source_url`，可由 `scripts/verify_kb_quotes.py` 联网复核。

`fact_records` 与 `facts` 的关系：`facts` 是注入用的正文列表，`fact_records` 是来源记录。一条记录可以只登记核心事实（如西湖 6 条事实只登记 1 条来源），未登记的事实注入时标为「其余仅作背景」。

## 6. 质量闭环

### 画面 prompt 五要素

`_prompt_refine` (orchestrator.py:702) 把脚本里的一句话画面描述升级为含**主体材质 / 环境光线 / 构图景别 / 色彩 / 画面内动态**的精确 prompt，并产出英文素材检索查询组。离线/上传素材自动跳过；精修失败保留原 prompt 继续。

### 语义验收（VLM）

`services/semantic_qa.py` + `providers/vision.py`。对 AI 生成的每个镜头抽首/中/尾帧，判定：

- 图文匹配度
- 主体一致性（1–5 分）
- 违规元素（现代物闯入 / 乱码文字 / 卡通化 / 地标变形）
- 地点特征
- 意图锚点覆盖率（`intent_anchors` 的命中率，默认阈值 80%，由 `SEMANTIC_MIN_COVERAGE` 配置）

结果写进 `visual_qa.json` 的 `semantic` 段。不通过按 `SEMANTIC_REGEN_ATTEMPTS` 定向修正（缺哪条锚点就点名要求、违规项进负向词、换 seed）重生成；仍不过则标红转人工，失败样本归档到 `media/<task>/qa_failures.json`。

**未配置 `VISION_MODEL` 时明确记 `unconfigured`，不冒充通过。**

调用点：`_semantic_review` (orchestrator.py:1075)，在 `_assets` 内每镜提交后触发。只有 `REGENERABLE_ASSET_PROVIDERS`（生成式三档）会原地重生成；图库/本地素材的替换路径是换候选，不是改 prompt 重画。

### 客观视觉验收

`visual_qa.json` 记录视频镜头数、解码后清晰度/对比度/熵、跨镜亮度与色彩漂移。这部分不依赖视觉模型。

### 图库地域校验

检索候选下载后抽 1 帧问视觉模型「是否与目标城市/地标特征相符」，不符即换下一个候选，避免「拿别处的湖冒充西湖」。

### 文案文风

`services/copy_quality.py` + `copy_banned_terms.json`。系统提示词带文风硬规则（禁用 AI 腔词表、按 5 种叙事风格分化语气、few-shot 正反例），输出经词表扫描，命中自动改写一轮。词表外置，评测口径与拦截口径同一份。

## 7. 数据持久化

`storage.py` 用 SQLite。任务完整 JSON 存在 `tasks.payload`，便于在 schema 迭代时保留历史字段；素材同时写入独立表，便于按来源、授权状态、作者和任务检索。

关键字段：

- `tasks.payload` — 完整任务对象（含 `shots`、`trace`、`render`（渲染 manifest 存这里）、`visual_qa`、`metrics` 快照）
- `assets` 表 — 只有 `id` / `task_id` / `payload` / `created_at`，代码只做写入与按任务删除，不提供跨任务检索
- `library_assets` 表 — 素材库，支持按 `asset_type` / `entity_id` / `city` / `shot_tag` / `review_status` / `usage` / 关键词过滤

> `metrics` 不是持久化字段：`Task` dataclass 没有 `metrics`，它在读取时由 `summarize_task_metrics()` 现算（`main.py:175/241`），不写库。

任务对象的关键结构见 `docs/data-model.md`。

## 8. 失败处理

每个阶段开始和结束都持久化状态。异常写入 `task.error` 和 `trace.events`，状态置 `failed`；前端可显示错误并通过 `POST /api/tasks/{id}/retry` 从指定阶段重跑。

**重跑会清掉上次的 `error` 和 `fallback_used`**（orchestrator.py:608-610）——否则任务明明在跑、界面上还挂着旧报错，或者一次完全走主链路的任务被误判成降级产物。历史 `trace.events` 保留不动。

**付费调用不自动重试**：可能已计费。视频任务创建只发一次（`providers/video_gateway.py:80`），失败就抛错由调用方决定是否人工重试。

`recover_interrupted_tasks` (orchestrator.py:88) 在启动时恢复上次中断的 running 任务。

## 9. 安全与合规

- API Key 只从服务端环境变量读取，不接受将密钥写入数据库
- 静态媒体路径经 `resolve()` + `is_relative_to` 边界检查，防路径穿越（详见 `docs/api.md` 静态资源一节）
- 配置类端点（`/api/provider-settings`、`/api/music-library` 写操作）限本机同源访问
- 输入主题、补充要求、上传 base64 均有长度限制
- 素材记录必须含 source / license / author / usage_scope；默认离线素材标为待授权替换
- `include_ai_label` 默认开启，manifest 记录 AIGC 说明（《人工智能生成合成内容标识办法》）
- 发布模式（`visual_usage=publication`）强制走已审核实体素材库，渲染前重新校验城市、绑定、审核状态和文件指纹

## 10. 前端

原生 HTML / CSS / JS，无构建工具。`frontend/` 下：

| 文件 | 作用 |
|---|---|
| `index.html` | 主工作台 |
| `app.js` | 主逻辑（表单、轮询、分镜编辑、素材库、台账） |
| `voice-studio.js` | 配音工作台 |
| `wizard.js` | 分步向导（探索模式流程） |
| `styles.css` | 样式 |
| `lake-hero.webp` | 首页配图 |

服务端提供静态服务分两类：前端文件走**白名单文件名**（`main.py:272-281`，含 `index.html` / `lake-hero.webp` / `app.js` / `voice-studio.js` / `wizard.js` / `styles.css`）；媒体与曲库走**路径边界校验**（`/media/`、`/library-media/` 用 `resolve()` + `is_relative_to`，`/music/` 用曲库白名单，详见 `docs/api.md`）。都不做目录遍历。

## 11. 测试与 CI

- `python -m pytest tests/`（或 CI 用的 `python -m unittest discover -s tests -v`，两者等价）— **367 通过 / 1 跳过**
- 42 个测试文件，覆盖领域模型、存储、知识库、素材、音频、渲染、API 契约、explore 流程、语义验收等
- CI：`.github/workflows/tests.yml`，windows-latest + Python 3.12 + FFmpeg，push/PR 自动跑

详见 `docs/development.md`。
