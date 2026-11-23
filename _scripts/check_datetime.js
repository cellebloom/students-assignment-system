/* Regression: convert API timestamps to Beijing time across date boundaries. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const context = { window: {}, jQuery: {} };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/js/api.js'), 'utf8'), context);
const format = context.window.Api.formatDateTime;
assert.equal(format('2026-11-17T17:25:33.893841+00:00'), '2026-11-18 01:25:33');
assert.equal(format('2026-11-18T01:25:33+08:00'), '2026-11-18 01:25:33');
assert.equal(format('2026-11-17T16:00:00Z'), '2026-11-18 00:00:00');
assert.equal(format('2026-12-31T16:00:00Z'), '2027-01-01 00:00:00');
assert.equal(format('2026-11-18T15:59:00Z', false), '2026-11-18 23:59');
assert.equal(format(null), '-');
assert.equal(format('invalid'), '-');
console.log('PASS: 7 Beijing date/time formatting checks');
