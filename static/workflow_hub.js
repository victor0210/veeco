/* Unified 7-Stage ComfyUI Infinite Canvas Workflow Hub & Blank-Slate Interactive Onboarding */
'use strict';

const WF_PRESET_GUARDRAILS = [
  '改数据库/迁移',
  '删除/覆盖文件',
  '外部发送/发布',
  '涉及资金/付费',
  '改生产配置',
];

const WF_NODE_W = 236;
const WF_PORT_Y = 46;

const WF_ICON_FIT = '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 9V5h4M16 5h4v4M20 15v4h-4M8 19H4v-4"/><rect x="8.5" y="8.5" width="7" height="7" rx="1"/></svg>';
const WF_ICON_COMPRESS = '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 14h6v6M20 10h-6V4M14 10l6-6M10 14l-6 6"/></svg>';
const WF_ICON_SHIELD = '<svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l7 3v5c0 4.5-3 8.4-7 10-4-1.6-7-5.5-7-10V6l7-3z"/></svg>';

const workflowHubState = {
  draft: null,
  draftSyncedAt: -1,
  dirty: false,
  selectedId: 'decompose',
  inspectorOpen: false,
  inspectorTab: 'basic',
  vp: { x: 24, y: 24, zoom: 0.9 },
  vpInited: false,
  fullscreen: false,
  busy: false,
  feedback: null,
  architectPrompt: '',
  architectPlan: null,
  architectBusy: false,
  inspSkillQuery: '',
  skillsLoading: false,
  skillsHydrated: false,
  ob: {
    open: false,
    autoPrompted: false,
    mode: 'sandbox', // 'live' | 'sandbox'
    step: 1,
    scanned: false,
    scanning: false,
    scanPhase: 0,
    scanError: '',
    discovery: null,
    selectedBuiltins: [],
    selectedEcoSlugs: [],
    selectedModelIds: [],
    selectedLocalModels: [],
    selectedDefaultEngine: '',
    localCfgPreset: '',
    localCfgKey: '',
    localCfgModel: '',
    localCfgBusy: false,
    localCfgError: '',
    cfgOpenKey: '',
    builtinConfigs: {},
    ecoConfigs: {},
    localModelConfigs: {},
    modelConfigs: {},
    selectedSkills: [],
    skillQuery: '',
    skillSource: 'all',
    inspSkillQuery: '',
    inspectorOpen: false,
    inspectorTab: 'basic',
    vp: { x: 24, y: 20, zoom: 0.85 },
    vpInited: false,
    fullscreen: false,
    dockCollapsed: false,
    dockTab: 'inspector', // 'inspector' | 'architect'
    draft: null,
    selectedId: 'decompose',
    architectPrompt: '',
    architectPlan: null,
    architectBusy: false,
  },
};

function _wfClone(obj) {
  return JSON.parse(JSON.stringify(obj || {}));
}

function _wfDefaultStagePos(idx, total = 3) {
  const n = Math.max(1, Number(total || 3));
  if (n <= 4) {
    return { x: 44 + idx * 276, y: 92 };
  }
  if (n === 5) {
    const row = idx < 3 ? 0 : 1;
    const col = idx < 3 ? idx : idx - 3;
    return {
      x: 44 + col * 276 + (row === 1 ? 138 : 0),
      y: 44 + row * 196,
    };
  }
  const col = idx % 4;
  const row = Math.floor(idx / 4);
  return {
    x: 44 + col * 268,
    y: 44 + row * 196,
  };
}

function _wfDefaultSequentialEdges(stages) {
  const out = [];
  for (let i = 0; i < (stages || []).length - 1; i++) {
    out.push({ id: `e_${stages[i].id}_${stages[i + 1].id}`, from: stages[i].id, to: stages[i + 1].id });
  }
  return out;
}

const _WF_CANONICAL_STAGE_MAP = {
  ingest: { id: 'ingest', label: '消息接收', phase_group: 'ingest', optional: true, enabled: true, ingest_mode: 'hybrid', agent: 'auto', model_params: {}, gate: 'auto', prompt: '接收飞书/IM/文档或直接交办信号；不接外部消息源时自动以手动交办为入口。', skill_mode: 'auto', skills: [], custom: false },
  triage: { id: 'triage', label: '加工处理', phase_group: 'triage', optional: false, enabled: true, ingest_mode: 'hybrid', agent: 'auto', model_params: {}, gate: 'confirm', prompt: '过滤无关闲聊，识别对等待任务的回复与重复事项，提炼标题与可检验标准。', skill_mode: 'auto', skills: [], custom: false },
  goal: { id: 'goal', label: '目标定制', phase_group: 'goal', optional: true, enabled: true, ingest_mode: 'hybrid', agent: 'auto', model_params: {}, gate: 'auto', prompt: '自动对齐当前组织线的长期目标，或将模糊需求转化为可衡量目标。', skill_mode: 'auto', skills: [], custom: false },
  decompose: { id: 'decompose', label: '任务拆解', phase_group: 'plan', optional: false, enabled: true, ingest_mode: 'hybrid', agent: 'auto', model_params: {}, gate: 'auto', prompt: '只读调研上下文、代码与附件材料，拆解分步可执行方案与风险点。', skill_mode: 'auto', skills: [], custom: false },
  execute: { id: 'execute', label: '任务执行', phase_group: 'execute', optional: false, enabled: true, ingest_mode: 'hybrid', agent: 'auto', model_params: {}, gate: 'auto', prompt: '按既定方案调度 Agent、模型或工具链完成修改、验证与交付。', skill_mode: 'auto', skills: [], custom: false },
  verify: { id: 'verify', label: '自动验收', phase_group: 'review', optional: false, enabled: true, ingest_mode: 'hybrid', agent: 'auto', model_params: {}, gate: 'auto', prompt: '对照验收标准独立核验结果与依据，存在缺项自动打回返工。', skill_mode: 'auto', skills: [], custom: false },
  distill: { id: 'distill', label: '经验沉淀复用', phase_group: 'distill', optional: true, enabled: true, ingest_mode: 'hybrid', agent: 'auto', model_params: {}, gate: 'auto', prompt: '自动提炼检查项与可复用工作流模板，并在后续同类任务回注。', skill_mode: 'auto', skills: [], custom: false },
};

function _wfNormalizeStageObj(st, fallbackPos = null) {
  const src = st && typeof st === 'object' ? st : {};
  const phase = String(src.phase_group || 'execute');
  const rawRules = Array.isArray(src.dispatch_rules) ? src.dispatch_rules : [];
  const rules = rawRules
    .filter(r => r && typeof r === 'object')
    .slice(0, 6)
    .map((r, i) => ({
      id: String(r.id || `rule_${i + 1}`),
      when: String(r.when || '').slice(0, 120),
      agent: String(r.agent || 'auto').trim().toLowerCase() || 'auto',
      model_params: r.model_params && typeof r.model_params === 'object' ? _wfClone(r.model_params) : {},
      require_approval: Boolean(r.require_approval),
    }));
  const rawG = src.guardrails && typeof src.guardrails === 'object' ? src.guardrails : {};
  const preBlock = Array.isArray(rawG.pre_block_rules)
    ? rawG.pre_block_rules.map(x => String(x || '').trim()).filter(Boolean).slice(0, 10)
    : [];
  let maxLoops = Number(rawG.max_reject_loops ?? 3);
  if (!Number.isFinite(maxLoops) || maxLoops < 1) maxLoops = 3;
  maxLoops = Math.min(6, Math.max(1, Math.round(maxLoops)));
  return {
    ...src,
    dispatch_rules: rules,
    parallel_dispatch: Boolean(src.parallel_dispatch),
    guardrails: {
      pre_block_rules: preBlock,
      auto_reject: rawG.auto_reject !== false,
      max_reject_loops: maxLoops,
      independent_reviewer: rawG.independent_reviewer !== undefined
        ? Boolean(rawG.independent_reviewer)
        : (phase === 'review'),
    },
    pos: src.pos && typeof src.pos.x === 'number' ? _wfClone(src.pos) : (fallbackPos || { x: 44, y: 92 }),
  };
}

function _wfBuildTplStages(specs) {
  const n = specs.length;
  return specs.map((sp, i) => _wfNormalizeStageObj({
    ..._WF_CANONICAL_STAGE_MAP[sp.id],
    ...sp,
  }, _wfDefaultStagePos(i, n)));
}

const WF_FALLBACK_TEMPLATES = [
  {
    id: 'quick_3',
    name: '极简 3 步',
    badge: '默认',
    summary: '拆解 → 执行 → 验收，单排极简，一句话直接交办即可跑通',
    stages: _wfBuildTplStages([{ id: 'decompose' }, { id: 'execute' }, { id: 'verify' }]),
  },
  {
    id: 'smart_branch',
    name: '条件分流 + 阻断',
    badge: '智能',
    summary: '需求拆解后按场景指派 A / B（如前端 Claude、后端 Codex），命中高危红线自动阻断审批，独立核验闭环',
    stages: _wfBuildTplStages([
      { id: 'decompose', label: '需求拆解与分流' },
      {
        id: 'execute',
        label: '按场景并行执行',
        parallel_dispatch: true,
        dispatch_rules: [
          { id: 'rule_fe', when: '前端页面 / 样式 / 交互', agent: 'claude', model_params: {}, require_approval: false },
          { id: 'rule_be', when: '后端接口 / 数据库 / 脚本', agent: 'codex', model_params: {}, require_approval: true },
        ],
        guardrails: { pre_block_rules: ['改数据库/迁移', '外部发送/发布'], auto_reject: true, max_reject_loops: 3, independent_reviewer: false },
      },
      {
        id: 'verify',
        label: '独立阻断验收',
        guardrails: { pre_block_rules: [], auto_reject: true, max_reject_loops: 3, independent_reviewer: true },
      },
      { id: 'distill', label: '经验沉淀' },
    ]),
  },
  {
    id: 'code_delivery',
    name: '研发交付',
    badge: '研发',
    summary: '架构调研 → 编码实现 → 安全与测试验收 → 经验沉淀，适合开发与修 Bug',
    stages: _wfBuildTplStages([
      { id: 'decompose', label: '架构调研' },
      { id: 'execute', label: '编码实现' },
      { id: 'verify', label: '安全与测试验收' },
      { id: 'distill', label: '经验沉淀' },
    ]),
  },
  {
    id: 'content_research',
    name: '调研写作',
    badge: '内容',
    summary: '资料去噪 → 大纲拆解 → 正文撰写 → 事实核验，适合竞品分析与长文',
    stages: _wfBuildTplStages([
      { id: 'triage', label: '资料去噪', gate: 'auto' },
      { id: 'decompose', label: '大纲拆解' },
      { id: 'execute', label: '正文撰写' },
      { id: 'verify', label: '事实核验' },
    ]),
  },
  {
    id: 'im_assistant',
    name: '群消息接单',
    badge: 'IM',
    summary: '接飞书/IM 群消息 → 加工分拣（人工确认）→ 拆解 → 执行 → 验收',
    stages: _wfBuildTplStages([
      { id: 'ingest' },
      { id: 'triage', gate: 'confirm' },
      { id: 'decompose' },
      { id: 'execute' },
      { id: 'verify' },
    ]),
  },
  {
    id: 'full_7',
    name: '7 环全自动闭环',
    badge: '全景',
    summary: '完整 7 环全景链路：消息接收、分拣、目标对齐、拆解、执行、验收与经验沉淀',
    stages: _wfBuildTplStages([
      { id: 'ingest' },
      { id: 'triage' },
      { id: 'goal' },
      { id: 'decompose' },
      { id: 'execute' },
      { id: 'verify' },
      { id: 'distill' },
    ]),
  },
].map(t => ({ ...t, edges: _wfDefaultSequentialEdges(t.stages) }));

function _wfTemplates() {
  const srvTpls = data?.workflow_hub?.templates;
  return Array.isArray(srvTpls) && srvTpls.length ? srvTpls : WF_FALLBACK_TEMPLATES;
}

function _wfMatchTemplateId(draft, templates = null) {
  if (!draft) return '';
  if (draft.template_id) return String(draft.template_id);
  const sig = (draft.stages || []).map(s => s.id).join(',');
  if (!sig) return '';
  const hit = (templates || _wfTemplates()).find(t => (t.stages || []).map(s => s.id).join(',') === sig);
  return hit ? hit.id : '';
}

function _wfBuildTemplateDraft(tplId = 'quick_3') {
  const tpls = _wfTemplates();
  const tpl = tpls.find(t => t.id === tplId) || tpls[0] || WF_FALLBACK_TEMPLATES[0];
  const rawStages = _wfClone(tpl.stages || []);
  const stages = rawStages.map((st, i) => _wfNormalizeStageObj(st, _wfDefaultStagePos(i, rawStages.length)));
  const edges = Array.isArray(tpl.edges) && tpl.edges.length ? _wfClone(tpl.edges) : _wfDefaultSequentialEdges(stages);
  return {
    version: 1,
    template_id: tpl.id,
    name: tpl.id === 'quick_3' ? '极简 3 步闭环' : tpl.name,
    architect_note: '',
    stages,
    edges,
  };
}

function _wfBlankStages() {
  return _wfBuildTemplateDraft('quick_3').stages;
}

function _wfBaseHub() {
  const srv = data?.workflow_hub;
  if (srv && Array.isArray(srv.stages) && srv.stages.length) return srv;
  const draft = _wfBuildTemplateDraft('quick_3');
  return {
    ...draft,
    updated_at: 0,
    telemetry: {},
    recent_tips: [],
    recent_workflows: [],
    available_skills: [],
    templates: WF_FALLBACK_TEMPLATES,
  };
}

function _wfEnsureDraft() {
  const srv = _wfBaseHub();
  const ts = Number(srv.updated_at || 0);
  if (!workflowHubState.draft || (workflowHubState.draftSyncedAt !== ts && !workflowHubState.dirty)) {
    const rawList = srv.stages || _wfBlankStages();
    const stages = _wfClone(rawList).map((st, i) => _wfNormalizeStageObj(st, _wfDefaultStagePos(i, rawList.length)));
    workflowHubState.draft = {
      version: srv.version || 1,
      template_id: srv.template_id !== undefined ? String(srv.template_id || '') : _wfMatchTemplateId({ stages }),
      name: srv.name || '极简 3 步闭环',
      architect_note: srv.architect_note || '',
      stages,
      edges: Array.isArray(srv.edges) ? _wfClone(srv.edges) : _wfDefaultSequentialEdges(stages),
      updated_at: ts,
    };
    workflowHubState.draftSyncedAt = ts;
    workflowHubState.dirty = false;
  }
  const stages = workflowHubState.draft.stages || [];
  if (!stages.some(s => s.id === workflowHubState.selectedId) && stages.length) {
    workflowHubState.selectedId = stages[0].id;
  }
  return workflowHubState.draft;
}

function _wfAgentCatalog(obState = null) {
  const list = [{ id: 'auto', label: '自动调度', kind: 'auto', ready: true, desc: '结合上下文、历史表现与并行负载自动选择最优引擎' }];
  if (obState) {
    const disc = obState.discovery;
    if (!disc) return list;
    const pickedBuiltins = new Set(obState.selectedBuiltins || []);
    for (const c of (disc.builtin_agents || [])) {
      if (!pickedBuiltins.has(c.id)) continue;
      list.push({
        id: c.id,
        label: c.label || c.id,
        kind: 'cli',
        ready: true,
        desc: c.desc || '已授权启用的本机 Agent',
        installed: Boolean(c.installed),
        model: c.model || '',
        local_default_model: c.local_default_model || '',
        effort: c.effort || '',
        speed: c.speed || '',
        context_window: c.context_window || '',
        capabilities: c.capabilities || null,
        models: Array.isArray(c.models) ? c.models : [],
        supports_model_refresh: Boolean(c.supports_model_refresh),
      });
    }
    const pickedEco = new Set(obState.selectedEcoSlugs || []);
    for (const ec of (disc.ecosystem_agents || [])) {
      if (!pickedEco.has(ec.slug)) continue;
      list.push({ id: ec.id, label: ec.name || ec.id, kind: 'custom_cli', ready: true, desc: ec.description || '生态命令行 Agent' });
    }
    const pickedModels = new Set(obState.selectedModelIds || []);
    for (const m of (disc.models || [])) {
      if (!pickedModels.has(m.id)) continue;
      list.push({
        id: `model:${m.id}`,
        label: `${m.label || m.id} 模型`,
        kind: 'model',
        ready: true,
        desc: m.model || '已选择独立模型',
        model: m.model || '',
        models: Array.isArray(m.models) ? m.models : [],
        pinned_models: Array.isArray(m.pinned_models) ? m.pinned_models : [],
        effort: m.effort || '',
        speed: m.speed || '',
        context_window: m.context_window || '',
        capabilities: m.capabilities || null,
      });
    }
    return list;
  }

  const prov = data?.providers || {};
  for (const c of (prov.cli_agents || [])) {
    if (!c.enabled && !c.installed) continue;
    list.push({
      id: c.id,
      label: c.label || c.id,
      kind: 'cli',
      ready: Boolean(c.enabled),
      desc: c.enabled ? '本机 Agent · 已开启' : '本机已检测到 · 未开启',
      installed: Boolean(c.installed),
      model: c.model || '',
      local_default_model: c.local_default_model || '',
      effort: c.effort || '',
      speed: c.speed || '',
      context_window: c.context_window || '',
      capabilities: c.capabilities || null,
      models: Array.isArray(c.models) ? c.models : [],
      supports_model_refresh: Boolean(c.supports_model_refresh),
    });
  }
  for (const ca of (prov.custom_agents || [])) {
    if (ca.status === 'pending' && !ca.enabled) continue;
    list.push({ id: ca.id, label: ca.name || ca.id, kind: 'custom_cli', ready: Boolean(ca.enabled), desc: ca.description || '扩展 CLI Agent' });
  }
  for (const m of (prov.items || [])) {
    if (!m || !m.ready) continue;
    list.push({
      id: `model:${m.id}`,
      label: `${m.label || m.id} 模型`,
      kind: 'model',
      ready: Boolean(m.worker_enabled),
      desc: m.model ? `默认 ${m.model}` : '已接入独立模型',
      model: m.model || '',
      models: Array.isArray(m.models) ? m.models : [],
      pinned_models: Array.isArray(m.pinned_models) ? m.pinned_models : [],
      effort: m.effort || '',
      speed: m.speed || '',
      context_window: m.context_window || '',
      capabilities: m.capabilities || null,
    });
    for (const pm of (m.pinned_models || [])) {
      list.push({ id: `model:${m.id}:${pm}`, label: `${m.label || m.id}·${pm}`, kind: 'model', ready: Boolean(m.worker_enabled), desc: `指定子模型 ${pm}` });
    }
  }
  return list;
}

function _wfObSelectedSkillsList(ob) {
  const discSkills = ob?.discovery?.skills?.items || [];
  const chosen = new Set(ob?.selectedSkills || []);
  return discSkills.filter(sk => chosen.has(sk.id));
}

function _wfStageSkillMode(st) {
  const raw = String(st?.skill_mode || '').trim().toLowerCase();
  if (raw === 'auto' || raw === 'pin' || raw === 'off') return raw;
  return Array.isArray(st?.skills) && st.skills.length ? 'pin' : 'auto';
}

function _wfNormalizeSkillItem(sk) {
  const id = String(sk?.id || sk?.slug || sk?.name || '').trim();
  const name = String(sk?.name || id).trim();
  const summary = String(sk?.summary || sk?.description || '').trim();
  const sources = Array.isArray(sk?.sources) ? sk.sources : [];
  return { id, name, summary, sources };
}

const _WF_PHASE_SKILL_KEYWORDS = {
  ingest: ['im', 'feishu', 'lark', 'gmail', 'email', 'slack', 'fetch', 'sync', 'webhook', 'inbox', '消息', '接入', '邮件', '抓取'],
  triage: ['triage', 'classify', 'filter', 'summarize', 'summary', 'extract', 'defuddle', '分拣', '去噪', '提炼', '摘要'],
  goal: ['plan', 'goal', 'okr', 'prd', 'spec', 'roadmap', '目标', '对齐', '规划', '指标'],
  plan: ['plan', 'architect', 'design', 'research', 'audit', 'seo-plan', 'grill', '拆解', '调研', '架构', '方案', '只读'],
  execute: ['code', 'build', 'frontend', 'worker', 'cloudflare', 'cli', 'sql', 'video', 'image', 'write', '开发', '编码', '生成', '写作', '实现'],
  review: ['a11y', 'audit', 'review', 'test', 'verify', 'debug', 'security', 'check', 'perf', '验收', '审计', '核验', '测试', '检查', '无障碍', '性能'],
  distill: ['learn', 'skill', 'template', 'doc', 'memo', 'obsidian', 'humanizer', '沉淀', '复盘', '总结', '模板', '知识'],
};

function _wfExtractStageTokens(st) {
  const txt = `${st?.label || ''} ${st?.prompt || ''}`.toLowerCase();
  const toks = new Set();
  const asciiMatches = txt.match(/[a-z0-9][a-z0-9_-]{2,}/g) || [];
  asciiMatches.forEach(w => toks.add(w));
  const cjkChunks = txt.match(/[\u4e00-\u9fff]{2,}/g) || [];
  cjkChunks.forEach(chunk => {
    for (let i = 0; i <= chunk.length - 2; i++) {
      toks.add(chunk.slice(i, i + 2));
    }
  });
  return Array.from(toks).slice(0, 24);
}

function _wfRecommendSkillsForStage(st, availSkills) {
  const phaseKws = _WF_PHASE_SKILL_KEYWORDS[st?.phase_group] || _WF_PHASE_SKILL_KEYWORDS.execute;
  const stageToks = _wfExtractStageTokens(st);
  const scoreMap = new Map();
  const scored = [];
  for (const rawSk of availSkills) {
    const sk = _wfNormalizeSkillItem(rawSk);
    if (!sk.id) continue;
    const hay = `${sk.id} ${sk.name} ${sk.summary}`.toLowerCase();
    let score = 0;
    for (const kw of phaseKws) {
      if (hay.includes(kw)) score += 2;
    }
    for (const tok of stageToks) {
      if (hay.includes(tok)) score += 3;
    }
    scoreMap.set(sk.id, score);
    if (score > 0) scored.push({ ...sk, _score: score });
  }
  scored.sort((a, b) => (b._score - a._score) || a.name.localeCompare(b.name));
  return { recommended: scored.slice(0, 8), scoreMap };
}

async function _wfEnsureFullSkillsLoaded() {
  const hub = data?.workflow_hub;
  if (hub?.skills_loaded || workflowHubState.skillsHydrated || workflowHubState.skillsLoading) return;
  workflowHubState.skillsLoading = true;
  try {
    const res = await api('/api/workflow/hub');
    if (res && typeof res === 'object') {
      if (!data.workflow_hub) data.workflow_hub = res;
      else {
        data.workflow_hub.available_skills = Array.isArray(res.available_skills) ? res.available_skills : [];
        data.workflow_hub.skills_loaded = true;
      }
      workflowHubState.skillsHydrated = true;
    }
  } catch {
    // Non-fatal: keep existing skills list
  } finally {
    workflowHubState.skillsLoading = false;
    const active = document.activeElement;
    const typingInInsp = active && (active.id === 'wfStageSkillSearch' || active.id === 'wfStageLabelInput' || active.id === 'wfStagePromptInput');
    if (typeof page !== 'undefined' && page === 'workflow' && !typingInInsp && typeof render === 'function') {
      render();
    }
  }
}

function _wfAgentLabel(spec, catalog) {
  if (!spec || spec === 'auto') return '自动调度';
  const hit = (catalog || _wfAgentCatalog()).find(a => a.id === spec);
  if (hit) return hit.label;
  if (typeof agentDisplayLabel === 'function') return agentDisplayLabel(spec);
  return String(spec);
}

function _wfPhaseLabel(pg) {
  const map = { ingest: '① 接收', triage: '② 加工', goal: '③ 目标', plan: '④ 拆解', execute: '⑤ 执行', review: '⑥ 验收', distill: '⑦ 沉淀' };
  return map[pg] || pg;
}

function _wfStageTelemetryHint(st, telem) {
  const t = telem || {};
  switch (st.phase_group) {
    case 'ingest':
      return st.ingest_mode === 'manual_only'
        ? '仅手动交办入口（未挂外部源）'
        : `信源 ${Number(t.sources_enabled || 0)} · 文档 ${Number(t.docs_total || 0)} · ${t.feishu_ready ? '飞书就绪' : '按需接入'}`;
    case 'triage':
      return `待拍板 ${Number(t.pending_candidates || 0)} · 驱动后台分拣`;
    case 'goal':
      return `活跃目标 ${Number(t.active_goals || 0)} 项`;
    case 'plan':
      return '同步调度画布 · 规划节点';
    case 'execute':
      return `推进中 ${Number(t.running_tasks || 0)} · 同步调度画布`;
    case 'review':
      return `已交付 ${Number(t.done_tasks || 0)} · 不达标自动打回`;
    case 'distill':
      return `检查项 ${Number(t.tips_active || 0) + Number(t.tips_trial || 0)} · 模板 ${Number(t.workflows_count || 0)}`;
    default:
      return '';
  }
}

/* ============================================================================
 * ComfyUI Infinite Node-Graph Canvas Renderer + Pointer / Wire Engine
 * ============================================================================ */
function _wfComputeFitViewport(stages, viewW, viewH) {
  if (!stages?.length) return { x: 24, y: 24, zoom: 0.9 };
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (let i = 0; i < stages.length; i++) {
    const p = stages[i].pos || _wfDefaultStagePos(i, stages.length);
    minX = Math.min(minX, p.x);
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x + WF_NODE_W);
    maxY = Math.max(maxY, p.y + 185);
  }
  const pad = 36;
  const bottomReserve = (viewW && viewW < 640) ? 168 : 186; // Reserve vertical room for bottom floating standard composer
  const contentW = Math.max(200, maxX - minX);
  const contentH = Math.max(150, maxY - minY);
  const vw = Math.max(340, viewW || 860);
  const vh = Math.max(200, (viewH || 540) - bottomReserve);
  const zoom = Math.max(0.40, Math.min(1.02, Math.min((vw - pad * 2) / contentW, (vh - pad) / contentH)));
  const x = Math.round((vw - contentW * zoom) / 2 - minX * zoom);
  const y = Math.round((vh - contentH * zoom) / 2 - minY * zoom);
  return { x, y, zoom: Number(zoom.toFixed(2)) };
}

function _wfObPickedCount(ob) {
  if (!ob) return 0;
  return (ob.selectedBuiltins?.length || 0)
    + (ob.selectedEcoSlugs?.length || 0)
    + (ob.selectedModelIds?.length || 0)
    + (ob.selectedLocalModels?.length || 0);
}

function _wfEvaluateGraphHealth(stages, edges, catalog) {
  const list = Array.isArray(stages) ? stages : [];
  const edgeList = Array.isArray(edges) ? edges : [];
  const enabled = list.filter(s => s && s.enabled);
  const readySet = new Set((catalog || []).filter(a => a && a.ready).map(a => a.id));
  const issues = [];
  if (!enabled.length) {
    issues.push('尚未启用任何处理环节');
  }
  if (!readySet.size) {
    issues.push('暂无已就绪 Agent / 模型');
  }
  if (enabled.length > 1) {
    const connected = new Set();
    edgeList.forEach(e => {
      if (e?.from && e?.to) { connected.add(e.from); connected.add(e.to); }
    });
    const isolated = enabled.filter(s => !connected.has(s.id));
    if (isolated.length) {
      issues.push(`孤立节点：${isolated.map(s => s.label).slice(0, 2).join('、')}`);
    }
  }
  const ingestIdx = enabled.findIndex(s => s.phase_group === 'ingest');
  const execIdx = enabled.findIndex(s => s.phase_group === 'execute');
  if (ingestIdx >= 0 && execIdx >= 0 && ingestIdx > execIdx) {
    issues.push('「消息接收」顺序位于「任务执行」之后');
  }
  const missingAgents = enabled.filter(s => s.agent && s.agent !== 'auto' && !readySet.has(s.agent));
  if (missingAgents.length) {
    issues.push(`${missingAgents[0].label} 指定引擎未启用`);
  }
  return {
    ok: issues.length === 0,
    readyCount: Math.max(0, readySet.size),
    enabledCount: enabled.length,
    issues,
    label: issues.length === 0
      ? `✓ ${enabled.length} 环连通 · ${readySet.size} 引擎在线`
      : `⚠ ${issues[0]}`,
    title: issues.length ? issues.join('；') : '链路结构与引擎就绪状态均正常',
  };
}

function _wfCubicBezier(x1, y1, x2, y2) {
  const dx = Math.max(54, Math.abs(x2 - x1) * 0.45);
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}

function _wfDrawComfyEdges(wrapEl, stages, edges, draftWire = null) {
  const svg = wrapEl?.querySelector('svg.wf-comfy-edges');
  if (!svg) return;
  const ns = 'http://www.w3.org/2000/svg';
  const nodeMap = new Map();
  stages.forEach((st, i) => {
    const el = wrapEl.querySelector(`.wf-cnode[data-wf-node-id="${CSS.escape(st.id)}"]`);
    const pos = st.pos || _wfDefaultStagePos(i);
    const h = el ? el.offsetHeight || 124 : 124;
    nodeMap.set(st.id, { x: pos.x, y: pos.y, w: WF_NODE_W, h });
  });

  svg.setAttribute('width', '6000');
  svg.setAttribute('height', '4000');
  svg.setAttribute('viewBox', '-2000 -1000 6000 4000');
  svg.innerHTML = '';

  for (const edge of (edges || [])) {
    const a = nodeMap.get(edge.from);
    const b = nodeMap.get(edge.to);
    if (!a || !b) continue;
    const x1 = a.x + a.w;
    const y1 = a.y + Math.min(WF_PORT_Y, a.h / 2);
    const x2 = b.x;
    const y2 = b.y + Math.min(WF_PORT_Y, b.h / 2);
    const d = _wfCubicBezier(x1, y1, x2, y2);

    const g = document.createElementNS(ns, 'g');
    g.setAttribute('class', 'wf-edge-grp');
    g.dataset.edgeId = edge.id;

    const hit = document.createElementNS(ns, 'path');
    hit.setAttribute('d', d);
    hit.setAttribute('class', 'wf-edge-hit');
    hit.dataset.cmdEdgeDel = edge.id;
    const title = document.createElementNS(ns, 'title');
    title.textContent = '点击断开此连线';
    hit.appendChild(title);

    const vis = document.createElementNS(ns, 'path');
    vis.setAttribute('d', d);
    vis.setAttribute('class', 'wf-edge-path');

    g.appendChild(vis);
    g.appendChild(hit);
    svg.appendChild(g);
  }

  if (draftWire) {
    const vis = document.createElementNS(ns, 'path');
    vis.setAttribute('d', _wfCubicBezier(draftWire.x1, draftWire.y1, draftWire.x2, draftWire.y2));
    vis.setAttribute('class', 'wf-edge-path is-draft');
    svg.appendChild(vis);
  }
}

function _wfRenderTemplateBarHtml(draft, scope) {
  const isOb = scope === 'ob';
  const cmdTpl = isOb ? 'wfobapplytpl' : 'wfapplytpl';
  const templates = _wfTemplates();
  const activeTplId = _wfMatchTemplateId(draft, templates);
  return `<div class="wf-tpl-bar" role="region" aria-label="常用推荐流程模板">
    <span class="wf-tpl-label">推荐模板</span>
    <div class="wf-tpl-list">
      ${templates.map(t => {
        const isActive = t.id === activeTplId;
        const cnt = (t.stages || []).length;
        return `<button type="button" class="wf-tpl-pill ${isActive ? 'is-active' : ''}" data-cmd="${cmdTpl}" data-key="${esc(t.id)}" aria-pressed="${isActive ? 'true' : 'false'}" title="${esc(t.summary || t.name)}">
          <span>${esc(t.name)}</span>
          <span class="wf-tpl-cnt">${cnt}环</span>
        </button>`;
      }).join('')}
    </div>
  </div>`;
}

function _wfAgentPickerOptions(catalog, selectedAgent, includeAdd = false) {
  const cur = selectedAgent || 'auto';
  const opts = (catalog || []).map(a => ({
    value: a.id,
    label: a.label,
    shortLabel: a.label,
    logo: a.id,
    badge: a.kind === 'auto' ? '推荐' : (a.ready ? '' : '未启用'),
    badgeTone: a.kind === 'auto' ? 'accent' : '',
    selected: cur === a.id,
  }));
  if (includeAdd) {
    opts.push({
      value: '__add_agent__',
      label: '扫描 / 接入更多 Agent…',
      shortLabel: '+ 接入 Agent',
      icon: 'plus',
      sepBefore: true,
    });
  }
  return opts;
}

function _wfRenderComfyCanvasHtml(stages, selectedId, catalog, vp, opts = {}) {
  const scope = opts.scope || 'main';
  const isOb = scope === 'ob';
  const cmdSelect = opts.selectCmd || (isOb ? 'wfobselectstage' : 'wfselectstage');
  const cmdToggle = opts.toggleCmd || (isOb ? 'wfobtogglestage' : 'wftogglestage');
  const cmdAdd = opts.addCmd || (isOb ? 'wfobaddstage' : 'wfaddstage');
  const cmdZoom = isOb ? 'wfobzoom' : 'wfzoom';
  const cmdFit = isOb ? 'wfobzoomfit' : 'wfzoomfit';
  const cmdFs = isOb ? 'wfobfullscreen' : 'wffullscreen';
  const telem = opts.telemetry || {};
  const zoomPct = Math.round(Number(vp?.zoom || 0.9) * 100);
  const health = opts.health || null;
  const drawerHtml = opts.drawerHtml || '';
  const composerHtml = opts.composerHtml || '';
  const tplBarHtml = _wfRenderTemplateBarHtml({ template_id: opts.templateId || '', stages }, scope);

  const nodesHtml = (stages || []).map((st, idx) => {
    const isSel = st.id === selectedId;
    const isOff = !st.enabled;
    const effAgent = st.agent || 'auto';
    const effParams = st.model_params || {};
    const agentLbl = _wfAgentLabel(effAgent, catalog);
    const catalogScope = isOb ? 'wf-ob' : 'wf-main';
    const rules = Array.isArray(st.dispatch_rules) ? st.dispatch_rules : [];
    const guard = st.guardrails && typeof st.guardrails === 'object' ? st.guardrails : {};
    const redlineCount = Array.isArray(guard.pre_block_rules) ? guard.pre_block_rules.length : 0;
    const hasGuardBadge = redlineCount > 0 || st.gate === 'confirm' || (st.phase_group === 'review' && guard.independent_reviewer);
    const guardBadgeLabel = redlineCount > 0
      ? `守卫 ${redlineCount}`
      : (st.phase_group === 'review' && guard.independent_reviewer ? '独立核验' : '需确认');
    const agentControlHtml = typeof renderExecCascadePicker === 'function'
      ? `<div class="wf-node-agent-picker" data-wf-node-agent="${esc(st.id)}">
          ${renderExecCascadePicker({
            id: `wfNodeAgent_${scope}_${st.id}`,
            scope: catalogScope,
            routingSlot: st.id,
            agentId: effAgent,
            modelParams: effParams,
            title: `${st.label} · 选择 Agent / 模型`,
            ariaLabel: `${st.label} 执行 Agent 或模型版本`,
            hideCustomRouting: true,
            includeAuto: true,
            allowOfflineCli: true,
            useLogos: true,
            catalogScope,
            includeAddAgent: !isOb,
            extraClass: 'is-block select-pill-inline wf-node-agent-pill',
            btnClass: 'wf-node-agent-btn',
          })}
        </div>`
      : (typeof richPicker === 'function'
        ? `<div class="wf-node-agent-picker" data-wf-node-agent="${esc(st.id)}">
            ${richPicker({
              id: `wfNodeAgent_${scope}_${st.id}`,
              title: `${st.label} · 选择 Agent / 模型`,
              ariaLabel: `${st.label} 执行 Agent 或模型`,
              layout: 'dense',
              extraClass: 'is-block select-pill-inline wf-node-agent-pill',
              btnClass: 'wf-node-agent-btn',
              options: _wfAgentPickerOptions(catalog, effAgent, !isOb),
            })}
          </div>`
        : `<div class="wf-node-agent">
            <span class="wf-dot ${effAgent === 'auto' ? 'is-auto' : 'is-pinned'}" aria-hidden="true"></span>
            <span class="truncate">${esc(agentLbl)}</span>
          </div>`);

    const routesPreviewHtml = rules.length ? `<div class="wf-node-routes" data-wf-node-routes="${esc(st.id)}">
      ${rules.slice(0, 2).map(r => {
        return `<div class="wf-node-route-row" data-wf-route-row="${esc(r.id)}">
          <span class="wf-route-cond truncate">${esc(r.when || '未填场景')}</span>
          <span class="wf-route-arrow" aria-hidden="true">→</span>
          <span class="wf-route-target truncate">${esc(_wfAgentLabel(r.agent || 'auto', catalog))}</span>
          ${r.require_approval ? '<span class="wf-route-lock" title="命中时需先人工审批">阻</span>' : ''}
        </div>`;
      }).join('')}
      ${rules.length > 2 ? `<div class="wf-node-route-more">+${rules.length - 2} 条分流${st.parallel_dispatch ? ' · 并行拆单' : ''}</div>` : (st.parallel_dispatch && rules.length > 1 ? '<div class="wf-node-route-more">支持同时命中并行拆单</div>' : '')}
    </div>` : '';

    return `<article class="wf-cnode is-phase-${esc(st.phase_group)} ${isSel ? 'is-selected' : ''} ${isOff ? 'is-bypassed' : ''}" data-wf-node-id="${esc(st.id)}">
      <button type="button" class="wf-port is-in" data-wf-port-in="${esc(st.id)}" title="输入接口" aria-label="输入接口"></button>
      <div class="wf-cnode-head" data-wf-drag-node="${esc(st.id)}" title="拖动调整节点位置，点击选中配置">
        <div class="wf-cnode-title-wrap">
          <span class="wf-cnode-num">${idx + 1}</span>
          <strong class="wf-cnode-title truncate">${esc(st.label)}</strong>
        </div>
        <button type="button" class="wf-bypass-btn ${isOff ? 'is-off' : 'is-on'}" data-cmd="${cmdToggle}" data-key="${esc(st.id)}" title="${isOff ? '点击启用' : '点击旁路'}">${isOff ? '旁路' : '运行'}</button>
      </div>
      <div class="wf-cnode-body" data-cmd="${cmdSelect}" data-key="${esc(st.id)}">
        <div class="wf-cnode-row">
          <span class="wf-cnode-k">${esc(_wfPhaseLabel(st.phase_group))}</span>
          ${hasGuardBadge ? `<span class="wf-cnode-guard" title="已开启阻断与守卫策略">${WF_ICON_SHIELD}<span>${esc(guardBadgeLabel)}</span></span>` : ''}
          ${st.phase_group === 'ingest' && st.ingest_mode === 'manual_only' ? '<span class="wf-cnode-gate">仅手动</span>' : ''}
        </div>
        ${agentControlHtml}
        ${routesPreviewHtml}
        ${st.skills?.length ? `<div class="wf-cnode-skills">${st.skills.slice(0, 2).map(sk => `<span>${esc(sk)}</span>`).join('')}${st.skills.length > 2 ? `<span>+${st.skills.length - 2}</span>` : ''}</div>` : ''}
        <small class="wf-cnode-meta">${esc(_wfStageTelemetryHint(st, telem) || (st.prompt || '').slice(0, 48))}</small>
      </div>
      <button type="button" class="wf-port is-out" data-wf-port-out="${esc(st.id)}" title="按住拖向其他节点输入口连线" aria-label="输出接口"></button>
    </article>`;
  }).join('');

  return `<div class="wf-comfy-wrap ${opts.compact ? 'is-compact' : ''} ${drawerHtml ? 'has-drawer' : ''}" data-wf-canvas-scope="${esc(scope)}">
    <div class="wf-comfy-hud">
      <div class="wf-comfy-hud-group">
        <button type="button" class="wf-hud-btn" data-cmd="${cmdZoom}" data-key="-0.12" aria-label="缩小画布" title="缩小画布">−</button>
        <span class="wf-hud-pct">${zoomPct}%</span>
        <button type="button" class="wf-hud-btn" data-cmd="${cmdZoom}" data-key="0.12" aria-label="放大画布" title="放大画布">+</button>
        <button type="button" class="wf-hud-icon-btn" data-cmd="${cmdFit}" title="适应画布" aria-label="适应画布">${WF_ICON_FIT}</button>
        ${health ? `<span class="wf-health-pill ${health.ok ? 'is-ok' : 'is-warn'}" title="${esc(health.title)}">${esc(health.label)}</span>` : ''}
      </div>
      <div class="wf-comfy-hud-group">
        ${!isOb && workflowHubState.dirty ? `<button type="button" class="wf-hud-icon-btn is-primary" data-cmd="wfsavedraft" title="保存画布配置" aria-label="保存画布配置">${ICONS.check}</button>` : ''}
        ${!opts.hideAdd && stages.length < 12 ? `<button type="button" class="wf-hud-icon-btn is-primary" data-cmd="${cmdAdd}" title="添加节点" aria-label="添加节点">${ICONS.plus}</button>` : ''}
        <button type="button" class="wf-hud-icon-btn desktop-only ${opts.fullscreen ? 'is-active' : ''}" data-cmd="${cmdFs}" title="${opts.fullscreen ? '退出全屏画布' : '全屏画布'}" aria-label="${opts.fullscreen ? '退出全屏画布' : '全屏画布'}">${opts.fullscreen ? WF_ICON_COMPRESS : ICONS.expand}</button>
      </div>
    </div>
    ${tplBarHtml}
    <div class="wf-comfy-viewport">
      <div class="wf-comfy-world">
        <svg class="wf-comfy-edges" aria-hidden="true"></svg>
        <div class="wf-comfy-nodes">${nodesHtml}</div>
      </div>
      ${drawerHtml}
      ${composerHtml}
    </div>
  </div>`;
}

function _wfApplyViewportDom(wrapEl, vp) {
  const viewport = wrapEl?.querySelector('.wf-comfy-viewport');
  const world = wrapEl?.querySelector('.wf-comfy-world');
  if (!viewport || !world) return;
  const x = Number(vp?.x || 0);
  const y = Number(vp?.y || 0);
  const z = Number(vp?.zoom || 0.9);
  world.style.transform = `translate(${x}px, ${y}px) scale(${z})`;
  const step = Math.max(12, Math.round(24 * z));
  viewport.style.backgroundSize = `${step}px ${step}px`;
  viewport.style.backgroundPosition = `${Math.round(x)}px ${Math.round(y)}px`;
  const pct = wrapEl.querySelector('.wf-hud-pct');
  if (pct) pct.textContent = `${Math.round(z * 100)}%`;
}

function _wfMountComfyCanvas(scopeEl, ctx) {
  if (!scopeEl) return;
  const wrapEl = scopeEl.querySelector(`.wf-comfy-wrap[data-wf-canvas-scope="${ctx.scope}"]`);
  if (!wrapEl) return;

  const stages = ctx.getStages();
  const edges = ctx.getEdges();
  stages.forEach((st, i) => {
    const pos = st.pos || _wfDefaultStagePos(i, stages.length);
    const nodeEl = wrapEl.querySelector(`.wf-cnode[data-wf-node-id="${CSS.escape(st.id)}"]`);
    if (nodeEl) {
      nodeEl.style.left = `${pos.x}px`;
      nodeEl.style.top = `${pos.y}px`;
    }
  });

  const vp = ctx.getVp();
  if (!ctx.isVpInited()) {
    const viewport = wrapEl.querySelector('.wf-comfy-viewport');
    const fitted = _wfComputeFitViewport(stages, viewport?.clientWidth || 860, viewport?.clientHeight || 460);
    vp.x = fitted.x;
    vp.y = fitted.y;
    vp.zoom = fitted.zoom;
    ctx.setVpInited(true);
  }
  _wfApplyViewportDom(wrapEl, vp);
  _wfDrawComfyEdges(wrapEl, stages, edges);
  if (typeof syncAllApPickers === 'function') syncAllApPickers(wrapEl);

  if (!wrapEl.dataset.agentPickerBound) {
    wrapEl.dataset.agentPickerBound = '1';
    wrapEl.addEventListener('change', ev => {
      const sel = ev.target;
      const box = sel?.closest?.('.wf-node-agent-picker[data-wf-node-agent]');
      if (!box) return;
      const nid = box.dataset.wfNodeAgent || '';
      const val = String(sel.value || 'auto');
      if (val === '__add_agent__') {
        if (typeof command === 'function') command('openagentonboard', '');
        if (typeof render === 'function') render();
        return;
      }
      if (nid && typeof ctx.onPickNodeAgent === 'function') {
        ctx.onPickNodeAgent(nid, val);
      }
    });
  }

  // Drop palette agent pills onto any node
  wrapEl.querySelectorAll('.wf-cnode[data-wf-node-id]').forEach(nodeEl => {
    if (nodeEl.dataset.dropBound) return;
    nodeEl.dataset.dropBound = '1';
    nodeEl.addEventListener('dragover', ev => { ev.preventDefault(); nodeEl.classList.add('is-drop-over'); });
    nodeEl.addEventListener('dragleave', () => { nodeEl.classList.remove('is-drop-over'); });
    nodeEl.addEventListener('drop', ev => {
      ev.preventDefault();
      nodeEl.classList.remove('is-drop-over');
      const aid = ev.dataTransfer?.getData('text/plain') || '';
      const nid = nodeEl.dataset.wfNodeId || '';
      if (aid && nid) ctx.onDropAgent(nid, aid);
    });
  });

  if (wrapEl.dataset.comfyBound) return;
  wrapEl.dataset.comfyBound = '1';

  const viewport = wrapEl.querySelector('.wf-comfy-viewport');
  if (!viewport) return;

  viewport.addEventListener('wheel', ev => {
    if (ev.target.closest?.('.wf-node-drawer, .wf-omni-dock, #apPopover')) return;
    ev.preventDefault();
    const curVp = ctx.getVp();
    const rect = viewport.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const oldZ = Number(curVp.zoom || 0.9);
    const factor = ev.deltaY > 0 ? 0.92 : 1.08;
    const nextZ = Math.max(0.45, Math.min(1.65, Number((oldZ * factor).toFixed(3))));
    const worldX = (mx - curVp.x) / oldZ;
    const worldY = (my - curVp.y) / oldZ;
    curVp.zoom = nextZ;
    curVp.x = Math.round(mx - worldX * nextZ);
    curVp.y = Math.round(my - worldY * nextZ);
    _wfApplyViewportDom(wrapEl, curVp);
  }, { passive: false });

  viewport.addEventListener('pointerdown', ev => {
    const target = ev.target;
    if (
      target.closest?.('.wf-bypass-btn')
      || target.closest?.('.wf-omni-dock')
      || target.closest?.('.wf-node-drawer')
      || target.closest?.('.wf-node-agent-picker')
      || target.closest?.('[data-picker-trigger]')
    ) return;

    // 1. Click edge to disconnect
    const edgeHit = target.closest?.('[data-cmd-edge-del]');
    if (edgeHit) {
      ev.stopPropagation();
      ctx.onDeleteEdge(edgeHit.dataset.cmdEdgeDel);
      return;
    }

    // 2. Start rubber-band wire from output port
    const outPort = target.closest?.('[data-wf-port-out]');
    if (outPort) {
      ev.preventDefault();
      ev.stopPropagation();
      const fromId = outPort.dataset.wfPortOut;
      const stagesNow = ctx.getStages();
      const fromSt = stagesNow.find(s => s.id === fromId);
      const fromNodeEl = wrapEl.querySelector(`.wf-cnode[data-wf-node-id="${CSS.escape(fromId)}"]`);
      if (!fromSt || !fromNodeEl) return;
      const pos = fromSt.pos || { x: 40, y: 80 };
      const x1 = pos.x + WF_NODE_W;
      const y1 = pos.y + Math.min(WF_PORT_Y, (fromNodeEl.offsetHeight || 124) / 2);

      let wireRaf = 0;
      const onMove = mv => {
        const curVp = ctx.getVp();
        const rect = viewport.getBoundingClientRect();
        const wx = (mv.clientX - rect.left - curVp.x) / curVp.zoom;
        const wy = (mv.clientY - rect.top - curVp.y) / curVp.zoom;
        if (wireRaf) return;
        wireRaf = requestAnimationFrame(() => {
          wireRaf = 0;
          _wfDrawComfyEdges(wrapEl, ctx.getStages(), ctx.getEdges(), { x1, y1, x2: wx, y2: wy });
        });
      };
      const cleanupWire = () => {
        if (wireRaf) { cancelAnimationFrame(wireRaf); wireRaf = 0; }
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onCancel);
      };
      const onCancel = () => {
        cleanupWire();
        _wfDrawComfyEdges(wrapEl, ctx.getStages(), ctx.getEdges());
      };
      const onUp = up => {
        cleanupWire();
        const dropEl = document.elementFromPoint(up.clientX, up.clientY);
        const inPort = dropEl?.closest?.('[data-wf-port-in]') || dropEl?.closest?.('.wf-cnode[data-wf-node-id]');
        const toId = inPort?.dataset?.wfPortIn || inPort?.dataset?.wfNodeId || '';
        if (toId && toId !== fromId) ctx.onAddEdge(fromId, toId);
        else _wfDrawComfyEdges(wrapEl, ctx.getStages(), ctx.getEdges());
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onCancel);
      return;
    }

    // 3. Drag node header
    const dragHead = target.closest?.('[data-wf-drag-node]');
    if (dragHead) {
      ev.preventDefault();
      ev.stopPropagation();
      const nid = dragHead.dataset.wfDragNode;
      const st = ctx.getStages().find(s => s.id === nid);
      const nodeEl = wrapEl.querySelector(`.wf-cnode[data-wf-node-id="${CSS.escape(nid)}"]`);
      if (!st || !nodeEl) return;
      const curVp = ctx.getVp();
      const startX = ev.clientX;
      const startY = ev.clientY;
      const origX = Number(st.pos?.x || 40);
      const origY = Number(st.pos?.y || 80);
      let moved = false;
      let dragRaf = 0;

      const onMove = mv => {
        const dx = (mv.clientX - startX) / curVp.zoom;
        const dy = (mv.clientY - startY) / curVp.zoom;
        if (Math.hypot(mv.clientX - startX, mv.clientY - startY) > 4) moved = true;
        st.pos = { x: Math.round(origX + dx), y: Math.round(origY + dy) };
        nodeEl.style.left = `${st.pos.x}px`;
        nodeEl.style.top = `${st.pos.y}px`;
        if (!dragRaf) {
          dragRaf = requestAnimationFrame(() => {
            dragRaf = 0;
            _wfDrawComfyEdges(wrapEl, ctx.getStages(), ctx.getEdges());
          });
        }
      };
      const onUp = () => {
        if (dragRaf) { cancelAnimationFrame(dragRaf); dragRaf = 0; }
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onUp);
        _wfDrawComfyEdges(wrapEl, ctx.getStages(), ctx.getEdges());
        if (moved) ctx.onNodeMoved();
        else ctx.onSelectNode(nid);
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onUp);
      return;
    }

    // 4. Pan canvas background when not clicking node body
    if (!target.closest?.('.wf-cnode')) {
      ev.preventDefault();
      const curVp = ctx.getVp();
      const sx = ev.clientX;
      const sy = ev.clientY;
      const ox = curVp.x;
      const oy = curVp.y;
      let moved = false;
      viewport.classList.add('is-panning');
      const onMove = mv => {
        if (Math.hypot(mv.clientX - sx, mv.clientY - sy) > 4) moved = true;
        curVp.x = Math.round(ox + (mv.clientX - sx));
        curVp.y = Math.round(oy + (mv.clientY - sy));
        _wfApplyViewportDom(wrapEl, curVp);
      };
      const onUp = () => {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onUp);
        viewport.classList.remove('is-panning');
        if (!moved && typeof ctx.onBlankClick === 'function') ctx.onBlankClick();
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onUp);
    }
  });
}

/* ============================================================================
 * Inspector / Architect Chat / Dry-Run Shared Cards
 * ============================================================================ */
function _wfRenderInspectorHtml(draft, selectedId, catalog, baseHub, opts = {}) {
  const isOb = Boolean(opts.onboarding);
  const stages = draft.stages || [];
  const idx = Math.max(0, stages.findIndex(s => s.id === selectedId));
  const st = stages[idx];
  if (!st) return '';
  const telem = baseHub.telemetry || {};
  const availSkillsRaw = opts.skillsList || baseHub.available_skills || [];
  const availSkills = availSkillsRaw.map(_wfNormalizeSkillItem).filter(sk => sk.id);
  const availById = new Map(availSkills.map(sk => [sk.id, sk]));
  const skillMode = _wfStageSkillMode(st);
  const pickedSkills = Array.isArray(st.skills) ? st.skills : [];
  const pickedSet = new Set(pickedSkills);
  const { recommended, scoreMap } = _wfRecommendSkillsForStage(st, availSkills);
  const inspQuery = String(isOb ? workflowHubState.ob.inspSkillQuery : workflowHubState.inspSkillQuery || '').trim();
  const inspQueryLow = inspQuery.toLowerCase();

  const formId = isOb ? 'wfObInspectorForm' : 'wfInspectorForm';
  const labelId = isOb ? 'wfObStageLabelInput' : 'wfStageLabelInput';
  const promptId = isOb ? 'wfObStagePrompt' : 'wfStagePromptInput';
  const skillSearchId = isOb ? 'wfObStageSkillSearch' : 'wfStageSkillSearch';
  const skillCountId = isOb ? 'wfObStageSkillCount' : 'wfStageSkillCount';
  const cmdIngest = isOb ? 'wfobingestmode' : 'wfsetingestmode';
  const cmdSkill = isOb ? 'wfobtoggleskill' : 'wftoggleskill';
  const cmdSkillMode = isOb ? 'wfobsetskillmode' : 'wfsetskillmode';
  const cmdPinSkill = isOb ? 'wfobpinskill' : 'wfpinskill';
  const cmdClearSkills = isOb ? 'wfobclearskills' : 'wfclearskills';
  const cmdMove = isOb ? 'wfobmovestage' : 'wfmovestage';
  const cmdDel = isOb ? 'wfobdeletestage' : 'wfdeletestage';
  const cmdChip = isOb ? 'wfobappendprompt' : 'wfappendprompt';
  const cmdAddRule = isOb ? 'wfobaddrule' : 'wfaddrule';
  const cmdPresetFeBe = isOb ? 'wfobpresetfebe' : 'wfpresetfebe';
  const cmdDelRule = isOb ? 'wfobdelrule' : 'wfdelrule';
  const cmdRuleLock = isOb ? 'wfobrulelock' : 'wfrulelock';
  const cmdToggleParallel = isOb ? 'wfobtoggleparallel' : 'wftoggleparallel';
  const cmdGateSeg = isOb ? 'wfobsetgate' : 'wfsetgate';
  const cmdGuardPreset = isOb ? 'wfobtogglepreblock' : 'wftogglepreblock';
  const cmdGuardAdd = isOb ? 'wfobaddpreblock' : 'wfaddpreblock';
  const cmdIndepReview = isOb ? 'wfobtoggleindep' : 'wftoggleindep';
  const cmdAutoReject = isOb ? 'wfobtoggleautoreject' : 'wftoggleautoreject';
  const cmdRejectLoops = isOb ? 'wfobsetrejectloops' : 'wfsetrejectloops';
  const guardInputId = isOb ? 'wfObGuardCustomInput' : 'wfGuardCustomInput';
  if (!Array.isArray(st.dispatch_rules)) st.dispatch_rules = [];
  if (!st.guardrails || typeof st.guardrails !== 'object') {
    st.guardrails = { pre_block_rules: [], auto_reject: true, max_reject_loops: 3, independent_reviewer: st.phase_group === 'review' };
  }
  if (!Array.isArray(st.guardrails.pre_block_rules)) st.guardrails.pre_block_rules = [];
  const rules = st.dispatch_rules;
  const guard = st.guardrails;

  const phasePicker = typeof richPicker === 'function' ? richPicker({
    id: isOb ? 'wfObStagePhasePicker' : 'wfStagePhasePicker',
    name: 'phase_group',
    title: '环节阶段类型',
    ariaLabel: '环节阶段类型',
    layout: 'compact',
    extraClass: 'is-block select-pill-form',
    btnClass: 'ap-form-picker-btn',
    options: [
      { value: 'ingest', label: '① 消息接收（输入网关）', selected: st.phase_group === 'ingest' },
      { value: 'triage', label: '② 加工处理（去噪分拣）', selected: st.phase_group === 'triage' },
      { value: 'goal', label: '③ 目标定制（对齐口径）', selected: st.phase_group === 'goal' },
      { value: 'plan', label: '④ 任务拆解（方案规划）', selected: st.phase_group === 'plan' },
      { value: 'execute', label: '⑤ 任务执行（工具落地）', selected: st.phase_group === 'execute' },
      { value: 'review', label: '⑥ 自动验收（质量复核）', selected: st.phase_group === 'review' },
      { value: 'distill', label: '⑦ 经验沉淀（模板复用）', selected: st.phase_group === 'distill' },
    ],
  }) : '';

  const wfScope = isOb ? 'wf-ob' : 'wf-main';
  const agentPicker = typeof renderExecCascadePicker === 'function' ? renderExecCascadePicker({
    id: isOb ? 'wfObStageAgentPicker' : 'wfStageAgentPicker',
    name: 'agent',
    scope: wfScope,
    routingSlot: st.id,
    agentId: st.agent || 'auto',
    modelParams: st.model_params || {},
    title: '选择 Agent / 模型版本',
    ariaLabel: '选择 Agent 或模型版本',
    hideCustomRouting: true,
    includeAuto: true,
    allowOfflineCli: true,
    useLogos: true,
    catalogScope: wfScope,
    includeAddAgent: false,
    extraClass: 'is-block select-pill-form',
    btnClass: 'ap-form-picker-btn',
  }) : (typeof richPicker === 'function' ? richPicker({
    id: isOb ? 'wfObStageAgentPicker' : 'wfStageAgentPicker',
    name: 'agent',
    title: '选择 Agent / 独立模型',
    ariaLabel: '选择 Agent 或独立模型',
    layout: 'dense',
    extraClass: 'is-block select-pill-form',
    btnClass: 'ap-form-picker-btn',
    options: _wfAgentPickerOptions(catalog, st.agent || 'auto', false),
  }) : '');

  const promptChips = {
    ingest: ['仅手动交办，不接外部源', '多条碎片消息先自动合并'],
    triage: ['过滤普通寒暄，研发需求补充验收标准', '重复信号合并至现有候选'],
    goal: ['自动对齐组织线当前长期目标'],
    plan: ['高风险改动先只读排查影响面'],
    execute: ['改动代码须附语法检查与单元测试输出'],
    review: ['对照验收标准核验真实证据'],
    distill: ['返工或高赞交付后总结 1 条检查项'],
  }[st.phase_group] || ['围绕当前职责独立完成并给出结构化结果'];

  let contextBar = '';
  if (st.phase_group === 'ingest') {
    contextBar = `<div class="wf-ctx-bar">
      <div class="wf-ctx-copy">
        <strong>外部消息源（可选）· ${isOb ? '沙盒可选' : (telem.feishu_ready ? '飞书已认证' : '可按需配置')}</strong>
        <small>不挂外部消息源时，直接以「仅手动交办」跑通后 6 环。</small>
      </div>
      <div class="wf-ctx-acts">
        <div class="wf-seg" role="group" aria-label="接收入口模式">
          <button type="button" class="wf-seg-btn ${st.ingest_mode !== 'manual_only' ? 'is-active' : ''}" data-cmd="${cmdIngest}" data-key="hybrid">外部源 + 手动</button>
          <button type="button" class="wf-seg-btn ${st.ingest_mode === 'manual_only' ? 'is-active' : ''}" data-cmd="${cmdIngest}" data-key="manual_only">仅手动交办</button>
        </div>
        ${isOb ? '' : '<button type="button" class="btn-sm" data-cmd="wfgoceochannels">配飞书/信源 →</button>'}
      </div>
    </div>`;
  } else if (st.phase_group === 'goal' && !isOb) {
    contextBar = `<div class="wf-ctx-bar">
      <div class="wf-ctx-copy"><strong>长期目标库 · ${Number(telem.active_goals || 0)} 项活跃目标</strong></div>
      <button type="button" class="btn-sm" data-cmd="page" data-key="projects">管理目标 →</button>
    </div>`;
  } else if (st.phase_group === 'distill' && !isOb) {
    const tips = baseHub.recent_tips || [];
    contextBar = `<div class="wf-ctx-bar is-col">
      <div class="wf-ctx-copy"><strong>经验沉淀 · ${tips.length} 条活跃检查项</strong><small>返工与高赞交付后自动沉淀并在同类任务注入。</small></div>
    </div>`;
  }

  const closeCmd = isOb ? 'wfobcloseinspector' : 'wfcloseinspector';
  const skillStatusText = skillMode === 'pin'
    ? `已绑 ${pickedSkills.length} / 8`
    : (skillMode === 'off' ? '不挂载' : '自动按需');

  let skillsBodyHtml = '';
  if (skillMode === 'auto') {
    const recTop = recommended.slice(0, 4);
    const totalCountText = workflowHubState.skillsLoading && !availSkills.length
      ? '正在同步本机全部 Skills…'
      : (availSkills.length
        ? `默认由执行引擎按任务内容与节点职责自动挑选本机 Skills（共 ${availSkills.length} 个可用），无需逐个手动勾选。`
        : '暂未扫描到本机 Skills（可在第一步扫描本机或进入 Skills 页管理）。');
    skillsBodyHtml = `<p class="hint wf-skill-mode-hint">${totalCountText}</p>
      ${recTop.length ? `<div class="wf-skill-rec-box">
        <span class="wf-skill-sub-label">契合本节点推荐（点选即固定必用）</span>
        <div class="wf-skill-pills">
          ${recTop.map(sk => {
            const on = pickedSet.has(sk.id);
            return `<button type="button" class="wf-skill-pill ${on ? 'is-on' : ''}" data-cmd="${cmdPinSkill}" data-key="${esc(sk.id)}" title="${esc(sk.summary || sk.name)}">${on ? '✓' : '＋'} ${esc(sk.name)}</button>`;
          }).join('')}
        </div>
      </div>` : ''}
      ${availSkills.length ? `<div class="wf-skill-auto-foot">
        <button type="button" class="textlink" data-cmd="${cmdSkillMode}" data-key="pin">从全部 ${availSkills.length} 个中手动指定 ›</button>
      </div>` : ''}`;
  } else if (skillMode === 'off') {
    skillsBodyHtml = '<p class="hint wf-skill-mode-hint">本节点已设为不额外挂载 Skill 上下文，仅按节点职责提示词执行（不影响用户对话中显式用 /skill 点名）。</p>';
  } else {
    const orderedSkills = availSkills.slice().sort((a, b) => {
      const pa = pickedSet.has(a.id) ? 1 : 0;
      const pb = pickedSet.has(b.id) ? 1 : 0;
      if (pa !== pb) return pb - pa;
      const sa = scoreMap.get(a.id) || 0;
      const sb = scoreMap.get(b.id) || 0;
      if (sa !== sb) return sb - sa;
      return a.name.localeCompare(b.name);
    });
    let visCount = 0;
    const rowsHtml = orderedSkills.map(sk => {
      const picked = pickedSet.has(sk.id);
      const isRec = !picked && (scoreMap.get(sk.id) || 0) > 0;
      const topSrc = sk.sources[0] ? _wfSkillSourceLabel(sk.sources[0]) : '';
      const hay = `${sk.id} ${sk.name} ${sk.summary} ${sk.sources.join(' ')}`.toLowerCase();
      const matched = !inspQueryLow || hay.includes(inspQueryLow);
      if (matched) visCount += 1;
      return `<button type="button" class="wf-insp-skill-row ${picked ? 'is-on' : ''}${matched ? '' : ' is-filtered-out'}" data-cmd="${cmdSkill}" data-key="${esc(sk.id)}" data-skill-hay="${esc(hay)}" role="option" aria-selected="${picked ? 'true' : 'false'}" title="${esc(sk.summary || sk.name)}">
        <span class="wf-check-box" aria-hidden="true">${picked ? _WF_CHECK_SVG : ''}</span>
        <span class="wf-insp-skill-main">
          <span class="wf-insp-skill-title-line">
            <strong class="wf-insp-skill-name">${esc(sk.name)}</strong>
            ${isRec ? '<span class="wf-insp-skill-rec-tag">推荐</span>' : ''}
          </span>
          ${sk.summary ? `<small class="wf-insp-skill-desc">${esc(sk.summary)}</small>` : ''}
        </span>
        ${topSrc ? `<span class="wf-skill-src">${esc(topSrc)}</span>` : ''}
      </button>`;
    }).join('');
    const pinnedChipsHtml = pickedSkills.length ? `<div class="wf-skill-pinned-bar">
      <div class="wf-skill-pills">
        ${pickedSkills.map(sid => {
          const skObj = availById.get(sid);
          const lbl = skObj ? skObj.name : sid;
          return `<button type="button" class="wf-skill-pill is-on" data-cmd="${cmdSkill}" data-key="${esc(sid)}" title="点击取消固定 ${esc(lbl)}">${esc(lbl)} <em>×</em></button>`;
        }).join('')}
      </div>
      <button type="button" class="textlink wf-skill-clear-btn" data-cmd="${cmdClearSkills}">清空</button>
    </div>` : '';
    const countLabel = inspQueryLow ? `匹配 ${visCount} / ${availSkills.length}` : `共 ${availSkills.length} 个`;
    skillsBodyHtml = `${pinnedChipsHtml}
      ${availSkills.length ? `<div class="wf-insp-skill-search">
        <span class="wf-skill-search-ico" aria-hidden="true">${_WF_SEARCH_SVG}</span>
        <input id="${skillSearchId}" type="text" class="wf-insp-skill-search-in" value="${esc(inspQuery)}" placeholder="搜索名称 / 说明 / 来源…" aria-label="搜索可挂载 Skills" autocomplete="off" spellcheck="false">
        <span id="${skillCountId}" class="wf-insp-skill-count">${countLabel}</span>
      </div>
      <div class="wf-insp-skill-list" role="listbox" aria-multiselectable="true" aria-label="全部可挂载 Skills">
        ${rowsHtml}
        <p class="hint wf-insp-skill-empty"${visCount > 0 ? ' hidden' : ''}>没有匹配的 Skill，换个关键词试试。</p>
      </div>` : (workflowHubState.skillsLoading ? '<p class="hint wf-skill-mode-hint ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载全部本机 Skills…</span></p>' : '<p class="hint wf-skill-mode-hint">暂无可挂载 Skill（可在第一步扫描本机 Skills 或在 Skills 页创建）。</p>')}`;
  }

  const dispatchRulesHtml = rules.map((r, rIdx) => {
    const rulePickerId = isOb ? `wfObRuleAgent_${st.id}_${r.id}` : `wfRuleAgent_${st.id}_${r.id}`;
    const ruleAgentPicker = typeof richPicker === 'function' ? richPicker({
      id: rulePickerId,
      name: `rule_agent_${r.id}`,
      title: `分流条件 ${rIdx + 1} · 目标 Agent / 模型`,
      ariaLabel: `分流条件 ${rIdx + 1} 目标 Agent`,
      layout: 'dense',
      extraClass: 'is-block select-pill-form wf-rule-agent-picker',
      btnClass: 'ap-form-picker-btn',
      options: _wfAgentPickerOptions(catalog, r.agent || 'auto', false),
    }) : '';
    return `<div class="wf-rule-card" data-wf-rule-card="${esc(r.id)}">
      <div class="wf-rule-top">
        <span class="wf-rule-tag">当</span>
        <input type="text" class="wf-rule-when-in" data-wf-rule-id="${esc(r.id)}" maxlength="80" value="${esc(r.when || '')}" placeholder="如：前端页面 / API 接口 / 数据库变更" aria-label="分流触发场景">
        <button type="button" class="icon-btn-xs wf-rule-del" data-cmd="${cmdDelRule}" data-key="${esc(r.id)}" title="删除条件" aria-label="删除条件">${ICONS.close}</button>
      </div>
      <div class="wf-rule-bot">
        <span class="wf-rule-tag">交给</span>
        <div class="wf-rule-agent-wrap">${ruleAgentPicker}</div>
        <button type="button" class="wf-rule-lock-btn ${r.require_approval ? 'is-on' : ''}" data-cmd="${cmdRuleLock}" data-key="${esc(r.id)}" title="命中该分流条件时先暂停等待人工确认再执行">${r.require_approval ? '先阻断确认' : '直通'}</button>
      </div>
    </div>`;
  }).join('');

  const customGuardRules = guard.pre_block_rules.filter(r => !WF_PRESET_GUARDRAILS.includes(r));
  const blockCount = guard.pre_block_rules.length + (st.gate === 'confirm' ? 1 : 0);
  const rejectLoops = Number(guard.max_reject_loops || 3);
  const cmdInspTab = isOb ? 'wfobinspectortab' : 'wfinspectortab';
  const rawTab = isOb ? workflowHubState.ob.inspectorTab : workflowHubState.inspectorTab;
  const activeTab = ['basic', 'routing', 'skills'].includes(rawTab) ? rawTab : 'basic';
  const routingCount = rules.length + guard.pre_block_rules.length + (st.gate === 'confirm' ? 1 : 0) + (st.phase_group === 'review' && guard.independent_reviewer ? 1 : 0);
  const skillsTabBadge = skillMode === 'pin' ? `${pickedSkills.length}` : (skillMode === 'off' ? '关' : '自动');

  let tabBodyHtml = '';
  if (activeTab === 'basic') {
    tabBodyHtml = `${contextBar}
      <div class="wf-form-grid">
        <label class="wf-form-span2">节点名称<input id="${labelId}" name="label" type="text" maxlength="28" value="${esc(st.label)}" required></label>
        <label>阶段类型${phasePicker}</label>
        <label>默认 Agent / 模型${agentPicker}</label>
      </div>
      <div class="wf-prompt-box">
        <div class="wf-prompt-head">
          <strong>节点职责与约束</strong>
        </div>
        <textarea id="${promptId}" name="prompt" rows="4" maxlength="2000">${esc(st.prompt || '')}</textarea>
        <div class="wf-chip-row">
          ${promptChips.map(pc => `<button type="button" class="wf-mini-chip" data-cmd="${cmdChip}" data-key="${esc(pc)}">＋ ${esc(pc)}</button>`).join('')}
        </div>
      </div>`;
  } else if (activeTab === 'routing') {
    tabBodyHtml = `<div class="wf-dispatch-box">
        <div class="wf-prompt-head">
          <strong>条件分流</strong>
          <div class="wf-dispatch-head-acts">
            <button type="button" class="textlink" data-cmd="${cmdPresetFeBe}">前后端预设</button>
            ${rules.length < 6 ? `<button type="button" class="btn-sm" data-cmd="${cmdAddRule}">＋ 添加</button>` : ''}
          </div>
        </div>
        <p class="hint wf-box-hint">按任务关键词指派给指定引擎，未命中时自动走默认 Agent。</p>
        ${rules.length ? `<div class="wf-rule-list">${dispatchRulesHtml}</div>` : ''}
        <button type="button" class="wf-check-row ${st.parallel_dispatch ? 'is-on' : ''}" data-cmd="${cmdToggleParallel}" role="switch" aria-checked="${st.parallel_dispatch ? 'true' : 'false'}">
          <span>多条件同时命中时并行拆单执行</span>
          <span class="wf-mini-switch" aria-hidden="true"></span>
        </button>
      </div>
      <div class="wf-guard-box">
        <div class="wf-prompt-head">
          <strong>阻断与审核守卫</strong>
          <span class="wf-skill-status-pill ${blockCount ? 'is-warn' : ''}">${blockCount ? `已设 ${blockCount} 项` : '自动流转'}</span>
        </div>
        <div class="wf-guard-sub">
          <span class="wf-guard-label">流转门禁</span>
          <div class="wf-seg wf-guard-gate-seg" role="group" aria-label="节点流转门禁">
            <button type="button" class="wf-seg-btn ${st.gate === 'auto' ? 'is-active' : ''}" data-cmd="${cmdGateSeg}" data-key="auto">自动流转</button>
            <button type="button" class="wf-seg-btn ${st.gate === 'confirm' ? 'is-active' : ''}" data-cmd="${cmdGateSeg}" data-key="confirm">执行前确认</button>
            <button type="button" class="wf-seg-btn ${st.gate === 'bypass' ? 'is-active' : ''}" data-cmd="${cmdGateSeg}" data-key="bypass">旁路透传</button>
          </div>
        </div>
        <div class="wf-guard-sub">
          <span class="wf-guard-label">高危自动阻断红线</span>
          <div class="wf-guard-pills">
            ${WF_PRESET_GUARDRAILS.map(gr => {
              const on = guard.pre_block_rules.includes(gr);
              return `<button type="button" class="wf-guard-pill ${on ? 'is-on' : ''}" data-cmd="${cmdGuardPreset}" data-key="${esc(gr)}">${on ? '✓ ' : '＋ '}${esc(gr)}</button>`;
            }).join('')}
            ${customGuardRules.map(gr => `<button type="button" class="wf-guard-pill is-on is-custom" data-cmd="${cmdGuardPreset}" data-key="${esc(gr)}" title="点击移除">${esc(gr)} <em>×</em></button>`).join('')}
          </div>
          <div class="wf-guard-add-row">
            <input id="${guardInputId}" type="text" class="wf-guard-custom-in" maxlength="40" placeholder="自定义关键词，Enter 添加" aria-label="自定义阻断关键词">
            <button type="button" class="btn-sm" data-cmd="${cmdGuardAdd}">添加</button>
          </div>
        </div>
        ${st.phase_group === 'review' ? `<div class="wf-guard-sub wf-guard-review-sub">
          <button type="button" class="wf-check-row ${guard.independent_reviewer ? 'is-on' : ''}" data-cmd="${cmdIndepReview}" role="switch" aria-checked="${guard.independent_reviewer ? 'true' : 'false'}">
            <span>独立核验（禁用执行同款 Agent）</span>
            <span class="wf-mini-switch" aria-hidden="true"></span>
          </button>
          <button type="button" class="wf-check-row ${guard.auto_reject ? 'is-on' : ''}" data-cmd="${cmdAutoReject}" role="switch" aria-checked="${guard.auto_reject ? 'true' : 'false'}">
            <span>不达标自动打回原执行者</span>
            <span class="wf-mini-switch" aria-hidden="true"></span>
          </button>
          <div class="wf-guard-loop-row">
            <span class="wf-guard-label">连续打回上限</span>
            <div class="wf-seg wf-guard-loop-seg" role="group" aria-label="连续打回挂起上限">
              ${[1, 2, 3, 5].map(n => `<button type="button" class="wf-seg-btn ${rejectLoops === n ? 'is-active' : ''}" data-cmd="${cmdRejectLoops}" data-key="${n}">${n} 次</button>`).join('')}
            </div>
          </div>
        </div>` : ''}
      </div>`;
  } else {
    tabBodyHtml = `<div class="wf-skills-box">
        <div class="wf-prompt-head">
          <strong>Skills 策略</strong>
          <span class="wf-skill-status-pill ${skillMode === 'pin' && pickedSkills.length >= 8 ? 'is-limit' : ''}">${skillStatusText}</span>
        </div>
        <div class="wf-seg wf-skill-mode-seg" role="group" aria-label="节点 Skills 策略">
          <button type="button" class="wf-seg-btn ${skillMode === 'auto' ? 'is-active' : ''}" data-cmd="${cmdSkillMode}" data-key="auto">自动按需</button>
          <button type="button" class="wf-seg-btn ${skillMode === 'pin' ? 'is-active' : ''}" data-cmd="${cmdSkillMode}" data-key="pin">指定必用</button>
          <button type="button" class="wf-seg-btn ${skillMode === 'off' ? 'is-active' : ''}" data-cmd="${cmdSkillMode}" data-key="off">不挂载</button>
        </div>
        ${skillsBodyHtml}
      </div>`;
  }

  return `<form id="${formId}" class="wf-inspector" data-stage-id="${esc(st.id)}">
    <div class="wf-insp-top">
      <div class="wf-insp-head">
        <div>
          <span class="wf-insp-kicker">选中节点 · 第 ${idx + 1} / ${stages.length} 环</span>
          <h3>${esc(st.label)}</h3>
        </div>
        <div class="wf-insp-head-acts">
          <button type="button" class="btn-sm btn-ghost" data-cmd="${cmdMove}" data-key="${esc(st.id)}:-1" ${idx <= 0 ? 'disabled' : ''} title="前移">←</button>
          <button type="button" class="btn-sm btn-ghost" data-cmd="${cmdMove}" data-key="${esc(st.id)}:1" ${idx >= stages.length - 1 ? 'disabled' : ''} title="后移">→</button>
          ${stages.length > 1 && st.custom ? `<button type="button" class="btn-sm btn-danger-ghost" data-cmd="${cmdDel}" data-key="${esc(st.id)}">删除</button>` : ''}
          <button type="button" class="icon-btn-xs wf-drawer-close" data-cmd="${closeCmd}" title="关闭节点面板" aria-label="关闭节点面板">${ICONS.close}</button>
        </div>
      </div>
      <div class="wf-insp-tabs" role="tablist" aria-label="节点配置分页">
        <button type="button" role="tab" class="wf-insp-tab ${activeTab === 'basic' ? 'is-active' : ''}" aria-selected="${activeTab === 'basic' ? 'true' : 'false'}" data-cmd="${cmdInspTab}" data-key="basic">基础</button>
        <button type="button" role="tab" class="wf-insp-tab ${activeTab === 'routing' ? 'is-active' : ''}" aria-selected="${activeTab === 'routing' ? 'true' : 'false'}" data-cmd="${cmdInspTab}" data-key="routing">分流与阻断${routingCount ? `<span class="wf-tab-cnt">${routingCount}</span>` : ''}</button>
        <button type="button" role="tab" class="wf-insp-tab ${activeTab === 'skills' ? 'is-active' : ''}" aria-selected="${activeTab === 'skills' ? 'true' : 'false'}" data-cmd="${cmdInspTab}" data-key="skills">Skills<span class="wf-tab-cnt">${esc(skillsTabBadge)}</span></button>
      </div>
    </div>

    <div class="wf-insp-tab-panel" role="tabpanel">
      ${tabBodyHtml}
    </div>

    ${!isOb ? `<div class="wf-insp-foot">
      <div class="wf-feedback ${workflowHubState.feedback ? (workflowHubState.feedback.ok ? 'is-ok' : 'is-err') : ''}">
        ${workflowHubState.feedback ? `<span class="wf-dot ${workflowHubState.feedback.ok ? 'is-auto' : 'is-err'}" aria-hidden="true"></span><span>${esc(workflowHubState.feedback.message)}</span>` : '<span class="hint">保存后同步节点位置、连线与后台运行配置。</span>'}
      </div>
      <div class="wf-insp-save-acts">
        <button type="button" class="btn-sm subtle" data-cmd="wfresethub">恢复极简 3 环</button>
        <button type="submit" class="btn-sm primary" ${workflowHubState.busy ? 'disabled' : ''}>${workflowHubState.busy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>保存中…</span>' : '保存画布配置'}</button>
      </div>
    </div>` : ''}
  </form>`;
}

function _wfRenderBottomComposerHtml(stateSlice, opts = {}) {
  const isOb = Boolean(opts.onboarding);
  const cmdRun = isOb ? 'wfobarchrun' : 'wfarchitectrun';
  const cmdApply = isOb ? 'wfobarchapply' : 'wfarchitectapply';
  const cmdClear = isOb ? 'wfobarchclear' : 'wfarchitectclear';
  const cmdChip = isOb ? 'wfobarchchip' : 'wfarchchip';
  const inputId = isOb ? 'wfObArchInput' : 'wfArchitectInput';
  const plan = stateSlice.architectPlan;
  const busy = Boolean(stateSlice.architectBusy);
  const val = String(stateSlice.architectPrompt || '');
  const stages = (opts.stages || stateSlice.draft?.stages || []);

  const chips = stages.length <= 4
    ? [
        { label: '前端给 Claude · 后端给 Codex · 改库阻断', prompt: '任务执行按场景分流：前端页面给 Claude，后端接口给 Codex，并行拆单执行，涉及改数据库自动阻断审批' },
        { label: '验收强制独立核验', prompt: '自动验收开启独立核验并允许不达标自动打回' },
        { label: '+ 验收前加安全合规核查', prompt: '新增一个「安全合规核查」环节放在验收前' },
      ]
    : [
        { label: '前端给 Claude · 后端给 Codex · 改库阻断', prompt: '任务执行按场景分流：前端页面给 Claude，后端接口给 Codex，并行拆单执行，涉及改数据库自动阻断审批' },
        { label: '+ 验收前加安全合规核查', prompt: '新增一个「安全合规核查」环节放在验收前' },
        { label: '第 2 环过滤闲聊再提炼', prompt: '第 2 环加工处理职责设为：先过滤闲聊，再提炼交付物与验收口径' },
      ];

  const previewHtml = plan ? `<div class="wf-omni-preview">
    <div class="wf-diff-head">
      <strong>变更预览 (${(plan.changes || []).length})</strong>
      <button type="button" class="textlink" data-cmd="${cmdClear}">收起</button>
    </div>
    <p class="hint">${esc(plan.reply || '')}</p>
    ${(plan.changes || []).length ? `<ul class="wf-diff-list">${plan.changes.map(ch => `<li><strong>${esc(ch.stage_label)}</strong><span>${esc(ch.summary)}</span></li>`).join('')}</ul>
    <div class="wf-card-acts"><button type="button" class="btn-sm primary" data-cmd="${cmdApply}">✓ 确认应用到画布</button></div>` : ''}
  </div>` : '';

  return `<div class="wf-omni-dock" role="region" aria-label="对话自由编排">
    ${previewHtml}
    <div class="wf-omni-chips">
      ${chips.map(c => `<button type="button" class="wf-mini-chip" data-cmd="${cmdChip}" data-key="${esc(c.prompt)}" title="${esc(c.prompt)}">${esc(c.label)}</button>`).join('')}
    </div>
    <div class="composer-box wf-omni-card">
      <textarea id="${inputId}" class="wf-omni-input" rows="2" placeholder="用自然语言改流程、加节点、分流或换 Agent…" aria-label="对话自由编排">${esc(val)}</textarea>
      <div class="composer-bar">
        <div class="composer-meta wf-omni-meta">
          <span class="wf-omni-hint">${ICONS.spark}<span>自然语言编排 · Enter 生成变更预览</span></span>
        </div>
        <div class="composer-actions">
          <button type="button" class="composer-send-btn" data-cmd="${cmdRun}" ${busy ? 'disabled' : ''} data-tip="生成变更预览 (Enter)" data-tip-pos="top" aria-label="生成变更预览">${busy ? '…' : ICONS.send}</button>
        </div>
      </div>
    </div>
  </div>`;
}

function _wfRenderNodeDrawerHtml(draft, selectedId, catalog, baseHub, opts = {}) {
  if (!opts.open) return '';
  return `<aside class="wf-node-drawer" role="dialog" aria-label="节点参数设置">
    ${_wfRenderInspectorHtml(draft, selectedId, catalog, baseHub, opts)}
  </aside>`;
}

function _legacyWorkflowHubBodyHtml() {
  _wfEnsureFullSkillsLoaded();
  const draft = _wfEnsureDraft();
  const baseHub = _wfBaseHub();
  const catalog = _wfAgentCatalog();
  const stages = draft.stages || [];
  const health = _wfEvaluateGraphHealth(stages, draft.edges, catalog);

  const drawerHtml = _wfRenderNodeDrawerHtml(draft, workflowHubState.selectedId, catalog, baseHub, {
    onboarding: false,
    open: Boolean(workflowHubState.inspectorOpen),
  });
  const composerHtml = _wfRenderBottomComposerHtml(workflowHubState, { onboarding: false, stages });

  return `<div class="wf-page-shell ${workflowHubState.fullscreen ? 'is-fullscreen-mode' : ''}">
      <div class="wf-comfy-layout is-single-col ${workflowHubState.fullscreen ? 'is-fullscreen' : ''}">
        ${_wfRenderComfyCanvasHtml(stages, workflowHubState.selectedId, catalog, workflowHubState.vp, {
          scope: 'main',
          templateId: draft.template_id || '',
          fullscreen: workflowHubState.fullscreen,
          health,
          drawerHtml,
          composerHtml,
          telemetry: baseHub.telemetry,
        })}
      </div>
    </div>`;
}

function workflowHubView() {
  return `${topbar('我的工作流', '', '')}${_legacyWorkflowHubBodyHtml()}`;
}
if (typeof window !== 'undefined') {
  window._legacyWorkflowHubBodyHtml = _legacyWorkflowHubBodyHtml;
  window._legacyWireWorkflowHubEvents = (...args) => wireWorkflowHubEvents(...args);
}

function _wfBindInspectorEvents(scopeEl, isOb) {
  const lbl = scopeEl.querySelector(isOb ? '#wfObStageLabelInput' : '#wfStageLabelInput');
  const getDraft = () => (isOb ? workflowHubState.ob.draft : _wfEnsureDraft());
  const getSelId = () => (isOb ? workflowHubState.ob.selectedId : workflowHubState.selectedId);
  const redraw = () => (isOb ? renderWorkflowOnboardingOverlay() : render());

  if (lbl && !lbl.dataset.bound) {
    lbl.dataset.bound = '1';
    lbl.addEventListener('input', () => {
      const dr = getDraft();
      const st = (dr?.stages || []).find(s => s.id === getSelId());
      if (st) {
        st.label = lbl.value;
        if (dr) dr.template_id = '';
        if (!isOb) workflowHubState.dirty = true;
        const cardTitle = scopeEl.querySelector(`.wf-cnode[data-wf-node-id="${CSS.escape(st.id)}"] .wf-cnode-title`);
        if (cardTitle) cardTitle.textContent = lbl.value || st.id;
      }
    });
  }
  const pr = scopeEl.querySelector(isOb ? '#wfObStagePrompt' : '#wfStagePromptInput');
  if (pr && !pr.dataset.bound) {
    pr.dataset.bound = '1';
    pr.addEventListener('input', () => {
      const dr = getDraft();
      const st = (dr?.stages || []).find(s => s.id === getSelId());
      if (st) {
        st.prompt = pr.value;
        if (dr) dr.template_id = '';
        if (!isOb) workflowHubState.dirty = true;
      }
    });
  }
  const skSearch = scopeEl.querySelector(isOb ? '#wfObStageSkillSearch' : '#wfStageSkillSearch');
  if (skSearch && !skSearch.dataset.bound) {
    skSearch.dataset.bound = '1';
    skSearch.addEventListener('input', () => {
      const qRaw = String(skSearch.value || '');
      if (isOb) workflowHubState.ob.inspSkillQuery = qRaw;
      else workflowHubState.inspSkillQuery = qRaw;
      const q = qRaw.trim().toLowerCase();
      const box = skSearch.closest('.wf-skills-box');
      if (!box) return;
      const rows = Array.from(box.querySelectorAll('.wf-insp-skill-row'));
      let vis = 0;
      rows.forEach(row => {
        const hay = row.getAttribute('data-skill-hay') || '';
        const hide = Boolean(q) && !hay.includes(q);
        row.classList.toggle('is-filtered-out', hide);
        if (!hide) vis += 1;
      });
      const countEl = box.querySelector(isOb ? '#wfObStageSkillCount' : '#wfStageSkillCount');
      if (countEl) {
        countEl.textContent = q ? `匹配 ${vis} / ${rows.length}` : `共 ${rows.length} 个`;
      }
      const emptyEl = box.querySelector('.wf-insp-skill-empty');
      if (emptyEl) emptyEl.hidden = vis > 0;
    });
  }
  const form = scopeEl.querySelector(isOb ? '#wfObInspectorForm' : '#wfInspectorForm');
  if (form && !form.dataset.bound) {
    form.dataset.bound = '1';
    form.addEventListener('change', ev => {
      const name = ev.target?.name;
      if (!name) return;
      const dr = getDraft();
      const st = (dr?.stages || []).find(s => s.id === getSelId());
      if (!st) return;
      if (name.startsWith('rule_agent_')) {
        const rid = name.slice('rule_agent_'.length);
        const rule = (st.dispatch_rules || []).find(r => r.id === rid);
        if (!rule) return;
        rule.agent = String(ev.target.value || 'auto').trim().toLowerCase() || 'auto';
        rule.model_params = {};
        if (dr) dr.template_id = '';
        if (!isOb) workflowHubState.dirty = true;
        redraw();
        return;
      }
      if (!['phase_group', 'gate'].includes(name)) return;
      st[name] = ev.target.value;
      if (name === 'phase_group' && ev.target.value === 'review' && st.guardrails && st.guardrails.independent_reviewer === undefined) {
        st.guardrails.independent_reviewer = true;
      }
      if (dr) dr.template_id = '';
      if (!isOb) workflowHubState.dirty = true;
      redraw();
    });
    form.querySelectorAll('.wf-rule-when-in').forEach(inp => {
      if (inp.dataset.bound) return;
      inp.dataset.bound = '1';
      inp.addEventListener('input', () => {
        const rid = inp.dataset.wfRuleId || '';
        const dr = getDraft();
        const st = (dr?.stages || []).find(s => s.id === getSelId());
        const rule = (st?.dispatch_rules || []).find(r => r.id === rid);
        if (!rule) return;
        rule.when = inp.value;
        if (dr) dr.template_id = '';
        if (!isOb) workflowHubState.dirty = true;
        const previewCond = scopeEl.querySelector(`.wf-cnode[data-wf-node-id="${CSS.escape(st.id)}"] .wf-node-route-row[data-wf-route-row="${CSS.escape(rid)}"] .wf-route-cond`);
        if (previewCond) previewCond.textContent = inp.value || '未填场景';
      });
    });
    const guardIn = form.querySelector(isOb ? '#wfObGuardCustomInput' : '#wfGuardCustomInput');
    if (guardIn && !guardIn.dataset.bound) {
      guardIn.dataset.bound = '1';
      guardIn.addEventListener('keydown', ev => {
        if (ev.key === 'Enter' && !ev.isComposing) {
          ev.preventDefault();
          command(isOb ? 'wfobaddpreblock' : 'wfaddpreblock', guardIn.value.trim());
        }
      });
    }
    if (!isOb) {
      form.addEventListener('submit', async ev => {
        ev.preventDefault();
        await saveWorkflowHubDraft();
      });
    }
  }
  const archIn = scopeEl.querySelector(isOb ? '#wfObArchInput' : '#wfArchitectInput');
  const syncArchHeight = el => {
    if (!el) return;
    if (typeof syncComposerTextareaHeight === 'function') {
      syncComposerTextareaHeight(el, { keepScrollPinned: false });
      return;
    }
    el.style.height = 'auto';
    el.style.height = `${Math.min(170, Math.max(51, el.scrollHeight))}px`;
  };
  if (archIn) {
    syncArchHeight(archIn);
    if (!archIn.dataset.bound) {
      archIn.dataset.bound = '1';
      archIn.addEventListener('input', () => {
        if (isOb) workflowHubState.ob.architectPrompt = archIn.value;
        else workflowHubState.architectPrompt = archIn.value;
        syncArchHeight(archIn);
      });
      archIn.addEventListener('keydown', ev => {
        if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
          ev.preventDefault();
          command(isOb ? 'wfobarchrun' : 'wfarchitectrun', '');
        }
      });
    }
  }
  scopeEl.querySelectorAll('[data-wf-drag-agent]').forEach(pillEl => {
    if (pillEl.dataset.dragBound) return;
    pillEl.dataset.dragBound = '1';
    pillEl.addEventListener('dragstart', ev => {
      const aid = pillEl.dataset.wfDragAgent || '';
      if (ev.dataTransfer) {
        ev.dataTransfer.setData('text/plain', aid);
        ev.dataTransfer.effectAllowed = 'copy';
      }
    });
  });
}

function applyWorkflowStageEngineSelection({ isOb = false, stageId = '', agent = 'auto', modelParams = {}, keepOpen = false, triggerEl = null } = {}) {
  const draft = isOb ? workflowHubState.ob.draft : _wfEnsureDraft();
  const st = (draft?.stages || []).find(s => s.id === stageId);
  if (!st) return false;
  const nextAgent = String(agent || 'auto').trim().toLowerCase() || 'auto';
  const nextParams = (nextAgent === 'auto' || nextAgent.startsWith('cli:'))
    ? {}
    : (typeof compactClientModelParams === 'function' ? compactClientModelParams(modelParams) : {});
  st.agent = nextAgent;
  st.model_params = nextParams;
  st.enabled = true;
  if (draft) draft.template_id = '';
  if (isOb) workflowHubState.ob.selectedId = stageId;
  else {
    workflowHubState.selectedId = stageId;
    workflowHubState.dirty = true;
  }
  if (keepOpen && triggerEl && typeof syncExecCascadeTrigger === 'function') {
    syncExecCascadeTrigger(triggerEl, st.agent, st.model_params);
    const scope = isOb ? 'ob' : 'main';
    const nodeBtn = document.querySelector(`[data-picker-trigger="wfNodeAgent_${scope}_${CSS.escape(stageId)}"]`);
    if (nodeBtn && nodeBtn !== triggerEl) syncExecCascadeTrigger(nodeBtn, st.agent, st.model_params);
    const inspBtn = document.querySelector(`[data-picker-trigger="${isOb ? 'wfObStageAgentPicker' : 'wfStageAgentPicker'}"]`);
    if (inspBtn && inspBtn !== triggerEl) syncExecCascadeTrigger(inspBtn, st.agent, st.model_params);
    return true;
  }
  if (isOb) renderWorkflowOnboardingOverlay();
  else render();
  const lbl = typeof formatExecCascadeTrigger === 'function'
    ? formatExecCascadeTrigger(st.agent, st.model_params).label
    : _wfAgentLabel(st.agent, isOb ? _wfAgentCatalog(workflowHubState.ob) : null);
  toast(`✓ 已将「${st.label}」设为 ${lbl}`);
  return true;
}

function wireWorkflowHubEvents(scopeEl) {
  if (!scopeEl) return;
  _wfBindInspectorEvents(scopeEl, false);
  const d = _wfEnsureDraft();
  _wfMountComfyCanvas(scopeEl, {
    scope: 'main',
    getStages: () => d.stages || [],
    getEdges: () => d.edges || [],
    getVp: () => workflowHubState.vp,
    isVpInited: () => workflowHubState.vpInited,
    setVpInited: v => { workflowHubState.vpInited = Boolean(v); },
    onSelectNode: nid => { workflowHubState.selectedId = nid; workflowHubState.inspectorOpen = true; workflowHubState.inspSkillQuery = ''; _wfEnsureFullSkillsLoaded(); render(); },
    onBlankClick: () => { if (workflowHubState.inspectorOpen) { workflowHubState.inspectorOpen = false; render(); } },
    onNodeMoved: () => { workflowHubState.dirty = true; },
    onAddEdge: (from, to) => {
      d.edges = Array.isArray(d.edges) ? d.edges : [];
      if (!d.edges.some(e => e.from === from && e.to === to)) {
        d.edges.push({ id: `e_${from}_${to}`, from, to });
        d.template_id = '';
        workflowHubState.dirty = true;
        render();
        toast('✓ 已连接节点');
      }
    },
    onDeleteEdge: eid => {
      d.edges = (d.edges || []).filter(e => e.id !== eid);
      d.template_id = '';
      workflowHubState.dirty = true;
      render();
      toast('已断开连线');
    },
    onDropAgent: (nid, aid) => {
      const st = (d.stages || []).find(s => s.id === nid);
      if (st) {
        if (st.agent !== aid) st.model_params = {};
        st.agent = aid;
        st.enabled = true;
        d.template_id = '';
        workflowHubState.selectedId = nid;
        workflowHubState.dirty = true;
        render();
        toast(`✓ 已将 ${_wfAgentLabel(aid)} 插拔到「${st.label}」`);
      }
    },
    onPickNodeAgent: (nid, aid) => {
      const st = (d.stages || []).find(s => s.id === nid);
      if (st) {
        if (st.agent !== (aid || 'auto')) st.model_params = {};
        st.agent = aid || 'auto';
        st.enabled = true;
        d.template_id = '';
        workflowHubState.selectedId = nid;
        workflowHubState.dirty = true;
        render();
        toast(`✓ 已将「${st.label}」指派给 ${_wfAgentLabel(st.agent)}`);
      }
    },
  });
}

async function saveWorkflowHubDraft(customDraft = null) {
  const payload = customDraft || _wfEnsureDraft();
  workflowHubState.busy = true;
  render();
  try {
    const res = await api('/api/workflow/hub', payload);
    if (res?.workflow_hub) {
      data.workflow_hub = res.workflow_hub;
      workflowHubState.draft = _wfClone(res.workflow_hub);
      workflowHubState.draftSyncedAt = Number(res.workflow_hub.updated_at || 0);
      workflowHubState.dirty = false;
    }
    if (res?.providers) data.providers = res.providers;
    if (res?.onboarding) data.onboarding = res.onboarding;
    workflowHubState.feedback = { ok: true, message: '流程画布配置已保存并同步到调度、分拣与沉淀闭环', at: Date.now() };
    toast('✓ 流程画布配置已生效');
    return true;
  } catch (err) {
    const msg = err?.message || '保存 Workflow 失败';
    workflowHubState.feedback = { ok: false, message: msg, at: Date.now() };
    toast(msg);
    return false;
  } finally {
    workflowHubState.busy = false;
    render();
  }
}

/* ============================================================================
 * Blank-Slate Scan-First 2-Step Onboarding & Zero-Destruction Sandbox
 * ============================================================================ */
function _wfStopObDemoTimer() {
  if (workflowHubState.ob.demoTimer) {
    clearInterval(workflowHubState.ob.demoTimer);
    workflowHubState.ob.demoTimer = null;
  }
}

function openWorkflowOnboarding(opts = {}) {
  const ob = workflowHubState.ob;
  ob.open = true;
  ob.mode = opts.mode === 'live' ? 'live' : 'sandbox';
  ob.step = Math.max(1, Math.min(2, Number(opts.step || 1)));
  ob.scanned = false;
  ob.scanning = false;
  ob.scanError = '';
  ob.discovery = null;
  ob.selectedBuiltins = [];
  ob.selectedEcoSlugs = [];
  ob.selectedModelIds = [];
  ob.selectedLocalModels = [];
  ob.cfgOpenKey = '';
  ob.builtinConfigs = {};
  ob.ecoConfigs = {};
  ob.localModelConfigs = {};
  ob.modelConfigs = {};
  ob.selectedSkills = [];
  ob.skillQuery = '';
  ob.skillSource = 'all';
  ob.inspectorOpen = false;
  ob.architectPrompt = '';
  ob.architectPlan = null;
  ob.architectBusy = false;
  ob.vp = { x: 24, y: 20, zoom: 0.85 };
  ob.vpInited = false;

  const blankDraft = _wfBuildTemplateDraft('quick_3');
  ob.draft = blankDraft;
  ob.selectedId = blankDraft.stages[0]?.id || 'decompose';

  if (typeof render === 'function') render();
  else renderWorkflowOnboardingOverlay();
}

let _wfRadarTickerTimer = null;

function _wfStopRadarTicker() {
  if (_wfRadarTickerTimer) {
    clearInterval(_wfRadarTickerTimer);
    _wfRadarTickerTimer = null;
  }
}

function closeWorkflowOnboarding() {
  _wfStopObDemoTimer();
  _wfStopRadarTicker();
  workflowHubState.ob.open = false;
  if (typeof render === 'function') render();
  else renderWorkflowOnboardingOverlay();
}

const _WF_RADAR_PHASES = [
  '正在探测 Codex / Claude Code / Antigravity…',
  '正在识别扩展终端 Agent（Cursor / Hermes / OpenCode）…',
  '正在检查本地推理服务与端口…',
  '正在索引本地 Skills 资产…',
];

function _wfSyncRadarPhaseDom(phaseIdx) {
  const root = document.getElementById('workflowOnboardRoot');
  if (!root) return;
  const liveTxt = root.querySelector('.wf-radar-live-msg');
  if (liveTxt) {
    liveTxt.textContent = _WF_RADAR_PHASES[Math.min(phaseIdx, _WF_RADAR_PHASES.length - 1)] || _WF_RADAR_PHASES[0];
  }
}

function _wfSetSonarSpeed(rootEl, fast) {
  const field = rootEl?.querySelector?.('.wf-sonar-field');
  const beam = field?.querySelector?.('.wf-sonar-beam');
  if (!field || !beam || typeof beam.getAnimations !== 'function') return;
  const PERIOD_MS = 10000;
  const rate = fast ? 4 : 1;
  // Flush style/layout so newly added .is-active node animations exist synchronously
  const fr = field.getBoundingClientRect();
  let beamTime = 0;
  beam.getAnimations().forEach(anim => {
    try {
      anim.playbackRate = rate;
      if (typeof anim.currentTime === 'number' && Number.isFinite(anim.currentTime)) {
        beamTime = ((anim.currentTime % PERIOD_MS) + PERIOD_MS) % PERIOD_MS;
      }
    } catch (_) {}
  });
  if (!fast || fr.width <= 0 || fr.height <= 0) return;
  const cx = fr.left + fr.width / 2;
  const cy = fr.top + fr.height / 2;
  field.querySelectorAll('.wf-sonar-node').forEach(node => {
    const nr = node.getBoundingClientRect();
    const dx = (nr.left + nr.width / 2) - cx;
    const dy = (nr.top + nr.height / 2) - cy;
    const angleDeg = ((Math.atan2(dx, -dy) * 180) / Math.PI + 360) % 360;
    const targetTime = (((beamTime - (angleDeg / 360) * PERIOD_MS) % PERIOD_MS) + PERIOD_MS) % PERIOD_MS;
    node.getAnimations().forEach(anim => {
      try {
        anim.playbackRate = rate;
        anim.currentTime = targetTime;
      } catch (_) {}
    });
  });
}

function _wfTransitionRadarToScanning(ob) {
  const root = document.getElementById('workflowOnboardRoot');
  const stage = root?.querySelector?.('.wf-ob-radar-stage');
  const field = stage?.querySelector?.('.wf-sonar-field');
  const copy = stage?.querySelector?.('.wf-ob-radar-copy');
  if (!stage || !field || !copy) {
    renderWorkflowOnboardingOverlay();
    _wfSetSonarSpeed(document.getElementById('workflowOnboardRoot'), true);
    return;
  }
  stage.classList.add('is-scanning');
  field.classList.remove('is-idle');
  field.classList.add('is-active');
  _wfSetSonarSpeed(root, true);
  copy.innerHTML = `<h2>正在扫描本机环境</h2>
    <p class="wf-radar-live-msg" role="status" aria-live="polite">${esc(_WF_RADAR_PHASES[0])}</p>`;
}

async function _wfObRunScan() {
  const ob = workflowHubState.ob;
  if (ob.scanning) return;
  ob.scanning = true;
  ob.scanPhase = 0;
  ob.scanError = '';
  _wfTransitionRadarToScanning(ob);
  _wfStopRadarTicker();
  _wfRadarTickerTimer = setInterval(() => {
    if (!ob.scanning) {
      _wfStopRadarTicker();
      return;
    }
    ob.scanPhase = Math.min(_WF_RADAR_PHASES.length - 1, Number(ob.scanPhase || 0) + 1);
    _wfSyncRadarPhaseDom(ob.scanPhase);
  }, 420);
  const startedAt = Date.now();
  const isRescan = Boolean(ob.scanned);
  try {
    const res = await api('/api/workflow/hub/discover', {});
    const elapsed = Date.now() - startedAt;
    const minWait = isRescan ? 0 : 280;
    if (elapsed < minWait) {
      await new Promise(resolve => setTimeout(resolve, minWait - elapsed));
    }
    ob.scanPhase = _WF_RADAR_PHASES.length;
    _wfSyncRadarPhaseDom(ob.scanPhase);
    ob.discovery = res || {};
    ob.scanned = true;
    ob.selectedBuiltins = (res.builtin_agents || []).filter(a => a.installed).map(a => a.id);
    ob.selectedEcoSlugs = (res.ecosystem_agents || []).filter(a => a.installed).map(a => a.slug);
    ob.selectedModelIds = (res.models || []).filter(m => m.ready).map(m => m.id);
    const hasCloudOrAgent = ob.selectedBuiltins.length > 0 || ob.selectedEcoSlugs.length > 0 || ob.selectedModelIds.length > 0;
    ob.selectedLocalModels = hasCloudOrAgent
      ? []
      : (res.local_models || []).filter(lm => lm.running && !lm.auth_required).map(lm => lm.preset);
    ob.selectedDefaultEngine = _wfObResolveDefaultEngine(ob);
    ob.cfgOpenKey = '';
    ob.builtinConfigs = {};
    ob.ecoConfigs = {};
    ob.localModelConfigs = {};
    ob.modelConfigs = {};
    ob.selectedSkills = (res.skills?.items || []).map(s => s.id);
    ob.skillQuery = '';
    ob.skillSource = 'all';
    toast(`✓ 扫描完成：发现 ${ob.selectedBuiltins.length + ob.selectedEcoSlugs.length} 个已装 Agent、${(res.skills?.items || []).length} 个 Skills`);
  } catch (err) {
    ob.scanError = err?.message || '扫描本机能力失败';
    toast(ob.scanError);
  } finally {
    _wfStopRadarTicker();
    ob.scanning = false;
    renderWorkflowOnboardingOverlay();
  }
}

function _wfObPickedEngineOptions(ob) {
  const disc = ob?.discovery || {};
  const opts = [];
  const builtinsById = Object.fromEntries((disc.builtin_agents || []).map(b => [b.id, b]));
  for (const id of (ob.selectedBuiltins || [])) {
    const b = builtinsById[id];
    opts.push({ value: id, label: b?.label || id, shortLabel: (b?.label || id).replace(/\s*CLI.*$/i, ''), badge: 'Agent', logo: id });
  }
  const ecoBySlug = Object.fromEntries((disc.ecosystem_agents || []).map(e => [e.slug, e]));
  for (const slug of (ob.selectedEcoSlugs || [])) {
    const e = ecoBySlug[slug];
    const aid = e?.id || `cli:${slug}`;
    opts.push({ value: aid, label: e?.name || slug, shortLabel: e?.name || slug, badge: 'Agent', logo: slug });
  }
  const modelsById = Object.fromEntries((disc.models || []).map(m => [m.id, m]));
  for (const mid of (ob.selectedModelIds || [])) {
    const m = modelsById[mid];
    opts.push({ value: `model:${mid}`, label: m ? `${m.label} (${m.model || ''})` : mid, shortLabel: m?.label || mid, badge: '云端模型', logo: mid });
  }
  const localsByPreset = Object.fromEntries((disc.local_models || []).map(l => [l.preset, l]));
  for (const preset of (ob.selectedLocalModels || [])) {
    const lm = localsByPreset[preset];
    opts.push({ value: `model:conn_${preset}`, label: lm?.label || preset, shortLabel: lm?.label || preset, badge: '本机', logo: preset });
  }
  return opts;
}

function _wfObResolveDefaultEngine(ob) {
  const opts = _wfObPickedEngineOptions(ob);
  if (!opts.length) return '';
  if (ob.selectedDefaultEngine && opts.some(o => o.value === ob.selectedDefaultEngine)) {
    return ob.selectedDefaultEngine;
  }
  return opts[0].value;
}

function _wfObApplyPayloadFromState() {
  const ob = workflowHubState.ob;
  const disc = ob.discovery || {};
  const ecoCfgs = ob.ecoConfigs || {};
  const chosenEco = (disc.ecosystem_agents || [])
    .filter(a => (ob.selectedEcoSlugs || []).includes(a.slug))
    .map(a => {
      const c = ecoCfgs[a.slug];
      if (!c) return a;
      const argsList = typeof c.argsText === 'string'
        ? c.argsText.trim().split(/\s+/).filter(Boolean)
        : (a.args || []);
      return {
        ...a,
        command: String(c.command ?? a.command ?? '').trim() || a.command,
        args: argsList,
        prompt_mode: String(c.prompt_mode || a.prompt_mode || 'arg'),
      };
    });
  const localCfgs = ob.localModelConfigs || {};
  const chosenLocal = (disc.local_models || [])
    .filter(lm => (ob.selectedLocalModels || []).includes(lm.preset))
    .map(lm => {
      const c = localCfgs[lm.preset];
      const next = { ...lm, worker_enabled: true };
      if (c && c.model) next.model = String(c.model).trim();
      return next;
    });
  const defaultAgent = _wfObResolveDefaultEngine(ob);
  return {
    builtin_ids: ob.selectedBuiltins || [],
    builtin_configs: ob.builtinConfigs || {},
    ecosystem_agents: chosenEco,
    model_ids: ob.selectedModelIds || [],
    model_configs: ob.modelConfigs || {},
    local_models: chosenLocal,
    default_agent: defaultAgent,
  };
}

const _WF_CHECK_SVG = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.3L6.6 11.4L12.8 4.8"/></svg>';
const _WF_SEARCH_SVG = '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="M10.4 10.4L13.5 13.5"/></svg>';
const _WF_MODEL_SVG = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="4"/><path d="M9 9h6v6H9z"/><path d="M9 2v2M15 2v2M9 20v2M15 20v2M2 9h2M2 15h2M20 9h2M20 15h2"/></svg>';
const _WF_SLIDERS_SVG = '<svg class="icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M2.5 4.5h11M2.5 11.5h11"/><circle cx="6" cy="4.5" r="1.6" fill="var(--bg-card)"/><circle cx="10.5" cy="11.5" r="1.6" fill="var(--bg-card)"/></svg>';
const _WF_EFFORT_LABELS = { low: '低', medium: '中', high: '高', xhigh: '超高', max: '最高' };
const _WF_SPEED_LABELS = { standard: '标准', fast: '极速' };

const _WF_SKILL_SRC_ORDER = ['codex', 'claude', 'antigravity', 'cursor', 'hermes', 'openclaw', 'opencode', 'pi', 'goose', 'agents'];
const _WF_SKILL_SRC_LABELS = {
  codex: 'Codex',
  claude: 'Claude',
  antigravity: 'Antigravity',
  cursor: 'Cursor',
  hermes: 'Hermes',
  openclaw: 'OpenClaw',
  opencode: 'OpenCode',
  pi: 'Pi',
  goose: 'Goose',
  agents: 'Agents',
};

function _wfSkillSourceLabel(src) {
  const key = String(src || '').trim().toLowerCase();
  return _WF_SKILL_SRC_LABELS[key] || (key ? key.charAt(0).toUpperCase() + key.slice(1) : '');
}

function _wfSkillMatchesFilter(sk, src, q) {
  const srcs = Array.isArray(sk?.sources) ? sk.sources : [];
  if (src && src !== 'all' && !srcs.includes(src)) return false;
  if (!q) return true;
  const hay = `${sk?.name || ''} ${sk?.description || ''} ${srcs.join(' ')}`.toLowerCase();
  return hay.includes(q);
}

function _wfObFilteredSkillIds(ob) {
  const items = ob?.discovery?.skills?.items || [];
  const src = String(ob?.skillSource || 'all');
  const q = String(ob?.skillQuery || '').trim().toLowerCase();
  return items.filter(sk => _wfSkillMatchesFilter(sk, src, q)).map(sk => sk.id);
}

function _wfObUpdateSkillCounters(rootEl, ob) {
  if (!rootEl || !ob) return;
  const rows = Array.from(rootEl.querySelectorAll('.wf-skill-row'));
  let vis = 0;
  let visPicked = 0;
  rows.forEach(r => {
    if (r.classList.contains('is-filtered-out')) return;
    vis += 1;
    if (r.classList.contains('is-on')) visPicked += 1;
  });
  const badge = rootEl.querySelector('#wfObSkillsBadge');
  if (badge) badge.textContent = `${visPicked} / ${vis}`;
  const bulkBtn = rootEl.querySelector('#wfObSkillBulkBtn');
  if (bulkBtn) {
    const allVisPicked = vis > 0 && visPicked >= vis;
    bulkBtn.setAttribute('data-cmd', allVisPicked ? 'wfobclearallskills' : 'wfobpickallskills');
    bulkBtn.textContent = allVisPicked ? '清空当前' : '全选当前';
    bulkBtn.disabled = vis === 0;
  }
  const foot = rootEl.querySelector('#wfObFootSummary');
  if (foot) {
    foot.textContent = `已选 ${_wfObPickedCount(ob)} 个执行引擎 · ${(ob.selectedSkills || []).length} 个 Skills`;
  }
}

function _wfScanEngineRowHtml({ cmd, key, label, sub, title, icoHtml, picked, ok = true, disabled = false, actionLabel = '', actionTone = '', cfgKey = '', cfgOpen = false, hasCfg = false }) {
  const cfgBtn = cfgKey
    ? `<button type="button" class="wf-eng-cfg-btn ${cfgOpen ? 'is-open' : ''} ${hasCfg ? 'has-cfg' : ''}" data-cmd="wfobtogglecfg" data-key="${esc(cfgKey)}" title="配置明细" aria-label="配置 ${esc(label)} 明细" aria-expanded="${cfgOpen ? 'true' : 'false'}">${_WF_SLIDERS_SVG}</button>`
    : '';
  const rightCtrl = actionLabel
    ? `<button type="button" class="wf-eng-action-pill ${actionTone ? 'is-' + esc(actionTone) : ''}" data-cmd="${esc(cmd)}" data-key="${esc(key)}">${esc(actionLabel)}</button>`
    : `<button type="button" class="wf-eng-switch-btn" data-cmd="${esc(cmd)}" data-key="${esc(key)}" role="switch" aria-checked="${picked ? 'true' : 'false'}" aria-label="切换 ${esc(label)}"><span class="wf-row-switch ${picked ? 'is-on' : ''}" aria-hidden="true"><span class="wf-row-switch-thumb"></span></span></button>`;
  return `<div class="wf-eng-row ${picked ? 'is-picked' : ''} ${disabled ? 'is-disabled' : ''} ${actionLabel ? 'has-action' : ''} ${cfgOpen ? 'is-cfg-open' : ''}">
    <button type="button" class="wf-eng-main" data-cmd="${esc(cmd)}" data-key="${esc(key)}" aria-pressed="${picked ? 'true' : 'false'}" title="${esc(title || sub || label)}">
      <span class="wf-scan-ico" aria-hidden="true">${icoHtml || _WF_MODEL_SVG}</span>
      <span class="wf-eng-meta">
        <span class="wf-eng-name"><span class="wf-eng-dot ${ok ? 'is-ok' : ''}" aria-hidden="true"></span><span class="truncate">${esc(label)}</span></span>
        ${sub ? `<span class="wf-eng-sub truncate">${esc(sub)}</span>` : ''}
      </span>
    </button>
    <div class="wf-eng-ctrls">${cfgBtn}${rightCtrl}</div>
  </div>`;
}

function _wfNormalizeModelOpt(m) {
  if (m && typeof m === 'object') {
    const val = String(m.id || m.value || m.model || m.name || '').trim();
    const lbl = String(m.label || m.name || val).trim();
    return val ? { value: val, label: lbl || val } : null;
  }
  const val = String(m || '').trim();
  return val ? { value: val, label: val } : null;
}

function _wfObInlineDetailHtml(ob, kind, item) {
  const pickerOk = typeof richPicker === 'function';
  const pickerField = (id, label, field, curVal, options, cfgId) => {
    if (!pickerOk) return '';
    return `<div class="sf-field wf-cfg-field" data-ob-cfg-kind="${esc(kind)}" data-ob-cfg-id="${esc(cfgId)}" data-ob-cfg-field="${esc(field)}">
      <span class="sf-label">${esc(label)}</span>
      ${richPicker({
        id,
        name: field,
        title: label,
        ariaLabel: label,
        layout: 'compact',
        align: 'right',
        extraClass: 'select-pill-form wf-cfg-picker',
        btnClass: 'ap-form-picker-btn',
        options: options.map(o => ({ ...o, selected: String(o.value) === String(curVal || '') })),
      })}
    </div>`;
  };

  if (kind === 'builtin') {
    const cfg = (ob.builtinConfigs && ob.builtinConfigs[item.id]) || {};
    const curModel = cfg.model !== undefined ? cfg.model : (item.model || '');
    const curEffort = cfg.effort !== undefined ? cfg.effort : (item.effort || '');
    const curSpeed = cfg.speed !== undefined ? cfg.speed : (item.speed || '');
    const curCtx = cfg.context_window !== undefined ? cfg.context_window : (item.context_window || '');
    const caps = item.capabilities || {};
    const seenVals = new Set();
    const normModels = (Array.isArray(item.models) ? item.models : [])
      .map(_wfNormalizeModelOpt)
      .filter(o => o && !seenVals.has(o.value) && seenVals.add(o.value));
    const modelOpts = [
      { value: '', label: item.local_default_model ? `默认 (${item.local_default_model})` : '跟随 CLI 默认' },
      ...normModels,
    ];
    if (curModel && !modelOpts.some(o => o.value === curModel)) {
      modelOpts.push({ value: curModel, label: curModel });
    }
    const modelHtml = normModels.length
      ? pickerField(`wfObCfgModel_${item.id}`, '模型', 'model', curModel, modelOpts, item.id)
      : `<label class="sf-field">
          <span class="sf-label">模型</span>
          <input type="text" class="sf-input" data-ob-cfg-kind="builtin" data-ob-cfg-id="${esc(item.id)}" data-ob-cfg-field="model" value="${esc(curModel)}" placeholder="${esc(item.local_default_model || '跟随 CLI 默认')}" autocomplete="off">
        </label>`;
    const subFields = [];
    if (Array.isArray(caps.efforts) && caps.efforts.length) {
      subFields.push(pickerField(
        `wfObCfgEffort_${item.id}`,
        '思考深度',
        'effort',
        curEffort,
        [{ value: '', label: '默认' }, ...caps.efforts.map(v => ({ value: v, label: _WF_EFFORT_LABELS[v] || v }))],
        item.id
      ));
    }
    if (Array.isArray(caps.speeds) && caps.speeds.length) {
      subFields.push(pickerField(
        `wfObCfgSpeed_${item.id}`,
        '速度',
        'speed',
        curSpeed,
        [{ value: '', label: '默认' }, ...caps.speeds.map(v => ({ value: v, label: _WF_SPEED_LABELS[v] || v }))],
        item.id
      ));
    }
    if (Array.isArray(caps.context_windows) && caps.context_windows.length) {
      subFields.push(pickerField(
        `wfObCfgCtx_${item.id}`,
        '上下文窗口',
        'context_window',
        curCtx,
        [{ value: '', label: '默认' }, ...caps.context_windows.map(v => ({ value: v, label: String(v).toUpperCase() }))],
        item.id
      ));
    }
    const hasCustom = Boolean(ob.builtinConfigs && ob.builtinConfigs[item.id] && Object.keys(ob.builtinConfigs[item.id]).length);
    return `<div class="wf-local-inline-cfg wf-detail-cfg">
      ${modelHtml}
      ${subFields.length ? `<div class="wf-cfg-grid${subFields.length === 1 ? ' is-single' : ''}">${subFields.join('')}</div>` : ''}
      <div class="wf-cfg-foot">
        <div class="wf-cfg-foot-acts">
          ${hasCustom ? `<button type="button" class="btn-sm subtle" data-cmd="wfobresetcfg" data-key="builtin:${esc(item.id)}">恢复默认</button>` : ''}
          <button type="button" class="btn-sm subtle" data-cmd="wfobtogglecfg" data-key="builtin:${esc(item.id)}">收起</button>
        </div>
      </div>
    </div>`;
  }

  if (kind === 'eco') {
    const cfg = (ob.ecoConfigs && ob.ecoConfigs[item.slug]) || {};
    const curCmd = cfg.command !== undefined ? cfg.command : (item.command || '');
    const curArgs = cfg.argsText !== undefined ? cfg.argsText : (Array.isArray(item.args) ? item.args.join(' ') : '');
    const curMode = cfg.prompt_mode || item.prompt_mode || 'arg';
    const hasCustom = Boolean(ob.ecoConfigs && ob.ecoConfigs[item.slug] && Object.keys(ob.ecoConfigs[item.slug]).length);
    return `<div class="wf-local-inline-cfg wf-detail-cfg">
      <label class="sf-field">
        <span class="sf-label">启动命令</span>
        <input type="text" class="sf-input" data-ob-cfg-kind="eco" data-ob-cfg-id="${esc(item.slug)}" data-ob-cfg-field="command" value="${esc(curCmd)}" placeholder="${esc(item.command || item.slug)}" autocomplete="off">
      </label>
      <label class="sf-field">
        <span class="sf-label">附加参数（空格分隔）</span>
        <input type="text" class="sf-input" data-ob-cfg-kind="eco" data-ob-cfg-id="${esc(item.slug)}" data-ob-cfg-field="argsText" value="${esc(curArgs)}" placeholder="例如：--model auto" autocomplete="off">
      </label>
      ${pickerField(
        `wfObCfgMode_${item.slug}`,
        '传参方式',
        'prompt_mode',
        curMode,
        [{ value: 'arg', label: '命令行参数 (arg)' }, { value: 'stdin', label: '标准输入 (stdin)' }],
        item.slug
      )}
      <div class="wf-cfg-foot">
        <div class="wf-cfg-foot-acts">
          ${hasCustom ? `<button type="button" class="btn-sm subtle" data-cmd="wfobresetcfg" data-key="eco:${esc(item.slug)}">恢复默认</button>` : ''}
          <button type="button" class="btn-sm subtle" data-cmd="wfobtogglecfg" data-key="eco:${esc(item.slug)}">收起</button>
        </div>
      </div>
    </div>`;
  }

  if (kind === 'local') {
    const cfg = (ob.localModelConfigs && ob.localModelConfigs[item.preset]) || {};
    const seenL = new Set();
    const mOpts = (Array.isArray(item.models) ? item.models : [])
      .map(_wfNormalizeModelOpt)
      .filter(o => o && !seenL.has(o.value) && seenL.add(o.value));
    const curModel = cfg.model || (mOpts[0]?.value) || '';
    const modelHtml = mOpts.length
      ? pickerField(`wfObCfgLocalModel_${item.preset}`, '默认模型', 'model', curModel, mOpts, item.preset)
      : `<label class="sf-field">
          <span class="sf-label">默认模型</span>
          <input type="text" class="sf-input" data-ob-cfg-kind="local" data-ob-cfg-id="${esc(item.preset)}" data-ob-cfg-field="model" value="${esc(curModel)}" placeholder="输入本机模型名" autocomplete="off">
        </label>`;
    return `<div class="wf-local-inline-cfg wf-detail-cfg">
      ${modelHtml}
      <div class="wf-cfg-foot">
        <div class="wf-cfg-foot-acts">
          <button type="button" class="btn-sm subtle" data-cmd="wfobtogglecfg" data-key="local:${esc(item.preset)}">收起</button>
        </div>
      </div>
    </div>`;
  }

  if (kind === 'model') {
    const cfg = (ob.modelConfigs && ob.modelConfigs[item.id]) || {};
    const curModel = cfg.model !== undefined ? cfg.model : (item.model || '');
    const curEffort = cfg.effort !== undefined ? cfg.effort : (item.effort || '');
    const curSpeed = cfg.speed !== undefined ? cfg.speed : (item.speed || '');
    const caps = item.capabilities || {};
    const seenM = new Set();
    const mOpts = (Array.isArray(item.models) ? item.models : [])
      .map(_wfNormalizeModelOpt)
      .filter(o => o && !seenM.has(o.value) && seenM.add(o.value));
    if (curModel && !mOpts.some(o => o.value === curModel)) mOpts.unshift({ value: curModel, label: curModel });
    const modelHtml = mOpts.length
      ? pickerField(`wfObCfgProvModel_${item.id}`, '默认模型', 'model', curModel, mOpts, item.id)
      : `<label class="sf-field">
          <span class="sf-label">默认模型</span>
          <input type="text" class="sf-input" data-ob-cfg-kind="model" data-ob-cfg-id="${esc(item.id)}" data-ob-cfg-field="model" value="${esc(curModel)}" placeholder="输入模型 ID" autocomplete="off">
        </label>`;
    const subFields = [];
    if (Array.isArray(caps.efforts) && caps.efforts.length) {
      subFields.push(pickerField(
        `wfObCfgProvEffort_${item.id}`,
        '思考深度',
        'effort',
        curEffort,
        [{ value: '', label: '默认' }, ...caps.efforts.map(v => ({ value: v, label: _WF_EFFORT_LABELS[v] || v }))],
        item.id
      ));
    }
    if (Array.isArray(caps.speeds) && caps.speeds.length) {
      subFields.push(pickerField(
        `wfObCfgProvSpeed_${item.id}`,
        '速度',
        'speed',
        curSpeed,
        [{ value: '', label: '默认' }, ...caps.speeds.map(v => ({ value: v, label: _WF_SPEED_LABELS[v] || v }))],
        item.id
      ));
    }
    return `<div class="wf-local-inline-cfg wf-detail-cfg">
      ${modelHtml}
      ${subFields.length ? `<div class="wf-cfg-grid${subFields.length === 1 ? ' is-single' : ''}">${subFields.join('')}</div>` : ''}
      <div class="wf-cfg-foot">
        <div class="wf-cfg-foot-acts">
          <button type="button" class="btn-sm subtle" data-cmd="wfobtogglecfg" data-key="model:${esc(item.id)}">收起</button>
        </div>
      </div>
    </div>`;
  }
  return '';
}

function _wfRenderRadarGraphicHtml(scanning) {
  const ico = (id, lbl) => (typeof cliIcon === 'function' ? cliIcon(id, lbl) : _WF_MODEL_SVG);
  const nodes = [
    { cls: 'n1 is-lg', id: 'codex', label: 'Codex' },
    { cls: 'n2 is-sm', id: 'gemini', label: 'Gemini' },
    { cls: 'n3 is-lg', id: 'claude', label: 'Claude Code' },
    { cls: 'n4 is-sm', id: 'deepseek', label: 'DeepSeek' },
    { cls: 'n5', id: 'cursor', label: 'Cursor' },
    { cls: 'n6 is-lg', id: 'antigravity', label: 'Antigravity' },
    { cls: 'n7 is-sm', id: 'qwen', label: 'Qwen' },
    { cls: 'n8 is-sm', id: 'grok', label: 'Grok' },
    { cls: 'n9', id: 'opencode', label: 'OpenCode' },
    { cls: 'n10 is-lg', id: 'hermes', label: 'Hermes' },
    { cls: 'n11 is-sm', id: 'copilot', label: 'Copilot' },
    { cls: 'n12', id: 'ollama', label: 'Ollama' },
    { cls: 'n13 is-sm', id: 'kimi', label: 'Kimi' },
    { cls: 'n14 is-sm', id: 'openclaw', label: 'OpenClaw' },
  ];
  return `<div class="wf-sonar-field ${scanning ? 'is-active' : 'is-idle'}" aria-hidden="true">
    <div class="wf-sonar-grid">
      <span class="wf-sonar-ring r1"></span>
      <span class="wf-sonar-ring r2"></span>
      <span class="wf-sonar-ring r3"></span>
      <span class="wf-sonar-ring r4"></span>
      <span class="wf-sonar-axis is-h"></span>
      <span class="wf-sonar-axis is-v"></span>
      <span class="wf-sonar-wave w1"></span>
      <span class="wf-sonar-wave w2"></span>
      <span class="wf-sonar-beam"></span>
    </div>
    <span class="wf-sonar-core">
      ${typeof agentHeroMarkSvg === 'function' ? agentHeroMarkSvg() : ((typeof ICONS !== 'undefined' && ICONS.logo) || '')}
    </span>
    ${nodes.map(n => `<span class="wf-sonar-node ${n.cls}">${ico(n.id, n.label)}</span>`).join('')}
  </div>`;
}

function _wfObStep1ScanHtml(ob) {
  const disc = ob.discovery;
  if (ob.scanning || !ob.scanned || !disc) {
    const isScan = Boolean(ob.scanning);
    const phase = Number(ob.scanPhase || 0);
    return `<div class="wf-ob-radar-stage ${isScan ? 'is-scanning' : ''}">
      <div class="wf-ob-radar-shell">
        ${_wfRenderRadarGraphicHtml(isScan)}
        <div class="wf-ob-radar-copy">
          ${isScan ? `
            <h2>正在检测已装 AI 工具</h2>
            <p class="wf-radar-live-msg" role="status" aria-live="polite">${esc(_WF_RADAR_PHASES[Math.min(phase, _WF_RADAR_PHASES.length - 1)])}</p>
          ` : `
            <h2>连接你的本机 Agent 与模型</h2>
            <p class="hint">仅检查常用 AI 命令行、本地推理端口与 Skills，不读取任何个人文件</p>
            ${ob.scanError ? `<p class="feedback error">${esc(ob.scanError)}</p>` : ''}
            <div class="wf-card-acts wf-radar-acts">
              <button type="button" class="btn-sm primary wf-radar-cta" data-cmd="wfobscan">检测已装 AI 工具</button>
              <button type="button" class="btn-sm subtle" data-cmd="wfobmanualsetup">手动添加</button>
              ${ob.mode === 'sandbox' ? '' : '<button type="button" class="btn-sm subtle" data-cmd="wfobskip">先逛逛</button>'}
            </div>
          `}
        </div>
      </div>
    </div>`;
  }

  const builtins = disc.builtin_agents || [];
  const builtinsInstalled = builtins.filter(b => b.installed);
  const ecoInstalled = (disc.ecosystem_agents || []).filter(a => a.installed);
  const models = disc.models || [];
  const localModels = disc.local_models || [];
  const skItems = disc.skills?.items || [];
  const icoOf = (id, name) => (typeof cliIcon === 'function' ? cliIcon(id, name) : '');
  const modelIcoOf = (id, name) => (typeof vendorIconHtml === 'function' ? vendorIconHtml(id, name) : _WF_MODEL_SVG);

  // Aggregate unique skill counts by source in display order
  const srcCounts = {};
  skItems.forEach(sk => {
    (sk.sources || []).forEach(s => {
      srcCounts[s] = (srcCounts[s] || 0) + 1;
    });
  });
  const orderedSources = Object.keys(srcCounts).sort((a, b) => {
    const ia = _WF_SKILL_SRC_ORDER.indexOf(a);
    const ib = _WF_SKILL_SRC_ORDER.indexOf(b);
    if (ia >= 0 && ib >= 0) return ia - ib;
    if (ia >= 0) return -1;
    if (ib >= 0) return 1;
    return a.localeCompare(b);
  });
  const activeSource = (ob.skillSource && ob.skillSource !== 'all' && srcCounts[ob.skillSource]) ? ob.skillSource : 'all';
  if (ob.skillSource !== activeSource) ob.skillSource = activeSource;

  const rawQuery = String(ob.skillQuery || '').trim().toLowerCase();
  const pickedSet = new Set(ob.selectedSkills || []);
  let visibleSkillCount = 0;
  let visiblePickedCount = 0;
  const skillRowsHtml = skItems.map(sk => {
    const picked = pickedSet.has(sk.id);
    const srcs = Array.isArray(sk.sources) ? sk.sources : [];
    const topSrcs = srcs.slice(0, 2);
    const hay = `${sk.name || ''} ${sk.description || ''} ${srcs.join(' ')}`.toLowerCase();
    const visible = _wfSkillMatchesFilter(sk, activeSource, rawQuery);
    if (visible) {
      visibleSkillCount += 1;
      if (picked) visiblePickedCount += 1;
    }
    return `<button type="button" class="wf-skill-row ${picked ? 'is-on' : ''}${visible ? '' : ' is-filtered-out'}" data-cmd="wfobpickskill" data-key="${esc(sk.id)}" data-skill-hay="${esc(hay)}" data-skill-srcs="${esc(srcs.join(','))}" role="option" aria-selected="${picked ? 'true' : 'false'}" title="${esc(sk.description || sk.name)}">
      <span class="wf-check-box" aria-hidden="true">${picked ? _WF_CHECK_SVG : ''}</span>
      <span class="wf-skill-row-main">
        <strong class="wf-skill-name">${esc(sk.name)}</strong>
        ${sk.description ? `<small class="wf-skill-desc">${esc(sk.description)}</small>` : ''}
      </span>
      ${topSrcs.length ? `<span class="wf-skill-tags">${topSrcs.map(s => `<span class="wf-skill-src">${esc(_wfSkillSourceLabel(s))}</span>`).join('')}</span>` : ''}
    </button>`;
  }).join('');

  const allVisPicked = visibleSkillCount > 0 && visiblePickedCount >= visibleSkillCount;
  const agentsTotal = builtinsInstalled.length + ecoInstalled.length;
  const agentsPicked = builtinsInstalled.filter(b => ob.selectedBuiltins.includes(b.id)).length
    + ecoInstalled.filter(e => ob.selectedEcoSlugs.includes(e.slug)).length;
  const runtimeTotal = localModels.length + models.length;
  const runtimePicked = localModels.filter(lm => (ob.selectedLocalModels || []).includes(lm.preset)).length
    + models.filter(m => ob.selectedModelIds.includes(m.id)).length;

  const tabsHtml = [
    `<button type="button" class="wf-skill-tab ${activeSource === 'all' ? 'is-active' : ''}" data-cmd="wfobskillsource" data-key="all">全部 <span>${skItems.length}</span></button>`,
    ...orderedSources.map(s => `<button type="button" class="wf-skill-tab ${activeSource === s ? 'is-active' : ''}" data-cmd="wfobskillsource" data-key="${esc(s)}">${esc(_wfSkillSourceLabel(s))} <span>${srcCounts[s]}</span></button>`),
  ].join('');

  const defOpts = _wfObPickedEngineOptions(ob);
  const curDef = _wfObResolveDefaultEngine(ob);
  ob.selectedDefaultEngine = curDef;
  const defFootHtml = (defOpts.length && typeof richPicker === 'function')
    ? `<div class="wf-ob-default-row" aria-label="默认执行引擎">
        <span class="wf-ob-default-label">默认执行引擎</span>
        <div class="wf-ob-default-ctrl">
          ${richPicker({
            id: 'wfObDefaultEngine',
            name: 'default_engine',
            title: '选择默认执行引擎',
            ariaLabel: '选择默认执行引擎',
            layout: 'compact',
            align: 'right',
            extraClass: 'select-pill-form',
            btnClass: 'ap-form-picker-btn',
            options: defOpts.map(o => ({ ...o, selected: o.value === curDef })),
          })}
        </div>
      </div>`
    : '';

  const pickedCount = _wfObPickedCount(ob);
  const canStart = Boolean(ob.scanned && pickedCount > 0);
  const isSandbox = ob.mode === 'sandbox';
  const startBtnLabel = pickedCount > 0 ? '立即开始使用 →' : '请至少勾选 1 个 Agent 或模型';
  const cfgOpenKey = String(ob.cfgOpenKey || '');
  const hasObjKeys = (map, k) => Boolean(map && map[k] && Object.values(map[k]).some(v => String(v || '').trim()));

  return `<div class="wf-ob-split wf-ob-scan-done">
    <section class="wf-ob-right" aria-label="配套扫描到的 Skills">
      <div class="wf-skills-head">
        <div class="wf-skills-title-grp">
          <strong>配套 Skills</strong>
          <span class="wf-count-pill" id="wfObSkillsBadge">${visiblePickedCount} / ${visibleSkillCount}</span>
        </div>
        ${skItems.length ? `<button type="button" class="textlink" id="wfObSkillBulkBtn" data-cmd="${allVisPicked ? 'wfobclearallskills' : 'wfobpickallskills'}"${visibleSkillCount === 0 ? ' disabled' : ''}>${allVisPicked ? '清空当前' : '全选当前'}</button>` : ''}
      </div>
      ${orderedSources.length > 1 ? `<div class="wf-skill-tabs" role="tablist" aria-label="按来源筛选 Skills">${tabsHtml}</div>` : ''}
      ${skItems.length ? `<div class="wf-skill-search-wrap">
        <span class="wf-skill-search-ico" aria-hidden="true">${_WF_SEARCH_SVG}</span>
        <input id="wfObSkillFilter" class="wf-skill-filter" type="search" value="${esc(ob.skillQuery || '')}" placeholder="按名称、说明或来源搜索 ${skItems.length} 个 Skills…" autocomplete="off">
      </div>
      <div class="wf-skill-list" role="listbox" aria-multiselectable="true">
        ${skillRowsHtml}
        <p class="hint wf-skill-empty"${visibleSkillCount > 0 ? ' hidden' : ''}>未匹配到对应 Skill</p>
      </div>` : '<p class="hint">未扫描到本地 Skill 目录。</p>'}
    </section>

    <aside class="wf-ob-left" aria-label="本机执行引擎与模型">
      <div class="wf-ob-rail-scroll">
        <section class="wf-ob-col-sec">
          <div class="wf-ob-sec-head">
            <strong>Agent</strong>
            <span class="wf-count-pill">${agentsPicked} / ${agentsTotal}</span>
          </div>
          ${agentsTotal ? `<div class="wf-eng-list">
            ${builtinsInstalled.map(b => {
              const cKey = `builtin:${b.id}`;
              const isOpen = cfgOpenKey === cKey;
              return _wfScanEngineRowHtml({
                cmd: 'wfobpickbuiltin',
                key: b.id,
                label: b.label,
                title: b.path || b.label,
                icoHtml: icoOf(b.id, b.label),
                picked: ob.selectedBuiltins.includes(b.id),
                ok: true,
                cfgKey: cKey,
                cfgOpen: isOpen,
                hasCfg: hasObjKeys(ob.builtinConfigs, b.id),
              }) + (isOpen ? _wfObInlineDetailHtml(ob, 'builtin', b) : '');
            }).join('')}
            ${ecoInstalled.map(ec => {
              const cKey = `eco:${ec.slug}`;
              const isOpen = cfgOpenKey === cKey;
              return _wfScanEngineRowHtml({
                cmd: 'wfobpickeco',
                key: ec.slug,
                label: ec.name,
                title: ec.resolved_bin || ec.name,
                icoHtml: icoOf(ec.slug, ec.name),
                picked: ob.selectedEcoSlugs.includes(ec.slug),
                ok: true,
                cfgKey: cKey,
                cfgOpen: isOpen,
                hasCfg: hasObjKeys(ob.ecoConfigs, ec.slug),
              }) + (isOpen ? _wfObInlineDetailHtml(ob, 'eco', ec) : '');
            }).join('')}
          </div>` : '<p class="hint">暂未检测到本机 Agent，可点击右上角「+ 手动添加」。</p>'}
        </section>

        <section class="wf-ob-col-sec is-bordered">
          <div class="wf-ob-sec-head">
            <strong>Model</strong>
            <span class="wf-count-pill">${runtimePicked} / ${runtimeTotal}</span>
          </div>
          ${(localModels.length || models.length) ? `<div class="wf-eng-list">
            ${localModels.map(lm => {
              const picked = (ob.selectedLocalModels || []).includes(lm.preset);
              const isOpen = ob.localCfgPreset === lm.preset;
              const needsKey = Boolean(lm.auth_required && lm.running);
              const notRunning = !lm.running;
              const cKey = (!needsKey && !notRunning) ? `local:${lm.preset}` : '';
              const isDetailOpen = Boolean(cKey && cfgOpenKey === cKey);
              const actionLabel = needsKey ? (isOpen ? '收起' : '填写 Key') : (notRunning ? (isOpen ? '收起' : '未启动') : '');
              const actionTone = needsKey ? 'accent' : (notRunning ? 'muted' : '');
              let inlineHtml = '';
              if (isOpen && needsKey) {
                inlineHtml = `<div class="wf-local-inline-cfg">
                  <div class="wf-local-inline-meta">
                    <strong>就地接入 ${esc(lm.label)}</strong>
                    <code>${esc(lm.base_url)}</code>
                  </div>
                  <label class="sf-field">
                    <span class="sf-label">本地 API Key</span>
                    <input id="wfObLocalKey" type="password" class="sf-input" value="${esc(ob.localCfgKey || '')}" placeholder="粘贴 ${esc(lm.label)} 的本地 API Key" autocomplete="off">
                  </label>
                  <label class="sf-field">
                    <span class="sf-label">默认模型名（可选）</span>
                    <input id="wfObLocalModel" type="text" class="sf-input" value="${esc(ob.localCfgModel || (lm.models && lm.models[0]) || 'local-model')}" placeholder="如：qwen3-coder-30b" autocomplete="off">
                  </label>
                  ${ob.localCfgError ? `<div class="wf-local-inline-err">${esc(ob.localCfgError)}</div>` : ''}
                  <div class="wf-local-inline-acts">
                    <button type="button" class="btn-sm subtle" data-cmd="wfobcloselocalcfg">取消</button>
                    <button type="button" class="btn-sm primary" data-cmd="wfobsavelocalcfg" data-key="${esc(lm.preset)}" ${ob.localCfgBusy ? 'disabled' : ''}>${ob.localCfgBusy ? '接入中…' : '保存并接入'}</button>
                  </div>
                </div>`;
              } else if (isOpen && notRunning) {
                inlineHtml = `<div class="wf-local-inline-cfg is-hint">
                  <p>检测到已安装 <strong>${esc(lm.label)}</strong>，但本地服务（<code>${esc(lm.base_url)}</code>）尚未启动。先启动应用并开启 Local Server，再点下方重新检测即可接入。</p>
                  <div class="wf-local-inline-acts">
                    <button type="button" class="btn-sm subtle" data-cmd="wfobcloselocalcfg">知道了</button>
                    <button type="button" class="btn-sm primary" data-cmd="wfobscan">重新检测</button>
                  </div>
                </div>`;
              } else if (isDetailOpen) {
                inlineHtml = _wfObInlineDetailHtml(ob, 'local', lm);
              }
              return _wfScanEngineRowHtml({
                cmd: 'wfobpicklocalmodel',
                key: lm.preset,
                label: lm.label,
                title: lm.base_url || lm.label,
                icoHtml: modelIcoOf(lm.preset, lm.label),
                picked,
                ok: Boolean(lm.running && !lm.auth_required),
                disabled: false,
                actionLabel,
                actionTone,
                cfgKey: cKey,
                cfgOpen: isDetailOpen,
                hasCfg: hasObjKeys(ob.localModelConfigs, lm.preset),
              }) + inlineHtml;
            }).join('')}
            ${models.map(m => {
              const cKey = `model:${m.id}`;
              const isOpen = cfgOpenKey === cKey;
              return _wfScanEngineRowHtml({
                cmd: 'wfobpickmodel',
                key: m.id,
                label: m.label,
                title: `${m.label}${m.model ? ` · ${m.model}` : ''}`,
                icoHtml: modelIcoOf(m.id, m.label),
                picked: ob.selectedModelIds.includes(m.id),
                ok: Boolean(m.ready !== false),
                cfgKey: cKey,
                cfgOpen: isOpen,
                hasCfg: hasObjKeys(ob.modelConfigs, m.id),
              }) + (isOpen ? _wfObInlineDetailHtml(ob, 'model', m) : '');
            }).join('')}
          </div>` : '<p class="hint">独立模型默认不自动扫描，可点击右上角「+ 手动添加」接入。</p>'}
        </section>
      </div>
      <div class="wf-ob-rail-foot">
        ${defFootHtml}
        <span class="wf-ob-foot-sum" id="wfObFootSummary">已选 ${pickedCount} 个执行引擎 · ${ob.selectedSkills.length} 个 Skills</span>
        <div class="wf-ob-rail-foot-acts">
          ${isSandbox
            ? `<button type="button" class="btn-sm primary wf-ob-start-btn" data-cmd="wfobapplyandexit" ${canStart ? '' : 'disabled'}>${pickedCount > 0 ? '应用配置并开始使用 ✓' : startBtnLabel}</button>
               <button type="button" class="btn-sm subtle wf-ob-exit-btn" data-cmd="wfobexit">仅体验退出</button>`
            : `<button type="button" class="btn-sm primary wf-ob-start-btn" data-cmd="wfobcomplete" ${canStart ? '' : 'disabled'}>${startBtnLabel}</button>`}
        </div>
      </div>
    </aside>
  </div>`;
}

function renderWorkflowOnboardingOverlay() {
  const rootEl = document.getElementById('workflowOnboardRoot');
  if (!rootEl) return;
  const ob = workflowHubState.ob;
  if (!ob.open) {
    rootEl.hidden = true;
    rootEl.innerHTML = '';
    _wfStopObDemoTimer();
    return;
  }

  rootEl.hidden = false;
  const isSandbox = ob.mode === 'sandbox';
  const stages = ob.draft?.stages || [];
  const catalog = _wfAgentCatalog(ob);
  const pickedCount = _wfObPickedCount(ob);
  const canStep2 = Boolean(ob.scanned && pickedCount > 0);
  const step = canStep2 ? Math.max(1, Math.min(2, Number(ob.step || 1))) : 1;
  ob.step = step;

  const sandboxBanner = isSandbox
    ? `<div class="wf-ob-sandbox-bar">
        <span><strong>🧪 新用户零起点模拟模式</strong> · 全程从 0 扫描并推演，绝不改你当前的真实任务、凭证与正式配置</span>
        <button type="button" class="btn-sm" data-cmd="wfobexit">退出模拟</button>
      </div>`
    : '';

  const headActionsHtml = (ob.scanned && !ob.scanning)
    ? `<div class="wf-ob-head-acts">
        <button type="button" class="btn-sm" data-cmd="wfobmanualsetup">+ 手动添加</button>
        <button type="button" class="btn-sm" data-cmd="wfobscan" ${ob.scanning ? 'disabled' : ''}>↻ 重新扫描</button>
      </div>`
    : '';

  const stepperHtml = `<div class="wf-ob-head-row">
    <span aria-hidden="true"></span>
    ${headActionsHtml}
  </div>`;

  const bodyHtml = `<div class="wf-ob-pane">${_wfObStep1ScanHtml(ob)}</div>`;
  const showChrome = Boolean(ob.scanned && !ob.scanning);

  const prevListScroll = rootEl.querySelector('.wf-skill-list')?.scrollTop || 0;
  const prevRailScroll = rootEl.querySelector('.wf-ob-rail-scroll')?.scrollTop || 0;
  const prevInspSkillScroll = rootEl.querySelector('.wf-insp-skill-list')?.scrollTop || 0;
  rootEl.innerHTML = `<div class="wf-ob-backdrop" aria-hidden="true"></div>
    <section class="wf-ob-dialog ${step === 1 ? 'is-step1' : ''} ${showChrome ? 'is-scanned' : 'is-immersive'}" role="dialog" aria-modal="true" aria-label="Veeco 新用户引导">
      ${sandboxBanner}
      ${showChrome ? `<header class="wf-ob-head">${stepperHtml}</header>` : '<div class="wf-ob-drag-strip" aria-hidden="true"></div>'}
      <div class="wf-ob-body">${bodyHtml}</div>
    </section>`;

  if (typeof syncAllApPickers === 'function') syncAllApPickers(rootEl);

  if (step === 1 && ob.scanning) {
    _wfSetSonarSpeed(rootEl, true);
  }

  if (step === 1) {
    const defSel = rootEl.querySelector('#wfObDefaultEngine');
    if (defSel) {
      defSel.addEventListener('change', () => {
        ob.selectedDefaultEngine = String(defSel.value || '');
      });
    }
    const localKeyEl = rootEl.querySelector('#wfObLocalKey');
    if (localKeyEl) {
      localKeyEl.addEventListener('input', () => { ob.localCfgKey = localKeyEl.value; });
    }
    const localModelEl = rootEl.querySelector('#wfObLocalModel');
    if (localModelEl) {
      localModelEl.addEventListener('input', () => { ob.localCfgModel = localModelEl.value; });
    }
    const writeObDetailCfg = (kind, id, field, value) => {
      const storeKey = kind === 'builtin'
        ? 'builtinConfigs'
        : (kind === 'eco' ? 'ecoConfigs' : (kind === 'local' ? 'localModelConfigs' : 'modelConfigs'));
      ob[storeKey] = ob[storeKey] || {};
      ob[storeKey][id] = ob[storeKey][id] || {};
      ob[storeKey][id][field] = String(value ?? '');
    };
    rootEl.querySelectorAll('.wf-detail-cfg [data-ob-cfg-kind]').forEach(el => {
      const kind = el.getAttribute('data-ob-cfg-kind') || '';
      const id = el.getAttribute('data-ob-cfg-id') || '';
      const field = el.getAttribute('data-ob-cfg-field') || '';
      if (!kind || !id || !field) return;
      if (el.tagName === 'INPUT') {
        el.addEventListener('input', () => writeObDetailCfg(kind, id, field, el.value));
      } else {
        const sel = el.querySelector('select');
        if (sel) {
          sel.addEventListener('change', () => writeObDetailCfg(kind, id, field, sel.value));
        }
      }
    });
    const skListEl = rootEl.querySelector('.wf-skill-list');
    if (skListEl && prevListScroll) skListEl.scrollTop = prevListScroll;
    const railScrollEl = rootEl.querySelector('.wf-ob-rail-scroll');
    if (railScrollEl && prevRailScroll) railScrollEl.scrollTop = prevRailScroll;
    const filterEl = rootEl.querySelector('#wfObSkillFilter');
    if (filterEl) {
      filterEl.addEventListener('input', () => {
        ob.skillQuery = String(filterEl.value || '');
        const src = String(ob.skillSource || 'all');
        const q = ob.skillQuery.trim().toLowerCase();
        let vis = 0;
        rootEl.querySelectorAll('.wf-skill-row').forEach(row => {
          const hay = row.getAttribute('data-skill-hay') || '';
          const srcs = (row.getAttribute('data-skill-srcs') || '').split(',');
          const srcOk = src === 'all' || srcs.includes(src);
          const qOk = !q || hay.includes(q);
          const hide = !(srcOk && qOk);
          row.classList.toggle('is-filtered-out', hide);
          if (!hide) vis += 1;
        });
        const emptyEl = rootEl.querySelector('.wf-skill-empty');
        if (emptyEl) emptyEl.hidden = vis > 0;
        _wfObUpdateSkillCounters(rootEl, ob);
      });
    }
  }

  if (step === 2) {
    const inspSkEl = rootEl.querySelector('.wf-insp-skill-list');
    if (inspSkEl && prevInspSkillScroll) inspSkEl.scrollTop = prevInspSkillScroll;
    _wfBindInspectorEvents(rootEl, true);
    _wfMountComfyCanvas(rootEl, {
      scope: 'ob',
      getStages: () => ob.draft?.stages || [],
      getEdges: () => ob.draft?.edges || [],
      getVp: () => ob.vp,
      isVpInited: () => ob.vpInited,
      setVpInited: v => { ob.vpInited = Boolean(v); },
      onSelectNode: nid => { ob.selectedId = nid; ob.inspectorOpen = true; ob.inspSkillQuery = ''; renderWorkflowOnboardingOverlay(); },
      onBlankClick: () => { if (ob.inspectorOpen) { ob.inspectorOpen = false; renderWorkflowOnboardingOverlay(); } },
      onNodeMoved: () => { if (ob.draft) ob.draft.template_id = ''; },
      onAddEdge: (from, to) => {
        ob.draft.edges = Array.isArray(ob.draft.edges) ? ob.draft.edges : [];
        if (!ob.draft.edges.some(e => e.from === from && e.to === to)) {
          ob.draft.edges.push({ id: `e_${from}_${to}`, from, to });
          ob.draft.template_id = '';
          renderWorkflowOnboardingOverlay();
        }
      },
      onDeleteEdge: eid => {
        ob.draft.edges = (ob.draft.edges || []).filter(e => e.id !== eid);
        ob.draft.template_id = '';
        renderWorkflowOnboardingOverlay();
      },
      onDropAgent: (nid, aid) => {
        const st = (ob.draft?.stages || []).find(s => s.id === nid);
        if (st) {
          if (st.agent !== aid) st.model_params = {};
          st.agent = aid;
          st.enabled = true;
          ob.draft.template_id = '';
          ob.selectedId = nid;
          renderWorkflowOnboardingOverlay();
          toast(`✓ 已将 ${_wfAgentLabel(aid, catalog)} 插拔到「${st.label}」`);
        }
      },
      onPickNodeAgent: (nid, aid) => {
        const st = (ob.draft?.stages || []).find(s => s.id === nid);
        if (st) {
          if (st.agent !== (aid || 'auto')) st.model_params = {};
          st.agent = aid || 'auto';
          st.enabled = true;
          ob.draft.template_id = '';
          ob.selectedId = nid;
          renderWorkflowOnboardingOverlay();
          toast(`✓ 已将「${st.label}」指派给 ${_wfAgentLabel(st.agent, catalog)}`);
        }
      },
    });
  }
}

function _wfEnsureStageContainers(st) {
  if (!Array.isArray(st.dispatch_rules)) st.dispatch_rules = [];
  if (!st.guardrails || typeof st.guardrails !== 'object') {
    st.guardrails = {
      pre_block_rules: [],
      auto_reject: true,
      max_reject_loops: 3,
      independent_reviewer: st.phase_group === 'review',
    };
  }
  if (!Array.isArray(st.guardrails.pre_block_rules)) st.guardrails.pre_block_rules = [];
}

function _wfMutateStageScope(isOb, fn) {
  const ob = workflowHubState.ob;
  const draft = isOb ? ob.draft : _wfEnsureDraft();
  const selId = isOb ? ob.selectedId : workflowHubState.selectedId;
  const st = (draft?.stages || []).find(s => s.id === selId);
  if (!st) return false;
  _wfEnsureStageContainers(st);
  const changed = fn(st, draft);
  if (changed !== false) {
    if (draft) draft.template_id = '';
    if (!isOb) workflowHubState.dirty = true;
    if (isOb) renderWorkflowOnboardingOverlay();
    else render();
  }
  return true;
}

function _wfHandleSharedStageCmd(cmd, key) {
  const isOb = cmd.startsWith('wfob');
  const norm = isOb ? `wf${cmd.slice(4)}` : cmd;
  const redraw = () => (isOb ? renderWorkflowOnboardingOverlay() : render());
  const target = isOb ? workflowHubState.ob : workflowHubState;
  switch (norm) {
    case 'wfinspectortab': {
      target.inspectorTab = ['basic', 'routing', 'skills'].includes(key) ? key : 'basic';
      if (!isOb && target.inspectorTab === 'skills') _wfEnsureFullSkillsLoaded();
      redraw();
      return true;
    }
    case 'wfaddrule': {
      return _wfMutateStageScope(isOb, st => {
        if (st.dispatch_rules.length >= 6) {
          toast('单节点最多配置 6 条条件分流');
          return false;
        }
        st.dispatch_rules.push({
          id: `rule_${Date.now().toString(36).slice(-4)}_${st.dispatch_rules.length + 1}`,
          when: '',
          agent: 'auto',
          model_params: {},
          require_approval: false,
        });
      });
    }
    case 'wfpresetfebe': {
      return _wfMutateStageScope(isOb, st => {
        st.dispatch_rules = [
          { id: 'rule_fe', when: '前端页面 / 样式 / 交互', agent: 'claude', model_params: {}, require_approval: false },
          { id: 'rule_be', when: '后端接口 / 数据库 / 脚本', agent: 'codex', model_params: {}, require_approval: true },
        ];
        st.parallel_dispatch = true;
        toast('✓ 已载入前后端分流预设（前端 Claude · 后端 Codex）');
      });
    }
    case 'wfdelrule': {
      return _wfMutateStageScope(isOb, st => {
        st.dispatch_rules = st.dispatch_rules.filter(r => r.id !== key);
      });
    }
    case 'wfrulelock': {
      return _wfMutateStageScope(isOb, st => {
        const rule = st.dispatch_rules.find(r => r.id === key);
        if (!rule) return false;
        rule.require_approval = !rule.require_approval;
      });
    }
    case 'wftoggleparallel': {
      return _wfMutateStageScope(isOb, st => {
        st.parallel_dispatch = !st.parallel_dispatch;
      });
    }
    case 'wfsetgate': {
      return _wfMutateStageScope(isOb, st => {
        if (!['auto', 'confirm', 'bypass'].includes(key)) return false;
        st.gate = key;
      });
    }
    case 'wftogglepreblock': {
      return _wfMutateStageScope(isOb, st => {
        const kw = String(key || '').trim();
        if (!kw) return false;
        const arr = st.guardrails.pre_block_rules;
        const idx = arr.indexOf(kw);
        if (idx >= 0) arr.splice(idx, 1);
        else if (arr.length >= 10) {
          toast('单节点最多配置 10 条阻断红线');
          return false;
        } else {
          arr.push(kw);
        }
      });
    }
    case 'wfaddpreblock': {
      const inp = document.getElementById(isOb ? 'wfObGuardCustomInput' : 'wfGuardCustomInput');
      const raw = String(key || inp?.value || '').trim().slice(0, 40);
      if (!raw) {
        toast('请输入要拦截的风险关键词');
        return true;
      }
      return _wfMutateStageScope(isOb, st => {
        const arr = st.guardrails.pre_block_rules;
        if (!arr.includes(raw)) {
          if (arr.length >= 10) {
            toast('单节点最多配置 10 条阻断红线');
            return false;
          }
          arr.push(raw);
        }
        if (inp) inp.value = '';
      });
    }
    case 'wftoggleindep': {
      return _wfMutateStageScope(isOb, st => {
        st.guardrails.independent_reviewer = !st.guardrails.independent_reviewer;
      });
    }
    case 'wftoggleautoreject': {
      return _wfMutateStageScope(isOb, st => {
        st.guardrails.auto_reject = !st.guardrails.auto_reject;
      });
    }
    case 'wfsetrejectloops': {
      return _wfMutateStageScope(isOb, st => {
        const n = Math.max(1, Math.min(6, Number(key || 3) || 3));
        st.guardrails.max_reject_loops = n;
      });
    }
    default:
      return false;
  }
}

async function handleWorkflowHubCommand(cmd, key) {
  const ob = workflowHubState.ob;
  if (_wfHandleSharedStageCmd(cmd, key)) {
    return true;
  }
  switch (cmd) {
    case 'wfapplytpl': {
      const nextDraft = _wfBuildTemplateDraft(key || 'quick_3');
      workflowHubState.draft = nextDraft;
      workflowHubState.selectedId = nextDraft.stages[0]?.id || 'decompose';
      workflowHubState.inspectorOpen = false;
      workflowHubState.architectPlan = null;
      workflowHubState.vpInited = false;
      workflowHubState.dirty = true;
      render();
      toast(`✓ 已应用模板「${nextDraft.name}」（${nextDraft.stages.length} 环），记得保存画布`);
      return true;
    }
    case 'wfobapplytpl': {
      const nextDraft = _wfBuildTemplateDraft(key || 'quick_3');
      ob.draft = nextDraft;
      ob.selectedId = nextDraft.stages[0]?.id || 'decompose';
      ob.inspectorOpen = false;
      ob.architectPlan = null;
      ob.vpInited = false;
      renderWorkflowOnboardingOverlay();
      toast(`✓ 已应用模板「${nextDraft.name}」（${nextDraft.stages.length} 环）`);
      return true;
    }
    case 'wfsavedraft': {
      await saveWorkflowHubDraft();
      return true;
    }
    case 'wfcloseinspector': {
      workflowHubState.inspectorOpen = false;
      render();
      return true;
    }
    case 'wfobcloseinspector': {
      ob.inspectorOpen = false;
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfzoom': {
      workflowHubState.vp.zoom = Math.max(0.45, Math.min(1.65, Number((workflowHubState.vp.zoom + Number(key || 0)).toFixed(2))));
      const w = document.querySelector('.wf-comfy-wrap[data-wf-canvas-scope="main"]');
      if (w) _wfApplyViewportDom(w, workflowHubState.vp);
      return true;
    }
    case 'wfzoomfit': {
      workflowHubState.vpInited = false;
      render();
      return true;
    }
    case 'wffullscreen': {
      workflowHubState.fullscreen = !workflowHubState.fullscreen;
      workflowHubState.vpInited = false;
      render();
      return true;
    }
    case 'wfselectstage': {
      workflowHubState.selectedId = key;
      workflowHubState.inspectorOpen = true;
      workflowHubState.inspSkillQuery = '';
      _wfEnsureFullSkillsLoaded();
      render();
      return true;
    }
    case 'wftogglestage': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === key);
      if (st) { st.enabled = !st.enabled; d.template_id = ''; workflowHubState.dirty = true; render(); }
      return true;
    }
    case 'wfassignagent': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === workflowHubState.selectedId);
      if (st) {
        if (st.agent !== (key || 'auto')) st.model_params = {};
        st.agent = key || 'auto';
        st.enabled = true;
        d.template_id = '';
        workflowHubState.dirty = true;
        render();
        toast(`✓ 已将 ${_wfAgentLabel(st.agent)} 插拔到「${st.label}」`);
      }
      return true;
    }
    case 'wfsetingestmode': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === workflowHubState.selectedId);
      if (st && st.phase_group === 'ingest') {
        st.ingest_mode = key === 'manual_only' ? 'manual_only' : 'hybrid';
        st.enabled = true;
        workflowHubState.dirty = true;
        render();
      }
      return true;
    }
    case 'wfappendprompt': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === workflowHubState.selectedId);
      if (st && key) { st.prompt = st.prompt ? `${st.prompt}\n${key}` : key; workflowHubState.dirty = true; render(); }
      return true;
    }
    case 'wfsetskillmode': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === workflowHubState.selectedId);
      if (st && ['auto', 'pin', 'off'].includes(key)) {
        st.skill_mode = key;
        if (key === 'off') st.skills = [];
        if (key === 'pin') _wfEnsureFullSkillsLoaded();
        d.template_id = '';
        workflowHubState.dirty = true;
        render();
      }
      return true;
    }
    case 'wfpinskill': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === workflowHubState.selectedId);
      if (st && key) {
        st.skills = Array.isArray(st.skills) ? st.skills.slice() : [];
        const i = st.skills.indexOf(key);
        if (i >= 0) {
          st.skills.splice(i, 1);
          st.skill_mode = st.skills.length ? 'pin' : 'auto';
        } else if (st.skills.length >= 8) {
          toast('单节点最多固定挂载 8 个必用 Skill，其余将由引擎自动按需匹配');
          return true;
        } else {
          st.skills.push(key);
          st.skill_mode = 'pin';
        }
        d.template_id = '';
        workflowHubState.dirty = true;
        render();
      }
      return true;
    }
    case 'wfclearskills': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === workflowHubState.selectedId);
      if (st) {
        st.skills = [];
        d.template_id = '';
        workflowHubState.dirty = true;
        render();
      }
      return true;
    }
    case 'wftoggleskill': {
      const d = _wfEnsureDraft();
      const st = d.stages.find(s => s.id === workflowHubState.selectedId);
      if (st && key) {
        const listEl = document.querySelector('.wf-node-drawer .wf-insp-skill-list');
        const prevScroll = listEl ? listEl.scrollTop : 0;
        st.skills = Array.isArray(st.skills) ? st.skills.slice() : [];
        const i = st.skills.indexOf(key);
        if (i >= 0) st.skills.splice(i, 1);
        else if (st.skills.length >= 8) {
          toast('单节点最多固定挂载 8 个必用 Skill，其余将由引擎自动按需匹配');
          return true;
        } else {
          st.skills.push(key);
        }
        st.skill_mode = 'pin';
        d.template_id = '';
        workflowHubState.dirty = true;
        render();
        const nextList = document.querySelector('.wf-node-drawer .wf-insp-skill-list');
        if (nextList && prevScroll) nextList.scrollTop = prevScroll;
      }
      return true;
    }
    case 'wfaddstage': {
      const d = _wfEnsureDraft();
      if (d.stages.length >= 12) return true;
      const nid = `custom_${Date.now().toString(36).slice(-4)}`;
      const insertAt = Math.max(1, d.stages.length - 1);
      const prevSt = d.stages[insertAt - 1];
      const nextSt = d.stages[insertAt];
      const ns = {
        id: nid,
        label: `自定义节点 ${d.stages.length + 1}`,
        phase_group: 'execute',
        optional: true,
        enabled: true,
        ingest_mode: 'hybrid',
        agent: 'auto',
        model_params: {},
        gate: 'auto',
        prompt: '自定义专业处理与协同产出。',
        skill_mode: 'auto',
        skills: [],
        pos: { x: Math.round(((prevSt?.pos?.x || 200) + (nextSt?.pos?.x || 500)) / 2), y: 230 },
        custom: true,
      };
      d.stages.splice(insertAt, 0, ns);
      d.edges = Array.isArray(d.edges) ? d.edges : [];
      if (prevSt && nextSt) d.edges = d.edges.filter(e => !(e.from === prevSt.id && e.to === nextSt.id));
      if (prevSt) d.edges.push({ id: `e_${prevSt.id}_${nid}`, from: prevSt.id, to: nid });
      if (nextSt) d.edges.push({ id: `e_${nid}_${nextSt.id}`, from: nid, to: nextSt.id });
      d.template_id = '';
      workflowHubState.selectedId = nid;
      workflowHubState.inspectorOpen = true;
      workflowHubState.dirty = true;
      render();
      return true;
    }
    case 'wfmovestage': {
      const [sid, dirStr] = String(key || '').split(':');
      const dir = Number(dirStr || 0);
      const d = _wfEnsureDraft();
      const idx = d.stages.findIndex(s => s.id === sid);
      const next = idx + dir;
      if (idx >= 0 && next >= 0 && next < d.stages.length) {
        const [item] = d.stages.splice(idx, 1);
        d.stages.splice(next, 0, item);
        d.template_id = '';
        workflowHubState.dirty = true;
        render();
      }
      return true;
    }
    case 'wfdeletestage': {
      const d = _wfEnsureDraft();
      if (d.stages.length <= 1) return true;
      const idx = d.stages.findIndex(s => s.id === key);
      if (idx >= 0) {
        d.stages.splice(idx, 1);
        d.edges = (d.edges || []).filter(e => e.from !== key && e.to !== key);
        d.template_id = '';
        workflowHubState.selectedId = d.stages[Math.max(0, idx - 1)]?.id || d.stages[0].id;
        workflowHubState.dirty = true;
        render();
      }
      return true;
    }
    case 'wfresethub': {
      await saveWorkflowHubDraft({ reset: true });
      workflowHubState.vpInited = false;
      render();
      return true;
    }
    case 'wfgoceochannels': {
      if (typeof officeState !== 'undefined') {
        officeState.selected = { kind: 'ceo', id: 'ceo' };
        officeState.ceoTab = 'channels';
        officeState.floatDrawerOpen = true;
      }
      if (typeof switchMainMode === 'function') await switchMainMode('office');
      if (typeof fetchFeishuAuthStatus === 'function') fetchFeishuAuthStatus(true);
      return true;
    }
    case 'wfarchchip': {
      workflowHubState.architectPrompt = key || '';
      render();
      const inp = document.getElementById('wfArchitectInput');
      if (inp) {
        inp.focus();
        inp.setSelectionRange(inp.value.length, inp.value.length);
      }
      return true;
    }
    case 'wfarchitectclear': { workflowHubState.architectPlan = null; render(); return true; }
    case 'wfarchitectrun': {
      const msg = String(workflowHubState.architectPrompt || '').trim();
      if (!msg) { toast('请先输入一句编排指令'); return true; }
      workflowHubState.architectBusy = true;
      render();
      try {
        workflowHubState.architectPlan = await api('/api/workflow/hub/plan', { message: msg, draft_config: _wfEnsureDraft() });
      } catch (err) {
        toast(err?.message || '编排解析失败');
      } finally {
        workflowHubState.architectBusy = false;
        render();
      }
      return true;
    }
    case 'wfarchitectapply': {
      const prop = workflowHubState.architectPlan?.proposed_config;
      if (!prop) return true;
      workflowHubState.architectPlan = null;
      workflowHubState.vpInited = false;
      await saveWorkflowHubDraft(prop);
      return true;
    }
    /* ---------- Blank-Slate Interactive Onboarding & Sandbox ---------- */
    case 'wfsimnewuser': { openWorkflowOnboarding({ mode: 'sandbox', step: 1 }); return true; }
    case 'wfonboardlive': { openWorkflowOnboarding({ mode: 'live', step: 1 }); return true; }
    case 'wfobmanualsetup': {
      if (typeof openAgentRequiredGate === 'function') {
        openAgentRequiredGate('可在这里启用本机 Agent、手动指定 CLI 路径，或接入独立模型 API', async () => {
          await _wfObRunScan();
        });
      } else if (typeof openAgentOnboardModal === 'function') {
        openAgentOnboardModal('manual');
      }
      return true;
    }
    case 'wfobscan': { await _wfObRunScan(); return true; }
    case 'wfobpickbuiltin': {
      const idx = ob.selectedBuiltins.indexOf(key);
      if (idx >= 0) ob.selectedBuiltins.splice(idx, 1);
      else ob.selectedBuiltins.push(key);
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobpickeco': {
      const idx = ob.selectedEcoSlugs.indexOf(key);
      if (idx >= 0) ob.selectedEcoSlugs.splice(idx, 1);
      else ob.selectedEcoSlugs.push(key);
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobpickmodel': {
      const idx = ob.selectedModelIds.indexOf(key);
      if (idx >= 0) ob.selectedModelIds.splice(idx, 1);
      else ob.selectedModelIds.push(key);
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobpicklocalmodel': {
      ob.selectedLocalModels = Array.isArray(ob.selectedLocalModels) ? ob.selectedLocalModels : [];
      const lm = (ob.discovery?.local_models || []).find(x => x.preset === key);
      if (lm && (lm.auth_required || !lm.running)) {
        if (ob.localCfgPreset === key) {
          ob.localCfgPreset = '';
        } else {
          ob.localCfgPreset = key;
          ob.localCfgKey = '';
          ob.localCfgModel = (lm.models && lm.models[0]) || 'local-model';
          ob.localCfgError = '';
        }
        renderWorkflowOnboardingOverlay();
        if (ob.localCfgPreset === key) {
          document.getElementById('wfObLocalKey')?.focus({ preventScroll: true });
        }
        return true;
      }
      const idx = ob.selectedLocalModels.indexOf(key);
      if (idx >= 0) ob.selectedLocalModels.splice(idx, 1);
      else ob.selectedLocalModels.push(key);
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobcloselocalcfg': {
      ob.localCfgPreset = '';
      ob.localCfgError = '';
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobtogglecfg': {
      ob.localCfgPreset = '';
      ob.cfgOpenKey = ob.cfgOpenKey === key ? '' : key;
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobresetcfg': {
      const [kind, cid] = String(key || '').split(':');
      if (kind === 'builtin' && ob.builtinConfigs) delete ob.builtinConfigs[cid];
      else if (kind === 'eco' && ob.ecoConfigs) delete ob.ecoConfigs[cid];
      else if (kind === 'local' && ob.localModelConfigs) delete ob.localModelConfigs[cid];
      else if (kind === 'model' && ob.modelConfigs) delete ob.modelConfigs[cid];
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobsavelocalcfg': {
      const lm = (ob.discovery?.local_models || []).find(x => x.preset === key);
      if (!lm || ob.localCfgBusy) return true;
      const keyVal = String(document.getElementById('wfObLocalKey')?.value ?? ob.localCfgKey ?? '').trim();
      const modelVal = String(document.getElementById('wfObLocalModel')?.value ?? ob.localCfgModel ?? '').trim() || 'local-model';
      if (!keyVal) {
        ob.localCfgError = `请先输入 ${lm.label} 的本地 API Key`;
        renderWorkflowOnboardingOverlay();
        document.getElementById('wfObLocalKey')?.focus({ preventScroll: true });
        return true;
      }
      ob.localCfgBusy = true;
      ob.localCfgError = '';
      renderWorkflowOnboardingOverlay();
      try {
        const res = await api('/api/providers/save', {
          create_custom: true,
          slug: lm.preset,
          label: lm.label,
          protocol: lm.protocol || 'openai',
          base_url: lm.base_url,
          model: modelVal,
          api_key: keyVal,
          key_optional: false,
          enabled: true,
          worker_enabled: false,
          set_active: false,
        });
        const items = res?.providers?.items || [];
        const saved = items.find(p => p && p.base_url === lm.base_url) || items.find(p => p && p.id && p.id.includes(lm.preset));
        if (saved) {
          ob.discovery.models = Array.isArray(ob.discovery.models) ? ob.discovery.models : [];
          if (!ob.discovery.models.some(m => m.id === saved.id)) {
            ob.discovery.models.push({ id: saved.id, label: saved.label, model: saved.model, ready: true });
          }
          if (!ob.selectedModelIds.includes(saved.id)) ob.selectedModelIds.push(saved.id);
          ob.discovery.local_models = (ob.discovery.local_models || []).filter(x => x.preset !== key);
        }
        ob.localCfgPreset = '';
        ob.localCfgKey = '';
        toast(`✓ 已接入 ${lm.label}（${modelVal}）`);
      } catch (err) {
        ob.localCfgError = err?.message || `接入 ${lm.label} 失败，请检查 Key 与端口`;
      } finally {
        ob.localCfgBusy = false;
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobskillsource': {
      ob.skillSource = key || 'all';
      const skList = document.querySelector('#workflowOnboardRoot .wf-skill-list');
      if (skList) skList.scrollTop = 0;
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobpickskill': {
      const idx = ob.selectedSkills.indexOf(key);
      const nextOn = idx < 0;
      if (nextOn) ob.selectedSkills.push(key);
      else ob.selectedSkills.splice(idx, 1);
      const rootEl = document.getElementById('workflowOnboardRoot');
      const rowBtn = rootEl ? Array.from(rootEl.querySelectorAll('.wf-skill-row')).find(el => el.getAttribute('data-key') === key) : null;
      if (rootEl && rowBtn) {
        rowBtn.classList.toggle('is-on', nextOn);
        rowBtn.setAttribute('aria-selected', nextOn ? 'true' : 'false');
        const box = rowBtn.querySelector('.wf-check-box');
        if (box) box.innerHTML = nextOn ? _WF_CHECK_SVG : '';
        _wfObUpdateSkillCounters(rootEl, ob);
      } else {
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobpickallskills': {
      const scopeIds = _wfObFilteredSkillIds(ob);
      const set = new Set(ob.selectedSkills || []);
      scopeIds.forEach(id => set.add(id));
      ob.selectedSkills = Array.from(set);
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobclearallskills': {
      const scopeSet = new Set(_wfObFilteredSkillIds(ob));
      ob.selectedSkills = (ob.selectedSkills || []).filter(id => !scopeSet.has(id));
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobdocktab': {
      ob.dockTab = key === 'architect' ? 'architect' : 'inspector';
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobzoom': {
      ob.vp.zoom = Math.max(0.45, Math.min(1.65, Number((ob.vp.zoom + Number(key || 0)).toFixed(2))));
      const w = document.querySelector('#workflowOnboardRoot .wf-comfy-wrap');
      if (w) _wfApplyViewportDom(w, ob.vp);
      return true;
    }
    case 'wfobzoomfit': {
      ob.vpInited = false;
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobautolayout': {
      if (ob.draft?.stages) {
        const total = ob.draft.stages.length;
        ob.draft.stages.forEach((st, i) => { st.pos = _wfDefaultStagePos(i, total); });
        ob.draft.edges = _wfDefaultSequentialEdges(ob.draft.stages);
        ob.vpInited = false;
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobfullscreen': {
      ob.fullscreen = !ob.fullscreen;
      ob.vpInited = false;
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobdocktoggle': {
      ob.dockCollapsed = !ob.dockCollapsed;
      ob.vpInited = false;
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobexit': {
      closeWorkflowOnboarding();
      toast('已退出零起点新用户模拟，原工作台数据未改动');
      return true;
    }
    case 'wfobskip': {
      try {
        const res = await api('/api/onboarding', { dismissed: true });
        if (res?.state) data = res.state;
        else if (res?.onboarding) data.onboarding = res.onboarding;
      } catch {}
      closeWorkflowOnboarding();
      return true;
    }
    case 'wfobstep': {
      const nextStep = Math.max(1, Math.min(2, Number(key || 1)));
      if (nextStep >= 2 && (!ob.scanned || _wfObPickedCount(ob) === 0)) {
        toast('第 2 步画布编排强依赖模型能力，请先授权扫描并至少勾选 1 个 Agent 或独立模型');
        return true;
      }
      ob.step = nextStep;
      ob.vpInited = false;
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobselectstage': {
      ob.selectedId = key;
      ob.inspectorOpen = true;
      ob.inspSkillQuery = '';
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobtogglestage': {
      const st = (ob.draft?.stages || []).find(s => s.id === key);
      if (st) { st.enabled = !st.enabled; ob.draft.template_id = ''; renderWorkflowOnboardingOverlay(); }
      return true;
    }
    case 'wfobassignagent': {
      const st = (ob.draft?.stages || []).find(s => s.id === ob.selectedId);
      if (st) {
        if (st.agent !== (key || 'auto')) st.model_params = {};
        st.agent = key || 'auto';
        st.enabled = true;
        ob.draft.template_id = '';
        renderWorkflowOnboardingOverlay();
        toast(`✓ 已插拔 ${_wfAgentLabel(st.agent, _wfAgentCatalog(ob))} 到「${st.label}」`);
      }
      return true;
    }
    case 'wfobingestmode': {
      const st = (ob.draft?.stages || []).find(s => s.id === ob.selectedId);
      if (st && st.phase_group === 'ingest') {
        st.ingest_mode = key === 'manual_only' ? 'manual_only' : 'hybrid';
        st.enabled = true;
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobappendprompt': {
      const st = (ob.draft?.stages || []).find(s => s.id === ob.selectedId);
      if (st && key) { st.prompt = st.prompt ? `${st.prompt}\n${key}` : key; renderWorkflowOnboardingOverlay(); }
      return true;
    }
    case 'wfobsetskillmode': {
      const st = (ob.draft?.stages || []).find(s => s.id === ob.selectedId);
      if (st && ['auto', 'pin', 'off'].includes(key)) {
        st.skill_mode = key;
        if (key === 'off') st.skills = [];
        if (ob.draft) ob.draft.template_id = '';
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobpinskill': {
      const st = (ob.draft?.stages || []).find(s => s.id === ob.selectedId);
      if (st && key) {
        st.skills = Array.isArray(st.skills) ? st.skills.slice() : [];
        const i = st.skills.indexOf(key);
        if (i >= 0) {
          st.skills.splice(i, 1);
          st.skill_mode = st.skills.length ? 'pin' : 'auto';
        } else if (st.skills.length >= 8) {
          toast('单节点最多固定挂载 8 个必用 Skill，其余将由引擎自动按需匹配');
          return true;
        } else {
          st.skills.push(key);
          st.skill_mode = 'pin';
        }
        if (ob.draft) ob.draft.template_id = '';
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobclearskills': {
      const st = (ob.draft?.stages || []).find(s => s.id === ob.selectedId);
      if (st) {
        st.skills = [];
        if (ob.draft) ob.draft.template_id = '';
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobtoggleskill': {
      const st = (ob.draft?.stages || []).find(s => s.id === ob.selectedId);
      if (st && key) {
        st.skills = Array.isArray(st.skills) ? st.skills.slice() : [];
        const i = st.skills.indexOf(key);
        if (i >= 0) st.skills.splice(i, 1);
        else if (st.skills.length >= 8) {
          toast('单节点最多固定挂载 8 个必用 Skill，其余将由引擎自动按需匹配');
          return true;
        } else {
          st.skills.push(key);
        }
        st.skill_mode = 'pin';
        if (ob.draft) ob.draft.template_id = '';
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobaddstage': {
      const d = ob.draft;
      if (d && d.stages.length < 12) {
        const nid = `custom_${Date.now().toString(36).slice(-4)}`;
        const insertAt = Math.max(1, d.stages.length - 1);
        const prevSt = d.stages[insertAt - 1];
        const nextSt = d.stages[insertAt];
        const ns = {
          id: nid,
          label: `自定义节点 ${d.stages.length + 1}`,
          phase_group: 'execute',
          optional: true,
          enabled: true,
          ingest_mode: 'hybrid',
          agent: 'auto',
          model_params: {},
          gate: 'auto',
          prompt: '自定义专业处理环节。',
          skill_mode: 'auto',
          skills: [],
          pos: { x: Math.round(((prevSt?.pos?.x || 200) + (nextSt?.pos?.x || 500)) / 2), y: 230 },
          custom: true,
        };
        d.stages.splice(insertAt, 0, ns);
        d.edges = Array.isArray(d.edges) ? d.edges : [];
        if (prevSt && nextSt) d.edges = d.edges.filter(e => !(e.from === prevSt.id && e.to === nextSt.id));
        if (prevSt) d.edges.push({ id: `e_${prevSt.id}_${nid}`, from: prevSt.id, to: nid });
        if (nextSt) d.edges.push({ id: `e_${nid}_${nextSt.id}`, from: nid, to: nextSt.id });
        d.template_id = '';
        ob.selectedId = nid;
        ob.inspectorOpen = true;
        ob.vpInited = false;
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobmovestage': {
      const [sid, dirStr] = String(key || '').split(':');
      const dir = Number(dirStr || 0);
      const d = ob.draft;
      const idx = d.stages.findIndex(s => s.id === sid);
      const next = idx + dir;
      if (idx >= 0 && next >= 0 && next < d.stages.length) {
        const [item] = d.stages.splice(idx, 1);
        d.stages.splice(next, 0, item);
        d.template_id = '';
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobdeletestage': {
      const d = ob.draft;
      if (d.stages.length <= 1) return true;
      const idx = d.stages.findIndex(s => s.id === key);
      if (idx >= 0) {
        d.stages.splice(idx, 1);
        d.edges = (d.edges || []).filter(e => e.from !== key && e.to !== key);
        d.template_id = '';
        ob.selectedId = d.stages[Math.max(0, idx - 1)]?.id || d.stages[0].id;
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobarchchip': {
      ob.architectPrompt = key || '';
      renderWorkflowOnboardingOverlay();
      const inp = document.getElementById('wfObArchInput');
      if (inp) {
        inp.focus();
        inp.setSelectionRange(inp.value.length, inp.value.length);
      }
      return true;
    }
    case 'wfobarchclear': { ob.architectPlan = null; renderWorkflowOnboardingOverlay(); return true; }
    case 'wfobarchrun': {
      const msg = String(ob.architectPrompt || '').trim();
      if (!msg) { toast('请先输入编排指令'); return true; }
      ob.architectBusy = true;
      renderWorkflowOnboardingOverlay();
      try {
        ob.architectPlan = await api('/api/workflow/hub/plan', { message: msg, draft_config: ob.draft });
      } catch (err) {
        toast(err?.message || '编排解析失败');
      } finally {
        ob.architectBusy = false;
        renderWorkflowOnboardingOverlay();
      }
      return true;
    }
    case 'wfobarchapply': {
      if (ob.architectPlan?.proposed_config) {
        ob.draft = _wfClone(ob.architectPlan.proposed_config);
        ob.architectPlan = null;
        ob.vpInited = false;
        if (ob.draft.stages?.length) ob.selectedId = ob.draft.stages[ob.draft.stages.length - 1].id;
        toast('✓ 已应用编排变更到沙盒画布');
      }
      renderWorkflowOnboardingOverlay();
      return true;
    }
    case 'wfobapplyandexit': {
      try {
        const res = await api('/api/workflow/hub/discover/apply', _wfObApplyPayloadFromState());
        if (res?.state) data = res.state;
        else {
          if (res?.workflow_hub) data.workflow_hub = res.workflow_hub;
          if (res?.providers) data.providers = res.providers;
        }
        workflowHubState.draft = null;
        workflowHubState.dirty = false;
        workflowHubState.vpInited = false;
        closeWorkflowOnboarding();
        page = (typeof isMobileViewport === 'function' && isMobileViewport()) ? 'mhome' : 'bot';
        render();
        toast('✓ 已应用所选引擎与默认配置，开始使用 Veeco');
      } catch (err) {
        toast(err?.message || '应用配置失败');
      }
      return true;
    }
    case 'wfobcomplete': {
      try {
        await api('/api/workflow/hub/discover/apply', _wfObApplyPayloadFromState());
        const res = await api('/api/onboarding', { completed: true, step: 2 });
        if (res?.state) data = res.state;
        workflowHubState.draft = null;
        workflowHubState.dirty = false;
        workflowHubState.vpInited = false;
        closeWorkflowOnboarding();
        page = (typeof isMobileViewport === 'function' && isMobileViewport()) ? 'mhome' : 'bot';
        render();
        toast('✓ 初始化完成，现在可以直接向 Vixi 交办任务');
      } catch (err) {
        toast(err?.message || '保存配置失败');
      }
      return true;
    }
    default:
      return false;
  }
}
