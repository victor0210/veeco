"""Replay the wire contracts of three clients against the local chat handler."""
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, providers, secretary_pulse, server, uploads
from workbench.store import Store, digest, now, uid
from .model import Case, IMAGE


@contextmanager
def _client():
    # Keep the real request parsing, session check, thread lookup and persistence.
    # The client state snapshots and provider discovery are unrelated to routing.
    with (TemporaryDirectory() as root,
          patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "CODEX_HOME": root}),
          patch.object(server, "snapshot", return_value={}),
          patch.object(server, "mobile_snapshot", return_value={}),
          patch.object(agent_core, "agent_status", return_value={
              "preferred_runtime": "local-deterministic", "default_model": "demo",
          }),
          patch.object(providers, "resolve_active_provider", return_value=None),
          patch.object(secretary_pulse, "run_cli_light_qa_turn") as model):
        store = Store(root)
        token = uid()
        with store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(token), now()+86400, uid(), "回放"))
            db.execute("INSERT INTO lines(id,name) VALUES('demo','演示项目')")
            master = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]
            member = bot_group.create_member(db, {"name": "小蓝", "line": "demo"}, store_root=store.root)
        model.return_value = ('{"intent":"chat","answer":"仅讨论"}', "cli-light:stub", "demo")

        with ThreadingHTTPServer(("127.0.0.1", 0), server.handler(store)) as httpd:
            worker = Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
            worker.start()

            def send(**fields):
                body = dict(page_context="bot", remember_selection=False, line="personal",
                            message="解释一下缓存命中率") | fields
                conn = HTTPConnection(*httpd.server_address, timeout=5)
                try:
                    conn.request("POST", "/api/agent/chat", json.dumps(body),
                                 {"Cookie": "apliot=" + token, "Content-Type": "application/json"})
                    response = conn.getresponse()
                    result = json.loads(response.read())
                    if response.status != 200:
                        raise RuntimeError(f"聊天接口返回 HTTP {response.status}")
                    return result
                finally:
                    conn.close()

            try:
                yield store, master, member, model, send
            finally:
                httpd.shutdown()
                worker.join()


def _engine(**fields):
    with _client() as (_, master, _, model, send):
        send(thread_id=master, model_params={"model": "demo"}, **fields)
        return "使用 " + model.call_args.kwargs["cli_agent"]


def _first_message():
    with _client() as (store, master, member, _, send):
        reply = send(bot_member_id=member["id"], state_scope="mobile", create_new=True)
        with store.read() as db:
            thread = db.execute("SELECT thread FROM agent_messages WHERE id=?",
                                (reply["user_message"]["id"],)).fetchone()[0]
        if thread != reply["thread"]["id"]:
            return "返回与存储线程不一致"
        return {master: "主 Bot", member["thread_id"]: "子 Bot"}.get(thread, "其他线程")


def _draft(sub_bot=False):
    with _client() as (store, master, member, model, send):
        model.return_value = ('{"intent":"execute","request":"请整理缓存报告","summary":"整理缓存报告","constraints":[]}', "cli-light:stub", "demo")
        target = {"thread_id": member["thread_id"], "bot_member_id": member["id"]} if sub_bot else {"thread_id": master}
        reply = send(**target, cli_agent="codex", message="请整理缓存报告")
        cards = reply["assistant_message"]["cards"]
        with store.read() as db:
            if db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]:
                return "已自动执行"
            rows = db.execute("SELECT id, line, status FROM candidates").fetchall()
            if len(rows) != 1 or not any(c.get("kind") == "candidate" and c.get("id") == rows[0]["id"] for c in cards):
                return "缺少唯一草案或确认卡"
            if rows[0]["status"] != "pending":
                return "草案状态异常"
            return {"demo": "演示项目待确认", "personal": "个人工作待确认"}.get(rows[0]["line"], "其他项目")


def _picture():
    with _client() as (store, master, _, model, send):
        with store.tx() as db:
            img = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "demo.png")
        with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "示例图"}):
            send(thread_id=master, cli_agent="codex", attachment_ids=[img["id"]], message="请解释这张图片")
        with store.read() as db:
            counts = db.execute("SELECT (SELECT COUNT(*) FROM candidates)+(SELECT COUNT(*) FROM tasks)").fetchone()[0]
        return f"收到 {len(model.call_args.kwargs['image_paths'])} 张图，新增 {counts} 项"


CASES = [
    Case("C01", "网页指定命令行引擎", "使用 codex", lambda: _engine(cli_agent="codex")),
    Case("C02", "iOS 指定命令行引擎", "使用 codex", lambda: _engine(
        state_scope="mobile", state_lite=True, bot_member_id="master", agent="codex", exec_agent="codex")),
    Case("C03", "Android 指定命令行引擎", "使用 codex", lambda: _engine(
        state_scope="mobile", bot_member_id="master", exec_agent="codex", model="demo")),
    Case("C04", "子 Bot 首条消息未传线程", "子 Bot", _first_message),
    Case("C05", "子 Bot 绑定项目优先于客户端默认项目", "演示项目待确认", lambda: _draft(True)),
    Case("C06", "网页明确交办仍需人工确认", "个人工作待确认", _draft),
    Case("C07", "网页纯读图不建单", "收到 1 张图，新增 0 项", _picture),
]
