const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const code = fs.readFileSync(path.join(__dirname,'../montek/static/js/theme-init.js'),'utf8');
function resolve({width=1440,saved=null,sidebar=null,blocked=false,meta=true}={}) {
  const html={dataset:{}}, color=meta?{}:null, writes=[];
  vm.runInNewContext(code,{
    document:{documentElement:html,querySelector:()=>color},
    window:{matchMedia:query=>({matches:width>=Number(/min-width: (\d+)/.exec(query)[1])})},
    localStorage:{getItem(key){if(blocked) throw new Error('Unavailable');return key==='montek-theme'?saved:sidebar;},setItem(...args){writes.push(args);}}
  });
  assert.equal(writes.length,0,'First paint never overrides a user preference');
  return {theme:html.dataset.theme,sidebar:html.dataset.sidebar,color:color?.content};
}
assert.deepEqual(resolve(),{theme:'light',sidebar:'expanded',color:'#f7f7f8'});
for (const width of [768,834,1024,1194,1366]) {
  assert.equal(resolve({width}).theme,'light','Tablets default to the flat light theme');
  assert.equal(resolve({width}).sidebar,'collapsed','Tablets initially use the compact icon rail');
}
assert.equal(resolve({width:390}).theme,'dark');
assert.equal(resolve({width:834,saved:'dark'}).theme,'dark');
assert.equal(resolve({width:390,saved:'light'}).theme,'light');
assert.equal(resolve({width:834,sidebar:'expanded'}).sidebar,'expanded');
assert.equal(resolve({sidebar:'collapsed'}).sidebar,'collapsed');
assert.equal(resolve({width:834,blocked:true}).theme,'light');
assert.equal(resolve({width:834,blocked:true}).sidebar,'collapsed');
assert.equal(resolve({saved:'invalid',sidebar:'invalid',meta:false}).theme,'light');
console.log('Theme: tablet/desktop first paint, icon rail, explicit preferences, unavailable storage and theme color verified.');
