const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const context = vm.createContext({});
vm.runInContext(readFileSync(path.join(__dirname, 'spa-router.js'), 'utf8'), context);

for (const uri of ['/', '/execution', '/analyst', '/ai', '/journal', '/settings', '/instruments/EURUSD']) {
  test(`SPA navigation ${uri} rewrites to index`, () => {
    assert.equal(context.handler({ request: { uri, method: 'GET' } }).uri, '/index.html');
  });
}

for (const uri of ['/api', '/api/automation/account', '/api/automation/plans', '/api/automation/activity', '/api/analyst/weekly', '/api/unknown', '/main-123.js', '/assets/logo.svg', '/ngsw.json', '/ngsw-worker.js']) {
  test(`API or static path ${uri} is not rewritten`, () => {
    assert.equal(context.handler({ request: { uri, method: 'GET' } }).uri, uri);
  });
}

test('query strings and headers are preserved during navigation', () => {
  const request = { uri: '/execution', method: 'GET', querystring: { tab: { value: 'plans' } }, headers: { accept: { value: 'text/html' } } };
  assert.equal(context.handler({ request }), request);
  assert.equal(request.querystring.tab.value, 'plans');
  assert.equal(request.headers.accept.value, 'text/html');
});

test('mutating requests are never rewritten', () => {
  assert.equal(context.handler({ request: { uri: '/execution', method: 'POST' } }).uri, '/execution');
});

test('API behavior does not run the SPA function and errors preserve their status', () => {
  const config = readFileSync(path.join(__dirname, 's3_cloudfront.tf'), 'utf8');
  const apiBehavior = config.split('ordered_cache_behavior {')[1].split('default_cache_behavior {')[0];
  assert.ok(apiBehavior.includes('path_pattern           = "/api/*"'));
  assert.ok(!apiBehavior.includes('function_association'));
  for (const match of config.matchAll(/custom_error_response\s*\{([^}]*)\}/g)) {
    assert.ok(!/response_code\s*=\s*200/.test(match[1]));
    assert.ok(!match[1].includes('response_page_path'));
  }
});
