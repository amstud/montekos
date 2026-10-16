/* Run with node tests/test_sales_ui_v019.js. No browser packages are required. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../montek/static/js/sales.js'), 'utf8');

class Node {
  constructor(tag = 'div') {
    this.tagName = tag; this.children = []; this.dataset = {}; this.attributes = {};
    this.handlers = {}; this.hidden = false; this.disabled = false; this.value = '';
    this.textContent = ''; this.focused = 0; this.isConnected = true;
    this.style = {position:'',top:'',left:'',width:'',setProperty(key,value){this[key]=value;},removeProperty(key){delete this[key];}};
    if (tag === 'form') this.elements = {namedItem:name => this.querySelectorAll('input,select,textarea,button').find(node => node.name === name) || null};
    const classes = new Set();
    this.classList = {add: value => classes.add(value), remove: value => classes.delete(value), contains: value => classes.has(value)};
  }
  append(...nodes) { nodes.forEach(node => { node.parent = this; this.children.push(node); }); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  addEventListener(name, fn) { (this.handlers[name] ||= []).push(fn); }
  async emit(name, values = {}) {
    const event = {target:this, button:0, prevented:false, preventDefault() { this.prevented = true; }, ...values};
    for (const handler of this.handlers[name] || []) await handler(event);
    return event;
  }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key]; }
  matches(selector) {
    if (selector.includes(',')) return selector.split(',').some(part => this.matches(part.trim()));
    if (/^\w+$/.test(selector)) return this.tagName === selector;
    const match = /^([a-z]+)?\[data-([a-z-]+)\]$/.exec(selector);
    if (!match || match[1] && this.tagName !== match[1]) return false;
    const key = match[2].replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
    return Object.prototype.hasOwnProperty.call(this.dataset, key);
  }
  querySelectorAll(selector) {
    return this.children.flatMap(child => [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  closest(selector) { return this.matches(selector) ? this : this.parent?.closest(selector) || null; }
  contains(node) { return node === this || this.children.some(child => child.contains(node)); }
  focus() { if (!this.disabled) this.focused++; }
  click() { return this.emit('click'); }
  reportValidity() { return true; }
  reset() { this.querySelectorAll('input,select,textarea').forEach(control => { control.value = control.defaultValue || ''; }); }
}

function harness({reduced = false, initial, cash = false, square = false} = {}) {
  const documentElement = new Node('html'); documentElement.lang = 'fr'; documentElement.dataset.salesPaper = '80';
  const body = new Node('body'); documentElement.append(body);
  const paper = new Node('select'); paper.dataset.salesPaper = ''; paper.value = '80'; body.append(paper);
  const print = new Node('button'); print.dataset.salesPrint = ''; body.append(print);
  const root = new Node(); root.dataset = {sales:'',cartUrl:'/prices/cart',addUrl:'/prices/cart/add',itemUrl:'/prices/cart/item',customUrl:'/prices/cart/custom',priceUrl:'/prices/cart/price',adjustUrl:'/prices/cart/adjust',checkoutUrl:'/prices/cart/checkout',squareCheckoutUrl:'/square/checkout',squareCurrentUrl:'/square/checkout/current',csrf:'test-csrf'};
  body.append(root);
  const nodes = {};
  function node(key, tag = 'div', parent = root) {
    const value = new Node(tag); value.dataset[`cart${key.replace(/(^|-)([a-z])/g, (_, prefix, letter) => letter.toUpperCase())}`] = '';
    parent.append(value); nodes[key] = value; return value;
  }
  const dialog = node('dialog', 'dialog'); dialog.open = false;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; dialog.emit('close'); };
  dialog.getBoundingClientRect = () => ({left:400,right:870,top:0,bottom:800});
  node('open','a'); node('close','button',dialog);
  ['items','empty','details','error','pending','subtotal','discount','fee','tps','tvq','total','discount-row','fee-row','fee-label','tps-rate','tvq-rate','checkout-total','heading-count'].forEach(key => node(key,'div',dialog));
  ['feedback','count','bubble-total'].forEach(key => node(key));
  const custom = node('custom','form',dialog), customFields = {};
  for (const name of ['name','unit_price','quantity']) {
    const control = new Node('input');control.name=name;control.value=control.defaultValue=name==='quantity'?'1':'';
    customFields[name]=control;custom.append(control);
  }
  custom.append(new Node('button'));
  const adjust = node('adjust','form',dialog), fields = {};
  for (const [name, tag] of [['discount_type','select'],['discount_value','input'],['fee_value','input'],['fee_label','input']]) {
    fields[name] = new Node(tag); fields[name].value = name === 'discount_type' ? 'none' : name === 'fee_label' ? '' : '0'; adjust.append(fields[name]);
  }
  adjust.elements = {namedItem:name => fields[name]}; adjust.append(new Node('button'));
  const checkout = node('checkout','form',dialog);
  fields.payment_method = {value:'card'}; fields.customer_name = {value:''};
  checkout.elements = {namedItem:name => fields[name]};
  if (square) {
    const panel = node('square-status','section',checkout);
    ['square-amount','square-message','square-help'].forEach(key => node(key,'div',panel));
    ['square-refresh','square-cancel'].forEach(key => node(key,'button',panel));
    node('square-config','p',checkout); node('payment-note','small',checkout);
  }
  if (cash) {
    const panel = node('cash','section',checkout);
    ['cash-denominations','cash-counts','cash-amount-field','cash-payable','cash-received','cash-rounding','cash-rounding-row','cash-change','cash-status','cash-summary','cash-return','cash-return-section'].forEach(key => node(key,'div',panel));
    node('cash-clear','button',panel);
    fields.cash_mode = new Node('input'); fields.cash_mode.name = 'cash_mode'; fields.cash_mode.value = 'counts'; panel.append(fields.cash_mode);
    fields.cash_received = new Node('input'); fields.cash_received.name = 'cash_received'; panel.append(fields.cash_received);
  }
  // The always-visible checkout action lives outside the scrollable form.
  const submit = node('submit','button',dialog); submit.setAttribute('form','cart-checkout-form'); submit.append(new Node('span'));
  const add = new Node('button'); add.dataset.cartAdd = '4'; root.append(add);
  const labels = new Node('script'); labels.dataset.salesLabels = ''; labels.textContent = JSON.stringify({error:'error',stale:'stale',open:'open',items:'items',fees:'fees',each:'each',quantity:'quantity',increase:'increase',decrease:'decrease',remove:'remove',create:'create',creating:'creating',added:'added',square_pay:'Square pay',square_test_pay:'Square test',square_test_note:'Test mode',square_retry:'Square retry',square_pending:'Waiting for customer',square_progress:'Payment in progress',square_canceling:'Cancellation requested',square_canceled:'Canceled',square_rejected:'Rejected',square_unknown:'Connection interrupted',square_verifying:'Verifying payment',square_completed:'Completed',square_wait:'Wait for confirmation',square_paused:'Tracking paused',square_note:'Confirmed by Square',manual_note:'Manual payment'}); root.append(labels);
  const responses = [], calls = [], timers = new Map(), windowHandlers = {}, scrolls = []; let nextTimer = 0, assigned = null, prints = 0;
  class FormData { constructor() { this.values = new Map(); } set(key,value) { this.values.set(key,value); } get(key) { return this.values.get(key); } }
  const blank = {revision:0,checkout_key:'checkout-0',items:[],subtotal:0,discount:0,fee:0,fee_label:'',taxable:0,tps:0,tvq:0,total:0,tps_rate:'5',tvq_rate:'9.975',discount_type:'none',discount_value:'0',fee_value:'0'};
  responses.push({value:initial || blank});
  const fetch = async (url, options) => {
    calls.push({url,options}); const entry = responses.shift();
    if (!entry) throw new Error('Missing fixture response');
    if (entry.wait) await entry.wait;
    return {ok:!(entry.status >= 400),status:entry.status || 200,headers:{get:()=>entry.html ? 'text/html' : 'application/json'},json:async()=>entry.value};
  };
  const window = {location:{href:'http://localhost/prices/scan',origin:'http://localhost',assign:value=>{assigned=value;}},matchMedia:()=>({matches:reduced}),
    setTimeout(fn) { const id=++nextTimer; timers.set(id,fn); return id; },clearTimeout(id) { timers.delete(id); },
    addEventListener(name,fn) { windowHandlers[name]=fn; },print() { prints++; }};
  window.scrollX=11;window.scrollY=360;window.scrollTo=(x,y)=>scrolls.push({x,y});
  const viewport = new Node();Object.assign(viewport,{height:734,width:1194,offsetTop:0,offsetLeft:0});window.visualViewport=viewport;
  const document = {documentElement,body,createElement:tag=>new Node(tag),querySelector:selector=>documentElement.matches(selector)?documentElement:documentElement.querySelector(selector)};
  vm.runInNewContext(source,{document,window,fetch,FormData,Intl,URL,console});
  return {nodes,fields,customFields,add,paper,print,documentElement,body,responses,calls,timers,windowHandlers,blank,dialog,window,viewport,scrolls,
    get assigned() { return assigned; },get prints() { return prints; },
    async settle() { for(let i=0;i<5;i++) await new Promise(resolve=>setImmediate(resolve)); },
    finishClose() { for(const [id,fn] of [...timers]) { timers.delete(id); fn(); } }};
}

const product = {product_id:4,name:'Câble <script>',sku:'USB-C',unit_price:1495,quantity:1,line_total:1495};
const withProduct = blank => ({...blank,revision:1,items:[product],subtotal:1495,taxable:1495,tps:75,tvq:149,total:1719});
async function runTests() {
  const test = harness(); await test.settle();
  const template = fs.readFileSync(path.join(__dirname,'../montek/templates/price_scan.html'),'utf8');
  assert.match(template, /<form id="cart-checkout-form" data-cart-checkout>/);
  assert.match(template, /<footer class="sales-cart-footer">[\s\S]*?<button type="submit" form="cart-checkout-form"/,'Footer action targets the scrollable checkout form');
  assert.equal(test.nodes.open.hidden,false); assert.equal(test.add.disabled,false);
  assert.equal(test.nodes.submit.disabled,true,'Empty carts cannot be invoiced');
  test.responses.push({value:withProduct(test.blank)}); await test.add.click();
  assert.equal(test.calls[1].url,'/prices/cart/add');
  assert.equal(test.calls[1].options.body.get('csrf_token'),'test-csrf');
  assert.equal(test.calls[1].options.body.get('revision'),'0');
  assert.equal(test.nodes.count.textContent,1); assert.equal(test.nodes.submit.disabled,false);
  assert.equal(test.nodes.items.querySelector('strong').textContent,'Câble <script>','Names are text, never HTML');
  await test.nodes.open.click(); assert.equal(test.dialog.open,true);
  assert.equal(test.nodes.open.getAttribute('aria-expanded'),'true');
  test.fields.discount_type.value='percent'; test.fields.discount_value.value='10'; test.fields.fee_value.value='2';
  await test.nodes.adjust.emit('input'); assert.equal(test.nodes.submit.disabled,true);
  const beforeCheckout = test.calls.length; await test.nodes.checkout.emit('submit');
  assert.equal(test.calls.length,beforeCheckout,'Unsaved adjustments cannot be silently omitted');
  const plus = test.nodes.items.querySelectorAll('[data-cart-mutation]')[1];
  const two = {...withProduct(test.blank),revision:2,items:[{...product,quantity:2,line_total:2990}],subtotal:2990,taxable:2990,tps:150,tvq:298,total:3438};
  test.responses.push({value:two}); await test.nodes.items.emit('click',{target:plus});
  assert.equal(test.fields.discount_value.value,'10'); assert.equal(test.fields.fee_value.value,'2');
  assert.equal(test.nodes.submit.disabled,true,'Quantity changes preserve pending adjustments');
  assert.equal(test.nodes.items.querySelectorAll('[data-cart-mutation]')[1].focused,1);
  const adjusted = {...two,revision:3,discount_type:'percent',discount_value:'10',discount:299,fee:200,fee_value:'2',taxable:2891,tps:145,tvq:288,total:3324};
  test.responses.push({value:adjusted}); await test.nodes.adjust.emit('submit');
  assert.equal(test.calls.at(-1).options.body.get('discount_type'),'percent');
  assert.equal(test.calls.at(-1).options.body.get('fee_value'),'2');
  assert.equal(test.nodes.submit.disabled,false); assert.equal(test.nodes.pending.hidden,true);
  assert.equal(test.nodes.total.textContent,new Intl.NumberFormat('fr-CA',{style:'currency',currency:'CAD',currencyDisplay:'narrowSymbol'}).format(33.24));
  test.fields.payment_method.value='cash'; test.fields.customer_name.value='Client test';
  test.responses.push({status:409,value:{message:'Panier modifié',state:{...adjusted,revision:4,total:3400}}});
  await test.nodes.checkout.emit('submit'); assert.equal(test.nodes.error.textContent,'Panier modifié');
  assert.equal(test.fields.payment_method.value,'cash'); assert.equal(test.fields.customer_name.value,'Client test');
  assert.equal(test.nodes.submit.disabled,false); assert.equal(test.assigned,null);
  test.responses.push({value:{invoice_url:'/prices/invoices/12345'}}); await test.nodes.checkout.emit('submit');
  assert.equal(test.calls.at(-1).options.body.get('revision'),'4');
  assert.equal(test.calls.at(-1).options.body.get('payment_method'),'cash');
  assert.equal(test.calls.at(-1).options.body.get('checkout_key'),'checkout-0');
  assert.equal(test.assigned,'http://localhost/prices/invoices/12345');
  assert.equal(test.nodes.submit.disabled,true,'Double checkout remains blocked during navigation');
  const callsAfter = test.calls.length; await test.nodes.checkout.emit('submit'); assert.equal(test.calls.length,callsAfter);
  const escaped = await test.dialog.emit('cancel'); assert.equal(escaped.prevented,true);
  test.finishClose(); assert.equal(test.dialog.open,false); assert.equal(test.nodes.open.focused,1);
  assert.equal(test.body.classList.contains('sales-cart-open'),false);
  test.paper.value='56'; await test.paper.emit('change');
  assert.equal(test.documentElement.dataset.salesPaper,'56','Select is used instead of the html element carrying the same data attribute');
  test.paper.value='a4'; await test.paper.emit('change'); assert.equal(test.documentElement.dataset.salesPaper,'a4');
  await test.print.click(); assert.equal(test.prints,1);

  const quiet = harness({reduced:true,initial:withProduct(test.blank)}); await quiet.settle();
  await quiet.nodes.open.click(); await quiet.nodes.close.click(); assert.equal(quiet.dialog.open,false);
  assert.equal(quiet.nodes.open.focused,1,'Reduced motion restores focus without a delay');
  const capped = harness({initial:{...withProduct(test.blank),items:[{...product,quantity:999}]}}); await capped.settle();
  assert.equal(capped.nodes.items.querySelectorAll('[data-cart-mutation]')[1].disabled,true,'Quantity ceiling prevents impossible increments');
  console.log('Sales drawer: server totals, CSRF/revisions, dirty adjustments, quantity/focus, stale checkout, duplicate guard, printer sizes and reduced motion passed.');
}
module.exports = {harness, Node};
if (require.main === module) runTests().catch(error => { console.error(error); process.exitCode=1; });
