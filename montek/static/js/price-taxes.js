(() => {
  "use strict";
  // The server remains authoritative. Older browsers keep the saved breakdown.
  if (typeof BigInt !== "function") return;
  const two = BigInt(2), hundred = BigInt(100);
  function fraction(value) {
    const match = /^(\d+)(?:\.(\d+))?$/.exec(String(value).trim());
    if (!match || match[0].length > 5000) return null;
    const decimals = match[2] || "";
    return { numerator: BigInt(match[1] + decimals), denominator: BigInt(10) ** BigInt(decimals.length) };
  }
  function rounded(numerator, denominator) {
    return (numerator * two + denominator) / (denominator * two);
  }
  const formatter = new Intl.NumberFormat(document.documentElement.lang === "en" ? "en-CA" : "fr-CA", {
    style: "currency", currency: "CAD"
  });
  document.querySelectorAll("[data-price-tax-form]").forEach(form => {
    const input = form.querySelector('input[name="price"]');
    const preview = form.querySelector(".price-tax-preview");
    const tps = fraction(form.dataset.taxTps), tvq = fraction(form.dataset.taxTvq);
    if (!input || !preview || !tps || !tvq ||
        tps.numerator > hundred * tps.denominator || tvq.numerator > hundred * tvq.denominator) return;
    function update() {
      const amount = fraction(input.value);
      preview.hidden = false;
      const output = key => preview.querySelector("[data-price-" + key + "]");
      if (!amount || amount.numerator > BigInt(1000000) * amount.denominator) {
        ["subtotal", "tps", "tvq", "total"].forEach(key => { output(key).textContent = "—"; });
        return;
      }
      const subtotal = rounded(amount.numerator * hundred, amount.denominator);
      const gst = rounded(subtotal * tps.numerator, tps.denominator * hundred);
      const qst = rounded(subtotal * tvq.numerator, tvq.denominator * hundred);
      const amounts = { subtotal, tps: gst, tvq: qst, total: subtotal + gst + qst };
      Object.keys(amounts).forEach(key => { output(key).textContent = formatter.format(Number(amounts[key]) / 100); });
    }
    input.addEventListener("input", update);
    update();
  });
})();
