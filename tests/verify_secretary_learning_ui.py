"""Offline browser checks for Bot 习惯 → 修正与经验, on synthetic lessons in a disposable store."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

PROJECTS = {"mobile": "文档助手 iOS", "web": "文档助手 Web", "long": "产品资料库 " + "AccessibleDocumentation" * 2}
SCOPES = ["mobile", "web", "", "web", "", "mobile", "web", "long"]

# Text, phase, observed corrections, references, explicit acceptances and explicit rejections.
CASES = [
    ("用户发来截图时，结合当前对话判断所属项目。", "trial", 1, 4, 0, 0),
    ("追问同一功能时，沿用刚刚确认的项目。", "stable", 2, 7, 2, 0),
    ("查进度时，先说明当前正在执行的任务。", "manual", 1, 0, 0, 0),
    ("保留表格中的单位。", None, 0, 0, 0, 0),
    ("周报先列出风险。", None, 0, 0, 0, 0),
    ("区分补充已有任务与另开任务。", "conflict", 3, 4, 1, 2),
    ("查看交付结果时，附上对应文件。", "expired", 1, 2, 0, 0),
    ("核对数据时，标明统计范围。", "paused", 1, 1, 0, 1),
]


def seed(store):
    from workbench import bot_group, intent_feedback, secretary_store
    from workbench.store import digest, now

    with store.tx() as db:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("demo-learning"), now() + 600))
        db.execute("INSERT OR REPLACE INTO meta VALUES('onboarding_completed','1')")
        bot_group.ensure_master_member(db, store_root=store.root)
        db.executemany("INSERT INTO lines(id,name,share,learn) VALUES(?,?,0,1)", PROJECTS.items())
        other = bot_group.create_member(db, {"name": "文档校对", "role": "校对", "line": "web"})
        # Another Bot can have more than one page of older lessons.
        for index in range(58):
            secretary_store.record_habit_revision(
                db, habit_id="", bot_id=other["id"], target_kind="intent", line="web", lesson_enabled=False,
                lesson_text=f"校对经验 {index}", op="correct", prevent_pattern=f"other:{index}",
            )

    def insert(cases, offset=0):
        with store.tx() as db:
            for index, (text, phase, obs, applied, accepted, rejected) in enumerate(cases, start=offset):
                row = secretary_store.record_habit_revision(
                    db, habit_id="", bot_id="master", target_kind="habit" if index == 4 else "intent",
                    line=SCOPES[index] if index < len(SCOPES) else "mobile",
                    lesson_text=text, op="correct", lesson_enabled=phase not in {"conflict", "paused"},
                    prevent_pattern=f"example:{index}",
                )
                if not phase:  # Existing intent without learning metadata and an unrelated habit.
                    continue
                intent_feedback.start(db, row["id"], row["line"], "scope")
                expires = now() + (intent_feedback.STABLE if phase == "stable" else intent_feedback.TRIAL)
                if phase == "expired":
                    phase, expires = "trial", now() - 1  # The stored lesson is still enabled.
                elif phase in {"manual", "paused"}:
                    expires = 0
                db.execute("""
                    UPDATE secretary_adaptations SET phase=?, observations=?, applied=?, accepted=?,
                        rejected=?, expires=? WHERE lesson=?
                """, (phase, obs, applied, accepted, rejected, expires, row["id"]))

    insert(CASES)

    def fill_workspace():
        stress = [(f"示例 {i} " + "A" * 190, "paused", 100, 23456, 1234, 52) for i in range(41)]
        insert([("过期编辑测试", "expired", 1, 3, 1, 0), *stress], len(CASES))

    return fill_workspace, other['id']


def patch_lesson(page, action, phase):
    """Read back the real PATCH response. Old outcomes must not attach to the new wording."""
    with page.expect_response(lambda r: r.request.method == "PATCH" and "/habit-lessons/" in r.url) as update:
        action.click()
    assert update.value.ok, update.value.status
    lesson = update.value.json()["lesson"]
    state = lesson["learning"]
    assert state["phase"] == phase and lesson["lesson_enabled"] == (phase == "manual"), lesson
    assert state["revision"] >= 2
    assert [state[key] for key in ("applied", "accepted", "rejected")] == [0, 0, 0], state
    return lesson


def check_edit_layout(page, rows, output):
    # Keep the full project name visible while editing, even with unbroken words.
    longest = rows.filter(has_text=CASES[7][0])
    longest.get_by_role("button", name="编辑").click()
    editing = page.locator(".bot-lesson-row.is-editing")
    expect(editing.locator(".bot-lesson-scope")).to_have_text(PROJECTS["long"])
    expect(editing.get_by_role("textbox")).to_be_focused()
    assert editing.evaluate("""el => el.scrollWidth <= el.clientWidth + 1
        && el.querySelector('.bot-lesson-scope').getBoundingClientRect().bottom
        <= el.querySelector('input').getBoundingClientRect().top""")
    page.screenshot(path=str(output / "narrow-edit.png"), animations="disabled")
    editing.get_by_role("button", name="取消").click()


def check(page, base, output, fill_workspace, other_id):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda r: errors.append((r.status, r.url.split("?")[0])) if r.status >= 400 else None)
    paired = page.request.post(base + "/api/pair", data={"code": "demo-learning", "device": "lessons-ui"})
    assert paired.ok, paired.status
    active = page.request.get(base + "/api/bot/habit-lessons?enabled_only=1")
    assert active.ok, active.status
    assert {r["lesson_text"] for r in active.json()["lessons"]} == {item[0] for item in CASES[:5]}
    page.goto(base)
    page.wait_for_function("() => Boolean(data)")
    page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); command('page', 'bot'); }")
    page.wait_for_function("() => botState.threadLoaded && botState.loaded")
    page.locator("#settingsTriggerBtn").click()
    page.locator('#apSettingsQuickMenu [data-cmd="botopenrules"]').click()
    toggle = page.locator('[data-cmd="botlessonsfold"]')
    rows = page.locator(".bot-lessons-list .bot-lesson-row")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(rows).to_have_count(0)
    toggle.click()
    expect(rows).to_have_count(len(CASES))
    expect(toggle).to_contain_text("5 条已启用")
    for index, label in enumerate(("试用中", "用户已验证", "手动调整", "修正总结", "修正总结", "冲突暂停", "过期暂停", "已停用")):
        row = rows.filter(has_text=CASES[index][0])
        expect(row.locator(".bot-rev-op")).to_have_text(label)
        legacy = CASES[index][1] is None
        expect(row.locator(".bot-prevent-badge")).to_have_count(int(legacy))
        expect(row.locator(".bot-lesson-meta")).to_have_count(int(not legacy))
        scope = row.locator(".bot-lesson-scope")
        if index == 4:
            expect(scope).to_have_count(0)
        else:
            expect(scope).to_have_text(PROJECTS.get(SCOPES[index], "未指定项目"))
    trial = rows.filter(has_text=CASES[0][0])
    stable = rows.filter(has_text=CASES[1][0])
    conflict = rows.filter(has_text=CASES[5][0])
    for text in ("纠正 1 次", "Bot 参考 4 次", "暂无用户反馈"):
        expect(trial).to_contain_text(text)
    expect(trial).not_to_contain_text("采纳")
    expect(stable).to_contain_text("明确采纳 2 次")
    expect(conflict).to_contain_text("明确未采纳 2 次")
    expect(page.locator(".bot-lessons-list")).not_to_contain_text("%")

    # Project selection in the right rail does not change the actual scope of existing Bot lessons.
    for project in ("mobile", "web"):
        page.locator('[data-picker-trigger="botV4LinePicker"]').click()
        with page.expect_response(lambda r: "/api/bot/v4/workspace?" in r.url
                                  and "rules=1" in r.url and "line=" + project in r.url):
            page.locator("#apPopover").get_by_text(PROJECTS[project], exact=True).click()
        expect(trial.locator(".bot-lesson-scope")).to_have_text(PROJECTS["mobile"])
        expect(stable.locator(".bot-lesson-scope")).to_have_text(PROJECTS["web"])
        expect(rows).to_have_count(len(CASES))

    for bot, number in ((other_id, 58), ("master", len(CASES))):
        page.locator("#botRulesTargetBotPicker").evaluate(
            "(el,id) => { el.value=id; el.dispatchEvent(new Event('change')); }", bot)
        expect(rows).to_have_count(number)
        expect(rows.filter(has_text="校对经验")).to_have_count(0 if bot == "master" else number)

    for name, theme, skin, width, height in (
        ("light", "light", "auto", 1440, 980),
        ("dark", "dark", "auto", 1440, 980),
        ("codex", "light", "codex", 1440, 980),
        ("narrow", "dark", "auto", 390, 844),
        ("narrow-long", "dark", "auto", 390, 844),
    ):
        if name == "narrow-long":
            fill_workspace()
            page.evaluate("() => loadBotWorkspace(true)")
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("""([theme,skin]) => {
          applyTheme(theme); applyBubbleSkin(skin); render();
          document.body.classList.toggle('skin-codex', skin === 'codex');
        }""", [theme, skin])
        count = 50 if name == "narrow-long" else len(CASES)
        expect(rows).to_have_count(count)
        if name == "narrow-long":
            rows.last.scroll_into_view_if_needed()
            expect(rows.last.get_by_role("button", name="编辑")).to_be_in_viewport()
        else:
            toggle.evaluate("""el => {
              const scroller = el.closest('[data-scroll-scope="rules"]');
              scroller.scrollTop += el.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 12;
            }""")
        page.screenshot(path=str(output / f"{name}.png"), animations="disabled")
        metrics = page.locator('[data-scroll-scope="rules"]').evaluate("""el => {
          const items = [...el.querySelectorAll('.bot-lessons-list .bot-lesson-row')];
          return [items.length, el.scrollWidth - el.clientWidth,
            items.filter(r => [...r.querySelectorAll('.bot-lesson-meta, .bot-habit-acts, .bot-lesson-text, .bot-lesson-scope')]
              .some(x => x.scrollWidth > x.clientWidth + 1 || x.scrollHeight > x.clientHeight + 1
                || x.getBoundingClientRect().right > r.getBoundingClientRect().right + 1
                || x.getBoundingClientRect().bottom > r.getBoundingClientRect().bottom + 1)).length];
        }""")
        assert metrics[0] == count and metrics[1] <= 1 and not metrics[2], (name, metrics)
        if name == "narrow":
            check_edit_layout(page, rows, output)
    # All changes operate on the temporary store only.
    for index in (5, 6, 7):  # conflict, effective expiry, explicitly disabled
        paused = rows.filter(has_text=CASES[index][0])
        patch_lesson(page, paused.get_by_role("button", name="启用"), "manual")
        expect(paused.locator(".bot-rev-op")).to_have_text("手动调整")
        expect(paused).to_contain_text("尚未参考")
        expect(paused).to_contain_text("暂无用户反馈")
        expect(paused).not_to_contain_text("采纳")
        patch_lesson(page, paused.get_by_role("button", name="停用"), "paused")
        expect(paused.locator(".bot-rev-op")).to_have_text("已停用")
    # A text-only edit must not silently turn an effectively expired lesson back on.
    expired = rows.filter(has_text="过期编辑测试")
    expect(expired.locator(".bot-rev-op")).to_have_text("过期暂停")
    expired.get_by_role("button", name="编辑").click()
    editor = page.get_by_role("textbox", name="编辑经验文本")
    expect(editor).to_be_focused()
    editor.fill("修改后仍然暂停。")
    patch_lesson(page, page.get_by_role("button", name="保存", exact=True), "paused")
    pending = rows.filter(has_text="修改后仍然暂停。")
    expect(pending.locator(".bot-rev-op")).to_have_text("已停用")
    expect(pending.get_by_role("button", name="启用")).to_be_visible()
    expect(toggle).to_contain_text("5 条已启用")
    trial.get_by_role("button", name="编辑").click()
    expect(editor).to_be_focused()
    expect(editor).to_have_value(CASES[0][0])
    editor.press("Escape")
    expect(editor).to_have_count(0)
    stable.get_by_role("button", name="编辑").click()
    changed = "仅沿用明确选中的项目。"
    expect(editor).to_be_focused()
    editor.fill(changed)
    expect(editor).to_have_value(changed)
    lesson = patch_lesson(page, page.get_by_role("button", name="保存", exact=True), "manual")
    assert lesson["lesson_text"] == changed
    edited = rows.filter(has_text=changed)
    expect(edited.locator(".bot-rev-op")).to_have_text("手动调整")
    expect(edited).to_contain_text("尚未参考")
    expect(edited).to_contain_text("暂无用户反馈")
    expect(edited).not_to_contain_text("采纳")
    edited.get_by_role("button", name="删除").click()
    expect(rows).to_have_count(49)
    expect(edited).to_have_count(0)
    toggle.click()
    expect(rows).to_have_count(0)
    assert not errors, errors


def run():
    output = Path(os.environ.get("APLIOT_UI_SCREENSHOTS") or "/tmp/veeco-learning-ui")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--disable-background-networking"])
        env = {"HOME": tmp, "PATH": "", "CODEX_HOME": tmp, "APLIOT_QUOTA_DISABLE_PROBE": "1",
               "APLIOT_DISABLE_LARK_PROBE": "1", "APLIOT_DISABLE_REMOTE_ACCESS": "1",
               "APLIOT_DISABLE_UPDATE_CHECK": "1", "APLIOT_DISABLE_BACKGROUND_LOOPS": "1"}
        with patch.dict(os.environ, env, clear=True), patch("socket.socket.connect", side_effect=OSError("offline")):
            from workbench.store import Store
            from workbench.server import handler
            store = Store(Path(tmp))
            fill_workspace, other_id = seed(store)
            with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as server:
                base = f"http://127.0.0.1:{server.server_port}"
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    context = browser.new_context(service_workers="block")
                    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/")
                                  else route.abort())
                    check(context.new_page(), base, output, fill_workspace, other_id)
                finally:
                    browser.close()
                    server.shutdown()
    print("PASS: secretary learning UI", output)


if __name__ == "__main__":
    run()
