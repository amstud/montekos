/* Invoice totals are authoritative server snapshots; cash previews use integer cents. */
(() => {
  const paper = document.querySelector('select[data-sales-paper]');
  const print = document.querySelector('[data-sales-print]');
  if (paper) paper.addEventListener('change', () => {
    document.documentElement.dataset.salesPaper = ['56', '58', '80', 'a4'].includes(paper.value) ? paper.value : '80';
  });
  if (print) print.addEventListener('click', () => window.print());
})();

(() => {
  const root = document.querySelector('[data-sales]');
  if (!root || typeof fetch !== 'function') return;
  const dialog = root.querySelector('[data-cart-dialog]');
  const opener = root.querySelector('[data-cart-open]');
  if (dialog) window.MONTEK_DIALOGS?.register(dialog);
  if (!dialog?.showModal || !opener) return;
  let labels;
  try { labels = JSON.parse(root.querySelector('[data-sales-labels]').textContent); }
  catch (_) { return; }
  const find = selector => root.querySelector(`[data-cart-${selector}]`) || dialog.querySelector(`[data-cart-${selector}]`);
  const items = find('items'), empty = find('empty'), details = find('details');
  const error = find('error'), feedback = find('feedback'), pending = find('pending');
  const adjust = find('adjust'), checkout = find('checkout'), submit = find('submit');
  const customForm = find('custom');
  const addButtons = Array.from(root.querySelectorAll('[data-cart-add]'));
  if (!items || !adjust || !checkout || !submit) return;
  const discountType = adjust.elements.namedItem('discount_type');
  const discountValue = adjust.elements.namedItem('discount_value');
  const feeValue = adjust.elements.namedItem('fee_value');
  const feeLabel = adjust.elements.namedItem('fee_label');
  const cashPanel = find('cash'), cashGrid = find('cash-denominations');
  const cashAmount = checkout.elements.namedItem('cash_received');
  const cashMode = checkout.elements.namedItem('cash_mode');
  const cashTender = new Map();
  const defaultDenominations = [10000,5000,2000,1000,500,200,100,25,10,5];
  let cashValues = [], cashReady = true;
  const language = document.documentElement.lang === 'en' ? 'en-CA' : 'fr-CA';
  const format = new Intl.NumberFormat(language, {style:'currency', currency:'CAD', currencyDisplay:'narrowSymbol'});
  const money = cents => format.format(Number(cents || 0) / 100);
  const denominationFormat = new Intl.NumberFormat(language, {style:'currency',currency:'CAD',currencyDisplay:'narrowSymbol',minimumFractionDigits:0,maximumFractionDigits:2});
  const denominationLabel = value => value < 100 ? money(value) : denominationFormat.format(value / 100);
  let state = null, busy = false, dirty = false, lastOpener = opener;
  let closeTimer = null, feedbackTimer = null, cartScrollState = null, cartMotion = null;
  let squareAttempt = null, squareTimer = null, squarePolls = 0, squareRequestBusy = false, squareNavigating = false;
  const squareActive = () => squareAttempt && !['COMPLETED','CANCELED','REJECTED'].includes(squareAttempt.status);
  const isSquareCard = () => checkout.elements.namedItem('payment_method').value === 'card' && Boolean(state?.square?.enabled);
  const squareUnavailable = () => isSquareCard() && !state?.square?.configured;
  const squareCheckout = () => isSquareCard() && state?.square?.configured;
  const text = (key, value) => { const node = find(key); if (node) node.textContent = value; };
  const showError = message => { error.textContent = message || ''; error.hidden = !message; };
  const enable = () => {
    const locked = busy || squareRequestBusy || Boolean(squareActive()) || squareNavigating;
    addButtons.forEach(button => { button.disabled = locked || !state; });
    dialog.querySelectorAll('[data-cart-mutation]').forEach(button => { button.disabled = locked || !state || button.dataset.cartLimit === 'true'; });
    items.querySelectorAll('input,[data-cart-price-save]').forEach(input => { input.disabled = locked || !state; });
    customForm?.querySelectorAll('input,button').forEach(input => { input.disabled = locked || !state; });
    adjust.querySelector('button').disabled = locked || !state;
    // Inputs stay editable after a validation error; no stale total may be invoiced.
    adjust.querySelectorAll('input,select').forEach(input => { input.disabled = locked || (input === discountValue && discountType.value === 'none'); });
    checkout.querySelectorAll('input[name="payment_method"],input[name="customer_name"]').forEach(input => { input.disabled = locked; });
    if (cashPanel) {
      cashPanel.querySelectorAll('input,button').forEach(input => { input.disabled = locked || !state; });
      cashPanel.querySelectorAll('[data-cash-remove]').forEach(button => { button.disabled = locked || !state || !(cashTender.get(Number(button.dataset.cashRemove)) || 0); });
      cashPanel.querySelectorAll('[data-cash-add]').forEach(button => { button.disabled = locked || !state || (cashTender.get(Number(button.dataset.cashAdd)) || 0) >= 999; });
      if (cashAmount) cashAmount.disabled = locked || !state || cashMode.value !== 'amount' || checkout.elements.namedItem('payment_method').value !== 'cash';
    }
    submit.disabled = locked || dirty || !state?.items?.length || !cashReady || squareUnavailable();
    pending.hidden = !dirty;
    dialog.setAttribute('aria-busy', String(busy));
    const retry = ['CANCELED','REJECTED'].includes(squareAttempt?.status);
    submit.querySelector('span').textContent = busy && submit.dataset.submitting === 'true' ? labels.creating : squareCheckout() ? (retry ? labels.square_retry : state.square.environment === 'sandbox' ? labels.square_test_pay : labels.square_pay) : labels.create;
    const setup = find('square-config'); if (setup) setup.hidden = !squareUnavailable();
    const note = find('payment-note'); if (note) note.textContent = squareCheckout() ? (state.square.environment === 'sandbox' ? labels.square_test_note : labels.square_note) : labels.manual_note;
    const squareRefresh = find('square-refresh'), squareCancel = find('square-cancel');
    if (squareRefresh) squareRefresh.disabled = squareRequestBusy || busy;
    if (squareCancel) { squareCancel.hidden = !squareActive() || !squareAttempt?.can_cancel; squareCancel.disabled = squareRequestBusy || busy; }
  };
  const setBusy = value => { busy = value; enable(); };
  const element = (tag, className, content) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined) node.textContent = content;
    return node;
  };
  const cashPayable = () => Number.isSafeInteger(state?.cash_payable) ? state.cash_payable : Math.floor((Number(state?.total || 0) + 2) / 5) * 5;
  function receivedAmount() {
    if (cashMode?.value !== 'amount') {
      const amount = [...cashTender].reduce((total, [value,count]) => total + value * count, 0);
      return amount > 0 || cashPayable() === 0 ? amount : null;
    }
    const raw = String(cashAmount?.value || '').trim();
    const match = /^(?:(\d{1,11})(?:[.,](\d{0,2}))?|[.,](\d{1,2}))$/.exec(raw);
    if (!match) return null;
    const amount = Number(match[1] || 0) * 100 + Number((match[2] || match[3] || '').padEnd(2,'0'));
    return Number.isSafeInteger(amount) && amount <= 1000000000000 && amount % 5 === 0 ? amount : null;
  }
  function renderDenominations() {
    if (!cashGrid) return;
    const supplied = state?.cash_denominations;
    const values = Array.isArray(supplied) && supplied.length && supplied.every(value => defaultDenominations.includes(value)) ? supplied : defaultDenominations;
    if (cashValues.join(',') === values.join(',')) return;
    cashValues = [...new Set(values)].sort((a,b) => b - a);
    cashGrid.replaceChildren();
    cashValues.forEach(value => {
      const label = denominationLabel(value);
      const tile = element('div', `sales-cash-denomination ${value >= 500 ? 'is-bill' : 'is-coin'}`);
      const add = element('button','sales-cash-add',label);
      add.type = 'button'; add.dataset.cashAdd = String(value);
      add.setAttribute('aria-label', `${labels.cash_add} · ${label}`);
      const countRow = element('div','sales-cash-count');
      const remove = element('button','','−'); remove.type = 'button'; remove.dataset.cashRemove = String(value);
      remove.setAttribute('aria-label', `${labels.cash_remove} · ${label}`);
      const count = element('output','','0'); count.dataset.cashCount = String(value);
      count.setAttribute('aria-label', `${labels.quantity} · ${label}`);
      countRow.append(remove,count); tile.append(add,countRow); cashGrid.append(tile);
    });
  }
  function renderCash() {
    if (!cashPanel) { cashReady = true; return; }
    const isCash = checkout.elements.namedItem('payment_method').value === 'cash';
    cashPanel.hidden = !isCash; cashReady = true;
    text('checkout-total', money(isCash ? cashPayable() : state?.total));
    if (!isCash) return;
    renderDenominations();
    const byAmount = cashMode?.value === 'amount';
    find('cash-counts').hidden = byAmount; find('cash-amount-field').hidden = !byAmount;
    cashGrid.querySelectorAll('[data-cash-count]').forEach(output => { output.textContent = cashTender.get(Number(output.dataset.cashCount)) || 0; });
    const payable = cashPayable(), received = receivedAmount();
    const rounding = Number.isSafeInteger(state?.cash_rounding) ? state.cash_rounding : payable - Number(state?.total || 0);
    text('cash-payable', money(payable)); text('cash-received', received === null ? '—' : money(received));
    text('cash-rounding', `${rounding > 0 ? '+' : ''}${money(rounding)}`);
    find('cash-rounding-row').hidden = rounding === 0;
    cashReady = received !== null && received >= payable;
    text('cash-change', cashReady ? money(received - payable) : '—');
    const status = find('cash-status');
    status.hidden = cashReady;
    status.textContent = received === null ? (byAmount && cashAmount.value ? labels.cash_valid_amount : labels.cash_enter) : `${labels.cash_remaining} ${money(payable - received)}`;
    const summary = find('cash-summary');
    summary.classList.remove('is-complete'); if (cashReady) summary.classList.add('is-complete');
    const proposal = find('cash-return'); proposal.replaceChildren();
    if (cashReady) {
      let remaining = received - payable;
      cashValues.forEach(value => {
        const count = Math.floor(remaining / value); remaining %= value;
        if (!count) return;
        const chip = element('span', `sales-cash-return-chip ${value >= 500 ? 'is-bill' : 'is-coin'}`);
        chip.append(element('strong','',count),element('span','',`× ${denominationLabel(value)}`));
        proposal.append(chip);
      });
    }
    find('cash-return-section').hidden = !cashReady || received === payable;
  }
  function updateCash() { renderCash(); enable(); }
  function itemButton(label, content, productId, quantity, className = '', lineId = '') {
    const button = element('button', className, content);
    button.type = 'button'; button.setAttribute('aria-label', label);
    button.dataset.cartMutation = ''; button.dataset.productId = String(productId);
    button.dataset.lineId = lineId || `p${productId}`;
    button.dataset.quantity = String(quantity);
    if (quantity > 999) button.dataset.cartLimit = 'true';
    return button;
  }
  function render(next, preserveAdjustments = false) {
    const keepAdjustments = preserveAdjustments && dirty;
    state = next;
    const count = state.items.reduce((total, item) => total + item.quantity, 0);
    text('count', count); text('heading-count', count);
    text('bubble-total', money(state.total)); text('checkout-total', money(state.total));
    opener.setAttribute('aria-label', `${labels.open} · ${count} ${labels.items} · ${money(state.total)}`);
    items.replaceChildren();
    state.items.forEach(item => {
      const row = element('article', 'sales-cart-item');
      const copy = element('div', 'sales-cart-item-copy');
      copy.append(element('strong', '', item.name));
      if (item.sku) copy.append(element('small', '', item.sku));
      copy.append(element('small', '', `${money(item.unit_price)} ${labels.each}`));
      const quantity = element('div', 'sales-cart-quantity');
      quantity.append(itemButton(`${labels.decrease} · ${item.name}`, '−', item.product_id, item.quantity - 1, '', item.line_id));
      const output = element('output', '', item.quantity);
      output.setAttribute('aria-label', `${labels.quantity} · ${item.name}`); quantity.append(output);
      quantity.append(itemButton(`${labels.increase} · ${item.name}`, '+', item.product_id, item.quantity + 1, '', item.line_id));
      copy.append(quantity);
      const priceEditor = element('details', 'sales-line-price');
      priceEditor.append(element('summary', '', labels.price_edit || 'Modifier le prix'));
      const priceForm = element('form'); priceForm.dataset.linePrice = item.line_id || `p${item.product_id}`;
      const priceId = `cart-price-${priceForm.dataset.linePrice}`;
      const priceLabel = element('label', '', `${labels.price_label || 'Prix unitaire · hors taxes ($)'} · ${item.name}`);
      priceLabel.htmlFor = priceId;
      const priceInput = element('input'); priceInput.id = priceId; priceInput.name = 'unit_price';
      priceInput.type = 'number'; priceInput.inputMode = 'decimal'; priceInput.min = '0'; priceInput.max = '1000000'; priceInput.step = '0.01'; priceInput.required = true;
      priceInput.value = (item.unit_price / 100).toFixed(2);
      const priceSave = element('button','button secondary small',labels.price_save || 'Enregistrer le prix'); priceSave.type = 'submit'; priceSave.dataset.cartPriceSave = '';
      priceForm.append(priceLabel,priceInput,priceSave); priceEditor.append(priceForm); copy.append(priceEditor);
      const side = element('div', 'sales-cart-item-side');
      side.append(element('strong', '', money(item.line_total)));
      side.append(itemButton(`${labels.remove} · ${item.name}`, labels.remove, item.product_id, 0, 'sales-cart-remove', item.line_id));
      row.append(copy, side); items.append(row);
    });
    empty.hidden = count > 0; details.hidden = count === 0;
    for (const key of ['subtotal','fee','tps','tvq','total']) text(key, money(state[key]));
    text('discount', `−${money(state.discount)}`);
    text('fee-label', state.fee_label || labels.fees);
    text('tps-rate', state.tps_rate); text('tvq-rate', state.tvq_rate);
    find('discount-row').hidden = !state.discount;
    find('fee-row').hidden = !state.fee;
    if (!keepAdjustments) {
      discountType.value = state.discount_type;
      discountValue.value = state.discount_value || '0';
      feeValue.value = state.fee_value || '0'; feeLabel.value = state.fee_label || '';
    }
    discountValue.max = state.discount_type === 'percent' ? '100' : '1000000';
    if (Object.prototype.hasOwnProperty.call(state,'square_attempt')) setSquareAttempt(state.square_attempt);
    dirty = keepAdjustments; renderCash(); enable();
  }
  async function request(url, values = null) {
    const options = {credentials:'same-origin', cache:'no-store', headers:{Accept:'application/json'}};
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    let timeout = null;
    if (controller) { options.signal = controller.signal; timeout = window.setTimeout(() => controller.abort(), 25000); }
    if (values !== null) {
      options.method = 'POST';
      const body = new FormData();
      body.set('csrf_token', root.dataset.csrf);
      for (const [key, value] of Object.entries(values)) body.set(key, String(value));
      options.body = body;
    }
    try {
      const response = await fetch(url, options);
      if (!response.headers.get('content-type')?.includes('application/json')) throw new Error(labels.error);
      const result = await response.json();
      if (!response.ok) {
        if (response.status === 409 && result.state) render(result.state);
        if (result.attempt) setSquareAttempt(result.attempt);
        const failure = new Error(result.message || (response.status === 409 ? labels.stale : labels.error));
        failure.stale = response.status === 409;
        throw failure;
      }
      return result;
    } finally { if (timeout !== null) window.clearTimeout(timeout); }
  }
  function invoiceTarget(url) {
    if (!url) throw new Error(labels.error);
    const target = new URL(url, window.location.href);
    if (target.origin !== window.location.origin || !target.pathname.startsWith('/prices/invoices/')) throw new Error(labels.error);
    return target.href;
  }
  function stopSquarePolling() { window.clearTimeout(squareTimer); squareTimer = null; }
  function setSquareAttempt(attempt) {
    const changed = squareAttempt?.id !== attempt?.id;
    squareAttempt = attempt; if (changed) squarePolls = 0;
    const panel = find('square-status');
    if (panel) {
      panel.hidden = !attempt;
      text('square-amount', attempt ? money(attempt.amount) : '');
      const messages = {UNKNOWN:labels.square_unknown,PENDING:labels.square_pending,IN_PROGRESS:labels.square_progress,VERIFYING:labels.square_verifying,CANCEL_REQUESTED:labels.square_canceling,CANCELED:labels.square_canceled,REJECTED:labels.square_rejected,COMPLETED:labels.square_completed};
      text('square-message', attempt ? attempt.message || messages[attempt.status] || labels.square_unknown : '');
      const help = find('square-help');
      if (help) { help.hidden = !squareActive(); help.textContent = squarePolls >= 150 ? labels.square_paused : labels.square_wait; }
    }
    if (!squareActive()) stopSquarePolling();
    let completedTarget = null;
    if (attempt?.status === 'COMPLETED' && attempt.invoice_url) { completedTarget = invoiceTarget(attempt.invoice_url); squareNavigating = true; }
    enable();
    if (attempt?.status === 'COMPLETED' && attempt.invoice_url) {
      stopSquarePolling(); window.location.assign(completedTarget);
    } else scheduleSquarePolling();
  }
  function scheduleSquarePolling() {
    if (squareActive() && squarePolls >= 150) { const help = find('square-help'); if (help) { help.hidden = false; help.textContent = labels.square_paused; } }
    if (!squareActive() || squareTimer !== null || squarePolls >= 150 || squareRequestBusy) return;
    squareTimer = window.setTimeout(() => { squareTimer = null; squarePolls++; checkSquare(false); }, 4000);
  }
  async function checkSquare(manual = true, cancel = false) {
    if (squareRequestBusy || busy || !root.dataset.squareCurrentUrl) return;
    if (manual) squarePolls = 0;
    stopSquarePolling(); squareRequestBusy = true; enable();
    try {
      const url = squareAttempt?.id ? `${root.dataset.squareCheckoutUrl}/${encodeURIComponent(squareAttempt.id)}/${cancel ? 'cancel' : 'refresh'}` : root.dataset.squareCurrentUrl;
      const result = await request(url, squareAttempt?.id ? {} : null);
      setSquareAttempt(result.attempt || null); if (result.attempt || manual) showError('');
      // Canceled attempts release the existing draft, never create an invoice.
      if (!result.attempt || ['CANCELED','REJECTED'].includes(result.attempt.status)) {
        render(await request(root.dataset.cartUrl), true);
      }
    } catch (failure) { showError(failure.message || labels.square_unknown); }
    finally { squareRequestBusy = false; enable(); scheduleSquarePolling(); }
  }
  async function refresh() {
    if (busy) return;
    setBusy(true);
    try { render(await request(root.dataset.cartUrl)); showError(''); }
    catch (failure) { showError(failure.message); }
    finally { setBusy(false); }
  }
  function announce(message) {
    window.clearTimeout(feedbackTimer);
    feedback.textContent = message; feedback.hidden = false;
    feedbackTimer = window.setTimeout(() => { feedback.hidden = true; }, 2600);
  }
  function cancelCartMotion() {
    if (cartMotion) { cartMotion.cancel(); cartMotion = null; }
  }
  function quietCartMotion(element, from) {
    cancelCartMotion();
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || typeof element.animate !== 'function') return;
    // Opacity never moves the close control or creates a fixed-position containing block.
    // No animation completion or timer can delay/reopen a closed basket.
    try { cartMotion = element.animate([{opacity:from},{opacity:1}],{duration:100,easing:'ease-out'}); }
    catch (_) { cartMotion = null; }
  }
  function open(from = opener) {
    window.clearTimeout(closeTimer); closeTimer = null;
    dialog.classList.remove('is-closing'); lastOpener = from;
    if (!cartScrollState && document.body.style) {
      cartScrollState = {x:window.scrollX || 0,y:window.scrollY || 0,styles:{}};
      for (const property of ['position','top','left','width']) cartScrollState.styles[property] = document.body.style[property] || '';
      document.body.style.position = 'fixed'; document.body.style.top = `${-cartScrollState.y}px`;
      document.body.style.left = `${-cartScrollState.x}px`; document.body.style.width = '100%';
    }
    if (!dialog.open) { dialog.showModal(); quietCartMotion(dialog,.9); }
    fitCartViewport();
    document.body.classList.add('sales-cart-open');
    opener.setAttribute('aria-expanded','true');
    if (!state && !busy) refresh();
  }
  function fitCartViewport() {
    if (!dialog.open || !window.visualViewport || !dialog.style?.setProperty) return;
    dialog.style.setProperty('--cart-visible-height', `${Math.round(window.visualViewport.height)}px`);
    dialog.style.setProperty('--cart-visible-top', `${Math.round(window.visualViewport.offsetTop)}px`);
  }
  window.visualViewport?.addEventListener('resize',fitCartViewport);
  window.visualViewport?.addEventListener('scroll',fitCartViewport);
  window.addEventListener('resize',fitCartViewport);
  function restoreCartScroll() {
    if (!cartScrollState) return;
    for (const [property,value] of Object.entries(cartScrollState.styles)) document.body.style[property] = value;
    const rootStyle = document.documentElement.style;
    const previousBehavior = rootStyle.scrollBehavior;
    rootStyle.scrollBehavior = 'auto';
    window.scrollTo?.(cartScrollState.x,cartScrollState.y);
    rootStyle.scrollBehavior = previousBehavior;
    cartScrollState = null;
  }
  function close() {
    if (!dialog.open) return;
    window.clearTimeout(closeTimer); closeTimer = null;
    opener.setAttribute('aria-expanded','false');
    cancelCartMotion();
    dialog.classList.remove('is-closing');
    dialog.close();
    document.body.classList.remove('sales-cart-open');
    restoreCartScroll();
  }
  dialog.addEventListener('close', () => {
    if (dialog.open) return; // A queued native close event must not unlock a reopened basket.
    cancelCartMotion();
    window.clearTimeout(closeTimer); closeTimer = null;
    dialog.classList.remove('is-closing');
    document.body.classList.remove('sales-cart-open');
    opener.setAttribute('aria-expanded','false');
    restoreCartScroll();
    if (lastOpener?.isConnected) lastOpener.focus({preventScroll:true});
    // The drawer closes immediately; only its launcher fades back into view.
    quietCartMotion(opener,.7);
  });
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) close();
  });
  root.querySelectorAll('[data-cart-close]').forEach(button => button.addEventListener('click', close));
  opener.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button > 0) return;
    event.preventDefault(); if (dialog.open && closeTimer === null) close(); else open(opener);
  });
  opener.setAttribute('role', 'button');
  opener.addEventListener('keydown', event => { if (event.key === ' ') { event.preventDefault(); opener.click(); } });
  addButtons.forEach(button => {
    button.hidden = false;
    button.addEventListener('click', async () => {
      if (busy || squareActive() || !state) return;
      setBusy(true); showError('');
      try {
        render(await request(root.dataset.addUrl, {product_id:button.dataset.cartAdd,quantity:1,revision:state.revision}), true);
        announce(labels.added);
      } catch (failure) { showError(failure.message); open(button); }
      finally { setBusy(false); }
    });
  });
  items.addEventListener('click', async event => {
    const button = event.target.closest('[data-cart-mutation]');
    if (!button || !items.contains(button) || busy || squareActive() || !state) return;
    const productId = button.dataset.productId, lineId = button.dataset.lineId, newQuantity = Number(button.dataset.quantity);
    const increase = button.getAttribute('aria-label').startsWith(labels.increase);
    setBusy(true); showError('');
    let focusTarget = null;
    try {
      render(await request(root.dataset.itemUrl, {line_id:button.dataset.lineId,product_id:productId,quantity:newQuantity,revision:state.revision}), true);
      focusTarget = Array.from(items.querySelectorAll('[data-cart-mutation]')).find(control => control.dataset.lineId === lineId && (increase ? control.getAttribute('aria-label').startsWith(labels.increase) : control.getAttribute('aria-label').startsWith(labels.decrease))) || dialog.querySelector('[data-cart-close]');
    } catch (failure) { showError(failure.message); }
    finally { setBusy(false); if (focusTarget) focusTarget.focus(); }
  });
  items.addEventListener('submit', async event => {
    const form = event.target.closest('form[data-line-price]');
    if (!form || !items.contains(form)) return;
    event.preventDefault();
    if (busy || squareActive() || !state || !form.reportValidity()) return;
    const price = form.elements.namedItem('unit_price').value;
    setBusy(true); showError('');
    try { render(await request(root.dataset.priceUrl,{line_id:form.dataset.linePrice,unit_price:price,revision:state.revision}),true); }
    catch (failure) { showError(failure.message); }
    finally { setBusy(false); }
  });
  customForm?.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || squareActive() || !state || !customForm.reportValidity()) return;
    const values = {revision:state.revision};
    for (const key of ['name','unit_price','quantity']) values[key] = customForm.elements.namedItem(key).value;
    setBusy(true); showError('');
    try { render(await request(root.dataset.customUrl,values),true); customForm.reset(); announce(labels.custom_added || labels.added); }
    catch (failure) { showError(failure.message); }
    finally { setBusy(false); }
  });
  const adjustmentChanged = () => {
    dirty = true;
    discountValue.max = discountType.value === 'percent' ? '100' : '1000000';
    if (discountType.value === 'none') discountValue.value = '0';
    enable();
  };
  adjust.addEventListener('input', adjustmentChanged);
  adjust.addEventListener('change', adjustmentChanged);
  adjust.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || squareActive() || !state || !adjust.reportValidity()) return;
    const values = {revision:state.revision,discount_type:discountType.value,
      discount_value:discountType.value === 'none' ? '0' : discountValue.value,
      fee_value:feeValue.value,fee_label:feeLabel.value};
    setBusy(true); showError('');
    try { render(await request(root.dataset.adjustUrl, values)); }
    catch (failure) { showError(failure.message); }
    finally { setBusy(false); }
  });
  if (cashPanel) {
    checkout.addEventListener('change', event => {
      if (event.target.name === 'payment_method' && checkout.elements.namedItem('payment_method').value !== 'cash') {
        cashTender.clear(); if (cashAmount) cashAmount.value = '';
      }
      if (event.target.name === 'payment_method' || event.target.name === 'cash_mode') updateCash();
    });
    if (cashAmount) cashAmount.addEventListener('input', updateCash);
    cashPanel.addEventListener('click', event => {
      if (busy || squareActive() || !state) return;
      const add = event.target.closest('[data-cash-add]'), remove = event.target.closest('[data-cash-remove]');
      if (add && cashPanel.contains(add)) {
        const value = Number(add.dataset.cashAdd); cashTender.set(value, Math.min(999,(cashTender.get(value) || 0) + 1)); updateCash();
      } else if (remove && cashPanel.contains(remove)) {
        const value = Number(remove.dataset.cashRemove); cashTender.set(value, Math.max(0,(cashTender.get(value) || 0) - 1)); updateCash();
      } else if (event.target.closest('[data-cart-cash-clear]')) {
        cashTender.clear(); if (cashAmount) cashAmount.value = ''; updateCash();
      }
    });
  }
  checkout.addEventListener('submit', async event => {
    event.preventDefault();
    renderCash(); enable();
    if (busy || squareActive() || squareNavigating || dirty || !cashReady || squareUnavailable() || !state?.items?.length || !checkout.reportValidity()) return;
    const values = {revision:state.revision,checkout_key:state.checkout_key,
      payment_method:checkout.elements.namedItem('payment_method').value,
      customer_name:checkout.elements.namedItem('customer_name').value};
    if (cashPanel && values.payment_method === 'cash') {
      values.cash_mode = cashMode.value;
      if (cashMode.value === 'amount') values.cash_received = (receivedAmount() / 100).toFixed(2);
      else values.cash_tender = JSON.stringify(Object.fromEntries([...cashTender].filter(([,count]) => count > 0)));
    }
    const useSquare = squareCheckout();
    if (useSquare && ['CANCELED','REJECTED'].includes(squareAttempt?.status)) values.retry = '1';
    submit.dataset.submitting = 'true'; setBusy(true); showError('');
    if (useSquare) setSquareAttempt(null);
    try {
      const result = await request(useSquare ? root.dataset.squareCheckoutUrl : root.dataset.checkoutUrl, values);
      if (useSquare) { setSquareAttempt(result.attempt); submit.dataset.submitting = 'false'; setBusy(false); scheduleSquarePolling(); }
      else window.location.assign(invoiceTarget(result.invoice_url));
      // The drawer remains locked until navigation; retries carry the same idempotency key.
    } catch (failure) {
      // A lost response can hide a successful creation. Keep the cart locked
      // until the server confirms its current attempt; never start another charge.
      if (useSquare && !squareAttempt) setSquareAttempt({id:null,status:'UNKNOWN',amount:state.total,can_cancel:false});
      submit.dataset.submitting = 'false'; setBusy(false); showError(failure.message);
      if (useSquare) await checkSquare(false);
    }
  });
  find('square-refresh')?.addEventListener('click', () => checkSquare(true));
  find('square-cancel')?.addEventListener('click', () => checkSquare(true,true));
  window.addEventListener('pagehide', () => { stopSquarePolling(); close(); restoreCartScroll(); });
  window.addEventListener('pageshow', event => { if (event.persisted) { stopSquarePolling(); busy = false; squareNavigating = false; squareAttempt = null; refresh(); } });
  opener.hidden = false; refresh();
})();
