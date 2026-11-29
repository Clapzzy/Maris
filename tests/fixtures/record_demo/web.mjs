// Exercise the recorder against the actual map and three hand-labelled vessels.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { recordBrowser, waitForWebStage, withServer, runCommand } from '../../../scripts/record_demo.mjs';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.MARIS_PLAYWRIGHT || 'playwright');
const [data, directory] = process.argv.slice(2);
const options = { scene: 'fixture-scene', env: { ...process.env, MARIS_DATA: data } };
let pid;
const result = await withServer(async ({ url, child }) => {
  pid = child.pid;
  return recordBrowser(chromium, url, directory, 0.001, undefined, { scene: 'fixture-scene' });
}, options);
assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });
assert.deepEqual(result.timeline.map(item => item.caption), [
  'The radar scene.', 'Radar detections.', 'Compare with AIS.',
  'Infrastructure and risk.', 'Ship-to-ship transfer risk.', 'Draft for review.', 'Alerting.',
]);
assert.deepEqual(result.timeline.map(item => item.selections), [
  [], [], [], ['example-high', 'real-matched'], ['example-high', 'real-matched'],
  ['example-high', 'real-matched'], ['example-high', 'real-matched'],
]);
for (const [index, item] of result.timeline.entries()) {
  assert.ok(item.end > item.start);
  if (index) assert.ok(item.start >= result.timeline[index - 1].end);
}
const probe = JSON.parse((await runCommand('ffprobe', [
  '-v', 'error', '-show_streams', '-of', 'json', result.input,
])).stdout);
assert.equal(probe.streams[0].width, 1600);
assert.equal(probe.streams[0].height, 900);

// An explicit scene must not silently fall back to the first cached product.
await assert.rejects(withServer(async ({ url, child }) => {
  pid = child.pid;
  await recordBrowser(chromium, url, directory, 0.001, undefined, { scene: 'missing-scene' });
}, options), /The requested scene is not available/);
assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });

const ready = { step: '1 / 7', title: 'The radar scene', message: '', nextDisabled: false,
  imagesReady: true, mapReady: true, cards: 2, detailVisible: false };
for (const change of [{ imagesReady: false }, { mapReady: false }, { cards: 1 },
  { step: '2 / 7' }, { nextDisabled: true }, { detailVisible: true }]) {
  await assert.rejects(waitForWebStage({ evaluate: async () => ({ ...ready, ...change }) }, 1,
    { timeout: 1 }), /did not render/);
}
await assert.rejects(waitForWebStage({ evaluate: async () => ({ ...ready,
  message: 'Could not read cached file (500): ships.json' }) }, 1), /Demo failed to render/);
const controller = new AbortController();
controller.abort(new Error('cancelled'));
await assert.rejects(waitForWebStage({ evaluate: async () => ready }, 1,
  { signal: controller.signal }), /cancelled/);
console.log('Actual web recorder: seven Next stages, ranked selections, detail changes, captions, 1600×900 video and cleanup passed');
