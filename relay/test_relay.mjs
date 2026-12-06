import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import { createRelayServer, isAllowedRelayPath } from './server.mjs';

function makeMaskedFrame(opcode, payloadBuf) {
  const payload = Buffer.isBuffer(payloadBuf) ? payloadBuf : Buffer.from(payloadBuf || '');
  const mask = crypto.randomBytes(4);
  const len = payload.length;
  let hdr;
  if (len < 126) {
    hdr = Buffer.allocUnsafe(2);
    hdr[0] = 0x80 | opcode;
    hdr[1] = 0x80 | len;
  } else if (len < 65536) {
    hdr = Buffer.allocUnsafe(4);
    hdr[0] = 0x80 | opcode;
    hdr[1] = 0x80 | 126;
    hdr.writeUInt16BE(len, 2);
  } else {
    hdr = Buffer.allocUnsafe(10);
    hdr[0] = 0x80 | opcode;
    hdr[1] = 0x80 | 127;
    hdr.writeBigUInt64BE(BigInt(len), 2);
  }
  const masked = Buffer.allocUnsafe(len);
  for (let i = 0; i < len; i++) masked[i] = payload[i] ^ mask[i & 3];
  return Buffer.concat([hdr, mask, masked]);
}

async function connectFakeNode(port, nodeId, nodeSecret, onMessage) {
  return new Promise((resolve, reject) => {
    const key = crypto.randomBytes(16).toString('base64');
    const req = http.request({
      host: '127.0.0.1',
      port,
      path: '/_relay/connect',
      headers: {
        Upgrade: 'websocket',
        Connection: 'Upgrade',
        'Sec-WebSocket-Key': key,
        'Sec-WebSocket-Version': '13',
      },
    });
    req.on('error', reject);
    req.on('upgrade', (_res, socket, head) => {
      let buf = head && head.length ? Buffer.from(head) : Buffer.alloc(0);
      const client = {
        socket,
        sendText(obj) {
          socket.write(makeMaskedFrame(0x01, Buffer.from(JSON.stringify(obj), 'utf8')));
        },
        sendBinary(b) {
          socket.write(makeMaskedFrame(0x02, b));
        },
        close() {
          socket.destroy();
        },
      };
      let authResolved = false;
      function drain() {
        while (buf.length >= 2) {
          const b0 = buf[0];
          const b1 = buf[1];
          const op = b0 & 0x0f;
          let len = b1 & 0x7f;
          let off = 2;
          if (len === 126) {
            if (buf.length < 4) return;
            len = buf.readUInt16BE(2);
            off = 4;
          } else if (len === 127) {
            if (buf.length < 10) return;
            len = Number(buf.readBigUInt64BE(2));
            off = 10;
          }
          if (buf.length < off + len) return;
          const payload = buf.subarray(off, off + len);
          buf = buf.subarray(off + len);
          if (op === 0x01) {
            const msg = JSON.parse(payload.toString('utf8'));
            if (!authResolved && msg.type === 'auth_ok') {
              authResolved = true;
              resolve({ client, auth: msg });
            } else if (!authResolved && msg.type === 'auth_error') {
              authResolved = true;
              reject(new Error(msg.error));
            } else if (onMessage) {
              onMessage(client, 'text', msg);
            }
          } else if (op === 0x02 && onMessage) {
            onMessage(client, 'binary', payload);
          } else if (op === 0x09) {
            socket.write(makeMaskedFrame(0x0a, payload));
          }
        }
      }
      socket.on('data', (c) => {
        buf = Buffer.concat([buf, c]);
        drain();
      });
      client.sendText({ type: 'auth', node_id: nodeId, node_secret: nodeSecret, hostname: 'TestMac' });
    });
    req.end();
  });
}

function httpReq(port, method, reqPath, { headers = {}, body = null } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, method, path: reqPath, headers }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
    });
    req.on('error', reject);
    if (body) req.write(body);
    req.end();
  });
}

test('path allowlist permits mobile API and blocks streaming/static/internal', () => {
  assert.equal(isAllowedRelayPath('/health'), true);
  assert.equal(isAllowedRelayPath('/api/state'), true);
  assert.equal(isAllowedRelayPath('/api/office/upload'), true);
  assert.equal(isAllowedRelayPath('/api/task/abc/stream'), true);
  assert.equal(isAllowedRelayPath('/'), false);
  assert.equal(isAllowedRelayPath('/static/app.js'), false);
  assert.equal(isAllowedRelayPath('/api/browser/stream/1'), false);
  assert.equal(isAllowedRelayPath('/api/browser/ws/1'), false);
  assert.equal(isAllowedRelayPath('/api/remote-screen/frame'), false);
  assert.equal(isAllowedRelayPath('/api/internal/mcp-hub'), false);
  assert.equal(isAllowedRelayPath('/api/desktop/open'), false);
  assert.equal(isAllowedRelayPath('/api/notch/status'), false);
});

test('relay auth, anti-hijack, streaming upload/download, multi Set-Cookie, and 413 limit', async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'veeco-relay-test-'));
  const statePath = path.join(tmpDir, 'nodes.json');
  const { server } = createRelayServer({ statePath, maxUploadBytes: 6 * 1024 * 1024 });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;

  const nodeId = 'node_' + crypto.randomBytes(12).toString('hex');
  const secret = crypto.randomBytes(32).toString('hex');
  const pendingBodies = new Map();

  try {
    const { client, auth } = await connectFakeNode(port, nodeId, secret, (c, kind, data) => {
      if (kind === 'text' && data.type === 'req_start') {
        pendingBodies.set(data.id, { meta: data, chunks: [] });
      } else if (kind === 'binary' && data[0] === 0x01) {
        const id = data.subarray(1, 17).toString('ascii');
        const entry = pendingBodies.get(id);
        if (entry) entry.chunks.push(Buffer.from(data.subarray(17)));
      } else if (kind === 'text' && data.type === 'req_end') {
        const entry = pendingBodies.get(data.id);
        pendingBodies.delete(data.id);
        if (!entry) return;
        const body = Buffer.concat(entry.chunks);
        const idBuf = Buffer.from(data.id, 'ascii');
        if (entry.meta.path === '/health') {
          const out = Buffer.from(JSON.stringify({ ok: true, remote_gateway: true }));
          c.sendText({
            type: 'res_start',
            id: data.id,
            status: 200,
            headers: [['Content-Type', 'application/json'], ['Content-Length', String(out.length)]],
          });
          c.sendBinary(Buffer.concat([Buffer.from([0x02]), idBuf, out]));
          c.sendText({ type: 'res_end', id: data.id });
        } else if (entry.meta.path === '/api/pair') {
          const out = Buffer.from(JSON.stringify({ ok: true }));
          c.sendText({
            type: 'res_start',
            id: data.id,
            status: 200,
            headers: [
              ['Content-Type', 'application/json'],
              ['Set-Cookie', 'apliot=tok123; HttpOnly; Path=/'],
              ['Set-Cookie', 'extra=1; Path=/'],
            ],
          });
          c.sendBinary(Buffer.concat([Buffer.from([0x02]), idBuf, out]));
          c.sendText({ type: 'res_end', id: data.id });
        } else if (entry.meta.path.startsWith('/api/office/upload')) {
          const hash = crypto.createHash('sha256').update(body).digest('hex');
          const out = Buffer.from(JSON.stringify({ size: body.length, sha256: hash }));
          c.sendText({
            type: 'res_start',
            id: data.id,
            status: 200,
            headers: [['Content-Type', 'application/json'], ['Content-Length', String(out.length)]],
          });
          c.sendBinary(Buffer.concat([Buffer.from([0x02]), idBuf, out]));
          c.sendText({ type: 'res_end', id: data.id });
        }
      }
    });

    assert.equal(auth.public_path, `/t/${nodeId}`);

    // Anti-hijack: wrong secret for same nodeId must be rejected
    await assert.rejects(
      connectFakeNode(port, nodeId, crypto.randomBytes(32).toString('hex')),
      /mismatch/
    );

    // Health check through relay
    const rHealth = await httpReq(port, 'GET', `/t/${nodeId}/health`);
    assert.equal(rHealth.status, 200);
    assert.equal(JSON.parse(rHealth.body.toString()).ok, true);

    // Blocked live streaming path returns 403
    const rBlocked = await httpReq(port, 'GET', `/t/${nodeId}/api/browser/stream/slot1`);
    assert.equal(rBlocked.status, 403);

    // Blocked static page returns 403
    const rStatic = await httpReq(port, 'GET', `/t/${nodeId}/`);
    assert.equal(rStatic.status, 403);

    // Multiple Set-Cookie preserved
    const rPair = await httpReq(port, 'POST', `/t/${nodeId}/api/pair`, {
      headers: { 'Content-Type': 'application/json' },
      body: Buffer.from(JSON.stringify({ code: 'abc' })),
    });
    assert.equal(rPair.status, 200);
    assert.ok(Array.isArray(rPair.headers['set-cookie']));
    assert.equal(rPair.headers['set-cookie'].length, 2);

    // Large binary streaming upload (3 MB) integrity check
    const big = crypto.randomBytes(3 * 1024 * 1024);
    const expectedHash = crypto.createHash('sha256').update(big).digest('hex');
    const rUp = await httpReq(port, 'POST', `/t/${nodeId}/api/office/upload?line=personal&filename=big.mp4`, {
      headers: { 'Content-Type': 'video/mp4', 'Content-Length': String(big.length) },
      body: big,
    });
    assert.equal(rUp.status, 200);
    const upJson = JSON.parse(rUp.body.toString());
    assert.equal(upJson.size, big.length);
    assert.equal(upJson.sha256, expectedHash);

    // Exceeding upload limit returns 413 early
    const rTooBig = await httpReq(port, 'POST', `/t/${nodeId}/api/office/upload`, {
      headers: { 'Content-Type': 'video/mp4', 'Content-Length': String(7 * 1024 * 1024) },
      body: Buffer.from('x'),
    });
    assert.equal(rTooBig.status, 413);

    client.close();
  } finally {
    await new Promise((r) => server.close(r));
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
