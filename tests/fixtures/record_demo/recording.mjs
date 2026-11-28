// The five stages and captions are hand-written expectations, not app-derived.
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { recordSteps, waitForStage, encodeVideo, runCommand, requireNewOutput } from '../../../scripts/record_demo.mjs';

const fixture = JSON.parse(await readFile(new URL('./stages.json', import.meta.url)));
class FakePage {
  step = 1;
  clicks = 0;
  maps = 0;
  scrolls = [];
  messages = [];
  async evaluate(callback, bottom) {
    if (typeof bottom === 'boolean') { this.scrolls.push(bottom); return; }
    return { headings: [fixture.headings[this.step - 1]], messages: this.messages,
      caption: fixture.captions[this.step - 1], running: false, imagesReady: true,
      nextDisabled: this.step === 5 };
  }
  frameLocator(selector) {
    assert.equal(selector, 'iframe[title*="st_folium"]');
    assert.ok(this.step < 5);
    this.maps++;
    return { locator: selector => ({
      waitFor: async () => assert.equal(selector, '.leaflet-container'),
      evaluate: async () => assert.equal(selector, 'body'),
    }) };
  }
  getByRole(role, options) {
    assert.equal(role, 'button');
    assert.deepEqual(options, { name: 'Next', exact: true });
    return { click: async () => {
      assert.ok(this.step < 5, 'must never click Next at the last stage');
      this.step++; this.clicks++;
    } };
  }
}

const page = new FakePage();
const timeline = await recordSteps(page, 0.001);
assert.equal(page.clicks, 4);
assert.equal(page.maps, 4);
assert.deepEqual(page.scrolls, [false, true, false, true, false, true, false, true, false, true]);
assert.deepEqual(timeline.map(item => item.caption), fixture.captions);
for (let index = 0; index < timeline.length; index++) {
  assert.ok(timeline[index].end > timeline[index].start);
  if (index) assert.ok(timeline[index].start >= timeline[index - 1].end);
}
for (const error of fixture.render_errors) {
  const failed = new FakePage();
  failed.messages = [error];
  await assert.rejects(recordSteps(failed, 0.001), /Demo failed to render/);
  assert.equal(failed.clicks, 0);
}
// A successful previous heading cannot satisfy the next stage.
await assert.rejects(waitForStage(new FakePage(), 2, { timeout: 1 }), /Step 2 did not render/);
const controller = new AbortController();
controller.abort(new Error('cancelled'));
await assert.rejects(recordSteps(new FakePage(), 1, { signal: controller.signal }), /cancelled/);
await assert.rejects(runCommand(process.execPath, ['-e', 'process.exit(9)']), /failed \(9\)/);

// A 0.4-second black source is enough to verify the actual H.264/caption path.
const directory = process.argv[2];
const input = resolve(directory, 'tiny.webm');
await runCommand('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
  'color=c=black:s=16x16:r=25:d=0.4', '-c:v', 'libvpx', '-threads', '1', input]);
const caption = fixture.captions[0];
const result = await encodeVideo(input, directory, [{ start: 0, end: 0.4, caption }], true);
assert.ok(Math.abs(result.duration - 0.4) < 0.05);
assert.equal(await readFile(resolve(directory, 'caption-1.txt'), 'utf8'), caption);
const probe = await runCommand('ffprobe', ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', result.output]);
const metadata = JSON.parse(probe.stdout);
assert.equal(metadata.streams.length, 1);
assert.equal(metadata.streams[0].codec_name, 'h264');
assert.equal(metadata.streams[0].pix_fmt, 'yuv420p');
assert.equal(metadata.streams[0].width, 1920);
assert.equal(metadata.streams[0].height, 1080);
assert.ok(Math.abs(Number(metadata.format.duration) - 0.4) < 0.05);
await assert.rejects(requireNewOutput(result.output), /Output already exists/);
await requireNewOutput(resolve(directory, 'new.mp4'));
const preserved = resolve(directory, 'keep.mp4');
await writeFile(preserved, 'existing backup');
await assert.rejects(requireNewOutput(preserved), /Output already exists/);
assert.equal(await readFile(preserved, 'utf8'), 'existing backup');
console.log('five stages, render failures and real H.264/caption encoding passed');
