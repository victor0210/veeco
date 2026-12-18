'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');

function extractFunction(src, name) {
  const re = new RegExp(`^function ${name}\\([^)]*\\)\\s*\\{[\\s\\S]*?^\\}`, 'm');
  const m = src.match(re);
  assert.ok(m, `expected top-level function ${name} to exist`);
  return m[0];
}

function loadGoalScheduleHelpers(sandboxOverrides = {}) {
  const botGoalsSrc = fs.readFileSync(path.join(ROOT, 'static', 'bot_goals.js'), 'utf8');
  const code = [
    extractFunction(botGoalsSrc, '_bgtEsc'),
    extractFunction(botGoalsSrc, '_bgtGoalSchedules'),
    extractFunction(botGoalsSrc, 'renderGoalSchedulesSectionHtml'),
  ].join('\n\n');
  const ctx = {
    goalUiText: s => s,
    formatScheduleNext: s => {
      if (s.status === 'paused') return '已暂停';
      if (s.status === 'completed') return '已完成';
      return s.next_run_at ? `下次 ${s.next_run_at}` : '等待触发';
    },
    ...sandboxOverrides,
  };
  vm.createContext(ctx);
  vm.runInContext(code, ctx);
  return ctx;
}

test('aggregates direct, legacy goal_due, and goal-task schedules and sorts by status/next_run_at', () => {
  const ctx = loadGoalScheduleHelpers({
    data: {
      tasks: [{ id: 't-data', goal: 'g1' }],
      candidates: [],
      schedules: [
        { id: 's-done', title: '已完成', session_kind: 'goal', session_id: 'g1', status: 'completed', next_run_at: 0, updated: 50 },
        { id: 's-paused', title: '已暂停', session_kind: 'goal', session_id: 'g1', status: 'paused', next_run_at: 100, updated: 40 },
        { id: 's-late', title: '晚执行', session_kind: 'task', session_id: 't-node', session_title: '节点任务', status: 'active', next_run_at: 300, updated: 30 },
        { id: 's-early', title: '早执行', session_kind: 'goal', session_id: 'g1', status: 'active', next_run_at: 200, updated: 20 },
        { id: 's-legacy', title: '旧到期复盘', session_kind: '', session_id: '', request_key: 'goal_due_g1', status: 'active', next_run_at: 250, updated: 10 },
        { id: 's-data-task', title: '派生任务定时', session_kind: 'task', session_id: 't-data', session_title: '派生任务', status: 'active', next_run_at: 275, updated: 15 },
        { id: 's-other-goal', title: '无关专项', session_kind: 'goal', session_id: 'g2', status: 'active', next_run_at: 10, updated: 99 },
        { id: 's-other-task', title: '无关任务', session_kind: 'task', session_id: 't-other', status: 'active', next_run_at: 10, updated: 99 },
        { id: 's-standalone', title: '独立定时', session_kind: '', session_id: '', status: 'active', next_run_at: 10, updated: 99 },
      ],
    },
  });
  const goal = {
    id: 'g1',
    status: 'active',
    tasks: [],
    nodes: [{ id: 'n1', task_id: 't-node' }],
  };
  const ids = Array.from(ctx._bgtGoalSchedules(goal), s => s.id);
  assert.deepEqual(ids, ['s-early', 's-legacy', 's-data-task', 's-late', 's-paused', 's-done']);
});

test('prefers live data.schedules over stale g.schedules and falls back when absent', () => {
  const goalWithStale = {
    id: 'g1',
    status: 'active',
    schedules: [{ id: 's-stale', title: '已删除', session_kind: 'goal', session_id: 'g1', status: 'active', next_run_at: 100 }],
  };
  const liveCtx = loadGoalScheduleHelpers({ data: { schedules: [] } });
  assert.deepEqual(Array.from(liveCtx._bgtGoalSchedules(goalWithStale)), []);

  const fallbackCtx = loadGoalScheduleHelpers({ data: {} });
  assert.deepEqual(Array.from(fallbackCtx._bgtGoalSchedules(goalWithStale), s => s.id), ['s-stale']);
});

test('renders strict-CSP escaped HTML, empty states, and archived guard', () => {
  const ctx = loadGoalScheduleHelpers({
    data: {
      schedules: [
        {
          id: 's1',
          title: '巡检 <script>alert(1)</script>',
          summary: '每天 09:00',
          session_kind: 'goal',
          session_id: 'g1',
          status: 'active',
          next_run_at: 123,
        },
      ],
    },
  });
  const html = ctx.renderGoalSchedulesSectionHtml({ id: 'g1', status: 'active' });
  assert.ok(html.includes('关联定时任务'));
  assert.ok(html.includes('data-cmd="schedfromsession"'));
  assert.ok(html.includes('data-key="goal:g1"'));
  assert.ok(html.includes('data-cmd="schededit"'));
  assert.ok(html.includes('data-cmd="schedopen"'));
  assert.ok(!html.includes('<script>'));
  assert.ok(html.includes('&lt;script&gt;'));
  assert.ok(!/\bstyle\s*=/i.test(html), 'must not contain inline style');
  assert.ok(!/<select\b/i.test(html), 'must not contain bare select');

  const archivedHtml = ctx.renderGoalSchedulesSectionHtml({ id: 'g1', status: 'archived' });
  assert.ok(!archivedHtml.includes('data-cmd="schedfromsession"'));

  const emptyCtx = loadGoalScheduleHelpers({ data: { schedules: [] } });
  assert.ok(emptyCtx.renderGoalSchedulesSectionHtml({ id: 'g1', status: 'active' }).includes('暂无关联定时任务'));
  assert.equal(emptyCtx.renderGoalSchedulesSectionHtml({ id: 'g1', status: 'active' }, { hideWhenEmpty: true }), '');
});

test('goal detail views wire renderGoalSchedulesSectionHtml', () => {
  const botGoals = fs.readFileSync(path.join(ROOT, 'static', 'bot_goals.js'), 'utf8');
  const goalJourney = fs.readFileSync(path.join(ROOT, 'static', 'goal_journey.js'), 'utf8');
  const goalCanvas = fs.readFileSync(path.join(ROOT, 'static', 'goal_canvas.js'), 'utf8');
  const appJs = fs.readFileSync(path.join(ROOT, 'static', 'app.js'), 'utf8');
  assert.ok(botGoals.includes('renderGoalSchedulesSectionHtml(g)'));
  assert.ok(goalJourney.includes('renderGoalSchedulesSectionHtml(g)'));
  assert.ok(goalCanvas.includes('renderGoalSchedulesSectionHtml(g,{hideWhenEmpty:true})'));
  assert.ok(appJs.includes("sKind==='goal'?'所属专项'"));
  assert.ok(appJs.includes("}else if(sKind==='goal'&&sId){"));
});
