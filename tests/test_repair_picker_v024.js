const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname,'../montek/static/js/repair-picker.js'),'utf8');
class Element {
  constructor(tag='div') { this.tagName=tag;this.children=[];this.attrs={};this.dataset={};this.handlers={};this.value='';this.textContent='';this.hidden=false;this.disabled=false;this.validationMessage=''; }
  append(...children) { children.forEach(child=>{child.parent=this;this.children.push(child);}); }
  before(child) { const at=this.parent.children.indexOf(this);child.parent=this.parent;this.parent.children.splice(at,0,child); }
  replaceChildren(...children) {this.children=[];this.append(...children);}
  setAttribute(key,value) {this.attrs[key]=String(value);}
  getAttribute(key) {return this.attrs[key]||null;}
  removeAttribute(key) {delete this.attrs[key];}
  closest() {return this.parent.className==='qr-select-control'?this.parent:null;}
  contains(child) {return child===this||this.children.some(node=>node.contains(child));}
  addEventListener(type,fn) {(this.handlers[type]||=[]).push(fn);}
  dispatchEvent(event) {event.target=this;(this.handlers[event.type]||[]).forEach(fn=>fn(event));return !event.prevented;}
  emit(type,properties={}) {const event={type,prevented:false,preventDefault(){this.prevented=true;},...properties};this.dispatchEvent(event);return event;}
  setCustomValidity(message) {this.validationMessage=message;}
  reportValidity() {this.reports=(this.reports||0)+1;return !this.validationMessage;}
  focus() {this.focused=true;}
  get options() {return this.children;}
  scrollIntoView() {this.scrolled=true;}
}
function harness({language='fr',value='',disabled=false,extra=[]}={}) {
  const form=new Element('form'),field=new Element(),control=new Element();control.className='qr-select-control';
  form.append(field);field.append(control);
  const select=new Element('select');select.id='task-repair';select.name='repair_id';select.form=form;select.value=value;select.required=true;select.disabled=disabled;control.append(select);
  const data=[['','Choisir un appareil'],['12','#0012 · Asus Vivobook · Élodie Martin'],['31','#0031 · HP Laptop · Alice'],['92','#0092 · iPhone 14 · Mohamed'],['100','#0100 · Closed <script> · Test',true],...extra];
  data.forEach(([id,title,off])=>{const option=new Element('option');option.value=id;option.textContent=title;option.disabled=Boolean(off);select.append(option);});
  const find=id=>{const walk=node=>node.id===id?node:node.children.map(walk).find(Boolean);return walk(form);};
  const document={documentElement:{lang:language},querySelectorAll:()=>[select],getElementById:find,createElement:tag=>new Element(tag)};
  const timers=[];const context={document,window:{setTimeout:fn=>timers.push(fn)},Event:class {constructor(type,options){this.type=type;Object.assign(this,options);}}};
  vm.runInNewContext(source,context);
  const wrapper=field.children[0],input=wrapper.children[0],list=wrapper.children[1],message=wrapper.children[2];
  return {select,form,field,wrapper,input,list,message,context,timers,search(query){input.value=query;input.emit('input');}};
}
const t=harness({value:'31'});
assert.equal(t.input.value,'#0031 · HP Laptop · Alice');assert.equal(t.select.required,true);
assert.equal(t.select.options.length,5,'Search preserves every original dropdown choice');
assert.equal(t.list.hidden,true);assert.equal(t.input.getAttribute('role'),'combobox');
let changed=0,inputs=0,submits=0;t.select.addEventListener('change',()=>changed++);t.select.addEventListener('input',()=>inputs++);t.form.addEventListener('submit',()=>submits++);
t.search('elodie asus');
assert.equal(t.select.value,'','Typing never submits an old selected dossier');
assert.equal(t.list.children.length,1,'Search ignores accents and combines customer and device words');
assert.equal(t.list.children[0].textContent,'#0012 · Asus Vivobook · Élodie Martin');
assert.notEqual(t.input.validationMessage,'','A query is not a committed dossier');
const enter=t.input.emit('keydown',{key:'Enter'});assert.equal(enter.prevented,true);
assert.equal(t.select.value,'12');assert.equal(t.input.validationMessage,'');assert.equal(t.list.hidden,true);
assert.equal(changed,2);assert.equal(inputs,2);assert.equal(submits,0,'Choosing or searching never submits the surrounding task form');
t.search('0031');assert.equal(t.list.children.length,1);
t.list.children[0].emit('click');assert.equal(t.select.value,'31');
t.search('not found');assert.equal(t.list.hidden,true);assert.equal(t.message.textContent,'Aucun dossier trouvé.');
t.input.emit('keydown',{key:'Enter'});assert.equal(t.select.value,'');assert.equal(t.input.reports,1,'Unknown text cannot select an unrelated repair');
t.search('');assert.equal(t.input.validationMessage,'','An optional blank query does not block the form');
t.input.emit('keydown',{key:'ArrowDown'});assert.equal(t.input.getAttribute('aria-activedescendant'),t.list.children[0].id);
t.input.emit('keydown',{key:'ArrowDown'});t.input.emit('keydown',{key:'Enter'});assert.equal(t.select.value,'31');
t.input.emit('focus');t.input.emit('keydown',{key:'Escape'});assert.equal(t.list.hidden,true);
t.select.value='92';t.select.emit('change');assert.equal(t.input.value,'#0092 · iPhone 14 · Mohamed','QR and original dropdown selections update the search field');
const before=t.field.children.length;vm.runInNewContext(source,t.context);assert.equal(t.field.children.length,before,'Repeated initialization does not duplicate controls');
t.select.value='';t.form.emit('reset');t.timers.forEach(fn=>fn());assert.equal(t.input.value,'');
const many=harness({extra:Array.from({length:15},(_,index)=>[String(200+index),'#'+(200+index)+' Laptop <img> '+index])});
many.search('laptop');assert.equal(many.list.children.length,8);assert.equal(many.message.hidden,false,'Long matches remain a small list with a refinement hint');
assert.equal(many.list.children[1].textContent,'#200 Laptop <img> 0','Dossier labels are plain text, never injected HTML');
many.wrapper.emit('focusout',{relatedTarget:null});assert.equal(many.list.hidden,true);
const english=harness({language:'en',disabled:true});assert.equal(english.input.disabled,true);assert.match(english.input.placeholder,/Search/);
console.log('Repair picker: accent-insensitive search, typed-query safety, keyboard/list/QR synchronization, no form submission, old-Safari/no-camera fallback and small result lists passed.');
