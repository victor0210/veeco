'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const {
  isSafeExternalUrl,
  isSafeEmbeddedBrowserUrl,
  isMainWorkbenchUrl,
  isWorkbenchDownloadUrl,
  classifyMainWindowOpen,
  classifyMainWindowNavigation,
  buildMainContextMenuSpec,
} = require('../desktop/electron/link_policy');

const BASE = 'http://127.0.0.1:8765';

test('URL protocol safety classification', () => {
  assert.equal(isSafeExternalUrl('https://docs.anthropic.com/en/docs'), true);
  assert.equal(isSafeExternalUrl('http://example.com:8080/page'), true);
  assert.equal(isSafeExternalUrl('mailto:team@veeco.ai'), true);
  assert.equal(isSafeExternalUrl('javascript:alert(1)'), false);
  assert.equal(isSafeExternalUrl('file:///etc/passwd'), false);
  assert.equal(isSafeExternalUrl('data:text/html,<h1>x</h1>'), false);
  assert.equal(isSafeExternalUrl(''), false);

  assert.equal(isSafeEmbeddedBrowserUrl('https://github.com/victor0210/veeco'), true);
  assert.equal(isSafeEmbeddedBrowserUrl('http://127.0.0.1:8765/api/tasks/1/artifacts/demo.html'), true);
  assert.equal(isSafeEmbeddedBrowserUrl('mailto:team@veeco.ai'), false);
  assert.equal(isSafeEmbeddedBrowserUrl('javascript:void(0)'), false);
});

test('Main workbench URL vs artifact/external URL classification', () => {
  assert.equal(isMainWorkbenchUrl('http://127.0.0.1:8765/', BASE), true);
  assert.equal(isMainWorkbenchUrl('http://127.0.0.1:8765/?veeco_shell=1', BASE), true);
  assert.equal(isMainWorkbenchUrl('http://localhost:8765/index.html#tab', BASE), true);
  assert.equal(isMainWorkbenchUrl('http://127.0.0.1:8765/api/tasks/t1/artifacts/index.html', BASE), false);
  assert.equal(isMainWorkbenchUrl('http://127.0.0.1:3000/', BASE), false);
  assert.equal(isMainWorkbenchUrl('https://example.com/', BASE), false);

  assert.equal(isWorkbenchDownloadUrl('http://127.0.0.1:8765/api/attachments/a1?download=1', BASE), true);
  assert.equal(isWorkbenchDownloadUrl('https://evil.example/api?download=1', BASE), false);
});

test('Main window open & navigation handlers default http(s) links to right-side embedded browser and exempt downloads/mailto', () => {
  assert.equal(classifyMainWindowOpen('https://docs.anthropic.com/', BASE), 'embedded');
  assert.equal(classifyMainWindowOpen('http://127.0.0.1:8765/api/tasks/t1/artifacts/out.html', BASE), 'embedded');
  assert.equal(classifyMainWindowOpen('http://127.0.0.1:8765/api/attachments/a1?download=1', BASE), 'download');
  assert.equal(classifyMainWindowOpen('mailto:hi@example.com', BASE), 'external');
  assert.equal(classifyMainWindowOpen('http://127.0.0.1:8765/?veeco_shell=1', BASE), 'workbench');
  assert.equal(classifyMainWindowOpen('javascript:alert(1)', BASE), 'deny');
  assert.equal(classifyMainWindowOpen('file:///Users/test/a.html', BASE), 'deny');

  assert.equal(classifyMainWindowNavigation('http://127.0.0.1:8765/?veeco_shell=1', BASE), 'allow');
  assert.equal(classifyMainWindowNavigation('http://127.0.0.1:8765/api/attachments/x?download=1', BASE), 'allow');
  assert.equal(classifyMainWindowNavigation('https://github.com/victor0210/veeco', BASE), 'embedded');
  assert.equal(classifyMainWindowNavigation('mailto:hi@example.com', BASE), 'external');
  assert.equal(classifyMainWindowNavigation('file:///tmp/x.html', BASE), 'deny');
});

test('Context menu spec prioritizes right-side embedded browser, then external browser + copy', () => {
  const extMenu = buildMainContextMenuSpec({ linkURL: 'https://docs.anthropic.com/en/docs' }, BASE);
  assert.deepEqual(
    extMenu.map(i => [i.id, i.label]),
    [
      ['open-embedded', '在右侧内置浏览器打开'],
      ['open-external', '在系统默认浏览器打开'],
      ['copy-link', '复制链接地址'],
    ],
  );

  // Local artifact HTML links should also allow opening in right-side embedded browser first
  const artMenu = buildMainContextMenuSpec({ linkURL: 'http://127.0.0.1:8765/api/tasks/t1/artifacts/a.html' }, BASE);
  assert.equal(artMenu[0]?.id, 'open-embedded');

  // Download links should NOT offer embedded browser preview
  const dlMenu = buildMainContextMenuSpec({ linkURL: 'http://127.0.0.1:8765/api/attachments/a1?download=1' }, BASE);
  assert.deepEqual(dlMenu.map(i => i.id), ['open-external', 'copy-link']);

  // mailto: links open externally or copy, never in embedded browser
  const mailMenu = buildMainContextMenuSpec({ linkURL: 'mailto:hello@veeco.ai' }, BASE);
  assert.deepEqual(mailMenu.map(i => i.id), ['open-external', 'copy-link']);

  // Unsafe links produce no link items
  assert.deepEqual(buildMainContextMenuSpec({ linkURL: 'javascript:alert(1)' }, BASE), []);

  // Link + selected text separates link group and copy action
  const combo = buildMainContextMenuSpec({
    linkURL: 'https://example.com',
    selectionText: 'Official Docs',
  }, BASE);
  assert.equal(combo.length, 5);
  assert.equal(combo[3].type, 'separator');
  assert.equal(combo[4].role, 'copy');

  // Editable field without link provides paste + selectAll
  const editMenu = buildMainContextMenuSpec({ isEditable: true, selectionText: '' }, BASE);
  assert.deepEqual(editMenu.map(i => i.role), ['paste', 'selectAll']);

  // Blank area produces empty menu
  assert.deepEqual(buildMainContextMenuSpec({}, BASE), []);
});

test('Electron packaging and wiring contract includes link_policy, embedded routing, and open-in-browser IPC', () => {
  const root = path.resolve(__dirname, '..');
  const mainJs = fs.readFileSync(path.join(root, 'desktop/electron/main.js'), 'utf8');
  const preloadJs = fs.readFileSync(path.join(root, 'desktop/electron/preload.js'), 'utf8');
  const pkgJson = JSON.parse(fs.readFileSync(path.join(root, 'desktop/electron/package.json'), 'utf8'));
  const launcher = fs.readFileSync(path.join(root, 'scripts/veeco-electron'), 'utf8');

  assert.match(mainJs, /require\(['"]\.\/link_policy['"]\)/);
  assert.match(mainJs, /attachMainWindowLinkHandlers\(mainWin\)/);
  assert.match(mainJs, /setWindowOpenHandler/);
  assert.match(mainJs, /action === 'embedded'/);
  assert.match(mainJs, /action === 'download'/);
  assert.match(mainJs, /disposition !== 'background-tab'/);
  assert.match(mainJs, /veeco:open-in-browser/);
  assert.match(mainJs, /params\.reuseBlank/);
  assert.match(preloadJs, /veeco:open-in-browser/);
  assert.equal(pkgJson.build.files.includes('link_policy.js'), true);
  assert.match(launcher, /link_policy\.js/);
});
