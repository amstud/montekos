const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const root = process.env.MONTEK_SOURCE || path.resolve(__dirname,'..');
const source = fs.readFileSync(path.join(root,'montek/static/js/form-compat.js'),'utf8');
function harness(native) {
  class Form {
    constructor() {this.children=[];this.valid=true;this.calls=[];}
    appendChild(button){this.children.push(button);button.form=this;}
  }
  const nativeSubmit = function(button) {this.calls.push(button);};
  if(native)Form.prototype.requestSubmit=nativeSubmit;
  const document={createElement(){return{tagName:'BUTTON',type:'button',click(){this.clicked=true;if(this.form.valid)this.form.calls.push(this);},remove(){this.form.children.splice(this.form.children.indexOf(this),1);}};}};
  vm.runInNewContext(source,{window:{HTMLFormElement:Form},document,DOMException});
  return{form:new Form(),Form,nativeSubmit,document};
}
const native=harness(true);
assert.equal(native.Form.prototype.requestSubmit,native.nativeSubmit);
const h=harness(false);
h.form.requestSubmit();
assert.equal(h.form.calls.length,1);
assert.equal(h.form.calls[0].type,'submit');
assert.equal(h.form.calls[0].hidden,true);
assert.equal(h.form.children.length,0);
h.form.valid=false;
h.form.requestSubmit();
assert.equal(h.form.calls.length,1,'required-field validation remains active');
assert.equal(h.form.children.length,0);
h.form.valid=true;
const chosen=h.document.createElement('button');chosen.type='submit';chosen.name='action';chosen.value='save';h.form.appendChild(chosen);
h.form.requestSubmit(chosen);
assert.equal(h.form.calls[1],chosen,'the clicked submitter and its value are preserved');
assert.equal(chosen.value,'save');
const unrelated=h.document.createElement('button');unrelated.type='submit';unrelated.form={};
assert.throws(()=>h.form.requestSubmit(unrelated),e=>e.name==='NotFoundError');
assert.throws(()=>h.form.requestSubmit({tagName:'BUTTON',type:'button'}),e=>e.name==='TypeError');
console.log('Form compatibility: native API unchanged, validated button submission, selected submitter, invalid and foreign submitters checked.');
