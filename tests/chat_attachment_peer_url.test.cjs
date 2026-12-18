'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');

function extractFunction(src, name) {
  const marker = `function ${name}(`;
  const start = src.indexOf(marker);
  assert.ok(start >= 0, `expected ${marker} to exist`);
  let parenDepth = 0;
  let seenParamsEnd = false;
  let braceDepth = 0;
  let inStr = null;
  let escaped = false;
  for (let i = start + marker.length - 1; i < src.length; i++) {
    const ch = src[i];
    if (inStr) {
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === inStr) {
        inStr = null;
      }
      continue;
    }
    if (ch === '/' && src[i + 1] === '/') {
      const nl = src.indexOf('\n', i + 2);
      if (nl < 0) break;
      i = nl;
      continue;
    }
    if (ch === "'" || ch === '"' || ch === '`') {
      inStr = ch;
      continue;
    }
    if (!seenParamsEnd) {
      if (ch === '(') parenDepth++;
      else if (ch === ')') {
        parenDepth--;
        if (parenDepth === 0) seenParamsEnd = true;
      }
      continue;
    }
    if (ch === '{') {
      braceDepth++;
    } else if (ch === '}') {
      braceDepth--;
      if (braceDepth === 0) {
        return src.slice(start, i + 1);
      }
    }
  }
  throw new Error(`unterminated function ${name}`);
}

function makeSandbox(initialPeerId = '') {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, m => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[m]);
  const ctx = {
    activePeerId: initialPeerId,
    window: null,
    document: { querySelectorAll: () => [] },
    esc,
    ICONS: { video: 'V', play: 'P', fileText: 'F', copy: 'C', download: 'D', external: 'E', sidebar: 'S' },
    _LB_ICONS: { image: 'I', prev: '<', next: '>', rect: 'R', arrowDraw: 'A', pen: 'P', text: 'T' },
    viewUiText: s => s,
    officeUiText: s => s,
    appUiText: s => s,
    isImageAttachment: a => a?.kind === 'image' || String(a?.mime || '').startsWith('image/'),
    isVideoAttachment: a => a?.kind === 'video' || String(a?.mime || '').startsWith('video/'),
    formatVideoDuration: () => '0:05',
    formatAttSize: () => '12KB',
    withImageCopy: html => `<span class="image-copy-wrap">${html}</span>`,
    renderImageZoomBarHtml: () => '',
    formatBytes: () => '12KB',
    show: () => {},
    modal: { classList: { add: () => {} }, querySelector: () => null },
    _imgLbCleanup: null,
  };
  ctx.window = ctx;
  const box = vm.createContext(ctx);

  const appSrc = fs.readFileSync(path.join(ROOT, 'static/app.js'), 'utf8');
  const viewsSrc = fs.readFileSync(path.join(ROOT, 'static/views.js'), 'utf8');
  const officeSrc = fs.readFileSync(path.join(ROOT, 'static/office.js'), 'utf8');

  for (const fn of [
    'isLocalOnlyApiPath',
    'peerApiPath',
    'peerAssetUrl',
    'renderZoomableImageStageHtml',
    '_collectLightboxGallery',
    'openVideoLightbox',
    'buildArtifactPreviewBodyHtml',
  ]) {
    vm.runInContext(extractFunction(appSrc, fn), box);
  }
  vm.runInContext(extractFunction(viewsSrc, 'renderCfAttachments'), box);
  vm.runInContext(extractFunction(viewsSrc, 'renderComposerAttItemHtml'), box);
  vm.runInContext(extractFunction(officeSrc, 'renderOfficeAttachments'), box);

  return { box, appSrc, viewsSrc, officeSrc };
}

const SAMPLE_ATTS = [
  {
    id: '0123456789abcdef01234567',
    filename: 'demo-shot.png',
    mime: 'image/png',
    kind: 'image',
    size: 12345,
    url: '/api/office/upload/0123456789abcdef01234567',
  },
  {
    id: 'abcdef0123456789abcdef01',
    filename: 'demo-clip.mp4',
    mime: 'video/mp4',
    kind: 'video',
    size: 54321,
    duration: 5,
    url: '/api/office/upload/abcdef0123456789abcdef01',
    poster_url: '/api/office/upload/abcdef0123456789abcdef01?poster=1',
  },
  {
    id: 'fedcba9876543210fedcba98',
    filename: 'notes.pdf',
    mime: 'application/pdf',
    kind: 'file',
    size: 9876,
    url: '/api/office/upload/fedcba9876543210fedcba98',
  },
];

test('renderCfAttachments and renderOfficeAttachments proxy upload URLs when viewing a remote peer', () => {
  const { box } = makeSandbox('dev_demo_peer');
  const expectedPrefix = '/api/peers/dev_demo_peer/proxy';

  for (const html of [box.renderCfAttachments(SAMPLE_ATTS), box.renderOfficeAttachments(SAMPLE_ATTS)]) {
    assert.ok(html.includes(`src="${expectedPrefix}/api/office/upload/0123456789abcdef01234567"`));
    assert.ok(html.includes(`data-key="${expectedPrefix}/api/office/upload/0123456789abcdef01234567"`));
    assert.ok(html.includes(`src="${expectedPrefix}/api/office/upload/abcdef0123456789abcdef01?poster=1"`));
    assert.ok(html.includes(`data-key="${expectedPrefix}/api/office/upload/abcdef0123456789abcdef01"`));
    assert.ok(html.includes(`data-poster="${expectedPrefix}/api/office/upload/abcdef0123456789abcdef01?poster=1"`));
    assert.ok(html.includes(`href="${expectedPrefix}/api/office/upload/fedcba9876543210fedcba98"`));
    assert.ok(!html.includes('src="/api/office/upload/'), 'must not emit unproxied upload img src');
    assert.ok(!html.includes('href="/api/office/upload/'), 'must not emit unproxied upload file href');
  }

  // Matches composer preview strip behavior and remains idempotent for already-proxied URLs
  const alreadyProxied = [{
    ...SAMPLE_ATTS[0],
    url: `${expectedPrefix}/api/office/upload/0123456789abcdef01234567`,
  }];
  const idemHtml = box.renderCfAttachments(alreadyProxied);
  assert.ok(!idemHtml.includes(`${expectedPrefix}${expectedPrefix}`), 'must not double-prefix proxied URLs');
  assert.ok(idemHtml.includes(`src="${expectedPrefix}/api/office/upload/0123456789abcdef01234567"`));
});

test('renderCfAttachments keeps local upload URLs unchanged when no remote peer is active', () => {
  const { box } = makeSandbox('');
  const html = box.renderCfAttachments(SAMPLE_ATTS);
  assert.ok(html.includes('src="/api/office/upload/0123456789abcdef01234567"'));
  assert.ok(html.includes('src="/api/office/upload/abcdef0123456789abcdef01?poster=1"'));
  assert.ok(html.includes('href="/api/office/upload/fedcba9876543210fedcba98"'));
  assert.ok(!html.includes('/api/peers/'));
});

test('lightbox and artifact image preview helpers resolve remote peer asset URLs', () => {
  const { box } = makeSandbox('dev_demo_peer');
  const expectedPrefix = '/api/peers/dev_demo_peer/proxy';

  const stageHtml = box.renderZoomableImageStageHtml('/api/office/upload/0123456789abcdef01234567', 'shot');
  assert.ok(stageHtml.includes(`src="${expectedPrefix}/api/office/upload/0123456789abcdef01234567"`));

  const inlineArt = box.buildArtifactPreviewBodyHtml(
    { kind: 'image', url: '/api/artifact/art_123/raw', meta: { name: 'out.png' } },
    { inModal: false },
  );
  assert.ok(inlineArt.includes(`src="${expectedPrefix}/api/artifact/art_123/raw"`));
  assert.ok(inlineArt.includes(`data-key="${expectedPrefix}/api/artifact/art_123/raw"`));

  const modalArt = box.buildArtifactPreviewBodyHtml(
    { kind: 'image', url: '/api/artifact/art_123/raw', meta: { name: 'out.png' } },
    { inModal: true },
  );
  assert.ok(modalArt.includes(`src="${expectedPrefix}/api/artifact/art_123/raw"`));

  const fakeTrigger = {
    closest: () => ({
      querySelectorAll: () => [
        { dataset: { key: '/api/office/upload/0123456789abcdef01234567', caption: 'A' }, querySelector: () => null },
        { dataset: { key: `${expectedPrefix}/api/office/upload/0123456789abcdef01234567`, caption: 'A dup' }, querySelector: () => null },
      ],
    }),
  };
  const gallery = box._collectLightboxGallery('/api/office/upload/0123456789abcdef01234567', 'A', fakeTrigger);
  assert.equal(gallery.items.length, 1, 'should deduplicate raw and proxied gallery entries');
  assert.equal(gallery.items[0].url, `${expectedPrefix}/api/office/upload/0123456789abcdef01234567`);

  let shownHtml = '';
  box.show = (_title, html) => { shownHtml = html; };
  box.openVideoLightbox(
    '/api/office/upload/abcdef0123456789abcdef01',
    'clip.mp4',
    '/api/office/upload/abcdef0123456789abcdef01?poster=1',
  );
  assert.ok(shownHtml.includes(`src="${expectedPrefix}/api/office/upload/abcdef0123456789abcdef01"`));
  assert.ok(shownHtml.includes(`poster="${expectedPrefix}/api/office/upload/abcdef0123456789abcdef01?poster=1"`));
  assert.ok(shownHtml.includes(`href="${expectedPrefix}/api/office/upload/abcdef0123456789abcdef01"`));
});

test('local clipboard relay still fetches from local host while composer/artifact strips use peerAssetUrl', () => {
  const viewsSrc = fs.readFileSync(path.join(ROOT, 'static/views.js'), 'utf8');
  const officeSrc = fs.readFileSync(path.join(ROOT, 'static/office.js'), 'utf8');
  const mobileSrc = fs.readFileSync(path.join(ROOT, 'static/mobile_codex.js'), 'utf8');
  const appSrc = fs.readFileSync(path.join(ROOT, 'static/app.js'), 'utf8');

  const relayStart = viewsSrc.indexOf('const relayLocalAttachmentsToActivePeer=');
  const relayEnd = viewsSrc.indexOf('const importViaClipboardMedia=', relayStart);
  assert.ok(relayStart > 0 && relayEnd > relayStart);
  const relayBody = viewsSrc.slice(relayStart, relayEnd);
  assert.ok(relayBody.includes("fetch(a.url,{credentials:'same-origin'})"), 'clipboard relay must read locally staged file');

  const openImgBody = extractFunction(appSrc, 'openImageLightbox');
  assert.ok(openImgBody.includes('peerAssetUrl(rawClean)'));

  assert.ok(!viewsSrc.includes('src="${esc(a.url)}"'));
  assert.ok(!viewsSrc.includes('src="${esc(a.poster_url)}"'));
  assert.ok(!viewsSrc.includes('src="${esc(it.raw_url||it.download_url)}"'));
  assert.ok(!officeSrc.includes('src="${esc(a.url)}"'));
  assert.ok(!officeSrc.includes('src="${esc(a.poster_url)}"'));
  assert.ok(!mobileSrc.includes('src="${esc(a.url)}"'));
  assert.ok(!mobileSrc.includes('src="${esc(a.poster_url)}"'));
});
