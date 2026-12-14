"""Opt-in, local-only triage. Never export prompts, IDs, project names or attachments."""
import argparse
from contextlib import closing
import sqlite3
from pathlib import Path
import time


def scan(path, hours):
    # Never instantiate Store here. Even initialization can migrate a real database.
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("""
            SELECT role, created,
                   lower(trim(content)) IN ('是','是的','好','好的','可以','没错','yes','ok'),
                   EXISTS (SELECT 1 FROM meta WHERE key='agent_msg_attachments:' || m.id),
                   CASE WHEN json_valid(cards) THEN json_extract(cards,'$[0].kind') END,
                   CASE WHEN json_valid(cards) THEN json_extract(cards,'$[0].choices[0].id') END,
                   CASE WHEN json_valid(cards) THEN json_array_length(cards,'$[0].choices') END,
                   content LIKE '我在呀%直接发截图%', content LIKE '草案未保存%附件%',
                   (content LIKE '暂时无法连接所选模型%' OR content LIKE '所选模型响应超时%')
            FROM agent_messages m
            WHERE thread=(SELECT value FROM meta WHERE key='veeco_bot:active_thread_id')
              AND created>=? ORDER BY created, rowid
        """, (int(time.time()) - hours * 3600,)).fetchall()
    totals = dict(replies=0, attachments=0, project_prompts=0, repeated=0,
                  greeting_after_yes=0, draft_attachment_errors=0, connection_errors=0)
    offer = confirmed = None
    for prev, reply in zip(rows, rows[1:]):
        if prev[0] != "user" or reply[0] != "assistant":
            if prev[0] == reply[0]:
                offer = confirmed = None
            continue
        _, ts, _, _, kind, project, size, greeting, attachment_error, connection_error = reply
        totals["replies"] += 1
        totals["attachments"] += prev[3]
        totals["project_prompts"] += int(kind in ("inspect_project", "draft_project"))
        totals["draft_attachment_errors"] += attachment_error
        totals["connection_errors"] += connection_error
        if confirmed and ts - confirmed[1] <= 1800 and kind == "inspect_project" and size == 1 and project == confirmed[0]:
            totals["repeated"] += 1
        confirmed = None
        if offer and prev[2] and not prev[3] and prev[1] - offer[1] <= 1800:
            totals["greeting_after_yes"] += greeting
            if not greeting and not connection_error:
                confirmed = offer
        offer = (project, ts) if kind == "inspect_project" and size == 1 and project else None
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    if args.hours < 1:
        parser.error("--hours must be positive")
    print(f"主 Bot 当前会话，最近 {args.hours} 小时。仅为复盘线索，不能作为错误率。")
    print(("相邻问答 {replies} 轮，其中带附件 {attachments} 轮，项目询问 {project_prompts} 轮。\n"
           "确认后下一轮重复问同项目 {repeated} 次（T07/T09），确认被当寒暄 {greeting_after_yes} 次（T03/T04）。\n"
           "附件草案保存失败 {draft_attachment_errors} 次（T14），模型连接失败 {connection_errors} 次。")
          .format(**scan(args.database, args.hours)))
