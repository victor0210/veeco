## Summary / 改动说明

-

## Type & Risk Tier / 改动类型与风险分级

- [ ] Bug fix (`fix`)
- [ ] Feature (`feat`)
- [ ] UI / Pixel Office (`ui`)
- [ ] Docs / Skill / i18n (`docs`)
- [ ] Refactor / Perf / Chore / CI (`refactor` / `perf` / `chore` / `ci`)

Highest Risk Tier (required by CI `pr-governance`; see `.agents/skills/veeco-dev-skill/references/collaboration-workflow.md`):
- [ ] `L0` Docs / Skills / Engineering logs / Static text only
- [ ] `L1` Isolated module / tests / non-release scripts
- [ ] `L2` Shared core (`store.py`, `server.py`, `static/`, `desktop/`, `ios/`, `android/`, `relay/`, `extensions/`)
- [ ] `L3` Security / Auth / TLS / Browser pool / Update / Release / CI / Git hooks (`VERSION`, `.github/`, `.githooks/`)

## Verification / 验证与自检证据

- [ ] `bash scripts/verify.sh --ci` passed (syntax, hygiene, whitelist sync, version sync, Node & Python tests)
- [ ] Backward compatibility confirmed (SQLite migrations are additive; old desktop/mobile payloads won't crash)
- [ ] If `static/` changed: light + dark/Codex + `390x844` mobile screenshots checked (zero bare `<select>`, strict CSP)
- [ ] If `L3`: rollback plan & isolated sandbox / live verification recorded below
- [ ] Distinguishes **offline/mocked regression** vs **live/device verification**:

## Privacy, Hygiene & Engineering Log / 脱敏、卫生与留档

- [ ] No `.runtime/`, SQLite files, API keys, tokens, pairing codes, or private chat logs
- [ ] No hardcoded personal paths (`/Users/<non-demo>/...`)
- [ ] `website/assets/` untouched (`website/veeco/` only)
- [ ] Significant tradeoffs or pitfalls logged as a new fragment under `docs/engineering-logs/YYYY-MM/` (not appended to historical archive)
