import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { readFileSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { parseArgs, withServer } from '../../../scripts/record_demo.mjs';

const scene = 'S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4';
assert.equal(parseArgs([scene]).seconds, 8);
assert.equal(parseArgs([scene]).out, resolve(`dist/video/maris-demo-${scene}.mp4`));
assert.deepEqual(parseArgs(['--help']), { help: true });
assert.deepEqual(parseArgs([scene + '.SAFE', '--captions', '--seconds-per-step', '0.25', '--out', 'with space.mp4']), {
  scene, captions: true, seconds: 0.25, out: resolve('with space.mp4'),
});
for (const args of [[], ['../bad'], [scene, '--unknown'], [scene, '--out'], [scene, '--out', 'x.webm'],
  [scene, '--seconds-per-step', '0'], [scene, '--seconds-per-step', 'NaN'],
  [scene, '--seconds-per-step', 'Infinity'], [scene, '--captions', '--captions']]) {
  assert.throws(() => parseArgs(args));
}

const fixture = resolve('tests/fixtures/record_demo/server.mjs');
const base = { command: process.execPath, args: [fixture], timeout: 3000 };
const unrelated = createServer((req, res) => res.end('unrelated'));
unrelated.listen(0, '127.0.0.1');
await once(unrelated, 'listening');
const unrelatedPort = unrelated.address().port;
try {
  let pid;
  await withServer(async ({ child, port, url }) => {
    pid = child.pid;
    assert.notEqual(port, unrelatedPort);
    assert.equal(await (await fetch(`${url}/_stcore/health`)).text(), 'ok');
  }, base);
  assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });
  await assert.rejects(withServer(async () => { throw new Error('render failure'); }, base), /render failure/);
  await assert.rejects(withServer(async () => assert.fail('must not run'), {
    ...base, env: { ...process.env, FAKE_SERVER_MODE: 'exit' },
  }), /exited before readiness/);
  await assert.rejects(withServer(async () => assert.fail('must not run'), {
    ...base, command: '/missing/maris-streamlit',
  }), /ENOENT/);
  const pidFile = resolve(process.argv[2], 'unhealthy.pid');
  await assert.rejects(withServer(async () => assert.fail('must not run'), {
    ...base, timeout: 700,
    env: { ...process.env, FAKE_SERVER_MODE: 'unhealthy', FAKE_SERVER_PID: pidFile },
  }), /readiness timed out/);
  assert.ok(existsSync(pidFile));
  assert.throws(() => process.kill(Number(readFileSync(pidFile, 'utf8')), 0), { code: 'ESRCH' });
  const controller = new AbortController();
  await assert.rejects(withServer(async () => {
    controller.abort(new Error('interrupted'));
    controller.signal.throwIfAborted();
  }, { ...base, signal: controller.signal }), /interrupted/);
  assert.equal(await (await fetch(`http://127.0.0.1:${unrelatedPort}`)).text(), 'unrelated');
} finally {
  unrelated.closeAllConnections();
  await new Promise(ok => unrelated.close(ok));
}
console.log('argument and exact-PID lifecycle smoke passed');
