/**
 * Zero-dependency RFC 6455 WebSocket server for Node.js 24+.
 *
 * Designed for Veeco Relay:
 * - Supports text (0x1), binary (0x2), continuation (0x0), close (0x8), ping (0x9), pong (0xA)
 * - Clean backpressure via socket.write() + 'drain'
 * - Strict frame size caps to prevent memory amplification
 */

import crypto from 'node:crypto';
import { EventEmitter } from 'node:events';

const WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11';

export const OP_CONT = 0x0;
export const OP_TEXT = 0x1;
export const OP_BIN = 0x2;
export const OP_CLOSE = 0x8;
export const OP_PING = 0x9;
export const OP_PONG = 0xA;

export function encodeFrame(opcode, payload, fin = true) {
  const body = Buffer.isBuffer(payload) ? payload : Buffer.from(payload || '');
  const len = body.length;
  let headerLen = 2;
  if (len >= 126 && len < 65536) headerLen = 4;
  else if (len >= 65536) headerLen = 10;

  const out = Buffer.allocUnsafe(headerLen + len);
  out[0] = (fin ? 0x80 : 0x00) | (opcode & 0x0f);
  if (len < 126) {
    out[1] = len;
  } else if (len < 65536) {
    out[1] = 126;
    out.writeUInt16BE(len, 2);
  } else {
    out[1] = 127;
    out.writeBigUInt64BE(BigInt(len), 2);
  }
  if (len > 0) body.copy(out, headerLen);
  return out;
}

export class WebSocketConnection extends EventEmitter {
  constructor(socket, { maxMessageBytes = 4 * 1024 * 1024 } = {}) {
    super();
    this.socket = socket;
    this.maxMessageBytes = maxMessageBytes;
    this.closed = false;
    this.lastActivityAt = Date.now();
    this._chunks = [];
    this._bufferedLen = 0;
    this._fragOpcode = null;
    this._fragChunks = [];
    this._fragLen = 0;

    socket.setNoDelay(true);
    socket.on('data', (chunk) => this._onData(chunk));
    socket.on('drain', () => this.emit('drain'));
    socket.on('error', (err) => {
      if (!this.closed) this.emit('error', err);
      this._finishClose(1006, 'socket error');
    });
    socket.on('close', () => {
      this._finishClose(1006, 'socket closed');
    });
    socket.on('end', () => {
      this._finishClose(1000, 'socket end');
    });
  }

  get writableLength() {
    return this.socket.writableLength || 0;
  }

  sendText(str) {
    if (this.closed || this.socket.destroyed) return false;
    const frame = encodeFrame(OP_TEXT, Buffer.from(str, 'utf8'));
    return this.socket.write(frame);
  }

  sendBinary(buf) {
    if (this.closed || this.socket.destroyed) return false;
    const frame = encodeFrame(OP_BIN, buf);
    return this.socket.write(frame);
  }

  ping(payload = Buffer.alloc(0)) {
    if (this.closed || this.socket.destroyed) return false;
    const frame = encodeFrame(OP_PING, payload);
    return this.socket.write(frame);
  }

  pong(payload = Buffer.alloc(0)) {
    if (this.closed || this.socket.destroyed) return false;
    const frame = encodeFrame(OP_PONG, payload);
    return this.socket.write(frame);
  }

  close(code = 1000, reason = '') {
    if (this.closed) return;
    try {
      const rBuf = Buffer.from(String(reason || '').slice(0, 120), 'utf8');
      const body = Buffer.allocUnsafe(2 + rBuf.length);
      body.writeUInt16BE(code, 0);
      rBuf.copy(body, 2);
      if (!this.socket.destroyed) {
        this.socket.end(encodeFrame(OP_CLOSE, body));
      }
    } catch {
      // ignore write-after-end
    }
    this._finishClose(code, reason);
  }

  terminate() {
    if (!this.socket.destroyed) {
      try {
        this.socket.destroy();
      } catch {
        // ignore
      }
    }
    this._finishClose(1006, 'terminated');
  }

  _finishClose(code, reason) {
    if (this.closed) return;
    this.closed = true;
    this._chunks = [];
    this._bufferedLen = 0;
    this._fragChunks = [];
    this._fragLen = 0;
    this.emit('close', code, reason);
  }

  _onData(chunk) {
    if (this.closed || !chunk.length) return;
    this.lastActivityAt = Date.now();
    this._chunks.push(chunk);
    this._bufferedLen += chunk.length;
    this._parseFrames();
  }

  _readBuffer() {
    if (this._chunks.length === 1) return this._chunks[0];
    const merged = Buffer.concat(this._chunks, this._bufferedLen);
    this._chunks = [merged];
    return merged;
  }

  _consume(n) {
    if (n <= 0) return;
    const buf = this._readBuffer();
    if (n >= buf.length) {
      this._chunks = [];
      this._bufferedLen = 0;
    } else {
      const rest = buf.subarray(n);
      this._chunks = [rest];
      this._bufferedLen = rest.length;
    }
  }

  _parseFrames() {
    while (!this.closed && this._bufferedLen >= 2) {
      const buf = this._readBuffer();
      const b0 = buf[0];
      const b1 = buf[1];
      const fin = (b0 & 0x80) !== 0;
      const rsv = b0 & 0x70;
      const opcode = b0 & 0x0f;
      const masked = (b1 & 0x80) !== 0;
      let payloadLen = b1 & 0x7f;
      let offset = 2;

      if (rsv !== 0) {
        this.close(1002, 'unsupported rsv bits');
        return;
      }
      // RFC 6455: client-to-server frames MUST be masked
      if (!masked) {
        this.close(1002, 'unmasked client frame');
        return;
      }

      if (payloadLen === 126) {
        if (this._bufferedLen < 4) return;
        payloadLen = buf.readUInt16BE(2);
        offset = 4;
      } else if (payloadLen === 127) {
        if (this._bufferedLen < 10) return;
        const bigLen = buf.readBigUInt64BE(2);
        if (bigLen > BigInt(this.maxMessageBytes)) {
          this.close(1009, 'frame too large');
          return;
        }
        payloadLen = Number(bigLen);
        offset = 10;
      }

      if (payloadLen > this.maxMessageBytes) {
        this.close(1009, 'frame too large');
        return;
      }

      const maskLen = 4;
      const totalLen = offset + maskLen + payloadLen;
      if (this._bufferedLen < totalLen) return;

      const maskKey = buf.subarray(offset, offset + 4);
      const maskedPayload = buf.subarray(offset + 4, totalLen);
      const payload = Buffer.allocUnsafe(payloadLen);
      const mask32 = maskKey.readUInt32LE(0);
      let i = 0;
      const limit32 = payloadLen & ~3;
      for (; i < limit32; i += 4) {
        payload.writeUInt32LE((maskedPayload.readUInt32LE(i) ^ mask32) >>> 0, i);
      }
      for (; i < payloadLen; i++) {
        payload[i] = maskedPayload[i] ^ maskKey[i & 3];
      }
      this._consume(totalLen);

      // Control frames (0x8..0xF) must not be fragmented and <= 125 bytes
      if (opcode >= 0x8) {
        if (!fin || payloadLen > 125) {
          this.close(1002, 'invalid control frame');
          return;
        }
        if (opcode === OP_CLOSE) {
          let code = 1000;
          let reason = '';
          if (payload.length >= 2) {
            code = payload.readUInt16BE(0);
            reason = payload.subarray(2).toString('utf8');
          }
          this.close(code, reason);
          return;
        }
        if (opcode === OP_PING) {
          this.pong(payload);
          this.emit('ping', payload);
          continue;
        }
        if (opcode === OP_PONG) {
          this.emit('pong', payload);
          continue;
        }
        this.close(1002, 'unknown control opcode');
        return;
      }

      if (opcode === OP_CONT) {
        if (this._fragOpcode === null) {
          this.close(1002, 'unexpected continuation');
          return;
        }
        this._fragLen += payload.length;
        if (this._fragLen > this.maxMessageBytes) {
          this.close(1009, 'message too large');
          return;
        }
        this._fragChunks.push(payload);
        if (fin) {
          const full = Buffer.concat(this._fragChunks, this._fragLen);
          const op = this._fragOpcode;
          this._fragOpcode = null;
          this._fragChunks = [];
          this._fragLen = 0;
          this._emitMessage(op, full);
        }
        continue;
      }

      if (opcode !== OP_TEXT && opcode !== OP_BIN) {
        this.close(1002, 'unsupported opcode');
        return;
      }
      if (this._fragOpcode !== null) {
        this.close(1002, 'nested fragmented message');
        return;
      }
      if (!fin) {
        this._fragOpcode = opcode;
        this._fragChunks = [payload];
        this._fragLen = payload.length;
      } else {
        this._emitMessage(opcode, payload);
      }
    }
  }

  _emitMessage(opcode, payload) {
    if (opcode === OP_TEXT) {
      this.emit('text', payload.toString('utf8'));
    } else if (opcode === OP_BIN) {
      this.emit('binary', payload);
    }
  }
}

export function acceptWebSocketUpgrade(req, socket, head, options = {}) {
  const upgrade = String(req.headers.upgrade || '').toLowerCase();
  const key = String(req.headers['sec-websocket-key'] || '').trim();
  const version = String(req.headers['sec-websocket-version'] || '').trim();
  if (upgrade !== 'websocket' || !key || version !== '13') {
    socket.write('HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n');
    socket.destroy();
    return null;
  }

  const accept = crypto
    .createHash('sha1')
    .update(key + WS_GUID)
    .digest('base64');

  socket.write(
    'HTTP/1.1 101 Switching Protocols\r\n' +
      'Upgrade: websocket\r\n' +
      'Connection: Upgrade\r\n' +
      `Sec-WebSocket-Accept: ${accept}\r\n` +
      '\r\n'
  );

  const ws = new WebSocketConnection(socket, options);
  if (head && head.length > 0) {
    ws._onData(head);
  }
  return ws;
}
