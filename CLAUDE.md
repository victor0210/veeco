# CLAUDE.md — Veeco Contributor & Agent Guide

Before product design, requirements discussions, prototyping, design review (including work without code changes), or reading or editing code, **load and follow [.agents/skills/veeco-dev-skill/SKILL.md](.agents/skills/veeco-dev-skill/SKILL.md)** and [AGENTS.md](AGENTS.md).

## Mandatory First-Run & Workflow

1. **Activate repo hooks (once per clone/worktree)**:
   ```bash
   bash scripts/setup-dev.sh
   ```
2. **Protected `master`, local `dev/pc` PC integration branch & Worktree isolation**: Never edit, commit, or push directly on `master` (blocked by `.githooks/pre-commit` & `pre-push`).
   - **Local PC unified dev/test branch (`dev/pc`)**: The main repo may stay checked out on local-only `dev/pc` for unified real-data testing on `127.0.0.1:8765` & `Veeco.app` (never auto-pushed; manually merged into `master` only at release time). When the user explicitly specifies developing directly on `dev/pc`, commit small atomic Conventional Commits on `dev/pc`; otherwise use isolated worktrees and merge verified branches into `dev/pc` via `make wt-land BRANCH=<branch>` (preserves existing worktrees).
   - Use the branch the user explicitly names. Otherwise run `bash scripts/wt.sh default-base` and target the highest numeric `feat/veeco-vX.Y.Z` per `VEECO-COLLAB-005`. Reuse its worktree for solo work and isolate parallel tasks from that base.
     ```bash
     make wt-new BRANCH=<type>/<scope>-<slug>
     # Creates ../veeco-worktrees/<type>-<scope>-<slug> (explicit BASE takes precedence)
     ```
     Optionally clean merged worktrees only when desired via `make wt-clean` (preview) / `make wt-clean APPLY=1`.
3. **Follow Veeco invariants**:
   - Manual button confirmation & revision idempotency for new tasks.
   - Org-line isolation & no secrets / `.runtime/` / personal `/Users/<name>/` paths in code, tests, or docs.
   - Zero bare `<select>` (`richPicker` + `#apPopover`), strict CSP (zero inline `style="..."` or `data:`/`blob:` URLs), light/dark/`390x844` visual verification.
   - Additive-only SQLite migrations; keep `workbench/server.py`, `remote_access.py`, and `cf_tunnel.py` static whitelists in sync; never touch `website/assets/`.
   - Write new engineering logs as standalone per-PR fragments in `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md` (never append to the read-only historical archive).
   - **Foundational Architecture Principles & 3-Agent Self-Iterating Harness×Goal Loop (`VEECO-ENG-007..011`, [.agents/skills/veeco-dev-skill/references/goal-self-iteration.md](.agents/skills/veeco-dev-skill/references/goal-self-iteration.md))**: Maintain first-class parity across multiple CLIs (`codex`/`claude`/`antigravity`/`gemini`/`cli:*`) and API models (graceful CLI fallback without API keys, transport-level fence/synonym normalization, no raw protocol JSON leaks, and no screenshot hijacking away from chosen `build` code executors); design **language-agnostic semantic & open-world working-memory contracts** across all human languages, scripts, ellipsis, and symbols (**NEVER patching semantic gaps case-by-case or with hardcoded keyword lists like `"嗯/好/行/yes"`**), paired with cross-turn card-status dedup, project-safe unconsumed screenshot inheritance, and right-sized `L1`/`L2` dispatch instead of 4-stage `L3` bloat; enforce evidence-backed Goal Outcome contracts and real end-to-end tests (zero tautological/fake-green tests); for any dispatch, routing, context/memory, or Goal algorithm R&D, run the **3-Agent physical-isolation loop**: **`研发 Agent`** (systemic architecture + 500+ normal/abnormal benchmark + implementation), **`方案 Review Agent`** (Independent Subagent #1 pre-code feasibility & reliability review), and **`验收 Agent`** (Independent Subagent #2 goal-driven QA & UX acceptance plan producing `P0–P3` tiered feedback where `P0/P1` auto-iterate to zero and rare `P2/P3` corner cases are documented `REPORT_ONLY` without over-optimization).
   - **Auto-restart without asking (`VEECO-OPS-004`)**: For any Veeco change that requires restarting a local service, desktop app, or background component (backend daemon `local.apliot.server` / `veeco.service`, Electron `Veeco.app`, native shell, browser pool, tunnels, etc.), automatically restart and verify health once checks pass — never stop to ask the user unless explicitly told not to restart (use a detached delayed restart script if running inside a Veeco-hosted task to avoid `SIGTERM` interrupting the active reply).
4. **Verify before commit / PR**:
   ```bash
   bash scripts/verify.sh --ci
   ```
5. **Incremental commits with real contributor identity**: Record a clean Conventional Commit (`feat|fix|ui|perf|refactor|test|docs|chore|ci|release(<scope>): <summary>`) using your own Git `user.name`/`user.email` (never forge another contributor's identity; add `Co-authored-by:` when appropriate).
