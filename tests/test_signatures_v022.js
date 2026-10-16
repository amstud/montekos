const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = process.env.MONTEK_SOURCE || path.join(__dirname, '..');
const code = fs.readFileSync(path.join(source, 'montek/static/js/signatures.js'), 'utf8');
const navigationCode = fs.readFileSync(path.join(source, 'montek/static/js/navigation.js'), 'utf8');

class Element {
  constructor() {
    this.events = {}; this.hidden = false; this.disabled = false; this.required = false;
    this.value = ''; this.dataset = {}; this.focused = false; this.children = []; this.attributes = {};
    this.tagName = 'DIV'; this.inert = false; this.isConnected = true;
    this.flags = new Set();
    this.classList = { add: (...keys) => keys.forEach(key => this.flags.add(key)), remove: (...keys) => keys.forEach(key => this.flags.delete(key)),
      contains: key => this.flags.has(key), toggle: (key, value) => value ? this.flags.add(key) : this.flags.delete(key) };
    this.style = { position: '', top: '', left: '', width: '', height: '', setProperty(name, value) { this[name] = value; }, removeProperty(name) { this[name] = ''; } };
  }
  addEventListener(type, listener) { (this.events[type] ||= []).push(listener); }
  dispatchEvent(event) {
    for (const listener of this.events[event.type] || []) listener(event);
    if(event.bubbles && !event.stopped && this.parentNode) this.parentNode.dispatchEvent(event);
  }
  emit(type, extra = {}) {
    const event = {type,target:this,prevented:false,stopped:false,
      preventDefault() {this.prevented=true;},stopPropagation() {this.stopped=true;},...extra};
    this.dispatchEvent(event);return event;
  }
  focus() { this.focused = true; if (this.document) { this.document.activeElement = this; this.document.emit('focusin', { target: this }); } }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  contains(other) { return this === other || this.children.some(child => child.contains(other)); }
  get id() { return this.attributes.id || ''; }
  set id(value) { this.attributes.id = value; }
  get parentNode() { return this.parentElement; }
  append(...elements) { elements.forEach(element => this.appendChild(element)); }
  appendChild(element) {
    element.remove(); this.children.push(element); element.parentElement = this; return element;
  }
  insertBefore(element, before) {
    element.remove(); const index = this.children.indexOf(before);
    this.children.splice(index < 0 ? this.children.length : index, 0, element);
    element.parentElement = this; return element;
  }
  remove() {
    if (!this.parentElement) return;
    const index = this.parentElement.children.indexOf(this);
    if (index >= 0) this.parentElement.children.splice(index, 1);
    this.parentElement = null;
  }
}

function environment({ required = true, intake = false, existing = '', dpr = 2, viewportWidth = 900, viewportHeight = 650,
  nativeFullscreen = false, orientationResult = 'resolve', rotateOnLock = false, navigation = false } = {}) {
  const form = new Element(), canvas = new Element(), field = new Element(), clear = new Element(), state = new Element(), pad = new Element();
  const expand = new Element(), close = new Element(), done = new Element(), footer = new Element(), stage = new Element();
  close.hidden = footer.hidden = true;
  const document = new Element(), html = new Element(), body = new Element(), background = new Element();
  html.append(body); body.append(form, background); form.append(pad);
  pad.append(clear, expand, close, stage, field, state, footer); stage.append(canvas); footer.append(done);
  document.documentElement = html; document.body = body; document.activeElement = expand;
  [form,canvas,field,clear,state,pad,expand,close,done,footer,stage,html,body,background].forEach(element => { element.document = document; });
  document.createComment = () => new Element();
  document.getElementById = id => {
    function visit(node) { return node.id === id ? node : node.children.map(visit).find(Boolean); }
    return visit(html) || null;
  };
  form.tagName = 'FORM';
  Object.defineProperty(field, 'form', { get() {
    const explicit = field.getAttribute('form');
    if (explicit) return document.getElementById(explicit);
    let node = field.parentNode;
    while (node && node.tagName !== 'FORM') node = node.parentNode;
    return node || null;
  }});
  canvas.setAttribute('aria-labelledby', 'signature-label');
  field.value = existing;
  let captures = new Set(), width = 500, viewWidth = viewportWidth, viewHeight = viewportHeight, allocations = 0;
  for (const name of ['width','height']) Object.defineProperty(canvas, name, {
    get() { return this['_' + name] || 0; }, set(value) { this['_' + name] = value; allocations++; }
  });
  canvas.getBoundingClientRect = () => {
    const logicalWidth = parseFloat(canvas.style.width) || width, logicalHeight = parseFloat(canvas.style.height) || width * .3;
    const rotated = pad.flags.has('signature-landscape-fallback');
    return { left: 0, top: 0, width: rotated ? logicalHeight : logicalWidth, height: rotated ? logicalWidth : logicalHeight };
  };
  stage.getBoundingClientRect = () => pad.flags.has('signature-landscape-fallback') ?
    { width: viewWidth - 128, height: viewHeight - 24 } : { width: viewWidth - 32, height: viewHeight - 160 };
  const paints = {};
  canvas.getContext = () => Object.fromEntries(['setTransform', 'clearRect', 'beginPath', 'moveTo', 'lineTo', 'stroke'].map(name => [name, () => { paints[name] = (paints[name] || 0) + 1; }]));
  canvas.setPointerCapture = id => captures.add(id);
  canvas.hasPointerCapture = id => captures.has(id);
  canvas.releasePointerCapture = id => captures.delete(id);
  const flags = pad.flags;
  pad.dataset = { required: String(required), requiredMessage: 'Required', emptyLabel: 'Empty', signedLabel: 'Signed' };
  pad.querySelector = selector => ({ canvas, '[data-signature-value]': field, '[data-signature-clear]': clear,
    '[data-signature-state]': state, '[data-signature-stage]': stage, '[data-signature-expand]': expand,
    '[data-signature-close]': close, '[data-signature-done]': done, '[data-signature-footer]': footer })[selector];
  const staff = new Element(), customer = new Element(), requiredDevice = new Element(), optionalDevice = new Element(), section = new Element();
  staff.value = 'staff'; customer.value = 'customer'; staff.checked = true;
  section.querySelectorAll = selector => selector === '[data-intake-required]' ? [requiredDevice] : selector === '[data-signature-pad]' ? [] : [requiredDevice, optionalDevice];
  form.querySelector = selector => selector === '[data-intake-device]' ? section : selector === 'input[name="completion"]:checked' ? (customer.checked ? customer : staff) : null;
  form.querySelectorAll = selector => selector === 'input[name="completion"]' ? [staff, customer] : [];
  const windowEvents = new Element(), observers = [];
  const scrolls = [];
  const window = { devicePixelRatio: dpr, scrollY: 320, scrollX: 7, scrollTo: (left,top) => scrolls.push({left,top,behavior:html.style.scrollBehavior}),
    innerWidth: viewportWidth, innerHeight: viewportHeight,
    visualViewport: new Element(), addEventListener: windowEvents.addEventListener.bind(windowEvents), dispatchEvent: windowEvents.dispatchEvent.bind(windowEvents) };
  Object.assign(window.visualViewport, { width: viewportWidth, height: viewportHeight, offsetTop: 0, offsetLeft: 0 });
  const rotate = (w, h) => {
    viewWidth = w; viewHeight = h; window.innerWidth = w; window.innerHeight = h;
    Object.assign(window.visualViewport, { width: w, height: h }); window.visualViewport.emit('resize');
  };
  const nativeCalls = [], orientation = new Element();
  let resolveFullscreen, resolveOrientation;
  document.fullscreenElement = null;
  if (nativeFullscreen) {
    window.screen = { orientation };
    html.requestFullscreen = () => {
      nativeCalls.push('request');
      const pending = nativeFullscreen === 'pending' ? new Promise(resolve => { resolveFullscreen = resolve; }) :
        nativeFullscreen === 'reject' ? Promise.reject(new Error('denied')) : Promise.resolve();
      return pending.then(() => { document.fullscreenElement = html; document.emit('fullscreenchange'); });
    };
    document.exitFullscreen = () => { nativeCalls.push('exit'); document.fullscreenElement = null; document.emit('fullscreenchange'); return Promise.resolve(); };
    orientation.lock = value => {
      nativeCalls.push('lock:' + value);
      if (orientationResult === 'reject') return Promise.reject(new Error('unsupported'));
      if (orientationResult === 'pending') return new Promise(resolve => { resolveOrientation = resolve; });
      if (rotateOnLock) rotate(viewHeight, viewWidth);
      return Promise.resolve();
    };
    orientation.unlock = () => { nativeCalls.push('unlock'); };
  }
  document.querySelectorAll = selector => selector === '[data-signature-pad]' ? [pad] : selector === '[data-intake-form]' && intake ? [form] : [];
  let menu = null;
  if(navigation) {
    const rail=new Element(),toggle=new Element(),trigger=new Element(),drawer=new Element(),closeButton=new Element(),writes=[];
    [rail,toggle,trigger,drawer,closeButton].forEach(element=>{element.document=document;});
    background.append(rail,trigger,drawer);rail.append(toggle);drawer.append(closeButton);
    drawer.id='tools-drawer';drawer.open=false;
    drawer.showModal=()=>{drawer.open=true;};drawer.close=()=>{drawer.open=false;drawer.emit('close');};
    drawer.querySelector=()=>closeButton;
    drawer.getBoundingClientRect=()=>({left:0,right:380,top:0,bottom:viewportHeight});
    trigger.getClientRects=()=>[{}];
    rail.querySelector=()=>toggle;toggle.dataset={labelCollapse:'Collapse',labelExpand:'Expand'};
    html.dataset.sidebar='collapsed';
    document.querySelector=selector=>selector==='[data-sidebar]'?rail:null;
    const selectAll=document.querySelectorAll;
    document.querySelectorAll=selector=>selector==='[data-tools-open]'?[trigger]:selectAll(selector);
    window.matchMedia=query=>({matches:query==='(min-width: 761px)'?viewportWidth>760:true,addEventListener(){}});
    vm.runInNewContext(navigationCode,{document,window,localStorage:{setItem:(...args)=>writes.push(args)}});
    menu={rail,toggle,trigger,drawer,closeButton,writes};
  }
  class ResizeObserver { constructor(callback) { this.callback = callback; observers.push(this); } observe() {} }
  vm.runInNewContext(code, { document, window, Event, ResizeObserver, Math, JSON, Array, Number });
  const pointer = (type, x, y, extra = {}) => canvas.emit(type, { bubbles:true,pointerId: 1, button: 0, clientX: x, clientY: y, ...extra });
  return { form, canvas, field, clear, state, pad, flags, pointer, observers, staff, customer, requiredDevice, optionalDevice, section,
    expand, close, done, footer, stage, document, window, background, scrolls, paints,
    allocations: () => allocations, captures, windowEvents,
    nativeCalls, orientation, html, menu, resolveFullscreen: () => resolveFullscreen(), resolveOrientation: () => resolveOrientation(),
    resize: value => { width = value; observers.forEach(observer => observer.callback()); },
    rotate };
}

const drawn = environment();
drawn.pointer('pointerdown', 50, 30);
drawn.pointer('pointermove', 180, 75);
drawn.pointer('pointerup', 350, 100);
const signature = JSON.parse(drawn.field.value);
assert.equal(signature.length, 1);
assert.equal(signature[0].length, 3);
assert.deepEqual(signature[0][0], [0.1, 0.2]);
assert.equal(drawn.state.textContent, 'Signed');
const stored = drawn.field.value;
drawn.resize(320);
assert.equal(drawn.field.value, stored, 'Resize preserves the normalized signature');
assert.equal(drawn.form.emit('submit').prevented, false);
drawn.clear.emit('click');
assert.equal(drawn.field.value, '');
assert.equal(drawn.form.emit('submit').prevented, true);
assert.equal(drawn.canvas.focused, true);
assert.equal(drawn.flags.has('signature-invalid'), true);

const dot = environment();
dot.pointer('pointerdown', 50, 30);
dot.pointer('pointerup', 50, 30);
assert.equal(dot.field.value, '', 'A dot is not accepted as a drawn signature');

// Load the real navigation and signature scripts together. Long strokes,
// cancellation and rotation never reach menu gestures or change the rail.
for(const [width,height] of [[834,1112],[1194,752],[390,844]]) {
  const isolated=environment({viewportWidth:width,viewportHeight:height,navigation:true});
  let escapedPointers=0;
  for(const name of ['pointerdown','pointermove','pointerup','pointercancel','lostpointercapture','click']) {
    isolated.html.addEventListener(name,()=>escapedPointers++);
    assert.equal(isolated.menu.rail.events[name],undefined,'No swipe or click-swallow listeners exist on the navigation rail');
  }
  isolated.expand.emit('click');
  assert.equal(isolated.html.flags.has('signature-screen-open'),true);
  isolated.pointer('pointerdown',80,40);isolated.pointer('pointermove',450,110);
  isolated.menu.toggle.emit('click');isolated.menu.trigger.emit('click');
  assert.equal(isolated.menu.drawer.open,false,'Background controls cannot open while signing');
  assert.equal(isolated.html.dataset.sidebar,'collapsed');
  isolated.rotate(height,width);
  isolated.pointer('pointerdown',20,20);isolated.pointer('pointermove',180,90);isolated.pointer('pointercancel',0,0);
  isolated.pointer('pointerdown',30,20);isolated.pointer('pointermove',200,90);isolated.pointer('lostpointercapture',0,0);
  isolated.pointer('pointerdown',50,20);isolated.pointer('pointermove',240,80);isolated.pointer('pointerup',300,100);
  isolated.canvas.emit('click',{bubbles:true});
  assert.equal(escapedPointers,0,'Only the drawing canvas receives its pointer/click events');
  assert.equal(isolated.menu.writes.length,0,'A signature never persists a new navigation preference');
  assert.equal(isolated.menu.drawer.open,false);
  isolated.done.emit('click');
  assert.equal(isolated.html.flags.has('signature-screen-open'),false);
  assert.equal(isolated.document.body.style.position,'');
  assert.equal(isolated.captures.size,0,'Cancel, lost capture and Done release canvas pointer ownership');
  isolated.menu.toggle.emit('click');assert.equal(isolated.html.dataset.sidebar,'expanded');
  isolated.menu.trigger.emit('click');assert.equal(isolated.menu.drawer.open,true,'Explicit menu buttons work again after signing');
  isolated.menu.closeButton.emit('click');assert.equal(isolated.menu.drawer.open,false);
  assert.equal(isolated.document.body.style.position,'');
}

const bounded = environment({ required: false });
bounded.pointer('pointerdown', -100, -100);
bounded.pointer('pointermove', 900, 300);
bounded.pointer('pointerup', 900, 300);
assert.deepEqual(JSON.parse(bounded.field.value)[0], [[0, 0], [1, 1]]);

const cancelled = environment();
cancelled.pointer('pointerdown', 100, 50);
cancelled.pointer('pointermove', 250, 100);
cancelled.pointer('pointercancel', 0, 0);
assert.deepEqual(JSON.parse(cancelled.field.value)[0], [[0.2, 0.333], [0.5, 0.667]], 'Cancellation does not invent a line to zero coordinates');

const kiosk = environment({ required: true, intake: true });
assert.equal(kiosk.section.hidden, false, 'Workshop device fields stay visible');
assert.equal(kiosk.requiredDevice.disabled, false, 'Workshop can optionally fill device details');
assert.equal(kiosk.requiredDevice.required, false);
assert.equal(kiosk.field.disabled, false, 'The same-page signature stays enabled when staff completes the device');
assert.equal(kiosk.form.emit('submit').prevented, true, 'Contacts-only submission requires the same-page acceptance signature');
kiosk.pointer('pointerdown', 50, 30); kiosk.pointer('pointermove', 180, 75); kiosk.pointer('pointerup', 350, 100);
assert.equal(kiosk.form.emit('submit').prevented, false, 'Signed contact-only form can be submitted');
kiosk.customer.checked = true; kiosk.staff.checked = false; kiosk.customer.emit('change');
assert.equal(kiosk.section.hidden, false);
assert.equal(kiosk.requiredDevice.disabled, false);
assert.equal(kiosk.requiredDevice.required, true);
assert.equal(kiosk.optionalDevice.required, false);
assert.equal(kiosk.pad.dataset.required, 'true');
assert.equal(kiosk.form.emit('submit').prevented, false, 'Switching completion mode preserves the drawn signature');
kiosk.clear.emit('click');
assert.equal(kiosk.form.emit('submit').prevented, true, 'Full customer intake still requires a drawn signature');

const loaded = environment({ existing: stored });
assert.equal(loaded.field.value, stored);
assert.equal(loaded.form.emit('submit').prevented, false);

const fullscreen = environment({ existing: stored });
const inlineBuffer = fullscreen.canvas.width * fullscreen.canvas.height;
fullscreen.expand.emit('click');
assert.equal(fullscreen.pad.getAttribute('role'), 'dialog');
assert.equal(fullscreen.pad.getAttribute('aria-modal'), 'true');
assert.equal(fullscreen.expand.getAttribute('aria-expanded'), 'true');
assert.equal(fullscreen.flags.has('is-expanded'), true);
assert.equal(fullscreen.background.inert, true);
assert.equal(fullscreen.background.getAttribute('aria-hidden'), 'true');
assert.equal(fullscreen.pad.parentNode, fullscreen.document.body, 'Expanded editor escapes clipping and transformed panel ancestors');
assert.equal(fullscreen.field.form, fullscreen.form, 'Expanding retains the actual form field and its owner');
assert.ok(fullscreen.field.getAttribute('form'));
assert.equal(fullscreen.field.value, stored);
assert.equal(fullscreen.document.activeElement, fullscreen.canvas);
const allocations = fullscreen.allocations(), clears = fullscreen.paints.clearRect;
fullscreen.pointer('pointerdown', 80, 40);
fullscreen.pointer('pointermove', 240, 110);
fullscreen.pointer('pointerup', 400, 160);
assert.equal(fullscreen.allocations(), allocations, 'Drawing never reallocates the fullscreen canvas');
assert.equal(fullscreen.paints.clearRect, clears, 'Drawing paints new segments instead of replaying every stroke');
const expandedDrawing = fullscreen.field.value;
fullscreen.rotate(1200, 500);
assert.equal(fullscreen.field.value, expandedDrawing, 'Rotation retains normalized points');
const rect = fullscreen.canvas.getBoundingClientRect();
assert.ok(Math.abs(rect.width / rect.height - 10 / 3) < .001, 'Drawing retains the printed receipt proportions');
fullscreen.done.focus();
assert.equal(fullscreen.pad.emit('keydown', { key: 'Tab' }).prevented, true);
assert.equal(fullscreen.document.activeElement, fullscreen.clear);
assert.equal(fullscreen.pad.emit('keydown', { key: 'Tab', shiftKey: true }).prevented, true);
assert.equal(fullscreen.document.activeElement, fullscreen.done);
fullscreen.background.focus();
assert.equal(fullscreen.document.activeElement, fullscreen.canvas, 'Focus stays inside the editor even without native inert support');
fullscreen.done.emit('click');
assert.equal(fullscreen.flags.has('is-expanded'), false);
assert.equal(fullscreen.pad.parentNode, fullscreen.form, 'Done restores the original DOM position');
assert.equal(fullscreen.field.getAttribute('form'), null, 'Temporary form association is removed');
assert.equal(fullscreen.form.id, '', 'Temporary form id is removed');
assert.equal(fullscreen.pad.getAttribute('role'), null);
assert.equal(fullscreen.background.inert, false);
assert.equal(fullscreen.background.getAttribute('aria-hidden'), null);
assert.equal(fullscreen.document.body.style.position, '');
assert.equal(fullscreen.document.activeElement, fullscreen.expand);
assert.equal(fullscreen.canvas.width * fullscreen.canvas.height, inlineBuffer, 'Closing frees the large canvas immediately');
assert.equal(fullscreen.field.value, expandedDrawing);
assert.equal(fullscreen.scrolls[0].top, 320);
assert.equal(fullscreen.scrolls[0].left, 7);
assert.equal(fullscreen.scrolls[0].behavior, 'auto', 'Scroll restoration bypasses CSS smooth scrolling without unsupported instant options');
assert.equal(fullscreen.form.emit('submit').prevented, false);

const escaped = environment({ required: false });
escaped.background.inert = true; escaped.background.setAttribute('aria-hidden', 'false');
escaped.expand.emit('click');
escaped.pointer('pointerdown', 10, 10); escaped.pointer('pointermove', 70, 35);
assert.equal(escaped.pad.emit('keydown', { key: 'Escape' }).prevented, true);
assert.ok(escaped.field.value, 'Escape commits an unfinished valid stroke');
assert.equal(escaped.background.inert, true, 'Original inert state is restored');
assert.equal(escaped.background.getAttribute('aria-hidden'), 'false');
escaped.expand.emit('click'); escaped.clear.emit('click'); escaped.close.emit('click');
assert.equal(escaped.field.value, '', 'Clearing in fullscreen remains cleared on return');
assert.equal(escaped.flags.has('is-expanded'), false);

const safariFocus = environment();
safariFocus.document.activeElement = safariFocus.background;
safariFocus.html.style.scrollBehavior = 'smooth';
safariFocus.expand.emit('click');safariFocus.done.emit('click');
assert.equal(safariFocus.document.activeElement,safariFocus.expand,'Safari touch returns to the trigger rather than reopening a previously focused text input');
assert.equal(safariFocus.html.style.scrollBehavior,'smooth','The original CSS scrolling preference is restored');

const large = environment({ dpr: 8, viewportWidth: 4000, viewportHeight: 1800 });
large.expand.emit('click');
assert.ok(large.canvas.width * large.canvas.height <= 1500000, 'High DPR and large monitors obey the canvas memory cap');
large.pointer('pointerdown', 300, 50); large.pointer('pointermove', 600, 200);
assert.equal(large.form.emit('submit').prevented, false, 'Submission commits the active signature and closes the editor');
assert.equal(large.flags.has('is-expanded'), false);
assert.equal(large.captures.size, 0);
large.expand.emit('click'); large.windowEvents.emit('pagehide');
assert.equal(large.flags.has('is-expanded'), false, 'Leaving the page releases the fullscreen buffer and scroll lock');

vm.runInNewContext(code, { document: { querySelectorAll: () => [] }, window: {}, Event });

async function landscapeTests() {
  for (const [width, height] of [[834,1194],[1194,834],[768,1024],[1024,768]]) {
    const tablet = environment({viewportWidth:width,viewportHeight:height,nativeFullscreen:true});
    tablet.form.id = 'existing-client-form';
    tablet.field.setAttribute('form', tablet.form.id);
    tablet.expand.emit('click');
    assert.deepEqual(tablet.nativeCalls, [], 'Tablet signatures stay inside the browser viewport without native fullscreen or orientation requests');
    assert.equal(tablet.pad.style['--signature-viewport-width'], width+'px');
    assert.equal(tablet.pad.style['--signature-viewport-height'], height+'px');
    assert.equal(tablet.field.form, tablet.form);
    tablet.window.visualViewport.offsetTop = 90;
    tablet.rotate(width, Math.min(420,height));
    assert.equal(tablet.pad.style['--signature-viewport-top'], '90px', 'Keyboard visual viewport offset is used');
    assert.equal(tablet.pad.style['--signature-viewport-height'], Math.min(420,height)+'px', 'Keyboard keeps editor within visible viewport');
    tablet.done.emit('click');
    assert.equal(tablet.field.form, tablet.form);
    assert.equal(tablet.field.getAttribute('form'), 'existing-client-form');
    assert.equal(tablet.form.id, 'existing-client-form');
    assert.equal(tablet.document.body.style.position, '');
    assert.equal(tablet.form.inert, false);
    assert.equal(tablet.pad.style['--signature-viewport-height'], '');
  }
  const portrait = environment({ viewportWidth: 390, viewportHeight: 844, dpr: 3 });
  portrait.expand.emit('click');
  assert.equal(portrait.flags.has('signature-landscape-fallback'), true, 'Portrait browsers open a landscape editor immediately');
  assert.equal(portrait.pad.style['--signature-landscape-width'], '844px');
  assert.equal(portrait.pad.style['--signature-landscape-height'], '390px');
  const portraitRect = portrait.canvas.getBoundingClientRect();
  const drawAt = (env, type, x, y) => {
    const rect = env.canvas.getBoundingClientRect();
    env.pointer(type, rect.left + (1 - y) * rect.width, rect.top + x * rect.height);
  };
  drawAt(portrait, 'pointerdown', .1, .2);
  drawAt(portrait, 'pointermove', .4, .8);
  drawAt(portrait, 'pointerup', .8, .3);
  assert.deepEqual(JSON.parse(portrait.field.value), [[[.1, .2], [.4, .8], [.8, .3]]], 'Rotated touch input stores upright signature coordinates');
  const upright = portrait.field.value;
  assert.ok(portraitRect.height > 600, 'Landscape fallback uses the long screen dimension for signing');
  assert.ok(Math.abs(portrait.canvas.width / portrait.canvas.height - 10 / 3) < .02, 'Rotated canvas buffer stays horizontal with receipt proportions');
  assert.ok(portrait.canvas.width * portrait.canvas.height <= 1500000);
  portrait.rotate(844, 390);
  assert.equal(portrait.flags.has('signature-landscape-fallback'), false, 'Physical rotation returns to an untransformed editor');
  assert.equal(portrait.field.value, upright);
  portrait.rotate(390, 844);
  drawAt(portrait, 'pointerdown', .2, .3); drawAt(portrait, 'pointermove', .5, .7);
  portrait.rotate(844, 390);
  assert.deepEqual(JSON.parse(portrait.field.value)[1], [[.2, .3], [.5, .7]], 'Rotation commits an active rotated stroke without changing coordinates');
  const twoStrokes = portrait.field.value;
  portrait.done.emit('click');
  assert.equal(portrait.field.value, twoStrokes);
  assert.equal(portrait.flags.has('signature-landscape-fallback'), false);
  assert.equal(portrait.pad.style['--signature-landscape-width'], '');
  assert.equal(portrait.background.inert, false);

  const flush = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };
  const native = environment({ viewportWidth: 390, viewportHeight: 844, nativeFullscreen: true, rotateOnLock: true });
  native.expand.emit('click');
  assert.deepEqual(native.nativeCalls, ['request'], 'Native fullscreen is requested by the opening click');
  await flush();
  assert.deepEqual(native.nativeCalls, ['request', 'lock:landscape']);
  assert.equal(native.document.fullscreenElement, native.html, 'Native fullscreen targets the document root so UA fullscreen rules cannot suppress the editor transform');
  assert.equal(native.flags.has('signature-landscape-fallback'), false, 'Successful native landscape lock no longer needs CSS rotation');
  native.done.emit('click'); await flush();
  assert.deepEqual(native.nativeCalls, ['request', 'lock:landscape', 'unlock', 'exit']);
  assert.equal(native.document.fullscreenElement, null);
  assert.equal(native.document.activeElement, native.expand);

  const denied = environment({ viewportWidth: 390, viewportHeight: 844, nativeFullscreen: 'reject' });
  denied.expand.emit('click'); await flush();
  assert.equal(denied.flags.has('signature-landscape-fallback'), true, 'Denied fullscreen retains usable landscape fallback');
  drawAt(denied, 'pointerdown', .1, .2); drawAt(denied, 'pointerup', .7, .6);
  assert.deepEqual(JSON.parse(denied.field.value), [[[.1, .2], [.7, .6]]]);
  denied.done.emit('click'); await flush();
  assert.deepEqual(denied.nativeCalls, ['request'], 'Denied fullscreen never tries orientation locking or exit');

  const unsupported = environment({ viewportWidth: 390, viewportHeight: 844, nativeFullscreen: true, orientationResult: 'reject' });
  unsupported.expand.emit('click'); await flush();
  assert.equal(unsupported.flags.has('signature-landscape-fallback'), true);
  assert.equal(unsupported.document.fullscreenElement, unsupported.html);
  drawAt(unsupported, 'pointerdown', .1, .2); drawAt(unsupported, 'pointerup', .7, .6);
  assert.deepEqual(JSON.parse(unsupported.field.value), [[[.1, .2], [.7, .6]]], 'Denied orientation while native fullscreen is active still maps rotated strokes upright');
  unsupported.document.exitFullscreen(); await flush();
  assert.equal(unsupported.flags.has('is-expanded'), false, 'Browser fullscreen exit closes the editor and restores its form');
  assert.equal(unsupported.nativeCalls.filter(value => value === 'unlock').length, 1);
  assert.equal(unsupported.background.inert, false);

  const pending = environment({ viewportWidth: 390, viewportHeight: 844, nativeFullscreen: 'pending' });
  pending.expand.emit('click'); pending.close.emit('click'); pending.resolveFullscreen(); await flush();
  assert.equal(pending.flags.has('is-expanded'), false);
  assert.equal(pending.document.fullscreenElement, null, 'Closing before native fullscreen resolves releases the late fullscreen request');
  assert.deepEqual(pending.nativeCalls, ['request', 'exit']);

  const pendingLock = environment({ viewportWidth: 390, viewportHeight: 844, nativeFullscreen: true, orientationResult: 'pending' });
  pendingLock.expand.emit('click'); await flush();
  pendingLock.close.emit('click'); pendingLock.resolveOrientation(); await flush();
  assert.deepEqual(pendingLock.nativeCalls, ['request', 'lock:landscape', 'unlock', 'exit'], 'Closing during an orientation request releases its lock once');
  assert.equal(pendingLock.flags.has('is-expanded'), false);

  const external = environment({ viewportWidth: 390, viewportHeight: 844, nativeFullscreen: true });
  external.document.fullscreenElement = external.html;
  external.expand.emit('click'); await flush(); external.close.emit('click'); await flush();
  assert.deepEqual(external.nativeCalls, [], 'The signature editor never exits or unlocks fullscreen belonging to another feature');
  assert.equal(external.document.fullscreenElement, external.html);
}

landscapeTests().then(() => console.log('Signatures: inline/fullscreen drawing, upright landscape fallback coordinates, physical rotation during strokes, native lock and denied/pending requests, Done/Escape/Clear, focus/scroll restoration, 1.5 MP memory cap and page exit verified.')).catch(error => { console.error(error); process.exitCode = 1; });
