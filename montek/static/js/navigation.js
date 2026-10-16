(() => {
  const root = document.documentElement;
  const sidebar = document.querySelector('[data-sidebar]');
  const sidebarToggle = sidebar?.querySelector('[data-sidebar-toggle]');
  const largeScreen = window.matchMedia('(min-width: 761px)');
  const signing = () => Boolean(root.classList?.contains('signature-screen-open'));
  function setSidebar(expanded, persist = true) {
    root.dataset.sidebar = expanded ? 'expanded' : 'collapsed';
    if (sidebarToggle) {
      const label = expanded ? sidebarToggle.dataset.labelCollapse : sidebarToggle.dataset.labelExpand;
      sidebarToggle.setAttribute('aria-expanded', String(expanded));
      sidebarToggle.setAttribute('aria-label', label);
      sidebarToggle.title = label;
    }
    if (persist) {
      try { localStorage.setItem('montek-sidebar', root.dataset.sidebar); } catch (_) {}
    }
  }
  if (sidebar && sidebarToggle) {
    setSidebar(root.dataset.sidebar !== 'collapsed', false);
    // Explicit controls only: a signature stroke or a normal touch drag must
    // never expand the rail, collapse it, or suppress the next link click.
    sidebarToggle.addEventListener('click', () => {
      if (!signing()) setSidebar(root.dataset.sidebar !== 'expanded');
    });
  }
  const drawer = document.getElementById('tools-drawer');
  if (!drawer || typeof drawer.showModal !== 'function') return;
  const triggers = [...document.querySelectorAll('[data-tools-open]')];
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const frame = callback => window.requestAnimationFrame ? window.requestAnimationFrame(callback) : window.setTimeout(callback,16);
  const cancelFrame = id => window.cancelAnimationFrame ? window.cancelAnimationFrame(id) : window.clearTimeout(id);
  let opener = null, firstFrame = null, secondFrame = null, scrollState = null;
  function lockScroll() {
    if (scrollState) return;
    scrollState = {top:window.scrollY || 0,left:window.scrollX || 0,styles:{}};
    ['position','top','left','width'].forEach(property => { scrollState.styles[property] = document.body.style[property]; });
    document.body.style.position = 'fixed';
    document.body.style.top = -scrollState.top + 'px';
    document.body.style.left = -scrollState.left + 'px';
    document.body.style.width = '100%';
  }
  function unlockScroll() {
    if (!scrollState) return;
    Object.entries(scrollState.styles).forEach(([property,value]) => { document.body.style[property] = value; });
    const previousBehavior = root.style.scrollBehavior;
    root.style.scrollBehavior = 'auto';
    window.scrollTo(scrollState.left,scrollState.top);
    root.style.scrollBehavior = previousBehavior;
    scrollState = null;
  }
  function cancelFrames() {
    if (firstFrame !== null) cancelFrame(firstFrame);
    if (secondFrame !== null) cancelFrame(secondFrame);
    firstFrame = secondFrame = null;
  }
  function expanded(value) {
    triggers.forEach(trigger => trigger.setAttribute('aria-expanded', String(value)));
  }
  function finishClose() {
    cancelFrames();
    drawer.classList.remove('is-visible');
    document.body.classList.remove('tools-drawer-open'); expanded(false);
    if (drawer.open) drawer.close();
    unlockScroll();
  }
  function close() {
    // Closing releases the modal and scroll lock immediately on every device.
    // Only opening fades in, so no animation can trap a tap behind the drawer.
    finishClose();
  }
  function open(trigger) {
    if (signing()) return;
    updateViewport();
    if (drawer.open) { close(); return; }
    opener = trigger;
    drawer.classList.remove('is-visible');
    lockScroll(); drawer.showModal(); document.body.classList.add('tools-drawer-open'); expanded(true);
    drawer.querySelector('[data-tools-close]').focus({preventScroll:true});
    if (reduced.matches) { drawer.classList.add('is-visible'); return; }
    // Stage a small opacity change without forced layout or a moving surface.
    firstFrame = frame(() => {
      firstFrame = null;
      secondFrame = frame(() => { secondFrame = null; if (drawer.open) drawer.classList.add('is-visible'); });
    });
  }
  triggers.forEach(trigger => {
    trigger.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); open(trigger);
    });
    trigger.addEventListener('keydown', event => {
      if (event.key === ' ') { event.preventDefault(); trigger.click(); }
    });
  });
  drawer.querySelector('[data-tools-close]').addEventListener('click', close);
  drawer.addEventListener('cancel', event => { event.preventDefault(); close(); });
  drawer.addEventListener('click', event => {
    if (event.target !== drawer) return;
    const bounds = drawer.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) close();
  });
  drawer.addEventListener('close', () => {
    if (drawer.open) return; // Ignore a native close event queued before a rapid reopen.
    cancelFrames();
    drawer.classList.remove('is-visible');
    document.body.classList.remove('tools-drawer-open'); expanded(false);
    unlockScroll();
    if (opener?.isConnected && opener.getClientRects().length) opener.focus({preventScroll:true});
    opener = null;
  });
  function updateViewport() {
    const viewport = window.visualViewport;
    const height = viewport?.height || window.innerHeight;
    if (height > 0) drawer.style.setProperty('--tools-viewport-height', height + 'px');
    const width = viewport?.width || window.innerWidth;
    if (width > 0) drawer.style.setProperty('--tools-viewport-width', width + 'px');
    drawer.style.setProperty('--tools-viewport-top', (viewport?.offsetTop || 0) + 'px');
    drawer.style.setProperty('--tools-viewport-left', (viewport?.offsetLeft || 0) + 'px');
  }
  largeScreen.addEventListener?.('change', () => { finishClose(); });
  window.addEventListener?.('orientationchange', finishClose);
  window.addEventListener?.('resize', updateViewport);
  window.visualViewport?.addEventListener?.('resize', updateViewport);
  window.visualViewport?.addEventListener?.('scroll', updateViewport);
  window.addEventListener?.('pageshow', () => { if (!drawer.open) finishClose(); updateViewport(); });
  reduced.addEventListener?.('change', () => {
    if (!reduced.matches || !drawer.open) return;
    cancelFrames(); drawer.classList.add('is-visible');
  });
  window.addEventListener?.('pagehide', finishClose);
  updateViewport();
})();
