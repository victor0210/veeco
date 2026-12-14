const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function board() {
  const ctx = vm.createContext({
    window: {}, data: {}, line: '', ICONS: {}, lineName: id => ctx.data.lines?.find(l => l.id === id)?.name || id, esc: String,
    terminalInfo: () => ({}), render() {},
    scoped: rows => rows.filter(row => !ctx.line || row.line === ctx.line),
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/mobile_codex.js'), 'utf8'), ctx);
  return {
    command: ctx.handleMobileCommand,
    menu: ctx.renderMobilePopMenuHtml,
    check(data, expected, text) {
      ctx.data = data;
      const html = ctx.mobileHomeView();
      const selected = [...html.matchAll(/class="mc-filter-pill is-active" data-cmd="mhomefilter" data-key="(\w+)"/g)];
      assert.deepEqual(selected.map(m => m[1]), [expected]);
      assert.ok(html.includes(text), 'Missing board content: ' + text);
      return html;
    },
  };
}

const running = { id: 't1', line: 'a', title: 'running task', status: 'running' };
const done = { id: 't2', line: 'a', title: 'delivery item', status: 'done' };
const goal = { id: 'g1', line: 'b', title: 'goal item', status: 'active' };
const candidate = { id: 'c1', line: 'b', title: 'decision item' };

test('overview updates after a late snapshot and skips empty or archived sections', () => {
  const { check } = board();
  check({}, 'all', '暂无任务或专项');
  const html = check({ tasks: [running], goals: [goal] }, 'all', running.title);
  assert.ok(html.includes(goal.title));
  assert.doesNotMatch(html, /暂无|近期完成|待确认 \(/);
  check({ tasks: [{ ...running, status: 'paused' }] }, 'all', '已暂停');
  check({ tasks: [{ ...running, archived_at: 1 }], goals: [{ ...goal, status: 'archived' }] }, 'all', '暂无任务或专项');
});

test('overview lists two latest completions, decisions, running tasks and goals in order', async () => {
  const { check, command } = board();
  const tasks = [running, { ...done, delivered_at: 1, updated: 10 },
    { ...done, id: 'x', title: 'older', delivered_at: 2 },
    { ...done, id: 'y', title: 'newest', delivered_at: 3, acked_at: 4 }];
  const data = { tasks, goals: [goal], candidates: [candidate] };
  const html = check(data, 'all', '近期完成');
  const titles = ['newest', 'older', candidate.title, running.title, goal.title];
  let pos = 0;
  for (const title of titles) {
    assert.ok(html.indexOf(title) > pos, title);
    pos = html.indexOf(title);
    assert.equal(pos, html.lastIndexOf(title));
  }
  assert.ok(!html.includes(done.title));
  await command('mdelivfilter', 'all');
  check(data, 'deliveries', done.title);
});

test('manual selection survives updates and resets when changing project', async () => {
  const { check, command } = board();
  const data = { tasks: [running], goals: [goal] };
  check(data, 'all', running.title);
  await command('mhomefilter', 'goals');
  check({ ...data, candidates: [candidate] }, 'goals', goal.title);
  await command('msetline', 'a');
  check({ ...data, candidates: [candidate] }, 'all', running.title);
  await command('msetline', 'b');
  check(data, 'all', goal.title);
});

test('delivery subfilters and archive remain explicit choices', async () => {
  const { check, command } = board();
  check({ tasks: [done] }, 'all', done.title);
  await command('mdelivfilter', 'artifacts');
  check({ tasks: [running, done] }, 'deliveries', '暂无带产物的交付');
  await command('mtogglearch');
  check({ tasks: [{ ...running, archived_at: 1 }] }, 'all', running.title);
  await command('mtogglearch');
  await command('msetline', 'a');
  check({ tasks: [done] }, 'all', done.title);
});

test('workflow gates, questions, plans and blocked tasks appear alongside running work', () => {
  const { check } = board();
  const gate = { run_id: 'r1', workflow_name: 'review gate' };
  check({ tasks: [running], pending_workflow_gates: [gate] }, 'all', gate.workflow_name);
  for (const reason of ['agent_question', 'plan_confirm', 'blocked']) {
    const task = { id: 'question', status: reason === 'blocked' ? 'blocked' : 'waiting', reason, title: reason };
    check({ tasks: [running, task] }, 'all', task.title);
  }
  check({ tasks: [running], candidates: [{ ...candidate, archived_at: 1 }] }, 'all', running.title);
});

test('manual decisions exclude deliveries and paused tasks, history is still reachable', async () => {
  const { check, command } = board();
  const data = { tasks: [done, { ...running, status: 'paused' }] };
  await command('mhomefilter', 'attention');
  const html = check(data, 'attention', '暂无待确认任务');
  assert.ok(!html.includes(done.title) && !html.includes(running.title));
  await command('mhomefilter', 'history');
  assert.ok(check(data, 'all', done.title).includes(running.title));
});

test('the project name opens its own picker and More keeps view actions separate', async () => {
  const { check, command, menu } = board();
  const data = { lines: [{ id: 'a', name: '项目甲' }], tasks: [running] };
  const header = () => check(data, 'all', running.title).match(/<header[^>]*>(.*?)<\/header>/s)[1];
  assert.doesNotMatch(header(), /看板|is-line-pill/);
  assert.match(header(), /mprojectmenu"[^>]*aria-expanded="false"><span>全部项目/);
  await command('mprojectmenu');
  assert.match(header(), /mprojectmenu"[^>]*aria-expanded="true"/);
  assert.match(menu(), /筛选项目.*全部项目.*项目甲/);
  assert.doesNotMatch(menu(), /视图与排序/);
  await command('msetline', 'a');
  assert.equal(menu(), '');
  assert.match(header(), /<span>项目甲<\/span>/);
  await command('mhomemenu');
  assert.match(menu(), /视图与排序.*已归档任务/);
  assert.doesNotMatch(menu(), /msetline/);
  await command('mprojectmenu');
  await command('msetline', '');
  assert.match(header(), /<span>全部项目<\/span>/);
});

test('swipe actions respect task status and never bypass confirmation', async () => {
  const { check, command } = board();
  const actions = task => check({ tasks: [task] }, 'all', task.title)
    .match(/<div class="mc-swipe-actions" inert>(.*?)<\/div>/s)[1];
  assert.match(actions(done), /data-cmd="mackdelivery" data-key="t2".*完成/);
  assert.doesNotMatch(actions({ ...done, acked_at: 1 }), /mackdelivery/);
  assert.match(actions(running), /togglepin.*data-cmd="deleteitem" data-key="task:t1"/);
  assert.doesNotMatch(actions(running), /mackdelivery|archive|deleteitemconfirm/);
  assert.match(actions({ ...running, status: 'paused' }), /archive/);
  assert.doesNotMatch(check({ candidates: [candidate] }, 'all', candidate.title), /mc-swipe/);
  await command('mdelivfilter', 'all');
  assert.match(check({ tasks: [done] }, 'deliveries', done.title), /mc-swipe-actions.*mackdelivery.*deleteitem/);
});
