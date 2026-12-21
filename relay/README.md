# Veeco Multi-Tenant HTTPS Relay (`relay/`)

Zero-dependency Node.js 24+ stateless HTTPS/SSE relay for Veeco desktop terminals and mobile companion apps (iOS / Android).

## How it works

1. Each Veeco desktop backend generates a persistent local `node_id` + `node_secret` in `.runtime/relay-node.json` and opens an outbound WSS tunnel to `wss://<relay-host>/_relay/connect`.
2. Mobile apps talk directly to `https://<relay-host>/t/<node_id>/api/...` (and `/health`).
3. Requests, SSE streams, and large media uploads (up to 128 MB by default — 25 MB images/files, 120 MB videos) stream in 64 KB binary frames over the node's WebSocket with backpressure and minimal memory overhead.
4. Live screen/browser streaming endpoints (`/api/browser/stream/*`, `/api/remote-screen/*`, etc.) and desktop-only endpoints are hard-blocked at both relay and desktop sides.
5. No request/response bodies, cookies, or chat content are logged or stored on disk. Only `node_id -> sha256(node_secret)` ownership hashes are persisted in `data/nodes.json` (`0600`) to prevent node ID hijacking.

## Self-hosting

```bash
RELAY_HOST=127.0.0.1 \
RELAY_PORT=8790 \
RELAY_PUBLIC_ORIGIN=https://m.veeco.dev \
RELAY_MAX_BODY_BYTES=134217728 \
node relay/server.mjs
```

Put Caddy (or Nginx) in front with `flush_interval -1` for SSE streaming:

```caddyfile
m.veeco.dev {
    header X-Robots-Tag "noindex, nofollow"
    reverse_proxy 127.0.0.1:8790 {
        flush_interval -1
        transport http {
            read_timeout 0
            write_timeout 0
        }
    }
}
```

## v2 Live Stage Upgrade Guide (`veeco-test.oneday.xin` / `m.veeco.dev`)

Veeco v0.7.0 introduces authenticated **Live Stage** (`/api/live-stage/*`, supporting full-screen `desktop`, `window`, and `browser` CDP) over the outbound WSS tunnel using droppable binary frame kind `0x03` (`BIN_KIND_LIVE_FRAME`, dropped when per-stream `writableLength > 512 KB` so control/API traffic never stalls).

Legacy `/api/remote-screen/*`, `/api/browser/stream/*`, `/api/internal/*`, `/api/desktop/*`, and `/api/notch/*` remain hard-blocked at the relay layer.

### Required Server Config Upgrades
1. Deploy updated `relay/server.mjs` and `relay/veeco-relay.service` (`MemoryMax=512M`, `CPUQuota=80%`, `RELAY_ALLOW_LIVE_STAGE=1`).
2. Both `RELAY_*` and `VEECO_RELAY_*` environment variables are now supported.
3. Verify health endpoint advertises `"version": 2` and `"live_stage": true`:
   ```bash
   curl -s https://veeco-test.oneday.xin/health
   curl -s https://m.veeco.dev/health
   ```
4. If using **Nginx** instead of Caddy, disable proxy buffering and extend read timeouts for `/t/` streams:
   ```nginx
   location /t/ {
       proxy_pass http://127.0.0.1:8790;
       proxy_http_version 1.1;
       proxy_set_header Host $host;
       proxy_set_header X-Real-IP $remote_addr;
       proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
       proxy_buffering off;
       proxy_request_buffering off;
       proxy_read_timeout 3600s;
       proxy_send_timeout 3600s;
   }
   ```
   On Caddy, keep `flush_interval -1` and `read_timeout 0` / `write_timeout 0` (already shown above).
5. To disable Live Stage on a specific relay node without rolling back, set `RELAY_ALLOW_LIVE_STAGE=0` and restart `veeco-relay.service`.
