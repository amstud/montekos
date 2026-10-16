(() => {
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const t = message => window.MONTEK_I18N?.[message] || message;
let qrReader = null, qrResolving = false;

function repairId(value) {
  if (typeof value !== "string" || !/^[0-9]{1,200}$/.test(value)) return null;
  const id=value.replace(/^0+/, ""), maximum="9223372036854775807";
  return id && (id.length < maximum.length || (id.length === maximum.length && id <= maximum)) ? id : null;
}

function feedback(message) {
  const target = document.getElementById("qr-feedback");
  if (target) { target.hidden = false; target.textContent = t(message); }
}
function stopCamera() {
  qrReader?.stop();
}
function decodeImage(source) {
  const data = qrReader?.decodeImage(source);
  return data ? {data} : null;
}
function useCode(value) {
  if(qrResolving) return false;
  const device = /^MONTEK:DEVICE:([0-9]+)$/.exec(value);
  const id = device && repairId(device[1]);
  const locationCode = value.startsWith("MONTEK:LOCATION:") && value.length > 16 && value.length <= 200;
  if ((!id || value.length > 200) && !locationCode) {
    feedback("Ce QR n’est pas une étiquette Montek.");
    return false;
  }
  document.querySelector("[name=payload]").value = id ? `MONTEK:DEVICE:${id}` : value;
  stopCamera();
  if(id) {
    feedback("Ouverture du dossier…");
    qrResolving = true;
    // This optional field belongs to shelf movements. Its old invalid value
    // must not block the browser's validation when opening a device QR.
    document.querySelector("#qr-form [name=repair_id]").value = "";
    document.querySelector("[data-manual-qr]").open = true;
    const form=document.getElementById("qr-form");
    if (form.requestSubmit) form.requestSubmit();
    else form.submit();
  } else {
    document.querySelector("[data-manual-qr]").open = true;
    feedback("Emplacement lu. Choisissez le dossier à ranger.");
    document.querySelector("#qr-form [name=repair_id]").focus();
  }
  return true;
}
async function startCamera() {
  if (!qrResolving) await qrReader?.start();
}
function setupScanner() {
  const video=document.getElementById("qr-video");
  if (!video) return;
  if (!window.MONTEK_QR_CAMERA) { feedback("Le lecteur QR n’a pas pu être chargé."); return; }
  qrReader=window.MONTEK_QR_CAMERA.create({video,onRead:useCode,onStatus:feedback,onState:({active,pending})=>{
    document.querySelector("[data-start-camera]").disabled=pending;
    document.querySelector("[data-camera-label]").textContent=t(active ? "Relancer la caméra" : "Scanner en direct");
    document.querySelector("[data-stop-camera]").hidden=!active;
    document.querySelector("[data-scanner-placeholder]").hidden=active;
    const reticle=document.querySelector("[data-scanner-reticle]");
    if (reticle) reticle.hidden=!active;
    const secureHelp=document.querySelector("[data-qr-secure-help]");
    if (secureHelp) secureHelp.hidden=window.MONTEK_QR_CAMERA.available();
  }});
  startCamera();
}
function setupStatusControls() {
  const colors={"À diagnostiquer":"diagnosis","En réparation":"repair","En attente de pièces":"parts","Réparation terminée":"completed","Prêt":"ready","Remis":"handed-over","Annulé":"cancelled","Annulé":"cancelled"};
  document.querySelectorAll("[data-status-form]").forEach(form=>{
    form.querySelector("[data-status-save]").hidden=true;
    const select=form.querySelector("[data-quick-status]");
    select.addEventListener("change",()=>{
      select.dataset.status=colors[select.value]||"neutral";
      form.dataset.status=select.value;
      form.requestSubmit();
    });
    form.addEventListener("submit",()=>{
      form.setAttribute("aria-busy","true");
      form.querySelector("[data-status-save]").disabled=true;
    });
  });
}
function setupWizard() {
  const wizard=document.querySelector("[data-wizard]");
  if(!wizard) return;
  const steps=[...wizard.querySelectorAll("[data-step]")];
  let current=0;
  wizard.classList.add("enhanced");
  const danger=()=>wizard.querySelector("[name=danger]").value==="yes";
  const show=()=>{
    steps.forEach((step,index)=>step.classList.toggle("current",index===current));
    wizard.querySelector("[data-progress-text]").textContent = `${t('Étape')} ${current+1} ${t('sur')} ${steps.length}`;
    wizard.querySelector("[data-progress-bar]").style.width = `${(current+1)/steps.length*100}%`;
    wizard.querySelector("[data-danger-warning]").hidden=!danger();
    wizard.querySelector("[data-cost-panel]").hidden=danger();
    wizard.querySelector("[data-safety-result]").hidden=!danger();
  };
  wizard.addEventListener("click",event=>{
    if(event.target.closest("[data-next]")) {
      current = danger() && current===0 ? 2 : Math.min(steps.length-1,current+1);
      show();
      wizard.scrollIntoView({behavior:reduceMotion.matches?"auto":"smooth",block:"start"});
    }
    if(event.target.closest("[data-prev]")) {
      current = danger() && current===2 ? 0 : Math.max(0,current-1);
      show();
    }
  });
  wizard.querySelector("[name=danger]").addEventListener("change",show);
  show();
}
function setupCostPreviews() {
  document.querySelectorAll("form").forEach(form=>{
    if(!form.querySelector("[name=part]")) return;
    const preview=document.createElement("div");
    preview.className="notice cost-preview";
    form.querySelector("[name=part]").closest(".fields").after(preview);
    const update=()=>{
      const number=name=>Math.max(0,Number(form.elements[name]?.value)||0);
      const total=number("part")+number("shipping")+number("hours")*number("rate")+number("other")-number("credit");
      preview.textContent=t("Cette intervention, avant taxes : ")+new Intl.NumberFormat(document.documentElement.lang==='en'?"en-CA":"fr-CA",{style:"currency",currency:"CAD"}).format(Math.max(0,total));
    };
    form.addEventListener("input",update); update();
  });
}
function refreshThemeControls() {
  const light = document.documentElement.dataset.theme === "light";
  document.querySelectorAll("[data-toggle-theme]").forEach(button=>{
    button.setAttribute("aria-label",t(light ? "Activer le thème sombre" : "Activer le thème clair"));
    button.querySelector("use")?.setAttribute("href",light ? "#i-moon" : "#i-sun");
  });
  document.querySelectorAll("[data-set-theme]").forEach(button=>{
    button.setAttribute("aria-pressed",String(button.dataset.setTheme === document.documentElement.dataset.theme));
  });
  document.querySelector('meta[name="theme-color"]').content=light ? "#f7f7f8" : "#141416";
}
function setTheme(theme) {
  document.documentElement.dataset.theme=theme;
  try { localStorage.setItem("montek-theme",theme); } catch (_) {}
  refreshThemeControls();
}
function setupReception() {
  const select=document.querySelector("[data-client-select]");
  if(select) {
    const group=document.querySelector("[data-new-client]");
    const update=()=>{
      group.hidden=!!select.value;
      group.querySelector("[name=client]").required=!select.value;
    };
    select.addEventListener("change",update); update();
  }
  const examples={desktop:"Ex. OptiPlex 7090, iMac 24…",laptop:"Ex. ThinkPad T14, MacBook Air M2…",
    tablet:"Ex. iPad Air 5, Galaxy Tab S9…",phone:"Ex. iPhone 14, Galaxy S23…",console:"Ex. PlayStation 5, Nintendo Switch…",other:"Référence ou modèle de l’appareil…"};
  document.querySelectorAll(".device-picker input").forEach(input=>input.addEventListener("change",()=>{
    const model=document.querySelector("[data-device-model]");
    if(model) model.placeholder=t(examples[input.value]);
  }));
}
document.addEventListener("click",async event=>{
  const button=event.target.closest("button");
  if(button?.matches("[data-toggle-theme]")) setTheme(document.documentElement.dataset.theme==="light" ? "dark" : "light");
  if(button?.matches("[data-set-theme]")) setTheme(button.dataset.setTheme);
  if(button?.matches("[data-problem]")) {
    const problem=document.getElementById("problem");
    const symptom=button.dataset.problem;
    if(!problem.value.trim()) problem.value=symptom;
    else if(!problem.value.includes(symptom)) problem.value=problem.value.trim()+"\n"+symptom;
    problem.focus();
    problem.dispatchEvent(new Event("input",{bubbles:true}));
  }
  if(button?.matches("[data-open-search]")) { const dialog=document.getElementById("search-dialog"); dialog.showModal(); dialog.querySelector("input").focus(); }
  if(button?.matches("[data-close-dialog]")) button.closest("dialog").close();
  if(button?.matches("[data-copy],[data-share]")) {
    const field=document.getElementById(button.dataset.copy||button.dataset.share);
    if(!field) return;
    try {
      if(button.hasAttribute("data-share") && navigator.share) { await navigator.share({text:field.value,title:"Montek OS"}); return; }
      await navigator.clipboard.writeText(field.value); button.textContent=t("Copié ✓");
    } catch(error) {
      if(error.name!=="AbortError") { field.focus(); field.select(); button.textContent=t("Texte sélectionné — copier"); }
    }
  }
  if(button?.matches("[data-print]")) window.print();
  if(button?.matches("[data-start-camera]")) startCamera();
  if(button?.matches("[data-stop-camera]")) stopCamera();
  if(button?.matches("[data-create-location]")) {
    const location=document.querySelector("[name=qr-location]").value.trim();
    if(!location || location.length>100) return;
    document.getElementById("location-qr").src="/qr/image?payload="+encodeURIComponent("MONTEK:LOCATION:"+encodeURIComponent(location));
    document.getElementById("location-name").textContent=location;
    document.getElementById("location-label").hidden=false;
  }
  if(button?.matches("[data-print-location]")) {
    const label=document.getElementById("location-label");
    const originalParent=label.parentNode, nextSibling=label.nextSibling;
    document.body.append(label); document.body.classList.add("print-location");
    window.print(); document.body.classList.remove("print-location");
    originalParent.insertBefore(label,nextSibling);
  }
  const link=event.target.closest("a[href]");
  if(link?.getAttribute("href")==="#quote-editor") {
    const editor=document.getElementById("quote-editor");
    if(editor?.tagName==="DETAILS") editor.open=true;
  }
});
document.addEventListener("change",event=>{
  if(event.target.id!=="qr-file") return;
  const file=event.target.files[0];
  if(!file) return;
  stopCamera();
  feedback("Lecture du QR…");
  const url=URL.createObjectURL(file), image=new Image();
  image.onload=()=>{
    try { const code=decodeImage(image); code?useCode(code.data):feedback("Aucun QR détecté. Prenez une photo nette et rapprochée."); }
    catch(error) { feedback(error.message); }
    finally { URL.revokeObjectURL(url); event.target.value=""; }
  };
  image.onerror=()=>{URL.revokeObjectURL(url);event.target.value="";feedback("Photo non prise en charge. Choisissez un JPEG ou PNG.");};
  image.src=url;
});
let photoSuspended = false, historyCheck = null;
function restorePageControls() {
  document.documentElement.classList.remove("history-hidden");
  qrResolving=false; document.querySelector(".page")?.classList.remove("is-leaving");
  document.querySelectorAll("[data-status-form]").forEach(form=>{
    form.removeAttribute("aria-busy"); form.querySelector("[data-status-save]").disabled=false;
  });
}
function restorePhotoForm() {
  if (!document.documentElement.classList.contains("history-hidden")) return;
  if (!photoSuspended && !window.MONTEK_PHOTO_PICKING) return;
  if (historyCheck) return historyCheck;
  // Check the current cookie session before revealing a browser-history snapshot.
  // A native camera return keeps the unsent file and signature in the same form.
  historyCheck=(async()=>{
    try {
      const response=await fetch("/session-state",{credentials:"same-origin",cache:"no-store",redirect:"error"});
      if (!response.ok) throw new Error("Session unavailable");
      const state=await response.json();
      if (state.staff !== true) { location.replace(state.target || "/login"); return; }
      photoSuspended=false; restorePageControls();
    } catch (_) { location.reload(); }
    finally { historyCheck=null; }
  })();
  return historyCheck;
}
window.addEventListener("pagehide",()=>{
  stopCamera();
  photoSuspended=!!window.MONTEK_PHOTO_PICKING;
  // A browser-history snapshot must not reveal staff pages after entering client mode.
  document.documentElement.classList.add("history-hidden");
});
document.addEventListener("keydown",event=>{
  const label=event.target.closest("[data-file-label]");
  if(label && ["Enter"," "].includes(event.key)) { event.preventDefault(); document.getElementById(label.htmlFor).click(); }
});
window.addEventListener("pageshow",event=>{
  if(event.persisted) {
    if(photoSuspended || window.MONTEK_PHOTO_PICKING) restorePhotoForm();
    else location.reload();
    return;
  }
  if(photoSuspended) restorePhotoForm();
  else restorePageControls();
});
window.addEventListener("focus",restorePhotoForm);
window.addEventListener("montek:photo-return",restorePhotoForm);
document.addEventListener("visibilitychange",()=>{if(!document.hidden) restorePhotoForm();});
setupWizard(); setupCostPreviews(); setupReception(); refreshThemeControls(); setupScanner(); setupStatusControls();
if(location.hash==="#quote-editor") {
  const editor=document.getElementById("quote-editor");
  if(editor?.tagName==="DETAILS") editor.open=true;
}
})();
