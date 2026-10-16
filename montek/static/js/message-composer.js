(() => {
  const text = document.getElementById('client-message');
  if (!text) return;
  const update = () => {
    const sms = document.querySelector('[data-compose-sms]');
    const mail = document.querySelector('[data-compose-email]');
    if (sms) sms.href = `sms:${sms.dataset.composeSms}?body=${encodeURIComponent(text.value)}`;
    if (mail) mail.href = `mailto:${encodeURIComponent(mail.dataset.composeEmail).replace(/%40/g,'@')}?subject=${encodeURIComponent(mail.dataset.composeSubject)}&body=${encodeURIComponent(text.value.replace(/\r\n|\r|\n/g,'\r\n'))}`;
  };
  text.addEventListener('input', update);
  update();
})();
