/* Explicit account setup: credentials stay on the server. */
(() => {
  const root = document.querySelector('[data-square-settings]');
  if (!root || typeof fetch !== 'function') return;
  const find = name => root.querySelector(`[data-square-${name}]`);
  let labels;
  try { labels = JSON.parse(find('labels').textContent); } catch (_) { return; }
  const error = find('error'), feedback = find('feedback'), locations = find('locations');
  const select = root.querySelector('[name="location_id"]'), pairForm = find('pair');
  const result = find('pair-result'), refresh = find('pair-refresh');
  const testDevice = find('test-device');
  let busy = false, currentPair = null;
  const status = (message, failed = false) => {
    error.textContent = failed ? message : ''; error.hidden = !failed;
    feedback.textContent = failed ? '' : message; feedback.hidden = failed || !message;
  };
  const setBusy = value => {
    busy = value; root.setAttribute('aria-busy', String(value));
    for (const button of root.querySelectorAll('[data-square-locations],[data-square-pair-refresh],[data-square-existing-refresh]')) button.disabled = value;
    const create = pairForm?.querySelector('button');
    if (create) create.disabled = value || !select?.value || select.value !== root.dataset.locationId;
    if (testDevice) testDevice.disabled = value || !select?.value || select.value !== root.dataset.locationId;
  };
  async function request(url, fields = {}) {
    const body = new FormData(); body.set('csrf_token', root.dataset.csrf);
    for (const [key,value] of Object.entries(fields)) body.set(key,String(value));
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timeout = controller ? window.setTimeout(() => controller.abort(),25000) : null;
    try {
      const response = await fetch(url, {method:'POST',body,credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'},...(controller ? {signal:controller.signal} : {})});
      if (!response.headers.get('content-type')?.includes('application/json')) throw new Error(labels.error);
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.message || labels.error);
      return payload;
    } finally { if (timeout !== null) window.clearTimeout(timeout); }
  }
  function showPair(pair) {
    currentPair = pair; result.hidden = false;
    find('pair-code').textContent = pair.code || '';
    const paired = pair.status === 'PAIRED', expired = pair.status === 'EXPIRED';
    find('pair-status').textContent = paired ? labels.paired : expired ? labels.expired : labels.waiting;
    refresh.hidden = paired || expired;
    if (paired) {
      status(labels.paired);
      const state = find('state');
      // Device pairing and activating Square are separate configuration steps.
      if (root.dataset.enabled === 'true') { state.textContent = labels.ready; state.classList.add('is-ready'); }
    }
  }
  locations?.addEventListener('click', async () => {
    if (busy) return; setBusy(true); status(labels.loading);
    try {
      const payload = await request(root.dataset.locationsUrl);
      const previous = select.value; select.replaceChildren();
      const empty = document.createElement('option'); empty.value = ''; empty.textContent = labels.choose; select.append(empty);
      for (const location of payload.locations || []) {
        const option = document.createElement('option'); option.value = location.id; option.textContent = location.name;
        select.append(option);
      }
      if ((payload.locations || []).some(location => location.id === previous)) select.value = previous;
      status(labels.locations);
    } catch (failure) { status(failure.message,true); }
    finally { setBusy(false); }
  });
  pairForm?.addEventListener('submit', async event => {
    event.preventDefault(); if (busy || select.value !== root.dataset.locationId || !pairForm.reportValidity()) return;
    setBusy(true); status('');
    try { const payload = await request(root.dataset.pairUrl,{name:pairForm.elements.namedItem('name').value}); showPair(payload.pair); }
    catch (failure) { status(failure.message,true); }
    finally { setBusy(false); }
  });
  async function checkPair(id) {
    if (busy || !id) return; setBusy(true); status(labels.checking);
    try {
      const url = root.dataset.pairRefreshUrl.replace(/\/0\/refresh$/,`/${encodeURIComponent(id)}/refresh`);
      showPair((await request(url)).pair); if (currentPair.status !== 'PAIRED') status('');
    } catch (failure) { status(failure.message,true); }
    finally { setBusy(false); }
  }
  refresh?.addEventListener('click', () => checkPair(currentPair?.id));
  testDevice?.addEventListener('click', async () => {
    if (busy || select.value !== root.dataset.locationId) return; setBusy(true); status(labels.loading);
    try {
      const payload = await request(root.dataset.testDeviceUrl);
      const device = find('device'); if (device && payload.square?.device_name) device.textContent = payload.square.device_name;
      status(labels.test_ready);
      if (payload.square?.configured && payload.square?.enabled) { find('state').textContent = labels.ready; find('state').classList.add('is-ready'); }
    } catch (failure) { status(failure.message,true); }
    finally { setBusy(false); }
  });
  select?.addEventListener('change', () => setBusy(busy));
  for (const button of root.querySelectorAll('[data-square-existing-refresh]')) button.addEventListener('click', () => checkPair(button.dataset.squareExistingRefresh));
})();
