import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {readFileSync, mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.MARIS_PLAYWRIGHT || '/home/jorobg/Coding/nophyx/web/node_modules/playwright');
const [data, output, mode = 'fixture'] = process.argv.slice(2);
mkdirSync(output, {recursive: true});
const browser = await chromium.launch({headless: true});
const bridge = spawn(process.env.MARIS_PYTHON || 'python3', ['tests/fixtures/web/bridge.py', data], {stdio: ['pipe', 'pipe', 'inherit']});
const pending = new Map(); let serial = 0;
createInterface({input: bridge.stdout}).on('line', line => {
  const reply = JSON.parse(line); pending.get(reply.id)?.(reply); pending.delete(reply.id);
});
const request = path => new Promise(ok => {
  const id = serial++; pending.set(id, ok); bridge.stdin.write(JSON.stringify({id, path}) + '\n');
});
const errors = [];
try {
  const context = await browser.newContext({viewport: {width: 1440, height: 1050}, serviceWorkers: 'block'});
  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    assert.equal(url.origin, 'http://maris.local', `External request: ${url}`);
    const reply = await request(url.pathname + url.search);
    await route.fulfill({status: reply.status, contentType: reply.contentType, body: Buffer.from(reply.body, 'base64')});
  });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => {if (message.type() === 'error') errors.push(message.text());});
  page.on('requestfailed', req => errors.push(`${req.url()}: ${req.failure()?.errorText}`));
  if (mode === 'real') {
    const catalogue = JSON.parse(Buffer.from((await request('/api/scenes')).body, 'base64'));
    const scenes = ['A1F4', '0FF7'].map(suffix => {
      const scene = catalogue.find(scene => scene.scene_id.endsWith(suffix));
      assert.ok(scene, `Missing demo scene ${suffix}`); return scene.scene_id;
    });
    for (const scene of scenes) {
      const doc = JSON.parse(readFileSync(resolve(data, 'runs', scene, 'ships.json'), 'utf8'));
      await page.goto(`http://maris.local/?scene=${scene}&step=1`);
      await page.waitForSelector('.vessel-card');
      assert.equal(await page.locator('#scene-picker option').count(), catalogue.length);
      assert.match(await page.locator('#provenance').innerText(), new RegExp(scene));
      for (let step = 1; step <= 5; step++) {
        assert.equal(await page.locator('#step-number').innerText(), `${step} / 5`);
        assert.equal(await page.locator('.vessel-card').count(), doc.ships.length);
        assert.equal(await page.locator('.ship-dot').count(), doc.ships.length);
        if (step === 4) {
          assert.deepEqual(await page.locator('.stat strong').allTextContents(), ['low', 'medium', 'high'].map(level => String(doc.counts[level])));
          assert.equal(await page.locator('.distance-line').count(), doc.ships.filter(ship => ship.nearest_infrastructure?.line).length);
        }
        if (step === 5) {
          assert.equal(await page.locator('#detail').isVisible(), true);
          assert.doesNotMatch(await page.locator('#detail').innerText(), /configured threshold/);
          if (await page.locator('.chip').count()) await page.waitForFunction(() => document.querySelector('.chip').complete && document.querySelector('.chip').naturalWidth > 0);
        }
        await page.waitForLoadState('networkidle');
        await page.screenshot({path: resolve(output, `${scene.slice(-4)}-step-${step}.png`), fullPage: true});
        if (step < 5) await page.locator('#next').click();
      }
      await page.locator('.vessel-card').nth(1).click();
      assert.equal(new URL(page.url()).searchParams.get('ship'), await page.locator('.vessel-card').nth(1).getAttribute('data-ship-id'));
      await page.reload(); await page.waitForSelector('.vessel-card');
      assert.equal(await page.locator('#step-number').innerText(), '5 / 5');
      assert.match(await page.locator('#detail').innerText(), /Why it ranks #2/);
      console.log(`${scene.slice(-4)}: ${doc.ships.length} cards; all five steps, data counts, distance lines, chip and reload passed`);
    }
    await page.locator('#scene-picker').selectOption(scenes[0]);
    await page.waitForFunction(() => document.querySelector('#step-number').textContent === '1 / 5');
    assert.equal(await page.locator('.vessel-card').count(), JSON.parse(readFileSync(resolve(data, 'runs', scenes[0], 'ships.json'))).ships.length);
  } else if (mode === 'edge') {
    await page.goto('http://maris.local/?scene=fixture-scene&step=99&ship=2');
    await page.waitForSelector('.vessel-card');
    assert.equal(await page.locator('#step-number').innerText(), '5 / 5');
    assert.equal(await page.evaluate(() => window.scrollY), 0);
    assert.equal(await page.locator('[aria-pressed="true"]').getAttribute('data-ship-id'), 'real-matched');
    assert.match(await page.locator('.vessel-card').nth(1).innerText(), /Test cable · not available/);
    assert.equal(await page.locator('.vessel-card script').count(), 0);
    assert.match(await page.locator('.vessel-card').nth(1).innerText(), /<script>/);
    await page.waitForFunction(() => document.querySelector('.chip')?.naturalWidth === 230);
    await page.locator('#back').click();
    assert.equal(await page.locator('#step-number').innerText(), '4 / 5');
    await page.goBack();
    assert.equal(await page.locator('#step-number').innerText(), '5 / 5');
    await page.goto('http://maris.local/?scene=empty&step=5');
    await page.waitForFunction(() => document.querySelector('#message').textContent.includes('No vessel cards'));
    assert.equal(await page.locator('.vessel-card').count(), 0);
    assert.match(await page.locator('#detail').innerText(), /not available/);
    await page.goto('http://maris.local/?scene=unavailable');
    await page.getByText('The requested scene is not available. Choose a cached scene above.').waitFor();
    await page.locator('#scene-picker').selectOption('fixture-scene');
    await page.waitForSelector('.vessel-card');
    assert.equal(await page.locator('#step-number').innerText(), '1 / 5');
  } else {
  await page.goto('http://maris.local/?scene=fixture-scene&step=4');
  await page.waitForSelector('.vessel-card');
  assert.equal(await page.locator('.vessel-card').count(), 3);
  assert.deepEqual(await page.locator('.vessel-card').evaluateAll(cards => cards.map(card => card.dataset.shipId)),
    ['example-high', 'real-matched', 'real-no-coverage']);
  assert.deepEqual(await page.locator('.stat strong').allTextContents(), ['1', '1', '0']);
  assert.equal(await page.locator('.distance-line').count(), 2);
  assert.match(await page.locator('#route-note').innerText(), /Test cable/);
  assert.equal(await page.locator('body').getByText('example', {exact: true}).count(), 0);
  assert.match(await page.locator('[data-ship-id="real-matched"].vessel-card').innerText(), /TEST VESSEL · 1.5 kn/);
  assert.match(await page.locator('[data-ship-id="real-matched"].vessel-card').innerText(), /140 m/);
  assert.match(await page.locator('[data-ship-id="real-no-coverage"].vessel-card').innerText(), /No AIS coverage/);
  await page.locator('#next').click();
  assert.match(await page.locator('#detail').innerText(), /Why it ranks first/);
  assert.match(await page.locator('#detail').innerText(), /8 points/);
  await page.locator('[data-ship-id="real-matched"].vessel-card').click();
  assert.match(await page.locator('#detail').innerText(), /Why it ranks #2/);
  const center = await page.evaluate(() => ({lat: map.getCenter().lat, lng: map.getCenter().lng}));
  assert.ok(Math.abs(center.lat - 42.2) < .001 && Math.abs(center.lng - 27.5) < .001, JSON.stringify(center));
  await page.waitForFunction(() => document.querySelector('.chip')?.naturalWidth === 3);
  await page.locator('[data-ship-id="real-no-coverage"].ship-dot').dispatchEvent('click');
  assert.match(await page.locator('#detail').innerText(), /not available/);
  assert.equal(new URL(page.url()).searchParams.get('ship'), 'real-no-coverage');
  await page.reload(); await page.waitForSelector('.vessel-card');
  assert.equal(await page.locator('[aria-pressed="true"]').getAttribute('data-ship-id'), 'real-no-coverage');
  for (let step = 1; step <= 5; step++) {
    await page.getByRole('button', {name: new RegExp(`^Step ${step}:`)}).click();
    assert.equal(await page.locator('#step-number').innerText(), `${step} / 5`);
  }
  await page.screenshot({path: resolve(output, 'fixture-detail.png'), fullPage: true});
  if (mode === 'cached') {
    assert.match(await page.locator('#basemap-credit').innerText(), /Fixture author/);
    assert.match(await page.locator('#basemap-note').innerText(), /2016/);
    assert.ok(await page.locator('.leaflet-tile-loaded').count() > 0);
  }
  console.log('Fixture: ranking, real-only counts, distances, AIS, detail, chips, selection and deep links passed');
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close(); bridge.stdin.end();
}
