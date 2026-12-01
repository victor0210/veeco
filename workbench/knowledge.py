"""Line-scoped document mirrors and opt-in, append-only experience sharing."""
import fcntl
import hashlib
import html as html_lib
import ipaddress
import json
import logging
import os
import re
import socket
import stat
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .store import Problem, field, now, one, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_sources (
 id TEXT PRIMARY KEY, line TEXT NOT NULL REFERENCES lines, name TEXT NOT NULL,
 provider TEXT NOT NULL, locator TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
 writable INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
 content TEXT NOT NULL DEFAULT '', fingerprint TEXT NOT NULL DEFAULT '',
 health TEXT NOT NULL DEFAULT '待同步', synced INTEGER NOT NULL DEFAULT 0,
 due INTEGER NOT NULL DEFAULT 0, lease TEXT NOT NULL DEFAULT '',
 UNIQUE(line,provider,locator));
CREATE TABLE IF NOT EXISTS knowledge_exports (
 source TEXT REFERENCES knowledge_sources ON DELETE CASCADE,
 note TEXT REFERENCES notes, state TEXT NOT NULL DEFAULT 'pending',
 PRIMARY KEY(source,note));
"""
MAX_BYTES = 256 * 1024
INTERVAL = 120


def _assert_public_https_url(locator):
    url = urlsplit(str(locator or "").strip())
    host = (url.hostname or "").strip().lower()
    if (
        url.scheme != "https"
        or not host
        or url.username
        or url.password
        or host in ("localhost", "localhost.localdomain")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise Problem("请输入可访问的公网 HTTPS 文档或网页地址")
    try:
        ip_obj = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip_obj = None
    if ip_obj is not None and not ip_obj.is_global:
        raise Problem("不允许访问私网或本机内网地址")
    return url


def _verify_public_dns(url):
    host = (url.hostname or "").strip()
    port = url.port or 443
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise Problem("网页域名解析失败：" + str(exc))
    if not infos:
        raise Problem("无法解析该网址 IP")
    for info in infos:
        addr = info[4][0].split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(addr)
        except ValueError:
            raise Problem("网页地址 IP 无效")
        if not ip_obj.is_global:
            raise Problem("不允许访问私网或本机内网地址")


class _PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        nxt = _assert_public_https_url(newurl)
        _verify_public_dns(nxt)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def validate_locator(provider, locator):
    if provider == "local":
        if Path(locator).name != locator or Path(locator).suffix.lower() not in (".txt", ".md"):
            raise Problem("请使用组织线知识目录下的 .md 或 .txt 文件名")
    elif provider in ("feishu", "dingtalk"):
        if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,180}", locator):
            return
        url = urlsplit(locator)
        hosts = ("feishu.cn", "larksuite.com") if provider == "feishu" else ("alidocs.dingtalk.com",)
        if (url.scheme != "https" or url.username or url.password or url.port
                or not any(url.hostname == h or (url.hostname or "").endswith("."+h) for h in hosts)):
            raise Problem("请输入该平台的文档 ID 或 HTTPS 文档链接")
    elif provider == "web":
        _assert_public_https_url(locator)
    else:
        raise Problem("未知知识源类型")


def configure(db, action, data):
    if action == "add":
        line = field(data, "line", 64)
        one(db, "SELECT id FROM lines WHERE id=?", (line,))
        provider = field(data, "provider", 16)
        locator = field(data, "locator", 1000)
        validate_locator(provider, locator)
        writable = data.get("writable") is True
        if provider == "web" and writable:
            raise Problem("外部网页/腾讯文档链接仅支持只读上下文；如需写回共享汇报请选择本地文档或飞书文档")
        source = uid()
        db.execute("""INSERT INTO knowledge_sources(id,line,name,provider,locator,writable)
                      VALUES(?,?,?,?,?,?)""", (source,line,field(data,"name",80),provider,locator,
                                               int(writable)))
        return {"id":source}
    src = one(db,"SELECT * FROM knowledge_sources WHERE id=?", (data["id"],))
    if src["version"] != data.get("version"):
        raise Problem("知识源配置已更新，请刷新",409)
    if action == "remove":
        db.execute("DELETE FROM knowledge_sources WHERE id=?", (src["id"],))
    elif action in ("enabled","writable","refresh"):
        enabled = int(data["value"] is True) if action == "enabled" else src["enabled"]
        writable = int(data["value"] is True) if action == "writable" else src["writable"]
        if src["provider"] == "web" and writable:
            raise Problem("外部网页/腾讯文档链接不支持回写")
        # Invalidate in-flight fetches. A write already sent can still arrive.
        db.execute("""UPDATE knowledge_sources SET enabled=?,writable=?,version=version+1,
                     lease='',due=0,content='',fingerprint='',health=? WHERE id=?""",
                   (enabled,writable,"待同步" if enabled else "已停用",src["id"]))
        if not enabled or not writable:
            db.execute("DELETE FROM knowledge_exports WHERE source=? AND state='pending'", (src["id"],))
    else:
        raise Problem("未知知识源操作")
    return {}


def listing(db):
    return rows(db,"""SELECT id,line,name,provider,locator,enabled,writable,version,health,synced,fingerprint,
               (SELECT count(*) FROM knowledge_exports WHERE source=k.id AND state!='done') AS pending
               FROM knowledge_sources k ORDER BY rowid""")


def context(db, line):
    sources = rows(db,"""SELECT id,name,provider,fingerprint,content FROM knowledge_sources
                      WHERE line=? AND enabled=1 AND fingerprint!='' AND content!='' ORDER BY rowid""",(line,))
    if not sources:
        return []
    budget = min(4000,16000//len(sources))
    result = []
    for s in sources:
        body = s["content"]
        if len(body)>budget:
            half = max(0,(budget-5)//2)
            body = body[:half]+"\n…\n"+(body[-half:] if half else "")
        result.append({"id":s["id"],"name":s["name"],"provider":s["provider"],
                       "revision":s["fingerprint"],"body":body})
    return result


def local_document(store, src, append=None):
    base = Path(os.environ.get("APLIOT_KNOWLEDGE_ROOT") or store.root/"knowledge")
    directory = base/src["line"]
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    if directory.is_symlink():
        raise Problem("知识目录不能是符号链接")
    path = directory/src["locator"]
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    flags |= (os.O_RDWR|os.O_APPEND|os.O_CREAT) if src["writable"] else os.O_RDONLY
    with os.fdopen(os.open(path,flags,0o600), "r+b" if src["writable"] else "rb") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX if append else fcntl.LOCK_SH)
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Problem("知识源必须是普通文件")
        raw = stream.read(MAX_BYTES+1)
        extra = append.encode() if append else b""
        if len(raw)+len(extra)>MAX_BYTES:
            raise Problem("文档超过 256 KiB，请按主题拆分")
        if append:
            stream.write(extra)
            stream.flush()
            os.fsync(stream.fileno())
        return raw.decode("utf-8-sig")


def cli_document(src, append=None):
    if src["provider"] == "feishu":
        args = ["lark-cli","docs","+update" if append else "+fetch","--as","user",
                "--doc",src["locator"],"--doc-format","markdown","--format","json"]
    else:
        args = ["dws","doc","update" if append else "read","--node",src["locator"],"--format","json"]
    with tempfile.TemporaryDirectory() as cwd:
        if append:
            Path(cwd,"note.md").write_text(append,encoding="utf-8")
            args += (["--command","append","--content","@note.md"] if src["provider"]=="feishu"
                     else ["--mode","append","--content-file","note.md"])
        result = subprocess.run(args,cwd=cwd,capture_output=True,timeout=30)
    if result.returncode:
        raise Problem("文档调用失败，请核对 CLI 登录、文档标识和权限")
    value = json.loads(result.stdout)
    if value.get("ok") is False or value.get("success") is False:
        raise Problem("平台未确认文档操作")
    if append:
        return
    body = value.get("data",value)
    doc = body.get("document",body)
    content = doc.get("content") if src["provider"]=="feishu" else doc.get("markdown",doc.get("content"))
    if not isinstance(content,str):
        raise Problem("未识别文档正文格式")
    if len(content.encode())>MAX_BYTES:
        raise Problem("文档超过 256 KiB，请按主题拆分")
    return content


def _extract_readable_web_text(raw_text, content_type):
    if "html" not in (content_type or "").lower():
        return raw_text.strip()
    cleaned = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw_text)
    cleaned = re.sub(r"(?i)</?(?:p|div|li|br|h[1-6]|tr|section|article|blockquote)[^>]*>", "\n", cleaned)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def web_document(src, append=None):
    if append:
        raise Problem("外部网页/腾讯文档链接不支持回写")
    url = _assert_public_https_url(src["locator"])
    _verify_public_dns(url)
    opener = urllib.request.build_opener(_PublicRedirectHandler())
    req = urllib.request.Request(
        src["locator"],
        headers={"User-Agent": "Apliot/1.0 (+local-workbench)", "Accept": "text/markdown,text/plain,text/html;q=0.9,*/*;q=0.5"},
    )
    try:
        with opener.open(req, timeout=15) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise Problem("该链接需要登录或未开启公开只读权限")
        raise Problem(f"网页读取失败（HTTP {exc.code}）")
    except (urllib.error.URLError, TimeoutError, OSError):
        raise Problem("无法访问该网页地址，请检查网络或链接有效性")
    if len(raw) > MAX_BYTES:
        raw = raw[:MAX_BYTES]
    text = _extract_readable_web_text(raw.decode("utf-8", "replace"), ctype)
    if not text.strip():
        raise Problem("网页未返回可提取的正文内容，可能需先登录")
    return text


def document(store, src, append=None):
    if src["provider"]=="local":
        return local_document(store,src,append)
    if src["provider"]=="web":
        return web_document(src,append)
    return cli_document(src,append)


def sync_once(store):
    stamp = now()
    lease = uid()
    with store.tx() as db:
        row = db.execute("""SELECT * FROM knowledge_sources WHERE enabled=1 AND due<=?
                         ORDER BY due,rowid LIMIT 1""",(stamp,)).fetchone()
        if row is None:
            return False
        src = dict(row)
        db.execute("UPDATE knowledge_sources SET lease=?,due=? WHERE id=?",(lease,stamp+180,src["id"]))
    name = src["id"]
    content = None
    message = "已同步"
    more = False
    try:
        content = document(store,src)
        with store.tx() as db:
            if not db.execute("SELECT 1 FROM knowledge_sources WHERE id=? AND lease=?",(name,lease)).fetchone():
                return True
            exports = rows(db,"""SELECT x.note,x.state,n.body FROM knowledge_exports x JOIN notes n ON x.note=n.id
                            WHERE x.source=? AND x.state!='done' ORDER BY n.rowid""",(name,))
            pending = None
            for item in exports:
                marker = "Apliot-"+item["note"]
                if marker in content:
                    db.execute("UPDATE knowledge_exports SET state='done' WHERE source=? AND note=?",(name,item["note"]))
                elif item["state"]=="sent":
                    message="存在待核实的写入，未重复追加"
                elif src["writable"] and pending is None:
                    pending = item
            if pending:
                db.execute("UPDATE knowledge_exports SET state='sent' WHERE source=? AND note=?",(name,pending["note"]))
        if pending:
            marker = "Apliot-"+pending["note"]
            document(store,src,"\n\n"+pending["body"]+"\n\n"+marker+"\n")
            content = document(store,src)
            if marker not in content:
                raise Problem("追加结果待核实，将继续回读")
            with store.tx() as db:
                db.execute("UPDATE knowledge_exports SET state='done' WHERE source=? AND note=?",(name,pending["note"]))
            more = len(exports)>1 and any(x["state"]=="pending" and x!=pending for x in exports)
    except FileNotFoundError:
        message = "缺少本地文件或平台 CLI"
    except (OSError,ValueError,TypeError,AttributeError,Problem,subprocess.TimeoutExpired) as exc:
        message = str(exc) if isinstance(exc,Problem) else "同步失败："+type(exc).__name__
    with store.tx() as db:
        body = content or ""
        db.execute("""UPDATE knowledge_sources SET lease='',due=?,content=?,fingerprint=?,health=?,synced=?
                   WHERE id=? AND lease=?""",(now() if more else now()+INTERVAL,body,
                   hashlib.sha256(body.encode()).hexdigest() if content is not None else "",
                   message,now() if content is not None else src["synced"],name,lease))
    return True


def sync_loop(store,stop):
    while not stop.is_set():
        try:
            if sync_once(store):
                continue
        except Exception:
            logging.exception("知识源同步异常")
        stop.wait(3)
