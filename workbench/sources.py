"""Opt-in scoped collectors. Advance cursors only with committed ingestion."""
import datetime as dt
import email
import email.policy
import imaplib
import json
import os
import re

from .application.im.feishu import poll as lark_poll
from .store import Problem, ingest, now, one, rows


def accept_batch(store, src, messages, cursor):
    with store.tx() as db:
        live = one(db,"SELECT * FROM sources WHERE id=?", (src["id"],))
        if not live["enabled"] or live["cursor"] != src["cursor"]:
            return False
        for key, title, body in messages:
            data = {"message_id":key,"title":title[:180],"body":body[:40000]}
            match = re.search(r"\[task:([0-9a-f]{24})\]",title+" "+body)
            if match and db.execute("SELECT 1 FROM tasks WHERE id=? AND line=? AND status='waiting' AND reason=?",
                                    (match[1],src["line"],"source:"+src["id"])).fetchone():
                data["task"] = match[1]
            ingest(db,live,data)
        db.execute("UPDATE sources SET cursor=?,health=? WHERE id=?",(cursor,"已同步 · "+dt.datetime.now().strftime("%m-%d %H:%M"),src["id"]))
    return True


def imap_poll(store,src):
    # scope is an explicit mailbox. Credentials are resolved on this node only.
    prefix = "APLIOT_IMAP_"+src["id"].upper()+"_"
    settings = [os.environ.get(prefix+k) for k in ("HOST","USER","PASSWORD")]
    if not all(settings):
        raise Problem("待配置该来源的 IMAP HOST、USER 和 PASSWORD")
    host,user,password = settings
    with imaplib.IMAP4_SSL(host,timeout=20) as client:
        client.login(user,password)
        if any(ord(ch)<32 or ch in '\\"' for ch in src["scope"]):
            raise Problem("邮箱文件夹名称无效")
        if client.select('"'+src["scope"]+'"',readonly=True)[0] != "OK":
            raise Problem("无法读取指定邮箱文件夹")
        validity = (client.response("UIDVALIDITY")[1][0] or b"").decode()
        state = json.loads(src["cursor"] or "{}")
        if state.get("validity",validity) != validity:
            raise Problem("邮箱 UIDVALIDITY 已变化，需重新绑定来源")
        last = int(state.get("uid",0))
        if not src["cursor"]:
            next_uid = client.response("UIDNEXT")[1][0]
            if not next_uid:
                raise Problem("邮箱未返回 UIDNEXT")
            accept_batch(store,src,[],json.dumps({"validity":validity,"uid":int(next_uid)-1}))
            return
        status,found = client.uid("search",None,"UID",f"{last+1}:*")
        if status != "OK":
            raise Problem("邮箱读取失败")
        messages = []
        for key in [int(x) for x in found[0].split() if int(x)>last][:30]:
            status,parts = client.uid("fetch",str(key),"(BODY.PEEK[]<0.150000>)")
            if status != "OK" or not isinstance(parts[0],tuple):
                raise Problem("邮件拉取失败")
            msg = email.message_from_bytes(parts[0][1],policy=email.policy.default)
            part = msg.get_body(preferencelist=("plain","html"))
            title = str(msg.get("Subject") or "邮件")
            body = (part.get_content() if part else "") or title
            messages.append((validity+":"+str(key),title,str(body)))
            last = key
        accept_batch(store,src,messages,json.dumps({"validity":validity,"uid":last}))


def poll_loop(store,stop):
    while not stop.is_set():
        try:
            with store.tx() as db:
                sources = rows(db,"SELECT * FROM sources WHERE kind IN ('imap','lark-poll') AND enabled=1")
            for src in sources:
                try:
                    (imap_poll if src["kind"]=="imap" else lark_poll)(store,src)
                except Exception as exc:
                    msg = str(exc) if isinstance(exc,Problem) else "连接失败 · "+type(exc).__name__
                    with store.tx() as db:
                        db.execute("UPDATE sources SET health=? WHERE id=?",(msg,src["id"]))
            stop.wait(45)
        except Exception:
            stop.wait(15)
