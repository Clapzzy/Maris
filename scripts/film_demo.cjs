// Film a 55-second walkthrough of the map page (web/) for the demo video.
// Usage: node scripts/film_demo.cjs SCENE_ID OUT_DIR [BASE_URL]
// Writes OUT_DIR/raw.webm and OUT_DIR/offset.txt (seconds to trim from the start).
const { chromium } = require(process.env.MARIS_PLAYWRIGHT || 'playwright');
const fs = require('fs');
const path = require('path');

const [scene, outDir, base = 'http://localhost:8700'] = process.argv.slice(2);
if (!scene || !outDir) { console.error('usage: film_demo.cjs SCENE_ID OUT_DIR [BASE_URL]'); process.exit(2); }
const W = 1600, H = 900;
// Seconds per step; the sum is 55. No captions: the video shows the product only.
const PLAN = [
  { step: 1, secs: 6, caption: null },
  { step: 2, secs: 7, caption: null, click: 0 },
  { step: 3, secs: 8, caption: null },
  { step: 4, secs: 9, caption: null, click: 0 },
  { step: 5, secs: 7, caption: null },
  { step: 6, secs: 9, caption: null, click: 'Speed - 1.7 kn' },
  { step: 7, secs: 9, caption: null },
];

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function setCaption(page, text) {
  await page.evaluate(t => {
    let el = document.getElementById('film-caption');
    if (!el) {
      el = document.createElement('div');
      el.id = 'film-caption';
      Object.assign(el.style, {
        position: 'fixed', left: '50%', bottom: '96px', transform: 'translateX(-50%)', zIndex: 99999,
        background: 'rgba(33,33,33,0.86)', color: '#fff', font: '600 20px Inter, sans-serif',
        padding: '10px 18px', borderRadius: '6px', transition: 'opacity 300ms', pointerEvents: 'none',
        whiteSpace: 'nowrap', opacity: '0',
      });
      document.body.appendChild(el);
    }
    if (!t) { el.style.opacity = '0'; return; }
    el.textContent = t;
    requestAnimationFrame(() => { el.style.opacity = '1'; });
  }, text);
}

(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: W, height: H },
                                             recordVideo: { dir: outDir, size: { width: W, height: H } } });
  // Warm the tile and data cache on a page that is not kept.
  const warm = await context.newPage();
  for (const { step } of PLAN) { await warm.goto(`${base}/?scene=${scene}&step=${step}`); await sleep(1500); }
  await warm.close();

  const page = await context.newPage();
  const created = Date.now();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(`${base}/?scene=${scene}&step=1`);
  await page.waitForLoadState('networkidle');
  await sleep(1200);
  const offset = (Date.now() - created) / 1000;

  for (let i = 0; i < PLAN.length; i++) {
    const { step, secs, caption, click } = PLAN[i];
    const t0 = Date.now();
    if (i > 0) await page.getByRole('button', { name: /Next/ }).click();
    await setCaption(page, caption);
    if (click !== undefined) {
      await sleep(Math.min(2500, secs * 400));
      const card = typeof click === 'string' ? page.locator('.vessel-card', { hasText: click }).first()
                                             : page.locator('.vessel-card').nth(click);
      if (await card.count()) { await card.scrollIntoViewIfNeeded(); await card.click(); }
    }
    const left = secs * 1000 - (Date.now() - t0);
    if (left > 0) await sleep(left);
  }
  await sleep(600);
  const video = page.video();
  await page.close();
  const raw = path.join(outDir, 'raw.webm');
  await video.saveAs(raw);
  await context.close();
  await browser.close();
  fs.writeFileSync(path.join(outDir, 'offset.txt'), offset.toFixed(3));
  console.log(JSON.stringify({ raw, offset, errors }));
})();
