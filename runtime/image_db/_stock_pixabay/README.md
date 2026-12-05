# Pixabay 素材池（2026-12-06）

与 Pexels 同一套 36 组查询，每组最多 4 张、宽 ≥1600 的横图；共 141 张 / 45MB。
`index.json` 字段：pixabay_id / query / city / title(tags) / file / width /
height / artist / page_url / license / location_evidence。

- 许可：Pixabay Content License（可商用；不可转售原图；不要求署名但建议保留作者与页面）。
- `location_evidence`：`tags-name-place` / `tags-generic`，含义同 Pexels 池。
- API 对这轮查询只返回 1280 宽（largeImage），分辨率低于 Pexels 的 1315–1880。
- 实测互补性：宁波 6/12、湖州 5/6、嘉兴 10/12、台州 4/8、舟山 5/7 比 Pexels 好；
  杭州 21/28 略低于 Pexels。视频接口对湖州/绍兴/金华/衢州/舟山/丽水为 0，不能替代 Pexels。
- 同样不进实体绑定索引，用前核验地点。
