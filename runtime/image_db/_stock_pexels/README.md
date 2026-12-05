# Pexels 素材池（2026-12-06）

36 组浙江相关查询，每组最多 4 张、宽 ≥1600 的横图；共 144 张 / 63MB。
`index.json` 一条一图，字段：pexels_id / query / city / title(alt) / file /
width / height / artist / page_url / license / location_evidence。

- 许可：Pexels License（可商用、不强制署名，不可转售原图、不可暗示代言）。
- `location_evidence`：
  - `alt-names-place`：图库 alt 文本明确点了城市或地标（可信度较高，仍需目视）；
  - `alt-generic`：alt 只是「lake / water town」这类通用描述，**必须核验地点后才能进片**。
- 实测覆盖：杭州 26/28 点名；宁波、湖州、衢州、丽水基本 0，属通用图。
- 这批是素材候选池，不在 `runtime/image_db/index.json` 的实体绑定里；要用时先挑图、再补 `entity` 与地点核验记录。
