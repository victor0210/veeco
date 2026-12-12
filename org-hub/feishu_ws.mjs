/**
 * Zero-dependency Feishu Open Platform Long Connection (WebSocket + PBBP2 Protobuf) client.
 *
 * Allows a Feishu Enterprise Self-Built App (`appId` + `appSecret`) to receive real-time
 * Interactive Card 2.0 callbacks (`card.action.trigger`) and subscribed events directly over
 * an outbound persistent WebSocket connection — zero public domain, zero Cloudflare Tunnel,
 * zero Webhook URL setup required.
 *
 * Uses Node.js 24 built-in `WebSocket` and `fetch`.
 */

import { Buffer } from 'node:buffer';

const WIRE_VARINT = 0;
const WIRE_LEN = 2;

export const FRAME_METHOD_CONTROL = 0;
export const FRAME_METHOD_DATA = 1;

// ── Minimal PBBP2 Protobuf Encoder / Decoder ─────────────────────────────────

function _encodeVarint(val) {
  let n = BigInt(val ?? 0);
  if (n < 0n) {
    // 64-bit two's complement for signed int32/int64
    n = BigInt.asUintN(64, n);
  }
  const bytes = [];
  do {
    let b = Number(n & 0x7fn);
    n >>= 7n;
    if (n > 0n) b |= 0x80;
    bytes.push(b);
  } while (n > 0n);
  return Buffer.from(bytes);
}

function _decodeVarint(buf, offset) {
  let result = 0n;
  let shift = 0n;
  let pos = offset;
  while (pos < buf.length) {
    const b = buf[pos++];
    result |= BigInt(b & 0x7f) << shift;
    if ((b & 0x80) === 0) {
      return { value: result, offset: pos };
    }
    shift += 7n;
    if (shift > 70n) throw new Error('Malformed protobuf varint');
  }
  throw new Error('Unexpected EOF reading protobuf varint');
}

function _encodeTag(fieldNum, wireType) {
  return _encodeVarint((fieldNum << 3) | wireType);
}

function _encodeBytesField(fieldNum, data) {
  const b = Buffer.isBuffer(data) ? data : Buffer.from(String(data ?? ''), 'utf8');
  return Buffer.concat([_encodeTag(fieldNum, WIRE_LEN), _encodeVarint(b.length), b]);
}

function _encodeHeader(header) {
  const parts = [];
  if (header?.key) parts.push(_encodeBytesField(1, String(header.key)));
  if (header?.value !== undefined && header?.value !== null && String(header.value) !== '') {
    parts.push(_encodeBytesField(2, String(header.value)));
  }
  return Buffer.concat(parts);
}

function _decodeHeader(buf) {
  let key = '';
  let value = '';
  let offset = 0;
  while (offset < buf.length) {
    const tagRes = _decodeVarint(buf, offset);
    offset = tagRes.offset;
    const fieldNum = Number(tagRes.value >> 3n);
    const wireType = Number(tagRes.value & 7n);
    if (wireType === WIRE_LEN) {
      const lenRes = _decodeVarint(buf, offset);
      offset = lenRes.offset;
      const end = offset + Number(lenRes.value);
      const slice = buf.subarray(offset, end);
      offset = end;
      if (fieldNum === 1) key = slice.toString('utf8');
      else if (fieldNum === 2) value = slice.toString('utf8');
    } else if (wireType === WIRE_VARINT) {
      offset = _decodeVarint(buf, offset).offset;
    } else {
      break;
    }
  }
  return { key, value };
}

export function encodePbbp2Frame(frame) {
  const parts = [];
  if (frame.SeqID !== undefined && frame.SeqID !== null && BigInt(frame.SeqID) !== 0n) {
    parts.push(_encodeTag(1, WIRE_VARINT), _encodeVarint(frame.SeqID));
  }
  if (frame.LogID !== undefined && frame.LogID !== null && BigInt(frame.LogID) !== 0n) {
    parts.push(_encodeTag(2, WIRE_VARINT), _encodeVarint(frame.LogID));
  }
  if (frame.service !== undefined && frame.service !== null && Number(frame.service) !== 0) {
    parts.push(_encodeTag(3, WIRE_VARINT), _encodeVarint(Number(frame.service)));
  }
  if (frame.method !== undefined && frame.method !== null && Number(frame.method) !== 0) {
    parts.push(_encodeTag(4, WIRE_VARINT), _encodeVarint(Number(frame.method)));
  }
  for (const h of frame.headers || []) {
    const hb = _encodeHeader(h);
    parts.push(_encodeTag(5, WIRE_LEN), _encodeVarint(hb.length), hb);
  }
  if (frame.payloadEncoding) {
    parts.push(_encodeBytesField(6, frame.payloadEncoding));
  }
  if (frame.payloadType) {
    parts.push(_encodeBytesField(7, frame.payloadType));
  }
  if (frame.payload && frame.payload.length > 0) {
    parts.push(_encodeBytesField(8, frame.payload));
  }
  if (frame.LogIDNew) {
    parts.push(_encodeBytesField(9, frame.LogIDNew));
  }
  return Buffer.concat(parts);
}

export function decodePbbp2Frame(raw) {
  const buf = Buffer.isBuffer(raw) ? raw : Buffer.from(raw);
  const frame = {
    SeqID: 0n,
    LogID: 0n,
    service: 0,
    method: 0,
    headers: [],
    payloadEncoding: '',
    payloadType: '',
    payload: Buffer.alloc(0),
    LogIDNew: '',
  };
  let offset = 0;
  while (offset < buf.length) {
    const tagRes = _decodeVarint(buf, offset);
    offset = tagRes.offset;
    const fieldNum = Number(tagRes.value >> 3n);
    const wireType = Number(tagRes.value & 7n);
    if (wireType === WIRE_VARINT) {
      const valRes = _decodeVarint(buf, offset);
      offset = valRes.offset;
      if (fieldNum === 1) frame.SeqID = valRes.value;
      else if (fieldNum === 2) frame.LogID = valRes.value;
      else if (fieldNum === 3) frame.service = Number(BigInt.asIntN(32, valRes.value));
      else if (fieldNum === 4) frame.method = Number(BigInt.asIntN(32, valRes.value));
    } else if (wireType === WIRE_LEN) {
      const lenRes = _decodeVarint(buf, offset);
      offset = lenRes.offset;
      const end = offset + Number(lenRes.value);
      const slice = buf.subarray(offset, end);
      offset = end;
      if (fieldNum === 5) frame.headers.push(_decodeHeader(slice));
      else if (fieldNum === 6) frame.payloadEncoding = slice.toString('utf8');
      else if (fieldNum === 7) frame.payloadType = slice.toString('utf8');
      else if (fieldNum === 8) frame.payload = Buffer.from(slice);
      else if (fieldNum === 9) frame.LogIDNew = slice.toString('utf8');
    } else if (wireType === 5) {
      offset += 4;
    } else if (wireType === 1) {
      offset += 8;
    } else {
      break;
    }
  }
  return frame;
}

function _headersToMap(headers) {
  const map = {};
  for (const h of headers || []) {
    if (h?.key) map[String(h.key)] = String(h.value ?? '');
  }
  return map;
}

// ── Feishu Long Connection WebSocket Client ──────────────────────────────────

export class FeishuLongConnClient {
  constructor({
    appId = '',
    appSecret = '',
    domain = 'https://open.feishu.cn',
    onData = null,
    fetchImpl = null,
    wsFactory = null,
    logger = null,
  } = {}) {
    this.appId = String(appId || '').trim();
    this.appSecret = String(appSecret || '').trim();
    this.domain = String(domain || 'https://open.feishu.cn').replace(/\/+$/, '');
    this.onData = typeof onData === 'function' ? onData : async () => ({ code: 200 });
    this.fetchImpl = typeof fetchImpl === 'function' ? fetchImpl : globalThis.fetch;
    this.wsFactory = typeof wsFactory === 'function' ? wsFactory : (url) => new globalThis.WebSocket(url);
    this.logger = typeof logger === 'function' ? logger : () => {};

    this._stopped = true;
    this._ws = null;
    this._pingTimer = null;
    this._reconnectTimer = null;
    this._serviceId = 0;
    this._pingIntervalMs = 120_000;
    this._reconnectAttempts = 0;
    this._chunks = new Map();

    this.state = {
      enabled: Boolean(this.appId && this.appSecret),
      connected: false,
      status: 'idle',
      last_error: '',
      last_event_at: 0,
    };
  }

  getStatus() {
    return { ...this.state };
  }

  start() {
    if (!this.appId || !this.appSecret) {
      this.state = { enabled: false, connected: false, status: 'disabled', last_error: '', last_event_at: 0 };
      return;
    }
    if (!this._stopped) return;
    this._stopped = false;
    this.state.enabled = true;
    this._connect().catch((err) => {
      this._scheduleReconnect(String(err?.message || err));
    });
  }

  stop() {
    this._stopped = true;
    if (this._pingTimer) {
      clearInterval(this._pingTimer);
      this._pingTimer = null;
    }
    if (this._reconnectTimer) {
      clearTimeout(this._reconnectTimer);
      this._reconnectTimer = null;
    }
    if (this._ws) {
      try {
        this._ws.close();
      } catch {
        // ignore
      }
      this._ws = null;
    }
    this.state.connected = false;
    this.state.status = 'stopped';
  }

  async _fetchEndpoint() {
    const resp = await this.fetchImpl(`${this.domain}/callback/ws/endpoint`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json; charset=utf-8',
        locale: 'zh',
      },
      body: JSON.stringify({ AppID: this.appId, AppSecret: this.appSecret }),
    });
    const data = await resp.json();
    if (!resp.ok || data.code !== 0 || !data.data?.URL) {
      throw new Error(data.msg || `Feishu ws endpoint error (code=${data.code}, http=${resp.status})`);
    }
    const wsUrl = String(data.data.URL);
    const parsedUrl = new URL(wsUrl);
    const serviceId = Number(parsedUrl.searchParams.get('service_id') || 0) || 0;
    const cfg = data.data.ClientConfig || {};
    const pingSec = Math.max(15, Math.min(300, Number(cfg.PingInterval) || 120));
    return { wsUrl, serviceId, pingIntervalMs: pingSec * 1000 };
  }

  async _connect() {
    if (this._stopped) return;
    this.state.status = 'connecting';
    const { wsUrl, serviceId, pingIntervalMs } = await this._fetchEndpoint();
    if (this._stopped) return;
    this._serviceId = serviceId;
    this._pingIntervalMs = pingIntervalMs;

    const ws = this.wsFactory(wsUrl);
    if ('binaryType' in ws) ws.binaryType = 'arraybuffer';
    this._ws = ws;

    const onOpen = () => {
      if (this._stopped || this._ws !== ws) return;
      this._reconnectAttempts = 0;
      this.state.connected = true;
      this.state.status = 'connected';
      this.state.last_error = '';
      this._startPingLoop();
      this.logger('[feishu-ws] connected');
    };

    const onMessage = async (event) => {
      if (this._stopped) return;
      try {
        const raw = event?.data !== undefined ? event.data : event;
        let buf;
        if (Buffer.isBuffer(raw)) buf = raw;
        else if (raw instanceof ArrayBuffer) buf = Buffer.from(raw);
        else if (ArrayBuffer.isView(raw)) buf = Buffer.from(raw.buffer, raw.byteOffset, raw.byteLength);
        else if (raw && typeof raw.arrayBuffer === 'function') buf = Buffer.from(await raw.arrayBuffer());
        else return;
        await this._handleBinaryFrame(buf);
      } catch (err) {
        this.state.last_error = String(err?.message || err).slice(0, 200);
      }
    };

    const onClose = () => {
      if (this._ws === ws) this._ws = null;
      this.state.connected = false;
      if (this._pingTimer) {
        clearInterval(this._pingTimer);
        this._pingTimer = null;
      }
      if (!this._stopped) {
        this._scheduleReconnect('connection closed');
      }
    };

    const onError = (err) => {
      this.state.last_error = String(err?.message || err?.error?.message || 'ws error').slice(0, 200);
    };

    if (typeof ws.addEventListener === 'function') {
      ws.addEventListener('open', onOpen);
      ws.addEventListener('message', onMessage);
      ws.addEventListener('close', onClose);
      ws.addEventListener('error', onError);
    } else if (typeof ws.on === 'function') {
      ws.on('open', onOpen);
      ws.on('message', onMessage);
      ws.on('close', onClose);
      ws.on('error', onError);
    }
  }

  _startPingLoop() {
    if (this._pingTimer) clearInterval(this._pingTimer);
    this._pingTimer = setInterval(() => {
      this.sendPing();
    }, this._pingIntervalMs);
    this._pingTimer.unref?.();
  }

  sendPing() {
    if (!this._ws || !this.state.connected) return false;
    try {
      const pingBuf = encodePbbp2Frame({
        SeqID: 0n,
        LogID: 0n,
        service: this._serviceId,
        method: FRAME_METHOD_CONTROL,
        headers: [{ key: 'type', value: 'ping' }],
      });
      this._ws.send(pingBuf);
      return true;
    } catch {
      return false;
    }
  }

  _scheduleReconnect(reason) {
    if (this._stopped) return;
    this.state.connected = false;
    this.state.status = 'reconnecting';
    this.state.last_error = String(reason || '').slice(0, 200);
    this._reconnectAttempts += 1;
    const delayMs = Math.min(60_000, 2000 * Math.pow(2, Math.min(this._reconnectAttempts - 1, 5)));
    if (this._reconnectTimer) clearTimeout(this._reconnectTimer);
    this._reconnectTimer = setTimeout(() => {
      this._reconnectTimer = null;
      this._connect().catch((err) => this._scheduleReconnect(String(err?.message || err)));
    }, delayMs);
    this._reconnectTimer.unref?.();
  }

  _combineChunks(msgId, sum, seq, payloadBuf) {
    if (!msgId || sum <= 1) return payloadBuf;
    let entry = this._chunks.get(msgId);
    if (!entry) {
      entry = { sum, parts: new Array(sum).fill(null), received: 0, ts: Date.now() };
      this._chunks.set(msgId, entry);
    }
    if (seq >= 0 && seq < sum && !entry.parts[seq]) {
      entry.parts[seq] = payloadBuf;
      entry.received += 1;
    }
    // Prune stale incomplete chunks > 30s
    if (this._chunks.size > 64) {
      const cutoff = Date.now() - 30_000;
      for (const [k, v] of this._chunks) {
        if (v.ts < cutoff) this._chunks.delete(k);
      }
    }
    if (entry.received < sum) return null;
    this._chunks.delete(msgId);
    return Buffer.concat(entry.parts);
  }

  async _handleBinaryFrame(buf) {
    const frame = decodePbbp2Frame(buf);
    const hmap = _headersToMap(frame.headers);

    if (frame.method === FRAME_METHOD_CONTROL) {
      if (hmap.type === 'pong' && frame.payload.length) {
        try {
          const cfg = JSON.parse(frame.payload.toString('utf8'));
          const nextPingSec = Number(cfg?.PingInterval || 0);
          if (nextPingSec >= 15 && nextPingSec <= 300 && nextPingSec * 1000 !== this._pingIntervalMs) {
            this._pingIntervalMs = nextPingSec * 1000;
            this._startPingLoop();
          }
        } catch {
          // ignore pong cfg parse error
        }
      }
      return;
    }

    if (frame.method !== FRAME_METHOD_DATA) return;
    const sum = Number(hmap.sum || 1) || 1;
    const seq = Number(hmap.seq || 0) || 0;
    const msgId = String(hmap.message_id || '');
    const fullPayload = this._combineChunks(msgId, sum, seq, frame.payload);
    if (!fullPayload) return;

    const startMs = Date.now();
    let parsedJson = null;
    try {
      parsedJson = JSON.parse(fullPayload.toString('utf8'));
    } catch {
      parsedJson = null;
    }

    let ackObj = { code: 200 };
    if (parsedJson && typeof parsedJson === 'object') {
      this.state.last_event_at = Math.floor(Date.now() / 1000);
      try {
        const res = await this.onData({
          type: String(hmap.type || 'event'),
          headers: hmap,
          body: parsedJson,
        });
        if (res && typeof res === 'object') {
          const code = Number(res.code || 200);
          if (res.data !== undefined) {
            const rawData = typeof res.data === 'string' ? res.data : JSON.stringify(res.data);
            ackObj = { code, data: Buffer.from(rawData, 'utf8').toString('base64') };
          } else {
            ackObj = { code };
          }
        }
      } catch (err) {
        this.state.last_error = String(err?.message || err).slice(0, 200);
        ackObj = { code: 500 };
      }
    }

    const elapsed = String(Math.max(0, Date.now() - startMs));
    const respHeaders = [...(frame.headers || []), { key: 'biz_rt', value: elapsed }];
    const ackBuf = encodePbbp2Frame({
      SeqID: frame.SeqID,
      LogID: frame.LogID,
      service: frame.service,
      method: FRAME_METHOD_DATA,
      headers: respHeaders,
      payloadEncoding: frame.payloadEncoding,
      payloadType: frame.payloadType,
      payload: Buffer.from(JSON.stringify(ackObj), 'utf8'),
      LogIDNew: frame.LogIDNew,
    });
    if (this._ws && this.state.connected) {
      try {
        this._ws.send(ackBuf);
      } catch {
        // ignore send race on disconnect
      }
    }
  }
}
