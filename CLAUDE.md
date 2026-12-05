# CLAUDE.md — Veeco Contributor & Agent Guide

Before reading or editing any code in this repository, **load and follow [.agents/skills/veeco-dev-skill/SKILL.md](.agents/skills/veeco-dev-skill/SKILL.md)** and [AGENTS.md](AGENTS.md).

## Mandatory First-Run & Workflow

1. **Activate repo hooks (once per clone/worktree)**:
   ```bash
   bash scripts/setup-dev.sh
   ```
2. **Isolate parallel work**: Check `git status -s` first. Never edit on a dirty `master` shared with another developer/agent; create a dedicated branch or `git worktree`.
3. **Follow Veeco invariants**:
   - Manual button confirmation & revision idempotency for new tasks.
   - Org-line isolation & no secrets / `.runtime/` / personal `/Users/<name>/` paths in code, tests, or docs.
   - Zero bare `<select>` (`richPicker` + `#apPopover`), strict CSP (zero inline `style="..."` or `data:`/`blob:` URLs), light/dark/`390x844` visual verification.
   - Additive-only SQLite migrations; keep `workbench/server.py`, `remote_access.py`, and `cf_tunnel.py` static whitelists in sync; never touch `website/assets/`.
4. **Verify before commit / PR**:
   ```bash
   bash scripts/verify.sh --ci
   ```
5. **Commit format**: Conventional Commits (`feat|fix|ui|perf|refactor|test|docs|chore|ci|release(<scope>): <summary>`).
