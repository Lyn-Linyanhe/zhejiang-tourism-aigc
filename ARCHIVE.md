# 项目封档说明

封档日期：2026-12-20
版本标记：`v1.0-competition`
最终提交：见 `git log -1`（tag `v1.0-competition` 指向的提交）

## 一、项目定位

「浙里成片」——面向浙江文旅宣传的单机 Web 工作台。输入城市、地标、文化主题、活动与受众后，生成脚本、画面、配音、配乐，经 FFmpeg 输出带字幕与 AIGC 标识的短视频，并保留逐镜素材来源与生成记录。

参赛信息：中国移动杯 · 第二届浙江省大学生人工智能竞赛（揭榜挂帅赛 1），杭州电子科技大学「赤石大王队」。

**获奖：二等奖（本研组）**，公示名单第 237 号。队长姚正颀，队员柳业宏、吴园园、于献雄、陈智潇、卢胤丞、王磊，指导教师刘鹏。获奖证明与名单截图见 `out/浙里成片_比赛材料_终版/获奖材料/`。

## 二、封档时状态

| 项 | 状态 |
|---|---|
| 分支 | `main` |
| 测试 | **432 passed, 1 skipped, 81 subtests passed** |
| 上游同步 | 与 `Tale-in-reality/zhejiang-tourism-aigc` 的 `main` 一致（PR #6 已合并） |
| 工作区 | 干净，无未跟踪文件 |
| 敏感文件 | 仓库内无 `.env`、`cookies.json`、密钥或证书 |

## 三、核心资产

| 资产 | 规模 | 位置 |
|---|---|---|
| 浙江文旅知识库 | 11 市 / **3418 实体 / 9933 事实记录**（A177 / B2642 / C599） | `data_zhejiang_kb/` |
| 曲库 | **85 首**：47 首仅限内部 + 38 首 CC0/CC BY 可商用 | `runtime/music/` |
| 实体图片库 | 533 张（含 166 张官网「授权待核」图） | `runtime/image_db/` |
| 图生图参考图 | 322 张 webp（`reference-only / unreviewed`） | `runtime/_xhs_images/` |
| 30 秒离线验收成片 | 34 个文件 | `runtime/media/accept_30s/` |
| 比赛材料终版 | PPT（含逐页讲稿备注）、讲稿 md、提词器 txt | `out/浙里成片_比赛材料_终版/` |
| 获奖材料 | 官方公示名单 PDF + 5 张名单截图 + 获奖记录 | `out/浙里成片_比赛材料_终版/获奖材料/` |

## 四、已知限制与授权边界

封档不等于可公开商用，以下边界必须保留：

1. **曲库原 47 首无授权凭证**，仅限内部评审与闭门演示；对外发布只能使用 38 首 CC0/CC BY 曲目，CC BY 需按格式署名。详见 `docs/music-license-audit.md`。
2. **参考图 322 张全部为 `reference-only / unreviewed`**，仅作图生图输入，原图不进成片、不进素材库。
3. **实体图库中 166 张为官网「授权待核」**（`license_review: required`），进成片前必须完成授权与地点确认。
4. **知识库事实仅作脚本依据**，发布前仍需复核具体主张、引用出处与时效（活动日期、等级、排名尤需注意）。
5. **AIGC 标识必须烧入画面**，符合《人工智能生成合成内容标识办法》。
6. 天依社区声库商用许可未确认，正式商用前需替换或取得授权。

## 五、快速启动

```bash
python -m pip install -r requirements.txt
cp .env.example .env      # 或把 DEFAULT_PROVIDER / ASSET_PROVIDER 设为 offline
START.cmd                 # 浏览器打开 http://127.0.0.1:8790
```

离线可用：`DEFAULT_PROVIDER=offline` + `ASSET_PROVIDER=offline`，配音用 Windows 系统语音，配乐选「无音乐」。

## 六、目录要点

| 路径 | 说明 |
|---|---|
| `backend/` | 纯标准库后端，端口由 `APP_PORT` 控制（默认 8790） |
| `frontend/` | 工作台前端（五步向导、配音工作台、逐镜修订） |
| `data_zhejiang_kb/` | 11 市知识库 JSON 与 `_meta.json` 统计 |
| `docs/` | 架构、API、数据模型、开发、运维、授权审计 |
| `runtime/` | 曲库、图片库、参考图、任务成片、SQLite 数据库 |
| `out/` | 比赛交付材料（**不进 Git**，需单独备份） |
| `team/` | 团队分工、契约、AI 日志 |

## 七、注意事项

- **`out/` 不在 Git 跟踪范围**（`.gitignore` 已排除）。封档后仅靠仓库无法恢复比赛材料，需单独备份该目录。
- **`.env` 含本机密钥**，压缩或转移项目时必须排除。
- `runtime/db/`、`runtime/media/`、`runtime/entity-assets/`、`runtime/music/` 需与数据库一起迁移，否则历史任务找不到素材。
- 依赖外部命令 `ffmpeg` / `ffprobe`（项目内 `tools/ffmpeg/` 已随附）。
- PPT 页面为整页设计图，改文字需重做对应整页版式。
