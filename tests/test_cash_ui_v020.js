/* Real sales script with a disposable DOM: payment changes and server snapshots. */
const assert = require('node:assert/strict');
const {harness} = require('./test_sales_ui_v019.js');
const money = cents => new Intl.NumberFormat('fr-CA',{style:'currency',currency:'CAD',currencyDisplay:'narrowSymbol'}).format(cents/100);
const product = {product_id:1,name:'Articles fictifs',sku:'TEST',unit_price:4490,quantity:1,line_total:4490};
const filled = {revision:1,checkout_key:'key-1',items:[product],subtotal:4490,discount:0,fee:0,fee_label:'',taxable:4490,tps:225,tvq:448,total:5163,tps_rate:'5',tvq_rate:'9.975',discount_type:'none',discount_value:'0',fee_value:'0',cash_payable:5165,cash_rounding:2,cash_denominations:[10000,5000,2000,1000,500,200,100,25,10,5]};
async function selectCash(test) {
  test.fields.payment_method.value='cash';
  await test.nodes.checkout.emit('change',{target:{name:'payment_method'}});
}
async function addCash(test,value) {
  const button=test.nodes['cash-denominations'].querySelectorAll('[data-cash-add]').find(node=>node.dataset.cashAdd===String(value));
  await test.nodes.cash.emit('click',{target:button});
}
async function run() {
  const t = harness({cash:true,initial:filled}); await t.settle();
  assert.equal(t.nodes.cash.hidden,true);
  assert.equal(t.nodes.submit.disabled,false,'Card flow remains available');
  await selectCash(t);
  assert.equal(t.nodes.cash.hidden,false);
  assert.equal(t.nodes.submit.disabled,true,'No received cash cannot finalize a paid sale');
  assert.equal(t.nodes['checkout-total'].textContent,money(5165));
  await addCash(t,5000);
  assert.equal(t.nodes.submit.disabled,true,'One fifty dollar bill is insufficient');
  await addCash(t,2000);
  assert.equal(t.nodes['cash-received'].textContent,money(7000));
  assert.equal(t.nodes['cash-change'].textContent,money(1835));
  assert.equal(t.nodes.submit.disabled,false);
  const returned=t.nodes['cash-return'].children.map(chip=>chip.children.map(node=>String(node.textContent)).join(' '));
  assert.equal(returned.length,6,'Change uses six bills/coins, including ten cents');
  assert.equal(t.nodes['cash-return-section'].hidden,false);
  t.responses.push({status:409,value:{message:'Révision modifiée',state:{...filled,revision:2,total:6163,cash_payable:6165}}});
  await t.nodes.checkout.emit('submit');
  const body=t.calls.at(-1).options.body;
  assert.equal(body.get('csrf_token'),'test-csrf');
  assert.equal(body.get('cash_mode'),'counts');
  assert.deepEqual(JSON.parse(body.get('cash_tender')),{'5000':1,'2000':1});
  assert.equal(body.get('cash_change'),undefined,'Browser does not dictate change');
  assert.equal(t.nodes['cash-received'].textContent,money(7000),'Revision refresh keeps received denominations');
  assert.equal(t.nodes['cash-change'].textContent,money(835));
  t.fields.payment_method.value='card'; await t.nodes.checkout.emit('change',{target:{name:'payment_method'}});
  assert.equal(t.nodes.cash.hidden,true); assert.equal(t.nodes['checkout-total'].textContent,money(6163));
  await selectCash(t); assert.equal(t.nodes.submit.disabled,true,'Switching away clears previous cash');
  t.fields.cash_mode.value='amount'; await t.nodes.checkout.emit('change',{target:{name:'cash_mode'}});
  t.fields.cash_received.value='70,01'; await t.fields.cash_received.emit('input'); assert.equal(t.nodes.submit.disabled,true);
  t.fields.cash_received.value='70,00'; await t.fields.cash_received.emit('input'); assert.equal(t.nodes.submit.disabled,false);
  t.responses.push({value:{invoice_url:'/prices/invoices/1'}}); await t.nodes.checkout.emit('submit');
  assert.equal(t.calls.at(-1).options.body.get('cash_received'),'70.00');
  assert.equal(t.calls.at(-1).options.body.get('cash_tender'),undefined);
  const exact=harness({cash:true,initial:{...filled,total:5,cash_payable:5,cash_rounding:0}}); await exact.settle(); await selectCash(exact);
  exact.fields.cash_mode.value='amount'; await exact.nodes.checkout.emit('change',{target:{name:'cash_mode'}});
  exact.fields.cash_received.value=',05'; await exact.fields.cash_received.emit('input'); assert.equal(exact.nodes.submit.disabled,false);
  const zero=harness({cash:true,initial:{...filled,total:0,cash_payable:0,cash_rounding:0}}); await zero.settle(); await selectCash(zero);
  assert.equal(zero.nodes.submit.disabled,false,'Zero value sales require no fabricated cash');
  console.log('Cash UI: bill counts, insufficient tender, rounded due/change, stale amounts, card clearing, manual input and zero totals passed.');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
