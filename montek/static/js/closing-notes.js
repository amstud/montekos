(() => {
  const field=document.querySelector('[data-closing-text]');
  if (!field) return;
  const output=document.querySelector('[data-closing-feedback]');
  const t=value=>window.MONTEK_I18N?.[value] || value;
  const copied=()=>{output.textContent=t('Résumé copié. Collez-le dans votre groupe WhatsApp.');};
  async function copy() {
    try {await navigator.clipboard.writeText(field.value);copied();}
    catch (_) {
      field.focus(); field.select();
      if (document.execCommand && document.execCommand('copy')) copied();
      else output.textContent=t('Le résumé est sélectionné. Utilisez Copier pour le partager.');
    }
  }
  document.querySelector('[data-closing-copy]').addEventListener('click',copy);
  document.querySelector('[data-closing-share]').addEventListener('click',async()=>{
    if (typeof navigator.share!=='function') {await copy();return;}
    try {await navigator.share({title:t('Notes de fermeture'),text:field.value});}
    catch (error) {if (error.name!=='AbortError') await copy();}
  });
})();
