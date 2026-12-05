# -*- coding: utf-8 -*-
"""Shared brief helpers for the city sub-agent wave (kept for provenance)."""

TEMPLATE = """你在给浙江文旅 AIGC 项目做两件事：把 {city} 的重点实体补成 A 级事实，并采集图片。只写两个输出文件，不改其他任何文件。

## 读什么
- 知识库：D:\\some-project\\zhejiang-tourism-aigc\\data_zhejiang_kb\\{file}.json
- 只处理其中 level_tier 为 5A / 4A / 国家级 / 世界遗产 的实体（最多 {cap} 个；优先 5A、4A、国家级非遗）

## 任务一：事实升级（写 D:\\some-project\\zhejiang-tourism-aigc\\runtime\\_kb_deep\\{file}.json）
数组，每条：
{{"id":"实体 id 原样抄","name":"实体名","facts":["句1","句2","句3","句4"],
 "fact_records":[{{"text":"同 facts 里的一句","source_url":"来源页 URL","source_title":"页面标题","source_publisher":"出版方","evidence_quote":"该页面上逐字出现的一段原文","fact_type":"history|geography|designation|culture|craft|person","retrieved_at":"2026-12-05","checked_at":"2026-12-05","license_status":"见下","reuse_status":"见下","notes":""}}],
 "cultural_significance":"一句话概括其文化意义（40 字内）",
 "keywords_en":["3-5 个英文检索词"],
 "imagery":["2-3 条画面意象，供分镜用"],
 "best_season":"最佳季节，没有就空字符串"}}

要求：
1. 每个实体 **4-6 条事实**，必须具体（年份、数字、专名、事件），不要"风景优美""历史悠久"这种。原有的名录层事实可以保留在 facts 里，但 fact_records 每条都要有自己的引文。
2. `evidence_quote` 必须逐字来自 `source_url` 页面（简繁照抄原字形，去空白后能子串匹配）。拿不到原文的句子直接不要写，宁少不编。
3. 许可：维基百科写 `license_status` = "维基百科文本为 CC BY-SA 4.0；仅摘短事实并署名来源，商业使用需评估相同方式共享义务"，`reuse_status` = "fact-only-cc-by-sa-attribution"；政府/官网/媒体写 "官网公开信息，仅摘短事实并保留链接，许可待核" + "fact-only-pending-license-review"。
4. 来源优先级：市文旅局/县市政府/景区官网 > 新华网/人民网/浙江在线 > 维基百科。
5. 网络：zh.wikipedia.org 必须走代理 http://127.0.0.1:7890；政府站直连（带浏览器 UA，很多站不带 UA 会 403）。已有 `runtime/_kb_page_cache/` 是 page 缓存，先查再抓。

## 任务二：图片采集（写 D:\\some-project\\zhejiang-tourism-aigc\\runtime\\_img_incoming\\{file}.json）
数组，每条：
{{"entity":"实体名","city":"{city}","entity_id":"实体 id","file":"runtime/image_db/files/{city}/{slug}/imgN.jpg",
 "width":1920,"height":1080,"title":"原文件名或图片说明","source":"官网名/commons",
 "source_url":"图片所在页 URL","license":"官网图（授权待核） 或 CC BY-SA 4.0 等","license_url":"",
 "artist":"作者/机构，没有就空","description":"一句话说明拍的是什么","watermark":false,
 "location_verified":"官网页面明确为该地 或 unverified","usable_as":["in_film_pending_license"]}}

要求：
1. 每个实体 **2-3 张**，优先横图、宽 ≥1200。实体没有可下载图就跳过，别硬凑。
2. 文件真的下载到 `runtime/image_db/files/{city}/<slug>/`（slug 用实体名 md5 前 10 位，程序里 `hashlib.md5(name.encode()).hexdigest()[:10]`）。
3. 只收能说清来源的图：官网页面里的实拍图、Commons。**不要**百度/必应图片搜索结果页，不要带第三方平台水印的图。
4. 官网图一律标 `"license":"官网图（授权待核）"`、`"watermark":false`、`usable_as` 同上；Commons 图按 CC 许可照实写。
5. 下载用 python（urllib，带 UA）；单张 >8MB 不要。

## 纪律
- 只写 `runtime/_kb_deep/{file}.json` 和 `runtime/_img_incoming/{file}.json` 两个文件；**不要改 data_zhejiang_kb、不要改代码**。
- 不要编造来源/URL/引文；不确定的实体跳过。
- 限速：维基 5 秒以上；政府站 1-2 秒。

## 交付报告
两个文件路径、升级了多少实体、共写了多少条事实、采了多少张图、跳过多少及原因。
"""
