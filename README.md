# 浙江文旅 AIGC 短视频系统

「浙里成片」是面向浙江文旅宣传的单机 Web 工作台。输入城市、地标、文化主题、活动和受众后，可直接生成脚本，也可先选镜头方向，再逐镜详述。确认草稿后，系统会生成或选择画面、配音和配乐，通过 FFmpeg 输出视频、字幕及核验底账。

## 当前能力

| 环节 | 已实现 |
| --- | --- |
| 文案与分镜 | 城市、景区、文化主题和节庆输入。直接生成或先选镜头再详述。支持编辑逐镜旁白、字幕、构图、锚点和回避项，独立导出宣传文案。 |
| 画面与配音 | AI 静帧、图生图参考、图生视频、文生视频、在线视频／图片和本地素材。逐镜配音、试听、上传配音和实测时码。 |
| 配乐与成片 | 自动选配授权音乐、指定曲目、配乐压低和混音。FFmpeg 输出 H.264 MP4、字幕、封面和逐镜清单，支持转场、焦点运镜、调色及 AIGC 标识。 |
| 核验与版本 | 逐镜抽帧和人工意见。原片局部修订、双播放器按镜对照、手动采用、历史版本回看。正式下载前检查核验结论和当前授权。 |
| 作品档案 | SQLite 持久化、回收站、阶段重试接口、模型和素材来源追踪，以及费用对账和平台观测登记。 |

## 安装与启动

1. 在 Windows 安装 Python 3.11 或 3.12，勾选加入 PATH。在项目目录运行 `python -m pip install -r requirements.txt`。
2. 首次配置且当前没有 `.env` 时，将 `.env.example` 复制为 `.env`。填写联网服务参数，或把 `DEFAULT_PROVIDER` 和 `ASSET_PROVIDER` 都设为 `offline` 以使用离线脚本和测试画面。离线配音选 Windows 系统语音或上传音频，配乐选「无音乐」。
3. 双击 `START.cmd`。启动流程检查本机及项目随附的 FFmpeg 和 FFprobe，并按需准备轻量 Edge TTS 环境。也可通过 `FIRST_SETUP.cmd` 单独执行首次安装。装好依赖后，可用 `python -u .\backend\main.py` 直接启动。
4. 浏览器打开终端显示的地址。默认地址是 `http://127.0.0.1:8790`，端口可由 `APP_PORT` 调整。更新项目文件后重启后端并刷新浏览器。 [配置模板](.env.example)

`.env` 存放本机配置和服务凭据，保留在本机。换电脑后重新安装 Python 和音频虚拟环境。迁移任务时，需一起保留 `runtime/db/`、`runtime/media/`、`runtime/entity-assets/`、`runtime/music/` 和对应配置，以便数据库仍能找到素材和成片。

## 制作一条短视频

1. 在工作台设定城市、地标、主题、节庆活动、风格与受众。支持 6–180 秒、2–12 镜，规划时每镜至少 3 秒。成片可选 720×1280、1080×1920、1920×1080 或 1080×1080，以及不同帧率。
2. 生成脚本预览。探索式创作会提供开场、主体、细节、人物和收束等候选，例如计划 4 镜时生成 10 个候选。选择并排序后，系统补齐画面主体、光线、构图、色彩、动作、锚点与回避项。保存后会重算组合提示词，回避项随生成请求发送。
3. 编辑并保存标题、摘要、行动号召和逐镜旁白、字幕、提示词、时长、转场。可查阅旁白事实来源，也可指定静图焦点坐标。保存新目标时长后可重新分配分镜时长。
4. 选择画面来源与用途，试听配音，设置配乐。确认生成后依次处理音频、画面和渲染。旁白实测超时仍无法适配时，任务保留为可编辑草稿，并提示受影响镜头与超出秒数。
5. 在作品档案中预览成片，下载字幕、宣传文案（Markdown、TXT 或 JSON）及任务底账。逐镜查阅素材来源、授权、模型、核验状态和调用记录。
6. 成片有画面问题时，在「逐镜画面核验」保存意见，再点「根据意见修订」。修改方案可调整或跳过指定镜头，确认后开始处理。

### 审核后的局部修订

- 支持对指定镜头调整裁切、缩放、亮度、色调或素材起点，也可换用素材库画面。技术预览可在确认后调用配置好的服务，仅重生成选中的镜头。
- 修订沿用原片的混合音轨、字幕、镜头顺序和时间轴，更新选中的镜头及相邻转场。修订完成可并排播放，跳到改动镜头对比，确认后手动采用。原版、历史版和审核记录可回看。
- 局部修订需要逐镜片段、精确时间轴及烧录资料。旧作品缺少资料时，页面列出缺失项并保留原片播放。正式作品采用修订版后需要重新核验。 [修订 API](docs/api.md#按审核意见修订视频)

知识库覆盖浙江 11 市，收录 3418 个实体和 9933 条事实记录，每条都有来源链接与原文摘录；其中 9679 条按原文逐字核对，254 条为名录页按实体名核对（已在 `notes` 标注）。按可用度分级：A 级 177 个、B 级 2642 个、C 级 599 个（仅 1 条名录事实）。脚本与素材检索按城市和地标匹配，选材优先 A/B。发布前仍需复核旁白的具体主张、引用出处和时效，尤其是活动日期、等级和排名。 [知识库数据](data_zhejiang_kb/_meta.json) · [历史引文核验](docs/research/kb-quote-audit-2026-11-22.md)

## 配置文本与画面服务

| 用途 | 配置与验证 |
| --- | --- |
| 文案与分镜 | DeepSeek 使用 `DEFAULT_PROVIDER=deepseek` 和 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`。真实服务验收时查看 trace 中的 provider、模型和 `fallback_used`。 |
| AI 画面 | `ai-image` 为静帧，`ai-video` 为首帧图生视频，`ai-t2v` 为文生视频。分别配置 `IMAGE_*`、`VIDEO_*`。网关接受的分辨率可能不同，trace 会记录请求档位及实际档位。 |
| 在线图库 | 设置 `PEXELS_API_KEY` 或 `PIXABAY_API_KEY`。Pexels 支持 `video-first`、`video-only`、`photo-only`，候选会保留实际素材页和授权线索。 |
| 实体素材 | 工作台支持逐镜上传、入库、按城市／实体／镜头标签筛选及绑定。正式发布从已审实体库选择。 |
| 跨镜一致性 | 填写主体锁定描述，可上传主体组参考图；系统记录 SHA-256。库中参考图的 `reference-only` 用途仅限生成输入。 |

如需可选的视觉语义验收，可配置 `VISION_BASE_URL`、`VISION_API_KEY` 和 `VISION_MODEL`，并设置 `SEMANTIC_QA_ENABLED=true`。服务需支持 OpenAI 兼容的 `/chat/completions` 与 `image_url`。填写接口根地址，程序会拼接接口路径。地址和密钥留空时沿用对应的 `LLM_*`，视觉模型 ID 需要单独填写。

首次联通时可用 `SEMANTIC_QA_STRICT=false` 与 `SEMANTIC_REGEN_ATTEMPTS=0` 先看报告。AI 镜头按帧检查图文匹配、主体一致性和意图锚点，查看任务详情或 `visual_qa.json` 的 `semantic` 字段。独立检查画面技术指标可运行 `python scripts/verify_visual_acceptance.py --task-id task_xxx --data-dir runtime`，静图样片可加 `--min-video-shots 0`。 [视觉与文本 API](docs/api.md)

## 配音、字幕与配乐

- **语音来源**可选 TokenDance 网关上的自然语音：MiniMax Speech-2.8 HD/Turbo、豆包 Seed TTS 2.0、Qwen-Audio TTS、小米 MiMo TTS，以及 Edge TTS、Windows 系统语音、OpenAI 兼容声库、上传或无配音。网关引擎复用 `IMAGE_API_KEY` / `VIDEO_API_KEY`；可灵 TTS 需要先在 `KLING_TTS_VOICES` 填官方试听表里的 `voice_id`。Edge 需要联网。逐镜上传可覆盖指定镜头；全片采用上传模式时，为每镜绑定录音。
- **试听与调整**在脚本审核页的声音面板完成。可调全局及逐镜语速、音高、语气和停顿，试听单镜或整轨并下载 WAV。试听用当前编辑快照，点击保存后才进入草稿。音频记录可查实际引擎和音色；历史天依任务在重新生成前需要重选音色。
- **自有声库**通过 `TTS_BASE_URL`、`TTS_API_KEY`、`TTS_MODEL`、`TTS_VOICE_CATALOG` 配置。目录示例为 `{"guide-zh":"中文导览"}`，键使用服务商的真实音色 ID。本机 Windows 兼容接口需要 `LOCAL_TTS_ENABLED=true`，将地址设为本机服务加 `/v1`，设置本机接口的 `TTS_API_KEY`，模型设为 `windows-sapi`，目录键使用本机 SAPI 音色全名。
- **运行时与字幕**通过 `scripts/setup-edge-tts.ps1` 安装轻量运行时，或使用 `scripts/setup-audio-runtime.ps1` 和 Python 3.11 准备 WhisperX 等依赖。字幕以实测时间戳为基础，依次尝试 WhisperX、Whisper，并在正文或词界对不上时保留句级结果。
- **混音**分别设置人声和音乐音量，可选配乐压低、循环、淡入淡出。成片采用 48 kHz 立体声，并在真实峰值约束下以 −16 LUFS 为混音目标。峰值限制可能使成片响度低于目标。混音测量和增益写入 `manifest.json`。
- **授权选曲**使用 `MUSIC_DIR` 和 `MUSIC_CATALOG_PATH`，也可由系统页导入或在任务中上传。目录记录需包含实存文件、`approved`、作者、许可、使用范围及情绪／风格；正式发布还检查适用的许可凭证。匹配不上时可指定已授权曲目或选「无音乐」。合成测试音只用于技术预览。

## 正式发布和作品档案

1. 上传图片或视频，核对原始来源、作者、许可、适用范围和有效期，再审核通过。新上传素材默认待审。变更授权信息会触发复核，文件内容变动会被 SHA-256 检查识别。
2. 给每镜绑定对应城市、实体及镜头类型的已审素材，选择「正式发布」。启用 AIGC 标识并安装中文字体，需要配乐时准备正式使用的凭证。
3. 生成后逐镜看片，确认与分镜贴合，检查 AIGC 标识和应显示的字幕，并填写核验人和具体观察。片尾黑画面检查通过、成片及素材仍有效时，可下载正式 MP4。随后将署名与许可信息随作品保留。
4. 作品档案提供调用和阶段耗时、费用台账、人工登记账单和公开帖文观测。供应商缺少金额时显示未知或待对账，实付金额按币种汇总。观测记录按平台和统计窗口保留。 [素材审核与正式导出](docs/api.md) · [评测协议](docs/research/evaluation-protocol.md)

## 可选的 MoneyPrinterTurbo 上游

将上游放在项目同级目录，按上游 README 安装依赖（例如在上游目录执行 `uv sync --frozen`）并配置其 `config.toml`。本项目通过子进程调用上游的脚本与关键词功能，视频仍由本项目渲染。未明确指定解释器时会尝试上游虚拟环境；服务失败时的回退受 `ALLOW_PROVIDER_FALLBACK` 控制。

```dotenv
DEFAULT_PROVIDER=moneyprinterturbo
MPT_ROOT=..\MoneyPrinterTurbo
MPT_PYTHON=
MPT_TIMEOUT_SECONDS=180
```

## 验收与排障

```powershell
python -B -m unittest discover -s tests
node --check frontend/app.js
node --check frontend/wizard.js
node --check frontend/video-revisions.js
python -B scripts/accept_offline_30s.py
python -B scripts/eval_release_baseline.py
```

- **30 秒技术成片**已用六镜和 Windows 系统语音实测。容器、画面轨和音轨均为 30.000 秒，画面为 720×1280、25 fps、H.264，音轨为 AAC 48 kHz 立体声。脚本还核查末句旁白、字幕和标识，结果默认写入 `runtime-accept/`。
- **局部修订回归**覆盖连续两轮修订、原版完整性、字幕、音轨及时间戳、转场、采用后复审和授权撤销。付费单镜重生成使用模拟供应商验收。 [视频修订测试](tests/test_video_revisions.py)
- **文案和画面历史实测**历史记录中 10 条云端脚本全部通过结构检查，图生视频有真实成片。`eval_release_baseline.py` 对杭州、绍兴、宁波的直接模式、分步模式与知识注入开关运行 12 条离线对照，复审时全部通过脚本结构检查。 [云端脚本验收](docs/research/script-generation-cloud-acceptance.md) · [画面链路验收](docs/research/media-generation-acceptance.md)

原始样片在 `runtime/media/accept_30s/`。隔离冒烟可运行 `scripts/smoke-test.ps1`。检查实际成片规格时，把下列示例路径换成任务文件。

```powershell
ffprobe -v error -show_entries format=duration:stream=codec_name,codec_type,width,height,r_frame_rate,sample_rate,channels -of json "runtime/media/任务ID/final.mp4"
```

生成失败先查看任务报错、阶段和 trace。服务重启会把中断任务标记为可重试。页面可使用当前草稿重试，接口可指定失败阶段。重渲会复验素材与已存配音条件。 [API 与场景验收](docs/api.md) · [实体素材试点](docs/research/entity-assets-pilot.md)

## 当前交付边界

- 发布质量仍需逐镜人工确认。技术规格通过后，还需整片检查地点贴合度、转场、字幕与标识可见性及尾部静音。30 秒规格验收只覆盖技术出片，正式发布需使用已授权素材并核验实际成片。
- 正式模式的素材覆盖取决于本机已审文件和许可凭证。配乐目前采用已授权曲目的自动匹配和混音。完整出片的批量成功率、人工生产耗时、实际账单和传播数据按评测协议积累。 [评测协议](docs/research/evaluation-protocol.md)

## 维护和存储

| 路径 | 用途 |
| --- | --- |
| `backend/app/` | Python HTTP 服务、SQLite、任务调度、模型适配和 FFmpeg 渲染 |
| `frontend/` | 创作工作台、审核和作品档案 |
| `data_zhejiang_kb/` | 城市知识库、事实和素材检索线索 |
| `scripts/`、`tests/` | 启动安装、迁移、验收和回归测试 |
| `runtime/db/`、`runtime/media/` | 任务、成片、字幕、配音和任务清单 |
| `runtime/music/`、`runtime/entity-assets/`、`runtime/_xhs_images/` | 曲库、实体素材和生成参考图 |
| `docs/`、`team/` | API 说明、研究证据、分工和接口契约 |

修改数据字段时同时维护前端与 API 说明，变更 provider 时保留 trace，调整 FFmpeg 时重跑成片验收。`.env`、本机数据库、日志、缓存和个人作品遵循本地数据目录隔离。 [跨产线接口契约](team/CONTRACT.md)
