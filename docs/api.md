# API Reference

Base URL: `http://127.0.0.1:8790`

All request and response bodies use UTF-8 JSON.

## `GET /api/health`

Returns provider configuration without exposing secrets.

## `GET /api/catalog`

Returns city knowledge, default styles, voice choices, music moods and durations. `entities` lists `{id, name, city, type}` references and `shot_tags` maps `wide`, `detail`, `process`, `performance`, `ambient` to display names. The UI uses these values as suggestions; text fields also accept custom values.

## `GET /api/music/library`

Lists the tracks a user may pick from: only catalog entries with `approved: true` whose file exists on disk. Returns `{tracks, moods, styles, total}`; each track exposes `id`, `file`, `name`, `moods`, `styles`, `usage_scope` and `moods_source`.

`moods_source` is `auto-estimated-tempo-quartile` for tracks whose mood was derived from tempo, so the UI labels mood as an estimate. Every bundled track lists all five narrative styles, meaning style does not currently narrow the choice.

## `GET /music/{file}`

Streams one library track for in-app preview (`audio/mpeg`). The filename must appear in the approved catalog; anything else, including path traversal attempts, returns `404`. Served from `MUSIC_DIR`, which may live outside the repo.

## `POST /api/previews`

Creates a draft and generates only the script/storyboard.

```json
{
  "city": "杭州",
  "landmark": "西湖",
  "theme": "春日城市漫游",
  "culture": "宋韵文化",
  "festival": "春季文旅推广",
  "audience": "年轻游客",
  "duration": 30,
  "shot_count": 6,
  "style": "诗意纪实",
  "voice": "女声",
  "music_mood": "无音乐",
  "include_ai_label": true,
  "include_subtitles": true,
  "custom_brief": "",
  "subject_lock": "同一座断桥，石栏缺口与青灰石材保持一致",
  "subject_reference_path": "",
  "visual_usage": "preview",
  "asset_source": "configured",
  "output_resolution": "720x1280",
  "fps": 25,
  "voice_rate": 1.0,
  "voice_volume": 1.0,
  "music_volume": 0.18
}
```

The response has `status: "draft"` and contains `title`, `summary`, `cta`, `narration` and `shots`. No `final.mp4` is created by this endpoint.

`subject_lock` is a generation condition, not a style hint. The same canonical subject ID and description are embedded into every shot prompt. `subject_reference_path` is optional; when set to a readable image path, the image adapter sends it as a reference-image condition and records its SHA-256 for objective verification.
If the model returns invalid JSON or a script that fails validation, the server retries once with the exact error and asks for a corrected full JSON response. Validation checks shot count, required fields, positive shot durations, the transition whitelist, and that each shot's `subtitle` matches its `narration` after whitespace/punctuation normalization. A second failure is reported as a task error; it is not silently replaced by offline output.

### explore 模式（候选池 → 选择 → 详述）

请求体加 `"creation_mode": "explore"` 时，本端点不返回分镜，而是返回一批大方向候选。候选总数 = 镜头数 × 2.5（下限 `max(5, 镜头数+2)`，上限 30）。所以 4 镜时是 10 个，6 镜时是 15 个：

```json
{
  "creation_mode": "explore",
  "city": "杭州",
  "theme": "西湖春游",
  "duration": 30,
  "style": "诗意纪实"
}
```

响应 `status: "candidates_ready"`，含：

- `candidates_arc`：叙事骨架（opening / development / climax / closing）
- `shot_candidates[]`：`id`、`role`（opening/subject/detail/person/closing）、`title`、`hook`、`imagery[]`（2–4 个可拍摄锚点）、`place`、`time_of_day`、`shot_size`、`motion`、`why`、`duration_hint`

候选生成有三条硬校验，不过会带问题清单重写（最多 2 轮）：结构配额（10 个时 2/4/2/1/1，按总数等比换算）、方向互斥（主体+景别+时段不得重复）、锚点可拍摄（不含“美景/氛围/震撼”这类词）与地点在所选城市。

## `PATCH /api/tasks/{task_id}/selection`

提交候选选择与顺序（explore 模式）：

```json
{"selection": [{"candidate_id": "c3", "order": 1}, {"candidate_id": "c1", "order": 2}]}
```

- 硬错误返回 400：未知候选、重复选择、数量不在 2–min(12, 候选总数)。
- 缺开场/收束/细节只返回 `warnings`，不阻断（用户自由选择优先）。
- 成功时任务状态变为 `selected`。

## `POST /api/tasks/{task_id}/detail`

为已选镜头生成结构化详述（explore 模式），返回：

```json
{
  "shot_count": 4,
  "gate": {"ok": true, "problems": [], "composed_lengths": {"shot_1": 298}},
  "composed": {"shot_1": "…最终发给生成模型的完整 prompt…"}
}
```

每条 `Shot` 会写入 `prompt_spec`（主体/环境光线/构图/色彩/动态）、`intent_anchors`（候选锚点 + 本镜补充）、`must_avoid`、`composed_prompt`。校验门检查：字段完整、锚点继承（候选 imagery 必须全部出现在 must_include）、五要素、正文 110–180 字、组合后 220–340 字、时段↔光线自洽、地点在城市内、AI 腔词表、字幕=旁白、旁白总字数预算。不合格只把出问题的镜头打回重写（最多 2 轮），仍不合格时 `gate.ok=false` 并在事件里列出问题，状态仍为 `draft` 供人工修正。

## `GET /api/tasks/{task_id}`

Returns the complete task, including:

- `status`, `stage` and `progress`;
- editable script and shots;
- asset source, license and local path metadata;
- audio provider, model and URLs;
- render URLs and `has_audio` / `has_burned_subtitles`;
- provider trace and failure events.
- `visual_qa` metrics, including video-shot count, decoded-image quality, cross-shot drift and generation-contract checks.
- `metrics.cost`: provider-reported amounts with `amount_status` (`reported`, `incomplete`, `not_reported`), reported subtotal, and no implied currency. Missing data is unknown, not zero.
- `metrics.billing`: explicitly recorded billing entries grouped by currency; no mixed-currency grand total.
- `metrics.execution`: measured pipeline run durations, where available.
- `metrics.publication_observations`: manually entered platform-reported metrics with post URL and reporting window.

The same `metrics` object is included by `GET /api/tasks?limit=...` and draft PATCH. Legacy `cost` remains as an alias of `metrics.cost`. Cost summaries report only calls that explicitly mark the provider amount as reported. Existing image/video adapters currently default this flag to false because their `cost_per_call` values default to zero and that zero is a placeholder, not a quote. An explicitly reported zero must set `cost_reported: true`.

## `GET /api/tasks/{task_id}/delivery`

Downloads a completed publication-mode MP4 after review of the current video and assets. A preview remains available for reviewers. This endpoint returns 409 until the video passes the tail check and each shot is marked `match` with a reviewer and `overlays_checked: true`. It rechecks the source assets and reviewed video hash before download.

## `GET /api/tasks/{task_id}/export?format=md|txt|json`

Exports the editable script and storyboard without calling any provider. `format` defaults to `md`; `txt` and `json` are also supported. The download includes title, summary, CTA, full narration, per-shot duration/visual/narration/subtitle/transition, input metadata, and provider/model/fallback. The export reflects the last saved task; save draft edits before exporting. Unknown formats return `400 INVALID_REQUEST`; a missing task returns `404 TASK_NOT_FOUND`.

## `POST /api/tasks/{task_id}/billing`

Record a manually reviewed billing amount. This does not alter provider-reported cost and does not claim the provider supplied a bill. `amount` must be finite and non-negative; `currency` is an uppercase 3-letter code; `source` and `captured_at` are required.

```json
{"amount": 12.34, "currency": "CNY", "source": "Provider invoice INV-123", "captured_at": "2026-11-21", "note": "November test batch"}
```

Response groups recorded amounts by currency. Do not sum unlike currencies or treat a provider estimate as an invoice.

## `POST /api/tasks/{task_id}/publication-observations`

Record a manually observed public-post metric snapshot. `platform` is one of `douyin`, `xiaohongshu`, `bilibili`, `youtube`, `weibo`, `wechat-channels`, `other`. Same post URL/platform/reporting window updates the current snapshot and appends the previous snapshot to a bounded revision history. Values omitted from `metrics` are unreported, not zero. Allowed keys: `views`, `reach`, `impressions`, `likes`, `comments`, `shares`, `saves`, `clicks`, `watch_time_seconds`, `followers_gained`.

```json
{"platform":"youtube","post_url":"https://youtube.com/watch?v=abc","published_at":"2026-11-20","observed_at":"2026-11-21","window_days":1,"metrics":{"views":0,"likes":3},"source_note":"Creator analytics screenshot"}
```

These are descriptive observations, not causal attribution or ROI. Keep platform and time window visible; do not aggregate unlike platform metrics.

## `PATCH /api/tasks/{task_id}`

Updates draft-level fields and optional shot patches in one atomic save. The task must have status `draft`, `edited` or `failed`:

```json
{
  "title": "新的标题",
  "summary": "新的摘要",
  "cta": "新的行动号召",
  "narration": "完整旁白",
  "input": {
    "asset_source": "upload",
    "output_resolution": "1080x1920",
    "include_subtitles": true
  },
  "shots": [
    {"id": "shot_1", "duration_sec": 4.25},
    {"id": "shot_2", "duration_sec": 3.25}
  ]
}
```

`shots` is an optional array of partial shot patches with unique string IDs; omitted shots are retained. All task and shot changes are validated before one save, so an invalid field or binding leaves the stored task unchanged. If the task target duration or any shot duration changes, the resulting shot total must match `input.duration` within 0.01 seconds. Changed shot durations must be between 1 and 20 seconds. Existing positive finite durations measured from audio can be saved unchanged, including values below one second or a measured total different from the requested container duration.

The task returns to draft status until generation is confirmed. The workbench uses this endpoint to save its script and all shot edits together. To change only the target duration and recalculate the nominal timings, send `redistribute_shots: true`.

When the task already has shots, `narration` is a derived aggregate: the server ignores a top-level `narration` in the request and rebuilds it from `shots[].narration`. `shots[].subtitle` always follows `shots[].narration`; an independently supplied subtitle is overwritten. Edit narration per shot, not through the aggregate.

## `PATCH /api/tasks/{task_id}/shots/{shot_id}`

Updates `title`, `visual_prompt`, `narration`, `subtitle`, `transition`, `duration_sec`, `entity_id`, `shot_tag` and `library_asset_id`. Entities must belong to the task city; a bound asset must match the selected entity and shot tag. `library_asset_id: null` clears a library binding and its reusable file. Empty entity/tag values request automatic planning. `subtitle` is derived: changing `narration` rewrites the shot subtitle, and the task-level narration aggregate is recalculated.

When this request changes a duration, the resulting total must match the task duration within 0.01 seconds and the changed value must be between 1 and 20 seconds. Unchanged measured durations remain editable with other fields. Use the batch `shots` array on the task endpoint to balance changes across several shots in one save.

## `POST /api/tasks/{task_id}/generate`

Starts actual generation from the saved draft:

```text
audio → assets → rendering → review
```

This endpoint must not be called until script, storyboard, assets and audio choices have been reviewed.

## `POST /api/assets`

Uploads and binds an image or video to a shot.

```json
{
  "task_id": "draft_xxx",
  "shot_id": "shot_1",
  "name": "west-lake.jpg",
  "data_base64": "data:image/jpeg;base64,...",
  "license": "团队自有拍摄，比赛展示授权",
  "author": "团队成员",
  "usage_scope": "比赛展示和内部审核"
}
```

## `POST /api/uploads`

Uploads task-level audio. `kind` is `voice` or `music`.

`voice` 必须带 `shot_id`（且必须属于该任务），`music` 必须有合法的 `mood`（取自 `ALLOWED_MUSIC_MOODS` 去掉「无音乐」，缺省回落到任务的 `music_mood`）。

```json
{
  "task_id": "draft_xxx",
  "kind": "voice",
  "shot_id": "shot_1",
  "name": "narration.wav",
  "data_base64": "data:audio/wav;base64,..."
}
```

配乐上传另需授权字段（`author` / `usage_scope` / `license` 等），见 `uploads.py` 的 `upload_music_rights`。

## Static media

Generated files are served below:

```text
/media/{task_id}/final.mp4
/media/{task_id}/subtitles.srt
/media/{task_id}/cover.jpg
/media/{task_id}/voice.wav
/media/{task_id}/music.wav
```

## `GET /api/library/assets`

Lists reusable local library media. Filters: `type=image|video|audio`, `q`, `city`, `entity_id`, `shot_tag`, `review_status=pending|approved|rejected`, and `usage=preview|publication` (default `preview`). City names accept a trailing `市`.

`publication` checks both review states, allowed usages, non-empty source/author/license/evidence, expiration, file existence and SHA-256. A missing match returns an empty list. Ordinary previews can include pending assets; rejected bindings are refused by the asset provider. Entity searches stay within the selected entity/city and do not silently use the most recent unrelated file.

## `POST /api/library/assets`

Uploads an image or short video, deduplicated by SHA-256. Supported extensions: JPEG, PNG, WebP, BMP, MP4, MOV, M4V and WebM; maximum decoded size is 20 MiB. Uploaded files are candidates, not proof of media identity or license.

```json
{
  "name": "leifeng.jpg",
  "data_base64": "data:image/jpeg;base64,...",
  "city": "杭州",
  "entity_id": "hz-leifengta",
  "shot_tags": ["wide"],
  "source_url": "https://example.org/original-file-page",
  "source_title": "Original file title",
  "source_publisher": "Original publisher",
  "author": "Photographer",
  "license": "CC BY 4.0",
  "license_url": "https://creativecommons.org/licenses/by/4.0/",
  "license_evidence": "License receipt and verification reference",
  "usage_scope": "Attribution and permitted channels",
  "valid_until": null
}
```

Returns `201` and the asset record with `id`, `local_path`, `/library-media/...` URL and `sha256`. New uploads always start with `review_status=pending`, `license_status=pending`, `allowed_usages=["preview"]`; upload fields cannot self-approve. The city is inferred from a valid entity when omitted. A duplicate preserves existing reviewed metadata; conflicting entity/tags or changed stored content are rejected.

Optional `task_id` and `shot_id` must appear together. The task must be editable, and its city/entity/tag must match before any file or library record is written. Valid binding updates the task's shot and asset record. Without these fields, the upload only registers a library candidate.

## `PATCH /api/library/assets/{id}`

Updates entity/place metadata and source/license/review fields. File paths, hashes, IDs and URLs of stored media are immutable. To approve publication:

```json
{
  "review_status": "approved",
  "license_status": "approved",
  "allowed_usages": ["preview", "publication"]
}
```

The server requires a non-empty `source_url`, author, license and license URL or evidence, plus a valid entity/tag, unexpired evidence and an unchanged file, then records `checked_at`. A source title alone is insufficient. Changing entity/place, source, author, license, usage scope or expiration evidence resets both review states to `pending`, limits use to `preview` and clears `checked_at`, unless the same request explicitly sets `review_status=approved` and passes every approval check. The workbench saves evidence and approves it separately. `review_status=rejected` revokes publication eligibility. Invalid values return `400 INVALID_REQUEST`; a missing asset returns `404 NOT_FOUND`.

## Visual use and provenance

`TaskInput.visual_usage` is `preview` by default. `publication` forces the reviewed entity library for every shot, regardless of the configured fallback source. No pending, expired, unrelated or silently substituted media can enter that path; the server rechecks the current city, binding, review and file immediately before rendering, including `retry` from `rendering`.

Task assets and manifest `shots` retain entity, shot tag, library asset ID and `provenance` (source, author, license, allowed usages, dates and SHA-256). Bound previews also recheck the current rejection state, entity/city/tag and file fingerprint before rendering retries. Pexels supports video-first search (default `video-first`, also `video-only` / `photo-only`): it records the actual query and original page as an `external-candidate`; AI providers retain `ai-generated`, provider events and remote task receipts. Neither is publication-cleared automatically. The legacy `/api/assets` remains compatible for preview uploads, while the workbench uses `/api/library/assets`.

## 核验与底账接口

| 方法与路径 | 内容 |
| --- | --- |
| GET /api/knowledge | 浙江文旅知识库的城市、实体、事实与来源覆盖统计 |
| GET /api/tasks/{id}/ledger | 下载任务底账 JSON |
| GET /api/tasks/{id}/visual-review | 获取成片逐镜抽帧证据、核验结论、核验汇总和实际画幅 |
| POST /api/tasks/{id}/visual-review | 本机同源写入核验。字段为 shot_id、video_sha256、status、note、reviewer。status 可选 match、partial、mismatch、unverifiable |
| GET /api/tasks/{id}/cost | 读取原成本摘要及 billing 审计明细 |
| POST /api/tasks/{id}/cost | 本机同源录入账单。字段为 entry_id、currency、amount、reference。amount 建议传十进制字符串，reference 填账单号或凭证链接 |

## 任务生命周期

### `POST /api/tasks`

直接新建任务并立即开始后台生成（跳过 draft 预览）。请求体是完整的 `TaskInput`（字段同 `POST /api/previews`）。返回 `202` 和任务对象。

与 `/api/previews` 的区别：previews 只出脚本/分镜供编辑，此端点直接进流水线。

### `POST /api/tasks/{task_id}/retry`

从指定阶段重跑。请求体 `{"from_stage": "scripting"}`，缺省为 `scripting`。返回 `202`。

阶段取值见 `docs/architecture.md` 的生成流水线一节。**`from_stage` 之前的阶段跳过，其后的阶段（含已完成的）全部重跑**——这是刻意的，下游产物依赖上游输入，只重跑「失败的那个」会留下不一致的产物。从 `rendering` 重试时会重新校验素材库状态与文件指纹。

### `DELETE /api/tasks/{task_id}`

移入回收站（软删除）。返回 `200` 和 `{id, trashed_at}`。

- 任务正在生成时返回 `409 TASK_BUSY`
- 任务不存在返回 `404 TASK_NOT_FOUND`

### `GET /api/trash` / `POST /api/trash/{task_id}`

列出回收站任务、从回收站恢复。恢复返回 `200 {id}`。

### `GET /api/tasks?limit=50`

任务列表，`limit` 默认 50。返回 `{items, total}`，每条带 `metrics`（成本/账单/执行耗时/传播观测）。

## 配置与曲库

这三个端点**仅限本机同源页面**访问：请求必须来自 loopback，`Host` 必须是本机地址，且带 `Origin` 时须与 `Host` 一致，否则 `403`。写操作还要求 `Content-Type: application/json`，否则 `415`。任务运行中修改配置返回 `409`。

### `GET /api/provider-settings`

返回 `{groups, local_speech}`。密码类字段**只返回 `configured` 布尔**（表示已配置），不返回明文也不返回掩码串。

### `POST /api/provider-settings`

保存配置。请求体为分组配置对象，**body 上限 64 KiB**（`main.py:577`）；单个字段上限 4096 字符（catalog 类 12000，见 `provider_settings.py:151`）。失败返回 `400` 和裸 `error` 字段。

### `POST /api/provider-settings/current`

写入当前生效配置并返回**含密钥**的完整 settings。用于本机配置页读取后回写。此端点 body 上限 1024 字节（`main.py:301`）。

### `GET /api/music-library` / `POST /api/music-library`

读取曲库列表 / 导入新曲目。GET 返回 `list_music_library()` 的结果（仅已授权且文件存在的曲目）；POST 返回 `201`。

### `POST /v1/audio/speech`

OpenAI 兼容的本地 TTS 代理，仅在启用本地语音服务（`uses_local_speech`）时挂载。

- 必须来自 `127.0.0.1` 或 `::1`，且带 `Authorization: Bearer <tts_api_key>`，否则 `401`
- 请求体：`input`、`voice`、`model`、`response_format`（`wav`）、`speed`
- 返回音频字节流

## 语音工作台

### `POST /api/tasks/{task_id}/voice-plan`

只规划不合成。请求体 `{input, shots, shot_id}`。返回逐镜分句与停顿规划。

### `POST /api/tasks/{task_id}/voice-preview`

规划并合成。请求体同上。返回 `{audio_url, duration, traces, warnings}`。

## 主体参考图

### `POST /api/tasks/{task_id}/subject-reference`

上传主体参考图。请求体 `{"data_base64": "..."}`。任务须为 `draft` / `edited` / `failed`。返回 `201 {reference}`。

参考图会以 SHA-256 记录，并在逐镜生成时作为条件图传给图像适配器。

## 选择与详述（POST 别名）

`POST /api/tasks/{task_id}/selection` 与 `PATCH` 同义，见上文 explore 流程。

## 其它查询端点

| 方法与路径 | 内容 |
| --- | --- |
| `GET /api/health` | `ok` / `service` / `provider` / `model` / `asset_provider` / `tts_provider` / `contract_version` / `timing` / `synthetic_audio_fallback` / `pipeline` |
| `GET /api/config` | 系统配置（`orchestrator.system_config()`），不含密钥 |
| `GET /api/assets?task_id=` | 某任务的素材列表 `{items, total}` |
| `GET /api/catalog` | 城市/风格/音色等选项，另含 `entities` 与 `shot_tags` |

## 静态资源与安全边界

| 路由 | 根目录 | 防护 |
| --- | --- | --- |
| `/media/{path}` | `settings.media_dir` | `resolve()` + `is_relative_to(media_dir)` + `is_file()` |
| `/library-media/{path}` | `settings.library_dir` | 同上，根为素材库目录 |
| `/music/{file}` | `settings.music_dir` | 只取 basename；文件名必须命中 catalog 中 `approved: true` 的条目；再校验 `resolve()` 落在 `music_dir` 内 |
| `/app.js` `/voice-studio.js` `/wizard.js` `/styles.css` `/lake-hero.webp` `/` `/index.html` | `frontend/` | 白名单文件名；包含性校验的根是 `PROJECT_ROOT` |

所有路径先 `unquote` 再 `resolve()`，`%2e%2e` / `%2f` 解码后仍被 `is_relative_to` 拦截。三者均只服务单文件，无目录列表。`/music` 允许 `MUSIC_DIR` 位于仓库外，因此不套 `PROJECT_ROOT` 限制，改用曲库白名单兜底。

## 错误响应

统一形状：`{"error": "<CODE>", "message": "<detail>"}`。部分端点只返回 `error`。

| 状态 | error 码 | 触发场景 |
| --- | --- | --- |
| 400 | `INVALID_REQUEST` | 参数校验失败、JSON 解析失败、body 超限、billing/cost 校验失败 |
| 401 | `Local speech requires ...` | `/v1/audio/speech` 非本机或 token 不符 |
| 403 | `此功能仅供本机同源页面访问` | 同源校验失败 |
| 404 | `TASK_NOT_FOUND` / `NOT_FOUND` | 任务或资源不存在 |
| 405 | `仅支持本机同源访问` | `OPTIONS` 命中敏感路由 |
| 409 | `TASK_BUSY` | 删除时任务正在生成（`main.py:508`） |
| 409 | （裸 error）`有任务正在运行，请完成后再保存配置。` | 配置保存时任务运行中（`main.py:584`） |
| 415 | `请通过配置页面提交 JSON` | 写配置时 Content-Type 非 JSON |
| 500 | `INTERNAL_ERROR` | 未捕获异常，POST 版附 `trace` |
| 500 | （裸 error）`配置未保存…` | 配置保存失败是例外，不套 `INTERNAL_ERROR`（`main.py:606`） |
| 501 | `NOT_IMPLEMENTED` | 任意 `PUT` |

静态资源错误统一返回 `text/plain` 的 `404 Not Found`，不套 JSON。

`OPTIONS` 返回 `204` 与 CORS 头；敏感路由返回 `405`。

## 按审核意见修订视频

所有写入接口沿用本机同源校验。修订使用当前版本的镜头 ID、成片摘要及审核意见，原版的版本 ID 为 `original`。

| 方法与路径 | 行为 |
| --- | --- |
| GET /api/tasks/{id}/video-revisions | 读取当前版本、历史、进度和缺失资料 |
| POST /api/tasks/{id}/video-revisions/prepare-review | 为资料齐全且缺少核验报告的当前成片抽帧 |
| POST /api/tasks/{id}/video-revisions/plan | 提交 `base_version`、`video_sha256` 和 `shot_ids`，按已保存的审核意见返回逐镜建议 |
| POST /api/tasks/{id}/video-revisions | 提交上述版本标识、唯一 `request_id` 和已确认的 `edits`，返回修订 ID 和处理状态 |
| POST /api/tasks/{id}/video-revisions/{revision_id}/retry | 继续失败的修订 |
| POST /api/tasks/{id}/video-revisions/{revision_id}/adopt | 将基于当前版的已完成修订设为当前版 |
| GET /api/tasks/{id}/video-revisions/{version_id}/visual-review | 查看指定历史版的独立核验报告 |

每条 `edits` 包含 `shot_id`、原审核记录的 `reviewed_at` 和 `action`。可选 `effects` 支持 `zoom`、`crop_x`、`crop_y`、`brightness` 和 `tone`。替换素材（`replace`）时传 `asset_id`，生成镜头（`regenerate`）时传 `provider` 和 `instruction`，视频取段传 `clip_start`。版本变化、审核意见更新或其他修订进行中返回 `409`。历史核验、修订说明和服务调用记录随任务底账留存。
