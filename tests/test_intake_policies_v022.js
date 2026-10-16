const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
function control(checked = false) {
  return {checked, handlers:{}, addEventListener(name, callback) { this.handlers[name] = callback; }};
}
const policies = [control(true), control(), control(), control(), control()];
const all = control();
const staff = control(true), customer = control();
const markers = [{textContent:'*'}, {textContent:'*'}];
const form = {
  querySelectorAll(selector) {
    return selector === '[data-policy]' ? policies : selector === '[data-intake-marker]' ? markers : [staff, customer];
  },
  querySelector(selector) { return selector === '[data-policy-all]' ? all : customer.checked ? {value:'customer'} : {value:'staff'}; }
};
const document = {querySelectorAll(selector) { return selector === '[data-intake-form]' ? [form] : []; }};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../montek/static/js/intake-device.js'), 'utf8'), {document, window:{}});
assert.equal(all.checked, false);
assert.equal(all.indeterminate, true);
assert.ok(markers.every(marker => marker.textContent === ''));
all.checked = true; all.handlers.change();
assert.ok(policies.every(policy => policy.checked));
assert.equal(all.indeterminate, false);
policies[2].checked = false; policies[2].handlers.change();
assert.equal(all.checked, false);
assert.equal(all.indeterminate, true);
customer.checked = true; customer.handlers.change();
assert.ok(markers.every(marker => marker.textContent === '*'));
console.log('Intake consent selection and optional workshop markers verified.');
