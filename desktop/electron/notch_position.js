'use strict';

const fs = require('node:fs');
const path = require('node:path');

function normalizeNotchOffsetX(value) {
  if (typeof value !== 'number' && typeof value !== 'string') return 0;
  if (typeof value === 'string' && value.trim() === '') return 0;
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  const rounded = Math.round(n);
  return Object.is(rounded, -0) ? 0 : rounded;
}

function resolveFiniteNumber(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

function clampNotchOffsetX({ offsetX, centerScreenX, stageWidth, boundsX, boundsWidth }) {
  const safeOffset = normalizeNotchOffsetX(offsetX);
  const bx = resolveFiniteNumber(boundsX, 0);
  const bw = resolveFiniteNumber(boundsWidth, 0);
  const sw = resolveFiniteNumber(stageWidth, 0);
  const cx = resolveFiniteNumber(centerScreenX, bx + bw / 2);
  if (sw >= bw) return 0;
  const minOffset = Math.ceil(bx + sw / 2 - cx);
  const maxOffset = Math.floor(bx + bw - sw / 2 - cx);
  const clamped = Math.max(minOffset, Math.min(maxOffset, safeOffset));
  return Object.is(clamped, -0) ? 0 : clamped;
}

function computeStageX({ centerScreenX, offsetX, stageWidth, boundsX, boundsWidth }) {
  const bx = resolveFiniteNumber(boundsX, 0);
  const bw = resolveFiniteNumber(boundsWidth, 0);
  const sw = resolveFiniteNumber(stageWidth, 0);
  const cx = resolveFiniteNumber(centerScreenX, bx + bw / 2);
  if (sw >= bw) return Math.round(bx);
  const safeOffset = normalizeNotchOffsetX(offsetX);
  const minStageX = bx;
  const maxStageX = bx + bw - sw;
  return Math.max(minStageX, Math.min(maxStageX, Math.round(cx + safeOffset - sw / 2)));
}

function readNotchPrefs(filePath) {
  try {
    const raw = fs.readFileSync(filePath, 'utf8');
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return { offsetX: 0 };
    return { offsetX: normalizeNotchOffsetX(parsed.offsetX) };
  } catch {
    return { offsetX: 0 };
  }
}

function writeNotchPrefs(filePath, prefs = {}) {
  try {
    const dir = path.dirname(filePath);
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
    const data = { offsetX: normalizeNotchOffsetX(prefs.offsetX) };
    fs.writeFileSync(filePath, JSON.stringify(data, null, 2) + '\n', { encoding: 'utf8', mode: 0o600 });
    return true;
  } catch {
    return false;
  }
}

module.exports = {
  normalizeNotchOffsetX,
  clampNotchOffsetX,
  computeStageX,
  readNotchPrefs,
  writeNotchPrefs,
};
