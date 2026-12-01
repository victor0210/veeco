"""Mobile E2E against a synthetic Feishu session and the real local execution node."""
from pathlib import Path
import json
import secrets
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.agents import loop
from workbench.application.im import weekly
from workbench.server import handler
from workbench.store import Store, digest, now
from tests.test_feishu_weekly import CHAT, item


def session_page(args):
    if args[0]=="+chat-search":
        return {"chats":[{"name":"Apliot 合成测试会话","chat_id":CHAT}]}
    assert args[0]=="+chat-messages-list" and args[args.index("--chat-id")+1]==CHAT
    if "--page-token" in args:
        return {"messages":[item("om_2","红杉｜T-102｜通知延迟｜影响 2 人｜下一步：检查队列"),
                            item("om_3","晨星再次反馈 T-101，影响人数不变。"),
                            item("om_4","合成图片","image")],"has_more":False}
    return {"messages":[item("om_1","晨星｜T-101｜导出超时｜影响 3 人｜下一步：检查日志")],
            "has_more":True,"page_token":"test-next"}


def main():
    with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw,patch.object(weekly,"call",side_effect=session_page):
        store=Store(tmp)
        code=secrets.token_urlsafe(24)
        with store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)",("pair:"+digest(code),now()+900))
        with ThreadingHTTPServer(("127.0.0.1",0),handler(store)) as web:
            threading.Thread(target=web.serve_forever,daemon=True).start()
            stop=threading.Event()
            for target in (loop,weekly.poll_loop):
                threading.Thread(target=target,args=(store,stop),daemon=True).start()
            try:
                with pw.chromium.launch(channel="chrome") as browser:
                    page=browser.new_context(**pw.devices["Pixel 7"]).new_page()
                    page.goto(f"http://127.0.0.1:{web.server_port}")
                    def click(label):
                        page.get_by_role("button",name=label,exact=True).click()
                    page.get_by_label("配对码").fill(code)
                    click("连接设备")
                    click("接入")
                    click("绑定周报群")
                    page.get_by_label("完整群名或会话 ID").fill("Apliot 合成测试会话")
                    page.get_by_label("周报时区").fill("America/New_York")
                    click("绑定并收集")
                    page.get_by_role("button",name="确认生成周报").wait_for(timeout=30000)
                    click("查看全部材料")
                    assert "T-101" in page.locator("#modalBody").inner_text()
                    with store.tx() as db:
                        assert not db.execute("SELECT 1 FROM tasks").fetchone()
                        packet=db.execute("SELECT * FROM weekly_packets").fetchone()
                        assert (packet["included"],packet["skipped"])==(3,1)
                        tid=packet["candidate"]
                    page.get_by_role("dialog").get_by_role("button",name="确认生成周报").click()
                    print("已通过网页确认，材料来自合成飞书响应，等待真实 Agent",flush=True)
                    deadline=time.monotonic()+600
                    while time.monotonic()<deadline:
                        with store.tx() as db:
                            task=db.execute("SELECT status,reason FROM tasks WHERE id=?",(tid,)).fetchone()
                        if task and task["status"]=="done":
                            break
                        if task and task["status"]=="blocked":
                            raise RuntimeError(task["reason"])
                        time.sleep(2)
                    else:
                        raise RuntimeError("未在时限内交付")
                    click("最近交付")
                    click("阅读报告")
                    with page.expect_download() as exported:
                        click("下载 .md")
                    report=Path(exported.value.path()).read_text()
                    for term in ("T-101","T-102","晨星","红杉"):
                        assert term in report,report
                    with store.tx() as db:
                        assert db.execute("SELECT count(*) FROM notes WHERE task=?",(tid,)).fetchone()[0]==1
                        assert db.execute("SELECT hash FROM deliveries WHERE task=?",(tid,)).fetchone()[0]==digest(report)
                        assert db.execute("SELECT count(*) FROM events WHERE task=? AND kind='confirmed'",(tid,)).fetchone()[0]==1
                    print(json.dumps({"task":tid,"report":report,"hash":digest(report)},ensure_ascii=False))
            finally:
                stop.set()
                web.shutdown()


if __name__=="__main__":
    main()
