'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');

const DEFAULT_FULLSCREEN_MODE = 'native';
const DEFAULT_FULLSCREEN_REVEAL_EDGE_PX = 3;

/**
 * Normalize top-edge hover reveal thickness (pt) for macOS native fullscreen detection window.
 */
function normalizeFullscreenRevealEdgePx(raw) {
  if (raw === undefined || raw === null || (typeof raw === 'string' && raw.trim() === '')) {
    return DEFAULT_FULLSCREEN_REVEAL_EDGE_PX;
  }
  const n = Number(raw);
  if (!Number.isFinite(n)) return DEFAULT_FULLSCREEN_REVEAL_EDGE_PX;
  return Math.min(12, Math.max(1, Math.round(n)));
}

/**
 * Compute top-anchored macOS _NSFullScreenMouseDetectionWindow frame in AppKit bottom-up coords.
 * Keeps full frame when the native titlebar is already revealed (so moving down to click traffic
 * lights will not prematurely collapse it) and preserves notch-inset gap on notched displays.
 */
function computeFullscreenDetectionFrame({
  detectionFrame,
  screenFrame,
  contentFrame,
  edgeHeight = DEFAULT_FULLSCREEN_REVEAL_EDGE_PX,
  isRevealed = false,
} = {}) {
  const det = detectionFrame && typeof detectionFrame === 'object'
    ? {
        x: Number(detectionFrame.x) || 0,
        y: Number(detectionFrame.y) || 0,
        width: Number(detectionFrame.width) || 0,
        height: Number(detectionFrame.height) || 0,
      }
    : { x: 0, y: 0, width: 0, height: 0 };
  if (isRevealed || det.height <= 0 || det.width <= 0) {
    return det;
  }
  const edge = normalizeFullscreenRevealEdgePx(edgeHeight);
  let topGap = 0;
  if (
    screenFrame && typeof screenFrame === 'object'
    && contentFrame && typeof contentFrame === 'object'
  ) {
    const screenTop = (Number(screenFrame.y) || 0) + (Number(screenFrame.height) || 0);
    const contentTop = (Number(contentFrame.y) || 0) + (Number(contentFrame.height) || 0);
    const rawGap = screenTop - contentTop;
    if (Number.isFinite(rawGap) && rawGap > 0 && rawGap <= 64) {
      topGap = rawGap;
    }
  }
  const targetHeight = Math.min(det.height, Math.max(edge, topGap));
  const topY = det.y + det.height;
  return {
    x: det.x,
    y: topY - targetHeight,
    width: det.width,
    height: targetHeight,
  };
}

/**
 * Resolve unpacked native macOS fullscreen edge addon path for both dev and app.asar builds.
 */
function resolveNativeFullscreenEdgeAddonPath(baseDir) {
  const dir = String(baseDir || '').trim();
  if (!dir) return '';
  const unpackedDir = dir.includes('app.asar') && !dir.includes('app.asar.unpacked')
    ? dir.replace(/app\.asar(?=[\\/]|$)/, 'app.asar.unpacked')
    : dir;
  return path.join(unpackedDir, 'native', 'macos_fullscreen_edge.node');
}

/**
 * Detect macOS 26 Tahoe+ (Darwin kernel >= 25.0).
 */
function isMacOsTahoeOrNewer(darwinRelease = os.release()) {
  const major = Number.parseFloat(String(darwinRelease || '0'));
  return Number.isFinite(major) && major >= 25;
}

/**
 * Compute macOS traffic-light position vertically centered inside the 42px #appTitlebar.
 * Matches Cursor/Electron 43+ Tahoe (14px glyphs) vs pre-Tahoe (16px glyphs) metrics.
 */
function getMacTrafficLightPosition(darwinRelease = os.release(), titlebarHeight = 42) {
  const parsed = Number(titlebarHeight);
  const h = Number.isFinite(parsed) && parsed > 0 ? parsed : 42;
  const buttonHeight = isMacOsTahoeOrNewer(darwinRelease) ? 14 : 16;
  const y = Math.max(8, Math.floor((h - buttonHeight) / 2));
  return { x: 14, y };
}

/**
 * Compute macOS sheet offset below custom titlebar area (32pt on Tahoe+, 28pt earlier).
 */
function getMacSheetOffset(darwinRelease = os.release()) {
  return isMacOsTahoeOrNewer(darwinRelease) ? 32 : 28;
}

const MAC_TRAFFIC_LIGHT_POSITION = Object.freeze(getMacTrafficLightPosition());

/**
 * Normalize persisted/user fullscreen mode preference to 'native' or 'simple'.
 */
function normalizeFullscreenMode(raw) {
  return String(raw || '').trim().toLowerCase() === 'simple' ? 'simple' : 'native';
}

/**
 * Read window fullscreen preferences from disk, falling back to DEFAULT_FULLSCREEN_MODE ('native')
 * when missing or corrupted.
 */
function readFullscreenPrefs(prefsPath) {
  const target = String(prefsPath || '').trim();
  if (!target) return { fullscreenMode: DEFAULT_FULLSCREEN_MODE };
  try {
    if (!fs.existsSync(target)) return { fullscreenMode: DEFAULT_FULLSCREEN_MODE };
    const parsed = JSON.parse(fs.readFileSync(target, 'utf8'));
    return {
      fullscreenMode: normalizeFullscreenMode(parsed && parsed.fullscreenMode),
    };
  } catch {
    return { fullscreenMode: DEFAULT_FULLSCREEN_MODE };
  }
}

/**
 * Persist normalized fullscreen mode preferences with restrictive 0o600 permissions.
 */
function writeFullscreenPrefs(prefsPath, prefs) {
  const target = String(prefsPath || '').trim();
  const normalized = {
    fullscreenMode: normalizeFullscreenMode(prefs && prefs.fullscreenMode),
  };
  if (!target) return normalized;
  try {
    fs.mkdirSync(path.dirname(target), { recursive: true, mode: 0o700 });
    fs.writeFileSync(target, JSON.stringify(normalized, null, 2), { mode: 0o600 });
  } catch {}
  return normalized;
}

/**
 * Resolve BrowserWindow chrome and fullscreen options for the current platform and mode.
 * On macOS, use `titleBarStyle: 'hidden'` with explicit `trafficLightPosition` (and without
 * `titleBarOverlay`, which is a Windows/Linux WCO API and causes macOS traffic-light/WCO bugs
 * in Electron 38-45). Default 'native' enables Lion Spaces fullscreen paired with Electron 44+
 * (macOS 26 SDK) and `macos_fullscreen_edge.node`. Optional 'simple' keeps Simple Fullscreen.
 */
function resolveWindowFullscreenConfig(platform, mode, opts = {}) {
  if (platform === 'darwin') {
    const normalized = normalizeFullscreenMode(mode);
    const darwinRelease = opts.darwinRelease !== undefined ? opts.darwinRelease : os.release();
    return {
      titleBarStyle: 'hidden',
      titleBarOverlay: false,
      trafficLightPosition: getMacTrafficLightPosition(darwinRelease, opts.titlebarHeight),
      sheetOffset: getMacSheetOffset(darwinRelease),
      fullscreenable: normalized === 'native',
    };
  }
  return {
    titleBarStyle: 'default',
    titleBarOverlay: false,
    fullscreenable: true,
  };
}

/**
 * Plan macOS window chrome & traffic-light visibility sync for the current window state.
 * - Normal window: explicitly ensure buttons are visible, positioned, and sheet offset applied.
 * - Simple fullscreen: explicitly hide traffic lights.
 * - Native fullscreen: let AppKit own fullscreen titlebar reveal without poisoning Electron's
 *   sticky `window_button_visibility_` flag to false.
 */
function planMacWindowChromeSync({
  platform,
  fullscreenMode = DEFAULT_FULLSCREEN_MODE,
  isSimpleFullScreen = false,
  isNativeFullScreen = false,
  darwinRelease,
  titlebarHeight,
} = {}) {
  if (platform !== 'darwin') {
    return {
      shouldApply: false,
      visible: null,
      sheetOffset: null,
      trafficLightPosition: null,
    };
  }
  if (Boolean(isSimpleFullScreen)) {
    return {
      shouldApply: true,
      visible: false,
      sheetOffset: null,
      trafficLightPosition: null,
    };
  }
  if (Boolean(isNativeFullScreen)) {
    return {
      shouldApply: false,
      visible: null,
      sheetOffset: null,
      trafficLightPosition: null,
    };
  }
  const cfg = resolveWindowFullscreenConfig(platform, fullscreenMode, {
    darwinRelease,
    titlebarHeight,
  });
  return {
    shouldApply: true,
    visible: true,
    sheetOffset: cfg.sheetOffset,
    trafficLightPosition: cfg.trafficLightPosition,
  };
}

/**
 * Plan the next fullscreen toggle action given platform, preference mode, and active window states.
 */
function planFullscreenToggle({ platform, mode, isSimpleFullScreen, isNativeFullScreen } = {}) {
  const simpleActive = Boolean(isSimpleFullScreen);
  const nativeActive = Boolean(isNativeFullScreen);
  if (platform !== 'darwin') {
    if (nativeActive) return { action: 'exit-native', nextActive: false, activeMode: '' };
    return { action: 'enter-native', nextActive: true, activeMode: 'native' };
  }
  if (simpleActive) return { action: 'exit-simple', nextActive: false, activeMode: '' };
  if (nativeActive) return { action: 'exit-native', nextActive: false, activeMode: '' };
  if (normalizeFullscreenMode(mode) === 'simple') {
    return { action: 'enter-simple', nextActive: true, activeMode: 'simple' };
  }
  return { action: 'enter-native', nextActive: true, activeMode: 'native' };
}

/**
 * Plan switching between 'simple' and 'native' fullscreen preference modes, including
 * deferring setFullScreenable(false) until after exiting native Spaces fullscreen.
 */
function planFullscreenModeSwitch({ platform, nextMode, isSimpleFullScreen, isNativeFullScreen } = {}) {
  const targetMode = normalizeFullscreenMode(nextMode);
  if (platform !== 'darwin') {
    return {
      targetMode,
      setFullScreenable: true,
      exitSimple: false,
      exitNative: false,
      deferFullScreenable: false,
    };
  }
  if (targetMode === 'native') {
    return {
      targetMode: 'native',
      setFullScreenable: true,
      exitSimple: Boolean(isSimpleFullScreen),
      exitNative: false,
      deferFullScreenable: false,
    };
  }
  const nativeActive = Boolean(isNativeFullScreen);
  return {
    targetMode: 'simple',
    setFullScreenable: false,
    exitSimple: false,
    exitNative: nativeActive,
    deferFullScreenable: nativeActive,
  };
}

/**
 * Plan how hideMainWindow() handles any active fullscreen state before hiding/closing.
 */
function planHideWindowFullscreen({ platform, isSimpleFullScreen, isNativeFullScreen } = {}) {
  if (platform !== 'darwin') return 'close-window';
  if (isSimpleFullScreen) return 'exit-simple-then-hide';
  if (isNativeFullScreen) return 'exit-native-then-hide';
  return 'hide-now';
}

/**
 * Normalize veeco:fullscreen IPC payloads (object or legacy boolean) into { active, mode }.
 */
function normalizeFullscreenEventPayload(payload) {
  if (payload && typeof payload === 'object') {
    const active = Boolean(payload.active);
    const mode = active && (payload.mode === 'simple' || payload.mode === 'native') ? payload.mode : '';
    return { active, mode };
  }
  return { active: Boolean(payload), mode: '' };
}

module.exports = {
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
};
