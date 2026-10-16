(() => {
  'use strict';
  const form = document.querySelector('[data-owner-invoice-form]');
  if (form) {
    const receipts = form.querySelector('[data-owner-receipts]');
    const output = form.querySelector('[data-owner-subtotal]');
    const formatter = new Intl.NumberFormat('fr-CA', {style: 'currency', currency: 'CAD'});
    const update = () => {
      const value = receipts.value.trim().replace(',', '.');
      if (!/^-?\d+(\.\d{1,2})?$/.test(value)) {
        output.textContent = value ? 'Montant à vérifier' : formatter.format(69);
        return;
      }
      const negative = value.startsWith('-');
      const [whole, fraction = ''] = value.replace(/^-/, '').split('.');
      const cents = (Number(whole) * 100 + Number(fraction.padEnd(2, '0'))) * (negative ? -1 : 1);
      if (!Number.isSafeInteger(cents) || Math.abs(cents) > 100000000000) {
        output.textContent = 'Montant à vérifier';
        return;
      }
      // Commission at 1 %, rounded to the nearest cent; the server issues the final invoice.
      output.textContent = formatter.format(Math.max(6900, Math.floor((cents + 50) / 100)) / 100);
    };
    receipts.addEventListener('input', update);
    update();
  }
  document.querySelectorAll('[data-owner-print]').forEach(button => {
    button.addEventListener('click', () => window.print());
  });
})();
