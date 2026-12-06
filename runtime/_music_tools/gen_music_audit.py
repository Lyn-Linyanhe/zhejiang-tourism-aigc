"""Generate docs/music-license-audit.md from the live music catalog."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "runtime" / "music" / "catalog.json"
OUT = ROOT / "docs" / "music-license-audit.md"

A_TITLES = [
    "CHINA 春风", "HeartStrings", "Lemon", "Rare Love", "River Flows in You",
    "What If I Told You", "去有风的地方", "又见月光光 伴奏", "夏至未至 伴奏",
    "没语季节 钢琴版", "聘书伴奏",
]


def esc(text: str) -> str:
    return str(text).replace("|", chr(92) + "|")


def main() -> int:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    tracks = catalog["tracks"]
    old = [t for t in tracks if t.get("authorization_basis") == "uploader_assertion"]
    new = [
        t for t in tracks
        if t.get("authorization_basis") in ("cc_by_license", "cc0_license")
    ]

    lines: list[str] = []
    lines.append("# 曲库版权体检表")
    lines.append("")
    lines.append("> 生成日期：2026-12-06。数据来自 `runtime/music/catalog.json`；"
                 "核验方法与逐条证据见文末。")
    lines.append("")
    lines.append("## 结论")
    lines.append("")
    lines.append(f"- 原有 **{len(old)} 首**：**0 首**有授权书、授权链接或版权方书面许可；"
                 "全部只有上传者自述。统一标注 **「无授权凭证 · 仅限内部」**，"
                 "只能用于内部评审/闭门演示，**不能对外发布**。")
    cc0 = [t for t in new if t.get("authorization_basis") == "cc0_license"]
    ccby = [t for t in new if t.get("authorization_basis") == "cc_by_license"]
    lines.append(f"- 新增 **{len(new)} 首**（CC0 {len(cc0)} 首 + CC BY {len(ccby)} 首）："
                 "全部可商用、可改编；**CC0 无需署名，CC BY 必须署名**。标注分别为 "
                 "**「CC0 1.0 · 无需署名 · 可商用」** 与 **「CC BY 4.0 · 需署名 · 可商用」**，"
                 "都能通过正式发布校验。")
    lines.append("- **CC0 只有 1 首**：Ondrosik - Peaceful（2:01，Free Music Archive，CC0 1.0）。"
                 "FMA 的 CC0/公共领域器乐非常少，180+ 候选里只筛出这一首可用；其余可用曲目是 "
                 "CC BY（需署名）。")
    lines.append("- 系统行为：正式发布模式只接受“有授权凭证 + `usage_scope=允许公开发布`”的曲目；"
                 "原有 47 首在该模式下会被拒绝，这是刻意保留的护栏。")
    lines.append("- 52 秒《一水间》原用《CHINA 春风》（徐梦圆，B 站搬运版），属于风险最高的一档；"
                 "建议对外版换成下面任意一首 CC0/CC BY 曲目，CC BY 按格式署名。")
    lines.append("")
    lines.append("## 一、原有曲目逐首体检")
    lines.append("")
    lines.append("| # | 曲名 | 来源证据 | 组 | 标注 | 能否公开 |")
    lines.append("|---|---|---|---|---|---|")
    for index, track in enumerate(sorted(old, key=lambda t: t["file"]), 1):
        name = track.get("title") or Path(track["file"]).stem
        source = track.get("source_file") or ""
        if track["file"].startswith("output"):
            group = "C"
            evidence = "MoneyPrinterTurbo `resource/songs` 同名同大小；其 README 自述“来自 YouTube，如有侵权请删除”"
        elif name in A_TITLES:
            group = "A"
            evidence = source or "标题可识别为商业作品；未记录原始下载文件名"
        else:
            group = "B"
            evidence = source or "无原始下载文件名；来源无法核实"
        if group in ("A", "B"):
            evidence = evidence[:90]
        label = track.get("rights_label") or "无授权凭证 · 仅限内部"
        lines.append(f"| {index} | {esc(name)} | {esc(evidence)} | {group} | {label} | 否 |")
    lines.append("")
    lines.append("分组含义：**A** 可识别的商业作品（风险最高）；**B** 来源不明的下载曲；"
                 "**C** 上游 MoneyPrinterTurbo 自带、来源 YouTube。三组都没有授权凭证，"
                 "区别只是“权利人是否明确、被投诉的概率高低”。")
    lines.append("")
    lines.append("## 二、新增可商用曲目（CC0 / CC BY）")
    lines.append("")
    lines.append("| 曲名 | 时长 | BPM / 乐器 | 情绪 / 风格 | 许可证 | 商用 | 改编 | 署名 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for track in sorted(new, key=lambda t: t["title"]):
        title = track["title"]
        seconds = track.get("duration_sec")
        length = f"{int(seconds // 60)}:{int(seconds % 60):02d}" if isinstance(seconds, (int, float)) else "—"
        bpm = track.get("bpm")
        bpm_text = f"{bpm} BPM" if bpm else "BPM 未标注"
        instruments = track.get("instruments") or "—"
        is_cc0 = track.get("authorization_basis") == "cc0_license"
        license_label = "CC0 1.0" if is_cc0 else "CC BY 4.0"
        signature = "不需要" if is_cc0 else "**必须**"
        lines.append(
            f"| {esc(title)} | {length} | {bpm_text} / {esc(instruments)} | "
            f"{esc('/'.join(track.get('moods', [])))} / {esc('/'.join(track.get('styles', [])))} | "
            f"{license_label} | 允许 | 允许 | {signature} |"
        )
    lines.append("")
    lines.append("快速试听：`runtime/_music_candidates_2026-12-05/compare/audition_reel.mp4`"
                 "（每首 12 秒，画面带曲名 / BPM / 乐器 / 署名）。")
    lines.append("")
    lines.append("逐首署名文本（CC BY 必须复制到片尾字幕或视频简介；CC0 可选）：")
    lines.append("")
    for track in sorted(new, key=lambda t: t["title"]):
        lines.append(f"- **{track['title']}**：`{track.get('attribution', '')}`")
    lines.append("")
    lines.append("许可证与来源：")
    lines.append("")
    lines.append("- Incompetech 站点：<https://incompetech.com/music/royalty-free/>")
    lines.append("- Free Music Archive：<https://freemusicarchive.org/>")
    lines.append("- 曲目清单（含 BPM、乐器、时长）：<https://incompetech.com/music/royalty-free/pieces.json>")
    lines.append("- 许可证说明：<https://incompetech.com/music/royalty-free/licenses/>")
    lines.append("- FAQ（明确“Creative Commons: By Attribution 4.0”与署名格式）："
                 "<https://incompetech.com/music/royalty-free/faq.html>")
    lines.append("- 许可证正文：<https://creativecommons.org/licenses/by/4.0/>")
    lines.append("")
    lines.append("## 三、怎么在系统里用")
    lines.append("")
    lines.append("1. 曲库浏览里每首曲目都有授权徽标：绿色 `CC0`、蓝色 `CC BY`、红色 `仅限内部`。")
    lines.append("2. 选中曲目后，创建页/分步工作台的“已选”提示会带上授权标签。")
    lines.append("3. 正式发布模式（`visual_usage=publication`）会过滤掉没有凭证的曲目；"
                 "指定“仅限内部”曲目会直接报“缺少正式发布许可凭证”。")
    lines.append("4. CC BY 曲目可以商用、可以剪辑/变速/淡出，但**必须署名**，"
                 "并按 CC BY 4.0 注明做过修改（例如“剪辑/淡出处理”）。"
                 "建议在片尾字卡或视频简介保留上面的完整署名文本；"
                 "如果确实无法显示署名，应向 Incompetech 购买其 Standard License。")
    lines.append("")
    lines.append("## 四、核验方法（可复现）")
    lines.append("")
    lines.append("```bash")
    lines.append("# 统计可通过正式发布校验的曲目")
    lines.append("python -I -c \"import json,sys; sys.path.insert(0,'backend'); "
                 "from app.providers.music import publication_authorized; "
                 "d=json.load(open('runtime/music/catalog.json',encoding='utf-8')); "
                 "print(sum(publication_authorized(x) for x in d['tracks']), '/', len(d['tracks']))\"")
    lines.append("")
    lines.append("# 看原曲目的容器来源（B 站搬运会显示 Bilibili XCoder）")
    lines.append("ffprobe -v quiet -show_entries format_tags=description -of default=nw=1 "
                 "\"runtime/music/CHINA 春风.mp3\"")
    lines.append("```")
    lines.append("")
    lines.append("原有 29 首 `output*.mp3` 与 MoneyPrinterTurbo 仓库 "
                 "`resource/songs/output000.mp3` 等文件同名同大小；其 README 第 608 行原文："
                 "“当前项目里面放了一些默认的音乐，来自于 YouTube 视频，如有侵权，请删除。”")
    lines.append("")
    lines.append("## 五、建议")
    lines.append("")
    lines.append("1. **比赛内部版**：可以保留原曲，但不要公开上传带《CHINA 春风》的版本；"
                 "交付说明里的“待授权”标注不要删。")
    lines.append("2. **对外版**：优先用新增 CC BY 曲目；片尾/简介保留署名。")
    lines.append("3. **公开仓库**：原有 47 首音乐文件仍跟踪在公开仓库里，属于“再分发”；"
                 "如果不打算主张授权，建议后续移出公开仓库（本地保留）。新增 CC BY 曲目可以随仓库分发，"
                 "但同样要保留署名。")
    lines.append("4. **以后新增曲目**：catalog 里至少填 `license`、`author`、`usage_scope`、"
                 "`authorization_basis`、`authorization_ref`、`rights_label`；"
                 "`usage_scope` 只有写成 `允许公开发布` 才能通过发布校验。")
    lines.append("")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
