/* 分步工作台：五步向导（需求 → 选镜头 → 审核脚本 → 审核 prompt → 生成验收）。
 *
 * 设计要点：
 * - 每一步只渲染当前内容，切步时回到页面顶部，避免单页越滚越长；
 * - 已完成步骤可点回退，下游内容保留并标"已过期"，不自动删除；
 * - 步骤可用性由 task.status / task.shots 推导，不做"跳到一半没数据"的允许。
 *
 * 本文件先于 app.js 加载，函数体在调用时才访问 app.js 的全局（state/escapeHtml 等）。
 */

const WIZARD_STEPS = [
  { id: 1, label: "需求", hint: "城市、主题、时长与创作参数" },
  { id: 2, label: "选镜头", hint: "从候选方向里选择并排序" },
  { id: 3, label: "审核脚本", hint: "旁白、字幕、配音与音乐" },
  { id: 4, label: "审核 prompt", hint: "逐镜画面规格与生成 prompt" },
  { id: 5, label: "生成验收", hint: "生成视频并做质量验收" },
];

function wizardStepFor(task) {
  if (!task || !task.id) return 1;
  if (["queued", "running"].includes(task.status)) return 5;
  if (task.status === "candidates_ready" || task.status === "selected") return 2;
  const explicit = Number(state.wizardStep);
  if (!Array.isArray(task.shots) || !task.shots.length) {
    return Array.isArray(task.shot_candidates) && task.shot_candidates.length ? 2 : 5;
  }
  // 2–5 都允许：草稿态也能回退到"选镜头"重选（下游保留并标记过期）。
  // 已完成或失败（非旁白超时拦截）任务默认落在 5，但用户点了顶部步骤就必须停在那一页。
  if ((task.status === "completed" || (task.status === "failed" && !task.audio?.timing_block)) && !explicit) {
    return 5;
  }
  const desired = explicit || 3;
  return Math.min(5, Math.max(1, desired));
}

function wizardStepAvailable(task, step) {
  if (step === 1) return true;
  if (!task || !task.id) return false;
  if (step === 2) {
    return task.creation_mode === "explore"
      && Array.isArray(task.shot_candidates) && task.shot_candidates.length > 0
      && !["queued", "running", "completed"].includes(task.status);
  }
  if (step === 3 || step === 4) {
    return Array.isArray(task.shots) && task.shots.length > 0;
  }
  if (step === 5) {
    return (Array.isArray(task.shots) && task.shots.length > 0)
      || ["queued", "running", "failed"].includes(task.status)
      || Boolean(task.error);
  }
  return false;
}

function wizardStepperMarkup(task, current) {
  return `<nav class="wizard-stepper" aria-label="创作步骤">${WIZARD_STEPS.map((step) => {
    const available = wizardStepAvailable(task, step.id);
    const done = step.id < current;
    const classes = ["wizard-step", step.id === current ? "current" : "", done ? "done" : ""].filter(Boolean).join(" ");
    return `<button type="button" class="${classes}" data-wizard-goto="${step.id}" ${available ? "" : "disabled"} ${step.id === current ? 'aria-current="step"' : ""}>
      <b>${String(step.id).padStart(2, "0")}</b>
      <span>${escapeHtml(step.label)}</span>
      <small>${escapeHtml(step.hint)}</small>
    </button>`;
  }).join("")}</nav>`;
}

function wizardNavMarkup(task, current) {
  const prev = current > 1
    ? `<button type="button" class="text-button wizard-prev" data-wizard-goto="${current - 1}">← 上一步</button>`
    : `<span class="wizard-nav-hint">从左侧表单开始，或用作品档案打开已有任务。</span>`;
  let next = "";
  if (current === 2) {
    next = `<span class="wizard-nav-hint">选好后点右侧「确认选择并生成详述」进入下一步。</span>`;
  } else if (current === 3) {
    next = `<button type="button" class="primary-button" data-wizard-next="4">下一步：审核 prompt<b>→</b></button>`;
  } else if (current === 4) {
    // 这一步不再放"下一步：生成验收"这种带"生成"字样的导航按钮：
    // 想看生成页走顶部步骤或"仅查看"，要重新生成必须点真正的生成按钮。
    const canGenerate = ["draft", "edited", "failed"].includes(task.status) && (task.shots || []).length > 0;
    next = canGenerate
      ? `<button type="button" class="text-button" data-wizard-next="5">仅查看生成页</button>`
        + `<button type="button" class="primary-button" data-generate-task="${escapeHtml(task.id)}">保存并生成实际视频<b>→</b></button>`
      : `<span class="wizard-nav-hint">${task.status === "completed" ? "任务已完成：脚本与画面只读；需要改片请用生成页的视频修订，或新建任务。" : "先生成分镜脚本后才能生成视频。"}</span>`;
  } else if (current === 5) {
    const running = ["queued", "running"].includes(task.status);
    const canGenerate = ["draft", "edited", "failed"].includes(task.status) && (task.shots || []).length > 0;
    next = running
      ? `<span class="wizard-nav-hint">正在生成，进度见上方。</span>`
      : canGenerate
        ? `<button type="button" class="primary-button" data-generate-task="${escapeHtml(task.id)}">确认并生成实际视频<b>→</b></button>`
        : `<a class="primary-button wizard-download" href="#view-projects" data-open-archive>查看作品档案</a>`;
  }
  return `<div class="wizard-nav">${prev}<div class="wizard-nav-next">${next}</div></div>`;
}

function staleBannerMarkup(task) {
  // 用户回退改了镜头选择、但还没重新生成详述时，下游内容全部来自上一版选择。
  // 按事件顺序判断：最后一次选择晚于最后一次详述 → 下游过期。
  const events = task.trace?.events || [];
  let lastSelection = -1;
  let lastDetail = -1;
  events.forEach((event, index) => {
    if (event.type === "shot_selection" && event.stale_downstream) lastSelection = index;
    if (event.type === "shot_detail") lastDetail = index;
  });
  if (lastSelection < 0 || lastSelection < lastDetail) return "";
  return `<p class="stale-banner" role="status">镜头选择已变更：当前脚本 / prompt / 素材来自上一版选择。请点「重新生成全部 prompt」，或在生成页重新生成视频。</p>`;
}

function stepBodyMarkup(task, step) {
  if (step === 1) return stepBriefMarkup(task);
  if (step === 2) return candidateSelectionMarkup(task);
  if (step === 3) return staleBannerMarkup(task) + stepScriptMarkup(task);
  if (step === 4) return staleBannerMarkup(task) + stepPromptMarkup(task);
  return staleBannerMarkup(task) + stepRenderMarkup(task);
}

function stepBriefMarkup(task) {
  const input = task.input || {};
  const musicLabel = input.music_track_id
    ? (state.musicLibrary?.tracks?.find((item) => item.id === input.music_track_id)?.name || input.music_track_id)
    : input.music_mood;
  const rows = [
    ["城市", input.city], ["核心地标", input.landmark || "未指定"], ["主题", input.theme],
    ["目标受众", input.audience || "大众"], ["叙事风格", input.style],
    ["时长", `${input.duration} 秒`], ["镜头数", Number(input.shot_count) ? `${input.shot_count} 个` : "自动"],
    ["输出规格", `${input.output_resolution || "720p"} / ${input.fps || 24}fps`],
    ["素材来源", recordSourceLabel(input.asset_source)], ["配音", input.voice],
    ["背景音乐", musicLabel],
  ];
  const briefNote = task.creation_mode === "explore"
    ? "这组参数已经用于生成候选镜头。改需求会新建一个任务，旧任务保留在作品档案里。"
    : "这组参数用于本次创作任务。改需求会新建一个任务，旧任务保留在作品档案里。";
  return `<section class="wizard-panel">
    <div class="wizard-head"><span class="section-index">01 / BRIEF</span><h4>需求</h4>
      <p>${briefNote}</p></div>
    <div class="brief-grid">${rows.map(([label, value]) => `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(String(value ?? "—"))}</strong></div>`).join("")}</div>
    <div class="wizard-actions"><button type="button" class="text-button" data-brief-restart>修改需求并新建任务</button></div>
  </section>`;
}

function scriptSoundMarkup(task) {
  const input = task.input;
  const draft = (key) => `class="draft-input" data-input-field="${key}"`;
  const musicLabel = input.music_track_id
    ? (state.musicLibrary?.tracks?.find((item) => item.id === input.music_track_id)?.name || input.music_track_id)
    : "";
  const musicCount = state.musicLibrary ? String(state.musicLibrary.total || 0) : "…";
  return `<section class="review-block">
    <div class="review-block-head"><span class="section-index">03 / VOICE</span><h5>念什么，配什么</h5></div>
    <div class="review-settings-grid">
      <label>配音<select ${draft("voice")}>${voiceChoiceOptions(input.voice)}</select></label>
      <label>语速<input ${draft("voice_rate")} type="number" min="0.5" max="2" step="0.1" value="${input.voice_rate}" /></label>
      <label>音高 (Hz)<input ${draft("voice_pitch")} type="number" min="-50" max="50" step="5" value="${input.voice_pitch ?? 0}" /></label>
      <label>配音音量<input ${draft("voice_volume")} type="number" min="0" max="2" step="0.05" value="${input.voice_volume}" /></label>
      <label>背景音乐<select ${draft("music_mood")}>${choiceOptions(state.catalog?.music_moods || [], input.music_mood)}</select><input type="hidden" ${draft("music_track_id")} value="${escapeHtml(input.music_track_id || "")}" /><small class="field-note"><button type="button" class="link-button" data-browse-music>浏览曲库（<span data-music-count>${escapeHtml(musicCount)}</span> 首）</button> <span id="draft-music-track-note">${musicLabel ? `已选：${escapeHtml(musicLabel)}` : ""}</span> <button type="button" class="link-button" data-clear-music-track ${input.music_track_id ? "" : "hidden"}>取消指定</button></small></label>
      <label>音乐音量<input ${draft("music_volume")} type="number" min="0" max="1" step="0.01" value="${input.music_volume}" /></label>
      <label>旁白出现时<select ${draft("music_ducking")}>${(state.catalog?.music_ducking || ["不压低", "轻微", "标准"]).map((value) => `<option value="${escapeHtml(value)}" ${input.music_ducking === value ? "selected" : ""}>${escapeHtml(value === "不压低" ? "保持音量不变" : value + "压低")}</option>`).join("")}</select></label>
      <label class="toggle-label">烧录字幕<input ${draft("include_subtitles")} type="checkbox" ${input.include_subtitles ? "checked" : ""} /><span class="toggle"></span></label>
      <label class="toggle-label">AIGC 标识<input ${draft("include_ai_label")} type="checkbox" ${input.include_ai_label ? "checked" : ""} /><span class="toggle"></span></label>
    </div>
    ${voiceStudioMarkup(task)}
    ${voiceAttachPanel(task)}
    ${musicAttachPanel(task)}
  </section>`;
}

function promptSettingsMarkup(task) {
  const input = task.input;
  const draft = (key) => `class="draft-input" data-input-field="${key}"`;
  return `<section class="review-block">
    <div class="review-block-head"><span class="section-index">04 / PICTURE</span><h5>画面从哪来</h5></div>
    <label class="source-picker">素材来源<select ${draft("asset_source")}${visibleAssetSource(input.asset_source) !== input.asset_source ? ` data-saved-source="${escapeHtml(input.asset_source)}"` : ""}>${assetProviderOptions(input.asset_source)}</select></label>
    <label class="source-picker">使用模式<select ${draft("visual_usage")}><option value="preview" ${input.visual_usage === "preview" ? "selected" : ""}>技术预览（允许待审素材）</option><option value="publication" ${input.visual_usage === "publication" ? "selected" : ""}>正式发布（仅审核通过）</option></select></label>
    <p class="section-note" id="source-note">${escapeHtml(describeSource(input.asset_source))}</p>
    ${assetAttachPanel(task)}
    <div class="review-settings-grid">
      <label>输出规格<select ${draft("output_resolution")}>${(state.catalog?.resolutions || [
        { value: "720x1280", label: "竖屏 9:16 · 720P（抖音/小红书）" },
        { value: "1080x1920", label: "竖屏 9:16 · 1080P" },
        { value: "1920x1080", label: "横屏 16:9 · 1080P（B站/官网）" },
        { value: "1080x1080", label: "方形 1:1" },
      ]).map((item) => `<option value="${escapeHtml(item.value)}" ${input.output_resolution === item.value ? "selected" : ""}>${escapeHtml(item.label)}</option>`).join("")}</select></label>
      <label>帧率<select ${draft("fps")}>${[24, 25, 30, 60].map((value) => `<option value="${value}" ${Number(input.fps) === value ? "selected" : ""}>${value} fps</option>`).join("")}</select></label>
    </div>
    <label>主体锁定<textarea ${draft("subject_lock")} placeholder="同一座断桥、同一件器物或同一位人物的固定外观">${escapeHtml(input.subject_lock || "")}</textarea><small class="field-note">逐镜复用主体描述；填写参考图路径时可进一步启用图像条件。</small></label>
    <label>主体参考图路径<input ${draft("subject_reference_path")} value="${escapeHtml(input.subject_reference_path || "")}" placeholder="可选：本地图片绝对路径" /></label>
    <label>补充要求<textarea ${draft("custom_brief")}>${escapeHtml(input.custom_brief)}</textarea></label>
  </section>`;
}

function narrationBudgetInfo(task) {
  const durationInput = document.querySelector(".wizard-body [data-input-field='duration']");
  const engineInput = document.querySelector(".wizard-body [data-input-field='voice_engine']");
  const duration = Number(durationInput?.value ?? task.input?.duration) || 15;
  const rawEngine = engineInput?.value ?? task.input?.voice_engine ?? "configured";
  const engine = rawEngine === "configured" ? (state.catalog?.default_voice_engine || "edge") : rawEngine;
  const charsPerSecond = ["minimax", "seed"].includes(engine) ? 5.0 : 4.5;
  const count = (task.shots || []).length;
  const perShot = count ? duration / count : 0;
  return { duration, charsPerSecond, perShot, shotCap: Math.max(4, Math.floor(perShot * charsPerSecond)) };
}

function stepScriptMarkup(task) {
  const fullNarration = (task.shots || []).map((shot) => shot.narration).join("") || task.narration;
  const locked = task.status === "completed";
  const { perShot, shotCap } = narrationBudgetInfo(task);
  // 旁白长度由"镜头秒数 × 中文语速"决定，不是模型偷懒。MiniMax 实测约
  // 5.0 字/秒，Edge 约 4.5；镜头切得太碎时每镜只剩一句的空间，这里直接
  // 告诉用户该加时长还是减镜头。
  const capacity = perShot && perShot < 5
    ? `当前每镜约 ${perShot.toFixed(1)} 秒，旁白空间约 ${Math.max(4, shotCap - 2)}–${shotCap} 字。想要更完整的介绍，可加时长或减少镜头数。`
    : "";
  return `<section class="wizard-panel"${locked ? " inert" : ""}>
    <div class="wizard-head"><span class="section-index">03 / SCRIPT</span><h4>审核脚本与声音</h4>
      <p>改完可点「保存脚本与声音修改」，或点「下一步」自动保存。旁白决定配音时长；字幕自动跟随旁白，无需单独改。</p></div>
    <p class="section-note" id="step-narration-capacity" ${capacity ? "" : "hidden"}>${escapeHtml(capacity)}</p>
    <label>标题<input class="draft-title" value="${escapeHtml(task.title)}" ${locked ? "disabled" : ""} /></label>
    <label>摘要<textarea class="draft-summary" ${locked ? "disabled" : ""}>${escapeHtml(task.summary)}</textarea></label>
    <label>CTA<textarea class="draft-cta" ${locked ? "disabled" : ""}>${escapeHtml(task.cta)}</textarea></label>
    <label>完整旁白（自动汇总）<textarea class="draft-narration" readonly>${escapeHtml(fullNarration)}</textarea><small class="field-note">按下方逐镜旁白自动汇总；修改请直接改逐镜旁白。</small></label>
    <label>目标时长（秒）<input type="number" min="6" max="180" step="1" data-input-field="duration" value="${Number(task.input.duration)}" ${locked ? "disabled" : ""} /></label>
    ${task.audio?.timing_block ? `<p class="error-box" role="alert">${escapeHtml(task.audio.timing_block.message)}</p>` : ""}
    ${scriptSoundMarkup(task)}
    <section class="review-block">
      <div class="review-block-head"><span class="section-index">03 / SHOTS</span><h5>逐镜要念的、要拍的</h5></div>
      <div class="shot-editor-grid">${shotScriptEditors(task)}</div>
    </section>
    ${locked
      ? '<p class="section-note" role="status">任务已完成，脚本只读。需要改词请用生成页的视频修订，或新建任务。</p>'
      : `<button class="text-button" data-save-draft="${escapeHtml(task.id)}">保存脚本与声音修改</button>`}
  </section>`;
}

function stepPromptMarkup(task) {
  const locked = task.status === "completed";
  return `<section class="wizard-panel"${locked ? " inert" : ""}>
    <div class="wizard-head"><span class="section-index">04 / PROMPT</span><h4>审核画面 prompt</h4>
      <p>每镜的完整 prompt 是实际发给生成模型的主要内容；本镜回避会作为负向词一并发送。锚点会被语义验收逐条核对覆盖率。</p></div>
    ${detailGateMarkup(task)}
    ${task.audio?.storyboard_check?.problems?.length ? `<div class="error-box" role="alert"><strong>分镜仍需修正</strong><ul>${task.audio.storyboard_check.problems.map(issue => `<li>${escapeHtml(issue)}</li>`).join("")}</ul></div>` : ""}
    ${task.audio?.storyboard_check?.warnings?.length ? `<details><summary>分镜复核提示</summary><ul>${task.audio.storyboard_check.warnings.map(issue => `<li>${escapeHtml(issue)}</li>`).join("")}</ul></details>` : ""}
    ${promptSettingsMarkup(task)}
    <section class="review-block">
      <div class="review-block-head"><span class="section-index">04 / SHOTS</span><h5>逐镜画面规格</h5></div>
      <div class="shot-editor-grid">${shotPromptEditors(task)}</div>
    </section>
    ${libraryPanelMarkup(task)}
    ${locked
      ? '<p class="section-note" role="status">任务已完成，画面 prompt 只读。需要重做请用生成页的视频修订，或新建任务。</p>'
      : `<div class="wizard-actions">
      ${task.creation_mode === "explore" && (task.selection || []).length ? `<button class="text-button" data-regenerate-detail="${escapeHtml(task.id)}">重新生成全部 prompt</button>` : ""}
      <button class="text-button" data-save-draft="${escapeHtml(task.id)}">保存修改</button>
    </div>`}
  </section>`;
}

function renderRevisionPanel(task) {
  if (task.status !== "completed") return "";
  if (!task.video_revisions) {
    return '<p class="muted" role="status">视频修订需要新版服务。请重启本地工作台后刷新页面。</p>';
  }
  if (typeof revisionMarkup !== "function") {
    return '<p class="muted" role="status">视频修订脚本加载失败，请刷新页面重试。</p>';
  }
  return revisionMarkup(task);
}

function renderRetryControl(task) {
  if (!task.error) return "";
  const blocked = task.audio?.timing_block;
  let action = "";
  if (!blocked) {
    if (task.creation_mode === "explore" && !(task.shots || []).length) {
      action = `<button type="button" class="text-button" data-brief-restart>修改需求并重新生成候选</button>`;
    } else {
      const stages = (state.systemConfig?.pipeline || [
        { name: "scripting", label: "脚本" }, { name: "prompt_refine", label: "画面精修" },
        { name: "storyboard", label: "分镜" }, { name: "audio", label: "配音" },
        { name: "assets", label: "画面" }, { name: "rendering", label: "渲染" },
      ]).filter((item) => item.name !== "review");
      const current = stages.some((item) => item.name === task.stage) ? task.stage : "storyboard";
      action = `<div class="retry-controls">
        <label>重试起点<select data-retry-stage>${stages.map((item) => `<option value="${escapeHtml(item.name)}" ${item.name === current ? "selected" : ""}>${escapeHtml(item.label)} (${escapeHtml(item.name)})</option>`).join("")}</select></label>
        <button type="button" class="text-button" data-retry="${escapeHtml(task.id)}">从所选阶段重试</button>
      </div>`;
    }
  }
  return `<div class="error-box" role="alert"><strong>${blocked ? "旁白需要调整" : "生成未完成"}</strong><p>${escapeHtml(task.error)}</p>${action}</div>`;
}

function stepRenderMarkup(task) {
  const render = task.status === "completed" ? (task.render || {}) : {};
  const error = renderRetryControl(task);
  const formal = task.input?.visual_usage === "publication";
  const approved = task.publication?.status === "approved";
  const releaseStatus = formal && render.video_url ? `<p class="${approved ? "section-note" : "stale-banner"}" role="status"><strong>${approved ? "已通过正式发布审核" : "待正式发布审核"}</strong> ${escapeHtml((task.publication?.issues || []).join(" · "))}${approved ? "" : " · 请在下方「逐镜画面核验」逐镜保存结论并勾选 AIGC/字幕确认"}</p>` : "";
  const download = formal ? (approved ? `<a href="/api/tasks/${encodeURIComponent(task.id)}/delivery" download>下载正式 MP4</a>` : "") : `<a href="${render.video_url}" download>下载预览 MP4</a>`;
  const mediaLinks = render.video_url ? `<a href="${render.video_url}" target="_blank">打开 MP4 预览</a>${download}<a href="${render.subtitle_url}" target="_blank">下载 SRT</a>${task.audio?.voice_url ? `<a href="${task.audio.voice_url}" target="_blank">试听配音</a>` : ""}${task.audio?.music_url ? `<a href="${task.audio.music_url}" target="_blank">试听音乐</a>` : ""}` : "";
  const musicNotice = task.audio?.music_notice || (task.audio?.music_match?.id ? (task.audio.music_match.title || task.audio.music_match.id) + " · " + task.audio.music_match.license : "");
  return `<section class="wizard-panel">
    <div class="wizard-head"><span class="section-index">05 / RENDER</span><h4>生成与验收</h4>
      <p>${["queued", "running"].includes(task.status) ? "正在生成，下面的进度会实时更新。" : "生成完成后，这里会出现播放器与两层验收结果。"}</p></div>
    <div class="pipeline">${stageMarkup(task)}</div>
    ${error}
    ${releaseStatus}
    <div class="task-links"><a href="/api/tasks/${encodeURIComponent(task.id)}/export?format=md" download>导出文案</a>${mediaLinks}</div>
    ${render.video_url ? `<video class="result-video" controls playsinline src="${render.video_url}"></video>` : ""}
    ${assetList(task)}
    ${semanticQaMarkup(task)}
    ${visualQaMarkup(task)}
    ${visualReviewMarkup(task)}
    ${renderRevisionPanel(task)}
    ${billingMarkup(task)}
    ${(task.audio?.subject_reviews || []).map((sheet) => sheet.url ? `<a href="${escapeHtml(sheet.url)}" target="_blank">复核 ${escapeHtml(sheet.group)} · 首中尾帧</a>` : escapeHtml(sheet.error)).join(" ")}
    ${task.audio?.subtitle_alignment ? '<p class="section-note">字幕对齐 · ' + task.audio.subtitle_alignment.segments.map((segment) => escapeHtml(segment.shot_id + " " + (segment.source === "sentence" ? "句级（" + segment.reason + "）" : segment.source))).join(" / ") + "</p>" : ""}
    ${musicNotice ? `<p class="section-note">${escapeHtml(musicNotice)}</p>` : ""}
    <div class="task-links"><a href="/api/tasks/${encodeURIComponent(task.id)}/ledger" download>下载任务底账</a></div>
    ${taskRecordMarkup(task.input, task.initial_input)}
    <div class="trace-line">文本 provider: ${escapeHtml(task.trace?.provider || "pending")} / 模型: ${escapeHtml(task.trace?.model || "pending")} / fallback: ${String(Boolean(task.trace?.fallback_used))}<br />配音: ${escapeHtml(task.audio?.voice_provider || "pending")} / 音乐: ${escapeHtml(task.audio?.music_provider || "pending")} / 音频: ${render.has_audio ? "有" : "无"} / 烧录字幕: ${render.has_burned_subtitles ? "有" : "无"}<br />${escapeHtml(taskMetricsLabels(task).costLabel)}</div>
  </section>`;
}

function shotScriptEditors(task) {
  const { charsPerSecond } = narrationBudgetInfo(task);
  return (task.shots || []).map((shot) => {
    const cap = Math.max(4, Math.floor((Number(shot.duration_sec) || 3) * charsPerSecond));
    const len = String(shot.narration || "").trim().length;
    return `<article class="shot-editor">
    <div class="shot-editor-header"><strong>镜头 ${String(shot.order).padStart(2, "0")}</strong><span>${escapeHtml(shot.id)}</span></div>
    <div class="shot-editor-row">
      <label>知识实体<select data-shot-field="entity_id" data-shot-id="${escapeHtml(shot.id)}">${entityOptions(task.input.city, shot.entity_id)}</select></label>
      <label>镜头意图<select data-shot-field="shot_tag" data-shot-id="${escapeHtml(shot.id)}">${shotTagOptions(shot.shot_tag)}</select></label>
    </div>
    <label>镜头标题<input data-shot-field="title" data-shot-id="${escapeHtml(shot.id)}" value="${escapeHtml(shot.title)}" /></label>
    <label>旁白<textarea data-shot-field="narration" data-shot-id="${escapeHtml(shot.id)}">${escapeHtml(shot.narration)}</textarea><small class="field-note narration-meter ${len > cap ? "over" : ""}" data-narration-meter="${escapeHtml(shot.id)}">当前 ${len} 字 · 建议 ≤ ${cap} 字（按 ${charsPerSecond.toFixed(1)} 字/秒）</small></label>
    ${(shot.fact_evidence || []).map(fact => `<p class="field-note">${escapeHtml(fact.entity_name)} · <a href="${escapeHtml(fact.source_url)}" target="_blank" rel="noopener">事实来源</a> · ${escapeHtml(fact.fact_record_id)}${fact.reuse_status?.includes("pending") ? " · 复用许可待核" : ""}${fact.freshness === "expired" ? " · 已过期" : ""}</p>`).join("")}
    <label>字幕（跟随旁白）<textarea data-shot-field="subtitle" data-shot-id="${escapeHtml(shot.id)}" readonly>${escapeHtml(shot.narration)}</textarea></label>
    <div class="shot-editor-row">
      <label>进入转场<select data-shot-field="transition" data-shot-id="${escapeHtml(shot.id)}">${[["fade","淡变"],["dissolve","叠化"],["smoothleft","平滑左移"],["smoothright","平滑右移"],["circleopen","圆形展开"],["wipeleft","向左划像"],["wiperight","向右划像"],["zoom","推近"],["slideleft","左移（兼容）"],["slideright","右移（兼容）"]].map(([value, label]) => `<option value="${value}" ${shot.transition === value ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      <label>时长（秒）<input type="number" min="1" max="20" step="0.1" data-shot-field="duration_sec" data-shot-id="${escapeHtml(shot.id)}" value="${shot.duration_sec}" /></label>
    </div>
  </article>`;
  }).join("");
}

function specSummaryMarkup(shot) {
  const spec = shot.prompt_spec || {};
  const subject = spec.subject || {};
  const environment = spec.environment || {};
  const lighting = spec.lighting || {};
  const composition = spec.composition || {};
  const palette = spec.palette || {};
  const motion = spec.motion || {};
  const rows = [
    ["主体", [subject.name, subject.material, (subject.details || []).join("、")].filter(Boolean).join(" / ")],
    ["环境光线", [environment.time, environment.place, lighting.direction, lighting.quality].filter(Boolean).join(" / ")],
    ["构图", [composition.shot_size, composition.angle, composition.framing, composition.negative_space].filter(Boolean).join(" / ")],
    ["色彩", [palette.temperature, (palette.dominant || []).join("、")].filter(Boolean).join(" / ")],
    ["动态", [(motion.in_frame || []).join("、"), motion.camera].filter(Boolean).join(" / ")],
  ].filter(([, value]) => value);
  if (!rows.length) return "";
  return `<details class="spec-summary"><summary>结构化规格（只读）</summary><div>${rows.map(([label, value]) => `<p><span>${escapeHtml(label)}</span>${escapeHtml(value)}</p>`).join("")}</div></details>`;
}

function visualPromptMeterClass(len) {
  if (len > 180) return "is-over";
  if (len > 0 && len < 110) return "is-warn";
  return "";
}

function shotPromptEditors(task) {
  const locked = task.status === "completed";
  return (task.shots || []).map((shot) => {
    const tagLabel = state.catalog?.shot_tags?.[shot.shot_tag] || shot.shot_tag || "未指定";
    const entityMissing = !shot.entity_id || !shot.shot_tag;
    const promptLen = String(shot.visual_prompt || "").trim().length;
    return `<article class="shot-editor">
    <div class="shot-editor-header"><strong>镜头 ${String(shot.order).padStart(2, "0")}</strong><span>${escapeHtml(shot.id)}</span></div>
    <div class="shot-editor-row">
      <label>知识实体<select data-shot-field="entity_id" data-shot-id="${escapeHtml(shot.id)}"${locked ? " disabled" : ""}>${entityOptions(task.input.city, shot.entity_id)}</select></label>
      <label>镜头意图<select data-shot-field="shot_tag" data-shot-id="${escapeHtml(shot.id)}"${locked ? " disabled" : ""}>${shotTagOptions(shot.shot_tag)}</select></label>
    </div>
    <p class="field-note" data-shot-meta="${escapeHtml(shot.id)}">实体：${escapeHtml(entityListName(shot.entity_id))} · 意图：${escapeHtml(tagLabel)}${entityMissing ? "（请选择实体与意图，再从素材库绑定或上传）" : ""}</p>
    <label>画面描述<textarea data-shot-field="visual_prompt" data-shot-id="${escapeHtml(shot.id)}">${escapeHtml(shot.visual_prompt)}</textarea><small class="field-meter ${visualPromptMeterClass(promptLen)}" data-visual-meter="${escapeHtml(shot.id)}">当前 ${promptLen} 字（建议 110–180 字）</small></label>
    <label>意图锚点（顿号分隔）<input data-shot-field="intent_anchors" data-shot-id="${escapeHtml(shot.id)}" value="${escapeHtml((shot.intent_anchors || []).join("、"))}" /></label>
    <label>本镜回避（顿号分隔）<input data-shot-field="must_avoid" data-shot-id="${escapeHtml(shot.id)}" value="${escapeHtml((shot.must_avoid || []).join("、"))}" /></label>
    <label>素材库绑定<select data-shot-field="library_asset_id" data-shot-id="${escapeHtml(shot.id)}"><option value="">自动选材</option>${libraryAssetOptions(shot, task.input?.visual_usage)}</select></label>
    <details class="spec-summary"><summary>高级画面条件（焦点坐标 / 分镜主体组参考图）</summary><div>
      <div class="shot-editor-row">
        <label>静图焦点 X (0–1)<input type="number" min="0" max="1" step="0.05" placeholder="0.5（留空自动）" data-shot-field="focus_x" data-shot-id="${escapeHtml(shot.id)}" value="${shot.focus_x ?? ""}" /></label>
        <label>静图焦点 Y (0–1)<input type="number" min="0" max="1" step="0.05" placeholder="0.5（留空自动）" data-shot-field="focus_y" data-shot-id="${escapeHtml(shot.id)}" value="${shot.focus_y ?? ""}" /></label>
      </div>
      <div class="shot-editor-row">
        <label>主体组名<input maxlength="80" placeholder="同组镜头共享首帧参考" data-shot-field="subject_group" data-shot-id="${escapeHtml(shot.id)}" value="${escapeHtml(shot.subject_group || "")}" /></label>
        <label>参考图标识<input readonly data-shot-field="subject_reference" data-shot-id="${escapeHtml(shot.id)}" value="${escapeHtml(shot.subject_reference || "")}" placeholder="下方选择文件上传" /></label>
      </div>
      <div class="shot-editor-row">
        <label>上传本镜参考图<input type="file" accept="image/*" data-reference-file /></label>
        <div><small class="field-note" data-ref-status></small><button type="button" class="text-button" data-clear-reference>清除参考图</button></div>
      </div>
    </div></details>
    ${(shot.intent_anchors || []).length ? `<div class="shot-anchors"><span>意图锚点</span>${shot.intent_anchors.map((anchor) => `<em>${escapeHtml(anchor)}</em>`).join("")}</div>` : ""}
    ${composedPromptMarkup(shot)}
    ${specSummaryMarkup(shot)}
  </article>`;
  }).join("");
}

function syncNarrationFields(shotId, value, source) {
  // 镜头旁白是唯一源：同镜头的其他旁白框、字幕和“完整旁白”汇总都跟着走。
  // 程序化赋值不会触发 input 事件，因此不会形成回环。
  const escapedId = CSS.escape(shotId);
  document.querySelectorAll(`[data-shot-field="narration"][data-shot-id="${escapedId}"]`).forEach((field) => {
    if (field !== source && field.value !== value) field.value = value;
  });
  document.querySelectorAll(`[data-shot-field="subtitle"][data-shot-id="${escapedId}"]`).forEach((field) => {
    if (field.value !== value) field.value = value;
  });
  const task = state.activeTask;
  if (!task?.shots) return;
  const shot = task.shots.find((item) => item.id === shotId);
  if (shot) {
    shot.narration = value;
    shot.subtitle = value;
  }
  const aggregate = document.querySelector(".draft-narration");
  if (aggregate) {
    aggregate.value = task.shots
      .map((item) => (item.id === shotId ? value : item.narration))
      .join("");
    task.narration = aggregate.value;
  }
  refreshNarrationMeters(task);
}

function refreshNarrationMeters(task) {
  if (!task?.shots) return;
  const { charsPerSecond, perShot, shotCap } = narrationBudgetInfo(task);
  const note = document.querySelector("#step-narration-capacity");
  if (note) {
    const show = Boolean(perShot && perShot < 5);
    note.hidden = !show;
    note.textContent = show ? `当前每镜约 ${perShot.toFixed(1)} 秒，旁白空间约 ${Math.max(4, shotCap - 2)}–${shotCap} 字。想要更完整的介绍，可加时长或减少镜头数。` : "";
  }
  task.shots.forEach((shot) => {
    const escapedId = CSS.escape(shot.id);
    const narration = document.querySelector(`.shot-editor [data-shot-field="narration"][data-shot-id="${escapedId}"]`)?.value
      ?? document.querySelector(`[data-shot-field="narration"][data-shot-id="${escapedId}"]`)?.value
      ?? shot.narration ?? "";
    const seconds = Number(document.querySelector(`[data-shot-field="duration_sec"][data-shot-id="${escapedId}"]`)?.value ?? shot.duration_sec) || perShot || 3;
    const cap = Math.max(4, Math.floor(seconds * charsPerSecond));
    const len = String(narration).trim().length;
    const meter = document.querySelector(`[data-narration-meter="${escapedId}"]`);
    if (meter) {
      meter.textContent = `当前 ${len} 字 · 建议 ≤ ${cap} 字（按 ${charsPerSecond.toFixed(1)} 字/秒）`;
      meter.classList.toggle("over", len > cap);
    }
  });
}

function bindWizard(task) {
  document.querySelectorAll("[data-wizard-goto]").forEach((button) => {
    button.addEventListener("click", async () => {
      const target = Number(button.dataset.wizardGoto);
      if (target === wizardStepFor(task)) return;
      const editable = ["draft", "edited", "failed"].includes(task.status);
      const hasDraftInputs = Boolean(document.querySelector(".wizard-body [data-input-field], .wizard-body [data-shot-field], .wizard-body .draft-title"));
      const shouldSave = Boolean(state.wizardDirty && editable && hasDraftInputs);
      if (shouldSave && await saveDraft(task.id, { refresh: false, notify: false }) === false) return;
      goToWizardStep(task, target, { afterSave: shouldSave });
    });
  });
  document.querySelectorAll("[data-wizard-next]").forEach((button) => {
    button.addEventListener("click", async () => {
      const next = Number(button.dataset.wizardNext);
      const saved = await saveDraft(task.id, { refresh: false, notify: false });
      if (saved === false) return;
      goToWizardStep(task, next, { afterSave: true });
      showToast(next === 4 ? "已保存，进入 prompt 审核。" : "已保存，进入生成与验收。");
    });
  });
  document.querySelectorAll("[data-brief-restart]").forEach((button) => {
    button.addEventListener("click", () => restartFromBrief(task));
  });
  // 曲目锁定优先于情绪。用户在脚本页改了情绪却仍用旧曲目，会显得这个
  // 选项是假的；显式改情绪就解除锁定，交由情绪重新匹配。
  const mood = document.querySelector('[data-input-field="music_mood"]');
  const track = document.querySelector('[data-input-field="music_track_id"]');
  if (mood) mood.addEventListener("change", () => {
    if (track && track.value) {
      track.value = "";
      showToast("已解除具体曲目锁定，保存后按新情绪重新匹配。");
    }
  });
  const regenerate = document.querySelector("[data-regenerate-detail]");
  if (regenerate) regenerate.addEventListener("click", () => regenerateDetail(task, regenerate));
  document.querySelectorAll("[data-open-archive]").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      showView("projects");
    });
  });
  document.querySelectorAll("[data-browse-music]").forEach((button) => {
    button.addEventListener("click", () => {
      if (typeof openMusicLibrary === "function") openMusicLibrary("draft");
    });
  });
  document.querySelectorAll("[data-clear-music-track]").forEach((button) => {
    button.addEventListener("click", () => {
      if (typeof setPickedMusic === "function") setPickedMusic(null, "draft");
      state.wizardDirty = true;
    });
  });
  const body = document.querySelector(".wizard-body");
  if (body) {
    body.addEventListener("input", (event) => {
      if (event.target?.dataset?.shotField === "visual_prompt") {
        const shotId = event.target.dataset.shotId || "";
        const meter = document.querySelector(`[data-visual-meter="${CSS.escape(shotId)}"]`);
        if (meter) {
          const len = String(event.target.value || "").trim().length;
          meter.textContent = `当前 ${len} 字（建议 110–180 字）`;
          meter.className = `field-meter ${visualPromptMeterClass(len)}`.trim();
        }
      }
      if (["narration", "duration_sec"].includes(event.target?.dataset?.shotField) || ["duration", "voice_engine", "voice"].includes(event.target?.dataset?.inputField)) {
        refreshNarrationMeters(task);
      }
    });
    body.addEventListener("change", (event) => {
      if (event.target?.dataset?.inputField === "music_mood" && typeof setPickedMusic === "function") {
        setPickedMusic(null, "draft");
      }
      if (["entity_id", "shot_tag"].includes(event.target?.dataset?.shotField)) {
        const shotId = event.target.dataset.shotId || "";
        const shot = task.shots?.find((item) => item.id === shotId);
        if (shot) shot[event.target.dataset.shotField] = event.target.value;
        const editor = event.target.closest(".shot-editor");
        const entityId = editor?.querySelector('[data-shot-field="entity_id"]')?.value || shot?.entity_id || "";
        const shotTag = editor?.querySelector('[data-shot-field="shot_tag"]')?.value || shot?.shot_tag || "";
        const meta = document.querySelector(`[data-shot-meta="${CSS.escape(shotId)}"]`);
        if (meta) {
          const tagLabel = state.catalog?.shot_tags?.[shotTag] || shotTag || "未指定";
          const missing = !entityId || !shotTag;
          meta.textContent = `实体：${entityListName(entityId)} · 意图：${tagLabel}${missing ? "（请选择实体与意图，再从素材库绑定或上传）" : ""}`;
        }
      }
      if (["duration", "voice_engine", "voice"].includes(event.target?.dataset?.inputField) || event.target?.dataset?.shotField === "duration_sec") {
        refreshNarrationMeters(task);
      }
    });
  }
}

async function goToWizardStep(task, step, options = {}) {
  if (!wizardStepAvailable(task, step)) return;
  state.wizardStep = step;
  if (options.afterSave) {
    const refreshed = await api(`/api/tasks/${encodeURIComponent(task.id)}`);
    renderTask(refreshed);
  } else {
    renderTask(task);
  }
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function restartFromBrief(task) {
  // 回到表单等于开新任务：清掉地址栏里的旧任务深链，避免刷新又跳回旧任务
  if (window.location.hash) history.replaceState(null, "", window.location.pathname + window.location.search);
  showView("create");
  prefillCreateForm(task.input || {});
  state.activeTask = null;
  state.wizardStep = null;
  $("#active-task").innerHTML = `<p class="empty-state">修改需求后点「生成镜头方向」，会创建一个新任务；旧任务保留在作品档案。</p>`;
  setCreateFormVisible(true);
  showToast("已把当前需求填回表单，提交后会新建任务。");
}

function setCreateFormVisible(visible) {
  const workspace = $("#new-task-workspace");
  if (workspace) workspace.hidden = !visible;
}

function setCreateSelectValue(form, name, rawValue) {
  const field = form.elements[name];
  if (!field || rawValue === undefined || rawValue === null) return;
  const value = String(rawValue);
  const custom = form.querySelector(`[data-custom-for='${name}']`);
  if (field.tagName === "SELECT") {
    const match = Array.from(field.options).find((item) => item.value === value);
    if (match) {
      field.value = value;
      if (custom) { custom.hidden = true; custom.required = false; custom.value = ""; }
    } else if (value && custom && Array.from(field.options).some((item) => item.value === "__custom__")) {
      field.value = "__custom__";
      custom.hidden = false;
      custom.required = true;
      custom.value = value;
    }
  } else {
    field.value = value;
  }
}

function prefillCreateForm(input) {
  const form = $("#create-form");
  if (!form) return;
  setCreateSelectValue(form, "city", input.city);
  updateCityPreview();
  if (form.elements.voice && typeof voiceChoiceOptions === "function") {
    form.elements.voice.innerHTML = voiceChoiceOptions(input.voice || form.elements.voice.value);
  }
  const fields = ["landmark", "theme", "culture", "festival", "audience", "duration", "shot_count",
    "style", "asset_source", "output_resolution", "fps", "voice", "music_mood", "voice_rate",
    "voice_pitch", "voice_volume", "music_volume", "music_ducking", "subject_lock",
    "subject_reference_path", "custom_brief"];
  for (const key of fields) {
    const value = key === "asset_source" && typeof visibleAssetSource === "function"
      ? visibleAssetSource(input[key])
      : input[key];
    setCreateSelectValue(form, key, value);
  }
  const track = input.music_track_id
    ? (state.musicLibrary?.tracks?.find((item) => item.id === input.music_track_id) || { id: input.music_track_id, name: input.music_track_id })
    : null;
  if (typeof setPickedMusic === "function") setPickedMusic(track);
  if (form.elements.include_subtitles) form.elements.include_subtitles.checked = Boolean(input.include_subtitles);
  if (form.elements.include_ai_label) form.elements.include_ai_label.checked = Boolean(input.include_ai_label);
  updateInputMetrics();
  syncCreateVoice();
  updateAssetSourceHint();
}

async function regenerateDetail(task, triggerButton = null) {
  if (regenerateDetail.busy) return;
  if (task.shots?.length && !window.confirm("重新生成全部 prompt 会覆盖当前各镜已手动修改的画面描述与旁白，是否继续？")) return;
  const button = triggerButton || document.querySelector("[data-regenerate-detail]");
  const originalText = button ? button.textContent : "";
  regenerateDetail.busy = true;
  if (button) { button.disabled = true; button.textContent = "正在重新生成…"; }
  try {
    showToast("正在按当前选择重新生成 prompt…");
    const result = await api(`/api/tasks/${encodeURIComponent(task.id)}/detail`, { method: "POST", body: "{}" });
    const refreshed = await api(`/api/tasks/${encodeURIComponent(task.id)}`);
    renderTask(refreshed);
    const problems = result?.gate?.problems || [];
    showToast(problems.length ? `已重新生成，仍有 ${problems.length} 项校验提示` : "已重新生成，校验通过");
  } catch (error) {
    showToast(error.message);
  } finally {
    regenerateDetail.busy = false;
    if (button && button.isConnected) {
      button.disabled = false;
      button.textContent = originalText;
    }
  }
}
