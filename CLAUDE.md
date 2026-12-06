# CLAUDE.md — Veeco Contributor & Agent Guide

Before reading or editing any code in this repository, **load and follow [.agents/skills/veeco-dev-skill/SKILL.md](.agents/skills/veeco-dev-skill/SKILL.md)** and [AGENTS.md](AGENTS.md).

## Mandatory First-Run & Workflow

1. **Activate repo hooks (once per clone/worktree)**:
   ```bash
   bash scripts/setup-dev.sh
   ```
2. **Default isolated `git worktree` per new change**: Never edit or commit directly on `master` (blocked by `.githooks/pre-commit` & `pre-push`). For every new feature, fix, UI tweak, or refactor, create a persistent sibling worktree & short-lived branch via:
   ```bash
   make wt-new BRANCH=<type>/<scope>-<slug>
   # Creates ../veeco-worktrees/<type>-<scope>-<slug> with isolated port, data dir & CDP offset
   ```
   Clean up merged worktrees with `make wt-clean` (preview) / `make wt-clean APPLY=1`.
3. **Follow Veeco invariants**:
   - Manual button confirmation & revision idempotency for new tasks.
   - Org-line isolation & no secrets / `.runtime/` / personal `/Users/<name>/` paths in code, tests, or docs.
   - Zero bare `<select>` (`richPicker` + `#apPopover`), strict CSP (zero inline `style="..."` or `data:`/`blob:` URLs), light/dark/`390x844` visual verification.
   - Additive-only SQLite migrations; keep `workbench/server.py`, `remote_access.py`, and `cf_tunnel.py` static whitelists in sync; never touch `website/assets/`.
   - Write new engineering logs as standalone per-PR fragments in `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md` (never append to the read-only historical archive).
4. **Verify before commit / PR**:
   ```bash
   bash scripts/verify.sh --ci
   ```
5. **Incremental commits with real contributor identity**: Record a clean Conventional Commit (`feat|fix|ui|perf|refactor|test|docs|chore|ci|release(<scope>): <summary>`) using your own Git `user.name`/`user.email` (never forge another contributor's identity; add `Co-authored-by:` when appropriate).
