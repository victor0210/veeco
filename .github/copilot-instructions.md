# Veeco Copilot Instructions

Follow [.agents/skills/veeco-dev-skill/SKILL.md](../.agents/skills/veeco-dev-skill/SKILL.md) and [AGENTS.md](../AGENTS.md) for all changes in this repository:

- Run `bash scripts/setup-dev.sh` on fresh clones so `.githooks` enforce hygiene, Conventional Commits, and syntax/test checks automatically.
- Work in feature branches or isolated `git worktree`s (`<type>/<scope>-<slug>`), keep PRs focused, and run `bash scripts/verify.sh --ci` before proposing changes.
- Enforce strict CSP (no inline `style="..."` or `data:`/`blob:` URLs), zero bare `<select>` (`richPicker` + `#apPopover`), org-line isolation, additive SQLite migrations, and sync static asset whitelists across `workbench/server.py`, `remote_access.py`, and `cf_tunnel.py`.
- Never include `.runtime/`, API keys, tokens, pairing codes, private chat logs, personal filesystem paths, or modifications to `website/assets/`.
