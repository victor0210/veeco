"""Keep model context and action decisions inside the turn's original authority.

A receipt pairs completed messages; it never copies their content. Older, untagged
messages remain visible in the conversation but cannot silently authorize a turn.
"""
from dataclasses import dataclass
import hashlib
from pathlib import Path

from .store import Problem, now, pack

SCHEMA = """
CREATE TABLE IF NOT EXISTS secretary_turns(
    question TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE ON UPDATE CASCADE,
    reply TEXT NOT NULL UNIQUE REFERENCES agent_messages(id) ON DELETE CASCADE ON UPDATE CASCADE,
    bot TEXT NOT NULL, owner TEXT NOT NULL, line TEXT NOT NULL, binding TEXT NOT NULL,
    intent TEXT NOT NULL, result TEXT NOT NULL, calls INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL,
    created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_secretary_turns_scope ON secretary_turns(bot, line, created);
CREATE TABLE IF NOT EXISTS secretary_turn_targets(
    reply TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE ON UPDATE CASCADE,
    task TEXT NOT NULL, revision INTEGER NOT NULL, node TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS secretary_bindings(
    resource TEXT PRIMARY KEY, generation INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS secretary_turn_traces(
    reply TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE ON UPDATE CASCADE,
    question TEXT NOT NULL,
    bot TEXT NOT NULL,
    locked_line TEXT NOT NULL DEFAULT '',
    resolved_line TEXT NOT NULL DEFAULT '',
    intent TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT '',
    has_image INTEGER NOT NULL DEFAULT 0,
    calls INTEGER NOT NULL DEFAULT 0,
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_secretary_turn_traces_created ON secretary_turn_traces(bot, created DESC);
"""

# Updating A -> B -> A during inference must invalidate the old authority, even
# in a single second. Do not bump for regular heartbeat or conversation updates.
for _table, _kind, _column, _fields in (
    ("bot_group_members", "bot", "id", ("line", "thread_id", "archived", "ctx_mode")),
    ("line_contexts", "line", "line", ("root_path",)),
    ("lines", "line", "id", ("name",)),
    ("agent_threads", "thread", "id", ("line",)),
):
    for _verb in ("UPDATE", "DELETE"):
        _predicate = " OR ".join(f"OLD.{f} IS NOT NEW.{f}" for f in _fields)
        _when = "WHEN " + _predicate if _verb == "UPDATE" else ""
        SCHEMA += f"""
        CREATE TRIGGER IF NOT EXISTS secretary_epoch_{_table}_{_verb}
        AFTER {_verb} ON {_table} {_when}
        BEGIN
            INSERT INTO secretary_bindings VALUES('{_kind}:' || OLD.{_column}, 1)
            ON CONFLICT(resource) DO UPDATE SET generation=generation+1;
        END;
        """


def _fingerprint(*data):
    return hashlib.sha256(pack(data).encode()).hexdigest()


def _identity(db, thread):
    # No title, avatar or last-activity field participates in the identity.
    row = db.execute("""
        SELECT t.line, m.id, m.line, m.is_master, b.generation, g.generation,
               EXISTS(SELECT 1 FROM meta WHERE key='veeco_bot:active_thread_id' AND value=t.id),
               (SELECT value FROM meta WHERE key='bot:thread_member:' || t.id)
        FROM agent_threads t
        LEFT JOIN bot_group_members m ON m.thread_id=t.id AND m.archived=0
        LEFT JOIN secretary_bindings b ON b.resource='bot:' || m.id
        LEFT JOIN secretary_bindings g ON g.resource='thread:' || t.id
        WHERE t.id=?
    """, (thread,)).fetchone()
    if not row:
        raise Problem("会话已关闭，请重新选择。", 409)
    bot = row[1] or ("master" if row[6] else "")
    if not bot and not row[7]:
        from . import bot_hub
        archived = db.execute("SELECT 1 FROM bot_group_members WHERE thread_id=?", (thread,)).fetchone()
        if not archived:
            matter = db.execute(
                "SELECT id, line FROM bot_matters WHERE thread_id=? ORDER BY updated_at DESC LIMIT 1",
                (thread,),
            ).fetchone()
            if matter:
                # A Bot matter detail thread is strictly scoped to its matter's line.
                # It may never upgrade to master or switch across projects.
                bot = "matter"
                return bot, _fingerprint(thread, row[0], bot, matter[1] or "", row[4] or 0, row[5] or 0, matter[0])
            if not bot_hub.is_bot_thread(db, thread):
                # A legacy node view can reference its existing ordinary project
                # thread. It may never upgrade to a master or change projects.
                bot = "legacy"
    if not bot or (row[7] and row[7] != bot):
        raise Problem("这次对话已归档或切换，请重新打开当前 Bot。", 409)
    return bot, _fingerprint(thread, row[0], bot, row[2] or "", row[4] or 0, row[5] or 0, row[6])


def _projects(db, line):
    return {r[0]: (r[1], r[2] or "", r[3] or 0) for r in db.execute("""
        SELECT l.id,l.name,c.root_path,b.generation FROM lines l
        LEFT JOIN line_contexts c ON c.line=l.id
        LEFT JOIN secretary_bindings b ON b.resource='line:' || l.id
        WHERE ?='' OR l.id=? ORDER BY l.rowid
    """, (line, line))}


def _directory(raw):
    if not raw:
        return ""
    try:
        stat = Path(raw).expanduser().stat()
    except (OSError, ValueError, RuntimeError):
        return "unavailable"
    return (stat.st_dev, stat.st_ino)


@dataclass
class TurnScope:
    thread: str
    question: str
    locked: str
    bot: str
    owner: str
    projects: dict
    bindings: dict

    @classmethod
    def capture(cls, db, thread, question, line):
        bot, owner = _identity(db, thread)
        if bot == "legacy" and not db.execute(
            "SELECT 1 FROM agent_threads WHERE id=? AND line=?", (thread, line)
        ).fetchone():
            raise Problem("普通对话不能切换 Bot 工作线。", 409)
        if bot == "matter":
            m_row = db.execute(
                "SELECT line FROM bot_matters WHERE thread_id=? ORDER BY updated_at DESC LIMIT 1",
                (thread,),
            ).fetchone()
            m_line = str((m_row[0] if m_row else "") or "")
            if m_line and line != m_line:
                raise Problem("事项对话不能切换到其他项目工作线。", 409)
            if not m_line and line and not db.execute(
                "SELECT 1 FROM agent_threads WHERE id=? AND line IN ('', ?)", (thread, line)
            ).fetchone():
                raise Problem("事项对话不能切换到其他项目工作线。", 409)
        projects = _projects(db, line)
        if line in projects:
            from . import intent_feedback
            _, path, generation = projects[line]
            intent_feedback.identify_directory(db, line, _fingerprint(path, _directory(path)))
            if intent_feedback.epoch(db, bot, line)[2] != generation:
                projects = _projects(db, line)
        scope = cls(thread, question, line, bot, owner, projects, {})
        scope.binding(line)
        return scope

    @classmethod
    def current_receipt(cls, db, thread, reply):
        """Verify a delayed legacy response in a read-only snapshot."""
        row = db.execute("""SELECT t.* FROM secretary_turns t JOIN agent_messages a ON a.id=t.reply
                           WHERE t.reply=? AND a.thread=? AND a.role='assistant'""",(reply,thread)).fetchone()
        if not row:
            return None
        line = row["line"]
        scope = cls(thread,row["question"],line,row["bot"],row["owner"],_projects(db,line),{line:row["binding"]})
        try:
            scope.verify(db,line,latest=True)
        except Problem:
            return None
        return row

    def binding(self, line):
        if not line:
            return ""
        if line not in self.projects:
            raise Problem("项目不在当前会话范围，请重新选择。", 409)
        if line not in self.bindings:
            name, path, epoch = self.projects[line]
            self.bindings[line] = _fingerprint(line, name, path, epoch, _directory(path))
        return self.bindings[line]

    def verify(self, db, line="", *, latest=False):
        line = line or self.locked
        if _identity(db, self.thread) != (self.bot, self.owner) or (self.locked and self.locked != line):
            raise Problem("对话或 Bot 绑定已变更，本轮已停止。", 409)
        if line:
            state = _projects(db, line).get(line)
            if not state or self.binding(line) != _fingerprint(line, *state, _directory(state[1])):
                raise Problem("项目目录或绑定已变更，请重新确认。", 409)
        if latest and not self.is_latest(db):
            raise Problem("已收到新消息，本轮不再读取项目资料。", 409)

    def is_latest(self, db):
        user = db.execute("SELECT id FROM agent_messages WHERE thread=? AND role='user' ORDER BY rowid DESC LIMIT 1",
                          (self.thread,)).fetchone()
        return bool(user and user[0] == self.question)

    def filter_history(self, db, history, *, max_pairs: int = 10):
        """Forward coherent recent pairs while preserving line isolation and privacy.

        - Locked project Bots strictly exclude turns from other projects and `private` turns.
        - Unlocked Master Bot preserves continuous multi-turn context across `ok`, `offer`,
          `clarify`, `disagreement`, and project-scoped read-only inspections (excluding `private`),
          stripping one-turn `[附带上下文]` reference blocks on older turns so references never bleed.
        """
        if not history:
            return []
        ids = [m["id"] for m in history if m["role"] == "assistant"]
        receipt = {}
        if ids:
            variables = ",".join("?" for _ in ids)
            receipt = {r[0]: r[1:] for r in db.execute(
                f"SELECT reply,question,bot,owner,line,binding,result FROM secretary_turns WHERE reply IN ({variables})",
                tuple(ids))}
        import json
        from .collab import split_composer_text
        cand_lines: dict[str, str] = {}
        unrec_cids = sorted({
            str(c.get("id") or "")
            for m in history
            if m.get("role") == "assistant" and (m.get("id") not in receipt or not receipt[m.get("id")][3])
            for c in (m.get("cards") or ())
            if isinstance(c, dict) and c.get("kind") in ("task", "bot_task", "candidate") and c.get("id")
        })
        if unrec_cids:
            c_vars = ",".join("?" for _ in unrec_cids)
            cand_lines = {
                str(r[0]): str(r[1] or "")
                for r in db.execute(f"SELECT id, line FROM candidates WHERE id IN ({c_vars})", tuple(unrec_cids))
            }

        def _epoch_unrebound(lid: str) -> bool:
            if not lid or lid not in self.projects:
                return False
            _, r_path, l_gen = self.projects[lid]
            return bool(self.binding(lid)) and int(l_gen or 0) <= (1 if str(r_path or "").strip() else 0)

        def _locked_choice_card_ok(user_msg: dict, answer_msg: dict, rec_result: str) -> bool:
            if not self.locked or self.locked not in self.projects or rec_result != "ok":
                return False
            _, ref_block = split_composer_text(user_msg.get("content") or "")
            if ref_block:
                return False
            uid_msg = str(user_msg.get("id") or "")
            msg_aids: set[str] = set()
            if uid_msg:
                try:
                    from . import uploads as _up_sc
                    for a_item in (_up_sc.message_attachments_map(db, "agent_msg_attachments", [uid_msg]).get(uid_msg) or ()):
                        if isinstance(a_item, dict) and a_item.get("id"):
                            msg_aids.add(str(a_item["id"]))
                except Exception:
                    pass
            cur_bind = self.binding(self.locked)
            for c in (answer_msg.get("cards") or ()):
                if not isinstance(c, dict) or c.get("kind") not in ("draft_project", "inspect_project"):
                    continue
                c_ids = {str(p.get("id") or "") for p in (c.get("choices") or ()) if isinstance(p, dict)}
                if self.locked not in c_ids:
                    continue
                draft_obj = c.get("draft") if isinstance(c.get("draft"), dict) else {}
                ref_tids = sorted({
                    str(x.get("id") or x.get("task_id") or x.get("taskId") or "").strip()
                    if isinstance(x, dict)
                    else str(x or "").strip()
                    for x in (draft_obj.get("referenced_task_ids") or ())
                    if (isinstance(x, dict) and (x.get("id") or x.get("task_id") or x.get("taskId"))) or (isinstance(x, str) and x.strip())
                } - {""})
                if ref_tids:
                    r_vars = ",".join("?" for _ in ref_tids)
                    matched_cnt = db.execute(
                        f"SELECT count(*) FROM candidates WHERE id IN ({r_vars}) AND line=?",
                        (*ref_tids, self.locked),
                    ).fetchone()[0]
                    if matched_cnt != len(ref_tids):
                        continue
                all_aids = msg_aids | {str(x) for x in (draft_obj.get("attachments") or ()) if x}
                foreign_att = False
                for aid in all_aids:
                    m_row = db.execute("SELECT value FROM meta WHERE key=?", ("upload:" + aid,)).fetchone()
                    if m_row:
                        try:
                            up_ln = str(json.loads(m_row[0]).get("line") or "")
                        except ValueError:
                            up_ln = "invalid"
                        if up_ln not in ("", "personal", self.locked):
                            foreign_att = True
                            break
                if foreign_att:
                    continue
                b_map = c.get("bindings")
                if isinstance(b_map, dict):
                    if b_map.get(self.locked) == cur_bind:
                        return True
                elif _epoch_unrebound(self.locked):
                    return True
            return False

        def _unreceipted_pair_ok(answer_msg: dict) -> bool:
            task_cards = [
                c for c in (answer_msg.get("cards") or ())
                if isinstance(c, dict) and c.get("kind") in ("task", "bot_task", "candidate")
            ]
            if self.locked:
                if self.locked not in self.projects or not task_cards:
                    return False
                cur_bind = self.binding(self.locked)
                for c in task_cards:
                    if c.get("kind") not in ("bot_task", "candidate") or not c.get("id"):
                        return False
                    cid = str(c["id"])
                    if cand_lines.get(cid) != self.locked:
                        return False
                    if c.get("line") and str(c.get("line")) != self.locked:
                        return False
                    if c.get("binding"):
                        if str(c.get("binding")) != cur_bind:
                            return False
                    elif not _epoch_unrebound(self.locked):
                        return False
                return True
            if not task_cards:
                return True
            for c in task_cards:
                cid = str(c.get("id") or "")
                if not cid:
                    return False
                cline = cand_lines.get(cid) or str(c.get("line") or "")
                if not cline or cline not in self.projects:
                    return False
                if c.get("line") and str(c.get("line")) != cline:
                    return False
                if cline != "personal":
                    if c.get("binding"):
                        if str(c.get("binding")) != self.binding(cline):
                            return False
                    elif not _epoch_unrebound(cline):
                        return False
            return True

        kept = []
        idx = len(history)
        while idx >= 2 and len(kept) < max_pairs:
            user, answer = history[idx - 2:idx]
            if user.get("role") != "user" or answer.get("role") != "assistant":
                idx -= 1
                continue
            idx -= 2
            item = receipt.get(answer["id"])
            if item:
                q_id, rec_bot, rec_owner, rec_line, rec_binding, rec_result = item
                if q_id != user["id"] or rec_result == "private":
                    continue
                if not self.locked or self.bot in ("", "legacy", "matter"):
                    if rec_owner != self.owner:
                        continue
                elif rec_bot != self.bot:
                    continue
                def _receipted_unscoped_cards_ok(ans_msg: dict, *, locked_target: str) -> bool:
                    t_cards = [
                        c for c in (ans_msg.get("cards") or ())
                        if isinstance(c, dict) and c.get("kind") in ("task", "bot_task", "candidate")
                    ]
                    if not t_cards:
                        return True
                    for c in t_cards:
                        cid_c = str(c.get("id") or "")
                        if not cid_c:
                            return False
                        cline_c = cand_lines.get(cid_c) or str(c.get("line") or "")
                        if c.get("line") and cline_c and str(c.get("line")) != cline_c:
                            return False
                        if locked_target:
                            if cline_c != locked_target:
                                return False
                        elif not cline_c or cline_c not in self.projects:
                            return False
                        if cline_c and cline_c != "personal":
                            cur_b = self.binding(cline_c)
                            db_row = db.execute("SELECT value FROM meta WHERE key=?", ("draft_binding:" + cid_c,)).fetchone() if cid_c else None
                            saved_b = str(c.get("binding") or (db_row[0] if db_row else "") or "")
                            if saved_b:
                                if saved_b != cur_b:
                                    return False
                            elif not _epoch_unrebound(cline_c):
                                return False
                    return True

                if self.locked:
                    if rec_line:
                        if rec_line != self.locked or rec_binding != self.binding(self.locked):
                            continue
                    else:
                        if rec_owner != self.owner and not _locked_choice_card_ok(user, answer, rec_result):
                            continue
                        if not _receipted_unscoped_cards_ok(answer, locked_target=self.locked):
                            continue
                else:
                    if rec_line:
                        if rec_line not in self.projects or rec_binding != self.binding(rec_line):
                            continue
                    elif not _receipted_unscoped_cards_ok(answer, locked_target=""):
                        continue
                if rec_result == "offer" or idx < len(history) - 2:
                    authored, _ = split_composer_text(user.get("content") or "")
                    if authored:
                        user = {**user, "content": authored}
                kept.append((user, answer))
            elif (answer.get("runtime") or "") != "briefing" and _unreceipted_pair_ok(answer):
                # Keep recent pre-receipt pairs in unlocked threads, or verified same-line task cards in locked threads.
                authored, _ = split_composer_text(user.get("content") or "")
                if authored:
                    user = {**user, "content": authored}
                kept.append((user, answer))
        if not kept and history[-1].get("role") == "assistant":
            last = history[-1]
            item = receipt.get(last["id"])
            if (not self.locked and item and item[2] == self.owner and item[5] != "private" and item[3] in self.projects
                    and item[4] == self.binding(item[3])):
                return [dict(id=last["id"], role="assistant", created=last["created"], content="", cards=[])]
        kept.reverse()
        out = []
        for u_msg, a_msg in kept:
            out.append(u_msg)
            out.append(a_msg)
        return out

    def previous_plan(self, db, reply, target):
        if not target or not reply:
            return ""
        row = db.execute("""
            SELECT a.content FROM secretary_turn_targets s
            JOIN secretary_turns t ON t.reply=s.reply
            JOIN agent_messages a ON a.id=t.reply AND a.thread=? AND a.role='assistant'
            WHERE s.reply=? AND s.task=? AND s.revision=? AND s.node=?
              AND t.result='ok' AND t.intent IN ('chat','clarify')
              AND t.owner=? AND t.line=? AND t.binding=? AND a.created BETWEEN ? AND ?
              AND length(a.content) BETWEEN 1 AND 1200
        """, (self.thread,reply,target["id"],target["revision"],target.get("node",""),
              self.owner,self.locked,self.binding(self.locked),now()-1800,now())).fetchone()
        return row[0] if row else ""

    def focus(self, db, incoming, task):
        """Trust the selected identifiers, not an old client-side title or digest."""
        if not isinstance(incoming, dict):
            return None
        kind = incoming.get("focus_kind")
        line = str(incoming.get("line") or "")
        if kind == "bot_member":
            return {"focus_kind": kind, "line": self.locked, "bot_id": self.bot}
        if kind in ("node", "task"):
            if not task:
                return {"focus_kind": kind, "line": line}
            return {**incoming, "title": task.get("label") or task.get("title"),
                    "summary": "", "line": task["line"]}
        mid = str(incoming.get("matter_id") or incoming.get("id") or "")
        if mid and kind in (None, "matter"):
            item = db.execute("SELECT line,title,digest_md FROM bot_matters WHERE id=?", (mid,)).fetchone()
            if (item and item[0] in self.projects and (not line or line == item[0])
                    and (self.locked or self.bot == "master")):
                return {"focus_kind": "matter", "line": item[0], "title": item[1], "summary": item[2]}
        return {"focus_kind": "unknown", "line": line}

    def can_sync(self, db, line):
        # A master Bot with a temporary project selection is not a project Bot.
        # Never relabel its private answers as global group memories.
        row = db.execute("""
            SELECT 1 FROM bot_group_members m LEFT JOIN lines l ON m.line=l.id
            WHERE m.thread_id=? AND m.archived=0 AND m.line=?
            AND (m.line='' OR (l.learn=1 AND (l.share=1 OR m.ctx_mode<>'rw')))
        """, (self.thread, line)).fetchone()
        return bool(row)

    def record(self, db, reply, trace, line, result):
        stamp = now()
        db.execute("""INSERT INTO secretary_turns
            (question,reply,bot,owner,line,binding,intent,result,calls,elapsed_ms,created)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (self.question, reply, self.bot, self.owner, line, self.binding(line),
             trace.get("intent", "unknown"), result, trace.get("calls", 0),
             trace.get("elapsed_ms", 0), stamp))
        detail = trace.get("trace_detail") if isinstance(trace.get("trace_detail"), dict) else {}
        if trace.get("learned_lesson"):
            detail = {**detail, "learned_lesson": trace["learned_lesson"]}
        if trace.get("applied"):
            detail = {**detail, "applied": list(trace["applied"])}
        try:
            db.execute("""INSERT OR REPLACE INTO secretary_turn_traces
                (reply,question,bot,locked_line,resolved_line,intent,outcome,has_image,calls,elapsed_ms,detail_json,created)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (reply, self.question, self.bot, self.locked, line,
                 trace.get("intent", "unknown"), result,
                 1 if trace.get("has_image") else 0,
                 trace.get("calls", 0), trace.get("elapsed_ms", 0),
                 pack(detail), stamp))
        except Exception:
            pass


def diagnose_turns(db, *, bot: str = "", limit: int = 50) -> dict:
    """Summarize recent secretary routing health for self-diagnostics and regression review."""
    cap = max(1, min(int(limit or 50), 200))
    where = "WHERE bot=?" if bot else ""
    args = (bot, cap) if bot else (cap,)
    rows = db.execute(
        f"SELECT reply,question,bot,line,intent,result,calls,elapsed_ms,created "
        f"FROM secretary_turns {where} ORDER BY created DESC, rowid DESC LIMIT ?",
        args,
    ).fetchall()
    total = len(rows)
    if not total:
        return {"total": 0, "ok_rate": 1.0, "disagreement_rate": 0.0, "clarify_rate": 0.0,
                "avg_ms": 0, "p95_ms": 0, "intents": {}, "outcomes": {}, "recent_issues": []}
    intents, outcomes, timings, issues = {}, {}, [], []
    for r in rows:
        it = str(r["intent"] or "unknown")
        oc = str(r["result"] or "ok")
        intents[it] = intents.get(it, 0) + 1
        outcomes[oc] = outcomes.get(oc, 0) + 1
        timings.append(int(r["elapsed_ms"] or 0))
        if oc not in ("ok", "offer", "preference") or it == "unknown":
            issues.append({"reply": r["reply"], "intent": it, "outcome": oc,
                           "calls": r["calls"], "elapsed_ms": r["elapsed_ms"]})
    timings.sort()
    p95 = timings[min(len(timings) - 1, int(len(timings) * 0.95))]
    ok_cnt = sum(outcomes.get(k, 0) for k in ("ok", "offer", "preference"))
    return {
        "total": total,
        "ok_rate": round(ok_cnt / total, 3),
        "disagreement_rate": round(outcomes.get("disagreement", 0) / total, 3),
        "clarify_rate": round(intents.get("clarify", 0) / total, 3),
        "avg_ms": int(sum(timings) / total),
        "p95_ms": p95,
        "intents": intents,
        "outcomes": outcomes,
        "recent_issues": issues[:10],
    }
