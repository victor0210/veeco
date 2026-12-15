"""Playwright E2E + visual verification for compact above-composer Git branch bar & switcher."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import acp_client
from workbench.server import handler, mutate
from workbench.store import REVIEW_PHASES, Store, claim, confirm, create_candidate, digest, finish, now, one

OUT_DIR = Path(
    os.environ.get(
        "APLIOT_UI_SCREENSHOTS",
        "/tmp/veeco-branch-footbar-shots",
    )
)


def _assert_no_bare_selects(page) -> None:
    bad = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
        if (s.closest('.select-pill.is-custom-picker')) return false;
        const r = s.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    }).length""")
    assert bad == 0, f"Found {bad} bare <select> element(s)"


def _init_demo_repo(repo_dir: Path, wt_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)

    def git(*args):
        subprocess.run(["git", *args], cwd=str(repo_dir), check=True, capture_output=True, text=True)

    git("init", "-b", "master")
    git("config", "user.name", "Demo Dev")
    git("config", "user.email", "demo@example.com")
    (repo_dir / "README.md").write_text("# Demo Repo\n", encoding="utf-8")
    git("add", "README.md")
    git("commit", "-m", "chore: initial commit")
    git("checkout", "-b", "feat/ui-polish")
    (repo_dir / "notes.md").write_text("polish\n", encoding="utf-8")
    git("add", "notes.md")
    git("commit", "-m", "feat: polish ui")
    git("checkout", "-b", "dev/pc")
    (repo_dir / "app.py").write_text("print('ok')\n", encoding="utf-8")
    git("add", "app.py")
    git("commit", "-m", "feat: add app")
    git("worktree", "add", "-b", "fix/other-wt", str(wt_dir))
    # Leave a clean untracked file so dirty marker `*` shows without blocking switch
    (repo_dir / "scratch.tmp").write_text("wip\n", encoding="utf-8")


def _complete_task(s: Store, tid: str, output: str, usage: dict) -> None:
    with s.tx() as db:
        confirm(db, [{"id": tid, "version": 1}])
    for _ in range(12):
        with s.tx() as db:
            row = one(db, "SELECT status FROM tasks WHERE id=?", (tid,))
            if row["status"] == "done":
                return
            job = claim(db, {"antigravity"})
            if not job:
                raise AssertionError(f"Failed to claim stage for task {tid}")
            is_rev = job.get("stage_role") == "review" or job.get("phase") in REVIEW_PHASES
            payload = {"output": output, "model": "gemini-4-neon-high", "usage": usage}
            if is_rev:
                payload["pass"] = True
                payload["need_input"] = False
            finish(db, job, payload)
    raise AssertionError(f"Task {tid} did not complete in 12 steps")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-branch-ui-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        repo_dir = Path(folder) / "demo-repo"
        wt_dir = Path(folder) / "wt-other"
        _init_demo_repo(repo_dir, wt_dir)

        unborn_dir = Path(folder) / "unborn-repo"
        unborn_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-b", "master"], cwd=str(unborn_dir), check=True, capture_output=True)
        (unborn_dir / ".pnpm-store").mkdir()
        (unborn_dir / ".pnpm-store" / "cache.bin").write_text("x\n", encoding="utf-8")
        (unborn_dir / "outputs").mkdir()
        for i in range(110):
            (unborn_dir / "outputs" / f"out_{i:03d}.txt").write_text("a\nb\n", encoding="utf-8")

        # Multi-repo worktree container workspace (unborn root + nested worktrees/, like vmeg-core)
        nested_ws = Path(folder) / "multi-wt-ws"
        nested_ws.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-b", "master"], cwd=str(nested_ws), check=True, capture_output=True)
        wt_web = nested_ws / "worktrees" / "pricing-prod-release" / "web-mono"
        wt_serv = nested_ws / "worktrees" / "quick-fix"
        wt_web.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "worktree", "add", "-b", "feat/pricing-prod", str(wt_web)], cwd=str(repo_dir), check=True, capture_output=True)
        subprocess.run(["git", "worktree", "add", "-b", "fix/quick-patch", str(wt_serv)], cwd=str(repo_dir), check=True, capture_output=True)
        (wt_web / "app.py").write_text("print('pricing ok')\nprint('line 2')\n", encoding="utf-8")
        import time as _t
        _now_t = _t.time()
        os.utime(wt_serv, (_now_t - 60, _now_t - 60))
        os.utime(wt_web, (_now_t, _now_t))

        # Non-git container workspace with nested worktree
        nongit_ws = Path(folder) / "nongit-ws"
        (nongit_ws / "worktrees").mkdir(parents=True)
        wt_ng = nongit_ws / "worktrees" / "sub-a"
        subprocess.run(["git", "worktree", "add", "-b", "feat/ng-only", str(wt_ng)], cwd=str(repo_dir), check=True, capture_output=True)

        s = Store(folder)
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "step": 2})),
            )
            proj = mutate(db, "/api/line", {
                "name": "apliot",
                "root_path": str(repo_dir),
                "git_mode": "direct",
            })
            lid = proj["id"]
            unborn_proj = mutate(db, "/api/line", {
                "name": "container-ws",
                "root_path": str(unborn_dir),
                "git_mode": "direct",
            })
            unborn_lid = unborn_proj["id"]
            nested_proj = mutate(db, "/api/line", {
                "name": "multi-wt-ws",
                "root_path": str(nested_ws),
                "git_mode": "direct",
            })
            nested_lid = nested_proj["id"]
            nongit_proj = mutate(db, "/api/line", {
                "name": "nongit-wt-ws",
                "root_path": str(nongit_ws),
                "git_mode": "direct",
            })
            nongit_lid = nongit_proj["id"]
            tid = create_candidate(db, {
                "line": lid,
                "title": "我希望把分支信息也加上，参考下baocode",
                "body": "修复前端交互并补充分支状态栏",
                "flow": "build",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "附真实构建验证与改动说明",
            })
            unborn_tid = create_candidate(db, {
                "line": unborn_lid,
                "title": "空仓库容器目录分支显示验证",
                "body": "改造容器目录代码并确认 0 提交仓库不把未跟踪输出目录统计为海量代码变更",
                "flow": "build",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "附真实构建验证与改动说明",
            })
            nested_tid = create_candidate(db, {
                "line": nested_lid,
                "title": "嵌套 Worktree 识别与切换验证",
                "body": "在 worktrees/ 多仓容器工作区修改代码并识别嵌套 Worktree 切换查看分支与 Diff",
                "flow": "build",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "附真实构建验证与改动说明",
            })
            noncode_nested_tid = create_candidate(db, {
                "line": nested_lid,
                "title": "YouTube 专项补量，继续向此前规划的 6 个方向寻找官网线索",
                "body": "优先直接找独立官网，垂直平台作为补充渠道，每个方向找 100 个",
                "flow": "research",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "完整回应",
            })
            noncode_repo_tid = create_candidate(db, {
                "line": lid,
                "title": "整理本周运营与客户沟通结论",
                "body": "汇总近期同步信息",
                "flow": "quick",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "",
            })
            nongit_build_tid = create_candidate(db, {
                "line": nongit_lid,
                "title": "非 Git 容器目录代码开发分支栏验证",
                "body": "修复子仓库脚本功能",
                "flow": "build",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "附真实构建验证与改动说明",
            })
            noncode_cand_id = create_candidate(db, {
                "line": nested_lid,
                "title": "待确认非代码调研任务",
                "body": "整理行业竞品动态",
                "flow": "research",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "完整回应",
            })
            code_cand_id = create_candidate(db, {
                "line": nested_lid,
                "title": "待确认代码开发任务",
                "body": "修改前端组件样式",
                "flow": "build",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "附真实构建验证与改动说明",
            })

        acp_u = acp_client._normalize_acp_usage(
            {
                "inputTokens": 24100,
                "outputTokens": 4000,
                "cachedReadTokens": 120000,
                "cachedWriteTokens": 0,
                "totalTokens": 148100,
            },
            context_tokens=28100,
            context_window=786000,
        )
        _complete_task(
            s,
            tid,
            "已在输入框底部接入 BaoCode 风格的 **Git 分支状态栏与快捷切换弹层**：\n\n- 左侧实时展示当前分支与未提交脏状态标记（如 `dev/pc*`），支持点击检索、切换或新建分支。\n- 右侧同步展示环形上下文占用进度条（如 `28.1K / 786K`）。",
            acp_u,
        )
        _complete_task(s, unborn_tid, "已完成容器目录健康检查。", acp_u)
        _complete_task(
            s,
            nested_tid,
            "已在眉栏自动识别工作区 `worktrees/` 下的嵌套 Worktree，点击分支按钮可检索并切换查看各 Worktree 分支与未提交变更。",
            acp_u,
        )
        _complete_task(
            s,
            noncode_nested_tid,
            "已汇总本轮 YouTube 官网线索方向与筛选标准，非代码任务默认不展示 Git 分支与 Worktree 状态栏。",
            acp_u,
        )
        _complete_task(s, noncode_repo_tid, "本周运营与客户沟通结论已整理完毕。", acp_u)
        _complete_task(s, nongit_build_tid, "已完成非 Git 容器目录子仓库代码验证。", acp_u)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, "branch-ui-code"))
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()

        errors: list[str] = []
        try:
            browser = p.chromium.launch(headless=True)

            def open_paired_page(width: int, height: int, code: str):
                with s.tx() as db:
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 300))
                ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2)
                pg = ctx.new_page()
                pg.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
                pg.on(
                    "console",
                    lambda msg: errors.append(f"console-err: {msg.text}")
                    if msg.type == "error" or "Content Security Policy" in msg.text
                    else None,
                )
                pg.goto(f"{base}/#pair={code}", wait_until="domcontentloaded")
                pg.locator(".bot-v4-shell, #officeCanvas, .agent-workspace, .mc-page").first.wait_for()
                return pg

            # 1. Desktop dark/Codex session view
            b = open_paired_page(1440, 900, "br-desk")
            b.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                document.documentElement.classList.add('skin-codex');
                document.body.classList.add('skin-codex');
                localStorage.setItem('apliot.theme.v1', 'dark');
                localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                await openSession('task', tid);
            }""", tid)
            b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").wait_for()
            b.wait_for_function("() => Boolean(document.querySelector('.ap-branch-btn .ap-branch-dirty'))")
            _assert_no_bare_selects(b)

            br_txt = b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").inner_text()
            ctx_txt = b.locator(".session-workspace .ap-chat-footbar .ap-footbar-ctx").inner_text()
            assert "dev/pc" in br_txt and "*" in br_txt, br_txt
            assert "28.1K / 786K" in ctx_txt, ctx_txt
            assert b.locator(".session-answer-footer .ap-ctx-pill").count() == 0, "Redundant message-footer context pill should be removed"

            # Verify live uncommitted diff badge appears right next to dev/pc* and opens Review drawer on click
            b.locator(".session-workspace .ap-branch-diff-btn:not([hidden])").wait_for()
            diff_txt = b.locator(".session-workspace .ap-branch-diff-btn").inner_text()
            assert "文件变更" in diff_txt and "+" in diff_txt, diff_txt
            b.locator(".session-workspace .ap-branch-diff-btn").click()
            b.locator("#ctxPaneReview .ctx-rev-wrap").wait_for()
            b.wait_for_timeout(140)
            rev_txt = b.locator("#ctxPaneReview").inner_text()
            assert "未提交变更" in rev_txt and "dev/pc" in rev_txt, rev_txt
            b.screenshot(path=str(OUT_DIR / "01b-branch-diff-review-dark.png"))
            # Close right panel before checking full-width alignment
            b.locator('#contextSidePanel [data-cmd="tbrightpanel"], #appTitlebar [data-cmd="tbrightpanel"]').first.click()
            b.wait_for_timeout(120)

            # Verify stream vs composer alignment remains <= 1.5px AND compact bar sits directly above composer, equal width
            geo = b.evaluate("""() => {
                const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
                const comp = document.querySelector('#sessionFollowupForm')?.getBoundingClientRect();
                const foot = document.querySelector('.session-workspace .session-composer .ap-chat-footbar')?.getBoundingClientRect();
                const br = document.querySelector('.session-workspace .ap-branch-btn')?.getBoundingClientRect();
                const ring = document.querySelector('.session-workspace .ap-footbar-ctx')?.getBoundingClientRect();
                return {
                    diffL: st && comp ? Math.abs(st.left - comp.left) : 999,
                    diffR: st && comp ? Math.abs(st.right - comp.right) : 999,
                    barAlignL: foot && comp ? Math.abs(foot.left - comp.left) : 999,
                    barAlignR: foot && comp ? Math.abs(foot.right - comp.right) : 999,
                    barAboveComp: Boolean(foot && comp && foot.bottom <= comp.top + 1),
                    barHeight: foot ? foot.height : 0,
                    brLeftOfRing: Boolean(br && ring && br.right < ring.left),
                };
            }""")
            assert geo["diffL"] <= 1.5 and geo["diffR"] <= 1.5, geo
            assert geo["barAlignL"] <= 1.5 and geo["barAlignR"] <= 1.5, geo
            assert geo["barAboveComp"] and 18 <= geo["barHeight"] <= 24 and geo["brLeftOfRing"], geo
            b.screenshot(path=str(OUT_DIR / "01-session-footbar-dark.png"))

            # 2. Open Git Branch Popover (dark) & verify branches + worktree lock + switch + create
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator("#apGitBranchPopover .ap-git-branch-row").first.wait_for()
            b.wait_for_timeout(140)
            pop_txt = b.locator("#apGitBranchPopover").inner_text()
            assert "dev/pc" in pop_txt and "feat/ui-polish" in pop_txt and "master" in pop_txt, pop_txt
            assert "worktree" in pop_txt, pop_txt
            assert b.locator('#apGitBranchPopover [data-git-switch="fix/other-wt"]').is_disabled()
            b.screenshot(path=str(OUT_DIR / "02-branch-popover-dark.png"))

            # Switch to feat/ui-polish via popover click
            with b.expect_response(lambda r: r.url.endswith("/api/line/git/checkout") and r.status == 200):
                b.locator('#apGitBranchPopover [data-git-switch="feat/ui-polish"]').click()
            b.locator("#apGitBranchPopover").wait_for(state="detached")
            b.wait_for_function("() => (document.querySelector('.ap-branch-btn .ap-branch-name')?.textContent || '').trim() === 'feat/ui-polish'")

            # Create new branch via search input + Enter
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator("#apGitBranchSearch").wait_for()
            b.locator("#apGitBranchSearch").fill("feat/quick-branch")
            b.locator('#apGitBranchPopover [data-git-create="feat/quick-branch"]').wait_for()
            with b.expect_response(lambda r: r.url.endswith("/api/line/git/checkout") and r.status == 200):
                b.locator("#apGitBranchSearch").press("Enter")
            b.locator("#apGitBranchPopover").wait_for(state="detached")
            b.wait_for_function("() => (document.querySelector('.ap-branch-btn .ap-branch-name')?.textContent || '').trim() === 'feat/quick-branch'")

            # Switch back to dev/pc for light screenshot
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator('#apGitBranchPopover [data-git-switch="dev/pc"]').wait_for()
            with b.expect_response(lambda r: r.url.endswith("/api/line/git/checkout") and r.status == 200):
                b.locator('#apGitBranchPopover [data-git-switch="dev/pc"]').click()
            b.locator("#apGitBranchPopover").wait_for(state="detached")
            b.wait_for_function("() => (document.querySelector('.ap-branch-btn .ap-branch-name')?.textContent || '').trim() === 'dev/pc'")

            # 3. Light theme session view + popover
            b.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'light');
                document.documentElement.classList.remove('skin-codex');
                document.body.classList.remove('skin-codex');
                localStorage.setItem('apliot.theme.v1', 'light');
                localStorage.setItem('apliot.bubbleSkin.v1', 'light');
                if (typeof render === 'function') render();
            }""")
            b.wait_for_timeout(150)
            b.screenshot(path=str(OUT_DIR / "03-session-footbar-light.png"))
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator("#apGitBranchPopover .ap-git-branch-row").first.wait_for()
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "04-branch-popover-light.png"))
            b.keyboard.press("Escape")
            b.locator("#apGitBranchPopover").wait_for(state="detached")

            # 4. Agent new-chat view merges branch trigger inline into .composer-context-bar above #agentForm
            b.evaluate("""(lid) => {
                line = lid;
                if (typeof makeDraftThread === 'function') activeThread = makeDraftThread(lid);
                sessionTarget = null;
                canvasTask = null;
                if (typeof leaveDetail === 'function') leaveDetail();
                page = 'agent';
                if (typeof render === 'function') render();
            }""", lid)
            b.locator(".agent-stage .composer-context-bar .ap-branch-btn.is-inline").wait_for()
            b.wait_for_timeout(120)
            ag_br = b.locator(".agent-stage .composer-context-bar .ap-branch-btn.is-inline").inner_text()
            assert "dev/pc" in ag_br and "*" in ag_br, ag_br
            ag_geo = b.evaluate("""() => {
                const br = document.querySelector('.agent-stage .composer-context-bar .ap-branch-btn.is-inline')?.getBoundingClientRect();
                const form = document.querySelector('#agentForm')?.getBoundingClientRect();
                const extraBar = document.querySelector('.agent-stage .ap-chat-footbar');
                return {
                    brAboveForm: Boolean(br && form && br.bottom <= form.top + 1),
                    hasExtraBar: Boolean(extraBar),
                };
            }""")
            assert ag_geo["brAboveForm"] and not ag_geo["hasExtraBar"], ag_geo
            b.screenshot(path=str(OUT_DIR / "05-agent-footbar-light.png"))

            # 5. Mobile 390x844 responsive check
            m = open_paired_page(390, 844, "br-mob")
            m.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                document.documentElement.classList.add('skin-codex');
                document.body.classList.add('skin-codex');
                await openSession('task', tid);
            }""", tid)
            m.locator(".session-workspace .session-composer .ap-chat-footbar .ap-branch-btn").wait_for()
            m.wait_for_function("() => Boolean(document.querySelector('.ap-branch-btn .ap-branch-dirty'))")
            mob_geo = m.evaluate("""() => {
                const foot = document.querySelector('.session-workspace .session-composer .ap-chat-footbar')?.getBoundingClientRect();
                const comp = document.querySelector('#sessionFollowupForm')?.getBoundingClientRect();
                return {
                    overflow: document.documentElement.scrollWidth > window.innerWidth,
                    barAboveComp: Boolean(foot && comp && foot.bottom <= comp.top + 1),
                };
            }""")
            assert not mob_geo["overflow"] and mob_geo["barAboveComp"], mob_geo
            assert m.locator(".session-answer-footer .ap-ctx-pill").count() == 0
            m.screenshot(path=str(OUT_DIR / "06-session-footbar-mobile-390.png"))

            # 6. Unborn (0-commit) container repo must show `共享工作区`, NO `未初始化`, NO `*`, NO bogus diff badge
            b.evaluate("""async (utid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                document.documentElement.classList.add('skin-codex');
                document.body.classList.add('skin-codex');
                await openSession('task', utid);
            }""", unborn_tid)
            b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").wait_for()
            b.wait_for_function(
                "() => (document.querySelector('.session-workspace .ap-branch-btn')?.textContent || '').includes('共享工作区')"
            )
            ub_txt = b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").inner_text()
            assert "master" in ub_txt and "共享工作区" in ub_txt and "未初始化" not in ub_txt and "*" not in ub_txt, ub_txt
            assert b.locator(".session-workspace .ap-branch-diff-btn:not([hidden])").count() == 0, "Unborn repo should hide bogus diff badge"
            b.locator(".session-workspace .ap-branch-btn").hover()
            b.locator("#apTooltip.is-open").wait_for()
            ub_tip_txt = b.locator("#apTooltip").inner_text()
            assert "共享工作区" in ub_tip_txt and "未启用独立 Worktree 隔离" in ub_tip_txt, ub_tip_txt
            b.screenshot(path=str(OUT_DIR / "07-unborn-repo-dark.png"))
            b.mouse.move(10, 10)
            b.locator("#apTooltip.is-open").wait_for(state="detached")

            # 7. Regression: 80-file Review panel must NOT squash .ctx-rev-file cards,
            #    and narrow split-view footbar with long branch + large diff + context ring must NOT overlap/clip.
            b.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                document.documentElement.classList.add('skin-codex');
                document.body.classList.add('skin-codex');
                await openSession('task', tid);
            }""", tid)
            b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").wait_for()
            b.evaluate("""(lid) => {
                const files = Array.from({length: 80}, (_, i) => ({
                    path: `src/module_${Math.floor(i / 10)}/component_${String(i + 1).padStart(2, '0')}.py`,
                    name: `component_${String(i + 1).padStart(2, '0')}.py`,
                    dir: `src/module_${Math.floor(i / 10)}`,
                    status: i % 3 === 0 ? 'A' : 'M',
                    added: 12 + (i % 7),
                    removed: i % 3 === 0 ? 0 : 4 + (i % 5),
                    binary: false,
                    truncated: false,
                    hunks: [{
                        gap_lines: i === 0 ? 0 : 12,
                        heading: `def handle_case_${i + 1}(ctx):`,
                        lines: [
                            {type: 'ctx', old_no: 10, new_no: 10, text: 'def handle_case(ctx):'},
                            {type: 'del', old_no: 11, new_no: null, text: '    return legacy_dispatch(ctx)'},
                            {type: 'add', old_no: null, new_no: 11, text: '    return unified_dispatch(ctx, strict=True)'},
                            {type: 'ctx', old_no: 12, new_no: 12, text: '    # done'},
                        ],
                    }],
                }));
                const collapsed = new Set(files.slice(5).map(f => f.path));
                if (typeof setCtxPanelOpen === 'function' && !isCtxPanelOpen()) setCtxPanelOpen(true);
                if (typeof renderContextSidePanel === 'function') renderContextSidePanel();
                if (typeof setCtxPanelMode === 'function') setCtxPanelMode('review');
                ctxReviewState = {
                    reqId: 'stress-80',
                    scope: 'working_tree',
                    taskId: '',
                    line: lid,
                    round: 'working_tree',
                    focusPath: '',
                    collapsedFiles: collapsed,
                    loading: false,
                    error: '',
                    data: {
                        ok: true,
                        scope: 'working_tree',
                        line: lid,
                        branch: 'fix/unified-cookie-recovery-delay',
                        selected_round: 'working_tree',
                        rounds: [],
                        files_count: 80,
                        added: 536,
                        removed: 644,
                        truncated: true,
                        files,
                    },
                };
                if (typeof refreshContextSideHead === 'function') refreshContextSideHead();
                renderCtxReviewPane();

                // Simulate long branch + behind sync + large diff count + context meter in split pane
                const brBtn = document.querySelector('.session-workspace .ap-branch-btn');
                const brName = brBtn?.querySelector('.ap-branch-name');
                if (brName) brName.textContent = 'fix/unified-cookie-recovery-delay';
                if (brBtn && !brBtn.querySelector('.ap-branch-sync')) {
                    const sync = document.createElement('span');
                    sync.className = 'ap-branch-sync';
                    sync.textContent = '↓577';
                    brBtn.insertBefore(sync, brBtn.querySelector('.ap-branch-caret'));
                }
                const diffBtn = document.querySelector('.session-workspace .ap-branch-diff-btn');
                if (diffBtn) {
                    diffBtn.hidden = false;
                    diffBtn.innerHTML = '<span class="ap-branch-diff-files">144 个文件变更</span><span class="cf-chg-add">+1206</span><span class="cf-chg-del">-644</span>';
                }
                const ctxTxt = document.querySelector('.session-workspace .ap-footbar-ctx-txt');
                if (ctxTxt) ctxTxt.textContent = '144K / 1M';
            }""", lid)
            b.wait_for_timeout(180)
            stress = b.evaluate("""() => {
                const rectsOverlap = (a, b) => !(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5);
                const scrollEl = document.querySelector('#ctxPaneReview .ctx-rev-scroll');
                const cards = Array.from(document.querySelectorAll('#ctxPaneReview .ctx-rev-file'));
                const cardHeights = cards.map(el => el.getBoundingClientRect().height);
                const headHeights = cards.map(el => el.querySelector('.ctx-rev-file-head')?.getBoundingClientRect().height || 0);
                const foot = document.querySelector('.session-workspace .session-composer .ap-chat-footbar')?.getBoundingClientRect();
                const br = document.querySelector('.session-workspace .ap-branch-btn')?.getBoundingClientRect();
                const diff = document.querySelector('.session-workspace .ap-branch-diff-btn')?.getBoundingClientRect();
                const ring = document.querySelector('.session-workspace .ap-footbar-right')?.getBoundingClientRect();
                return {
                    cardCount: cards.length,
                    minCardH: Math.min(...cardHeights),
                    minExpandedH: Math.min(...cardHeights.slice(0, 5)),
                    minHeadH: Math.min(...headHeights),
                    scrollHeight: scrollEl ? scrollEl.scrollHeight : 0,
                    clientHeight: scrollEl ? scrollEl.clientHeight : 0,
                    brDiffOverlap: Boolean(br && diff && rectsOverlap(br, diff)),
                    brRingOverlap: Boolean(br && ring && rectsOverlap(br, ring)),
                    diffRingOverlap: Boolean(diff && ring && rectsOverlap(diff, ring)),
                    diffOverflowR: Boolean(diff && foot && diff.right > foot.right + 1.5),
                    ringOverflowR: Boolean(ring && foot && ring.right > foot.right + 1.5),
                    footW: foot ? Math.round(foot.width) : 0,
                    footH: foot ? Math.round(foot.height) : 0,
                };
            }""")
            assert stress["cardCount"] == 80, stress
            assert stress["minCardH"] >= 26, f"Review file cards squashed: {stress}"
            assert stress["minExpandedH"] >= 70, f"Expanded diff cards squashed: {stress}"
            assert stress["minHeadH"] >= 24, f"Review file headers squashed: {stress}"
            assert stress["scrollHeight"] > stress["clientHeight"] * 2, f"Review list not scrollable: {stress}"
            assert not stress["brDiffOverlap"] and not stress["brRingOverlap"] and not stress["diffRingOverlap"], f"Footbar overlap: {stress}"
            assert not stress["diffOverflowR"] and not stress["ringOverflowR"], f"Footbar right overflow: {stress}"
            b.screenshot(path=str(OUT_DIR / "08-many-files-review-split-dark.png"))

            # Scroll halfway down the 80-file Review panel and verify sticky header + wide right panel (narrow center split ~410px) in light theme
            b.evaluate("""() => {
                const ws = document.getElementById('workspace');
                if (ws) {
                    ws.style.setProperty('--ap-ctx-w', '900px');
                    ws.style.setProperty('--ap-ctx-file-w', '900px');
                }
                const sc = document.querySelector('#ctxPaneReview .ctx-rev-scroll');
                if (sc) sc.scrollTop = 180;
                document.documentElement.setAttribute('data-theme', 'light');
                document.documentElement.classList.remove('skin-codex');
                document.body.classList.remove('skin-codex');
            }""")
            b.wait_for_timeout(150)
            narrow_split = b.evaluate("""() => {
                const rectsOverlap = (a, b) => !(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5);
                const foot = document.querySelector('.session-workspace .session-composer .ap-chat-footbar')?.getBoundingClientRect();
                const br = document.querySelector('.session-workspace .ap-branch-btn')?.getBoundingClientRect();
                const diff = document.querySelector('.session-workspace .ap-branch-diff-btn')?.getBoundingClientRect();
                const ring = document.querySelector('.session-workspace .ap-footbar-right')?.getBoundingClientRect();
                const sc = document.querySelector('#ctxPaneReview .ctx-rev-scroll')?.getBoundingClientRect();
                const head2 = document.querySelectorAll('#ctxPaneReview .ctx-rev-file-head')[1]?.getBoundingClientRect();
                const diffFiles = document.querySelector('.session-workspace .ap-branch-diff-files');
                return {
                    footW: foot ? Math.round(foot.width) : 0,
                    brDiffOverlap: Boolean(br && diff && rectsOverlap(br, diff)),
                    brRingOverlap: Boolean(br && ring && rectsOverlap(br, ring)),
                    diffRingOverlap: Boolean(diff && ring && rectsOverlap(diff, ring)),
                    diffOverflowR: Boolean(diff && foot && diff.right > foot.right + 1.5),
                    ringOverflowR: Boolean(ring && foot && ring.right > foot.right + 1.5),
                    diffFilesTruncated: Boolean(diffFiles && diffFiles.scrollWidth > diffFiles.clientWidth + 1),
                    stickyGap: sc && head2 ? Math.round(head2.top - sc.top) : 999,
                };
            }""")
            assert narrow_split["footW"] <= 430, f"Expected narrow split composer, got {narrow_split}"
            assert not narrow_split["brDiffOverlap"] and not narrow_split["brRingOverlap"] and not narrow_split["diffRingOverlap"], narrow_split
            assert not narrow_split["diffOverflowR"] and not narrow_split["ringOverflowR"], narrow_split
            assert not narrow_split["diffFilesTruncated"], f"Diff file count label should not truncate: {narrow_split}"
            assert abs(narrow_split["stickyGap"]) <= 2, f"Sticky header should lock flush at top of scrollport: {narrow_split}"
            b.screenshot(path=str(OUT_DIR / "09-many-files-review-split-light.png"))

            # Mobile 390x844 stress check: long branch + large diff + context ring + 80-file modal
            m.evaluate("""(lid) => {
                const brBtn = document.querySelector('.session-workspace .ap-branch-btn');
                const brName = brBtn?.querySelector('.ap-branch-name');
                if (brName) brName.textContent = 'fix/unified-cookie-recovery-delay';
                if (brBtn && !brBtn.querySelector('.ap-branch-sync')) {
                    const sync = document.createElement('span');
                    sync.className = 'ap-branch-sync';
                    sync.textContent = '↓577';
                    brBtn.insertBefore(sync, brBtn.querySelector('.ap-branch-caret'));
                }
                const diffBtn = document.querySelector('.session-workspace .ap-branch-diff-btn');
                if (diffBtn) {
                    diffBtn.hidden = false;
                    diffBtn.innerHTML = '<span class="ap-branch-diff-files">144 个文件变更</span><span class="cf-chg-add">+1206</span><span class="cf-chg-del">-644</span>';
                }
                const ctxTxt = document.querySelector('.session-workspace .ap-footbar-ctx-txt');
                if (ctxTxt) ctxTxt.textContent = '144K / 1M';
            }""", lid)
            m.wait_for_timeout(120)
            mob_stress = m.evaluate("""() => {
                const rectsOverlap = (a, b) => !(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5);
                const foot = document.querySelector('.session-workspace .session-composer .ap-chat-footbar')?.getBoundingClientRect();
                const br = document.querySelector('.session-workspace .ap-branch-btn')?.getBoundingClientRect();
                const diff = document.querySelector('.session-workspace .ap-branch-diff-btn')?.getBoundingClientRect();
                const ring = document.querySelector('.session-workspace .ap-footbar-right')?.getBoundingClientRect();
                return {
                    pageOverflow: document.documentElement.scrollWidth > window.innerWidth,
                    brDiffOverlap: Boolean(br && diff && rectsOverlap(br, diff)),
                    brRingOverlap: Boolean(br && ring && rectsOverlap(br, ring)),
                    diffRingOverlap: Boolean(diff && ring && rectsOverlap(diff, ring)),
                    diffOverflowR: Boolean(diff && foot && diff.right > foot.right + 1.5),
                    ringOverflowR: Boolean(ring && foot && ring.right > foot.right + 1.5),
                };
            }""")
            assert not mob_stress["pageOverflow"], mob_stress
            assert not mob_stress["brDiffOverlap"] and not mob_stress["brRingOverlap"] and not mob_stress["diffRingOverlap"], mob_stress
            assert not mob_stress["diffOverflowR"] and not mob_stress["ringOverflowR"], mob_stress
            m.screenshot(path=str(OUT_DIR / "10-long-footbar-mobile-390.png"))

            # Mobile 80-file Review modal check
            m.evaluate("""(lid) => {
                const files = Array.from({length: 80}, (_, i) => ({
                    path: `src/pkg/file_${String(i + 1).padStart(2, '0')}.py`,
                    name: `file_${String(i + 1).padStart(2, '0')}.py`,
                    dir: 'src/pkg',
                    status: 'M',
                    added: 10,
                    removed: 3,
                    binary: false,
                    truncated: false,
                    hunks: [{gap_lines: 0, heading: '', lines: [{type: 'add', old_no: null, new_no: 1, text: '+ok = True'}]}],
                }));
                ctxReviewState = {
                    reqId: 'mob-stress-80',
                    scope: 'working_tree',
                    taskId: '',
                    line: lid,
                    round: 'working_tree',
                    focusPath: '',
                    collapsedFiles: new Set(files.slice(5).map(f => f.path)),
                    loading: false,
                    error: '',
                    data: {ok: true, scope: 'working_tree', line: lid, branch: 'fix/unified-cookie-recovery-delay', selected_round: 'working_tree', rounds: [], files_count: 80, added: 800, removed: 240, truncated: true, files},
                };
                show('当前分支未提交变更', '<div id="ctxMobileReviewHost" class="ctx-rev-modal-host"></div>');
                modal.classList.add('rev-modal');
                renderCtxReviewPane();
            }""", lid)
            m.wait_for_timeout(150)
            mob_rev = m.evaluate("""() => {
                const scrollEl = document.querySelector('#ctxMobileReviewHost .ctx-rev-scroll');
                const cards = Array.from(document.querySelectorAll('#ctxMobileReviewHost .ctx-rev-file'));
                return {
                    count: cards.length,
                    minH: Math.min(...cards.map(c => c.getBoundingClientRect().height)),
                    scrollH: scrollEl ? scrollEl.scrollHeight : 0,
                    clientH: scrollEl ? scrollEl.clientHeight : 0,
                };
            }""")
            assert mob_rev["count"] == 80 and mob_rev["minH"] >= 26 and mob_rev["scrollH"] > mob_rev["clientH"] * 2, mob_rev
            m.screenshot(path=str(OUT_DIR / "11-many-files-review-mobile-390.png"))

            # 8. Nested Worktree multi-repo workspace (unborn root + worktrees/ subrepos)
            b.evaluate("""async (ntid) => {
                if (typeof setCtxPanelOpen === 'function' && isCtxPanelOpen()) setCtxPanelOpen(false);
                const ws = document.getElementById('workspace');
                if (ws) {
                    ws.style.removeProperty('--ap-ctx-w');
                    ws.style.removeProperty('--ap-ctx-file-w');
                }
                document.documentElement.setAttribute('data-theme', 'dark');
                document.documentElement.classList.add('skin-codex');
                document.body.classList.add('skin-codex');
                localStorage.setItem('apliot.theme.v1', 'dark');
                localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                await openSession('task', ntid);
            }""", nested_tid)
            b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").wait_for()
            b.wait_for_function(
                "() => (document.querySelector('.session-workspace .ap-branch-btn')?.textContent || '').includes('共享工作区')"
            )
            b.wait_for_function(
                "() => (document.querySelector('.session-workspace .ap-branch-btn')?.dataset.tip || '').includes('2 个可用 Worktree')"
            )
            n_root_txt = b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").inner_text()
            assert "master" in n_root_txt and "共享工作区" in n_root_txt and "未初始化" not in n_root_txt and "Worktree" not in n_root_txt, n_root_txt
            assert b.locator(".session-workspace .ap-branch-diff-btn:not([hidden])").count() == 0

            # Hover tooltip explains shared workspace + available worktrees cleanly
            b.locator(".session-workspace .ap-branch-btn").hover()
            b.locator("#apTooltip.is-open").wait_for()
            n_tip_txt = b.locator("#apTooltip").inner_text()
            assert "共享工作区" in n_tip_txt and "未启用独立 Worktree 隔离" in n_tip_txt and "2 个可用 Worktree" in n_tip_txt, n_tip_txt
            b.screenshot(path=str(OUT_DIR / "12a-nested-wt-hover-tooltip-dark.png"))

            # Opening popover on unborn root with nested worktrees auto-selects Worktree tab & moves count inside popover
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator('#apGitBranchPopover [data-git-pop-tab="worktrees"].is-active').wait_for()
            b.locator('#apGitBranchPopover [data-git-subrepo="worktrees/pricing-prod-release/web-mono"]').wait_for()
            b.wait_for_timeout(120)
            wt_pop_txt = b.locator("#apGitBranchPopover").inner_text()
            assert "Worktree (2)" in wt_pop_txt and "共 2 个 Worktree" in wt_pop_txt and "master · 共享工作区" in wt_pop_txt and "未初始化" not in wt_pop_txt, wt_pop_txt
            assert "web-mono" in wt_pop_txt and "feat/pricing-prod" in wt_pop_txt, wt_pop_txt
            b.screenshot(path=str(OUT_DIR / "12-nested-wt-popover-dark.png"))

            # Filter worktree list by search input, then select web-mono
            b.locator("#apGitBranchSearch").fill("pricing")
            b.wait_for_timeout(80)
            assert b.locator('#apGitBranchPopover [data-git-subrepo="worktrees/pricing-prod-release/web-mono"]').count() == 1
            assert b.locator('#apGitBranchPopover [data-git-subrepo="worktrees/quick-fix"]').count() == 0
            with b.expect_response(lambda r: "/api/line/git?" in r.url and "subrepo=" in r.url and r.status == 200):
                b.locator('#apGitBranchPopover [data-git-subrepo="worktrees/pricing-prod-release/web-mono"]').click()
            b.locator("#apGitBranchPopover").wait_for(state="detached")
            b.wait_for_function(
                "() => (document.querySelector('.session-workspace .ap-branch-btn')?.textContent || '').includes('feat/pricing-prod')"
            )
            sub_btn_txt = b.locator(".session-workspace .ap-branch-btn").inner_text()
            assert "web-mono" in sub_btn_txt and "feat/pricing-prod" in sub_btn_txt and "*" in sub_btn_txt, sub_btn_txt
            # Uncommitted diff badge for nested worktree appears and opens Review drawer with subrepo badge
            b.locator(".session-workspace .ap-branch-diff-btn:not([hidden])").wait_for()
            sub_diff_txt = b.locator(".session-workspace .ap-branch-diff-btn").inner_text()
            assert "1 个文件变更" in sub_diff_txt and "+2" in sub_diff_txt, sub_diff_txt
            b.locator(".session-workspace .ap-branch-diff-btn").click()
            b.locator("#ctxPaneReview .ctx-rev-subrepo").wait_for()
            b.wait_for_timeout(120)
            sub_rev_txt = b.locator("#ctxPaneReview").inner_text()
            assert "pricing-prod-release/web-mono" in sub_rev_txt and "feat/pricing-prod" in sub_rev_txt and "app.py" in sub_rev_txt, sub_rev_txt
            b.screenshot(path=str(OUT_DIR / "13-nested-wt-active-review-dark.png"))

            # Re-opening popover while nested worktree is active defaults to Branches tab, and switching to Worktree tab works in light theme
            b.locator('#contextSidePanel [data-cmd="tbrightpanel"], #appTitlebar [data-cmd="tbrightpanel"]').first.click()
            b.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'light');
                document.documentElement.classList.remove('skin-codex');
                document.body.classList.remove('skin-codex');
                localStorage.setItem('apliot.theme.v1', 'light');
                localStorage.setItem('apliot.bubbleSkin.v1', 'light');
                if (typeof render === 'function') render();
            }""")
            b.wait_for_timeout(120)
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator('#apGitBranchPopover [data-git-pop-tab="branches"].is-active').wait_for()
            b.locator('#apGitBranchPopover [data-git-pop-tab="worktrees"]').click()
            b.locator('#apGitBranchPopover [data-git-pop-tab="worktrees"].is-active').wait_for()
            b.wait_for_timeout(100)
            b.screenshot(path=str(OUT_DIR / "14-nested-wt-popover-light.png"))
            # Switch back to root workspace
            with b.expect_response(lambda r: "/api/line/git?" in r.url and r.status == 200):
                b.locator('#apGitBranchPopover [data-git-subrepo=""]').click()
            b.locator("#apGitBranchPopover").wait_for(state="detached")
            b.wait_for_function(
                "() => (document.querySelector('.session-workspace .ap-branch-btn')?.textContent || '').includes('共享工作区')"
            )

            # 9. Non-code tasks WITHOUT isolated worktree hide branch/worktree trigger while preserving context ring
            b.evaluate("""async (ncTid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                document.documentElement.classList.add('skin-codex');
                document.body.classList.add('skin-codex');
                localStorage.setItem('apliot.theme.v1', 'dark');
                localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                await openSession('task', ncTid);
            }""", noncode_nested_tid)
            b.locator(".session-workspace .ap-chat-footbar .ap-footbar-ctx").wait_for()
            b.wait_for_timeout(120)
            assert b.locator(".session-workspace .ap-branch-btn").count() == 0, "Non-code task without worktree must hide branch bar"
            assert b.locator(".session-workspace .ap-branch-diff-btn").count() == 0
            assert "28.1K / 786K" in b.locator(".session-workspace .ap-chat-footbar .ap-footbar-ctx").inner_text()
            b.screenshot(path=str(OUT_DIR / "15-noncode-hidden-footbar-dark.png"))

            b.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'light');
                document.documentElement.classList.remove('skin-codex');
                document.body.classList.remove('skin-codex');
                localStorage.setItem('apliot.theme.v1', 'light');
                localStorage.setItem('apliot.bubbleSkin.v1', 'light');
                if (typeof render === 'function') render();
            }""")
            b.wait_for_timeout(120)
            assert b.locator(".session-workspace .ap-branch-btn").count() == 0
            assert b.locator(".session-workspace .ap-footbar-ctx").count() == 1
            b.screenshot(path=str(OUT_DIR / "16-noncode-hidden-footbar-light.png"))

            # Non-code quick task on a normal git repo also hides branch bar while preserving context ring
            b.evaluate("""async (qrTid) => {
                await openSession('task', qrTid);
            }""", noncode_repo_tid)
            b.locator(".session-workspace .ap-chat-footbar .ap-footbar-ctx").wait_for()
            assert b.locator(".session-workspace .ap-branch-btn").count() == 0

            # Pending non-code candidate omits the entire footbar; pending code candidate keeps it
            b.evaluate("""async (candId) => {
                await openSession('candidate', candId);
            }""", noncode_cand_id)
            b.locator(".session-workspace .decision-card, .session-workspace .focus-stage").first.wait_for()
            assert b.locator(".session-workspace .ap-chat-footbar").count() == 0, "Pending non-code candidate should not render empty footbar"

            b.evaluate("""async (candId) => {
                await openSession('candidate', candId);
            }""", code_cand_id)
            b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").wait_for()

            # 10. Non-code task WITH isolated worktree enabled shows branch bar, and returning to root hides it immediately
            b.evaluate("""async ([ncTid, nLid]) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                document.documentElement.classList.add('skin-codex');
                document.body.classList.add('skin-codex');
                if (typeof setSelectedGitSubrepo === 'function') {
                    setSelectedGitSubrepo(nLid, 'worktrees/pricing-prod-release/web-mono');
                }
                await openSession('task', ncTid);
            }""", [noncode_nested_tid, nested_lid])
            b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").wait_for()
            b.wait_for_function(
                "() => (document.querySelector('.session-workspace .ap-branch-btn')?.textContent || '').includes('feat/pricing-prod')"
            )
            nc_iso_txt = b.locator(".session-workspace .ap-branch-btn").inner_text()
            assert "web-mono" in nc_iso_txt and "feat/pricing-prod" in nc_iso_txt, nc_iso_txt
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator('#apGitBranchPopover [data-git-pop-tab="worktrees"]').click()
            with b.expect_response(lambda r: "/api/line/git?" in r.url and r.status == 200):
                b.locator('#apGitBranchPopover [data-git-subrepo=""]').click()
            b.locator("#apGitBranchPopover").wait_for(state="detached")
            b.wait_for_function("() => document.querySelectorAll('.session-workspace .ap-branch-btn').length === 0")
            assert b.locator(".session-workspace .ap-chat-footbar .ap-footbar-ctx").count() == 1

            # 11. Non-git container root on code task displays `共享工作区` (NO count in main bar) & opens Worktree (1)
            b.evaluate("""async (ngTid) => {
                await openSession('task', ngTid);
            }""", nongit_build_tid)
            b.locator(".session-workspace .ap-chat-footbar .ap-branch-btn").wait_for()
            b.wait_for_function(
                "() => (document.querySelector('.session-workspace .ap-branch-btn')?.textContent || '').includes('共享工作区')"
            )
            ng_txt = b.locator(".session-workspace .ap-branch-btn").inner_text()
            assert "共享工作区" in ng_txt and "Worktree" not in ng_txt, ng_txt
            b.locator(".session-workspace .ap-branch-btn").click()
            b.locator('#apGitBranchPopover [data-git-pop-tab="worktrees"].is-active').wait_for()
            assert "Worktree (1)" in b.locator("#apGitBranchPopover").inner_text()
            b.keyboard.press("Escape")
            b.locator("#apGitBranchPopover").wait_for(state="detached")

            browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

        assert not errors, f"Console/page errors: {errors}"
        print(f"[verify_branch_footbar_ui] PASS -> screenshots in {OUT_DIR}")


if __name__ == "__main__":
    main()
