"""Collect a Feishu group into a versioned, owner-confirmed weekly snapshot."""
import datetime as dt
import json
import logging
import re
import subprocess
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ... import workflows
from ...store import Problem, create_candidate, digest, field, now, one, pack, rows, uid

NAME = "每周客户问题汇总"
INSTRUCTIONS = ("仅依据本次飞书材料按客户整理问题、影响和下一步，合并重复反馈。"
                "保留已给出的工单编号，过滤闲聊，不推测附件、客户、负责人或影响。"
                "缺少的字段标为待核实。若没有可识别的客户问题，请直接说明。")
CRITERIA = "逐项有材料依据，不混入其他周或其他群的事实，去重总数与本次材料一致。"
INTERVAL = 300
SCHEMA = """
CREATE TABLE IF NOT EXISTS weekly_bindings(
 source TEXT PRIMARY KEY REFERENCES sources, workflow TEXT NOT NULL REFERENCES workflows,
 zone TEXT NOT NULL, since INTEGER NOT NULL, chat TEXT NOT NULL DEFAULT '',
 due INTEGER NOT NULL DEFAULT 0, lease TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS weekly_packets(
 source TEXT REFERENCES weekly_bindings, week TEXT, signature TEXT NOT NULL, candidate TEXT REFERENCES candidates,
 included INTEGER NOT NULL, skipped INTEGER NOT NULL, start INTEGER NOT NULL, cutoff INTEGER NOT NULL,
 PRIMARY KEY(source,week));
"""


def bind(db,data):
    line = field(data,"line",64)
    group = field(data,"group",65)
    zone = field(data,"zone",80,default="America/New_York")
    try:
        ZoneInfo(zone)
    except (ValueError,ZoneInfoNotFoundError) as exc:
        raise Problem("时区无效") from exc
    if group.startswith("oc_") and not re.fullmatch(r"oc_[A-Za-z0-9]+",group):
        raise Problem("会话 ID 无效")
    given = data.get("workflow")
    if given:
        w = one(db,"SELECT id FROM workflows WHERE line=? AND id=? AND archived=0",(line,given))
        wid = w["id"]
    else:
        matches = rows(db,"SELECT id FROM workflows WHERE line=? AND name=? AND archived=0",(line,NAME))
        if len(matches)>1:
            raise Problem("有多个同名流程，请指定一个")
        wid = matches[0]["id"] if matches else workflows.mutate(db,"create",{
            "line":line,"name":NAME,"instructions":INSTRUCTIONS,"criteria":CRITERIA,
            "flow":"brief","agent":"auto","reviewer":"auto","request_id":uid()})["id"]
    old = db.execute("""SELECT s.id,b.zone,b.workflow FROM sources s JOIN weekly_bindings b ON b.source=s.id
                        WHERE s.line=? AND s.scope=? AND s.kind='lark-weekly'""",(line,group)).fetchone()
    if old:
        if old["zone"]!=zone or old["workflow"]!=wid:
            raise Problem("同一来源已有不同的周报绑定",409)
        return {"id":old["id"],"workflow":wid}
    sid = uid()
    db.execute("INSERT INTO sources(id,line,name,kind,scope,token) VALUES(?,?,?,'lark-weekly',?,?)",
               (sid,line,"周报 · "+group,group,digest(uid()+uid())))
    db.execute("INSERT INTO weekly_bindings(source,workflow,zone,since,chat) VALUES(?,?,?,?,?)",
               (sid,wid,zone,now()-86400,group if group.startswith("oc_") else ""))
    return {"id":sid,"workflow":wid}


def call(args):
    result=subprocess.run(["lark-cli","im",*args,"--as","user","--json"],
                          capture_output=True,timeout=30)
    if result.returncode:
        raise Problem("飞书调用失败，请核对登录状态、会话成员身份和消息读取权限")
    value=json.loads(result.stdout)
    if value.get("ok") is False or not isinstance(value.get("data"),dict):
        raise Problem("飞书未返回有效数据")
    return value["data"]


def pages(args, key):
    seen=set()
    token=""
    for _ in range(100):
        result=call(args+(["--page-token",token] if token else []))
        items=result.get(key)
        if not isinstance(items,list):
            raise Problem("飞书列表格式变化，未使用部分材料")
        yield from items
        if not result.get("has_more"):
            return
        token=result.get("page_token") or result.get("next_page_token")
        if not token or token in seen:
            raise Problem("飞书分页不完整，未使用部分材料")
        seen.add(token)
    raise Problem("消息超过分页上限，未生成不完整周报")


def resolve(group):
    matches={c["chat_id"] for c in pages(["+chat-search","--query",group,"--disable-search-by-user",
                                         "--page-size","50"],"chats") if c.get("name")==group and c.get("chat_id")}
    if len(matches)!=1:
        raise Problem("未找到唯一同名群，请核对完整群名，或改用 oc_ 会话 ID")
    return matches.pop()


def window(stamp, since, zone):
    end=dt.datetime.fromtimestamp(stamp,ZoneInfo(zone))
    monday=end.date()-dt.timedelta(days=end.weekday())
    start=dt.datetime.combine(monday,dt.time(),end.tzinfo)
    return monday.isoformat(),max(int(start.timestamp()),since),end


def collect(chat,start,end):
    args=["+chat-messages-list","--chat-id",chat,"--start",dt.datetime.fromtimestamp(start,end.tzinfo).isoformat(),
          "--end",end.isoformat(),"--order","asc","--page-size","50","--no-reactions"]
    messages={}
    skipped=set()
    size=0
    for msg in pages(args,"messages"):
        if msg.get("chat_id") and msg["chat_id"]!=chat:
            raise Problem("飞书返回的会话与绑定不一致")
        key=msg.get("message_id")
        if not key:
            raise Problem("消息标识缺失，未更新候选")
        if key in messages or key in skipped:
            continue
        if msg.get("deleted") or msg.get("msg_type") not in ("text","post"):
            skipped.add(key)
            continue
        body=msg.get("content")
        if not isinstance(body,str):
            raise Problem("未识别飞书正文格式")
        body=body.strip()
        if not body:
            skipped.add(key)
            continue
        size+=len(body)
        if size>39500:
            raise Problem("本周材料过长，超过单任务容量；保留历史快照")
        messages[key]=body
    return messages,len(skipped)


def sync_once(store):
    stamp=now()
    lease=uid()
    with store.tx() as db:
        row=db.execute("""SELECT b.*,s.line,s.name,s.scope,w.version AS wversion FROM weekly_bindings b
                        JOIN sources s ON s.id=b.source JOIN workflows w ON b.workflow=w.id
                        WHERE b.due<=? AND s.enabled=1 AND w.archived=0 ORDER BY b.due LIMIT 1""",(stamp,)).fetchone()
        if row is None:
            return False
        src=dict(row)
        db.execute("UPDATE weekly_bindings SET lease=?,due=? WHERE source=?",(lease,stamp+360,src["source"]))
    sid=src["source"]
    try:
        chat=src["chat"] or resolve(src["scope"])
        with store.tx() as db:
            if not db.execute("""UPDATE weekly_bindings SET chat=? WHERE source=? AND lease=? AND
                             EXISTS (SELECT 1 FROM sources WHERE id=? AND enabled=1)""",(chat,sid,lease,sid)).rowcount:
                return True
        week,start,end=window(stamp,src["since"],src["zone"])
        messages,skipped=collect(chat,start,end)
        with store.tx() as db:
            active=db.execute("""SELECT w.* FROM weekly_bindings b JOIN sources s ON s.id=b.source
                          JOIN workflows w ON w.id=b.workflow AND w.line=s.line
                          WHERE s.id=? AND s.enabled=1 AND b.lease=? AND w.archived=0 AND w.version=?""",
                          (sid,lease,src["wversion"])).fetchone()
            if active:
                publish_preview(db,src,dict(active),week,start,end,messages,skipped)
            db.execute("UPDATE weekly_bindings SET lease='',due=? WHERE source=? AND lease=?",
                       (now()+INTERVAL,sid,lease))
    except (Problem,OSError,ValueError,KeyError,subprocess.TimeoutExpired) as exc:
        error=str(exc) if isinstance(exc,Problem) else "采集失败 · "+type(exc).__name__
        with store.tx() as db:
            if db.execute("UPDATE weekly_bindings SET lease='',due=? WHERE source=? AND lease=?",
                          (now()+INTERVAL,sid,lease)).rowcount:
                db.execute("UPDATE sources SET health=? WHERE id=?",(error,sid))
    return True


def publish_preview(db,src,w,week,start,end,messages,skipped):
    sid=src["source"]
    old=db.execute("SELECT * FROM weekly_packets WHERE source=? AND week=?",(sid,week)).fetchone()
    sig=digest(pack([w["version"],list(messages.items()),skipped]))
    cutoff=int(end.timestamp())
    db.execute("UPDATE sources SET health=? WHERE id=?",
               (f"{end:%m-%d %H:%M} · {len(messages)} 条正文，跳过 {skipped} 条",sid))
    if old and old["signature"]==sig:
        return
    cid=old["candidate"] if old else None
    prior=one(db,"SELECT status FROM candidates WHERE id=?",(cid,)) if cid else None
    if prior and prior["status"]=="ignored":
        return
    if not messages:
        if prior and prior["status"]=="pending":
            db.execute("UPDATE candidates SET status='withdrawn',version=version+1 WHERE id=?",(cid,))
        cid=None
    else:
        begin=dt.datetime.fromtimestamp(start,end.tzinfo)
        group=src["scope"]
        period=f"{begin:%Y-%m-%d %H:%M} 至 {end:%Y-%m-%d %H:%M}（{src['zone']}）"
        body=(w["instructions"]+f"\n\n飞书群：{group}\n采集范围：{period}\n"
              f"文本/富文本 {len(messages)} 条；跳过或撤回 {skipped} 条。\n\n"
              +"\n\n".join(f"[{i}] {text}" for i,text in enumerate(messages.values(),1)))
        if len(body)>40000:
            raise Problem("本周材料超过单任务容量，未截断或更新候选")
        # Rebuild a pending preview, but never change a task the owner already confirmed.
        title=f"{w['name']} · {week}"
        if prior and prior["status"]=="pending":
            db.execute("""UPDATE candidates SET body=?,title=?,criteria=?,flow=?,agent=?,reviewer=?,version=version+1
                          WHERE id=?""",(body,title,w["criteria"],w["flow"],w["agent"],w["reviewer"],cid))
        else:
            cid=create_candidate(db,{**w,"goal":None,"target":None,"title":title,"body":body},sid,uid())
    db.execute("""INSERT OR REPLACE INTO weekly_packets(source,week,signature,candidate,included,skipped,start,cutoff)
                  VALUES(?,?,?,?,?,?,?,?)""",(sid,week,sig,cid,len(messages),skipped,start,cutoff))


def poll_loop(store,stop):
    while not stop.is_set():
        try:
            if sync_once(store):
                continue
        except Exception:
            logging.exception("周报采集异常")
        stop.wait(3)
