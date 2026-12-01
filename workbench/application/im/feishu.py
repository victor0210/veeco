"""Application-layer Feishu messaging adapter."""
import datetime as dt
import json
import os
import subprocess

from ...store import Problem, digest, now


def poll(store, src):
    from ...sources import accept_batch
    def iso(ts):
        return dt.datetime.fromtimestamp(ts,dt.timezone.utc).isoformat(timespec="seconds")
    state = json.loads(src["cursor"]) if src["cursor"] else {}
    end = state.get("end") or now()
    start = state.get("start",end-300)
    args = ["lark-cli","im","+chat-messages-list","--as","user","--chat-id",src["scope"],
            "--order","asc","--no-reactions","--json","--start",iso(start),"--end",iso(end)]
    if state.get("page"):
        args.extend(["--page-token",state["page"]])
    proc = subprocess.run(args,capture_output=True,timeout=35)
    if proc.returncode:
        raise Problem("检查 lark-cli 授权和该会话可读权限")
    root = json.loads(proc.stdout)
    data = root.get("data",root)
    items = data.get("messages",data.get("items"))
    if not isinstance(items,list):
        raise Problem("飞书响应格式待核对，保留原进度")
    messages = []
    for m in items:
        key = m.get("message_id") or m.get("id")
        body = m.get("content") or m.get("body",{}).get("content")
        if not key or body is None:
            raise Problem("消息格式待核对，保留原进度")
        if isinstance(body,str):
            try:
                body = json.loads(body)
            except ValueError:
                pass
        if isinstance(body,dict):
            body = body.get("text") or json.dumps(body,ensure_ascii=False)
        body = str(body).strip()
        if body:
            messages.append((key,body[:100],body))
    page = data.get("page_token") or data.get("next_page_token")
    if data.get("has_more") and not page:
        raise Problem("飞书分页游标缺失")
    nxt = {"start":start,"end":end,"page":page} if data.get("has_more") else {"start":end}
    accept_batch(store,src,messages,json.dumps(nxt))


def notify_once(store):
    chat=os.getenv("APLIOT_NOTIFY_FEISHU_CHAT","")
    if not chat.startswith("oc_"):
        return
    date=dt.datetime.now()
    hour=int(os.getenv("APLIOT_DIGEST_HOUR","18"))
    with store.tx() as db:
        pending=db.execute("SELECT count(*) FROM candidates WHERE status='pending'").fetchone()[0]
        done=db.execute("SELECT count(*) FROM tasks WHERE status='done' AND updated>=?",(now()-86400,)).fetchone()[0]
        blocked=[r[0] for r in db.execute("SELECT id FROM tasks WHERE status='blocked' ORDER BY id")]
        if blocked:
            key="alert:"+digest(",".join(blocked))[:16]
            text=f"Veeco 有 {len(blocked)} 项例外需要处理。"
        elif date.hour==hour and (pending or done):
            key="digest:"+date.date().isoformat()
            text=f"Veeco 摘要：{pending} 项待确认，近 24 小时交付 {done} 项。"
        else:
            return
        key="notice:"+digest(chat)[:8]+":"+key
        if not db.execute("INSERT OR IGNORE INTO meta VALUES(?,'sending')",(key,)).rowcount:
            return
    link=os.getenv("APLIOT_MOBILE_URL","")
    if link.startswith("https://"):
        text+=" "+link
    try:
        proc=subprocess.run(["lark-cli","im","+messages-send","--as","user","--chat-id",chat,
             "--text",text,"--idempotency-key",digest(key)[:40],"--json"],capture_output=True,timeout=30)
        state="accepted" if proc.returncode==0 else "unknown"
    except (OSError,subprocess.TimeoutExpired):
        state="unknown"
    with store.tx() as db:
        db.execute("UPDATE meta SET value=? WHERE key=?",(state,key))


def notify_loop(store,stop):
    while not stop.is_set():
        try:
            notify_once(store)
        except Exception:
            pass
        stop.wait(60)
