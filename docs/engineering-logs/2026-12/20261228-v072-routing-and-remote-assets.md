# v0.7.2: Lightweight `ask` + `L1` Routing, Semantic Criteria & Remote Resource Access

Date: 2026-12-28
Branch: `fix/v072-routing-and-remote-assets` (isolated worktree based on `origin/master` = `v0.7.2`, `d28cb69`).

## Root Causes

1. **Simple queries / small auditions misrouted & project-template criteria mismatch**:
   - `workbench/secretary_tools.py` lacked a `criteria` field on `propose_task_draft` and dropped raw `flow="ask"` when constructing `route_meta` (or when deferring through a `draft_project` offer).
   - `workbench/line_routing.py` did not include `"ask"` in `_VALID_SUGGESTED_FLOWS`, `_FLOW_SYNONYMS`, or `_build_routing_prompts`.
   - `workbench/store.py` `_sync_task_phases_for_confirm` executed `role` `custom_stages` and `brief_plan_effective` early returns before consulting lightweight `ask` + `L1` intent, and `infer_flow` fell through to `line_ctx["default_flow"] == "build"` even when `readonly_query` was true.
   - `workbench/agents.py` injected project-level `instructions` across all four prompt paths (including unbound projects) without scoping them against ad-hoc queries/comparisons, and review prompts lacked an empirical-evidence gate.
2. **Unbound-project remote Mac mini resource access & HTML comparison preview**:
   - `static/views.js` excluded audio/video extensions from `LOCAL_SRC_EXTS` and rejected `../` relative paths in explicit Markdown links.
   - `static/app.js` routed relative links straight to `/api/line/file-preview` without a task-scoped resolver, lacked `peerAssetUrl` on a few download links, and had no safe HTML preview frame or modal Preview/Raw toggle.
   - `workbench/artifacts.py` treated `.html`/`.htm` as `code` and did not expose video Range previewing or task-scoped relative link resolution; `remote_access.py` `MobileHandler` lacked `do_HEAD` (bypassing Tailscale owner checks on `HEAD`); `workbench/gateway_proxy.py` buffered audio and `206` responses instead of streaming.

## Key Decisions & Fixes

### Track 1 — Lightweight `ask` + `L1` & Task-Semantic Criteria
- `workbench/secretary_tools.py`: Added optional `criteria` (max 1000 chars), updated `SECRETARY_SYSTEM_PROMPT` with task-specific criteria and `flow="ask"` + `tier="L1"` rules, preserved `_raw_flow` and `criteria` across both `finalize_drafts` and `draft_project` -> `select_pending_choice`, defaulting omitted `tier` on `"ask"` to `"L1"` (leaving empty `criteria` to canonical non-build fallback).
- `workbench/line_routing.py`, `workbench/bot_hub.py`, `workbench/server.py`: Added `"ask"` support to `_VALID_SUGGESTED_FLOWS`, `_FLOW_SYNONYMS`, `_build_routing_prompts`, and composer routing normalization (`candidates.flow="brief"` for backward compatibility while preserving `suggested_flow="ask"` + `suggested_tier="L1"`).
- `workbench/store.py`: Persisted `auto_ask_intent:<cid>` when `create_candidate` receives `flow="ask"`; prevented `infer_flow` from falling through to `default_flow="build"` when `readonly_query` is true; added `is_light_ask_brief` check before `custom_stages`/`brief_plan_effective` early returns (narrowed strictly to `"ask"` intent, never overriding explicit per-task reviewers, `has_target`, high-risk `_requires_explicit_review`, or ordinary non-`ask` `brief` deliverables).
- `workbench/agents.py`: Scoped project `instructions` across all four prompt paths (quick, writable cwd, read-only repo, unbound project); added relative workspace artifact reference guidance on execution turns; added empirical-evidence review gate across `full_local`, offline sandbox, and `review_recheck`.

### Track 2 — Remote Relative Artifacts, Safe Static HTML Preview & Media Streaming
- `workbench/artifacts.py`: Added narrow `_VIDEO_MIMES` (`.mp4`, `.m4v`, `.webm`, `.mov`), `kind="html"` (`previewable=True`, retaining raw `content` plus `preview_url`), `artifact_orig_rel:<id>` meta preservation on archival (additive-only, zero DDL change), and `resolve_task_artifact_link` (round-aware, strict workspace/task/line containment, `had_dir = "/" in norm_raw` so `./file` never silently resolves into a subdirectory, explicit `409 ambiguous`/`cross_round`/`integrity_mismatch`, `404 not_found`, `403 forbidden`).
- `workbench/html_preview.py` (new stdlib module): Strict allowlist HTML sanitizer with `_VOID_SKIP_TAGS` separated from container `_SKIP_SUBTREE_TAGS`, hardened CSS sanitizer (strips comments, escapes `\`, `@import`, `url(...)`, `image-set(...)`, `</style`), same-task-only media rewriting, Air-side `HTMLParser` proxy rewriter (never regex-scans body text), scoped HMAC `mt`/`pmt` media tokens (`0o600` `.preview-token-key`), and Relay-aware `build_html_preview_csp`.
- `workbench/server.py`, `workbench/peers.py`, `workbench/session_scope.py`, `workbench/gateway_proxy.py`, `remote_access.py`: Wired `GET /api/task/<tid>/artifact-resolve`, `GET /api/artifact/<aid>/html-preview`, `HEAD`/`GET /api/artifact/<aid>/raw` Range streaming for audio/video with fail-closed `X-Veeco-Media-Token-Only` enforcement, `Accept-Encoding: identity` on proxied HTML preview, `session_scope` coverage, `gateway_proxy` streaming for `206` and `audio/*`/`video/*`, and `MobileHandler.do_HEAD` owner enforcement.
- `static/views.js`, `static/app.js`, `static/app.css`: Added audio/video extensions to `LOCAL_SRC_EXTS`, allowed `../` and single-pass percent decoding only in explicit Markdown links, wired `artifact-resolve` before `/api/line/file-preview` with `sourcePeer` + `reqSeq` race guards and `switchActivePeer` cleanup, added `<video controls>` and `<iframe sandbox="">` safe HTML preview with inline + modal Preview/Raw switchers, and wrapped download links in `peerAssetUrl`.

## Verification (All in Isolated Worktree)

- **New & scoped tests (with host `APLIOT_HARNESS_SECRETARY`/`APLIOT_HARNESS_CLI` unset)**:
  - `tests/test_routing_and_semantic_criteria.py`: **7/7 OK** (0.4s)
  - `tests/test_cross_device_delivery.py`: **9/9 OK** (15.5s, dual loopback TLS)
  - `node --test tests/cross_device_delivery.test.cjs`: **11/11 OK** (338ms)
  - `python3 -m tests.verify_cross_device_delivery_ui` (real headless Chrome over dual loopback TLS): **PASS** (`markdown_ms=55.9`, `total_ms=2057.1`; relative `samples/silence.wav` playback/seek OK; `<iframe sandbox="">` table/`<details>`/audio playback/seek OK; `xss=false`, `leak=false`, `cookieBlocked=true`, `storageBlocked=true`, `blocked_external_requests=0`; modal Raw toggle OK)
  - `python3 -m unittest discover -s tests -p test_routing_replay.py`: **460/460 OK**
- **Full `bash scripts/verify.sh --ci` (with host `APLIOT_HARNESS_*` unset)**:
  - Hygiene, whitelist parity, version sync, skill integrity, Python syntax (146 files), JS/MJS syntax (46 files), and all Node tests: **PASS**
  - Python unittest: **2,127/2,128 passed**, 32 skipped; 1 transient timeout in unrelated `test_v070_live_stage.TestV070LiveStage.test_h264_gop_ring_keyframe_and_bitrate_control` (which passed in an isolated rerun of the 63-test batch).
- **Independent 3-Role Audit (`VEECO-ENG-011`)**:
  - Plan Review Agent (`MODIFY` -> 7 P0 + 4 P1 incorporated before implementation).
  - Independent Acceptance Agent (`P0=0, P1=4, P2=6, P3=6` -> all 4 P1 fixed and re-verified; P2/P3 documented only below).

## Deferred P2/P3 Notes (`REPORT_ONLY`)

- **P2**: `rt_flow="ask"` can bump deterministic `quick`/`L0` prompts to `brief`/`L1` (still 1-stage `["直接回复"]`); pre-existing `infer_flow` regex misses English read-only lookups; deleted-in-later-round / pre-v0.7.2 history rows without `artifact_orig_rel` surface `409 cross_round`; CSS `position: fixed !important` and `image(...)` bypass declaration checks (still blocked by `CSP default-src 'none'` + `sandbox=""`); proxied HTML > 2.5 MB silently truncates instead of `413`; candidate view `data-task-id="cand:<id>"` hits `artifact-resolve` 404.
- **P3**: `.opus` missing from `LOCAL_SRC_EXTS`/`_AUDIO_MIMES`; double-decoding literal `%2520` filenames; `do_HEAD` omits `/html-preview`; `pmt` forwards duplicate query keys if caller injected them; `_KEY_CACHE` requires restart after external key rotation; `show()` only clears `artifactTask` without other `artifact*` datasets.

## Not Verified Here

- Physical two-Mac Air <-> Mini Wi-Fi/Relay network path, native `Veeco.app` shell install, and live running `:8765` server (still on `feat/veeco-v0.7.0` with unmerged `3c2f836` — intentionally untouched per `VEECO-COLLAB-005`).
- Pending local colleague commit `f4e8000` (not pushed to `origin`); merging `f4e8000` later will require reconciling overlapping Track 2 files (`artifacts.py`, `html_preview.py`, `app.js`, `views.js`).
