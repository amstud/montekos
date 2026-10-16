(() => {
  const picker = document.querySelector('[data-report-picker]');
  if (!picker) return;
  document.addEventListener('click', event => {
    if (picker.open && !picker.contains(event.target)) picker.open = false;
  });
  picker.addEventListener('keydown', event => {
    if (event.key === 'Escape' && picker.open) {
      picker.open = false;
      picker.querySelector('summary')?.focus();
      event.stopPropagation();
    }
  });
  const start = picker.querySelector('[name="start"]');
  const end = picker.querySelector('[name="end"]');
  start?.addEventListener('change', () => {
    end.min = start.value || '1900-01-01';
    if (start.value && end.value < start.value) end.value = start.value;
  });
})();
