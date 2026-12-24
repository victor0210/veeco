'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const {
  DEFAULT_FULLSCREEN_MODE,
  DEFAULT_FULLSCREEN_REVEAL_EDGE_PX,
  MAC_TRAFFIC_LIGHT_POSITION,
  isMacOsTahoeOrNewer,
  getMacTrafficLightPosition,
  getMacSheetOffset,
  normalizeFullscreenMode,
  normalizeFullscreenRevealEdgePx,
  computeFullscreenDetectionFrame,
  resolveNativeFullscreenEdgeAddonPath,
  readFullscreenPrefs,
  writeFullscreenPrefs,
  resolveWindowFullscreenConfig,
  planMacWindowChromeSync,
  planFullscreenToggle,
  planFullscreenModeSwitch,
  planHideWindowFullscreen,
  normalizeFullscreenEventPayload,
} = require('../desktop/electron/fullscreen_policy');

const ROOT = path.resolve(__dirname, '..');

test('normalizeFullscreenMode defaults safely to native and accepts simple', () => {
  assert.equal(DEFAULT_FULLSCREEN_MODE, 'native');
  assert.equal(normalizeFullscreenMode(), 'native');
  assert.equal(normalizeFullscreenMode(''), 'native');
  assert.equal(normalizeFullscreenMode('native'), 'native');
  assert.equal(normalizeFullscreenMode('  NATIVE '), 'native');
  assert.equal(normalizeFullscreenMode('unknown'), 'native');
  assert.equal(normalizeFullscreenMode('simple'), 'simple');
  assert.equal(normalizeFullscreenMode('  SIMPLE '), 'simple');
});

test('readFullscreenPrefs and writeFullscreenPrefs persist and recover safely', () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'veeco-fs-prefs-'));
  try {
    const prefsFile = path.join(tmpDir, 'nested', 'prefs.json');
    assert.deepEqual(readFullscreenPrefs(prefsFile), { fullscreenMode: 'native' });
    assert.deepEqual(readFullscreenPrefs(''), { fullscreenMode: 'native' });

    const written = writeFullscreenPrefs(prefsFile, { fullscreenMode: 'simple' });
    assert.deepEqual(written, { fullscreenMode: 'simple' });
    assert.deepEqual(readFullscreenPrefs(prefsFile), { fullscreenMode: 'simple' });

    const st = fs.statSync(prefsFile);
    assert.equal(st.mode & 0o777, 0o600);

    fs.writeFileSync(prefsFile, '{invalid-json', 'utf8');
    assert.deepEqual(readFullscreenPrefs(prefsFile), { fullscreenMode: 'native' });

    writeFullscreenPrefs(prefsFile, { fullscreenMode: 'bogus' });
    assert.deepEqual(readFullscreenPrefs(prefsFile), { fullscreenMode: 'native' });
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('isMacOsTahoeOrNewer, getMacTrafficLightPosition, and getMacSheetOffset adapt by Darwin release', () => {
  assert.equal(isMacOsTahoeOrNewer('25.4.0'), true);
  assert.equal(isMacOsTahoeOrNewer('25.0.0'), true);
  assert.equal(isMacOsTahoeOrNewer('24.6.0'), false);
  assert.equal(isMacOsTahoeOrNewer(''), false);

  assert.deepEqual(getMacTrafficLightPosition('25.4.0', 42), { x: 14, y: 14 });
  assert.deepEqual(getMacTrafficLightPosition('24.6.0', 42), { x: 14, y: 13 });
  assert.equal(getMacSheetOffset('25.4.0'), 32);
  assert.equal(getMacSheetOffset('24.6.0'), 28);
});

test('resolveWindowFullscreenConfig uses hidden titlebar without macOS titleBarOverlay and adapts by Darwin release', () => {
  assert.deepEqual(resolveWindowFullscreenConfig('darwin', 'native', { darwinRelease: '25.4.0' }), {
    titleBarStyle: 'hidden',
    titleBarOverlay: false,
    trafficLightPosition: { x: 14, y: 14 },
    sheetOffset: 32,
    fullscreenable: true,
  });
  assert.deepEqual(resolveWindowFullscreenConfig('darwin', 'simple', { darwinRelease: '24.6.0' }), {
    titleBarStyle: 'hidden',
    titleBarOverlay: false,
    trafficLightPosition: { x: 14, y: 13 },
    sheetOffset: 28,
    fullscreenable: false,
  });
  assert.deepEqual(resolveWindowFullscreenConfig('linux', 'simple'), {
    titleBarStyle: 'default',
    titleBarOverlay: false,
    fullscreenable: true,
  });
});

test('planMacWindowChromeSync restores traffic lights in normal windows and preserves fullscreen semantics', () => {
  assert.deepEqual(
    planMacWindowChromeSync({
      platform: 'darwin',
      fullscreenMode: 'native',
      isSimpleFullScreen: false,
      isNativeFullScreen: false,
      darwinRelease: '25.5.0',
    }),
    {
      shouldApply: true,
      visible: true,
      sheetOffset: 32,
      trafficLightPosition: { x: 14, y: 14 },
    }
  );
  assert.deepEqual(
    planMacWindowChromeSync({
      platform: 'darwin',
      fullscreenMode: 'simple',
      isSimpleFullScreen: false,
      isNativeFullScreen: false,
      darwinRelease: '24.6.0',
    }),
    {
      shouldApply: true,
      visible: true,
      sheetOffset: 28,
      trafficLightPosition: { x: 14, y: 13 },
    }
  );
  assert.deepEqual(
    planMacWindowChromeSync({
      platform: 'darwin',
      fullscreenMode: 'simple',
      isSimpleFullScreen: true,
      isNativeFullScreen: false,
      darwinRelease: '25.5.0',
    }),
    {
      shouldApply: true,
      visible: false,
      sheetOffset: null,
      trafficLightPosition: null,
    }
  );
  // Native fullscreen lets AppKit manage reveal without setting sticky window_button_visibility_ = false
  assert.deepEqual(
    planMacWindowChromeSync({
      platform: 'darwin',
      fullscreenMode: 'native',
      isSimpleFullScreen: false,
      isNativeFullScreen: true,
      darwinRelease: '25.5.0',
    }),
    {
      shouldApply: false,
      visible: null,
      sheetOffset: null,
      trafficLightPosition: null,
    }
  );
  assert.deepEqual(
    planMacWindowChromeSync({
      platform: 'linux',
      fullscreenMode: 'native',
      isSimpleFullScreen: false,
      isNativeFullScreen: false,
    }),
    {
      shouldApply: false,
      visible: null,
      sheetOffset: null,
      trafficLightPosition: null,
    }
  );
});

test('planFullscreenToggle handles all enter/exit combinations accurately', () => {
  assert.deepEqual(
    planFullscreenToggle({ platform: 'darwin', mode: 'simple', isSimpleFullScreen: false, isNativeFullScreen: false }),
    { action: 'enter-simple', nextActive: true, activeMode: 'simple' }
  );
  assert.deepEqual(
    planFullscreenToggle({ platform: 'darwin', mode: 'simple', isSimpleFullScreen: true, isNativeFullScreen: false }),
    { action: 'exit-simple', nextActive: false, activeMode: '' }
  );
  // Even if preference switched to native while currently in simple fullscreen, toggle exits simple first
  assert.deepEqual(
    planFullscreenToggle({ platform: 'darwin', mode: 'native', isSimpleFullScreen: true, isNativeFullScreen: false }),
    { action: 'exit-simple', nextActive: false, activeMode: '' }
  );
  assert.deepEqual(
    planFullscreenToggle({ platform: 'darwin', mode: 'native', isSimpleFullScreen: false, isNativeFullScreen: false }),
    { action: 'enter-native', nextActive: true, activeMode: 'native' }
  );
  assert.deepEqual(
    planFullscreenToggle({ platform: 'darwin', mode: 'simple', isSimpleFullScreen: false, isNativeFullScreen: true }),
    { action: 'exit-native', nextActive: false, activeMode: '' }
  );
  assert.deepEqual(
    planFullscreenToggle({ platform: 'linux', mode: 'simple', isSimpleFullScreen: false, isNativeFullScreen: false }),
    { action: 'enter-native', nextActive: true, activeMode: 'native' }
  );
  assert.deepEqual(
    planFullscreenToggle({ platform: 'win32', mode: 'simple', isSimpleFullScreen: false, isNativeFullScreen: true }),
    { action: 'exit-native', nextActive: false, activeMode: '' }
  );
});

test('planFullscreenModeSwitch handles live transitions safely', () => {
  assert.deepEqual(
    planFullscreenModeSwitch({ platform: 'darwin', nextMode: 'native', isSimpleFullScreen: true, isNativeFullScreen: false }),
    { targetMode: 'native', setFullScreenable: true, exitSimple: true, exitNative: false, deferFullScreenable: false }
  );
  assert.deepEqual(
    planFullscreenModeSwitch({ platform: 'darwin', nextMode: 'simple', isSimpleFullScreen: false, isNativeFullScreen: true }),
    { targetMode: 'simple', setFullScreenable: false, exitSimple: false, exitNative: true, deferFullScreenable: true }
  );
  assert.deepEqual(
    planFullscreenModeSwitch({ platform: 'darwin', nextMode: 'simple', isSimpleFullScreen: false, isNativeFullScreen: false }),
    { targetMode: 'simple', setFullScreenable: false, exitSimple: false, exitNative: false, deferFullScreenable: false }
  );
  assert.deepEqual(
    planFullscreenModeSwitch({ platform: 'linux', nextMode: 'simple', isSimpleFullScreen: false, isNativeFullScreen: true }),
    { targetMode: 'simple', setFullScreenable: true, exitSimple: false, exitNative: false, deferFullScreenable: false }
  );
});

test('planHideWindowFullscreen and normalizeFullscreenEventPayload handle all modes', () => {
  assert.equal(planHideWindowFullscreen({ platform: 'darwin', isSimpleFullScreen: true, isNativeFullScreen: false }), 'exit-simple-then-hide');
  assert.equal(planHideWindowFullscreen({ platform: 'darwin', isSimpleFullScreen: false, isNativeFullScreen: true }), 'exit-native-then-hide');
  assert.equal(planHideWindowFullscreen({ platform: 'darwin', isSimpleFullScreen: false, isNativeFullScreen: false }), 'hide-now');
  assert.equal(planHideWindowFullscreen({ platform: 'linux', isSimpleFullScreen: false, isNativeFullScreen: false }), 'close-window');

  assert.deepEqual(normalizeFullscreenEventPayload({ active: true, mode: 'simple' }), { active: true, mode: 'simple' });
  assert.deepEqual(normalizeFullscreenEventPayload({ active: true, mode: 'native' }), { active: true, mode: 'native' });
  assert.deepEqual(normalizeFullscreenEventPayload({ active: false, mode: 'simple' }), { active: false, mode: '' });
  assert.deepEqual(normalizeFullscreenEventPayload({ active: true, mode: 'other' }), { active: true, mode: '' });
  assert.deepEqual(normalizeFullscreenEventPayload(true), { active: true, mode: '' });
  assert.deepEqual(normalizeFullscreenEventPayload(false), { active: false, mode: '' });
});

test('normalizeFullscreenRevealEdgePx, computeFullscreenDetectionFrame, and addon path resolution', () => {
  assert.equal(DEFAULT_FULLSCREEN_REVEAL_EDGE_PX, 3);
  assert.equal(normalizeFullscreenRevealEdgePx(), 3);
  assert.equal(normalizeFullscreenRevealEdgePx(''), 3);
  assert.equal(normalizeFullscreenRevealEdgePx(0), 1);
  assert.equal(normalizeFullscreenRevealEdgePx(2.4), 2);
  assert.equal(normalizeFullscreenRevealEdgePx(40), 12);

  // Non-notch external 4K display (content reaches screen top): clamp 30pt detection window to top 3pt
  assert.deepEqual(
    computeFullscreenDetectionFrame({
      detectionFrame: { x: -2048, y: 900, width: 2048, height: 30 },
      screenFrame: { x: -2048, y: -222, width: 2048, height: 1152 },
      contentFrame: { x: -2048, y: -222, width: 2048, height: 1152 },
      edgeHeight: 3,
      isRevealed: false,
    }),
    { x: -2048, y: 927, width: 2048, height: 3 },
  );

  // Built-in MacBook Pro notch display (content starts 29pt below top of screen): preserve notch area
  assert.deepEqual(
    computeFullscreenDetectionFrame({
      detectionFrame: { x: 0, y: 938, width: 1496, height: 29 },
      screenFrame: { x: 0, y: 0, width: 1496, height: 967 },
      contentFrame: { x: 0, y: 0, width: 1496, height: 938 },
      edgeHeight: 3,
      isRevealed: false,
    }),
    { x: 0, y: 938, width: 1496, height: 29 },
  );

  // Once titlebar is revealed, keep full detection frame so moving down to traffic lights does not collapse it
  assert.deepEqual(
    computeFullscreenDetectionFrame({
      detectionFrame: { x: -2048, y: 900, width: 2048, height: 30 },
      screenFrame: { x: -2048, y: -222, width: 2048, height: 1152 },
      contentFrame: { x: -2048, y: -222, width: 2048, height: 1152 },
      edgeHeight: 3,
      isRevealed: true,
    }),
    { x: -2048, y: 900, width: 2048, height: 30 },
  );

  assert.equal(
    resolveNativeFullscreenEdgeAddonPath('/Applications/Veeco.app/Contents/Resources/app.asar'),
    path.join('/Applications/Veeco.app/Contents/Resources/app.asar.unpacked', 'native', 'macos_fullscreen_edge.node'),
  );
  assert.equal(
    resolveNativeFullscreenEdgeAddonPath('/tmp/veeco/desktop/electron'),
    path.join('/tmp/veeco/desktop/electron', 'native', 'macos_fullscreen_edge.node'),
  );
});

test('Electron packaging, launcher, main, preload, and frontend source wiring', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'desktop/electron/package.json'), 'utf8'));
  assert.ok(pkg.build.files.includes('fullscreen_policy.js'), 'package.json build.files must include fullscreen_policy.js');
  assert.ok(pkg.build.files.includes('native/macos_fullscreen_edge.node'), 'package.json build.files must include native/macos_fullscreen_edge.node');
  assert.ok(Array.isArray(pkg.build.asarUnpack) && pkg.build.asarUnpack.includes('native/*.node'), 'package.json build.asarUnpack must unpack native/*.node');
  assert.ok(String(pkg.scripts['build:native:mac'] || '').includes('build-macos-fullscreen-edge.sh'));
  assert.ok(String(pkg.scripts['pack:mac'] || '').includes('build:native:mac'));
  const electronVerMatch = String((pkg.devDependencies && pkg.devDependencies.electron) || '').match(/(\d+)/);
  assert.ok(electronVerMatch && Number(electronVerMatch[1]) >= 44, 'desktop/electron must target Electron >= 44 for macOS 26 SDK fullscreen fix');

  const launcher = fs.readFileSync(path.join(ROOT, 'scripts/veeco-electron'), 'utf8');
  assert.ok(launcher.includes('fullscreen_policy.js'), 'scripts/veeco-electron rebuild check must include fullscreen_policy.js');
  assert.ok(launcher.includes('macos_fullscreen_edge.mm'), 'scripts/veeco-electron rebuild check must include macos_fullscreen_edge.mm');
  assert.ok(launcher.includes('macos_fullscreen_edge.node'), 'scripts/veeco-electron must verify unpacked macos_fullscreen_edge.node');

  const mainJs = fs.readFileSync(path.join(ROOT, 'desktop/electron/main.js'), 'utf8');
  assert.ok(mainJs.includes("require('./fullscreen_policy')"));
  assert.ok(mainJs.includes('installMacFullscreenEdgeClamp'));
  assert.ok(mainJs.includes('refreshMacFullscreenEdgeClamp'));
  assert.ok(mainJs.includes('applyMacWindowChrome'));
  assert.ok(mainJs.includes('syncMainWindowMacChrome'));
  assert.ok(mainJs.includes('setSheetOffset'));
  assert.ok(mainJs.includes('setWindowButtonPosition'));
  assert.ok(mainJs.includes('setWindowButtonVisibility'));
  assert.ok(mainJs.includes('trafficLightPosition:'), 'main.js passes trafficLightPosition cleanly when macOS titleBarOverlay is disabled');
  assert.ok(mainJs.includes("mainWin.once('ready-to-show'"), 'main.js calibrates macOS chrome before showing mainWin');
  assert.ok(mainJs.includes("mainWin.on('close'"), 'main.js preserves macOS close-to-hide semantics without killing background tasks');
  assert.ok(mainJs.includes('handleCloseWindowShortcut'), 'main.js preserves Cmd+W panel/tab close behavior');
  assert.ok(mainJs.includes('handleMenuCloseCommand'), 'main.js preserves Cmd+W menu close behavior');
  assert.ok(mainJs.includes('applyMainSimpleFullScreen'));
  assert.ok(mainJs.includes('mainWin.setMovable(false)'));
  assert.ok(mainJs.includes('mainWin.setMovable(true)'));
  assert.ok(mainJs.includes("case 'toggleFullScreen'"));
  assert.ok(mainJs.includes('使用无框全屏（不切换独立桌面空间）'));
  assert.ok(mainJs.includes('emitFullscreenState()'));

  const preloadJs = fs.readFileSync(path.join(ROOT, 'desktop/electron/preload.js'), 'utf8');
  assert.ok(preloadJs.includes('simpleFullScreen:'));
  assert.ok(preloadJs.includes("ipcRenderer.on('veeco:fullscreen'"));

  const bridgeJs = fs.readFileSync(path.join(ROOT, 'static/native_bridge.js'), 'utf8');
  assert.ok(bridgeJs.includes('is-native-simple-fullscreen'));
  assert.ok(bridgeJs.includes("invoke('toggleFullScreen'"));
  assert.ok(bridgeJs.includes('syncNativeEmbeddedBrowserFrame'));

  const viewsJs = fs.readFileSync(path.join(ROOT, 'static/views.js'), 'utf8');
  assert.ok(viewsJs.includes('tb-fs-exit-btn'));
  assert.ok(viewsJs.includes('data-cmd="togglefullscreen"'));

  const appJs = fs.readFileSync(path.join(ROOT, 'static/app.js'), 'utf8');
  assert.ok(appJs.includes("case 'togglefullscreen'"));

  const appCss = fs.readFileSync(path.join(ROOT, 'static/app.css'), 'utf8');
  assert.ok(appCss.includes('.tb-btn.tb-fs-exit-btn{display:none}'));
  assert.ok(appCss.includes('html.is-native-macos.is-native-simple-fullscreen .tb-btn.tb-fs-exit-btn{display:inline-grid}'));
  assert.ok(appCss.includes('html.is-native-macos .app-traffic-lights{width:calc(68px / var(--ap-zoom-factor, 1));visibility:hidden;-webkit-app-region:no-drag}'));
  assert.ok(appCss.includes('html.is-native-app.is-native-fullscreen #appTitlebar'));
  assert.ok(appCss.includes('-webkit-app-region:no-drag'));
});

test('macOS native fullscreen edge addon builds and loads cleanly on Darwin', { skip: process.platform !== 'darwin' }, () => {
  const addonSrc = path.join(ROOT, 'desktop/electron/native/macos_fullscreen_edge.mm');
  const addonPath = path.join(ROOT, 'desktop/electron/native/macos_fullscreen_edge.node');
  const buildScript = path.join(ROOT, 'desktop/electron/scripts/build-macos-fullscreen-edge.sh');
  if (!fs.existsSync(addonPath) || fs.statSync(addonSrc).mtimeMs > fs.statSync(addonPath).mtimeMs) {
    execFileSync('bash', [buildScript], { cwd: ROOT, stdio: 'pipe' });
  }
  assert.ok(fs.existsSync(addonPath), 'macos_fullscreen_edge.node must exist after build:native:mac');
  const addon = require(addonPath);
  const res = addon.install({ edgeHeight: 3 });
  assert.equal(res.ok, true);
  assert.equal(res.installed, true);
  assert.equal(res.edgeHeight, 3);
  const st = addon.getState();
  assert.equal(st.installed, true);
  assert.equal(st.edgeHeight, 3);
  const ref = addon.refresh({ edgeHeight: 3 });
  assert.equal(ref.ok, true);
  assert.equal(ref.installed, true);
});
