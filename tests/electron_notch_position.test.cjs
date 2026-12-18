'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const {
  normalizeNotchOffsetX,
  clampNotchOffsetX,
  computeStageX,
  readNotchPrefs,
  writeNotchPrefs,
} = require('../desktop/electron/notch_position');

test('normalizeNotchOffsetX rejects non-numeric values and rounds finite numbers', () => {
  assert.equal(normalizeNotchOffsetX(undefined), 0);
  assert.equal(normalizeNotchOffsetX(null), 0);
  assert.equal(normalizeNotchOffsetX(true), 0);
  assert.equal(normalizeNotchOffsetX([12]), 0);
  assert.equal(normalizeNotchOffsetX(''), 0);
  assert.equal(normalizeNotchOffsetX('abc'), 0);
  assert.equal(normalizeNotchOffsetX(NaN), 0);
  assert.equal(normalizeNotchOffsetX(Infinity), 0);
  assert.equal(normalizeNotchOffsetX(-Infinity), 0);
  assert.equal(normalizeNotchOffsetX(12.6), 13);
  assert.equal(normalizeNotchOffsetX(-45.2), -45);
  assert.equal(normalizeNotchOffsetX(0), 0);
});

test('clampNotchOffsetX and computeStageX keep stage within display bounds', () => {
  const base = { centerScreenX: 720, stageWidth: 412, boundsX: 0, boundsWidth: 1440 };

  assert.equal(clampNotchOffsetX({ ...base, offsetX: 0 }), 0);
  assert.equal(computeStageX({ ...base, offsetX: 0 }), 514);

  assert.equal(clampNotchOffsetX({ ...base, offsetX: -200 }), -200);
  assert.equal(computeStageX({ ...base, offsetX: -200 }), 314);

  assert.equal(clampNotchOffsetX({ ...base, offsetX: -9999 }), -514);
  assert.equal(computeStageX({ ...base, offsetX: -9999 }), 0);

  assert.equal(clampNotchOffsetX({ ...base, offsetX: 9999 }), 514);
  assert.equal(computeStageX({ ...base, offsetX: 9999 }), 1028);
});

test('clampNotchOffsetX handles centerScreenX=0, negative display origin, odd stageWidth, and narrow displays', () => {
  // Display spanning x=0 with centerScreenX === 0
  const zeroCenter = { centerScreenX: 0, stageWidth: 400, boundsX: -500, boundsWidth: 1400 };
  assert.equal(computeStageX({ ...zeroCenter, offsetX: 0 }), -200);

  // Secondary display with negative origin
  const leftDisp = { centerScreenX: -960, stageWidth: 400, boundsX: -1920, boundsWidth: 1920 };
  assert.equal(clampNotchOffsetX({ ...leftDisp, offsetX: -2000 }), -760);
  assert.equal(computeStageX({ ...leftDisp, offsetX: -2000 }), -1920);
  assert.equal(clampNotchOffsetX({ ...leftDisp, offsetX: 2000 }), 760);
  assert.equal(computeStageX({ ...leftDisp, offsetX: 2000 }), -400);

  // Odd stageWidth stays inside [boundsX, boundsX + boundsWidth - stageWidth]
  const oddStage = { centerScreenX: 720, stageWidth: 441, boundsX: 0, boundsWidth: 1440 };
  const clampedLeft = clampNotchOffsetX({ ...oddStage, offsetX: -9999 });
  const clampedRight = clampNotchOffsetX({ ...oddStage, offsetX: 9999 });
  assert.ok(computeStageX({ ...oddStage, offsetX: clampedLeft }) >= 0);
  assert.ok(computeStageX({ ...oddStage, offsetX: clampedRight }) <= 1440 - 441);

  // Narrow display where stageWidth >= boundsWidth
  const narrow = { centerScreenX: 200, stageWidth: 420, boundsX: 0, boundsWidth: 400 };
  assert.equal(clampNotchOffsetX({ ...narrow, offsetX: 150 }), 0);
  assert.equal(computeStageX({ ...narrow, offsetX: 150 }), 0);
});

test('readNotchPrefs falls back to offsetX 0 on missing or corrupt files', () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'veeco-notch-test-'));
  try {
    assert.deepEqual(readNotchPrefs(path.join(tmpDir, 'missing.json')), { offsetX: 0 });

    const corrupt = path.join(tmpDir, 'corrupt.json');
    fs.writeFileSync(corrupt, '{bad json', 'utf8');
    assert.deepEqual(readNotchPrefs(corrupt), { offsetX: 0 });

    const nonObj = path.join(tmpDir, 'nonobj.json');
    fs.writeFileSync(nonObj, 'null', 'utf8');
    assert.deepEqual(readNotchPrefs(nonObj), { offsetX: 0 });

    const badField = path.join(tmpDir, 'badfield.json');
    fs.writeFileSync(badField, JSON.stringify({ offsetX: true }), 'utf8');
    assert.deepEqual(readNotchPrefs(badField), { offsetX: 0 });
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('writeNotchPrefs persists rounded offsetX and readNotchPrefs reads it back', () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'veeco-notch-test-'));
  try {
    const file = path.join(tmpDir, 'nested', 'veeco-notch-prefs.json');
    assert.equal(writeNotchPrefs(file, { offsetX: -237.6 }), true);
    assert.deepEqual(readNotchPrefs(file), { offsetX: -238 });
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
