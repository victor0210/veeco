const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const box=vm.createContext({
  esc:s=>String(s??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[m]),
});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/views.js'),'utf8'),box);
const clues=(...messages)=>JSON.parse(JSON.stringify(box.issuePreview(messages)));

test('mixed Feishu chat puts concrete signals ahead of IDs, attachments and usage digests',()=>{
  const topics=clues('12345678901','![Image](img_v3_example) @测试 目前不支持的平台',
    '【示例渠道用量日报】导出报错数量 9','<p>落地页提交报错 Lack of entitlements</p>',
    '这个页面流量下降。多次出现报错弹窗：lack of entitlements。',
    '其余任务完成了，这一个任务卡住了。','收到');
  assert.equal(topics.length,2);
  assert.deepEqual(topics[0].refs,[3,4]);
  assert.match(topics[0].title,/权限报错/);
  assert.match(topics[1].title,/卡住/);
  assert.ok(topics.every(t=>!/[<>]|img_v3/.test(t.sentence)));
});

test('ticket evidence retains original indexes and distinct cases',()=>{
  const topics=clues('001','甲方：A-101 导出超时。','已补充 A-101 日志','乙方：B-102 导出超时。');
  assert.deepEqual(topics.map(t=>t.refs),[[1,2],[3]]);
});

test('no evidence, including explicit negatives, does not generate an issue',()=>{
  assert.deepEqual(clues('123456789','![Image](img_v3_test)','看看哈','客户没有报错','https://example.invalid/foo','目前不支持的平台'),[]);
});

test('markdown auto-links backtick URLs, domains, and bare URLs without linking filenames or XSS schemes',()=>{
  const out=box.markdown([
    '- API：`https://api.x.ai/v1`，入口 `grok.com` 和 `api.x.ai/v1/models`',
    '- 状态页：https://status.x.ai ，以及配置 `config.py` / `XAI_API_KEY` / `Python.app` / `javascript:alert(1)`',
    '- 邮箱：`service@x.ai` 或 401 `401 unauthenticated`'
  ].join('\n'));
  assert.match(out,/<a class="md-code-link" href="https:\/\/api\.x\.ai\/v1" target="_blank" rel="noopener noreferrer"><code>https:\/\/api\.x\.ai\/v1<\/code>/);
  assert.match(out,/<a class="md-code-link" href="https:\/\/grok\.com" target="_blank" rel="noopener noreferrer"><code>grok\.com<\/code>/);
  assert.match(out,/<a class="md-code-link" href="https:\/\/api\.x\.ai\/v1\/models" target="_blank" rel="noopener noreferrer"><code>api\.x\.ai\/v1\/models<\/code>/);
  assert.match(out,/<a class="md-link" href="https:\/\/status\.x\.ai" target="_blank" rel="noopener noreferrer">https:\/\/status\.x\.ai/);
  assert.match(out,/<code class="md-inline-code">config\.py<\/code>/);
  assert.match(out,/<code class="md-inline-code">XAI_API_KEY<\/code>/);
  assert.match(out,/<code class="md-inline-code">Python\.app<\/code>/);
  assert.match(out,/<code class="md-inline-code">javascript:alert\(1\)<\/code>/);
  assert.match(out,/<code class="md-inline-code">service@x\.ai<\/code>/);
  assert.doesNotMatch(out,/href="javascript:/i);
});

test('markdown renders local file references as semantic quick-link chips and preserves web and artifact links',()=>{
  const out=box.markdown([
    '[发送逻辑](/Users/example/apliot/static/app.js:8258)',
    '[配置](</Volumes/Work Drive/app.toml>)',
    '[日志](file:///tmp/run.log)',
    '[源码](/workspace/app.py:12:4)',
    '[server.py](file:///Users/humengtao/Documents/ChatGPT/apliot/workbench/server.py#L2922-L2929)',
    '相对路径 `workbench/handoff.py#L10-L40` 与 [设计规范](docs/设计规范.md)',
    '[报告](/api/artifact/demo/preview)',
    '[说明](https://example.com/docs)',
  ].join('\n'));
  // Custom Chinese label kept before semantic chip; no raw file:///Users/... dump
  assert.match(out,/发送逻辑 <button type="button" class="md-file-ref" data-cmd="ctxpreviewsrc" data-src-path="\/Users\/example\/apliot\/static\/app\.js" data-line-start="8258" data-line-end="8258"/);
  assert.match(out,/<span class="ft-ico is-js"[^>]*>JS<\/span>.*<span class="md-file-ref-name">app\.js<\/span><span class="md-file-ref-loc">:8258<\/span>/);
  assert.match(out,/data-src-path="\/Volumes\/Work Drive\/app\.toml"/);
  assert.match(out,/data-src-path="\/tmp\/run\.log"/);
  assert.match(out,/data-src-path="\/workspace\/app\.py" data-line-start="12" data-line-end="12"/);
  // Deduplicated filename chip with line range
  assert.match(out,/data-src-path="\/Users\/humengtao\/Documents\/ChatGPT\/apliot\/workbench\/server\.py" data-line-start="2922" data-line-end="2929"/);
  assert.match(out,/<span class="ft-ico is-py"[^>]*>PY<\/span>.*<span class="md-file-ref-name">server\.py<\/span><span class="md-file-ref-loc">:2922-2929<\/span>/);
  assert.doesNotMatch(out,/server\.py <code class="md-inline-code">file:\/\//);
  // Backtick relative path with dir & relative markdown link become quick-link chips
  assert.match(out,/data-src-path="workbench\/handoff\.py" data-line-start="10" data-line-end="40"/);
  assert.match(out,/设计规范 <button type="button" class="md-file-ref" data-cmd="ctxpreviewsrc" data-src-path="docs\/设计规范\.md"/);
  // No dead <a href="file://..."> or <a href="/Users/..."> links; web & artifact links preserved
  assert.deepEqual([...out.matchAll(/href="([^"]+)"/g)].map(([,href])=>href),[
    '/api/artifact/demo/preview', 'https://example.com/docs',
  ]);
});

test('markdown code and diff blocks show semantic language badges, file quick links, and function highlighting',()=>{
  const out=box.markdown([
    '```python',
    '# workbench/handoff.py',
    'total_chars = len(title) + sum(len(tr["text"]) for tr in turns)',
    'used_tokens = max(1, math.ceil(total_chars / 2.2))',
    '```',
    '',
    '```diff',
    '--- a/workbench/handoff.py',
    '+++ b/workbench/handoff.py',
    '@@ -10,2 +12,2 @@',
    '-old_val = 1',
    '+new_val = 2',
    '```',
  ].join('\n'));
  assert.match(out,/<div class="md-code-head"><span class="md-code-head-left"><span class="ft-ico is-py"[^>]*>PY<\/span><span class="md-code-lang">python<\/span><button type="button" class="md-code-file-btn" data-cmd="ctxpreviewsrc" data-src-path="workbench\/handoff\.py"/);
  assert.match(out,/<span class="tok-fn">len<\/span>/);
  assert.match(out,/<span class="tok-fn">ceil<\/span>/);
  assert.match(out,/<span class="tok-ctrl">for<\/span>/);
  assert.match(out,/<span class="tok-kw">in<\/span>/);
  assert.match(out,/<button type="button" class="md-diff-file-btn" data-cmd="ctxpreviewsrc" data-src-path="workbench\/handoff\.py" data-line-start="12"/);

  const suppressed=box.markdown([
    '改动说明：已更新 `workbench/handoff.py`。',
    '',
    '```diff',
    '--- a/workbench/handoff.py',
    '+++ b/workbench/handoff.py',
    '@@ -10,2 +12,2 @@',
    '-old_val = 1',
    '+new_val = 2',
    '```',
  ].join('\n'),{suppressDiff:true});
  assert.doesNotMatch(suppressed,/md-diff-card/);
  assert.match(suppressed,/改动说明/);
});

test('markdown table assigns col-compact, col-wide, and alignment classes',()=>{
  const out=box.markdown([
    '| 页/位次 | 产品名称 | 展示域名与路径 (`<cite>`) | 类型 | 核心定位（据页面摘要/评分） |',
    '|:---:|---|---|---:|---|',
    '| P1-#1 | HeyGen | `www.heygen.com` > translate | 自然结果 | 175+ 语言与方言 AI 视频翻译与配音，无需配音演员 |',
    '| P1-#2 | HappyScribe | `www.happyscribe.com` > Transcription | 自然结果 | 80+ 语言视频翻译与转写，支持 MP4/MOV/YouTube 链接（4.6/1,426 · Free） |'
  ].join('\n'));
  assert.match(out,/<th class="col-center col-compact">页\/位次<\/th>/);
  assert.match(out,/<td class="col-center col-compact">P1-#1<\/td>/);
  assert.match(out,/<th class="col-right col-compact">类型<\/th>/);
  assert.match(out,/<td class="col-right col-compact">自然结果<\/td>/);
  assert.match(out,/<td class="col-wide">175\+ 语言与方言 AI 视频翻译与配音，无需配音演员<\/td>/);
  assert.match(out,/<a class="md-code-link" href="https:\/\/www\.happyscribe\.com"/);
  const twoCol=box.markdown([
    '| 板块 | 核心要点 |',
    '| --- | --- |',
    '| 定位与主流程 | 面向英语授课场景的个人学生，主链路覆盖录课、双语讲义与复习导出。 |',
    '| 技术与异常恢复（G、J、M） | 媒体落盘优先于 AI，断网不中断本地录课，恢复后按分片补录补译。 |',
  ].join('\n'));
  assert.match(twoCol,/<table class="doc-table is-two-col">/);
  assert.match(twoCol,/<th class="col-label">板块<\/th>/);
  assert.match(twoCol,/<td class="col-label">技术与异常恢复（G、J、M）<\/td>/);
});

test('markdown wraps safe local inline images in imgpreview trigger',()=>{
  const out=box.markdown('图标：![icon](/api/attachments/sample.png)');
  assert.match(out,/<button type="button" class="md-img-trigger is-inline" data-cmd="imgpreview" data-key="\/api\/attachments\/sample\.png" data-caption="icon"/);
  assert.match(out,/<img class="md-img-inline" src="\/api\/attachments\/sample\.png"/);
});

test('extractResultDigest preserves long headline without truncation and keeps underscores',()=>{
  const officeBox=vm.createContext({
    window:{addEventListener(){},matchMedia:()=>({matches:false})},
    document:{addEventListener(){}},
    localStorage:{getItem:()=>null,setItem(){}},
    navigator:{},
    URL,
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/office.js'),'utf8'),officeBox);
  const longText='**核心结论**：2026-11-30 00:43–00:44 EST 实测 Google 搜索 video translator 前两页共返回 19 条自然结果（0 条 Sponsored 广告），其中第 1 页 9 条、第 2 页 10 条；去重后为 18 个唯一页面/域名（Vidnoz AI 跨页重复），按品类可分为 AI 视频配音/唇形同步（HeyGen、Elai、VMEG）与在线字幕/音轨翻译（HappyScribe、Clideo），完整表已存 `video_translator_google_top2.csv`。';
  const digest=officeBox.extractResultDigest(longText);
  assert.match(digest.headline,/按品类可分为 AI 视频配音/);
  assert.match(digest.headline,/video_translator_google_top2\.csv。$/);
  assert.doesNotMatch(digest.headline,/…$/);
  assert.ok(digest.headlineShort.length<=150);
  assert.ok(digest.headlineShort.endsWith('…'));
});

test('markdown preserves nested bullet and ordered list hierarchy',()=>{
  const out=box.markdown([
    '- **全站前端统一接入**：',
    '  - 在 `views.js` 新增解析器',
    '  - 在 `agent.js` 补齐预览条',
    '- **验证与实机状态**：',
    '  1. 离线回归全通',
    '  2. 本机服务已重启',
  ].join('\n'));
  assert.match(out,/<ul><li><strong>全站前端统一接入<\/strong>：<ul><li>在 <code class="md-inline-code">views\.js<\/code> 新增解析器<\/li><li>在 <code class="md-inline-code">agent\.js<\/code> 补齐预览条<\/li><\/ul><\/li><li><strong>验证与实机状态<\/strong>：<ol><li>离线回归全通<\/li><li>本机服务已重启<\/li><\/ol><\/li><\/ul>/);

  const resumedOl=box.markdown([
    '1. 第一步',
    '2. 第二步：',
    '```bash',
    'python3 /very/long/path/reset_now.py',
    '```',
    '3. 第三步',
    '4. 第四步',
  ].join('\n'));
  assert.match(resumedOl,/<ol start="3"><li>第三步<\/li><li>第四步<\/li><\/ol>/);
});

test('extractClipboardImageFiles deduplicates items/files and macOS PNG+TIFF screenshot pairs',()=>{
  const f1={name:'image.png',size:4200,type:'image/png',lastModified:1001};
  const f2={name:'image.png',size:4200,type:'image/png',lastModified:1002};
  const res1=box.extractClipboardImageFiles({
    items:[{kind:'file',type:'image/png',getAsFile:()=>f1}],
    files:[f2],
  });
  assert.equal(res1.length,1);

  const fTiff={name:'image.tiff',size:98000,type:'image/tiff',lastModified:1003};
  const res2=box.extractClipboardImageFiles({
    items:[
      {kind:'file',type:'image/png',getAsFile:()=>f1},
      {kind:'file',type:'image/tiff',getAsFile:()=>fTiff},
    ],
    files:[],
  });
  assert.equal(res2.length,1);
  assert.equal(res2[0].type,'image/png');

  const multi=box.extractClipboardImageFiles({
    items:[
      {kind:'file',type:'image/png',getAsFile:()=>({name:'a.png',size:100,type:'image/png',lastModified:1})},
      {kind:'file',type:'image/png',getAsFile:()=>({name:'b.png',size:200,type:'image/png',lastModified:2})},
    ],
    files:[],
  });
  assert.equal(multi.length,2);
});

test('markdown assigns restrained semantic classes to commands, routes, runtime paths, and pass checks',()=>{
  const out=box.markdown(
    '运行 `python3 -m py_compile`、`node --check static/*.js`，检查 `/api/state` 与 `file://`，核对 `.runtime/workbench.sqlite3` 满足 `PRAGMA integrity_check = ok`，普通标识 `used_tokens` 与 `8551fd9` 保持中性。'
  );
  assert.match(out,/<code class="md-inline-code is-cmd">python3 -m py_compile<\/code>/);
  assert.match(out,/<code class="md-inline-code is-cmd">node --check static\/\*\.js<\/code>/);
  assert.match(out,/<code class="md-inline-code is-route">\/api\/state<\/code>/);
  assert.match(out,/<code class="md-inline-code is-route">file:\/\/<\/code>/);
  assert.match(out,/<code class="md-inline-code is-path">\.runtime\/workbench\.sqlite3<\/code>/);
  assert.match(out,/<code class="md-inline-code is-ok">PRAGMA integrity_check = ok<\/code>/);
  assert.match(out,/<code class="md-inline-code">used_tokens<\/code>/);
  assert.match(out,/<code class="md-inline-code">8551fd9<\/code>/);
});

test('markdown parses CommonMark double-backtick inline code without breaking bold or trailing code spans',()=>{
  const raw='解析路径（如 `` `docs/设计规范.md` ``、`` `workbench/handoff.py#L10-L40` ``），渲染为**语义文件胶囊**（`.md-file-ref`）：';
  const out=box.markdown(raw);
  assert.match(out,/<code class="md-inline-code">`docs\/设计规范\.md`<\/code>/);
  assert.match(out,/<code class="md-inline-code">`workbench\/handoff\.py#L10-L40`<\/code>/);
  assert.match(out,/<strong>语义文件胶囊<\/strong>/);
  assert.match(out,/<code class="md-inline-code">\.md-file-ref<\/code>/);
  assert.doesNotMatch(out,/<code class="md-inline-code">\s*<\/code>/);
});

test('stabilizeStreamingMarkdown suppresses unclosed URL/backtick/bold/table/fence reflow flashes',()=>{
  // 1) Unclosed markdown link URL must not dump raw `(file:///...)`
  const unclosedLink='已追加至 [产品工程记录.md:2497-2500](file:///Users/humengtao/Documents/ChatGPT/apliot/docs/产品工程';
  const linkHtml=box.markdown(box.stabilizeStreamingMarkdown(unclosedLink));
  assert.doesNotMatch(linkHtml,/file:\/\/\//);
  assert.match(linkHtml,/产品工程记录\.md:2497-2500/);

  // 2) Unclosed inline backtick auto-closes into code pill immediately (no plain text -> chip jump)
  const unclosedCode='执行命令 `node --check static/';
  const codeHtml=box.markdown(box.stabilizeStreamingMarkdown(unclosedCode));
  assert.match(codeHtml,/<code class="md-inline-code is-cmd">node --check static\/<\/code>/);

  // 3) Lone trailing backtick stripped so stray ` does not flash
  assert.equal(box.stabilizeStreamingMarkdown('已完成 `').trim(),'已完成');

  // 4) Unclosed **bold** renders bold immediately from first char
  const unclosedBold='结论：**验证与实机';
  const boldHtml=box.markdown(box.stabilizeStreamingMarkdown(unclosedBold));
  assert.match(boldHtml,/<strong>验证与实机<\/strong>/);

  // 5) Partial block openers (` `` `, `###`, unconfirmed pipe table header) held cleanly
  assert.equal(box.stabilizeStreamingMarkdown('第一段\n``'),'第一段');
  assert.equal(box.stabilizeStreamingMarkdown('第一段\n###'),'第一段');
  assert.equal(box.stabilizeStreamingMarkdown('第一段\n| 列1 | 列2 |'),'第一段');

  // 6) Partial table separator auto-completes into real <table> immediately
  const partialTbl=box.markdown(box.stabilizeStreamingMarkdown('| 列1 | 列2 |\n|---'));
  assert.match(partialTbl,/<table class="doc-table is-two-col">/);

  // 7) Untagged diff block renders as diff card from line 1 (never morphs code -> diff mid-stream)
  const partialDiff=box.markdown(box.stabilizeStreamingMarkdown('```\n--- a/static/app.css\n+++ b/static/app.css\n-.old{color:red}'));
  assert.match(partialDiff,/class="md-diff-card"/);
});

test('markdown renders macOS bundles and launcher scripts as native-open quick chips without false positives',()=>{
  const out=box.markdown([
    '工程：`ios/VeecoMobile/VeecoMobile.xcodeproj`',
    '脚本：`打开iOS工程.command`',
    '应用：`desktop/electron/dist/mac-arm64/Veeco.app`',
    '绝对链接：[VeecoMobile.xcodeproj](file:///Users/humengtao/Documents/ChatGPT/apliot/ios/VeecoMobile/VeecoMobile.xcodeproj)',
    '普通词：`Python.app` 与 `VeecoMobile.xcodeproj`',
  ].join('\n'));
  assert.match(out,/class="md-file-ref is-native-open" data-cmd="ctxpreviewsrc" data-src-path="ios\/VeecoMobile\/VeecoMobile\.xcodeproj" data-native-open="1"/);
  assert.match(out,/<span class="ft-ico is-xcode"[^>]*>XC<\/span><\/span><span class="md-file-ref-name">ios\/VeecoMobile\/VeecoMobile\.xcodeproj<\/span><span class="md-file-ref-ext"/);
  assert.match(out,/class="md-file-ref is-native-open" data-cmd="ctxpreviewsrc" data-src-path="打开iOS工程\.command" data-native-open="1"/);
  assert.match(out,/class="md-file-ref is-native-open" data-cmd="ctxpreviewsrc" data-src-path="desktop\/electron\/dist\/mac-arm64\/Veeco\.app" data-native-open="1"/);
  assert.match(out,/<span class="ft-ico is-app"[^>]*>APP<\/span>/);
  assert.match(out,/data-src-path="\/Users\/humengtao\/Documents\/ChatGPT\/apliot\/ios\/VeecoMobile\/VeecoMobile\.xcodeproj" data-native-open="1"/);
  // Bare Python.app or directory-less .xcodeproj stays inline code (not false link)
  assert.match(out,/<code class="md-inline-code">Python\.app<\/code>/);
  assert.match(out,/<code class="md-inline-code">VeecoMobile\.xcodeproj<\/code>/);
});
