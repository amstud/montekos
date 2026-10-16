/* Exercise Square checkout against server fixtures; never calls Square. */
const assert = require('node:assert/strict');
const {harness,Node} = require('./test_sales_ui_v019.js');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const product = {product_id:4,name:'Produit fictif',sku:'TEST',unit_price:1495,quantity:1,line_total:1495};
const state = {revision:1,checkout_key:'square-key',items:[product],subtotal:1495,discount:0,fee:0,fee_label:'',taxable:1495,tps:75,tvq:149,total:1719,tps_rate:'5',tvq_rate:'9.975',discount_type:'none',discount_value:'0',fee_value:'0',square:{enabled:true,configured:true,environment:'sandbox'},square_attempt:null};
const attempt = {id:4,status:'PENDING',amount:1719,invoice_url:null,can_cancel:true};
async function timer(test) {
  const entry = [...test.timers][0]; assert.ok(entry,'Pending payments schedule follow-up');
  test.timers.delete(entry[0]); entry[1](); await test.settle();
}
function setupHarness(sandbox = false) {
  class SetupNode extends Node {
    matches(selector) {
      const named = /^\[name="([a-z_]+)"\]$/.exec(selector);
      return named ? this.name === named[1] : super.matches(selector);
    }
  }
  const root = new SetupNode(); root.dataset={squareSettings:'',csrf:'csrf-setup',locationId:'LOC1',enabled:'true',locationsUrl:'/square/locations',pairUrl:'/square/pair',pairRefreshUrl:'/square/pair/0/refresh',testDeviceUrl:'/square/test-device'};
  const nodes={};
  const node=(name,tag='div',parent=root)=>{
    const value=new SetupNode(tag); value.dataset[`square${name.replace(/(^|-)([a-z])/g,(_,prefix,letter)=>letter.toUpperCase())}`]='';
    parent.append(value); nodes[name]=value; return value;
  };
  for(const key of ['error','feedback','state']) node(key);
  node('locations','button');
  const select=new SetupNode('select'); select.name='location_id'; select.value='LOC1'; root.append(select);
  if(sandbox) node('test-device','button');
  else {
    const pair=node('pair','form'), name=new SetupNode('input'); name.value='Caisse fictive'; pair.append(name,new SetupNode('button')); pair.elements={namedItem:()=>name};
    const result=node('pair-result'); ['pair-code','pair-status'].forEach(key=>node(key,'div',result)); node('pair-refresh','button',result);
  }
  const labels=node('labels','script'); labels.textContent=JSON.stringify({error:'Unavailable',loading:'Connecting',locations:'Locations refreshed',choose:'Choose',paired:'Paired',waiting:'Waiting',expired:'Expired',ready:'Connected',checking:'Checking',test_ready:'Simulator ready'});
  const calls=[],responses=[];
  class FormData {constructor(){this.values=new Map();}set(key,value){this.values.set(key,value);}get(key){return this.values.get(key);}}
  const fetch=async(url,options)=>{calls.push({url,options});const entry=responses.shift();if(!entry)throw new Error('Missing response');return{ok:!(entry.status>=400),headers:{get:()=>entry.html?'text/html':'application/json'},json:async()=>entry.value};};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../montek/static/js/square-settings.js'),'utf8'),{document:{querySelector:()=>root,createElement:tag=>new SetupNode(tag)},fetch,FormData,console});
  return{nodes,select,calls,responses};
}
async function setupTests() {
  const t=setupHarness(); assert.equal(t.calls.length,0,'Loading settings never initiates a Square operation');
  t.responses.push({value:{locations:[{id:'LOC1',name:'Atelier <script>'},{id:'LOC2',name:'Deuxième lieu'}]}}); await t.nodes.locations.click();
  assert.equal(t.calls[0].options.body.get('csrf_token'),'csrf-setup'); assert.equal(t.select.children[1].textContent,'Atelier <script>','Names remain plain text');
  t.select.value='LOC2'; await t.select.emit('change');
  assert.equal(t.nodes.pair.querySelector('button').disabled,true,'New locations must be saved before pairing');
  await t.nodes.pair.emit('submit'); assert.equal(t.calls.length,1);
  t.select.value='LOC1'; await t.select.emit('change');
  t.responses.push({value:{pair:{id:8,code:'TEST-CODE',status:'UNPAIRED'}}}); await t.nodes.pair.emit('submit');
  assert.equal(t.calls.at(-1).url,'/square/pair'); assert.equal(t.calls.at(-1).options.body.get('name'),'Caisse fictive');
  assert.equal(t.nodes['pair-code'].textContent,'TEST-CODE'); assert.equal(t.nodes['pair-status'].textContent,'Waiting');
  t.responses.push({value:{pair:{id:8,code:'TEST-CODE',status:'PAIRED'}}}); await t.nodes['pair-refresh'].click();
  assert.equal(t.calls.at(-1).url,'/square/pair/8/refresh'); assert.equal(t.nodes.state.textContent,'Connected');
  assert.equal(t.nodes['pair-refresh'].hidden,true);
  const virtual=setupHarness(true); virtual.responses.push({value:{square:{enabled:true,configured:true,device_name:'Sandbox'}}}); await virtual.nodes['test-device'].click();
  assert.equal(virtual.calls.at(-1).url,'/square/test-device'); assert.equal(virtual.calls.at(-1).options.body.get('csrf_token'),'csrf-setup');
  assert.equal(virtual.nodes.feedback.textContent,'Simulator ready'); assert.equal(virtual.nodes.state.textContent,'Connected');
  assert.equal(virtual.nodes.pair,undefined,'Sandbox cannot submit a physical pairing code');
  virtual.responses.push({status:503,value:{message:'Token unavailable'}}); await virtual.nodes.locations.click();
  assert.equal(virtual.nodes.error.textContent,'Token unavailable'); assert.equal(virtual.nodes.locations.disabled,false,'Errors release setup controls');
}
async function run() {
  const t = harness({square:true,initial:state}); await t.settle();
  assert.equal(t.nodes.submit.querySelector('span').textContent,'Square test');
  assert.equal(t.nodes.submit.disabled,false);
  t.responses.push({value:{attempt}}); await t.nodes.checkout.emit('submit');
  assert.equal(t.calls.at(-1).url,'/square/checkout');
  const body=t.calls.at(-1).options.body;
  assert.equal(body.get('csrf_token'),'test-csrf'); assert.equal(body.get('checkout_key'),'square-key');
  assert.equal(body.get('total'),undefined,'The server decides the amount');
  assert.equal(t.assigned,null,'A pending charge never opens a paid invoice');
  assert.equal(t.nodes.submit.disabled,true); assert.equal(t.add.disabled,true);
  assert.equal(t.fields.discount_type.disabled,true);
  const calls=t.calls.length; await t.nodes.checkout.emit('submit'); await t.add.click();
  assert.equal(t.calls.length,calls,'Pending Square checkout blocks duplicate charges and cart changes');
  t.responses.push({value:{attempt:{...attempt,status:'IN_PROGRESS',can_cancel:false}}}); await timer(t);
  assert.equal(t.calls.at(-1).url,'/square/checkout/4/refresh');
  assert.equal(t.calls.at(-1).options.method,'POST');
  assert.equal(t.calls.at(-1).options.body.get('csrf_token'),'test-csrf');
  assert.equal(t.nodes['square-message'].textContent,'Payment in progress');
  assert.equal(t.nodes['square-cancel'].hidden,true);
  t.responses.push({value:{attempt:{...attempt,status:'COMPLETED',invoice_url:'/prices/invoices/12',can_cancel:false}}}); await timer(t);
  assert.equal(t.assigned,'http://localhost/prices/invoices/12');
  assert.equal(t.nodes.submit.disabled,true,'Completed checkout stays locked until navigation');
  assert.equal(t.timers.size,0,'Confirmed payments stop polling');
  const ended=t.calls.length; await t.nodes.checkout.emit('submit'); assert.equal(t.calls.length,ended);

  const cancel = harness({square:true,initial:{...state,square_attempt:attempt}}); await cancel.settle();
  cancel.responses.push({value:{attempt:{...attempt,status:'CANCEL_REQUESTED'}}}); await cancel.nodes['square-cancel'].click();
  assert.equal(cancel.calls.at(-1).url,'/square/checkout/4/cancel'); assert.equal(cancel.nodes.submit.disabled,true);
  const canceled={...attempt,status:'CANCELED',can_cancel:false};
  cancel.responses.push({value:{attempt:canceled}},{value:{...state,square_attempt:canceled}}); await timer(cancel);
  assert.equal(cancel.assigned,null); assert.equal(cancel.nodes.submit.disabled,false);
  assert.equal(cancel.nodes.submit.querySelector('span').textContent,'Square retry');
  cancel.responses.push({value:{attempt:{...attempt,id:5}}}); await cancel.nodes.checkout.emit('submit');
  assert.equal(cancel.calls.at(-1).options.body.get('retry'),'1','A fresh charge requires the explicit retry action');

  const lost=harness({square:true,initial:state}); await lost.settle();
  lost.responses.push({status:503,value:{message:'Network interrupted'}},{status:503,value:{message:'Still interrupted'}});
  await lost.nodes.checkout.emit('submit');
  assert.equal(lost.calls.at(-1).url,'/square/checkout/current','Lost responses recover the server attempt first');
  assert.equal(lost.nodes.submit.disabled,true); assert.equal(lost.add.disabled,true);
  assert.equal(lost.assigned,null,'Unknown payments cannot become paid invoices');
  lost.responses.push({value:{attempt} }); await lost.nodes['square-refresh'].click();
  assert.equal(lost.nodes['square-message'].textContent,'Waiting for customer'); assert.equal(lost.nodes.submit.disabled,true);

  const unpaired=harness({square:true,cash:true,initial:{...state,square:{enabled:true,configured:false}}}); await unpaired.settle();
  assert.equal(unpaired.nodes.submit.disabled,true); assert.equal(unpaired.nodes['square-config'].hidden,false);
  unpaired.fields.payment_method.value='cash'; await unpaired.nodes.checkout.emit('change',{target:{name:'payment_method'}});
  assert.equal(unpaired.nodes['square-config'].hidden,true,'Cash remains available before Square setup');
  const manual=harness({square:true,initial:{...state,square:{enabled:false,configured:false}}}); await manual.settle();
  assert.equal(manual.nodes.submit.querySelector('span').textContent,'create');
  manual.responses.push({value:{invoice_url:'/prices/invoices/13'}}); await manual.nodes.checkout.emit('submit');
  assert.equal(manual.calls.at(-1).url,'/prices/cart/checkout','Disabled Square keeps the established manual flow');

  const resumed=harness({square:true,initial:{...state,square_attempt:{...attempt,status:'VERIFYING',can_cancel:false}}}); await resumed.settle();
  assert.equal(resumed.nodes.submit.disabled,true); assert.equal(resumed.nodes['square-cancel'].hidden,true);
  assert.equal(resumed.nodes['square-message'].textContent,'Verifying payment');
  resumed.windowHandlers.pagehide(); assert.equal(resumed.timers.size,0,'Leaving the page stops network polling');
  const bounded=harness({square:true,initial:{...state,square_attempt:attempt}}); await bounded.settle();
  for(let index=0;index<150;index++) { bounded.responses.push({value:{attempt}}); await timer(bounded); }
  assert.equal(bounded.timers.size,0,'Tracking stops after ten minutes instead of polling forever');
  assert.equal(bounded.nodes['square-help'].textContent,'Tracking paused');
  assert.equal(bounded.nodes.submit.disabled,true,'Paused tracking does not release an unresolved charge');
  bounded.responses.push({value:{attempt}}); await bounded.nodes['square-refresh'].click();
  assert.ok(bounded.timers.size>0,'An explicit refresh restarts bounded tracking');
  await setupTests();
  console.log('Square UI: server amounts, CSRF, pending locks, polling, confirmed invoices, cancellation/retry, network recovery, manual fallback, pairing and resume passed.');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
