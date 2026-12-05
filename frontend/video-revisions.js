const revisionView = {taskId: "", version: "", edit: false, plan: null, comparison: null, timer: null};
const revisionActions = {adjust: "调整原镜头", replace: "替换素材", regenerate: "重新生成该镜"};
const revisionStates = {queued: "等待处理", running: "处理中", ready: "修订完成", failed: "处理失败"};
const revisionEsc = value => escapeHtml(String(value ?? ""));

function revisionPath(task, suffix = "") {
  return "/api/tasks/" + encodeURIComponent(task.id) + "/video-revisions" + suffix;
}

function revisionPost(task, suffix, body = {}) {
  return api(revisionPath(task, suffix), {method: "POST", body: JSON.stringify(body)});
}

function getRevisionView(task) {
  if (revisionView.taskId !== task.id || revisionView.version !== task.video_revisions.current) {
    Object.assign(revisionView, {taskId: task.id, version: task.video_revisions.current, edit: false, plan: null, comparison: null});
  }
  return revisionView;
}

function revisionLabel(revisions, version) {
  const number = version === "original" ? 1 : revisions.items.find(item => item.id === version)?.number;
  return number ? "V" + number : "历史版";
}

function revisionButtonMarkup(task) {
  const revisions = task.video_revisions;
  return !revisions || revisions.missing.length || revisionProgress(revisions)
    || !task.visual_review?.shots.some(row => row.decision.note) ? "" :
    '<button type="button" class="text-button" data-revision-open>根据意见修订</button>';
}

function revisionProgress(revisions) {
  const job = revisions.items.find(item => ["queued", "running"].includes(item.status));
  return job ? "V" + job.number + " " + revisionStates[job.status] + " · " + job.progress + "%" : "";
}

function revisionMarkup(task) {
  const revisions = task.video_revisions;
  if (!revisions) return "";
  const view = getRevisionView(task);
  const busy = Boolean(revisionProgress(revisions));
  const review = task.visual_review;
  return `
    <section class="video-revisions delivery-review" id="video-revisions" aria-labelledby="video-revision-title">
      <div class="revision-heading"><h5 id="video-revision-title">视频修订与版本</h5><strong>当前 ${revisionLabel(revisions, revisions.current)}</strong></div>
      <div data-revision-progress role="status">${revisionProgress(revisions)}</div>
      ${revisions.missing.length ? "<p>修订所需资料缺少 " + revisionEsc(revisions.missing.join("、")) + "。</p>" :
        !review ? '<button type="button" class="text-button" data-revision-prepare>生成逐镜核验证据</button>' :
        !review.shots.some(row => row.decision.note) ? "<p>保存逐镜核验意见后即可修订。</p>" : ""}
      ${view.edit && review && !busy && !revisions.missing.length
        ? (view.plan ? revisionPlanMarkup(task, view.plan) : revisionChoiceMarkup(review)) : ""}
      ${revisionComparisonMarkup(task, view.comparison, busy)}
      <details class="revision-history" ${revisions.items.length ? "open" : ""}>
        <summary>版本记录（${1 + revisions.items.length}）</summary>
        <ul>
          ${revisions.items.slice().reverse().map(item => `
            <li><strong>V${item.number}</strong>
              <span>${item.id === revisions.current ? "当前版本" : revisionStates[item.status]}</span>
              <small>${item.edits.map(edit => revisionEsc("第 " + (task.shots.find(shot => shot.id === edit.shot_id)?.order ?? "?")
                + " 镜 " + revisionActions[edit.action])).join(" · ")}</small>
              ${item.status === "ready" ? `<button type="button" class="text-button" data-revision-compare="${revisionEsc(item.id)}">对比成片</button>` : ""}
              ${["ready", "failed"].includes(item.status) ? `<button type="button" class="text-button" data-revision-notes="${revisionEsc(item.id)}">查看修订记录</button>` : ""}
              ${item.status === "failed" && item.base_version === revisions.current && !busy ?
                `<button type="button" class="text-button" data-revision-retry="${revisionEsc(item.id)}">重试修订</button>` : ""}
              ${item.error ? `<p class="muted">${revisionEsc(item.error)}</p>` : ""}
            </li>`).join("")}
          <li><strong>V1</strong><span>原版${revisions.current === "original" ? " · 当前版本" : ""}</span>
            ${revisions.original?.video_url ? `<a href="${revisionEsc(revisions.original.video_url)}" target="_blank" rel="noopener">播放原版</a>` : ""}
            ${review || revisions.items.length ? '<button type="button" class="text-button" data-revision-notes="original">查看原版核验</button>' : ""}
          </li>
        </ul>
      </details>
      <div data-revision-record></div>
      <p class="muted" data-revision-message role="status"></p>
    </section>`;
}

function revisionChoiceMarkup(review) {
  return `<form data-revision-choose>
    <fieldset><legend>哪些镜头需要修订</legend>
    ${review.shots.filter(row => row.decision.note).map(row => `
      <label><input type="checkbox" name="shot_ids" value="${revisionEsc(row.shot_id)}"
        ${["partial", "mismatch", "unverifiable"].includes(row.decision.status) ? "checked" : ""}>
        第 ${row.order} 镜 ${revisionEsc(row.title)} · ${revisionEsc(row.decision.note)}</label>`).join("")}
    </fieldset>
    <div class="task-links"><button type="submit" class="primary-button">生成修改方案</button>
      <button type="button" class="text-button" data-revision-cancel>取消</button></div>
  </form>`;
}

function revisionPlanMarkup(task, plan) {
  const providers = task.video_revisions.providers;
  return `<form data-revision-plan>
    <h6>确认逐镜修改方案</h6>
    ${plan.edits.map(edit => {
      const shot = task.shots.find(item => item.id === edit.shot_id);
      const value = key => revisionEsc(edit.effects?.[key]);
      return `<fieldset data-revision-edit="${revisionEsc(edit.shot_id)}">
        <legend>第 ${shot.order} 镜 ${revisionEsc(shot.title)}</legend>
        <p>${revisionEsc(edit.reviewer || "审核意见")} · ${revisionEsc(edit.note)}</p>
        <label>操作<select name="action"><option value="manual">请选择操作</option>
          ${Object.entries(revisionActions).filter(([key]) => key !== "regenerate" || providers.length)
            .map(([key, label]) => `<option value="${key}" ${edit.action === key ? "selected" : ""}>${label}</option>`).join("")}
          <option value="skip">跳过此镜头</option></select></label>
        <p class="muted" data-revision-manual hidden>请根据意见选择操作和参数。</p>
        <label data-revision-asset hidden>替换素材<select name="asset_id"><option value="">正在读取素材库</option></select></label>
        <div data-revision-generation hidden>
          <label>生成方式<select name="provider">${providers.map(provider => `<option value="${revisionEsc(provider.name)}"
            ${edit.provider === provider.name ? "selected" : ""}>${revisionEsc(provider.label)}</option>`).join("")}</select></label>
          <label>生成要求<textarea name="instruction" maxlength="1000">${revisionEsc(edit.instruction || edit.note)}</textarea></label>
          <p class="muted" data-revision-charge></p>
        </div>
        <div class="revision-fields" data-revision-effects hidden>
          <label>缩放倍率<input type="number" name="zoom" min="1" max="2" step="any" placeholder="沿用" value="${value("zoom")}"></label>
          <label>横向裁切（0 左，1 右）<input type="number" name="crop_x" min="0" max="1" step="any" placeholder="居中" value="${value("crop_x")}"></label>
          <label>纵向裁切（0 上，1 下）<input type="number" name="crop_y" min="0" max="1" step="any" placeholder="居中" value="${value("crop_y")}"></label>
          <label>亮度增减<input type="number" name="brightness" min="-.25" max=".25" step="any" placeholder="沿用" value="${value("brightness")}"></label>
          <label>色调<select name="tone"><option value="">沿用</option>
            <option value="warm" ${edit.effects?.tone === "warm" ? "selected" : ""}>偏暖</option>
            <option value="cool" ${edit.effects?.tone === "cool" ? "selected" : ""}>偏冷</option></select></label>
          <label data-revision-clip hidden>取段起点（秒）<input type="number" name="clip_start" min="0" max="86400" step="any"
            placeholder="沿用" value="${revisionEsc(edit.clip_start)}"></label>
        </div>
      </fieldset>`;
    }).join("")}
    <div class="task-links"><button type="submit" class="primary-button">确认并开始修订</button>
      <button type="button" class="text-button" data-revision-back>返回选择镜头</button>
      <button type="button" class="text-button" data-revision-cancel>取消</button></div>
  </form>`;
}

function revisionComparisonMarkup(task, id, busy) {
  const revisions = task.video_revisions;
  const item = revisions.items.find(row => row.id === id && row.status === "ready");
  if (!item) return "";
  const base = item.base_version === "original" ? revisions.original : revisions.items.find(row => row.id === item.base_version)?.render;
  if (!base?.video_url || !item.render?.video_url) return "";
  const intervals = item.render.shot_timeline.filter(row => item.edits.some(edit => edit.shot_id === row.shot_id));
  return `<section data-revision-comparison>
    <h6>对比 ${revisionLabel(revisions, item.base_version)} 和 V${item.number}</h6>
    <div class="revision-comparison">
      <figure><figcaption>基准 ${revisionLabel(revisions, item.base_version)}</figcaption>
        <video controls playsinline preload="metadata" src="${revisionEsc(base.video_url)}"></video></figure>
      <figure><figcaption>修订 V${item.number}</figcaption>
        <video controls playsinline preload="metadata" src="${revisionEsc(item.render.video_url)}"></video></figure>
    </div>
    <div class="task-links">
      ${intervals.map(row => `<button type="button" data-revision-seek="${Number(row.start)}" class="text-button">跳到第
        ${task.shots.find(shot => shot.id === row.shot_id)?.order ?? "?"} 镜</button>`).join("")}
      ${item.id !== revisions.current && item.base_version === revisions.current && !busy ?
        `<button type="button" class="primary-button" data-revision-adopt="${revisionEsc(item.id)}">采用修订版</button>` : ""}
    </div>
  </section>`;
}

async function reloadRevisionTask(task, root) {
  const fresh = await api("/api/tasks/" + encodeURIComponent(task.id));
  if (root.isConnected) renderTask(fresh);
}

function bindVideoRevisions(task) {
  clearTimeout(revisionView.timer);
  const root = document.querySelector("#video-revisions");
  if (!root) return;
  const view = getRevisionView(task);
  const message = root.querySelector("[data-revision-message]");
  const on = (selector, event, callback) => root.querySelectorAll(selector).forEach(node => node.addEventListener(event, callback));
  const run = async (button, action) => {
    button.disabled = true;
    message.textContent = "";
    try { await action(); }
    catch (error) { message.textContent = error.message; }
    finally { button.disabled = false; }
  };
  const present = () => {
    if (!root.isConnected) return;
    renderTask(task);
    document.querySelector("#video-revisions")?.scrollIntoView({block: "nearest"});
  };
  document.querySelector("[data-revision-open]")?.addEventListener("click", () => {
    Object.assign(view, {edit: true, plan: null});
    present();
  });
  on("[data-revision-cancel], [data-revision-back]", "click", event => {
    Object.assign(view, {edit: event.currentTarget.hasAttribute("data-revision-back"), plan: null});
    present();
  });
  on("[data-revision-prepare]", "click", event => run(event.currentTarget, async () => {
    await revisionPost(task, "/prepare-review");
    await reloadRevisionTask(task, root);
    const review = document.querySelector("details.delivery-review");
    if (review) review.open = true;
  }));
  on("[data-revision-choose]", "submit", event => {
    event.preventDefault();
    const form = event.currentTarget;
    run(form.querySelector('[type="submit"]'), async () => {
      const shot_ids = new FormData(form).getAll("shot_ids");
      if (!shot_ids.length) throw new Error("请勾选至少一个镜头。");
      const plan = await revisionPost(task, "/plan", {
        base_version: task.video_revisions.current, video_sha256: task.visual_review.video_sha256, shot_ids,
      });
      if (!root.isConnected) return;
      plan.request_id = window.crypto?.randomUUID?.() || ("revision-" + Date.now() + "-" + Math.random().toString(36).slice(2));
      view.plan = plan;
      present();
    });
  });
  root.querySelectorAll("[data-revision-edit]").forEach(fieldset => bindRevisionEdit(task, fieldset, message));
  on("[data-revision-plan]", "submit", event => {
    event.preventDefault();
    const form = event.currentTarget;
    run(form.querySelector('[type="submit"]'), async () => {
      const {request_id, base_version, video_sha256} = view.plan;
      const edits = [...form.querySelectorAll("[data-revision-edit]")].map(row => revisionEditValues(view.plan, row))
        .filter(edit => edit.action !== "skip");
      if (!edits.length || edits.some(edit => edit.action === "manual")) throw new Error("请确认操作，或选择跳过该镜头。");
      const job = await revisionPost(task, "", {request_id, base_version, video_sha256, edits});
      if (!root.isConnected) return;
      Object.assign(view, {edit: false, plan: null, comparison: job.id});
      await reloadRevisionTask(task, root);
    });
  });
  on("[data-revision-compare]", "click", event => {
    view.comparison = event.currentTarget.dataset.revisionCompare;
    present();
    document.querySelector("[data-revision-comparison]")?.scrollIntoView({block: "nearest"});
  });
  on("[data-revision-seek]", "click", event => {
    const second = Number(event.currentTarget.dataset.revisionSeek);
    root.querySelectorAll("[data-revision-comparison] video").forEach(video => {
      video.pause();
      if (video.readyState >= 1) video.currentTime = second;
      else video.addEventListener("loadedmetadata", () => { video.currentTime = second; }, { once: true });
    });
  });
  on("[data-revision-notes]", "click", event => {
    const button = event.currentTarget;
    run(button, () => showRevisionRecord(task, root, button.dataset.revisionNotes));
  });
  on("[data-revision-retry], [data-revision-adopt]", "click", event => {
    const button = event.currentTarget;
    run(button, async () => {
      const id = button.dataset.revisionAdopt || button.dataset.revisionRetry;
      await revisionPost(task, "/" + encodeURIComponent(id) + (button.dataset.revisionAdopt ? "/adopt" : "/retry"));
      await reloadRevisionTask(task, root);
      if (button.dataset.revisionAdopt) showToast("已采用修订版。");
    });
  });
  if (revisionProgress(task.video_revisions)) pollVideoRevision(task, root);
}

async function showRevisionRecord(task, root, id) {
  const item = task.video_revisions.items.find(row => row.id === id);
  const report = !item || item.status === "ready" ? await api(revisionPath(task, "/" + encodeURIComponent(id) + "/visual-review")) : null;
  const target = root.querySelector("[data-revision-record]");
  const edits = (item?.edits || []).map(edit => {
    const order = task.shots.find(shot => shot.id === edit.shot_id)?.order ?? "?";
    const effects = edit.effects || {};
    const parameters = [
      edit.instruction, edit.asset_id, edit.clip_start == null ? "" : "取段起点 " + edit.clip_start + " 秒",
      effects.zoom ? "缩放 " + effects.zoom + " 倍" : "", effects.crop_x == null ? "" : "横向裁切 " + effects.crop_x,
      effects.crop_y == null ? "" : "纵向裁切 " + effects.crop_y, effects.brightness ? "亮度 " + effects.brightness : "",
      effects.tone ? (effects.tone === "warm" ? "偏暖" : "偏冷") : "",
    ];
    return `<li>第 ${order} 镜 · ${revisionActions[edit.action]} ·
      ${[edit.review.reviewer, edit.review.note, ...parameters].filter(Boolean).map(revisionEsc).join(" · ")}</li>`;
  });
  const decisions = (report?.shots || []).map(row => `<li>第 ${row.order} 镜 ·
    ${[SHOT_REVIEW_LABELS[row.decision.status], row.decision.reviewer, row.decision.note].filter(Boolean).map(revisionEsc).join(" · ")}</li>`);
  target.innerHTML = `<h6>${revisionLabel(task.video_revisions, id)} 审核与修订记录</h6>
    ${edits.length ? "<ul>" + edits.join("") + "</ul>" : ""}
    ${decisions.length ? "<ul>" + decisions.join("") + "</ul>" : "<p>暂无成片核验记录。</p>"}`;
  target.scrollIntoView({block: "nearest"});
}

function pollVideoRevision(task, root) {
  revisionView.timer = window.setTimeout(async () => {
    if (!root.isConnected) return;
    try {
      const updated = await api(revisionPath(task));
      if (!root.isConnected) return;
      const progress = revisionProgress(updated);
      root.querySelector("[data-revision-progress]").textContent = progress;
      if (progress) pollVideoRevision(task, root);
      else await reloadRevisionTask(task, root);
    } catch (error) {
      if (!root.isConnected) return;
      root.querySelector("[data-revision-message]").textContent = error.message;
      pollVideoRevision(task, root);
    }
  }, 1500);
}

function bindRevisionEdit(task, fieldset, message) {
  const shot = task.shots.find(row => row.id === fieldset.dataset.revisionEdit);
  const action = fieldset.querySelector('[name="action"]');
  const asset = fieldset.querySelector('[name="asset_id"]');
  const provider = fieldset.querySelector('[name="provider"]');
  let assets = null;
  const update = async () => {
    const mode = action.value;
    fieldset.querySelector("[data-revision-manual]").hidden = mode !== "manual";
    fieldset.querySelector("[data-revision-asset]").hidden = mode !== "replace";
    fieldset.querySelector("[data-revision-generation]").hidden = mode !== "regenerate";
    fieldset.querySelector("[data-revision-effects]").hidden = !Object.keys(revisionActions).includes(mode);
    fieldset.querySelector("[data-revision-clip]").hidden = !(mode === "adjust" && shot.asset_media_type === "video")
      && !(mode === "replace" && asset.selectedOptions[0]?.dataset.type === "video");
    fieldset.querySelector("[data-revision-charge]").textContent = provider.value === "ai-video"
      ? "确认后会请求生成首帧和视频，服务商可能分别收费。" : "确认后会调用画面生成服务，费用以服务商记录为准。";
    if (mode !== "replace" || assets || asset.dataset.loading) return;
    const query = new URLSearchParams({city: task.input.city, entity_id: shot.entity_id || "", shot_tag: shot.shot_tag || "",
      usage: task.input.visual_usage === "publication" ? "publication" : "preview"});
    asset.dataset.loading = "1";
    try {
      const response = await api("/api/library/assets?" + query);
      assets = response.items.filter(item => item.review_status !== "rejected" && item.license_status !== "rejected"
        && (!shot.entity_id || item.entity_id === shot.entity_id));
      asset.innerHTML = `<option value="">${assets.length ? "请选择匹配素材" : "没有匹配的可用素材"}</option>` +
        assets.map(item => `<option value="${revisionEsc(item.id)}" data-type="${revisionEsc(item.asset_type)}">
          ${revisionEsc(item.name)} · ${item.asset_type === "video" ? "视频" : "图片"}</option>`).join("");
    } catch (error) { message.textContent = error.message; }
    finally { delete asset.dataset.loading; }
  };
  [action, asset, provider].forEach(control => control.addEventListener("change", update));
  update();
}

function revisionEditValues(plan, fieldset) {
  const read = name => fieldset.querySelector('[name="' + name + '"]').value;
  const item = plan.edits.find(edit => edit.shot_id === fieldset.dataset.revisionEdit);
  const effects = Object.fromEntries(["zoom", "crop_x", "crop_y", "brightness", "tone"].filter(name => read(name) !== "")
    .map(name => [name, name === "tone" ? read(name) : Number(read(name))]));
  const result = {shot_id: item.shot_id, reviewed_at: item.reviewed_at, action: read("action"), effects};
  if (result.action === "replace") result.asset_id = read("asset_id");
  if (result.action === "regenerate") Object.assign(result, {provider: read("provider"), instruction: read("instruction")});
  if (!fieldset.querySelector("[data-revision-clip]").hidden && read("clip_start") !== "") result.clip_start = Number(read("clip_start"));
  return result;
}
