# Veeco Copilot Instructions

Follow [.agents/skills/veeco-dev-skill/SKILL.md](../.agents/skills/veeco-dev-skill/SKILL.md) and [AGENTS.md](../AGENTS.md) for all changes in this repository:

- Run `bash scripts/setup-dev.sh` on fresh clones so `.githooks` enforce master protection, branch naming, hygiene, Conventional Commits, and syntax/test checks automatically.
- Create an isolated persistent `git worktree` + short-lived branch (`make wt-new BRANCH=<type>/<scope>-<slug>`) for every new change, keep PRs focused (`<= 400` effective code lines) with an explicit `L0`–`L3` Risk Tier, and run `bash scripts/verify.sh --ci` before proposing changes.
- Commit with your own real Git `user.name`/`user.email` (never forge another contributor's identity) and write new engineering records as standalone fragments under `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`.
- Enforce strict CSP (no inline `style="..."` or `data:`/`blob:` URLs), zero bare `<select>` (`richPicker` + `#apPopover`), org-line isolation, additive SQLite migrations, and sync static asset whitelists across `workbench/server.py`, `remote_access.py`, and `cf_tunnel.py`.
- Never include `.runtime/`, API keys, tokens, pairing codes, private chat logs, personal filesystem paths, or modifications to `website/assets/`.
