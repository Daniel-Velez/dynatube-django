const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const timers = [];
const memory = new Map();
const context = vm.createContext({
  console, URLSearchParams, Map, Set, Symbol, Date,
  window: { location: { origin: 'http://localhost' } },
  document: { cookie: 'csrftoken=test-csrf', addEventListener() {} },
  localStorage: { getItem: k => memory.get(k) || null, setItem: (k,v) => memory.set(k,v), removeItem: k => memory.delete(k) },
  setInterval: fn => { timers.push(fn); return timers.length; }, clearInterval() {},
  setTimeout, clearTimeout,
});
vm.runInContext(fs.readFileSync('frontend/js/auth.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('frontend/js/script.js', 'utf8'), context);
(async () => {
  let options;
  context.fetch = async (url, init) => { options = init; return { status: 200, ok: true }; };
  await vm.runInContext("authManager.fetchWithAuth('/api/download', {method:'POST'})", context);
  assert.equal(options.headers['X-CSRFToken'], 'test-csrf');
  context.document.cookie = 'csrftoken=rotated-csrf';
  await vm.runInContext("authManager.fetchWithAuth('/api/download', {method:'POST'})", context);
  assert.equal(options.headers['X-CSRFToken'], 'rotated-csrf');
  let requests = 0;
  context.api = { getTasks: async () => { requests++; return [{id:'one',status:'downloading'}, {id:'two',status:'downloading'}]; } };
  vm.runInContext(`globalThis.testApp = Object.create(DynatubeApp.prototype);
    testApp.pollingIntervals = new Map(); testApp.trackTask = () => {};
    testApp.startPolling('one'); testApp.startPolling('two');`, context);
  assert.equal(timers.length, 1);
  await timers[0]();
  assert.equal(requests, 1);
  let resolve;
  context.api.getTasks = () => new Promise(r => { resolve = r; });
  context.testApp.trackTask = () => { throw new Error('stale session updated'); };
  const pending = timers[0]();
  context.testApp.queueRestoreRequest = Symbol();
  resolve([{id:'one',status:'downloading'}]);
  await pending;
  assert.equal(context.testApp.queuePollFailures, 0);
  console.log('PASS frontend: CSRF token rotation; one polling request for multiple tasks; stale-session response ignored');
})().catch(error => { console.error(error); process.exitCode = 1; });
