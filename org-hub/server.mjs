/**
 * Veeco Federated Org Hub (Control Plane + A2A Mailbox + Feishu Bridge).
 *
 * Zero third-party dependencies — Node.js 24+ only.
 * Reuses `../relay/ws_server.mjs` for RFC 6455 WebSocket connections and
 * `./store.mjs` (SQLite WAL via `node:sqlite`) for durable metadata & mailbox.
 *
 * Usage:
 *   node org-hub/server.mjs --host 127.0.0.1 --port 8790 --data .runtime/org-hub
 */

import crypto from 'node:crypto';
import http from 'node:http';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { acceptWebSocketUpgrade } from '../relay/ws_server.mjs';
import { FeishuBridge, buildFeishuDelegationResolvedCard, buildFeishuResolvedCard } from './feishu_bridge.mjs';
import { FeishuLongConnClient } from './feishu_ws.mjs';
import { HubError, OrgHubStore, nowSec, safeJsonParse, sha256Hex } from './store.mjs';

const MAX_BODY_BYTES = 512 * 1024;
const MAX_CLOCK_SKEW_SEC = 300;

export function signRequest(nodeSecret, method, pathname, ts, bodyRaw = '') {
  const bodyHash = sha256Hex(bodyRaw || '');
  const canonical = `${String(method || 'GET').toUpperCase()}\n${pathname}\n${ts}\n${bodyHash}`;
  return crypto.createHmac('sha256', String(nodeSecret)).update(canonical).digest('hex');
}

export function signWsAuth(nodeSecret, nodeId, orgId, ts, nonce) {
  const canonical = `ws.auth\n${nodeId}\n${orgId}\n${ts}\n${nonce}`;
  return crypto.createHmac('sha256', String(nodeSecret)).update(canonical).digest('hex');
}

function timingSafeEqualHex(a, b) {
  const sa = String(a || '');
  const sb = String(b || '');
  if (!sa || sa.length !== sb.length) return false;
  try {
    return crypto.timingSafeEqual(Buffer.from(sa, 'utf8'), Buffer.from(sb, 'utf8'));
  } catch {
    return false;
  }
}

function readBody(req, limit = MAX_BODY_BYTES) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > limit) {
        reject(new HubError('请求体超过大小限制', { status: 413, code: 'PAYLOAD_TOO_LARGE' }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    req.on('error', reject);
  });
}

function sendJson(res, status, data) {
  const raw = JSON.stringify(data);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(raw),
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
  });
  res.end(raw);
}

export function createOrgHubServer({
  dbPath = ':memory:',
  dataDir = '',
  feishu = null,
  heartbeatIntervalMs = 30_000,
} = {}) {
  const store = new OrgHubStore({ dbPath, dataDir });
  const feishuBridge =
    feishu instanceof FeishuBridge
      ? feishu
      : new FeishuBridge({
          appId: feishu?.appId || process.env.VEECO_HUB_FEISHU_APP_ID || '',
          appSecret: feishu?.appSecret || process.env.VEECO_HUB_FEISHU_APP_SECRET || '',
          verificationToken: feishu?.verificationToken || process.env.VEECO_HUB_FEISHU_VERIFY_TOKEN || '',
          actionSecret: feishu?.actionSecret || process.env.VEECO_HUB_FEISHU_ACTION_SECRET || '',
          transport: feishu?.transport || null,
        });

  const seenFeishuEventIds = new Map();

  function _dedupFeishuEvent(eventId) {
    const id = String(eventId || '').trim();
    if (!id) return false;
    if (seenFeishuEventIds.has(id)) return true;
    const ts = Date.now();
    seenFeishuEventIds.set(id, ts);
    if (seenFeishuEventIds.size > 512) {
      const cutoff = ts - 10 * 60 * 1000;
      for (const [k, v] of seenFeishuEventIds) {
        if (v < cutoff) seenFeishuEventIds.delete(k);
      }
    }
    return false;
  }

  function processFeishuCallbackPayload(body, { orgIdHint = '', fromLongConn = false } = {}) {
    const eventId = String(body?.header?.event_id || '').trim();
    if (eventId && _dedupFeishuEvent(eventId)) {
      return { ok: true, ignored: true, toast: { type: 'info', content: '已处理，请勿重复点击' } };
    }
    const parsed = feishuBridge.parseCardCallback(body, { skipVerificationToken: fromLongConn });
    if (parsed.kind === 'challenge') {
      return { challenge: parsed.challenge };
    }
    const orgId = String(orgIdHint || parsed.org_id || '').trim();
    if (orgIdHint && parsed.org_id !== orgIdHint) {
      throw new HubError('回调组织与路径不匹配', { status: 400, code: 'ORG_MISMATCH' });
    }
    const member = store.findMemberByFeishuOpenId(orgId, parsed.open_id);
    if (!member) {
      throw new HubError('操作人未绑定本组织成员，拒绝代点卡片', { status: 403, code: 'FEISHU_OPERATOR_FORBIDDEN' });
    }
    if (parsed.kind === 'delegation_respond') {
      const dRes = store.respondDelegation(orgId, member, `feishu:${parsed.open_id}`, parsed.delegation_id, {
        action: parsed.action,
        delivery_summary: parsed.delivery_summary,
        reason: parsed.reason,
        via: 'feishu_card',
      });
      if (dRes.mailbox_event) {
        pushToMember(orgId, dRes.mailbox_event.recipient_member_id, dRes.mailbox_event.envelope);
      }
      const lblMap = {
        accept: ['已确认接单 · 推进中', '已接单并同步通知发起人目标进度树', 'blue'],
        complete: ['已完成并交付 · 目标树已更新', parsed.delivery_summary || '已确认完成交付', 'green'],
        reject: ['已退回该委派', parsed.reason || '受托方暂无法承接', 'grey'],
      };
      const [statusLabel, detailText, tpl] = lblMap[parsed.action] || ['已更新状态', '', 'green'];
      return {
        ok: true,
        ignored: dRes.ignored,
        delegation: dRes.delegation,
        toast: { type: 'success', content: statusLabel },
        card: buildFeishuDelegationResolvedCard({
          title: dRes.delegation?.title || '',
          statusLabel,
          detailText,
          actorName: member.display_name,
          template: tpl,
        }),
      };
    }
    const respondRes = store.respondInquiry(orgId, member, `feishu:${parsed.open_id}`, parsed.inquiry_id, {
      action: parsed.action,
      selected_option_index: parsed.selected_option_index,
      selected_option_label: parsed.selected_option_label,
      answer_text: parsed.answer_text,
      reject_code: parsed.reject_code,
      reason_text: parsed.reason_text,
      answered_via: 'feishu_card',
    });
    if (respondRes.mailbox_event) {
      pushToMember(orgId, respondRes.mailbox_event.recipient_member_id, respondRes.mailbox_event.envelope);
    }
    const resolvedCard = buildFeishuResolvedCard({
      question: respondRes.inquiry?.payload?.question || '',
      decisionText: parsed.action === 'reject' ? parsed.reason_text : parsed.answer_text,
      actorName: member.display_name,
      rejected: parsed.action === 'reject',
    });
    return {
      ok: true,
      ignored: respondRes.ignored,
      inquiry: respondRes.inquiry,
      toast: {
        type: 'success',
        content: parsed.action === 'reject' ? '已退回询问' : '已拍板并通知同事任务继续',
      },
      card: resolvedCard,
    };
  }

  const allowLongConn =
    feishu?.longConn !== false &&
    process.env.VEECO_HUB_FEISHU_WS !== '0' &&
    Boolean(feishuBridge.appId && feishuBridge.appSecret);
  const feishuWs = new FeishuLongConnClient({
    appId: allowLongConn ? feishuBridge.appId : '',
    appSecret: allowLongConn ? feishuBridge.appSecret : '',
    domain: feishu?.domain || process.env.VEECO_HUB_FEISHU_DOMAIN || 'https://open.feishu.cn',
    fetchImpl: feishu?.wsFetchImpl || null,
    wsFactory: feishu?.wsFactory || null,
    onData: async ({ body }) => {
      try {
        const resObj = processFeishuCallbackPayload(body, { fromLongConn: true });
        return {
          code: 200,
          data: {
            toast: resObj.toast,
            card: resObj.card,
          },
        };
      } catch (err) {
        if (err instanceof HubError) {
          return {
            code: 200,
            data: { toast: { type: 'error', content: err.message } },
          };
        }
        return { code: 200 };
      }
    },
  });
  if (allowLongConn) {
    feishuWs.start();
  }

  // Active authenticated WebSockets: key = `${orgId}:${nodeId}` -> { ws, orgId, memberId, nodeId }
  const sockets = new Map();

  function _memberSockets(orgId, memberId) {
    const out = [];
    for (const conn of sockets.values()) {
      if (conn.orgId === orgId && conn.memberId === memberId && !conn.ws.closed) {
        out.push(conn);
      }
    }
    return out;
  }

  function pushToMember(orgId, memberId, envelope) {
    const conns = _memberSockets(orgId, memberId);
    if (!conns.length) return 0;
    const raw = JSON.stringify(envelope);
    let sent = 0;
    for (const c of conns) {
      if (c.ws.sendText(raw)) sent += 1;
    }
    return sent;
  }

  function broadcastDirectoryInvalidated(orgId) {
    const org = store.getOrg(orgId);
    if (!org) return;
    const raw = JSON.stringify({
      v: 1,
      type: 'directory.invalidated',
      ts: nowSec(),
      org_id: orgId,
      payload: { directory_version: org.directory_version },
    });
    for (const conn of sockets.values()) {
      if (conn.orgId === orgId && !conn.ws.closed) {
        conn.ws.sendText(raw);
      }
    }
  }

  function disconnectNodes(orgId, nodeIds) {
    for (const nid of nodeIds || []) {
      const key = `${orgId}:${nid}`;
      const conn = sockets.get(key);
      if (conn) {
        sockets.delete(key);
        try {
          conn.ws.close(4003, 'member revoked');
        } catch {
          // ignore
        }
      }
    }
  }

  async function dispatchPostDelegationCreation(orgId, res) {
    if (!res || !res.mailbox_event) return { pushed_ws: 0, feishu: null };
    const { recipient_member_id, envelope } = res.mailbox_event;
    const pushed = pushToMember(orgId, recipient_member_id, envelope);
    let feishuResult = null;
    const hasOpenId = Boolean(res.target_member?.external_identity?.feishu_open_id);
    if (res.target_member?.member_kind === 'feishu_virtual' || (hasOpenId && pushed === 0)) {
      const org = store.getOrg(orgId);
      try {
        feishuResult = await feishuBridge.sendDelegationCard({
          orgName: org?.name || 'Veeco Team',
          targetMember: res.target_member,
          delegationEnvelope: envelope,
        });
        if (feishuResult?.delivered && feishuResult?.message_id && res.delegation?.id) {
          store.setDelegationFeishuMessage(orgId, res.delegation.id, feishuResult.message_id);
        }
      } catch (err) {
        feishuResult = { delivered: false, error: String(err?.message || err) };
      }
    }
    return { pushed_ws: pushed, feishu: feishuResult };
  }

  async function dispatchPostInquiryCreation(orgId, res) {
    if (!res || !res.mailbox_event) return { pushed_ws: 0, feishu: null };
    const { recipient_member_id, envelope } = res.mailbox_event;
    const pushed = pushToMember(orgId, recipient_member_id, envelope);
    let feishuResult = null;
    if (res.target_member?.member_kind === 'feishu_virtual') {
      const org = store.getOrg(orgId);
      try {
        feishuResult = await feishuBridge.sendInquiryCard({
          orgName: org?.name || 'Veeco Team',
          targetMember: res.target_member,
          inquiryEnvelope: envelope,
        });
      } catch (err) {
        feishuResult = { delivered: false, error: String(err?.message || err) };
      }
    }
    return { pushed_ws: pushed, feishu: feishuResult };
  }

  function authenticateHttp(req, pathname, bodyRaw, orgId) {
    const nodeId = String(req.headers['x-veeco-node-id'] || '').trim();
    const tsRaw = String(req.headers['x-veeco-ts'] || '').trim();
    const sig = String(req.headers['x-veeco-sig'] || '').trim();
    if (!nodeId || !tsRaw || !sig) {
      throw new HubError('缺少节点签名认证头', { status: 401, code: 'UNAUTHORIZED' });
    }
    const ts = Number(tsRaw);
    if (!Number.isFinite(ts) || Math.abs(nowSec() - ts) > MAX_CLOCK_SKEW_SEC) {
      throw new HubError('请求时间戳超出允许窗口', { status: 401, code: 'STALE_TIMESTAMP' });
    }
    const node = store.getActiveNode(orgId, nodeId);
    if (!node) {
      throw new HubError('节点未加入该组织或已被吊销', { status: 403, code: 'NODE_FORBIDDEN' });
    }
    const member = store.getMember(orgId, node.member_id);
    if (!member || member.status !== 'active') {
      throw new HubError('成员状态已停用', { status: 403, code: 'MEMBER_REVOKED' });
    }
    const expected = signRequest(node.hmac_secret, req.method, pathname, tsRaw, bodyRaw);
    if (!timingSafeEqualHex(sig, expected)) {
      throw new HubError('节点签名校验失败', { status: 401, code: 'INVALID_SIGNATURE' });
    }
    return { node, member };
  }

  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url || '/', 'http://localhost');
      const pathname = url.pathname;
      const method = (req.method || 'GET').toUpperCase();

      if (method === 'GET' && pathname === '/health') {
        return sendJson(res, 200, {
          ok: true,
          service: 'veeco-org-hub',
          version: 1,
          online_sockets: sockets.size,
          feishu_enabled: feishuBridge.enabled,
          feishu_ws: feishuWs.getStatus(),
          ts: nowSec(),
        });
      }

      const bodyRaw = ['POST', 'PUT', 'PATCH'].includes(method) ? await readBody(req) : '';
      const body = bodyRaw ? safeJsonParse(bodyRaw, null) : {};
      if (bodyRaw && body === null) {
        throw new HubError('请求体不是合法 JSON', { status: 400, code: 'INVALID_JSON' });
      }

      // Bootstrap endpoints (no org membership yet)
      if (method === 'POST' && pathname === '/_org/api/v1/orgs') {
        const created = store.createOrg({
          name: body.name,
          slug: body.slug,
          ownerHandle: body.owner_handle,
          ownerDisplayName: body.owner_display_name,
          ownerFeishuOpenId: body.owner_feishu_open_id,
          nodeId: body.node_id,
          hostname: body.hostname,
          pubkeyB64: body.pubkey_b64,
          defaultSharedLineName: body.default_shared_line_name,
          policy: body.policy,
        });
        return sendJson(res, 201, created);
      }

      if (method === 'POST' && pathname === '/_org/api/v1/invites/accept') {
        const joined = store.acceptInvite({
          inviteCode: body.invite_code,
          userHandle: body.user_handle,
          displayName: body.display_name,
          nodeId: body.node_id,
          hostname: body.hostname,
          pubkeyB64: body.pubkey_b64,
          feishuOpenId: body.feishu_open_id,
        });
        broadcastDirectoryInvalidated(joined.org.id);
        return sendJson(res, 200, joined);
      }

      // Feishu Card Callback (authenticated via Feishu verification token + card action HMAC + open_id)
      const feishuCbMatch = pathname.match(/^\/_org\/api\/v1\/orgs\/([^/]+)\/feishu\/callback$/);
      if (method === 'POST' && feishuCbMatch) {
        const orgId = decodeURIComponent(feishuCbMatch[1]);
        const result = processFeishuCallbackPayload(body, { orgIdHint: orgId, fromLongConn: false });
        return sendJson(res, 200, result);
      }

      // Org-scoped authenticated routes
      const orgMatch = pathname.match(/^\/_org\/api\/v1\/orgs\/([^/]+)(.*)$/);
      if (!orgMatch) {
        return sendJson(res, 404, { error: 'Not found', code: 'NOT_FOUND' });
      }
      const orgId = decodeURIComponent(orgMatch[1]);
      const rest = orgMatch[2] || '';
      const { node, member } = authenticateHttp(req, pathname, bodyRaw, orgId);

      if (method === 'POST' && rest === '/invites') {
        const inv = store.createInvite(orgId, member, {
          presetRole: body.preset_role,
          presetCapabilitySlugs: body.preset_capability_slugs,
          presetSharedLineIds: body.preset_shared_line_ids,
          maxUses: body.max_uses,
          ttlSec: body.ttl_sec,
          actorNodeId: node.node_id,
        });
        return sendJson(res, 201, inv);
      }

      if (method === 'GET' && rest === '/directory') {
        const sinceVersion = Number(url.searchParams.get('since_version') || 0);
        return sendJson(res, 200, store.getDirectory(orgId, { sinceVersion }));
      }

      if (method === 'PUT' && rest === '/capabilities') {
        const dir = store.upsertCapabilities(orgId, member, {
          capabilities: body.capabilities,
          assignments: body.assignments,
          availability: body.availability,
          actorNodeId: node.node_id,
        });
        broadcastDirectoryInvalidated(orgId);
        return sendJson(res, 200, dir);
      }

      if (method === 'POST' && rest === '/shared-lines') {
        const sline = store.createSharedLine(orgId, member, {
          name: body.name,
          slug: body.slug,
          description: body.description,
          visibility: body.visibility,
          memberIds: body.member_ids,
          actorNodeId: node.node_id,
        });
        broadcastDirectoryInvalidated(orgId);
        return sendJson(res, 201, { shared_line: sline });
      }

      if (method === 'POST' && rest === '/members/virtual') {
        const vmem = store.addVirtualMember(orgId, member, {
          userHandle: body.user_handle,
          displayName: body.display_name,
          feishuOpenId: body.feishu_open_id,
          capabilitySlugs: body.capability_slugs,
          sharedLineIds: body.shared_line_ids,
          actorNodeId: node.node_id,
        });
        broadcastDirectoryInvalidated(orgId);
        return sendJson(res, 201, { member: vmem });
      }

      const revokeMatch = rest.match(/^\/members\/([^/]+)\/revoke$/);
      if (method === 'POST' && revokeMatch) {
        const targetMemberId = decodeURIComponent(revokeMatch[1]);
        const rev = store.revokeMember(orgId, member, node.node_id, targetMemberId);
        disconnectNodes(orgId, rev.revoked_node_ids);
        for (const ev of rev.notify_events) {
          pushToMember(orgId, ev.recipient_member_id, ev.envelope);
        }
        broadcastDirectoryInvalidated(orgId);
        return sendJson(res, 200, rev);
      }

      if (method === 'POST' && rest === '/inquiries') {
        const created = store.createInquiry(orgId, member, node.node_id, body);
        const delivery = await dispatchPostInquiryCreation(orgId, created);
        return sendJson(res, created.idempotent ? 200 : 201, {
          inquiry: created.inquiry,
          resolved_member_id: created.target_member?.id || '',
          resolved_member_name: created.target_member?.display_name || '',
          resolved_member_kind: created.target_member?.member_kind || 'veeco_node',
          peer_online: Boolean(created.peer_online),
          delivery,
          idempotent: created.idempotent,
        });
      }

      const ackMatch = rest.match(/^\/inquiries\/([^/]+)\/ack$/);
      if (method === 'POST' && ackMatch) {
        const inquiryId = decodeURIComponent(ackMatch[1]);
        const acked = store.ackInquiry(orgId, member, node.node_id, inquiryId, {
          state: body.state,
          cursor: body.cursor,
        });
        return sendJson(res, 200, acked);
      }

      const respMatch = rest.match(/^\/inquiries\/([^/]+)\/respond$/);
      if (method === 'POST' && respMatch) {
        const inquiryId = decodeURIComponent(respMatch[1]);
        const responded = store.respondInquiry(orgId, member, node.node_id, inquiryId, body);
        if (responded.mailbox_event) {
          pushToMember(orgId, responded.mailbox_event.recipient_member_id, responded.mailbox_event.envelope);
        }
        return sendJson(res, 200, {
          inquiry: responded.inquiry,
          ignored: responded.ignored,
        });
      }

      const cancelMatch = rest.match(/^\/inquiries\/([^/]+)\/cancel$/);
      if (method === 'POST' && cancelMatch) {
        const inquiryId = decodeURIComponent(cancelMatch[1]);
        const canceled = store.cancelInquiry(orgId, member, node.node_id, inquiryId, {
          reason: body.reason,
        });
        if (canceled.mailbox_event) {
          pushToMember(orgId, canceled.mailbox_event.recipient_member_id, canceled.mailbox_event.envelope);
        }
        return sendJson(res, 200, { inquiry: canceled.inquiry });
      }

      if (method === 'POST' && rest === '/delegations') {
        const created = store.createDelegation(orgId, member, node.node_id, body);
        const delivery = await dispatchPostDelegationCreation(orgId, created);
        return sendJson(res, created.idempotent ? 200 : 201, {
          delegation: created.delegation,
          resolved_member_id: created.target_member?.id || '',
          resolved_member_name: created.target_member?.display_name || '',
          resolved_member_kind: created.target_member?.member_kind || 'veeco_node',
          peer_online: Boolean(created.peer_online),
          delivery,
          idempotent: created.idempotent,
        });
      }

      const delegRespMatch = rest.match(/^\/delegations\/([^/]+)\/respond$/);
      if (method === 'POST' && delegRespMatch) {
        const delegationId = decodeURIComponent(delegRespMatch[1]);
        const responded = store.respondDelegation(orgId, member, node.node_id, delegationId, body);
        if (responded.mailbox_event) {
          pushToMember(orgId, responded.mailbox_event.recipient_member_id, responded.mailbox_event.envelope);
        }
        return sendJson(res, 200, {
          delegation: responded.delegation,
          ignored: responded.ignored,
        });
      }

      const delegNudgeMatch = rest.match(/^\/delegations\/([^/]+)\/nudge$/);
      if (method === 'POST' && delegNudgeMatch) {
        const delegationId = decodeURIComponent(delegNudgeMatch[1]);
        const nudged = store.nudgeDelegation(orgId, member, node.node_id, delegationId, body);
        const pushed = nudged.mailbox_event
          ? pushToMember(orgId, nudged.mailbox_event.recipient_member_id, nudged.mailbox_event.envelope)
          : 0;
        let feishuResult = null;
        if (nudged.target_member?.external_identity?.feishu_open_id) {
          const org = store.getOrg(orgId);
          try {
            feishuResult = await feishuBridge.sendNudgeCard({
              orgName: org?.name || 'Veeco Team',
              targetMember: nudged.target_member,
              delegation: nudged.delegation,
              fromMemberName: member.display_name,
              message: nudged.message,
            });
          } catch (err) {
            feishuResult = { delivered: false, error: String(err?.message || err) };
          }
        }
        return sendJson(res, 200, {
          ok: true,
          delegation: nudged.delegation,
          delivery: { pushed_ws: pushed, feishu: feishuResult },
        });
      }

      if (method === 'GET' && rest === '/mailbox') {
        const afterSeq = Number(url.searchParams.get('after_seq') || 0);
        const limit = Number(url.searchParams.get('limit') || 100);
        return sendJson(res, 200, store.pullMailbox(orgId, member.id, { afterSeq, limit }));
      }

      if (method === 'POST' && rest === '/mailbox/ack') {
        return sendJson(res, 200, store.ackMailbox(orgId, member.id, node.node_id, Number(body.seq || 0)));
      }

      if (method === 'POST' && rest === '/backup') {
        if (!['owner', 'admin'].includes(member.role)) {
          throw new HubError('仅管理员可执行数据库快照热备', { status: 403, code: 'FORBIDDEN' });
        }
        const snap = store.backupSnapshot(body.dest_dir || '', { maxKeep: body.max_keep || 7 });
        return sendJson(res, 200, { ok: true, backup: snap });
      }

      return sendJson(res, 404, { error: 'Not found', code: 'NOT_FOUND' });
    } catch (err) {
      if (err instanceof HubError) {
        return sendJson(res, err.status, { error: err.message, code: err.code });
      }
      return sendJson(res, 500, { error: 'Org Hub 内部错误', code: 'INTERNAL_ERROR' });
    }
  });

  // WebSocket Gateway: /_org/ws
  server.on('upgrade', (req, socket, head) => {
    const url = new URL(req.url || '/', 'http://localhost');
    if (url.pathname !== '/_org/ws') {
      socket.write('HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n');
      socket.destroy();
      return;
    }
    const ws = acceptWebSocketUpgrade(req, socket, head, { maxMessageBytes: 1024 * 1024 });
    if (!ws) return;

    let session = null; // { orgId, memberId, nodeId, key }

    const authTimer = setTimeout(() => {
      if (!session && !ws.closed) {
        ws.close(4001, 'auth timeout');
      }
    }, 10_000);
    authTimer.unref?.();

    ws.on('text', async (raw) => {
      const msg = safeJsonParse(raw, null);
      if (!msg || typeof msg !== 'object') return;
      const type = String(msg.type || '');
      const payload = msg.payload && typeof msg.payload === 'object' ? msg.payload : {};

      try {
        if (!session) {
          if (type !== 'node.auth') {
            ws.sendText(JSON.stringify({ v: 1, type: 'error', payload: { code: 'UNAUTHENTICATED', message: '请先完成 node.auth' } }));
            ws.close(4001, 'unauthenticated');
            return;
          }
          const orgId = String(payload.org_id || msg.org_id || '').trim();
          const nodeId = String(payload.node_id || '').trim();
          const ts = String(payload.ts || '');
          const nonce = String(payload.nonce || '');
          const sig = String(payload.sig || '');
          if (!orgId || !nodeId || !ts || !nonce || !sig) {
            ws.close(4001, 'missing auth fields');
            return;
          }
          if (Math.abs(nowSec() - Number(ts)) > MAX_CLOCK_SKEW_SEC) {
            ws.close(4001, 'stale auth timestamp');
            return;
          }
          const node = store.getActiveNode(orgId, nodeId);
          if (!node) {
            ws.close(4003, 'node forbidden');
            return;
          }
          const member = store.getMember(orgId, node.member_id);
          if (!member || member.status !== 'active') {
            ws.close(4003, 'member revoked');
            return;
          }
          const expected = signWsAuth(node.hmac_secret, nodeId, orgId, ts, nonce);
          if (!timingSafeEqualHex(sig, expected)) {
            ws.close(4001, 'invalid auth signature');
            return;
          }

          clearTimeout(authTimer);
          const key = `${orgId}:${nodeId}`;
          const prev = sockets.get(key);
          if (prev && prev.ws !== ws) {
            try {
              prev.ws.close(1000, 'replaced by newer connection');
            } catch {
              // ignore
            }
          }
          session = { orgId, memberId: member.id, nodeId, key };
          sockets.set(key, { ws, ...session });
          store.setNodeOnline(nodeId, true, [orgId]);

          const dir = store.getDirectory(orgId);
          ws.sendText(
            JSON.stringify({
              v: 1,
              type: 'node.auth.ok',
              ts: nowSec(),
              org_id: orgId,
              payload: {
                member_id: member.id,
                role: member.role,
                directory_version: dir.directory_version,
              },
            }),
          );

          // Flush pending Store-and-Forward mailbox events after client's cursor
          const afterSeq = Math.max(0, Number(payload.last_mailbox_cursor) || 0);
          const pending = store.pullMailbox(orgId, member.id, { afterSeq, limit: 100 });
          for (const ev of pending.events) {
            ws.sendText(JSON.stringify(ev.envelope));
          }
          return;
        }

        // Authenticated messages
        store.touchHeartbeat(session.nodeId);
        const member = store.getMember(session.orgId, session.memberId);
        if (!member || member.status !== 'active') {
          ws.close(4003, 'member revoked');
          return;
        }

        if (type === 'ping') {
          ws.sendText(JSON.stringify({ v: 1, type: 'pong', ts: nowSec(), org_id: session.orgId, payload: {} }));
          return;
        }

        if (type === 'a2a.inquiry.create') {
          const created = store.createInquiry(session.orgId, member, session.nodeId, payload);
          const delivery = await dispatchPostInquiryCreation(session.orgId, created);
          ws.sendText(
            JSON.stringify({
              v: 1,
              type: 'a2a.inquiry.routed',
              ts: nowSec(),
              org_id: session.orgId,
              payload: {
                inquiry_id: created.inquiry.id,
                status: created.inquiry.status,
                resolved_member_id: created.target_member?.id || '',
                resolved_member_name: created.target_member?.display_name || '',
                resolved_member_kind: created.target_member?.member_kind || 'veeco_node',
                peer_online: Boolean(created.peer_online),
                delivery,
              },
            }),
          );
          return;
        }

        if (type === 'a2a.inquiry.ack') {
          const acked = store.ackInquiry(session.orgId, member, session.nodeId, payload.inquiry_id, {
            state: payload.state,
            cursor: payload.cursor,
          });
          ws.sendText(JSON.stringify({ v: 1, type: 'a2a.inquiry.ack.ok', ts: nowSec(), org_id: session.orgId, payload: acked }));
          return;
        }

        if (type === 'a2a.inquiry.answer' || type === 'a2a.inquiry.reject') {
          const responded = store.respondInquiry(session.orgId, member, session.nodeId, payload.inquiry_id, {
            ...payload,
            action: type === 'a2a.inquiry.reject' ? 'reject' : 'answer',
          });
          if (responded.mailbox_event) {
            pushToMember(session.orgId, responded.mailbox_event.recipient_member_id, responded.mailbox_event.envelope);
          }
          ws.sendText(
            JSON.stringify({
              v: 1,
              type: 'a2a.inquiry.respond.ok',
              ts: nowSec(),
              org_id: session.orgId,
              payload: { inquiry_id: payload.inquiry_id, ignored: responded.ignored },
            }),
          );
          return;
        }

        if (type === 'a2a.inquiry.cancel') {
          const canceled = store.cancelInquiry(session.orgId, member, session.nodeId, payload.inquiry_id, {
            reason: payload.reason,
          });
          if (canceled.mailbox_event) {
            pushToMember(session.orgId, canceled.mailbox_event.recipient_member_id, canceled.mailbox_event.envelope);
          }
          return;
        }

        if (type === 'mailbox.ack') {
          store.ackMailbox(session.orgId, member.id, session.nodeId, Number(payload.seq || 0));
          return;
        }
      } catch (err) {
        const code = err instanceof HubError ? err.code : 'INTERNAL_ERROR';
        const message = err instanceof HubError ? err.message : '处理消息失败';
        ws.sendText(
          JSON.stringify({
            v: 1,
            type: 'error',
            ts: nowSec(),
            org_id: session?.orgId || '',
            payload: { code, message, inquiry_id: payload.inquiry_id || '' },
          }),
        );
      }
    });

    ws.on('close', () => {
      clearTimeout(authTimer);
      if (session) {
        const cur = sockets.get(session.key);
        if (cur && cur.ws === ws) {
          sockets.delete(session.key);
        }
        // Check if this node still has another org socket open
        let stillHas = false;
        for (const c of sockets.values()) {
          if (c.nodeId === session.nodeId && !c.ws.closed) {
            stillHas = true;
            break;
          }
        }
        if (!stillHas) {
          store.setNodeOnline(session.nodeId, false);
        }
      }
    });
  });

  const pingTimer = setInterval(() => {
    for (const conn of sockets.values()) {
      if (!conn.ws.closed) conn.ws.ping();
    }
  }, Math.max(5000, Number(heartbeatIntervalMs) || 30_000));
  pingTimer.unref?.();

  async function shutdown() {
    clearInterval(pingTimer);
    feishuWs.stop();
    for (const conn of sockets.values()) {
      try {
        conn.ws.close(1001, 'server shutting down');
      } catch {
        // ignore
      }
    }
    sockets.clear();
    await new Promise((resolve) => server.close(() => resolve()));
    store.close();
  }

  return { server, store, feishuBridge, feishuWs, sockets, shutdown };
}

function parseCliArgs(argv) {
  const out = { host: '127.0.0.1', port: 8790, data: '.runtime/org-hub' };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '--host' && argv[i + 1]) out.host = argv[++i];
    else if (a === '--port' && argv[i + 1]) out.port = Number(argv[++i]) || 8790;
    else if (a === '--data' && argv[i + 1]) out.data = argv[++i];
  }
  return out;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const opts = parseCliArgs(process.argv.slice(2));
  const dataDir = path.resolve(opts.data);
  const dbPath = path.join(dataDir, 'org-hub.sqlite3');
  const hub = createOrgHubServer({ dbPath, dataDir });
  hub.server.listen(opts.port, opts.host, () => {
    console.log(`Veeco Org Hub listening on http://${opts.host}:${opts.port} (data: ${dataDir})`);
  });
  const onSig = () => {
    hub.shutdown().finally(() => process.exit(0));
  };
  process.on('SIGINT', onSig);
  process.on('SIGTERM', onSig);
}
