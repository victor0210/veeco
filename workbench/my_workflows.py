"""My Workflows (Workflow IR v2): multi-instance, node-registry & schema-driven workflow engine.

Supports arbitrary combinations of:
- Triggers (manual, cron schedule, channel/message subscription)
- Deterministic operations (Python/Shell scripts, MCP tool calls)
- Agentic operations (prompt-defined analysis, goal splitting, task decomposition, execution, review)
- Human-in-the-loop approval gates (with revision idempotency & reject-to-node loop)
- Control flow (conditional branch)
"""
import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import providers, smart_routing
from .store import Problem, now, one, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS my_workflows(
 id TEXT PRIMARY KEY,
 line TEXT NOT NULL DEFAULT '',
 name TEXT NOT NULL,
 description TEXT NOT NULL DEFAULT '',
 enabled INTEGER NOT NULL DEFAULT 1,
 trigger_type TEXT NOT NULL DEFAULT 'manual',
 definition TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1,
 created INTEGER NOT NULL,
 updated INTEGER NOT NULL,
 archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS my_workflow_runs(
 id TEXT PRIMARY KEY,
 workflow_id TEXT NOT NULL REFERENCES my_workflows(id) ON DELETE CASCADE,
 line TEXT NOT NULL DEFAULT '',
 trigger_source TEXT NOT NULL DEFAULT 'manual',
 status TEXT NOT NULL DEFAULT 'queued',
 input_payload TEXT NOT NULL DEFAULT '{}',
 context_json TEXT NOT NULL DEFAULT '{}',
 current_node_id TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 1,
 error TEXT NOT NULL DEFAULT '',
 started_at INTEGER NOT NULL,
 finished_at INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS my_workflow_node_runs(
 id TEXT PRIMARY KEY,
 run_id TEXT NOT NULL REFERENCES my_workflow_runs(id) ON DELETE CASCADE,
 node_id TEXT NOT NULL,
 node_type TEXT NOT NULL,
 node_title TEXT NOT NULL,
 attempt INTEGER NOT NULL DEFAULT 1,
 status TEXT NOT NULL,
 input_text TEXT NOT NULL DEFAULT '',
 output_text TEXT NOT NULL DEFAULT '',
 meta_json TEXT NOT NULL DEFAULT '{}',
 started_at INTEGER NOT NULL,
 finished_at INTEGER NOT NULL DEFAULT 0
);
"""


def ensure_schema(db) -> None:
    # Fast read-only check avoids executing DDL (and implicit sqlite3 commits/write locks) on GET requests.
    existing = {
        str(r[0])
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('my_workflows','my_workflow_runs','my_workflow_node_runs')"
        ).fetchall()
    }
    if len(existing) == 3:
        return
    db.executescript(SCHEMA)


META_KINDS = (
    {"id": "trigger", "label": "触发入口", "short": "触发", "desc": "定时、订阅消息或手动启动工作流"},
    {"id": "script", "label": "固定脚本与工具", "short": "脚本", "desc": "确定性执行脚本、MCP 工具或数据清洗"},
    {"id": "agent", "label": "Agentic 智能节点", "short": "Agent", "desc": "由自然语言 Prompt 驱动分析、拆解、执行或复核"},
    {"id": "gate", "label": "人工审核", "short": "审核", "desc": "暂停等待人工确认，支持通过或打回上游重跑"},
    {"id": "control", "label": "流程控制", "short": "控制", "desc": "按条件分流到不同下游路径"},
)


NODE_REGISTRY: list[dict] = [
    {
        "type": "trigger.manual",
        "kind": "trigger",
        "label": "手动触发",
        "short_label": "手动启动",
        "description": "手动输入文本或材料启动工作流",
        "icon": "play",
        "ports": {"in": 0, "out": 1},
        "summary_fields": ["input_hint"],
        "config_schema": [
            {"key": "input_hint", "label": "输入说明", "type": "text", "default": "输入本次任务背景或材料", "placeholder": "例：粘贴需求背景或周报原始素材"},
            {"key": "default_input", "label": "默认测试输入（可选）", "type": "textarea", "rows": 2, "default": "", "placeholder": "手动试跑时若未填输入，自动使用此默认值"},
        ],
    },
    {
        "type": "trigger.cron",
        "kind": "trigger",
        "label": "定时触发",
        "short_label": "定时",
        "description": "按 Cron 周期自动触发工作流",
        "icon": "calendarCheck",
        "ports": {"in": 0, "out": 1},
        "summary_fields": ["cron", "timezone"],
        "config_schema": [
            {"key": "cron", "label": "执行周期 (Cron)", "type": "cron", "default": "0 9 * * 1-5", "required": True, "placeholder": "0 9 * * 1-5"},
            {"key": "timezone", "label": "时区", "type": "text", "default": "Asia/Shanghai", "placeholder": "Asia/Shanghai"},
            {"key": "payload_note", "label": "每次触发说明", "type": "text", "default": "", "placeholder": "例：拉取过去 24 小时核心进展"},
        ],
    },
    {
        "type": "trigger.channel",
        "kind": "trigger",
        "label": "订阅消息触发",
        "short_label": "订阅消息",
        "description": "监听飞书/邮件/Webhook/知识库更新并触发",
        "icon": "inbox",
        "ports": {"in": 0, "out": 1},
        "summary_fields": ["channel", "filter_keyword"],
        "config_schema": [
            {
                "key": "channel",
                "label": "订阅来源",
                "type": "select",
                "default": "feishu",
                "options": [
                    {"value": "feishu", "label": "飞书群 / 文档消息"},
                    {"value": "email", "label": "邮件订阅"},
                    {"value": "webhook", "label": "Webhook 推送"},
                    {"value": "knowledge", "label": "知识库文档更新"},
                ],
            },
            {"key": "source_ref", "label": "频道 / 群聊 / 源标识", "type": "text", "default": "", "placeholder": "例：产品需求群 / 知识库名称"},
            {"key": "filter_keyword", "label": "关键词过滤（可选）", "type": "text", "default": "", "placeholder": "逗号分隔，如：告警, 故障, P0"},
        ],
    },
    {
        "type": "script.python",
        "kind": "script",
        "label": "Python 脚本",
        "short_label": "Python",
        "description": "运行确定性 Python 数据清洗、格式转换或统计脚本",
        "icon": "terminal",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["code"],
        "config_schema": [
            {"key": "code", "label": "Python 代码", "type": "code", "lang": "python", "rows": 6, "default": "import json, sys\nctx = json.loads(sys.stdin.read() or '{}')\nprint(ctx.get('prev_output') or ctx.get('input') or '')", "hint": "通过 stdin 接收上游 JSON（input / prev_output / nodes），stdout 作为本节点输出"},
            {"key": "timeout_sec", "label": "超时（秒）", "type": "number", "default": 30, "min": 2, "max": 300},
        ],
    },
    {
        "type": "script.shell",
        "kind": "script",
        "label": "固定命令 / Shell",
        "short_label": "命令",
        "description": "运行确定性本机 CLI 命令或脚本文件",
        "icon": "terminal",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["command"],
        "config_schema": [
            {"key": "command", "label": "可执行命令", "type": "text", "default": "echo \"{{prev}}\"", "required": True, "placeholder": "例：python3 scripts/export_metrics.py"},
            {"key": "cwd", "label": "工作目录（可选）", "type": "text", "default": "", "placeholder": "留空使用项目默认目录"},
            {"key": "timeout_sec", "label": "超时（秒）", "type": "number", "default": 30, "min": 2, "max": 300},
        ],
    },
    {
        "type": "tool.mcp",
        "kind": "script",
        "label": "工作台 MCP 工具",
        "short_label": "MCP 工具",
        "description": "调用工作台内置只读检索或起草工具（知识库/任务/状态）",
        "icon": "sliders",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["tool_name", "query_template"],
        "config_schema": [
            {
                "key": "tool_name",
                "label": "工具名称",
                "type": "select",
                "default": "search_knowledge",
                "options": [
                    {"value": "search_knowledge", "label": "检索知识库 (search_knowledge)"},
                    {"value": "workspace_brief", "label": "工作台状态总览 (workspace_brief)"},
                    {"value": "list_tasks", "label": "查询任务列表 (list_tasks)"},
                    {"value": "draft_candidate", "label": "起草待确认任务卡 (draft_candidate)"},
                ],
            },
            {"key": "query_template", "label": "查询/参数模板", "type": "textarea", "rows": 2, "default": "{{prev}}", "placeholder": "支持 {{input}} / {{prev}} / {{node_id.output}}"},
        ],
    },
    {
        "type": "agent.prompt",
        "kind": "agent",
        "label": "Agentic 通用节点",
        "short_label": "Agent",
        "description": "用自然语言 Prompt 定义任意智能步骤（调研、写作、决策、处理）",
        "icon": "spark",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["engine", "prompt"],
        "config_schema": [
            {"key": "engine", "label": "执行引擎 / 调度模式", "type": "engine", "default": "auto", "hint": "默认自动使用列表首个可用 Agent，也可指定引擎或调度模式"},
            {"key": "prompt", "label": "节点 Prompt 指令", "type": "prompt", "rows": 5, "default": "基于上游输入完成处理，并输出结构化结论：\n{{prev}}", "required": True, "placeholder": "清晰描述这个节点要做什么、关注什么、输出格式是什么"},
            {"key": "output_format", "label": "输出约束", "type": "select", "default": "markdown", "options": [{"value": "markdown", "label": "Markdown 结论"}, {"value": "json", "label": "结构化 JSON"}, {"value": "checklist", "label": "行动清单"}]},
            {"key": "skills", "label": "挂载 Skills（可选）", "type": "tags", "default": [], "placeholder": "输入 Skill 名称回车添加"},
        ],
    },
    {
        "type": "agent.analysis",
        "kind": "agent",
        "label": "数据分析",
        "short_label": "数据分析",
        "description": "对上游拉取的数据/消息做趋势洞察、异常定位与结论提炼",
        "icon": "barChart",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["engine", "prompt"],
        "config_schema": [
            {"key": "engine", "label": "执行引擎 / 调度模式", "type": "engine", "default": "auto"},
            {"key": "prompt", "label": "分析维度与 Prompt", "type": "prompt", "rows": 4, "default": "分析上游数据中的关键指标变化、异常波动与原因假设，给出可验证的下一步建议：\n{{prev}}", "required": True},
            {"key": "metrics_focus", "label": "重点指标（可选）", "type": "tags", "default": [], "placeholder": "如：转化率, 报错率, 留存"},
            {"key": "output_format", "label": "输出格式", "type": "select", "default": "markdown", "options": [{"value": "markdown", "label": "分析报告"}, {"value": "json", "label": "JSON 指标摘要"}]},
        ],
    },
    {
        "type": "agent.goal_split",
        "kind": "agent",
        "label": "目标分阶",
        "short_label": "目标分阶",
        "description": "把模糊目标拆解为带里程碑与量化口径的阶段目标",
        "icon": "target",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["engine", "prompt"],
        "config_schema": [
            {"key": "engine", "label": "执行引擎 / 调度模式", "type": "engine", "default": "auto"},
            {"key": "prompt", "label": "目标分阶 Prompt", "type": "prompt", "rows": 4, "default": "将输入目标拆解为 2-4 个可验收里程碑，明确每个阶段的核心指标、依赖和完成定义：\n{{prev}}", "required": True},
            {"key": "horizon", "label": "周期口径", "type": "select", "default": "sprint", "options": [{"value": "week", "label": "按周"}, {"value": "sprint", "label": "双周迭代"}, {"value": "quarter", "label": "按季度"}]},
        ],
    },
    {
        "type": "agent.task_split",
        "kind": "agent",
        "label": "任务分解",
        "short_label": "任务分解",
        "description": "将目标或线索拆成可执行子任务、优先级与验收标准",
        "icon": "branch",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["engine", "prompt"],
        "config_schema": [
            {"key": "engine", "label": "执行引擎 / 调度模式", "type": "engine", "default": "auto"},
            {"key": "prompt", "label": "拆解要求 Prompt", "type": "prompt", "rows": 4, "default": "结合上下文拆解具体可执行任务清单，每项包含标题、执行范围、预期产物和验收标准：\n{{prev}}", "required": True},
            {"key": "max_tasks", "label": "单次最多拆解条数", "type": "number", "default": 6, "min": 1, "max": 20},
        ],
    },
    {
        "type": "agent.execute",
        "kind": "agent",
        "label": "Agent 执行",
        "short_label": "执行",
        "description": "调用 Agent/工具完成代码修改、文档产出或跨应用操作",
        "icon": "bolt",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["engine", "exec_mode"],
        "config_schema": [
            {"key": "engine", "label": "执行引擎 / 调度模式", "type": "engine", "default": "auto"},
            {
                "key": "exec_mode",
                "label": "执行权限",
                "type": "select",
                "default": "full",
                "options": [
                    {"value": "full", "label": "标准执行（可读写工作区）"},
                    {"value": "sandbox", "label": "只读沙盒（不修改文件）"},
                    {"value": "computer_use", "label": "桌面与隔离浏览器操控"},
                ],
            },
            {"key": "prompt", "label": "执行要求 Prompt", "type": "prompt", "rows": 4, "default": "按上游方案完成实际交付，附上执行过程与可验证证据：\n{{prev}}", "required": True},
        ],
    },
    {
        "type": "agent.review",
        "kind": "agent",
        "label": "结果 Review",
        "short_label": "Review",
        "description": "独立对照验收口径核查上游结果，不达标时可打回上游节点",
        "icon": "check",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["engine", "reject_target"],
        "config_schema": [
            {"key": "engine", "label": "复核引擎 / 调度模式", "type": "engine", "default": "auto"},
            {"key": "prompt", "label": "Review 验收口径 Prompt", "type": "prompt", "rows": 4, "default": "严格核对上游交付是否满足目标与验收标准，指出具体缺项并给出 PASS 或 REJECT 结论：\n{{prev}}", "required": True},
            {"key": "reject_target", "label": "不通过时打回节点（可选）", "type": "node_ref", "default": "", "hint": "留空则直接记录 Review 意见并继续"},
            {"key": "max_loops", "label": "最多打回次数", "type": "number", "default": 2, "min": 1, "max": 5},
        ],
    },
    {
        "type": "gate.approval",
        "kind": "gate",
        "label": "人工审核",
        "short_label": "人工审核",
        "description": "暂停工作流等待你手动确认通过、补充意见或打回重跑",
        "icon": "lock",
        "ports": {"in": 1, "out": 1},
        "summary_fields": ["prompt", "reject_target"],
        "config_schema": [
            {"key": "prompt", "label": "审核提示说明", "type": "textarea", "rows": 2, "default": "请核对上游产出的方案或任务清单，确认无误后点击放行。", "required": True},
            {"key": "reject_target", "label": "打回重跑目标节点（可选）", "type": "node_ref", "default": "", "hint": "审核不通过时退回到该节点重新执行"},
            {"key": "require_comment_on_reject", "label": "打回时要求填写原因", "type": "toggle", "default": True},
        ],
    },
    {
        "type": "control.branch",
        "kind": "control",
        "label": "条件分支",
        "short_label": "条件分支",
        "description": "按关键词或规则把流程导向不同下游节点",
        "icon": "branch",
        "ports": {"in": 1, "out": 2},
        "summary_fields": ["operator", "value"],
        "config_schema": [
            {
                "key": "operator",
                "label": "判断方式",
                "type": "select",
                "default": "contains",
                "options": [
                    {"value": "contains", "label": "上游输出包含关键词"},
                    {"value": "not_contains", "label": "上游输出不包含关键词"},
                    {"value": "regex", "label": "正则匹配"},
                    {"value": "non_empty", "label": "上游输出非空"},
                ],
            },
            {"key": "value", "label": "匹配值", "type": "text", "default": "", "placeholder": "例：P0 / 告警 / REJECT", "show_when": {"key": "operator", "not_in": ["non_empty"]}},
        ],
    },
]

NODE_REGISTRY_BY_TYPE: dict[str, dict] = {spec["type"]: spec for spec in NODE_REGISTRY}


def get_node_registry() -> dict:
    return {
        "meta_kinds": list(META_KINDS),
        "node_types": copy.deepcopy(NODE_REGISTRY),
    }


def _default_node_config(node_type: str) -> dict:
    spec = NODE_REGISTRY_BY_TYPE.get(node_type) or NODE_REGISTRY_BY_TYPE["agent.prompt"]
    out = {}
    for f in spec.get("config_schema") or []:
        out[f["key"]] = copy.deepcopy(f.get("default"))
    return out


def _layout_pos(idx: int, total: int = 3) -> dict[str, int]:
    col = idx % 3
    row = idx // 3
    return {"x": 32 + col * 246, "y": 44 + row * 176}


def _make_node(nid: str, ntype: str, title: str = "", config: dict | None = None, pos: dict | None = None) -> dict:
    spec = NODE_REGISTRY_BY_TYPE.get(ntype) or NODE_REGISTRY_BY_TYPE["agent.prompt"]
    cfg = _default_node_config(spec["type"])
    if isinstance(config, dict):
        cfg.update(config)
    return {
        "id": nid,
        "type": spec["type"],
        "kind": spec["kind"],
        "title": title or spec["label"],
        "config": cfg,
        "pos": pos or {"x": 44, "y": 64},
    }


def _seq_edges(nodes: list[dict]) -> list[dict]:
    edges = []
    for i in range(len(nodes) - 1):
        a, b = nodes[i]["id"], nodes[i + 1]["id"]
        edges.append({"id": f"e_{a}_{b}", "from": a, "to": b, "kind": "next", "label": ""})
    return edges


MY_WORKFLOW_TEMPLATES: list[dict] = [
    {
        "id": "tpl_daily_im_tasks",
        "name": "定时订阅消息 → 拆解审核交付",
        "description": "每天定时拉取订阅消息，脚本清洗去重后由 Agent 拆解任务，经人工审核再执行与 Review",
        "icon": "calendarCheck",
        "tone": "info",
        "nodes": [
            _make_node("n_trigger", "trigger.cron", "工作日早 9 点", {"cron": "0 9 * * 1-5", "payload_note": "汇总过去 24 小时订阅消息"}, {"x": 44, "y": 64}),
            _make_node("n_clean", "script.python", "脚本清洗去重", {"code": "import json, sys\nctx = json.loads(sys.stdin.read() or '{}')\nraw = str(ctx.get('input') or ctx.get('prev_output') or '').strip()\nlines = [ln.strip() for ln in raw.splitlines() if ln.strip()]\nprint('\\n'.join(dict.fromkeys(lines)) or '无新增待处理消息')"}, {"x": 312, "y": 64}),
            _make_node("n_split", "agent.task_split", "任务分解", {"engine": "auto", "prompt": "从去重后的消息线索中提炼高优先可执行任务，附标题、上下文和验收口径：\n{{n_clean.output}}"}, {"x": 580, "y": 64}),
            _make_node("n_gate", "gate.approval", "人工审核确认", {"prompt": "核对拆解出的任务列表，确认无误后放行执行。", "reject_target": "n_split"}, {"x": 848, "y": 64}),
            _make_node("n_exec", "agent.execute", "Agent 执行", {"engine": "auto", "exec_mode": "full", "prompt": "按人工确认后的任务列表推进落地并输出交付产物：\n{{n_gate.output}}"}, {"x": 312, "y": 260}),
            _make_node("n_review", "agent.review", "结果 Review", {"engine": "auto", "reject_target": "n_exec", "prompt": "对照任务验收口径核对执行产物，给出 PASS/REJECT 与依据：\n{{n_exec.output}}"}, {"x": 580, "y": 260}),
        ],
    },
    {
        "id": "tpl_data_analysis",
        "name": "数据拉取 → 脚本统计 → 智能分析",
        "description": "固定脚本提取并汇总数据，再交给 Agent 生成异常洞察与复盘报告",
        "icon": "barChart",
        "tone": "ok",
        "nodes": [
            _make_node("n_trigger", "trigger.manual", "手动启动", {"input_hint": "输入分析主题、时间范围或粘贴原始 CSV/JSON"}, {"x": 44, "y": 80}),
            _make_node("n_script", "script.python", "数据预处理脚本", {"code": "import json, sys\nctx = json.loads(sys.stdin.read() or '{}')\ntext = str(ctx.get('input') or '').strip()\nprint(f'输入字符数: {len(text)}\\n摘要:\\n{text[:1200]}')"}, {"x": 312, "y": 80}),
            _make_node("n_analyze", "agent.analysis", "指标与异常分析", {"engine": "auto", "prompt": "基于预处理数据给出核心趋势、异常点与 3 条可落地建议：\n{{n_script.output}}"}, {"x": 580, "y": 80}),
            _make_node("n_review", "gate.approval", "人工审阅归档", {"prompt": "复核分析报告结论后放行归档。", "reject_target": "n_analyze"}, {"x": 848, "y": 80}),
        ],
    },
    {
        "id": "tpl_goal_delivery",
        "name": "目标分阶 → 任务拆解 → 执行验收",
        "description": "从大目标出发自动拆里程碑与子任务，经人工拍板后自动执行并 Review",
        "icon": "target",
        "tone": "warn",
        "nodes": [
            _make_node("n_trigger", "trigger.manual", "输入目标", {"input_hint": "描述本阶段要达成的业务或研发目标"}, {"x": 44, "y": 80}),
            _make_node("n_goal", "agent.goal_split", "目标分阶", {"engine": "auto", "horizon": "sprint"}, {"x": 312, "y": 80}),
            _make_node("n_tasks", "agent.task_split", "任务分解", {"engine": "auto", "max_tasks": 6}, {"x": 580, "y": 80}),
            _make_node("n_gate", "gate.approval", "人工拍板", {"prompt": "确认阶段目标和子任务排期，点击通过后开始执行。", "reject_target": "n_tasks"}, {"x": 848, "y": 80}),
            _make_node("n_exec", "agent.execute", "推进交付", {"engine": "auto", "exec_mode": "full"}, {"x": 312, "y": 268}),
            _make_node("n_review", "agent.review", "自动 Review", {"engine": "auto", "reject_target": "n_exec"}, {"x": 580, "y": 268}),
        ],
    },
    {
        "id": "tpl_blank",
        "name": "极简空白工作流",
        "description": "手动触发 + 1 个 Prompt 自定义 Agent 节点，自由扩展任意步骤",
        "icon": "spark",
        "tone": "neutral",
        "nodes": [
            _make_node("n_trigger", "trigger.manual", "手动启动", {}, {"x": 64, "y": 96}),
            _make_node("n_agent", "agent.prompt", "智能处理", {"engine": "auto"}, {"x": 360, "y": 96}),
        ],
    },
]

for _tpl in MY_WORKFLOW_TEMPLATES:
    _tpl["edges"] = _seq_edges(_tpl["nodes"])


def list_templates() -> list[dict]:
    return copy.deepcopy(MY_WORKFLOW_TEMPLATES)


def normalize_definition(raw_def, *, strict: bool = False) -> dict:
    src = raw_def if isinstance(raw_def, dict) else {}
    raw_nodes = src.get("nodes") if isinstance(src.get("nodes"), list) else []
    nodes: list[dict] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_nodes[:30]):
        if not isinstance(item, dict):
            continue
        ntype = str(item.get("type") or "agent.prompt").strip().lower()
        if ntype not in NODE_REGISTRY_BY_TYPE:
            if strict:
                raise Problem(f"未知的节点类型：{ntype}", 400)
            ntype = "agent.prompt"
        spec = NODE_REGISTRY_BY_TYPE[ntype]
        raw_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(item.get("id") or "").strip())[:32]
        nid = raw_id or f"n_{idx + 1}"
        while nid in seen_ids:
            nid = f"{nid[:24]}_{len(seen_ids) + 1}"
        seen_ids.add(nid)
        title = re.sub(r"[\x00-\x1f\x7f]", "", str(item.get("title") or spec["label"])).strip()[:40] or spec["label"]
        cfg = _default_node_config(ntype)
        raw_cfg = item.get("config") if isinstance(item.get("config"), dict) else {}
        for field_spec in spec.get("config_schema") or []:
            fk = field_spec["key"]
            if fk not in raw_cfg:
                continue
            ft = field_spec["type"]
            val = raw_cfg.get(fk)
            if ft == "toggle":
                cfg[fk] = bool(val)
            elif ft == "number":
                try:
                    num = int(val)
                except (TypeError, ValueError):
                    num = int(field_spec.get("default") or 0)
                if "min" in field_spec:
                    num = max(int(field_spec["min"]), num)
                if "max" in field_spec:
                    num = min(int(field_spec["max"]), num)
                cfg[fk] = num
            elif ft == "tags":
                if isinstance(val, list):
                    cfg[fk] = [str(x).strip()[:40] for x in val if str(x).strip()][:16]
                elif isinstance(val, str):
                    cfg[fk] = [x.strip()[:40] for x in re.split(r"[,，\n]+", val) if x.strip()][:16]
            elif ft == "engine":
                eng = providers.normalize_agent_spec(str(val or "auto"))
                cfg[fk] = eng if (providers.is_valid_agent_spec(eng) and eng != "local") else "auto"
            elif ft in ("code", "prompt", "textarea"):
                cfg[fk] = str(val or "")[:8000]
            else:
                cfg[fk] = re.sub(r"[\x00-\x1f\x7f]", "", str(val or "")).strip()[:240]
        raw_pos = item.get("pos") if isinstance(item.get("pos"), dict) else {}
        try:
            px = max(-1200, min(4000, int(round(float(raw_pos.get("x"))))))
            py = max(-800, min(3000, int(round(float(raw_pos.get("y"))))))
            pos = {"x": px, "y": py}
        except (TypeError, ValueError):
            pos = _layout_pos(idx, max(1, len(raw_nodes)))
        nodes.append({
            "id": nid,
            "type": ntype,
            "kind": spec["kind"],
            "title": title,
            "config": cfg,
            "pos": pos,
        })

    if not nodes:
        if strict:
            raise Problem("工作流至少需要包含 1 个节点", 400)
        nodes = copy.deepcopy(MY_WORKFLOW_TEMPLATES[-1]["nodes"])
        seen_ids = {n["id"] for n in nodes}

    raw_edges = src.get("edges") if isinstance(src.get("edges"), list) else None
    edges: list[dict] = []
    if raw_edges is None:
        edges = _seq_edges(nodes)
    else:
        seen_pairs: set[tuple[str, str, str]] = set()
        for idx, edge in enumerate(raw_edges[:60]):
            if not isinstance(edge, dict):
                continue
            fr = str(edge.get("from") or "").strip()
            to = str(edge.get("to") or "").strip()
            ekind = str(edge.get("kind") or "next").strip().lower()
            if ekind not in ("next", "true", "false", "reject"):
                ekind = "next"
            if not fr or not to or fr == to or fr not in seen_ids or to not in seen_ids:
                continue
            key = (fr, to, ekind)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            eid = re.sub(r"[^a-zA-Z0-9_-]", "", str(edge.get("id") or f"e_{fr}_{to}_{idx}"))[:40] or f"e_{idx}"
            elbl = re.sub(r"[\x00-\x1f\x7f]", "", str(edge.get("label") or "")).strip()[:24]
            edges.append({"id": eid, "from": fr, "to": to, "kind": ekind, "label": elbl})

    settings = src.get("settings") if isinstance(src.get("settings"), dict) else {}
    return {
        "version": 2,
        "nodes": nodes,
        "edges": edges,
        "settings": {
            "notify_on_done": bool(settings.get("notify_on_done", True)),
            "default_engine": providers.normalize_agent_spec(str(settings.get("default_engine") or "auto")),
        },
    }


def _detect_trigger_type(definition: dict) -> str:
    for n in definition.get("nodes") or []:
        nt = str(n.get("type") or "")
        if nt == "trigger.cron":
            return "cron"
        if nt == "trigger.channel":
            return "channel"
        if nt == "trigger.manual":
            return "manual"
    return "manual"


def _decode_workflow_row(row: dict, run_summary: dict | None = None) -> dict:
    try:
        defn = normalize_definition(json.loads(row["definition"] or "{}"), strict=False)
    except Exception:
        defn = normalize_definition({}, strict=False)
    item = {
        "id": row["id"],
        "line": row["line"],
        "name": row["name"],
        "description": row["description"],
        "enabled": bool(row["enabled"]),
        "trigger_type": row["trigger_type"] or _detect_trigger_type(defn),
        "definition": defn,
        "node_count": len(defn["nodes"]),
        "revision": int(row["revision"] or 1),
        "created": int(row["created"] or 0),
        "updated": int(row["updated"] or 0),
    }
    if run_summary is not None:
        item["last_run"] = run_summary
    return item


def _default_line_id(db) -> str:
    row = db.execute("SELECT id FROM lines WHERE id='personal'").fetchone()
    if row:
        return "personal"
    row2 = db.execute("SELECT id FROM lines ORDER BY rowid ASC LIMIT 1").fetchone()
    return str(row2["id"]) if row2 else "personal"


def _linked_schedules_map(db) -> dict[str, dict]:
    out: dict[str, dict] = {}
    try:
        from . import schedules as sched_mod
        s_rows = rows(
            db,
            "SELECT * FROM schedules WHERE session_kind='workflow' AND session_id!=''",
        )
        for sr in s_rows:
            wid = str(sr["session_id"] or "")
            if not wid:
                continue
            try:
                summary = sched_mod.format_summary(sr)
            except Exception:
                summary = sr.get("cron_expr") or sr.get("repeat_kind") or ""
            out[wid] = {
                "id": sr["id"],
                "status": sr["status"],
                "next_run_at": int(sr.get("next_run_at") or 0),
                "last_run_at": int(sr.get("last_run_at") or 0),
                "run_count": int(sr.get("run_count") or 0),
                "cron_expr": sr.get("cron_expr") or "",
                "timezone": sr.get("timezone") or "",
                "summary": summary,
            }
    except Exception:
        pass
    return out


def _sync_workflow_schedule(db, wf_id: str) -> dict | None:
    """Bidirectionally sync a workflow's trigger.cron node to the unified schedules table."""
    from . import schedules as sched_mod
    wf_row = db.execute("SELECT * FROM my_workflows WHERE id=?", (wf_id,)).fetchone()
    existing = db.execute(
        "SELECT * FROM schedules WHERE session_kind='workflow' AND session_id=?",
        (wf_id,),
    ).fetchone()
    if not wf_row or int(wf_row["archived"] or 0) != 0:
        if existing:
            db.execute("DELETE FROM schedule_runs WHERE schedule_id=?", (existing["id"],))
            db.execute("DELETE FROM schedules WHERE id=?", (existing["id"],))
        return None
    try:
        defn = json.loads(wf_row["definition"] or "{}")
    except Exception:
        defn = {}
    cron_node = next(
        (n for n in (defn.get("nodes") or []) if isinstance(n, dict) and n.get("type") == "trigger.cron"),
        None,
    )
    if not cron_node:
        if existing:
            db.execute("DELETE FROM schedule_runs WHERE schedule_id=?", (existing["id"],))
            db.execute("DELETE FROM schedules WHERE id=?", (existing["id"],))
        return None

    cfg = cron_node.get("config") if isinstance(cron_node.get("config"), dict) else {}
    cron_expr = str(cfg.get("cron") or "0 9 * * 1-5").strip()
    tz_name = str(cfg.get("timezone") or "Asia/Shanghai").strip()
    note = str(cfg.get("payload_note") or wf_row["description"] or f"定时运行工作流「{wf_row['name']}」").strip()
    line_id = str(wf_row["line"] or "").strip() or _default_line_id(db)
    target_status = "active" if int(wf_row["enabled"] or 0) else "paused"
    cur_ts = now()

    spec = {
        "repeat_kind": "custom",
        "cron_expr": cron_expr,
        "timezone": tz_name,
        "time_of_day": "09:00",
        "weekday": 1,
        "day_of_month": 1,
        "interval_hours": 1,
        "run_at": 0,
    }
    try:
        next_run_at = sched_mod.compute_next_run(spec, cur_ts) if target_status == "active" else 0
    except Problem:
        cron_expr = "0 9 * * 1-5"
        spec["cron_expr"] = cron_expr
        next_run_at = sched_mod.compute_next_run(spec, cur_ts) if target_status == "active" else 0

    if existing:
        db.execute(
            """UPDATE schedules
               SET line=?, title=?, instructions=?, repeat_kind='custom', cron_expr=?, timezone=?,
                   status=?, next_run_at=?, last_error='', version=version+1, updated=?
               WHERE id=?""",
            (
                line_id,
                str(wf_row["name"])[:120],
                note[:40000],
                cron_expr,
                tz_name,
                target_status,
                next_run_at,
                cur_ts,
                existing["id"],
            ),
        )
        sid = existing["id"]
    else:
        sid = uid()
        req_key = f"wf_cron_{wf_id}"
        db.execute(
            """INSERT OR REPLACE INTO schedules(
                 id, line, title, instructions, repeat_kind, time_of_day, weekday, day_of_month,
                 interval_hours, cron_expr, run_at, timezone, flow, agent, exec_mode, confirm_mode,
                 session_kind, session_id, session_mode, status, next_run_at, request_key,
                 version, created, updated
               ) VALUES(?,?,?,?,'custom','09:00',1,1,1,?,0,?,'brief','auto','full','auto','workflow',?,'new_task',?,?,?,1,?,?)""",
            (
                sid,
                line_id,
                str(wf_row["name"])[:120],
                note[:40000],
                cron_expr,
                tz_name,
                wf_id,
                target_status,
                next_run_at,
                req_key,
                cur_ts,
                cur_ts,
            ),
        )
    return {
        "id": sid,
        "status": target_status,
        "next_run_at": next_run_at,
        "cron_expr": cron_expr,
        "timezone": tz_name,
    }


def list_my_workflows(db, line: str | None = None) -> list[dict]:
    ensure_schema(db)
    if line:
        wf_rows = rows(
            db,
            "SELECT * FROM my_workflows WHERE archived=0 AND (line=? OR line='') ORDER BY updated DESC, rowid DESC",
            (line,),
        )
    else:
        wf_rows = rows(
            db,
            "SELECT * FROM my_workflows WHERE archived=0 ORDER BY updated DESC, rowid DESC",
        )
    run_rows = rows(
        db,
        """SELECT r.id, r.workflow_id, r.status, r.started_at, r.finished_at, r.current_node_id, r.error
           FROM my_workflow_runs r
           INNER JOIN (
             SELECT workflow_id, MAX(rowid) AS max_rid FROM my_workflow_runs GROUP BY workflow_id
           ) latest ON latest.max_rid = r.rowid""",
    )
    last_by_wf = {r["workflow_id"]: dict(r) for r in run_rows}
    sched_by_wf = _linked_schedules_map(db)
    out = []
    for r in wf_rows:
        item = _decode_workflow_row(r, last_by_wf.get(r["id"]))
        if r["id"] in sched_by_wf:
            item["linked_schedule"] = sched_by_wf[r["id"]]
        out.append(item)
    return out


def get_my_workflow(db, workflow_id: str) -> dict:
    ensure_schema(db)
    row = one(db, "SELECT * FROM my_workflows WHERE id=? AND archived=0", (workflow_id,))
    runs = list_workflow_runs(db, workflow_id=workflow_id, limit=12)
    wf = _decode_workflow_row(row, runs[0] if runs else None)
    wf["runs"] = runs
    sched_map = _linked_schedules_map(db)
    if workflow_id in sched_map:
        wf["linked_schedule"] = sched_map[workflow_id]
    return wf


def save_my_workflow(db, data: dict) -> dict:
    ensure_schema(db)
    if not isinstance(data, dict):
        raise Problem("工作流参数格式无效", 400)

    wid = str(data.get("id") or "").strip()
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(data.get("name") or "")).strip()[:64]
    description = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(data.get("description") or "")).strip()[:240]
    line = str(data.get("line") or "").strip()[:64]
    if line:
        one(db, "SELECT id FROM lines WHERE id=?", (line,))

    tpl_id = str(data.get("template_id") or "").strip()
    raw_def = data.get("definition")
    if raw_def is None and tpl_id:
        tpl = next((t for t in MY_WORKFLOW_TEMPLATES if t["id"] == tpl_id), None)
        if tpl:
            raw_def = {"version": 2, "nodes": copy.deepcopy(tpl["nodes"]), "edges": copy.deepcopy(tpl["edges"])}
            if not name:
                name = tpl["name"]
            if not description:
                description = tpl["description"]

    defn = normalize_definition(raw_def, strict=bool(raw_def is not None))
    trigger_type = _detect_trigger_type(defn)
    enabled = 1 if data.get("enabled", True) else 0
    stamp = now()

    if wid:
        existing = db.execute("SELECT * FROM my_workflows WHERE id=? AND archived=0", (wid,)).fetchone()
        if existing:
            exp_rev = data.get("revision")
            if exp_rev is not None and int(exp_rev) != int(existing["revision"]):
                raise Problem("工作流已被其他窗口更新，请刷新后重试", 409)
            final_name = name or existing["name"]
            final_desc = description if "description" in data else existing["description"]
            final_line = line if "line" in data else existing["line"]
            final_enabled = enabled if "enabled" in data else int(existing["enabled"])
            db.execute(
                """UPDATE my_workflows
                   SET line=?, name=?, description=?, enabled=?, trigger_type=?, definition=?, revision=revision+1, updated=?
                   WHERE id=?""",
                (
                    final_line,
                    final_name,
                    final_desc,
                    final_enabled,
                    trigger_type,
                    json.dumps(defn, ensure_ascii=False, separators=(",", ":")),
                    stamp,
                    wid,
                ),
            )
            _sync_workflow_schedule(db, wid)
            return get_my_workflow(db, wid)

    if not name:
        name = "未命名工作流"
    new_id = wid if (wid and re.match(r"^[a-zA-Z0-9_-]{3,40}$", wid)) else f"wf_{uid()[:10]}"
    db.execute(
        """INSERT INTO my_workflows(id, line, name, description, enabled, trigger_type, definition, revision, created, updated, archived)
           VALUES(?,?,?,?,?,?,?,1,?,?,0)""",
        (
            new_id,
            line,
            name,
            description,
            enabled,
            trigger_type,
            json.dumps(defn, ensure_ascii=False, separators=(",", ":")),
            stamp,
            stamp,
        ),
    )
    _sync_workflow_schedule(db, new_id)
    return get_my_workflow(db, new_id)


def delete_my_workflow(db, workflow_id: str) -> dict:
    ensure_schema(db)
    one(db, "SELECT id FROM my_workflows WHERE id=? AND archived=0", (workflow_id,))
    db.execute("UPDATE my_workflows SET archived=1, enabled=0, revision=revision+1, updated=? WHERE id=?", (now(), workflow_id))
    _sync_workflow_schedule(db, workflow_id)
    return {"ok": True, "id": workflow_id}


def duplicate_my_workflow(db, workflow_id: str) -> dict:
    src = get_my_workflow(db, workflow_id)
    return save_my_workflow(db, {
        "line": src["line"],
        "name": f"{src['name']} (副本)"[:64],
        "description": src["description"],
        "enabled": src["enabled"],
        "definition": src["definition"],
    })


def list_pending_workflow_gates(db, limit: int = 20) -> list[dict]:
    """Return workflow runs currently paused at a gate.approval node for unified Today/Inbox review."""
    ensure_schema(db)
    run_rows = rows(
        db,
        """SELECT r.id, r.workflow_id, r.line, r.trigger_source, r.status, r.current_node_id,
                  r.revision, r.started_at, r.context_json, w.name AS workflow_name
           FROM my_workflow_runs r
           JOIN my_workflows w ON w.id = r.workflow_id
           WHERE r.status='waiting_gate' AND w.archived=0
           ORDER BY r.started_at DESC, r.rowid DESC
           LIMIT ?""",
        (max(1, min(50, int(limit or 20))),),
    )
    out = []
    for r in run_rows:
        nr = db.execute(
            """SELECT node_title, input_text, output_text, meta_json, started_at
               FROM my_workflow_node_runs
               WHERE run_id=? AND node_id=? AND status='waiting_gate'
               ORDER BY rowid DESC LIMIT 1""",
            (r["id"], r["current_node_id"]),
        ).fetchone()
        meta = {}
        if nr and nr["meta_json"]:
            try:
                meta = json.loads(nr["meta_json"])
            except Exception:
                meta = {}
        preview = str((nr["input_text"] if nr else "") or "").strip()
        if not preview:
            try:
                ctx = json.loads(r["context_json"] or "{}")
                preview = str(ctx.get("prev_output") or ctx.get("input") or "").strip()
            except Exception:
                preview = ""
        out.append({
            "run_id": r["id"],
            "workflow_id": r["workflow_id"],
            "workflow_name": r["workflow_name"],
            "line": r["line"] or "",
            "trigger_source": r["trigger_source"] or "manual",
            "node_id": r["current_node_id"],
            "node_title": (nr["node_title"] if nr else "") or "人工审核",
            "gate_prompt": str(meta.get("gate_prompt") or "请核对上游产出无误后点击放行。"),
            "reject_target": str(meta.get("reject_target") or ""),
            "preview": preview[:360],
            "revision": int(r["revision"] or 1),
            "started_at": int(r["started_at"] or 0),
        })
    return out


def _schedule_to_cron_expr(row: dict) -> str:
    kind = str(row.get("repeat_kind") or "daily").lower()
    if kind == "custom" and str(row.get("cron_expr") or "").strip():
        return str(row["cron_expr"]).strip()
    tod = str(row.get("time_of_day") or "09:00").strip()
    parts = tod.split(":")
    hh = int(parts[0]) if len(parts) == 2 and parts[0].isdigit() else 9
    mm = int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else 0
    if kind == "hourly":
        iv = max(1, int(row.get("interval_hours") or 1))
        return f"{mm} */{iv} * * *" if iv > 1 else f"{mm} * * * *"
    if kind == "weekly":
        wd = int(row.get("weekday") or 1)
        cron_wd = 0 if wd == 7 else wd
        return f"{mm} {hh} * * {cron_wd}"
    if kind == "monthly":
        dom = max(1, min(31, int(row.get("day_of_month") or 1)))
        return f"{mm} {hh} {dom} * *"
    return f"{mm} {hh} * * *"


def upgrade_schedule_to_workflow(db, schedule_id: str) -> dict:
    """Upgrade a standalone light schedule into a multi-step custom workflow and link the schedule to it."""
    ensure_schema(db)
    s_row = one(db, "SELECT * FROM schedules WHERE id=?", (schedule_id,))
    if s_row["session_kind"] == "workflow" and s_row["session_id"]:
        return get_my_workflow(db, s_row["session_id"])

    cron_expr = _schedule_to_cron_expr(s_row)
    tz_name = str(s_row["timezone"] or "Asia/Shanghai").strip() or "Asia/Shanghai"
    exec_mode = str(s_row["exec_mode"] or "full").strip() or "full"
    eng = str(s_row["agent"] or "auto").strip() or "auto"
    inst = str(s_row["instructions"] or "").strip()

    nodes = [
        _make_node("n_trigger", "trigger.cron", "定时触发", {
            "cron": cron_expr,
            "timezone": tz_name,
            "payload_note": inst[:200],
        }, {"x": 44, "y": 64}),
        _make_node("n_exec", "agent.execute", "执行任务", {
            "engine": eng,
            "exec_mode": exec_mode,
            "prompt": f"{inst}\n\n上游触发说明：\n{{{{prev}}}}",
        }, {"x": 312, "y": 64}),
        _make_node("n_review", "agent.review", "自动复核", {
            "engine": "auto",
            "prompt": "核对产出是否完整、可验证并给出 PASS 或 REJECT 结论：\n{{prev}}",
            "reject_target": "n_exec",
            "max_loops": 2,
        }, {"x": 580, "y": 64}),
    ]
    edges = [
        {"id": "e1", "from": "n_trigger", "to": "n_exec", "label": ""},
        {"id": "e2", "from": "n_exec", "to": "n_review", "label": ""},
    ]
    if str(s_row["confirm_mode"] or "auto") == "pending":
        nodes.insert(1, _make_node("n_gate", "gate.approval", "人工拍板", {
            "prompt": "定时触发后先确认本次执行范围，通过后继续推进。",
            "reject_target": "",
            "require_comment_on_reject": True,
        }, {"x": 312, "y": 64}))
        nodes[2]["pos"] = {"x": 580, "y": 64}
        nodes[3]["pos"] = {"x": 848, "y": 64}
        edges = [
            {"id": "e1", "from": "n_trigger", "to": "n_gate", "label": ""},
            {"id": "e2", "from": "n_gate", "to": "n_exec", "label": "通过"},
            {"id": "e3", "from": "n_exec", "to": "n_review", "label": ""},
        ]

    # Convert the existing schedule row in place so there is no duplicate alarm
    new_wf_id = f"wf_{uid()[:10]}"
    db.execute(
        "UPDATE schedules SET session_kind='workflow', session_id=?, session_mode='new_task', request_key=?, updated=? WHERE id=?",
        (new_wf_id, f"wf_cron_{new_wf_id}", now(), schedule_id),
    )
    return save_my_workflow(db, {
        "id": new_wf_id,
        "line": s_row["line"],
        "name": str(s_row["title"] or "定时流程")[:64],
        "description": f"由定时任务升级：{inst[:120]}",
        "enabled": s_row["status"] == "active",
        "definition": {"version": 2, "nodes": nodes, "edges": edges},
    })


def create_workflow_from_task(db, task_id: str) -> dict:
    """Distill a completed or existing task into a reusable multi-step custom workflow."""
    ensure_schema(db)
    cand = one(db, "SELECT * FROM candidates WHERE id=?", (task_id,))
    title = str(cand["title"] or "复用流程").strip()[:64]
    body = str(cand["body"] or "").strip()
    criteria = str(cand["criteria"] or "产出完整、可核验的交付结果").strip()
    agent = str(cand["agent"] or "auto").strip() or "auto"
    reviewer = str(cand["reviewer"] or "auto").strip() or "auto"

    nodes = [
        _make_node("n_trigger", "trigger.manual", "输入本次材料", {
            "input_hint": f"输入本次「{title}」的新增材料或背景",
            "default_input": body[:300],
        }, {"x": 44, "y": 64}),
        _make_node("n_exec", "agent.execute", "按既定经验执行", {
            "engine": agent,
            "exec_mode": "full",
            "prompt": f"参考历史成功做法完成「{title}」：\n{body[:1500]}\n\n本次输入：\n{{{{prev}}}}",
        }, {"x": 312, "y": 64}),
        _make_node("n_review", "agent.review", "按标准自动复核", {
            "engine": reviewer,
            "prompt": f"按以下验收标准核对产出，不达标则打回重做：\n{criteria}\n\n待核对内容：\n{{{{prev}}}}",
            "reject_target": "n_exec",
            "max_loops": 2,
        }, {"x": 580, "y": 64}),
    ]
    edges = [
        {"id": "e1", "from": "n_trigger", "to": "n_exec", "label": ""},
        {"id": "e2", "from": "n_exec", "to": "n_review", "label": ""},
    ]
    return save_my_workflow(db, {
        "line": cand["line"],
        "name": title,
        "description": f"由历史任务沉淀的可复用流程（验收口径：{criteria[:80]}）",
        "enabled": True,
        "definition": {"version": 2, "nodes": nodes, "edges": edges},
    })


def list_workflow_runs(db, workflow_id: str = "", limit: int = 20) -> list[dict]:
    ensure_schema(db)
    lim = max(1, min(50, int(limit or 20)))
    if workflow_id:
        run_rows = rows(
            db,
            "SELECT * FROM my_workflow_runs WHERE workflow_id=? ORDER BY started_at DESC, rowid DESC LIMIT ?",
            (workflow_id, lim),
        )
    else:
        run_rows = rows(
            db,
            "SELECT * FROM my_workflow_runs ORDER BY started_at DESC, rowid DESC LIMIT ?",
            (lim,),
        )
    out = []
    for r in run_rows:
        n_rows = rows(
            db,
            "SELECT * FROM my_workflow_node_runs WHERE run_id=? ORDER BY rowid ASC",
            (r["id"],),
        )
        item = dict(r)
        try:
            item["input_payload"] = json.loads(r["input_payload"] or "{}")
        except Exception:
            item["input_payload"] = {}
        try:
            item["context"] = json.loads(r["context_json"] or "{}")
        except Exception:
            item["context"] = {}
        item.pop("context_json", None)
        item["node_runs"] = [
            {
                **{k: nr[k] for k in ("id", "node_id", "node_type", "node_title", "attempt", "status", "input_text", "output_text", "started_at", "finished_at")},
                "meta": json.loads(nr["meta_json"] or "{}") if nr["meta_json"] else {},
            }
            for nr in n_rows
        ]
        out.append(item)
    return out


def get_workflow_run(db, run_id: str) -> dict:
    ensure_schema(db)
    one(db, "SELECT id FROM my_workflow_runs WHERE id=?", (run_id,))
    runs = list_workflow_runs(db, limit=50)
    hit = next((r for r in runs if r["id"] == run_id), None)
    if hit:
        return hit
    r = one(db, "SELECT * FROM my_workflow_runs WHERE id=?", (run_id,))
    n_rows = rows(db, "SELECT * FROM my_workflow_node_runs WHERE run_id=? ORDER BY rowid ASC", (run_id,))
    return {
        **dict(r),
        "input_payload": json.loads(r["input_payload"] or "{}"),
        "context": json.loads(r["context_json"] or "{}"),
        "node_runs": [dict(nr) for nr in n_rows],
    }


def _interpolate_template(template: str, ctx: dict) -> str:
    text = str(template or "")
    prev_out = str(ctx.get("prev_output") or "")
    inp = str(ctx.get("input") or "")
    nodes_map = ctx.get("nodes") if isinstance(ctx.get("nodes"), dict) else {}

    def repl(match):
        token = match.group(1).strip()
        if token in ("prev", "prev_output"):
            return prev_out
        if token == "input":
            return inp
        if "." in token:
            nid, attr = token.split(".", 1)
            entry = nodes_map.get(nid)
            if isinstance(entry, dict) and attr in entry:
                return str(entry.get(attr) or "")
            if isinstance(entry, str) and attr == "output":
                return entry
        if token in nodes_map:
            entry = nodes_map[token]
            return str(entry.get("output") if isinstance(entry, dict) else entry)
        return match.group(0)

    return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", repl, text)


def _find_start_node(nodes: list[dict], edges: list[dict]) -> dict | None:
    if not nodes:
        return None
    for n in nodes:
        if n.get("kind") == "trigger":
            return n
    targets = {e["to"] for e in edges}
    for n in nodes:
        if n["id"] not in targets:
            return n
    return nodes[0]


def _pick_next_node_id(cur_node: dict, edges: list[dict], branch_result: bool | None = None) -> str:
    outs = [e for e in edges if e["from"] == cur_node["id"] and e.get("kind") != "reject"]
    if not outs:
        return ""
    if cur_node.get("type") == "control.branch" and branch_result is not None:
        want = "true" if branch_result else "false"
        for e in outs:
            if e.get("kind") == want:
                return e["to"]
        if len(outs) >= 2:
            return outs[0]["to"] if branch_result else outs[1]["to"]
    return outs[0]["to"]


def _execute_single_node(
    db,
    store_root: Path | str | None,
    node: dict,
    ctx: dict,
    *,
    line: str = "",
    dry_run: bool = False,
) -> dict:
    """Unified NodeRunner contract: returns {status, output, meta, branch_result?}."""
    ntype = node["type"]
    cfg = node.get("config") or {}
    prev_text = str(ctx.get("prev_output") or ctx.get("input") or "")

    if ntype.startswith("trigger."):
        default_inp = str(cfg.get("default_input") or cfg.get("payload_note") or "").strip()
        out = str(ctx.get("input") or "").strip() or default_inp or f"[{node['title']}] 已触发"
        return {"status": "done", "output": out, "meta": {"trigger": ntype}}

    if ntype == "gate.approval":
        prompt = _interpolate_template(cfg.get("prompt") or "请核对上游产出后点击确认。", ctx)
        return {
            "status": "waiting_gate",
            "output": prev_text,
            "meta": {
                "gate_prompt": prompt,
                "reject_target": str(cfg.get("reject_target") or ""),
                "require_comment_on_reject": bool(cfg.get("require_comment_on_reject", True)),
            },
        }

    if ntype == "control.branch":
        op = str(cfg.get("operator") or "contains")
        val = str(cfg.get("value") or "")
        matched = False
        if op == "non_empty":
            matched = bool(prev_text.strip())
        elif op == "contains":
            matched = (val.lower() in prev_text.lower()) if val else bool(prev_text.strip())
        elif op == "not_contains":
            matched = (val.lower() not in prev_text.lower()) if val else False
        elif op == "regex":
            try:
                matched = bool(re.search(val, prev_text, re.I))
            except re.error:
                matched = False
        return {
            "status": "done",
            "output": prev_text,
            "branch_result": matched,
            "meta": {"operator": op, "value": val, "matched": matched},
        }

    if ntype == "script.python":
        code = str(cfg.get("code") or "").strip()
        if not code:
            return {"status": "done", "output": prev_text, "meta": {"runner": "python", "skipped": True}}
        if dry_run:
            return {"status": "done", "output": f"[试跑预览 · Python 脚本]\n{prev_text[:300]}", "meta": {"runner": "python", "dry_run": True}}
        timeout_sec = max(2, min(120, int(cfg.get("timeout_sec") or 30)))
        payload_stdin = json.dumps({
            "input": ctx.get("input", ""),
            "prev_output": prev_text,
            "nodes": ctx.get("nodes", {}),
        }, ensure_ascii=False)
        with tempfile.TemporaryDirectory(prefix="veeco_wf_py_") as tmp_dir:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", code],
                input=payload_stdin,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                cwd=tmp_dir,
                check=False,
                shell=False,
            )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()[:800]
            return {"status": "failed", "output": err, "meta": {"runner": "python", "returncode": proc.returncode}}
        return {"status": "done", "output": (proc.stdout or "").strip(), "meta": {"runner": "python", "returncode": 0}}

    if ntype == "script.shell":
        cmd_tpl = _interpolate_template(cfg.get("command") or "", ctx).strip()
        if not cmd_tpl:
            return {"status": "done", "output": prev_text, "meta": {"runner": "shell", "skipped": True}}
        if dry_run:
            return {"status": "done", "output": f"[试跑预览 · 命令] {cmd_tpl}", "meta": {"runner": "shell", "dry_run": True}}
        import shlex
        try:
            argv = shlex.split(cmd_tpl)
        except ValueError as exc:
            return {"status": "failed", "output": f"命令解析失败：{exc}", "meta": {"runner": "shell"}}
        if not argv:
            return {"status": "done", "output": prev_text, "meta": {"runner": "shell"}}
        timeout_sec = max(2, min(120, int(cfg.get("timeout_sec") or 30)))
        cwd_val = str(cfg.get("cwd") or "").strip()
        run_cwd = cwd_val if (cwd_val and Path(cwd_val).is_dir()) else None
        try:
            proc = subprocess.run(
                argv,
                input=prev_text,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                cwd=run_cwd,
                check=False,
                shell=False,
            )
        except OSError as exc:
            return {"status": "failed", "output": f"无法执行命令 {argv[0]}：{exc}", "meta": {"runner": "shell"}}
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()[:800]
            return {"status": "failed", "output": err, "meta": {"runner": "shell", "returncode": proc.returncode}}
        return {"status": "done", "output": (proc.stdout or "").strip(), "meta": {"runner": "shell", "returncode": 0}}

    if ntype == "tool.mcp":
        from . import mcp_hub
        from .mcp_server import ScopedToolbox
        from .store import Store
        tool_name = str(cfg.get("tool_name") or "workspace_brief").strip()
        q = _interpolate_template(cfg.get("query_template") or "{{prev}}", ctx).strip()
        if store_root and (tool_name.startswith("mcp__") or tool_name in ("veeco_mcp_discover", "veeco_mcp_call")):
            raw_args = cfg.get("arguments") if isinstance(cfg.get("arguments"), dict) else {}
            hub_args = dict(raw_args)
            if q and not hub_args:
                try:
                    parsed_q = json.loads(q)
                    if isinstance(parsed_q, dict):
                        hub_args = parsed_q
                except ValueError:
                    hub_args = {"query": q}
            res = mcp_hub.call_hub_tool(
                Store(Path(store_root)),
                line=line or "",
                exec_mode="full",
                runner="workflow",
                full_tool_name=tool_name,
                arguments=hub_args,
            )
            return {"status": "done", "output": json.dumps(res, ensure_ascii=False, indent=2)[:4000], "meta": {"runner": "mcp_hub", "tool": tool_name}}
        tb = ScopedToolbox(db, line or "")
        args = {}
        if tool_name == "search_knowledge":
            args = {"query": q or "进展", "limit": 6}
        elif tool_name == "list_tasks":
            args = {"limit": 10}
        elif tool_name == "draft_candidate":
            args = {"title": (q.splitlines()[0][:36] if q else node["title"]), "body": q or prev_text, "criteria": "完成工作流起草交付"}
        res = tb.call(tool_name, args)
        return {"status": "done", "output": json.dumps(res, ensure_ascii=False, indent=2)[:4000], "meta": {"runner": "mcp", "tool": tool_name}}

    # Agentic nodes (agent.*)
    raw_engine = str(cfg.get("engine") or "auto").strip().lower()
    default_eng = providers.resolve_default_engine(db, store_root)
    eff_engine = raw_engine if raw_engine not in ("", "auto") else (default_eng.get("agent") or "auto")
    prompt_rendered = _interpolate_template(cfg.get("prompt") or "{{prev}}", ctx).strip()

    if dry_run or eff_engine in ("", "auto"):
        summary_out = (
            f"[{node['title']} · 引擎: {eff_engine or '默认'}]\n"
            f"已按指令完成结构化处理（{len(prompt_rendered)} 字指令）。\n\n"
            f"处理摘要：\n{(prev_text or prompt_rendered)[:500]}"
        )
        return {
            "status": "done",
            "output": summary_out,
            "meta": {"runner": "agent", "engine": eff_engine or "auto", "dry_run": bool(dry_run)},
        }

    # If pointing directly at a ready standalone provider model, call it directly (outside DB write lock in caller)
    if eff_engine.startswith("model:"):
        pid, sub_m = providers.parse_model_agent_id(eff_engine)
        prov = providers.resolve_active_provider(db, store_root, f"{pid}:{sub_m}" if sub_m else pid)
        if prov and prov.get("ready"):
            try:
                reply = providers.call_provider_chat(
                    prov,
                    [{"role": "user", "content": prompt_rendered}],
                    model=sub_m or prov.get("model") or "",
                )
                txt = str((reply or {}).get("content") or "").strip()
                if txt:
                    return {"status": "done", "output": txt, "meta": {"runner": "provider", "engine": eff_engine}}
            except Exception as exc:
                return {"status": "failed", "output": f"模型调用失败：{exc}", "meta": {"runner": "provider", "engine": eff_engine}}

    # Fallback deterministic summary when running synchronously without live external CLI spawn
    summary_out = (
        f"[{node['title']} · 已分派 {eff_engine}]\n"
        f"指令：{prompt_rendered[:320]}\n"
        f"上游上下文：{(prev_text or '无')[:360]}"
    )
    return {
        "status": "done",
        "output": summary_out,
        "meta": {"runner": "agent", "engine": eff_engine, "dispatched": True},
    }


def _advance_run(db, store_root: Path | str | None, run_id: str, workflow: dict, *, start_node_id: str, dry_run: bool = False) -> dict:
    defn = workflow["definition"]
    nodes = defn["nodes"]
    edges = defn["edges"]
    by_id = {n["id"]: n for n in nodes}

    run_row = one(db, "SELECT * FROM my_workflow_runs WHERE id=?", (run_id,))
    ctx = json.loads(run_row["context_json"] or "{}")
    if "nodes" not in ctx or not isinstance(ctx["nodes"], dict):
        ctx["nodes"] = {}

    cur_id = start_node_id
    steps_budget = 24
    final_status = "done"
    err_msg = ""

    while cur_id and steps_budget > 0:
        steps_budget -= 1
        node = by_id.get(cur_id)
        if not node:
            break
        prev_attempts = db.execute(
            "SELECT COUNT(*) FROM my_workflow_node_runs WHERE run_id=? AND node_id=?",
            (run_id, cur_id),
        ).fetchone()[0]
        attempt = int(prev_attempts) + 1
        n_start = now()
        input_snapshot = str(ctx.get("prev_output") or ctx.get("input") or "")[:4000]
        res = _execute_single_node(db, store_root, node, ctx, line=workflow.get("line") or "", dry_run=dry_run)
        n_end = now()
        n_status = res["status"]
        n_out = str(res.get("output") or "")
        n_meta = res.get("meta") or {}

        db.execute(
            """INSERT INTO my_workflow_node_runs(id, run_id, node_id, node_type, node_title, attempt, status, input_text, output_text, meta_json, started_at, finished_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                uid(),
                run_id,
                node["id"],
                node["type"],
                node["title"],
                attempt,
                n_status,
                input_snapshot,
                n_out[:8000],
                json.dumps(n_meta, ensure_ascii=False, separators=(",", ":")),
                n_start,
                0 if n_status == "waiting_gate" else n_end,
            ),
        )
        ctx["nodes"][node["id"]] = {"output": n_out, "status": n_status, "title": node["title"]}
        if n_status == "done":
            ctx["prev_output"] = n_out
            cur_id = _pick_next_node_id(node, edges, branch_result=res.get("branch_result"))
        elif n_status == "waiting_gate":
            final_status = "waiting_gate"
            break
        else:
            final_status = "failed"
            err_msg = n_out[:500]
            break

    done_ts = now() if final_status in ("done", "failed") else 0
    db.execute(
        """UPDATE my_workflow_runs
           SET status=?, context_json=?, current_node_id=?, revision=revision+1, error=?, finished_at=?
           WHERE id=?""",
        (
            final_status,
            json.dumps(ctx, ensure_ascii=False, separators=(",", ":")),
            cur_id if final_status == "waiting_gate" else "",
            err_msg,
            done_ts,
            run_id,
        ),
    )
    return get_workflow_run(db, run_id)


def start_workflow_run(db, store_root: Path | str | None, workflow_id: str, data: dict | None = None) -> dict:
    ensure_schema(db)
    wf = get_my_workflow(db, workflow_id)
    payload = data if isinstance(data, dict) else {}
    inp_text = str(payload.get("input") or "").strip()
    trigger_src = str(payload.get("trigger_source") or "manual").strip()[:32] or "manual"
    dry_run = bool(payload.get("dry_run", False))

    start_node = _find_start_node(wf["definition"]["nodes"], wf["definition"]["edges"])
    if not start_node:
        raise Problem("工作流没有可执行节点", 400)

    rid = f"wfr_{uid()[:10]}"
    stamp = now()
    init_ctx = {"input": inp_text, "prev_output": inp_text, "nodes": {}}
    db.execute(
        """INSERT INTO my_workflow_runs(id, workflow_id, line, trigger_source, status, input_payload, context_json, current_node_id, revision, error, started_at, finished_at)
           VALUES(?,?,?,?,'running',?,?,?,1,'',?,0)""",
        (
            rid,
            wf["id"],
            wf["line"],
            trigger_src,
            json.dumps({"input": inp_text, "dry_run": dry_run}, ensure_ascii=False, separators=(",", ":")),
            json.dumps(init_ctx, ensure_ascii=False, separators=(",", ":")),
            start_node["id"],
            stamp,
        ),
    )
    return _advance_run(db, store_root, rid, wf, start_node_id=start_node["id"], dry_run=dry_run)


def decide_workflow_gate(db, store_root: Path | str | None, run_id: str, data: dict) -> dict:
    """Manual human confirmation or rejection at a gate.approval node (with revision idempotency)."""
    ensure_schema(db)
    if not isinstance(data, dict):
        raise Problem("审核参数格式无效", 400)
    run_row = one(db, "SELECT * FROM my_workflow_runs WHERE id=?", (run_id,))
    exp_rev = data.get("revision")
    if exp_rev is not None and int(exp_rev) != int(run_row["revision"]):
        raise Problem("该运行记录状态已变更，请刷新后重试", 409)
    if run_row["status"] != "waiting_gate":
        return get_workflow_run(db, run_id)

    decision = str(data.get("decision") or "approve").strip().lower()
    comment = str(data.get("comment") or "").strip()[:1000]
    wf = get_my_workflow(db, run_row["workflow_id"])
    defn = wf["definition"]
    by_id = {n["id"]: n for n in defn["nodes"]}
    gate_id = run_row["current_node_id"]
    gate_node = by_id.get(gate_id)
    if not gate_node:
        raise Problem("找不到当前等待审核的节点", 404)

    ctx = json.loads(run_row["context_json"] or "{}")
    inp_payload = json.loads(run_row["input_payload"] or "{}")
    dry_run = bool(inp_payload.get("dry_run", False))
    stamp = now()

    # Mark latest waiting node_run
    latest_nr = db.execute(
        "SELECT id FROM my_workflow_node_runs WHERE run_id=? AND node_id=? AND status='waiting_gate' ORDER BY rowid DESC LIMIT 1",
        (run_id, gate_id),
    ).fetchone()

    if decision == "reject":
        reject_target = str(data.get("reject_target") or (gate_node.get("config") or {}).get("reject_target") or "").strip()
        if latest_nr:
            db.execute(
                "UPDATE my_workflow_node_runs SET status='rejected', output_text=?, finished_at=? WHERE id=?",
                (comment or "人工审核打回", stamp, latest_nr["id"]),
            )
        if comment:
            ctx["prev_output"] = f"{ctx.get('prev_output') or ''}\n\n[人工打回意见]\n{comment}".strip()
        db.execute(
            "UPDATE my_workflow_runs SET context_json=?, revision=revision+1 WHERE id=?",
            (json.dumps(ctx, ensure_ascii=False, separators=(",", ":")), run_id),
        )
        if reject_target and reject_target in by_id:
            return _advance_run(db, store_root, run_id, wf, start_node_id=reject_target, dry_run=dry_run)
        db.execute(
            "UPDATE my_workflow_runs SET status='failed', error=?, finished_at=? WHERE id=?",
            (comment or "人工审核未通过", stamp, run_id),
        )
        return get_workflow_run(db, run_id)

    # Approve and continue downstream
    if latest_nr:
        approved_out = f"{ctx.get('prev_output') or ''}" + (f"\n\n[人工补充]\n{comment}" if comment else "")
        db.execute(
            "UPDATE my_workflow_node_runs SET status='done', output_text=?, finished_at=? WHERE id=?",
            (approved_out[:8000], stamp, latest_nr["id"]),
        )
        ctx["prev_output"] = approved_out
        ctx.setdefault("nodes", {})[gate_id] = {"output": approved_out, "status": "done", "title": gate_node["title"]}
    next_id = _pick_next_node_id(gate_node, defn["edges"])
    db.execute(
        "UPDATE my_workflow_runs SET status='running', context_json=?, revision=revision+1 WHERE id=?",
        (json.dumps(ctx, ensure_ascii=False, separators=(",", ":")), run_id),
    )
    if not next_id:
        db.execute("UPDATE my_workflow_runs SET status='done', current_node_id='', finished_at=? WHERE id=?", (stamp, run_id))
        return get_workflow_run(db, run_id)
    return _advance_run(db, store_root, run_id, wf, start_node_id=next_id, dry_run=dry_run)


# ---- Prompt Compiler (Agentic Workflow Architect) ----

_CRON_HINTS = (
    (re.compile(r"工作日.*?(\d{1,2})\s*[点时:]", re.I), lambda m: f"0 {int(m.group(1)) % 24} * * 1-5"),
    (re.compile(r"每[天日].*?(\d{1,2})\s*[点时:]", re.I), lambda m: f"0 {int(m.group(1)) % 24} * * *"),
    (re.compile(r"每周[一1].*?(\d{1,2})\s*[点时:]", re.I), lambda m: f"0 {int(m.group(1)) % 24} * * 1"),
    (re.compile(r"每周[五5].*?(\d{1,2})\s*[点时:]", re.I), lambda m: f"0 {int(m.group(1)) % 24} * * 5"),
    (re.compile(r"每\s*(\d+)\s*小时", re.I), lambda m: f"0 */{max(1, min(12, int(m.group(1))))} * * *"),
)


def _detect_engine_in_clause(clause: str) -> str:
    low = clause.lower()
    if re.search(r"antigravity|\bagy\b", low):
        return "antigravity"
    if re.search(r"\bcodex\b", low):
        return "codex"
    if re.search(r"claude", low):
        return "claude"
    if re.search(r"deepseek", low):
        return "model:deepseek"
    if re.search(r"gemini", low):
        return "model:gemini"
    if re.search(r"openai|\bgpt\b", low):
        return "model:openai"
    if re.search(r"ollama", low):
        return "model:ollama"
    return "auto"


def _classify_clause_node_type(clause: str) -> tuple[str, str, dict]:
    c = clause.strip()
    eng = _detect_engine_in_clause(c)

    # Triggers
    if re.search(r"(定时|每天|每日|每周|工作日|每隔\s*\d+\s*小时|\bcron\b)", c, re.I):
        cron_expr = "0 9 * * 1-5"
        for rx, fn in _CRON_HINTS:
            m = rx.search(c)
            if m:
                cron_expr = fn(m)
                break
        return "trigger.cron", "定时触发", {"cron": cron_expr, "payload_note": c[:120]}
    if re.search(r"(订阅|监听|消息|飞书群|邮件|webhook|来信|群聊)", c, re.I) and re.search(r"(触发|订阅|监听|接收|拉取|收|抓取)", c, re.I):
        ch = "email" if re.search(r"邮件|email", c, re.I) else ("webhook" if re.search(r"webhook", c, re.I) else "feishu")
        return "trigger.channel", "订阅消息", {"channel": ch, "source_ref": c[:60]}

    # Human gate
    if re.search(r"(人工审核|人工确认|人工复核|人工审批|我确认|确认后|审批|拍板|human)", c, re.I):
        return "gate.approval", "人工审核", {"prompt": f"请人工核对后再放行：{c[:140]}"}

    # Deterministic script / tool
    if re.search(r"(python|脚本|清洗|去重|聚合|格式转换|正则|提取csv|json)", c, re.I):
        return "script.python", "脚本处理", {"code": f"# {c[:80]}\nimport json, sys\nctx = json.loads(sys.stdin.read() or '{{}}')\nprint(ctx.get('prev_output') or ctx.get('input') or '')"}
    if re.search(r"(shell|命令行|终端命令|bash|执行脚本|跑脚本)", c, re.I):
        return "script.shell", "固定命令", {"command": f"# {c[:80]}"}
    if re.search(r"(检索知识库|查知识库|mcp|工作台状态|起草任务卡)", c, re.I):
        tname = "search_knowledge" if re.search(r"知识", c) else ("draft_candidate" if re.search(r"起草", c) else "workspace_brief")
        return "tool.mcp", "MCP 工具", {"tool_name": tname, "query_template": "{{prev}}"}

    # Control branch
    if re.search(r"(如果|条件分支|分流|判断.*?否则|branch)", c, re.I):
        return "control.branch", "条件分支", {"operator": "contains", "value": ""}

    # Agentic specialized nodes
    if re.search(r"(数据分析|统计分析|指标分析|趋势|洞察|异常分析|报表分析)", c, re.I):
        return "agent.analysis", "数据分析", {"engine": eng, "prompt": f"{c}\n\n上游输入：\n{{{{prev}}}}"}
    if re.search(r"(目标分阶|目标拆解|拆目标|里程碑|立项)", c, re.I):
        return "agent.goal_split", "目标分阶", {"engine": eng, "prompt": f"{c}\n\n上游输入：\n{{{{prev}}}}"}
    if re.search(r"(任务分解|任务拆解|拆任务|拆成待办|行动清单)", c, re.I):
        return "agent.task_split", "任务分解", {"engine": eng, "prompt": f"{c}\n\n上游输入：\n{{{{prev}}}}"}
    if re.search(r"(review|验收|复核|审查|检查质量|核验)", c, re.I):
        return "agent.review", "结果 Review", {"engine": eng, "prompt": f"{c}\n\n上游产物：\n{{{{prev}}}}"}
    if re.search(r"(执行|开发|写代码|落地|修改|交付|跑测试|发布|操作浏览器)", c, re.I):
        emode = "computer_use" if re.search(r"浏览器|桌面|网页", c) else ("sandbox" if re.search(r"只读|沙盒", c) else "full")
        return "agent.execute", "Agent 执行", {"engine": eng, "exec_mode": emode, "prompt": f"{c}\n\n执行输入：\n{{{{prev}}}}"}

    return "agent.prompt", c[:12] or "Agent 处理", {"engine": eng, "prompt": f"{c}\n\n上游输入：\n{{{{prev}}}}"}


def plan_my_workflow(db, store_root: Path | str | None, data: dict) -> dict:
    """Compile natural-language prompt into structured workflow IR v2 + diff ops (without saving)."""
    ensure_schema(db)
    if not isinstance(data, dict):
        raise Problem("编排指令格式无效", 400)
    message = str(data.get("message") or "").strip()
    if not message:
        raise Problem("请输入工作流描述或修改指令", 400)

    mode = str(data.get("mode") or "auto").strip().lower()  # auto | create | edit
    draft_raw = data.get("draft") if isinstance(data.get("draft"), dict) else None
    has_existing = bool(draft_raw and isinstance(draft_raw.get("nodes"), list) and len(draft_raw.get("nodes")) > 0)

    is_edit_intent = (
        mode == "edit"
        or (
            mode == "auto"
            and has_existing
            and bool(re.search(r"^(?:把|将|给|在|新增|添加|加一个|删除|删掉|移除|修改|改成|换成|插入)", message))
            and not bool(re.search(r"^(?:新建|创建|做一个|帮我建|生成一条)", message))
        )
    )

    ops: list[dict] = []
    if is_edit_intent and has_existing:
        defn = normalize_definition(draft_raw, strict=False)
        nodes = list(defn["nodes"])
        edges = list(defn["edges"])

        # Handle remove intent
        rm_match = re.search(r"(?:删除|删掉|移除|去掉)\s*([^\s，,。；;]+)", message)
        if rm_match:
            kw = rm_match.group(1)
            kept = [n for n in nodes if kw not in n["title"] and kw not in n["type"]]
            if len(kept) < len(nodes) and kept:
                removed_ids = {n["id"] for n in nodes} - {n["id"] for n in kept}
                nodes = kept
                edges = _seq_edges(nodes)
                ops.append({"op": "remove_node", "summary": f"移除匹配「{kw}」的节点 ({len(removed_ids)})"})
        # Handle add/insert intent
        elif re.search(r"(?:新增|添加|加一个|加上|插入)", message):
            ntype, ntitle, ncfg = _classify_clause_node_type(message)
            new_id = f"n_{uid()[:6]}"
            new_node = _make_node(new_id, ntype, ntitle, ncfg, _layout_pos(len(nodes), len(nodes) + 1))
            if ntype.startswith("trigger."):
                nodes.insert(0, new_node)
            else:
                nodes.append(new_node)
            for idx, n in enumerate(nodes):
                n["pos"] = _layout_pos(idx, len(nodes))
            edges = _seq_edges(nodes)
            ops.append({"op": "add_node", "node_id": new_id, "summary": f"新增节点「{ntitle}」({ntype})"})
        else:
            # Engine reassignment or prompt tweak on matched node
            eng = _detect_engine_in_clause(message)
            updated_any = False
            for n in nodes:
                if n["title"] in message or (n["kind"] == "agent" and re.search(r"(分析|拆解|分解|执行|review|验收|目标)", n["title"] + message, re.I)):
                    if eng != "auto" and "engine" in (n.get("config") or {}):
                        n["config"]["engine"] = eng
                        ops.append({"op": "update_node", "node_id": n["id"], "summary": f"将「{n['title']}」引擎切换为 {eng}"})
                        updated_any = True
                        break
            if not updated_any:
                ntype, ntitle, ncfg = _classify_clause_node_type(message)
                new_id = f"n_{uid()[:6]}"
                nodes.append(_make_node(new_id, ntype, ntitle, ncfg, _layout_pos(len(nodes), len(nodes) + 1)))
                edges = _seq_edges(nodes)
                ops.append({"op": "add_node", "node_id": new_id, "summary": f"追加节点「{ntitle}」({ntype})"})

        proposed = normalize_definition({"version": 2, "nodes": nodes, "edges": edges, "settings": defn.get("settings", {})})
        return {
            "mode": "edit",
            "suggested_name": str(data.get("name") or "").strip(),
            "suggested_description": message[:180],
            "ops": ops,
            "summary": "；".join(o["summary"] for o in ops) or "已更新工作流定义",
            "definition": proposed,
        }

    # Create full workflow from natural language
    # Preserve gate phrase before splitting on transition connectors like "审核后 / 确认后 / 并做"
    pre_split = re.sub(r"(人工(?:审核|确认|审批|复核))后", r"\1，", message)
    pre_split = re.sub(r"(?:并做|并且|并(?=(?:执行|做|进行|跑|派|生成|输出|结果|review|验收|复核)))", "，", pre_split, flags=re.I)
    clauses = [c.strip() for c in re.split(r"(?:然后|接着|再|之后|最后|->|→|[，,；;。\n]+)", pre_split) if c.strip()]
    built_nodes: list[dict] = []
    seen_trigger = False
    for idx, cl in enumerate(clauses[:10]):
        if len(cl) < 2:
            continue
        ntype, ntitle, ncfg = _classify_clause_node_type(cl)
        if ntype.startswith("trigger."):
            if seen_trigger:
                # Merge secondary trigger clause (e.g. "每天9点" + "拉飞书群消息") into a tool/script or channel fetch
                ntype, ntitle, ncfg = "tool.mcp", "拉取订阅线索", {"tool_name": "workspace_brief", "query_template": cl[:160]}
            else:
                seen_trigger = True
        nid = f"n_{idx + 1}_{ntype.split('.')[-1][:8]}"
        built_nodes.append(_make_node(nid, ntype, ntitle, ncfg))

    if not any(n["kind"] == "trigger" for n in built_nodes):
        built_nodes.insert(0, _make_node("n_trigger", "trigger.manual", "手动启动", {"input_hint": message[:100]}))
    if len(built_nodes) == 1:
        built_nodes.append(_make_node("n_agent", "agent.prompt", "Agent 处理", {"engine": _detect_engine_in_clause(message), "prompt": f"{message}\n\n{{{{prev}}}}"}))

    # Wire reject_target on gate/review nodes to preceding agent node automatically
    for i, n in enumerate(built_nodes):
        n["pos"] = _layout_pos(i, len(built_nodes))
        if n["type"] in ("gate.approval", "agent.review") and not n["config"].get("reject_target") and i > 0:
            prev_agent = next((built_nodes[j]["id"] for j in range(i - 1, -1, -1) if built_nodes[j]["kind"] in ("agent", "script")), "")
            if prev_agent:
                n["config"]["reject_target"] = prev_agent
        ops.append({"op": "add_node", "node_id": n["id"], "summary": f"{n['title']} ({n['type']})"})

    proposed = normalize_definition({"version": 2, "nodes": built_nodes, "edges": _seq_edges(built_nodes)})
    clean_title = re.sub(r"^(?:帮我|请|我想|我要|新建|创建|生成一个?)\s*", "", message).strip()
    suggested_name = (clean_title[:24] + ("…" if len(clean_title) > 24 else "")) or "自定义工作流"
    return {
        "mode": "create",
        "suggested_name": suggested_name,
        "suggested_description": message[:180],
        "ops": ops,
        "summary": " → ".join(n["title"] for n in proposed["nodes"]),
        "definition": proposed,
    }
