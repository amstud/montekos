(() => {
  const dialog = document.getElementById('calendar-dialog');
  if (!dialog || typeof dialog.showModal !== 'function') return;
  const content = dialog.querySelector('[data-calendar-content]');
  const message = key => window.MONTEK_I18N?.[key] || key;
  let requestNumber = 0;
  let controller;
  async function load(month, focusHeading = false) {
    const number = ++requestNumber;
    controller?.abort();
    controller = new AbortController();
    content.setAttribute('aria-busy', 'true');
    const params = new URLSearchParams({fragment: '1'});
    if (month) params.set('month', month);
    try {
      const response = await fetch('/calendar?' + params, {signal: controller.signal, credentials: 'same-origin'});
      if (!response.ok) throw new Error('calendar');
      const html = await response.text();
      if (number !== requestNumber || !dialog.open) return;
      content.innerHTML = html;
      if (focusHeading) content.querySelector('[data-calendar-heading]')?.focus();
    } catch (error) {
      if (error.name === 'AbortError' || number !== requestNumber || !dialog.open) return;
      const notice = document.createElement('p');
      notice.className = 'calendar-error';
      notice.textContent = message('Le calendrier n’a pas pu être chargé. Réessayez.');
      content.replaceChildren(notice);
    } finally {
      if (number === requestNumber) content.removeAttribute('aria-busy');
    }
  }
  document.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
    const trigger = event.target.closest('[data-open-calendar]');
    if (trigger) {
      event.preventDefault();
      if (!dialog.open) dialog.showModal();
      content.textContent = message('Chargement du calendrier…');
      load();
      return;
    }
    const link = event.target.closest('[data-calendar-month]');
    if (link && dialog.contains(link)) {
      event.preventDefault();
      load(link.dataset.calendarMonth, true);
    }
  });
  dialog.addEventListener('close', () => { requestNumber++; controller?.abort(); content.removeAttribute('aria-busy'); });
  dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
})();
