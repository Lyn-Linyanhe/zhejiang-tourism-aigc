const state = {
  catalog: null, systemConfig: null, latestTaskId: null, recentTaskId: null,
  view: "create", taskDetail: false, pollTimer: null, taskRequest: 0,
  projects: [], trashedProjects: [], projectRequest: 0,
  activeTask: null,
  libraryAssets: [], publicationLibraryAssets: [], libraryRequest: 0, musicLibrary: null,
  candidateSelection: null,
  pendingScroll: null,
  wizardTaskId: null,
  wizardStep: null,
  wizardDirty: false,
};
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.message || payload.error || `Request failed: ${response.status}`);
  return payload;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

let toastTimer = null;
function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove("show"), 3600);
}

function choiceOptions(values, selected) {
  return [...new Set([...values, ...(selected ? [selected] : [])])].map(value => `<option value="${escapeHtml(value)}" ${value === selected ? "selected" : ""}>${escapeHtml(value)}</option>`).join("");
}

function fillChoice(name, values, fallback = "", optional = false, allowCustom = true) {
  const field = $(`#create-form [name='${name}']`);
  const current = field.value || fallback;
  const customOption = allowCustom ? '<option value="__custom__">自定义…</option>' : "";
  field.innerHTML = (optional ? '<option value="">未指定</option>' : "") + choiceOptions(values, current === "__custom__" ? "" : current) + customOption;
  field.value = current;
}

function createChoiceValue(name) {
  const field = $(`#create-form [name='${name}']`);
  if (field.value !== "__custom__") return field.value;
  // 风格与背景音乐只允许固定选项，没有自定义输入框；这里兜住旧缓存或手改 DOM 的情况。
  const custom = $(`[data-custom-for='${name}']`);
  return custom ? custom.value.trim() : field.value;
}

function voiceChoiceOptions(selected) {
  const groups = state.catalog?.voice_groups || [];
  const known = new Set();
  const blocks = groups.map((group) => {
    const voices = Object.keys(group.voices || {});
    voices.forEach((voice) => known.add(voice));
    return `<optgroup label="${escapeHtml(group.label)}">${voices.map((voice) =>
      `<option value="${escapeHtml(voice)}" data-engine="${escapeHtml(group.engine)}" ${voice === selected ? "selected" : ""}>${escapeHtml(voice)}</option>`).join("")}</optgroup>`;
  });
  if (!groups.length) {
    // 兼容旧缓存/离线桩：目录没下发 voice_groups 时，退回按音色池分组，
    // 至少让 Seed / MiniMax 的音色还能选到，而不是只剩 Edge。
    [["seed", "豆包 Seed-TTS", state.catalog?.seed_voices],
     ["minimax", "MiniMax 自然语音", state.catalog?.minimax_voices]].forEach(([engine, label, voices]) => {
      const names = Object.keys(voices || {});
      if (!names.length) return;
      names.forEach((voice) => known.add(voice));
      blocks.push(`<optgroup label="${escapeHtml(label)}">${names.map((voice) =>
        `<option value="${escapeHtml(voice)}" data-engine="${engine}" ${voice === selected ? "selected" : ""}>${escapeHtml(voice)}</option>`).join("")}</optgroup>`);
    });
  }
  const bank = Object.entries(state.catalog?.bank_voices || {});
  bank.forEach(([voice]) => known.add(voice));
  if (bank.length) {
    blocks.push(`<optgroup label="服务端声库">${bank.map(([voice, label]) =>
      `<option value="${escapeHtml(voice)}" data-engine="voicebank" ${voice === selected ? "selected" : ""}>${escapeHtml(label)}</option>`).join("")}</optgroup>`);
  }
  const edge = (state.catalog?.voices || ["晓晓·温暖女声", "无配音"]).filter((voice) => voice !== "无配音");
  edge.forEach((voice) => known.add(voice));
  blocks.push(`<optgroup label="Edge 神经音色">${edge.map((voice) =>
    `<option value="${escapeHtml(voice)}" data-engine="edge" ${voice === selected ? "selected" : ""}>${escapeHtml(voice)}</option>`).join("")}</optgroup>`);
  const tail = [
    { voice: "Windows 系统语音", label: "Windows 系统语音（本地）", engine: "windows" },
    { voice: "上传配音音频", label: "上传配音音频（按镜头绑定）", engine: "upload" },
    { voice: "无配音", label: "无配音", engine: "configured" },
  ];
  // 旧任务里的音色可能已从目录移除：保留一条原值，避免下拉回到第一项。
  if (selected === "请选择新音色") tail.push({ voice: selected, label: selected, engine: "reselect" });
  if (selected && !known.has(selected) && !tail.some((item) => item.voice === selected)) {
    tail.push({ voice: selected, label: selected, engine: "configured" });
  }
  blocks.push(tail.map((item) =>
    `<option value="${escapeHtml(item.voice)}" data-engine="${item.engine}" ${item.voice === selected ? "selected" : ""}>${escapeHtml(item.label)}</option>`).join(""));
  return blocks.join("");
}

function syncCreateVoice() {
  const form = $("#create-form");
  const select = form.elements.voice;
  const engine = select.selectedOptions[0]?.dataset.engine || "configured";
  const silent = select.value === "无配音";
  // 只有能真正处理音高的引擎才开放输入；豆包/Qwen/可灵的上游协议不收
  // 赫兹偏移，留着可调就是假选项。
  form.elements.voice_pitch.disabled = silent || !["edge", "minimax", "minimax-turbo", "mimo"].includes(engine);
  form.elements.voice_rate.disabled = silent;
  form.elements.voice_volume.disabled = silent;
  const engineGroup = (state.catalog?.voice_groups || []).find((group) => group.engine === engine);
  $("#create-voice-note").textContent = engine === "seed"
    ? `豆包 Seed-TTS 语音（${state.catalog?.seed_model || "seed-tts-2.0"}）：已设为默认配音，支持语速调校，可点「试听」先听音色。`
    : engineGroup
    ? `${engineGroup.label}：句间呼吸和语气由声学模型生成；可先试听，再调语速。`
    : engine === "voicebank" ? "使用服务端配置的声库音色，可点「试听」先听音色。"
    : engine === "upload" ? "生成脚本后，在配音工作台按镜头上传音频。"
    : engine === "windows" ? "使用本机系统语音。"
    : silent ? "仅保留画面和所选背景音乐。"
    : "联网神经音色，可点「试听」先听音色，再调语速。";
  const previewButton = $("#preview-voice");
  if (previewButton) {
    const unsupported = silent || engine === "upload";
    previewButton.disabled = unsupported || createVoicePreviewBusy;
    previewButton.title = silent ? "当前选择无配音"
      : engine === "upload" ? "上传配音需在生成脚本后按镜头绑定"
      : "按当前音色和语速合成一段短试听";
  }
}

let createVoicePreview = null;
let createVoicePreviewBusy = false;
let createVoicePreviewRevision = 0;

function stopCreateVoicePreview() {
  createVoicePreviewRevision++;
  if (createVoicePreview) {
    createVoicePreview.pause();
    createVoicePreview.removeAttribute("src");
    createVoicePreview.load();
  }
  const button = $("#preview-voice");
  if (button && !createVoicePreviewBusy) button.textContent = "试听";
}

async function previewCreateVoice() {
  const form = $("#create-form");
  const button = $("#preview-voice");
  if (!form || !button) return;
  if (createVoicePreview && !createVoicePreview.paused) {
    stopCreateVoicePreview();
    return;
  }
  if (createVoicePreviewBusy) return;
  const select = form.elements.voice;
  const voice = select.value;
  const engine = select.selectedOptions[0]?.dataset.engine || "configured";
  if (voice === "无配音") { showToast("当前选择无配音，请先选择音色。"); return; }
  if (voice === "上传配音音频" || engine === "upload") {
    showToast("上传配音音频需要在生成脚本后按镜头绑定，无法提前试听。");
    return;
  }
  createVoicePreviewBusy = true;
  const revision = ++createVoicePreviewRevision;
  button.disabled = true;
  button.textContent = "合成中…";
  try {
    const result = await api("/api/voice-sample", {
      method: "POST",
      body: JSON.stringify({
        voice,
        voice_engine: engine,
        voice_rate: Number(form.elements.voice_rate.value) || 1,
        voice_pitch: Number(form.elements.voice_pitch.value) || 0,
      }),
    });
    if (revision !== createVoicePreviewRevision) return;
    if (!createVoicePreview) {
      createVoicePreview = new Audio();
      createVoicePreview.addEventListener("ended", () => { button.textContent = "试听"; });
      createVoicePreview.addEventListener("pause", () => { if (!createVoicePreviewBusy) button.textContent = "试听"; });
      createVoicePreview.addEventListener("error", () => { button.textContent = "试听"; showToast("试听音频加载失败，请重试。"); });
    }
    createVoicePreview.src = result.audio_url;
    await createVoicePreview.play();
    button.textContent = "停止";
    if (result.warnings?.length) showToast(result.warnings[0]);
  } catch (error) {
    button.textContent = "试听";
    showToast(`试听失败：${error.message}`);
  } finally {
    createVoicePreviewBusy = false;
    button.disabled = false;
    if (revision !== createVoicePreviewRevision || !createVoicePreview || createVoicePreview.paused) {
      button.textContent = "试听";
    }
  }
}


function updateCityPreview() {
  const city = createChoiceValue("city");
  const data = state.catalog?.cities.find((item) => item.name === city);
  if (!data) {
    $("#city-preview").innerHTML = `<div class="preview-city">${escapeHtml(city || "自定义城市")}</div><div class="preview-landmark">可自行填写地标与文化线索</div>`;
    return;
  }
  const landmarks = [data.landmark, ...data.aliases];
  if ($("#landmark").value !== "__custom__" && !landmarks.includes($("#landmark").value)) $("#landmark").value = "";
  fillChoice("landmark", landmarks, data.landmark, true);
  $("#city-preview").innerHTML = `<div class="preview-city">${escapeHtml(data.name)}</div><div class="preview-landmark">${escapeHtml(data.landmark)} / ${escapeHtml(data.culture)}</div>`;
  $("#city-preview").style.background = `linear-gradient(145deg, ${data.color}, #274a51)`;
}

function updateInputMetrics() {
  const form = $("#create-form");
  if (!form) return;
  $("#metric-shots").textContent = form.elements.shot_count.value === "0" ? "自动" : form.elements.shot_count.value;
  $("#metric-resolution").textContent = form.elements.output_resolution.value === "1920x1080" ? "16:9" : form.elements.output_resolution.value === "1080x1080" ? "1:1" : "9:16";
}

async function loadCatalog() {
  state.catalog = await api("/api/catalog");
  fillChoice("city", state.catalog.cities.map(item => item.name), "杭州");
  fillChoice("festival", state.catalog.festivals, "", true);
  fillChoice("audience", state.catalog.audiences, "", true);
  // 风格与背景音乐必须是曲库/知识库认识的标准值，不给「自定义…」，
  // 否则手填「国风」这类词会导致选曲失败。
  fillChoice("style", state.catalog.styles, "诗意纪实", false, false);
  const voiceSelect = $("#create-form [name='voice']");
  const initialVoice = voiceSelect.dataset.userPicked ? voiceSelect.value : (state.catalog.default_voice || voiceSelect.value);
  voiceSelect.innerHTML = voiceChoiceOptions(initialVoice);
  fillChoice("music_mood", state.catalog.music_moods, "无音乐", false, false);
  fillChoice("culture", state.catalog.cities.flatMap(item => item.culture.split("、")), "", true);
  $$("[data-custom-for]").forEach(custom => {
    const field = $(`#create-form [name='${custom.dataset.customFor}']`);
    custom.setAttribute("aria-label", `自定义${field.closest("label").firstChild.textContent.trim()}`);
    field.addEventListener("change", () => {
      custom.hidden = field.value !== "__custom__";
      custom.required = !custom.hidden;
      if (!custom.hidden) custom.focus();
    });
  });
  $("#city").addEventListener("input", updateCityPreview);
  $("[data-custom-for='city']").addEventListener("input", updateCityPreview);
  voiceSelect.addEventListener("change", () => {
    voiceSelect.dataset.userPicked = "1";
    stopCreateVoicePreview();
    syncCreateVoice();
  });
  ["voice_rate", "voice_pitch"].forEach((name) => {
    const input = $("#create-form [name='" + name + "']");
    if (input) input.addEventListener("input", stopCreateVoicePreview);
  });
  $("#preview-voice")?.addEventListener("click", (event) => {
    // 按钮在 <label> 里，阻止默认行为，避免点试听时顺带展开下拉。
    event.preventDefault();
    previewCreateVoice();
  });
  // 时长是自由输入，快捷档只是把常用值填进去，不锁死选项。
  $$("[data-duration-preset]").forEach((button) => {
    button.addEventListener("click", () => {
      const input = $("#create-form [name='duration']");
      if (!input) return;
      input.value = button.dataset.durationPreset;
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });
  $("#create-form").addEventListener("input", updateInputMetrics);
  updateCityPreview();
  updateInputMetrics();
  syncCreateVoice();
}

function formData() {
  const form = $("#create-form");
  const data = Object.fromEntries(new FormData(form).entries());
  $$("#create-form [data-custom-for]").forEach(field => { data[field.dataset.customFor] = createChoiceValue(field.dataset.customFor); });
  data.voice_engine = form.elements.voice.selectedOptions[0]?.dataset.engine || "configured";
  for (const key of ["duration", "shot_count", "fps"]) data[key] = Number(data[key]);
  for (const key of ["voice_rate", "voice_pitch", "voice_volume", "music_volume"]) data[key] = Number(form.elements[key].value);
  data.include_ai_label = form.elements.include_ai_label.checked;
  data.include_subtitles = form.elements.include_subtitles.checked;
  return data;
}

// —— 阶段切换自动定位 ——
// 用户点「生成」后，新内容在页面下方，不滚动就等于"点了没反应"。
// 下次 renderTask 完成时按 pendingScroll 定位并短暂高亮目标区块。
const SCROLL_TARGETS = {
  candidates: ".candidate-block",
  draft: ".wizard-body",
  detailGate: ".detail-gate",
  video: ".result-video",
  task: "#task-panel",
};
function requestScroll(target) { state.pendingScroll = target || null; }
function applyPendingScroll() {
  const target = state.pendingScroll;
  state.pendingScroll = null;
  const selector = SCROLL_TARGETS[target];
  if (!selector) return;
  const element = $(selector);
  if (!element) return;
  element.scrollIntoView({ behavior: "smooth", block: "start" });
  element.classList.add("flash-focus");
  window.setTimeout(() => element.classList.remove("flash-focus"), 1400);
}

function stageMarkup(task) {
  const pipeline = state.systemConfig?.pipeline || [
    { name: "scripting", label: "脚本" }, { name: "prompt_refine", label: "画面精修" },
    { name: "storyboard", label: "分镜" }, { name: "audio", label: "配音" },
    { name: "assets", label: "画面" }, { name: "rendering", label: "渲染" }, { name: "review", label: "审核" },
  ];
  const completed = task.status === "completed";
  const currentIndex = completed ? pipeline.length : task.stage === "preview" ? 2 : pipeline.findIndex((item) => item.name === task.stage);
  return pipeline.map((item, index) => {
    const isDone = completed || index < currentIndex;
    const isActive = !completed && item.name === task.stage;
    return `<div class="pipeline-step ${isDone ? "done" : ""} ${isActive ? "active" : ""}"><b>${String(index + 1).padStart(2, "0")}</b>${escapeHtml(item.label)}</div>`;
  }).join("");
}

const ONLINE_ASSET_SOURCES = new Set(["pixabay", "pexels", "stock"]);
const ASSET_ALIASES = {
  pixabay: "stock", pexels: "stock", library: "local-library",
  ai: "ai-video", cloud: "ai-video", "cloud-i2v": "ai-video",
  "cloud-t2i": "ai-image", "cloud-t2v": "ai-t2v",
};

function visibleAssetSource(source) {
  return ASSET_ALIASES[source] || source;
}

function assetProviderOptions(source) {
  const providers = state.systemConfig?.providers?.asset || [
    { name: "local-library", label: "本地素材库", available: true },
    { name: "upload", label: "逐镜头上传", available: true },
    { name: "stock", label: "在线素材", available: true },
    { name: "pexels", label: "Pexels 视频优先素材", available: true },
    { name: "offline", label: "技术测试场景图", available: true },
  ];
  const selected = visibleAssetSource(source);
  const stock = {name: "stock", label: "在线素材", available: providers.some(item => ONLINE_ASSET_SOURCES.has(item.name) && item.available)};
  const options = [{name: "configured", label: "使用服务端配置", available: true}];
  for (const item of providers) {
    if (!ONLINE_ASSET_SOURCES.has(item.name)) options.push(item);
    else if (!options.includes(stock)) options.push(stock);
  }
  return options.map(({name, label, available}) =>
    `<option value="${escapeHtml(name)}"${name === selected ? " selected" : ""}${available ? "" : " disabled"}>${escapeHtml(label)}${available ? "" : "（未配置）"}</option>`
  ).join("");
}

// 只有"逐镜头上传"这条来源会去读用户传的文件。AI 生成、素材库、Pexels 都不读，
// 把上传框一直摆在那里只会让人以为传了就会被用上。
function sourceNeedsUpload(source) {
  const value = String(source || "").trim();
  if (value === "upload") return true;
  if (value === "configured") return String(state.systemConfig?.selected?.asset || "") === "upload";
  return false;
}

// 来源说明直接取后端注册表里的 description，不再手写一份必然过期的文案。
function describeSource(source) {
  if (source === "configured") {
    return `跟随服务端 .env 的 ASSET_PROVIDER，当前解析为 ${state.systemConfig?.selected?.asset || "未配置"}。`;
  }
  const providers = state.systemConfig?.providers?.asset || [];
  const resolved = visibleAssetSource(source);
  return providers.find((item) => item.name === source || item.name === resolved)?.description || "";
}

// 当前草稿里某个参数的值。跨步骤切换时，未渲染在本步的字段回退到任务已存值。
function draftFieldValue(name) {
  const field = $(`.wizard-body [data-input-field="${name}"]`);
  if (field) return field.dataset.savedSource || field.value || "";
  const saved = state.activeTask?.input?.[name];
  return saved == null ? "" : String(saved);
}

// 哪些附加上传面板该出现。三个面板各自绑定一条规则，规则之外一律不显示——
// 显示了也用不上（无配音时上传的配音片段会被直接跳过，无音乐时上传的音乐同理）。
function attachVisibility() {
  return {
    "asset-upload": sourceNeedsUpload(draftFieldValue("asset_source")),
    "voice-upload": draftFieldValue("voice") !== "无配音",
    "music-upload": draftFieldValue("music_mood") !== "无音乐",
  };
}

function syncAttachPanels() {
  const publication = draftFieldValue("visual_usage") === "publication";
  const source = $('.wizard-body [data-input-field="asset_source"]');
  if (source) {
    if (publication) {
      source.value = "local-library";
      delete source.dataset.savedSource;
    }
    source.disabled = publication;
  }
  const visible = attachVisibility();
  $$(".wizard-body [data-when]").forEach((panel) => {
    panel.classList.toggle("is-hidden", !visible[panel.dataset.when]);
  });
  const note = $("#source-note");
  if (note) note.textContent = describeSource(draftFieldValue("asset_source"));
}

const ASSET_KEY_HINTS = {
  "ai-image": "IMAGE_API_KEY / IMAGE_BASE_URL / IMAGE_MODEL",
  "ai-video": "VIDEO_API_KEY / VIDEO_BASE_URL / VIDEO_MODEL（图生视频还要 IMAGE_* 出首帧）",
  "ai-t2v": "VIDEO_API_KEY / VIDEO_BASE_URL / VIDEO_MODEL",
  "ai": "VIDEO_API_KEY / IMAGE_API_KEY",
  "cloud": "VIDEO_API_KEY / IMAGE_API_KEY",
  "cloud-i2v": "VIDEO_API_KEY / IMAGE_API_KEY",
  "cloud-t2i": "IMAGE_API_KEY",
  "cloud-t2v": "VIDEO_API_KEY",
  stock: "PEXELS_API_KEY 或 PIXABAY_API_KEY",
  pexels: "PEXELS_API_KEY",
  pixabay: "PIXABAY_API_KEY",
};

function updateAssetSourceHint() {
  const select = $('#create-form [name="asset_source"]');
  const hint = $("#asset-source-hint");
  if (!select || !hint) return;
  const providers = state.systemConfig?.providers?.asset || [];
  const entry = providers.find((item) => item.name === select.value || (ASSET_ALIASES[select.value] && item.name === ASSET_ALIASES[select.value]));
  if (!entry || entry.available) { hint.textContent = ""; return; }
  const keys = ASSET_KEY_HINTS[select.value] || ASSET_KEY_HINTS[entry.name] || "对应的 API KEY";
  hint.textContent = `该来源未配置：需要 ${keys}。到「系统与配置 → API 和 KEY 管理」填写后即可用。`;
}

async function loadSystemConfig() {
  state.systemConfig = await api("/api/config");
  const selected = state.systemConfig.selected || {};
  $("#metric-provider").textContent = selected.llm || "未配置";
  const assetSelect = $('#create-form [name="asset_source"]');
  if (assetSelect) {
    assetSelect.innerHTML = assetProviderOptions(assetSelect.value || "configured");
    if (assetSelect.selectedOptions[0]?.disabled) assetSelect.value = "configured";
    updateAssetSourceHint();
    if (!assetSelect.dataset.hintBound) {
      assetSelect.addEventListener("change", updateAssetSourceHint);
      assetSelect.dataset.hintBound = "1";
    }
  }
  const pipeline = $("#system-pipeline");
  if (pipeline) pipeline.innerHTML = state.systemConfig.pipeline.map((item) => `<div><b>${String(item.order).padStart(2, "0")}</b><span>${escapeHtml(item.label)}</span><small>${escapeHtml(item.name)}</small></div>`).join("");
  const grid = $("#provider-registry");
  if (grid) grid.innerHTML = Object.entries(state.systemConfig.providers).map(([slot, providers]) => `<article><span class="section-index">${escapeHtml(slot.toUpperCase())}</span><h3>${escapeHtml(selected[slot] || "按任务选择")}</h3><div class="provider-list">${providers.map((item) => `<div class="provider-row"><i class="provider-state ${item.available ? "ready" : ""}"></i><span><strong>${escapeHtml(item.label)}</strong><small>${escapeHtml(item.name)} · ${item.available ? "可用" : "未配置"}</small></span></div>`).join("")}</div></article>`).join("");
}

let providerSettings = null;
let providerSettingsLoading = false;

function setProviderSettingsStatus(message, error = false) {
  const status = $("#provider-settings-status");
  status.textContent = message;
  status.classList.toggle("provider-settings-error", error);
}

function providerField(field) {
  const name = escapeHtml(field.name);
  const disabled = field.locked ? " disabled" : "";
  const attrs = `data-provider-field="${name}"${disabled}`;
  const hint = field.locked ? "从进程环境读取"
    : field.kind === "password" ? field.configured ? "已配置" : "尚未配置" : "";
  const caption = `<span class="provider-field-label">${escapeHtml(field.label)}${hint ? `<small>${hint}</small>` : ""}</span>`;
  if (field.kind === "password") {
    const placeholder = field.configured ? "留空以保留" : "粘贴服务商提供的 KEY";
    return `<div class="provider-secret-field">
      <label for="provider-${name}">${caption}</label>
      <div class="provider-secret-control">
        <input id="provider-${name}" type="password" ${attrs} placeholder="${placeholder}" autocomplete="new-password" spellcheck="false" autocapitalize="none" />
        <button type="button" class="text-button" data-show-provider-key="${name}" aria-controls="provider-${name}" aria-pressed="false" aria-label="显示 ${name}">显示</button>
      </div>
    </div>`;
  }
  const value = escapeHtml(field.value ?? "");
  let control;
  if (field.kind === "catalog") {
    control = `<textarea ${attrs} rows="2" spellcheck="false">${value}</textarea>`;
  } else if (field.kind === "select") {
    const choices = [...new Set([...field.choices, field.value])];
    control = `<select ${attrs}>${choiceOptions(choices, field.value)}</select>`;
  } else {
    control = `<input type="${field.kind}" ${attrs} autocomplete="off" value="${value}" spellcheck="false" autocapitalize="none" />`;
  }
  return `<label>${caption}${control}</label>`;
}

function renderProviderSettings(config) {
  providerSettings = config;
  $("#provider-settings-fields").innerHTML = config.groups.map(group => `<fieldset>
    <legend>${escapeHtml(group.title)}</legend>
    ${group.fields.map(providerField).join("")}
    ${group.title === "豆包 Seed-TTS 语音" ? '<p class="section-note">默认采用实测可用的 seed-tts-2.0；TokenDance 网关给 seed-tts-3.0 开放端点后可直接在此切换模型。</p>' : ""}
    ${group.title === "Pixabay" ? '<p class="section-note">使用 Pixabay 官方 API。</p>' : ""}
  </fieldset>`).join("");
  for (const field of config.groups.flatMap(group => group.fields)) {
    if (field.kind === "password") $(`#provider-${field.name}`).value = field.value || "";
  }
  const note = $("#provider-settings-note");
  note.textContent = config.local_speech ? "配音声库当前连接本机 Windows 语音接口，也可以填写第三方兼容 TTS 地址。" : "";
  note.hidden = !config.local_speech;
}

function readCurrentProviderSettings() {
  return api("/api/provider-settings/current", {method: "POST", body: "{}"});
}

function setProviderKeyVisibility(button, visible) {
  const name = button.dataset.showProviderKey;
  $(`#provider-${name}`).type = visible ? "text" : "password";
  button.textContent = visible ? "隐藏" : "显示";
  button.setAttribute("aria-pressed", String(visible));
  button.setAttribute("aria-label", `${button.textContent} ${name}`);
}

async function loadProviderSettings() {
  if (providerSettings || providerSettingsLoading) return;
  providerSettingsLoading = true;
  try {
    renderProviderSettings(await readCurrentProviderSettings());
    $("#provider-settings-save").disabled = false;
    setProviderSettingsStatus("");
  } catch (error) {
    setProviderSettingsStatus(error.message, true);
  } finally {
    providerSettingsLoading = false;
  }
}

async function saveProviderSettings(event) {
  event.preventDefault();
  const button = $("#provider-settings-save");
  if (!providerSettings || button.disabled) return;
  const updates = {};
  for (const field of providerSettings.groups.flatMap(group => group.fields)) {
    if (field.locked) continue;
    const control = $(`[data-provider-field="${field.name}"]`);
    const value = control.value.trim();
    const changed = value !== (field.value ?? "");
    if (field.kind === "password" ? value && (changed || control.dataset.keyEdited) : changed) {
      updates[field.name] = value;
    }
  }
  if (!Object.keys(updates).length) {
    setProviderSettingsStatus("配置没有变化。");
    return;
  }
  button.disabled = true;
  const controls = $$("#provider-settings-fields [data-provider-field]:not(:disabled)");
  controls.forEach(input => { input.disabled = true; });
  setProviderSettingsStatus("正在保存…");
  try {
    await api("/api/provider-settings", {method: "POST", body: JSON.stringify(updates)});
    setProviderSettingsStatus("配置已保存并应用。");
    try {
      renderProviderSettings(await readCurrentProviderSettings());
      await loadSystemConfig();
      state.catalog = await api("/api/catalog");
      const voice = $("#create-form [name='voice']");
      const nextVoice = voice.dataset.userPicked ? voice.value : (state.catalog.default_voice || voice.value);
      voice.innerHTML = voiceChoiceOptions(nextVoice);
      syncCreateVoice();
      if (state.activeTask && wizardStepFor(state.activeTask) === 3 && !state.wizardDirty) {
        renderTask(state.activeTask);
      }
      const health = await api("/api/health");
      $("#provider-chip").textContent = `${health.provider} / ${health.model}`;
    } catch {
      setProviderSettingsStatus("配置已应用。刷新页面可重新读取服务状态。");
    }
  } catch (error) {
    setProviderSettingsStatus(error.message, true);
  } finally {
    controls.forEach(input => { input.disabled = false; });
    button.disabled = false;
  }
}

function setMusicLibraryStatus(message, error = false) {
  const status = $("#music-library-status");
  status.textContent = message;
  status.classList.toggle("provider-settings-error", error);
}

async function loadSystemMusicLibrary() {
  try {
    const {items, max_bytes} = await api("/api/music-library");
    $("#library-audio-file").dataset.maxBytes = max_bytes;
    $("#music-library-count").textContent = items.length;
    $("#music-library-list").innerHTML = items.map(track => `<li>
      <strong>${escapeHtml(track.title)}</strong>
      <span>${escapeHtml(track.moods.join("、"))} · ${escapeHtml(track.styles.join("、"))}</span>
      <small>${escapeHtml(track.author)} · ${escapeHtml(track.license)} · ${escapeHtml(track.usage_scope)}</small>
    </li>`).join("") || "<li>曲库还没有可用曲目。</li>";
  } catch (error) {
    setMusicLibraryStatus(error.message, true);
  }
}

async function saveMusicLibraryTrack(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const button = $("#music-library-import");
  if (button.disabled) return;
  const input = $("#library-audio-file");
  const file = input.files[0];
  if (!file) return;
  const maxBytes = Number(input.dataset.maxBytes) || 25 * 1024 * 1024;
  if (file.size > maxBytes) {
    setMusicLibraryStatus("曲库单个音频文件最大为 25 MB。", true);
    return;
  }
  const values = Object.fromEntries(new FormData(form).entries());
  button.disabled = true;
  setMusicLibraryStatus("正在验证并导入…");
  try {
    const track = await api("/api/music-library", {
      method: "POST",
      body: JSON.stringify({...values, name:file.name, data_base64:await readFileAsDataUrl(file)}),
    });
    form.reset();
    setMusicLibraryStatus(`已导入《${track.title}》。`);
    $(".music-library-items").open = true;
    state.musicLibrary = null;
    await loadSystemMusicLibrary();
    loadMusicLibrary().then((library) => updateMusicCountBadges(library.total)).catch(() => {});
    loadSystemConfig().catch(() => {});
  } catch (error) {
    setMusicLibraryStatus(error.message, true);
  } finally {
    button.disabled = false;
  }
}

// 上传面板共用的一套结构。镜头下拉是每个面板自己的（配音面板不能依赖素材面板的
// #upload-shot —— AI 生成时那个面板整个不渲染，共用会让配音上传直接失效）。
function attachPanel(kind, task, head, sub, controls) {
  return `<div class="attach-panel" data-when="${kind}">
    <div class="attach-head"><strong>${head}</strong><small>${sub}</small></div>
    <div class="attach-row">${controls}</div>
  </div>`;
}

function shotOptions(task) {
  return (task.shots || []).map((shot) => `<option value="${escapeHtml(shot.id)}">镜头 ${String(shot.order).padStart(2, "0")}</option>`).join("");
}

function assetAttachPanel(task) {
  return attachPanel(
    "asset-upload",
    task,
    "逐镜头上传素材",
    "每个镜头都要有图片或视频，缺一个就会在生成时报错。",
    `<label>绑定到镜头<select id="upload-shot">${shotOptions(task)}</select></label>
     <label>选择文件<input id="asset-file" type="file" accept="image/*,video/*" /></label>
     <label>来源链接<input id="asset-source-url" type="url" maxlength="500" /></label>
     <label>作者<input id="asset-author" maxlength="500" /></label>
     <label>授权方 / 发布方<input id="asset-grantor" maxlength="500" /></label>
     <label>授权条款<input id="asset-license" maxlength="500" /></label>
     <label>使用范围<input id="asset-scope" maxlength="500" /></label>
     <label>许可证据 / 授权凭证<input id="asset-authorization-ref" maxlength="500" /></label>
     <button id="upload-asset" data-upload-task="${escapeHtml(task.id)}">上传素材</button>`
  );
}

function voiceAttachPanel(task) {
  return attachPanel(
    "voice-upload",
    task,
    "上传配音音频",
    "选择镜头并上传录音或已制作的配音。上传模式需每镜绑定；使用合成声库时，仅覆盖已绑定的镜头。",
    `<label>绑定到镜头<select id="voice-shot">${shotOptions(task)}</select></label>
     <label>选择音频<input id="voice-file" type="file" accept="audio/*" /></label>
     <button data-upload-audio="voice" data-upload-task="${escapeHtml(task.id)}">上传配音</button>`
  );
}

function musicAttachPanel(task) {
  return attachPanel(
    "music-upload",
    task,
    "上传授权音乐",
    "上传后覆盖曲库里随机选中的那一首，授权信息会随成片存档。",
    `<label>授权说明<input id="music-license" placeholder="授权协议或许可来源" /></label>
     <label>作者<input id="music-author" placeholder="音乐作者" /></label>
     <label>使用范围<input id="music-scope" placeholder="留空按完整授权记录" /></label>
     <label>授权凭证编号或链接<input id="music-authorization-ref" maxlength="200" /></label>
     <label>选择音频<input id="music-file" type="file" accept="audio/*" /></label>
     <button data-upload-audio="music" data-upload-task="${escapeHtml(task.id)}">上传音乐</button>`
  );
}

// 审核面板按"你要决定什么"分三段，附加上传紧跟它所属的那段，而不是垫在整块分镜
// 编辑器之后。素材来源是决定后面出现什么的关键选择，单独提到第一段的最前面。
function shotTagOptions(selected) {
  const tags = Object.entries(state.catalog?.shot_tags || {wide:"地点全景", detail:"建筑或器物细节", process:"工艺过程", performance:"人物或演出", ambient:"环境空镜"});
  return `<option value="">未指定</option>${tags.map(([value, label]) => `<option value="${value}" ${value === selected ? "selected" : ""}>${escapeHtml(label)}</option>`).join("")}`;
}

function entityOptions(city, selected) {
  const items = (state.catalog?.entities || []).filter(item => !city || item.city === String(city).replace(/市$/, ""));
  return `<option value="">自动识别</option>${items.map(item => `<option value="${escapeHtml(item.id)}" ${item.id === selected ? "selected" : ""}>${escapeHtml(item.name)} / ${escapeHtml(item.type)}</option>`).join("")}`;
}

function libraryStatus(asset) {
  const labels = {pending:"待审核", approved:"已通过", rejected:"已驳回"};
  return `${labels[asset.review_status] || "待审核"} / 授权${labels[asset.license_status] || "待审核"}`;
}

async function loadLibraryAssets(filters = {}) {
  const params = new URLSearchParams({ type: "", usage: "preview", ...filters });
  const data = await api(`/api/library/assets?${params.toString()}`);
  return data.items || [];
}

function libraryAssetOptions(shot, usage = draftFieldValue("visual_usage") || state.activeTask?.input?.visual_usage) {
  const assets = usage === "publication"
    ? state.publicationLibraryAssets
    : state.libraryAssets.filter(asset => asset.review_status !== "rejected");
  const entityId = shot.entity_id || "";
  const shotTag = shot.shot_tag || "";
  if (!entityId || !shotTag) return "";
  const options = assets.filter(asset => asset.entity_id === entityId && (asset.shot_tags || []).includes(shotTag));
  const bound = shot.library_asset_id;
  const missing = bound && !options.some(asset => asset.id === bound)
    ? `<option value="${escapeHtml(bound)}" selected>已绑定素材（正在核对可用状态）</option>` : "";
  return missing + options.map(asset => `<option value="${escapeHtml(asset.id)}" ${asset.id === bound ? "selected" : ""}>${escapeHtml(asset.name)} / ${escapeHtml(libraryStatus(asset))}</option>`).join("");
}

function libraryPanelMarkup(task) {
  const entityList = (state.catalog?.entities || []).filter(item => item.city === String(task.input.city || "").replace(/市$/, ""));
  const entities = `<option value="">未关联实体</option>${entityList.map(item => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.name)}</option>`).join("")}`;
  const tags = Object.entries(state.catalog?.shot_tags || {wide:"地点全景", detail:"建筑或器物细节", process:"工艺过程", performance:"人物或演出", ambient:"环境空镜"});
  const tagOptions = `<option value="">未指定意图</option>${tags.map(([key,label]) => `<option value="${key}">${escapeHtml(label)}</option>`).join("")}`;
  return `<section class="review-block library-panel" id="library-assets-panel">
    <div class="review-block-head"><span class="section-index">05 / 素材库</span><h5>实体素材与授权审核</h5></div>
    <p class="section-note">新上传素材默认为待审核和仅预览。授权证据、来源和有效期核实后，再单独审核通过。</p>
    <div class="library-filter-grid">
      <label>筛选实体<select id="library-filter-entity"><option value="">全部实体</option>${entityList.map(item => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.name)}</option>`).join("")}</select></label>
      <label>筛选镜头意图<select id="library-filter-tag">${tagOptions}</select></label>
      <label>审核状态<select id="library-filter-status"><option value="">全部状态</option><option value="pending">待审核</option><option value="approved">已通过</option><option value="rejected">已驳回</option></select></label>
    </div>
    <div class="library-upload-form">
      <div class="library-upload-heading"><strong>加入素材库</strong><span>图片或短视频，单文件不超过 20 MB</span></div>
      <div class="library-edit-grid">
        <label>文件<input id="library-file" type="file" accept="image/*,video/mp4,video/quicktime,video/webm" /></label>
        <label>知识实体<select id="library-upload-entity">${entities}</select></label>
        <label>镜头意图<select id="library-upload-tag">${tagOptions}</select></label>
        <label>绑定任务镜头<select id="library-upload-shot"><option value="">仅登记素材库</option>${shotOptions(task)}</select></label>
        <label>来源页面<input id="library-source-url" type="url" placeholder="https://..." /></label>
        <label>来源标题<input id="library-source-title" placeholder="素材原始页面标题" /></label>
        <label>发布方<input id="library-source-publisher" placeholder="网站或机构" /></label>
        <label>作者 / 摄影者<input id="library-author" placeholder="署名原文" /></label>
        <label>许可名称<input id="library-license" placeholder="CC BY 4.0 / 团队书面授权" /></label>
        <label>许可链接<input id="library-license-url" type="url" placeholder="https://creativecommons.org/..." /></label>
        <label>许可证据<input id="library-license-evidence" placeholder="授权凭证或核验记录" /></label>
        <label>使用范围<input id="library-usage-scope" placeholder="发布渠道与许可限制" /></label>
        <label>有效期<input id="library-valid-until" type="date" /></label>
      </div>
      <button type="button" id="library-upload">上传并登记为待审核</button>
    </div>
    <div id="library-assets-list" class="library-assets-list"><p class="muted">正在读取素材库…</p></div>
  </section>`;
}

function renderLibraryItems(task) {
  const root = $("#library-assets-list");
  if (!root) return;
  const entity = $("#library-filter-entity")?.value || "";
  const tag = $("#library-filter-tag")?.value || "";
  const status = $("#library-filter-status")?.value || "";
  const assets = state.libraryAssets.filter(asset =>
    (!entity || asset.entity_id === entity) &&
    (!tag || (asset.shot_tags || []).includes(tag)) &&
    (!status || (asset.review_status || "pending") === status) &&
    ["image", "video"].includes(asset.asset_type)
  );
  if (!assets.length) {
    root.innerHTML = `<p class="muted">没有符合筛选条件的素材。</p>`;
    return;
  }
  root.innerHTML = assets.map(asset => `<article class="library-asset-row" data-library-asset="${escapeHtml(asset.id)}">
    <div class="library-asset-preview">${asset.asset_type === "video" ? `<video controls preload="metadata" src="${escapeHtml(asset.url)}"></video>` : `<img loading="lazy" src="${escapeHtml(asset.url)}" alt="${escapeHtml(asset.name)}" />`}</div>
    <div class="library-asset-meta"><div class="library-asset-heading"><strong>${escapeHtml(asset.name)}</strong><span class="library-state state-${escapeHtml(asset.review_status || "pending")}">${escapeHtml(libraryStatus(asset))}</span></div>
      <small>${escapeHtml(asset.city || "未关联城市")} · ${escapeHtml(entityListName(asset.entity_id))} · ${escapeHtml((asset.shot_tags || []).map(tag => state.catalog?.shot_tags?.[tag] || tag).join("、") || "未指定意图")}</small>
      <p class="section-note">${state.publicationLibraryAssets.some(item => item.id === asset.id) ? "可用于正式发布" : "当前仅供预览，尚未满足发布条件"} · 已核验 ${escapeHtml(asset.checked_at || "未核验")} · ${escapeHtml(asset.sha256?.slice(0, 16) || "未记录指纹")}</p>
      <div class="library-evidence-grid">
        <label>来源标题<input data-library-field="source_title" value="${escapeHtml(asset.source_title || "")}" /></label>
        <label>发布方<input data-library-field="source_publisher" value="${escapeHtml(asset.source_publisher || "")}" /></label>
        <label>来源页面<input data-library-field="source_url" value="${escapeHtml(asset.source_url || "")}" /></label>
        <label>作者<input data-library-field="author" value="${escapeHtml(asset.author || "")}" /></label>
        <label>许可<input data-library-field="license" value="${escapeHtml(asset.license || "")}" /></label>
        <label>许可链接<input data-library-field="license_url" value="${escapeHtml(asset.license_url || "")}" /></label>
        <label>许可证据<input data-library-field="license_evidence" value="${escapeHtml(asset.license_evidence || "")}" /></label>
        <label>有效期<input data-library-field="valid_until" type="date" value="${escapeHtml(asset.valid_until || "")}" /></label>
        <label>使用范围<input data-library-field="usage_scope" value="${escapeHtml(asset.usage_scope || "")}" /></label>
      </div>
      <div class="library-asset-actions"><button type="button" data-library-save="${escapeHtml(asset.id)}">保存许可信息</button><button type="button" data-library-review="approved" data-library-id="${escapeHtml(asset.id)}">审核通过并允许发布</button><button type="button" data-library-review="rejected" data-library-id="${escapeHtml(asset.id)}">驳回</button></div>
    </div>
  </article>`).join("");
  root.querySelectorAll("[data-library-save]").forEach(button => button.addEventListener("click", () => saveLibraryMetadata(button.dataset.librarySave, button)));
  root.querySelectorAll("[data-library-review]").forEach(button => button.addEventListener("click", () => reviewLibraryAsset(button.dataset.libraryId, button.dataset.libraryReview, button)));
}

function entityListName(entityId) {
  return (state.catalog?.entities || []).find(item => item.id === entityId)?.name || "未关联实体";
}

function refreshShotLibraryOptions() {
  $$("[data-shot-field='library_asset_id']").forEach(select => {
    const current = select.value;
    const editor = select.closest(".shot-editor");
    const shot = state.activeTask?.shots?.find(item => item.id === select.dataset.shotId);
    if (!shot || !editor) return;
    const edited = {
      ...shot,
      entity_id: editor.querySelector('[data-shot-field="entity_id"]')?.value ?? shot.entity_id ?? "",
      shot_tag: editor.querySelector('[data-shot-field="shot_tag"]')?.value ?? shot.shot_tag ?? "",
      library_asset_id: current,
    };
    select.innerHTML = `<option value="">自动选材</option>${libraryAssetOptions(edited)}`;
    if (current && !Array.from(select.options).some(option => option.value === current)) {
      const unavailable = document.createElement("option");
      unavailable.value = current;
      unavailable.textContent = "当前绑定不符合筛选条件，请重新选择";
      select.append(unavailable);
    }
    select.value = current;
  });
}

async function loadTaskLibrary(task) {
  if (!task || !$("#library-assets-panel")) return;
  const requestId = ++state.libraryRequest;
  try {
    const [preview, publication] = await Promise.all([
      loadLibraryAssets({city: task.input.city || ""}),
      loadLibraryAssets({city: task.input.city || "", usage: "publication"}),
    ]);
    if (state.activeTask?.id !== task.id || state.libraryRequest !== requestId) return;
    state.libraryAssets = preview;
    state.publicationLibraryAssets = publication;
    refreshShotLibraryOptions();
    renderLibraryItems(task);
  } catch (error) {
    if (state.activeTask?.id !== task.id || state.libraryRequest !== requestId) return;
    const root = $("#library-assets-list");
    if (root) root.innerHTML = `<p class="error-box">${escapeHtml(error.message)}</p>`;
  }
}

async function uploadLibraryAsset(taskId) {
  const file = $("#library-file")?.files?.[0];
  if (!file) return showToast("请选择图片或视频文件。");
  if (file.size > 20 * 1024 * 1024) return showToast("素材文件不能超过 20 MB。");
  const metadata = {
    name: file.name,
    city: state.activeTask?.input?.city || "",
    entity_id: $("#library-upload-entity")?.value || "",
    shot_tags: $("#library-upload-tag")?.value ? [$("#library-upload-tag").value] : [],
    source_url: $("#library-source-url")?.value?.trim() || "",
    source_title: $("#library-source-title")?.value?.trim() || "",
    source_publisher: $("#library-source-publisher")?.value?.trim() || "",
    author: $("#library-author")?.value?.trim() || "",
    license: $("#library-license")?.value?.trim() || "",
    license_url: $("#library-license-url")?.value?.trim() || "",
    license_evidence: $("#library-license-evidence")?.value?.trim() || "",
    usage_scope: $("#library-usage-scope")?.value?.trim() || "",
    valid_until: $("#library-valid-until")?.value || null,
  };
  if (!metadata.entity_id || !metadata.shot_tags.length) return showToast("上传前请选择知识实体和镜头意图。");
  const shotId = $("#library-upload-shot")?.value || "";
  const button = $("#library-upload");
  button.disabled = true;
  try {
    metadata.data_base64 = await readFileAsDataUrl(file);
    if (taskId && shotId) {
      metadata.task_id = taskId;
      metadata.shot_id = shotId;
      if (!await saveDraft(taskId, {refresh:false, notify:false})) return;
    }
    const asset = await api("/api/library/assets", {method:"POST", body:JSON.stringify(metadata)});
    if ($("#library-file")) $("#library-file").value = "";
    if (shotId) await persistUploadedLibraryBinding(taskId, shotId, asset);
    showToast(asset.review_status === "approved" ? "文件已存在，保留原审核信息。" : "素材已登记为待审核，仅可用于预览。");
    await loadTaskLibrary(state.activeTask);
  } catch (error) { showToast(error.message); }
  finally { button.disabled = false; }
}

async function persistUploadedLibraryBinding(taskId, shotId, asset) {
  applyUploadedLibraryBinding(shotId, asset);
  const shot = state.activeTask?.shots?.find(item => item.id === shotId);
  if (!taskId || !shot) return;
  try {
    const updated = await api(`/api/tasks/${encodeURIComponent(taskId)}/shots/${encodeURIComponent(shotId)}`, {
      method: "PATCH",
      body: JSON.stringify({
        entity_id: shot.entity_id,
        shot_tag: shot.shot_tag,
        library_asset_id: asset.id,
      }),
    });
    if (state.activeTask && updated?.shots) {
      state.activeTask = {...state.activeTask, shots: updated.shots, assets: updated.assets, audio: updated.audio, updated_at: updated.updated_at};
      state.wizardDirty = false;
    }
  } catch (error) {
    state.wizardDirty = true;
    throw error;
  }
}

function applyUploadedLibraryBinding(shotId, asset) {
  const shot = state.activeTask?.shots?.find(item => item.id === shotId);
  if (!shot) return;
  Object.assign(shot, {entity_id:asset.entity_id, shot_tag:shot.shot_tag || asset.shot_tags?.[0] || "", library_asset_id:asset.id});
  state.wizardDirty = true;
  const meta = $(`[data-shot-meta="${CSS.escape(shotId)}"]`);
  if (meta) {
    const tagLabel = state.catalog?.shot_tags?.[shot.shot_tag] || shot.shot_tag || "未指定";
    meta.textContent = `实体：${entityListName(shot.entity_id)} · 意图：${tagLabel}`;
  }
  for (const field of ["entity_id", "shot_tag", "library_asset_id"]) {
    const select = $(`[data-shot-id="${CSS.escape(shotId)}"][data-shot-field="${field}"]`);
    if (!select) continue;
    if (field === "library_asset_id" && !Array.from(select.options).some(option => option.value === asset.id)) {
      const option = document.createElement("option");
      option.value = asset.id;
      option.textContent = `${asset.name} / ${libraryStatus(asset)}`;
      select.append(option);
    }
    select.value = shot[field];
  }
}

async function saveLibraryMetadata(assetId, triggerButton = null) {
  const row = $(`[data-library-asset="${CSS.escape(assetId)}"]`);
  const actions = Array.from(row?.querySelectorAll(".library-asset-actions button") || []);
  const originalText = triggerButton ? triggerButton.textContent : "";
  const patch = {};
  row?.querySelectorAll("[data-library-field]").forEach(field => { patch[field.dataset.libraryField] = field.value.trim() || null; });
  actions.forEach((btn) => { btn.disabled = true; });
  if (triggerButton) triggerButton.textContent = "正在保存…";
  try {
    const updated = await api(`/api/library/assets/${encodeURIComponent(assetId)}`, {method:"PATCH", body:JSON.stringify(patch)});
    showToast(updated.review_status === "pending" ? "许可信息已保存，请重新审核发布条件。" : "素材许可信息已保存。");
    await loadTaskLibrary(state.activeTask);
  } catch (error) {
    showToast(error.message);
  } finally {
    actions.forEach((btn) => { if (btn.isConnected) btn.disabled = false; });
    if (triggerButton && triggerButton.isConnected) triggerButton.textContent = originalText;
  }
}

async function reviewLibraryAsset(assetId, status, triggerButton = null) {
  const row = $(`[data-library-asset="${CSS.escape(assetId)}"]`);
  const patch = {review_status:status};
  if (status === "approved") {
    const fields = {};
    row?.querySelectorAll("[data-library-field]").forEach(field => { fields[field.dataset.libraryField] = field.value.trim(); });
    if (!fields.author || !fields.license || !fields.source_url || !(fields.license_url || fields.license_evidence)) {
      return showToast("通过审核前需填写作者、许可、来源和许可凭证。");
    }
    Object.assign(patch, fields, {license_status:"approved", allowed_usages:["preview", "publication"]});
  } else {
    patch.license_status = "rejected";
    patch.allowed_usages = ["preview"];
  }
  const actions = Array.from(row?.querySelectorAll(".library-asset-actions button") || []);
  const originalText = triggerButton ? triggerButton.textContent : "";
  actions.forEach((btn) => { btn.disabled = true; });
  if (triggerButton) triggerButton.textContent = status === "approved" ? "正在通过审核…" : "正在驳回…";
  try {
    await api(`/api/library/assets/${encodeURIComponent(assetId)}`, {method:"PATCH", body:JSON.stringify(patch)});
    showToast(status === "approved" ? "素材已审核，可用于正式发布。" : "素材已驳回。" );
    await loadTaskLibrary(state.activeTask);
  } catch (error) {
    showToast(error.message);
  } finally {
    actions.forEach((btn) => { if (btn.isConnected) btn.disabled = false; });
    if (triggerButton && triggerButton.isConnected) triggerButton.textContent = originalText;
  }
}

function assetList(task) {
  if (!task.assets?.length) return `<p class="muted">尚未绑定素材。</p>`;
  return `<div class="asset-list">${task.assets.map((asset) => `<div class="asset-row"><span>镜头 ${escapeHtml(asset.shot_id || "-")}</span><strong>${escapeHtml(asset.name)}</strong><small>${escapeHtml(asset.source)} / ${escapeHtml(asset.media_type || "未标注")} / ${escapeHtml(asset.author)} / ${escapeHtml(asset.license)} ${asset.page_url?.startsWith("https://") ? `<a href="${escapeHtml(asset.page_url)}" target="_blank" rel="noopener">原始素材</a>` : ""}</small></div>`).join("")}</div>`;
}

const RECORD_FIELDS = [
  ["city", "城市"], ["landmark", "核心地标"], ["theme", "传播主题"],
  ["culture", "文化线索"], ["festival", "节庆 / 活动"], ["audience", "目标受众"], ["style", "叙事风格"],
  ["duration", "成片时长", value => `${value} 秒`],
  ["shot_count", "镜头数量", value => Number(value) === 0 ? "自动匹配" : `${value} 个镜头`],
  ["asset_source", "素材来源", recordSourceLabel],
  ["output_resolution", "输出规格", value => String(value).replace("x", " × ")],
  ["fps", "帧率", value => `${value} fps`],
  ["voice", "配音音色", value => state.catalog?.bank_voices?.[value] || value],
  ["voice_engine", "声音来源", value => (state.catalog?.voice_groups || []).find(group => group.engine === value)?.label || ({
    edge: "Edge 神经音色", windows: "Windows 系统语音", upload: "上传配音音频", xstudio: "X Studio 导入",
    configured: "跟随服务端配置", voicebank: "服务端声库", tianyi: "历史天依声库", reselect: "请选择新音色",
  })[value] || value],
  ["voice_rate", "配音语速", value => `${value} 倍`], ["voice_pitch", "配音音高", value => `${value} Hz`],
  ["voice_style", "全局语气", value => state.catalog?.voice_styles?.[value]?.label || value],
  ["voice_expressiveness", "语气强度"], ["voice_volume", "配音音量"],
  ["music_mood", "背景音乐"], ["music_volume", "音乐音量"], ["music_ducking", "旁白出现时的音乐"],
  ["include_subtitles", "烧录字幕", value => value ? "开启" : "关闭"],
  ["include_ai_label", "保留 AIGC 标识", value => value ? "开启" : "关闭"],
  ["custom_brief", "补充要求"],
];

function recordSourceLabel(source) {
  if (source === "stock") return "在线素材";
  const labels = { configured: "使用服务端配置", pixabay: "Pixabay（历史选项）", pexels: "Pexels（历史选项）" };
  return labels[source] || state.systemConfig?.providers?.asset.find(item => item.name === visibleAssetSource(source))?.label || source;
}

function taskRecordFields(input) {
  return `<dl>${RECORD_FIELDS.map(([key, label, format]) => {
    const value = input[key];
    const display = value == null ? "未记录" : value === "" ? "未指定" : format ? format(value) : value;
    return `<div data-record-field="${key}"${key === "custom_brief" ? ' class="record-brief"' : ""}><dt>${label}</dt><dd>${escapeHtml(display)}</dd></div>`;
  }).join("")}</dl>`;
}

function taskRecordMarkup(input, initial) {
  const changed = initial && RECORD_FIELDS.some(([key]) => input[key] !== initial[key]);
  const title = changed ? "最后保存的创作参数" : initial ? "初次提交的创作参数" : "已保存的创作参数";
  return `<section class="task-record" aria-labelledby="task-record-title">
    <h5 id="task-record-title">${title}</h5>
    ${taskRecordFields(input)}
    ${changed ? `<details><summary>查看初次提交的参数</summary>${taskRecordFields(initial)}</details>` : ""}
  </section>`;
}

const SHOT_REVIEW_LABELS = {
  pending: "待核验", match: "贴合", partial: "部分贴合", mismatch: "不贴合", unverifiable: "地点或要素无法确认",
};
const REVIEW_SUMMARY_LABELS = { needs_revision: "有问题待修订", pending: "待核验", needs_verification: "有要素待确认", passed: "核验通过" };
const SHOT_TECH_LABELS = { complete: "取样齐全", near_black: "含近黑样本", outside_final: "成片时长内无画面", sample_error: "取样失败" };

function visualReviewMarkup(task) {
  const review = task.visual_review;
  if (!review) return task.status === "completed" ? "<p>逐镜画面证据暂不可用。</p>" : "";
  const done = review.shots.filter(shot => shot.decision.status !== "pending").length;
  const autoOpen = task.input?.visual_usage === "publication" && task.publication?.status !== "approved";
  return `<details class="delivery-review"${autoOpen ? " open" : ""}>
    <summary>逐镜画面核验 · 已核验 ${done}/${review.shots.length} · ${escapeHtml(REVIEW_SUMMARY_LABELS[review.summary?.status] || "")}</summary>
    ${review.delivery ? `<p>成片画幅 · ${review.delivery.width} × ${review.delivery.height}${review.delivery.vertical ? " · 竖屏" : " · 非竖屏"}</p>` : ""}
    ${review.shots.map(shot => `<details class="delivery-shot">
      <summary>${shot.order}. ${escapeHtml(shot.title)} · ${escapeHtml(SHOT_REVIEW_LABELS[shot.decision.status])} · ${escapeHtml(SHOT_TECH_LABELS[shot.technical])}</summary>
      <p>旁白 · ${escapeHtml(shot.narration)}</p><p>预期画面 · ${escapeHtml(shot.visual_prompt)}</p>
      ${shot.targets.map(target => `<p>核对条目 · ${escapeHtml(target.name)} · ${(target.sources || []).map(source => `<a href="${escapeHtml(source.url)}" target="_blank" rel="noopener">${escapeHtml(source.title)}</a>`).join("、")}</p>`).join("")}
      <div class="review-frames">${shot.samples.map(frame => `<figure><a href="${escapeHtml(frame.url)}" target="_blank" rel="noopener"><img src="${escapeHtml(frame.url)}" loading="lazy" alt="镜头 ${shot.order} 的取样画面" /></a><figcaption>${frame.second.toFixed(2)} 秒${frame.near_black ? " · 近黑" : ""}</figcaption></figure>`).join("")}</div>
      <form data-review-shot="${escapeHtml(shot.shot_id)}">
        <label>结论<select name="status" required><option value="">选择结论</option>${Object.entries(SHOT_REVIEW_LABELS).map(([key, label]) => key === "pending" ? "" : `<option value="${key}" ${key === shot.decision.status ? "selected" : ""}>${label}</option>`).join("")}</select></label>
        <label>核验记录<textarea name="note" maxlength="1000" required>${escapeHtml(shot.decision.note || "")}</textarea></label>
        <label>核验人<input name="reviewer" maxlength="80" value="${escapeHtml(shot.decision.reviewer || "")}" /></label>
        ${task.input?.visual_usage === "publication" ? `<label><input type="checkbox" name="overlays_checked" ${shot.decision.overlays_checked ? "checked" : ""} />已检查该镜头的 AIGC 标识及应显示的字幕</label>` : ""}
        <button class="text-button" type="submit">保存核验</button><span role="status"></span>
      </form>
    </details>`).join("")}
    ${typeof revisionButtonMarkup === "function" ? revisionButtonMarkup(task) : ""}
  </details>`;
}

function billingMarkup(task) {
  const billing = task.cost?.billing;
  if (!billing?.entries.length) return "";
  const totals = Object.entries(billing.actual_by_currency).map(([unit, amount]) => `${unit} ${amount}`).join("、");
  const payable = billing.entries.filter(row => row.billing_status !== "no_external_charge");
  return `<details class="delivery-review"><summary>费用台账 · ${billing.pending_count} 项待对账</summary>
    <p>${totals ? "账单确认金额 · " + escapeHtml(totals) : (payable.length ? "暂无账单确认金额" : "已记录步骤无外部服务费用")}</p>
    ${payable.length ? `<form data-cost-reconcile>
      <label>调用记录<select name="entry_id">${payable.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml([row.slot, row.provider, row.model, row.shot_id, row.request_id || row.remote_task_id || row.id, row.billing_status === "reconciled" ? "已对账" : "待对账"].filter(Boolean).join(" · "))}</option>`).join("")}</select></label>
      <label>账单币种<input name="currency" value="CNY" maxlength="3" required /></label>
      <label>账单金额<input name="amount" inputmode="decimal" required /></label>
      <label>账单编号或凭证链接<input name="reference" maxlength="500" required /></label>
      <button class="text-button" type="submit">保存对账</button><span role="status"></span>
    </form>` : ""}
  </details>`;
}

function bindDeliveryForms(task) {
  $$("[data-review-shot], [data-cost-reconcile]").forEach(form => form.addEventListener("submit", async event => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form));
    const shot = form.dataset.reviewShot;
    const suffix = shot ? "visual-review" : "cost";
    if (shot) Object.assign(values, {
      shot_id: shot, video_sha256: task.visual_review.video_sha256,
      base_version: task.video_revisions?.current,
      overlays_checked: values.overlays_checked === "on",
    });
    const status = form.querySelector('[role="status"]');
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      await api(`/api/tasks/${encodeURIComponent(task.id)}/${suffix}`, {method: "POST", body: JSON.stringify(values)});
      const open = [...$("#active-task").querySelectorAll("details")].map(detail => detail.open);
      renderTask(await api(`/api/tasks/${encodeURIComponent(task.id)}`));
      $("#active-task").querySelectorAll("details").forEach((detail, index) => { detail.open = Boolean(open[index]); });
      showToast("记录已保存。");
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }));
}

const ROLE_LABELS = { opening: "开场", subject: "主体", detail: "细节", person: "人物", closing: "收束" };
const ROLE_HINTS = {
  opening: "建立空间与时间", subject: "最具辨识度的景观", detail: "材质、工艺、局部",
  person: "真实生活感", closing: "留白与收束",
};

function candidateSelectionState(task) {
  // 选择状态按任务保存：切换任务不互相污染。
  if (!state.candidateSelection || state.candidateSelection.taskId !== task.id) {
    const saved = Array.isArray(task.selection) ? task.selection : [];
    state.candidateSelection = { taskId: task.id, ids: saved.map(row => row.candidate_id) };
  }
  return state.candidateSelection;
}

function candidateSelectionMarkup(task) {
  if (task.creation_mode !== "explore" || !Array.isArray(task.shot_candidates) || !task.shot_candidates.length) return "";
  const selection = candidateSelectionState(task);
  const chosen = selection.ids;
  const arc = task.candidates_arc || {};
  const arcText = ["opening", "development", "climax", "closing"]
    .map(key => arc[key] ? `<span>${escapeHtml(arc[key])}</span>` : "").join("");
  const groups = {};
  for (const candidate of task.shot_candidates) {
    (groups[candidate.role] ||= []).push(candidate);
  }
  const cards = Object.entries(groups).map(([role, items]) => `
    <div class="candidate-group">
      <div class="candidate-group-head"><strong>${escapeHtml(ROLE_LABELS[role] || role)}</strong><small>${escapeHtml(ROLE_HINTS[role] || "")}</small></div>
      <div class="candidate-grid">${items.map(candidate => {
        const orderIndex = chosen.indexOf(candidate.id);
        const picked = orderIndex >= 0;
        return `<article class="candidate-card ${picked ? "picked" : ""}" data-candidate-toggle="${escapeHtml(candidate.id)}" tabindex="0" role="button" aria-pressed="${picked}">
          <div class="candidate-card-head"><strong>${escapeHtml(candidate.title || "未命名")}</strong>${picked ? `<span class="candidate-order">${orderIndex + 1}</span>` : ""}</div>
          <p>${escapeHtml(candidate.hook || "")}</p>
          <div class="candidate-anchors">${(candidate.imagery || []).map(a => `<em>${escapeHtml(a)}</em>`).join("")}</div>
          <small>${escapeHtml([candidate.time_of_day, candidate.shot_size].filter(Boolean).join(" · "))}</small>
          ${candidate.why ? `<small class="candidate-why">${escapeHtml(candidate.why)}</small>` : ""}
        </article>`;
      }).join("")}</div>
    </div>`).join("");
  const warnings = (task.trace?.events || []).filter(e => e.type === "shot_selection").pop()?.warnings || [];
  const chosenTotal = task.shot_candidates.length;
  const targetHint = task.candidate_target || (Number(task.input?.shot_count) || 4);
  const canDetail = chosen.length >= 2 && chosen.length <= 12;
  return `<section class="review-block candidate-block">
    <div class="review-block-head"><span class="section-index">01 / CANDIDATES</span><h5>选镜头：共 ${chosenTotal} 个方向，顺序即成片顺序</h5></div>
    ${arcText ? `<div class="candidate-arc">${arcText}</div>` : ""}
    <p class="section-note">计划约 ${targetHint} 镜，候选共 ${chosenTotal} 个方向；可自由选择 2–12 个，选几个就生成几个，顺序即成片顺序。已选卡片右上角数字是它在成片里的顺序。方向互斥由生成端保证，选定后锚点会强制继承到详细 prompt。</p>
    ${cards}
    <div class="candidate-footer">
      <div>
        <span><strong>${chosen.length}</strong> 个已选${chosen.length ? "（可微调顺序或移除）" : ""}</span>
        ${chosen.length ? `<div class="candidate-queue">${chosen.map((id, i) => {
          const title = (task.shot_candidates.find(c => c.id === id) || {}).title || id;
          return `<span class="candidate-chip"><span>${i + 1}.${escapeHtml(title)}</span>${i > 0 ? `<button type="button" data-candidate-shift="${escapeHtml(id)}:-1" aria-label="上移 ${escapeHtml(title)}">↑</button>` : ""}${i < chosen.length - 1 ? `<button type="button" data-candidate-shift="${escapeHtml(id)}:1" aria-label="下移 ${escapeHtml(title)}">↓</button>` : ""}<button type="button" data-candidate-remove="${escapeHtml(id)}" aria-label="取消选择 ${escapeHtml(title)}">×</button></span>`;
        }).join("")}</div>` : ""}
      </div>
      <div class="candidate-actions">
        <button type="button" class="text-button" data-candidate-clear="${escapeHtml(task.id)}" ${chosen.length ? "" : "disabled"}>清空</button>
        <button type="button" class="text-button" data-candidate-up="${escapeHtml(task.id)}" ${chosen.length > 1 ? "" : "disabled"}>上移末位</button>
        <button type="button" class="primary-button candidate-confirm" data-candidate-detail="${escapeHtml(task.id)}" aria-label="确认选择并生成详述" ${canDetail ? "" : "disabled"}>确认选择并生成详述<b>→</b></button>
      </div>
    </div>
    ${warnings.length ? `<ul class="candidate-warnings">${warnings.map(w => `<li>${escapeHtml(w)}</li>`).join("")}</ul>` : ""}
  </section>`;
}

function toggleCandidate(task, candidateId) {
  const selection = candidateSelectionState(task);
  const index = selection.ids.indexOf(candidateId);
  if (index >= 0) selection.ids.splice(index, 1);
  else if (selection.ids.length < 12) selection.ids.push(candidateId);
  renderTask(task);
}

async function submitCandidateSelection(task, triggerButton = null) {
  if (submitCandidateSelection.busy) return;
  const selection = candidateSelectionState(task);
  if (selection.ids.length < 2) { showToast("至少选择 2 个镜头"); return; }
  const button = triggerButton || $(".candidate-confirm");
  const originalHtml = button ? button.innerHTML : "";
  const controls = $$(".candidate-actions button, [data-candidate-shift], [data-candidate-remove]");
  submitCandidateSelection.busy = true;
  controls.forEach((el) => { el.disabled = true; });
  if (button) button.textContent = "正在生成详细 prompt…";
  try {
    const payload = { selection: selection.ids.map((id, index) => ({ candidate_id: id, order: index + 1 })) };
    await api(`/api/tasks/${encodeURIComponent(task.id)}/selection`, { method: "PATCH", body: JSON.stringify(payload) });
    showToast("选择已保存，正在生成详细 prompt…");
    const result = await api(`/api/tasks/${encodeURIComponent(task.id)}/detail`, { method: "POST", body: "{}" });
    const refreshed = await api(`/api/tasks/${encodeURIComponent(task.id)}`);
    state.wizardStep = 3;
    requestScroll("draft");
    renderTask(refreshed);
    const problems = result?.gate?.problems || [];
    showToast(problems.length ? `已生成详细 prompt，但校验有 ${problems.length} 项提示` : "详细 prompt 已生成，请审核后生成视频");
  } catch (error) {
    showToast(error.message);
  } finally {
    submitCandidateSelection.busy = false;
    if (button && button.isConnected) {
      button.innerHTML = originalHtml;
      controls.forEach((el) => { if (el.isConnected) el.disabled = false; });
    }
  }
}

function composedPromptMarkup(shot) {
  if (!shot.composed_prompt) return "";
  return `<details class="shot-composed"><summary>完整生成 prompt（${shot.composed_prompt.length} 字）</summary><pre>${escapeHtml(shot.composed_prompt)}</pre></details>`;
}

function detailGateMarkup(task) {
  const events = (task.trace?.events || []).filter(e => e.type === "shot_detail");
  const last = events[events.length - 1];
  if (!last) return "";
  if (last.gate_ok) {
    return `<p class="detail-gate ok">详细 prompt 校验通过：字段齐全、锚点已继承、长度在预算内。</p>`;
  }
  const problems = last.gate_problems || [];
  if (!problems.length) return "";
  return `<div class="detail-gate warn"><strong>详细 prompt 校验提示（${problems.length} 项，可手动修正）</strong><ul>${problems.map(p => `<li>${escapeHtml(p)}</li>`).join("")}</ul></div>`;
}

function semanticQaMarkup(task) {
  // 语义验收（VLM）：与像素验收分开呈现。未配置视觉模型时明确写"未检查"，
  // 不能让"没检查"看起来像"通过"。
  const semantic = task.visual_qa?.semantic;
  if (!semantic || !semantic.version) return "";
  const statusLabel = {
    checked: semantic.passed ? "通过" : "有阻断",
    unconfigured: "未配置视觉模型",
    skipped: "已跳过",
    failed: "判定失败",
  }[semantic.status] || semantic.status;
  const shots = Array.isArray(semantic.shots) ? semantic.shots : [];
  const rows = shots.map((item) => {
    const verdict = item.verdict;
    if (!verdict) {
      return `<div class="semantic-row"><strong>${escapeHtml(item.shot_id)}</strong><span class="semantic-flag warn">判定失败</span><small>${escapeHtml(item.error || "")}</small></div>`;
    }
    const flag = verdict.passed
      ? '<span class="semantic-flag ok">通过</span>'
      : '<span class="semantic-flag bad">不通过</span>';
    const reasons = (verdict.reasons || []).map((reason) => escapeHtml(reason)).join("；");
    const warnings = (verdict.warnings || []).map((item2) => escapeHtml(item2)).join("、");
    const retried = item.regenerated_attempts ? ` · 已重生成 ${item.regenerated_attempts} 次` : "";
    return `<div class="semantic-row"><strong>${escapeHtml(item.shot_id)}</strong>${flag}
      <small>主体一致性 ${escapeHtml(String(verdict.subject_consistent ?? "?"))}/5 · 图文匹配 ${verdict.matches_shot ? "是" : "否"} · 地点可信 ${verdict.location_plausible ? "是" : "否"}${verdict.intent_coverage != null ? ` · 意图覆盖 ${Math.round(Number(verdict.intent_coverage) * 100)}%` : ""}${escapeHtml(retried)}</small>
      ${(verdict.missing_anchors || []).length ? `<small class="semantic-reasons">缺锚点：${verdict.missing_anchors.map(a => escapeHtml(a)).join("、")}</small>` : ""}
      ${reasons ? `<small class="semantic-reasons">${reasons}</small>` : ""}
      ${warnings ? `<small class="semantic-warnings">提醒：${warnings}</small>` : ""}
      ${verdict.note ? `<small>审片意见：${escapeHtml(verdict.note)}</small>` : ""}</div>`;
  }).join("");
  const note = semantic.status === "unconfigured"
    ? `<p class="section-note">语义验收未启用：设置 <code>VISION_MODEL</code>（可选 <code>VISION_BASE_URL</code>/<code>VISION_API_KEY</code>，缺省回落 <code>LLM_*</code>）后生效。当前画面内容未经模型检查。</p>`
    : semantic.status === "skipped"
      ? `<p class="section-note">${escapeHtml(semantic.reason || "本次没有需要语义判定的 AI 镜头。")}</p>`
      : `<p class="section-note">模型 ${escapeHtml(semantic.model || "")} 逐镜判定：图文匹配、主体一致性、违规元素与地点特征。不通过的镜头已按上限自动重生成，仍未通过则需人工复核。</p>`;
  return `<section class="review-block"><div class="review-block-head"><span class="section-index">QA / SEMANTIC</span><h5>语义验收（VLM）</h5></div>
    <div class="mini-metrics"><div><strong>${escapeHtml(statusLabel)}</strong><span>总结果</span></div><div><strong>${shots.length}</strong><span>判定镜头</span></div><div><strong>${(semantic.blocking_shots || []).length}</strong><span>待人工复核</span></div></div>
    ${note}${rows}</section>`;
}

function visualQaMarkup(task) {
  const qa = task.visual_qa;
  if (!qa || !qa.version) return "";
  const requirements = qa.requirements || {};
  const cross = qa.cross_shot || {};
  const failures = Array.isArray(qa.failures) && qa.failures.length
    ? `<ul>${qa.failures.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`
    : "<p>未发现阻断项。</p>";
  return `<section class="review-block"><div class="review-block-head"><span class="section-index">QA / VISUAL</span><h5>画面与主体一致性验收</h5></div>
    <div class="mini-metrics"><div><strong>${qa.passed ? "通过" : "未通过"}</strong><span>总结果</span></div><div><strong>${Number(requirements.video_shot_count || 0)} / ${Number(requirements.min_video_shots || 0)}</strong><span>视频镜头</span></div><div><strong>${qa.generation_contract?.passed ? "一致" : "不一致"}</strong><span>主体契约</span></div></div>
    <p class="section-note">亮度波动 ${escapeHtml(cross.brightness_cv ?? "未测")} / 色彩相似度 ${escapeHtml(cross.min_color_hist_similarity ?? "未测")}。本段只验像素层（清晰度、对比度、熵、跨镜漂移）；“画面是否贴题、主体是否跑偏”由上方语义验收判定，未配置视觉模型时那一层会明确标注未检查。</p>
    ${failures}<p><a href="/media/${encodeURIComponent(task.id)}/visual_qa.json" target="_blank">打开完整视觉验收 JSON</a></p>
  </section>`;
}

function syncTaskHash(taskId, step) {
  const target = `#task=${encodeURIComponent(taskId)}&step=${step}`;
  if (window.location.hash !== target) history.replaceState(null, "", target);
}

function renderTask(task) {
  // Old drafts retain their uploaded audio when the retired source is opened.
  if (task.input?.voice_engine === "xstudio") task = {...task, input:{...task.input, voice_engine:"upload", voice:"上传配音音频"}};
  if (task.input?.voice_engine === "tianyi") task = {...task, input:{...task.input, voice_engine:"reselect", voice:"请选择新音色"}};
  state.latestTaskId = task.id;
  state.recentTaskId ||= task.id;
  syncLatestButton();
  state.activeTask = task;
  state.wizardDirty = false;
  if (state.wizardTaskId !== task.id) {
    state.wizardTaskId = task.id;
    state.wizardStep = null;
  }
  const step = wizardStepFor(task);
  syncTaskHash(task.id, step);
  state.taskDetail = true;
  if (state.view === "create") {
    if ($("#view-latest")) $("#view-latest").hidden = true;
    if ($("#back-to-projects")) $("#back-to-projects").hidden = false;
    if ($("#task-panel-title")) $("#task-panel-title").textContent = "任务详情";
    if ($("#page-title")) $("#page-title").textContent = "任务详情";
  }
  setCreateFormVisible(false);
  $("#active-task").innerHTML = `<div class="task-progress">
      <div class="task-meta"><div><h4>${escapeHtml(task.title || "脚本预览")}</h4><p>${escapeHtml(task.summary || "按步骤完成创作。")} / ${escapeHtml(task.status)} / ${escapeHtml(task.id)}</p></div><div class="task-meta-actions"><strong>${task.progress}%</strong><button type="button" class="text-button" data-brief-restart>新建任务</button></div></div>
      <div class="progress-bar"><span style="width:${task.progress}%"></span></div>
      ${wizardStepperMarkup(task, step)}
    </div>
    <div class="wizard-body">${stepBodyMarkup(task, step)}</div>
    ${wizardNavMarkup(task, step)}`;
  bindWizard(task);
  $$("[data-retry]").forEach((button) => button.addEventListener("click", () => {
    const stage = $(".wizard-body [data-retry-stage]")?.value || "";
    retryTask(button.dataset.retry, stage, button);
  }));
  $$("[data-generate-task]").forEach((button) => button.addEventListener("click", () => generateTask(button.dataset.generateTask, button)));
  $$("[data-candidate-toggle]").forEach((card) => {
    const handler = () => toggleCandidate(task, card.dataset.candidateToggle);
    card.addEventListener("click", handler);
    card.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); handler(); } });
  });
  $$("[data-candidate-detail]").forEach((button) => button.addEventListener("click", () => submitCandidateSelection(task, button)));
  $$("[data-candidate-shift]").forEach((button) => button.addEventListener("click", () => {
    const sep = button.dataset.candidateShift.lastIndexOf(":");
    const id = button.dataset.candidateShift.slice(0, sep);
    const delta = Number(button.dataset.candidateShift.slice(sep + 1));
    const ids = candidateSelectionState(task).ids;
    const idx = ids.indexOf(id);
    const next = idx + delta;
    if (idx < 0 || next < 0 || next >= ids.length) return;
    [ids[idx], ids[next]] = [ids[next], ids[idx]];
    renderTask(task);
  }));
  $$("[data-candidate-remove]").forEach((button) => button.addEventListener("click", () => {
    const ids = candidateSelectionState(task).ids;
    const idx = ids.indexOf(button.dataset.candidateRemove);
    if (idx >= 0) { ids.splice(idx, 1); renderTask(task); }
  }));
  $$("[data-candidate-clear]").forEach((button) => button.addEventListener("click", () => {
    candidateSelectionState(task).ids = []; renderTask(task);
  }));
  $$("[data-candidate-up]").forEach((button) => button.addEventListener("click", () => {
    const selection = candidateSelectionState(task);
    const last = selection.ids.pop();
    if (last) selection.ids.unshift(last);
    renderTask(task);
  }));
  $$("[data-save-draft]").forEach((button) => button.addEventListener("click", () => saveDraft(button.dataset.saveDraft, { triggerButton: button })));
  $$("[data-reference-file]").forEach(field => field.addEventListener("change", async () => {
    const row = field.closest(".shot-editor");
    try {
      const file = field.files[0];
      if (!file) return;
      if (file.size>12*1024*1024) throw new Error("请选择 12 MB 以内的图片");
      const response = await api(`/api/tasks/${task.id}/subject-reference`, {method:"POST",body:JSON.stringify({data_base64:await readFileAsDataUrl(file)})});
      row.querySelector('[data-shot-field="subject_reference"]').value = response.reference;
      const group = row.querySelector('[data-shot-field="subject_group"]')?.value?.trim();
      row.querySelector("[data-ref-status]").textContent = group ? "已选择，保存草稿后生效" : "已上传，请填写「主体组名」并保存后生效";
      state.wizardDirty = true;
    } catch (error) {showToast(error.message);}
  }));
  $$("[data-clear-reference]").forEach(button => button.onclick = () => {
    const row = button.closest(".shot-editor");
    row.querySelector('[data-shot-field="subject_reference"]').value = "";
    row.querySelector("[data-reference-file]").value = "";
    row.querySelector("[data-ref-status]").textContent = "";
    state.wizardDirty = true;
  });
  const uploadButton = $("#upload-asset");
  if (uploadButton) uploadButton.addEventListener("click", () => uploadAsset(uploadButton.dataset.uploadTask));
  const libraryUploadButton = $("#library-upload");
  if (libraryUploadButton) libraryUploadButton.addEventListener("click", () => uploadLibraryAsset(task.id));
  ["library-filter-entity", "library-filter-tag", "library-filter-status"].forEach(id => {
    const field = $(`#${id}`);
    if (field) field.addEventListener("change", () => renderLibraryItems(task));
  });
  loadTaskLibrary(task);
  applyPendingScroll();
  $$("[data-upload-audio]").forEach((button) => button.addEventListener("click", () => uploadAudio(button.dataset.uploadTask, button.dataset.uploadAudio, button)));
  // 改素材来源/配音/音乐要立刻反映到上传面板上：选 AI 生成就不该再看到上传框。
  // 只切 class 不重渲染，免得把用户还没保存的改动冲掉。
  const editor = $(".wizard-body");
  if (editor) {
    const markDirty = (target) => {
      if (target?.matches?.(".draft-title, .draft-summary, .draft-cta, [data-input-field], [data-shot-field]")) {
        state.wizardDirty = true;
      }
    };
    editor.addEventListener("input", (event) => {
      markDirty(event.target);
      if (event.target.dataset?.inputField) syncAttachPanels();
    });
    editor.addEventListener("change", (event) => {
      markDirty(event.target);
      const field = event.target;
      if (field.dataset.inputField === "asset_source") delete field.dataset.savedSource;
      if (field.dataset?.inputField) syncAttachPanels();
      if (["entity_id", "shot_tag"].includes(field.dataset?.shotField) || field.dataset?.inputField === "visual_usage") refreshShotLibraryOptions();
    });
  }
  syncAttachPanels();
  bindVoiceStudio(task);
  bindDeliveryForms(task);
  if (typeof bindVideoRevisions === "function") bindVideoRevisions(task);
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

async function saveDraft(taskId, {refresh = true, notify = true, triggerButton = null} = {}) {
  if (saveDraft.busy) return false;
  const controls = $$("[data-save-draft], [data-wizard-next]");
  const button = triggerButton || $("[data-save-draft]");
  const originalText = triggerButton ? triggerButton.textContent : "";
  saveDraft.busy = true;
  controls.forEach((el) => { el.disabled = true; });
  if (triggerButton) triggerButton.textContent = "正在保存…";
  try {
    // 分步工作台里不同步骤只渲染部分字段：只提交当前页面存在的，缺的字段服务端保持原值
    const topLevel = {};
    for (const [selector, key] of [[".draft-title", "title"], [".draft-summary", "summary"], [".draft-cta", "cta"]]) {
      const field = $(selector);
      if (field) topLevel[key] = field.value;
    }
    const input = {};
    $$("[data-input-field]").forEach((field) => {
      let value = field.type === "checkbox" ? field.checked : field.dataset.savedSource || field.value;
      if (["duration", "shot_count", "fps"].includes(field.dataset.inputField)) value = Number(value);
      if (["voice_rate", "voice_pitch", "voice_volume", "music_volume", "voice_expressiveness"].includes(field.dataset.inputField)) value = Number(value);
      input[field.dataset.inputField] = value;
    });
    if (input.visual_usage === "publication" && (input.asset_source === "upload" || input.asset_source === "pexels")) {
      throw new Error("正式发布必须使用已审核的本地实体素材库；Pexels/上传候选不能直接进入成片。");
    }
    const grouped = {};
    $$(`[data-shot-field]`).forEach((field) => {
      const shotId = field.dataset.shotId;
      grouped[shotId] ||= {};
      const empty = field.value === "" && ["voice_pause_after", "focus_x", "focus_y", "library_asset_id", "entity_id", "shot_tag"].includes(field.dataset.shotField);
      grouped[shotId][field.dataset.shotField] = empty ? null : field.type === "number" ? Number(field.value) : field.value;
    });
    const shots = Object.entries(grouped).map(([id, patch]) => ({id, ...patch}));
    const redistribute_shots = input.duration != null && input.duration !== state.activeTask?.input?.duration;
    const saved = await api(`/api/tasks/${taskId}`, {method:"PATCH", body:JSON.stringify({...topLevel, input, shots, redistribute_shots})});
    state.activeTask = saved;
    state.wizardDirty = false;
    if (notify) showToast("修改已保存。确认后才会生成实际视频。");
    if (refresh) renderTask(saved);
    return true;
  } catch (error) {
    showToast(error.message);
    return false;
  } finally {
    saveDraft.busy = false;
    controls.forEach((el) => { if (el.isConnected) el.disabled = false; });
    if (button && triggerButton && triggerButton.isConnected) triggerButton.textContent = originalText;
  }
}

async function generateTask(taskId, triggerButton = null) {
  if (generateTask.busy) return;
  if (!window.confirm("确认使用当前脚本、分镜、素材和音频参数生成实际视频吗？")) return;
  const hasDraftInputs = Boolean($(".wizard-body [data-input-field], .wizard-body [data-shot-field], .wizard-body .draft-title"));
  if (hasDraftInputs && !await saveDraft(taskId, { refresh: false, notify: false })) return;
  const button = triggerButton || $("[data-generate-task]");
  const originalHtml = button ? button.innerHTML : "";
  const controls = $$("[data-generate-task], [data-wizard-next], [data-save-draft]");
  generateTask.busy = true;
  controls.forEach((el) => { el.disabled = true; });
  if (button) button.textContent = "正在提交生成…";
  try {
    await api(`/api/tasks/${encodeURIComponent(taskId)}/generate`, { method: "POST", body: "{}" });
    showToast("实际视频生成已开始。");
    requestScroll("task");
    watchTask(taskId, true);
  } catch (error) {
    showToast(error.message);
  } finally {
    generateTask.busy = false;
    if (button && button.isConnected) button.innerHTML = originalHtml;
    controls.forEach((el) => { if (el.isConnected) el.disabled = false; });
  }
}

async function uploadAsset(taskId) {
  const file = $("#asset-file")?.files?.[0];
  const shotId = $("#upload-shot")?.value || "";
  if (!file) return showToast("请先选择图片或视频。");
  if (file.size > 20 * 1024 * 1024) return showToast("素材文件不能超过 20 MB。");
  const shot = state.activeTask?.shots?.find(item => item.id === shotId);
  const entityId = $(`[data-shot-id="${CSS.escape(shotId)}"][data-shot-field="entity_id"]`)?.value || shot?.entity_id || "";
  const shotTag = $(`[data-shot-id="${CSS.escape(shotId)}"][data-shot-field="shot_tag"]`)?.value || shot?.shot_tag || "";
  if (!entityId || !shotTag) return showToast("请先为目标镜头选择知识实体和镜头意图。");
  const button = $("#upload-asset");
  button.disabled = true;
  try {
    const payload = {
      task_id:taskId, shot_id:shotId, name:file.name, data_base64:await readFileAsDataUrl(file),
      city:state.activeTask.input.city, entity_id:entityId, shot_tags:[shotTag],
      source_publisher:$("#asset-grantor")?.value?.trim() || "",
      license:$("#asset-license")?.value?.trim() || "",
      author:$("#asset-author")?.value?.trim() || "",
      usage_scope:$("#asset-scope")?.value?.trim() || "",
      license_evidence:$("#asset-authorization-ref")?.value?.trim() || "",
      source_url:$("#asset-source-url")?.value?.trim() || "",
    };
    if (!await saveDraft(taskId, {refresh:false, notify:false})) return;
    const asset = await api("/api/library/assets", {method:"POST", body:JSON.stringify(payload)});
    if ($("#asset-file")) $("#asset-file").value = "";
    await persistUploadedLibraryBinding(taskId, shotId, asset);
    await loadTaskLibrary(state.activeTask);
    showToast("素材已入库并绑定镜头。请在素材库补齐许可并审核。");
  } catch (error) { showToast(error.message); }
  finally { button.disabled = false; }
}

async function uploadAudio(taskId, kind, triggerButton = null) {
  const input = kind === "voice" ? $("#voice-file") : $("#music-file");
  const file = input?.files[0];
  if (!file) return showToast(`请先选择${kind === "voice" ? "配音" : "音乐"}文件。`);
  const button = triggerButton;
  const originalText = button ? button.textContent : "";
  if (button) { button.disabled = true; button.textContent = "正在上传…"; }
  try {
    const payload = { task_id: taskId, kind, name: file.name, data_base64: await readFileAsDataUrl(file) };
    if (kind === "voice") {
      // 配音面板有自己的镜头下拉，不能借用素材面板的 #upload-shot —
      // 选 AI 生成时那个面板整个不渲染，共用会让配音上传直接失效。
      payload.shot_id = $("#voice-shot")?.value || "";
      if (!payload.shot_id) return showToast("请先选择一个镜头。");
    } else {
      payload.mood = draftFieldValue("music_mood").trim();
      payload.license = $("#music-license")?.value?.trim() || "";
      payload.author = $("#music-author")?.value?.trim() || "";
      payload.usage_scope = $("#music-scope")?.value?.trim() || "";
      payload.authorization_ref = $("#music-authorization-ref")?.value?.trim() || "";
    }
    if (!await saveDraft(taskId, {refresh:false, notify:false})) return;
    await api("/api/uploads", { method: "POST", body: JSON.stringify(payload) });
    if (input) input.value = "";
    showToast("音频已上传。");
    renderTask(await api(`/api/tasks/${taskId}`));
  } catch (error) {
    showToast(error.message);
  } finally {
    if (button && button.isConnected) {
      button.disabled = false;
      button.textContent = originalText;
    }
  }
}

function stopTaskPolling() {
  clearTimeout(state.pollTimer);
  return ++state.taskRequest;
}

function watchTask(taskId, notify = false) {
  return pollTask(taskId, stopTaskPolling(), notify);
}

async function pollTask(taskId, request, notify) {
  try {
    const task = await api(`/api/tasks/${encodeURIComponent(taskId)}`);
    if (request !== state.taskRequest) return;
    renderTask(task);
    if (["queued", "running"].includes(task.status)) {
      state.pollTimer = window.setTimeout(() => pollTask(taskId, request, notify), 1000);
    } else if (task.status === "completed" && notify) {
      await loadProjects();
      requestScroll("video");
      renderTask(task);
      if (request === state.taskRequest) showToast("实际 MP4 已生成，请检查画面、音频、字幕和素材授权。");
    }
  } catch (error) {
    if (request !== state.taskRequest) return;
    $("#active-task").innerHTML = `<p class="task-load-error" role="alert">${escapeHtml(error.message)}</p>`;
    showToast(error.message);
  }
}

async function createTask(event) {
  event.preventDefault();
  stopCreateVoicePreview();
  const input = formData();
  if (input.shot_count && input.duration < input.shot_count * 3) {
    return showToast(`所选 ${input.shot_count} 镜至少需要 ${input.shot_count * 3} 秒。`);
  }
  const button = event.target.querySelector("button[type=submit]");
  button.disabled = true;
  button.querySelector("span").textContent = "正在生成脚本...";
  try { const task = await api("/api/previews", { method: "POST", body: JSON.stringify({ ...input, creation_mode: "explore" }) }); stopTaskPolling(); state.recentTaskId = task.id; syncLatestButton(); requestScroll(task.status === "candidates_ready" ? "candidates" : task.status === "failed" ? "task" : "draft"); renderTask(task); showToast(task.status === "failed" ? task.error : (task.status === "candidates_ready" ? `已生成 ${(task.shot_candidates || []).length} 个镜头方向（计划 ${task.candidate_target || "?"} 镜），请选择并排序。` : "脚本和分镜已生成，请审核后确认。")); } catch (error) { showToast(error.message); } finally { button.disabled = false; button.querySelector("span").textContent = "生成镜头方向"; }
}

async function retryTask(taskId, fromStage = "", triggerButton = null) {
  if (retryTask.busy) return;
  const button = triggerButton || $("[data-retry]");
  const originalText = button ? button.textContent : "";
  const controls = $$("[data-retry], [data-retry-stage]");
  retryTask.busy = true;
  controls.forEach((el) => { el.disabled = true; });
  if (button) button.textContent = "正在重试…";
  try {
    const endpoint = fromStage
      ? `/api/tasks/${encodeURIComponent(taskId)}/retry`
      : `/api/tasks/${encodeURIComponent(taskId)}/generate`;
    const body = fromStage ? JSON.stringify({ from_stage: fromStage }) : "{}";
    await api(endpoint, { method: "POST", body });
    requestScroll("task");
    watchTask(taskId, true);
  } catch (error) {
    showToast(error.message);
  } finally {
    retryTask.busy = false;
    if (button && button.isConnected) button.textContent = originalText;
    controls.forEach((el) => { if (el.isConnected) el.disabled = false; });
  }
}

function projectCard(task, trashed = false) {
  const id = escapeHtml(task.id);
  const title = escapeHtml(task.title || task.input.theme);
  const poster = task.render?.cover_url;
  const busy = ["queued", "running"].includes(task.status) || task.video_revisions?.busy
    || (task.status === "draft" && ["preview", "scripting"].includes(task.stage) && task.progress < 35);
  const actions = trashed ? `<button type="button" data-restore-task="${id}">恢复任务</button>` : `
    ${task.render?.video_url ? `<a href="${escapeHtml(task.render.video_url)}" target="_blank" rel="noopener">打开 MP4</a>` : ""}
    <button type="button" data-open-task="${id}">打开任务</button>
    <button type="button" class="text-button" data-add-observation="${id}">记录平台观测</button>
    <button type="button" class="text-button" data-add-billing="${id}">登记实际账单</button>
    <button type="button" class="project-delete" data-delete-task="${id}" aria-label="删除任务：${title}"
      title="${busy ? "任务正在生成" : "删除任务"}" ${busy ? "disabled" : ""}>
      <svg aria-hidden="true" focusable="false" width="24" height="26" viewBox="0 0 24 26"
        fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
        <path d="M2 6h20M9 6V5a3 3 0 0 1 6 0v1M4 6l1.6 17c.05.6.55 1 1.15 1h10.5c.6 0 1.1-.4 1.15-1L20 6M10 11v8m4-8v8" />
      </svg>
    </button>`;
  const {costLabel, durationLabel} = taskMetricsLabels(task);
  return `<article class="project-card">
    ${poster ? `<img src="${escapeHtml(poster)}" alt="" loading="lazy" />` : '<div class="project-placeholder" aria-hidden="true"></div>'}
    <div>
      <span class="status ${task.status === "failed" ? "failed" : ""}">${escapeHtml(task.status.toUpperCase())}</span>
      <h3>${title}</h3>
      <p>${escapeHtml(task.input.city)} / ${escapeHtml(task.input.landmark || "未指定地标")} / ${escapeHtml(task.input.duration)}s
        <br />${trashed ? `移入时间 ${escapeHtml(new Date(task.trashed_at).toLocaleString("zh-CN"))}` : escapeHtml(task.updated_at)}
        ${trashed ? "" : `<br />${escapeHtml(costLabel)}<br />${escapeHtml(durationLabel)}`}</p>
    </div>
    <div class="project-card-actions">${actions}</div>
  </article>`;
}

function syncLatestButton() {
  const btn = $("#view-latest");
  if (!btn) return;
  btn.disabled = !state.recentTaskId;
  btn.title = state.recentTaskId ? "打开最近任务" : "暂无历史任务";
}

function renderProjects() {
  state.recentTaskId = state.projects[0]?.id || null;
  syncLatestButton();
  $("#project-list").innerHTML = state.projects.map(task => projectCard(task)).join("")
    || '<div class="empty-state">还没有任务。</div>';
  $("#trash-list").innerHTML = state.trashedProjects.map(task => projectCard(task, true)).join("")
    || '<div class="empty-state">回收站为空。</div>';
  $("#trash-count").textContent = state.trashedProjects.length;
}

async function loadProjects() {
  const request = ++state.projectRequest;
  const [projects, trash] = await Promise.all([api("/api/tasks?limit=50"), api("/api/trash")]);
  if (request !== state.projectRequest) return;
  state.projects = projects.items;
  state.trashedProjects = trash.items;
  renderProjects();
}

function confirmDeleteTask(taskId) {
  const task = state.projects.find(item => item.id === taskId);
  const dialog = $("#trash-dialog");
  if (!task || dialog.open) return;
  dialog.dataset.taskId = taskId;
  $("#trash-dialog-task").textContent = task.title || task.input.theme;
  $("#trash-dialog-error").hidden = true;
  dialog.showModal();
}

async function deleteConfirmedTask() {
  const dialog = $("#trash-dialog");
  const yes = $("#trash-confirm");
  const no = $("#trash-cancel");
  if (!dialog.open || yes.disabled) return;
  yes.disabled = no.disabled = true;
  const taskId = dialog.dataset.taskId;
  const message = $("#trash-dialog-error");
  message.hidden = true;
  try {
    const {trashed_at} = await api(`/api/tasks/${encodeURIComponent(taskId)}`, {method: "DELETE"});
    const task = state.projects.find(item => item.id === taskId);
    ++state.projectRequest;
    state.projects = state.projects.filter(item => item.id !== taskId);
    if (task && !state.trashedProjects.some(item => item.id === taskId)) {
      state.trashedProjects.unshift({...task, trashed_at});
    }
    renderProjects();
    dialog.close();
    ($(".project-delete:not(:disabled)") || $(".project-trash summary")).focus({preventScroll: true});
    showToast("任务已移入回收站。");
    loadProjects().catch(() => {});
  } catch (error) {
    message.textContent = error.message;
    message.hidden = false;
  } finally {
    yes.disabled = no.disabled = false;
  }
}

async function restoreTask(taskId, button) {
  button.disabled = true;
  try {
    await api(`/api/trash/${encodeURIComponent(taskId)}`, {method: "POST"});
    const task = state.trashedProjects.find(item => item.id === taskId);
    ++state.projectRequest;
    state.trashedProjects = state.trashedProjects.filter(item => item.id !== taskId);
    if (task && !state.projects.some(item => item.id === taskId)) {
      state.projects = [...state.projects, task].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 50);
    }
    renderProjects();
    $(".project-trash summary").focus({preventScroll: true});
    showToast("任务已恢复到作品档案。");
    loadProjects().catch(() => {});
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}


// 作品档案顶部的指标总览（PR #3）：成本报告状态、人工登记账单、平台观测。
// 列表本体仍由 renderProjects/projectCard 渲染，这里只画总览。
function renderMetricsOverview(tasks) {
  const overview = $("#metrics-overview");
  if (!overview) return;
  const billingCurrencies = new Map();
  for (const task of tasks) {
    for (const [currency, amount] of Object.entries(task.metrics?.billing?.by_currency || {})) {
      billingCurrencies.set(currency, (billingCurrencies.get(currency) || 0) + Number(amount || 0));
    }
  }
  const billingMarkup = [...billingCurrencies.entries()].sort(([a],[b]) => a.localeCompare(b)).map(([currency, amount]) => `<article class="metric-tile"><span>已记录账单 · ${escapeHtml(currency)}</span><strong>${Number(amount).toFixed(2)} ${escapeHtml(currency)}</strong><small>人工登记金额，不代表已完成对账</small></article>`).join("");
  const unknownCostCount = tasks.filter((task) => task.metrics?.cost?.amount_status !== "reported").length;
  const costMarkup = `<article class="metric-tile"><span>Provider 成本状态</span><strong>${unknownCostCount} / ${tasks.length} 待完整报告</strong><small>未报告或不完整金额按未知处理；不推断为免费</small></article>`;
  const observations = tasks.flatMap((task) => (task.metrics?.publication_observations || []).map((item) => ({...item, title:task.title || task.input?.theme || task.id})));
  const observationMarkup = observations.length ? observations.slice(0, 12).map((item) => `<article class="observation-card"><strong>${escapeHtml(item.platform)} · ${escapeHtml(item.title)}</strong><small>${escapeHtml(item.published_at)} / 发布后 ${Number(item.window_days)} 天观测 / ${escapeHtml(item.observed_at)}</small><a href="${escapeHtml(item.post_url)}" target="_blank" rel="noopener noreferrer">查看原帖</a><div class="observation-metrics">${Object.entries(item.metrics || {}).map(([key,value]) => `<span>${escapeHtml(key)} <b>${Number(value).toLocaleString()}</b></span>`).join("")}</div></article>`).join("") : `<p class="metrics-empty">尚无平台观测数据。需录入平台帖子与带时间窗口的后台指标；未录入不代表 0。</p>`;
  overview.innerHTML = `${costMarkup}${billingMarkup}<div class="observation-list">${observationMarkup}</div>`;
}

function taskMetricsLabels(task) {
  const cost = task.metrics?.cost || {};
  const costLabel = cost.amount_status === "reported" ? `${Number(cost.total).toFixed(4)} ${cost.currency || "币种未声明"} · Provider 报告` : cost.amount_status === "incomplete" ? `部分报告 ${Number(cost.reported_total || 0).toFixed(4)} · 未完整` : "成本未报告";
  const execution = task.metrics?.execution || {};
  const durationLabel = execution.last_seconds == null ? "运行耗时未记录" : `最近运行 ${Number(execution.last_seconds).toFixed(1)} 秒`;
  return {costLabel, durationLabel};
}


function recordBilling(taskId) {
  const dialog = $("#billing-dialog");
  const form = $("#billing-form");
  const error = $("#billing-dialog-error");
  if (!dialog || !form || dialog.open) return;
  form.reset();
  dialog.dataset.taskId = taskId;
  $("#billing-currency").value = "CNY";
  $("#billing-captured-at").value = new Date().toISOString().slice(0, 10);
  error.hidden = true;
  dialog.showModal();
  $("#billing-amount").focus();
}

async function submitBillingForm(event) {
  event.preventDefault();
  const dialog = $("#billing-dialog");
  const button = $("#billing-submit");
  const error = $("#billing-dialog-error");
  if (!dialog?.open || button.disabled) return;
  const amount = Number($("#billing-amount").value);
  const currency = $("#billing-currency").value.trim().toUpperCase();
  const source = $("#billing-source").value.trim();
  const capturedAt = $("#billing-captured-at").value;
  const note = $("#billing-note").value.trim();
  if (!Number.isFinite(amount) || amount < 0) {
    error.textContent = "金额必须是非负数字。";
    error.hidden = false;
    return;
  }
  if (!/^[A-Z]{3}$/.test(currency)) {
    error.textContent = "币种须为 3 位大写字母代码，例如 CNY、USD。";
    error.hidden = false;
    return;
  }
  button.disabled = true;
  error.hidden = true;
  try {
    await api(`/api/tasks/${encodeURIComponent(dialog.dataset.taskId)}/billing`, {
      method: "POST",
      body: JSON.stringify({ amount, currency, source, captured_at: capturedAt, note }),
    });
    dialog.close();
    showToast("人工账单记录已保存，与 provider 报告成本分开列示。");
    await loadProjects();
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
  } finally {
    button.disabled = false;
  }
}

function recordPublicationObservation(taskId) {
  const dialog = $("#observation-dialog");
  const form = $("#observation-form");
  const error = $("#observation-dialog-error");
  if (!dialog || !form || dialog.open) return;
  form.reset();
  dialog.dataset.taskId = taskId;
  const today = new Date().toISOString().slice(0, 10);
  $("#obs-published-at").value = today;
  $("#obs-observed-at").value = today;
  $("#obs-window-days").value = "7";
  $("#obs-source-note").value = "手工读取平台公开页面";
  error.hidden = true;
  dialog.showModal();
  $("#obs-post-url").focus();
}

async function submitObservationForm(event) {
  event.preventDefault();
  const dialog = $("#observation-dialog");
  const button = $("#observation-submit");
  const error = $("#observation-dialog-error");
  if (!dialog?.open || button.disabled) return;
  const metrics = {};
  $$("#observation-form [data-obs-metric]").forEach((input) => {
    if (input.value !== "") metrics[input.dataset.obsMetric] = Number(input.value);
  });
  if (!Object.keys(metrics).length) {
    error.textContent = "请至少填写一项后台实际报告的观测指标。";
    error.hidden = false;
    return;
  }
  const payload = {
    platform: $("#obs-platform").value,
    post_url: $("#obs-post-url").value.trim(),
    published_at: $("#obs-published-at").value,
    observed_at: $("#obs-observed-at").value,
    window_days: Number($("#obs-window-days").value),
    metrics,
    source_note: $("#obs-source-note").value.trim(),
  };
  button.disabled = true;
  error.hidden = true;
  try {
    await api(`/api/tasks/${encodeURIComponent(dialog.dataset.taskId)}/publication-observations`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    dialog.close();
    showToast("平台观测已记录；这是描述性数据，不代表因果归因或 ROI。");
    await loadProjects();
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
  } finally {
    button.disabled = false;
  }
}

// 打开一条任务并把 id 写进地址栏。这样刷新、收藏、把链接发给别人，
// 都能直接回到同一条片子，而不是回到空白的创作工作台。
function openTask(taskId, updateUrl = true) {
  if (!taskId) return;
  // 地址栏带 step：刷新后回到同一步，而不是回到第一步
  const stepMatch = window.location.hash.match(/[?&#]step=(\d+)/);
  state.wizardStep = stepMatch ? Number(stepMatch[1]) : null;
  state.wizardTaskId = taskId;
  const hash = `#task=${encodeURIComponent(taskId)}` + (state.wizardStep ? `&step=${state.wizardStep}` : "");
  if (updateUrl && window.location.hash !== hash) history.pushState(null, "", hash);
  showView("create", true);
  $("#active-task").innerHTML = '<p class="empty-state" role="status">正在读取保存的任务参数…</p>';
  $("#task-panel-title").focus({preventScroll: true});
  window.scrollTo(0, 0);
  return watchTask(taskId);
}

async function browseView(name, { autoSave = true } = {}) {
  const hasEditableDraft = state.taskDetail && state.wizardDirty && state.activeTask
    && !["queued", "running", "completed"].includes(state.activeTask.status)
    && Boolean($(".wizard-body [data-input-field], .wizard-body [data-shot-field], .wizard-body .draft-title"));
  if (autoSave && hasEditableDraft) {
    const saved = await saveDraft(state.activeTask.id, { refresh: false, notify: false });
    if (!saved) return;
    showToast("已自动保存未提交的修改。");
  }
  if (state.taskDetail) {
    stopTaskPolling();
    $("#active-task").innerHTML = '<p class="empty-state">提交创作需求后，这里会显示任务进度。</p>';
    state.latestTaskId = null;
    state.activeTask = null;
    state.wizardDirty = false;
  }
  if (window.location.hash.startsWith("#task=")) history.replaceState(null, "", location.pathname + location.search);
  showView(name);
}

function showView(name, taskDetail = false) {
  const changed = state.view !== name || state.taskDetail !== taskDetail;
  state.view = name;
  state.taskDetail = taskDetail;
  $("#new-task-workspace").hidden = taskDetail;
  $("#view-latest").hidden = taskDetail;
  $("#back-to-projects").hidden = !taskDetail;
  $("#task-panel-title").textContent = taskDetail ? "任务详情" : "当前任务";
  $$(".nav-item").forEach((button) => {
    const active = button.dataset.view === name;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const view = $(`#view-${name}`);
  $$(".view").forEach((section) => {
    section.classList.toggle("active", section === view);
    if (changed) section.classList.remove("entering");
  });
  if (changed) {
    window.scrollTo(0, 0);
    // Re-apply the entrance animation when detail mode changes within the same view.
    void view.offsetWidth;
    view.classList.add("entering");
  }
  const titles = {create: taskDetail ? "任务详情" : "创作工作台", projects: "作品档案", about: "系统与配置"};
  $("#page-title").textContent = titles[name];
  if (name === "projects") loadProjects().catch(error => showToast(error.message));
  if (name === "about") {
    loadProviderSettings();
    loadSystemMusicLibrary();
  } else {
    $$("[data-show-provider-key][aria-pressed='true']").forEach(button => setProviderKeyVisibility(button, false));
  }
}

function restoreLinkedTask() {
  const task = window.location.hash.match(/^#task=([a-z0-9_%-]+)(?:&step=\d+)?$/i);
  if (task) {
    try { openTask(decodeURIComponent(task[1]), false); }
    catch { showToast("任务链接无效。"); }
  } else if (state.taskDetail) {
    browseView("projects", { autoSave: false });
  }
}

async function refreshServiceStatus(notify = false) {
  const button = $("#refresh-button");
  if (button) button.disabled = true;
  try {
    const health = await api("/api/health");
    $("#service-status").textContent = `服务已连接 / ${health.provider}`;
    $("#provider-chip").textContent = `${health.provider} / ${health.model}`;
    $(".status-dot").style.background = "#75c58b";
    await loadSystemConfig();
    if (!state.catalog) await loadCatalog();
    await loadProjects();
    if (notify) showToast("服务状态与配置已刷新。");
  } catch (error) {
    $("#service-status").textContent = "服务不可用";
    $(".status-dot").style.background = "#e66e45";
    showToast("请先运行 scripts/start.ps1。");
  } finally {
    if (button) button.disabled = false;
  }
}

async function boot() {
  syncLatestButton();
  await refreshServiceStatus(false);
  $("#create-form").addEventListener("submit", createTask);
  const providerForm = $("#provider-settings-form");
  providerForm.addEventListener("submit", saveProviderSettings);
  providerForm.addEventListener("click", (event) => {
    const button = event.target.closest("[data-show-provider-key]");
    if (button) setProviderKeyVisibility(button, button.getAttribute("aria-pressed") !== "true");
  });
  providerForm.addEventListener("input", (event) => {
    if (event.target.dataset.providerField?.endsWith("_API_KEY")) event.target.dataset.keyEdited = "true";
  });
  const moods = state.catalog?.music_moods || ["舒缓", "热烈", "雅致", "轻快", "无音乐"];
  $("#library-mood").innerHTML = choiceOptions(moods.filter(mood => mood !== "无音乐"), "舒缓");
  $("#library-style").innerHTML = '<option value="">全部预设风格</option>'
    + choiceOptions(state.catalog?.styles || ["诗意纪实", "城市漫游", "国风雅韵", "青春活力", "节庆热烈"], "");
  $("#music-library-form").addEventListener("submit", saveMusicLibraryTrack);
  $$(".nav-item").forEach((button) => button.addEventListener("click", () => browseView(button.dataset.view)));
  $("#refresh-button").addEventListener("click", () => refreshServiceStatus(true));
  $("#view-latest").addEventListener("click", () => state.recentTaskId ? openTask(state.recentTaskId) : showToast("还没有任务。"));
  $("#back-to-projects").addEventListener("click", () => browseView("projects"));
  $("#view-projects").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button || button.disabled) return;
    if (button.dataset.openTask) openTask(button.dataset.openTask);
    if (button.dataset.deleteTask) confirmDeleteTask(button.dataset.deleteTask);
    if (button.dataset.restoreTask) restoreTask(button.dataset.restoreTask, button);
    if (button.dataset.addObservation) recordPublicationObservation(button.dataset.addObservation);
    if (button.dataset.addBilling) recordBilling(button.dataset.addBilling);
  });
  $("#trash-confirm").addEventListener("click", deleteConfirmedTask);
  $("#trash-dialog").addEventListener("cancel", (event) => {
    if ($("#trash-confirm").disabled) event.preventDefault();
  });
  $("#billing-form")?.addEventListener("submit", submitBillingForm);
  $("#billing-cancel")?.addEventListener("click", () => $("#billing-dialog")?.close());
  $("#billing-dialog")?.addEventListener("cancel", (event) => {
    if ($("#billing-submit")?.disabled) event.preventDefault();
  });
  $("#observation-form")?.addEventListener("submit", submitObservationForm);
  $("#observation-cancel")?.addEventListener("click", () => $("#observation-dialog")?.close());
  $("#observation-dialog")?.addEventListener("cancel", (event) => {
    if ($("#observation-submit")?.disabled) event.preventDefault();
  });
  bindMusicLibrary();
  window.addEventListener("popstate", restoreLinkedTask);
  restoreLinkedTask();
}

// ---- 曲库浏览 ----
// 曲目标签由后端 catalog 提供，前端只负责展示与筛选，避免两边各写一份词表。
async function loadMusicLibrary() {
  if (state.musicLibrary) return state.musicLibrary;
  const payload = await api("/api/music/library");
  state.musicLibrary = payload;
  return payload;
}

// 曲目风格目前对全部曲目都是「全风格通用」（catalog 里就是这么标的），
// 所以逐首列出 5 个风格只是噪音，这里合并成一个「通用」标签；
// 哪天有曲目真正限定风格，就会自动显示成它自己的标签。
function musicStyleTag(track, library) {
  const all = (library.styles || []).length;
  const own = (track.styles || []).length;
  if (all > 0 && own >= all) return "通用";
  return own ? (track.styles || []).join("、") : "未标风格";
}

function musicRightsBadge(track) {
  // 曲库把授权状态直接画在列表里，避免“能选”被误读成“能公开用”。
  const label = track.rights_label || "授权状态未标注";
  let kind = "internal";
  if (/CC0|公共领域|无需署名/i.test(label)) kind = "free";
  else if (/CC BY|署名/i.test(label)) kind = "attribution";
  return `<span class="rights-badge ${kind}">${escapeHtml(label)}</span>`;
}

function renderMusicList(library, mood, style = "", rights = "") {
  const list = $("#music-list");
  if (!list) return;
  const tracks = (library.tracks || []).filter((track) => {
    if (mood && !(track.moods || []).includes(mood)) return false;
    if (style && !(track.styles || []).includes(style)) return false;
    if (rights === "usable" && /仅限内部/.test(track.rights_label || "")) return false;
    if (rights === "internal" && !/仅限内部/.test(track.rights_label || "")) return false;
    return true;
  });
  if (!tracks.length) {
    list.innerHTML = '<p class="field-note">没有符合筛选条件的曲目，试试放宽情绪/风格/授权。</p>';
    return;
  }
  list.innerHTML = tracks.map((track) => `
    <div class="music-row">
      <div class="music-row-main">
        <strong>${escapeHtml(track.name)}</strong>
        ${musicRightsBadge(track)}
        <span class="music-tags">${(track.moods || []).map((m) => `<em>${escapeHtml(m)}</em>`).join("")}</span>
        <span class="music-tags music-tags-style"><em>${escapeHtml(musicStyleTag(track, library))}</em></span>
      </div>
      <div class="music-row-actions">
        <span class="field-note">${escapeHtml(track.usage_scope || "")}</span>
        <button type="button" class="text-button" data-preview-music="${escapeHtml(track.id)}">试听</button>
        <button type="button" class="text-button" data-pick-music="${escapeHtml(track.id)}">用这首</button>
      </div>
    </div>`).join("");
}

// 试听共用一个 <audio>，避免一屏 47 个音频元素
let musicPreview = null;
let musicPreviewId = "";

function toggleMusicPreview(trackId) {
  const track = (state.musicLibrary?.tracks || []).find((t) => t.id === trackId);
  if (!track) return;
  if (!musicPreview) {
    musicPreview = new Audio();
    musicPreview.addEventListener("ended", () => { musicPreviewId = ""; syncPreviewButtons(); });
  }
  if (musicPreviewId === trackId && !musicPreview.paused) {
    musicPreview.pause();
    musicPreviewId = "";
    syncPreviewButtons();
    return;
  }
  musicPreviewId = trackId;
  musicPreview.src = `/music/${encodeURIComponent(track.file)}`;
  musicPreview.play().catch((error) => {
    musicPreviewId = "";
    syncPreviewButtons();
    showToast(error?.name === "NotAllowedError"
      ? "浏览器拦截了自动播放，再点一次「试听」即可。"
      : "这段音频浏览器放不了，可以下载后本地试听。");
  });
  syncPreviewButtons();
}

function syncPreviewButtons() {
  document.querySelectorAll("[data-preview-music]").forEach((button) => {
    const playing = button.dataset.previewMusic === musicPreviewId;
    button.textContent = playing ? "停止" : "试听";
  });
}

let musicModalTarget = "create";

function updateMusicCountBadges(total) {
  const text = String(total || 0);
  const count = $("#music-count");
  if (count) count.textContent = text;
  $$("[data-music-count]").forEach((el) => { el.textContent = text; });
}

// 点「用这首」= 锁定这一首具体曲目（music_track_id），同时把情绪显示对齐。
// 后端拿到 music_track_id 会精确使用该曲目，不再从同情绪里随机挑。
function musicPickNote(track) {
  const name = track?.name || track?.title || track?.id || "";
  const rights = track?.rights_label ? ` · ${track.rights_label}` : "";
  return name ? `已选：${name}${rights}` : "";
}

function setPickedMusic(track, target = "create") {
  if (target === "draft") {
    const hidden = $(".wizard-body [data-input-field='music_track_id']");
    const note = $("#draft-music-track-note");
    const clear = $(".wizard-body [data-clear-music-track]");
    if (hidden) hidden.value = track?.id || "";
    if (note) note.textContent = musicPickNote(track);
    if (clear) clear.hidden = !track?.id;
    return;
  }
  const form = $("#create-form");
  const hidden = form?.querySelector("[name='music_track_id']");
  const note = $("#music-track-note");
  const clear = $("#clear-music-track");
  if (hidden) hidden.value = track?.id || "";
  if (note) note.textContent = musicPickNote(track);
  if (clear) clear.hidden = !track?.id;
}

function pickMusicTrack(trackId) {
  const library = state.musicLibrary;
  const track = (library?.tracks || []).find((t) => t.id === trackId);
  if (!track) return;
  const moods = (state.catalog?.music_moods || []).filter((m) => m !== "无音乐");
  const mood = (track.moods || []).find((m) => moods.includes(m));
  const target = musicModalTarget === "draft" ? "draft" : "create";
  const select = document.querySelector(
    target === "draft" ? ".wizard-body [data-input-field='music_mood']" : "#create-form [name='music_mood']"
  );
  if (select && mood) {
    select.value = mood;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }
  setPickedMusic(track, target);
  if (target === "draft") state.wizardDirty = true;
  closeMusicLibrary({ restoreFocus: true });
  showToast(`已选定曲目「${track.name || track.title || track.id}」${track.rights_label ? ` · ${track.rights_label}` : ""}，生成时直接使用这一首。`);
}

let musicModalOpener = null;

function closeMusicLibrary({ restoreFocus = true } = {}) {
  const modal = $("#music-modal");
  if (musicPreview) musicPreview.pause();
  musicPreviewId = "";
  syncPreviewButtons();
  if (modal) modal.hidden = true;
  if (restoreFocus && musicModalOpener?.isConnected && typeof musicModalOpener.focus === "function") {
    musicModalOpener.focus();
  }
  musicModalOpener = null;
}

async function openMusicLibrary(target = "create") {
  const modal = $("#music-modal");
  if (!modal) return;
  musicModalOpener = typeof HTMLElement !== "undefined" && document.activeElement instanceof HTMLElement ? document.activeElement : null;
  musicModalTarget = target === "draft" ? "draft" : "create";
  try {
    const library = await loadMusicLibrary();
    updateMusicCountBadges(library.total);
    const moodSelect = $("#music-filter-mood");
    if (moodSelect && moodSelect.options.length <= 1) {
      (library.moods || []).forEach((m) => moodSelect.add(new Option(m, m)));
    }
    const styleSelect = $("#music-filter-style");
    if (styleSelect && styleSelect.options.length <= 1) {
      (library.styles || []).forEach((s) => styleSelect.add(new Option(s, s)));
    }
    renderMusicList(
      library,
      moodSelect?.value || "",
      styleSelect?.value || "",
      $("#music-filter-rights")?.value || "",
    );
    modal.hidden = false;
    ($("#music-filter-mood") || $("#music-modal-close"))?.focus?.({ preventScroll: true });
  } catch (error) {
    musicModalOpener = null;
    showToast("曲库加载失败，请确认服务已启动。");
  }
}

function bindMusicLibrary() {
  // 手动改情绪或选「无音乐」时清掉具体曲目锁定：用户的显式改动优先。
  const moodSelect = document.querySelector("#create-form [name='music_mood']");
  if (moodSelect) {
    moodSelect.addEventListener("change", () => {
      const hidden = document.querySelector("#create-form [name='music_track_id']");
      if (hidden && hidden.value) setPickedMusic(null);
    });
  }
  const browse = $("#browse-music");
  if (browse) browse.addEventListener("click", () => openMusicLibrary("create"));
  const clearCreateMusic = $("#clear-music-track");
  if (clearCreateMusic) clearCreateMusic.addEventListener("click", () => setPickedMusic(null, "create"));
  const close = $("#music-modal-close");
  if (close) close.addEventListener("click", () => closeMusicLibrary());
  const modal = $("#music-modal");
  if (modal) modal.addEventListener("click", (event) => {
    if (event.target === modal) closeMusicLibrary();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("#music-modal")?.hidden) {
      event.preventDefault();
      closeMusicLibrary();
    }
  });
  const list = $("#music-list");
  if (list) list.addEventListener("click", (event) => {
    const pick = event.target.closest("[data-pick-music]");
    if (pick) { pickMusicTrack(pick.dataset.pickMusic); return; }
    const preview = event.target.closest("[data-preview-music]");
    if (preview) toggleMusicPreview(preview.dataset.previewMusic);
  });
  const rerenderMusicList = async () => {
    const library = await loadMusicLibrary();
    renderMusicList(
      library,
      $("#music-filter-mood")?.value || "",
      $("#music-filter-style")?.value || "",
      $("#music-filter-rights")?.value || "",
    );
  };
  for (const selector of ["#music-filter-mood", "#music-filter-style", "#music-filter-rights"]) {
    $(selector)?.addEventListener("change", rerenderMusicList);
  }
  // 首次加载就把曲目数填进按钮文案
  loadMusicLibrary().then((library) => {
    updateMusicCountBadges(library.total);
  }).catch(() => {});
}

boot();
