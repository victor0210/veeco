"""Explicit live smoke using synthetic text, existing CLI login and a temporary database."""
import argparse
import tempfile
from workbench.agents import work_once
from workbench.store import Store,create_candidate,confirm,one,rows


def main():
    p=argparse.ArgumentParser()
    p.add_argument("agent",choices=("codex","antigravity","grokbot"))
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        s=Store(temp)
        with s.tx() as db:
            tid=create_candidate(db,{"line":"personal","flow":"brief","title":"合成样例交付",
                "body":"写一条内部维护通知，说明测试环境周三 14:00–14:10 暂停服务。",
                "criteria":"通知注明测试环境、周三、14:00 和 14:10。","agent":a.agent,"reviewer":a.agent})
            confirm(db,[{"id":tid,"version":1}])
        for _ in range(8):
            work_once(s,{a.agent})
            with s.tx() as db:
                t=one(db,"SELECT status,reason FROM tasks")
                if t["status"]=="done":
                    print("合成任务已通过两次真实 CLI 调用，验收交付并回写知识。")
                    return
                if t["reason"] and t["status"]=="queued":
                    raise RuntimeError(t["reason"])
        raise RuntimeError("未完成："+str(t))


if __name__=="__main__":
    main()
