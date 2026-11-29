#!/usr/bin/env node
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { constants } from 'node:fs';
import { copyFile, lstat, mkdir, mkdtemp, rm, stat, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { setTimeout as delay } from 'node:timers/promises';

export const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
export const USAGE = 'Usage: scripts/record_demo.sh SCENE_ID [--app web|streamlit] [--out FILE.mp4] [--seconds-per-step 14] [--captions]';

export function parseArgs(args) {
  if (args.length === 1 && ['--help', '-h'].includes(args[0])) return { help: true };
  const [rawScene, ...flags] = args;
  const scene = rawScene?.replace(/\.SAFE$/, '');
  if (!/^S1[ABCD]_[A-Z0-9]{2}_[A-Z0-9_]{4}_[0-2][AS][SD][HV]_\d{8}T\d{6}_\d{8}T\d{6}_\d{6}_[0-9A-F]{6}_[0-9A-F]{4}$/.test(scene ?? '')) {
    throw new Error(`SCENE_ID must be an official Sentinel-1 product name.\n${USAGE}`);
  }
  const options = { scene, app: 'web', out: `dist/video/maris-demo-${scene}.mp4`, seconds: 14, captions: false };
  const seen = new Set();
  for (let i = 0; i < flags.length; i++) {
    const flag = flags[i];
    if (seen.has(flag)) throw new Error(`Repeated option: ${flag}`);
    seen.add(flag);
    if (flag === '--captions') options.captions = true;
    else if (['--out', '--seconds-per-step', '--app'].includes(flag)) {
      const value = flags[++i];
      if (!value || value.startsWith('--')) throw new Error(`Missing value for ${flag}`);
      if (flag === '--out') options.out = value;
      else if (flag === '--app') {
        if (!['web', 'streamlit'].includes(value)) throw new Error('--app must be web or streamlit');
        options.app = value;
      }
      else {
        options.seconds = Number(value);
        if (!Number.isFinite(options.seconds) || options.seconds <= 0) {
          throw new Error('--seconds-per-step must be a positive number');
        }
      }
    } else throw new Error(`Unknown option: ${flag}\n${USAGE}`);
  }
  if (!options.out.endsWith('.mp4')) throw new Error('--out must end in .mp4');
  options.out = resolve(options.out);
  return options;
}

export async function freePort() {
  const server = createServer();
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const { port } = server.address();
  await new Promise((ok, fail) => server.close(error => error ? fail(error) : ok()));
  return port;
}

export async function stopChild(child) {
  if (child.exitCode !== null || child.signalCode !== null || !child.pid) return;
  const exited = once(child, 'exit');
  child.kill('SIGTERM'); // Only this spawned process; never a name/pattern lookup.
  const timer = setTimeout(() => child.kill('SIGKILL'), 5000);
  try { await exited; } finally { clearTimeout(timer); }
}

export function serverLaunch(app, scene, port) {
  if (app === 'web') return {
    command: process.env.MARIS_PYTHON || 'python',
    args: ['scripts/serve_web.py', '--port', String(port)],
    health: '/api/scenes',
  };
  if (app !== 'streamlit') throw new Error('--app must be web or streamlit');
  return { command: 'streamlit', args: [
    'run', 'app.py', '--server.headless=true', '--server.address=127.0.0.1',
    `--server.port=${port}`, '--server.fileWatcherType=none', '--browser.gatherUsageStats=false',
    '--', '--demo', '--scene', scene,
  ], health: '/_stcore/health' };
}

export async function withServer(action, {
  app = 'web', command, args = [], scene, cwd = ROOT,
  env = { ...process.env, MARIS_DATA: process.env.MARIS_DATA || resolve(ROOT, 'data') },
  timeout = 30000, signal,
} = {}) {
  const port = await freePort();
  const url = `http://127.0.0.1:${port}`;
  const spec = serverLaunch(app, scene, port);
  const launch = args.length ? [...args, String(port)] : spec.args;
  signal?.throwIfAborted();
  const child = spawn(command || spec.command, launch, { cwd, env, stdio: ['ignore', 'pipe', 'pipe'] });
  let log = '', spawnError;
  child.on('error', error => { spawnError = error; });
  for (const stream of [child.stdout, child.stderr]) {
    stream.on('data', chunk => { log = (log + chunk).slice(-8000); });
  }
  const abort = () => { if (child.exitCode === null && !child.signalCode) child.kill('SIGTERM'); };
  signal?.addEventListener('abort', abort, { once: true });
  try {
    const deadline = Date.now() + timeout;
    while (true) {
      signal?.throwIfAborted();
      if (spawnError) throw spawnError;
      if (child.exitCode !== null || child.signalCode !== null) throw new Error(`App exited before readiness.\n${log}`);
      if (Date.now() >= deadline) throw new Error(`App readiness timed out.\n${log}`);
      try {
        const response = await fetch(`${url}${spec.health}`, { signal: AbortSignal.timeout(500) });
        const body = await response.text();
        if (response.ok && (app === 'web' ? Array.isArray(JSON.parse(body)) : body.trim() === 'ok')) break;
      } catch { /* The app may still be binding its port. */ }
      await delay(100, undefined, { signal });
    }
    const result = await action({ url, child, port });
    signal?.throwIfAborted();
    if (child.exitCode !== null || child.signalCode !== null) throw new Error(`App exited during recording.\n${log}`);
    return result;
  } finally {
    signal?.removeEventListener('abort', abort);
    await stopChild(child);
  }
}

// Read only visible app state; no cached evidence is loaded or modified here.
function readPageState() {
  const text = selector => [...document.querySelectorAll(selector)].map(node => node.innerText);
  const next = [...document.querySelectorAll('button')].find(node => node.innerText.trim() === 'Next');
  return {
    headings: text('h3'),
    messages: text('[data-testid="stAlert"], [data-testid="stException"]'),
    caption: document.querySelector('[data-testid="stCaptionContainer"]')?.innerText,
    running: document.querySelector('[data-testid="stApp"]')?.getAttribute('data-test-script-state') === 'running',
    nextDisabled: next?.disabled,
    imagesReady: [...document.images].every(image => image.complete && image.naturalWidth > 0),
  };
}

function checkErrors(state) {
  const error = state.messages.find(message => /Cannot read cached demo|Requested scene has no cached run|Cached evidence unavailable|Radar quicklook unavailable|Radar chip unavailable|Traceback|Error:/.test(message));
  if (error) throw new Error(`Demo failed to render: ${error}`);
}

async function scrollPage(page, bottom) {
  await page.evaluate(bottom => {
    const main = document.querySelector('[data-testid="stMain"]') || document.scrollingElement;
    main.scrollTo({ top: bottom ? main.scrollHeight : 0, behavior: bottom ? 'smooth' : 'instant' });
  }, bottom);
}

export async function waitForStage(page, step, { signal, timeout = 30000 } = {}) {
  const deadline = Date.now() + timeout;
  let last;
  do {
    signal?.throwIfAborted();
    last = await page.evaluate(readPageState);
    checkErrors(last);
    if (last.headings.some(heading => heading.startsWith(`${step} / 5 · `)) &&
        !last.running && last.imagesReady && last.caption && last.nextDisabled === (step === 5)) return last;
    await delay(100, undefined, { signal });
  } while (Date.now() < deadline);
  throw new Error(`Step ${step} did not render within ${timeout} ms: ${last?.headings.join(', ') || 'no stage heading'}`);
}

export async function recordSteps(page, seconds, { signal, started = performance.now(), timeout = 30000 } = {}) {
  const timeline = [];
  for (let step = 1; step <= 5; step++) {
    const state = await waitForStage(page, step, { signal, timeout });
    await scrollPage(page, false);
    if (step < 5) {
      // A stage header alone does not prove that its embedded offline map loaded.
      const map = page.frameLocator('iframe[title*="st_folium"]');
      await map.locator('.leaflet-container').waitFor({ state: 'visible', timeout });
      await map.locator('body').evaluate(async () => {
        await Promise.all([...document.images].map(image => image.decode()));
      });
    }
    const start = (performance.now() - started) / 1000;
    console.error(`Step ${step}/5: ${state.headings.find(heading => heading.startsWith(`${step} / 5`))}`);
    await delay(seconds * 500, undefined, { signal });
    // Tall evidence pages need both the heading and the lower map/card in frame.
    await scrollPage(page, true);
    await delay(seconds * 500, undefined, { signal });
    await waitForStage(page, step, { signal, timeout });
    timeline.push({ start, end: (performance.now() - started) / 1000, caption: state.caption });
    if (step < 5) await page.getByRole('button', { name: 'Next', exact: true }).click({ timeout });
  }
  return timeline;
}

function readWebState() {
  const message = document.querySelector('#message');
  return {
    step: document.querySelector('#step-number')?.textContent.trim(),
    title: document.querySelector('#step-title')?.textContent.trim(),
    message: message && !message.hidden ? message.textContent.trim() : '',
    nextDisabled: document.querySelector('#next')?.disabled,
    imagesReady: [...document.images].every(image => image.complete && image.naturalWidth > 0),
    mapReady: Boolean(document.querySelector('#map .leaflet-map-pane')),
    cards: document.querySelectorAll('.vessel-card').length,
    detailVisible: !document.querySelector('#detail')?.hidden,
  };
}

export async function waitForWebStage(page, step, { signal, timeout = 30000 } = {}) {
  const deadline = Date.now() + timeout;
  let last;
  do {
    signal?.throwIfAborted();
    last = await page.evaluate(readWebState);
    if (last.message && !last.message.startsWith('Loading cached scene')) {
      throw new Error(`Demo failed to render: ${last.message}`);
    }
    if (!last.message && last.step === `${step} / 5` && last.title && last.cards >= 2 &&
        last.mapReady && last.imagesReady && last.nextDisabled === (step === 5) &&
        last.detailVisible === (step === 5)) return last;
    await delay(100, undefined, { signal });
  } while (Date.now() < deadline);
  throw new Error(`Step ${step} did not render within ${timeout} ms: ${JSON.stringify(last)}`);
}

export async function recordWebSteps(page, seconds, { signal, started = performance.now(), timeout = 30000 } = {}) {
  const timeline = [];
  for (let step = 1; step <= 5; step++) {
    const state = await waitForWebStage(page, step, { signal, timeout });
    await scrollPage(page, false);
    const start = (performance.now() - started) / 1000;
    console.error(`Step ${step}/5: ${state.title}`);
    const selections = [];
    if (step < 4) {
      await delay(seconds * 500, undefined, { signal });
      await page.locator('.workspace').scrollIntoViewIfNeeded({ timeout });
      await delay(seconds * 500, undefined, { signal });
    } else {
      await delay(seconds * 1000 / 3, undefined, { signal });
      for (let index = 0; index < 2; index++) {
        signal?.throwIfAborted();
        const card = page.locator('.vessel-card').nth(index);
        const id = await card.getAttribute('data-ship-id');
        const heading = await card.locator('strong').innerText();
        await card.click({ timeout });
        // Prove that the real card changed the URL, selection, and visible detail.
        await page.waitForFunction(({ id, heading, detail }) =>
          document.querySelector('.vessel-card[aria-pressed="true"]')?.dataset.shipId === id &&
          new URL(location.href).searchParams.get('ship') === id &&
          (!detail || document.querySelector('#detail h2')?.textContent.startsWith(`${heading} · `)),
        { id, heading, detail: step === 5 }, { timeout });
        await waitForWebStage(page, step, { signal, timeout });
        await page.locator(step === 5 ? '#detail' : '.workspace').scrollIntoViewIfNeeded({ timeout });
        console.error(`Step ${step}/5: selected ${heading} (${id})`);
        selections.push(id);
        await delay(seconds * 1000 / 3, undefined, { signal });
      }
    }
    timeline.push({ start, end: (performance.now() - started) / 1000,
      caption: `${state.title.replace(/[.!?]+$/, '')}.`, selections });
    if (step < 5) await page.getByRole('button', { name: 'Next →', exact: true }).click({ timeout });
  }
  return timeline;
}

export async function recordBrowser(chromium, url, directory, seconds, signal, { app = 'web', scene } = {}) {
  const browser = await chromium.launch({ headless: true });
  const abort = () => { browser.close().catch(() => {}); };
  signal?.addEventListener('abort', abort, { once: true });
  let context;
  try {
    signal?.throwIfAborted();
    context = await browser.newContext({
      viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1, serviceWorkers: 'block',
      recordVideo: { dir: directory, size: { width: 1600, height: 900 } },
    });
    // Keep the recording offline even if a future app change adds a remote asset.
    await context.route('**/*', route => {
      const target = new URL(route.request().url());
      return target.origin === new URL(url).origin || ['data:', 'blob:'].includes(target.protocol)
        ? route.continue() : route.abort();
    });
    const started = performance.now();
    const page = await context.newPage();
    const video = page.video();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const target = new URL(url);
    if (app === 'web') {
      if (scene) target.searchParams.set('scene', scene);
      target.searchParams.set('step', '1');
    }
    await page.goto(target.href, { waitUntil: 'domcontentloaded', timeout: 30000 });
    const walk = app === 'web' ? recordWebSteps : recordSteps;
    const timeline = await walk(page, seconds, { signal, started });
    if (errors.length) throw new Error(`Browser error: ${errors.join('; ')}`);
    await context.close(); // Playwright finalizes the WebM only when the context closes.
    context = null;
    return { input: await video.path(), timeline };
  } finally {
    signal?.removeEventListener('abort', abort);
    try { if (context) await context.close(); } finally { await browser.close(); }
  }
}

export async function runCommand(command, args, { cwd, signal } = {}) {
  signal?.throwIfAborted();
  return await new Promise((ok, fail) => {
    const child = spawn(command, args, { cwd, signal, stdio: ['ignore', 'pipe', 'pipe'] });
    let stdout = '', stderr = '';
    child.stdout.on('data', chunk => { stdout = (stdout + chunk).slice(-64000); });
    child.stderr.on('data', chunk => { stderr = (stderr + chunk).slice(-16000); });
    child.on('error', fail);
    child.on('close', code => code === 0 ? ok({ stdout, stderr }) : fail(new Error(`${command} failed (${code}).\n${stderr}`)));
  });
}

function wrapCaption(caption) {
  const lines = [''];
  for (const word of caption.split(/\s+/)) {
    if ((lines.at(-1) + ' ' + word).trim().length > 100 && lines.at(-1)) lines.push(word);
    else lines[lines.length - 1] = (lines.at(-1) + ' ' + word).trim();
  }
  return lines.join('\n');
}

export async function encodeVideo(input, directory, timeline, captions, signal) {
  const filters = ['fps=25', 'scale=1600:900', 'setsar=1'];
  if (captions) {
    for (const [index, item] of timeline.entries()) {
      // Text files plus expansion=none protect punctuation, apostrophes and % signs.
      const name = `caption-${index + 1}.txt`;
      await writeFile(resolve(directory, name), wrapCaption(item.caption));
      filters.push(`drawtext=textfile=${name}:expansion=none:fontsize=28:fontcolor=white:box=1:boxcolor=black@0.8:boxborderw=14:x=(w-text_w)/2:y=h-text_h-32:enable='between(t,${item.start.toFixed(3)},${item.end.toFixed(3)})'`);
    }
  }
  const output = resolve(directory, 'encoded.mp4');
  const { stdout } = await runCommand(process.env.FFMPEG || 'ffmpeg', [
    '-hide_banner', '-loglevel', 'error', '-nostdin', '-n', '-i', input,
    '-an', '-vf', filters.join(','), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
    '-threads', '2', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-progress', 'pipe:1', output,
  ], { cwd: directory, signal });
  // The output has a fixed 25 fps. Progress timestamps omit buffered B-frames;
  // the final frame count gives the complete presentation duration.
  const frames = [...stdout.matchAll(/^frame=(\d+)$/gm)];
  const duration = Number(frames.at(-1)?.[1]) / 25;
  if (!duration || !(await stat(output)).size) throw new Error('ffmpeg produced an empty recording');
  return { output, duration };
}

export async function requireNewOutput(path) {
  try { await lstat(path); } catch (error) { if (error.code === 'ENOENT') return; throw error; }
  throw new Error(`Output already exists; choose a new --out path: ${path}`);
}

async function main(args) {
  const options = parseArgs(args);
  if (options.help) { console.log(USAGE); return; }
  await requireNewOutput(options.out);
  const require = createRequire(import.meta.url);
  const { chromium } = require(process.env.MARIS_PLAYWRIGHT || '/home/jorobg/Coding/nophyx/web/node_modules/playwright');
  const controller = new AbortController();
  const interrupt = signal => controller.abort(new Error(`Recording interrupted (${signal})`));
  const onInt = () => interrupt('SIGINT'), onTerm = () => interrupt('SIGTERM');
  process.once('SIGINT', onInt);
  process.once('SIGTERM', onTerm);
  let directory;
  try {
    await mkdir(dirname(options.out), { recursive: true });
    directory = await mkdtemp(resolve(dirname(options.out), '.maris-recording-'));
    const recording = await withServer(({ url }) => recordBrowser(chromium, url, directory, options.seconds, controller.signal, options), {
      app: options.app, scene: options.scene, signal: controller.signal,
    });
    // The server is already reaped before conversion starts.
    const { output, duration } = await encodeVideo(recording.input, directory, recording.timeline, options.captions, controller.signal);
    controller.signal.throwIfAborted();
    await copyFile(output, options.out, constants.COPYFILE_EXCL);
    console.log(`Output: ${options.out}\nDuration: ${duration.toFixed(2)} s\nSize: ${(await stat(options.out)).size} bytes`);
  } finally {
    process.removeListener('SIGINT', onInt);
    process.removeListener('SIGTERM', onTerm);
    if (directory) await rm(directory, { recursive: true, force: true });
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1; });
}
