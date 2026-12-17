'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function createViewsBox() {
  const ctx = {
    window: null,
    esc: s => String(s ?? '').replace(/[&<>"']/g, m => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    })[m]),
    ICONS: { copy: '<svg></svg>' },
    atob: globalThis.atob,
  };
  ctx.window = ctx;
  const box = vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../static/views.js'), 'utf8'), box);
  return box;
}

test('stripStreamingProtocolTags hides plain-text and fenced-JSON [VEECO_QUESTION] while preserving code examples', () => {
  const box = createViewsBox();

  const streamingPlain = [
    '22:52 EST 复测，SSH 22 端口仍全部超时。',
    '',
    '[VEECO_QUESTION]',
    '',
    '`vps-003` 的公网 IP 或域名是什么？',
  ].join('\n');
  assert.equal(box.hasStreamingQuestionTag(streamingPlain), true);
  assert.equal(box.stripStreamingProtocolTags(streamingPlain), '22:52 EST 复测，SSH 22 端口仍全部超时。');

  const streamingFencedJson = [
    '已完成现状分析：',
    '[VEECO_QUESTION]',
    '```json',
    '{"question":"导出格式选哪种？","options":[{"label":"CSV"}]}',
    '```',
    '[/VEECO_QUESTION]',
  ].join('\n');
  assert.equal(box.hasStreamingQuestionTag(streamingFencedJson), true);
  assert.equal(box.stripStreamingProtocolTags(streamingFencedJson), '已完成现状分析：');

  const docExplanation = [
    '模型在末尾输出 `[VEECO_QUESTION]{"question":"..."}[/VEECO_QUESTION]` 时会自动渲染为交互卡：',
    '',
    '```text',
    '[VEECO_QUESTION]',
    '这三台 VPS 是哪家供应商的？',
    '[/VEECO_QUESTION]',
    '```',
  ].join('\n');
  assert.equal(box.hasStreamingQuestionTag(docExplanation), false);
  assert.equal(box.stripStreamingProtocolTags(docExplanation), docExplanation);
});

test('markdown renders historical leaked plain-text and JSON [VEECO_QUESTION] blocks as inline QA cards without raw tags', () => {
  const box = createViewsBox();

  const turn1 = [
    'CubeCloud 已从本次排查排除。',
    '',
    '`vps-003` 在本机没有对应的 SSH 别名，主机名也无法解析。',
    '',
    '[VEECO_QUESTION]',
    '',
    '`vps-003` 的公网 IP 或域名是什么？如果 SSH 用的不是 22 端口，也请一起发我。',
    '',
    '[/VEECO_QUESTION]',
  ].join('\n');
  const html1 = box.markdown(turn1);
  assert.ok(!html1.includes('[VEECO_QUESTION]'), `Raw opening tag leaked: ${html1}`);
  assert.ok(!html1.includes('[/VEECO_QUESTION]'), `Raw closing tag leaked: ${html1}`);
  assert.ok(html1.includes('class="ap-qa-inline-card"'), `Expected inline QA card: ${html1}`);
  assert.ok(html1.includes('vps-003</code> 的公网 IP 或域名是什么？'), `Expected inline code inside QA card: ${html1}`);
  assert.ok(html1.includes('data-qa-inline-focus="1"'), `Expected focus reply action: ${html1}`);
  assert.ok(!/\sstyle="/i.test(html1), `Inline style violated CSP: ${html1}`);

  const withOptions = [
    '请确认供应商：',
    '[VEECO_QUESTION]{"question":"这三台 VPS 是哪家供应商的？","options":[{"label":"阿里云","recommended":true},{"label":"腾讯云"}]}[/VEECO_QUESTION]',
  ].join('\n');
  const html2 = box.markdown(withOptions);
  assert.ok(!html2.includes('[VEECO_QUESTION]'));
  assert.ok(html2.includes('class="ap-qa-inline-card"'));
  assert.ok(html2.includes('data-qa-inline-fill="阿里云"'));
  assert.ok(html2.includes('ap-qa-opt-rec'));

  // Code fence & inline backtick examples stay literal code and do NOT render as .ap-qa-inline-card
  const docMd = [
    '协议示例：`[VEECO_QUESTION]...[/VEECO_QUESTION]`',
    '',
    '```text',
    '[VEECO_QUESTION]',
    '示例问题？',
    '[/VEECO_QUESTION]',
    '```',
  ].join('\n');
  const htmlDoc = box.markdown(docMd);
  assert.ok(!htmlDoc.includes('ap-qa-inline-card'), `Code example should not become QA card: ${htmlDoc}`);
  assert.ok(htmlDoc.includes('[VEECO_QUESTION]'));
});

test('historical card recovers a single complete question inside an unclosed batch', () => {
  const box = createViewsBox();
  const title = '最倾向哪种设计？';
  const labels = ['组合', '战报', '沙盘', '实况'];
  const raw = '{"questions":[' + JSON.stringify({
    question: title,
    options: labels.map((label, index) => ({label, recommended: index === 0})),
    category: 'preference',
  });
  const html = box.markdown('[VEECO_QUESTION]' + raw + '[/VEECO_QUESTION]');
  assert.ok(html.includes(title));
  for (const label of labels) assert.ok(html.includes('data-qa-inline-fill="' + label + '"'));
  assert.ok(html.includes('ap-qa-opt-rec'));
  assert.ok(!html.includes('"questions"'));
  const incomplete = box.parseInlineVeecoQuestionPayload(raw.slice(0, 32));
  assert.equal(incomplete.questions[0].options.length, 0);
  assert.ok(!incomplete.questions[0].question.includes('"questions"'));
});

test('stripStreamingProtocolTags and markdown strip DeepSeek DSML / XML tool tags while preserving code examples and composer overflow-x rules', () => {
  const box = createViewsBox();

  const leakedDsml = [
    '<｜｜DSML｜｜ calls>',
    '<｜｜DSML｜｜ invoke name="query_workbench">',
    '<｜｜DSML｜｜ parameter name="slots" string="false">["goals", "today", "deliverables", "running"]</｜｜DSML｜｜ parameter>',
    '</｜｜DSML｜｜ invoke>',
    '</｜｜DSML｜｜ calls>',
  ].join('\n');
  assert.equal(box.stripStreamingProtocolTags(leakedDsml), '');
  assert.equal(box.markdown(leakedDsml), '');

  const mixedSettled = '先帮你查一下当前状态：\n\n' + leakedDsml + '\n\n查询完毕：当前没有开启的 Grok Bot 例程，有 1 个任务排队中。\n\n[VEECO_QUESTION]{"question":"需要现在开启吗？","options":[{"label":"开启"}]}[/VEECO_QUESTION]';
  const settledStream = box.stripStreamingProtocolTags(mixedSettled);
  assert.ok(settledStream.includes('先帮你查一下当前状态：'));
  assert.ok(settledStream.includes('查询完毕：当前没有开启的 Grok Bot 例程'));
  assert.ok(!settledStream.includes('DSML'));
  const settledHtml = box.markdown(mixedSettled);
  assert.ok(settledHtml.includes('先帮你查一下当前状态：'));
  assert.ok(settledHtml.includes('查询完毕：当前没有开启的 Grok Bot 例程'), `Trailing prose wiped after closed DSML: ${settledHtml}`);
  assert.ok(settledHtml.includes('class="ap-qa-inline-card"'), `Trailing QA card wiped after closed DSML: ${settledHtml}`);
  assert.ok(!settledHtml.includes('DSML'));
  assert.ok(!settledHtml.includes('query_workbench'));

  // Streaming character-by-character across every single frame MUST NEVER leak DSML tags or inner parameter payloads
  const fullStream = '正在检查状态：\n\n' + leakedDsml;
  for (let i = 1; i <= fullStream.length; i++) {
    const frameOut = box.stripStreamingProtocolTags(fullStream.slice(0, i));
    assert.ok(!frameOut.includes('DSML'), `Frame ${i} leaked DSML: ${frameOut}`);
    assert.ok(!frameOut.includes('query_workbench'), `Frame ${i} leaked tool name: ${frameOut}`);
    assert.ok(!frameOut.includes('["goals"'), `Frame ${i} leaked parameter payload: ${frameOut}`);
  }
  // Settled markdown on truncated mid-parameter DSML MUST ALSO strip the entire unclosed tail cleanly
  const truncatedSettled = '正在检查状态：\n\n<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="query_workbench">\n<｜｜DSML｜｜ parameter name="slots" string="false">["goals", "today"';
  const truncHtml = box.markdown(truncatedSettled);
  assert.ok(truncHtml.includes('正在检查状态：'));
  assert.ok(!truncHtml.includes('DSML'), `Truncated settled HTML leaked DSML: ${truncHtml}`);
  assert.ok(!truncHtml.includes('goals'), `Truncated settled HTML leaked param payload: ${truncHtml}`);

  assert.equal(box.stripStreamingProtocolTags('满足 a < b 且延迟 < 10ms'), '满足 a < b 且延迟 < 10ms');
  assert.equal(box.stripStreamingProtocolTags('HTML 标签如 <t'), 'HTML 标签如 <t');
  const codeDoc = '若模型输出 `<｜｜DSML｜｜ calls>` 或：\n```xml\n' + leakedDsml + '\n```';
  assert.equal(box.stripStreamingProtocolTags(codeDoc), codeDoc);
  const codeDocHtml = box.markdown(codeDoc);
  assert.ok(codeDocHtml.includes('DSML'));

  // Composer zoom horizontal-scrollbar guard in app.css
  const css = fs.readFileSync(path.join(__dirname, '../static/app.css'), 'utf8');
  assert.match(css, /\.session-composer-box\{[^}]*grid-template-columns:minmax\(0,1fr\)/);
  assert.match(css, /\.session-composer-box textarea\{[^}]*overflow-x:hidden/);
  assert.match(css, /\.kb-mention-wrap\s*\{[^}]*overflow-x:\s*hidden/);
  assert.match(css, /::-webkit-scrollbar\{width:6px;height:0\}/);
});
