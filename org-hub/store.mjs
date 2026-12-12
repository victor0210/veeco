/**
 * SQLite WAL store & domain logic for Veeco Federated Org Hub (Phase 1).
 *
 * Zero third-party dependencies — built on Node 24's `node:sqlite` (DatabaseSync).
 *
 * Key engineering invariants:
 * - Single-writer lockfile guard on file-backed data dirs to block accidental
 *   multi-container / NFS concurrent mounts.
 * - Online presence & heartbeats stay in memory; DB only writes on state changes.
 * - All mutations respect RBAC, hop limits, cycle guards, and terminal immutability.
 * - Audit logs record metadata only — never raw question/answer content.
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';

export const TERMINAL_STATES = new Set([
  'answered',
  'rejected',
  'expired',
  'canceled',
  'failed_fallback',
]);

export const DELEGATION_TERMINAL_STATES = new Set([
  'completed',
  'rejected',
  'canceled',
]);

export const DEFAULT_POLICY = Object.freeze({
  max_hops: 1,
  allow_l0_auto: false,
  default_timeout_sec: 3600,
  rate_limit_10m: 5,
  purge_after_sec: 30 * 24 * 3600,
});

export function nowSec() {
  return Math.floor(Date.now() / 1000);
}

export function uid(prefix = '') {
  const hex = crypto.randomBytes(12).toString('hex');
  return prefix ? `${prefix}_${hex}` : hex;
}

export function sha256Hex(value) {
  return crypto.createHash('sha256').update(String(value || ''), 'utf8').digest('hex');
}

export function safeJsonParse(raw, fallback) {
  if (!raw || typeof raw !== 'string') return fallback;
  try {
    const parsed = JSON.parse(raw);
    return parsed === null || parsed === undefined ? fallback : parsed;
  } catch {
    return fallback;
  }
}

export function slugify(raw, fallback = 'item') {
  const cleaned = String(raw || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9\u4e00-\u9fa5_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
  return cleaned || `${fallback}-${crypto.randomBytes(3).toString('hex')}`;
}

export class HubError extends Error {
  constructor(message, { status = 400, code = 'BAD_REQUEST', detail = null } = {}) {
    super(message);
    this.name = 'HubError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export class SlidingRateLimiter {
  constructor(windowMs = 10 * 60 * 1000) {
    this.windowMs = windowMs;
    this.buckets = new Map();
  }

  allow(key, maxHits, nowMs = Date.now()) {
    const limit = Math.max(1, Number(maxHits) || 5);
    const cutoff = nowMs - this.windowMs;
    let list = this.buckets.get(key);
    if (!list) {
      list = [];
      this.buckets.set(key, list);
    }
    while (list.length > 0 && list[0] <= cutoff) {
      list.shift();
    }
    if (list.length >= limit) {
      return false;
    }
    list.push(nowMs);
    if (this.buckets.size > 4096) {
      for (const [k, v] of this.buckets) {
        if (!v.length || v[v.length - 1] <= cutoff) this.buckets.delete(k);
      }
    }
    return true;
  }
}

export const HUB_SCHEMA = `
CREATE TABLE IF NOT EXISTS orgs (
  id TEXT PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  owner_member_id TEXT NOT NULL,
  policy_json TEXT NOT NULL DEFAULT '{}',
  directory_version INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'active',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS org_members (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  user_handle TEXT NOT NULL,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member',
  member_kind TEXT NOT NULL DEFAULT 'veeco_node',
  availability TEXT NOT NULL DEFAULT 'active',
  external_identity_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'active',
  joined_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  UNIQUE(org_id, user_handle)
);
CREATE INDEX IF NOT EXISTS idx_org_members_org_status ON org_members(org_id, status);

CREATE TABLE IF NOT EXISTS org_nodes (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  member_id TEXT NOT NULL REFERENCES org_members(id) ON DELETE CASCADE,
  node_id TEXT NOT NULL,
  hostname TEXT NOT NULL DEFAULT '',
  auth_scheme TEXT NOT NULL DEFAULT 'hmac-sha256-v1',
  hmac_secret TEXT NOT NULL DEFAULT '',
  pubkey_b64 TEXT NOT NULL DEFAULT '',
  priority INTEGER NOT NULL DEFAULT 100,
  online INTEGER NOT NULL DEFAULT 0,
  last_seen_at INTEGER NOT NULL DEFAULT 0,
  last_mailbox_cursor INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active',
  created_at INTEGER NOT NULL,
  UNIQUE(org_id, node_id)
);
CREATE INDEX IF NOT EXISTS idx_org_nodes_member_online ON org_nodes(org_id, member_id, online DESC, priority DESC);
CREATE INDEX IF NOT EXISTS idx_org_nodes_node_id ON org_nodes(node_id, status);

CREATE TABLE IF NOT EXISTS org_invites (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  code_hash TEXT UNIQUE NOT NULL,
  preset_role TEXT NOT NULL DEFAULT 'member',
  preset_capability_slugs_json TEXT NOT NULL DEFAULT '[]',
  preset_shared_line_ids_json TEXT NOT NULL DEFAULT '[]',
  max_uses INTEGER NOT NULL DEFAULT 1,
  used_count INTEGER NOT NULL DEFAULT 0,
  expires_at INTEGER NOT NULL,
  created_by TEXT NOT NULL REFERENCES org_members(id),
  revoked_at INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_invites_org ON org_invites(org_id, expires_at);

CREATE TABLE IF NOT EXISTS org_capabilities (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  slug TEXT NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  keywords_json TEXT NOT NULL DEFAULT '[]',
  default_sla_sec INTEGER NOT NULL DEFAULT 3600,
  allow_l0_auto INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  UNIQUE(org_id, slug)
);

CREATE TABLE IF NOT EXISTS org_member_capabilities (
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  member_id TEXT NOT NULL REFERENCES org_members(id) ON DELETE CASCADE,
  capability_id TEXT NOT NULL REFERENCES org_capabilities(id) ON DELETE CASCADE,
  routing_weight INTEGER NOT NULL DEFAULT 100,
  l0_mode TEXT NOT NULL DEFAULT 'draft_only',
  created_at INTEGER NOT NULL,
  PRIMARY KEY(org_id, member_id, capability_id)
);
CREATE INDEX IF NOT EXISTS idx_omc_cap_weight ON org_member_capabilities(org_id, capability_id, routing_weight DESC);

CREATE TABLE IF NOT EXISTS org_shared_lines (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  slug TEXT NOT NULL,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  visibility TEXT NOT NULL DEFAULT 'org_all',
  status TEXT NOT NULL DEFAULT 'active',
  created_by TEXT NOT NULL REFERENCES org_members(id),
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  UNIQUE(org_id, slug)
);

CREATE TABLE IF NOT EXISTS org_shared_line_members (
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  shared_line_id TEXT NOT NULL REFERENCES org_shared_lines(id) ON DELETE CASCADE,
  member_id TEXT NOT NULL REFERENCES org_members(id) ON DELETE CASCADE,
  can_inquire INTEGER NOT NULL DEFAULT 1,
  can_answer INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(shared_line_id, member_id)
);

CREATE TABLE IF NOT EXISTS a2a_inquiries (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  shared_line_id TEXT NOT NULL REFERENCES org_shared_lines(id),
  root_inquiry_id TEXT NOT NULL,
  parent_inquiry_id TEXT NOT NULL DEFAULT '',
  hop_count INTEGER NOT NULL DEFAULT 0,
  max_hops INTEGER NOT NULL DEFAULT 1,
  visited_members_json TEXT NOT NULL DEFAULT '[]',

  from_member_id TEXT NOT NULL REFERENCES org_members(id),
  from_node_id TEXT NOT NULL,
  source_task_ref TEXT NOT NULL DEFAULT '',

  target_capability_slug TEXT NOT NULL DEFAULT '',
  target_member_id TEXT NOT NULL DEFAULT '',
  claimed_node_id TEXT NOT NULL DEFAULT '',

  urgency TEXT NOT NULL DEFAULT 'blocking',
  cipher_suite TEXT NOT NULL DEFAULT 'tls-hub-v1',
  payload_json TEXT NOT NULL,
  answer_json TEXT NOT NULL DEFAULT '',
  resolution_mode TEXT NOT NULL DEFAULT '',

  status TEXT NOT NULL DEFAULT 'routed',
  deadline_at INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  expires_purge_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_a2a_inq_org_target_status ON a2a_inquiries(org_id, target_member_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_a2a_inq_org_from_status ON a2a_inquiries(org_id, from_member_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_a2a_inq_deadline ON a2a_inquiries(status, deadline_at);

CREATE TABLE IF NOT EXISTS a2a_mailbox_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  recipient_member_id TEXT NOT NULL REFERENCES org_members(id) ON DELETE CASCADE,
  inquiry_id TEXT NOT NULL DEFAULT '',
  event_type TEXT NOT NULL,
  envelope_json TEXT NOT NULL,
  delivered_at INTEGER NOT NULL DEFAULT 0,
  acked_at INTEGER NOT NULL DEFAULT 0,
  acked_node_id TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mailbox_recipient_seq ON a2a_mailbox_events(recipient_member_id, seq);
CREATE INDEX IF NOT EXISTS idx_mailbox_unacked ON a2a_mailbox_events(recipient_member_id, acked_at, seq);

CREATE TABLE IF NOT EXISTS a2a_delegations (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  shared_line_id TEXT NOT NULL REFERENCES org_shared_lines(id),
  goal_id TEXT NOT NULL DEFAULT '',
  goal_node_id TEXT NOT NULL DEFAULT '',
  from_member_id TEXT NOT NULL REFERENCES org_members(id),
  from_node_id TEXT NOT NULL,
  target_member_id TEXT NOT NULL REFERENCES org_members(id),
  target_capability_slug TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  brief TEXT NOT NULL DEFAULT '',
  criteria TEXT NOT NULL DEFAULT '',
  due TEXT NOT NULL DEFAULT '',
  delivery_summary TEXT NOT NULL DEFAULT '',
  reject_reason TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending_accept',
  revision INTEGER NOT NULL DEFAULT 1,
  feishu_message_id TEXT NOT NULL DEFAULT '',
  deadline_at INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_a2a_deleg_org_target ON a2a_delegations(org_id, target_member_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_a2a_deleg_org_from ON a2a_delegations(org_id, from_member_id, status, updated_at DESC);

CREATE TABLE IF NOT EXISTS org_audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  org_id TEXT NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  actor_member_id TEXT NOT NULL DEFAULT '',
  actor_node_id TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  target_id TEXT NOT NULL DEFAULT '',
  meta_json TEXT NOT NULL DEFAULT '{}',
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_org_created ON org_audit_logs(org_id, created_at DESC);
`;

function _isPidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err && err.code === 'EPERM';
  }
}

export class OrgHubStore {
  constructor({ dbPath = ':memory:', dataDir = '' } = {}) {
    this.isMemory = dbPath === ':memory:';
    this.dataDir = this.isMemory ? '' : (dataDir || path.dirname(path.resolve(dbPath)));
    this.dbPath = this.isMemory ? ':memory:' : path.resolve(dbPath);
    this.lockPath = '';
    this.rateLimiter = new SlidingRateLimiter(10 * 60 * 1000);
    // In-memory presence map: node_id -> { org_ids: Set, last_seen_at: number }
    this.onlinePresence = new Map();

    if (!this.isMemory) {
      fs.mkdirSync(this.dataDir, { recursive: true, mode: 0o700 });
      this._acquireLock();
    }

    this.db = new DatabaseSync(this.dbPath);
    this.db.exec('PRAGMA foreign_keys = ON;');
    this.db.exec('PRAGMA busy_timeout = 5000;');
    this.db.exec('PRAGMA temp_store = MEMORY;');
    if (!this.isMemory) {
      this.db.exec('PRAGMA journal_mode = WAL;');
      this.db.exec('PRAGMA synchronous = NORMAL;');
    }
    this.db.exec(HUB_SCHEMA);
    // Reset stale online flags on process start
    this.db.exec('UPDATE org_nodes SET online = 0 WHERE online != 0;');
  }

  _acquireLock() {
    const lockPath = path.join(this.dataDir, '.org-hub.lock');
    if (fs.existsSync(lockPath)) {
      try {
        const prev = safeJsonParse(fs.readFileSync(lockPath, 'utf8'), {});
        if (prev.pid && _isPidAlive(Number(prev.pid))) {
          throw new HubError(
            `Data directory ${this.dataDir} is locked by active org-hub PID ${prev.pid}. Do not mount the same SQLite directory across multiple instances.`,
            { status: 409, code: 'DATA_DIR_LOCKED' },
          );
        }
      } catch (err) {
        if (err instanceof HubError) throw err;
      }
      try {
        fs.unlinkSync(lockPath);
      } catch {
        // ignore stale unlink error
      }
    }
    const payload = JSON.stringify({ pid: process.pid, started_at: nowSec() });
    try {
      fs.writeFileSync(lockPath, payload, { flag: 'wx', mode: 0o600 });
    } catch (err) {
      if (err && err.code === 'EEXIST') {
        throw new HubError(
          `Data directory ${this.dataDir} is already locked by another org-hub process.`,
          { status: 409, code: 'DATA_DIR_LOCKED' },
        );
      }
      throw err;
    }
    this.lockPath = lockPath;
  }

  close() {
    try {
      this.db.close();
    } catch {
      // ignore close errors
    }
    if (this.lockPath) {
      try {
        fs.unlinkSync(this.lockPath);
      } catch {
        // ignore
      }
      this.lockPath = '';
    }
  }

  tx(fn) {
    this.db.exec('BEGIN IMMEDIATE');
    try {
      const result = fn();
      this.db.exec('COMMIT');
      return result;
    } catch (err) {
      try {
        this.db.exec('ROLLBACK');
      } catch {
        // ignore
      }
      throw err;
    }
  }

  audit(orgId, actorMemberId, actorNodeId, action, targetId = '', meta = {}) {
    this.db
      .prepare(
        `INSERT INTO org_audit_logs(org_id, actor_member_id, actor_node_id, action, target_id, meta_json, created_at)
         VALUES(?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        String(orgId || ''),
        String(actorMemberId || ''),
        String(actorNodeId || ''),
        String(action || ''),
        String(targetId || ''),
        JSON.stringify(meta || {}),
        nowSec(),
      );
  }

  _bumpDirectoryVersion(orgId) {
    this.db
      .prepare('UPDATE orgs SET directory_version = directory_version + 1, updated_at = ? WHERE id = ?')
      .run(nowSec(), orgId);
  }

  getOrg(orgId) {
    const row = this.db.prepare('SELECT * FROM orgs WHERE id = ?').get(orgId);
    if (!row) return null;
    return {
      ...row,
      policy: { ...DEFAULT_POLICY, ...safeJsonParse(row.policy_json, {}) },
    };
  }

  getMember(orgId, memberId) {
    const row = this.db
      .prepare('SELECT * FROM org_members WHERE org_id = ? AND id = ?')
      .get(orgId, memberId);
    if (!row) return null;
    return {
      ...row,
      external_identity: safeJsonParse(row.external_identity_json, {}),
    };
  }

  getActiveNode(orgId, nodeId) {
    return this.db
      .prepare("SELECT * FROM org_nodes WHERE org_id = ? AND node_id = ? AND status = 'active'")
      .get(orgId, nodeId) || null;
  }

  listNodesByNodeId(nodeId) {
    return this.db
      .prepare(
        `SELECT n.*, m.role, m.status AS member_status, m.display_name, m.user_handle
         FROM org_nodes n
         JOIN org_members m ON m.id = n.member_id
         WHERE n.node_id = ? AND n.status = 'active' AND m.status = 'active'`,
      )
      .all(nodeId);
  }

  setNodeOnline(nodeId, online, orgIds = null) {
    const ts = nowSec();
    if (online) {
      const prev = this.onlinePresence.get(nodeId) || { orgIds: new Set(), lastSeenAt: ts };
      if (Array.isArray(orgIds)) {
        for (const oid of orgIds) prev.orgIds.add(oid);
      }
      prev.lastSeenAt = ts;
      this.onlinePresence.set(nodeId, prev);
      this.db
        .prepare("UPDATE org_nodes SET online = 1, last_seen_at = ? WHERE node_id = ? AND status = 'active'")
        .run(ts, nodeId);
    } else {
      this.onlinePresence.delete(nodeId);
      this.db
        .prepare("UPDATE org_nodes SET online = 0, last_seen_at = ? WHERE node_id = ? AND status = 'active'")
        .run(ts, nodeId);
    }
  }

  touchHeartbeat(nodeId) {
    const entry = this.onlinePresence.get(nodeId);
    if (entry) {
      entry.lastSeenAt = nowSec();
    }
  }

  isMemberOnline(orgId, memberId) {
    const rows = this.db
      .prepare("SELECT node_id FROM org_nodes WHERE org_id = ? AND member_id = ? AND status = 'active'")
      .all(orgId, memberId);
    return rows.some((r) => this.onlinePresence.has(r.node_id));
  }

  createOrg({
    name,
    slug = '',
    ownerHandle = 'owner',
    ownerDisplayName = 'Owner',
    ownerFeishuOpenId = '',
    nodeId,
    hostname = '',
    pubkeyB64 = '',
    defaultSharedLineName = '团队协作线',
    policy = {},
  }) {
    const cleanName = String(name || '').trim().slice(0, 80);
    if (!cleanName) throw new HubError('组织名称不能为空', { status: 400, code: 'INVALID_ORG_NAME' });
    const cleanNodeId = String(nodeId || '').trim();
    if (!cleanNodeId || cleanNodeId.length < 8) {
      throw new HubError('node_id 不合法', { status: 400, code: 'INVALID_NODE_ID' });
    }
    const cleanHandle = slugify(ownerHandle || ownerDisplayName || 'owner', 'owner');
    const cleanDisplay = String(ownerDisplayName || cleanHandle).trim().slice(0, 64);
    const cleanSlug = slugify(slug || cleanName, 'org');
    const ts = nowSec();
    const orgId = uid('org');
    const memberId = uid('mem');
    const orgNodeId = uid('onode');
    const nodeSecret = crypto.randomBytes(32).toString('base64url');
    const sharedLineId = uid('sline');
    const mergedPolicy = { ...DEFAULT_POLICY, ...(policy && typeof policy === 'object' ? policy : {}) };

    return this.tx(() => {
      let finalSlug = cleanSlug;
      if (this.db.prepare('SELECT 1 FROM orgs WHERE slug = ?').get(finalSlug)) {
        finalSlug = `${cleanSlug.slice(0, 38)}-${crypto.randomBytes(3).toString('hex')}`;
      }
      this.db
        .prepare(
          `INSERT INTO orgs(id, slug, name, owner_member_id, policy_json, directory_version, status, created_at, updated_at)
           VALUES(?, ?, ?, ?, ?, 1, 'active', ?, ?)`,
        )
        .run(orgId, finalSlug, cleanName, memberId, JSON.stringify(mergedPolicy), ts, ts);

      const ownerExt = String(ownerFeishuOpenId || '').trim()
        ? JSON.stringify({ feishu_open_id: String(ownerFeishuOpenId).trim().slice(0, 100) })
        : '{}';
      this.db
        .prepare(
          `INSERT INTO org_members(id, org_id, user_handle, display_name, role, member_kind, availability, external_identity_json, status, joined_at, updated_at)
           VALUES(?, ?, ?, ?, 'owner', 'veeco_node', 'active', ?, 'active', ?, ?)`,
        )
        .run(memberId, orgId, cleanHandle, cleanDisplay, ownerExt, ts, ts);

      this.db
        .prepare(
          `INSERT INTO org_nodes(id, org_id, member_id, node_id, hostname, auth_scheme, hmac_secret, pubkey_b64, priority, online, last_seen_at, last_mailbox_cursor, status, created_at)
           VALUES(?, ?, ?, ?, ?, 'hmac-sha256-v1', ?, ?, 100, 0, ?, 0, 'active', ?)`,
        )
        .run(orgNodeId, orgId, memberId, cleanNodeId, String(hostname || '').slice(0, 120), nodeSecret, String(pubkeyB64 || ''), ts, ts);

      const lineName = String(defaultSharedLineName || '团队协作线').trim().slice(0, 64) || '团队协作线';
      this.db
        .prepare(
          `INSERT INTO org_shared_lines(id, org_id, slug, name, description, visibility, status, created_by, created_at, updated_at)
           VALUES(?, ?, ?, ?, '默认组织共享工作线', 'org_all', 'active', ?, ?, ?)`,
        )
        .run(sharedLineId, orgId, slugify(lineName, 'shared'), lineName, memberId, ts, ts);

      this.audit(orgId, memberId, cleanNodeId, 'org.create', orgId, { slug: finalSlug });

      return {
        org: this.getOrg(orgId),
        member: this.getMember(orgId, memberId),
        node: {
          id: orgNodeId,
          node_id: cleanNodeId,
          auth_scheme: 'hmac-sha256-v1',
          node_secret: nodeSecret,
        },
        default_shared_line: this.db.prepare('SELECT * FROM org_shared_lines WHERE id = ?').get(sharedLineId),
      };
    });
  }

  createInvite(orgId, actorMember, {
    presetRole = 'member',
    presetCapabilitySlugs = [],
    presetSharedLineIds = [],
    maxUses = 5,
    ttlSec = 7 * 24 * 3600,
    actorNodeId = '',
  } = {}) {
    if (!['owner', 'admin'].includes(actorMember.role)) {
      throw new HubError('仅组织管理员或所有者可生成邀请码', { status: 403, code: 'FORBIDDEN' });
    }
    const cleanRole = ['admin', 'member', 'guest'].includes(presetRole) ? presetRole : 'member';
    if (cleanRole === 'admin' && actorMember.role !== 'owner') {
      throw new HubError('仅组织所有者可签发管理员邀请码', { status: 403, code: 'FORBIDDEN' });
    }
    const code = `vteam_${crypto.randomBytes(12).toString('base64url')}`;
    const codeHash = sha256Hex(code);
    const ts = nowSec();
    const expiresAt = ts + Math.max(300, Math.min(30 * 24 * 3600, Number(ttlSec) || 7 * 24 * 3600));
    const inviteId = uid('inv');
    const uses = Math.max(1, Math.min(100, Number(maxUses) || 5));

    return this.tx(() => {
      this.db
        .prepare(
          `INSERT INTO org_invites(id, org_id, code_hash, preset_role, preset_capability_slugs_json, preset_shared_line_ids_json, max_uses, used_count, expires_at, created_by, revoked_at, created_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 0, ?)`,
        )
        .run(
          inviteId,
          orgId,
          codeHash,
          cleanRole,
          JSON.stringify(Array.isArray(presetCapabilitySlugs) ? presetCapabilitySlugs : []),
          JSON.stringify(Array.isArray(presetSharedLineIds) ? presetSharedLineIds : []),
          uses,
          expiresAt,
          actorMember.id,
          ts,
        );
      this.audit(orgId, actorMember.id, actorNodeId, 'invite.create', inviteId, {
        preset_role: cleanRole,
        max_uses: uses,
      });
      return {
        invite_id: inviteId,
        invite_code: code,
        preset_role: cleanRole,
        max_uses: uses,
        expires_at: expiresAt,
      };
    });
  }

  acceptInvite({
    inviteCode,
    userHandle = '',
    displayName = '',
    nodeId,
    hostname = '',
    pubkeyB64 = '',
    feishuOpenId = '',
  }) {
    const cleanCode = String(inviteCode || '').trim();
    if (!cleanCode) throw new HubError('邀请码不能为空', { status: 400, code: 'INVALID_INVITE' });
    const cleanNodeId = String(nodeId || '').trim();
    if (!cleanNodeId || cleanNodeId.length < 8) {
      throw new HubError('node_id 不合法', { status: 400, code: 'INVALID_NODE_ID' });
    }
    const ts = nowSec();
    const codeHash = sha256Hex(cleanCode);

    return this.tx(() => {
      const inv = this.db.prepare('SELECT * FROM org_invites WHERE code_hash = ?').get(codeHash);
      if (!inv || inv.revoked_at > 0) {
        throw new HubError('邀请码无效或已吊销', { status: 404, code: 'INVITE_NOT_FOUND' });
      }
      if (inv.expires_at <= ts) {
        throw new HubError('邀请码已过期', { status: 410, code: 'INVITE_EXPIRED' });
      }
      if (inv.used_count >= inv.max_uses) {
        throw new HubError('邀请码使用次数已达上限', { status: 410, code: 'INVITE_EXHAUSTED' });
      }

      const org = this.getOrg(inv.org_id);
      if (!org || org.status !== 'active') {
        throw new HubError('目标组织不可用', { status: 410, code: 'ORG_INACTIVE' });
      }

      // If this node already exists in the org, rotate secret and return existing membership
      const existingNode = this.db
        .prepare('SELECT * FROM org_nodes WHERE org_id = ? AND node_id = ?')
        .get(org.id, cleanNodeId);
      if (existingNode && existingNode.status === 'active') {
        const existingMember = this.getMember(org.id, existingNode.member_id);
        if (existingMember && existingMember.status === 'active') {
          return {
            org,
            member: existingMember,
            node: {
              id: existingNode.id,
              node_id: existingNode.node_id,
              auth_scheme: existingNode.auth_scheme,
              node_secret: existingNode.hmac_secret,
            },
            idempotent: true,
          };
        }
      }

      const baseHandle = slugify(userHandle || displayName || 'member', 'member');
      let finalHandle = baseHandle;
      if (this.db.prepare('SELECT 1 FROM org_members WHERE org_id = ? AND user_handle = ?').get(org.id, finalHandle)) {
        finalHandle = `${baseHandle.slice(0, 38)}-${crypto.randomBytes(2).toString('hex')}`;
      }
      const cleanDisplay = String(displayName || finalHandle).trim().slice(0, 64);
      const memberId = uid('mem');
      const orgNodeId = uid('onode');
      const nodeSecret = crypto.randomBytes(32).toString('base64url');
      const extIdentity = feishuOpenId ? { feishu_open_id: String(feishuOpenId).trim() } : {};

      this.db
        .prepare(
          `INSERT INTO org_members(id, org_id, user_handle, display_name, role, member_kind, availability, external_identity_json, status, joined_at, updated_at)
           VALUES(?, ?, ?, ?, ?, 'veeco_node', 'active', ?, 'active', ?, ?)`,
        )
        .run(memberId, org.id, finalHandle, cleanDisplay, inv.preset_role, JSON.stringify(extIdentity), ts, ts);

      this.db
        .prepare(
          `INSERT INTO org_nodes(id, org_id, member_id, node_id, hostname, auth_scheme, hmac_secret, pubkey_b64, priority, online, last_seen_at, last_mailbox_cursor, status, created_at)
           VALUES(?, ?, ?, ?, ?, 'hmac-sha256-v1', ?, ?, 100, 0, ?, 0, 'active', ?)`,
        )
        .run(orgNodeId, org.id, memberId, cleanNodeId, String(hostname || '').slice(0, 120), nodeSecret, String(pubkeyB64 || ''), ts, ts);

      // Apply preset capabilities
      const presetCaps = safeJsonParse(inv.preset_capability_slugs_json, []);
      for (const capSlug of presetCaps) {
        const cap = this.db
          .prepare("SELECT id FROM org_capabilities WHERE org_id = ? AND slug = ? AND status = 'active'")
          .get(org.id, String(capSlug || '').trim());
        if (cap) {
          this.db
            .prepare(
              `INSERT OR IGNORE INTO org_member_capabilities(org_id, member_id, capability_id, routing_weight, l0_mode, created_at)
               VALUES(?, ?, ?, 100, 'draft_only', ?)`,
            )
            .run(org.id, memberId, cap.id, ts);
        }
      }

      // Apply preset shared line memberships
      const presetLines = safeJsonParse(inv.preset_shared_line_ids_json, []);
      for (const slineId of presetLines) {
        const line = this.db
          .prepare("SELECT id FROM org_shared_lines WHERE org_id = ? AND id = ? AND status = 'active'")
          .get(org.id, String(slineId || '').trim());
        if (line) {
          this.db
            .prepare(
              `INSERT OR IGNORE INTO org_shared_line_members(org_id, shared_line_id, member_id, can_inquire, can_answer, created_at)
               VALUES(?, ?, ?, 1, 1, ?)`,
            )
            .run(org.id, line.id, memberId, ts);
        }
      }

      this.db
        .prepare('UPDATE org_invites SET used_count = used_count + 1 WHERE id = ?')
        .run(inv.id);
      this._bumpDirectoryVersion(org.id);
      this.audit(org.id, memberId, cleanNodeId, 'invite.use', inv.id, { role: inv.preset_role });

      return {
        org: this.getOrg(org.id),
        member: this.getMember(org.id, memberId),
        node: {
          id: orgNodeId,
          node_id: cleanNodeId,
          auth_scheme: 'hmac-sha256-v1',
          node_secret: nodeSecret,
        },
      };
    });
  }

  addVirtualMember(orgId, actorMember, {
    userHandle = '',
    displayName,
    feishuOpenId = '',
    capabilitySlugs = [],
    sharedLineIds = [],
    actorNodeId = '',
  }) {
    if (!['owner', 'admin'].includes(actorMember.role)) {
      throw new HubError('仅管理员可添加飞书轻节点成员', { status: 403, code: 'FORBIDDEN' });
    }
    const cleanDisplay = String(displayName || '').trim().slice(0, 64);
    if (!cleanDisplay) throw new HubError('成员名称不能为空', { status: 400, code: 'INVALID_DISPLAY_NAME' });
    const cleanOpenId = String(feishuOpenId || '').trim();
    if (!cleanOpenId) {
      throw new HubError('飞书轻节点成员需要提供 feishu_open_id', { status: 400, code: 'MISSING_FEISHU_OPEN_ID' });
    }
    const ts = nowSec();
    const memberId = uid('mem');
    const baseHandle = slugify(userHandle || cleanDisplay, 'feishu');

    return this.tx(() => {
      let finalHandle = baseHandle;
      if (this.db.prepare('SELECT 1 FROM org_members WHERE org_id = ? AND user_handle = ?').get(orgId, finalHandle)) {
        finalHandle = `${baseHandle.slice(0, 38)}-${crypto.randomBytes(2).toString('hex')}`;
      }
      this.db
        .prepare(
          `INSERT INTO org_members(id, org_id, user_handle, display_name, role, member_kind, availability, external_identity_json, status, joined_at, updated_at)
           VALUES(?, ?, ?, ?, 'member', 'feishu_virtual', 'active', ?, 'active', ?, ?)`,
        )
        .run(
          memberId,
          orgId,
          finalHandle,
          cleanDisplay,
          JSON.stringify({ feishu_open_id: cleanOpenId }),
          ts,
          ts,
        );
      for (const slug of Array.isArray(capabilitySlugs) ? capabilitySlugs : []) {
        const cap = this.db
          .prepare("SELECT id FROM org_capabilities WHERE org_id = ? AND slug = ? AND status = 'active'")
          .get(orgId, String(slug || '').trim());
        if (cap) {
          this.db
            .prepare(
              `INSERT OR IGNORE INTO org_member_capabilities(org_id, member_id, capability_id, routing_weight, l0_mode, created_at)
               VALUES(?, ?, ?, 80, 'off', ?)`,
            )
            .run(orgId, memberId, cap.id, ts);
        }
      }
      for (const slineId of Array.isArray(sharedLineIds) ? sharedLineIds : []) {
        const line = this.db
          .prepare("SELECT id FROM org_shared_lines WHERE org_id = ? AND id = ? AND status = 'active'")
          .get(orgId, String(slineId || '').trim());
        if (line) {
          this.db
            .prepare(
              `INSERT OR IGNORE INTO org_shared_line_members(org_id, shared_line_id, member_id, can_inquire, can_answer, created_at)
               VALUES(?, ?, ?, 1, 1, ?)`,
            )
            .run(orgId, line.id, memberId, ts);
        }
      }
      this._bumpDirectoryVersion(orgId);
      this.audit(orgId, actorMember.id, actorNodeId, 'member.virtual_add', memberId, { member_kind: 'feishu_virtual' });
      return this.getMember(orgId, memberId);
    });
  }

  getDirectory(orgId, { sinceVersion = 0 } = {}) {
    const org = this.getOrg(orgId);
    if (!org) throw new HubError('组织不存在', { status: 404, code: 'ORG_NOT_FOUND' });
    if (sinceVersion > 0 && org.directory_version <= sinceVersion) {
      return {
        org_id: org.id,
        directory_version: org.directory_version,
        unchanged: true,
      };
    }

    const members = this.db
      .prepare(
        `SELECT id, org_id, user_handle, display_name, role, member_kind, availability, external_identity_json, status, joined_at, updated_at
         FROM org_members WHERE org_id = ? AND status = 'active' ORDER BY joined_at ASC`,
      )
      .all(orgId)
      .map((m) => ({
        ...m,
        external_identity: safeJsonParse(m.external_identity_json, {}),
        online: this.isMemberOnline(orgId, m.id),
      }));

    const capabilities = this.db
      .prepare(
        `SELECT id, org_id, slug, title, description, keywords_json, default_sla_sec, allow_l0_auto, status, updated_at
         FROM org_capabilities WHERE org_id = ? AND status = 'active' ORDER BY title ASC`,
      )
      .all(orgId)
      .map((c) => ({
        ...c,
        keywords: safeJsonParse(c.keywords_json, []),
      }));

    const assignments = this.db
      .prepare(
        `SELECT omc.member_id, omc.capability_id, oc.slug AS capability_slug, omc.routing_weight, omc.l0_mode
         FROM org_member_capabilities omc
         JOIN org_capabilities oc ON oc.id = omc.capability_id
         WHERE omc.org_id = ? AND oc.status = 'active'`,
      )
      .all(orgId);

    const sharedLines = this.db
      .prepare(
        `SELECT id, org_id, slug, name, description, visibility, status, created_by, created_at, updated_at
         FROM org_shared_lines WHERE org_id = ? AND status = 'active' ORDER BY created_at ASC`,
      )
      .all(orgId);

    return {
      org_id: org.id,
      slug: org.slug,
      name: org.name,
      policy: org.policy,
      directory_version: org.directory_version,
      unchanged: false,
      members,
      capabilities,
      assignments,
      shared_lines: sharedLines,
    };
  }

  upsertCapabilities(orgId, actorMember, {
    capabilities = [],
    assignments = [],
    availability = null,
    actorNodeId = '',
  } = {}) {
    const ts = nowSec();
    return this.tx(() => {
      if (availability && ['active', 'dnd', 'ooo'].includes(String(availability))) {
        this.db
          .prepare('UPDATE org_members SET availability = ?, updated_at = ? WHERE org_id = ? AND id = ?')
          .run(String(availability), ts, orgId, actorMember.id);
      }

      const hasAdminMutations =
        (Array.isArray(capabilities) && capabilities.length > 0) ||
        (Array.isArray(assignments) && assignments.length > 0);
      if (hasAdminMutations && !['owner', 'admin'].includes(actorMember.role)) {
        throw new HubError('仅组织管理员可维护职能目录与成员职能映射', { status: 403, code: 'FORBIDDEN' });
      }

      for (const cap of Array.isArray(capabilities) ? capabilities : []) {
        const title = String(cap.title || '').trim().slice(0, 64);
        const slug = slugify(cap.slug || title, 'cap');
        if (!title) continue;
        const desc = String(cap.description || '').trim().slice(0, 300);
        const keywords = Array.isArray(cap.keywords)
          ? cap.keywords.map((k) => String(k || '').trim()).filter(Boolean).slice(0, 16)
          : [];
        const sla = Math.max(60, Math.min(86400, Number(cap.default_sla_sec) || 3600));
        const allowL0 = cap.allow_l0_auto ? 1 : 0;
        const existing = this.db
          .prepare('SELECT id FROM org_capabilities WHERE org_id = ? AND slug = ?')
          .get(orgId, slug);
        if (existing) {
          this.db
            .prepare(
              `UPDATE org_capabilities
               SET title = ?, description = ?, keywords_json = ?, default_sla_sec = ?, allow_l0_auto = ?, status = 'active', updated_at = ?
               WHERE id = ?`,
            )
            .run(title, desc, JSON.stringify(keywords), sla, allowL0, ts, existing.id);
        } else {
          this.db
            .prepare(
              `INSERT INTO org_capabilities(id, org_id, slug, title, description, keywords_json, default_sla_sec, allow_l0_auto, status, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)`,
            )
            .run(uid('cap'), orgId, slug, title, desc, JSON.stringify(keywords), sla, allowL0, ts, ts);
        }
      }

      for (const asg of Array.isArray(assignments) ? assignments : []) {
        const memberId = String(asg.member_id || '').trim();
        const capSlug = String(asg.capability_slug || '').trim();
        if (!memberId || !capSlug) continue;
        const cap = this.db
          .prepare("SELECT id FROM org_capabilities WHERE org_id = ? AND slug = ? AND status = 'active'")
          .get(orgId, capSlug);
        const mem = this.db
          .prepare("SELECT id FROM org_members WHERE org_id = ? AND id = ? AND status = 'active'")
          .get(orgId, memberId);
        if (!cap || !mem) continue;
        if (asg.remove) {
          this.db
            .prepare('DELETE FROM org_member_capabilities WHERE org_id = ? AND member_id = ? AND capability_id = ?')
            .run(orgId, memberId, cap.id);
          continue;
        }
        const weight = Math.max(1, Math.min(1000, Number(asg.routing_weight) || 100));
        const l0Mode = ['off', 'draft_only', 'auto_high_conf'].includes(asg.l0_mode) ? asg.l0_mode : 'draft_only';
        this.db
          .prepare(
            `INSERT INTO org_member_capabilities(org_id, member_id, capability_id, routing_weight, l0_mode, created_at)
             VALUES(?, ?, ?, ?, ?, ?)
             ON CONFLICT(org_id, member_id, capability_id) DO UPDATE SET routing_weight = excluded.routing_weight, l0_mode = excluded.l0_mode`,
          )
          .run(orgId, memberId, cap.id, weight, l0Mode, ts);
      }

      this._bumpDirectoryVersion(orgId);
      this.audit(orgId, actorMember.id, actorNodeId, 'capabilities.update', orgId, {
        capabilities_count: Array.isArray(capabilities) ? capabilities.length : 0,
        assignments_count: Array.isArray(assignments) ? assignments.length : 0,
        availability: availability || '',
      });
      return this.getDirectory(orgId);
    });
  }

  createSharedLine(orgId, actorMember, {
    name,
    slug = '',
    description = '',
    visibility = 'org_all',
    memberIds = [],
    actorNodeId = '',
  }) {
    if (!['owner', 'admin'].includes(actorMember.role)) {
      throw new HubError('仅管理员可创建组织共享线', { status: 403, code: 'FORBIDDEN' });
    }
    const cleanName = String(name || '').trim().slice(0, 64);
    if (!cleanName) throw new HubError('共享线名称不能为空', { status: 400, code: 'INVALID_LINE_NAME' });
    const vis = visibility === 'members_only' ? 'members_only' : 'org_all';
    const ts = nowSec();
    const slineId = uid('sline');
    const baseSlug = slugify(slug || cleanName, 'sline');

    return this.tx(() => {
      let finalSlug = baseSlug;
      if (this.db.prepare('SELECT 1 FROM org_shared_lines WHERE org_id = ? AND slug = ?').get(orgId, finalSlug)) {
        finalSlug = `${baseSlug.slice(0, 38)}-${crypto.randomBytes(2).toString('hex')}`;
      }
      this.db
        .prepare(
          `INSERT INTO org_shared_lines(id, org_id, slug, name, description, visibility, status, created_by, created_at, updated_at)
           VALUES(?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)`,
        )
        .run(slineId, orgId, finalSlug, cleanName, String(description || '').slice(0, 240), vis, actorMember.id, ts, ts);

      if (vis === 'members_only') {
        const allIds = new Set([actorMember.id, ...(Array.isArray(memberIds) ? memberIds : [])]);
        for (const mid of allIds) {
          if (this.getMember(orgId, mid)) {
            this.db
              .prepare(
                `INSERT OR IGNORE INTO org_shared_line_members(org_id, shared_line_id, member_id, can_inquire, can_answer, created_at)
                 VALUES(?, ?, ?, 1, 1, ?)`,
              )
              .run(orgId, slineId, mid, ts);
          }
        }
      }
      this._bumpDirectoryVersion(orgId);
      this.audit(orgId, actorMember.id, actorNodeId, 'shared_line.create', slineId, { visibility: vis });
      return this.db.prepare('SELECT * FROM org_shared_lines WHERE id = ?').get(slineId);
    });
  }

  _canAccessSharedLine(orgId, sharedLine, member, action = 'inquire') {
    if (!sharedLine || sharedLine.status !== 'active') return false;
    if (!member || member.status !== 'active') return false;
    if (member.role === 'owner' || member.role === 'admin') return true;
    if (sharedLine.visibility === 'org_all' && member.role !== 'guest') return true;
    const row = this.db
      .prepare('SELECT can_inquire, can_answer FROM org_shared_line_members WHERE shared_line_id = ? AND member_id = ?')
      .get(sharedLine.id, member.id);
    if (!row) return false;
    return action === 'answer' ? Boolean(row.can_answer) : Boolean(row.can_inquire);
  }

  _resolveTargetMember(orgId, sharedLine, fromMemberId, { targetMemberId = '', targetCapabilitySlug = '' }) {
    if (targetMemberId) {
      const m = this.getMember(orgId, targetMemberId);
      if (!m || m.status !== 'active') {
        throw new HubError('目标成员不存在或已停用', { status: 404, code: 'TARGET_MEMBER_NOT_FOUND' });
      }
      if (!this._canAccessSharedLine(orgId, sharedLine, m, 'answer')) {
        throw new HubError('目标成员未授权访问该共享线', { status: 403, code: 'TARGET_LINE_FORBIDDEN' });
      }
      return { target: m, backup: null };
    }

    const capSlug = String(targetCapabilitySlug || '').trim();
    if (!capSlug) {
      throw new HubError('请指定目标职能标签或目标成员', { status: 400, code: 'MISSING_TARGET' });
    }
    const cap = this.db
      .prepare("SELECT * FROM org_capabilities WHERE org_id = ? AND slug = ? AND status = 'active'")
      .get(orgId, capSlug);
    if (!cap) {
      throw new HubError(`组织内未找到职能「${capSlug}」`, { status: 404, code: 'NO_ELIGIBLE_PEER' });
    }

    const candidates = this.db
      .prepare(
        `SELECT m.*, omc.routing_weight, omc.l0_mode
         FROM org_member_capabilities omc
         JOIN org_members m ON m.id = omc.member_id
         WHERE omc.org_id = ? AND omc.capability_id = ? AND m.status = 'active' AND m.id != ?`,
      )
      .all(orgId, cap.id, fromMemberId)
      .map((row) => ({
        ...row,
        external_identity: safeJsonParse(row.external_identity_json, {}),
        online: this.isMemberOnline(orgId, row.id),
      }))
      .filter((m) => m.availability === 'active' && this._canAccessSharedLine(orgId, sharedLine, m, 'answer'));

    if (!candidates.length) {
      throw new HubError(`职能「${cap.title}」当前无可用承接成员`, { status: 404, code: 'NO_ELIGIBLE_PEER' });
    }

    candidates.sort((a, b) => {
      if (a.online !== b.online) return a.online ? -1 : 1;
      const aVeeco = a.member_kind === 'veeco_node' ? 1 : 0;
      const bVeeco = b.member_kind === 'veeco_node' ? 1 : 0;
      if (aVeeco !== bVeeco) return bVeeco - aVeeco;
      if (b.routing_weight !== a.routing_weight) return b.routing_weight - a.routing_weight;
      return (b.updated_at || 0) - (a.updated_at || 0);
    });

    return {
      target: candidates[0],
      backup: candidates[1] || null,
    };
  }

  _enqueueMailbox(orgId, recipientMemberId, inquiryId, eventType, envelope) {
    const ts = nowSec();
    const res = this.db
      .prepare(
        `INSERT INTO a2a_mailbox_events(org_id, recipient_member_id, inquiry_id, event_type, envelope_json, delivered_at, acked_at, acked_node_id, created_at)
         VALUES(?, ?, ?, ?, ?, 0, 0, '', ?)`,
      )
      .run(orgId, recipientMemberId, inquiryId || '', eventType, JSON.stringify(envelope), ts);
    return Number(res.lastInsertRowid);
  }

  createInquiry(orgId, actorMember, actorNodeId, body) {
    const org = this.getOrg(orgId);
    if (!org || org.status !== 'active') throw new HubError('组织不可用', { status: 404, code: 'ORG_NOT_FOUND' });

    const inquiryId = String(body.inquiry_id || '').trim() || uid('inq');
    // Idempotency check
    const existing = this.db
      .prepare('SELECT * FROM a2a_inquiries WHERE id = ? AND org_id = ?')
      .get(inquiryId, orgId);
    if (existing) {
      const target = existing.target_member_id ? this.getMember(orgId, existing.target_member_id) : null;
      return {
        inquiry: this._hydrateInquiry(existing),
        target_member: target,
        mailbox_event: null,
        idempotent: true,
      };
    }

    const sharedLineId = String(body.shared_line_id || '').trim();
    const sharedLine = this.db
      .prepare("SELECT * FROM org_shared_lines WHERE org_id = ? AND id = ? AND status = 'active'")
      .get(orgId, sharedLineId);
    if (!sharedLine) {
      throw new HubError('共享线不存在或已归档', { status: 404, code: 'SHARED_LINE_NOT_FOUND' });
    }
    if (!this._canAccessSharedLine(orgId, sharedLine, actorMember, 'inquire')) {
      throw new HubError('当前成员无权在该共享线发起跨人询问', { status: 403, code: 'SHARED_LINE_FORBIDDEN' });
    }

    const policyMaxHops = Math.max(1, Math.min(2, Number(org.policy.max_hops) || 1));
    const hopCount = Math.max(0, Number(body.hop_count) || 0);
    const maxHops = Math.min(policyMaxHops, Math.max(1, Number(body.max_hops) || policyMaxHops));
    if (hopCount >= maxHops) {
      throw new HubError(`已达到跨人询问跳数上限（max_hops=${maxHops}）`, {
        status: 409,
        code: 'HOP_LIMIT_EXCEEDED',
      });
    }

    const { target, backup } = this._resolveTargetMember(orgId, sharedLine, actorMember.id, {
      targetMemberId: String(body.target_member_id || '').trim(),
      targetCapabilitySlug: String(body.target_capability || body.target_capability_slug || '').trim(),
    });

    if (target.id === actorMember.id) {
      throw new HubError('无需向本人发起跨人询问', { status: 400, code: 'SELF_INQUIRY' });
    }

    const visitedRaw = Array.isArray(body.visited_members) ? body.visited_members.map(String) : [];
    const visitedSet = new Set(visitedRaw);
    visitedSet.add(actorMember.id);
    if (visitedSet.has(target.id)) {
      throw new HubError('检测到跨人询问环路，已阻止循环提问', { status: 409, code: 'CYCLE_DETECTED' });
    }
    const nextVisited = Array.from(visitedSet);

    const rlKey = `${orgId}:${actorMember.id}:${target.id}`;
    if (!this.rateLimiter.allow(rlKey, org.policy.rate_limit_10m || 5)) {
      throw new HubError('向该同事发起询问过于频繁，请稍后再试', { status: 429, code: 'RATE_LIMITED' });
    }

    const question = String(body.question || '').trim().slice(0, 1000);
    if (!question) throw new HubError('询问问题不能为空', { status: 400, code: 'EMPTY_QUESTION' });
    const contextSummary = String(body.context_summary || '').trim().slice(0, 2400);
    const suggestedOptions = Array.isArray(body.suggested_options) ? body.suggested_options.slice(0, 5) : [];
    const urgency = ['blocking', 'normal', 'low'].includes(body.urgency) ? body.urgency : 'blocking';
    const ts = nowSec();
    const defaultTimeout = Number(org.policy.default_timeout_sec) || 3600;
    const deadlineAt = Number(body.deadline_at) > ts ? Number(body.deadline_at) : ts + Math.max(60, Math.min(86400, Number(body.timeout_sec) || defaultTimeout));

    const payloadObj = {
      question,
      context_summary: contextSummary,
      suggested_options: suggestedOptions,
      expected_format: String(body.expected_format || 'single_choice_with_note').slice(0, 48),
      source_task_title: String(body.source_task_title || body.source_task_ref || '').slice(0, 160),
    };

    const rootInquiryId = String(body.root_inquiry_id || '').trim() || inquiryId;
    const parentInquiryId = String(body.parent_inquiry_id || '').trim();
    const capSlug = String(body.target_capability || body.target_capability_slug || '').trim();

    return this.tx(() => {
      this.db
        .prepare(
          `INSERT INTO a2a_inquiries(
            id, org_id, shared_line_id, root_inquiry_id, parent_inquiry_id, hop_count, max_hops, visited_members_json,
            from_member_id, from_node_id, source_task_ref, target_capability_slug, target_member_id, claimed_node_id,
            urgency, cipher_suite, payload_json, answer_json, resolution_mode, status, deadline_at, created_at, updated_at, expires_purge_at
          ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, '', '', 'routed', ?, ?, ?, 0)`,
        )
        .run(
          inquiryId,
          orgId,
          sharedLine.id,
          rootInquiryId,
          parentInquiryId,
          hopCount,
          maxHops,
          JSON.stringify(nextVisited),
          actorMember.id,
          String(actorNodeId || ''),
          payloadObj.source_task_title,
          capSlug,
          target.id,
          urgency,
          String(body.cipher_suite || 'tls-hub-v1').slice(0, 32),
          JSON.stringify(payloadObj),
          deadlineAt,
          ts,
          ts,
        );

      const deliverPayload = {
        inquiry_id: inquiryId,
        org_id: orgId,
        shared_line_id: sharedLine.id,
        shared_line_name: sharedLine.name,
        root_inquiry_id: rootInquiryId,
        parent_inquiry_id: parentInquiryId,
        hop_count: hopCount + 1,
        max_hops: maxHops,
        visited_members: nextVisited,
        from_member_id: actorMember.id,
        from_member_name: actorMember.display_name,
        target_capability_slug: capSlug,
        urgency,
        deadline_at: deadlineAt,
        source_task_title: payloadObj.source_task_title,
        question: payloadObj.question,
        context_summary: payloadObj.context_summary,
        suggested_options: payloadObj.suggested_options,
        expected_format: payloadObj.expected_format,
      };
      const envelope = {
        v: 1,
        type: 'a2a.inquiry.deliver',
        msg_id: uid('msg'),
        ts,
        org_id: orgId,
        payload: deliverPayload,
      };
      const seq = this._enqueueMailbox(orgId, target.id, inquiryId, 'a2a.inquiry.deliver', envelope);
      envelope.payload.cursor = seq;

      this.audit(orgId, actorMember.id, actorNodeId, 'inquiry.create', inquiryId, {
        target_member_id: target.id,
        target_member_kind: target.member_kind,
        target_capability: capSlug,
        urgency,
        hop_count: hopCount,
      });

      return {
        inquiry: this._hydrateInquiry(this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ?').get(inquiryId)),
        target_member: target,
        backup_member: backup,
        peer_online: this.isMemberOnline(orgId, target.id),
        mailbox_event: { seq, recipient_member_id: target.id, event_type: 'a2a.inquiry.deliver', envelope },
        idempotent: false,
      };
    });
  }

  ackInquiry(orgId, actorMember, actorNodeId, inquiryId, { state = 'distilling', cursor = 0 } = {}) {
    const ts = nowSec();
    return this.tx(() => {
      const inq = this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ? AND org_id = ?').get(inquiryId, orgId);
      if (!inq) throw new HubError('询问记录不存在', { status: 404, code: 'INQUIRY_NOT_FOUND' });
      if (inq.target_member_id !== actorMember.id) {
        throw new HubError('仅目标成员可认领该询问', { status: 403, code: 'FORBIDDEN' });
      }
      if (TERMINAL_STATES.has(inq.status)) {
        return { inquiry: this._hydrateInquiry(inq), claimed: false, already_terminal: true };
      }
      // Multi-device exclusive claim check
      if (inq.claimed_node_id && inq.claimed_node_id !== actorNodeId) {
        return { inquiry: this._hydrateInquiry(inq), claimed: false, claimed_by: inq.claimed_node_id };
      }
      const nextStatus = ['delivered_to_peer', 'distilling', 'awaiting_peer_owner'].includes(state)
        ? state
        : 'distilling';
      this.db
        .prepare('UPDATE a2a_inquiries SET claimed_node_id = ?, status = ?, updated_at = ? WHERE id = ?')
        .run(actorNodeId, nextStatus, ts, inquiryId);
      if (cursor > 0) {
        this.db
          .prepare('UPDATE a2a_mailbox_events SET acked_at = ?, acked_node_id = ? WHERE seq = ? AND recipient_member_id = ?')
          .run(ts, actorNodeId, Number(cursor), actorMember.id);
      }
      return {
        inquiry: this._hydrateInquiry(this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ?').get(inquiryId)),
        claimed: true,
      };
    });
  }

  respondInquiry(orgId, actorMember, actorNodeId, inquiryId, body) {
    const ts = nowSec();
    const action = body.action === 'reject' ? 'reject' : 'answer';

    return this.tx(() => {
      const inq = this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ? AND org_id = ?').get(inquiryId, orgId);
      if (!inq) throw new HubError('询问记录不存在', { status: 404, code: 'INQUIRY_NOT_FOUND' });
      if (inq.target_member_id !== actorMember.id) {
        throw new HubError('仅目标成员可回复该询问', { status: 403, code: 'FORBIDDEN' });
      }
      if (TERMINAL_STATES.has(inq.status)) {
        this.audit(orgId, actorMember.id, actorNodeId, 'inquiry.late_answer_ignored', inquiryId, {
          existing_status: inq.status,
          attempted_action: action,
        });
        return {
          inquiry: this._hydrateInquiry(inq),
          mailbox_event: null,
          ignored: true,
        };
      }

      const org = this.getOrg(orgId);
      const purgeAt = ts + (Number(org?.policy?.purge_after_sec) || DEFAULT_POLICY.purge_after_sec);

      if (action === 'reject') {
        const rejectPayload = {
          inquiry_id: inquiryId,
          org_id: orgId,
          reject_code: String(body.reject_code || 'owner_declined').slice(0, 48),
          reason_text: String(body.reason_text || '同事已拒绝或建议转问他人').trim().slice(0, 1000),
          suggested_capability: String(body.suggested_capability || '').trim().slice(0, 64),
          rejected_by_member_id: actorMember.id,
          rejected_by_name: actorMember.display_name,
          rejected_at: ts,
        };
        this.db
          .prepare(
            `UPDATE a2a_inquiries
             SET status = 'rejected', resolution_mode = 'rejected', answer_json = ?, updated_at = ?, expires_purge_at = ?
             WHERE id = ?`,
          )
          .run(JSON.stringify(rejectPayload), ts, purgeAt, inquiryId);

        const envelope = {
          v: 1,
          type: 'a2a.inquiry.reject',
          msg_id: uid('msg'),
          ts,
          org_id: orgId,
          payload: rejectPayload,
        };
        const seq = this._enqueueMailbox(orgId, inq.from_member_id, inquiryId, 'a2a.inquiry.reject', envelope);
        envelope.payload.cursor = seq;

        this.audit(orgId, actorMember.id, actorNodeId, 'inquiry.reject', inquiryId, {
          reject_code: rejectPayload.reject_code,
        });
        return {
          inquiry: this._hydrateInquiry(this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ?').get(inquiryId)),
          mailbox_event: { seq, recipient_member_id: inq.from_member_id, event_type: 'a2a.inquiry.reject', envelope },
          ignored: false,
        };
      }

      const answerText = String(body.answer_text || '').trim().slice(0, 2400);
      if (!answerText) {
        throw new HubError('答复内容不能为空', { status: 400, code: 'EMPTY_ANSWER' });
      }
      const resMode = body.resolution_mode === 'l0_auto' ? 'l0_auto' : 'owner_approved';
      const answerPayload = {
        inquiry_id: inquiryId,
        org_id: orgId,
        answer_id: String(body.answer_id || '').trim() || uid('ans'),
        resolution_mode: resMode,
        selected_option_index:
          body.selected_option_index !== undefined && body.selected_option_index !== null && body.selected_option_index !== ''
            ? Number(body.selected_option_index)
            : null,
        selected_option_label: String(body.selected_option_label || '').trim().slice(0, 140),
        answer_text: answerText,
        rationale_summary: String(body.rationale_summary || '').trim().slice(0, 600),
        evidence_refs: Array.isArray(body.evidence_refs) ? body.evidence_refs.slice(0, 5) : [],
        answered_by_member_id: actorMember.id,
        answered_by_name: actorMember.display_name,
        answered_via: String(body.answered_via || (actorMember.member_kind === 'feishu_virtual' ? 'feishu_card' : 'veeco_node')),
        answered_at: ts,
      };
      this.db
        .prepare(
          `UPDATE a2a_inquiries
           SET status = 'answered', resolution_mode = ?, answer_json = ?, updated_at = ?, expires_purge_at = ?
           WHERE id = ?`,
        )
        .run(resMode, JSON.stringify(answerPayload), ts, purgeAt, inquiryId);

      const envelope = {
        v: 1,
        type: 'a2a.inquiry.answer',
        msg_id: uid('msg'),
        ts,
        org_id: orgId,
        payload: answerPayload,
      };
      const seq = this._enqueueMailbox(orgId, inq.from_member_id, inquiryId, 'a2a.inquiry.answer', envelope);
      envelope.payload.cursor = seq;

      this.audit(orgId, actorMember.id, actorNodeId, 'inquiry.answer', inquiryId, {
        resolution_mode: resMode,
        answered_via: answerPayload.answered_via,
      });
      return {
        inquiry: this._hydrateInquiry(this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ?').get(inquiryId)),
        mailbox_event: { seq, recipient_member_id: inq.from_member_id, event_type: 'a2a.inquiry.answer', envelope },
        ignored: false,
      };
    });
  }

  cancelInquiry(orgId, actorMember, actorNodeId, inquiryId, { reason = 'owner_took_over' } = {}) {
    const ts = nowSec();
    return this.tx(() => {
      const inq = this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ? AND org_id = ?').get(inquiryId, orgId);
      if (!inq) throw new HubError('询问记录不存在', { status: 404, code: 'INQUIRY_NOT_FOUND' });
      if (inq.from_member_id !== actorMember.id && !['owner', 'admin'].includes(actorMember.role)) {
        throw new HubError('无权取消该询问', { status: 403, code: 'FORBIDDEN' });
      }
      if (TERMINAL_STATES.has(inq.status)) {
        return { inquiry: this._hydrateInquiry(inq), mailbox_event: null, already_terminal: true };
      }
      const nextState = reason === 'timeout_local' ? 'expired' : 'canceled';
      this.db
        .prepare('UPDATE a2a_inquiries SET status = ?, resolution_mode = ?, updated_at = ? WHERE id = ?')
        .run(nextState, nextState, ts, inquiryId);
      const envelope = {
        v: 1,
        type: 'a2a.inquiry.cancel',
        msg_id: uid('msg'),
        ts,
        org_id: orgId,
        payload: {
          inquiry_id: inquiryId,
          org_id: orgId,
          reason: String(reason || 'owner_took_over').slice(0, 64),
          canceled_at: ts,
        },
      };
      const seq = this._enqueueMailbox(orgId, inq.target_member_id, inquiryId, 'a2a.inquiry.cancel', envelope);
      envelope.payload.cursor = seq;
      this.audit(orgId, actorMember.id, actorNodeId, 'inquiry.cancel', inquiryId, { reason });
      return {
        inquiry: this._hydrateInquiry(this.db.prepare('SELECT * FROM a2a_inquiries WHERE id = ?').get(inquiryId)),
        mailbox_event: { seq, recipient_member_id: inq.target_member_id, event_type: 'a2a.inquiry.cancel', envelope },
      };
    });
  }

  revokeMember(orgId, actorMember, actorNodeId, targetMemberId) {
    if (!['owner', 'admin'].includes(actorMember.role)) {
      throw new HubError('仅管理员可停用成员', { status: 403, code: 'FORBIDDEN' });
    }
    const target = this.getMember(orgId, targetMemberId);
    if (!target) throw new HubError('成员不存在', { status: 404, code: 'MEMBER_NOT_FOUND' });
    if (target.role === 'owner') {
      throw new HubError('不可停用组织所有者', { status: 403, code: 'CANNOT_REVOKE_OWNER' });
    }
    const ts = nowSec();
    return this.tx(() => {
      const revokedNodeIds = this.db
        .prepare("SELECT node_id FROM org_nodes WHERE org_id = ? AND member_id = ? AND status = 'active'")
        .all(orgId, targetMemberId)
        .map((r) => r.node_id);

      this.db
        .prepare("UPDATE org_members SET status = 'revoked', updated_at = ? WHERE org_id = ? AND id = ?")
        .run(ts, orgId, targetMemberId);
      this.db
        .prepare("UPDATE org_nodes SET status = 'revoked', online = 0 WHERE org_id = ? AND member_id = ?")
        .run(orgId, targetMemberId);

      // Cancel in-flight inquiries assigned to this revoked member & notify senders
      const inflight = this.db
        .prepare(
          `SELECT * FROM a2a_inquiries
           WHERE org_id = ? AND target_member_id = ? AND status NOT IN ('answered','rejected','expired','canceled','failed_fallback')`,
        )
        .all(orgId, targetMemberId);
      const notifyEvents = [];
      for (const inq of inflight) {
        this.db
          .prepare("UPDATE a2a_inquiries SET status = 'canceled', resolution_mode = 'canceled', updated_at = ? WHERE id = ?")
          .run(ts, inq.id);
        const envelope = {
          v: 1,
          type: 'a2a.inquiry.reject',
          msg_id: uid('msg'),
          ts,
          org_id: orgId,
          payload: {
            inquiry_id: inq.id,
            org_id: orgId,
            reject_code: 'peer_revoked',
            reason_text: '目标成员权限已回收，询问已自动取消',
            rejected_at: ts,
          },
        };
        const seq = this._enqueueMailbox(orgId, inq.from_member_id, inq.id, 'a2a.inquiry.reject', envelope);
        envelope.payload.cursor = seq;
        notifyEvents.push({ seq, recipient_member_id: inq.from_member_id, event_type: 'a2a.inquiry.reject', envelope });
      }
      // Cancel in-flight delegations assigned to this revoked member & notify senders
      const inflightDelegs = this.db
        .prepare(
          `SELECT * FROM a2a_delegations
           WHERE org_id = ? AND target_member_id = ? AND status NOT IN ('completed','rejected','canceled')`,
        )
        .all(orgId, targetMemberId);
      for (const del of inflightDelegs) {
        this.db
          .prepare("UPDATE a2a_delegations SET status = 'rejected', reject_reason = '目标成员权限已回收', revision = revision + 1, updated_at = ? WHERE id = ?")
          .run(ts, del.id);
        const dEnv = {
          v: 1,
          type: 'a2a.delegation.status',
          msg_id: uid('msg'),
          ts,
          org_id: orgId,
          payload: {
            delegation_id: del.id,
            org_id: orgId,
            goal_id: del.goal_id,
            goal_node_id: del.goal_node_id,
            status: 'rejected',
            reject_reason: '目标成员权限已回收，委派已自动退回',
            actor_member_id: actorMember.id,
            actor_name: actorMember.display_name,
            updated_at: ts,
          },
        };
        const dSeq = this._enqueueMailbox(orgId, del.from_member_id, del.id, 'a2a.delegation.status', dEnv);
        dEnv.payload.cursor = dSeq;
        notifyEvents.push({ seq: dSeq, recipient_member_id: del.from_member_id, event_type: 'a2a.delegation.status', envelope: dEnv });
      }
      this._bumpDirectoryVersion(orgId);
      this.audit(orgId, actorMember.id, actorNodeId, 'member.revoke', targetMemberId, {
        canceled_inquiries: inflight.length,
        canceled_delegations: inflightDelegs.length,
      });
      return {
        revoked_member_id: targetMemberId,
        revoked_node_ids: revokedNodeIds,
        notify_events: notifyEvents,
      };
    });
  }

  pullMailbox(orgId, memberId, { afterSeq = 0, limit = 100 } = {}) {
    const cap = Math.max(1, Math.min(200, Number(limit) || 100));
    const rows = this.db
      .prepare(
        `SELECT seq, org_id, recipient_member_id, inquiry_id, event_type, envelope_json, created_at
         FROM a2a_mailbox_events
         WHERE org_id = ? AND recipient_member_id = ? AND seq > ?
         ORDER BY seq ASC LIMIT ?`,
      )
      .all(orgId, memberId, Number(afterSeq) || 0, cap);
    const events = rows.map((r) => {
      const env = safeJsonParse(r.envelope_json, {});
      if (env && typeof env === 'object' && env.payload && typeof env.payload === 'object') {
        env.payload.cursor = r.seq;
      }
      return {
        seq: r.seq,
        inquiry_id: r.inquiry_id,
        event_type: r.event_type,
        envelope: env,
        created_at: r.created_at,
      };
    });
    const lastSeq = events.length ? events[events.length - 1].seq : Number(afterSeq) || 0;
    return { events, last_seq: lastSeq };
  }

  ackMailbox(orgId, memberId, nodeId, seq) {
    const ts = nowSec();
    const numSeq = Math.max(0, Number(seq) || 0);
    if (!numSeq) return { acked_seq: 0 };
    this.db
      .prepare(
        `UPDATE a2a_mailbox_events
         SET acked_at = CASE WHEN acked_at = 0 THEN ? ELSE acked_at END,
             acked_node_id = CASE WHEN acked_node_id = '' THEN ? ELSE acked_node_id END
         WHERE org_id = ? AND recipient_member_id = ? AND seq <= ?`,
      )
      .run(ts, nodeId, orgId, memberId, numSeq);
    this.db
      .prepare(
        `UPDATE org_nodes
         SET last_mailbox_cursor = CASE WHEN last_mailbox_cursor < ? THEN ? ELSE last_mailbox_cursor END
         WHERE org_id = ? AND node_id = ?`,
      )
      .run(numSeq, numSeq, orgId, nodeId);
    return { acked_seq: numSeq };
  }

  findMemberByFeishuOpenId(orgId, openId) {
    const clean = String(openId || '').trim();
    if (!clean) return null;
    const rows = this.db
      .prepare("SELECT * FROM org_members WHERE org_id = ? AND status = 'active'")
      .all(orgId);
    for (const r of rows) {
      const ext = safeJsonParse(r.external_identity_json, {});
      if (ext.feishu_open_id === clean) {
        return { ...r, external_identity: ext };
      }
    }
    return null;
  }

  backupSnapshot(destDir = '', { maxKeep = 7 } = {}) {
    if (this.isMemory) {
      throw new HubError('内存库不支持文件热备', { status: 400, code: 'MEMORY_DB' });
    }
    const targetDir = path.resolve(destDir || path.join(this.dataDir, 'backups'));
    fs.mkdirSync(targetDir, { recursive: true, mode: 0o700 });
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    const filename = `org-hub-${stamp}.sqlite3`;
    const destPath = path.join(targetDir, filename);
    const escaped = destPath.replace(/'/g, "''");
    this.db.exec(`VACUUM INTO '${escaped}'`);

    const files = fs
      .readdirSync(targetDir)
      .filter((f) => f.startsWith('org-hub-') && f.endsWith('.sqlite3'))
      .sort();
    while (files.length > Math.max(1, Number(maxKeep) || 7)) {
      const old = files.shift();
      try {
        fs.unlinkSync(path.join(targetDir, old));
      } catch {
        // ignore rotation error
      }
    }
    return { path: destPath, filename, kept: files.length };
  }

  createDelegation(orgId, actorMember, actorNodeId, body) {
    const org = this.getOrg(orgId);
    if (!org || org.status !== 'active') throw new HubError('组织不可用', { status: 404, code: 'ORG_NOT_FOUND' });

    const delegationId = String(body.delegation_id || body.id || '').trim() || uid('dlg');
    const existing = this.db
      .prepare('SELECT * FROM a2a_delegations WHERE id = ? AND org_id = ?')
      .get(delegationId, orgId);
    if (existing) {
      const target = existing.target_member_id ? this.getMember(orgId, existing.target_member_id) : null;
      return {
        delegation: this._hydrateDelegation(existing),
        target_member: target,
        mailbox_event: null,
        idempotent: true,
      };
    }

    const sharedLineId = String(body.shared_line_id || '').trim();
    const sharedLine = this.db
      .prepare("SELECT * FROM org_shared_lines WHERE org_id = ? AND id = ? AND status = 'active'")
      .get(orgId, sharedLineId);
    if (!sharedLine) {
      throw new HubError('共享线不存在或已归档', { status: 404, code: 'SHARED_LINE_NOT_FOUND' });
    }
    if (!this._canAccessSharedLine(orgId, sharedLine, actorMember, 'inquire')) {
      throw new HubError('当前成员无权在该共享线发起跨人委派', { status: 403, code: 'SHARED_LINE_FORBIDDEN' });
    }

    const { target } = this._resolveTargetMember(orgId, sharedLine, actorMember.id, {
      targetMemberId: String(body.target_member_id || '').trim(),
      targetCapabilitySlug: String(body.target_capability || body.target_capability_slug || '').trim(),
    });
    if (target.id === actorMember.id) {
      throw new HubError('无需向本人发起跨人委派', { status: 400, code: 'SELF_DELEGATION' });
    }

    const title = String(body.title || '').trim().slice(0, 160);
    if (!title) throw new HubError('委派任务标题不能为空', { status: 400, code: 'EMPTY_TITLE' });
    const brief = String(body.brief || title).trim().slice(0, 2400);
    const criteria = String(body.criteria || '').trim().slice(0, 800);
    const due = String(body.due || '').trim().slice(0, 32);
    const goalId = String(body.goal_id || '').trim().slice(0, 64);
    const goalNodeId = String(body.goal_node_id || '').trim().slice(0, 64);
    const capSlug = String(body.target_capability || body.target_capability_slug || '').trim().slice(0, 64);
    const ts = nowSec();
    const deadlineAt = Number(body.deadline_at) > ts ? Number(body.deadline_at) : 0;

    return this.tx(() => {
      this.db
        .prepare(
          `INSERT INTO a2a_delegations(
            id, org_id, shared_line_id, goal_id, goal_node_id, from_member_id, from_node_id,
            target_member_id, target_capability_slug, title, brief, criteria, due,
            delivery_summary, reject_reason, status, revision, feishu_message_id, deadline_at, created_at, updated_at
          ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', 'pending_accept', 1, '', ?, ?, ?)`,
        )
        .run(
          delegationId,
          orgId,
          sharedLine.id,
          goalId,
          goalNodeId,
          actorMember.id,
          String(actorNodeId || ''),
          target.id,
          capSlug,
          title,
          brief,
          criteria,
          due,
          deadlineAt,
          ts,
          ts,
        );

      const deliverPayload = {
        delegation_id: delegationId,
        org_id: orgId,
        shared_line_id: sharedLine.id,
        shared_line_name: sharedLine.name,
        goal_id: goalId,
        goal_node_id: goalNodeId,
        from_member_id: actorMember.id,
        from_member_name: actorMember.display_name,
        target_member_id: target.id,
        target_member_name: target.display_name,
        target_capability_slug: capSlug,
        title,
        brief,
        criteria,
        due,
        deadline_at: deadlineAt,
        created_at: ts,
      };
      const envelope = {
        v: 1,
        type: 'a2a.delegation.deliver',
        msg_id: uid('msg'),
        ts,
        org_id: orgId,
        payload: deliverPayload,
      };
      const seq = this._enqueueMailbox(orgId, target.id, delegationId, 'a2a.delegation.deliver', envelope);
      envelope.payload.cursor = seq;

      this.audit(orgId, actorMember.id, actorNodeId, 'delegation.create', delegationId, {
        target_member_id: target.id,
        target_member_kind: target.member_kind,
        goal_id: goalId,
        goal_node_id: goalNodeId,
      });

      return {
        delegation: this._hydrateDelegation(this.db.prepare('SELECT * FROM a2a_delegations WHERE id = ?').get(delegationId)),
        target_member: target,
        peer_online: this.isMemberOnline(orgId, target.id),
        mailbox_event: { seq, recipient_member_id: target.id, event_type: 'a2a.delegation.deliver', envelope },
        idempotent: false,
      };
    });
  }

  setDelegationFeishuMessage(orgId, delegationId, messageId) {
    const clean = String(messageId || '').trim().slice(0, 128);
    if (!clean) return;
    this.db
      .prepare('UPDATE a2a_delegations SET feishu_message_id = ?, updated_at = ? WHERE org_id = ? AND id = ?')
      .run(clean, nowSec(), orgId, delegationId);
  }

  respondDelegation(orgId, actorMember, actorNodeId, delegationId, body) {
    const ts = nowSec();
    const action = String(body.action || '').trim().toLowerCase();
    const validActions = new Set(['accept', 'reject', 'progress', 'deliver', 'complete', 'revision', 'cancel']);
    if (!validActions.has(action)) {
      throw new HubError('不支持的委派操作类型', { status: 400, code: 'INVALID_ACTION' });
    }

    return this.tx(() => {
      const del = this.db
        .prepare('SELECT * FROM a2a_delegations WHERE id = ? AND org_id = ?')
        .get(delegationId, orgId);
      if (!del) throw new HubError('委派记录不存在', { status: 404, code: 'DELEGATION_NOT_FOUND' });

      const isTarget = del.target_member_id === actorMember.id;
      const isSender = del.from_member_id === actorMember.id || ['owner', 'admin'].includes(actorMember.role);

      if (['accept', 'reject', 'progress', 'deliver'].includes(action) && !isTarget) {
        throw new HubError('仅受托成员可执行该操作', { status: 403, code: 'FORBIDDEN' });
      }
      if (['revision', 'cancel'].includes(action) && !isSender) {
        throw new HubError('仅发起方或管理员可执行该操作', { status: 403, code: 'FORBIDDEN' });
      }
      if (action === 'complete' && !isSender && !isTarget) {
        throw new HubError('无权完成该委派', { status: 403, code: 'FORBIDDEN' });
      }

      if (DELEGATION_TERMINAL_STATES.has(del.status)) {
        return { delegation: this._hydrateDelegation(del), mailbox_event: null, ignored: true };
      }

      let nextStatus = del.status;
      let deliverySummary = del.delivery_summary;
      let rejectReason = del.reject_reason;
      let recipientMemberId = isTarget ? del.from_member_id : del.target_member_id;

      if (action === 'accept') {
        nextStatus = 'accepted';
      } else if (action === 'progress') {
        nextStatus = 'running';
      } else if (action === 'deliver') {
        nextStatus = 'waiting_review';
        deliverySummary = String(body.delivery_summary || body.summary || '已完成并提交交付').trim().slice(0, 2000);
      } else if (action === 'complete') {
        nextStatus = 'completed';
        if (body.delivery_summary || body.summary) {
          deliverySummary = String(body.delivery_summary || body.summary).trim().slice(0, 2000);
        } else if (!deliverySummary) {
          deliverySummary = '已确认完成交付';
        }
      } else if (action === 'revision') {
        nextStatus = 'running';
        rejectReason = String(body.note || body.reason || '发起方请求补充修改').trim().slice(0, 800);
      } else if (action === 'reject') {
        nextStatus = 'rejected';
        rejectReason = String(body.reason || body.reject_reason || '受托方暂无法承接').trim().slice(0, 800);
      } else if (action === 'cancel') {
        nextStatus = 'canceled';
        rejectReason = String(body.reason || '发起方已撤回委派').trim().slice(0, 800);
      }

      this.db
        .prepare(
          `UPDATE a2a_delegations
           SET status = ?, delivery_summary = ?, reject_reason = ?, revision = revision + 1, updated_at = ?
           WHERE id = ?`,
        )
        .run(nextStatus, deliverySummary, rejectReason, ts, delegationId);

      const updated = this.db.prepare('SELECT * FROM a2a_delegations WHERE id = ?').get(delegationId);
      const statusPayload = {
        delegation_id: delegationId,
        org_id: orgId,
        shared_line_id: del.shared_line_id,
        goal_id: del.goal_id,
        goal_node_id: del.goal_node_id,
        action,
        status: nextStatus,
        delivery_summary: deliverySummary,
        reject_reason: rejectReason,
        note: String(body.note || '').trim().slice(0, 600),
        progress: body.progress !== undefined && body.progress !== null ? Number(body.progress) : null,
        actor_member_id: actorMember.id,
        actor_name: actorMember.display_name,
        via: String(body.via || 'veeco').slice(0, 32),
        updated_at: ts,
      };
      const envelope = {
        v: 1,
        type: 'a2a.delegation.status',
        msg_id: uid('msg'),
        ts,
        org_id: orgId,
        payload: statusPayload,
      };
      const seq = this._enqueueMailbox(orgId, recipientMemberId, delegationId, 'a2a.delegation.status', envelope);
      envelope.payload.cursor = seq;

      this.audit(orgId, actorMember.id, actorNodeId, `delegation.${action}`, delegationId, {
        next_status: nextStatus,
        via: statusPayload.via,
      });

      return {
        delegation: this._hydrateDelegation(updated),
        mailbox_event: { seq, recipient_member_id: recipientMemberId, event_type: 'a2a.delegation.status', envelope },
        ignored: false,
      };
    });
  }

  nudgeDelegation(orgId, actorMember, actorNodeId, delegationId, body = {}) {
    const ts = nowSec();
    const del = this.db
      .prepare('SELECT * FROM a2a_delegations WHERE id = ? AND org_id = ?')
      .get(delegationId, orgId);
    if (!del) throw new HubError('委派记录不存在', { status: 404, code: 'DELEGATION_NOT_FOUND' });
    if (del.from_member_id !== actorMember.id && !['owner', 'admin'].includes(actorMember.role)) {
      throw new HubError('仅委派发起方或管理员可催办', { status: 403, code: 'FORBIDDEN' });
    }
    const target = this.getMember(orgId, del.target_member_id);
    if (!target || target.status !== 'active') {
      throw new HubError('目标成员不可用', { status: 404, code: 'TARGET_MEMBER_NOT_FOUND' });
    }
    const message = String(body.message || body.preview_text || `辛苦跟进「${del.title}」的最新进展～`).trim().slice(0, 600);
    const envelope = {
      v: 1,
      type: 'a2a.delegation.nudge',
      msg_id: uid('msg'),
      ts,
      org_id: orgId,
      payload: {
        delegation_id: delegationId,
        org_id: orgId,
        goal_id: del.goal_id,
        goal_node_id: del.goal_node_id,
        title: del.title,
        from_member_id: actorMember.id,
        from_member_name: actorMember.display_name,
        message,
        ts,
      },
    };
    const seq = this._enqueueMailbox(orgId, target.id, delegationId, 'a2a.delegation.nudge', envelope);
    envelope.payload.cursor = seq;
    this.audit(orgId, actorMember.id, actorNodeId, 'delegation.nudge', delegationId, { target_member_id: target.id });
    return {
      delegation: this._hydrateDelegation(del),
      target_member: target,
      message,
      mailbox_event: { seq, recipient_member_id: target.id, event_type: 'a2a.delegation.nudge', envelope },
    };
  }

  _hydrateDelegation(row) {
    if (!row) return null;
    return { ...row };
  }

  _hydrateInquiry(row) {
    if (!row) return null;
    return {
      ...row,
      visited_members: safeJsonParse(row.visited_members_json, []),
      payload: safeJsonParse(row.payload_json, {}),
      answer: row.answer_json ? safeJsonParse(row.answer_json, null) : null,
    };
  }
}
