/* Native details remain usable without JS, including older iPad Safari. */
(() => {
  'use strict';
  const menus = Array.from(document.querySelectorAll('[data-repair-filters], .device-list .repair-row-edit'));
  const focus = element => {
    if (!element || typeof element.focus !== 'function') return;
    try { element.focus({preventScroll:true}); } catch (_) { element.focus(); }
  };
  function fitFilters(menu) {
    if (!menu.open || !menu.hasAttribute('data-repair-filters')) return;
    const panel = menu.querySelector('.repair-filter-panel');
    if (!panel) return;
    const viewport = window.visualViewport;
    let bottom = (viewport?.offsetTop || 0) + (viewport?.height || window.innerHeight);
    // The fixed mobile navigation occupies real touch space above the safe-area
    // inset; a scrollable panel must finish before it, including after rotation.
    const navigation = document.querySelector('.bottom-nav')?.getBoundingClientRect();
    if (navigation && navigation.height > 0 && navigation.top < bottom && navigation.bottom > (viewport?.offsetTop || 0)) {
      bottom = navigation.top;
    }
    const available = Math.max(96, bottom - panel.getBoundingClientRect().top - 16);
    panel.style.maxHeight = available + 'px';
  }
  function close(menu, restoreFocus = false) {
    if (!menu.open) return;
    menu.open = false;
    menu.querySelector('summary')?.setAttribute('aria-expanded', 'false');
    if (restoreFocus) focus(menu.querySelector('summary'));
  }
  menus.forEach(menu => {
    const summary = menu.querySelector('summary');
    summary?.setAttribute('aria-expanded', String(menu.open));
    menu.addEventListener('toggle', () => {
      summary?.setAttribute('aria-expanded', String(menu.open));
      if (!menu.open) return;
      menus.forEach(other => { if (other !== menu) close(other); });
      fitFilters(menu);
      // The value replaces the amount in context; keyboard users arrive directly
      // in its field. Select contents only after a deliberate open action.
      const field = menu.querySelector('form input:not([type="hidden"]), form select');
      focus(field);
      if (menu.hasAttribute('data-estimate-editor') && field?.value && typeof field.select === 'function') field.select();
    });
    menu.querySelectorAll('[data-filters-close], [data-row-edit-close]').forEach(button => {
      button.addEventListener('click', () => close(menu, true));
    });
  });
  document.addEventListener('click', event => {
    menus.forEach(menu => { if (menu.open && !menu.contains(event.target)) close(menu); });
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    const open = menus.filter(menu => menu.open);
    const menu = open.find(item => item.contains(document.activeElement)) || open[open.length - 1];
    if (!menu) return;
    event.preventDefault(); event.stopPropagation(); close(menu, true);
  });
  window.addEventListener('pagehide', () => menus.forEach(menu => close(menu)));
  window.addEventListener('resize', () => menus.forEach(fitFilters));
  window.visualViewport?.addEventListener('resize', () => menus.forEach(fitFilters));
  window.visualViewport?.addEventListener('scroll', () => menus.forEach(fitFilters));
})();
