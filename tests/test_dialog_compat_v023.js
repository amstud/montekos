const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const script = fs.readFileSync(path.join(__dirname,'../montek/static/js/dialog-compat.js'),'utf8');
class TestEvent {
  constructor(type, options={}) {this.type=type;this.cancelable=Boolean(options.cancelable);this.defaultPrevented=false;Object.assign(this,options);}
  preventDefault(){if(this.cancelable)this.defaultPrevented=true;}
  stopPropagation(){this.stopped=true;}
}
class Element {
  constructor(tag='div') {
    this.tagName=tag.toUpperCase();this.childNodes=[];this.attrs={};this.handlers={};this.disabled=false;this.inert=false;this.focused=0;
    this.style={position:'',top:'',left:'',width:'',scrollBehavior:'',setProperty(key,value){this[key]=value;}};
    const classes=new Set();this.classList={add:name=>classes.add(name),remove:name=>classes.delete(name),contains:name=>classes.has(name)};
  }
  get children(){return this.childNodes.filter(child=>child.tagName!=='#COMMENT');}
  get parentElement(){return this.parentNode;}
  get hidden(){return this.hasAttribute('hidden');}
  set hidden(value){if(value)this.setAttribute('hidden','');else this.removeAttribute('hidden');}
  get isConnected(){let node=this;while(node.parentNode)node=node.parentNode;return node.tagName==='HTML';}
  getAttribute(key){return Object.hasOwn(this.attrs,key)?this.attrs[key]:null;}
  setAttribute(key,value){this.attrs[key]=String(value);}
  removeAttribute(key){delete this.attrs[key];}
  hasAttribute(key){return Object.hasOwn(this.attrs,key);}
  append(...children){children.forEach(child=>{child.remove();this.childNodes.push(child);child.parentNode=this;});}
  insertBefore(child,before){child.remove();const index=this.childNodes.indexOf(before);this.childNodes.splice(index<0?this.childNodes.length:index,0,child);child.parentNode=this;}
  remove(){if(this.parentNode){const at=this.parentNode.childNodes.indexOf(this);if(at>=0)this.parentNode.childNodes.splice(at,1);this.parentNode=null;}}
  contains(child){return child===this||this.childNodes.some(node=>node.contains(child));}
  matches(selector){
    if(selector.includes(','))return selector.split(',').some(part=>this.matches(part.trim()));
    const match=/^([a-z]+)?(?:\[([a-z-]+)(?:="([^"]*)")?\])?$/.exec(selector);
    return Boolean(match&&(!match[1]||match[1].toUpperCase()===this.tagName)&&(!match[2]||this.hasAttribute(match[2])&&(match[3]===undefined||this.getAttribute(match[2])===match[3])));
  }
  querySelectorAll(selector){return this.children.flatMap(child=>[...(child.matches(selector)?[child]:[]),...child.querySelectorAll(selector)]);}
  querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
  closest(selector){return this.matches(selector)?this:this.parentNode?.closest(selector)||null;}
  getClientRects(){let node=this;while(node){if(node.hidden||node.tagName==='DIALOG'&&!node.hasAttribute('open'))return[];node=node.parentNode;}return[{}];}
  addEventListener(type,callback){(this.handlers[type]||=[]).push(callback);}
  dispatchEvent(event){event.target ||=this;for(const callback of this.handlers[event.type]||[])callback(event);return!event.defaultPrevented;}
  focus(){this.focused++;this.doc.activeElement=this;this.doc.dispatchEvent(new TestEvent('focusin',{target:this}));}
}
function harness({native=false}={}){
  const doc=new Element('document'),html=new Element('html'),body=new Element('body'),owner=new Element('main');
  html.style.scrollBehavior='smooth';html.append(body);body.append(owner);doc.documentElement=html;doc.body=body;
  const attach=(tag,parent,attributes={})=>{const node=new Element(tag);node.doc=doc;Object.entries(attributes).forEach(([key,value])=>node.setAttribute(key,value));parent?.append(node);return node;};
  [html,body,owner].forEach(node=>{node.doc=doc;});
  doc.querySelectorAll=selector=>html.querySelectorAll(selector);
  doc.createElement=tag=>attach(tag);
  doc.createComment=()=>attach('#comment');
  const trigger=attach('button',owner),outside=attach('input',owner),search=attach('dialog',owner),calendar=attach('dialog',owner);
  const close=attach('button',search,{autofocus:''}),input=attach('input',search),last=attach('button',search);
  attach('button',calendar);
  const nativeCalls=[];
  if(native){search.open=false;search.showModal=()=>{nativeCalls.push('open');search.open=true;};search.close=()=>{nativeCalls.push('close');search.open=false;};}
  const originalNative={showModal:search.showModal,close:search.close};
  const win=new Element('window'),viewport=new Element('viewport'),scrolls=[],timers=new Map();let next=0;
  Object.assign(viewport,{width:1194,height:734,offsetLeft:0,offsetTop:0});
  Object.assign(win,{scrollX:6,scrollY:310,innerWidth:1194,innerHeight:834,visualViewport:viewport,
    scrollTo:(x,y)=>scrolls.push({x,y,behavior:html.style.scrollBehavior}),setTimeout:callback=>{const id=++next;timers.set(id,callback);return id;},clearTimeout:id=>timers.delete(id)});
  doc.activeElement=outside;
  vm.runInNewContext(script,{document:doc,window:win,Event:TestEvent,WeakMap,Map,Object,Array,Number,Math});
  const fireClick=(node,handler)=>{
    const event=new TestEvent('click',{target:node,cancelable:true});doc.dispatchEvent(event);node.dispatchEvent(event);handler?.();
    [...timers.values()].forEach(fn=>fn());timers.clear();return event;
  };
  const key=(value,shiftKey=false)=>{const event=new TestEvent('keydown',{key:value,shiftKey,cancelable:true});doc.dispatchEvent(event);return event;};
  return{doc,html,body,owner,trigger,outside,search,calendar,close,input,last,win,viewport,scrolls,attach,fireClick,key,nativeCalls,originalNative};
}
const h=harness();
assert.equal(h.search.parentNode,h.owner,'Registration does not portal a dialog away from its consumer');
assert.equal(h.search.open,false);assert.equal(typeof h.search.showModal,'function');
assert.equal(Element.prototype.showModal,undefined,'No element prototype is patched');
assert.equal(h.search.getAttribute('data-dialog-fallback'),'true');
assert.equal(h.win.MONTEK_DIALOGS.register(h.search),h.search,'Registration is idempotent');
h.search.setAttribute('role','region');h.search.setAttribute('aria-modal','false');
let closed=0;h.search.addEventListener('close',()=>closed++);
h.fireClick(h.trigger,()=>{h.search.showModal();h.input.focus();});
assert.equal(h.search.parentNode,h.body);assert.equal(h.search.open,true);
assert.equal(h.search.getAttribute('role'),'dialog');assert.equal(h.search.getAttribute('aria-modal'),'true');
assert.equal(h.owner.inert,true);assert.equal(h.owner.getAttribute('aria-hidden'),'true');
assert.equal(h.body.style.position,'fixed');assert.equal(h.body.style.top,'-310px');
assert.equal(h.body.classList.contains('dialog-fallback-open'),true);
h.last.focus();assert.equal(h.key('Tab').defaultPrevented,true);assert.equal(h.doc.activeElement,h.close);
assert.equal(h.key('Tab',true).defaultPrevented,true);assert.equal(h.doc.activeElement,h.last);
h.outside.focus();assert.equal(h.doc.activeElement,h.close,'Focus is contained even when the browser ignores inert');
Object.assign(h.viewport,{height:420,width:834,offsetTop:90,offsetLeft:12});h.viewport.dispatchEvent(new TestEvent('resize'));
assert.equal(h.search.style['--dialog-viewport-height'],'420px');assert.equal(h.search.style['--dialog-viewport-center-top'],'300px');
assert.equal(h.search.style['--dialog-viewport-center-left'],'429px');
const backdrop=h.body.children.find(node=>node.className==='dialog-compat-backdrop');
assert.equal(backdrop.style['--dialog-viewport-top'],'90px');
assert.equal(h.key('Escape').defaultPrevented,true);assert.equal(h.search.open,false);assert.equal(closed,1);
assert.equal(h.search.parentNode,h.owner);assert.equal(h.search.getAttribute('role'),'region');assert.equal(h.search.getAttribute('aria-modal'),'false');
assert.equal(h.owner.inert,false);assert.equal(h.owner.getAttribute('aria-hidden'),null);
assert.equal(h.body.style.position,'');assert.deepEqual(h.scrolls[0],{x:6,y:310,behavior:'auto'});
assert.equal(h.html.style.scrollBehavior,'smooth');assert.equal(h.doc.activeElement,h.trigger,'Safari touch returns to the actual trigger, not the previously active input');
assert.equal(h.body.children.some(node=>node.className==='dialog-compat-backdrop'),false);
let veto=true,cancels=0;h.calendar.addEventListener('cancel',event=>{cancels++;if(veto)event.preventDefault();});
h.calendar.showModal();
let shade=h.body.children.find(node=>node.className==='dialog-compat-backdrop');h.fireClick(shade);
assert.equal(cancels,1);assert.equal(h.calendar.open,true,'Consumers may cancel dismissals while handling their own exit animation');
veto=false;h.fireClick(shade);assert.equal(h.calendar.open,false);assert.equal(cancels,2);
h.calendar.showModal();h.calendar.close('accepted');assert.equal(h.calendar.returnValue,'accepted');
const managed=harness();Object.assign(managed.body.style,{position:'fixed',top:'-360px',left:'-11px',width:'100%'});
managed.search.showModal();managed.search.close();
assert.equal(managed.body.style.position,'fixed');assert.equal(managed.body.style.top,'-360px');assert.equal(managed.scrolls.length,0,'The fallback does not release an externally owned basket/workshop scroll lock');
const nested=harness();nested.fireClick(nested.trigger,()=>nested.search.showModal());
const nestedTrigger=nested.attach('button',nested.search),qr=nested.attach('dialog',nested.owner);nested.attach('button',qr);
nested.win.MONTEK_DIALOGS.register(qr);assert.equal(qr.parentNode,nested.owner,'Dynamic QR registration waits until opening before moving the node');
nested.fireClick(nestedTrigger,()=>qr.showModal());
assert.equal(nested.search.inert,true);assert.equal(qr.inert,false);
nested.key('Escape');assert.equal(qr.open,false);assert.equal(nested.search.open,true);assert.equal(nested.search.inert,false);
assert.equal(nested.body.style.position,'fixed');assert.equal(nested.scrolls.length,0);assert.equal(nested.doc.activeElement,nestedTrigger);
nested.search.close();assert.equal(nested.body.style.position,'');assert.equal(nested.scrolls.length,1);
const native=harness({native:true});
assert.equal(native.search.showModal,native.originalNative.showModal);assert.equal(native.search.close,native.originalNative.close);
assert.equal(native.search.getAttribute('data-dialog-fallback'),null);native.search.showModal();native.search.close();
assert.deepEqual(native.nativeCalls,['open','close']);assert.equal(native.search.parentNode,native.owner);assert.equal(native.scrolls.length,0);
const leaving=harness();leaving.search.showModal();leaving.calendar.showModal();
leaving.win.dispatchEvent(new TestEvent('pagehide'));
assert.equal(leaving.search.open,false);assert.equal(leaving.calendar.open,false);assert.equal(leaving.body.style.position,'');
assert.equal(leaving.body.classList.contains('dialog-fallback-open'),false);assert.equal(leaving.owner.inert,false);
assert.equal(leaving.scrolls.length,1);assert.equal(leaving.body.children.some(node=>node.className==='dialog-compat-backdrop'),false);
const empty=harness(),blank=empty.attach('dialog',empty.owner);empty.win.MONTEK_DIALOGS.register(blank);blank.showModal();
assert.equal(empty.doc.activeElement,blank);assert.equal(empty.key('Tab').defaultPrevented,true);empty.key('Escape');assert.equal(blank.open,false);
const css=fs.readFileSync(path.join(__dirname,'../montek/static/css/dialog-compat.css'),'utf8');
assert.match(css,/dialog:not\(\[open\]\)\{display:none!important\}/,'Closed unknown dialog elements must remain hidden regardless of other page CSS');
assert.match(css,/--dialog-viewport-height,100vh/,'The legacy fallback does not depend on dvh support');
assert.match(css,/body\.dialog-fallback-open\s*>\s*\[aria-hidden="true"\]:not\(\.dialog-compat-backdrop\)\{pointer-events:none\}/,'Older Safari blocks clicks on background and covered nested dialogs even without native inert');
console.log('Dialog fallback: no-native/native preservation, portal restoration, keyboard/backdrop cancel, focus/inert fallback, viewport offsets, nested modal locks, externally owned scroll state and page exit verified.');
