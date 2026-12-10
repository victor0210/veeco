# Veeco Federated Org Hub (`org-hub/`)

Lightweight, zero-dependency Node.js 24+ control plane for **Veeco Team** (Local-First Edge + Federated Org Hub + Feishu-First Bridge).

## Design Principles

- **Control Plane Only**: Hosts org directory, RBAC roles, capability routing tags, shared line metadata, and Store-and-Forward A2A mailbox (`a2a_mailbox_events`). Never stores member source code, private personal lines, browser cookies, or local credentials.
- **SQLite WAL Safe Self-Hosting**: Uses Node 24 built-in `node:sqlite` (`DatabaseSync`) with:
  - Exclusive data-dir lockfile (`.org-hub.lock`) to prevent accidental multi-container/NFS corruption;
  - In-memory online presence map (heartbeats never hammer SQLite);
  - Built-in `VACUUM INTO` hot backup API (`POST /_org/api/v1/orgs/:orgId/backup`).
- **Feishu-First Bridge**: Supports zero-install `feishu_virtual` members via Interactive Card 2.0 delivery and `open_id` + HMAC verified callbacks (`POST /_org/api/v1/orgs/:orgId/feishu/callback`).

## Quick Start

```bash
node org-hub/server.mjs --host 127.0.0.1 --port 8790 --data .runtime/org-hub
```

Optional Feishu Enterprise App environment variables:

```bash
export VEECO_HUB_FEISHU_APP_ID="cli_..."
export VEECO_HUB_FEISHU_APP_SECRET="..."
export VEECO_HUB_FEISHU_VERIFY_TOKEN="..."
export VEECO_HUB_FEISHU_ACTION_SECRET="..."
```

## Run Tests

```bash
node --test org-hub/hub.test.mjs
```
