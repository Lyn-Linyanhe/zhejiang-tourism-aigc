# A 级实体补强任务书（imagery / micro_drama_hook / 图片）

工作目录：`D:\some-project\zhejiang-tourism-aigc`

你要读自己的任务文件（每个文件里有 `city`、`images`、`enrich` 三个键），然后产出两个结果：
图片清单追加到 `runtime/_img_incoming/<city>.json`，文本字段写到 `runtime/_kb_enrich/<city>.json`。
只做任务文件里列出的实体，不要扩展范围。

---

## 一、imagery + micro_drama_hook（enrich 列表）

只补空字段：`imagery` 已有内容就保留原样；`micro_drama_hook` 已有的也保留。

### imagery（画面提示）
- 3–5 条，每条 4–14 个汉字，是**能直接拍到的具体物象**：材质、颜色、动作、光线、声音、人的反应。
- 必须能从该实体的 `facts` / `cultural_significance` / `type` 推出来，不要凭空编造景观或活动。
- 反例：「美丽壮观」「历史悠久」「如诗如画」「氛围感拉满」这类形容词。
- 正例：`['青灰石栏的水痕', '晨雾贴着湖面走', '橹声由远及近', '塔身木构的暗红色']`。

### micro_drama_hook（叙事切口）
- 一句话，20–45 字，给写稿人一个「人/事/冲突/仪式细节」的入口，不要总结陈词。
- 可以引用该实体 facts 里已有的传说、人物、年代；没有依据的数字和头衔不要写。
- 禁用 AI 腔：绝美、邂逅、让我们一起、打卡、氛围感、治愈、宝藏、惊艳、宛若、仿佛、诉说、见证（作为空泛动词时）。
- 正例：`白娘子与许仙在断桥相遇，一段传说让这座桥被讲了一千年。`
- 反例：`西湖是杭州最美的景点，见证了千年历史文化。`

### 输出 `runtime/_kb_enrich/<city>.json`
```json
[
  {
    "id": "hz-xihu",
    "name": "西湖",
    "city": "杭州",
    "imagery": ["...", "..."],
    "micro_drama_hook": "……",
    "basis": "facts|cultural_significance|type"
  }
]
```
`basis` 写你主要依据了哪一类信息。文件不存在就新建；存在就按 id 合并，已有非空字段不要覆盖。

---

## 二、图片（images 列表）

目标：给这些 A 级实体各配 1–2 张**能确认是该地**的图。优先 Wikimedia Commons。

### 检索
用 Commons API（带 UA，例如 `zj-kb-images/1.0 (research; local)`）：
```
https://commons.wikimedia.org/w/api.php?action=query&generator=search&gsrsearch=<名称> filetype:bitmap&gsrnamespace=6&gsrlimit=10&prop=imageinfo&iiprop=url|size|extmetadata&iiurlwidth=1600&format=json
```
也可以用 `titles=File:...` 或分类页。中文名搜不到时换拼音/英文名（West Lake、Lingyin Temple、Xixi Wetland、Yuewang Temple 等）。

### 判定
- 标题、描述或分类必须能对上这个地点；只认「该地本体」的图。
- 拒绝：机场、酒店、商场、地图、示意图、logo、截图、其他城市同名地点、明显错配的通用图。
- 图片必须宽 ≥1200、高 ≥700；优先横图。
- 许可靠白名单：CC0 / Public domain / CC BY / CC BY-SA；NC、ND 一律不要。

### 下载与记录
- 存到 `runtime/image_db/files/<city>/<md5(实体名UTF-8)[:10]>/imgN.<ext>`（N 从 0 起，按内容类型定扩展名）。
- 追加到 `runtime/_img_incoming/<city>.json`（不存在则新建；同一 entity+source_url 不要重复）。
```json
{
  "entity": "西湖", "entity_id": "hz-xihu", "city": "杭州", "type": "scenic", "level": "5A",
  "file": "runtime/image_db/files/杭州/xxxx/img0.jpg",
  "width": 1600, "height": 1067,
  "title": "File:West Lake ...", "source": "wikimedia-commons",
  "source_url": "https://commons.wikimedia.org/wiki/File:...",
  "license": "CC BY-SA 4.0", "license_url": "https://creativecommons.org/licenses/by-sa/4.0",
  "artist": "作者名（去掉 HTML 标签）", "description": "图片描述（截 120 字）",
  "watermark": false, "location_verified": "commons-file-description",
  "usable_as": ["in_film_pending_license"], "retrieved_at": "2026-12-06"
}
```
找不到合格图就跳过，并在汇报里写明实体名 + 原因；**不要拿不确定的图凑数**。

---

## 三、纪律

- 不要写 `data_zhejiang_kb/`，不要运行 `runtime/_kb_*.py` / `runtime/_img_*.py` 里的合并脚本，不要改代码和测试。
- 临时脚本用 `python -I` 跑，放在 `runtime/_enrich_tasks/` 下，用完可留。
- 不要在输出里写任何 API key、cookie、token。
- 每次请求间隔 ≥1 秒，Commons 429 时退避重试；最多重试 3 次。

## 四、汇报

结束时给出：处理实体数、imagery 补齐数、hook 补齐数、新增图片数、跳过清单（实体+原因）。如果中途发现某类图 Commons 系统性没有（例如 3A 小景区），直接说明，不要硬凑。

## 五、文件名对照

图片清单按拼音命名（覆盖已有文件时要先读再合并，不要整份覆盖）：
杭州→hangzhou.json、宁波→ningbo.json、温州→wenzhou.json、嘉兴→jiaxing.json、
湖州→huzhou.json、绍兴→shaoxing.json、金华→jinhua.json、衢州→quzhou.json、
舟山→zhoushan.json、台州→taizhou.json、丽水→lishui.json。

文本清单用中文城市名：runtime/_kb_enrich/<城市>.json。

例外：温州两个代理并行，各自写 wenzhou_a.json / wenzhou_b.json（图片与文本都用这个后缀），
由主代理合并，**不要**写 wenzhou.json，避免相互覆盖。
