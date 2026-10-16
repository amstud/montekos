/* Older Safari still validates and dispatches submit when a submit button is clicked. */
(() => {
  'use strict';
  const prototype = window.HTMLFormElement?.prototype;
  if (!prototype || typeof prototype.requestSubmit === 'function') return;
  Object.defineProperty(prototype, 'requestSubmit', {configurable:true,writable:true,value:function(submitter) {
    if (submitter != null) {
      if (!/^(BUTTON|INPUT)$/.test(submitter.tagName) || !['submit','image'].includes(submitter.type)) {
        throw new TypeError('The submitter must be a submit button.');
      }
      if (submitter.form !== this) throw new DOMException('The submitter belongs to another form.','NotFoundError');
      submitter.click();
      return;
    }
    const button = document.createElement('button');
    button.type = 'submit'; button.hidden = true;
    this.appendChild(button);
    try { button.click(); } finally { button.remove(); }
  }});
})();
