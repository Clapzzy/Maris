import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { readFileSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { parseArgs, serverLaunch, withServer } from '../../../scripts/record_demo.mjs';

const scene = 'S1C_IW_GRDH_1SDV_20261128T042115_20261128T042140_010532_0150E8_A1F4';
assert.equal(parseArgs([scene]).seconds, 14);
assert.equal(parseArgs([scene]).app, 'web');
assert.equal(parseArgs([scene, '--app', 'streamlit']).app, 'streamlit');
assert.equal(parseArgs([scene]).out, resolve(`dist/video/maris-demo-${scene}.mp4`));
assert.deepEqual(parseArgs(['--help']), { help: true });
assert.deepEqual(parseArgs([scene + '.SAFE', '--captions', '--seconds-per-step', '0.25', '--out', 'with space.mp4']), {
  scene, app: 'web', captions: true, seconds: 0.25, out: resolve('with space.mp4'),
});
for (const args of [[], ['../bad'], [scene, '--unknown'], [scene, '--out'], [scene, '--out', 'x.webm'],
  [scene, '--seconds-per-step', '0'], [scene, '--seconds-per-step', 'NaN'],
  [scene, '--seconds-per-step', 'Infinity'], [scene, '--captions', '--captions'],
  [scene, '--app'], [scene, '--app', 'other']]) {
  assert.throws(() => parseArgs(args));
}
assert.deepEqual(serverLaunch('web', scene, 1234), {
  command: process.env.MARIS_PYTHON || 'python',
  args: ['scripts/serve_web.py', '--port', '1234'], health: '/api/scenes',
});
assert.deepEqual(serverLaunch('streamlit', scene, 1234), {
  command: 'streamlit', args: ['run', 'app.py', '--server.headless=true',
    '--server.address=127.0.0.1', '--server.port=1234', '--server.fileWatcherType=none',
    '--browser.gatherUsageStats=false', '--', '--demo', '--scene', scene], health: '/_stcore/health',
});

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
    assert.deepEqual(await (await fetch(`${url}/api/scenes`)).json(), []);
    assert.equal(await (await fetch(`${url}/data-root`)).text(), '/tiny/cached/data');
  }, { ...base, env: { ...process.env, MARIS_DATA: '/tiny/cached/data' } });
  assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });
  await withServer(async ({ url }) => {
    assert.equal(await (await fetch(`${url}/_stcore/health`)).text(), 'ok');
  }, { ...base, app: 'streamlit' });
  await assert.rejects(withServer(async ({ child }) => {
    pid = child.pid; throw new Error('render failure');
  }, base), /render failure/);
  assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });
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
  await assert.rejects(withServer(async ({ child }) => {
    pid = child.pid;
    controller.abort(new Error('interrupted'));
    controller.signal.throwIfAborted();
  }, { ...base, signal: controller.signal }), /interrupted/);
  assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });
  assert.equal(await (await fetch(`http://127.0.0.1:${unrelatedPort}`)).text(), 'unrelated');
} finally {
  unrelated.closeAllConnections();
  await new Promise(ok => unrelated.close(ok));
}
console.log('argument and exact-PID lifecycle smoke passed');
