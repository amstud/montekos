/* Never decode original camera files on the phone: only the server's small JPEG is displayed. */
(() => {
  const MAX_SOURCE_BYTES = 24 * 1024 * 1024;
  const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
  const PREVIEW_SIDE = 640;
  const MAX_FILES = 4;
  const forms = new Map();
  const states = [];
  const hasFormDataEvent = typeof window.FormDataEvent === 'function';
  let pickingTimer;
  // One conversion at a time, including when a page has several photo fields.
  let preparationQueue = Promise.resolve();
  function enqueue(task) {
    const pending = preparationQueue.then(task);
    preparationQueue = pending.catch(() => {});
    return pending;
  }
  function updatePicking() {
    clearTimeout(pickingTimer);
    if (states.some(state => state.picking || state.processing)) window.MONTEK_PHOTO_PICKING = true;
    else pickingTimer = setTimeout(() => { window.MONTEK_PHOTO_PICKING = false; }, 150);
  }
  function returnedToPage() {
    // A native picker can suspend the browser. Its pageshow/focus must finish before clearing this flag.
    setTimeout(() => {
      states.forEach(state => { state.picking = false; });
      updatePicking();
    }, 250);
  }
  const photoReturned = () => window.dispatchEvent(new Event('montek:photo-return'));
  window.addEventListener('focus', returnedToPage);
  window.addEventListener('pageshow', returnedToPage);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) returnedToPage(); });

  document.querySelectorAll('[data-photo-picker]').forEach(picker => {
    const input = picker.querySelector('[data-photo-file]');
    const image = picker.querySelector('[data-photo-image]');
    const preview = picker.querySelector('[data-photo-preview]');
    const feedback = picker.querySelector('[data-photo-feedback]');
    const clear = picker.querySelector('[data-photo-clear]');
    if (!input || !image || !preview || !input.form) return;
    const form = input.form;
    const existing = image.getAttribute('src');
    const originalFeedback = feedback?.textContent || '';
    const required = input.required;
    const multiple = input.multiple;
    const state = {input, picker, accepted: [], processing: false, picking: false, pending: Promise.resolve()};
    states.push(state);
    if (!forms.has(form)) forms.set(form, []);
    forms.get(form).push(state);
    let generation = 0, captureRequested = false;
    const controllers = new Set();
    const message = key => picker.dataset[key] || picker.dataset.typeError;
    const writeFeedback = value => { if (feedback) feedback.textContent = value; };
    const release = entries => entries.forEach(entry => URL.revokeObjectURL(entry.url));
    const setProcessing = processing => {
      state.processing = processing;
      picker.querySelectorAll('[data-photo-capture], [data-photo-choose]').forEach(button => { button.disabled = processing; });
      if (processing) picker.setAttribute('aria-busy', 'true');
      else picker.removeAttribute('aria-busy');
      updatePicking();
    };
    // The file input is only a picker. Validation and multipart injection use accepted blobs.
    input.required = false;
    const validate = () => input.setCustomValidity(required && !state.accepted.length && !state.processing ? message('requiredError') : '');
    validate();

    function display(entries) {
      preview.querySelectorAll('[data-photo-extra]').forEach(extra => extra.remove());
      if (!entries.length) {
        if (existing) image.src = existing;
        else image.removeAttribute('src');
        preview.hidden = !existing;
        return;
      }
      image.src = entries[0].url;
      entries.slice(1).forEach((entry, index) => {
        const extra = document.createElement('img');
        extra.src = entry.url; extra.alt = image.alt + ' ' + (index + 2);
        extra.setAttribute('data-photo-extra', ''); preview.appendChild(extra);
      });
      preview.hidden = false;
    }
    function reset() {
      generation++;
      controllers.forEach(controller => controller.abort()); controllers.clear();
      release(state.accepted); state.accepted = [];
      input.value = ''; setProcessing(false); state.picking = false;
      picker.removeAttribute('aria-busy'); picker.classList.remove('photo-invalid');
      display([]); validate(); updatePicking();
      if (clear) clear.hidden = true;
      writeFeedback(originalFeedback);
      picker.dispatchEvent(new CustomEvent('montek:photo-cleared', {bubbles:true}));
    }
    async function previewURL(blob, token) {
      // The browser only decodes a 640 px server thumbnail. No canvas, native
      // camera bitmap, FileReader or base64 string is allocated in Safari.
      const thumbnail = await serverJPEG(blob, token, true);
      if (!thumbnail || token !== generation) return null;
      const url = URL.createObjectURL(thumbnail);
      const decoded = new Image();
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      if (controller) controllers.add(controller);
      try {
        await new Promise((resolve, reject) => {
          const finish = callback => { clearTimeout(timer); decoded.onload = decoded.onerror = null; controller?.signal.removeEventListener('abort', aborted); callback(); };
          const aborted = () => finish(() => { const error = new Error('Aborted'); error.name = 'AbortError'; reject(error); });
          const timer = setTimeout(() => finish(() => reject(new Error(message('decodeError')))), 12000);
          controller?.signal.addEventListener('abort', aborted, {once: true});
          decoded.onload = () => finish(resolve);
          decoded.onerror = () => finish(() => reject(new Error(message('decodeError'))));
          decoded.src = url;
        });
        if (!decoded.naturalWidth || !decoded.naturalHeight || decoded.naturalWidth > PREVIEW_SIDE || decoded.naturalHeight > PREVIEW_SIDE) throw new Error(message('decodeError'));
        return url;
      } catch (error) {
        URL.revokeObjectURL(url);
        throw error;
      } finally {
        decoded.onload = decoded.onerror = null; decoded.src = '';
        if (controller) controllers.delete(controller);
      }
    }
    async function serverJPEG(file, token, thumbnail = false) {
      if (token !== generation) return null;
      const body = new FormData();
      body.append('photo', file, file.name || 'photo.jpg');
      body.append('csrf_token', form.querySelector('input[name="csrf_token"]')?.value || '');
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      if (controller) controllers.add(controller);
      try {
        const endpoint = new URL(picker.dataset.normalizeUrl, location.href);
        if (thumbnail) endpoint.searchParams.set('preview', '1');
        const response = await fetch(endpoint.href, {method: 'POST', body, credentials: 'same-origin', signal: controller?.signal});
        if (!response.ok || !(response.headers.get('content-type') || '').startsWith('image/jpeg')) {
          let detail;
          try { detail = (await response.json()).error; } catch (_) {}
          throw new Error(detail || message('decodeError'));
        }
        const result = await response.blob();
        if (result.size > MAX_UPLOAD_BYTES) throw new Error(message('sizeError'));
        return result;
      } finally {
        body.delete('photo');
        if (controller) controllers.delete(controller);
      }
    }
    async function prepare(file, token) {
      if (file.size > MAX_SOURCE_BYTES) throw new Error(message('sizeError'));
      if (file.type && file.type !== 'application/octet-stream' && !file.type.startsWith('image/')) throw new Error(message('typeError'));
      // A 48 MP JPEG would allocate about 192 MB if first loaded into an Image/canvas.
      // Multipart transfers its encoded bytes without that large pixel allocation.
      const blob = await serverJPEG(file, token);
      const stem = (file.name || 'photo').replace(/\.[^.]+$/, '') || 'photo';
      file = null;
      if (token !== generation) return null;
      if (!blob || blob.size > MAX_UPLOAD_BYTES) throw new Error(message('sizeError'));
      const url = await previewURL(blob, token);
      if (token !== generation) { URL.revokeObjectURL(url); return null; }
      return {blob, name: stem + '.jpg', url};
    }

    picker.classList.add('photo-enhanced');
    if (multiple) picker.classList.add('photo-picker-multiple');
    const actions = picker.querySelector('[data-photo-actions]'); if (actions) actions.hidden = false;
    const opening = () => { state.picking = true; updatePicking(); };
    input.addEventListener('click', opening);
    input.addEventListener('cancel', () => { state.picking = false; updatePicking(); photoReturned(); });
    picker.querySelector('[data-photo-capture]')?.addEventListener('click', () => {
      if (state.processing) return;
      captureRequested = true; opening(); input.setAttribute('capture', 'environment'); input.click();
    });
    picker.querySelector('[data-photo-choose]')?.addEventListener('click', () => {
      if (state.processing) return;
      captureRequested = false; opening(); input.removeAttribute('capture'); input.click();
    });
    clear?.addEventListener('click', () => { reset(); picker.querySelector('[data-photo-choose]')?.focus(); });

    input.addEventListener('change', () => {
      const source = Array.from(input.files || []);
      // Do not keep the original large camera file in the native input after selection.
      input.value = '';
      state.picking = false;
      if (!source.length) { validate(); updatePicking(); photoReturned(); return; }
      const token = ++generation;
      controllers.forEach(controller => controller.abort()); controllers.clear();
      const previous = state.accepted.slice(), append = multiple && captureRequested;
      setProcessing(true); input.setCustomValidity('');
      picker.classList.remove('photo-invalid'); if (clear) clear.hidden = false;
      writeFeedback(message('loadingLabel'));
      state.pending = enqueue(async () => {
        const ready = [];
        let committed = false;
        try {
          if (token !== generation) return;
          if (multiple && source.length + (append ? previous.length : 0) > MAX_FILES) throw new Error(message('countError'));
          if (!multiple) source.splice(1);
          while (source.length) {
            let file = source.shift();
            const pending = prepare(file, token);
            file = null;
            const prepared = await pending;
            if (token !== generation) return;
            ready.push(prepared);
          }
          state.accepted = append ? previous.concat(ready) : ready;
          if (!append) release(previous);
          display(state.accepted);
          if (clear) clear.hidden = false;
          writeFeedback(picker.dataset.addedLabel + ' · ' + state.accepted.map(entry => entry.name).join(', '));
          committed = true;
        } catch (error) {
          if (token !== generation) return;
          state.accepted = previous;
          display(previous);
          input.setCustomValidity(previous.length ? '' : error.message || message('decodeError'));
          picker.classList.add('photo-invalid'); if (clear) clear.hidden = false;
          writeFeedback(error.message || message('decodeError'));
        } finally {
          source.length = 0;
          if (!committed) release(ready);
          if (token === generation) {
            setProcessing(false);
            if (committed) picker.dispatchEvent(new CustomEvent('montek:photo-ready', {bubbles:true,detail:{count:state.accepted.length}}));
            else picker.dispatchEvent(new CustomEvent('montek:photo-error', {bubbles:true}));
          }
        }
      });
      photoReturned();
    });
    // Deliberately keep blobs/URLs on pagehide: opening the phone camera is not form cancellation.
  });

  function inject(form, data) {
    const picked = forms.get(form) || [];
    new Set(picked.map(state => state.input.name)).forEach(name => data.delete(name));
    picked.forEach(state => {
      if (!state.input.disabled) state.accepted.forEach(entry => data.append(state.input.name, entry.blob, entry.name));
    });
  }
  forms.forEach((picked, form) => {
    form.addEventListener('formdata', event => inject(form, event.formData));
    let waiting = false;
    form.addEventListener('submit', event => {
      if (!picked.some(state => state.processing)) return;
      event.preventDefault(); event.stopImmediatePropagation();
      if (waiting) return;
      waiting = true;
      const submitter = event.submitter;
      (async () => {
        while (picked.some(state => state.processing)) await Promise.all(picked.map(state => state.pending));
        waiting = false;
        if (picked.every(state => !state.input.validationMessage)) form.requestSubmit(submitter || undefined);
      })();
    }, true);
  });

  // Older browsers without the formdata event still send prepared blobs and existing hidden fields.
  document.addEventListener('submit', event => {
    const form = event.target;
    if (hasFormDataEvent || event.defaultPrevented || !forms.has(form)) return;
    event.preventDefault();
    if (form.dataset.photoSubmitting === 'true') return;
    form.dataset.photoSubmitting = 'true';
    const body = new FormData(form);
    inject(form, body);
    if (event.submitter?.name) body.append(event.submitter.name, event.submitter.value || '');
    (async () => {
      try {
        // The button property can default to the page URL even without an override attribute.
        const action = event.submitter?.hasAttribute?.('formaction') ? event.submitter.formAction : form.action || location.href;
        const response = await fetch(action, {method: 'POST', body, credentials: 'same-origin'});
        const target = new URL(response.url, location.href);
        if (target.origin !== location.origin) throw new Error('Invalid redirect');
        if (response.redirected) { location.assign(target.href); return; }
        const html = await response.text();
        history.replaceState(null, '', target.href);
        document.open(); document.write(html); document.close();
      } catch (_) {
        form.dataset.photoSubmitting = 'false';
        forms.get(form).forEach(state => {
          const feedback = state.picker.querySelector('[data-photo-feedback]');
          if (feedback) feedback.textContent = state.picker.dataset.decodeError;
          state.picker.classList.add('photo-invalid');
          state.picker.dispatchEvent(new CustomEvent('montek:photo-error', {bubbles:true}));
        });
      }
    })();
  });
})();
