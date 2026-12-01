"""Explicit live, synthetic mobile acceptance. Uses normal HTTP, scheduler and agent login."""
import hashlib
import json
import secrets
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer

from playwright.sync_api import sync_playwright

from remote_access import mobile_handler
from workbench.agents import loop
from workbench.store import Store,digest,now


def read_api(page, path):
    response=page.evaluate("""async path => {const r=await fetch(path);return [r.status,await r.json()]}""",path)
    assert response[0]==200,(path,response[0])
    return response[1]


def exercise(url, context, code):
    page = context.new_page()
    results = {}
    assert context.request.get(url+"/api/state").status == 401
    page.goto(url)
    page.get_by_label("配对码").fill(code)
    page.get_by_role("button",name="连接设备").click()
    page.get_by_role("heading",name="今天",exact=True).wait_for()
    title = "手机验收 · 测试环境维护通知"
    page.get_by_role("button",name="＋ 新建交办").click()
    page.get_by_label("交办内容或原文").fill("写一条测试环境维护通知，维护时间为周三 14:00 至 14:10。")
    page.get_by_text("调整组织线、目标与执行范围",exact=True).click()
    for label in ("执行者","验收者"):
        page.get_by_label(label).select_option("antigravity")
    page.get_by_role("button",name="下一步：核对范围 →").click()
    page.get_by_label("任务名称").fill(title)
    page.get_by_label("验收条件").fill("通知必须包含测试环境、周三、14:00、14:10。")
    page.get_by_role("button",name="加入待确认").click()
    page.get_by_role("button",name="确认并派工 →").wait_for()
    state = read_api(page,"/api/state")
    candidate = next(c for c in state["candidates"] if c["title"]==title)
    tid = candidate["id"]
    assert all(t["id"]!=tid for t in state["tasks"])
    page.get_by_role("button",name="确认并派工 →").click()
    page.get_by_text(title,exact=True).first.wait_for()
    page.close()  # Work proceeds while the mobile workbench is closed.
    probe=context.new_page()
    probe.goto(url+"/health")
    deadline = time.monotonic()+420
    while time.monotonic()<deadline:
        task = read_api(probe,"/api/task/"+tid)
        if task["status"]=="done":
            break
        if task["status"]=="blocked":
            raise RuntimeError("后台任务未通过："+task["reason"])
        time.sleep(2)
    else:
        raise RuntimeError("后台任务未在验收时限内完成")
    body = task["delivery"]["body"]
    for term in ("测试环境","周三","14:00","14:10"):
        assert term in body, term
    assert task["delivery"]["hash"]==hashlib.sha256(body.encode()).hexdigest()
    assert [s["agent"] for s in task["steps"]]==["antigravity","antigravity"]
    page=context.new_page()
    page.goto(url)
    page.get_by_role("button",name="知识",exact=True).click()
    page.get_by_text(title,exact=False).first.wait_for()
    info=read_api(page,"/api/state")
    notes=[n for n in info["notes"] if n["task"]==tid]
    assert len(notes)==1
    assert notes[0]["line"]==candidate["line"]
    assert sum(e["kind"]=="confirmed" for e in task["events"])==1
    page.get_by_role("button",name="查看原任务").first.click()
    page.get_by_role("heading",name="交付阅读",exact=True).wait_for()
    results.update(task=tid,body=body,sha256=task["delivery"]["hash"],stages=len(task["steps"]),
                   knowledge_records=len(notes))
    assert page.evaluate("""async () => (await fetch("/api/logout",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})).status""")==200
    assert page.evaluate("""async () => (await fetch("/api/state")).status""")==401
    return results


def main():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        store=Store(folder)
        with ThreadingHTTPServer(("127.0.0.1",0),mobile_handler(store,"synthetic-owner")) as web:
            stop=threading.Event()
            threading.Thread(target=web.serve_forever,daemon=True).start()
            worker=threading.Thread(target=loop,args=(store,stop),daemon=True)
            worker.start()
            try:
                with p.chromium.launch(channel="chrome") as browser:
                    ctx=browser.new_context(**p.devices["Pixel 7"],extra_http_headers={"Tailscale-User-Login":"synthetic-owner"})
                    code=secrets.token_urlsafe(24)
                    with store.tx() as db:
                        db.execute("INSERT INTO meta VALUES(?,?)",("pair:"+digest(code),now()+900))
                    result=exercise(f"http://127.0.0.1:{web.server_port}",ctx,code)
                    print(json.dumps(result,ensure_ascii=False),flush=True)
            finally:
                stop.set()
                web.shutdown()
                worker.join(timeout=4)


if __name__=="__main__":
    main()
