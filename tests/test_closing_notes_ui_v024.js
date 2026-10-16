const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const root=process.env.MONTEK_SOURCE||path.resolve(__dirname,'..');
const source=fs.readFileSync(path.join(root,'montek/static/js/closing-notes.js'),'utf8');
function harness(){
 const handlers={},copied=[],shared=[];
 const field={value:'Edited closing notes\nSecond line',focus(){this.focused=true;},select(){this.selected=true;}},feedback={};
 const document={querySelector(selector){if(selector==='[data-closing-text]')return field;if(selector==='[data-closing-feedback]')return feedback;return{addEventListener(type,fn){handlers[selector]=fn;}};}};
 const navigator={clipboard:{async writeText(value){copied.push(value);}},async share(value){shared.push(value);}};
 vm.runInNewContext(source,{document,navigator,window:{}});
 return{handlers,copied,shared,field,feedback,navigator};
}
(async()=>{
 const h=harness();assert.equal(h.shared.length,0);assert.equal(h.copied.length,0);
 await h.handlers['[data-closing-copy]']();assert.equal(h.copied[0],h.field.value);
 h.field.value='Revised local draft';await h.handlers['[data-closing-share]']();assert.equal(h.shared[0].text,h.field.value);
 h.navigator.share=async()=>{const e=new Error('cancel');e.name='AbortError';throw e;};
 await h.handlers['[data-closing-share]']();assert.equal(h.copied.length,1,'cancel does not copy or send elsewhere');
 delete h.navigator.share;await h.handlers['[data-closing-share]']();assert.equal(h.copied[1],h.field.value);
 console.log('Closing notes: no automatic transmission, explicit copy/share uses edited draft, user cancellation and unsupported share are handled.');
})().catch(error=>{console.error(error);process.exitCode=1;});
