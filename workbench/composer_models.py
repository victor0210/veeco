"""Model preferences explicitly saved in the chat composer."""
import json

from .store import Problem, is_valid_agent_spec

SCHEMA = """
CREATE TABLE IF NOT EXISTS composer_project_models(
 line TEXT REFERENCES lines ON DELETE CASCADE, scene TEXT, config TEXT NOT NULL,
 PRIMARY KEY(line,scene));
CREATE TABLE IF NOT EXISTS composer_task_models(
 candidate TEXT REFERENCES candidates ON DELETE CASCADE, scene TEXT, config TEXT NOT NULL,
 PRIMARY KEY(candidate,scene));
CREATE TABLE IF NOT EXISTS composer_bot_models(
 member TEXT PRIMARY KEY REFERENCES bot_group_members ON DELETE CASCADE, config TEXT NOT NULL);
"""


def _config(data):
    from . import providers
    if not isinstance(data, dict):
        raise Problem("请选择模型")
    agent = str(data.get("agent") or "").strip().lower()
    if not is_valid_agent_spec(agent) or agent in ("local", "chat", "auto") or agent.startswith("route:"):
        raise Problem("请选择具体执行引擎")
    params = providers.normalize_model_params(data.get("params") or {}, strict=True)
    return json.dumps({"agent": agent, "params": providers.compact_model_params(params)}, ensure_ascii=False)


def save_project(db, line, scene, config):
    if scene not in ("execute", "review"):
        raise Problem("未知模型使用场景")
    if config is None:
        db.execute("DELETE FROM composer_project_models WHERE line=? AND scene=?", (line, scene))
    else:
        db.execute("INSERT OR REPLACE INTO composer_project_models VALUES(?,?,?)", (line, scene, _config(config)))


def project_rules(db, line):
    return {r[0]: json.loads(r[1]) for r in db.execute(
        "SELECT scene,config FROM composer_project_models WHERE line=?", (line,))}


def all_project_rules(db):
    result = {}
    for line, scene, config in db.execute("SELECT line,scene,config FROM composer_project_models"):
        result.setdefault(line, {})[scene] = json.loads(config)
    return result


def save_bot(db, member, config):
    if not db.execute("SELECT 1 FROM bot_group_members WHERE id=?", (member,)).fetchone():
        raise Problem("Bot 不存在")
    if config is None:
        db.execute("DELETE FROM composer_bot_models WHERE member=?", (member,))
    else:
        db.execute("INSERT OR REPLACE INTO composer_bot_models VALUES(?,?)", (member, _config(config)))


def bot_rules(db):
    return {r[0]: json.loads(r[1]) for r in db.execute("SELECT member,config FROM composer_bot_models")}


def inherit(db, cid, line, *, execution, review):
    for scene, enabled in (("execute", execution), ("review", review)):
        if enabled:
            db.execute("""INSERT INTO composer_task_models(candidate,scene,config)
                          SELECT ?,scene,config FROM composer_project_models WHERE line=? AND scene=?""",
                       (cid, line, scene))


def task_rules(db, cid):
    return {r[0]: json.loads(r[1]) for r in db.execute(
        "SELECT scene,config FROM composer_task_models WHERE candidate=?", (cid,))}
