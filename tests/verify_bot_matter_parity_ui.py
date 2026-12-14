"""Playwright E2E & visual verification for Bot Matter Page parity with Universal Agent Workbench."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, line_context, providers, secretary_prep, task_todolist
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_MATTER_PARITY_SHOTS", "/tmp/veeco-matter-parity-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)

SAMPLE_DELIVERY_MD = """是的，应该统一。当前截图中红框标注的麦克风选择器（触发胶囊 + 下拉选中项）与右侧分栏切换激活按钮确实使用了两套不同的紫色，根因是新建组件 `LiveMicrophoneSelect.vue` 用 `:deep(...)` 覆盖了通用基类 `LiveSelect.vue` 的品牌主题色 `#7b4dff`。

### 现状色值对比（截图与源码核对）

| 界面元素 | 现状色值 | 来源位置 | 问题 |
| --- | --- | --- | --- |
| 分栏切换按钮（激活态）<br>（右侧小红框） | 图标 `#7b4dff`<br>边框 `rgba(123, 77, 255, 0.4)`<br>背景 `#f5f2ff` | `LiveTranslationResultStage.vue` | 与全站主品牌色 `#7b4dff` 一致（见 `main.css`） |
| 通用下拉选中项（基类默认） | 文字 `#7b4dff`<br>背景 `rgba(123, 77, 255, 0.1)`<br>展开边框 `#7b4dff` | `LiveSelect.vue` / L720-L724 | 语言/音色选择器均沿用 `#7b4dff` |
| 麦克风下拉选中项<br>（左侧大红框：Default Microphone + ✓） | 文字/图标 `#5f3ac4`<br>背景 `#f2edff` | `LiveMicrophoneSelect.vue` | 硬编码暗紫 `#5f3ac4`，覆盖了基类的 `#7b4dff`，与右侧按钮色相/明度不一致 |
| 麦克风触发胶囊<br>（底部 Default Microphone ^） | 常态：底 `#faf8fe`、边 `#e8e3f2`、字 `#494259`<br>展开/悬停：底 `#f5f0ff`、边 `#d5c7f7`、字仍 `#494259` | `LiveMicrophoneSelect.vue` | 1. 常态自带淡紫底，而同排设置/语言按钮常态为 `#ffffff` + `#e6e2f2`<br>2. 展开态边框 `#d5c7f7` 偏淡且文字/图标未切至 `#7b4dff` |

### 统一建议

建议以 VMEG 主品牌色 `#7b4dff` 为准，将 `LiveMicrophoneSelect.vue` 与同排 `.lt-tool-circle` 及基类 `LiveSelect.vue` 对齐：

1. **下拉选中项（`.landing-select__option--selected`）**：移除 `#5f3ac4` / `#f2edff` 覆写，直接复用基类 `color: #7b4dff` + `background: rgba(123, 77, 255, 0.08)`（或 `#f5f2ff`），图标与勾选 `✓` 通过 `currentColor` 保持同色。
2. **底部触发胶囊（`.landing-select__trigger`）**：
   - 常态：与同排 `.lt-tool-circle` / `.lt-lang-pair-pill` 对齐，改为 `background: #ffffff; border-color: #e6e2f2;`。
   - 悬停/展开态（`:hover` / `[aria-expanded='true']`）：对齐 `.lt-tool-circle.is-active`，统一为 `border-color: rgba(123, 77, 255, 0.4); background: #f5f2ff;`。

```css
.landing-select__option--selected {
  color: #7b4dff;
  background: rgba(123, 77, 255, 0.08);
}
```

### 依据与验证事项

- **核查依据**：附件截图取色（下拉选中文字 `#5f3ac5` vs 分栏按钮图标 `#7b4dff`）及本地分支 `task/live-translation-landing` 源码。
- **待确认/验证**：本次仅做问题核查，未直接修改工作区代码；如需顺手统一样式并补充验证，直接回复即可。
"""


SAMPLE_DAG_DELIVERY_MD = """截图里的 **实时翻译支持 33 种目标语言，实时配音也支持 33 种**。两个 `Translate to` 下拉菜单的语言名单完全相同。

| 模式 | 可选源语言（Spoken language） | 可选目标语言（Translate to） |
|---|---:|---:|
| 实时字幕翻译 · 单向 | 60 种，另有自动检测 | **33 种** |
| 实时字幕翻译 · 双向 | 从同一份 33 种语言名单中选两种互译 | **33 种** |
| 实时配音 | 33 种，另有自动检测 | **33 种** |

**参考资料**。VMEG Dev 页 FAQ 写明单向翻译和配音均可选 33 种目标语言，代码里两个菜单也共用一份名单。Google 公布的 **70+** 是 Gemini 4 Live Translate 的模型覆盖。微软文档列的是实时语音转写的源语言。 [VMEG Dev 页面](https://dev.vmeg.ai/tools/live-translator/?lang=en) · [VMEG 语言名单](/tmp/demo/packages/vue-related/src/components/live-translation/liveTranslationCopy.ts:11) · [Google 官方语言表](https://aistudio.google.com/docs/live-api/live-translate#supported-languages) · [微软官方语言表](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe-2-streaming#language-support)

**验证**。12 月 9 日 05:30 EST，从本机用 Chromium 逐项核对了 Dev、本地页面和现有 Portal 静态构建，三处数量与名单一致。本轮仅核对菜单，未逐语种测试字幕和音频输出，未改代码。 [逐项核对记录](/tmp/demo/live-translate-language-verification.json) · [Portal 构建日志](/tmp/demo/scratch/r28-final-portal-build.log)
"""


def _assert_ui_invariants(page) -> None:
    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
      const cs = getComputedStyle(s);
      const r = s.getBoundingClientRect();
      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
    }).length""")
    assert bare_selects == 0, f"Found visible bare <select>: {bare_selects}"
    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1, f"Horizontal overflow: {overflow}px"
    align = page.evaluate("""() => {
      const stream = document.querySelector('#sessionScroll .session-stream') || document.querySelector('.bot-v4-stream-inner');
      const comp = document.querySelector('#sessionFollowupForm, #officeComposerForm') || document.querySelector('.bot-v4-composer-dock .composer-inner');
      if (!stream || !comp) return null;
      const sr = stream.getBoundingClientRect();
      const fr = comp.getBoundingClientRect();
      return { left: Math.abs(sr.left - fr.left), right: Math.abs(sr.right - fr.right) };
    }""")
    assert align is not None and align["left"] <= 1.5 and align["right"] <= 1.5, f"Alignment mismatch: {align}"


PROMPT = "vmeg-core live translation 这里的主题色是不是应该统一一下？麦克风下拉选中项和右侧分栏按钮的紫色看起来不一样。"


def _chat_styles(page, view: str) -> dict:
    """Measure the real Bot and embedded task views at identical breakpoints."""
    bot = view == "bot"
    bubble = ".bot-chat-msg.is-user .bot-user-bubble" if bot else "#sessionScroll .cf-user-pill"
    form = "#agentForm" if bot else "#sessionFollowupForm"
    stream = ".bot-v4-stream-inner" if bot else "#sessionScroll .session-stream"
    expect(page.locator(bubble).first).to_have_text(PROMPT)
    page.mouse.move(0, 0)
    styles = {}
    for mode, width, theme, skin in (
        ("light", 1440, "light", "auto"),
        ("dark", 1440, "dark", "auto"),
        ("compact", 1100, "light", "auto"),
        ("mobile", 390, "light", "auto"),
        ("mobile-dark", 390, "dark", "auto"),
        ("light-codex", 1440, "light", "codex"),
        ("codex", 1440, "dark", "codex"),
    ):
        page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
        page.evaluate("([theme, skin]) => {applyTheme(theme); applyBubbleSkin(skin); render()}", [theme, skin])
        page.locator(bubble).first.scroll_into_view_if_needed()
        page.locator(form + " textarea").blur()
        page.screenshot(path=str(OUT_DIR / f"{view}-{mode}.png"), animations="disabled")
        styles[mode] = page.evaluate("""([bubble, form, stream]) => {
          const pill = document.querySelector(bubble);
          const card = document.querySelector(form);
          const area = card.querySelector('textarea');
          const rect = card.getBoundingClientRect();
          const messages = document.querySelector(stream);
          const flow = messages.getBoundingClientRect();
          const properties = (el, keys) => {
            const cs = getComputedStyle(el);
            return Object.fromEntries(keys.map(k => [k, cs[k]]));
          };
          const text = ['fontSize', 'lineHeight', 'padding', 'color', 'overflowWrap', 'whiteSpace'];
          const box = ['backgroundColor', 'borderRadius', 'border', 'boxShadow', 'padding'];
          return {
            bubble: properties(pill, [...box, ...text, 'maxWidth', 'width', 'height']),
            attachments: properties(pill.parentElement, ['gap', 'alignItems']),
            spacing: pill.closest('.bot-chat-msg') ? getComputedStyle(pill.parentElement).marginBottom
                                                    : getComputedStyle(messages).rowGap,
            canvas: properties(messages.closest('.session-workspace, .bot-v4-main'), ['backgroundColor']),
            card: properties(card, [...box, 'gap', 'width', 'height']),
            input: properties(area, [...text, 'minHeight', 'maxHeight']),
            drift: Math.max(Math.abs(flow.left - rect.left), Math.abs(flow.right - rect.right),
                            Math.abs(pill.getBoundingClientRect().right - rect.right)),
          };
        }""", [bubble, form, stream])
        page.locator(form + " textarea").focus()
        styles[mode]["focus"] = page.locator(form).evaluate("""async card => {
          await Promise.all(card.getAnimations().map(a => a.finished));
          const cs = getComputedStyle(card);
          return [cs.backgroundColor, cs.borderColor, cs.boxShadow, getComputedStyle(card.querySelector('textarea')).outlineStyle];
        }""")
        page.locator(form + " textarea").blur()
        drift = styles[mode].pop("drift")
        assert drift <= 1.5, (view, mode, drift)
        _assert_ui_invariants(page)
    assert styles["light"]["bubble"]["backgroundColor"] == "rgb(13, 13, 13)", styles
    assert styles["light"]["bubble"]["color"] == "rgb(255, 255, 255)", styles
    assert styles["light-codex"] == styles["codex"], styles["light-codex"]
    assert styles["codex"]["canvas"]["backgroundColor"] == "rgb(24, 24, 24)"
    assert styles["codex"]["input"]["color"] == "rgb(248, 248, 250)"
    return styles


def run_verify() -> None:
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
    }):
        root = Path(tmp)
        proj_dir = root / "ChatGPT" / "vmeg-core"
        proj_dir.mkdir(parents=True)
        store = Store(root / "data")
        stamp = now()
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "antigravity") else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("matter-parity"), stamp + 1800))
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-core', 'vmeg-core')")
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "vmeg-core"}, local_desktop=True)
                line_context.save_line_context(db, {"line": "vmeg-core", "root_path": str(proj_dir), "name": "vmeg-core"})

                tid = create_candidate(db, {
                    "line": "vmeg-core",
                    "title": "vmeg-core live translation 这里的主题色是不是应该统一一下？",
                    "body": PROMPT,
                    "flow": "quick",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                })
                confirm(db, [{"id": tid, "version": 1}])
                db.execute("INSERT INTO events(task, kind, body, created) VALUES(?,?,?,?)", (tid, "start", "开始核查主题色源码与截图", stamp - 172))
                db.execute("INSERT INTO steps(task, stage, agent, output, created) VALUES(?,?,?,?,?)", (tid, 0, "antigravity", SAMPLE_DELIVERY_MD, stamp - 5))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid, SAMPLE_DELIVERY_MD, "", stamp - 5))
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 5, tid))
                task_todolist.save_todolist(db, tid, {
                    "mode": "shadow",
                    "source": "heuristic",
                    "brain_label": "调度大脑",
                    "items": [
                        {"id": "t1", "title": "核查截图色值与源码组件样式", "status": "done", "stage": 0},
                        {"id": "t2", "title": "对比基类 LiveSelect.vue 与子组件差异", "status": "done", "stage": 0},
                        {"id": "t3", "title": "整理色值对照表与统一建议", "status": "done", "stage": 0},
                    ],
                })
                db.execute(
                    "INSERT INTO task_turn_changes(id, task, line, round, repo_root, branch, base_head, after_head, files_count, added, removed, summary_json, created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"chg_{tid}_1", tid, "vmeg-core", 1, str(proj_dir), "task/live-translation-landing", "HEAD", "HEAD", 1, 8, 5,
                        json.dumps([
                            {"path": "src/components/LiveMicrophoneSelect.vue", "name": "LiveMicrophoneSelect.vue", "dir": "src/components", "status": "M", "added": 8, "removed": 5},
                        ], ensure_ascii=False),
                        stamp - 5, stamp - 5,
                    ),
                )
                bot_hub.record_task_in_bot_thread(db, task_id=tid, target_line="vmeg-core", confirmed=True, user_text=PROMPT, store_root=store.root)

                # Seed a 4-stage DAG task (live translation) to verify completed DAG node rich Markdown tables & links
                tid_dag = create_candidate(db, {
                    "line": "vmeg-core",
                    "title": "live translation",
                    "body": "核对实时翻译与实时配音目标语言菜单数量",
                    "flow": "build",
                    "agent": "codex",
                    "reviewer": "codex",
                })
                confirm(db, [{"id": tid_dag, "version": 1}])
                for st_idx in range(4):
                    db.execute(
                        "INSERT INTO steps(task, stage, agent, output, created) VALUES(?,?,?,?,?)",
                        (tid_dag, st_idx, "codex", SAMPLE_DAG_DELIVERY_MD, stamp - 20 + st_idx * 3),
                    )
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_dag, SAMPLE_DAG_DELIVERY_MD, "", stamp - 6))
                db.execute("UPDATE tasks SET status='done', stage=4, updated=? WHERE id=?", (stamp - 6, tid_dag))
                bot_hub.record_task_in_bot_thread(db, task_id=tid_dag, target_line="vmeg-core", confirmed=True, user_text="核对实时翻译语言菜单", store_root=store.root)
                secretary_prep.sync_matters_from_sources(db, store_root=store.root)

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_port}"
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    console_errs: list[str] = []
                    page.on("pageerror", lambda err: console_errs.append(str(err)))
                    page.goto(base + "/", wait_until="networkidle")
                    resp = page.request.post(f"{base}/api/pair", data={"code": "matter-parity", "device": "parity-pw"})
                    assert resp.ok, resp.status
                    page.reload(wait_until="networkidle")
                    page.wait_for_function("() => Boolean(data)")
                    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                    page.wait_for_function("() => botState.loaded")
                    chat_styles = _chat_styles(page, "bot")
                    single_row = page.locator(".bot-matter-row", has_text="vmeg-core live translation")
                    if single_row.count() == 0:
                        page.locator('[data-cmd="bottogglecompleted"]').first.click()
                        page.wait_for_timeout(150)
                    single_row.click()
                    page.wait_for_selector(".bot-v4-main.is-embedded-core #sessionScroll", timeout=10000)
                    page.wait_for_timeout(300)

                    task_styles = _chat_styles(page, "task")
                    for mode, parts in task_styles.items():
                        for part, expected in parts.items():
                            actual = chat_styles[mode][part]
                            assert actual == expected, (mode, part, actual, expected)

                    # 1. Verify universal workbench components & rich Markdown rendering inside fused Agent Core stream
                    body = page.locator("#sessionScroll .theater-msg-body.reading, #sessionScroll .cf-prose.reading").last
                    expect(body).to_be_visible()
                    metrics = page.evaluate("""() => {
                      const bodies = Array.from(document.querySelectorAll('#sessionScroll .theater-msg-body.reading, #sessionScroll .cf-prose.reading'));
                      const body = bodies[bodies.length - 1] || null;
                      const h4s = body ? body.querySelectorAll('h4.md-h3') : [];
                      const tbl = body ? body.querySelector('table.doc-table') : null;
                      const brsInTable = tbl ? tbl.querySelectorAll('br').length : 0;
                      const codeCards = body ? body.querySelectorAll('.md-code-card').length : 0;
                      const nestedUl = body ? body.querySelectorAll('ol li ul li').length : 0;
                      const rawHtmlTxt = body ? body.textContent || '' : '';
                      const fold = document.querySelector('#sessionScroll details.a2ui-worked-fold');
                      const userTurn = document.querySelector('#sessionScroll .cf-user-pill');
                      const footer = document.querySelector('#sessionScroll .session-answer-footer, #sessionScroll .cf-prior-footer, #sessionScroll .cf-agent-footer');
                      const chgCard = document.querySelector('#sessionScroll .cf-chg-card');
                      return {
                        h4Count: h4s.length,
                        hasTable: Boolean(tbl),
                        tableRows: tbl ? tbl.querySelectorAll('tbody tr').length : 0,
                        brsInTable,
                        codeCards,
                        nestedUl,
                        hasRawHashes: rawHtmlTxt.includes('### '),
                        hasRawBrText: rawHtmlTxt.includes('<br>'),
                        hasRawPipeSep: rawHtmlTxt.includes('| --- |'),
                        hasWorkedFold: Boolean(fold),
                        workedFoldOpen: Boolean(fold && fold.open),
                        hasUserTurn: Boolean(userTurn),
                        hasFooterCopy: Boolean(footer && footer.querySelector('[data-cmd="copy"], [data-cmd="copyturn"]')),
                        hasChgCard: Boolean(chgCard),
                      };
                    }""")
                    assert metrics["h4Count"] == 3, f"Expected 3 md-h3 headings: {metrics}"
                    assert metrics["hasTable"] and metrics["tableRows"] == 4, f"Expected 4-row doc-table: {metrics}"
                    assert metrics["brsInTable"] >= 6, f"Expected <br> linebreaks rendered inside table cells: {metrics}"
                    assert metrics["codeCards"] == 1, f"Expected syntax-highlighted code card: {metrics}"
                    assert metrics["nestedUl"] >= 2, f"Expected nested list inside ordered list: {metrics}"
                    assert not metrics["hasRawHashes"], f"Raw ### heading leaked: {metrics}"
                    assert not metrics["hasRawBrText"], f"Raw <br> text leaked: {metrics}"
                    assert not metrics["hasRawPipeSep"], f"Raw markdown table separator leaked: {metrics}"
                    assert metrics["hasUserTurn"], f"Expected universal user prompt bubble: {metrics}"
                    assert metrics["hasFooterCopy"], f"Expected universal copy footer: {metrics}"
                    assert metrics["hasChgCard"], f"Expected universal turn changes card: {metrics}"
                    _assert_ui_invariants(page)

                    # Screenshot 1: Dark/Codex desktop (top + delivery table)
                    page.screenshot(path=str(OUT_DIR / "matter_parity_dark_desktop.png"))

                    # Expand worked fold if present
                    if page.locator("#sessionScroll details.a2ui-worked-fold > summary").count() > 0:
                        page.locator("#sessionScroll details.a2ui-worked-fold > summary").first.click()
                        page.wait_for_timeout(180)
                        page.screenshot(path=str(OUT_DIR / "matter_parity_dark_worked_open.png"))
                        page.locator("#sessionScroll details.a2ui-worked-fold > summary").first.click()
                        page.wait_for_timeout(120)

                    # Screenshot 2: Light desktop
                    page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
                    page.wait_for_timeout(200)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "matter_parity_light_desktop.png"))

                    # Screenshot 3: Mobile 390x844
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                    page.wait_for_timeout(200)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "matter_parity_mobile_dark.png"))

                    # 2. Verify multi-stage DAG completed node renders GFM table, clickable web/file links & paragraph spacing
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                    page.wait_for_timeout(160)
                    page.locator(".bot-matter-row").filter(
                        has=page.locator(".bot-row-title", has_text=re.compile(r"^live translation$"))
                    ).first.click()
                    page.wait_for_selector("#sessionScroll table.doc-table, .bot-node-result-body table.doc-table", timeout=10000)
                    page.wait_for_timeout(250)
                    dag_metrics = page.evaluate("""() => {
                      const bodies = Array.from(document.querySelectorAll('#sessionScroll .theater-msg-body.reading, #sessionScroll .cf-prose.reading, .bot-node-result-body'));
                      const body = bodies[bodies.length - 1] || null;
                      const tbl = body ? body.querySelector('table.doc-table') : null;
                      const links = body ? Array.from(body.querySelectorAll('a.md-link')) : [];
                      const fileChips = body ? Array.from(body.querySelectorAll('button.md-file-ref')) : [];
                      const ps = body ? Array.from(body.querySelectorAll(':scope > p')) : [];
                      const pMargins = ps.map(p => parseFloat(getComputedStyle(p).marginTop) || 0);
                      const txt = body ? (body.textContent || '') : '';
                      return {
                        hasTable: Boolean(tbl),
                        tableRows: tbl ? tbl.querySelectorAll('tbody tr').length : 0,
                        rightAlignedHeaders: tbl ? tbl.querySelectorAll('th.col-right').length : 0,
                        webLinkCount: links.length,
                        webLinkHrefs: links.map(a => a.getAttribute('href') || ''),
                        fileChipCount: fileChips.length,
                        fileChipLocs: fileChips.map(b => b.querySelector('.md-file-ref-loc')?.textContent || ''),
                        pCount: ps.length,
                        pMargins,
                        hasRawPipeRow: txt.includes('| 模式 |') || txt.includes('|---|'),
                      };
                    }""")
                    assert dag_metrics["hasTable"] and dag_metrics["tableRows"] == 3, f"DAG table broken: {dag_metrics}"
                    assert dag_metrics["rightAlignedHeaders"] == 2, f"Expected 2 right-aligned columns: {dag_metrics}"
                    assert dag_metrics["webLinkCount"] == 3, f"Expected 3 clickable web links: {dag_metrics}"
                    assert all(h.startswith("https://") for h in dag_metrics["webLinkHrefs"]), f"Bad hrefs: {dag_metrics}"
                    assert dag_metrics["fileChipCount"] == 3, f"Expected 3 clickable file chips: {dag_metrics}"
                    assert ":11" in dag_metrics["fileChipLocs"], f"Expected :11 line number chip: {dag_metrics}"
                    assert not dag_metrics["hasRawPipeRow"], f"Raw pipe markdown leaked: {dag_metrics}"
                    assert dag_metrics["pCount"] >= 3 and dag_metrics["pMargins"][1] >= 12 and dag_metrics["pMargins"][2] >= 12, (
                        f"Expected >=12px paragraph spacing between blocks: {dag_metrics}"
                    )
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "dag_delivery_dark_desktop.png"))

                    page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
                    page.wait_for_timeout(200)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "dag_delivery_light_desktop.png"))

                    page.set_viewport_size({"width": 390, "height": 844})
                    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                    page.wait_for_timeout(200)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "dag_delivery_mobile_dark.png"))

                    assert not console_errs, f"Console/Page errors: {console_errs}"
                    browser.close()
            finally:
                srv.shutdown()
                srv.server_close()
    print("OK: matter_parity_ui verified ->", OUT_DIR)


if __name__ == "__main__":
    run_verify()
