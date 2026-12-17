#!/usr/bin/env node
/**
 * Playwright UI screenshot + cursor-coordinate capture helper.
 *
 * Plan mode:
 *   node scripts/capture_ui.mjs --plan projects/acme/capture-plan.json
 * Single-shot mode:
 *   node scripts/capture_ui.mjs --url http://localhost:3000/login --name 01-login-empty \
 *     --selector "button[type=submit]" --key login_btn --out assets/screens
 *
 * Coordinates are stored as percentages of the viewport screenshot, matching what
 * engine/03_stage_hybrid_c.html expects: {x, y, w, h, cx, cy}.
 */
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';

function parseArgs(argv) {
  const args = { _: [] };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--headed') { args.headed = true; continue; }
    if (a.startsWith('--')) {
      const key = a.slice(2).replace(/-/g, '_');
      const next = argv[i + 1];
      if (next === undefined || next.startsWith('--')) {
        args[key] = true;
      } else {
        args[key] = next;
        i++;
      }
    } else {
      args._.push(a);
    }
  }
  return args;
}

function resolveUrl(baseUrl, target) {
  if (!target) return baseUrl || 'about:blank';
  if (/^(https?:|file:|data:|about:)/i.test(target)) return target;
  if (fs.existsSync(target)) return pathToFileURL(path.resolve(target)).href;
  if (!baseUrl) throw new Error(`Shot URL "${target}" is relative but no base_url was provided`);
  const base = baseUrl.endsWith('/') ? baseUrl : baseUrl + '/';
  return new URL(target, base).href;
}

function slug(s) {
  return String(s || 'shot')
    .trim()
    .replace(/[^A-Za-z0-9._-]+/g, '-')
    .replace(/^-+|-+$/g, '') || 'shot';
}

function viewportOf(plan, args) {
  const width = Number(args.width || plan.viewport?.width || 1440);
  const height = Number(args.height || plan.viewport?.height || 900);
  if (!Number.isFinite(width) || !Number.isFinite(height) || width < 100 || height < 100) {
    throw new Error(`Invalid viewport ${width}x${height}`);
  }
  return { width: Math.round(width), height: Math.round(height) };
}

async function waitIfNeeded(page, spec) {
  if (!spec) return;
  if (typeof spec === 'number') {
    await page.waitForTimeout(spec);
    return;
  }
  if (typeof spec === 'string') {
    await page.locator(spec).first().waitFor({ state: 'visible', timeout: 30000 });
    return;
  }
  if (spec.selector) {
    await page.locator(spec.selector).first().waitFor({
      state: spec.state || 'visible',
      timeout: Number(spec.timeout || 30000),
    });
  }
  if (spec.ms) await page.waitForTimeout(Number(spec.ms));
}

async function runAction(page, action, baseUrl) {
  const timeout = Number(action.timeout || 30000);
  switch (action.type) {
    case 'goto':
      await page.goto(resolveUrl(baseUrl, action.url), {
        waitUntil: action.wait_until || 'load',
        timeout,
      });
      break;
    case 'click':
      await page.locator(action.selector).first().click({ timeout });
      break;
    case 'fill':
      await page.locator(action.selector).first().fill(String(action.value ?? ''), { timeout });
      break;
    case 'type':
      await page.locator(action.selector).first().pressSequentially(String(action.value ?? ''), {
        delay: Number(action.delay_ms || 25),
        timeout,
      });
      break;
    case 'press':
      await page.locator(action.selector).first().press(action.key || 'Enter', { timeout });
      break;
    case 'hover':
      await page.locator(action.selector).first().hover({ timeout });
      break;
    case 'scroll':
      if (action.selector) {
        await page.locator(action.selector).first().scrollIntoViewIfNeeded({ timeout });
      } else {
        await page.mouse.wheel(0, Number(action.y ?? 800));
      }
      break;
    case 'wait_for':
      await page.locator(action.selector).first().waitFor({
        state: action.state || 'visible',
        timeout,
      });
      break;
    case 'wait':
      await page.waitForTimeout(Number(action.ms || 500));
      break;
    case 'eval': {
      const result = await page.evaluate(action.script);
      if (action.log) console.log(`  [eval] ${JSON.stringify(result)}`);
      break;
    }
    case 'set_viewport':
      await page.setViewportSize({
        width: Math.round(Number(action.width)),
        height: Math.round(Number(action.height)),
      });
      break;
    default:
      throw new Error(`Unknown capture action type: ${JSON.stringify(action.type)}`);
  }
  if (action.wait_after_ms) await page.waitForTimeout(Number(action.wait_after_ms));
}

async function measureCoords(page, coordSpecs, viewport) {
  const out = {};
  for (const [key, raw] of Object.entries(coordSpecs || {})) {
    const spec = typeof raw === 'string' ? { selector: raw } : raw || {};
    if (!spec.selector) throw new Error(`Coords key "${key}" needs a selector`);
    const loc = page.locator(spec.selector).first();
    await loc.waitFor({ state: 'visible', timeout: Number(spec.timeout || 15000) });
    const box = await loc.boundingBox();
    if (!box) throw new Error(`Coords key "${key}" selector "${spec.selector}" has no bounding box`);
    const dx = Number(spec.dx || 0);
    const dy = Number(spec.dy || 0);
    const dw = Number(spec.dw || 0);
    const dh = Number(spec.dh || 0);
    const left = Math.max(0, box.x + dx);
    const top = Math.max(0, box.y + dy);
    const width = Math.max(1, Math.min(viewport.width - left, box.width + dw));
    const height = Math.max(1, Math.min(viewport.height - top, box.height + dh));
    const x = +((left / viewport.width) * 100).toFixed(2);
    const y = +((top / viewport.height) * 100).toFixed(2);
    const w = +((width / viewport.width) * 100).toFixed(2);
    const h = +((height / viewport.height) * 100).toFixed(2);
    out[key] = {
      x,
      y,
      w,
      h,
      cx: +(x + w / 2).toFixed(2),
      cy: +(y + h / 2).toFixed(2),
    };
  }
  return out;
}

const args = parseArgs(process.argv);
let plan;
let planDir = process.cwd();

if (args.plan) {
  const planPath = path.resolve(args.plan);
  planDir = path.dirname(planPath);
  plan = JSON.parse(fs.readFileSync(planPath, 'utf-8'));
} else if (args.url) {
  const coordKey = args.key || 'target';
  plan = {
    base_url: null,
    viewport: { width: Number(args.width || 1440), height: Number(args.height || 900) },
    output_dir: 'assets/screens',
    coords_file: 'assets/screens/coords.json',
    shots: [{
      name: args.name || '01-screen',
      url: args.url,
      wait_for: args.wait_for ? { selector: args.wait_for } : undefined,
      selector: args.selector || null,
      key: coordKey,
      actions: [],
    }],
  };
} else {
  console.error('Usage:\n  node scripts/capture_ui.mjs --plan <capture-plan.json>\n  node scripts/capture_ui.mjs --url <url> [--name 01-screen] [--selector <css>] [--key <coord-key>] [--out <dir>]');
  process.exit(2);
}

const outDir = path.resolve(planDir, args.out || plan.output_dir || 'assets/screens');
const coordsPath = path.resolve(planDir, args.coords || plan.coords_file || path.join(plan.output_dir || 'assets/screens', 'coords.json'));
const viewport = viewportOf(plan, args);
const shots = plan.shots || [];
if (!shots.length) {
  console.error('Capture plan has no shots');
  process.exit(2);
}

fs.mkdirSync(outDir, { recursive: true });
fs.mkdirSync(path.dirname(coordsPath), { recursive: true });
let coordsAll = {};
if (fs.existsSync(coordsPath)) {
  try {
    coordsAll = JSON.parse(fs.readFileSync(coordsPath, 'utf-8'));
  } catch {
    coordsAll = {};
  }
}

const launchOptions = { headless: !args.headed };
if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH) launchOptions.executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const browser = await chromium.launch(launchOptions);
const context = await browser.newContext({
  viewport,
  deviceScaleFactor: Number(plan.device_scale_factor || 1),
});
const page = await context.newPage();
page.setDefaultTimeout(30000);
page.on('pageerror', (err) => console.error(`[pageerror] ${err.message}`));
page.on('dialog', (dialog) => dialog.accept().catch(() => {}));

let failed = false;
try {
  for (let i = 0; i < shots.length; i++) {
    const shot = shots[i];
    if (shot.viewport) {
      await page.setViewportSize({
        width: Math.round(Number(shot.viewport.width)),
        height: Math.round(Number(shot.viewport.height)),
      });
    }
    const shotViewport = page.viewportSize() || viewport;
    if (shot.url) {
      await page.goto(resolveUrl(plan.base_url, shot.url), {
        waitUntil: shot.wait_until || 'load',
        timeout: Number(shot.timeout || 45000),
      });
    }
    await waitIfNeeded(page, shot.wait_for);
    for (const action of shot.actions || []) {
      await runAction(page, action, plan.base_url);
    }
    if (shot.selector) {
      await page.locator(shot.selector).first().waitFor({ state: 'visible', timeout: 30000 });
    }
    if (shot.wait_ms) await page.waitForTimeout(Number(shot.wait_ms));

    const fileName = shot.file || `${slug(shot.name || `shot-${String(i + 1).padStart(2, '0')}`)}.png`;
    const shotPath = path.join(outDir, fileName);
    await page.screenshot({ path: shotPath, fullPage: !!shot.full_page });
    console.log(`[CAPTURE] ${shotPath} (${shotViewport.width}x${shotViewport.height})`);

    const coordSpecs = { ...(shot.coords || {}) };
    if (shot.selector) coordSpecs[shot.key || 'target'] = shot.selector;
    if (Object.keys(coordSpecs).length) {
      const measured = await measureCoords(page, coordSpecs, shotViewport);
      Object.assign(coordsAll, measured);
      console.log(`  [coords] ${Object.entries(measured).map(([k, v]) => `${k}=(${v.cx}%,${v.cy}%)`).join(', ')}`);
    }
  }
  fs.writeFileSync(coordsPath, JSON.stringify(coordsAll, null, 2) + '\n', 'utf-8');
  console.log(`[CAPTURE DONE] ${shots.length} screenshot(s) -> ${outDir}`);
  console.log(`[COORDS DONE] ${Object.keys(coordsAll).length} key(s) -> ${coordsPath}`);
} catch (err) {
  failed = true;
  console.error(`[CAPTURE FAILED] ${err && err.message ? err.message : err}`);
} finally {
  await context.close().catch(() => {});
  await browser.close().catch(() => {});
}
process.exit(failed ? 1 : 0);
