# Security Policy / 安全政策

[English](#english) · [简体中文](#简体中文)

---

## English

### Security Architecture & Boundaries

Veeco is designed as a **local-first** workbench with strict isolation boundaries:

- **Local Storage & Secrets**: Tasks, sessions, and audit logs are stored in a local SQLite database inside `.runtime/`. External MCP credentials and headers are stored separately in `0600` files (`mcp_secrets.json`) and never injected into model contexts or SQLite metadata.
- **Isolated Chrome Pool (`9301–9304`)**: Browser automation runs exclusively in dedicated isolated Chrome slots and never attaches to or reads cookies from your personal daily Chrome profile.
- **Human Confirmation Gate**: Agents operate with read-only / drafting capabilities until you explicitly click the confirmation button in the workbench or mobile companion. Text replies like "agree" or "confirm" in chat do not bypass button confirmation.
- **Org-Line Isolation**: Contexts, local working directories, knowledge sources, and credentials are isolated per org line by default.

### Reporting a Vulnerability

Please **do not** open public GitHub issues for security vulnerabilities, exposed credentials, or remote-access bypasses.

Instead, report privately via **GitHub Security Advisories**:
- `https://github.com/victor0210/veeco/security/advisories/new`

Please include:
1. Affected component (`workbench/server.py`, `remote_access.py`, `cf_tunnel.py`, `workbench/browser_pool.py`, desktop shell, etc.).
2. Clear reproduction steps or proof of concept.
3. Potential impact and suggested mitigation, if any.

We will acknowledge receipt and work with you on a coordinated fix before public disclosure.

---

## 简体中文

### 安全边界设计

Veeco 采用 **本地优先（Local-first）** 与强隔离设计：

- **本地数据与凭证隔离**：任务、会话与审计日志存于本地 `.runtime/` SQLite；外部 MCP 敏感头与环境变量拆分保存至 `0600` 权限文件（`mcp_secrets.json`），不写入 SQLite 也不注入模型上下文。
- **专属隔离浏览器池（`9301–9304`）**：自动化任务仅运行在独立 Chrome 槽位中，绝不触碰用户个人日常 Chrome 与 Cookie。
- **不可绕过的人工确认门控**：Agent 默认仅有只读/起草权限，新任务派工与关键外发必须由本人在工作台或手机端点击确认按钮；聊天文本回复「同意/确认」不会跳过按钮门控。
- **组织线隔离**：各业务线的上下文、目录、知识源与凭证默认严格隔离。

### 漏洞上报方式

如发现安全漏洞、越权访问或远程入口绕过风险，**请勿直接在公开 Issue 中披露**，请通过 GitHub 私有安全通告提交：

- `https://github.com/victor0210/veeco/security/advisories/new`

提交时请附带受影响模块、最小复现步骤及影响评估，我们会在公开披露前尽快响应并协同修复。
