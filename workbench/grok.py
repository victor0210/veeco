"""Optional per-line Grok Bot routine dispatch. HTTP acceptance is not completion."""
import hmac
import json
import os
from pathlib import Path
import secrets
import urllib.request
from urllib.parse import urlsplit

from .store import Problem, claim, digest, event, finish, now, one, pack


def routines():
    file=os.getenv("APLIOT_GROK_ROUTINES")
    if not file:
        return {}
    try:
        config=json.loads(Path(file).read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            return {}
        return {line:cfg for line,cfg in config.items()
                if isinstance(cfg, dict) and all(cfg.get(k) for k in ("url","key_env","callback_base")) and os.getenv(cfg["key_env"])
                and all(urlsplit(cfg[k]).scheme=="https" for k in ("url","callback_base"))}
    except (OSError, ValueError):
        return {}


def dispatch_once(store):
    for line,cfg in routines().items():
        with store.tx() as db:
            job=claim(db,{"grokbot"},line,remote=True)
            if not job:
                continue
            raw=secrets.token_urlsafe(32)
            expires=now()+86400
            db.execute("UPDATE tasks SET status='remote',expires=?,reason='等待 Grok Bot 回执' WHERE id=?",(expires,job["id"]))
            db.execute("INSERT OR REPLACE INTO callbacks VALUES(?,?,?,?)",(digest(raw),job["id"],job["lease"],expires))
        body={"task":job["id"],"stage":job["phase"],"title":job["title"],"input":job["body"],
              "criteria":job["criteria"],"previous":job["previous"],"materials":job["materials"],
              "notes":job["notes"],"shared":job["shared"],
              "return_to":cfg["callback_base"].rstrip("/")+"/callback/grok",
              "return_bearer":raw,"result_contract":{"output":"阶段产物或验收证据","pass":"验收阶段为布尔值"}}
        request=urllib.request.Request(cfg["url"],data=pack(body).encode(),headers={
            "Content-Type":"application/json","Authorization":"Bearer "+os.environ[cfg["key_env"]]})
        try:
            with urllib.request.urlopen(request,timeout=20) as res:
                if res.status!=200:
                    raise Problem("例程未确认受理")
        except Exception:
            with store.tx() as db:
                event(db,job["id"],"verify","Grok Bot 受理状态未知；保留回执入口，未重复派发")
        return True
    return False


def receive(db,token,data):
    row=one(db,"SELECT * FROM callbacks WHERE token=?",(digest(token),))
    t=one(db,"SELECT * FROM tasks WHERE id=?",(row["task"],))
    if row["expires"]<=now() or t["status"]!="remote" or not hmac.compare_digest(t["lease"],row["lease"]):
        raise Problem("此回执已失效",409)
    c=one(db,"SELECT * FROM candidates WHERE id=?",(t["id"],))
    db.execute("UPDATE tasks SET status='running',expires=? WHERE id=?",(now()+90,t["id"]))
    finish(db,{**c,"lease":row["lease"],"runner":"grokbot","stage":t["stage"]},data)
    db.execute("DELETE FROM callbacks WHERE token=?",(digest(token),))


def grok_loop(store,stop):
    while not stop.is_set():
        try:
            with store.tx() as db:
                expired_ids = [
                    r["id"]
                    for r in db.execute(
                        "SELECT id FROM tasks WHERE status='remote' AND expires<=?",
                        (now(),),
                    ).fetchall()
                ]
                db.execute("""UPDATE tasks SET status='blocked',lease='',reason='Grok Bot 回执已超时，请先核对云端结果'
                              WHERE status='remote' AND expires<=?""",(now(),))
                for gid in expired_ids:
                    try:
                        from . import work_tracks
                        work_tracks.auto_sync_entity(db, "task", gid)
                    except Exception:
                        pass
            if not dispatch_once(store):
                stop.wait(4)
        except Exception:
            stop.wait(8)
