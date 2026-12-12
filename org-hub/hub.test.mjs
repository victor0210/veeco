import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { createOrgHubServer, signRequest, signWsAuth } from './server.mjs';
import { decodePbbp2Frame, encodePbbp2Frame, FRAME_METHOD_DATA } from './feishu_ws.mjs';
import { OrgHubStore, nowSec } from './store.mjs';

async function apiReq(baseUrl, method, pathname, body = null, auth = null) {
  const bodyRaw = body !== null ? JSON.stringify(body) : '';
  const headers = { 'Content-Type': 'application/json' };
  if (auth) {
    const ts = String(nowSec());
    const signPath = new URL(pathname, 'http://localhost').pathname;
    headers['X-Veeco-Node-Id'] = auth.nodeId;
    headers['X-Veeco-Ts'] = ts;
    headers['X-Veeco-Sig'] = signRequest(auth.nodeSecret, method, signPath, ts, bodyRaw);
  }
  const resp = await fetch(`${baseUrl}${pathname}`, {
    method,
    headers,
    body: body !== null ? bodyRaw : undefined,
  });
  const data = await resp.json();
  return { status: resp.status, data };
}

function connectRawWs(port, pathname = '/_org/ws') {
  return new Promise((resolve, reject) => {
    const sock = net.createConnection({ host: '127.0.0.1', port });
    const key = crypto.randomBytes(16).toString('base64');
    let upgraded = false;
    let buf = Buffer.alloc(0);
    const messages = [];
    const waiters = [];

    function pushMsg(text) {
      const parsed = JSON.parse(text);
      if (waiters.length) {
        const w = waiters.shift();
        w(parsed);
      } else {
        messages.push(parsed);
      }
    }

    function sendJson(obj) {
      const payload = Buffer.from(JSON.stringify(obj), 'utf8');
      const mask = crypto.randomBytes(4);
      let hdr;
      if (payload.length < 126) {
        hdr = Buffer.from([0x81, 0x80 | payload.length]);
      } else {
        hdr = Buffer.alloc(4);
        hdr[0] = 0x81;
        hdr[1] = 0x80 | 126;
        hdr.writeUInt16BE(payload.length, 2);
      }
      const masked = Buffer.allocUnsafe(payload.length);
      for (let i = 0; i < payload.length; i++) masked[i] = payload[i] ^ mask[i & 3];
      sock.write(Buffer.concat([hdr, mask, masked]));
    }

    function nextJson(timeoutMs = 3000) {
      if (messages.length) return Promise.resolve(messages.shift());
      return new Promise((res, rej) => {
        const t = setTimeout(() => rej(new Error('ws recv timeout')), timeoutMs);
        waiters.push((m) => {
          clearTimeout(t);
          res(m);
        });
      });
    }

    sock.on('connect', () => {
      sock.write(
        `GET ${pathname} HTTP/1.1\r\n` +
          `Host: 127.0.0.1:${port}\r\n` +
          'Upgrade: websocket\r\n' +
          'Connection: Upgrade\r\n' +
          `Sec-WebSocket-Key: ${key}\r\n` +
          'Sec-WebSocket-Version: 13\r\n\r\n',
      );
    });

    sock.on('data', (chunk) => {
      buf = Buffer.concat([buf, chunk]);
      if (!upgraded) {
        const idx = buf.indexOf('\r\n\r\n');
        if (idx === -1) return;
        const head = buf.subarray(0, idx).toString('utf8');
        if (!head.startsWith('HTTP/1.1 101')) {
          reject(new Error(`WS upgrade failed: ${head}`));
          return;
        }
        upgraded = true;
        buf = buf.subarray(idx + 4);
        resolve({ sendJson, nextJson, close: () => sock.destroy() });
      }
      while (buf.length >= 2) {
        const opcode = buf[0] & 0x0f;
        let len = buf[1] & 0x7f;
        let offset = 2;
        if (len === 126) {
          if (buf.length < 4) return;
          len = buf.readUInt16BE(2);
          offset = 4;
        } else if (len === 127) {
          if (buf.length < 10) return;
          len = Number(buf.readBigUInt64BE(2));
          offset = 10;
        }
        if (buf.length < offset + len) return;
        const payload = buf.subarray(offset, offset + len);
        buf = buf.subarray(offset + len);
        if (opcode === 0x1) pushMsg(payload.toString('utf8'));
      }
    });
    sock.on('error', reject);
  });
}

test('Org Hub full federated A2A flow: org, invite, capability routing, WSS roundtrip, offline mailbox & guards', async () => {
  const hub = createOrgHubServer({ dbPath: ':memory:' });
  await new Promise((r) => hub.server.listen(0, '127.0.0.1', r));
  const port = hub.server.address().port;
  const base = `http://127.0.0.1:${port}`;

  try {
    // 1. Alice creates Org
    const cRes = await apiReq(base, 'POST', '/_org/api/v1/orgs', {
      name: 'Acme AI Team',
      owner_handle: 'alice',
      owner_display_name: 'Alice',
      node_id: 'node_alice_000001',
      default_shared_line_name: '核心交易线',
    });
    assert.equal(cRes.status, 201);
    const orgId = cRes.data.org.id;
    const sharedLineId = cRes.data.default_shared_line.id;
    const authA = { nodeId: 'node_alice_000001', nodeSecret: cRes.data.node.node_secret };

    // 2. Alice creates invite and Bob joins
    const invRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/invites`, {
      preset_role: 'member',
      max_uses: 3,
    }, authA);
    assert.equal(invRes.status, 201);
    const joinRes = await apiReq(base, 'POST', '/_org/api/v1/invites/accept', {
      invite_code: invRes.data.invite_code,
      user_handle: 'bob',
      display_name: 'Bob',
      node_id: 'node_bob_00000002',
    });
    assert.equal(joinRes.status, 200);
    const bobId = joinRes.data.member.id;
    const authB = { nodeId: 'node_bob_00000002', nodeSecret: joinRes.data.node.node_secret };

    // RBAC check: Bob (member) cannot create invite
    const forbiddenInv = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/invites`, {}, authB);
    assert.equal(forbiddenInv.status, 403);

    // 3. Alice defines capability and assigns to Bob
    const capRes = await apiReq(base, 'PUT', `/_org/api/v1/orgs/${orgId}/capabilities`, {
      capabilities: [
        { slug: 'order-settlement', title: '订单结算口径', description: '负责 GMV 与退款口径', keywords: ['GMV', '退款'] },
      ],
      assignments: [{ member_id: bobId, capability_slug: 'order-settlement', routing_weight: 100 }],
    }, authA);
    assert.equal(capRes.status, 200);
    assert.equal(capRes.data.capabilities.length, 1);

    // 4. Bob is OFFLINE -> Alice creates inquiry -> stored in Store-and-Forward mailbox
    const inq1 = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/inquiries`, {
      inquiry_id: 'inq_offline_001',
      shared_line_id: sharedLineId,
      target_capability: 'order-settlement',
      question: '仅退款订单是否计入本月 GMV？',
      context_summary: '正在整理 Q4 核算口径',
      suggested_options: [{ label: '扣除仅退款' }, { label: '保留毛 GMV' }],
    }, authA);
    assert.equal(inq1.status, 201);
    assert.equal(inq1.data.resolved_member_id, bobId);
    assert.equal(inq1.data.peer_online, false);

    // Idempotent duplicate submit returns 200
    const inq1Dup = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/inquiries`, {
      inquiry_id: 'inq_offline_001',
      shared_line_id: sharedLineId,
      target_capability: 'order-settlement',
      question: '仅退款订单是否计入本月 GMV？',
    }, authA);
    assert.equal(inq1Dup.status, 200);
    assert.equal(inq1Dup.data.idempotent, true);

    // 5. Alice & Bob connect over WSS -> Bob immediately receives queued offline inquiry
    const wsA = await connectRawWs(port);
    const wsB = await connectRawWs(port);
    const tsStr = String(nowSec());
    wsA.sendJson({
      v: 1,
      type: 'node.auth',
      payload: {
        org_id: orgId,
        node_id: authA.nodeId,
        ts: tsStr,
        nonce: 'nA1',
        sig: signWsAuth(authA.nodeSecret, authA.nodeId, orgId, tsStr, 'nA1'),
        last_mailbox_cursor: 0,
      },
    });
    const authOkA = await wsA.nextJson();
    assert.equal(authOkA.type, 'node.auth.ok');

    wsB.sendJson({
      v: 1,
      type: 'node.auth',
      payload: {
        org_id: orgId,
        node_id: authB.nodeId,
        ts: tsStr,
        nonce: 'nB1',
        sig: signWsAuth(authB.nodeSecret, authB.nodeId, orgId, tsStr, 'nB1'),
        last_mailbox_cursor: 0,
      },
    });
    const authOkB = await wsB.nextJson();
    assert.equal(authOkB.type, 'node.auth.ok');
    const deliveredToB = await wsB.nextJson();
    assert.equal(deliveredToB.type, 'a2a.inquiry.deliver');
    assert.equal(deliveredToB.payload.inquiry_id, 'inq_offline_001');

    // 6. Hop limit guard: Bob cannot cascade when hop_count >= max_hops (1)
    const hopBlocked = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/inquiries`, {
      inquiry_id: 'inq_hop_blocked',
      shared_line_id: sharedLineId,
      target_member_id: cRes.data.member.id,
      hop_count: 1,
      max_hops: 1,
      visited_members: [cRes.data.member.id],
      question: '级联反问测试',
    }, authB);
    assert.equal(hopBlocked.status, 409);
    assert.equal(hopBlocked.data.code, 'HOP_LIMIT_EXCEEDED');

    // 7. Bob answers via WSS -> Alice receives real-time answer frame
    wsB.sendJson({
      v: 1,
      type: 'a2a.inquiry.answer',
      payload: {
        inquiry_id: 'inq_offline_001',
        selected_option_index: 0,
        selected_option_label: '扣除仅退款',
        answer_text: '按财务净成交口径扣除仅退款。',
      },
    });
    const ansToA = await wsA.nextJson();
    assert.equal(ansToA.type, 'a2a.inquiry.answer');
    assert.equal(ansToA.payload.inquiry_id, 'inq_offline_001');
    assert.match(ansToA.payload.answer_text, /扣除仅退款/);

    // 8. Terminal immutability: late answer is ignored
    const lateAns = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/inquiries/inq_offline_001/respond`, {
      action: 'answer',
      answer_text: '试图篡改已结单答复',
    }, authB);
    assert.equal(lateAns.status, 200);
    assert.equal(lateAns.data.ignored, true);

    wsA.close();
    wsB.close();
  } finally {
    await hub.shutdown();
  }
});

test('Org Hub Feishu Virtual Member card delivery, spoofed open_id rejection, and valid callback wakeup', async () => {
  const sentCards = [];
  const hub = createOrgHubServer({
    dbPath: ':memory:',
    feishu: {
      verificationToken: 'verify-tok-demo',
      actionSecret: 'action-sec-demo',
      transport: async (msg) => {
        sentCards.push(msg);
        return { delivered: true, message_id: 'om_demo_001' };
      },
    },
  });
  await new Promise((r) => hub.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${hub.server.address().port}`;

  try {
    const cRes = await apiReq(base, 'POST', '/_org/api/v1/orgs', {
      name: 'Feishu Bridge Org',
      owner_handle: 'alice',
      owner_display_name: 'Alice',
      node_id: 'node_alice_feishu1',
    });
    const orgId = cRes.data.org.id;
    const sharedLineId = cRes.data.default_shared_line.id;
    const authA = { nodeId: 'node_alice_feishu1', nodeSecret: cRes.data.node.node_secret };

    await apiReq(base, 'PUT', `/_org/api/v1/orgs/${orgId}/capabilities`, {
      capabilities: [{ slug: 'legal-review', title: '法务合规', keywords: ['合同', '条款'] }],
    }, authA);

    const vRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/members/virtual`, {
      display_name: '李法务（飞书）',
      feishu_open_id: 'ou_legal_real_123',
      capability_slugs: ['legal-review'],
    }, authA);
    assert.equal(vRes.status, 201);

    // Alice asks legal-review -> routed to Feishu Virtual Member -> card delivered
    const inqRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/inquiries`, {
      inquiry_id: 'inq_feishu_001',
      shared_line_id: sharedLineId,
      target_capability: 'legal-review',
      question: '对外宣传页能否直接写「零延迟」？',
      suggested_options: [{ label: '改为「低延迟」更合规' }, { label: '可以直接使用' }],
    }, authA);
    assert.equal(inqRes.status, 201);
    assert.equal(inqRes.data.resolved_member_kind, 'feishu_virtual');
    assert.equal(sentCards.length, 1);
    assert.equal(sentCards[0].receive_id, 'ou_legal_real_123');

    const actionBtn = sentCards[0].card.body.elements.find((e) => e.tag === 'action').actions[0];

    // Spoofed open_id is rejected
    const spoofRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/feishu/callback`, {
      header: { token: 'verify-tok-demo' },
      event: {
        operator: { open_id: 'ou_attacker_999' },
        action: { value: actionBtn.value },
      },
    });
    assert.equal(spoofRes.status, 403);

    // Valid target member clicks card button -> inquiry answered & mailbox event queued for Alice
    const okCb = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/feishu/callback`, {
      header: { token: 'verify-tok-demo' },
      event: {
        operator: { open_id: 'ou_legal_real_123' },
        action: { value: actionBtn.value, form_value: { note: '避免绝对化用语' } },
      },
    });
    assert.equal(okCb.status, 200);
    assert.equal(okCb.data.inquiry.status, 'answered');

    const mb = await apiReq(base, 'GET', `/_org/api/v1/orgs/${orgId}/mailbox?after_seq=0`, null, authA);
    assert.equal(mb.status, 200);
    assert.equal(mb.data.events.length, 1);
    assert.equal(mb.data.events[0].event_type, 'a2a.inquiry.answer');
    assert.equal(mb.data.events[0].envelope.payload.answered_via, 'feishu_card');
    assert.match(mb.data.events[0].envelope.payload.answer_text, /避免绝对化用语/);
  } finally {
    await hub.shutdown();
  }
});

test('Org Hub Goal Delegation + Feishu Interactive Card 2.0 delivery, nudge & callback lifecycle', async () => {
  const sentCards = [];
  const hub = createOrgHubServer({
    dbPath: ':memory:',
    feishu: {
      verificationToken: 'verify-tok-deleg',
      actionSecret: 'action-sec-deleg',
      transport: async (msg) => {
        sentCards.push(msg);
        return { delivered: true, message_id: `om_deleg_${sentCards.length}` };
      },
    },
  });
  await new Promise((r) => hub.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${hub.server.address().port}`;

  try {
    const cRes = await apiReq(base, 'POST', '/_org/api/v1/orgs', {
      name: 'Goal Deleg Org',
      owner_handle: 'alice',
      owner_display_name: 'Alice',
      node_id: 'node_alice_deleg1',
    });
    const orgId = cRes.data.org.id;
    const sharedLineId = cRes.data.default_shared_line.id;
    const authA = { nodeId: 'node_alice_deleg1', nodeSecret: cRes.data.node.node_secret };

    const vRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/members/virtual`, {
      display_name: '林川（飞书）',
      feishu_open_id: 'ou_linchuan_001',
    }, authA);
    assert.equal(vRes.status, 201);
    const vMemberId = vRes.data.member.id;

    // 1. Create delegation from Goal Tree -> Feishu Delegation Card pushed
    const dRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/delegations`, {
      delegation_id: 'dlg_goal_001',
      shared_line_id: sharedLineId,
      goal_id: 'goal_demo_1',
      goal_node_id: 'm2',
      target_member_id: vMemberId,
      title: '确认飞书交互卡权限边界',
      brief: '核对卡片 2.0 回调签名与发布权限清单',
      criteria: '给出权限白名单与确认结论',
      due: '2026-12-20',
    }, authA);
    assert.equal(dRes.status, 201);
    assert.equal(dRes.data.delegation.status, 'pending_accept');
    assert.equal(dRes.data.delivery.feishu.delivered, true);
    assert.equal(sentCards.length, 1);
    assert.equal(sentCards[0].receive_id, 'ou_linchuan_001');

    // 2. Nudge delegation -> Feishu Nudge Card pushed
    const nRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/delegations/dlg_goal_001/nudge`, {
      message: '辛苦看下权限清单，确认后下游即可联调',
    }, authA);
    assert.equal(nRes.status, 200);
    assert.equal(nRes.data.delivery.feishu.delivered, true);
    assert.equal(sentCards.length, 2);

    const actions = sentCards[0].card.body.elements.find((e) => e.tag === 'action').actions;
    const acceptBtn = actions.find((b) => b.value.veeco_action === 'delegation_accept');
    const completeBtn = actions.find((b) => b.value.veeco_action === 'delegation_complete');

    // 3. Spoofed open_id is blocked
    const spoof = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/feishu/callback`, {
      header: { token: 'verify-tok-deleg' },
      event: { operator: { open_id: 'ou_fake_999' }, action: { value: acceptBtn.value } },
    });
    assert.equal(spoof.status, 403);

    // 4. Valid target clicks Accept -> status accepted
    const cbAccept = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/feishu/callback`, {
      header: { token: 'verify-tok-deleg' },
      event: { operator: { open_id: 'ou_linchuan_001' }, action: { value: acceptBtn.value } },
    });
    assert.equal(cbAccept.status, 200);
    assert.equal(cbAccept.data.delegation.status, 'accepted');

    // 5. Valid target clicks Complete -> status completed & mailbox event queued for Alice
    const cbDone = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/feishu/callback`, {
      header: { token: 'verify-tok-deleg' },
      event: {
        operator: { open_id: 'ou_linchuan_001' },
        action: { value: completeBtn.value, form_value: { note: '权限清单已复核通过' } },
      },
    });
    assert.equal(cbDone.status, 200);
    assert.equal(cbDone.data.delegation.status, 'completed');

    const mb = await apiReq(base, 'GET', `/_org/api/v1/orgs/${orgId}/mailbox?after_seq=0`, null, authA);
    assert.equal(mb.status, 200);
    const completedEv = mb.data.events.find((e) => e.event_type === 'a2a.delegation.status' && e.envelope.payload.status === 'completed');
    assert.ok(completedEv);
    assert.equal(completedEv.envelope.payload.goal_id, 'goal_demo_1');
    assert.equal(completedEv.envelope.payload.via, 'feishu_card');
    assert.match(completedEv.envelope.payload.delivery_summary, /权限清单已复核通过/);
  } finally {
    await hub.shutdown();
  }
});

test('OrgHubStore exclusive lockfile guard & VACUUM INTO safe hot backup', () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'veeco-orghub-'));
  const dbPath = path.join(tmpDir, 'org-hub.sqlite3');
  const s1 = new OrgHubStore({ dbPath, dataDir: tmpDir });
  try {
    s1.createOrg({ name: 'Lock Test Org', nodeId: 'node_lock_test_01' });
    // Second instance on same dataDir must be blocked
    assert.throws(
      () => new OrgHubStore({ dbPath, dataDir: tmpDir }),
      (err) => err.code === 'DATA_DIR_LOCKED',
    );
    // Safe hot backup
    const snap = s1.backupSnapshot();
    assert.ok(fs.existsSync(snap.path));
    assert.ok(fs.statSync(snap.path).size > 0);
  } finally {
    s1.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('Feishu Long Connection PBBP2 protobuf roundtrip and card.action.trigger callback via WS', async () => {
  const samplePayload = Buffer.from(JSON.stringify({ hello: 'feishu' }), 'utf8');
  const encoded = encodePbbp2Frame({
    SeqID: 42n,
    LogID: 990011223344n,
    service: 33554432,
    method: FRAME_METHOD_DATA,
    headers: [{ key: 'type', value: 'card' }, { key: 'message_id', value: 'msg_001' }],
    payloadEncoding: 'json',
    payloadType: 'card.action.trigger',
    payload: samplePayload,
    LogIDNew: 'log_new_abc',
  });
  const decoded = decodePbbp2Frame(encoded);
  assert.equal(decoded.SeqID, 42n);
  assert.equal(decoded.LogID, 990011223344n);
  assert.equal(decoded.service, 33554432);
  assert.equal(decoded.method, FRAME_METHOD_DATA);
  assert.equal(decoded.LogIDNew, 'log_new_abc');
  assert.equal(decoded.headers.find((h) => h.key === 'type')?.value, 'card');
  assert.equal(decoded.payload.toString('utf8'), samplePayload.toString('utf8'));

  const sentCards = [];
  const wsSentFrames = [];
  let mockWsInstance = null;
  class MockFeishuWs {
    constructor(url) {
      this.url = url;
      this.listeners = new Map();
      mockWsInstance = this;
      queueMicrotask(() => this.emit('open', {}));
    }
    addEventListener(type, fn) {
      if (!this.listeners.has(type)) this.listeners.set(type, []);
      this.listeners.get(type).push(fn);
    }
    emit(type, ev) {
      for (const fn of this.listeners.get(type) || []) fn(ev);
    }
    send(data) {
      wsSentFrames.push(Buffer.from(data));
    }
    close() {
      this.emit('close', {});
    }
  }

  const hub = createOrgHubServer({
    dbPath: ':memory:',
    feishu: {
      appId: 'cli_ws_demo_app',
      appSecret: 'sec_ws_demo_secret',
      actionSecret: 'act_ws_sec',
      transport: async (msg) => {
        sentCards.push(msg);
        return { delivered: true, message_id: 'om_ws_001' };
      },
      wsFetchImpl: async () => ({
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            URL: 'wss://msg-frontier.feishu.cn/ws/v2?service_id=12345',
            ClientConfig: { PingInterval: 120 },
          },
        }),
      }),
      wsFactory: (url) => new MockFeishuWs(url),
    },
  });
  await new Promise((r) => hub.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${hub.server.address().port}`;
  await new Promise((r) => setTimeout(r, 20));

  try {
    const health = await apiReq(base, 'GET', '/health');
    assert.equal(health.status, 200);
    assert.equal(health.data.feishu_ws.connected, true);

    const cRes = await apiReq(base, 'POST', '/_org/api/v1/orgs', {
      name: 'WS LongConn Org',
      owner_handle: 'alice',
      owner_display_name: 'Alice',
      node_id: 'node_alice_ws1',
    });
    const orgId = cRes.data.org.id;
    const sharedLineId = cRes.data.default_shared_line.id;
    const authA = { nodeId: 'node_alice_ws1', nodeSecret: cRes.data.node.node_secret };

    const vRes = await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/members/virtual`, {
      display_name: '周工（飞书）',
      feishu_open_id: 'ou_zhou_ws_01',
    }, authA);
    const vMemberId = vRes.data.member.id;

    await apiReq(base, 'POST', `/_org/api/v1/orgs/${orgId}/delegations`, {
      delegation_id: 'dlg_ws_001',
      shared_line_id: sharedLineId,
      goal_id: 'goal_ws_1',
      goal_node_id: 'm_ws',
      target_member_id: vMemberId,
      title: '通过长连接验收卡片回调',
    }, authA);
    assert.equal(sentCards.length, 1);

    const actions = sentCards[0].card.body.elements.find((e) => e.tag === 'action').actions;
    const completeBtn = actions.find((b) => b.value.veeco_action === 'delegation_complete');

    const incomingFrame = encodePbbp2Frame({
      SeqID: 7n,
      LogID: 888n,
      service: 12345,
      method: FRAME_METHOD_DATA,
      headers: [{ key: 'type', value: 'card' }],
      payload: Buffer.from(
        JSON.stringify({
          schema: '2.0',
          header: { event_id: 'ev_ws_card_01', event_type: 'card.action.trigger' },
          event: {
            operator: { open_id: 'ou_zhou_ws_01' },
            action: { value: completeBtn.value, form_value: { note: '长连接回调已验证完成' } },
          },
        }),
        'utf8',
      ),
    });
    mockWsInstance.emit('message', { data: incomingFrame });
    await new Promise((r) => setTimeout(r, 30));

    assert.ok(wsSentFrames.length >= 1);
    const ackFrame = decodePbbp2Frame(wsSentFrames[wsSentFrames.length - 1]);
    assert.equal(ackFrame.SeqID, 7n);
    assert.ok(ackFrame.headers.some((h) => h.key === 'biz_rt'));
    const ackJson = JSON.parse(ackFrame.payload.toString('utf8'));
    assert.equal(ackJson.code, 200);
    const cardResp = JSON.parse(Buffer.from(ackJson.data, 'base64').toString('utf8'));
    assert.equal(cardResp.toast.type, 'success');
    assert.equal(cardResp.card.schema, '2.0');

    const mb = await apiReq(base, 'GET', `/_org/api/v1/orgs/${orgId}/mailbox?after_seq=0`, null, authA);
    const ev = mb.data.events.find((e) => e.event_type === 'a2a.delegation.status');
    assert.ok(ev);
    assert.equal(ev.envelope.payload.status, 'completed');
    assert.match(ev.envelope.payload.delivery_summary, /长连接回调已验证完成/);
  } finally {
    await hub.shutdown();
  }
});
