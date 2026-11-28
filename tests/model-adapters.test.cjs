const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
global.window = {};
const web = path.join(__dirname, '../src/yugan_agent/web');
vm.runInThisContext(fs.readFileSync(path.join(web, 'model-adapters.js'), 'utf8'));
const api = window.YuganModels;
api.init(JSON.parse(fs.readFileSync(path.join(web, 'model-catalog.json'), 'utf8')));
let count = 0;
const fakeKey = 'TEST-only-never-a-real-key';
const profile = (spec) => ({ vendor_id: spec.id, provider: spec.provider, vendor: spec.vendor, endpoint: spec.endpoint, model: spec.models[0]?.id, api_key: fakeKey, strength: 'standard' });
(async () => {
  for (const spec of api.catalog.providers.filter(x => x.models.length)) {
    const p = profile(spec);
    assert.equal(api.validate(p), p); count++;
    assert.throws(() => api.validate({ ...p, model: 'yuganWinfurt' }), /当前厂商不支持/); count++;
    for (const level of ['low', 'standard', 'high']) {
      if (api.capability(p).effort) assert.deepEqual(api.strengthParams(p, level), spec.models[0].effort[level]);
      else if (level === 'standard') assert.deepEqual(api.strengthParams(p, level), {});
      else assert.throws(() => api.strengthParams(p, level), /不支持/);
      count++;
    }
    let request;
    global.fetch = async (url, init) => {
      request = { url, ...init };
      return new Response(JSON.stringify(spec.provider === 'anthropic'
        ? { type: 'message', content: [{ type: 'text', text: 'OK' }] }
        : { choices: [{ message: { content: 'OK' } }] }), { status: 200 });
    };
    await api.probe(p);
    assert.equal(request.redirect, 'error');
    assert.equal(JSON.parse(request.body).model, p.model); count++;
    assert.equal(request.url.endsWith(spec.provider === 'anthropic' ? '/v1/messages' : '/chat/completions'), true);
  }
  const p = profile(api.vendor('deepseek'));
  for (const key of ['', ' bad', 'bad\nkey', '中文']) {
    assert.throws(() => api.validate({ ...p, api_key: key }), /API Key/); count++;
  }
  for (const endpoint of ['http://example.test', 'https://user:pass@example.test', 'https://example.test?token=bad', 'https://example.test/v1/chat/completions']) {
    assert.throws(() => api.validate({ ...p, endpoint }), /地址|Base URL/); count++;
  }
  for (const [status, hint] of [[401, 'Key 验证失败'], [403, '权限'], [404, '模型 ID'], [429, '频率'], [400, '参数']]) {
    global.fetch = async () => new Response(JSON.stringify({ error: { message: fakeKey } }), { status });
    await assert.rejects(api.probe(p), error => error.message.includes(hint) && !error.message.includes(fakeKey)); count++;
  }
  global.fetch = async () => { throw new DOMException('timeout', 'TimeoutError'); };
  await assert.rejects(api.probe(p), /超时/); count++;
  global.fetch = async () => { throw new TypeError('network'); };
  await assert.rejects(api.probe(p), /CORS/); count++;
  const custom = { ...p, vendor_id: 'custom', endpoint: 'http://127.0.0.1:9999/v1', model: 'private-model' };
  assert.equal(api.validate(custom), custom); count++;
  assert.deepEqual(api.strengthParams(custom), {}); count++;
  console.log(`${count} adapter checks passed; no external API requests.`);
})().catch(error => { console.error(error); process.exitCode = 1; });
