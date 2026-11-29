# 数据模型

> 更新日期：2026-11-29（对应 `main` 的 `4cf703a` 代码状态）
> 本文列出运行时数据结构与知识库 schema。字段定义以 `backend/app/models.py` 为准。

## 1. 存储布局

### SQLite（`runtime/db/app.sqlite3`）

三张表：

| 表 | 主键 | 内容 |
|---|---|---|
| `tasks` | `id` | `payload` 存整个 `Task.to_dict()` JSON；另有 `status` / `stage` / `progress` / `created_at` / `updated_at` / `trashed_at` |
| `assets` | `id` | `task_id` + `payload`（`AssetRecord` JSON） |
| `library_assets` | `id` | `payload`（素材库记录 JSON）+ `created_at` / `updated_at` |

**大部分子结构不单独建表**，都内嵌在 `tasks.payload` 里：`trace`、`audio`、`render`、`visual_qa`、`billing_records`、`publication_observations`、`execution_runs`、`shot_candidates`、`selection`。这样 schema 迭代时历史字段不会丢。

### 文件系统（`runtime/media/<task_id>/`）

- 素材文件、首帧、视频片段
- `visual_qa.json`、`qa_failures.json`、`visual-review.json`（cues 不落盘，存在 `task.audio` 里）
- 成片 `final.mp4`、字幕 `subtitles.srt`

### 回收站

`tasks.trashed_at` 非空即在回收站。`save_task` 的 UPSERT 带 `WHERE tasks.trashed_at IS NULL`，防止已删任务被意外复活。

## 2. TaskInput — 创作输入

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `city` | str | — | 城市（必填） |
| `landmark` | str | — | 地标（必填） |
| `theme` | str | — | 主题（必填，≤80 字） |
| `culture` | str | — | 文化线索 |
| `festival` | str | — | 节庆 |
| `audience` | str | — | 受众 |
| `duration` | int | — | 时长，**5–180 秒** |
| `style` | str | — | 叙事风格（5 种之一） |
| `voice` | str | — | 音色 |
| `music_mood` | str | — | 音乐情绪（含「无音乐」） |
| `shot_count` | int | `0` | 镜头数，**0 = 自动**，否则 2–12 |
| `include_ai_label` | bool | `True` | 是否烧录 AIGC 标识 |
| `include_subtitles` | bool | `True` | 是否烧录字幕 |
| `custom_brief` | str | `""` | 补充要求（≤500 字） |
| `asset_source` | str | `"configured"` | 素材来源，决定回退链 |
| `output_resolution` | str | `"1080x1920"` | 画幅 |
| `fps` | int | `30` | 帧率 |
| `voice_rate` / `voice_volume` / `music_volume` | float | 1.0 / 1.0 / 0.18 | 音量与语速 |
| `voice_pitch` / `voice_style` / `voice_expressiveness` | — | 0.0 / natural / 0.5 | 音高、语气、表现力 |
| `voice_engine` | str | `"configured"` | TTS 引擎 |
| `music_ducking` | str | `"不压低"` | 音乐闪避 |
| `visual_usage` | str | `"preview"` | `preview` / `publication` |
| `subject_lock` | str | `""` | 主体锁定描述（跨镜一致性条件） |
| `subject_reference_path` | str | `""` | 主体参考图路径 |
| `music_track_id` | str | `""` | 指定曲目 |

### 校验规则

- `duration` 必须在 5–180
- `shot_count` 为 0（自动）或 2–12
- 指定镜头数时，`duration / shot_count` 必须 ≥ 3 秒
- `theme` ≤ 80 字，`custom_brief` ≤ 500 字
- `visual_usage` 必须是 `preview` 或 `publication`

## 3. Task — 任务

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | str | 任务 ID |
| `input` | TaskInput | 创作输入 |
| `status` | str | `queued` / `draft` / `candidates_ready` / `selected` / `running` / `completed` / `failed` |
| `stage` | str | 当前阶段（见下表） |
| `progress` | int | 0–100 |
| `title` / `summary` / `cta` / `narration` | str | 脚本产物 |
| `tags` | list[str] | 话题标签 |
| `shots` | list[Shot] | 分镜 |
| `assets` | list[AssetRecord] | 素材记录 |
| `creation_mode` | str | `direct` / `explore` |
| `shot_candidates` | list[ShotCandidate] | explore 候选池 |
| `selection` | list[dict] | 用户选择与排序 |
| `candidates_arc` | dict | 叙事骨架（opening/development/climax/closing） |
| `candidate_target` | int | 候选目标数 |
| `audio` | dict | 音频信息（含 `knowledge`、`subject_reviews`、cues） |
| `render` | dict | 渲染元数据 |
| `visual_qa` | dict | 视觉验收报告 |
| `trace` | TraceRecord | 追溯事件 |
| `error` | str | 失败原因 |
| `billing_records` | list[dict] | 人工登记账单 |
| `publication_observations` | list[dict] | 平台传播观测 |
| `execution_runs` | list[dict] | 每次运行的耗时记录 |

### stage 取值

生成阶段（`PIPELINE`，`orchestrator.py:61`）：`scripting` → `prompt_refine` → `storyboard` → `audio` → `assets` → `rendering`

草稿态：`preview`（直出脚本后）、`candidates`（候选池就绪）、`selection`（选择完成）、`review`（全部完成）

## 4. Shot — 分镜

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` / `order` | str / int | 标识与顺序 |
| `duration_sec` | float | 时长（受 `MIN_SHOT_SECONDS=3.0` 约束） |
| `title` | str | 镜头标题 |
| `visual_prompt` | str | 画面描述（精修后为五要素 prompt） |
| `narration` / `subtitle` | str | 旁白与字幕（必须一致） |
| `transition` | str | 转场（`contract.py` 的 `TRANSITIONS` 定义 10 个名字，FFmpeg 层映射到 8 种不同 xfade preset——`slideleft`/`smoothleft` 共用 `smoothleft`，`slideright`/`smoothright` 共用 `smoothright`） |
| `motion` | str | 运镜 |
| `focus_x` / `focus_y` | float | 取景锚点 |
| `asset_url` / `asset_id` / `asset_local_path` | str | 素材定位 |
| `asset_media_type` / `asset_model` | str | 素材类型与生成模型 |
| `asset_first_frame_path` | str | 首帧路径（图生视频用） |
| `asset_seed` | int | 生成种子 |
| `subject_group` / `subject_reference` | str | 主体分组与参考图 |
| `audio_url` / `audio_local_path` | str | 配音 |
| `voice_style` / `voice_rate_scale` / `voice_pitch_offset` / `voice_pause_after` | — | 逐镜语音参数 |
| `entity_id` / `shot_tag` | str | 关联知识库实体与镜头类型 |
| `library_asset_id` | str | 绑定的素材库记录 |
| `search_queries` | list[str] | 素材检索词 |

## 5. ShotCandidate — explore 候选

| 字段 | 说明 |
|---|---|
| `id` | 候选 ID（`c1`…） |
| `role` | `opening` / `subject` / `detail` / `person` / `closing` |
| `title` / `hook` | 标题与钩子 |
| `imagery` | 2–4 个可拍摄锚点 |
| `place` / `time_of_day` / `shot_size` / `motion` | 拍摄要素 |
| `why` | 选择理由 |
| `duration_hint` | 建议时长 |

结构配额 opening/subject/detail/person/closing 比例 0.2/0.4/0.2/0.1/0.1（对应 10 个时的 2/4/2/1/1，按候选总数等比换算）；方向互斥（主体+景别+时段不得重复）；锚点必须可拍摄且地点在所选城市内。

## 6. AssetRecord — 素材记录

记录一次素材获取的完整来源。关键字段：

| 字段 | 说明 |
|---|---|
| `id` / `shot_id` / `task_id` | 标识与归属 |
| `media_type` | `image` / `video` |
| `local_path` / `url` | 本地路径与访问 URL |
| `provenance.sha256` | 文件指纹（在 `provenance` 内，不在顶层） |
| `provenance` | 来源信息：`classification`（`ai-generated` / `entity-approved` / `external-candidate`）、source、author、license、allowed_usages、日期 |
| `visual_fingerprint` | 画面指纹（语义验收失败会写成 `semantic-failed:<id>` 强制重生成） |
| `is_ai_generated` | 是否 AI 生成（语义验收只判这类） |

## 7. 素材库记录（`library_assets`）

| 字段 | 说明 |
|---|---|
| `id` | 默认 `library_<sha256前16位>` |
| `asset_type` | `image` / `video` |
| `local_path` / `url` / `sha256` | 定位与指纹 |
| `entity_id` / `city` / `shot_tags` | 关联实体与镜头类型 |
| `review_status` | `pending` / `approved` / `rejected` |
| `license_status` | `pending` / `approved` / `rejected` |
| `allowed_usages` | `["preview"]` 和/或 `["publication"]` |
| `source_url` / `source_title` / `author` | 来源 |
| `license` / `license_url` / `license_evidence` | 许可 |
| `valid_until` / `retrieved_at` / `checked_at` | 时效与核查时间 |

### 发布准入条件

`usage="publication"` 分两层校验。

**第一层：`_publication_ready`（`storage.py:29`，7 项）**

1. `asset_type` 属于 `MEDIA_TYPES`
2. `review_status == "approved"`
3. `license_status == "approved"`
4. `allowed_usages` 含 `publication`
5. `license` / `author` / `source_url` 三项均非空
6. `license_url` 或 `license_evidence` 至少一项非空
7. `valid_until` 未过期

**第二层：检索时（`storage.py:210`）**

8. 文件真实存在
9. `sha256` 与登记一致（`library_file_matches`）

任何一项不满足就不进发布候选。修改 entity/source/author/license/usage/有效期会把两个状态重置为 `pending`。

## 8. 知识库 schema（`data_zhejiang_kb/<city>.json`）

```
{
  "city": "湖州",
  "city_meta": {          // 可选，当前仅杭州、绍兴填写
    "aliases": [...],
    "city_dna": "...",
    "slogan": "...",
    "best_season": "...",
    "positioning": "..."
  },
  "entities": [ { ... } ]
}
```

### 实体字段

| 字段 | 说明 |
|---|---|
| `id` | 唯一 ID（`huz-nanxun`） |
| `type` | `scenic` / `intangible` / `cuisine` / `festival` / `legend` / `person` |
| `name` / `aliases` | 名称与别名（别名用于实体解析） |
| `level` | 级别（如国家级非遗） |
| `location` | 位置 |
| `facts` | 注入用的事实正文列表 |
| `fact_records` | 逐条来源记录 |
| `keywords_en` | 画面检索英文关键词 |
| `imagery` | 画面意象 |
| `scenario_tags` | 场景标签（可用于实体解析） |
| `micro_drama_hook` | 微短剧钩子 |
| `cultural_significance` | 文化意义 |
| `best_season` | 最佳季节 |

### fact_records 字段

| 字段 | 说明 |
|---|---|
| `text` | 事实原文 |
| `source_url` / `source_title` / `source_publisher` / `source_id` | 来源定位 |
| `evidence_quote` | 原文摘录（用于联网核验） |
| `fact_type` | 事实类型（`history` 等） |
| `retrieved_at` / `checked_at` | 采集与核查日期 |
| `valid_until` | 时效（时效性事实才填） |
| `license_status` | 来源文本的许可状态 |
| `reuse_status` | 复用状态 |
| `fact_index` | 可选，绑定到 `facts[]` 的某条（用于「事实是图片描述」这类特殊情况） |
| `notes` | 备注 |

### facts 与 fact_records 的关系

`facts` 是注入用的正文，`fact_records` 是来源记录。**两者不必一一对应**：一个实体可以只登记核心事实的来源（如西湖 6 条事实登记 1 条来源），未登记来源的事实注入时标为「其余仅作背景」。

当前规模：11 城 / 181 实体 / 688 条事实 / 642 条来源记录，其中 633 条有 `evidence_quote` + `source_url`。

### `_meta.json`

登记 `schema_version`、`entity_types`（六类）、`field_contract`（逐字段说明）、`cities`（各市实体数与记录数）、`quality_rules`。改知识库 schema 时同步更新这里。

## 9. 指标结构（`metrics`）

任务详情里的 `metrics` 分四段：

| 段 | 内容 |
|---|---|
| `cost` | provider 上报金额，带 `amount_status`（`reported` / `incomplete` / `not_reported`）。缺失即未知，不补零 |
| `billing` | 人工登记的账单，按币种分组，不跨币种求和 |
| `execution` | 实测流水线耗时（每次运行一条） |
| `publication_observations` | 平台公开帖文观测，分平台分窗口，不跨平台求和 |

`cost` 只统计显式标记 `cost_reported: true` 的调用。适配器当前默认 false，因为 `cost_per_call` 的 0 是占位值不是报价。

## 10. 视觉验收结构（`visual_qa`）

| 段 | 内容 |
|---|---|
| 顶层 | 视频镜头数、解码后清晰度/对比度/熵、跨镜亮度与色彩漂移 |
| `semantic` | 语义验收：逐镜 `matches_shot` / `subject_consistent` / `reference_similarity` / `violations` / `location_plausible` / `present_anchors` / `note` |
| `semantic.status` | `checked` / `failed` / `skipped` / `unconfigured` |

`unconfigured` 表示没配 `VISION_MODEL`——是明确状态，不是通过。整体是否通过看布尔字段 `semantic.passed`（`status == "checked"` 且无阻断项才为 true）。
