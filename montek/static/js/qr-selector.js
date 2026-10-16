/* A scanned dossier fills the current field; choosing it never submits the form. */
(() => {
  "use strict";
  const translate = value => window.MONTEK_I18N?.[value] || value;
  function repairId(value) {
    if (typeof value !== "string" || !/^[0-9]{1,200}$/.test(value)) return null;
    const id=value.replace(/^0+/, ""), maximum="9223372036854775807";
    return id && (id.length < maximum.length || (id.length === maximum.length && id <= maximum)) ? id : null;
  }
  const selectors = [...document.querySelectorAll('select[name="repair_id"]')];
  if (!selectors.length || !window.MONTEK_QR_CAMERA) return;

  const dialog = document.createElement("dialog");
  dialog.id = "qr-picker-dialog";
  dialog.className = "qr-picker-dialog";
  dialog.setAttribute("aria-labelledby", "qr-picker-title");
  dialog.innerHTML = `<div class="qr-picker-heading"><div><p class="eyebrow" data-qr-picker-eyebrow></p><h2 id="qr-picker-title"></h2></div><button type="button" class="icon-button qr-picker-close" data-qr-picker-close aria-label=""></button></div>
    <div class="qr-picker-frame"><video autoplay playsinline muted hidden></video><div class="qr-picker-placeholder"><svg class="icon" aria-hidden="true"><use href="#i-qr"></use></svg><span data-qr-picker-hint></span></div><div class="qr-picker-reticle" aria-hidden="true" hidden></div></div>
    <p class="qr-picker-feedback" role="status" aria-live="polite"></p>
    <div class="qr-secure-help" data-qr-picker-secure-help hidden><p data-qr-picker-secure-text></p><a href="/camera/setup" class="button secondary" data-qr-picker-setup></a></div>
    <div class="qr-picker-actions"><button type="button" class="button primary" data-qr-picker-camera><svg class="icon" aria-hidden="true"><use href="#i-qr"></use></svg><span></span></button><button type="button" class="button secondary" data-qr-picker-import><svg class="icon" aria-hidden="true"><use href="#i-image"></use></svg><span></span></button></div>
    <input type="file" accept="image/*" data-qr-picker-file hidden>`;
  document.body.append(dialog);
  window.MONTEK_DIALOGS?.register(dialog);
  if (typeof dialog.showModal !== 'function') return;

  const video = dialog.querySelector("video");
  const placeholder = dialog.querySelector(".qr-picker-placeholder");
  const reticle = dialog.querySelector(".qr-picker-reticle");
  const feedback = dialog.querySelector(".qr-picker-feedback");
  const fileInput = dialog.querySelector("[data-qr-picker-file]");
  const cameraButton = dialog.querySelector("[data-qr-picker-camera]");
  const importButton = dialog.querySelector("[data-qr-picker-import]");
  const closeButton = dialog.querySelector("[data-qr-picker-close]");
  const secureHelp = dialog.querySelector("[data-qr-picker-secure-help]");
  dialog.querySelector("[data-qr-picker-eyebrow]").textContent = translate("Dossier");
  dialog.querySelector("#qr-picker-title").textContent = translate("Scanner le QR d’un dossier");
  dialog.querySelector("[data-qr-picker-hint]").textContent = translate("Placez le QR dans le cadre.");
  closeButton.textContent = "×";
  closeButton.setAttribute("aria-label", translate("Fermer"));
  cameraButton.querySelector("span").textContent = translate("Scanner en direct");
  importButton.querySelector("span").textContent = translate("Importer une photo");
  fileInput.setAttribute("aria-label", translate("Importer une photo du QR"));
  dialog.querySelector("[data-qr-picker-secure-text]").textContent = translate("Ouvrez lancer.bat, choix 1, puis l’adresse HTTPS affichée.");
  dialog.querySelector("[data-qr-picker-setup]").textContent = translate("Configurer la caméra sur téléphone");

  let activeSelect = null, opener = null;
  let selectionEpoch = 0, imageEpoch = 0, resolved = false;
  const previews = new WeakMap();
  const statusKeys = {"À diagnostiquer":"diagnosis", "En réparation":"repair", "En attente de pièces":"parts", "Réparation terminée":"completed", "Prêt":"ready", "Remis":"handed-over", "Annulé":"cancelled"};

  function say(message) { feedback.textContent = translate(message); }
  const reader = window.MONTEK_QR_CAMERA.create({video,onRead:usePayload,onStatus:say,
    hint:"Placez le QR dans le cadre. Le dossier est sélectionné automatiquement.",onState:({active,pending})=>{
    cameraButton.disabled=pending;
    cameraButton.querySelector("span").textContent=translate(active ? "Relancer la caméra" : "Scanner en direct");
    placeholder.hidden=active; reticle.hidden=!active;
    secureHelp.hidden=window.MONTEK_QR_CAMERA.available();
  }});
  function stopCamera() { reader.stop(); }
  function dismiss() {
    stopCamera();
    selectionEpoch++;
    imageEpoch++;
    activeSelect = null;
    if (dialog.open) dialog.close();
    opener?.focus();
  }
  function decode(source) {
    const data=reader.decodeImage(source);
    return data ? {data} : null;
  }
  function repairBase(select) { return (select.dataset.summaryBase || "/repairs").replace(/\/$/, ""); }
  function renderPreview(select, id, option, summary) {
    const preview = previews.get(select);
    if (!preview) return;
    preview.replaceChildren();
    const body = document.createElement("div");
    const title = document.createElement("strong");
    const detail = document.createElement("span");
    title.textContent = summary ? [summary.brand, summary.model].filter(Boolean).join(" ") : option.textContent;
    detail.textContent = summary ? `#${String(id).padStart(4,"0")} · ${summary.client}` : translate("Dossier sélectionné");
    body.append(title, detail);
    if (summary?.status) {
      const status = document.createElement("span");
      status.className = `badge status-${statusKeys[summary.status] || "neutral"}`;
      status.dataset.status = summary.status;
      status.textContent = translate(summary.status);
      body.append(status);
    }
    const link = document.createElement("a");
    link.className = "qr-preview-link";
    link.href = `${repairBase(select)}/${id}`;
    link.textContent = translate("Voir le dossier");
    preview.append(body, link);
    preview.hidden = false;
  }
  async function enrich(select, id, option, epoch) {
    try {
      const response = await fetch(`${repairBase(select)}/${id}/summary`, {credentials:"same-origin", headers:{Accept:"application/json"}});
      if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) return;
      const summary = await response.json();
      if (selectionEpoch !== epoch || select.value !== id || repairId(String(summary.id)) !== id) return;
      renderPreview(select, id, option, summary);
    } catch (_) { /* The local option remains usable if the network is interrupted. */ }
  }
  function usePayload(payload) {
    if (!activeSelect || resolved) return false;
    const match = /^MONTEK:DEVICE:([0-9]+)$/.exec(payload);
    const id = match ? repairId(match[1]) : null;
    if (!id || payload.length > 200) {
      say("Ce QR n’est pas une étiquette d’appareil Montek.");
      return false;
    }
    const option = [...activeSelect.options].find(option => option.value === id && !option.disabled);
    if (!option || activeSelect.disabled) {
      say("Ce dossier n’est pas disponible dans cette liste.");
      return false;
    }
    resolved = true;
    const selected = activeSelect;
    stopCamera();
    selected.value = option.value;
    selected.dispatchEvent(new Event("input", {bubbles:true}));
    selected.dispatchEvent(new Event("change", {bubbles:true}));
    // No form submission or navigation: the user continues the current task.
    dismiss();
    const epoch = selectionEpoch;
    renderPreview(selected, id, option, null);
    enrich(selected, id, option, epoch);
    selected.focus();
    return true;
  }
  async function startCamera() {
    if (activeSelect && !resolved && dialog.open) await reader.start();
  }
  function open(select, button) {
    stopCamera();
    selectionEpoch++;
    imageEpoch++;
    activeSelect = select;
    opener = button;
    resolved = false;
    say("Choisissez un dossier avec son QR.");
    dialog.showModal();
    startCamera();
  }
  function loadPhoto(event) {
    const file = event.target.files?.[0];
    if (!file || !activeSelect) return;
    stopCamera();
    const epoch = ++imageEpoch;
    const select = activeSelect;
    say("Lecture du QR…");
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => {
      try {
        if (epoch !== imageEpoch || activeSelect !== select || !dialog.open) return;
        const code = decode(image);
        if (code) usePayload(code.data);
        else say("Aucun QR détecté. Prenez une photo nette et rapprochée.");
      } catch (error) { say(error.message); }
      finally { URL.revokeObjectURL(url); event.target.value = ""; }
    };
    image.onerror = () => {
      URL.revokeObjectURL(url); event.target.value = "";
      if (epoch === imageEpoch && activeSelect === select) say("Photo non prise en charge. Choisissez un JPEG ou PNG.");
    };
    image.src = url;
  }

  selectors.forEach((select, index) => {
    if (!select.id) {
      let uid = `qr-repair-select-${index}`;
      while (document.getElementById(uid)) uid += "-field";
      select.id = uid;
    }
    let control = select.closest(".qr-select-control");
    if (!control) {
      control = document.createElement("div"); control.className = "qr-select-control";
      select.before(control); control.append(select);
    }
    let button = [...control.querySelectorAll("[data-qr-select-for]")].find(button => button.dataset.qrSelectFor === select.id);
    if (!button) {
      button = document.createElement("button"); button.type = "button";
      button.className = "button secondary qr-select-trigger";
      button.dataset.qrSelectFor = select.id;
      button.innerHTML = `<svg class="icon" aria-hidden="true"><use href="#i-qr"></use></svg><span></span>`;
      button.querySelector("span").textContent = translate("Scanner");
      button.setAttribute("aria-label", translate("Scanner le QR d’un dossier"));
      control.append(button);
    }
    let preview = [...document.querySelectorAll("[data-qr-preview-for]")].find(preview => preview.dataset.qrPreviewFor === select.id);
    if (!preview) {
      preview = document.createElement("div"); preview.className = "qr-selection-preview";
      preview.dataset.qrPreviewFor = select.id; preview.hidden = true;
      preview.setAttribute("role","status"); preview.setAttribute("aria-live","polite");
      control.after(preview);
    }
    previews.set(select, preview);
    button.hidden = false;
    button.disabled = select.disabled;
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-controls", dialog.id);
    button.addEventListener("click", () => open(select, button));
    select.addEventListener("change", () => { preview.hidden = true; });
  });
  cameraButton.addEventListener("click", startCamera);
  importButton.addEventListener("click", () => { stopCamera(); fileInput.click(); });
  fileInput.addEventListener("change", loadPhoto);
  closeButton.addEventListener("click", dismiss);
  dialog.addEventListener("cancel", event => { event.preventDefault(); dismiss(); });
  dialog.addEventListener("close", () => {
    stopCamera();
    if (activeSelect) { selectionEpoch++; imageEpoch++; activeSelect = null; }
  });
  window.addEventListener("pagehide", dismiss);
})();
