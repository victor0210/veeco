"""A project-owned adapter supplies allowed source, real build outputs and test evidence."""
import json
import os
import subprocess

from .store import Problem, pack


def call_target(target,operation,payload,timeout=60):
    env={k:os.environ[k] for k in ("PATH","LANG","HOME","TMPDIR") if k in os.environ}
    prefix="APLIOT_TARGET_"+target["id"].upper()+"_"
    env.update({k[len(prefix):]:v for k,v in os.environ.items() if k.startswith(prefix)})
    proc=subprocess.run([target["path"],operation],input=pack(payload),text=True,env=env,
                        capture_output=True,timeout=timeout)
    if proc.returncode:
        raise Problem("项目适配器 "+operation+" 失败，退出码 "+str(proc.returncode))
    if len(proc.stdout)>150000:
        raise Problem("项目适配器回执过大")
    report=json.loads(proc.stdout)
    if not isinstance(report,dict):
        raise Problem("项目适配器返回格式错误")
    return report


def execute_project(job,target,generate,heartbeat):
    envelope={"task":job["id"],"stage":job["phase"],"lease":job["lease"],"criteria":job["criteria"]}
    if not heartbeat():
        raise Problem("执行已暂停",409)
    if job["phase"]=="测试与验收":
        report=call_target(target,"test",{**envelope,"build":job["previous"][-1]["output"]},timeout=55)
        if not isinstance(report.get("pass"),bool) or not isinstance(report.get("evidence"),str) or not report["evidence"].strip():
            raise Problem("缺少真实测试证据")
        if not report["pass"]:
            return {"pass":False,"output":report["evidence"]}
        review=generate({**job,"materials":[*job["materials"],{"body":"项目测试运行记录："+report["evidence"]}]},heartbeat)
        return {"pass":review.get("pass") is True,"output":report["evidence"]+"\n"+review["output"]}
    source=call_target(target,"context",envelope)
    result=generate({**job,"materials":[*job["materials"],{"body":"授权仓库上下文："+pack(source)}]},heartbeat)
    if job["phase"]=="研发":
        if not heartbeat():
            raise Problem("任务已暂停",409)
        artifact=call_target(target,"build",{**envelope,"proposal":result["output"]},timeout=55)
        if not artifact.get("revision") or not artifact.get("artifact"):
            raise Problem("构建缺少不可变版本或产物记录")
        return {"output":pack(artifact)}
    return result
