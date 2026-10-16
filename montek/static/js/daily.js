(() => {
  const message = key => window.MONTEK_I18N?.[key] || key;
  if (typeof fetch !== 'function' || typeof FormData !== 'function') return;
  const pending = new Set();
  const apply = state => {
    document.querySelectorAll('[data-daily-item="' + state.id + '"]').forEach(item => {
      item.classList.toggle('is-done', state.done);
      const form = item.querySelector('[data-daily-check]');
      const button = form.querySelector('[data-daily-box]');
      button.setAttribute('aria-checked', state.done ? 'true' : 'false');
      button.setAttribute('aria-label', message(state.done ? 'Rouvrir' : 'Terminer') + ' : ' + button.dataset.title);
      form.elements.done.value = state.done ? '0' : '1';
      item.querySelector('[data-daily-status]').hidden = !state.done;
    });
    [['remaining', state.remaining], ['done', state.checked], ['total', state.total]].forEach(([key, value]) => {
      document.querySelectorAll('[data-daily-' + key + ']').forEach(node => { node.textContent = String(value); });
    });
    if (state.team) [['remaining', state.team.remaining], ['done', state.team.checked], ['total', state.team.total]].forEach(([key, value]) => {
      document.querySelectorAll('[data-daily-team-' + key + ']').forEach(node => { node.textContent = String(value); });
    });
  };
  document.addEventListener('submit', async event => {
    const form = event.target.closest('[data-daily-check]');
    if (!form) return;
    event.preventDefault();
    if (pending.has(form.dataset.dailyId)) return;
    const list = form.closest('[data-daily-list]');
    const notice = list.querySelector('[data-daily-message]');
    const buttons = [...document.querySelectorAll('[data-daily-check][data-daily-id="' + form.dataset.dailyId + '"] [data-daily-box]')];
    form.dataset.busy = 'true';
    pending.add(form.dataset.dailyId);
    buttons.forEach(button => { button.disabled = true; });
    notice.hidden = true;
    notice.replaceChildren();
    try {
      const response = await fetch(form.action, {method: 'POST', body: new FormData(form),
        headers: {Accept: 'application/json'}, credentials: 'same-origin'});
      const state = await response.json().catch(() => null);
      if (!response.ok || !state || typeof state.done !== 'boolean') {
        notice.textContent = state?.error || message('La tâche n’a pas pu être enregistrée. Réessayez.');
        if (state?.refresh || response.status === 400 || response.redirected) {
          const link = document.createElement('a');
          link.href = window.location.href;
          link.textContent = message('Actualiser');
          notice.appendChild(link);
        }
        notice.hidden = false;
        return;
      }
      apply(state);
    } catch (_) {
      notice.textContent = message('Connexion interrompue. Réessayez de cocher la tâche.');
      notice.hidden = false;
    } finally {
      form.dataset.busy = 'false';
      pending.delete(form.dataset.dailyId);
      buttons.forEach(button => { button.disabled = false; });
    }
  });
  document.addEventListener('click', event => {
    document.querySelectorAll('[data-daily-menu][open]').forEach(menu => {
      if (!menu.contains(event.target)) menu.open = false;
    });
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') document.querySelectorAll('[data-daily-menu][open]').forEach(menu => {
      menu.open = false;
      menu.querySelector('summary').focus();
    });
  });
})();
