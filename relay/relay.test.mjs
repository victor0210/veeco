import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { createRelayServer, classifySubpath } from './server.mjs';

function makeTempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'veeco-relay-test-'));
}

async function startRelay(opts = {}) {
  const dataDir = makeTempDir();
  const relay = createRelayServer({
    host: '127.0.0.1',
    port: 0,
    publicOrigin: 'https://m.veeco.dev',
    dataDir,
    ...opts,
  });
  await new Promise((resolve) => relay.server.listen(0, '127.0.0.1', resolve));
  const addr = relay.server.address();
  const baseUrl = `http://127.0.0.1:${addr.port}`;
  const wsUrl = `ws://127.0.0.1:${addr.port}/_relay/connect`;
  return {
    relay,
    baseUrl,
    wsUrl,
    dataDir,
    async close() {
      await new Promise((resolve) => relay.server.close(resolve));
      fs.rmSync(dataDir, { recursive: true, force: true });
    },
  };
}

function connectMockMac(wsUrl, nodeId, nodeSecret, onRequest) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    ws.binaryType = 'arraybuffer';
    const pendingBodies = new Map();

    ws.addEventListener('open', () => {
      ws.send(
        JSON.stringify({
          type: 'register',
          node_id: nodeId,
          node_secret: nodeSecret,
          hostname: 'TestMac',
        })
      );
    });

    ws.addEventListener('message', async (ev) => {
      if (typeof ev.data === 'string') {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'registered') {
          resolve({ ws, info: msg });
          return;
        }
        if (msg.type === 'error') {
          reject(new Error(msg.error || 'register error'));
          return;
        }
        if (msg.type === 'req_start') {
          pendingBodies.set(msg.id, { msg, chunks: [] });
          return;
        }
        if (msg.type === 'req_end') {
          const item = pendingBodies.get(msg.id);
          pendingBodies.delete(msg.id);
          if (item && onRequest) {
            const body = Buffer.concat(item.chunks);
            await onRequest(ws, item.msg, body);
          }
          return;
        }
        if (msg.type === 'req_abort') {
          pendingBodies.delete(msg.id);
        }
      } else {
        const buf = Buffer.from(ev.data);
        if (buf.length >= 17 && buf[0] === 0x01) {
          const id = buf.subarray(1, 17).toString('ascii');
          const item = pendingBodies.get(id);
          if (item) item.chunks.push(buf.subarray(17));
        }
      }
    });

    ws.addEventListener('error', (err) => reject(err));
  });
}

function sendResBinary(ws, reqId, chunk) {
  const buf = Buffer.allocUnsafe(17 + chunk.length);
  buf[0] = 0x02;
  buf.write(reqId, 1, 16, 'ascii');
  chunk.copy(buf, 17);
  ws.send(buf);
}

test('classifySubpath enforces mobile API allowlist and blocks streaming/desktop paths', () => {
  assert.equal(classifySubpath('/health').allowed, true);
  assert.equal(classifySubpath('/api/state').allowed, true);
  assert.equal(classifySubpath('/api/office/upload').allowed, true);
  assert.equal(classifySubpath('/api/task/abc/stream').allowed, true);

  assert.equal(classifySubpath('/').status, 404);
  assert.equal(classifySubpath('/index.html').status, 404);
  assert.equal(classifySubpath('/static/app.js').status, 404);

  assert.equal(classifySubpath('/api/browser/stream/slot1').status, 403);
  assert.equal(classifySubpath('/api/browser/ws/slot1').status, 403);
  assert.equal(classifySubpath('/api/peers/overview').allowed, true);
  assert.equal(classifySubpath('/api/peers/peerB/proxy/api/state').allowed, true);
  assert.equal(classifySubpath('/api/peers/pair').status, 403);
  assert.equal(classifySubpath('/api/peers/peerB/proxy/api/peers/peerC/proxy/api/state').status, 403);
  assert.equal(classifySubpath('/api/peers/peerB/proxy/api/desktop/session').status, 403);
  assert.equal(classifySubpath('/api/browser/frame/slot1').status, 403);
  assert.equal(classifySubpath('/api/remote-screen/stream').status, 403);
  assert.equal(classifySubpath('/api/internal/mcp-hub').status, 403);
  assert.equal(classifySubpath('/api/desktop/reveal').status, 403);
  assert.equal(classifySubpath('/api/notch/status').status, 403);
  assert.equal(classifySubpath('/api/tab-bridge/snapshot').status, 403);
});

test('relay routes JSON, Set-Cookie, SSE, and large 12MB binary upload/download', async () => {
  const env = await startRelay({ maxBodyBytes: 20 * 1024 * 1024 });
  try {
    const hRes = await fetch(`${env.baseUrl}/_relay/health`);
    assert.equal(hRes.status, 200);
    const hJson = await hRes.json();
    assert.equal(hJson.ok, true);
    assert.equal(hJson.service, 'veeco-relay');

    const nodeId = 'node_' + crypto.randomBytes(12).toString('hex');
    const nodeSecret = crypto.randomBytes(24).toString('hex');

    // Offline node returns 503
    const offRes = await fetch(`${env.baseUrl}/t/${nodeId}/health`);
    assert.equal(offRes.status, 503);

    const { ws, info } = await connectMockMac(env.wsUrl, nodeId, nodeSecret, async (sock, req, body) => {
      // Ensure gateway downgrade headers are injected
      const hdrMap = new Map(req.headers.map(([k, v]) => [k.toLowerCase(), v]));
      assert.equal(hdrMap.get('x-veeco-remote-gateway'), '1');
      assert.equal(hdrMap.get('x-veeco-remote-relay'), '1');

      if (req.path === '/health') {
        const out = Buffer.from(JSON.stringify({ ok: true, from: 'mac' }));
        sock.send(
          JSON.stringify({
            type: 'res_start',
            id: req.id,
            status: 200,
            headers: [
              ['Content-Type', 'application/json'],
              ['Set-Cookie', 'apliot=tok1; HttpOnly; Path=/'],
            ],
          })
        );
        sendResBinary(sock, req.id, out);
        sock.send(JSON.stringify({ type: 'res_end', id: req.id }));
        return;
      }

      if (req.path === '/api/task/t1/stream') {
        sock.send(
          JSON.stringify({
            type: 'res_start',
            id: req.id,
            status: 200,
            headers: [['Content-Type', 'text/event-stream']],
          })
        );
        sendResBinary(sock, req.id, Buffer.from('event: status\ndata: {"step":1}\n\n'));
        await new Promise((r) => setTimeout(r, 25));
        sendResBinary(sock, req.id, Buffer.from('event: done\ndata: {"ok":true}\n\n'));
        sock.send(JSON.stringify({ type: 'res_end', id: req.id }));
        return;
      }

      if (req.path === '/api/office/upload') {
        const hash = crypto.createHash('sha256').update(body).digest('hex');
        const out = Buffer.from(JSON.stringify({ size: body.length, sha256: hash }));
        sock.send(
          JSON.stringify({
            type: 'res_start',
            id: req.id,
            status: 200,
            headers: [['Content-Type', 'application/json']],
          })
        );
        sendResBinary(sock, req.id, out);
        sock.send(JSON.stringify({ type: 'res_end', id: req.id }));
      }
    });

    assert.equal(info.public_url, `https://m.veeco.dev/t/${nodeId}`);

    // 1. Health + Set-Cookie
    const okRes = await fetch(`${env.baseUrl}/t/${nodeId}/health`);
    assert.equal(okRes.status, 200);
    assert.match(okRes.headers.get('set-cookie') || '', /apliot=tok1/);
    assert.deepEqual(await okRes.json(), { ok: true, from: 'mac' });

    // 2. Blocked streaming path rejected before hitting Mac
    const blkRes = await fetch(`${env.baseUrl}/t/${nodeId}/api/browser/stream/main`);
    assert.equal(blkRes.status, 403);

    // 3. SSE streaming
    const sseRes = await fetch(`${env.baseUrl}/t/${nodeId}/api/task/t1/stream`);
    assert.equal(sseRes.status, 200);
    assert.equal(sseRes.headers.get('x-accel-buffering'), 'no');
    const sseText = await sseRes.text();
    assert.match(sseText, /"step":1/);
    assert.match(sseText, /"ok":true/);

    // 4. Large 12MB binary upload integrity check
    const bigPayload = crypto.randomBytes(12 * 1024 * 1024);
    const expectedHash = crypto.createHash('sha256').update(bigPayload).digest('hex');
    const upRes = await fetch(`${env.baseUrl}/t/${nodeId}/api/office/upload`, {
      method: 'POST',
      headers: { 'Content-Type': 'video/mp4' },
      body: bigPayload,
    });
    assert.equal(upRes.status, 200);
    const upJson = await upRes.json();
    assert.equal(upJson.size, bigPayload.length);
    assert.equal(upJson.sha256, expectedHash);

    // 5. Wrong secret cannot hijack nodeId
    await assert.rejects(
      () => connectMockMac(env.wsUrl, nodeId, crypto.randomBytes(24).toString('hex')),
      /校验失败/
    );

    ws.close();
  } finally {
    await env.close();
  }
});

test('relay v2 advertises live_stage capability, accepts /api/live-stage/*, and keeps legacy blocked', async () => {
  const env = await startRelay({ allowLiveStage: true });
  try {
    const hRes = await fetch(`${env.baseUrl}/health`);
    const hJson = await hRes.json();
    assert.equal(hJson.version, 2);
    assert.equal(hJson.capabilities?.live_stage, true);
    assert.equal(hJson.capabilities?.binary_live_frame, true);
    assert.equal(classifySubpath('/api/live-stage/preflight', { allowLiveStage: true }).allowed, true);
    assert.equal(classifySubpath('/api/live-stage/stream', { allowLiveStage: true }).allowed, true);
    assert.equal(classifySubpath('/api/live-stage/stream', { allowLiveStage: false }).allowed, false);
    assert.equal(classifySubpath('/api/remote-screen/status', { allowLiveStage: true }).allowed, false);
    assert.equal(classifySubpath('/api/browser/stream/shared', { allowLiveStage: true }).allowed, false);
  } finally {
    await env.close();
  }
});

test('relay v2 supports VEECO_RELAY_* env compatibility', () => {
  const prevPort = process.env.VEECO_RELAY_PORT;
  const prevAllow = process.env.VEECO_RELAY_ALLOW_LIVE_STAGE;
  try {
    process.env.VEECO_RELAY_PORT = '9891';
    process.env.VEECO_RELAY_ALLOW_LIVE_STAGE = '0';
    const srv = createRelayServer({ dataDir: null });
    assert.equal(srv.options.port, 9891);
    assert.equal(srv.options.allowLiveStage, false);
    srv.server.close();
  } finally {
    if (prevPort === undefined) delete process.env.VEECO_RELAY_PORT;
    else process.env.VEECO_RELAY_PORT = prevPort;
    if (prevAllow === undefined) delete process.env.VEECO_RELAY_ALLOW_LIVE_STAGE;
    else process.env.VEECO_RELAY_ALLOW_LIVE_STAGE = prevAllow;
  }
});
