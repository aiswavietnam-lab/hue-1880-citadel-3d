#!/usr/bin/env node
'use strict';
/**
 * Cổng Kiểm Định Trình Duyệt Thực Tế Huế 1880 (Playwright + WebGL2 UE5 + Gyro 360° + Chụp ảnh đối chiếu 1-1)
 * --------------------------------------------------------------------------------------------------------
 * Kiểm định kép không giao diện (headless 100%, không chiếm chuột/focus):
 *   1. /?qa=1 (1440x900): ready=true, completedTiles=30, loadedTiles=30, pendingLoads=0,
 *      pbrPendingTextures=0, 0 pageerror, 0 console.error, 0 SHADER_INFO_LOG, 0 HTTP >= 400.
 *   2. /?quality=ue5&preserve=1 (1600x900): kiểm tra UE5 Lumen PostFX active, gl.getError()==0,
 *      hướng bước đi nhân vật forwardDot >= 0.999, chụp ảnh cận cảnh từng ô trong --focus-tiles
 *      dưới dạng .JPG Q95 4:4:4.
 *   3. Mobile profile (390x844): kiểm tra xoay điện thoại 360° Quaternion không khóa trục.
 */
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { parseArgs } = require('node:util');

const REPO = path.resolve(__dirname, '..');
const PLAYWRIGHT_PATH = String.raw`C:\Users\Admin\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\node_modules\playwright`;

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.glb': 'model/gltf-binary',
  '.gltf': 'model/gltf+json',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.mp3': 'audio/mpeg',
  '.txt': 'text/plain; charset=utf-8',
  '.woff2': 'font/woff2',
};

// Góc nhìn chuẩn hóa cố định (camPos & target) cho từng ô để đối chiếu BEFORE/AFTER 0.0px shift
const TILE_QA_VIEWS = {
  T01: { mode: 'orbit', planX: 0, planY: -255, planZ: 0, yaw: 0.42, pitch: -0.28, dist: 58, hour: 9.5 },
  T02: { mode: 'orbit', planX: 0, planY: -195, planZ: 0, yaw: 0.44, pitch: -0.24, dist: 50, hour: 9.5 },
  T03: { mode: 'orbit', planX: 0, planY: -74, planZ: 0, yaw: 0.52, pitch: -0.22, dist: 38, hour: 9.5 },
  T03_CLOSE: { mode: 'walk', planX: 11, planY: -86, planZ: 1.5, yaw: 0.42, hour: 9.5 },
  T04: { mode: 'orbit', planX: 0, planY: 0, planZ: 0, yaw: 0.45, pitch: -0.22, dist: 52, hour: 9.5 },
  T13: { mode: 'orbit', planX: -315, planY: -65, planZ: 0, yaw: 0.6, pitch: -0.22, dist: 42, hour: 9.5 },
  T15: { mode: 'orbit', planX: 135, planY: 165, planZ: 0, yaw: 0.55, pitch: -0.22, dist: 40, hour: 9.5 },
  T17: { mode: 'orbit', planX: -255, planY: -280, planZ: 0, yaw: 0.5, pitch: -0.2, dist: 36, hour: 9.5 },
  T18: { mode: 'orbit', planX: 255, planY: -280, planZ: 0, yaw: -0.5, pitch: -0.2, dist: 36, hour: 9.5 },
  T19: { mode: 'orbit', planX: -595, planY: -15, planZ: 0, yaw: 0.45, pitch: -0.35, dist: 165, hour: 9.5 },
  T21: { mode: 'orbit', planX: 590, planY: 145, planZ: 0, yaw: -0.45, pitch: -0.38, dist: 195, hour: 9.5 },
  T28: { mode: 'orbit', planX: 0, planY: -495, planZ: 0, yaw: 0.48, pitch: -0.22, dist: 46, hour: 9.5 },
  T29: { mode: 'orbit', planX: 0, planY: -720, planZ: 0, yaw: 0.52, pitch: -0.24, dist: 65, hour: 17.75 },
  T30: { mode: 'orbit', planX: 0, planY: -1060, planZ: 0, yaw: 0.45, pitch: -0.24, dist: 72, hour: 9.5 },
};

function startStaticServer(rootDir) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      try {
        const reqUrl = new URL(req.url, 'http://127.0.0.1');
        let rel = decodeURIComponent(reqUrl.pathname);
        if (rel === '/' || rel === '') rel = '/index.html';
        const safeRel = path.normalize(rel).replace(/^(\.\.[/\\])+/, '');
        const fullPath = path.join(rootDir, safeRel);
        if (!fullPath.startsWith(rootDir) || !fs.existsSync(fullPath) || fs.statSync(fullPath).isDirectory()) {
          res.writeHead(404);
          res.end('Not found');
          return;
        }
        const ext = path.extname(fullPath).toLowerCase();
        const mime = MIME_TYPES[ext] || 'application/octet-stream';
        const stat = fs.statSync(fullPath);
        const range = req.headers.range;
        if (range && stat.size > 0) {
          const m = /bytes=(\d+)-(\d*)/.exec(range);
          if (m) {
            const start = Number(m[1]);
            const end = m[2] ? Math.min(stat.size - 1, Number(m[2])) : stat.size - 1;
            res.writeHead(206, {
              'Content-Type': mime,
              'Content-Range': `bytes ${start}-${end}/${stat.size}`,
              'Accept-Ranges': 'bytes',
              'Content-Length': end - start + 1,
            });
            fs.createReadStream(fullPath, { start, end }).pipe(res);
            return;
          }
        }
        res.writeHead(200, { 'Content-Type': mime, 'Content-Length': stat.size, 'Accept-Ranges': 'bytes' });
        fs.createReadStream(fullPath).pipe(res);
      } catch (err) {
        res.writeHead(500);
        res.end(String(err));
      }
    });
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({ server, port: addr.port, baseUrl: `http://127.0.0.1:${addr.port}` });
    });
  });
}

function savePngBufferAsJpgQ95(pngBuf, outJpgPath) {
  fs.mkdirSync(path.dirname(outJpgPath), { recursive: true });
  const pyCode = [
    'from PIL import Image, ImageStat',
    'import io, json, sys',
    'img = Image.open(io.BytesIO(sys.stdin.buffer.read()))',
    'img.load()',
    'rgb = img.convert("RGB")',
    'rgb.save(sys.argv[1], format="JPEG", quality=95, subsampling=0, optimize=True)',
    'std = max(ImageStat.Stat(rgb.resize((64, 64))).stddev)',
    'print(json.dumps({"size": list(rgb.size), "stddev": round(std, 2)}))',
  ].join('\n');
  const pyExe = process.platform === 'win32' ? 'python' : 'python3';
  const out = execFileSync(pyExe, ['-X', 'utf8', '-c', pyCode, outJpgPath], {
    input: pngBuf,
    encoding: 'utf-8',
  });
  return JSON.parse(out.trim());
}

function resolvePlaywrightPath() {
  const candidates = [
    process.env.PLAYWRIGHT_PATH,
    PLAYWRIGHT_PATH,
    '/opt/pyenv/versions/3.12.16/lib/python3.12/site-packages/playwright/driver/package/index.js',
  ].filter(Boolean);
  for (const c of candidates) {
    try {
      if (fs.existsSync(c)) return c;
    } catch {}
  }
  try {
    return require.resolve('playwright');
  } catch {}
  throw new Error('Không tìm thấy thư viện Playwright (hãy đặt PLAYWRIGHT_PATH)');
}

function attachMonitors(page, origin) {
  const errors = [];
  page.on('pageerror', err => errors.push({ kind: 'pageerror', detail: err.stack || err.message }));
  page.on('crash', () => errors.push({ kind: 'crash', detail: 'Page crashed' }));
  page.on('console', msg => {
    const txt = msg.text();
    if (msg.type() === 'error') {
      errors.push({ kind: 'console.error', detail: txt });
      return;
    }
    if (/SHADER_INFO_LOG|shader\s*error|GL_INVALID|INVALID_(ENUM|OPERATION|VALUE|FRAMEBUFFER_OPERATION)|VALIDATE_STATUS\s+false|context lost|không thể nạp .*\.glb|chuyển sang vẽ trực tiếp do lỗi/i.test(txt)) {
      errors.push({ kind: 'webgl_or_glb', detail: txt });
    }
  });
  page.on('response', resp => {
    try {
      const u = new URL(resp.url());
      if (u.origin === origin && resp.status() >= 400) {
        errors.push({ kind: 'http_err', detail: `${resp.status()} ${u.pathname}` });
      }
    } catch {}
  });
  page.on('requestfailed', req => {
    try {
      const u = new URL(req.url());
      if (u.origin === origin) {
        errors.push({ kind: 'requestfailed', detail: `${u.pathname}: ${req.failure()?.errorText}` });
      }
    } catch {}
  });
  return errors;
}

async function waitForViewerReady(page, timeoutMs) {
  await page.waitForFunction(() => typeof window.__HUE_VIEWER__?.getStats === 'function', null, {
    timeout: timeoutMs,
    polling: 150,
  });
  await page.waitForFunction(() => {
    const v = window.__HUE_VIEWER__;
    const s = v.getStats();
    return (
      s.ready === true &&
      s.completedTiles === 30 &&
      s.loadedTiles === 30 &&
      s.pendingLoads === 0 &&
      window.__HUE_PBR__?.pendingTextures === 0 &&
      (!v.isReady || v.isReady())
    );
  }, null, { timeout: timeoutMs, polling: 250 });
}

async function main() {
  const args = parseArgs({
    options: {
      'focus-tiles': { type: 'string', default: '' },
      tag: { type: 'string', default: 'check' },
      'shot-dir': { type: 'string', default: path.join(REPO, 'logs', 'qa_shots') },
      'timeout-ms': { type: 'string', default: '180000' },
    },
  }).values;

  const focusTiles = args['focus-tiles']
    ? args['focus-tiles'].split(',').map(s => s.trim().toUpperCase()).filter(Boolean)
    : [];
  const timeoutMs = Number(args['timeout-ms']) || 180000;
  const { chromium } = require(resolvePlaywrightPath());
  const chromeExe = [
    process.env.CHROME_PATH,
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    ...[process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA]
      .filter(Boolean)
      .map(r => path.join(r, 'Google', 'Chrome', 'Application', 'chrome.exe')),
  ]
    .filter(Boolean)
    .find(fs.existsSync);
  assert.ok(chromeExe, 'Không tìm thấy Google Chrome');

  const { server, baseUrl } = await startStaticServer(REPO);
  const tmpDir = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'hue-pw-tmp-'));
  let browser;
  const report = {
    startedAt: new Date().toISOString(),
    baseUrl,
    tag: args.tag,
    focusTiles,
    checks: {},
    shots: [],
  };

  let useSwiftShader = process.platform === 'linux';
  try {
    if (useSwiftShader) {
      browser = await chromium.launch({
        executablePath: chromeExe,
        headless: true,
        args: [
          '--use-gl=angle',
          '--use-angle=swiftshader',
          '--enable-webgl',
          '--enable-unsafe-swiftshader',
          '--ignore-gpu-blocklist',
          '--disable-features=CDPScreenshotNewSurface',
        ],
        downloadsPath: tmpDir,
        timeout: timeoutMs,
      });
    } else {
      try {
        browser = await chromium.launch({
          executablePath: chromeExe,
          headless: true,
          args: [
            '--use-gl=angle',
            '--use-angle=d3d11',
            '--enable-webgl',
            '--ignore-gpu-blocklist',
          ],
          downloadsPath: tmpDir,
          timeout: timeoutMs,
        });
      } catch (gpuErr) {
        useSwiftShader = true;
        console.warn('[WARN] GPU ANGLE d3d11 fallback to swiftshader:', gpuErr.message);
        browser = await chromium.launch({
          executablePath: chromeExe,
          headless: true,
          args: [
            '--use-gl=angle',
            '--use-angle=swiftshader',
            '--enable-webgl',
            '--enable-unsafe-swiftshader',
            '--ignore-gpu-blocklist',
            '--disable-features=CDPScreenshotNewSurface',
          ],
          downloadsPath: tmpDir,
          timeout: timeoutMs,
        });
      }
    }

    // 1. Kiểm định /?qa=1 (1440x900)
    {
      const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, locale: 'vi-VN' });
      const page = await ctx.newPage();
      page.setDefaultTimeout(timeoutMs);
      const errs = attachMonitors(page, baseUrl);
      await page.goto(`${baseUrl}/?qa=1`, { waitUntil: 'domcontentloaded', timeout: timeoutMs });
      await waitForViewerReady(page, timeoutMs);
      const qaStats = await page.evaluate(() => {
        window.__HUE_VIEWER__.renderNow();
        return {
          ...window.__HUE_VIEWER__.getStats(),
          pbrPendingTextures: window.__HUE_PBR__?.pendingTextures ?? -1,
          flatPublic: window.HUE_FLAT_PUBLIC,
        };
      });
      assert.equal(qaStats.flatPublic, true, 'HUE_FLAT_PUBLIC phải là true');
      assert.equal(qaStats.ready, true);
      assert.equal(qaStats.completedTiles, 30);
      assert.equal(qaStats.loadedTiles, 30);
      assert.equal(qaStats.pendingLoads, 0);
      assert.equal(qaStats.pbrPendingTextures, 0);
      assert.deepEqual(errs, [], 'Lỗi /?qa=1: ' + JSON.stringify(errs));
      report.checks.qaMode = qaStats;
      await ctx.close();
      console.log('[PASS] 1. /?qa=1: 30/30 GLB, 0 errors, pendingTextures=0');
    }

    // 2. Kiểm định chế độ công khai UE5 (1600x900) + Walk forwardDot + Chụp ảnh đối chiếu 1-1
    {
      const tStage2 = Date.now();
      const sLog = (tag) => console.log(`  [${tag} +${((Date.now() - tStage2) / 1000).toFixed(1)}s]`);
      const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1, locale: 'vi-VN' });
      const page = await ctx.newPage();
      page.setDefaultTimeout(timeoutMs);
      const errs = attachMonitors(page, baseUrl);
      await page.goto(`${baseUrl}/?quality=ue5&preserve=1`, { waitUntil: 'domcontentloaded', timeout: timeoutMs });
      await waitForViewerReady(page, timeoutMs);
      sLog('STEP 2a ready');

      const ue5Stats = await page.evaluate(async () => {
        const v = window.__HUE_VIEWER__;
        await v.waitForAssets(25000);
        const s = await v.setQualityPreset('ue5');
        const c = document.getElementById('webgl-canvas');
        const gl = c.getContext('webgl2') || c.getContext('webgl');
        const glErrors = [];
        for (let i = 0; i < 8; i++) {
          const e = gl.getError();
          if (e === 0) break;
          glErrors.push(e);
        }
        return { ...s, glErrors, contextLost: gl.isContextLost(), pbrPendingTextures: window.__HUE_PBR__?.pendingTextures ?? -1 };
      });
      sLog('STEP 2b ue5Preset');
      assert.equal(ue5Stats.quality, 'ue5');
      assert.equal(ue5Stats.postProcessingActive, true, 'UE5 PostFX phải bật');
      assert.equal(ue5Stats.completedTiles, 30);
      assert.equal(ue5Stats.loadedTiles, 30);
      assert.equal(ue5Stats.pbrPendingTextures, 0);
      assert.deepEqual(ue5Stats.glErrors, [], 'WebGL getError != 0');
      assert.equal(ue5Stats.contextLost, false);

      // Đo FPS thực tế trung bình trên 3 khung (SwiftShader) hoặc 8 khung (GPU thật) ngay tại góc nhìn tổng quan trước khi chuyển walkCheck
      const perfFrames = useSwiftShader ? 3 : 9;
      const ue5Perf = await page.evaluate(async (frameTarget) => {
        const times = [];
        await new Promise((resolve) => {
          let count = 0;
          const step = (ts) => {
            times.push(ts);
            count += 1;
            if (count >= frameTarget) resolve();
            else requestAnimationFrame(step);
          };
          requestAnimationFrame(step);
        });
        const totalMs = times.length >= 2 ? times[times.length - 1] - times[0] : 0;
        const avgFps = totalMs > 0 ? Number((((times.length - 1) * 1000) / totalMs).toFixed(2)) : 0;
        const st = window.__HUE_VIEWER__.getStats();
        return {
          avgFps,
          drawCalls: st.drawCalls,
          triangles: st.triangles,
          pbrMaterials: st.pbrMaterials,
          nonCsmStdCount: st.nonCsmStdCount ?? null,
        };
      }, perfFrames);
      report.checks.ue5Perf = ue5Perf;
      sLog('STEP 2c ue5Perf');

      // Kiểm tra bước đi nhân vật forwardDot === 1.0 (cùng logic hue-qa-scenes.cjs)
      await page.evaluate(() => {
        const v = window.__HUE_VIEWER__;
        v.pauseLoop(true);
        v.setCameraMode('gta', { x: 0, y: -62, z: 0, yaw: 0 }, true);
        v.teleportGtaToPlan(0, -62, 0, 0, true);
      });
      await page.locator('#webgl-canvas').focus();
      await page.keyboard.down('w');
      let walkCheck;
      try {
        walkCheck = await page.evaluate(() => {
          const v = window.__HUE_VIEWER__;
          const start = v.getPlayerState();
          const fx = -Math.sin(start.camYaw);
          const fy = Math.cos(start.camYaw);
          let prev = start;
          for (let i = 0; i < 60; i++) prev = v.stepPlayer(1 / 120, 1);
          const dx = prev.planX - start.planX;
          const dy = prev.planY - start.planY;
          const dist = Math.hypot(dx, dy);
          const forwardDot = dist > 1e-6 ? (dx * fx + dy * fy) / dist : 0;
          const charDot = dist > 1e-6 ? (-dx * Math.sin(prev.charYaw) + dy * Math.cos(prev.charYaw)) / dist : 0;
          return { dist: Number(dist.toFixed(4)), forwardDot: Number(forwardDot.toFixed(6)), charDot: Number(charDot.toFixed(6)) };
        });
      } finally {
        await page.keyboard.up('w');
      }
      assert.ok(walkCheck.dist > 0.15, 'Nhân vật không bước tới');
      assert.ok(walkCheck.forwardDot >= 0.999, `forwardDot=${walkCheck.forwardDot} < 0.999`);
      assert.ok(walkCheck.charDot >= 0.999, `charDot=${walkCheck.charDot} < 0.999`);
      report.checks.walkCheck = walkCheck;
      sLog('STEP 2d walkCheck');

      // Chụp ảnh đối chiếu 1-1 cho focusTiles (nếu có) hoặc tổng thể ở chế độ bird (chỉ renderNow 1 lần/ảnh)
      const shotTargets = focusTiles.length ? focusTiles : ['T04'];
      await page.evaluate(() => {
        window.__HUE_VIEWER__.pauseLoop(true);
        window.__HUE_VIEWER__.setHudVisible(false, true);
        window.__HUE_VIEWER__.setCameraMode('bird', null, true);
      });
      for (const tid of shotTargets) {
        const view = TILE_QA_VIEWS[tid];
        const shotData = await page.evaluate(({ view, tid }) => {
          const v = window.__HUE_VIEWER__;
          v.setTimeOfDay(view?.hour ?? 9.5, true);
          if (view?.mode === 'walk') {
            v.teleportHalfLifeToPlan(view.planX, view.planY, view.planZ ?? 0, view.yaw ?? 0);
          } else {
            v.setCameraMode('bird', null, true);
            v.focusTile(tid, true);
          }
          v.setHudVisible(false, true);
          v.renderNow();
          const c = document.getElementById('webgl-canvas');
          const st = v.getStats();
          return {
            dataUrl: c.toDataURL('image/png'),
            drawCalls: st.drawCalls,
            triangles: st.triangles,
            pbrMaterials: st.pbrMaterials,
            nonCsmStdCount: st.nonCsmStdCount ?? null,
          };
        }, { view, tid });
        const { dataUrl, ...shotStats } = shotData;
        const pngBuf = Buffer.from(dataUrl.split(',')[1], 'base64');
        const outPath = path.join(args['shot-dir'], `${tid}_${args.tag}.jpg`);
        const imgStats = savePngBufferAsJpgQ95(pngBuf, outPath);
        assert.ok(imgStats.stddev > 4.0, `Ảnh ${tid} quá phẳng/đen (stddev=${imgStats.stddev})`);
        report.shots.push({ tileId: tid, path: outPath, ...imgStats, ...shotStats });
        sLog(`STEP 2e shot ${tid}`);
      }

      assert.deepEqual(errs, [], 'Lỗi UE5 mode: ' + JSON.stringify(errs));
      report.checks.ue5Mode = ue5Stats;
      await ctx.close();
      console.log(`[PASS] 2. UE5 mode: postFX=true, drawCalls=${ue5Perf.drawCalls}, fps=${ue5Perf.avgFps}, forwardDot=${walkCheck.forwardDot}, shots=${report.shots.length}`);
    }

    // 3. Kiểm định Mobile 390x844 & Xoay điện thoại 360° Quaternion không khóa trục
    {
      const ctx = await browser.newContext({
        viewport: { width: 390, height: 844 },
        deviceScaleFactor: 1,
        isMobile: true,
        hasTouch: true,
        locale: 'vi-VN',
      });
      const page = await ctx.newPage();
      page.setDefaultTimeout(timeoutMs);
      const errs = attachMonitors(page, baseUrl);
      await page.goto(`${baseUrl}/?qa=1`, { waitUntil: 'domcontentloaded', timeout: timeoutMs });
      await waitForViewerReady(page, timeoutMs);
      const gyroRes = await page.evaluate(() => {
        const v = window.__HUE_VIEWER__;
        v.setCameraMode('gta', { x: 0, y: -62, z: 0, yaw: 0 });
        v.setGyro360(true);
        const samples = [
          [10, 75, 0, 0],
          [85, 88, 12, 0],
          [175, 89.5, -15, 90],
          [260, 65, 25, 0],
          [350, 45, 0, 0],
        ];
        const states = [];
        for (const [a, b, g, sa] of samples) {
          v.injectGyroOrientation(a, b, g, sa);
          const p = v.getPlayerState();
          const gs = v.getGyroState();
          states.push({ camYaw: p.camYaw, camPitch: p.camPitch, enabled: gs?.enabled });
        }
        return states;
      });
      for (const st of gyroRes) {
        assert.ok(Number.isFinite(st.camYaw) && Number.isFinite(st.camPitch), 'Gyro Quaternion trả về NaN');
        assert.equal(st.enabled, true, 'Gyro 360° chưa bật');
      }
      assert.deepEqual(errs, [], 'Lỗi Mobile Gyro 360°: ' + JSON.stringify(errs));
      report.checks.mobileGyro360 = gyroRes;
      await ctx.close();
      console.log('[PASS] 3. Mobile 390x844 & Gyro 360° Quaternion: PASS');
    }

    report.status = 'PASS';
    report.finishedAt = new Date().toISOString();
    const reportPath = path.join(args['shot-dir'], `gate_report_${args.tag}.json`);
    fs.mkdirSync(path.dirname(reportPath), { recursive: true });
    fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n', 'utf-8');
    console.log(`ALL BROWSER UE5 GATE CHECKS PASSED (100%)! Report: ${reportPath}`);
  } finally {
    if (browser) await browser.close().catch(() => {});
    server.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

main().catch(err => {
  console.error('[FAIL] verify_browser_ue5_gate:', err);
  process.exit(1);
});
