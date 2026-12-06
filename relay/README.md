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
