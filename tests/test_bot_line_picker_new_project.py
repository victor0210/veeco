import json
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BOT_JS_PATH = REPO_ROOT / "static" / "bot.js"
I18N_JS_PATH = REPO_ROOT / "static" / "i18n.js"


def _run_node(script_body: str, payload: dict) -> dict:
    script = r"""
const fs = require('fs');
const vm = require('vm');
const botCode = fs.readFileSync(process.argv[1], 'utf8');
const i18nCode = fs.readFileSync(process.argv[2], 'utf8');
const payload = JSON.parse(process.argv[3]);

function makeCtx(opts = {}) {
  const calls = [];
  const savedPrefs = [];
  const ctx = {
    window: {},
    globalThis: {},
    document: undefined,
    navigator: { platform: 'MacIntel', userAgent: 'Mac', language: opts.locale === 'en' ? 'en-US' : 'zh-CN' },
    localStorage: {
      _m: opts.locale ? { 'veeco.locale': opts.locale, 'apliot.locale': opts.locale } : {},
      getItem(k) { return Object.prototype.hasOwnProperty.call(this._m, k) ? this._m[k] : null; },
      setItem(k, v) { this._m[k] = String(v); },
      removeItem(k) { delete this._m[k]; },
    },
    page: opts.page ?? 'bot',
    data: opts.data ?? {},
    ICONS: opts.icons ?? { plus: '<svg class="icon-plus"></svg>' },
    console,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    URLSearchParams,
    Map,
    Set,
    render: () => {},
  };
  ctx.window = ctx;
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(i18nCode, ctx);
  if (opts.locale && ctx.ApliotI18n?.setLocale) {
    ctx.ApliotI18n.setLocale(opts.locale);
  }
  vm.runInContext(botCode, ctx);
  ctx.loadBotWorkspace = (force, loadOpts) => {
    calls.push({ force: Boolean(force), opts: loadOpts || {} });
  };
  const origSave = ctx._botSaveMemberViewPref;
  ctx._botSaveMemberViewPref = (id) => {
    savedPrefs.push(id);
    if (typeof origSave === 'function') origSave(id);
  };
  return { ctx, calls, savedPrefs };
}

""" + script_body
    proc = subprocess.run(
        ["node", "-e", script, str(BOT_JS_PATH), str(I18N_JS_PATH), json.dumps(payload, ensure_ascii=False)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class BotLinePickerNewProjectTests(unittest.TestCase):
    def test_footer_html_and_scope_visibility(self) -> None:
        res = _run_node(
            r"""
const out = {};
// 1. Solo master bot (zh)
{
  const { ctx } = makeCtx({ locale: 'zh-CN' });
  ctx.botState.workspace = { bot_group: { members: [{ id: 'master', is_master: true, name: 'Vixi' }] } };
  const html = ctx.buildBotLinePickerFooterHtml();
  out.solo = {
    hasAction: html.includes('data-bot-line-action="new-project"'),
    hasCmd: html.includes('data-cmd="line"'),
    hasPlus: html.includes('icon-plus'),
    hasLabel: html.includes('新建或导入项目'),
    hasScope: html.includes('data-bot-scope-foot="1"'),
  };
}
// 2. With sub-bot (en): action appears before scope footer
{
  const { ctx } = makeCtx({ locale: 'en' });
  ctx.botState.workspace = {
    bot_group: {
      members: [
        { id: 'master', is_master: true, name: 'Vixi' },
        { id: 'sub1', is_master: false, name: 'Tiki', line: 'veeco' },
      ],
    },
  };
  const html = ctx.buildBotLinePickerFooterHtml();
  out.groupEn = {
    hasAction: html.includes('data-bot-line-action="new-project"'),
    hasEnLabel: html.includes('New or import project'),
    hasScope: html.includes('data-bot-scope-foot="1"'),
    actionBeforeScope: html.indexOf('data-bot-line-action-foot="1"') < html.indexOf('data-bot-scope-foot="1"'),
  };
}
// 3. Scoped colleague session hides action but keeps scope footer when sub-bots exist
{
  const { ctx } = makeCtx({ data: { access_scope: 'lines' } });
  ctx.botState.workspace = {
    bot_group: {
      members: [
        { id: 'master', is_master: true, name: 'Vixi' },
        { id: 'sub1', is_master: false, name: 'Tiki', line: 'veeco' },
      ],
    },
  };
  const html = ctx.buildBotLinePickerFooterHtml();
  out.scoped = {
    hasAction: html.includes('data-bot-line-action="new-project"'),
    hasScope: html.includes('data-bot-scope-foot="1"'),
  };
}
// 4. _syncBotLinePickerPopoverScope 0 -> 1 -> 0 never duplicates or drops action footer
{
  const { ctx } = makeCtx();
  const nodes = { actionSep: 1, actionFoot: 1, scopeSep: 0, scopeFoot: 0 };
  const makeNode = (key) => ({
    remove() { nodes[key] = 0; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  });
  const pop = {
    dataset: { forSelect: 'botV4LinePicker' },
    querySelector(sel) {
      if (sel === '[data-bot-scope-sep="1"]') return nodes.scopeSep ? makeNode('scopeSep') : null;
      if (sel === '[data-bot-scope-foot="1"]') return nodes.scopeFoot ? makeNode('scopeFoot') : null;
      return null;
    },
    insertAdjacentHTML(pos, html) {
      if (pos !== 'beforeend') throw new Error('unexpected pos');
      if (html.includes('data-bot-line-action-foot')) nodes.actionFoot += 1;
      if (html.includes('data-bot-line-action-sep')) nodes.actionSep += 1;
      if (html.includes('data-bot-scope-sep')) nodes.scopeSep += 1;
      if (html.includes('data-bot-scope-foot')) nodes.scopeFoot += 1;
    },
  };
  ctx.document = {
    getElementById: (id) => (id === 'apPopover' ? pop : null),
    querySelector: () => null,
  };
  ctx.botState.workspace = {
    bot_group: {
      members: [
        { id: 'master', is_master: true, name: 'Vixi' },
        { id: 'sub1', is_master: false, name: 'Tiki', line: 'veeco' },
      ],
    },
  };
  ctx._syncBotLinePickerPopoverScope();
  const afterAdd = { ...nodes };
  ctx.botState.workspace = {
    bot_group: { members: [{ id: 'master', is_master: true, name: 'Vixi' }] },
  };
  ctx._syncBotLinePickerPopoverScope();
  const afterRemove = { ...nodes };
  out.sync = { afterAdd, afterRemove };
}
process.stdout.write(JSON.stringify(out));
""",
            {},
        )
        self.assertEqual(
            res["solo"],
            {"hasAction": True, "hasCmd": True, "hasPlus": True, "hasLabel": True, "hasScope": False},
        )
        self.assertEqual(
            res["groupEn"],
            {"hasAction": True, "hasEnLabel": True, "hasScope": True, "actionBeforeScope": True},
        )
        self.assertEqual(res["scoped"], {"hasAction": False, "hasScope": True})
        self.assertEqual(
            res["sync"]["afterAdd"],
            {"actionSep": 1, "actionFoot": 1, "scopeSep": 1, "scopeFoot": 1},
        )
        self.assertEqual(
            res["sync"]["afterRemove"],
            {"actionSep": 1, "actionFoot": 1, "scopeSep": 0, "scopeFoot": 0},
        )

    def test_sync_bot_after_line_mutation(self) -> None:
        res = _run_node(
            r"""
const out = {};
const members = [
  { id: 'master', is_master: true, name: 'Vixi' },
  { id: 'sub1', is_master: false, name: 'Tiki', line: 'a' },
];
// 1. Master bot create on bot page -> switches line, clears cross-line matter
{
  const { ctx, calls } = makeCtx({ page: 'bot' });
  Object.assign(ctx.botState, {
    loaded: true,
    activeBotId: 'master',
    line: 'a',
    dispatchLine: 'a',
    rightMode: 'matter',
    selectedMatterId: 'm1',
    selectedNodeId: 'n1',
    activeDetail: { matter: { id: 'm1', line: 'a' } },
    completedShowAll: true,
    softLinePrefDismissed: true,
    workspace: { bot_group: { members } },
  });
  const r = ctx.syncBotAfterLineMutation({ createdLineId: 'new1' });
  out.masterCreate = {
    r,
    line: ctx.botState.line,
    dispatchLine: ctx.botState.dispatchLine,
    rightMode: ctx.botState.rightMode,
    selectedMatterId: ctx.botState.selectedMatterId,
    completedShowAll: ctx.botState.completedShowAll,
    softLinePrefDismissed: ctx.botState.softLinePrefDismissed,
    calls,
  };
}
// 2. Bound sub-bot in 'all' scope -> switches rail line, preserves dispatchLine='a'
{
  const { ctx, calls } = makeCtx({ page: 'bot' });
  Object.assign(ctx.botState, {
    loaded: true,
    activeBotId: 'sub1',
    rightScope: 'all',
    line: '',
    dispatchLine: 'a',
    rightMode: 'chat',
    workspace: { bot_group: { members } },
  });
  const r = ctx.syncBotAfterLineMutation({ createdLineId: 'new2' });
  out.boundAllScope = { r, line: ctx.botState.line, dispatchLine: ctx.botState.dispatchLine, calls };
}
// 3. Bound sub-bot in 'current' scope -> stays locked, boundLocked=true
{
  const { ctx, calls } = makeCtx({ page: 'bot' });
  Object.assign(ctx.botState, {
    loaded: true,
    activeBotId: 'sub1',
    rightScope: 'current',
    line: 'a',
    dispatchLine: 'a',
    rightMode: 'chat',
    workspace: { bot_group: { members } },
  });
  const r = ctx.syncBotAfterLineMutation({ createdLineId: 'new3' });
  out.boundCurrentScope = { r, line: ctx.botState.line, dispatchLine: ctx.botState.dispatchLine, calls };
}
// 4. Edit (no createdLineId) -> no switch, still refreshes
{
  const { ctx, calls } = makeCtx({ page: 'bot' });
  Object.assign(ctx.botState, {
    loaded: true,
    activeBotId: 'master',
    line: 'a',
    dispatchLine: 'a',
    workspace: { bot_group: { members } },
  });
  const r = ctx.syncBotAfterLineMutation({ createdLineId: '' });
  out.edit = { r, line: ctx.botState.line, calls };
}
// 5. Off-bot page with loaded=true -> quiet refresh, no switch
{
  const { ctx, calls } = makeCtx({ page: 'office' });
  Object.assign(ctx.botState, {
    loaded: true,
    activeBotId: 'master',
    line: 'a',
    dispatchLine: 'a',
    workspace: { bot_group: { members } },
  });
  const r = ctx.syncBotAfterLineMutation({ createdLineId: 'new4' });
  out.offBotLoaded = { r, line: ctx.botState.line, calls };
}
// 6. Off-bot page with loaded=false -> no reload
{
  const { ctx, calls } = makeCtx({ page: 'office' });
  Object.assign(ctx.botState, {
    loaded: false,
    activeBotId: 'master',
    line: 'a',
    workspace: { bot_group: { members } },
  });
  const r = ctx.syncBotAfterLineMutation({ createdLineId: 'new5' });
  out.offBotUnloaded = { r, line: ctx.botState.line, calls };
}
process.stdout.write(JSON.stringify(out));
""",
            {},
        )
        mc = res["masterCreate"]
        self.assertEqual(mc["r"], {"switched": True, "boundLocked": False})
        self.assertEqual(mc["line"], "new1")
        self.assertEqual(mc["dispatchLine"], "new1")
        self.assertEqual(mc["rightMode"], "chat")
        self.assertEqual(mc["selectedMatterId"], "")
        self.assertFalse(mc["completedShowAll"])
        self.assertFalse(mc["softLinePrefDismissed"])
        self.assertEqual(mc["calls"], [{"force": True, "opts": {"keepSelection": True, "fresh": True, "quiet": False}}])

        ba = res["boundAllScope"]
        self.assertEqual(ba["r"], {"switched": True, "boundLocked": False})
        self.assertEqual(ba["line"], "new2")
        self.assertEqual(ba["dispatchLine"], "a")

        bc = res["boundCurrentScope"]
        self.assertEqual(bc["r"], {"switched": False, "boundLocked": True})
        self.assertEqual(bc["line"], "a")
        self.assertEqual(bc["dispatchLine"], "a")
        self.assertEqual(len(bc["calls"]), 1)
        self.assertTrue(bc["calls"][0]["opts"]["fresh"])

        ed = res["edit"]
        self.assertEqual(ed["r"], {"switched": False, "boundLocked": False})
        self.assertEqual(ed["line"], "a")
        self.assertEqual(len(ed["calls"]), 1)

        ob = res["offBotLoaded"]
        self.assertEqual(ob["r"], {"switched": False, "boundLocked": False})
        self.assertEqual(ob["line"], "a")
        self.assertEqual(ob["calls"], [{"force": True, "opts": {"keepSelection": True, "fresh": True, "quiet": True}}])

        obu = res["offBotUnloaded"]
        self.assertEqual(obu["r"], {"switched": False, "boundLocked": False})
        self.assertEqual(obu["calls"], [])


if __name__ == "__main__":
    unittest.main()
