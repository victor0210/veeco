# Vixi 聊天路由层补齐多模态看图并移除单次图片数量上限

## 背景与改动

1. **移除路由层全部 18 处单次图片张数硬上限**（上游仍受 `uploads.py` `MAX_ATTACHMENTS = 12` 与前端 `CHAT_MAX_ATTACHMENTS = 12` 自然约束）：
   - `workbench/line_routing.py`：删除 `_MAX_OCR_IMAGES = 3`；移除 `resolve_attachment_image_paths`、`extract_image_ocr_text`、`_run_cli_line_routing`（`cli_runner_fn` / `antigravity` / `codex` / `claude`）、`_run_llm_line_routing` 缓存键 `img_sig` 与 API vision 的 `[:2]`/`[:3]` 限制；`_build_routing_prompts` 提示模型直接观察截图布局与高亮/红框等视觉标注。
   - `workbench/secretary_pulse.py`：移除 `_light_transport` 中 API、`antigravity`、`codex` 的 `[:3]` 切片，并完整保留 `feat/0.6.0-harness-v3` 新增的 `original_png=True` 原始 PNG 直传语义（覆盖 API、`antigravity`、`codex`、`claude`，补齐 0 字节与 `OSError` 防护）。
   - `workbench/harness.py`：移除 4 处 OCR 调用的 `[:3]` 切片（保留 `attachments[:3]` 仅用于 `text/*` 文本摘录，保留本地 OCR 用于归属核对与跨项目冲突门禁）。
   - `workbench/secretary_tools.py`：同步移除 `run_secretary_harness_turn` 中 `extract_image_ocr_text(img_paths[:3])` 的 `[:3]` 切片。

2. **补齐多模态看图与单一真源复用**：
   - `workbench/line_routing.py` 抽离 `_build_claude_stream_json_input`、`_parse_claude_stream_json_text(..., require_result=...)` 与 `_is_claude_effort_flag_rejected`，供 `line_routing`（`require_result=False`）与 `secretary_pulse`（`require_result=True`）共用。
   - `workbench/secretary_pulse.py` 的 `claude` CLI 分支带图时走 `stream-json` 原生多模态，严禁静默降级纯文本；`--effort` 重试仅在 `stdout` 无任何会话事件且 `stderr` 明确拒收 `--effort` 选项时触发一次；`antigravity` 复用 `_encode_image_raw_for_multimodal`（同步修复 0 字节校验与 `.gif` MIME）；支持视觉的四条通道（API `supports_vision=True` / `antigravity` / `codex` / `claude`）在缺图、0 字节或编码失败时统一 fail-closed 返回 `None`（非视觉 API 保持纯文本+OCR）；`cli_runner_fn` 按签名兼容透传 `image_paths`。
   - `workbench/harness.py` 在 `select → inspect_project` 恢复时通过 `pending_resumed_images` 补传恢复图片 1 次并同步 `audit["has_image"] = True`，不增加模型调用次数。

3. **多图预算与缓存护栏**：
   - `_prepare_image_path_for_cli` / `_encode_image_raw_for_multimodal` / `_encode_image_for_vision` 支持可选 `cache_dir`（复用 `prewarm_image_async` 预热的 `.img_cache`）与 `deadline` 透传，显式透传 `TimeoutError`（含 `sips` 触达 `deadline` 时的 `TimeoutExpired`）；`_resolve_routing_engine` 三处 API 返回字典（`provider_cfg` / `model:` / `deepseek`）同步补充 `store_root`，使 API 视觉路由实际命中 `.img_cache`。
   - `line_routing._run_cli_line_routing` 移除多图编码耗尽预算后的满预算超时重置，改用 `_rem_timeout(1.0)`；`extract_image_ocr_text` 改为单一共享 `ocr_deadline`（防 Apple Vision + Tesseract 串行叠加），且不缓存超时/跳过空结果。

## 局限与后续

- `gemini` CLI 与 `custom_cli` 仍为纯文本（`model:gemini:*` API 已支持视觉）；非 Bot 线程 `agent_core.run_provider_direct_turn` 不在本次范围。
- `max_bytes=220_000` 为 `sips` 触发阈值而非硬输出上限；非 macOS 无 `sips` 时单图上限 4MB（后续可另开任务补跨平台压缩与细分提示文案）。
