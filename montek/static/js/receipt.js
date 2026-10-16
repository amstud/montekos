(() => {
  const paper = document.querySelector('[data-receipt-paper]');
  const print = document.querySelector('[data-receipt-print]');
  if (paper) paper.addEventListener('change', () => {
    document.documentElement.dataset.paper = ['56', '58', '80'].includes(paper.value) ? paper.value : '80';
  });
  if (print) print.addEventListener('click', () => window.print());
})();
