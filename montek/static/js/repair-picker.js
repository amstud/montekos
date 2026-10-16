/* Search the existing dossier choices; the original select remains the submitted value. */
(() => {
  'use strict';
  const english = document.documentElement.lang === 'en';
  const strings = english ? {
    search:'Search by customer, device or case number', choose:'Choose a case from the results.',
    none:'No matching case.', more:'Refine the search to see more results.'
  } : {
    search:'Rechercher un client, un appareil ou un numéro', choose:'Choisissez un dossier dans les résultats.',
    none:'Aucun dossier trouvé.', more:'Précisez la recherche pour voir les autres résultats.'
  };
  const normalize = value => String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase();
  document.querySelectorAll('select[name="repair_id"]').forEach((select, index) => {
    if (select.dataset.repairSearchReady === 'true') return;
    select.dataset.repairSearchReady = 'true';
    if (!select.id) {
      let id = 'repair-search-select-' + index;
      while (document.getElementById(id)) id += '-field';
      select.id = id;
    }
    const wrapper = document.createElement('div'); wrapper.className = 'repair-search';
    const input = document.createElement('input'); input.type = 'search'; input.autocomplete = 'off';
    input.id = select.id + '-search'; input.placeholder = strings.search; input.disabled = select.disabled;
    input.setAttribute('aria-label',strings.search); input.setAttribute('role','combobox');
    input.setAttribute('aria-autocomplete','list'); input.setAttribute('aria-expanded','false');
    const list = document.createElement('div'); list.id = input.id + '-results';
    list.className = 'repair-search-results'; list.hidden = true; list.setAttribute('role','listbox');
    list.setAttribute('aria-label',strings.search); input.setAttribute('aria-controls',list.id);
    const message = document.createElement('p'); message.className = 'repair-search-message';
    message.setAttribute('role','status'); message.hidden = true;
    wrapper.append(input,list,message);
    const control = select.closest('.qr-select-control') || select;
    control.before(wrapper);
    let matches = [], active = -1, internal = false;
    const choices = () => Array.from(select.options).filter(option => option.value && !option.disabled);
    const selected = () => choices().find(option => option.value === select.value);
    function close() {
      list.hidden = true; message.hidden = true; active = -1;
      input.setAttribute('aria-expanded','false'); input.removeAttribute('aria-activedescendant');
    }
    function sync() {
      if (internal) return;
      input.value = selected()?.textContent.trim() || ''; input.setCustomValidity(''); close();
    }
    function activate(position) {
      const buttons = Array.from(list.children);
      active = Math.max(0,Math.min(position,buttons.length - 1));
      buttons.forEach((button,index) => button.setAttribute('aria-selected',String(index === active)));
      if (buttons[active]) {
        input.setAttribute('aria-activedescendant',buttons[active].id);
        buttons[active].scrollIntoView?.({block:'nearest'});
      }
    }
    function choose(option) {
      if (select.disabled || option.disabled) return;
      select.value = option.value;
      select.dispatchEvent(new Event('input',{bubbles:true}));
      select.dispatchEvent(new Event('change',{bubbles:true}));
      sync(); input.focus({preventScroll:true});
    }
    function render() {
      const words = normalize(input.value).trim().split(/\s+/).filter(Boolean);
      const all = choices().filter(option => words.every(word => normalize(option.textContent).includes(word)));
      matches = all.slice(0,8); active = -1; list.replaceChildren();
      matches.forEach((option,index) => {
        const button = document.createElement('button'); button.type = 'button';
        button.id = list.id + '-' + index; button.textContent = option.textContent;
        button.setAttribute('role','option'); button.setAttribute('aria-selected','false'); button.tabIndex = -1;
        button.addEventListener('pointerdown',event => event.preventDefault());
        button.addEventListener('click',() => choose(option)); list.append(button);
      });
      list.hidden = !matches.length; input.setAttribute('aria-expanded',String(Boolean(matches.length)));
      input.removeAttribute('aria-activedescendant');
      message.textContent = !all.length ? strings.none : all.length > matches.length ? strings.more : '';
      message.hidden = !message.textContent;
    }
    input.addEventListener('input',() => {
      // A typed query must never silently submit a previously chosen dossier.
      internal = true; select.value = '';
      select.dispatchEvent(new Event('input',{bubbles:true}));
      select.dispatchEvent(new Event('change',{bubbles:true})); internal = false;
      input.setCustomValidity(input.value.trim() ? strings.choose : ''); render();
    });
    input.addEventListener('focus',render);
    input.addEventListener('keydown',event => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault(); if (list.hidden) render();
        if (matches.length) activate(active < 0 ? (event.key === 'ArrowDown' ? 0 : matches.length - 1) : active + (event.key === 'ArrowDown' ? 1 : -1));
      } else if (event.key === 'Enter' && (!list.hidden || input.validationMessage)) {
        event.preventDefault();
        if (active >= 0) choose(matches[active]); else if (matches.length === 1) choose(matches[0]);
        else input.reportValidity();
      } else if (event.key === 'Escape') { event.preventDefault(); close(); }
    });
    wrapper.addEventListener('focusout',event => { if (!wrapper.contains(event.relatedTarget)) close(); });
    select.addEventListener('change',sync);
    select.form?.addEventListener('reset',() => window.setTimeout(sync,0));
    sync();
  });
})();
