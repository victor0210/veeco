'use strict';

const debugPanelState = {
  loading: false,
  loadingTask: false,
  overview: null,
  selectedTaskId: '',
  taskDetail: null,
  flowFilter: '',
  statusFilter: '',
  lineFilter: '',
  error: '',
};

function _dbgFmtMs(ms) {
  const v = Number(ms || 0);
  if (!Number.isFinite(v) || v <= 0) return '0ms';
  if (v < 1000) return `${Math.round(v)}ms`;
  const sec = v / 1000;
  if (sec < 60) return `${sec.toFixed(sec >= 10 ? 1 : 2)}s`;
  const m = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  return `${m}m ${String(rem).padStart(2, '0')}s`;
}

function _dbgFmtChars(n) {
  const v = Number(n || 0);
  if (!v) return '0 字';
  if (v >= 10000) return `${(v / 1000).toFixed(1)}k 字`;
  return `${v} 字`;
}

async function loadDebugTaskDetail(tid, { silent = false } = {}) {
  const clean = String(tid || '').trim();
  if (!clean) {
    debugPanelState.taskDetail = null;
    if (page === 'debug' && !silent) render();
    return null;
  }
  debugPanelState.selectedTaskId = clean;
  debugPanelState.loadingTask = true;
  if (page === 'debug' && !silent) render();
  try {
    const rep = await api('/api/debug/task/' + encodeURIComponent(clean));
    if (debugPanelState.selectedTaskId === clean) {
      debugPanelState.taskDetail = rep;
      debugPanelState.error = '';
    }
    return rep;
  } catch (err) {
    if (debugPanelState.selectedTaskId === clean) {
      debugPanelState.error = err?.message || '读取任务诊断失败';
    }
    return null;
  } finally {
    if (debugPanelState.selectedTaskId === clean) {
      debugPanelState.loadingTask = false;
      if (page === 'debug') render();
    }
  }
}

async function loadDebugOverview({ taskId = '', silent = false } = {}) {
  if (taskId) debugPanelState.selectedTaskId = String(taskId).trim();
  debugPanelState.loading = true;
  debugPanelState.error = '';
  if (page === 'debug' && !silent) render();
  try {
    const qs = new URLSearchParams({ limit: '40' });
    if (debugPanelState.lineFilter) qs.set('line', debugPanelState.lineFilter);
    if (debugPanelState.flowFilter) qs.set('flow', debugPanelState.flowFilter);
    if (debugPanelState.statusFilter) qs.set('status', debugPanelState.statusFilter);
    const ov = await api('/api/debug/pipeline?' + qs.toString());
    debugPanelState.overview = ov;
    const list = Array.isArray(ov?.tasks) ? ov.tasks : [];
    const wanted = debugPanelState.selectedTaskId;
    if (wanted) {
      await loadDebugTaskDetail(wanted, { silent: true });
    } else if (list.length) {
      await loadDebugTaskDetail(list[0].id, { silent: true });
    } else {
      debugPanelState.taskDetail = null;
    }
    return ov;
  } catch (err) {
    debugPanelState.error = err?.message || '读取流水线耗时总览失败';
    return null;
  } finally {
    debugPanelState.loading = false;
    if (page === 'debug') render();
  }
}

function openDebugPanel(taskId = '') {
  if (typeof closeSessionMenu === 'function') closeSessionMenu();
  if (typeof closeAutopilotMenu === 'function') closeAutopilotMenu();
  if (typeof settingsOpen !== 'undefined') settingsOpen = false;
  if (typeof officeState !== 'undefined') officeState.theaterOpen = false;
  if (typeof canvasTask !== 'undefined') canvasTask = null;
  if (typeof leaveDetail === 'function') leaveDetail();
  page = 'debug';
  if (taskId) debugPanelState.selectedTaskId = String(taskId).trim();
  render();
  if (typeof resetPageScroll === 'function') resetPageScroll();
  loadDebugOverview({ taskId: debugPanelState.selectedTaskId, silent: false });
}

function _dbgWaterfallSvg(stage, maxMs) {
  const denom = Math.max(1, Number(maxMs || 1));
  const prep = Math.max(0, Number(stage.claim_prep_ms || 0));
  const wall = Math.max(0, Number(stage.runner_wall_ms || 0));
  const ttfo = Math.min(wall, Math.max(0, Number(stage.ttfo_ms || 0)));
  const execOnly = Math.max(0, wall - ttfo);
  const fin = Math.max(0, Number(stage.finish_ms || 0));
  const wPrep = Math.min(100, (prep / denom) * 100);
  const wTtfo = Math.min(100 - wPrep, (ttfo / denom) * 100);
  const wExec = Math.min(100 - wPrep - wTtfo, (execOnly / denom) * 100);
  const wFin = Math.min(100 - wPrep - wTtfo - wExec, (fin / denom) * 100);
  const minVis = (w, raw) => (raw > 0 ? Math.max(0.8, w) : 0);
  const pW = minVis(wPrep, prep);
  const tW = minVis(wTtfo, ttfo);
  const eW = minVis(wExec, execOnly);
  const fW = minVis(wFin, fin);
  const xT = pW;
  const xE = xT + tW;
  const xF = xE + eW;
  const isErr = stage.status === 'error' || stage.status === 'blocked';
  const execCls = isErr ? 'dbg-seg-err' : (stage.status === 'running' ? 'dbg-seg-run' : 'dbg-seg-exec');
  return `<svg class="dbg-wf-svg" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true">
    <rect class="dbg-seg-bg" x="0" y="0" width="100" height="8" rx="4"/>
    ${pW > 0 ? `<rect class="dbg-seg-prep" x="0" y="0" width="${pW.toFixed(2)}" height="8" rx="2"/>` : ''}
    ${tW > 0 ? `<rect class="dbg-seg-ttfo" x="${xT.toFixed(2)}" y="0" width="${tW.toFixed(2)}" height="8" rx="2"/>` : ''}
    ${eW > 0 ? `<rect class="${execCls}" x="${xE.toFixed(2)}" y="0" width="${eW.toFixed(2)}" height="8" rx="2"/>` : ''}
    ${fW > 0 ? `<rect class="dbg-seg-fin" x="${xF.toFixed(2)}" y="0" width="${fW.toFixed(2)}" height="8" rx="2"/>` : ''}
  </svg>`;
}

function _dbgRenderDetailPane(rep) {
  if (debugPanelState.loadingTask && !rep) {
    return `<div class="dbg-empty-pane"><p class="hint ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载任务耗时与路由明细…</span></p></div>`;
  }
  if (!rep) {
    return `<div class="dbg-empty-pane"><h3>选择一个任务查看耗时拆解</h3><p class="hint">左侧列表展示了最近执行任务；点击任意一条可查看阶段瀑布图、冷启动等待、知识库相关性命中/跳过原因与瓶颈诊断。</p></div>`;
  }

  const diags = Array.isArray(rep.diagnostics) ? rep.diagnostics : [];
  const stages = Array.isArray(rep.stages) ? rep.stages : [];
  const rounds = new Map();
  for (const s of stages) {
    const rno = Number(s.round || 1);
    if (!rounds.has(rno)) rounds.set(rno, []);
    rounds.get(rno).push(s);
  }
  const roundEntries = [...rounds.entries()].sort((a, b) => b[0] - a[0]);

  const hiDiags = diags.filter(d => d.severity === 'high' || d.severity === 'warn');
  const infoDiags = diags.filter(d => d.severity !== 'high' && d.severity !== 'warn');
  const renderDiagItem = d => `
    <article class="dbg-diag-item is-${esc(d.severity || 'info')}">
      <div class="dbg-diag-head">
        <span class="dbg-sev-dot is-${esc(d.severity || 'info')}" aria-hidden="true"></span>
        <strong>${esc(d.title || '')}</strong>
        ${Number(d.saving_ms || 0) > 0 ? `<span class="chip">预计可省 ${_dbgFmtMs(d.saving_ms)}</span>` : ''}
      </div>
      <p class="dbg-diag-body">${esc(d.detail || '')}</p>
    </article>`;
  const diagHtml = diags.length
    ? `<section class="dbg-section">
        <h3 class="dbg-sec-title">自动瓶颈诊断 (${diags.length})</h3>
        <div class="dbg-diag-list">${(hiDiags.length ? hiDiags : diags).map(renderDiagItem).join('')}</div>
        ${hiDiags.length && infoDiags.length
          ? `<details class="cf-trace"><summary>其余 ${infoDiags.length} 条优化建议 ›</summary><div class="cf-trace-body dbg-diag-list">${infoDiags.map(renderDiagItem).join('')}</div></details>`
          : ''}
      </section>`
    : `<section class="dbg-section"><div class="dbg-ok-banner">✓ 未检测到明显耗时冗余或异常瓶颈</div></section>`;

  const waterfallHtml = roundEntries.length
    ? roundEntries.map(([rno, rStages]) => {
        const rTotal = rStages.reduce((acc, s) => acc + Math.max(0, Number(s.total_ms || s.runner_wall_ms || 0)), 0);
        const maxStageMs = Math.max(1, ...rStages.map(s => Number(s.total_ms || s.runner_wall_ms || 0)));
        return `<div class="dbg-round-group">
          <div class="dbg-round-head">
            <strong>第 ${rno} 轮流水线</strong>
            <span class="hint">${rStages.length} 阶段 · 合计 ${_dbgFmtMs(rTotal)}${rStages.every(x => x.reconstructed) ? ' · 历史事件还原(秒级)' : ' · 毫秒级探针'}</span>
          </div>
          <div class="dbg-wf-legend">
            <span><i class="dbg-leg-dot is-prep"></i>准备</span>
            <span><i class="dbg-leg-dot is-ttfo"></i>启动/首字等待(TTFO)</span>
            <span><i class="dbg-leg-dot is-exec"></i>主体执行</span>
            <span><i class="dbg-leg-dot is-fin"></i>落库收尾</span>
          </div>
          <div class="dbg-wf-rows">${rStages.map(s => {
            const runnerLbl = names[s.runner] || s.runner || '未知';
            const transportMap = {
              acp_resumed: 'ACP 会话续接',
              acp_warm: 'ACP 热连接',
              acp_cold: 'ACP 首次初始化',
              codex_app_resumed: 'Codex 会话续接',
              codex_app_warm: 'Codex 常驻热连接',
              codex_app_cold: 'Codex 常驻初始化',
              native_stream_resumed: 'Veeco 原生续接',
              native_stream: 'Veeco 原生流式',
              claude_stream: 'Claude 流式',
              claude_stream_warm: 'Claude 热会话',
              claude_stream_resumed: 'Claude 会话续接',
            };
            const transportLbl = transportMap[s.transport] || '';
            const metaBadges = [
              `<span class="chip">${esc(runnerLbl)}</span>`,
              transportLbl ? `<span class="chip">${esc(transportLbl)}</span>` : '',
              s.model ? `<span class="chip">${esc(s.model)}</span>` : '',
              s.effort ? `<span class="chip">effort:${esc(s.effort)}</span>` : '',
              s.mcp_isolated === true ? `<span class="chip">MCP隔离</span>` : (s.mcp_isolated === false ? `<span class="chip">宿主MCP</span>` : ''),
              s.status === 'error' ? `<span class="chip">异常</span>` : (s.status === 'running' ? `<span class="chip">执行中</span>` : ''),
            ].filter(Boolean).join('');
            const kbM = Array.isArray(s.kb_matched) ? s.kb_matched : [];
            const kbS = Array.isArray(s.kb_skipped) ? s.kb_skipped : [];
            const bd = s.context_breakdown && typeof s.context_breakdown === 'object' ? s.context_breakdown : null;
            const bdParts = bd ? Object.entries(bd).filter(([, v]) => Number(v) > 0).map(([k, v]) => `${k}:${_dbgFmtChars(v)}`) : [];
            return `<div class="dbg-wf-row">
              <div class="dbg-wf-top">
                <div class="dbg-wf-label">
                  <span class="dbg-stage-idx">S${Number(s.stage || 0)}</span>
                  <strong>${esc(s.phase || '阶段 ' + (Number(s.stage || 0) + 1))}</strong>
                  ${metaBadges}
                </div>
                <div class="dbg-wf-dur">
                  <strong>${_dbgFmtMs(s.total_ms || s.runner_wall_ms)}</strong>
                  <span class="hint">${Number(s.pct_of_round || 0)}%</span>
                </div>
              </div>
              ${_dbgWaterfallSvg(s, maxStageMs)}
              <div class="dbg-wf-metrics">
                ${Number(s.queue_wait_ms || 0) > 0 ? `<span>排队 ${_dbgFmtMs(s.queue_wait_ms)}</span>` : ''}
                ${Number(s.claim_prep_ms || 0) > 0 ? `<span>准备 ${_dbgFmtMs(s.claim_prep_ms)}</span>` : ''}
                ${Number(s.ttfo_ms || 0) > 0 ? `<span>首字等待 ${_dbgFmtMs(s.ttfo_ms)}</span>` : ''}
                <span>执行 ${_dbgFmtMs(s.runner_wall_ms)}</span>
                ${Number(s.finish_ms || 0) > 0 ? `<span>收尾 ${_dbgFmtMs(s.finish_ms)}</span>` : ''}
                ${Number(s.prompt_chars || 0) > 0 ? `<span>Prompt ${_dbgFmtChars(s.prompt_chars)}</span>` : ''}
                ${Number(s.output_chars || 0) > 0 ? `<span>输出 ${_dbgFmtChars(s.output_chars)}</span>` : ''}
                ${Number(s.memory_count || 0) > 0 ? `<span>经验 ${s.memory_count} 条</span>` : ''}
                ${s.usage?.total_tokens ? `<span>Tokens ${s.usage.total_tokens}</span>` : ''}
              </div>
              ${bdParts.length ? `<div class="dbg-wf-sub">上下文构成：${esc(bdParts.join(' · '))}</div>` : ''}
              ${(kbM.length || kbS.length) ? `<div class="dbg-wf-kb">
                ${kbM.map(k => `<span class="dbg-kb-tag is-hit" title="已注入上下文">KB 命中：${esc(k.name || k.id)}${k.score !== undefined ? ` (${k.score})` : ''}</span>`).join('')}
                ${kbS.map(k => `<span class="dbg-kb-tag is-skip" title="已按需智能跳过">KB 跳过：${esc(k.name || k.id)}${k.score !== undefined ? ` (${k.score})` : ''}</span>`).join('')}
              </div>` : ''}
              ${s.error ? `<div class="dbg-wf-err">${esc(s.error)}</div>` : ''}
            </div>`;
          }).join('')}</div>
        </div>`;
      }).join('')
    : `<p class="hint">尚无阶段执行记录。</p>`;

  const todo = rep.todolist;
  const todoHtml = todo && Array.isArray(todo.items) && todo.items.length
    ? `<div class="dbg-kv-block">
        <div class="dbg-kv-head"><strong>调度清单 (Todolist)</strong><span class="chip">来源：${esc(todo.source || 'heuristic')}</span><span class="chip">${esc(todo.brain_label || '调度大脑')}</span></div>
        <div class="dbg-todo-mini">${todo.items.map(it => `<div class="dbg-todo-mini-row"><span class="chip">${esc(it.status)}</span><span>S${Number(it.stage || 0)} · ${esc(it.title || '')}</span>${it.agent ? `<small class="hint">${esc(it.agent)}</small>` : ''}</div>`).join('')}</div>
      </div>`
    : `<div class="dbg-kv-block"><div class="dbg-kv-head"><strong>调度清单 (Todolist)</strong><span class="hint">本任务未启用拆解清单（快速直出或归档）</span></div></div>`;

  const evs = Array.isArray(rep.events) ? rep.events : [];
  const evHtml = `<details class="cf-trace dbg-events-fold">
    <summary>原始事件时间线 (${evs.length} 条) ›</summary>
    <div class="cf-trace-body dbg-ev-list">
      ${evs.map(e => `<div class="dbg-ev-row"><span class="dbg-ev-rel">+${Number(e.rel_sec || 0)}s</span><span class="dbg-ev-delta">Δ${Number(e.delta_sec || 0)}s</span><span class="chip">${esc(e.kind)}</span><span class="dbg-ev-sum">${esc(e.summary || '')}</span></div>`).join('')}
    </div>
  </details>`;

  return `<div class="dbg-detail-inner">
    <header class="dbg-detail-head">
      <div class="dbg-detail-title-wrap">
        <div class="dbg-detail-chips">
          <span class="chip">${esc(rep.line_name || rep.line)}</span>
          <span class="chip">${esc(flows[rep.flow] || rep.flow)}</span>
          <span class="chip">${esc(statuses[rep.status] || rep.status)}</span>
          <span class="chip">执行：${esc(rep.agent_spec || 'auto')}</span>
          <span class="chip">验收：${esc(rep.reviewer_spec || 'auto')}</span>
          <span class="chip">模式：${esc(rep.exec_mode || 'full')}</span>
        </div>
        <h2 class="dbg-detail-title">${esc(rep.title || rep.id)}</h2>
        ${rep.current_prompt && rep.current_prompt !== rep.title ? `<p class="dbg-detail-prompt">${esc(rep.current_prompt)}</p>` : ''}
      </div>
      <div class="dbg-detail-head-acts">
        <button type="button" class="btn-sm" data-cmd="session" data-key="task:${esc(rep.id)}">打开任务会话</button>
        <button type="button" class="btn-sm" data-cmd="debugcopy" data-key="${esc(rep.id)}">复制诊断 JSON</button>
      </div>
    </header>
    <section class="dbg-section">
      <h3 class="dbg-sec-title">阶段耗时瀑布图</h3>
      ${waterfallHtml}
    </section>
    ${diagHtml}
    <section class="dbg-section">
      <h3 class="dbg-sec-title">路由、阶段配置与知识库绑定</h3>
      <div class="dbg-meta-grid">
        <div class="dbg-kv-block">
          <div class="dbg-kv-head"><strong>生效阶段序列</strong></div>
          <div class="marks">${(rep.phases || []).map((p, idx) => `<span class="chip">${idx + 1}. ${esc(p)}</span>`).join('')}</div>
          ${rep.model_params && Object.keys(rep.model_params).length ? `<div class="dbg-wf-sub">模型参数：${esc(JSON.stringify(rep.model_params))}</div>` : ''}
        </div>
        <div class="dbg-kv-block">
          <div class="dbg-kv-head"><strong>知识库挂载状态</strong></div>
          <div class="dbg-wf-sub">任务直接绑定：${(rep.kb_bindings?.task_ids || []).length} 个 · 项目线挂载：${(rep.kb_bindings?.line_ids || []).length} 个</div>
        </div>
      </div>
      ${todoHtml}
    </section>
    ${evHtml}
  </div>`;
}

function debugPanelView() {
  const ov = debugPanelState.overview;
  const sum = ov?.summary || {};
  const tasks = Array.isArray(ov?.tasks) ? ov.tasks : [];
  const clf = ov?.classifier || debugPanelState.taskDetail?.classifier || null;
  const selId = debugPanelState.selectedTaskId;

  _desktopTitlebarSlot = {
    title: '开发者调试 · 耗时与路由诊断',
    meta: sum.total_tasks ? `近 ${sum.total_tasks} 条任务 · P50 ${_dbgFmtMs(sum.p50_total_ms)}` : '流水线观测面板',
    actions: `<button type="button" class="btn-sm" data-cmd="debugrefresh" data-key="">刷新数据</button>` +
      (selId ? `<button type="button" class="btn-sm" data-cmd="debugcopy" data-key="${esc(selId)}">复制 JSON</button>` : ''),
  };

  const flowOpts = [
    { value: '', label: '全部流程', selected: !debugPanelState.flowFilter },
    { value: 'quick', label: '快速回复 (quick)', selected: debugPanelState.flowFilter === 'quick' },
    { value: 'brief', label: '文稿交付 (brief)', selected: debugPanelState.flowFilter === 'brief' },
    { value: 'research', label: '调研报告 (research)', selected: debugPanelState.flowFilter === 'research' },
    { value: 'build', label: '研发交付 (build)', selected: debugPanelState.flowFilter === 'build' },
  ];
  const statusOpts = [
    { value: '', label: '全部状态', selected: !debugPanelState.statusFilter },
    { value: 'running', label: '执行中', selected: debugPanelState.statusFilter === 'running' },
    { value: 'done', label: '已交付', selected: debugPanelState.statusFilter === 'done' },
    { value: 'blocked', label: '需处理', selected: debugPanelState.statusFilter === 'blocked' },
    { value: 'paused', label: '已暂停', selected: debugPanelState.statusFilter === 'paused' },
  ];

  const kpiHtml = `<section class="dbg-kpi-grid" aria-label="流水线耗时核心指标">
    <article class="dbg-kpi-card">
      <span class="dbg-kpi-lbl">样本任务 / 运行中</span>
      <strong class="dbg-kpi-val">${Number(sum.total_tasks || 0)} <small>/ ${Number(sum.running_count || 0)}</small></strong>
      <span class="dbg-kpi-sub">快捷键 ⌘⇧D 随时开关</span>
    </article>
    <article class="dbg-kpi-card">
      <span class="dbg-kpi-lbl">单轮中位耗时 (P50 / P90)</span>
      <strong class="dbg-kpi-val">${_dbgFmtMs(sum.p50_total_ms)}</strong>
      <span class="dbg-kpi-sub">P90 ${_dbgFmtMs(sum.p90_total_ms)} · 均值 ${_dbgFmtMs(sum.avg_total_ms)}</span>
    </article>
    <article class="dbg-kpi-card">
      <span class="dbg-kpi-lbl">平均初稿 vs 验收阶段</span>
      <strong class="dbg-kpi-val">${_dbgFmtMs(sum.avg_stage0_ms)} <small>/ ${_dbgFmtMs(sum.avg_review_ms)}</small></strong>
      <span class="dbg-kpi-sub">Stage 0 产出 vs 复核验收</span>
    </article>
    <article class="dbg-kpi-card ${Number(sum.same_engine_review_count || 0) > 0 ? 'is-warn' : ''}">
      <span class="dbg-kpi-lbl">同引擎自审冗余</span>
      <strong class="dbg-kpi-val">${Number(sum.same_engine_review_count || 0)} 次</strong>
      <span class="dbg-kpi-sub">累计额外耗时 ${_dbgFmtMs(sum.same_engine_review_wasted_ms)}</span>
    </article>
  </section>`;

  const clfHtml = clf
    ? `<details class="cf-trace dbg-clf-card">
        <summary>消息基础分类器状态：${esc(clf.active_label || clf.active)}（支持扩展 System-1 轻量模型） ›</summary>
        <div class="cf-trace-body dbg-clf-grid">
          ${(clf.candidates || []).map(c => `<article class="dbg-clf-item">
            <div class="dbg-clf-head">
              <strong>${esc(c.name)}</strong>
              <span class="chip">${c.configured ? '已检测到密钥' : '未配置密钥'}</span>
            </div>
            <p class="hint">${esc(c.type || '')}</p>
            <div class="marks">${(c.use_cases || []).map(u => `<span class="chip">${esc(u)}</span>`).join('')}</div>
          </article>`).join('')}
        </div>
      </details>`
    : '';

  const listHtml = tasks.length
    ? tasks.map(it => {
        const active = it.id === selId;
        const sev = it.top_severity || (it.same_engine_review ? 'high' : '');
        return `<button type="button" class="dbg-task-row${active ? ' is-active' : ''}" data-cmd="debugselect" data-key="${esc(it.id)}">
          <div class="dbg-task-row-top">
            <span class="dbg-task-title truncate">${esc(it.current_prompt || it.title || it.id)}</span>
            <span class="dbg-task-dur">${_dbgFmtMs(it.round_total_ms)}</span>
          </div>
          <div class="dbg-task-row-meta">
            <span class="chip">${esc(flows[it.flow] || it.flow)}</span>
            <span class="chip">${esc(statuses[it.status] || it.status)}</span>
            ${it.runners?.length ? `<span class="hint truncate">${esc(it.runners.join(' → '))}</span>` : ''}
          </div>
          ${it.top_issue ? `<div class="dbg-task-issue is-${esc(sev || 'info')}"><span class="dbg-sev-dot is-${esc(sev || 'info')}" aria-hidden="true"></span><span class="truncate">${esc(it.top_issue)}</span></div>` : ''}
        </button>`;
      }).join('')
    : `<div class="dbg-empty-list"><p class="hint${debugPanelState.loading ? ' ap-loading-inline' : ''}">${debugPanelState.loading ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在采集流水线数据…</span>' : '当前筛选下暂无任务记录'}</p></div>`;

  return `<section class="page-pad dbg-shell">
    <div class="dbg-mobile-head mobile-only">
      <h1>开发者调试 · 耗时诊断</h1>
      <button type="button" class="btn-sm" data-cmd="debugrefresh" data-key="">刷新</button>
    </div>
    ${debugPanelState.error ? `<div class="warn-box"><strong>读取诊断数据失败</strong><p class="hint">${esc(debugPanelState.error)}</p></div>` : ''}
    ${kpiHtml}
    ${clfHtml}
    <div class="dbg-split">
      <aside class="dbg-list-pane" aria-label="最近任务耗时列表">
        <div class="dbg-filter-bar">
          ${richPicker({ id: 'dbgFlowFilter', title: '按流程筛选', ariaLabel: '按流程筛选', layout: 'compact', extraClass: 'select-pill-inline', btnClass: 'composer-picker-btn', options: flowOpts })}
          ${richPicker({ id: 'dbgStatusFilter', title: '按状态筛选', ariaLabel: '按状态筛选', layout: 'compact', extraClass: 'select-pill-inline', btnClass: 'composer-picker-btn', options: statusOpts })}
        </div>
        <div class="dbg-task-list">${listHtml}</div>
      </aside>
      <main class="dbg-detail-pane" aria-label="任务阶段耗时明细">
        ${_dbgRenderDetailPane(debugPanelState.taskDetail)}
      </main>
    </div>
  </section>`;
}
