const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../montek/static/js/repair-filters.js'),'utf8');
class Element{
  constructor(){this.events={};this.attrs={};this.open=false;this.children=[];this.value='';}
  addEventListener(type,fn){(this.events[type]||=[]).push(fn);}
  emit(type,extra={}){const e={type,preventDefault(){this.prevented=true;},stopPropagation(){this.stopped=true;},...extra};(this.events[type]||[]).forEach(fn=>fn(e));return e;}
  setAttribute(name,value){this.attrs[name]=value;}
  hasAttribute(name){return Object.hasOwn(this.attrs,name);}
  contains(node){return node===this||this.children.includes(node);}
  focus(options){this.focused=true;this.focusOptions=options;}
  select(){this.selected=true;}
  querySelector(query){return query==='summary'?this.summary:query==='.repair-filter-panel'?this.panel:this.field;}
  querySelectorAll(){return this.buttons||[];}
}
function menu(estimate=false){
  const el=new Element();el.summary=new Element();el.field=new Element();el.closeButton=new Element();
  el.children=[el.summary,el.field,el.closeButton];el.buttons=[el.closeButton];
  if(estimate){el.attrs['data-estimate-editor']='';el.field.value='123.45';}
  return el;
}
const filters=menu(),estimate=menu(true),assignment=menu();
filters.attrs['data-repair-filters']='';filters.panel={style:{},getBoundingClientRect:()=>({top:260})};
const document=new Element();document.querySelectorAll=()=>[filters,estimate,assignment];
let navigationBounds=null;
document.querySelector=selector=>selector==='.bottom-nav'&&navigationBounds?{getBoundingClientRect:()=>navigationBounds}:null;
const window=new Element();window.innerHeight=752;window.visualViewport=new Element();window.visualViewport.height=752;vm.runInNewContext(source,{document,window});
const expand=menu=>{menu.open=true;menu.emit('toggle');};
assert.equal(filters.summary.attrs['aria-expanded'],'false');
expand(filters);assert.equal(filters.summary.attrs['aria-expanded'],'true');assert.equal(filters.field.focused,true);
assert.equal(filters.panel.style.maxHeight,'476px','All filter actions fit below browser chrome');
window.visualViewport.height=520;window.visualViewport.emit('resize');assert.equal(filters.panel.style.maxHeight,'244px','Safari keyboard changes keep the filter panel scrollable');
window.visualViewport.height=844;navigationBounds={top:777,bottom:844,height:67};window.visualViewport.emit('resize');
assert.equal(filters.panel.style.maxHeight,'501px','Mobile Apply and Reset stop above fixed navigation and its safe area');
navigationBounds={top:0,bottom:0,height:0};window.visualViewport.emit('resize');
assert.equal(filters.panel.style.maxHeight,'568px','Hidden desktop navigation reserves no space after rotation');
assert.equal(filters.field.focusOptions.preventScroll,true,'Opening must not jump Safari viewport');
expand(estimate);assert.equal(filters.open,false,'Only one local editor opens at a time');assert.equal(estimate.field.selected,true);
assert.equal(estimate.summary.attrs['aria-expanded'],'true');
document.activeElement=estimate.field;const esc=document.emit('keydown',{key:'Escape'});
assert.equal(estimate.open,false);assert.equal(estimate.summary.focused,true);assert.equal(esc.prevented,true);assert.equal(esc.stopped,true);
expand(filters);filters.closeButton.emit('click');assert.equal(filters.open,false);assert.equal(filters.summary.focused,true);
expand(assignment);document.emit('click',{target:assignment.field});assert.equal(assignment.open,true,'Input clicks do not close or submit the editor');
const unrelated=new Element();document.emit('click',{target:unrelated});assert.equal(assignment.open,false);assert.equal(unrelated.focused,undefined,'Outside clicks keep their intended target');
expand(estimate);estimate.closeButton.emit('click');assert.equal(estimate.open,false);
expand(filters);window.emit('pagehide');assert.equal(filters.open,false,'History navigation cannot retain an open overlay');
const idleEscape=document.emit('keydown',{key:'Escape'});assert.equal(idleEscape.prevented,undefined,'Do not intercept unrelated dialogs or signature controls');
console.log('Repair filters and contextual estimates: native disclosure fallback, focus, one editor, Escape/cancel/outside close and no submit side effects passed.');
