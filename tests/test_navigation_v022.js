const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../montek/static/js/navigation.js'), 'utf8');

function harness(reduced = false) {
  const frames = new Map(), timers = new Map(), classes = new Set(), bodyClasses = new Set();
  let nextTimer = 1;
  function element() {
    return {handlers: {}, attributes: {}, focused: 0, isConnected: true,
      addEventListener(name, fn) { this.handlers[name] = fn; },
      setAttribute(name, value) { this.attributes[name] = value; },
      focus() { this.focused++; }, getClientRects() { return [{}]; },
      click() { this.handlers.click(event(this)); }};
  }
  const trigger = element(), sidebar = element(), closeButton = element(), drawer = element();
  drawer.open = false;
  drawer.classList = {add(name) { classes.add(name); }, remove(...names) { names.forEach(name => classes.delete(name)); }, contains(name) { return classes.has(name); }};
  drawer.showModal = () => { drawer.open = true; drawer.shown = (drawer.shown || 0) + 1; };
  drawer.close = () => { drawer.open = false; drawer.handlers.close(); };
  drawer.querySelector = () => closeButton;
  drawer.getBoundingClientRect = () => ({left: 0, right: 380, top: 0, bottom: 800});
  const signingClasses = new Set();
  const rail = element(), toggle = element(), root = {dataset:{sidebar:'collapsed'},style:{scrollBehavior:'smooth'},classList:{contains:name=>signingClasses.has(name)}};
  toggle.dataset = {labelCollapse:'Reduce menu',labelExpand:'Expand menu'};
  rail.querySelector = () => toggle;
  drawer.style = {setProperty(key,value) {this[key] = value;}};
  const media = {matches:true,addEventListener(name,fn) {this[name] = fn;}};
  const windowEvents = {}, writes = [], scrolls = [];
  const document = {documentElement:root,querySelector:()=>rail,getElementById() { return drawer; }, querySelectorAll() { return [trigger, sidebar]; },
    body: {style:{position:'',top:'',left:'',width:''},classList: {add(name) { bodyClasses.add(name); }, remove(name) { bodyClasses.delete(name); }}}};
  const window = {requestAnimationFrame(fn) { const id=nextTimer++; frames.set(id,fn); return id; }, cancelAnimationFrame(id) { frames.delete(id); },matchMedia: query => query === '(min-width: 761px)' ? media : ({matches: reduced}), setTimeout(fn) { const id = nextTimer++; timers.set(id, fn); return id; }, clearTimeout(id) { timers.delete(id); }};
  window.addEventListener = (name,fn) => {windowEvents[name] = fn;};
  window.innerHeight = 834;
  window.innerWidth = 1194;window.scrollY=310;window.scrollX=4;
  window.scrollTo=(left,top)=>scrolls.push({left,top,behavior:root.style.scrollBehavior});
  window.visualViewport = {height:734,width:1194,offsetTop:0,offsetLeft:0,addEventListener() {}};
  vm.runInNewContext(source, {document, window,localStorage:{setItem:(...args)=>writes.push(args)}});
  function event(target, values = {}) { return {target, prevented: false, preventDefault() { this.prevented = true; }, ...values}; }
  function click(target = trigger, values = {}) { const e = event(target, values); target.handlers.click(e); return e; }
  return {trigger, sidebar, closeButton, drawer, classes, bodyClasses, timers, event, click,rail,toggle,root,media,windowEvents,window,writes,document,scrolls,signingClasses,
    flushFrames() { while(frames.size) { const entries=[...frames.values()]; frames.clear(); entries.forEach(fn=>fn()); } },
    finish() { for (const fn of [...timers.values()]) fn(); }};
}

const test = harness();
assert.equal(test.click().prevented, true);
assert.equal(test.drawer.open, true);
assert.equal(test.trigger.attributes['aria-expanded'], 'true');
assert.equal(test.sidebar.attributes['aria-expanded'], 'true');
assert.equal(test.closeButton.focused, 1);
assert.equal(test.bodyClasses.has('tools-drawer-open'), true);
assert.equal(test.document.body.style.position,'fixed','Safari background scrolling stays locked while the tools drawer is open');
assert.equal(test.document.body.style.top,'-310px');

test.flushFrames();
assert.equal(test.classes.has("is-visible"),true);

// Clicking the surface must not dismiss the drawer; the backdrop must.
test.drawer.handlers.click(test.event(test.drawer, {clientX: 100, clientY: 100}));
assert.equal(test.timers.size, 0);
test.drawer.handlers.click(test.event(test.drawer, {clientX: 500, clientY: 100}));
assert.equal(test.trigger.attributes['aria-expanded'], 'false');
assert.equal(test.drawer.open, false, 'Dismissal releases the modal immediately, without an animation timer');
test.closeButton.handlers.click();
assert.equal(test.timers.size, 0, 'Repeated dismissals never schedule a delayed close');
assert.equal(test.drawer.open, false);
assert.equal(test.trigger.focused, 1, 'Focus returns to the actual opener');
assert.equal(test.bodyClasses.has('tools-drawer-open'), false);
assert.equal(test.document.body.style.position,'');
assert.deepEqual(test.scrolls[0],{left:4,top:310,behavior:'auto'});
assert.equal(test.root.style.scrollBehavior,'smooth');
assert.equal(test.timers.size, 0);

test.click(test.sidebar);test.flushFrames();
const escape = test.event(test.drawer);
test.drawer.handlers.cancel(escape);
assert.equal(escape.prevented, true);
test.finish();
assert.equal(test.drawer.open, false);
assert.equal(test.sidebar.focused, 1);
assert.equal(test.classes.has('is-closing'), false);

const modified = test.click(test.trigger, {ctrlKey: true});
assert.equal(modified.prevented, false);
assert.equal(test.drawer.open, false, 'Modified link clicks retain normal browser behavior');

const space = test.event(test.trigger, {key: ' '});
test.trigger.handlers.keydown(space);
assert.equal(space.prevented, true);
assert.equal(test.drawer.open, true, 'Space activates the anchor with button semantics');test.flushFrames();
test.click();
test.finish();
assert.equal(test.drawer.open, false, 'A second activation toggles the drawer closed');

const rapid=harness();rapid.click();rapid.flushFrames();rapid.click();
assert.equal(rapid.drawer.open,false);
rapid.click(rapid.sidebar);
rapid.flushFrames();
assert.equal(rapid.drawer.open,true);assert.equal(rapid.drawer.shown,2,'A rapid reopen safely opens the same drawer again');
assert.equal(rapid.timers.size,0);assert.equal(rapid.classes.has('is-visible'),true);
rapid.drawer.handlers.close();
assert.equal(rapid.drawer.open,true);assert.equal(rapid.document.body.style.position,'fixed','A queued native close event cannot unlock a reopened tools panel');
rapid.click();rapid.finish();assert.equal(rapid.bodyClasses.size,0);
const early=harness();early.click();early.closeButton.handlers.click();early.flushFrames();
assert.equal(early.drawer.open,false);assert.equal(early.classes.has('is-visible'),false,'Cancelled opening frames cannot resurrect the drawer');
const quiet = harness(true);
quiet.click();
quiet.closeButton.handlers.click();
assert.equal(quiet.drawer.open, false);
assert.equal(quiet.timers.size, 0, 'Reduced motion closes without an animation delay');

const tablet = harness();
assert.equal(tablet.toggle.attributes['aria-expanded'],'false');
assert.equal(tablet.toggle.attributes['aria-label'],'Expand menu');
assert.equal(tablet.writes.length,0,'Restoring sidebar preference never writes a new choice');
tablet.toggle.handlers.click();
assert.equal(tablet.root.dataset.sidebar,'expanded');
assert.equal(tablet.toggle.attributes['aria-label'],'Reduce menu');
assert.equal(tablet.writes[0][0],'montek-sidebar');
const swipe = (dx,dy=4,type='touch') => {
  tablet.rail.handlers.pointerdown?.(tablet.event(tablet.rail,{pointerId:1,pointerType:type,clientX:180,clientY:120}));
  tablet.rail.handlers.pointermove?.(tablet.event(tablet.rail,{pointerId:1,pointerType:type,clientX:180+dx,clientY:120+dy}));
  tablet.rail.handlers.pointerup?.(tablet.event(tablet.rail,{pointerId:1,pointerType:type,clientX:180+dx,clientY:120+dy}));
};
swipe(-90);
assert.equal(tablet.root.dataset.sidebar,'expanded','Horizontal touch movement never collapses the sidebar');
const accidentalClick=tablet.event(tablet.rail,{stopImmediatePropagation(){this.stopped=true;}});
tablet.rail.handlers.click?.(accidentalClick);
assert.equal(accidentalClick.prevented,false,'A previous touch movement never suppresses the next normal link click');
tablet.toggle.handlers.click();assert.equal(tablet.root.dataset.sidebar,'collapsed');
swipe(90); assert.equal(tablet.root.dataset.sidebar,'collapsed','A right swipe never expands the sidebar');
tablet.toggle.handlers.click();assert.equal(tablet.root.dataset.sidebar,'expanded','Only the explicit toggle changes sidebar state');
swipe(-90,100); assert.equal(tablet.root.dataset.sidebar,'expanded','Vertical scrolling does not collapse the rail');
swipe(-90,0,'mouse'); assert.equal(tablet.root.dataset.sidebar,'expanded','Mouse drags keep their normal behavior');
assert.equal(tablet.drawer.style['--tools-viewport-height'],'734px');
for(const name of ['pointerdown','pointermove','pointerup','pointercancel','click']) assert.equal(tablet.rail.handlers[name],undefined,'The rail has no gesture or click-swallow listener');
tablet.signingClasses.add('signature-screen-open');
const writeCount=tablet.writes.length;
tablet.toggle.handlers.click();tablet.click();tablet.flushFrames();
assert.equal(tablet.root.dataset.sidebar,'expanded','Even a queued toggle is ignored while a fullscreen signature is active');
assert.equal(tablet.drawer.open,false,'Background tools cannot open during a signature');
assert.equal(tablet.writes.length,writeCount,'Signing never changes the stored menu preference');
tablet.signingClasses.delete('signature-screen-open');
tablet.click(); tablet.flushFrames(); tablet.media.matches=false;tablet.media.change();
assert.equal(tablet.drawer.open,false,'Crossing the phone/tablet breakpoint closes a stale modal');
assert.equal(tablet.bodyClasses.has('tools-drawer-open'),false);
tablet.click();tablet.flushFrames();tablet.windowEvents.orientationchange();
assert.equal(tablet.drawer.open,false,'Rotation releases modal scroll lock');
assert.equal(tablet.bodyClasses.has('tools-drawer-open'),false);
tablet.window.visualViewport.height=420;tablet.windowEvents.resize();
assert.equal(tablet.drawer.style['--tools-viewport-height'],'420px','Keyboard resizing uses the visible viewport');
tablet.window.visualViewport.offsetTop=90;tablet.window.visualViewport.offsetLeft=12;tablet.window.visualViewport.width=800;tablet.windowEvents.resize();
assert.equal(tablet.drawer.style['--tools-viewport-top'],'90px','Keyboard panning and zoom retain visible top controls');
assert.equal(tablet.drawer.style['--tools-viewport-left'],'12px');assert.equal(tablet.drawer.style['--tools-viewport-width'],'800px');
const noneDoc={documentElement:{dataset:{}},querySelector:()=>null,getElementById:()=>null};
assert.doesNotThrow(()=>vm.runInNewContext(source,{document:noneDoc,window:{matchMedia:()=>({})}}));
console.log('Navigation drawer: buttons only, no swipe listeners, signature isolation, immediate dismissal, safe rapid reopen, Escape, focus/scroll return, visible viewport and reduced motion passed.');
