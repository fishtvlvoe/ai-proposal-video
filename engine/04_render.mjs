#!/usr/bin/env node
/**
 * Station 04 — Generic Deterministic 30fps Renderer (`04_render.mjs`).
 * Reads video-spec.json + work/audio/timeline.json + work/broll-manifest.json + coords.json,
 * drives 03_stage_hybrid_c.html frame-by-frame in headless Chromium, and pipes to ffmpeg.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright-core';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const STAGE_URL = 'file://' + path.join(__dirname, '03_stage_hybrid_c.html');

function parseArgs(argv) {
  const out = {};
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === '--spec' && argv[i + 1]) out.spec = argv[++i];
    else if (argv[i] === '--out' && argv[i + 1]) out.out = argv[++i];
  }
  if (!out.spec) {
    console.error('Usage: node 04_render.mjs --spec <path/to/video-spec.json> [--out <raw.mp4>]');
    process.exit(2);
  }
  return out;
}

function resolvePath(baseDir, p) {
  if (!p) return null;
  return path.isAbsolute(p) ? p : path.resolve(baseDir, p);
}

function listJpgs(dir, maxFrames = null) {
  if (!dir || !fs.existsSync(dir)) return [];
  const all = fs.readdirSync(dir).filter(f => f.endsWith('.jpg')).sort().map(f => path.join(dir, f));
  return maxFrames ? all.slice(0, maxFrames) : all;
}

function pickPingPong(frames, idx) {
  const n = frames.length;
  if (n === 0) return null;
  if (n === 1) return 'file://' + frames[0];
  const cycle = 2 * (n - 1);
  const m = idx % cycle;
  const k = m < n ? m : cycle - m;
  return 'file://' + frames[k];
}

function buildScreenMap(screensDir) {
  const map = {};
  if (!screensDir || !fs.existsSync(screensDir)) return map;
  for (const f of fs.readdirSync(screensDir).sort()) {
    if (!/\.(png|jpg|jpeg|webp)$/i.test(f)) continue;
    const fullUrl = 'file://' + path.join(screensDir, f);
    const stem = path.parse(f).name;
    map[stem] = fullUrl;
    const numMatch = f.match(/^(\d+)/);
    if (numMatch) map[numMatch[1]] = fullUrl;
  }
  return map;
}

const args = parseArgs(process.argv);
const specPath = path.resolve(args.spec);
const projectDir = path.dirname(specPath);
const spec = JSON.parse(fs.readFileSync(specPath, 'utf-8'));

const timelinePath = path.join(projectDir, 'work', 'audio', 'timeline.json');
const audioPath = path.join(projectDir, 'work', 'audio', 'voiceover-full.wav');
const manifestPath = path.join(projectDir, 'work', 'broll-manifest.json');
const coordsPath = resolvePath(projectDir, spec.assets.coords_file);
const screensDir = resolvePath(projectDir, spec.assets.screens_dir);
const narratorPath = resolvePath(projectDir, spec.assets.narrator_image);
const outMp4 = args.out ? path.resolve(args.out) : path.join(projectDir, 'work', 'raw-video.mp4');

const timeline = JSON.parse(fs.readFileSync(timelinePath, 'utf-8'));
const coords = fs.existsSync(coordsPath) ? JSON.parse(fs.readFileSync(coordsPath, 'utf-8')) : {};
const manifest = fs.existsSync(manifestPath) ? JSON.parse(fs.readFileSync(manifestPath, 'utf-8')) : {};

// Hard Gate 4 SSOT verification before rendering a single frame
if (!timeline.ssot_verified || !Array.isArray(timeline.sub_cues)) {
  throw new Error('timeline.json missing ssot_verified sub_cues');
}
for (const c of timeline.sub_cues) {
  if (c.subtitle !== c.text) throw new Error(`SSOT mismatch on ${c.id}`);
}

const openCfg = spec.gflow?.opening_shot || {};
const lapCfg = spec.gflow?.laptop_shot || {};
const shot1Frames = listJpgs(manifest.opening_shot?.frames_dir || resolvePath(projectDir, openCfg.frames_dir), openCfg.max_frames || null);
const shot2Frames = listJpgs(manifest.laptop_shot?.frames_dir || resolvePath(projectDir, lapCfg.frames_dir));
const screenSlot = manifest.laptop_shot?.screen_slot || lapCfg.screen_slot || { left: 583, top: 296, width: 754, height: 472 };
const screenMap = buildScreenMap(screensDir);

const { fps, total_frames: totalFrames, total_duration: totalDuration, envelope } = timeline;
const segMap = Object.fromEntries(timeline.segments.map(s => [s.id, s]));
const chLap = spec.chapters.find(c => c.type === 'laptop_intro');
const chClose = spec.chapters.find(c => c.type === 'closing_cta');
const laptopInT = chLap ? segMap[chLap.segments[0].id].start - 0.30 : 0;
const zoomEndT = (chLap && chLap.segments[1]) ? segMap[chLap.segments[1].id].start + 1.20 : laptopInT + 7.0;
const closeInT = chClose ? segMap[chClose.segments[0].id].start - 0.80 : 9999;
const laptopStartF = Math.max(0, Math.floor(laptopInT * fps));

console.log(`[RENDER] ${spec.project_slug} | ${totalFrames} frames @ ${fps}fps (${totalDuration.toFixed(2)}s) | screens=${Object.keys(screenMap).length} -> ${outMp4}`);

const ffArgs = [
  '-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-r', String(fps), '-i', '-',
  '-i', audioPath,
  '-vf', 'format=yuv420p', '-c:v', 'libx264', '-preset', 'medium', '-crf', '18',
  '-pix_fmt', 'yuv420p', '-color_range', 'tv',
  '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
  '-movflags', '+faststart', '-shortest',
  outMp4,
];
const ffmpeg = spawn('ffmpeg', ffArgs, { stdio: ['pipe', 'ignore', 'pipe'] });
let ffErr = '';
ffmpeg.stderr.on('data', d => { ffErr += d.toString(); });

const launchOptions = { headless: true, args: ['--font-render-hinting=none', '--disable-gpu-sandbox'] };
if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH) launchOptions.executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const browser = await chromium.launch(launchOptions);
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
await page.goto(STAGE_URL, { waitUntil: 'networkidle' });
await page.evaluate(() => document.fonts.ready);

await page.evaluate(async (payload) => {
  await window.initStage(payload);
}, { spec, screenMap, narratorUrl: narratorPath ? 'file://' + narratorPath : '', screenSlot });

const t0 = Date.now();
for (let f = 0; f < totalFrames; f++) {
  const t = f / fps;
  const env = envelope[f] ?? 0;
  const shot1Src = (t < laptopInT + 0.80 && shot1Frames.length) ? pickPingPong(shot1Frames, Math.floor(f * 0.85)) : null;
  const shot2Src = (((t >= laptopInT - 0.30 && t <= zoomEndT) || t >= closeInT) && shot2Frames.length)
    ? pickPingPong(shot2Frames, Math.max(0, f - laptopStartF))
    : null;

  await page.evaluate(async (st) => {
    await window.renderFrame(st);
  }, { t, env, timeline, coords, shot1Src, shot2Src });

  const buf = await page.screenshot({ type: 'jpeg', quality: 94 });
  if (!ffmpeg.stdin.write(buf)) {
    await new Promise(resolve => ffmpeg.stdin.once('drain', resolve));
  }
  if (f % 400 === 0 || f === totalFrames - 1) {
    const el = ((Date.now() - t0) / 1000).toFixed(1);
    console.log(`  [RENDER] frame ${f + 1}/${totalFrames} (${(((f + 1) / totalFrames) * 100).toFixed(1)}%) - ${el}s`);
  }
}

ffmpeg.stdin.end();
await browser.close();
const code = await new Promise(resolve => ffmpeg.on('close', resolve));
if (code !== 0) {
  console.error('ffmpeg failed:\n', ffErr.slice(-1800));
  process.exit(code);
}
console.log(`[RENDER DONE] ${outMp4}`);
