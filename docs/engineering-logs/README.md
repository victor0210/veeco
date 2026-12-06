# Veeco 工程记录碎片目录（`docs/engineering-logs/`）

为了支持多人与多 AI Agent 并行提交 PR 而不发生尾部合并冲突，所有新增的架构取舍、真实踩坑、恢复办法与验收证据均以独立文件沉淀至 `docs/engineering-logs/YYYY-MM/YYYYMMDD-<slug>.md`。

- **严禁**再向历史只读归档 [archive-2026-11-12.md](archive-2026-11-12.md) 追加内容。
- **强制脱敏**：本目录下所有新建碎片均纳入 `scripts/verify.sh` 的密钥与个人路径扫描（严禁出现真实 API Key、Token、配对码或 `/Users/<non-demo>/...` 路径）。

## 标准记录模板

```markdown
# <YYYY-MM-DD> · <简明标题>

- **适用版本 / 分支**：`v0.1.x` · `<type>/<scope>-<slug>`
- **涉及模块**：`workbench/...`、`static/...`、`scripts/...`

## 关键取舍

| 取舍 | 原因与影响 |
| --- | --- |
| ... | ... |

## 真实踩坑与恢复办法

| 观察 | 根因与防回归措施 |
| --- | --- |
| ... | ... |

## 验证证据

- **离线 / 自动化回归**：`bash scripts/verify.sh --ci`（注明通过数与耗时）
- **真机 / 常驻服务实测**（如有）：明确标注与离线回归的区别
```
