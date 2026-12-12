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
