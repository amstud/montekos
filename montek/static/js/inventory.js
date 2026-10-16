(() => {
  const form = document.querySelector('[data-order-form]');
  if (!form) return;
  const show = (section, active) => {
    section.hidden = !active;
    for (const input of section.querySelectorAll('input,select,button,textarea')) {
      input.disabled = !active;
      if (input.hasAttribute('data-order-required')) input.required = active;
    }
  };
  const refresh = () => {
    const kind = form.querySelector('input[name="kind"]:checked')?.value || 'stock';
    for (const section of form.querySelectorAll('[data-order-section]')) {
      show(section, section.dataset.orderSection === kind);
    }
    const mode = form.querySelector('[data-stock-mode]').value;
    for (const section of form.querySelectorAll('[data-stock-section]')) {
      show(section, kind === 'stock' && section.dataset.stockSection === mode);
    }
  };
  form.addEventListener('change', event => {
    if (event.target.name === 'kind' || event.target.hasAttribute('data-stock-mode')) refresh();
  });
  refresh();
})();
