const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(path.join(__dirname, '../montek/static/js/price-scan.js'), 'utf8');
function element(dataset={}) {
  return {dataset, hidden:false, disabled:false, textContent:'', listeners:{}, attrs:{},
    addEventListener(type, callback) {this.listeners[type]=callback;},
    setAttribute(name,value) {this.attrs[name]=value;}, removeAttribute(name) {delete this.attrs[name];}};
}
function harness(state='missing') {
  const panel=element({statusUrl:'/prices/vision/status',state,readyLabel:'Prête',errorLabel:'Connexion interrompue'});
  const form=element();form.action='/prices/vision/install';form.csrf='session-token';
  const button=element({workingLabel:'Préparation',installLabel:'Installer'});
  const message=element(),progress=element(),label=element();
  form.querySelector=selector=>selector==='button'?button:null;
  panel.querySelector=selector=>({'[data-vision-install]':form,'[data-vision-message]':message,'[data-vision-progress]':progress,'[data-vision-state]':label})[selector]||null;
  const document=element();document.hidden=false;
  document.querySelector=selector=>selector==='[data-price-vision]'?panel:null;
  const window=element();const timers=new Map();let timerId=0;const calls=[],responses=[];
  const fetch=async (url,options)=>{calls.push({url,options});const next=responses.shift();if(next instanceof Error)throw next;return next||{ok:true,headers:{get:()=> 'application/json'},json:async()=>({state:'ready',percent:100,available:true})};};
  const response=data=>({ok:true,headers:{get:()=> 'application/json'},json:async()=>data});
  vm.runInNewContext(source,{document,window,fetch,FormData:class {constructor(form){this.csrf=form.csrf;}},
    setTimeout:callback=>{timers.set(++timerId,callback);return timerId;},clearTimeout:id=>timers.delete(id)});
  return {panel,form,button,message,progress,label,document,window,timers,calls,responses,response};
}
(async()=>{
  const h=harness();
  h.responses.push(h.response({state:'downloading',percent:41,message:'Photos locales',available:false}));
  let prevented=0;
  const installing=h.form.listeners.submit({preventDefault(){prevented++;}});
  assert.equal(h.button.disabled,true);
  await h.form.listeners.submit({preventDefault(){prevented++;}});
  await installing;
  assert.equal(prevented,2);
  assert.equal(h.calls.length,1,'Duplicate installation must not issue another request');
  assert.equal(h.calls[0].options.method,'POST');
  assert.equal(h.calls[0].options.body.csrf,'session-token');
  assert.equal(h.calls[0].options.credentials,'same-origin');
  assert.equal(h.progress.value,41);
  assert.equal(h.progress.hidden,false);
  assert.equal(h.message.textContent,'Photos locales');
  assert.equal(h.timers.size,1);
  h.responses.push(h.response({state:'ready',percent:100,available:true}));
  await [...h.timers.values()][0]();
  assert.equal(h.form.hidden,true);
  assert.equal(h.progress.hidden,true);
  assert.equal(h.button.disabled,false);
  assert.equal(h.message.textContent,'Prête');
  assert.equal(h.timers.size,0,'Polling stops when the model is ready');
  const failed=harness();
  failed.responses.push({ok:true,headers:{get:()=> 'text/html'}});
  await failed.form.listeners.submit({preventDefault(){}});
  assert.equal(failed.button.disabled,false);
  assert.equal(failed.message.textContent,'Connexion interrompue');
  assert.equal(failed.timers.size,1,'A failed POST reconnects to the background install');
  await [...failed.timers.values()][0]();assert.equal(failed.form.hidden,true,'Recovered status confirms an already running install');
  const hidden=harness();hidden.document.hidden=true;
  hidden.responses.push(hidden.response({state:'indexing',percent:95,available:false,message:'<script>unsafe</script>'}));
  await hidden.form.listeners.submit({preventDefault(){}});
  assert.equal(hidden.timers.size,0,'Background tabs do not poll');
  assert.equal(hidden.message.textContent,'<script>unsafe</script>','Messages are inserted as text');
  hidden.document.hidden=false;
  hidden.document.listeners.visibilitychange();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(hidden.form.hidden,true);
  const reconnect=harness();reconnect.responses.push(reconnect.response({state:'downloading',percent:20,available:false}));await reconnect.form.listeners.submit({preventDefault(){}});
  reconnect.responses.push(new Error('Wi-Fi dropped'));await [...reconnect.timers.values()][0]();
  assert.equal(reconnect.timers.size,1,'One dropped progress request must not stop observation');
  assert.equal(reconnect.button.disabled,false,'Retry remains available');
  reconnect.responses.push(reconnect.response({state:'indexing',percent:94,available:false}));await [...reconnect.timers.values()][0]();assert.equal(reconnect.progress.value,94);assert.equal(reconnect.button.disabled,true);
  reconnect.responses.push(reconnect.response({state:'ready',percent:100,available:true}));await [...reconnect.timers.values()][0]();assert.equal(reconnect.form.hidden,true);assert.equal(reconnect.timers.size,0);
  console.log('Vision locale : installation, CSRF, double clic, progression, erreur, arrêt et onglet masqué vérifiés.');
})().catch(error=>{console.error(error);process.exitCode=1;});
