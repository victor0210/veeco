"""Opt-in two-week browser acceptance with real agents and an empty, temporary workspace."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import secrets
import shutil
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import server
from workbench.agents import loop
from workbench.store import Store,digest,now

NAME = "每周客户问题汇总"
INSTRUCTIONS = "仅依据本次材料，按客户列出工单编号、问题、影响及下一步；合并相同编号的重复反馈，最后写去重后的工单数。用中文，直接输出可读周报。"
CRITERIA = "保留每个不同工单编号和材料中的客户、问题、影响、下一步；总数须与本周材料中的唯一工单数相符，不引用其他周的客户数据。"
WEEKS = [
    ("11 月 2 日至 8 日\n晨帆｜A-101｜导出超时｜影响 6 人｜下一步：收集导出日志\n石榴｜A-104｜字幕错位｜影响 2 人｜下一步：核对音轨\n晨帆重复反馈 A-101，影响人数未变。",
     ("晨帆","A-101","导出超时","石榴","A-104","字幕错位")),
    ("11 月 9 日至 15 日\n松桥｜B-208｜邀请邮件延迟｜影响 4 人｜下一步：检查投递队列\n蓝湾｜B-211｜筛选条件丢失｜影响 3 人｜下一步：复核保存逻辑\n蓝湾再次提到 B-211，影响人数未变。\n栖禾｜B-219｜账单抬头缺字｜影响 1 人｜下一步：校验开票字段。",
     ("松桥","B-208","邀请邮件延迟","蓝湾","B-211","筛选条件丢失","栖禾","B-219","账单抬头缺字")),
]


def run(evidence):
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        root=Path(tmp)
        # Freeze the UI for this particular before/after run.
        static=Path(shutil.copytree(server.STATIC,root/"static"))
        store=Store(root/"db")
        code=secrets.token_urlsafe(24)
        with store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)",("pair:"+digest(code),now()+900))
        with patch.object(server,"STATIC",static), ThreadingHTTPServer(("127.0.0.1",0),server.handler(store)) as http:
            threading.Thread(target=http.serve_forever,daemon=True).start()
            stop=threading.Event()
            threading.Thread(target=loop,args=(store,stop),daemon=True).start()
            try:
                with p.chromium.launch(channel="chrome") as browser:
                    ctx=browser.new_context(**p.devices["Pixel 7"])
                    page=ctx.new_page()
                    page.goto(f"http://127.0.0.1:{http.server_port}")
                    page.get_by_label("配对码").fill(code)
                    page.get_by_role("button",name="连接设备").click()
                    def click(label):
                        page.get_by_role("button",name=label,exact=True).click()
                    click("流程")
                    click("新建流程")
                    page.get_by_label("流程名称").fill(NAME)
                    page.get_by_label("每次执行的要求").fill(INSTRUCTIONS)
                    page.get_by_label("验收条件").fill(CRITERIA)
                    # Use the normal default automatic assignment.
                    click("保存并使用")
                    reports=[]
                    for idx,(material,expected) in enumerate(WEEKS):
                        if idx:
                            page.reload()
                            click(NAME)
                        assert page.get_by_label("本次材料").input_value()==""
                        page.get_by_label("本次材料").fill(material)
                        with store.tx() as db:
                            assert db.execute("SELECT count(*) FROM tasks").fetchone()[0]==idx
                        click("确认并录入")
                        print(f"Week {idx+1}: confirmed",flush=True)
                        # Read-only polling for evidence. No direct submission or manual stage advancement.
                        deadline=time.monotonic()+600
                        while time.monotonic()<deadline:
                            with store.tx() as db:
                                row=db.execute("""SELECT t.id,t.status,t.reason,d.body,d.hash FROM tasks t
                                    LEFT JOIN deliveries d ON d.task=t.id ORDER BY t.rowid DESC LIMIT 1""").fetchone()
                            if row and row["status"]=="done" and (not reports or row["id"]!=reports[-1]["id"]):
                                break
                            if row and row["status"]=="blocked":
                                raise RuntimeError(row["reason"])
                            time.sleep(2)
                        else:
                            raise RuntimeError("未在时限内完成")
                        click("最近交付")
                        page.get_by_role("button",name="阅读报告").first.click()
                        page.get_by_role("heading",name="交付阅读",exact=True).wait_for()
                        body=row["body"]
                        with page.expect_download() as exported:
                            click("下载 .md")
                        assert Path(exported.value.path()).read_text()==body
                        assert hashlib.sha256(body.encode()).hexdigest()==row["hash"]
                        for word in expected:
                            assert word in body,(word,body)
                        for word in WEEKS[1-idx][1]:
                            assert word not in body,(word,body)
                        unique_ids=set(re.findall(r"[AB]-[0-9]+",material))
                        assert set(re.findall(r"[AB]-[0-9]+",body))==unique_ids
                        total=str(len(unique_ids))
                        compact=re.sub(r"[\s*|：:#（）()]", "", body)
                        assert re.search(r"(?:去重|合计|共|总数|总计|总量|一共|汇总|数量)[^。\n]{0,22}?"+total+r"(?![0-9])",compact),body
                        with store.tx() as db:
                            assert db.execute("SELECT count(*) FROM notes WHERE task=?",(row["id"],)).fetchone()[0]==1
                            assert db.execute("SELECT count(*) FROM events WHERE task=? AND kind='confirmed'",(row["id"],)).fetchone()[0]==1
                            stages=[dict(s) for s in db.execute("SELECT stage,agent,output FROM steps WHERE task=? ORDER BY stage",(row["id"],))]
                            assert len(stages)==2
                        reports.append(dict(id=row["id"],week=idx+1,sha256=row["hash"],body=body,stages=stages))
                        evidence.write_text(json.dumps(reports,ensure_ascii=False,indent=2))
                        print(f"Week {idx+1}: delivered, verified, archived",flush=True)
                        click("‹ 返回")
            finally:
                stop.set()
                http.shutdown()


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--evidence",type=Path,required=True)
    args=ap.parse_args()
    run(args.evidence)
