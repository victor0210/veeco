import json
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BOT_JS_PATH = REPO_ROOT / "static" / "bot.js"


def _run_rail_scenarios(scenarios: list[dict]) -> list[dict]:
    script = r"""
const fs = require('fs');
const vm = require('vm');

const code = fs.readFileSync(process.argv[1], 'utf8');
const scenarios = JSON.parse(process.argv[2]);

function runScenario(sc) {
  let picker;
  const ctx = {
    window: {},
    document: undefined,
    navigator: { platform: 'MacIntel', userAgent: 'Mac' },
    page: sc.page || 'bot',
    data: sc.data || {},
    taskHistoryOpen: Boolean(sc.taskHistoryOpen),
    isChatSending: false,
    ICONS: { clipboardCheck: '', list: '', chevronRight: '', palette: '' },
    richPicker: cfg => { if (cfg.id === 'botV4LinePicker') picker = cfg.options; return ''; },
    renderTaskHistory: () => '<div class="mock-history"></div>',
    renderBotGoalDirectoryHtml: () => '<div class="mock-goals"></div>',
    getBotGoalsSummary: () => sc.goalsSummary || { count: 0, hasWarn: false },
    render: () => {},
    console,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    URLSearchParams,
    Map,
    Set,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(code, ctx);

  if (sc.hasOwnerHelper) {
    ctx._isItemOwnedByBot = (m, bot) => {
      const bid = (bot && (bot.is_master || bot.id === 'master')) ? 'master' : String(bot?.id || 'master');
      return String(m?.owner_bot_id || 'master') === bid;
    };
  }

  Object.assign(ctx.botState, sc.botState || {});
  if (sc.seedCache) {
    ctx._lastBotRailActiveCountCache = { ...sc.seedCache };
  }

  const html = ctx._renderBotLeftRailHtml();
  const mattersMatch = html.match(/<button[^>]*data-key="matters"[^>]*>([\s\S]*?)<\/button>/);
  const goalsMatch = html.match(/<button[^>]*data-key="goals"[^>]*>([\s\S]*?)<\/button>/);
  const extractCnt = (btnHtml) => {
    if (!btnHtml) return null;
    const m = btnHtml.match(/<span class="bgt-rail-tab-cnt">([^<]*)<\/span>/);
    return m ? m[1] : null;
  };
  return {
    ...(sc.checkPicker ? {
      options: picker.map(o => o.value),
      selected: picker.filter(o => o.selected).map(o => o.shortLabel),
    } : {}),
    ...(sc.checkRows ? { rows: [...html.matchAll(/class="bot-matter-row[^"]*"[^>]*data-matter="([^"]+)"/g)].map(m => m[1]) } : {}),
    mattersCnt: extractCnt(mattersMatch ? mattersMatch[1] : ''),
    goalsCnt: extractCnt(goalsMatch ? goalsMatch[1] : ''),
    hasMattersTab: Boolean(mattersMatch),
  };
}

const results = scenarios.map(runScenario);
process.stdout.write(JSON.stringify(results));
"""
    proc = subprocess.run(
        ["node", "-e", script, str(BOT_JS_PATH), json.dumps(scenarios, ensure_ascii=False)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class BotRailTaskTabCountTests(unittest.TestCase):
    def test_default_master_overview_and_owner_filters(self) -> None:
        members = [
            {"id": "master", "is_master": True, "name": "Lead"},
            {"id": "web", "line": "a", "name": "Web"},
            {"id": "app", "line": "b", "name": "App"},
        ]
        items = [
            {"id": tid, "title": tid, "line": line, "effective_owner_bot_id": owner,
             "bucket": "tracking", "sub_bucket": "running"}
            for tid, line, owner in [("lead-a", "a", "master"), ("web-a", "a", "web"), ("app-b", "b", "app")]
        ]

        def scenario(bot, line="", **prefs):
            pool = [m for m in items if not line or m["line"] == line]
            return {"checkRows": True, "botState": {
                "activeBotId": bot, "line": line, **prefs,
                "workspace": {
                    "bot_group": {"members": members}, "line": line,
                    "lines": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
                    "counts": {"all": len(pool)}, "matters": pool,
                    "groups": [{"id": "running", "label": "执行中", "items": pool}],
                },
            }}

        results = _run_rail_scenarios([
            scenario("master"), scenario("master", "a"), scenario("web"), scenario("app"),
            scenario("master", rightScope="current"), scenario("master", "a", rightScope="all"),
        ])
        for view, expected in zip(results, [
            ["lead-a", "web-a", "app-b"], ["lead-a"], ["web-a"], ["app-b"],
            ["lead-a"], ["lead-a", "web-a"],
        ], strict=True):
            self.assertCountEqual(view["rows"], expected)
            self.assertEqual(view["mattersCnt"], str(len(expected)))

    def test_picker_uses_binding_and_owner_even_before_workspace_refresh(self) -> None:
        members = [
            {"id": "master", "is_master": True, "name": "Lead"},
            {"id": "web", "line": "a", "name": "Web"},
            {"id": "free", "line": "", "name": "Free"},
        ]
        items = [
            {"id": key, "title": key, "line": line, "effective_owner_bot_id": owner,
             "bucket": "tracking", "sub_bucket": "running"}
            for key, line, owner in [("mine", "a", "web"), ("other", "a", "master"), ("prior", "b", "web")]
        ]

        def scenario(bot, scope="auto"):
            return {"checkPicker": True, "checkRows": True, "botState": {
                "activeBotId": bot, "rightScope": scope,
                "workspace": {
                    "bot_group": {"members": members}, "line": "",
                    "lines": [{"id": "b", "name": "Beta"}, {"id": "a", "name": "Alpha"}],
                    "counts": {"all": len(items)}, "matters": items,
                    "groups": [{"id": "running", "label": "执行中", "items": items}],
                },
            }}

        bound, free, lead, group = _run_rail_scenarios([
            scenario("web"), scenario("free"), scenario("master"), scenario("web", "all"),
        ])
        self.assertEqual(bound["options"], ["a"])
        self.assertEqual(bound["selected"], ["Alpha"])
        self.assertEqual(bound["rows"], ["mine"])
        self.assertEqual(bound["mattersCnt"], "1")
        self.assertEqual(free["selected"], ["Free · 2 线"])
        self.assertEqual(free["rows"], [])
        for view in (lead, group):
            self.assertEqual(view["options"], ["", "b", "a"])
            self.assertEqual(view["selected"], ["全组 · 2 线"])
            self.assertCountEqual(view["rows"], ["mine", "other", "prior"])

    def test_count_visibility_scoping_and_filter_stability(self) -> None:
        base_bot_group = {
            "members": [
                {"id": "master", "name": "Vixi", "is_master": True, "line": "", "status": "done"},
                {
                    "id": "sub_web",
                    "name": "Web Bot",
                    "is_master": False,
                    "line": "line-a",
                    "status": "running",
                    "matter_stats": {"todo": 1, "tracking": 1},
                },
            ]
        }
        line_a_groups = [
            {
                "id": "urgent",
                "label": "急件",
                "items": [{"id": "m1", "bucket": "todo", "sub_bucket": "urgent", "line": "line-a", "owner_bot_id": "sub_web", "title": "u1"}],
            },
            {
                "id": "running",
                "label": "执行中",
                "items": [{"id": "m2", "bucket": "tracking", "sub_bucket": "running", "line": "line-a", "owner_bot_id": "master", "title": "r1"}],
            },
        ]
        other_groups = [
            {
                "id": "decision",
                "label": "待拍板",
                "items": [{"id": "m3", "bucket": "todo", "sub_bucket": "decision", "line": "line-b", "owner_bot_id": "master", "title": "d1"}],
            },
            {
                "id": "recent_done",
                "label": "近期完成",
                "items": [{"id": "m4", "bucket": "todo", "sub_bucket": "recent_done", "line": "line-a", "owner_bot_id": "sub_web", "title": "rd1"}],
            },
        ]

        scenarios = [
            # 0: Zero active tasks even with archived + pinned archived + recent_done + info -> NO badge
            {
                "botState": {
                    "line": "",
                    "tab": "all",
                    "sub": "all",
                    "rightScope": "all",
                    "workspace": {
                        "line": "",
                        "lines": [{"id": "line-empty", "name": "Empty", "todo_count": 0}],
                        "counts": {"all": 0, "todo": 0, "tracking": 0, "todo_recent_done": 2, "info": 4, "archived": 15},
                        "groups": [{"id": "recent_done", "label": "近期完成", "items": [other_groups[1]["items"][0]]}],
                        "archived_matters": [{"id": "arch1", "bucket": "archived", "sub_bucket": "archived", "pinned_at": 123, "title": "old"}],
                        "bot_group": base_bot_group,
                    },
                },
                "goalsSummary": {"count": 1, "hasWarn": False},
            },
            # 1: Active actionable tasks (todo + tracking) -> shows exact count matching goals style
            {
                "botState": {
                    "line": "",
                    "tab": "all",
                    "sub": "all",
                    "rightScope": "all",
                    "workspace": {
                        "line": "",
                        "lines": [
                            {"id": "line-a", "name": "A", "todo_count": 1},
                            {"id": "line-b", "name": "B", "todo_count": 1},
                        ],
                        "counts": {"all": 3, "todo": 2, "tracking": 1, "todo_recent_done": 1, "info": 2, "archived": 74},
                        "groups": [*line_a_groups, *other_groups],
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
                "goalsSummary": {"count": 2, "hasWarn": False},
            },
            # 2: Switching to goals tab keeps active task count on matters tab
            {
                "botState": {
                    "line": "",
                    "tab": "goals",
                    "sub": "all",
                    "rightScope": "all",
                    "workspace": {
                        "line": "",
                        "lines": [{"id": "line-a", "name": "A", "todo_count": 1}],
                        "counts": {"all": 3, "todo": 2, "tracking": 1},
                        "groups": [*line_a_groups, *other_groups],
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
                "goalsSummary": {"count": 2, "hasWarn": False},
            },
            # 3: Switching to recent sessions tab keeps active task count on matters tab
            {
                "taskHistoryOpen": True,
                "botState": {
                    "line": "",
                    "tab": "all",
                    "sub": "all",
                    "rightScope": "all",
                    "workspace": {
                        "line": "",
                        "lines": [{"id": "line-a", "name": "A", "todo_count": 1}],
                        "counts": {"all": 3, "todo": 2, "tracking": 1},
                        "groups": [*line_a_groups, *other_groups],
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
                "goalsSummary": {"count": 2, "hasWarn": False},
            },
            # 4: Sub-filter active (only tracking) still shows total active task count (3)
            {
                "botState": {
                    "line": "",
                    "tab": "tracking",
                    "sub": "running",
                    "rightScope": "all",
                    "workspace": {
                        "line": "",
                        "lines": [{"id": "line-a", "name": "A", "todo_count": 1}],
                        "counts": {"all": 3, "todo": 2, "tracking": 1, "tracking_running": 1},
                        "groups": [line_a_groups[1]],
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
                "goalsSummary": {"count": 1, "hasWarn": False},
            },
            # 5: Line-scoped workspace (line-a -> 2, line-empty -> none)
            {
                "botState": {
                    "line": "line-a",
                    "tab": "all",
                    "sub": "all",
                    "rightScope": "all",
                    "workspace": {
                        "line": "line-a",
                        "lines": [{"id": "line-a", "name": "A", "todo_count": 1}],
                        "counts": {"all": 2, "todo": 1, "tracking": 1, "archived": 8},
                        "groups": line_a_groups,
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
            },
            # 6: Transient line switch before loadBotWorkspace finishes (ws.line='' while botState.line='line-a')
            {
                "botState": {
                    "line": "line-a",
                    "tab": "all",
                    "sub": "all",
                    "rightScope": "all",
                    "workspace": {
                        "line": "",
                        "lines": [
                            {"id": "line-a", "name": "A", "todo_count": 1},
                            {"id": "line-b", "name": "B", "todo_count": 1},
                        ],
                        "counts": {"all": 3, "todo": 2, "tracking": 1},
                        "groups": [*line_a_groups, *other_groups],
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
            },
            # 7: Single-track activeBotId='master' with rightScope='current' -> excludes sub_web-owned m1 (2)
            {
                "botState": {
                    "line": "",
                    "tab": "all",
                    "sub": "all",
                    "activeBotId": "master",
                    "rightScope": "current",
                    "workspace": {
                        "line": "",
                        "lines": [
                            {"id": "line-a", "name": "A", "todo_count": 1},
                            {"id": "line-b", "name": "B", "todo_count": 1},
                        ],
                        "counts": {"all": 3, "todo": 2, "tracking": 1},
                        "matters": [
                            line_a_groups[0]["items"][0],
                            line_a_groups[1]["items"][0],
                            other_groups[0]["items"][0],
                            other_groups[1]["items"][0],
                        ],
                        "groups": [*line_a_groups, *other_groups],
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
            },
            # 8: Single-track sub_web with rightScope='current' -> counts only sub_web-owned active items (1)
            {
                "hasOwnerHelper": True,
                "botState": {
                    "line": "",
                    "tab": "all",
                    "sub": "all",
                    "activeBotId": "sub_web",
                    "rightScope": "current",
                    "workspace": {
                        "line": "",
                        "lines": [{"id": "line-a", "name": "A", "todo_count": 1}],
                        "counts": {"all": 3, "todo": 2, "tracking": 1},
                        "matters": [
                            line_a_groups[0]["items"][0],
                            line_a_groups[1]["items"][0],
                            other_groups[0]["items"][0],
                            other_groups[1]["items"][0],
                        ],
                        "groups": [*line_a_groups, *other_groups],
                        "archived_matters": [],
                        "bot_group": base_bot_group,
                    },
                },
            },
        ]

        res = _run_rail_scenarios(scenarios)
        self.assertEqual(res[0], {"mattersCnt": None, "goalsCnt": "1", "hasMattersTab": True})
        self.assertEqual(res[1], {"mattersCnt": "3", "goalsCnt": "2", "hasMattersTab": True})
        self.assertEqual(res[2], {"mattersCnt": "3", "goalsCnt": "2", "hasMattersTab": True})
        self.assertEqual(res[3], {"mattersCnt": "3", "goalsCnt": "2", "hasMattersTab": True})
        self.assertEqual(res[4], {"mattersCnt": "3", "goalsCnt": "1", "hasMattersTab": True})
        self.assertEqual(res[5], {"mattersCnt": "2", "goalsCnt": None, "hasMattersTab": True})
        self.assertEqual(res[6], {"mattersCnt": "2", "goalsCnt": None, "hasMattersTab": True})
        self.assertEqual(res[7], {"mattersCnt": "2", "goalsCnt": None, "hasMattersTab": True})
        self.assertEqual(res[8], {"mattersCnt": "1", "goalsCnt": None, "hasMattersTab": True})


if __name__ == "__main__":
    unittest.main()
