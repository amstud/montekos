// Camera originals stay encoded; server creates both upload and canvas-free preview.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../montek/static/js/photos.js'),'utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function node(){return {attrs:{},listeners:{},children:[],dataset:{},hidden:false,textContent:'',classes:new Set(),validationMessage:'',
  dispatchEvent(event){(this.dispatched ||= []).push(event);return true;},classList:{add(){},remove(){}},addEventListener(type,fn){this.listeners[type]=fn;},setAttribute(k,v){this.attrs[k]=v;},removeAttribute(k){delete this.attrs[k];},getAttribute(k){return this.attrs[k]||null;},
  setCustomValidity(value){this.validationMessage=value;},focus(){this.focused=true;},click(){if(!this.disabled)this.listeners.click?.();},appendChild(child){child.parent=this;this.children.push(child);},
  querySelectorAll(){return this.children.filter(child=>'data-photo-extra' in child.attrs);},remove(){this.parent.children=this.parent.children.filter(child=>child!==this);}};}
function setup({multiple=false,required=false,legacy=false,serverFail=false,serverDeferred=false,decodeDeferred=false,postHTML=false,widgets=1,serverWidth=1280,serverHeight=960,previewFail=false}={}){
  const form=node(),fields=[];
  form.fields={csrf_token:'csrf-secret',acceptance_signature:'signed-strokes',model:'Phone'};form.action='http://localhost/intake';form.submitted=0;
  form.querySelector=selector=>selector==='input[name="csrf_token"]'?{value:form.fields.csrf_token}:null;
  for(let index=0;index<widgets;index++){
    const input=node(),image=node(),preview=node(),feedback=node(),clear=node(),capture=node(),choose=node(),actions=node(),picker=node();
    let rawFiles=[];
    Object.defineProperty(input,'files',{get:()=>rawFiles,set:()=>{throw new Error('Mobile FileList is read-only');}});
    Object.defineProperty(input,'value',{get:()=>'',set:()=>{rawFiles=[];}});
    input.name=index?'second-photo':multiple?'photos':'photo';input.multiple=multiple;input.required=required;input.form=form;input.disabled=false;
    image.attrs.src='/photos/original.jpg';image.src='/photos/original.jpg';image.alt='Device';clear.hidden=true;feedback.textContent='Original feedback';
    picker.dataset={normalizeUrl:'/photos/normalize',sizeError:'Too big',typeError:'Wrong type',requiredError:'Choose a photo',countError:'Maximum four',decodeError:'Cannot display',loadingLabel:'Preparing',addedLabel:'Attached'};
    picker.classList={add:value=>picker.classes.add(value),remove:value=>picker.classes.delete(value)};
    picker.querySelector=selector=>({'[data-photo-file]':input,'[data-photo-image]':image,'[data-photo-preview]':preview,'[data-photo-feedback]':feedback,'[data-photo-clear]':clear,'[data-photo-capture]':capture,'[data-photo-choose]':choose,'[data-photo-actions]':actions}[selector]);
    picker.querySelectorAll=selector=>selector==='[data-photo-capture], [data-photo-choose]'?[capture,choose]:[];
    const select=files=>{rawFiles=files;input.listeners.change();};
    fields.push({input,image,preview,feedback,clear,capture,choose,actions,picker,select});
  }
  const urls=new Map(),revoked=[],images=[],canvases=[],timers=[],requests=[],events={},documentEvents={};
  const window={FormDataEvent:legacy?undefined:class {},addEventListener:(type,callback)=>events[type]=callback,returned:0,dispatchEvent(event){if(event.type==='montek:photo-return')this.returned++;events[event.type]?.(event);}};
  const location={href:'http://localhost/intake',origin:'http://localhost',assign(url){this.assigned=url;}};
  let sequence=0,fileListWrites=0,activeConversions=0,maxActiveConversions=0;
  class MockFormData{
    constructor(form){this.entries=[];if(form){Object.entries(form.fields).forEach(([key,value])=>this.append(key,value));fields.forEach(field=>field.input.files.forEach(file=>this.append(field.input.name,file,file.name)));if(!legacy)form.listeners.formdata?.({formData:this});}}
    append(key,value,filename){this.entries.push({key,value,filename});}delete(key){this.entries=this.entries.filter(entry=>entry.key!==key);}
    get(key){return this.entries.find(entry=>entry.key===key)?.value;}getAll(key){return this.entries.filter(entry=>entry.key===key);}
  }
  class MockImage{
    set src(url){this.url=url;if(!url)return;const data=urls.get(url);assert.equal(data.normalized,true,'Never decode the original source on the phone');this.naturalWidth=data.width;this.naturalHeight=data.height;images.push(this);if(!decodeDeferred)queueMicrotask(()=>this.onload?.());}
  }
  const document={hidden:false,querySelectorAll:()=>fields.map(field=>field.picker),addEventListener:(type,callback)=>documentEvents[type]=callback,
    createElement:tag=>{
      if(tag==='canvas')throw new Error('Safari canvas memory budget is exhausted');
      assert.equal(tag,'img');return node();
    },
    open(){this.opened=true;},write(html){this.written=html;},close(){this.closed=true;}};
  const fetch=(url,options)=>{
    const request={url,options,photo:options.body.get('photo')};requests.push(request);
    const endpoint=new URL(url,'http://localhost');const thumbnail=endpoint.searchParams.get('preview')==='1';
    if(endpoint.pathname!=='/photos/normalize')return Promise.resolve({ok:true,url:postHTML?'http://localhost/intake':'http://localhost/intake/receipt',redirected:!postHTML,text:async()=>'<html>Server form error</html>'});
    activeConversions++;maxActiveConversions=Math.max(maxActiveConversions,activeConversions);
    return new Promise((resolve,reject)=>{
      let settled=false;
      const done=callback=>{if(settled)return;settled=true;activeConversions--;callback();};
      request.resolve=()=>done(()=>resolve({ok:!serverFail&&!(thumbnail&&previewFail),headers:{get:()=>serverFail||thumbnail&&previewFail?'application/json':'image/jpeg'},json:async()=>({error:'Server cannot decode'}),blob:async()=>({size:90000,type:'image/jpeg',normalized:true,width:thumbnail?Math.min(serverWidth,640):serverWidth,height:thumbnail?Math.round(serverHeight*Math.min(1,640/serverWidth)):serverHeight,preview:thumbnail})}));
      options.signal?.addEventListener('abort',()=>done(()=>{const error=new Error('Aborted');error.name='AbortError';reject(error);}));
      if(!serverDeferred)request.resolve();
    });
  };
  vm.runInNewContext(source,{document,window,Image:MockImage,FormData:MockFormData,AbortController,Event,CustomEvent:class{constructor(type,options){this.type=type;Object.assign(this,options);}},fetch,location,history:{replaceState(...args){document.history=args;}},
    DataTransfer:class{constructor(){fileListWrites++;throw new Error('DataTransfer unavailable');}},
    URL:class extends URL{static createObjectURL(blob){assert.equal(blob.normalized,true,'No original-file object URL may be created');const url=`blob:${++sequence}`;urls.set(url,blob);return url;}static revokeObjectURL(url){revoked.push(url);}},
    setTimeout:(fn,delay)=>{const timer={fn,delay};timers.push(timer);return timer;},clearTimeout:timer=>{if(timer)timer.canceled=true;}});
  const clickSubmit=(submitter={name:'save',value:'yes'})=>{
    const event={target:form,submitter,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},stopImmediatePropagation(){this.stopped=true;}};
    form.listeners.submit(event);if(!event.stopped)documentEvents.submit(event);
    if(!event.defaultPrevented){form.body=new MockFormData(form);form.submitted++;}return event;
  };
  form.requestSubmit=submitter=>clickSubmit(submitter);
  const runTimers=delay=>timers.filter(timer=>!timer.canceled&&!timer.ran&&timer.delay===delay).forEach(timer=>{timer.ran=true;timer.fn();});
  return{...fields[0],fields,form,window,events,documentEvents,images,canvases,requests,urls,revoked,document,location,clickSubmit,runTimers,get fileListWrites(){return fileListWrites;},get maxActiveConversions(){return maxActiveConversions;}};
}
const jpeg=(name='camera.jpg',width=8000,height=6000)=>({name,type:'image/jpeg',size:8*1024*1024,width,height});
(async()=>{
  const s=setup({required:true});s.capture.click();s.select([jpeg()]);await flush();
  assert.equal(s.requests.length,2);assert.equal(s.requests[0].photo.width,8000);
  assert.equal(s.requests[1].photo.width,1280,'Preview request sends only the small normalized JPEG');
  assert.equal(new URL(s.requests[1].url).searchParams.get('preview'),'1');
  assert.equal(s.canvases.length,0,'Preview succeeds even when no Safari canvas allocation is possible');
  assert.equal(s.images.length,1);assert.equal(s.images[0].naturalWidth,640);
  assert.equal(s.images[0].url,'','Temporary decoder pixels are released');
  assert.equal(s.urls.get(s.image.src).preview,true);assert.equal(s.preview.hidden,false);
  assert.equal(s.input.files.length,0,'Original camera input is cleared');
  assert.equal(s.input.validationMessage,'');assert.equal(s.capture.disabled,false);
  s.clickSubmit();assert.equal(s.form.body.getAll('photo').length,1);
  assert.equal(s.form.body.getAll('photo')[0].value.width,1280,'Upload retains detail, rather than using its thumbnail');
  assert.equal(s.form.body.get('acceptance_signature'),'signed-strokes');
  assert.equal(s.form.body.get('csrf_token'),'csrf-secret');assert.equal(s.fileListWrites,0);
  for(const request of s.requests){assert.equal(request.options.credentials,'same-origin');assert.equal(request.options.body.get('photo'),undefined,'Native and converted files are released after requests');}
  const shown=s.image.src;s.events.pagehide?.({persisted:true});s.events.pageshow({persisted:true});s.runTimers(250);s.runTimers(150);assert.equal(s.image.src,shown);assert.equal(s.window.MONTEK_PHOTO_PICKING,false);
  s.clear.click();assert.ok(s.revoked.includes(shown));assert.equal(s.image.src,'/photos/original.jpg');assert.equal(s.input.validationMessage,'Choose a photo');
  const heic=setup();heic.select([{name:'IMG.HEIC',type:'image/heic',size:500000}]);await flush();assert.equal(heic.feedback.textContent,'Attached · IMG.jpg');heic.clickSubmit();assert.equal(heic.form.body.getAll('photo')[0].value.type,'image/jpeg');
  const bad=setup({serverFail:true});bad.select([jpeg()]);await flush();assert.equal(bad.feedback.textContent,'Server cannot decode');assert.equal(bad.images.length,0);
  const previewError=setup({previewFail:true});previewError.select([jpeg()]);await flush();assert.equal(previewError.feedback.textContent,'Server cannot decode');assert.equal(previewError.images.length,0);assert.equal(previewError.capture.disabled,false);
  const rejected=setup();rejected.select([{name:'huge.jpg',type:'image/jpeg',size:25*1024*1024}]);await flush();assert.equal(rejected.requests.length,0);assert.equal(rejected.feedback.textContent,'Too big');
  const stale=setup({serverDeferred:true});stale.select([jpeg('old.jpg')]);await flush();stale.select([jpeg('new.jpg')]);await flush();assert.equal(stale.requests[0].options.signal.aborted,true);stale.requests[1].resolve();await flush();stale.requests[2].resolve();await flush();assert.equal(stale.feedback.textContent,'Attached · new.jpg');assert.equal(stale.maxActiveConversions,1);
  const cleared=setup({decodeDeferred:true});cleared.select([jpeg()]);await flush();assert.equal(cleared.images.length,1);cleared.clear.click();await flush();assert.equal(cleared.images[0].url,'');assert.equal(cleared.revoked.length,1);assert.equal(cleared.capture.disabled,false);
  const multiple=setup({multiple:true});multiple.select([jpeg('one.jpg'),jpeg('two.jpg')]);await flush();multiple.capture.click();multiple.select([jpeg('three.jpg')]);await flush();multiple.clickSubmit();assert.equal(multiple.form.body.getAll('photos').length,3);assert.equal(multiple.preview.children.length,2);assert.equal(multiple.maxActiveConversions,1);multiple.capture.click();multiple.select([jpeg('four.jpg'),jpeg('five.jpg')]);await flush();assert.equal(multiple.feedback.textContent,'Maximum four');multiple.clickSubmit();assert.equal(multiple.form.body.getAll('photos').length,3);
  const queued=setup({widgets:2});queued.select([jpeg('one.jpg')]);queued.fields[1].select([jpeg('two.jpg')]);await flush();queued.clickSubmit();assert.equal(queued.form.body.getAll('photo').length,1);assert.equal(queued.form.body.getAll('second-photo').length,1);assert.equal(queued.maxActiveConversions,1);
  const legacy=setup({legacy:true});legacy.select([jpeg()]);await flush();legacy.clickSubmit({name:'action',value:'save'});await flush();assert.equal(legacy.location.assigned,'http://localhost/intake/receipt');assert.equal(legacy.requests[2].options.body.get('csrf_token'),'csrf-secret');assert.equal(legacy.requests[2].options.body.get('action'),'save');assert.equal(legacy.requests[2].options.body.getAll('photo').length,1);
  const waiting=setup({serverDeferred:true});waiting.select([jpeg()]);await flush();assert.equal(waiting.clickSubmit().defaultPrevented,true);assert.equal(waiting.clickSubmit().defaultPrevented,true);waiting.requests[0].resolve();await flush();waiting.requests[1].resolve();await flush();assert.equal(waiting.form.submitted,1,'Double submission waits for both bounded conversions');
  console.log('Photos v0.24: canvas-free 640px previews, 1280px uploads, no native decoding, serialized conversion, HEIC, cancellation, multiple photos, legacy CSRF and pending submit passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
