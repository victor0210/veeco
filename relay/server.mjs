#!/usr/bin/env node
/**
 * Veeco Multi-Tenant HTTPS Relay Server (Node.js 24+ stdlib, zero external deps).
 *
 * Architecture:
 * - Desktop Mac clients connect outbound via WSS to /_relay/connect and register
 *   a persistent high-entropy node_id + node_secret.
 * - Mobile native apps (iOS / Android) send standard HTTPS + SSE requests to:
 *       https://m.veeco.dev/t/<node_id>/health
 *       https://m.veeco.dev/t/<node_id>/api/...
 * - Request/response bodies stream in 64KB raw binary frames over the node's WS
 *   tunnel so large phone photos (up to 25MB) and videos (up to 120MB) transfer
 *   smoothly with minimal server RAM.
 * - Live screen/browser streaming endpoints and desktop-only endpoints are hard-blocked.
 * - Zero payload/body/cookie logging; no business data persisted on disk.
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { acceptWebSocketUpgrade } from './ws_server.mjs';

const BIN_KIND_REQ_BODY = 0x01;
const BIN_KIND_RES_BODY = 0x02;
const BIN_KIND_LIVE_FRAME = 0x03;
const BIN_HEADER_LEN = 17; // 1 byte kind + 16 ASCII hex chars reqId
const MAX_WS_CHUNK_BYTES = 256 * 1024;
const WS_HIGH_WATER_BYTES = 4 * 1024 * 1024;
const LIVE_FRAME_HIGH_WATER_BYTES = 512 * 1024;

const NODE_ID_RE = /^[a-zA-Z0-9_-]{16,64}$/;

const BLOCKED_PREFIXES = [
  '/api/browser/stream/',
  '/api/browser/ws/',
  '/api/browser/frame/',
  '/api/remote-screen/',
  '/api/internal/',
  '/api/browser/ext/',
  '/api/desktop/',
  '/api/notch/',
  '/api/peers/pair',
  '/api/peers/remove',
  '/api/peers/update',
  '/api/peers/discover',
];

const BLOCKED_EXACT = new Set([
  '/api/tab-bridge/snapshot',
  '/api/providers/agents/register',
]);

const HOP_BY_HOP_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailers',
  'transfer-encoding',
  'upgrade',
  'host',
  'x-veeco-remote-gateway',
  'x-veeco-remote-relay',
]);

const STRIP_RESPONSE_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailers',
  'transfer-encoding',
  'upgrade',
  'server',
  'date',
]);

export function classifySubpath(pathname, opts = {}) {
  const clean = String(pathname || '/');
  const allowLiveStage = opts.allowLiveStage !== false;
  if (clean.startsWith('/api/live-stage/')) {
    if (!allowLiveStage) {
      return { allowed: false, status: 403, error: '当前云中继节点未开启 Live Stage 实时画面通道' };
    }
    return { allowed: true, status: 200, error: '' };
  }
  if (BLOCKED_EXACT.has(clean) || BLOCKED_PREFIXES.some((p) => clean.startsWith(p))) {
    return { allowed: false, status: 403, error: '该实时推流或桌面专享接口已在中继层禁用' };
  }
  if (clean.startsWith('/api/peers/') && clean.includes('/proxy/')) {
    const subIdx = clean.indexOf('/proxy/');
    const subPath = '/' + clean.slice(subIdx + '/proxy/'.length).replace(/^\/+/, '');
    if (
      subPath.startsWith('/api/peers/')
      || (!allowLiveStage && subPath.startsWith('/api/live-stage/'))
      || BLOCKED_EXACT.has(subPath)
      || BLOCKED_PREFIXES.some((p) => subPath.startsWith(p))
    ) {
      return { allowed: false, status: 403, error: '禁止多跳跨机代理或受限桌面接口' };
    }
  }
  if (clean === '/health' || clean.startsWith('/api/')) {
    return { allowed: true, status: 200, error: '' };
  }
  return {
    allowed: false,
    status: 404,
    error: 'Veeco 云中继仅面向移动端 App API，不提供网页静态入口',
  };
}

function sha256Hex(str) {
  return crypto.createHash('sha256').update(String(str)).digest('hex');
}

function timingSafeHexEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  try {
    return crypto.timingSafeEqual(Buffer.from(a, 'utf8'), Buffer.from(b, 'utf8'));
  } catch {
    return false;
  }
}

function packBinaryFrame(kind, reqId, chunk) {
  const out = Buffer.allocUnsafe(BIN_HEADER_LEN + chunk.length);
  out[0] = kind;
  out.write(reqId, 1, 16, 'ascii');
  if (chunk.length > 0) chunk.copy(out, BIN_HEADER_LEN);
  return out;
}

function getClientIp(req, trustProxy) {
  if (trustProxy) {
    const xff = req.headers['x-forwarded-for'];
    if (typeof xff === 'string' && xff.trim()) {
      const first = xff.split(',')[0].trim();
      if (first) return first;
    }
    const realIp = req.headers['x-real-ip'];
    if (typeof realIp === 'string' && realIp.trim()) return realIp.trim();
  }
  return req.socket?.remoteAddress || 'unknown';
}

function sendJson(res, status, obj, extraHeaders = {}) {
  if (res.writableEnded || res.destroyed) return;
  const body = Buffer.from(JSON.stringify(obj), 'utf8');
  const headers = {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': String(body.length),
    'Cache-Control': 'no-store',
    'X-Robots-Tag': 'noindex, nofollow',
    'X-Content-Type-Options': 'nosniff',
    ...extraHeaders,
  };
  if (!res.headersSent) {
    res.writeHead(status, headers);
  }
  res.end(body);
}

class NodeRegistry {
  constructor(filePath) {
    this.filePath = filePath;
    this.records = new Map();
    this._saveTimer = null;
    this._load();
  }

  _load() {
    if (!this.filePath) return;
    try {
      if (!fs.existsSync(this.filePath)) return;
      const raw = JSON.parse(fs.readFileSync(this.filePath, 'utf8'));
      if (raw && typeof raw === 'object') {
        for (const [nodeId, rec] of Object.entries(raw)) {
          if (NODE_ID_RE.test(nodeId) && rec && typeof rec.secret_hash === 'string') {
            this.records.set(nodeId, {
              secret_hash: rec.secret_hash,
              created_at: Number(rec.created_at) || Date.now(),
              last_seen_at: Number(rec.last_seen_at) || Date.now(),
            });
          }
        }
      }
    } catch {
      // Corrupt registry should not crash startup; start empty.
    }
  }

  verifyOrClaim(nodeId, nodeSecret) {
    const hash = sha256Hex(nodeSecret);
    const existing = this.records.get(nodeId);
    const now = Date.now();
    if (existing) {
      if (!timingSafeHexEqual(existing.secret_hash, hash)) {
        return false;
      }
      existing.last_seen_at = now;
      this._scheduleSave();
      return true;
    }
    this.records.set(nodeId, {
      secret_hash: hash,
      created_at: now,
      last_seen_at: now,
    });
    this._scheduleSave();
    return true;
  }

  _scheduleSave() {
    if (!this.filePath || this._saveTimer) return;
    this._saveTimer = setTimeout(() => {
      this._saveTimer = null;
      this.flushSync();
    }, 500);
    if (this._saveTimer.unref) this._saveTimer.unref();
  }

  flushSync() {
    if (!this.filePath) return;
    try {
      const dir = path.dirname(this.filePath);
      fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
      const obj = Object.fromEntries(this.records.entries());
      const tmp = `${this.filePath}.${process.pid}.tmp`;
      fs.writeFileSync(tmp, JSON.stringify(obj), { mode: 0o600 });
      fs.renameSync(tmp, this.filePath);
    } catch {
      // best effort persistence
    }
  }
}

class SlidingRateLimiter {
  constructor(maxHits, windowMs) {
    this.maxHits = maxHits;
    this.windowMs = windowMs;
    this.buckets = new Map();
  }

  allow(key) {
    const now = Date.now();
    const cutoff = now - this.windowMs;
    let arr = this.buckets.get(key);
    if (!arr) {
      arr = [];
      this.buckets.set(key, arr);
    }
    while (arr.length && arr[0] <= cutoff) arr.shift();
    if (arr.length >= this.maxHits) return false;
    arr.push(now);
    if (this.buckets.size > 10000) {
      for (const [k, v] of this.buckets.entries()) {
        if (!v.length || v[v.length - 1] <= cutoff) this.buckets.delete(k);
      }
    }
    return true;
  }
}

export function createRelayServer(userOptions = {}) {
  const statePathEnv = process.env.VEECO_RELAY_STATE_PATH || '';
  const defaultDataDir = statePathEnv
    ? path.dirname(statePathEnv)
    : process.env.RELAY_DATA_DIR || path.join(path.dirname(fileURLToPath(import.meta.url)), 'data');
  const rawAllowLive = process.env.RELAY_ALLOW_LIVE_STAGE ?? process.env.VEECO_RELAY_ALLOW_LIVE_STAGE;
  const options = {
    host: userOptions.host ?? process.env.RELAY_HOST ?? process.env.VEECO_RELAY_HOST ?? '127.0.0.1',
    port: Number(userOptions.port ?? process.env.RELAY_PORT ?? process.env.VEECO_RELAY_PORT ?? 8790),
    publicOrigin: String(
      userOptions.publicOrigin ?? process.env.RELAY_PUBLIC_ORIGIN ?? process.env.VEECO_RELAY_PUBLIC_ORIGIN ?? 'https://m.veeco.dev'
    ).replace(/\/+$/, ''),
    dataDir: userOptions.dataDir !== undefined ? userOptions.dataDir : defaultDataDir,
    statePath: userOptions.statePath ?? statePathEnv,
    maxBodyBytes: Number(
      userOptions.maxBodyBytes ??
        process.env.RELAY_MAX_BODY_BYTES ??
        process.env.VEECO_RELAY_MAX_UPLOAD_BYTES ??
        134_217_728
    ), // 128 MB
    maxInflightPerNode: Number(
      userOptions.maxInflightPerNode ?? process.env.RELAY_MAX_INFLIGHT_PER_NODE ?? 40
    ),
    maxLiveStreamsPerNode: Number(
      userOptions.maxLiveStreamsPerNode ?? process.env.RELAY_MAX_LIVE_STREAMS_PER_NODE ?? 2
    ),
    allowLiveStage:
      userOptions.allowLiveStage !== undefined
        ? Boolean(userOptions.allowLiveStage)
        : rawAllowLive !== '0' && String(rawAllowLive || '').toLowerCase() !== 'false',
    maxNodesPerIp: Number(
      userOptions.maxNodesPerIp ?? process.env.RELAY_MAX_NODES_PER_IP ?? 20
    ),
    pingIntervalMs: Number(
      userOptions.pingIntervalMs ?? process.env.RELAY_PING_MS ?? 25_000
    ),
    idleTimeoutMs: Number(
      userOptions.idleTimeoutMs ?? process.env.RELAY_IDLE_TIMEOUT_MS ?? 75_000
    ),
    requestHeaderTimeoutMs: Number(
      userOptions.requestHeaderTimeoutMs ?? process.env.RELAY_REQ_HEADER_TIMEOUT_MS ?? 180_000
    ),
    pairRateLimitMax: Number(
      userOptions.pairRateLimitMax ?? process.env.RELAY_PAIR_RATE_MAX ?? 25
    ),
    pairRateLimitWindowMs: Number(
      userOptions.pairRateLimitWindowMs ?? process.env.RELAY_PAIR_RATE_WINDOW_MS ?? 300_000
    ),
    trustProxy:
      userOptions.trustProxy !== undefined
        ? Boolean(userOptions.trustProxy)
        : process.env.RELAY_TRUST_PROXY !== '0',
  };

  const registryPath = options.statePath || (options.dataDir ? path.join(options.dataDir, 'nodes.json') : null);
  const registry = new NodeRegistry(registryPath);
  const pairLimiter = new SlidingRateLimiter(
    options.pairRateLimitMax,
    options.pairRateLimitWindowMs
  );

  /** @type {Map<string, {nodeId: string, ip: string, ws: any, hostname: string, connectedAt: number, inflight: Map<string, any>}>} */
  const onlineNodes = new Map();
  /** @type {Map<string, number>} */
  const nodesPerIp = new Map();
  const startedAt = Date.now();

  function incIpCount(ip) {
    nodesPerIp.set(ip, (nodesPerIp.get(ip) || 0) + 1);
  }

  function decIpCount(ip) {
    const next = (nodesPerIp.get(ip) || 1) - 1;
    if (next <= 0) nodesPerIp.delete(ip);
    else nodesPerIp.set(ip, next);
  }

  function failInflight(entry, status, message) {
    if (entry.done) return;
    entry.done = true;
    if (entry.headerTimer) {
      clearTimeout(entry.headerTimer);
      entry.headerTimer = null;
    }
    if (entry.drainHandler) {
      entry.ws.off('drain', entry.drainHandler);
      entry.drainHandler = null;
    }
    const res = entry.res;
    if (!res.writableEnded && !res.destroyed) {
      if (!res.headersSent) {
        sendJson(res, status, { error: message });
      } else {
        try {
          res.end();
        } catch {
          // ignore
        }
      }
    }
  }

  function detachNode(session) {
    if (onlineNodes.get(session.nodeId) === session) {
      onlineNodes.delete(session.nodeId);
    }
    if (session._countedIp) {
      session._countedIp = false;
      decIpCount(session.ip);
    }
    for (const [reqId, entry] of session.inflight.entries()) {
      session.inflight.delete(reqId);
      failInflight(entry, 502, '目标 Mac 终端隧道已断开，请稍后重试');
    }
  }

  function handleNodeControl(session, rawText) {
    let msg;
    try {
      msg = JSON.parse(rawText);
    } catch {
      return;
    }
    if (!msg || typeof msg !== 'object') return;
    const type = String(msg.type || '');

    if (type === 'ping') {
      session.ws.sendText(JSON.stringify({ type: 'pong', ts: Date.now() }));
      return;
    }
    if (type === 'pong') {
      return;
    }

    const reqId = String(msg.id || '');
    const entry = session.inflight.get(reqId);
    if (!entry) return;

    if (type === 'res_start') {
      if (entry.headersSent || entry.done) return;
      entry.headersSent = true;
      if (entry.headerTimer) {
        clearTimeout(entry.headerTimer);
        entry.headerTimer = null;
      }
      const status = Math.max(100, Math.min(599, Number(msg.status) || 502));
      const outHeaders = {
        'X-Robots-Tag': 'noindex, nofollow',
      };
      const setCookies = [];
      let contentType = '';
      if (Array.isArray(msg.headers)) {
        for (const pair of msg.headers) {
          if (!Array.isArray(pair) || pair.length < 2) continue;
          const k = String(pair[0] || '').trim();
          const v = String(pair[1] ?? '');
          const kl = k.toLowerCase();
          if (!k || STRIP_RESPONSE_HEADERS.has(kl)) continue;
          if (kl === 'set-cookie') {
            setCookies.push(v);
            continue;
          }
          if (kl === 'content-type') contentType = v.toLowerCase();
          outHeaders[k] = v;
        }
      }
      if (setCookies.length) {
        outHeaders['Set-Cookie'] = setCookies;
      }
      if (contentType.includes('text/event-stream')) {
        outHeaders['X-Accel-Buffering'] = 'no';
        outHeaders['Cache-Control'] = 'no-cache';
        delete outHeaders['Content-Length'];
        delete outHeaders['content-length'];
      }
      if (!entry.res.headersSent && !entry.res.destroyed) {
        entry.res.writeHead(status, outHeaders);
        if (typeof entry.res.flushHeaders === 'function') {
          entry.res.flushHeaders();
        }
      }
      return;
    }

    if (type === 'res_end') {
      session.inflight.delete(reqId);
      entry.done = true;
      if (entry.headerTimer) {
        clearTimeout(entry.headerTimer);
        entry.headerTimer = null;
      }
      if (!entry.res.writableEnded && !entry.res.destroyed) {
        if (!entry.headersSent && !entry.res.headersSent) {
          sendJson(entry.res, 502, { error: 'Mac 终端未返回响应头' });
        } else {
          entry.res.end();
        }
      }
      return;
    }

    if (type === 'res_abort') {
      session.inflight.delete(reqId);
      const errMsg = String(msg.reason || 'Mac 终端处理请求失败');
      const status = Number(msg.status) || 502;
      failInflight(entry, status, errMsg);
    }
  }

  function handleNodeBinary(session, buf) {
    if (!buf || buf.length < BIN_HEADER_LEN) return;
    const kind = buf[0];
    if (kind !== BIN_KIND_RES_BODY && kind !== BIN_KIND_LIVE_FRAME) return;
    const reqId = buf.subarray(1, BIN_HEADER_LEN).toString('ascii');
    const entry = session.inflight.get(reqId);
    if (!entry || entry.done || !entry.headersSent) return;
    if (entry.res.destroyed || entry.res.writableEnded) {
      session.inflight.delete(reqId);
      entry.done = true;
      session.ws.sendText(JSON.stringify({ type: 'req_abort', id: reqId, reason: 'client closed' }));
      return;
    }
    // Droppable media frame backpressure: drop stale 0x03 Live Stage frames instead of stalling control traffic.
    if (kind === BIN_KIND_LIVE_FRAME && entry.res.writableLength > LIVE_FRAME_HIGH_WATER_BYTES) {
      return;
    }
    const payload = buf.subarray(BIN_HEADER_LEN);
    if (payload.length > 0) {
      entry.res.write(payload);
    }
  }

  function handleNodeUpgrade(req, socket, head) {
    const ip = getClientIp(req, options.trustProxy);
    const ws = acceptWebSocketUpgrade(req, socket, head, {
      maxMessageBytes: 2 * 1024 * 1024,
    });
    if (!ws) return;

    let session = null;
    const regTimer = setTimeout(() => {
      if (!session) {
        ws.close(4008, 'registration timeout');
      }
    }, 10_000);
    if (regTimer.unref) regTimer.unref();

    ws.on('text', (rawText) => {
      if (!session) {
        let msg;
        try {
          msg = JSON.parse(rawText);
        } catch {
          ws.close(4002, 'invalid json');
          return;
        }
        if (!msg || msg.type !== 'register') {
          ws.close(4002, 'expected register');
          return;
        }
        const nodeId = String(msg.node_id || '').trim();
        const nodeSecret = String(msg.node_secret || '').trim();
        const hostname = String(msg.hostname || '').trim().slice(0, 64);

        if (!NODE_ID_RE.test(nodeId) || nodeSecret.length < 24 || nodeSecret.length > 256) {
          ws.sendText(JSON.stringify({ type: 'error', code: 400, error: '无效的 node_id 或 node_secret' }));
          ws.close(4003, 'invalid credentials format');
          return;
        }

        const existingForNode = onlineNodes.get(nodeId);
        const currentIpCount = nodesPerIp.get(ip) || 0;
        const willAddIpSlot = !(existingForNode && existingForNode.ip === ip);
        if (willAddIpSlot && currentIpCount >= options.maxNodesPerIp) {
          ws.sendText(JSON.stringify({ type: 'error', code: 429, error: '当前出口 IP 在线节点数已达上限' }));
          ws.close(4029, 'too many nodes per ip');
          return;
        }

        if (!registry.verifyOrClaim(nodeId, nodeSecret)) {
          ws.sendText(JSON.stringify({ type: 'error', code: 403, error: 'node_id 密钥校验失败' }));
          ws.close(4003, 'secret mismatch');
          return;
        }

        clearTimeout(regTimer);

        if (existingForNode) {
          detachNode(existingForNode);
          existingForNode.ws.close(4001, 'replaced by newer connection');
        }

        session = {
          nodeId,
          ip,
          ws,
          hostname,
          connectedAt: Date.now(),
          inflight: new Map(),
          _countedIp: true,
        };
        incIpCount(ip);
        onlineNodes.set(nodeId, session);

        ws.sendText(
          JSON.stringify({
            type: 'registered',
            node_id: nodeId,
            version: 2,
            capabilities: {
              live_stage: Boolean(options.allowLiveStage),
              binary_live_frame: true,
            },
            public_url: `${options.publicOrigin}/t/${nodeId}`,
            max_body_bytes: options.maxBodyBytes,
            ping_ms: options.pingIntervalMs,
          })
        );
        return;
      }

      handleNodeControl(session, rawText);
    });

    ws.on('binary', (buf) => {
      if (!session) return;
      handleNodeBinary(session, buf);
    });

    ws.on('error', () => {
      clearTimeout(regTimer);
      if (session) detachNode(session);
    });

    ws.on('close', () => {
      clearTimeout(regTimer);
      if (session) detachNode(session);
    });
  }

  function handleTunneledHttp(req, res, nodeId, subpathWithQuery, pathname) {
    const policy = classifySubpath(pathname, { allowLiveStage: options.allowLiveStage });
    if (!policy.allowed) {
      sendJson(res, policy.status, { error: policy.error });
      return;
    }

    if (pathname === '/api/pair') {
      const ip = getClientIp(req, options.trustProxy);
      if (!pairLimiter.allow(ip)) {
        sendJson(res, 429, { error: '配对请求过于频繁，请稍后再试' });
        return;
      }
    }

    const session = onlineNodes.get(nodeId);
    if (!session || session.ws.closed) {
      sendJson(res, 503, {
        error: '目标 Mac 终端当前离线，请确认电脑已联网且 Veeco 后台正在运行',
        offline: true,
      });
      return;
    }

    if (session.inflight.size >= options.maxInflightPerNode) {
      sendJson(res, 429, { error: '该终端并发请求数过多，请稍后重试' });
      return;
    }
    const isLiveStreamReq =
      pathname.startsWith('/api/live-stage/stream')
      || (pathname.startsWith('/api/peers/') && pathname.includes('/proxy/api/live-stage/stream'));
    if (isLiveStreamReq) {
      let liveCount = 0;
      for (const e of session.inflight.values()) {
        if (e.isLiveStream) liveCount += 1;
      }
      if (liveCount >= options.maxLiveStreamsPerNode) {
        sendJson(res, 429, { error: '该终端实时画面并发路数已满，请先关闭旧窗口' });
        return;
      }
    }

    const rawContentLen = req.headers['content-length'];
    let declaredLen = null;
    if (rawContentLen !== undefined && String(rawContentLen).trim() !== '') {
      const parsedLen = Number(rawContentLen);
      if (!Number.isFinite(parsedLen) || parsedLen < 0) {
        sendJson(res, 400, { error: '无效的 Content-Length' });
        return;
      }
      if (parsedLen > options.maxBodyBytes) {
        const mb = Math.floor(options.maxBodyBytes / (1024 * 1024));
        sendJson(res, 413, { error: `上传内容超过中继 ${mb}MB 上限` });
        return;
      }
      declaredLen = parsedLen;
    }

    const reqId = crypto.randomBytes(8).toString('hex'); // 16 ASCII hex chars
    const fwdHeaders = [];
    for (let i = 0; i < req.rawHeaders.length; i += 2) {
      const k = req.rawHeaders[i];
      const v = req.rawHeaders[i + 1];
      const kl = k.toLowerCase();
      if (HOP_BY_HOP_HEADERS.has(kl)) continue;
      fwdHeaders.push([k, v]);
    }
    fwdHeaders.push(['X-Veeco-Remote-Gateway', '1']);
    fwdHeaders.push(['X-Veeco-Remote-Relay', '1']);

    const entry = {
      id: reqId,
      req,
      res,
      ws: session.ws,
      headersSent: false,
      done: false,
      isLiveStream: isLiveStreamReq,
      bytesReceived: 0,
      headerTimer: null,
      drainHandler: null,
    };

    entry.headerTimer = setTimeout(() => {
      if (!entry.headersSent && !entry.done) {
        session.inflight.delete(reqId);
        session.ws.sendText(JSON.stringify({ type: 'req_abort', id: reqId, reason: 'timeout' }));
        failInflight(entry, 504, '等待 Mac 终端响应超时');
      }
    }, options.requestHeaderTimeoutMs);
    if (entry.headerTimer.unref) entry.headerTimer.unref();

    session.inflight.set(reqId, entry);

    const startMsg = {
      type: 'req_start',
      id: reqId,
      method: req.method || 'GET',
      path: subpathWithQuery,
      headers: fwdHeaders,
      content_length: declaredLen,
    };
    session.ws.sendText(JSON.stringify(startMsg));

    let reqEnded = false;
    const finishClientAbort = () => {
      if (entry.done) return;
      if (!res.writableEnded) {
        session.inflight.delete(reqId);
        entry.done = true;
        if (entry.headerTimer) {
          clearTimeout(entry.headerTimer);
          entry.headerTimer = null;
        }
        if (entry.drainHandler) {
          session.ws.off('drain', entry.drainHandler);
          entry.drainHandler = null;
        }
        session.ws.sendText(JSON.stringify({ type: 'req_abort', id: reqId, reason: 'client disconnected' }));
      }
    };
    res.on('close', finishClientAbort);

    req.on('data', (chunk) => {
      if (entry.done || session.ws.closed) {
        req.pause();
        return;
      }
      entry.bytesReceived += chunk.length;
      if (entry.bytesReceived > options.maxBodyBytes) {
        session.inflight.delete(reqId);
        session.ws.sendText(JSON.stringify({ type: 'req_abort', id: reqId, reason: 'body too large' }));
        const mb = Math.floor(options.maxBodyBytes / (1024 * 1024));
        failInflight(entry, 413, `上传内容超过中继 ${mb}MB 上限`);
        req.pause();
        return;
      }
      let offset = 0;
      while (offset < chunk.length) {
        const end = Math.min(offset + MAX_WS_CHUNK_BYTES, chunk.length);
        const slice = chunk.subarray(offset, end);
        session.ws.sendBinary(packBinaryFrame(BIN_KIND_REQ_BODY, reqId, slice));
        offset = end;
      }
      if (session.ws.writableLength > WS_HIGH_WATER_BYTES && !entry.drainHandler) {
        req.pause();
        entry.drainHandler = () => {
          entry.drainHandler = null;
          if (!entry.done && !reqEnded) req.resume();
        };
        session.ws.once('drain', entry.drainHandler);
      }
    });

    req.on('end', () => {
      reqEnded = true;
      if (!entry.done && !session.ws.closed) {
        session.ws.sendText(JSON.stringify({ type: 'req_end', id: reqId }));
      }
    });

    req.on('aborted', () => {
      if (!reqEnded) finishClientAbort();
    });

    req.on('error', () => {
      finishClientAbort();
    });
  }

  const server = http.createServer((req, res) => {
    const rawUrl = req.url || '/';
    let parsed;
    try {
      parsed = new URL(rawUrl, 'http://relay.local');
    } catch {
      sendJson(res, 400, { error: '无效请求路径' });
      return;
    }

    const pathname = parsed.pathname || '/';

    if (pathname === '/' || pathname === '/_relay/health' || pathname === '/health') {
      sendJson(res, 200, {
        ok: true,
        service: 'veeco-relay',
        version: 2,
        capabilities: {
          live_stage: Boolean(options.allowLiveStage),
          binary_live_frame: true,
        },
        online_nodes: onlineNodes.size,
        max_body_bytes: options.maxBodyBytes,
        uptime_s: Math.floor((Date.now() - startedAt) / 1000),
      });
      return;
    }

    if (pathname.startsWith('/t/')) {
      const rest = pathname.slice(3);
      const slashIdx = rest.indexOf('/');
      const nodeId = slashIdx === -1 ? rest : rest.slice(0, slashIdx);
      const subPath = slashIdx === -1 ? '/' : rest.slice(slashIdx) || '/';

      if (!NODE_ID_RE.test(nodeId)) {
        sendJson(res, 400, { error: '无效的节点标识' });
        return;
      }

      const subpathWithQuery = subPath + (parsed.search || '');
      handleTunneledHttp(req, res, nodeId, subpathWithQuery, subPath);
      return;
    }

    sendJson(res, 404, { error: 'Not Found' });
  });

  // Allow long-lived SSE streams and large uploads without Node's default 5-min requestTimeout killing them.
  server.requestTimeout = 0;
  server.headersTimeout = 60_000;
  server.keepAliveTimeout = 65_000;

  server.on('upgrade', (req, socket, head) => {
    let parsed;
    try {
      parsed = new URL(req.url || '/', 'http://relay.local');
    } catch {
      socket.destroy();
      return;
    }
    if (parsed.pathname === '/_relay/connect') {
      handleNodeUpgrade(req, socket, head);
      return;
    }
    socket.write('HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n');
    socket.destroy();
  });

  const heartbeatTimer = setInterval(() => {
    const now = Date.now();
    for (const session of onlineNodes.values()) {
      if (now - session.ws.lastActivityAt > options.idleTimeoutMs) {
        detachNode(session);
        session.ws.terminate();
        continue;
      }
      session.ws.ping();
    }
  }, options.pingIntervalMs);
  if (heartbeatTimer.unref) heartbeatTimer.unref();

  const origClose = server.close.bind(server);
  server.close = (cb) => {
    clearInterval(heartbeatTimer);
    for (const session of [...onlineNodes.values()]) {
      detachNode(session);
      session.ws.close(1001, 'server shutting down');
    }
    registry.flushSync();
    return origClose(cb);
  };

  return {
    server,
    options,
    onlineNodes,
    registry,
  };
}

const isDirectRun =
  process.argv[1] &&
  path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));

if (isDirectRun) {
  const { server, options } = createRelayServer();
  server.listen(options.port, options.host, () => {
    console.log(
      `[veeco-relay] listening on http://${options.host}:${options.port} (origin=${options.publicOrigin}, maxBody=${Math.floor(options.maxBodyBytes / (1024 * 1024))}MB)`
    );
  });
  const shutdown = () => {
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 3000).unref();
  };
  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}
