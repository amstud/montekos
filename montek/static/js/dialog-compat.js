/* Local dialog fallback for Safari versions without showModal. No prototypes change. */
(() => {
  'use strict';
  const registered = new WeakMap();
  const active = [];
  const background = new Map();
  let scrollState = null, clickTrigger = null, triggerTimer = null;
  const top = () => active[active.length - 1];
  const attribute = (element, name, value) => value === null ? element.removeAttribute(name) : element.setAttribute(name, value);
  function rememberBackground(element) {
    if (!background.has(element)) background.set(element, {inert:element.inert,ariaHidden:element.getAttribute('aria-hidden')});
  }
  function restoreBackground(element, saved) {
    element.inert = saved.inert;
    attribute(element, 'aria-hidden', saved.ariaHidden);
  }
  function updateBackground() {
    const current = top();
    if (!current) {
      background.forEach((saved, element) => restoreBackground(element, saved));
      background.clear();
      document.body.classList.remove('dialog-fallback-open');
      return;
    }
    document.body.classList.add('dialog-fallback-open');
    Array.from(document.body.children).forEach(element => {
      if (['SCRIPT','STYLE','LINK'].includes(element.tagName)) return;
      rememberBackground(element);
      if (element === current.dialog || element === current.backdrop) restoreBackground(element, background.get(element));
      else { element.inert = true; element.setAttribute('aria-hidden', 'true'); }
    });
  }
  function lockScroll() {
    // The workshop drawer and basket already own their fixed-body scroll lock.
    if (scrollState || document.body.style.position === 'fixed') return;
    scrollState = {x:window.scrollX || 0,y:window.scrollY || 0,styles:{}};
    ['position','top','left','width'].forEach(key => { scrollState.styles[key] = document.body.style[key]; });
    document.body.style.position = 'fixed';
    document.body.style.top = -scrollState.y + 'px';
    document.body.style.left = -scrollState.x + 'px';
    document.body.style.width = '100%';
  }
  function unlockScroll() {
    if (!scrollState || active.length) return;
    Object.entries(scrollState.styles).forEach(([key,value]) => { document.body.style[key] = value; });
    const previous = document.documentElement.style.scrollBehavior;
    document.documentElement.style.scrollBehavior = 'auto';
    window.scrollTo(scrollState.x, scrollState.y);
    document.documentElement.style.scrollBehavior = previous;
    scrollState = null;
  }
  function visible(element) {
    if (!element || element.disabled || element.hidden || element.getAttribute('type') === 'hidden') return false;
    const tabindex = element.getAttribute('tabindex');
    if (tabindex !== null && Number(tabindex) < 0) return false;
    if (element.closest('[hidden]')) return false;
    return element.getClientRects().length > 0;
  }
  function controls(dialog) {
    return Array.from(dialog.querySelectorAll('a[href],area[href],button,input,select,textarea,[tabindex],[contenteditable]')).filter(visible);
  }
  function focus(element) {
    if (!element || typeof element.focus !== 'function') return;
    try { element.focus({preventScroll:true}); } catch (_) { element.focus(); }
  }
  function focusStart(state) {
    const preferred = state.dialog.querySelector('[autofocus]');
    focus(visible(preferred) ? preferred : controls(state.dialog)[0] || state.dialog);
  }
  function updateViewport() {
    const viewport = window.visualViewport;
    const width = viewport?.width || window.innerWidth || document.documentElement.clientWidth;
    const height = viewport?.height || window.innerHeight || document.documentElement.clientHeight;
    const left = viewport?.offsetLeft || 0, y = viewport?.offsetTop || 0;
    const right = Math.max(0, (window.innerWidth || width) - left - width);
    const values = {'width':width,'height':height,'left':left,'top':y,'right':right,'center-left':left + width / 2,'center-top':y + height / 2};
    active.forEach(state => [state.dialog,state.backdrop].forEach(element => {
      if (!element) return;
      Object.entries(values).forEach(([key,value]) => element.style.setProperty('--dialog-viewport-' + key, value + 'px'));
    }));
  }
  function cancel(state) {
    if (!state || !state.open) return;
    const event = new Event('cancel', {cancelable:true});
    if (state.dialog.dispatchEvent(event) && state.open) state.dialog.close();
  }
  function register(dialog) {
    if (!dialog || dialog.tagName.toLowerCase() !== 'dialog') return dialog;
    if (registered.has(dialog)) return dialog;
    if (typeof dialog.showModal === 'function' && typeof dialog.close === 'function' && 'open' in dialog) {
      registered.set(dialog, {native:true});
      return dialog;
    }
    const state = {dialog,open:false,backdrop:null,placeholder:null,opener:null,saved:null};
    registered.set(dialog, state);
    dialog.setAttribute('data-dialog-fallback', 'true');
    Object.defineProperty(dialog, 'open', {configurable:true,get:() => dialog.hasAttribute('open'),set:value => {
      if (value) dialog.setAttribute('open', ''); else dialog.removeAttribute('open');
    }});
    if (typeof dialog.returnValue !== 'string') dialog.returnValue = '';
    dialog.showModal = () => {
      if (state.open) return;
      state.opener = clickTrigger && clickTrigger.isConnected ? clickTrigger : document.activeElement;
      state.saved = {role:dialog.getAttribute('role'),ariaModal:dialog.getAttribute('aria-modal'),tabindex:dialog.getAttribute('tabindex')};
      state.placeholder = document.createComment('montek-dialog');
      if (dialog.parentNode) dialog.parentNode.insertBefore(state.placeholder, dialog);
      state.backdrop = document.createElement('div');
      state.backdrop.className = 'dialog-compat-backdrop';
      state.backdrop.setAttribute('aria-hidden', 'true');
      state.backdrop.addEventListener('click', event => { if (event.target === state.backdrop && top() === state) cancel(state); });
      document.body.append(state.backdrop, dialog);
      dialog.setAttribute('role', 'dialog'); dialog.setAttribute('aria-modal', 'true');
      if (!dialog.hasAttribute('tabindex')) dialog.setAttribute('tabindex', '-1');
      state.open = true; dialog.open = true; active.push(state);
      lockScroll(); updateBackground(); updateViewport(); focusStart(state);
    };
    dialog.close = value => {
      if (!state.open && !dialog.open) return;
      if (value !== undefined) dialog.returnValue = String(value);
      state.open = false; dialog.open = false;
      const index = active.indexOf(state); if (index >= 0) active.splice(index, 1);
      if (background.has(dialog)) { restoreBackground(dialog, background.get(dialog)); background.delete(dialog); }
      if (state.backdrop) { background.delete(state.backdrop); state.backdrop.remove(); state.backdrop = null; }
      if (state.placeholder?.parentNode) { state.placeholder.parentNode.insertBefore(dialog, state.placeholder); state.placeholder.remove(); }
      state.placeholder = null;
      if (state.saved) {
        attribute(dialog,'role',state.saved.role); attribute(dialog,'aria-modal',state.saved.ariaModal); attribute(dialog,'tabindex',state.saved.tabindex);
      }
      state.saved = null;
      updateBackground(); unlockScroll();
      dialog.dispatchEvent(new Event('close'));
      if (active.length) {
        lockScroll();
        if (state.opener && top().dialog.contains(state.opener) && visible(state.opener)) focus(state.opener);
        else focusStart(top());
      } else if (state.opener?.isConnected && visible(state.opener)) focus(state.opener);
      state.opener = null;
    };
    return dialog;
  }
  document.addEventListener('click', event => {
    const target = event.target;
    clickTrigger = target?.closest?.('button,a,input,select,textarea,[role="button"]') || null;
    window.clearTimeout(triggerTimer);
    triggerTimer = window.setTimeout(() => { clickTrigger = null; }, 0);
  }, true);
  document.addEventListener('keydown', event => {
    const current = top(); if (!current) return;
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); cancel(current); return; }
    if (event.key !== 'Tab') return;
    const list = controls(current.dialog), first = list[0] || current.dialog, last = list[list.length - 1] || current.dialog;
    const outside = !current.dialog.contains(document.activeElement);
    if (outside || !list.length || (event.shiftKey ? document.activeElement === first : document.activeElement === last)) {
      event.preventDefault(); focus(event.shiftKey ? last : first);
    }
  }, true);
  document.addEventListener('focusin', event => {
    const current = top(); if (current && !current.dialog.contains(event.target)) focusStart(current);
  }, true);
  window.addEventListener('resize', updateViewport);
  window.visualViewport?.addEventListener('resize', updateViewport);
  window.visualViewport?.addEventListener('scroll', updateViewport);
  window.addEventListener('pagehide', () => {
    [...active].reverse().forEach(state => state.dialog.close());
    window.clearTimeout(triggerTimer); clickTrigger = null;
  });
  window.MONTEK_DIALOGS = Object.freeze({register});
  document.querySelectorAll('dialog').forEach(register);
})();
