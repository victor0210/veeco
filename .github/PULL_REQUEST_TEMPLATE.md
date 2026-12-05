## Summary / 改动说明

-

## Type & Risk Tier / 改动类型与风险分级

- [ ] Bug fix (`fix`)
- [ ] Feature (`feat`)
- [ ] UI / Pixel Office (`ui`)
- [ ] Docs / Skill / i18n (`docs`)
- [ ] Refactor / Perf / Chore (`refactor` / `perf` / `chore`)

Highest Risk Tier (see `.agents/skills/veeco-dev-skill/references/collaboration-workflow.md`):
- [ ] `L0` Docs / Skills / Static assets only
- [ ] `L1` Isolated module / tests
- [ ] `L2` Shared core (`store.py`, `server.py`, `static/`, `desktop/`, `ios/`, `android/`)
- [ ] `L3` Security / Auth / Browser pool / Release / CI

## Verification / 验证与自检证据

- [ ] `bash scripts/verify.sh --ci` passed (syntax, hygiene, whitelist sync, version sync, Node & Python tests)
- [ ] Backward compatibility confirmed (SQLite migrations are additive; old desktop/mobile payloads won't crash)
- [ ] If `static/` changed: light + dark/Codex + `390x844` mobile screenshots checked (zero bare `<select>`, strict CSP)
- [ ] Distinguishes **offline/mocked regression** vs **live/device verification**:

## Privacy & Hygiene / 脱敏与卫生检查

- [ ] No `.runtime/`, SQLite files, API keys, tokens, pairing codes, or private chat logs
- [ ] No hardcoded personal paths (`/Users/<non-demo>/...`)
- [ ] `website/assets/` untouched (`website/veeco/` only)
