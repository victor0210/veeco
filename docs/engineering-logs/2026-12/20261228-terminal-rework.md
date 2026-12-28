# Delivered task rework must be a real next round

2026-12-28. The user rejected a delivered four-stage build and queued an amendment. The original action set `status=queued` but left `stage=4` (four valid indices are 0–3). The worker silently skipped it. The UI showed dispatching even though neither a worker lease nor a new round existed.

## Contract

- Reject one explicitly identified linked task, enforce matter/task revisions and line ownership. A canvas, external delivery, active lease, archived or single-turn-granted task must use its appropriate authorization path.
- If no actionable instruction was supplied, show that rework is waiting for input. Keep delivered work intact; no new model call. A subsequent ordinary reply or queued amendment uses the same task ID and a real new round, preserving original flow/criteria.
- Older stuck queues are eligible only at the exact terminal boundary, with no lease, a verifiable workbench delivery, the matching assistant turn and recorded delivery event; actual queued instructions must follow the delivery. Never infer authorization from localized reason strings.
- Snapshot the prior stages and artifact identities before transitioning. Queue consumption, history, and next-round creation share a database transaction; a malformed/unauthorized amendment or failed transition retains the old delivery and queue. Reject immediately-steer on the terminal stage rather than consuming a message without a runnable round.
- Retain existing task and artifact history; no live database migration, automatic external publishing, or forced rerun of an old round.

## Regression evidence

A real isolated SQLite Store reproduced four failures before the fix. The new suite covers explicit note, note-less waiting, ordinary follow-up, legacy terminal queue, strict same-task targeting, stale revisions, same-line and denied cross-line attachments, failed transition rollback, active lease, outbound route, malformed and empty queue, and the immediate-steer edge. 15/15 passed at first integration; the final direct-node/projection check expanded this to 16/16; 84 scoped regressions and the 460 offline dispatch replay cases passed (suite overlap; do not add counts). Other cross-device and UI checks are recorded in the delivery-integrity engineering log/test suite. No provider invocation or live task state change was made during verification.
