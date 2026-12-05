// One narration source per shot; plans/previews use the same unsaved snapshot.
let voiceStudioRevision = 0;
let voiceStudioTimer;
let voiceStudioBusy = false;
let voiceStudioSelection = "";

function voiceStyleOptions(value, inherit = false) {
  const styles = state.catalog?.voice_styles || {};
  return `${inherit ? `<option value="inherit" ${value === "inherit" ? "selected" : ""}>跟随全局</option>` : ""}${Object.entries(styles).map(([key, item]) => `<option value="${key}" ${value === key ? "selected" : ""}>${escapeHtml(item.label)}</option>`).join("")}`;
}

function voiceStudioMarkup(task) {
  const input = task.input;
  return `<section class="voice-studio" aria-label="配音工作台">
    <div class="voice-studio-heading"><div><span class="section-index">VOICE STUDIO</span><h5>把文字放进声音轨道</h5></div><span class="voice-badge">整句连读 · 轻量调校</span></div>
    <div class="voice-library">${(state.catalog?.voice_library || []).map(item => {
      const cardEngine = item.engine || "edge";
      const badge = cardEngine === "seed" ? "豆包 Seed-TTS" : cardEngine === "minimax" ? "MiniMax 自然语音" : "联网神经音色";
      return `<button type="button" class="voice-card" data-voice-preset="${escapeHtml(item.voice)}" data-voice-engine="${escapeHtml(cardEngine)}" data-voice-style="${item.style}"><strong>${escapeHtml(item.voice)}</strong><small>${escapeHtml(item.description)}</small><span>${badge}</span></button>`;
    }).join("")}
      <button type="button" class="voice-card voice-external" data-voice-upload><strong>上传配音音频</strong><small>使用录音或已制作的配音</small><span>按镜头绑定音频</span></button>
    </div>
    <div class="review-settings-grid">
      <label>声音来源<select data-input-field="voice_engine">${[["configured","跟随服务端配置"],...(input.voice_engine==="reselect" ? [["reselect","请选择新音色"]] : []),...(Object.keys(state.catalog?.bank_voices || {}).length ? [["voicebank","服务端声库"]] : []),...(state.catalog?.voice_groups?.length ? state.catalog.voice_groups.map(group => [group.engine, group.label]) : [
        ...(Object.keys(state.catalog?.seed_voices || {}).length ? [["seed","豆包 Seed-TTS 语音"]] : []),
        ...(Object.keys(state.catalog?.minimax_voices || {}).length ? [["minimax","MiniMax 自然语音"]] : []),
      ]),["edge","神经音色（联网）"],["windows","Windows 系统语音（本地）"],["upload","上传配音音频"]].map(([key,label])=>`<option value="${key}" ${input.voice_engine===key ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      <label>全局语气<select data-input-field="voice_style">${voiceStyleOptions(input.voice_style || "natural")}</select></label>
      <label>自动语气强度<input data-input-field="voice_expressiveness" type="number" min="0" max="1" step="0.1" value="${input.voice_expressiveness ?? 0.5}" /></label>
    </div>
    <p class="section-note">服务端声库和联网神经音色均可逐镜试听。自动语气规划随引擎能力应用，句内声调由语音模型处理。0 为关闭自动变化，局部手动设置仍生效。旁白改动后，失焦自动更新下方整句参数。</p>
    <p class="section-note" id="voice-engine-capabilities" role="status"></p>
    <div class="voice-source-note" id="voice-source-note"></div>
    <div class="voice-toolbar"><button type="button" data-voice-preview="all">合成整轨试听</button><button type="button" data-voice-preview="selected">试听选中片段</button><button type="button" data-voice-script>下载轨道文本</button><span id="voice-timing">时间轴：分镜预估</span></div>
    <div class="voice-timeline" id="voice-timeline" aria-label="旁白片段时间轴">${task.shots.map(shot=>`<button type="button" data-select-voice="${escapeHtml(shot.id)}" style="flex:${Number(shot.duration_sec)||1}"><small>镜头 ${shot.order}</small><span>${escapeHtml(shot.narration)}</span></button>`).join("")}</div>
    <div id="voice-parameter-lane" class="voice-parameter-lane" aria-live="polite"></div>
    ${task.shots.map(shot=>`<div class="voice-clip-editor" data-voice-clip="${escapeHtml(shot.id)}" hidden>
      <div class="voice-clip-heading"><strong>片段 ${shot.order} · ${escapeHtml(shot.title)}</strong><small>${shot.audio_local_path ? "已绑定导入音频；修改文字不会改变原录音" : "文字自动来自本镜头旁白"}</small>${shot.audio_local_path ? `<button type="button" class="text-button" data-clear-voice="${escapeHtml(shot.id)}">解除音频绑定</button>` : ""}</div>
      <label>旁白文本<textarea data-shot-field="narration" data-shot-id="${escapeHtml(shot.id)}">${escapeHtml(shot.narration)}</textarea></label>
      <div class="review-settings-grid">
        <label>片段语气<select data-shot-field="voice_style" data-shot-id="${escapeHtml(shot.id)}">${voiceStyleOptions(shot.voice_style || "inherit", true)}</select></label>
        <label>局部语速倍率<input type="number" min="0.75" max="1.25" step="0.01" data-shot-field="voice_rate_scale" data-shot-id="${escapeHtml(shot.id)}" value="${shot.voice_rate_scale ?? 1}" /></label>
        <label>局部音高偏移 (Hz)<input type="number" min="-20" max="20" step="1" data-shot-field="voice_pitch_offset" data-shot-id="${escapeHtml(shot.id)}" value="${shot.voice_pitch_offset ?? 0}" /></label>
        <label>片段后停顿（秒）<input type="number" min="0" max="1.5" step="0.05" placeholder="自动：0.15" data-shot-field="voice_pause_after" data-shot-id="${escapeHtml(shot.id)}" value="${shot.voice_pause_after ?? ""}" /></label>
      </div>
    </div>`).join("")}
    <div class="voice-preview-status" id="voice-preview-status" role="status">试听仅生成配音，不生成画面，也不会保存草稿改动。</div>
    <audio id="voice-preview-player" controls preload="none" hidden></audio>
    <a id="voice-download" hidden download>下载本次试听 WAV</a>
  </section>`;
}

function collectVoiceSnapshot() {
  const input = {};
  $$("[data-input-field]").forEach(field => {
    const value = field.type === "checkbox" ? field.checked : field.type === "number" ? Number(field.value) : field.value;
    input[field.dataset.inputField] = value;
  });
  const shots = {};
  $$("[data-shot-field]").forEach(field => {
    const key = field.dataset.shotField;
    if (!["narration", "subtitle", "voice_style", "voice_rate_scale", "voice_pitch_offset", "voice_pause_after"].includes(key)) return;
    const id = field.dataset.shotId;
    shots[id] ||= {id};
    shots[id][key] = key === "voice_pause_after" && field.value === "" ? null : field.type === "number" ? Number(field.value) : field.value;
  });
  return {input, shots:Object.values(shots)};
}

function selectVoiceClip(id) {
  voiceStudioSelection = id;
  $$("[data-voice-clip]").forEach(el => { el.hidden = el.dataset.voiceClip !== id; });
  $$("[data-select-voice]").forEach(el => {
    el.classList.toggle("selected", el.dataset.selectVoice === id);
    el.setAttribute("aria-pressed", String(el.dataset.selectVoice === id));
  });
  $$("[data-parameter-clip]").forEach(el => { el.hidden = el.dataset.parameterClip !== id; });
}

function effectiveVoiceEngine(engine) {
  return engine === "configured" ? (state.catalog?.default_voice_engine || "configured") : engine;
}

function refreshVoiceSource() {
  const engine = draftFieldValue("voice_engine");
  const activeEngine = effectiveVoiceEngine(engine);
  const voice = draftFieldValue("voice");
  const silent = voice === "无配音";
  const note = $("#voice-source-note");
  if (note) {
    note.textContent = silent
      ? "已设为无配音：成片不保留人声旁白，下方调校与试听已停用。"
      : activeEngine === "seed"
      ? `豆包 Seed-TTS 语音（${state.catalog?.seed_model || "seed-tts-2.0"}）：通过 TokenDance Ark 网关合成；支持语速，不支持这里的音高调校。`
      : activeEngine === "voicebank" ? "使用已配置的声库音色 ID。"
      : activeEngine === "minimax"
      ? "MiniMax 自然语音：句间呼吸和语气由声学模型生成；支持语速，不支持这里的音高调校。"
      : activeEngine === "upload"
      ? "上传配音模式：在下方选择镜头并上传音频，每镜都需绑定音频；缺失时会提示补齐。上传音频保留原有音高与语速。也可以选择其他合成来源，只用上传音频覆盖个别镜头。"
      : activeEngine === "windows" ? "本地模式使用已安装的 Windows 声音，不使用上方神经音色；支持语速，不支持这里的音高调校。"
      : activeEngine === "edge" ? "将使用所选神经音色；连接失败会明确报错，可自行切换本地语音。"
      : "实际音源由服务端配置决定；试听后会显示实际引擎和音色。";
  }
  $$(".voice-card").forEach(el => el.classList.toggle(
    "active",
    !silent && (el.hasAttribute("data-voice-upload")
      ? activeEngine === "upload"
      : (el.dataset.voiceEngine || "edge") === activeEngine && el.dataset.voicePreset === voice)
  ));
  const noPitch = silent || ["voicebank", "windows", "upload", "minimax", "seed"].includes(activeEngine);
  $$("[data-input-field='voice_pitch'], [data-shot-field='voice_pitch_offset']").forEach(el => {
    el.disabled = noPitch;
    el.title = silent ? "当前已设为无配音" : el.disabled ? "当前声音来源不应用 Hz 音高偏移" : "";
  });
  $$("[data-input-field='voice_rate'], [data-input-field='voice_volume'], [data-input-field='voice_style'], [data-input-field='voice_expressiveness'], [data-shot-field='voice_style'], [data-shot-field='voice_rate_scale'], [data-shot-field='voice_pause_after']").forEach(el => {
    el.disabled = silent;
    el.title = silent ? "当前已设为无配音" : "";
  });
  $$("[data-voice-preview]").forEach(el => {
    el.disabled = voiceStudioBusy || silent;
    el.title = silent ? "当前已设为无配音，请先选择音色或上传音频后再试听" : "";
  });
}

function renderVoicePlan(plan) {
  const naturalPitch = ["voicebank", "minimax", "seed"].includes(effectiveVoiceEngine(draftFieldValue("voice_engine")));
  $("#voice-timing").textContent = `${plan.timing === "measured" ? "本次试听实测" : "分镜预估（合成后更新）"} · ${Number(plan.duration).toFixed(2)} s`;
  for (const clip of plan.clips) {
    const button = $$("[data-select-voice]").find(el => el.dataset.selectVoice === clip.shot_id);
    if (button) {
      button.style.flex = Math.max(0.1, clip.end - clip.start);
      button.querySelector("small").textContent = `镜头 ${clip.order} · ${clip.start.toFixed(1)}–${clip.end.toFixed(1)}s`;
      button.querySelector("span").textContent = clip.phrases.map(p=>p.text).join("");
    }
  }
  $("#voice-parameter-lane").innerHTML = plan.clips.map(clip=>`<div data-parameter-clip="${escapeHtml(clip.shot_id)}"><small>${clip.uploaded ? "导入音频 · 以下调校不作用于原录音" : "整句参数（随旁白自动更新）"}</small><div class="voice-phrase-list">${clip.phrases.map(p=>`<div><span>${escapeHtml(p.text)}</span><b>${p.rate.toFixed(2)}× · ${naturalPitch ? "模型自然语调" : `${p.pitch_hz >= 0 ? "+" : ""}${p.pitch_hz} Hz`}</b><small>${escapeHtml(p.reason)}</small></div>`).join("")}</div></div>`).join("");
  selectVoiceClip(voiceStudioSelection);
}

function invalidateVoicePreview() {
  voiceStudioRevision++;
  const player = $("#voice-preview-player");
  if (player) { player.pause(); player.hidden = true; player.removeAttribute("src"); player.load(); }
  if ($("#voice-download")) $("#voice-download").hidden = true;
  if ($("#voice-preview-status")) $("#voice-preview-status").textContent = "参数或文字已更改，请重新合成试听。";
}

async function requestVoicePlan(taskId) {
  const revision = ++voiceStudioRevision;
  try {
    const plan = await api(`/api/tasks/${taskId}/voice-plan`, {method:"POST", body:JSON.stringify(collectVoiceSnapshot())});
    if (revision === voiceStudioRevision && state.latestTaskId === taskId && $("#voice-timeline")) renderVoicePlan(plan);
  } catch (error) {
    if (revision === voiceStudioRevision && $("#voice-preview-status")) $("#voice-preview-status").textContent = error.message;
  }
}

async function previewVoice(taskId, selected) {
  if (voiceStudioBusy) return;
  clearTimeout(voiceStudioTimer);
  const snapshot = collectVoiceSnapshot();
  if (selected) snapshot.shot_id = voiceStudioSelection;
  const revision = ++voiceStudioRevision;
  voiceStudioBusy = true;
  $$("[data-voice-preview]").forEach(el => { el.disabled = true; });
  $("#voice-preview-status").textContent = "正在合成真实配音，首次连接可能需要一些时间…";
  try {
    const result = await api(`/api/tasks/${taskId}/voice-preview`, {method:"POST", body:JSON.stringify(snapshot)});
    if (revision !== voiceStudioRevision || state.latestTaskId !== taskId || !$("#voice-preview-player")) return;
    if (!selected) renderVoicePlan(result);
    const player = $("#voice-preview-player");
    player.src = result.audio_url;
    player.hidden = false;
    const download = $("#voice-download");
    download.href = result.audio_url;
    download.hidden = false;
    const sourceLabel = `${result.provider} / ${result.model}`;
    $("#voice-preview-status").textContent = `已生成 ${result.duration.toFixed(2)} 秒 · ${sourceLabel}${result.rate_scale > 1 ? ` · 时长适配提速 ${result.rate_scale}×` : ""}。${result.warnings.join(" ")}`;
    player.ontimeupdate = () => {
      const active = result.traces.find(t => player.currentTime >= t.start && player.currentTime < t.end);
      $$("[data-select-voice]").forEach(el => el.classList.toggle("playing", el.dataset.selectVoice === active?.shot_id));
    };
    player.onended = () => $$("[data-select-voice]").forEach(el => el.classList.remove("playing"));
  } catch (error) {
    if (revision === voiceStudioRevision && $("#voice-preview-status")) $("#voice-preview-status").textContent = `试听失败：${error.message}`;
  } finally {
    voiceStudioBusy = false;
    refreshVoiceSource();
  }
}

function syncVoiceEngineControls() {
  // 引擎能力不同：能真正应用音高/语气的才开放输入，其余禁用并说明，
  // 避免"调了没效果"的假选项。
  const engineField = $("[data-input-field='voice_engine']");
  if (!engineField) return;
  const engine = engineField.value;
  const pitch = $("[data-input-field='voice_pitch']");
  if (pitch) {
    const supported = ["edge", "minimax", "minimax-turbo", "mimo"].includes(engine);
    pitch.disabled = !supported;
    pitch.title = supported ? "" : "该引擎不支持手动音高";
  }
  for (const field of ["voice_style", "voice_expressiveness"]) {
    const el = $(`[data-input-field='${field}']`);
    // 语气通过"语速 + 音高"的短语级微调生效；豆包/Qwen/可灵至少应用语速
    // 那一半，所以不整项禁用，只在下方说明能力差异。
    if (el) el.disabled = false;
  }
  const note = $("#voice-engine-capabilities");
  if (!note) return;
  note.textContent = engine === "edge"
    ? "Edge：可调语速、音高与自动语气。"
    : ["minimax", "minimax-turbo"].includes(engine)
      ? "MiniMax：语速、音高与语气微调都生效；句内语气由模型自带。"
      : engine === "mimo"
        ? "MiMo：语速与音高通过自然语言指令控制；语气由所选音色描述决定。"
        : ["doubao", "qwen", "kling"].includes(engine)
          ? "该引擎应用语速与节奏；音高由上游声学模型固定，音高输入已禁用。"
          : "";
}

function bindVoiceStudio(task) {
  voiceStudioRevision++;
  clearTimeout(voiceStudioTimer);
  if (!$(".voice-studio")) return;
  if (!task.shots.some(s => s.id === voiceStudioSelection)) voiceStudioSelection = task.shots[0]?.id || "";
  selectVoiceClip(voiceStudioSelection);
  $$("[data-select-voice]").forEach(el => el.addEventListener("click", ()=>selectVoiceClip(el.dataset.selectVoice)));
  $$("[data-voice-preview]").forEach(el => { el.disabled = voiceStudioBusy; el.addEventListener("click", ()=>previewVoice(task.id, el.dataset.voicePreview === "selected")); });
  const changed = () => {
    invalidateVoicePreview(); refreshVoiceSource(); syncAttachPanels();
    if (typeof refreshNarrationMeters === "function") refreshNarrationMeters(task);
    clearTimeout(voiceStudioTimer);
    voiceStudioTimer = setTimeout(()=>requestVoicePlan(task.id), 350);
  };
  const syncVoiceControl = (target) => {
    if (target.dataset.inputField === "voice") {
      const engineField = $("[data-input-field='voice_engine']");
      if (engineField) engineField.value = target.selectedOptions[0]?.dataset.engine || "configured";
    }
    if (target.dataset.inputField === "voice_engine") {
      const voice = $("[data-input-field='voice']");
      const engine = target.value;
      if (voice && engine !== "configured") {
        const match = Array.from(voice.options).find(option => option.dataset.engine === engine);
        if (match && voice.selectedOptions[0]?.dataset.engine !== engine) voice.value = match.value;
      } else if (voice && engine === "configured" && ["上传配音音频", "请选择新音色"].includes(voice.value)) {
        const defaultEngine = state.catalog?.default_voice_engine || "edge";
        const fallback = Array.from(voice.options).find(option => option.dataset.engine === defaultEngine)
          || Array.from(voice.options).find(option => option.dataset.engine === "edge")
          || voice.options[0];
        if (fallback) voice.value = fallback.value;
      }
    }
  };
  // 分步工作台里旁白编辑器在 .voice-studio 外面，监听必须挂在整页步骤容器上，
  // 否则在上面改了逐镜旁白，下面的整句参数不会跟着更新。
  const voicePanel = $(".wizard-body") || $(".voice-studio");
  const voiceInputs = ["voice", "voice_rate", "voice_pitch", "voice_volume", "voice_engine", "voice_style", "voice_expressiveness", "duration"];
  const voicePlanField = (target) => Boolean(
    voiceInputs.includes(target.dataset.inputField) ||
    ["narration", "subtitle", "voice_style", "voice_rate_scale", "voice_pitch_offset", "voice_pause_after", "duration_sec"].includes(target.dataset.shotField)
  );
  const localChanged = () => {
    invalidateVoicePreview(); refreshVoiceSource(); syncAttachPanels();
    if (typeof refreshNarrationMeters === "function") refreshNarrationMeters(task);
    clearTimeout(voiceStudioTimer);
  };
  if (voicePanel) voicePanel.addEventListener("input", event => {
    syncVoiceControl(event.target);
    syncVoiceEngineControls();
    if (event.target.matches("[data-input-field], [data-shot-field]") && voicePlanField(event.target)) {
      if (event.target.dataset.shotField === "narration") {
        syncNarrationFields(event.target.dataset.shotId, event.target.value, event.target);
      }
      localChanged();
    }
  });
  if (voicePanel) voicePanel.addEventListener("change", event => {
    syncVoiceControl(event.target);
    syncVoiceEngineControls();
    if (event.target.matches("[data-input-field], [data-shot-field]") && voicePlanField(event.target)) {
      if (event.target.dataset.shotField === "narration") {
        syncNarrationFields(event.target.dataset.shotId, event.target.value, event.target);
      }
      localChanged();
      requestVoicePlan(task.id);
    }
  });
  $$("[data-voice-preset]").forEach(el => el.addEventListener("click", ()=>{
    const voiceField = $("[data-input-field='voice']");
    const engineField = $("[data-input-field='voice_engine']");
    const styleField = $("[data-input-field='voice_style']");
    if (voiceField) voiceField.value = el.dataset.voicePreset;
    if (engineField) engineField.value = el.dataset.voiceEngine || "edge";
    if (styleField) styleField.value = el.dataset.voiceStyle;
    state.wizardDirty = true;
    syncVoiceEngineControls();
    changed();
  }));
  const uploadVoice = $("[data-voice-upload]");
  if (uploadVoice) uploadVoice.addEventListener("click", ()=>{
    const engineField = $("[data-input-field='voice_engine']");
    const voiceField = $("[data-input-field='voice']");
    if (engineField) engineField.value = "upload";
    if (voiceField) voiceField.value = "上传配音音频";
    state.wizardDirty = true;
    syncVoiceEngineControls();
    changed();
    $("[data-when='voice-upload']")?.scrollIntoView({behavior:"smooth", block:"center"});
    $("#voice-file")?.focus({preventScroll:true});
  });
  const voiceScript = $("[data-voice-script]");
  if (voiceScript) voiceScript.addEventListener("click", ()=>{
    const snapshot = collectVoiceSnapshot();
    const text = snapshot.shots.map((shot,i)=>`镜头 ${i+1} / ${shot.id}\n${shot.narration}`).join("\n\n");
    const url = URL.createObjectURL(new Blob([text], {type:"text/plain;charset=utf-8"}));
    const link = document.createElement("a"); link.href = url; link.download = `${task.id}-旁白轨道.txt`; link.click();
    setTimeout(()=>URL.revokeObjectURL(url), 1000);
  });
  $$("[data-clear-voice]").forEach(el => el.addEventListener("click", async ()=>{
    el.disabled = true;
    try {
      if (!await saveDraft(task.id, {refresh: false, notify: false})) return;
      const updated = await api(`/api/tasks/${task.id}/shots/${el.dataset.clearVoice}`, {method:"PATCH",body:JSON.stringify({clear_audio:true})});
      renderTask(updated);
      showToast("已解除片段的音频绑定，可选择神经音色重新合成。");
    } catch(error) {
      showToast(error.message);
    } finally {
      if (el.isConnected) el.disabled = false;
    }
  }));
  refreshVoiceSource();
  syncVoiceEngineControls();
  requestVoicePlan(task.id);
}
