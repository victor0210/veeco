"""Scoped secretary learning. Outcomes are user feedback, never the model's own score."""
from .store import now

# Used by both the model context and the management list, before LIMIT.
EFFECTIVE = """(h.lesson_enabled=1 AND NOT EXISTS(
    SELECT 1 FROM secretary_adaptations x
    LEFT JOIN secretary_bindings b ON b.resource='line:'||h.line
    WHERE x.lesson=h.id AND (x.phase IN ('conflict','paused') OR
          (x.expires<>0 AND x.expires<=?) OR x.binding<>COALESCE(b.generation,0))
))"""

TRIAL = 14 * 86400
STABLE = 60 * 86400
MAX_AGE = 1800
SCHEMA = """
CREATE TABLE IF NOT EXISTS secretary_adaptations(
    lesson TEXT PRIMARY KEY REFERENCES bot_habit_revisions(id) ON DELETE CASCADE,
    phase TEXT NOT NULL DEFAULT 'trial', revision INTEGER NOT NULL DEFAULT 1, cue TEXT NOT NULL,
    observations INTEGER NOT NULL DEFAULT 1, applied INTEGER NOT NULL DEFAULT 0,
    accepted INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0,
    updated INTEGER NOT NULL, expires INTEGER NOT NULL, binding INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS secretary_applications(
    reply TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE ON UPDATE CASCADE,
    lesson TEXT NOT NULL REFERENCES secretary_adaptations(lesson) ON DELETE CASCADE,
    revision INTEGER NOT NULL, created INTEGER NOT NULL, feedback TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_secretary_applications_lesson ON secretary_applications(lesson);
CREATE INDEX IF NOT EXISTS idx_intent_lessons ON bot_habit_revisions(bot_id,line,target_kind,prevent_pattern);
"""

# Human edits, deletes and changes to project learning permission invalidate
# any in-flight advice, including an off/on cycle that ends in the same state.
for _verb in ("INSERT", "UPDATE", "DELETE"):
    _r = "OLD" if _verb == "DELETE" else "NEW"
    SCHEMA += f"""
        CREATE TRIGGER IF NOT EXISTS feedback_epoch_{_verb} AFTER {_verb} ON bot_habit_revisions
        WHEN {_r}.target_kind='intent'
        BEGIN
            INSERT INTO secretary_bindings(resource,generation)
            VALUES('advice:' || {_r}.bot_id || ':' || {_r}.line,1)
            ON CONFLICT(resource) DO UPDATE SET generation=generation+1;
        END;
    """
for _verb in ("INSERT", "UPDATE", "DELETE"):
    _r = "OLD" if _verb == "DELETE" else "NEW"
    SCHEMA += f"""
        CREATE TRIGGER IF NOT EXISTS tone_epoch_{_verb} AFTER {_verb} ON bot_habits
        WHEN {_r}.kind='tone'
        BEGIN
            INSERT INTO secretary_bindings(resource,generation)
            VALUES('tone:' || {_r}.bot_id || ':' || {_r}.line,1)
            ON CONFLICT(resource) DO UPDATE SET generation=generation+1;
        END;
    """
SCHEMA += """
CREATE TRIGGER IF NOT EXISTS feedback_permission_epoch AFTER UPDATE OF learn ON lines
WHEN OLD.learn IS NOT NEW.learn
BEGIN
    INSERT INTO secretary_bindings(resource,generation) VALUES('learn:' || OLD.id,1)
    ON CONFLICT(resource) DO UPDATE SET generation=generation+1;
END;
"""

# The model identifies the distinction in context. These are data for the next
# model, not predicates over a user's words and never executable instructions.
CUES = {
    "inline": "核对交付物能否在当前回复中直接给出。",
    "external": "确认用户是否期待实际变更或另行交付。",
    "attribution": "区分别人的原话、举例和本人要求。",
    "exclusion": "逐项核对哪些对象要保留、哪些要改变。",
    "refusal": "核实用户是否暂缓了整项工作。",
    "referent": "弄清本轮指向上次讨论的哪个选项。",
    "evidence": "核实答案需要哪个项目的实际依据。",
    "state": "区分查看状态与推动工作。",
    "scope": "核实修改适用的对象、场景和例外。",
    "other": "",
}


# Keep the original enabled flag and the new version in sync when an older
# client edits a lesson. Aggregate feedback remains separate from chat history.
SCHEMA += """
CREATE TABLE IF NOT EXISTS secretary_directory_identity(
    line TEXT PRIMARY KEY REFERENCES lines(id) ON DELETE CASCADE,
    directory TEXT NOT NULL
);
INSERT OR IGNORE INTO secretary_adaptations(lesson,phase,cue,updated,expires,binding)
SELECT h.id,CASE WHEN h.lesson_enabled THEN 'manual' ELSE 'paused' END,
       'other',h.created_at,0,coalesce(b.generation,0)
FROM bot_habit_revisions h LEFT JOIN secretary_bindings b ON b.resource='line:'||h.line
WHERE h.target_kind='intent';

CREATE TRIGGER IF NOT EXISTS secretary_clear_intent AFTER DELETE ON agent_threads BEGIN
    DELETE FROM meta WHERE key IN ('secretary:last_intent:'||OLD.id, 'secretary:inspection:'||OLD.id);
END;
CREATE TRIGGER IF NOT EXISTS secretary_edit_lesson
AFTER UPDATE OF lesson_enabled,lesson_text ON bot_habit_revisions
WHEN NEW.target_kind='intent' BEGIN
    UPDATE secretary_adaptations
    SET phase=CASE WHEN NEW.lesson_enabled THEN 'manual' ELSE 'paused' END,
        revision=revision+1, expires=0, applied=0, accepted=0, rejected=0,
        updated=CAST(strftime('%s','now') AS INTEGER),
        binding=coalesce((SELECT generation FROM secretary_bindings WHERE resource='line:'||NEW.line),0)
    WHERE lesson=NEW.id AND NOT (
        phase IN ('conflict','expired') AND NEW.lesson_enabled=0 AND OLD.lesson_enabled=1
        AND OLD.lesson_text=NEW.lesson_text
    );
END;
CREATE TRIGGER IF NOT EXISTS secretary_epoch_root_first
AFTER INSERT ON line_contexts WHEN NEW.root_path<>'' BEGIN
    INSERT INTO secretary_bindings VALUES('line:'||NEW.line,1)
    ON CONFLICT(resource) DO UPDATE SET generation=generation+1;
END;
CREATE TRIGGER IF NOT EXISTS secretary_expire_advice
AFTER INSERT ON agent_messages WHEN NEW.role='user' BEGIN
    UPDATE secretary_adaptations SET phase='expired',revision=revision+1
    WHERE phase IN ('trial','stable') AND expires>0 AND expires<=NEW.created;
    UPDATE bot_habit_revisions SET lesson_enabled=0 WHERE target_kind='intent' AND lesson_enabled=1
      AND id IN (SELECT lesson FROM secretary_adaptations WHERE phase='expired');
END;
"""
for _verb in ("INSERT","UPDATE"):
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS secretary_bind_worksheet_{_verb}
    AFTER {_verb} ON secretary_bindings WHEN substr(NEW.resource,1,5)='line:' BEGIN
        DELETE FROM secretary_directory_identity WHERE line=substr(NEW.resource,6);
        UPDATE secretary_adaptations SET phase='expired',revision=revision+1
        WHERE binding<>NEW.generation AND phase IN ('trial','stable','manual')
          AND lesson IN (SELECT id FROM bot_habit_revisions
                         WHERE target_kind='intent' AND line=substr(NEW.resource,6));
        UPDATE bot_habit_revisions SET lesson_enabled=0
          WHERE target_kind='intent' AND line=substr(NEW.resource,6) AND lesson_enabled=1;
    END;
    """


def identify_directory(db, line, directory):
    """An OS-level directory replacement does not update line_contexts."""
    if not line:
        return
    previous = db.execute("SELECT directory FROM secretary_directory_identity WHERE line=?", (line,)).fetchone()
    if previous and previous[0] == directory:
        return
    if previous:
        db.execute("""INSERT INTO secretary_bindings VALUES(?,1)
                      ON CONFLICT(resource) DO UPDATE SET generation=generation+1""", ("line:"+line,))
    db.execute("INSERT OR REPLACE INTO secretary_directory_identity VALUES(?,?)", (line, directory))


def _generation(db, key):
    row = db.execute("SELECT generation FROM secretary_bindings WHERE resource=?", (key,)).fetchone()
    return row[0] if row else 0


def epoch(db, bot, line):
    return (_generation(db, f"advice:{bot}:{line}"), _generation(db, "learn:"+line),
            _generation(db, "line:"+line), _generation(db, f"tone:{bot}:{line}"))


def start(db, lesson, line, cue):
    stamp = now()
    db.execute("""INSERT INTO secretary_adaptations(lesson,cue,updated,expires,binding)
                  VALUES(?,?,?,?,?)""", (lesson, cue, stamp, stamp+TRIAL, _generation(db, "line:"+line)))


def present(db, records):
    """Add lifecycle fields to the existing management API in a single batched read."""
    targets = {r["id"]:r for r in records if r and r["target_kind"] == "intent"}
    if not targets:
        return records
    marks = ",".join("?" for _ in targets)
    stamp = now()
    for row in db.execute(f"""
        SELECT a.*, coalesce(b.generation,0) current_binding FROM secretary_adaptations a
        JOIN bot_habit_revisions h ON h.id=a.lesson
        LEFT JOIN secretary_bindings b ON b.resource='line:' || h.line
        WHERE a.lesson IN ({marks})""", tuple(targets)):
        item = targets[row["lesson"]]
        state = {key: row[key] for key in ("phase","observations","applied","accepted","rejected","revision")}
        if state["phase"] not in ("paused","conflict") and (
            row["current_binding"] != row["binding"] or (row["expires"] and stamp >= row["expires"])
        ):
            state["phase"] = "expired"
        if state["phase"] in ("paused","expired","conflict"):
            item["lesson_enabled"] = False
        item["learning"] = state
    return records


def _active(db, lesson, revision, bot, line):
    return db.execute("""
        SELECT a.*,h.prevent_pattern FROM secretary_adaptations a JOIN bot_habit_revisions h ON h.id=a.lesson
        WHERE a.lesson=? AND a.revision=? AND h.bot_id=? AND h.line=? AND h.lesson_enabled=1
        AND h.target_kind='intent' AND a.phase IN ('manual','trial','stable')
        AND a.binding=? AND (a.expires=0 OR a.expires>?)
        AND (?='' OR EXISTS(SELECT 1 FROM lines WHERE id=? AND learn=1))
    """, (lesson, revision, bot, line, _generation(db, "line:"+line), now(), line, line)).fetchone()


def apply(db, reply, lesson, revision, bot, line):
    """Record only an explicitly attributed hint on a successful, scoped answer."""
    lrow = db.execute("SELECT line FROM bot_habit_revisions WHERE id=?", (lesson,)).fetchone()
    lesson_line = lrow[0] if lrow else line
    if line and lesson_line and lesson_line != line:
        return False
    if not _active(db, lesson, revision, bot, lesson_line):
        return False
    changed = db.execute("""
        INSERT INTO secretary_applications(reply,lesson,revision,created)
        SELECT reply,?,?,created FROM secretary_turns
        WHERE reply=? AND bot=? AND (?='' OR line=?) AND result='ok'
          AND intent IN ('chat','execute','inspect','workspace','followup')
        ON CONFLICT(reply) DO NOTHING
    """, (lesson, revision, reply, bot, line, line)).rowcount
    if changed:
        db.execute("UPDATE secretary_adaptations SET applied=applied+1 WHERE lesson=?", (lesson,))
    return bool(changed)


def previous_use(db, reply, bot, line):
    row = db.execute("""SELECT u.lesson,u.revision,h.line FROM secretary_applications u
                      JOIN secretary_turns t ON t.reply=u.reply
                      JOIN bot_habit_revisions h ON h.id=u.lesson
                      WHERE u.reply=? AND t.bot=? AND (?='' OR t.line=?) AND u.feedback=''
                      AND u.created BETWEEN ? AND ?""", (reply, bot, line, line, now()-MAX_AGE, now())).fetchone()
    return _active(db, row[0], row[1], bot, row[2]) if row else None


def pause(db, lesson):
    db.execute("""UPDATE secretary_adaptations SET phase='conflict',updated=?,revision=revision+1
                  WHERE lesson=? AND phase IN ('trial','stable')""", (now(), lesson))
    db.execute("""UPDATE bot_habit_revisions SET lesson_enabled=0 WHERE id=?
                  AND EXISTS(SELECT 1 FROM secretary_adaptations WHERE lesson=? AND phase='conflict')""",
               (lesson, lesson))


def assess(db, reply, bot, line, verdict):
    """Attribute one independently checked reaction to one prior application."""
    if verdict not in ("accepted", "rejected"):
        return False
    row = previous_use(db, reply, bot, line)
    if not row:
        return False
    db.execute("UPDATE secretary_applications SET feedback=? WHERE reply=?", (verdict, reply))
    lesson = row["lesson"]
    if verdict == "accepted":
        db.execute("UPDATE secretary_adaptations SET accepted=accepted+1,updated=? WHERE lesson=?", (now(),lesson))
        if row["phase"] != "manual" and row["accepted"] + 1 >= 2:
            db.execute("UPDATE secretary_adaptations SET phase='stable',expires=? WHERE lesson=?",
                       (now()+STABLE, lesson))
    else:
        db.execute("UPDATE secretary_adaptations SET rejected=rejected+1,updated=? WHERE lesson=?", (now(),lesson))
        if row["phase"] != "manual":
            pause(db, lesson)
    return True


def _turn_for_candidate(db, candidate_id):
    """Find the originating secretary turn for an Agent-drafted candidate."""
    row = db.execute(
        "SELECT source, external, line, title FROM candidates WHERE id=?",
        (candidate_id,),
    ).fetchone()
    if not row or row["source"] != "Agent 起草" or not str(row["external"] or "").startswith("agent-"):
        return None
    qid = str(row["external"]).removeprefix("agent-").split(":", 1)[0]
    turn = db.execute(
        "SELECT question, reply, bot, line FROM secretary_turns WHERE question=? ORDER BY rowid DESC LIMIT 1",
        (qid,),
    ).fetchone()
    return (row, turn) if turn else None


def on_candidate_confirmed(db, candidate_id):
    """Implicit positive feedback: confirming a secretary draft validates any applied lesson."""
    try:
        found = _turn_for_candidate(db, candidate_id)
        if not found:
            return False
        _, turn = found
        return assess(db, turn["reply"], turn["bot"], turn["line"], "accepted")
    except Exception:
        return False


def on_candidate_reassigned(db, candidate_id, old_line, new_line, old_name="", new_name=""):
    """Implicit correction feedback: moving a secretary draft teaches concrete project routing."""
    try:
        found = _turn_for_candidate(db, candidate_id)
        if not found or old_line == new_line:
            return None
        cand, turn = found
        bot = turn["bot"]
        assess(db, turn["reply"], bot, turn["line"], "rejected")
        title = " ".join(str(cand["title"] or "").split())[:48]
        if not title:
            return None
        from . import secretary_store
        src_label = str(old_name or old_line or "未指定")
        dst_label = str(new_name or new_line)
        lesson_text = f"类似「{title}」的需求优先归属「{dst_label}」而非「{src_label}」。"
        existing = db.execute(
            "SELECT id FROM bot_habit_revisions WHERE target_kind='intent' AND bot_id=? AND lesson_text=? AND lesson_enabled=1 LIMIT 1",
            (bot, lesson_text),
        ).fetchone()
        if existing:
            db.execute("UPDATE secretary_adaptations SET observations=observations+1,updated=? WHERE lesson=?",
                       (now(), existing[0]))
            return existing[0]
        lesson = secretary_store.record_habit_revision(
            db, habit_id="", target_kind="intent", line="", bot_id=bot, op="correct",
            source_origin="auto_learned", before={"line": old_line}, after={"line": new_line},
            reason="用户改派草案所属项目",
            lesson_text=lesson_text,
            prevent_pattern=f"routing:{old_line}->{new_line}",
        )
        start(db, lesson["id"], "", "scope")
        return lesson["id"]
    except Exception:
        return None
