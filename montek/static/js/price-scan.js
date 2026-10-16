(()=>{
  const search=document.querySelector('[data-price-search]');
  if(!search)return;
  const rows=Array.from(document.querySelectorAll('[data-price-product]'));
  const empty=document.querySelector('[data-price-no-results]');
  const normalize=value=>value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase();
  search.addEventListener('input',()=>{
    const query=normalize(search.value.trim());
    let visible=0;
    for(const row of rows){row.hidden=!normalize(row.dataset.search).includes(query);if(!row.hidden)visible++;}
    if(empty)empty.hidden=visible>0||rows.length===0;
  });
})();

(() => {
  const panel = document.querySelector('[data-price-vision]');
  if (!panel?.dataset?.statusUrl) return;
  const form = panel.querySelector('[data-vision-install]');
  const button = form?.querySelector('button');
  const message = panel.querySelector('[data-vision-message]');
  const progress = panel.querySelector('[data-vision-progress]');
  const label = panel.querySelector('[data-vision-state]');
  if (!form || !button || !message || !progress || !label) return;
  let timer, failures = 0, polling = false, active = ['downloading', 'indexing'].includes(panel.dataset.state);
  const render = status => {
    failures = 0;
    active = ['downloading', 'indexing'].includes(status.state);
    panel.dataset.state = status.state;
    button.disabled = active;
    button.textContent = active ? button.dataset.workingLabel : button.dataset.installLabel;
    form.hidden = !!status.available && !active;
    progress.hidden = !active;
    progress.value = Math.max(0, Math.min(100, Number(status.percent) || 0));
    if (status.message) message.textContent = status.message;
    if (status.available && !active) {
      message.textContent = panel.dataset.readyLabel;
      label.textContent = panel.dataset.readyLabel;
    } else if (active) label.textContent = button.dataset.workingLabel;
    else label.textContent = button.dataset.installLabel;
    panel.setAttribute('aria-busy', String(active));
    clearTimeout(timer);
    if (active && !document.hidden) timer = setTimeout(poll, 3000);
  };
  const disconnected = () => {
    // A Wi-Fi interruption does not cancel the PC's background download.
    // Reconnect to its progress rather than leaving the panel stuck forever.
    failures++;
    active = false;
    button.disabled = false;
    button.textContent = button.dataset.installLabel;
    message.textContent = panel.dataset.errorLabel;
    panel.setAttribute('aria-busy', 'false');
    clearTimeout(timer);
    if (failures <= 5 && !document.hidden) timer = setTimeout(poll, Math.min(15000, failures * 3000));
  };
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      const response = await fetch(panel.dataset.statusUrl, {credentials: 'same-origin', headers: {Accept: 'application/json'}});
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Unavailable');
      render(await response.json());
    } catch (_) {
      disconnected();
    } finally {
      polling = false;
    }
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (active) return;
    render({state: 'downloading', percent: 0});
    panel.open = true;
    try {
      const response = await fetch(form.action, {method: 'POST', body: new FormData(form), credentials: 'same-origin', headers: {Accept: 'application/json'}});
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw new Error('Unavailable');
      render(await response.json());
    } catch (_) {
      disconnected();
    }
  });
  document.addEventListener('visibilitychange', () => {
    clearTimeout(timer);
    if ((active || failures) && !document.hidden) poll();
  });
  window.addEventListener('pagehide', () => clearTimeout(timer));
  const reconnect = () => { if ((active || failures) && !document.hidden) poll(); };
  window.addEventListener('pageshow', reconnect);
  window.addEventListener('online', reconnect);
  if (active) poll();
})();

(() => {
  const form = document.querySelector('[data-price-scan-form]');
  if (!form?.addEventListener) return;
  const button = form.querySelector('[data-price-scan-submit]');
  const label = form.querySelector('[data-price-submit-label]');
  const camera = form.querySelector('[data-price-camera]');
  const picker = form.querySelector('[data-photo-picker]');
  const capture = picker?.querySelector('[data-photo-capture]');
  if (!button || !label || !camera || !capture || !picker.classList.contains('photo-enhanced')) return;
  const original = label.textContent;
  const cameraLabel = camera.querySelector('span');
  const cameraOriginal = cameraLabel?.textContent;
  let armed = false, busy = false;
  form.classList.add('scan-enhanced'); camera.hidden = false; button.hidden = true;
  function resetBusy() {
    busy = false; form.removeAttribute('aria-busy'); camera.removeAttribute('aria-busy');
    camera.disabled = false; button.disabled = false;
    picker.querySelectorAll('[data-photo-capture], [data-photo-choose]').forEach(control => { control.disabled = picker.hasAttribute('aria-busy'); });
    button.removeAttribute('aria-busy'); label.textContent = original;
    if (cameraLabel) cameraLabel.textContent = cameraOriginal;
  }
  camera.addEventListener('click', () => {
    if (busy || picker.hasAttribute('aria-busy')) return;
    armed = true; capture.click();
  });
  picker.querySelector('[data-photo-choose]')?.addEventListener('click', () => { if (!busy) armed = true; });
  form.addEventListener('montek:photo-ready', () => {
    form.classList.add('has-photo'); button.hidden = false;
    if (!armed || busy) return;
    armed = false;
    // photos.js emits this only after bounded JPEG preparation and preview validation.
    if (typeof form.requestSubmit === 'function') form.requestSubmit(button);
    else button.click();
  });
  form.addEventListener('montek:photo-cleared', () => { armed = false; form.classList.remove('has-photo'); button.hidden = true; resetBusy(); });
  form.addEventListener('montek:photo-error', () => { armed = false; button.hidden = false; resetBusy(); });
  picker.querySelector('[data-photo-file]')?.addEventListener('cancel', () => { armed = false; resetBusy(); });
  form.addEventListener('submit', event => {
    if (event.defaultPrevented) return;
    if (busy) { event.preventDefault(); return; }
    busy = true; form.setAttribute('aria-busy','true');
    camera.disabled = true; button.disabled = true;
    picker.querySelectorAll('[data-photo-capture], [data-photo-choose]').forEach(control => { control.disabled = true; });
    camera.setAttribute('aria-busy','true'); button.setAttribute('aria-busy','true');
    label.textContent = label.dataset.busyLabel;
    if (cameraLabel) cameraLabel.textContent = label.dataset.busyLabel;
  });
  window.addEventListener('pageshow', () => { armed = false; resetBusy(); });
})();
