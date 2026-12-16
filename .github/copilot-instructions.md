# Veeco Copilot Instructions

Follow [.agents/skills/veeco-dev-skill/SKILL.md](../.agents/skills/veeco-dev-skill/SKILL.md) and [AGENTS.md](../AGENTS.md) for product design, requirements discussions, prototypes, design reviews and repository changes, including design work without code changes.

- Run `bash scripts/setup-dev.sh` on fresh clones so `.githooks` enforce master protection, branch naming, hygiene, Conventional Commits, and syntax/test checks automatically.
- Never develop, commit, or push directly on `master`. Use the branch the user explicitly names. Otherwise run `bash scripts/wt.sh default-base` and target the highest numeric `feat/veeco-vX.Y.Z` per `VEECO-COLLAB-005`. Reuse its worktree for solo work and isolate parallel tasks from that base. Merge only with user authorization. Keep PRs focused (`<= 400` effective code lines) with an explicit `L0`–`L3` Risk Tier, and run `bash scripts/verify.sh --ci` before proposing changes.
- Commit with your own real Git `user.name`/`user.email` (never forge another contributor's identity) and write new engineering records as standalone fragments under `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`.
- Enforce strict CSP (no inline `style="..."` or `data:`/`blob:` URLs), zero bare `<select>` (`richPicker` + `#apPopover`), org-line isolation, additive SQLite migrations, and sync static asset whitelists across `workbench/server.py`, `remote_access.py`, and `cf_tunnel.py`.
- Never include `.runtime/`, API keys, tokens, pairing codes, private chat logs, personal filesystem paths, or modifications to `website/assets/`.
- Auto-restart without asking (`VEECO-OPS-004`): After verification passes, automatically restart any local Veeco service, desktop app (`Veeco.app`), or background component required for the change to take effect and verify health — never pause to ask the user unless explicitly told not to (use a detached delayed restart script when executing inside a Veeco-hosted task).
