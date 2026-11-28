const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../src/yugan_agent/web/app.js'), 'utf8');
const start = source.indexOf('  const hydrateSession = async (id) => {');
assert.ok(start >= 0);
const definition = source.slice(start, source.indexOf('  function createNewSession()', start));

function harness() {
  let finish;
  const rendered = [];
  const context = {
    sessionSwitchRequest: 0,
    state: { session: 'first', busy: false },
    api: () => new Promise(resolve => { finish = resolve; }),
    renderChatHistory: snapshot => rendered.push(snapshot),
  };
  vm.createContext(context);
  const hydrate = vm.runInContext(`${definition}; hydrateSession`, context);
  return { context, rendered, hydrate, finish: value => finish(value) };
}

test('a completed history read renders the current idle conversation', async () => {
  const h = harness();
  const pending = h.hydrate('first');
  h.finish({ messages: ['saved answer'] });
  await pending;
  assert.deepEqual(h.rendered, [{ messages: ['saved answer'] }]);
});

for (const change of ['new turn', 'switched conversation', 'running task']) {
  test(`a late history response cannot replace ${change}`, async () => {
    const h = harness();
    const pending = h.hydrate('first');
    if (change === 'new turn') h.context.sessionSwitchRequest++;
    if (change === 'switched conversation') h.context.state.session = 'second';
    if (change === 'running task') h.context.state.busy = true;
    h.finish({ messages: [] });
    await pending;
    assert.deepEqual(h.rendered, []);
  });
}
