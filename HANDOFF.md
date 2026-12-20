# 封档交接清单

封档日期：2026-12-20
版本标签：`v1.0-competition`（指向提交 `30c79d0`）

> 本文件供日后接手或回顾使用。项目已封档，不再主动开发。

---

## 一、一句话说明

「浙里成片」是面向浙江文旅宣传的单机 Web 工作台，输入城市/地标/主题后自动生成脚本、画面、配音、配乐并输出带字幕与 AIGC 标识的短视频。参赛获**二等奖（本研组）**。

---

## 二、最终状态（全部已验证）

| 项 | 值 |
|---|---|
| 分支 | `main`（唯一本地分支） |
| HEAD | `30c79d0` |
| Tag | `v1.0-competition` → `30c79d0` |
| 测试 | **432 passed, 1 skipped, 81 subtests** |
| 工作区 | clean，0 未跟踪文件 |
| 本地 / fork main | `30c79d0` / `30c79d0`（一致） |
| 上游 main | `50a5e2b`（封档改动走 PR #7，待维护者合并） |
| 仓库体积 | 4.1G（runtime 1.9G / .git 1.3G / tools 463M / out 369M） |

---

## 三、远程与 PR

| 远程 | 地址 | 权限 |
|---|---|---|
| `origin` | `github.com/Lyn-Linyanhe/zhejiang-tourism-aigc` | 可推送（个人 fork） |
| `upstream` | `github.com/Tale-in-reality/zhejiang-tourism-aigc` | **只读**（403） |

- **PR #7**：https://github.com/Tale-in-reality/zhejiang-tourism-aigc/pull/7
  - 状态：OPEN，CI 通过，`MERGEABLE / CLEAN`
  - 内容：端口修复 + ARCHIVE.md + 需求分析曲库表述 + 获奖信息
  - 需上游维护者合并，你无权限
- 已合并历史：PR #6（26 提交 / 1095 文件）

---

## 四、核心资产

| 资产 | 规模 | 位置 | 是否入库 |
|---|---|---|---|
| 浙江文旅知识库 | 11 市 / 3418 实体 / 9933 事实（A177/B2642/C599） | `data_zhejiang_kb/` | ✅ |
| 曲库 | 85 首（47 内部 + 38 CC0/CC BY） | `runtime/music/` | ✅ |
| 实体图片库 | 533 张 | `runtime/image_db/` | ✅ |
| 图生图参考图 | 322 张 webp | `runtime/_xhs_images/` | ✅ |
| 30 秒验收成片 | 34 个文件 | `runtime/media/accept_30s/` | ✅ |
| 比赛材料终版 | PPT + 讲稿 + 提词器 + 获奖材料 | `out/浙里成片_比赛材料_终版/` | ❌ **不进 Git** |
| 交付压缩包 | 184M | `out/浙里成片_比赛材料_终版_20261220.zip` | ❌ **不进 Git** |
| 任务数据库 | app.sqlite3 548K / accept_check 28K | `runtime/db/` | ❌ 忽略 |

---

## 五、⚠️ 换机器或归档时必须带走

Git 仓库**不能**恢复以下内容，务必单独备份：

1. **`out/` 整个目录（369M）**——比赛材料与获奖证明，`.gitignore` 已排除；
2. **`.env`（本机密钥）**——不在 Git 内，需从旧机器拷贝；
3. **`runtime/db/`**——SQLite 任务记录，历史任务靠它关联素材；
4. **`runtime/media/`、`runtime/entity-assets/`**——历史成片与实体素材。

迁移后需同步的配置：`APP_PORT`（默认 8790）、各 provider 的 key/base_url。

---

## 六、启动方式

```bash
python -m pip install -r requirements.txt
cp .env.example .env        # 或设 DEFAULT_PROVIDER=offline / ASSET_PROVIDER=offline
START.cmd                   # 浏览器打开 http://127.0.0.1:8790
```

依赖：Python 3.11/3.12、FFmpeg（项目内 `tools/ffmpeg/` 已随附）。可选音频运行时 `.venv-audio`（约 8GB），不装则用系统语音。

---

## 七、授权边界（封档不等于可商用）

1. 曲库原 47 首**无授权凭证**，仅限内部评审；对外发布只能用 38 首 CC0/CC BY，CC BY 需署名。详见 `docs/music-license-audit.md`。
2. 参考图 322 张全部 `reference-only / unreviewed`，仅作图生图输入，不进成片。
3. 实体图库 166 张为官网「授权待核」，进成片前须完成授权与地点确认。
4. 知识库事实仅作脚本依据，发布前仍需复核主张、出处与时效。
5. AIGC 标识必须烧入画面。
6. 天依社区声库商用许可未确认。

---

## 八、封档前修复的遗留问题

| 问题 | 处理 |
|---|---|
| `run_full_ai.py` 等 3 个脚本硬编码网关端口 8787 | 已改为 `APP_BASE`，默认后端 8790 |
| `docs/需求分析.md` 曲库写 47 首 | 已更新为 85 首 |
| 本地残留 `fix/app-base-port` 分支 | 已合入 main 并删除 |
| 缺封档说明 | 新增 `ARCHIVE.md` |
| 获奖信息未归档 | 归档到 `out/.../获奖材料/` |

---

## 九、已知未完成项（如需继续）

- 上游 PR #7 待合并；
- fork 上仍保留 `feat/voice-workflow-kb-2026-12`、`docs/dev-docs-and-hz-huzhou-kb` 两个已合并的远端分支（按你的选择未删）；
- 55 个表演类非遗实体无图（Commons 系统性缺失，未用通用图凑数）；
- 曲库原 47 首需逐首授权或替换；
- 字级时间戳（whisperx）未接入主流程。
