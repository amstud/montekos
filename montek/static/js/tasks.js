(() => {
  if (typeof fetch !== 'function' || typeof FormData !== 'function') return;
  const tr = value => window.MONTEK_I18N?.[value] || value;
  document.addEventListener('submit', async event => {
    const form = event.target.closest('[data-task-toggle]');
    if (!form) return;
    event.preventDefault();
    const button = form.querySelector('button');
    if (button.disabled) return;
    const card = form.closest('[data-task-card]');
    let notice = card.querySelector('[data-task-feedback]');
    if (!notice) {
      notice = document.createElement('p'); notice.dataset.taskFeedback = '';
      notice.className = 'task-feedback'; notice.setAttribute('role', 'status'); card.appendChild(notice);
    }
    notice.hidden = true; button.disabled = true; button.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(form.action, {method:'POST', body:new FormData(form), headers:{Accept:'application/json'}, credentials:'same-origin'});
      const data = await response.json().catch(() => null);
      if (!response.ok || response.redirected || typeof data?.done !== 'boolean') throw new Error();
      card.classList.toggle('is-done', data.done);
      form.elements.done.value = data.done ? '0' : '1';
      const label = document.createElement('span'); label.textContent = tr(data.done ? 'Rouvrir' : 'Terminer');
      const icon = button.querySelector('svg'); button.replaceChildren(...(icon ? [icon] : []), label);
      button.classList.toggle('secondary', data.done); button.classList.toggle('task-complete', !data.done);
      const badge = card.querySelector('.section-heading .badge');
      if (badge) { badge.textContent=data.done?tr('Terminée'):badge.dataset.openLabel; badge.className='badge '+(data.done?'mint':badge.dataset.openClass); }
    } catch (_) {
      notice.textContent=tr('La tâche n’a pas pu être enregistrée. Réessayez.'); notice.hidden=false;
    } finally { button.disabled=false; button.removeAttribute('aria-busy'); }
  });
})();
