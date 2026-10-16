(() => {
  const t = value => window.MONTEK_I18N?.[value] || value;
  document.querySelectorAll('[data-intake-form]').forEach(form => {
    const policies = [...form.querySelectorAll('[data-policy]')];
    const all = form.querySelector('[data-policy-all]');
    const sync = () => {
      if (!all) return;
      all.checked = policies.length > 0 && policies.every(input => input.checked);
      all.indeterminate = !all.checked && policies.some(input => input.checked);
    };
    all?.addEventListener('change', () => {
      policies.forEach(input => { input.checked = all.checked; }); sync();
    });
    policies.forEach(input => input.addEventListener('change', sync)); sync();
    const markRequired = () => {
      const customer = form.querySelector('input[name="completion"]:checked')?.value === 'customer';
      form.querySelectorAll('[data-intake-marker]').forEach(marker => { marker.textContent = customer ? '*' : ''; });
    };
    form.querySelectorAll('input[name="completion"]').forEach(choice => choice.addEventListener('change', markRequired));
    markRequired();
  });
  const examples = {desktop:'Ex. OptiPlex 7090, iMac 24…', laptop:'Ex. ThinkPad T14, MacBook Air M2…',
    tablet:'Ex. iPad Air 5, Galaxy Tab S9…', phone:'Ex. iPhone 14, Galaxy S23…',
    console:'Ex. PlayStation 5, Nintendo Switch…', other:'Référence ou modèle de l’appareil…'};
  document.querySelectorAll('[data-device-fields]').forEach(section => {
    const choices = [...section.querySelectorAll('input[name="device_type"]')];
    const problem = section.querySelector('[name="problem"]');
    const model = section.querySelector('[data-intake-model]');
    const chips = [...section.querySelectorAll('[data-intake-symptom]')];
    if (!problem) return;
    function selected() {
      const lines = problem.value.split('\n').map(value => value.trim());
      chips.forEach(chip => chip.setAttribute('aria-pressed', String(lines.includes(chip.dataset.intakeSymptom))));
    }
    function update() {
      const type = choices.find(choice => choice.checked)?.value || 'other';
      if (model) model.placeholder = t(examples[type] || examples.other);
      chips.forEach(chip => { chip.hidden = !chip.dataset.deviceTypes.split(' ').includes(type); });
    }
    choices.forEach(choice => choice.addEventListener('change', update));
    chips.forEach(chip => chip.addEventListener('click', () => {
      const symptom = chip.dataset.intakeSymptom;
      const lines = problem.value.split('\n').map(value => value.trim());
      if (!lines.includes(symptom)) {
        const next = problem.value.trim() ? problem.value.trim() + '\n' + symptom : symptom;
        if (next.length > problem.maxLength && problem.maxLength > 0) { problem.focus(); return; }
        problem.value = next;
        problem.dispatchEvent(new Event('input', {bubbles:true}));
      }
      selected();
      problem.focus({preventScroll:true});
    }));
    problem.addEventListener('input', selected);
    update(); selected();
  });
})();
