'use strict';

const onboardingUi = {
  step: 1,
  step1Tab: 'cli',
  selectedProvider: '',
  newConnectionDraft: null,
  draftPinnedModels: null,
  customCliModelAgent: '',
  customContextOpen: false,
  lastTestInfo: null,
  modelFormOpen: false,
  scanning: false,
  hasScanned: false,
  scanTimer: null,
  gateMode: false,
  gateReason: '',
  onGateReady: null,
  autoPrompted: false,
  onboardTab: 'scan',
  onboardCaps: ['code', 'analysis'],
  scanResult: null,
  scanBusy: false,
  checkAllBusy: false,
  checkingAgentIds: new Set(),
  deletingAgentIds: new Set(),
  deletedAgentIds: new Set(),
  repairingAgentId: '',
  onboardingKit: null,
  inferKeyword: '',
  inferBusy: false,
  inferResult: null,
  inferAdvOpen: false,
};

function getProvidersState() {
  return data?.providers || {
    active: '', selected: 'openai', items: [], model_agents: [], gateway_presets: [],
    cli_agents: [], custom_agents: [], enabled_model_agents: [], routing: null, any_ai_ready: false,
  };
}

function activeWizardProviderId() {
  if (onboardingUi.newConnectionDraft) return '__new__';
  const prov = getProvidersState();
  const items = Array.isArray(prov.items) ? prov.items : [];
  const sel = String(onboardingUi.selectedProvider || '').trim().toLowerCase();
  if (sel && items.some(x => x.id === sel)) return sel;
  if (prov.active && items.some(x => x.id === prov.active)) return prov.active;
  if (prov.selected && items.some(x => x.id === prov.selected)) return prov.selected;
  return items[0]?.id || 'openai';
}

function readProviderFormPayload(pid) {
  const draft = onboardingUi.newConnectionDraft;
  const lblEl = document.getElementById('standaloneConnLabel');
  const protoEl = document.getElementById('standaloneConnProtocol');
  const baseEl = document.getElementById('standaloneBaseUrl');
  const modelEl = document.getElementById('standaloneModelInput');
  const keyEl = document.getElementById('standaloneApiKey');
  const effortEl = document.getElementById('standaloneEffort');
  const ctxEl = document.getElementById('standaloneContext');
  const ctxCustomEl = document.getElementById('standaloneContextCustom');
  const speedEl = document.getElementById('standaloneSpeed');
  const maxTokEl = document.getElementById('standaloneMaxTokens');
  const tempEl = document.getElementById('standaloneTemperature');
  const topPEl = document.getElementById('standaloneTopP');
  const thinkEl = document.getElementById('standaloneThinkingBudget');
  const timeoutEl = document.getElementById('standaloneTimeoutSec');
  const authHdrEl = document.getElementById('standaloneAuthHeader');
  const extraHdrEl = document.getElementById('standaloneExtraHeaders');
  const extraBodyEl = document.getElementById('standaloneExtraBody');
  const keyOptEl = document.getElementById('standaloneKeyOptional');
  const useCuaEl = document.getElementById('standaloneUseCua');
  const priceInEl = document.getElementById('standalonePriceIn');
  const priceOutEl = document.getElementById('standalonePriceOut');
  const priceCacheEl = document.getElementById('standalonePriceCache');
  const resolvedId = pid || activeWizardProviderId();
  const payload = { enabled: true, worker_enabled: true };
  if (resolvedId === '__new__' && draft) {
    payload.create_custom = true;
    payload.slug = draft.slug || 'gateway';
    payload.label = String(lblEl?.value || draft.label || '自定义连接').trim();
    payload.protocol = String(protoEl?.value || draft.protocol || 'openai').trim().toLowerCase();
    payload.key_optional = keyOptEl ? Boolean(keyOptEl.checked) : Boolean(draft.key_optional);
  } else {
    payload.id = resolvedId;
    if (lblEl && String(lblEl.value || '').trim()) payload.label = String(lblEl.value).trim();
    if (protoEl && String(protoEl.value || '').trim()) payload.protocol = String(protoEl.value).trim().toLowerCase();
    if (keyOptEl) payload.key_optional = Boolean(keyOptEl.checked);
  }
  if (useCuaEl) payload.use_cua = Boolean(useCuaEl.checked);
  if (baseEl) payload.base_url = String(baseEl.value || '').trim();
  if (modelEl && String(modelEl.value || '').trim()) payload.model = String(modelEl.value || '').trim();
  if (keyEl && String(keyEl.value || '').trim()) payload.api_key = String(keyEl.value || '').trim();
  if (effortEl) payload.effort = String(effortEl.value || '').trim();
  if (ctxEl) {
    const rawCtxVal = String(ctxEl.value || '').trim();
    payload.context_window = rawCtxVal === '__custom__'
      ? String(ctxCustomEl?.value || '').trim().toLowerCase()
      : rawCtxVal;
  } else if (ctxCustomEl) {
    payload.context_window = String(ctxCustomEl.value || '').trim().toLowerCase();
  }
  if (speedEl) payload.speed = String(speedEl.value || '').trim();
  if (maxTokEl) payload.max_tokens = String(maxTokEl.value || '').trim();
  if (tempEl) payload.temperature = String(tempEl.value || '').trim();
  if (topPEl) payload.top_p = String(topPEl.value || '').trim();
  if (thinkEl) payload.thinking_budget = String(thinkEl.value || '').trim();
  if (timeoutEl) payload.timeout_sec = String(timeoutEl.value || '').trim();
  if (authHdrEl) payload.api_key_header = String(authHdrEl.value || '').trim();
  if (extraHdrEl) {
    const rawHdrs = String(extraHdrEl.value || '').trim();
    if (rawHdrs) {
      let parsedHdrs = null;
      try {
        parsedHdrs = JSON.parse(rawHdrs);
      } catch {
        throw new Error('Extra Headers JSON 格式无效');
      }
      if (!parsedHdrs || typeof parsedHdrs !== 'object' || Array.isArray(parsedHdrs)) {
        throw new Error('Extra Headers 须为 JSON 键值对象');
      }
      payload.extra_headers = parsedHdrs;
    } else {
      payload.extra_headers = {};
    }
  }
  if (extraBodyEl) {
    const rawBody = String(extraBodyEl.value || '').trim();
    if (rawBody) {
      let parsedBody = null;
      try {
        parsedBody = JSON.parse(rawBody);
      } catch {
        throw new Error('Extra Body JSON 格式无效');
      }
      if (!parsedBody || typeof parsedBody !== 'object' || Array.isArray(parsedBody)) {
        throw new Error('Extra Body 须为 JSON 键值对象');
      }
      payload.extra_body = parsedBody;
    } else {
      payload.extra_body = {};
    }
  }
  if (priceInEl || priceOutEl || priceCacheEl) {
    const pIn = String(priceInEl?.value || '').trim();
    const pOut = String(priceOutEl?.value || '').trim();
    const pCache = String(priceCacheEl?.value || '').trim();
    if (pIn !== '' || pOut !== '' || pCache !== '') {
      payload.pricing = {
        input: Number(pIn || 0),
        output: Number(pOut || 0),
        cache_read: Number(pCache || 0),
      };
    } else {
      payload.pricing = {};
    }
  }
  if (Array.isArray(onboardingUi.draftPinnedModels)) payload.pinned_models = onboardingUi.draftPinnedModels;
  return payload;
}

function routingAutoSummary() {
  const r = getProvidersState().routing || {};
  return {
    mode: r.mode === 'role' ? 'role' : 'auto',
    effective: Boolean(r.effective),
    briefPlan: r.brief_plan !== false,
    briefPlanEffective: Boolean(r.brief_plan_effective),
    summary: String(r.summary || '自动均衡调度'),
    shortBadge: String(r.short_badge || ''),
  };
}

function routingSlotPickerOptions(slotKey, currentVal, cliMap) {
  const activeAgents = Array.isArray(data?.agents) ? data.agents : [];
  const prov = getProvidersState();
  const provItems = Array.isArray(prov.items) ? prov.items : [];
  const customAgents = Array.isArray(prov.custom_agents) ? prov.custom_agents : [];
  const modelAgentsList = Array.isArray(prov.model_agents) && prov.model_agents.length
    ? prov.model_agents
    : provItems.filter(p => p && p.ready).map(p => ({
        agent_id: p.agent_id,
        label: p.label,
        model: p.model,
        worker_enabled: Boolean(p.worker_enabled),
        is_pinned: false,
      }));
  const labelMap = {
    antigravity: 'Antigravity',
    codex: 'Codex',
    claude: 'Claude Code',
    grokbot: 'Grok Bot',
  };
  const descMap = {
    antigravity: '适合统筹思考、视觉/桌面与复核',
    codex: '适合写代码、命令行与工作区交付',
    claude: '适合深度推理、长文档与代码协作',
    grokbot: '外部对话适配器',
  };
  const isAgentOn = id => (id === 'grokbot' ? activeAgents.includes('grokbot') : Boolean(cliMap[id]?.enabled));
  const customOpts = customAgents.filter(ca => ca && ca.status === 'active').map(ca => ({
    value: ca.id,
    label: ca.name,
    shortLabel: ca.name,
    badge: ca.enabled ? '自定义 CLI' : '未开启',
    dot: ca.enabled ? 'ok' : 'off',
    desc: ca.description || `命令：${ca.command}`,
    selected: currentVal === ca.id,
  }));
  const modelOpts = modelAgentsList.map(p => ({
    value: p.agent_id,
    label: p.is_pinned ? p.label : `${p.label} (${p.model})`,
    shortLabel: p.is_pinned ? p.model : p.label,
    badge: p.worker_enabled ? (p.is_pinned ? '多模型胶囊' : '已启用') : '选中即启用',
    dot: p.worker_enabled ? 'ok' : 'accent',
    desc: `独立模型 · ${p.model}`,
    selected: currentVal === p.agent_id,
  }));
  if (slotKey === 'executor_fallback') {
    return [
      { value: 'auto', label: '自动顺延可用 Agent', shortLabel: '自动顺延', badge: '推荐', badgeTone: 'accent', icon: 'spark', selected: currentVal === 'auto' },
      { value: 'none', label: '不启用备选', shortLabel: '无备选', badge: '仅主执行', dot: 'muted', selected: currentVal === 'none' },
      ...['claude', 'codex', 'antigravity', 'grokbot'].map(id => {
        const on = isAgentOn(id);
        return {
          value: id,
          label: labelMap[id] || id,
          shortLabel: labelMap[id] || id,
          badge: on ? '已启用' : '未开启',
          dot: on ? 'ok' : 'off',
          desc: descMap[id] || '',
          selected: currentVal === id,
        };
      }),
      ...customOpts,
      ...modelOpts,
    ];
  }
  return [
    { value: 'auto', label: '自动调度（按系统推荐）', shortLabel: '自动', badge: '系统兜底', icon: 'spark', selected: currentVal === 'auto' },
    ...['antigravity', 'codex', 'claude', 'grokbot'].map(id => {
      const on = isAgentOn(id);
      return {
        value: id,
        label: labelMap[id] || id,
        shortLabel: labelMap[id] || id,
        badge: on ? '已启用' : '未开启',
        dot: on ? 'ok' : 'off',
        desc: descMap[id] || '',
        selected: currentVal === id,
      };
    }),
    ...customOpts,
    ...modelOpts,
  ];
}

const _routingCanvasState = {
  armedAgent: '',
  simText: '',
  simResult: null,
  simBusy: false,
  lanesOpen: false,
  advOpen: false,
  fullscreen: false,
  selectedStageId: '',
  inlineEditOpen: false,
  editingProfileId: '',
  creatingProfile: false,
  profileNameDraft: '',
  profileKind: 'pipeline',
  composeMode: 'route',
  composeItems: [],
};
if (typeof window !== 'undefined') window._routingUiState = _routingCanvasState;

const _routingProfileModalState = {
  editingId: '',
  name: '',
  kind: 'orchestrator',
  strategy: 'balanced',
  nlPreference: '',
  briefPlan: true,
  orchestrator: 'auto',
  orchestratorParams: {},
  executor: 'auto',
  executorParams: {},
  executorFallback: 'auto',
  executorFallbackParams: {},
  stages: [],
  editingStageId: '',
  advOpen: false,
  composeMode: 'route',
  composeItems: [],
  applyTarget: null,
  lastPresetKey: '',
};
if (typeof window !== 'undefined') window._routingProfileModalState = _routingProfileModalState;

function _defaultRoutingModalStages() {
  return [
    { id: 'planner', name: '任务拆解', role: 'plan', role_label: '思考', duty: '', agent: 'auto', model_params: {} },
    { id: 'executor', name: '任务执行', role: 'execute', role_label: '执行', duty: '', agent: 'auto', model_params: {} },
    { id: 'reviewer', name: '自动验收', role: 'review', role_label: '验收', duty: '', agent: 'auto', model_params: {} },
  ];
}

function _buildRoutingProfilePreset(presetKey) {
  const prov = getProvidersState();
  const clis = Array.isArray(prov.cli_agents) ? prov.cli_agents : [];
  const enabledSet = new Set(clis.filter(c => c && c.enabled).map(c => c.id));
  const pickEnabled = (preferred) => {
    for (const id of preferred) {
      if (enabledSet.has(id)) return id;
    }
    return 'auto';
  };
  if (presetKey === 'code_delivery') {
    return {
      key: 'code_delivery',
      name: '代码深度交付',
      kind: 'pipeline',
      strategy: 'quality',
      nlPreference: '',
      briefPlan: true,
      executorFallback: 'auto',
      executorFallbackParams: {},
      stages: [
        { id: 'planner', name: '任务拆解', role: 'plan', role_label: '思考', duty: '', agent: pickEnabled(['antigravity', 'claude']), model_params: {} },
        { id: 'executor', name: '代码实现', role: 'execute', role_label: '执行', duty: '', agent: pickEnabled(['codex', 'claude']), model_params: {} },
        { id: 'reviewer', name: '质量验收', role: 'review', role_label: '验收', duty: '', agent: pickEnabled(['claude', 'antigravity']), model_params: {} },
      ],
    };
  }
  if (presetKey === 'research_writing') {
    return {
      key: 'research_writing',
      name: '调研与方案写作',
      kind: 'auto',
      strategy: 'quality',
      nlPreference: '方案调研与长文写作优先 Claude，资料检索与整理自动择优',
      briefPlan: true,
      executorFallback: 'auto',
      executorFallbackParams: {},
      stages: _defaultRoutingModalStages(),
    };
  }
  if (presetKey === 'quick_qa') {
    return {
      key: 'quick_qa',
      name: '极速问答',
      kind: 'auto',
      strategy: 'fast',
      nlPreference: '简单问题直接用最快模型直出，不做多余拆解',
      briefPlan: false,
      executorFallback: 'auto',
      executorFallbackParams: {},
      stages: _defaultRoutingModalStages(),
    };
  }
  return null;
}

function applyRoutingProfileModalPreset(presetKey) {
  const preset = _buildRoutingProfilePreset(presetKey);
  if (!preset) return;
  const st = _routingProfileModalState;
  const prevPresetName = st.lastPresetKey ? (_buildRoutingProfilePreset(st.lastPresetKey)?.name || '') : '';
  if (!st.name || st.name === prevPresetName) {
    st.name = preset.name;
  }
  st.kind = preset.kind;
  st.strategy = preset.strategy;
  st.nlPreference = preset.nlPreference;
  st.briefPlan = preset.briefPlan;
  st.executorFallback = preset.executorFallback;
  st.executorFallbackParams = {};
  st.stages = preset.stages.map(s => ({ ...s, model_params: { ...(s.model_params || {}) } }));
  st.editingStageId = '';
  st.lastPresetKey = preset.key;
  renderRoutingProfileModalBody();
}

function openRoutingProfileModal(opts = {}) {
  const r = getProvidersState().routing || {};
  const profiles = Array.isArray(r.profiles) ? r.profiles : [];
  const existing = opts.profileId ? profiles.find(p => p && p.id === opts.profileId) : null;
  const st = _routingProfileModalState;
  st.applyTarget = opts.applyTarget || null;
  st.editingStageId = '';
  st.advOpen = false;
  st.lastPresetKey = '';

  if (existing) {
    st.editingId = existing.id;
    st.name = existing.name || '';
    st.kind = ['orchestrator', 'composite', 'auto', 'pipeline'].includes(existing.kind)
      ? existing.kind
      : (existing.mode === 'auto' ? 'auto' : 'pipeline');
    st.strategy = ['quality', 'balanced', 'fast'].includes(existing.strategy) ? existing.strategy : 'balanced';
    st.nlPreference = existing.nl_preference || '';
    st.briefPlan = existing.brief_plan !== false;
    st.orchestrator = existing.orchestrator || existing.planner || 'auto';
    st.orchestratorParams = { ...(existing.orchestrator_params || {}) };
    st.executor = existing.executor || 'auto';
    st.executorParams = { ...(existing.executor_params || {}) };
    st.executorFallback = existing.executor_fallback || 'auto';
    st.executorFallbackParams = { ...(existing.executor_fallback_params || {}) };
    st.stages = Array.isArray(existing.stages) && existing.stages.length
      ? existing.stages.map(s => ({ ...s, model_params: { ...(s.model_params || {}) } }))
      : _defaultRoutingModalStages();
    st.composeMode = existing.compose_mode === 'chain' ? 'chain' : 'route';
    st.composeItems = Array.isArray(existing.compose_items) ? existing.compose_items.map(it => ({ ...it })) : [];
  } else {
    st.editingId = '';
    st.name = '';
    const requestedKind = opts.kind || 'orchestrator';
    st.kind = ['orchestrator', 'pipeline', 'auto', 'composite'].includes(requestedKind) ? requestedKind : 'orchestrator';
    st.strategy = 'balanced';
    st.nlPreference = '';
    st.briefPlan = true;
    st.orchestrator = 'auto';
    st.orchestratorParams = {};
    st.executor = 'auto';
    st.executorParams = {};
    st.executorFallback = 'auto';
    st.executorFallbackParams = {};
    st.stages = _defaultRoutingModalStages();
    st.composeMode = 'route';
    st.composeItems = st.kind === 'composite'
      ? profiles.slice(0, 2).map((p, i) => ({ profile_id: p.id, domain: i === 0 ? 'code' : 'any', condition: '', label: '' }))
      : [];
    if (opts.preset) {
      const preset = _buildRoutingProfilePreset(opts.preset);
      if (preset) {
        st.name = preset.name;
        st.kind = preset.kind;
        st.strategy = preset.strategy;
        st.nlPreference = preset.nlPreference;
        st.briefPlan = preset.briefPlan;
        st.stages = preset.stages.map(s => ({ ...s, model_params: { ...(s.model_params || {}) } }));
        st.lastPresetKey = preset.key;
      }
    }
  }

  const title = existing ? '编辑自定义调度策略' : '新建自定义调度策略';
  show(title, '<div id="routingProfileModalBody"></div>');
  modal.classList.add('routing-profile-modal');
  renderRoutingProfileModalBody();
  document.getElementById('routingProfileName')?.focus({ preventScroll: true });
}

function renderRoutingProfileModalBody() {
  const wrap = document.getElementById('routingProfileModalBody');
  if (!wrap) return;
  const st = _routingProfileModalState;
  const r = getProvidersState().routing || {};
  const otherProfiles = (Array.isArray(r.profiles) ? r.profiles : []).filter(p => p && p.id !== st.editingId);
  const canComposite = otherProfiles.length >= 1 || st.kind === 'composite';
  const pickerFn = typeof richPicker === 'function' ? richPicker : null;
  const stages = Array.isArray(st.stages) && st.stages.length ? st.stages : _defaultRoutingModalStages();
  if (!st.stages.length) st.stages = stages;

  const presetsHtml = (!st.editingId && st.kind !== 'composite')
    ? `<div class="rpm-presets">
        <span class="rpm-presets-lbl">快速套用</span>
        <div class="rpm-presets-row">
          <button type="button" class="rc-preset-btn ${st.lastPresetKey === 'code_delivery' ? 'is-saved' : ''}" data-cmd="rpmapplypreset" data-key="code_delivery">代码交付</button>
          <button type="button" class="rc-preset-btn ${st.lastPresetKey === 'research_writing' ? 'is-saved' : ''}" data-cmd="rpmapplypreset" data-key="research_writing">调研与写作</button>
          <button type="button" class="rc-preset-btn ${st.lastPresetKey === 'quick_qa' ? 'is-saved' : ''}" data-cmd="rpmapplypreset" data-key="quick_qa">极速问答</button>
        </div>
      </div>`
    : '';

  const modeSegHtml = `<div class="rpm-field">
      <span class="rpm-lbl">调度方式</span>
      <div class="lw-mode-seg rpm-mode-seg" role="group" aria-label="调度方式">
        <button type="button" class="lw-mode-seg-btn ${st.kind === 'orchestrator' ? 'is-active' : ''}" data-cmd="rpmsetkind" data-key="orchestrator" aria-pressed="${st.kind === 'orchestrator'}">统筹 + 执行</button>
        <button type="button" class="lw-mode-seg-btn ${st.kind === 'pipeline' ? 'is-active' : ''}" data-cmd="rpmsetkind" data-key="pipeline" aria-pressed="${st.kind === 'pipeline'}">多环节分工</button>
        <button type="button" class="lw-mode-seg-btn ${st.kind === 'auto' ? 'is-active' : ''}" data-cmd="rpmsetkind" data-key="auto" aria-pressed="${st.kind === 'auto'}">一句话规则</button>
        ${canComposite ? `<button type="button" class="lw-mode-seg-btn ${st.kind === 'composite' ? 'is-active' : ''}" data-cmd="rpmsetkind" data-key="composite" aria-pressed="${st.kind === 'composite'}">多策略组合</button>` : ''}
      </div>
    </div>`;

  let bodyHtml = '';
  if (st.kind === 'orchestrator') {
    const orchPickerHtml = typeof renderExecCascadePicker === 'function'
      ? renderExecCascadePicker({
          id: 'rpmOrchPicker',
          name: 'orchestrator',
          scope: 'profile-modal-orch',
          routingSlot: 'orchestrator',
          agentId: st.orchestrator || 'auto',
          modelParams: st.orchestratorParams || {},
          hideCustomRouting: true,
          includeAuto: true,
          allowOfflineCli: true,
          title: '统筹引擎 (Orchestrator)',
          ariaLabel: '统筹引擎',
          align: 'right',
          extraClass: 'select-pill-form',
          btnClass: 'ap-form-picker-btn',
        })
      : '';
    const execPickerHtml = typeof renderExecCascadePicker === 'function'
      ? renderExecCascadePicker({
          id: 'rpmExecPicker',
          name: 'executor',
          scope: 'profile-modal-exec',
          routingSlot: 'executor',
          agentId: st.executor || 'auto',
          modelParams: st.executorParams || {},
          hideCustomRouting: true,
          includeAuto: true,
          allowOfflineCli: true,
          title: '执行引擎 (Executor)',
          ariaLabel: '执行引擎',
          align: 'right',
          extraClass: 'select-pill-form',
          btnClass: 'ap-form-picker-btn',
        })
      : '';
    const fbPickerHtml = typeof renderExecCascadePicker === 'function'
      ? renderExecCascadePicker({
          id: 'rpmFallbackPicker',
          name: 'executor_fallback',
          scope: 'profile-modal-fallback',
          routingSlot: 'executor_fallback',
          agentId: st.executorFallback || 'auto',
          modelParams: st.executorFallbackParams || {},
          hideCustomRouting: true,
          includeAuto: true,
          includeNone: true,
          allowOfflineCli: true,
          title: '执行备选顺延',
          ariaLabel: '执行备选顺延',
          align: 'right',
          extraClass: 'is-block select-pill-form',
          btnClass: 'ap-form-picker-btn',
        })
      : '';
    bodyHtml = `<div class="rpm-orch-card">
        <div class="rpm-orch-row">
          <div class="rpm-orch-copy">
            <strong>统筹引擎（Orchestrator）</strong>
            <small>负责规划方案、做关键决策并验收结果。建议选推理能力强的引擎。</small>
          </div>
          <div class="rpm-orch-ctrl">${orchPickerHtml}</div>
        </div>
        <div class="rpm-orch-row">
          <div class="rpm-orch-copy">
            <strong>执行引擎（Executor）</strong>
            <small>负责检索、改代码、跑工具与测试。可选更快或更省成本的引擎。</small>
          </div>
          <div class="rpm-orch-ctrl">${execPickerHtml}</div>
        </div>
      </div>
      <details class="rpm-adv-fold" id="rpmAdvFold" ${st.advOpen ? 'open' : ''}>
        <summary><span>更多选项</span><small>备选顺延 · 短任务先规划</small></summary>
        <div class="rpm-adv-body">
          <div class="rpm-adv-row">
            <div class="rpm-adv-copy">
              <strong>执行备选顺延</strong>
              <small>主执行离线或忙时自动接力</small>
            </div>
            <div class="rpm-adv-ctrl">${fbPickerHtml}</div>
          </div>
          <div class="rpm-adv-row">
            <div class="rpm-adv-copy">
              <strong>短任务也先走统筹规划</strong>
              <small>关闭后，简单提问直接交给执行引擎直出</small>
            </div>
            <button type="button" role="switch" aria-checked="${st.briefPlan ? 'true' : 'false'}" aria-label="短任务也先走统筹规划" class="ap-switch ${st.briefPlan ? 'is-on' : ''}" data-cmd="rpmtogglebriefplan"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
          </div>
        </div>
      </details>`;
  } else if (st.kind === 'pipeline') {
    const roleChoices = [
      ['plan', '思考'],
      ['execute', '执行'],
      ['review', '验收'],
    ];
    const stageRowsHtml = stages.map((sc, idx) => {
      const roleInfo = ROUTING_ROLE_META[sc.role] || ROUTING_ROLE_META.execute;
      const isEditingStage = st.editingStageId === sc.id;
      const pickerHtml = typeof renderExecCascadePicker === 'function'
        ? renderExecCascadePicker({
            id: `rpmStagePicker_${sc.id}`,
            name: 'agent',
            scope: 'profile-modal-stage',
            routingSlot: sc.id,
            agentId: sc.agent || 'auto',
            modelParams: sc.model_params || {},
            hideCustomRouting: true,
            includeAuto: true,
            allowOfflineCli: true,
            title: sc.name,
            ariaLabel: sc.name,
            align: 'right',
            extraClass: 'is-block select-pill-form',
            btnClass: 'ap-form-picker-btn',
          })
        : '';
      const subEditHtml = isEditingStage
        ? `<div class="rpm-stage-sub">
            <div class="rpm-stage-sub-grid">
              <label class="rpm-sub-field">
                <span>环节名称</span>
                <input id="rpmStageName_${esc(sc.id)}" type="text" maxlength="24" value="${esc(sc.name || '')}" data-rpm-stage-id="${esc(sc.id)}" data-rpm-stage-field="name" placeholder="如：安全审查">
              </label>
              <div class="rpm-sub-field">
                <span>类型</span>
                <div class="rc-role-seg" role="group" aria-label="环节类型">
                  ${roleChoices.map(([rk, rlbl]) => `<button type="button" class="rc-role-opt ${sc.role === rk ? 'is-active' : ''}" data-cmd="rpmsetstagerole" data-key="${esc(sc.id)}:${rk}">${esc(rlbl)}</button>`).join('')}
                </div>
              </div>
            </div>
            <label class="rpm-sub-field">
              <span>职责说明（可选）</span>
              <input id="rpmStageDuty_${esc(sc.id)}" type="text" maxlength="160" value="${esc(sc.duty || '')}" data-rpm-stage-id="${esc(sc.id)}" data-rpm-stage-field="duty" placeholder="如：重点检查边界用例与权限安全">
            </label>
          </div>`
        : '';
      return `<div class="rpm-stage-item ${isEditingStage ? 'is-editing' : ''}">
        <div class="rpm-stage-row">
          <div class="rpm-stage-lead">
            <span class="rc-step-badge">${idx + 1}</span>
            <strong class="truncate">${esc(sc.name || roleInfo.label)}</strong>
            <span class="rc-role-tag">${esc(sc.role_label || roleInfo.label)}</span>
          </div>
          <div class="rpm-stage-picker">${pickerHtml}</div>
          <div class="rpm-stage-acts">
            <button type="button" class="icon-btn-xs" data-cmd="rpmtogglestageedit" data-key="${esc(sc.id)}" title="${isEditingStage ? '收起环节编辑' : '修改环节名称或职责'}">${ICONS.compose}</button>
            ${stages.length > 1 ? `<button type="button" class="icon-btn-xs" data-cmd="rpmremovestage" data-key="${esc(sc.id)}" title="移除此环节">×</button>` : ''}
          </div>
        </div>
        ${subEditHtml}
      </div>`;
    }).join('');

    const fbPickerHtml = typeof renderExecCascadePicker === 'function'
      ? renderExecCascadePicker({
          id: 'rpmFallbackPicker',
          name: 'executor_fallback',
          scope: 'profile-modal-fallback',
          routingSlot: 'executor_fallback',
          agentId: st.executorFallback || 'auto',
          modelParams: st.executorFallbackParams || {},
          hideCustomRouting: true,
          includeAuto: true,
          includeNone: true,
          allowOfflineCli: true,
          title: '执行备选顺延',
          ariaLabel: '执行备选顺延',
          align: 'right',
          extraClass: 'is-block select-pill-form',
          btnClass: 'ap-form-picker-btn',
        })
      : '';

    bodyHtml = `<div class="rpm-field">
        <div class="rpm-lbl-row">
          <span class="rpm-lbl">各环节交给谁</span>
          ${stages.length < 8 ? `<button type="button" class="btn-sm btn-ghost" data-cmd="rpmaddstage">+ 添加环节</button>` : ''}
        </div>
        <div class="rpm-stage-list">${stageRowsHtml}</div>
      </div>
      <details class="rpm-adv-fold" id="rpmAdvFold" ${st.advOpen ? 'open' : ''}>
        <summary><span>更多选项</span><small>备选顺延 · 短任务先规划</small></summary>
        <div class="rpm-adv-body">
          <div class="rpm-adv-row">
            <div class="rpm-adv-copy">
              <strong>执行备选顺延</strong>
              <small>主执行离线或忙时自动接力</small>
            </div>
            <div class="rpm-adv-ctrl">${fbPickerHtml}</div>
          </div>
          <div class="rpm-adv-row">
            <div class="rpm-adv-copy">
              <strong>短任务也先走思考规划</strong>
              <small>关闭后，简单提问直接跳过拆解环节</small>
            </div>
            <button type="button" role="switch" aria-checked="${st.briefPlan ? 'true' : 'false'}" aria-label="短任务也先走思考规划" class="ap-switch ${st.briefPlan ? 'is-on' : ''}" data-cmd="rpmtogglebriefplan"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
          </div>
        </div>
      </details>`;
  } else if (st.kind === 'auto') {
    const tiers = [
      ['balanced', '均衡', '推荐', '自动权衡质量与速度'],
      ['quality', '质量优先', '', '优先强模型与完整拆解'],
      ['fast', '极速省钱', '', '短问直出，优先轻量快模型'],
    ];
    bodyHtml = `<div class="rpm-field">
        <span class="rpm-lbl">优先倾向</span>
        <div class="rc-strategy-row rpm-tier-row" role="group" aria-label="智能调度档位">
          ${tiers.map(([k, lbl, rec, tip]) => `<button type="button" class="rc-strat-pill ${st.strategy === k ? 'is-active' : ''}" data-cmd="rpmsetstrategy" data-key="${k}" aria-pressed="${st.strategy === k}">
            <strong><span>${esc(lbl)}${rec ? `<span class="rc-strat-rec">${esc(rec)}</span>` : ''}</span></strong>
            <small>${esc(tip)}</small>
          </button>`).join('')}
        </div>
      </div>
      <label class="rpm-field">
        <span class="rpm-lbl">一句话规则（可选）</span>
        <textarea id="rpmNlPref" rows="2" placeholder="例：改代码优先 Codex，写方案用 Claude，简单问答用 DeepSeek">${esc(st.nlPreference || '')}</textarea>
      </label>`;
  } else {
    const compMode = st.composeMode === 'chain' ? 'chain' : 'route';
    const items = Array.isArray(st.composeItems) ? st.composeItems : [];
    const domOpts = [
      ['any', '通用兜底'],
      ['code', '代码与研发'],
      ['analysis', '方案与长文'],
      ['browser', '桌面与浏览器'],
      ['vision', '多模态读图'],
      ['quick', '短问直出'],
    ];
    const profOpts = otherProfiles.map(p => ({ value: p.id, label: p.name }));
    const rowsHtml = items.map((ci, idx) => {
      const selProfOpts = profOpts.map(o => ({ ...o, selected: o.value === ci.profile_id }));
      const selDomOpts = domOpts.map(([v, l]) => ({ value: v, label: l, selected: v === (ci.domain || 'any') }));
      return `<div class="rc-compose-row">
        <span class="rc-compose-idx">${idx + 1}</span>
        <div class="rc-compose-col is-prof">${pickerFn ? pickerFn({
          id: `rpmCompProf_${idx}`,
          title: '选择子策略',
          ariaLabel: '选择子策略',
          layout: 'compact',
          extraClass: 'is-block select-pill-form',
          btnClass: 'ap-form-picker-btn',
          options: selProfOpts,
        }) : ''}</div>
        ${compMode === 'route' ? `<div class="rc-compose-col is-dom">${pickerFn ? pickerFn({
          id: `rpmCompDom_${idx}`,
          title: '命中场景',
          ariaLabel: '命中场景',
          layout: 'compact',
          extraClass: 'is-block select-pill-form',
          btnClass: 'ap-form-picker-btn',
          options: selDomOpts,
        }) : ''}</div>
        <input id="rpmCompCond_${idx}" class="rc-compose-cond" type="text" value="${esc(ci.condition || '')}" placeholder="关键词（可选）">` : ''}
        <div class="rc-compose-row-acts">
          <button type="button" class="icon-btn-xs" data-cmd="rpmmovecompose" data-key="${idx}:-1" ${idx === 0 ? 'disabled' : ''} title="上移">↑</button>
          <button type="button" class="icon-btn-xs" data-cmd="rpmmovecompose" data-key="${idx}:1" ${idx === items.length - 1 ? 'disabled' : ''} title="下移">↓</button>
          <button type="button" class="icon-btn-xs" data-cmd="rpmrmcompose" data-key="${idx}" title="移除">×</button>
        </div>
      </div>`;
    }).join('');
    bodyHtml = `<div class="rpm-field">
        <div class="rc-compose-head">
          <div class="lw-mode-seg" role="group" aria-label="组合方式">
            <button type="button" class="lw-mode-seg-btn ${compMode === 'route' ? 'is-active' : ''}" data-cmd="rpmsetcomposemode" data-key="route">按场景分发</button>
            <button type="button" class="lw-mode-seg-btn ${compMode === 'chain' ? 'is-active' : ''}" data-cmd="rpmsetcomposemode" data-key="chain">顺序串联</button>
          </div>
          <button type="button" class="btn-sm" data-cmd="rpmaddcompose" ${(!otherProfiles.length || items.length >= 8) ? 'disabled' : ''}>+ 添加子策略</button>
        </div>
        <div class="rc-compose-list">${rowsHtml || '<div class="hint">点击「+ 添加子策略」编排已有策略</div>'}</div>
      </div>`;
  }

  const saveLabel = st.applyTarget ? '保存并使用' : (st.editingId ? '保存修改' : '保存策略');
  wrap.innerHTML = `<div class="rpm-wrap">
    ${presetsHtml}
    <label class="rpm-field">
      <span class="rpm-lbl">策略名称</span>
      <input id="routingProfileName" type="text" maxlength="36" value="${esc(st.name || '')}" placeholder="如：代码深度交付、周报写作" autofocus>
    </label>
    ${modeSegHtml}
    ${bodyHtml}
    <div class="rpm-foot">
      <div class="rpm-foot-left">
        ${st.editingId ? `<button type="button" class="btn-sm btn-danger-ghost" data-cmd="deleteroutingprofile" data-key="${esc(st.editingId)}">删除策略</button>` : ''}
      </div>
      <div class="rpm-foot-right">
        <button type="button" class="btn-sm subtle" data-cmd="closemodal">取消</button>
        <button type="button" class="btn-sm primary" data-cmd="saveroutingprofilemodal">${esc(saveLabel)}</button>
      </div>
    </div>
  </div>`;
  if (typeof syncAllApPickers === 'function') syncAllApPickers(modal);
}

const ROUTING_STAGE_PRESETS = [
  { key: 'research', name: '需求调研', role: 'plan', duty: '梳理背景资料、约束边界与参考样本，形成清晰判断依据' },
  { key: 'architect', name: '方案设计', role: 'plan', duty: '制定可执行架构方案、任务拆解与关键风险预案' },
  { key: 'implement', name: '代码实现', role: 'execute', duty: '编写代码、运行单测与检查产物，确保功能完整落地' },
  { key: 'write', name: '撰稿与整理', role: 'execute', duty: '结合上下文与素材输出结构化方案、周报或交付文档' },
  { key: 'sec_review', name: '安全与质量审查', role: 'review', duty: '从第三方视角核查边界漏洞、遗漏用例与数据一致性' },
  { key: 'final_verify', name: '终审验收', role: 'review', duty: '对照原始需求与交付物逐项复核并决定是否放行' },
];

const ROUTING_ROLE_META = {
  plan: { label: '思考', fullLabel: '思考 / 规划', desc: '负责调研、方案设计、前置拆解' },
  execute: { label: '执行', fullLabel: '执行 / 交付', desc: '负责写代码、跑工具、生成主交付' },
  review: { label: '验收', fullLabel: '验收 / 复核', desc: '负责独立核验交付是否满足要求' },
};

function _routingChipIcon(aid) {
  if (aid === 'auto') return (typeof ICONS !== 'undefined' && ICONS.spark) ? ICONS.spark : '';
  if (String(aid).startsWith('cli:')) {
    return typeof cliIcon === 'function' ? cliIcon(aid.slice(4)) : ((typeof ICONS !== 'undefined' && ICONS.terminal) ? ICONS.terminal : '');
  }
  if (typeof vendorIconHtml === 'function') {
    let slug = String(aid).startsWith('model:') ? String(aid).slice(6).split(':')[0] : String(aid);
    if (slug.startsWith('conn_')) slug = 'custom';
    return vendorIconHtml(slug === 'anthropic' ? 'claude' : slug);
  }
  return '';
}

function _routingRoleMeta(r) {
  const prov = getProvidersState();
  const clis = Array.isArray(prov.cli_agents) ? prov.cli_agents : [];
  const cliMap = Object.fromEntries(clis.map(c => [c.id, c]));
  const provItems = Array.isArray(prov.items) ? prov.items : [];
  const readyModels = provItems.filter(p => p && p.ready);
  const modelAgentsList = Array.isArray(prov.model_agents) && prov.model_agents.length
    ? prov.model_agents
    : readyModels.map(m => ({ agent_id: m.agent_id, label: m.label, model: m.model, worker_enabled: Boolean(m.worker_enabled), is_pinned: false }));
  const customAgents = Array.isArray(prov.custom_agents) ? prov.custom_agents.filter(a => a && a.status === 'active') : [];
  const activeAgents = Array.isArray(data?.agents) ? data.agents : [];
  const roleLabel = {
    auto: '自动调度',
    none: '不启用备选',
    antigravity: 'Antigravity',
    codex: 'Codex',
    claude: 'Claude Code',
    grokbot: 'Grok Bot',
    ...Object.fromEntries(customAgents.map(ca => [ca.id, ca.name])),
    ...Object.fromEntries(modelAgentsList.map(m => [m.agent_id, m.is_pinned ? `${m.model}` : `${m.label}`])),
    ...(typeof names === 'object' ? names : {}),
  };
  const stages = Array.isArray(r.stages) && r.stages.length
    ? r.stages.map(s => ({ ...s }))
    : [
        { id: 'planner', name: '思考 / 规划', role: 'plan', role_label: '思考', duty: '调研上下文、拆解方案与前置风险点', agent: r.planner || 'auto' },
        { id: 'executor', name: '执行 / 交付', role: 'execute', role_label: '执行', duty: '写代码、跑命令、操作工具与生成交付物', agent: r.executor || 'auto' },
        { id: 'reviewer', name: '验收 / 复核', role: 'review', role_label: '验收', duty: '独立核验交付结果与验收标准是否达标', agent: r.reviewer || 'auto' },
      ];
  return { cliMap, readyModels, customAgents, activeAgents, roleLabel, stages };
}

function _renderRoutingSimBarHtml(sim, inputId, opts = {}) {
  const compact = Boolean(opts && opts.compact);
  const simSamples = [
    '帮我改下登录接口并跑单元测试',
    '打开飞书网页抓取未读待办',
    '总结 Q4 客户续费复盘报告',
    '简单问答：解释下 SSE 和 WebSocket 区别',
  ];
  const simResHtml = sim ? `<div class="rc-sim-result" role="status">
      <span class="pill-status pill-run">${esc(sim.domain_label)} · ${esc(sim.flow)}</span>
      <div class="rc-sim-steps">
        ${(sim.steps || []).map((st, idx) => `${idx > 0 ? '<span class="rc-sim-sep" aria-hidden="true">→</span>' : ''}<span class="rc-sim-step"><b>${esc(st.phase)}</b><em>${esc(st.label)}</em></span>`).join('')}
      </div>
      <small class="hint">${esc(sim.steps?.[0]?.reason || sim.summary || '')}</small>
    </div>` : '';

  if (compact) {
    return `<div class="rc-sim-bar is-compact">
      <div class="rc-sim-input-row">
        <span class="rc-sim-lbl">试跑</span>
        <input id="${inputId}" type="text" value="${esc(_routingCanvasState.simText || '')}" placeholder="输入一句模拟任务，预览将派给哪个 Agent…">
        <button type="button" class="btn-sm rc-sim-go-btn" data-cmd="simulaterouting" ${_routingCanvasState.simBusy ? 'disabled' : ''}>${_routingCanvasState.simBusy ? '推演中…' : '试跑'}</button>
      </div>
      ${simResHtml}
    </div>`;
  }

  return `<div class="rc-sim-bar">
    <div class="rc-sim-head">
      <strong>调度试跑模拟器</strong>
      <div class="rc-sim-samples">
        ${simSamples.map(s => `<button type="button" class="rc-sim-sample" data-cmd="simulaterouting" data-key="${esc(s)}">${esc(s.slice(0, 10))}${s.length > 10 ? '…' : ''}</button>`).join('')}
      </div>
    </div>
    <div class="rc-sim-input-row">
      <input id="${inputId}" type="text" value="${esc(_routingCanvasState.simText || '')}" placeholder="输入一句模拟交办，实时预览画布命中哪个 Agent / 模型…">
      <button type="button" class="btn-sm" data-cmd="simulaterouting" ${_routingCanvasState.simBusy ? 'disabled' : ''}>${_routingCanvasState.simBusy ? '推演中…' : '试跑'}</button>
    </div>
    ${simResHtml}
  </div>`;
}

function _renderRoutingStageInspectorHtml(stage, stageIdx, totalStages, cliMap, isFs) {
  if (!stage) {
    return `<div class="rc-stage-inspector is-empty">
      <div class="rc-inspector-empty">点击画布中任意环节节点，可自由修改环节名称、自定义职能标签、底层执行模式、工作职责提示词及指派引擎。</div>
    </div>`;
  }
  const pickerFn = typeof richPicker === 'function' ? richPicker : null;
  const nameId = isFs ? 'rcFsStageNameInput' : 'rcStageNameInput';
  const roleLblId = isFs ? 'rcFsStageRoleLabelInput' : 'rcStageRoleLabelInput';
  const dutyId = isFs ? 'rcFsStageDutyInput' : 'rcStageDutyInput';
  const agentId = isFs ? 'routingFsInspectorAgent' : 'routingInspectorAgent';
  const roleChoices = [
    ['plan', '思考规划', '只读调研上下文与拆解方案'],
    ['execute', '执行落地', '可写文件、调工具与生成交付'],
    ['review', '验收复核', '独立核验结果并可打回返工'],
  ];
  const customRoles = Array.isArray(getProvidersState().routing?.custom_roles) ? getProvidersState().routing.custom_roles : [];
  const defaultRoleLbl = (ROUTING_ROLE_META[stage.role] || ROUTING_ROLE_META.execute).label;
  return `<div class="rc-stage-inspector" data-rc-inspector-id="${esc(stage.id)}">
    <div class="rc-inspector-head">
      <div>
        <span class="rc-step-badge">${stageIdx + 1}</span>
        <strong>环节设置 · ${esc(stage.name)}</strong>
      </div>
      <div class="rc-inspector-order">
        <button type="button" class="btn-sm btn-ghost" data-cmd="moveroutingstage" data-key="${esc(stage.id)}:-1" ${stageIdx <= 0 ? 'disabled' : ''} title="左移环节">←</button>
        <button type="button" class="btn-sm btn-ghost" data-cmd="moveroutingstage" data-key="${esc(stage.id)}:1" ${stageIdx >= totalStages - 1 ? 'disabled' : ''} title="右移环节">→</button>
        <button type="button" class="btn-sm btn-ghost" data-cmd="removeroutingstage" data-key="${esc(stage.id)}" ${totalStages <= 1 ? 'disabled' : ''} title="删除此环节">删除</button>
      </div>
    </div>
    <div class="rc-inspector-grid">
      <label class="rc-field">
        <span>环节名称</span>
        <input id="${nameId}" type="text" maxlength="32" value="${esc(stage.name)}" data-rc-stage-field="name" data-rc-stage-id="${esc(stage.id)}" placeholder="例：安全审查 / 数据抓取">
      </label>
      <div class="rc-field">
        <span>执行节点 / 模型</span>
        ${typeof renderExecCascadePicker === 'function' ? renderExecCascadePicker({
          id: agentId,
          name: 'agent',
          scope: 'routing-stage',
          routingSlot: stage.id,
          agentId: stage.agent || 'auto',
          modelParams: stage.model_params || {},
          hideCustomRouting: true,
          includeAuto: true,
          allowOfflineCli: true,
          title: '选择执行节点或模型',
          ariaLabel: '选择执行节点或模型',
          align: 'right',
          extraClass: 'is-block select-pill-form',
          btnClass: 'ap-form-picker-btn',
        }) : (pickerFn ? pickerFn({
          id: agentId,
          title: '选择执行节点或模型',
          ariaLabel: '选择执行节点或模型',
          layout: 'detailed',
          align: 'right',
          extraClass: 'is-block select-pill-form',
          btnClass: 'ap-form-picker-btn',
          options: routingSlotPickerOptions(stage.role || 'execute', stage.agent || 'auto', cliMap),
        }) : '')}
      </div>
    </div>
    <label class="rc-field">
      <span>自定义职能标签</span>
      <input id="${roleLblId}" type="text" maxlength="16" value="${esc(stage.role_label || defaultRoleLbl)}" data-rc-stage-field="role_label" data-rc-stage-id="${esc(stage.id)}" placeholder="如：安全审计 / 采编">
    </label>
    <div class="rc-field">
      <span>底层执行模式</span>
      <div class="rc-role-seg" role="group" aria-label="底层执行模式">
        ${roleChoices.map(([rk, rlbl, rtip]) => `<button type="button" class="rc-role-opt ${stage.role === rk ? 'is-active' : ''}" data-cmd="setroutingstagerole" data-key="${esc(stage.id)}:${rk}" data-tip="${esc(rtip)}" data-tip-pos="top" aria-pressed="${stage.role === rk}">${esc(rlbl)}</button>`).join('')}
      </div>
    </div>
    <label class="rc-field">
      <span>环节职责说明（执行时直接注入上下文）</span>
      <textarea id="${dutyId}" rows="2" maxlength="300" data-rc-stage-field="duty" data-rc-stage-id="${esc(stage.id)}" placeholder="描述这一步应该重点做什么、注意什么验收条件…">${esc(stage.duty || '')}</textarea>
    </label>
    ${customRoles.length ? `<div class="rc-inspector-presets">
      <span class="rc-preset-lbl">我的自定义职能</span>
      <div class="rc-preset-chips">
        ${customRoles.map(cr => `<span class="rc-custom-role-pill"><button type="button" class="rc-preset-btn is-saved" data-cmd="applycustomrole" data-key="${esc(stage.id)}:${esc(cr.id)}" title="${esc(cr.duty || '')}">${esc(cr.label)}</button><button type="button" class="rc-preset-del" data-cmd="deletecustomrole" data-key="${esc(cr.id)}" title="删除此常用职能">×</button></span>`).join('')}
      </div>
    </div>` : ''}
    <div class="rc-inspector-presets">
      <span class="rc-preset-lbl">快速套用模板</span>
      <div class="rc-preset-chips">
        ${ROUTING_STAGE_PRESETS.map(p => `<button type="button" class="rc-preset-btn" data-cmd="applyroutingstagepreset" data-key="${esc(stage.id)}:${p.key}">${esc(p.name)}</button>`).join('')}
      </div>
    </div>
    <div class="rc-inspector-foot">
      <button type="button" class="btn-sm" data-cmd="savecustomrole" data-key="${esc(stage.id)}">存为常用职能</button>
      <button type="button" class="btn-sm primary" data-cmd="savestageinspector" data-key="${esc(stage.id)}">应用环节修改</button>
    </div>
  </div>`;
}

function _renderRoutingStageCanvasHtml(r, meta, simStepsById, opts = {}) {
  const isFs = Boolean(opts.fullscreen);
  const { cliMap, stages } = meta;
  const armed = _routingCanvasState.armedAgent || '';
  const selectedId = _routingCanvasState.selectedStageId || '';
  const pickerFn = typeof richPicker === 'function' ? richPicker : null;
  const isStandardThree = !isFs && !r.custom_stages && stages.length === 3;
  const canonicalIds = { planner: 'routingPlanner', executor: 'routingExecutor', reviewer: 'routingReviewer' };
  const stepNums = ['1', '2', '3', '4', '5', '6', '7', '8'];

  const renderSlotCard = (sc, idx, extraCls) => {
    const pickerId = isFs
      ? `routingFsStagePicker_${sc.id}`
      : (canonicalIds[sc.id] || `routingStagePicker_${sc.id}`);
    const roleInfo = ROUTING_ROLE_META[sc.role] || ROUTING_ROLE_META.execute;
    const roleTagText = sc.role_label || roleInfo.label;
    const simHit = Boolean(simStepsById[sc.id] || (simStepsById['__idx_' + idx] && simStepsById['__idx_' + idx].agent === sc.agent));
    const isSel = selectedId === sc.id;
    const headHtml = isFs
      ? `<div class="lw-routing-slot-head rc-node-head">
          <div class="rc-node-title-row">
            <span class="rc-step-badge">${stepNums[idx] || (idx + 1)}</span>
            <strong class="truncate">${esc(sc.name)}</strong>
            <span class="rc-role-tag">${esc(roleTagText)}</span>
          </div>
          <small class="rc-node-duty">${esc(sc.duty || roleInfo.desc)}</small>
          <div class="rc-node-acts">
            <button type="button" class="rc-node-act" data-cmd="selectroutingstage" data-key="${esc(sc.id)}">${isSel ? '收起设置' : '编辑职能'}</button>
            ${stages.length > 1 ? `<button type="button" class="rc-node-act is-danger" data-cmd="removeroutingstage" data-key="${esc(sc.id)}" title="移除环节">×</button>` : ''}
          </div>
        </div>`
      : `<div class="lw-routing-slot-head rc-node-head is-compact-head">
          <div class="rc-node-title-row">
            <span class="rc-step-badge">${stepNums[idx] || (idx + 1)}</span>
            <strong class="truncate">${esc(sc.name)}</strong>
            <div class="rc-node-inline-acts">
              <button type="button" class="icon-btn-xs ${isSel ? 'is-active' : ''}" data-cmd="selectroutingstage" data-key="${esc(sc.id)}" title="${isSel ? '收起环节设置' : '编辑环节名称与职责'}">${ICONS.compose}</button>
              ${stages.length > 1 ? `<button type="button" class="icon-btn-xs" data-cmd="removeroutingstage" data-key="${esc(sc.id)}" title="移除环节">×</button>` : ''}
            </div>
          </div>
        </div>`;
    return `<div class="lw-routing-slot rc-node ${isFs ? '' : 'is-compact-node'} ${extraCls} ${isSel ? 'is-selected' : ''} ${simHit ? 'is-sim-hit' : ''} ${armed ? 'is-arm-target' : ''}" data-rc-drop="stage:${esc(sc.id)}" data-rc-stage-id="${esc(sc.id)}">
      ${headHtml}
      ${typeof renderExecCascadePicker === 'function' ? renderExecCascadePicker({
        id: pickerId,
        name: 'agent',
        scope: 'routing-stage',
        routingSlot: sc.id,
        agentId: sc.agent || 'auto',
        modelParams: sc.model_params || {},
        hideCustomRouting: true,
        includeAuto: true,
        allowOfflineCli: true,
        title: sc.name,
        ariaLabel: sc.name,
        align: idx === stages.length - 1 ? 'right' : 'left',
        extraClass: 'is-block select-pill-form',
        btnClass: 'ap-form-picker-btn',
      }) : (pickerFn ? pickerFn({
        id: pickerId,
        title: sc.name,
        ariaLabel: sc.name,
        layout: 'detailed',
        align: idx === stages.length - 1 ? 'right' : 'left',
        extraClass: 'is-block select-pill-form',
        btnClass: 'ap-form-picker-btn',
        options: routingSlotPickerOptions(sc.role || 'execute', sc.agent || 'auto', cliMap),
      }) : '')}
    </div>`;
  };

  const fbVal = r.executor_fallback || 'auto';
  const fbParams = r.executor_fallback_params || {};
  const fbPickerId = isFs ? 'routingFsFallback' : 'routingFallback';
  const fallbackCardHtml = `<div class="lw-routing-slot rc-node is-fallback ${armed ? 'is-arm-target' : ''}" data-rc-drop="executor_fallback">
    <div class="lw-routing-slot-head rc-node-head">
      <div class="rc-node-title-row">
        <span class="rc-step-badge">备</span>
        <strong>执行备选顺延</strong>
      </div>
      <small>主执行关闭或同线并行忙时自动接力</small>
    </div>
    ${typeof renderExecCascadePicker === 'function' ? renderExecCascadePicker({
      id: fbPickerId,
      name: 'executor_fallback',
      scope: 'routing-fallback',
      routingSlot: 'executor_fallback',
      agentId: fbVal,
      modelParams: fbParams,
      hideCustomRouting: true,
      includeAuto: true,
      includeNone: true,
      allowOfflineCli: true,
      title: '执行备选顺延',
      ariaLabel: '执行备选顺延',
      align: 'left',
      extraClass: 'is-block select-pill-form',
      btnClass: 'ap-form-picker-btn',
    }) : (pickerFn ? pickerFn({
      id: fbPickerId,
      title: '执行备选顺延',
      ariaLabel: '执行备选顺延',
      layout: 'detailed',
      align: 'left',
      extraClass: 'is-block select-pill-form',
      btnClass: 'ap-form-picker-btn',
      options: routingSlotPickerOptions('executor_fallback', fbVal, cliMap),
    }) : '')}
  </div>`;

  if (isStandardThree) {
    const colClasses = ['is-col1', 'is-col2', 'is-col3'];
    return `<div class="rc-canvas is-role-canvas is-compact-canvas">
      <div class="lw-routing-grid rc-canvas-grid is-three-row">
        ${stages.map((sc, idx) => renderSlotCard(sc, idx, colClasses[idx] || '')).join('')}
      </div>
    </div>`;
  }

  if (!isFs) {
    return `<div class="rc-canvas is-role-canvas is-flex-canvas is-compact-canvas">
      <div class="lw-routing-grid rc-stage-flow">
        ${stages.map((sc, idx) => `${idx > 0
          ? `<div class="rc-connector" aria-hidden="true"><span class="rc-arrow">→</span></div>`
          : ''}${renderSlotCard(sc, idx, 'is-flow-node')}`).join('')}
      </div>
    </div>`;
  }

  return `<div class="rc-canvas is-role-canvas is-flex-canvas">
    <div class="lw-routing-grid rc-stage-flow">
      ${stages.map((sc, idx) => `${idx > 0
        ? `<div class="rc-connector" aria-hidden="false"><span class="rc-arrow">→</span>${stages.length < 8 ? `<button type="button" class="rc-insert-btn" data-cmd="addroutingstageat" data-key="${idx}" title="在此处插入环节">+</button>` : ''}</div>`
        : ''}${renderSlotCard(sc, idx, 'is-flow-node')}`).join('')}
      ${stages.length < 8 ? `<button type="button" class="rc-add-node-card" data-cmd="addroutingstage"><span>+ 添加环节</span><small>支持思考 / 执行 / 验收</small></button>` : ''}
    </div>
    <div class="rc-fallback-row">
      <div class="rc-fallback-stem" aria-hidden="true"></div>
      ${fallbackCardHtml}
    </div>
  </div>`;
}

function _renderRoutingProfilesBarHtml(r, opts = {}) {
  const compact = Boolean(opts && opts.compact);
  const profiles = Array.isArray(r?.profiles) ? r.profiles : [];
  const editingId = _routingCanvasState.editingProfileId || '';
  const isEditing = Boolean(_routingCanvasState.creatingProfile || editingId);
  const pillsHtml = profiles.length
    ? profiles.map(pr => {
        const active = editingId === pr.id && !_routingCanvasState.creatingProfile;
        const kindTag = pr.kind === 'composite' ? '组合' : (pr.mode === 'auto' ? '智能' : '流水线');
        return `<button type="button" class="rc-prof-pill ${active ? 'is-active' : ''}" data-cmd="selectroutingprofile" data-key="${esc(pr.id)}">`
          + `<span>${esc(pr.name)}</span><small>${esc(kindTag)}</small>`
          + `</button>`;
      }).join('')
    : (compact
        ? `<span class="rc-inline-lbl">自定义策略</span>`
        : `<span class="hint">尚未保存自定义调度策略，点击右侧新建后即可在会话菜单中选用。</span>`);

  const editorRow = isEditing
    ? `<div class="rc-prof-editor-row">`
        + `<input id="routingProfileName" type="text" maxlength="36" value="${esc(_routingCanvasState.profileNameDraft || '')}" placeholder="输入调度策略名称（如：代码深度交付、出海调研）">`
        + `<button type="button" class="btn-sm primary" data-cmd="saveroutingprofile">${editingId && !_routingCanvasState.creatingProfile ? '保存修改' : '保存策略'}</button>`
        + (editingId && !_routingCanvasState.creatingProfile ? `<button type="button" class="btn-sm btn-ghost" data-cmd="deleteroutingprofile" data-key="${esc(editingId)}">删除</button>` : '')
        + `<button type="button" class="btn-sm btn-ghost" data-cmd="cancelroutingprofile">取消</button>`
      + `</div>`
    : '';

  const showComposeBtn = !compact || profiles.length > 0;
  return `<div class="rc-profiles-bar ${compact ? 'is-inline' : ''}">
    <div class="rc-profiles-head">
      <div class="rc-profiles-list">${pillsHtml}</div>
      <div class="rc-profiles-acts">
        <button type="button" class="btn-sm ${compact ? 'subtle' : ''}" data-cmd="newroutingprofile">+ 新建策略</button>
        ${showComposeBtn ? `<button type="button" class="btn-sm" data-cmd="newcompositeprofile" ${profiles.length ? '' : 'disabled'} title="${profiles.length ? '组合引导或串联多套已有策略' : '先创建至少 1 套基础策略后再组合'}">+ 组合多策略</button>` : ''}
      </div>
    </div>
    ${editorRow}
  </div>`;
}

function _renderCompositeProfileEditorHtml(r, pickerFn) {
  const profiles = (Array.isArray(r?.profiles) ? r.profiles : []).filter(p => p && p.id !== _routingCanvasState.editingProfileId);
  const compMode = _routingCanvasState.composeMode === 'chain' ? 'chain' : 'route';
  const items = Array.isArray(_routingCanvasState.composeItems) ? _routingCanvasState.composeItems : [];
  const domOpts = [
    ['any', '通用兜底'],
    ['code', '代码与研发'],
    ['analysis', '方案与长文'],
    ['browser', '桌面与浏览器'],
    ['vision', '多模态读图'],
    ['quick', '短问直出'],
  ];
  const profOpts = profiles.map(p => ({ value: p.id, label: `${p.name} (${p.summary || p.kind})` }));
  const rowsHtml = items.map((ci, idx) => {
    const selProfOpts = profOpts.map(o => ({ ...o, selected: o.value === ci.profile_id }));
    const selDomOpts = domOpts.map(([v, l]) => ({ value: v, label: l, selected: v === (ci.domain || 'any') }));
    return `<div class="rc-compose-row">
      <span class="rc-compose-idx">${idx + 1}</span>
      <div class="rc-compose-col is-prof">${pickerFn ? pickerFn({
        id: `rcCompProf_${idx}`,
        title: '选择子调度策略',
        ariaLabel: '选择子调度策略',
        layout: 'compact',
        extraClass: 'is-block select-pill-form',
        btnClass: 'ap-form-picker-btn',
        options: selProfOpts,
      }) : ''}</div>
      ${compMode === 'route' ? `<div class="rc-compose-col is-dom">${pickerFn ? pickerFn({
        id: `rcCompDom_${idx}`,
        title: '命中场景',
        ariaLabel: '命中场景',
        layout: 'compact',
        extraClass: 'is-block select-pill-form',
        btnClass: 'ap-form-picker-btn',
        options: selDomOpts,
      }) : ''}</div>
      <input id="rcCompCond_${idx}" class="rc-compose-cond" type="text" value="${esc(ci.condition || '')}" placeholder="触发关键词（可选，逗号分隔）">` : ''}
      <div class="rc-compose-row-acts">
        <button type="button" class="icon-btn-xs" data-cmd="movecomposeitem" data-key="${idx}:-1" ${idx === 0 ? 'disabled' : ''} title="上移">↑</button>
        <button type="button" class="icon-btn-xs" data-cmd="movecomposeitem" data-key="${idx}:1" ${idx === items.length - 1 ? 'disabled' : ''} title="下移">↓</button>
        <button type="button" class="icon-btn-xs" data-cmd="rmcomposeitem" data-key="${idx}" title="移除">×</button>
      </div>
    </div>`;
  }).join('');

  return `<div class="rc-compose-editor">
    <div class="rc-compose-head">
      <div class="lw-mode-seg" role="group" aria-label="组合方式">
        <button type="button" class="lw-mode-seg-btn ${compMode === 'route' ? 'is-active' : ''}" data-cmd="setcomposemode" data-key="route">按场景引导分发</button>
        <button type="button" class="lw-mode-seg-btn ${compMode === 'chain' ? 'is-active' : ''}" data-cmd="setcomposemode" data-key="chain">多策略顺序串联</button>
      </div>
      <button type="button" class="btn-sm" data-cmd="addcomposeitem" ${(!profiles.length || items.length >= 8) ? 'disabled' : ''}>+ 添加子策略</button>
    </div>
    <div class="rc-compose-list">${rowsHtml || '<div class="hint">点击「+ 添加子策略」编排多个调度策略</div>'}</div>
  </div>`;
}

function renderRoutingPolicySection(opts = {}) {
  const standalone = Boolean(opts?.standalone);
  const prov = getProvidersState();
  const r = prov.routing || {
    mode: 'auto',
    strategy: 'balanced',
    nl_preference: '',
    parsed_rules: [],
    lane_overrides: { computer_use: 'auto', code: 'auto', analysis: 'auto', quick: 'auto' },
    planner: 'auto',
    executor: 'auto',
    executor_fallback: 'auto',
    reviewer: 'auto',
    stages: [],
    custom_stages: false,
    brief_plan: true,
    effective: false,
    brief_plan_effective: false,
    summary: '自动均衡调度',
    short_badge: '',
  };
  const profilesList = Array.isArray(r.profiles) ? r.profiles : [];
  const meta = _routingRoleMeta(r);
  const { cliMap, stages } = meta;
  const isRole = r.mode === 'role';
  const strategy = ['quality', 'balanced', 'fast'].includes(r.strategy) ? r.strategy : 'balanced';
  const briefPlanOn = r.brief_plan !== false;
  const activeAgents = meta.activeAgents;
  const isAgentOn = id => {
    if (!id || id === 'auto' || id === 'none') return true;
    if (String(id).startsWith('model:')) return activeAgents.includes(id) || meta.readyModels.some(m => m.agent_id === id);
    return id === 'grokbot' ? activeAgents.includes('grokbot') : Boolean(cliMap[id]?.enabled);
  };
  const inactiveSelected = isRole
    ? stages.map(s => s.agent).filter((v, idx, arr) => v && v !== 'auto' && !isAgentOn(v) && arr.indexOf(v) === idx)
    : [];
  const pickerFn = typeof richPicker === 'function' ? richPicker : null;
  const sim = _routingCanvasState.simResult;
  const simStepsById = {};
  (sim?.steps || []).forEach((st, i) => {
    if (st.stage_id) simStepsById[st.stage_id] = st;
    if (st.role) simStepsById[st.role] = st;
    simStepsById['__idx_' + i] = st;
  });

  const selectedStageIdx = stages.findIndex(s => s.id === _routingCanvasState.selectedStageId);
  const selectedStage = selectedStageIdx >= 0 ? stages[selectedStageIdx] : null;
  const expandIcon = '<svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';

  let bodyHtml = '';
  if (!isRole) {
    const strategies = [
      ['balanced', '均衡', '推荐', '按任务自动权衡质量与速度'],
      ['quality', '质量优先', '', '优先强模型与完整拆解'],
      ['fast', '极速省钱', '', '短问直出，优先轻量快模型'],
    ];
    const parsedRules = Array.isArray(r.parsed_rules) ? r.parsed_rules : [];
    bodyHtml = `<div class="rc-strategy-row" role="group" aria-label="智能调度档位">
        ${strategies.map(([k, lbl, rec, tip]) => `<button type="button" class="rc-strat-pill ${strategy === k ? 'is-active' : ''}" data-cmd="setroutingstrategy" data-key="${k}" aria-pressed="${strategy === k}">
          <strong><span>${esc(lbl)}${rec ? `<span class="rc-strat-rec">${esc(rec)}</span>` : ''}</span></strong>
          <small>${esc(tip)}</small>
        </button>`).join('')}
      </div>
      <div class="rc-nl-box is-inline">
        <div class="rc-nl-head">
          <label for="routingNlPref"><strong>一句话偏好</strong></label>
        </div>
        <div class="rc-nl-row">
          <textarea id="routingNlPref" rows="1" placeholder="可选 · 例：改代码优先 Codex，方案分析用 Claude，浏览器操作用 Antigravity">${esc(r.nl_preference || '')}</textarea>
          <button type="button" class="btn-sm" data-cmd="saveroutingnl">保存</button>
        </div>
        ${parsedRules.length ? `<div class="rc-parsed-chips" aria-label="已识别偏好规则">${parsedRules.map(rule => `<span class="chip">${esc(rule)}</span>`).join('')}</div>` : ''}
      </div>`;
  } else {
    bodyHtml = `<div class="lw-routing-flow-pill">
        <div class="lw-routing-flow-main">
          <strong>${esc(r.summary || '自动均衡调度')}</strong>
          ${inactiveSelected.length ? `<span class="lw-routing-warn">${esc(inactiveSelected.map(x => meta.roleLabel[x] || x).join('、'))} 未开启，将顺延</span>` : ''}
        </div>
        <div class="rc-toolbar-acts">
          <button type="button" class="btn-sm btn-ghost" data-cmd="addroutingstage" ${stages.length >= 8 ? 'disabled' : ''}>+ 添加环节</button>
          ${r.custom_stages ? `<button type="button" class="btn-sm btn-ghost" data-cmd="resetroutingstages">恢复默认</button>` : ''}
        </div>
      </div>
      ${_renderRoutingStageCanvasHtml(r, meta, simStepsById, { fullscreen: false })}
      ${selectedStage ? _renderRoutingStageInspectorHtml(selectedStage, selectedStageIdx, stages.length, cliMap, false) : ''}`;
  }

  // Block 2: Custom Dispatch Profiles (cleanly separated from global default routing)
  const profRowsHtml = profilesList.length
    ? `<div class="rc-prof-list">${profilesList.map(pr => {
        const isComp = pr.kind === 'composite';
        const isOrch = pr.kind === 'orchestrator';
        const isAuto = !isComp && !isOrch && pr.mode === 'auto';
        const kindTag = isComp ? '多策略组合' : (isOrch ? '统筹 + 执行' : (isAuto ? '一句话规则' : '分工流水线'));
        const summaryTxt = pr.summary || (pr.mode === 'auto' ? (pr.nl_preference || '智能自动选路') : '按环节派工');
        return `<div class="rc-prof-row">
          <div class="rc-prof-info">
            <div class="rc-prof-title-row">
              <strong class="truncate">${esc(pr.name)}</strong>
              <span class="rc-kind-chip">${esc(kindTag)}</span>
            </div>
            <small class="truncate">${esc(summaryTxt)}</small>
          </div>
          <div class="rc-prof-row-acts">
            <button type="button" class="btn-sm subtle" data-cmd="editroutingprofile" data-key="${esc(pr.id)}">编辑</button>
            <button type="button" class="btn-sm btn-danger-ghost" data-cmd="deleteroutingprofile" data-key="${esc(pr.id)}">删除</button>
          </div>
        </div>`;
      }).join('')}</div>`
    : `<div class="rc-prof-empty">
        <span class="hint">保存常用方案后可在输入框一键切换</span>
        <div class="rc-prof-empty-presets">
          <button type="button" class="rc-preset-btn" data-cmd="newroutingprofilepreset" data-key="code_delivery">+ 代码交付</button>
          <button type="button" class="rc-preset-btn" data-cmd="newroutingprofilepreset" data-key="research_writing">+ 调研与写作</button>
          <button type="button" class="rc-preset-btn" data-cmd="newroutingprofilepreset" data-key="quick_qa">+ 极速问答</button>
        </div>
      </div>`;

  const profilesCardHtml = `<div class="rc-profiles-card">
    <div class="rc-profiles-card-head">
      <strong>自定义调度策略${profilesList.length ? ` (${profilesList.length})` : ''}</strong>
      <div class="rc-profiles-acts">
        ${profilesList.length ? `<button type="button" class="btn-sm btn-ghost" data-cmd="newcompositeprofile">组合多策略</button>` : ''}
        <button type="button" class="btn-sm ${profilesList.length ? '' : 'primary'}" data-cmd="newroutingprofile">+ 新建策略</button>
      </div>
    </div>
    ${profRowsHtml}
  </div>`;

  // Block 3: Collapsed Advanced Options
  const lanes = r.lane_overrides || {};
  const laneParams = r.lane_override_params || {};
  const activeLaneCount = ['computer_use', 'code', 'analysis', 'quick'].filter(k => lanes[k] && lanes[k] !== 'auto').length;
  const laneCards = [
    { id: 'routingLaneComputerUse', key: 'computer_use', title: '桌面 / 浏览器', val: lanes.computer_use || 'auto', mp: laneParams.computer_use || {} },
    { id: 'routingLaneCode', key: 'code', title: '代码研发', val: lanes.code || 'auto', mp: laneParams.code || {} },
    { id: 'routingLaneAnalysis', key: 'analysis', title: '分析与长文', val: lanes.analysis || 'auto', mp: laneParams.analysis || {} },
    { id: 'routingLaneQuick', key: 'quick', title: '短问答直出', val: lanes.quick || 'auto', mp: laneParams.quick || {} },
  ];
  const fbPickerHtml = typeof renderExecCascadePicker === 'function' ? renderExecCascadePicker({
    id: 'routingFallback',
    name: 'executor_fallback',
    scope: 'routing-fallback',
    routingSlot: 'executor_fallback',
    agentId: r.executor_fallback || 'auto',
    modelParams: r.executor_fallback_params || {},
    hideCustomRouting: true,
    includeAuto: true,
    includeNone: true,
    allowOfflineCli: true,
    title: '执行备选顺延',
    ariaLabel: '执行备选顺延',
    align: 'right',
    extraClass: 'is-block select-pill-form',
    btnClass: 'ap-form-picker-btn',
  }) : '';

  const advOpen = Boolean(_routingCanvasState.advOpen);
  const advSummaryHint = [
    isRole ? '备选顺延' : '',
    activeLaneCount ? `场景特派(${activeLaneCount})` : '场景特派',
    '试跑 · 全屏编排',
  ].filter(Boolean).join(' · ');

  const advFoldHtml = `<details class="rc-adv-fold" id="routingAdvFold" ${advOpen ? 'open' : ''}>
    <summary><span>高级选项</span><small>${esc(advSummaryHint)}</small></summary>
    <div class="rc-adv-body">
      ${isRole ? `<div class="rc-adv-row">
        <div class="rc-adv-copy">
          <strong>执行备选顺延</strong>
          <small>主执行离线或忙时自动接力</small>
        </div>
        <div class="rc-adv-picker">${fbPickerHtml}</div>
      </div>
      <div class="rc-adv-row">
        <div class="rc-adv-copy">
          <strong>短任务也先走思考规划</strong>
          <small>关闭后，简单提问直接跳过拆解环节</small>
        </div>
        <button type="button" id="routingBriefPlanSwitch" role="switch" aria-checked="${briefPlanOn ? 'true' : 'false'}" aria-label="短任务也先走思考规划" class="ap-switch ${briefPlanOn ? 'is-on' : ''}" data-cmd="toggleroutingbriefplan"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
      </div>` : ''}
      <div class="rc-adv-section">
        <div class="rc-adv-subhead">
          <strong>按场景特派</strong>
          <small>覆盖默认调度</small>
        </div>
        <div class="rc-lanes-grid">
          ${laneCards.map(lc => `<div class="rc-lane-item ${lc.val && lc.val !== 'auto' ? 'is-active-lane' : ''}">
            <span class="rc-lane-lbl">${esc(lc.title)}</span>
            ${typeof renderExecCascadePicker === 'function' ? renderExecCascadePicker({
              id: lc.id,
              name: lc.key,
              scope: 'routing-lane',
              routingSlot: lc.key,
              agentId: lc.val,
              modelParams: lc.mp,
              hideCustomRouting: true,
              includeAuto: true,
              allowOfflineCli: true,
              title: lc.title,
              ariaLabel: lc.title,
              align: 'left',
              extraClass: 'is-block select-pill-form',
              btnClass: 'ap-form-picker-btn',
            }) : (pickerFn ? pickerFn({
              id: lc.id,
              title: lc.title,
              ariaLabel: lc.title,
              layout: 'compact',
              align: 'left',
              extraClass: 'is-block select-pill-form',
              btnClass: 'ap-form-picker-btn',
              options: routingSlotPickerOptions(lc.key, lc.val, cliMap),
            }) : '')}
          </div>`).join('')}
        </div>
      </div>
      <div class="rc-adv-section">
        ${_renderRoutingSimBarHtml(sim, 'routingSimInput', { compact: true })}
      </div>
      <div class="rc-adv-links">
        <button type="button" class="btn-sm rc-link-btn" data-cmd="openroutingfullscreen">${expandIcon}<span>全屏画布编排</span></button>
        <button type="button" class="btn-sm btn-ghost rc-link-btn" data-cmd="page" data-key="workflow">${ICONS.flow}<span>前往「我的工作流」编排</span></button>
      </div>
    </div>
  </details>`;

  const provState = getProvidersState();
  const defEng = provState.default_engine || {};
  const enabledClis = (Array.isArray(provState.cli_agents) ? provState.cli_agents : []).filter(c => c && c.enabled);
  const defaultOrderStripHtml = `<div class="rc-default-strip">
      <div class="rc-default-copy">
        <strong>默认规则：优先首个已启用 Agent，无 Agent 时用首个模型</strong>
        <small>当前默认：<b>${esc(defEng.label || '未配置')}</b>${defEng.reason ? ` · ${esc(defEng.reason)}` : ''}</small>
      </div>
      ${enabledClis.length > 1 ? `<div class="rc-order-pills" aria-label="Agent 默认优先级顺序">
        ${enabledClis.map((c, idx) => `<span class="rc-order-pill">
          <em>${idx + 1}</em>
          <span>${esc(c.id === 'codex' ? 'Codex' : (c.id === 'claude' ? 'Claude' : (c.id === 'antigravity' ? 'Antigravity' : c.label)))}</span>
          ${idx > 0 ? `<button type="button" class="icon-btn-xs" data-cmd="moveagentorder" data-key="${esc(c.id)}:-1" title="提高默认优先级">↑</button>` : ''}
          ${idx < enabledClis.length - 1 ? `<button type="button" class="icon-btn-xs" data-cmd="moveagentorder" data-key="${esc(c.id)}:1" title="降低默认优先级">↓</button>` : ''}
        </span>`).join('')}
      </div>` : ''}
    </div>`;

  const headTitle = standalone ? '默认调度方式' : '调度策略';

  return `<div class="rc-settings-stack">
    <div class="lw-routing-box">
      <div class="lw-routing-head">
        <strong>${headTitle}</strong>
        <div class="rc-head-ctrls">
          <div class="lw-mode-seg" role="group" aria-label="调度模式切换">
            <button type="button" class="lw-mode-seg-btn ${!isRole ? 'is-active' : ''}" data-cmd="setroutingmode" data-key="auto" aria-pressed="${!isRole}">默认顺序</button>
            <button type="button" class="lw-mode-seg-btn ${isRole ? 'is-active' : ''}" data-cmd="setroutingmode" data-key="role" aria-pressed="${isRole}">统筹分工</button>
          </div>
        </div>
      </div>
      ${defaultOrderStripHtml}
      ${bodyHtml}
    </div>
    ${profilesCardHtml}
    ${advFoldHtml}
  </div>`;
}

function renderRoutingFullscreenStudio() {
  const root = document.getElementById('routingCanvasFsRoot');
  if (!root) return;
  if (!_routingCanvasState.fullscreen) {
    if (!root.hidden) {
      root.hidden = true;
      root.innerHTML = '';
    }
    return;
  }

  const activeEl = document.activeElement;
  const activeId = (activeEl && root.contains(activeEl) && activeEl.id) ? activeEl.id : '';
  const selStart = activeEl && typeof activeEl.selectionStart === 'number' ? activeEl.selectionStart : null;
  const selEnd = activeEl && typeof activeEl.selectionEnd === 'number' ? activeEl.selectionEnd : null;

  const prov = getProvidersState();
  const r = prov.routing || { mode: 'role', strategy: 'balanced', nl_preference: '', lane_overrides: {}, stages: [], custom_stages: false };
  const profilesList = Array.isArray(r.profiles) ? r.profiles : [];
  if (_routingCanvasState.editingProfileId && !profilesList.some(p => p && p.id === _routingCanvasState.editingProfileId)) {
    _routingCanvasState.editingProfileId = '';
    _routingCanvasState.profileNameDraft = '';
    if (!_routingCanvasState.creatingProfile) {
      _routingCanvasState.profileKind = r.mode === 'auto' ? 'auto' : 'pipeline';
    }
  }
  const meta = _routingRoleMeta(r);
  const { cliMap, stages } = meta;
  const isRole = r.mode === 'role';
  const sim = _routingCanvasState.simResult;
  const simStepsById = {};
  (sim?.steps || []).forEach((st, i) => {
    if (st.stage_id) simStepsById[st.stage_id] = st;
    if (st.role) simStepsById[st.role] = st;
    simStepsById['__idx_' + i] = st;
  });

  if (!_routingCanvasState.selectedStageId && stages.length) {
    _routingCanvasState.selectedStageId = stages[0].id;
  }
  const selIdx = Math.max(0, stages.findIndex(s => s.id === _routingCanvasState.selectedStageId));
  const selStage = stages[selIdx] || stages[0] || null;
  const briefPlanOn = r.brief_plan !== false;
  const strategy = ['quality', 'balanced', 'fast'].includes(r.strategy) ? r.strategy : 'balanced';
  const parsedRules = Array.isArray(r.parsed_rules) ? r.parsed_rules : [];
  const lanes = r.lane_overrides || {};
  const laneParams = r.lane_override_params || {};
  const pickerFn = typeof richPicker === 'function' ? richPicker : null;
  const laneCards = [
    { id: 'routingFsLaneComputerUse', key: 'computer_use', title: '桌面 / 浏览器', val: lanes.computer_use || 'auto', mp: laneParams.computer_use || {} },
    { id: 'routingFsLaneCode', key: 'code', title: '代码研发', val: lanes.code || 'auto', mp: laneParams.code || {} },
    { id: 'routingFsLaneAnalysis', key: 'analysis', title: '分析与长文', val: lanes.analysis || 'auto', mp: laneParams.analysis || {} },
    { id: 'routingFsLaneQuick', key: 'quick', title: '短问答直出', val: lanes.quick || 'auto', mp: laneParams.quick || {} },
  ];

  root.hidden = false;
  root.innerHTML = `<div class="rc-fs-backdrop" data-cmd="closeroutingfullscreen" aria-hidden="true"></div>
  <div class="rc-fs-dialog" role="dialog" aria-modal="true" aria-label="全屏调度画布">
    <header class="rc-fs-head">
      <div class="rc-fs-title">
        <strong>多 Agent 与模型调度画布</strong>
        <span class="lw-routing-flow-tag">${r.custom_stages ? `自定义 ${stages.length} 环节` : '默认链路'}</span>
        <span class="rc-fs-summary">${esc(r.summary || '自动均衡调度')}</span>
      </div>
      <div class="rc-fs-head-acts">
        <div class="lw-mode-seg" role="group" aria-label="调度模式切换">
          <button type="button" class="lw-mode-seg-btn ${!isRole ? 'is-active' : ''}" data-cmd="setroutingmode" data-key="auto" aria-pressed="${!isRole}">智能调度</button>
          <button type="button" class="lw-mode-seg-btn ${isRole ? 'is-active' : ''}" data-cmd="setroutingmode" data-key="role" aria-pressed="${isRole}">分工画布</button>
        </div>
        ${isRole ? `<button type="button" class="btn-sm primary" data-cmd="addroutingstage" ${stages.length >= 8 ? 'disabled' : ''}>+ 添加环节</button>` : ''}
        ${isRole && r.custom_stages ? `<button type="button" class="btn-sm" data-cmd="resetroutingstages">恢复默认</button>` : ''}
        <button type="button" class="btn-sm" data-cmd="closeroutingfullscreen">退出全屏</button>
      </div>
    </header>
    <div class="rc-fs-body">
      <div class="rc-fs-main">
        ${isRole ? '' : `<div class="rc-strategy-row" role="group" aria-label="智能调度档位">
          ${[
            ['quality', '质量优先', '复杂任务自动拆解并优先高阶模型/强 Agent'],
            ['balanced', '均衡（推荐）', '按任务特征、历史通过率与并发负载动态选路'],
            ['fast', '极速省钱', '短问直出，优先高并发快模型与轻量路径'],
          ].map(([k, lbl, tip]) => `<button type="button" class="rc-strat-pill ${strategy === k ? 'is-active' : ''}" data-cmd="setroutingstrategy" data-key="${k}" aria-pressed="${strategy === k}">
            <strong>${esc(lbl)}</strong><small>${esc(tip)}</small>
          </button>`).join('')}
        </div>
        <div class="rc-nl-box">
          <div class="rc-nl-head">
            <label for="routingFsNlPref"><strong>自然语言偏好（替代穷举规则）</strong></label>
            <span class="hint">支持点名本机 Agent 与独立模型（DeepSeek / Gemini / OpenAI / Claude）</span>
          </div>
          <div class="rc-nl-row">
            <textarea id="routingFsNlPref" rows="2" placeholder="例：改代码优先 Codex，方案分析用 Claude，简单问答用 DeepSeek">${esc(r.nl_preference || '')}</textarea>
            <button type="button" class="btn-sm primary" data-cmd="saveroutingnl">保存偏好</button>
          </div>
          ${parsedRules.length ? `<div class="rc-parsed-chips">${parsedRules.map(rule => `<span class="chip">${esc(rule)}</span>`).join('')}</div>` : ''}
        </div>`}
        ${isRole
          ? _renderRoutingStageCanvasHtml(r, meta, simStepsById, { fullscreen: true })
          : `<div class="rc-canvas is-auto-preview"><div class="rc-preview-track">
              <div class="rc-preview-node is-entry"><small>进单识别</small><strong>${esc(sim ? sim.domain_label : '特征自动分类')}</strong></div>
              ${[
                { role: 'plan', title: '① 思考规划', def: strategy === 'fast' ? '短任务跳过' : '自动择优' },
                { role: 'execute', title: '② 执行落地', def: '按能力与偏好选路' },
                { role: 'review', title: '③ 独立验收', def: '交叉复核交付' },
              ].map(nd => {
                const hit = simStepsById[nd.role];
                return `<span class="rc-arrow" aria-hidden="true">→</span><div class="rc-preview-node ${hit ? 'is-sim-hit' : ''}"><small>${esc(nd.title)}</small><div class="rc-node-badge">${hit ? _routingChipIcon(hit.agent) : _routingChipIcon('auto')}<span class="truncate">${esc(hit ? hit.label : nd.def)}</span></div></div>`;
              }).join('')}
            </div></div>`}
        ${_renderRoutingSimBarHtml(sim, 'routingFsSimInput')}
      </div>
      <aside class="rc-fs-side" aria-label="环节属性与通道特派">
        ${isRole
          ? _renderRoutingStageInspectorHtml(selStage, selIdx, stages.length, cliMap, true)
          : `<div class="rc-stage-inspector is-empty"><div class="rc-inspector-empty">当前处于「智能调度」模式。切换到「分工画布」可自由添加流水线环节并指派具体职能。</div></div>`}
        <div class="lw-routing-opt-row">
          <div class="lw-routing-opt-copy">
            <strong>短任务也先走思考规划</strong>
            <small>开启后，快速交办会先经画布前置思考再交付。</small>
          </div>
          <button type="button" id="routingFsBriefPlanSwitch" role="switch" aria-checked="${briefPlanOn ? 'true' : 'false'}" aria-label="短任务也先走思考规划" class="ap-switch ${briefPlanOn ? 'is-on' : ''}" data-cmd="toggleroutingbriefplan"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
        </div>
        <details class="rc-lanes-fold" open>
          <summary><span>按场景通道特派（可选）</span><small>优先覆盖智能判定</small></summary>
          <div class="rc-lanes-grid is-single-col">
            ${laneCards.map(lc => `<div class="rc-lane-item">
              <span class="rc-lane-lbl">${esc(lc.title)}</span>
              ${typeof renderExecCascadePicker === 'function' ? renderExecCascadePicker({
                id: lc.id,
                name: lc.key,
                scope: 'routing-lane',
                routingSlot: lc.key,
                agentId: lc.val,
                modelParams: lc.mp,
                hideCustomRouting: true,
                includeAuto: true,
                allowOfflineCli: true,
                title: lc.title,
                ariaLabel: lc.title,
                align: 'right',
                extraClass: 'is-block select-pill-form',
                btnClass: 'ap-form-picker-btn',
              }) : (pickerFn ? pickerFn({
                id: lc.id,
                title: lc.title,
                ariaLabel: lc.title,
                layout: 'compact',
                align: 'right',
                extraClass: 'is-block select-pill-form',
                btnClass: 'ap-form-picker-btn',
                options: routingSlotPickerOptions(lc.key, lc.val, cliMap),
              }) : '')}
            </div>`).join('')}
          </div>
        </details>
      </aside>
    </div>
  </div>`;

  if (typeof syncAllApPickers === 'function') syncAllApPickers(root);
  if (activeId) {
    const restoreEl = document.getElementById(activeId);
    if (restoreEl && root.contains(restoreEl) && !modal.open) {
      restoreEl.focus({ preventScroll: true });
      if (selStart !== null && typeof restoreEl.setSelectionRange === 'function') {
        try { restoreEl.setSelectionRange(selStart, selEnd ?? selStart); } catch {}
      }
    }
  }
}

function hasEnabledCliAgent() {
  const prov = getProvidersState();
  const clis = prov.cli_agents;
  if (Array.isArray(clis) && clis.some(c => c && c.installed && c.enabled)) {
    return true;
  }
  const enabledCustom = prov.enabled_custom_agents;
  if (Array.isArray(enabledCustom) && enabledCustom.length > 0) {
    return true;
  }
  const enabledModels = prov.enabled_model_agents;
  if (Array.isArray(enabledModels) && enabledModels.length > 0) {
    return true;
  }
  const activeAgents = Array.isArray(data?.agents) ? data.agents : [];
  return activeAgents.some(id => id && id !== 'local' && id !== 'grokbot');
}

function stopWizardScanTimer() {
  if (onboardingUi.scanTimer) {
    clearTimeout(onboardingUi.scanTimer);
    onboardingUi.scanTimer = null;
  }
}

async function triggerWizardAgentScan(forceRescan = false) {
  if (!forceRescan && onboardingUi.hasScanned) return;
  stopWizardScanTimer();
  const scanGen = (onboardingUi._scanGen = (onboardingUi._scanGen || 0) + 1);
  const reduced = Boolean(
    typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  );
  onboardingUi.scanning = true;
  renderLaunchWizardBody();
  const scanPromise = typeof api === 'function'
    ? api('/api/providers/agents/custom', { action: 'scan' }).catch(() => null)
    : Promise.resolve(null);
  const waitPromise = new Promise(resolve => {
    onboardingUi.scanTimer = setTimeout(resolve, reduced ? 40 : 480);
  });
  const [freshScan] = await Promise.all([scanPromise, waitPromise]);
  onboardingUi.scanTimer = null;
  // Fetch fresh /api/state AFTER scan completes (never before!) and skip overwrite if a newer mutation superseded this scan.
  const freshState = (scanGen === onboardingUi._scanGen && typeof api === 'function')
    ? await api('/api/state').catch(() => null)
    : null;
  if (scanGen === onboardingUi._scanGen && freshState && typeof freshState === 'object') {
    data = freshState;
  }
  if (freshScan && typeof freshScan === 'object') {
    onboardingUi.scanResult = freshScan;
  }
  onboardingUi.scanning = false;
  onboardingUi.hasScanned = true;
  const activeModalEl = typeof document !== 'undefined' ? document.activeElement : null;
  const editingModelForm = Boolean(
    onboardingUi.step1Tab === 'model'
    && (
      onboardingUi.modelFormOpen
      || onboardingUi.newConnectionDraft
      || (activeModalEl && activeModalEl.closest && activeModalEl.closest('#launchWizardBody') && ['INPUT', 'TEXTAREA', 'SELECT'].includes(activeModalEl.tagName))
    )
  );
  if (scanGen === onboardingUi._scanGen && !editingModelForm && typeof modal !== 'undefined' && modal.open && document.getElementById('launchWizardBody')) {
    renderLaunchWizardBody();
  }
}

function cliDisplayName(c) {
  if (!c) return '';
  if (c.id === 'codex') return 'Codex';
  if (c.id === 'claude') return 'Claude Code';
  if (c.id === 'antigravity') return 'Antigravity';
  if (c.id === 'gemini' || c.id === 'gemini_cli') return 'Gemini';
  return String(c.label || c.id).replace(' CLI', '').replace(' (agy)', '');
}

function cliRoleShortDesc(c) {
  if (!c) return '';
  if (c.id === 'codex') return '擅长代码编写、脚本执行与工作区交付';
  if (c.id === 'claude') return '擅长深度分析、长文档整理与研发协作';
  if (c.id === 'antigravity') return '支持桌面应用控制与专属浏览器任务';
  if (c.id === 'gemini' || c.id === 'gemini_cli') return '轻量命令行助手，安装后开启即可使用';
  return c.desc || '';
}

function renderAgentSwitchControl(id, enabled, displayLabel) {
  const nextFlag = enabled ? '0' : '1';
  const label = `${enabled ? '停用' : '启用'} ${displayLabel}`;
  return `<button type="button" role="switch" aria-checked="${enabled ? 'true' : 'false'}" aria-label="${esc(label)}" class="ap-switch ${enabled ? 'is-on' : ''}" data-cmd="togglecliagent" data-key="${esc(id)}:${nextFlag}"><span class="ap-switch-thumb" aria-hidden="true"></span></button>`;
}

function renderProviderHubSection(opts = {}) {
  const compact = Boolean(opts.compact);
  const hideHeader = Boolean(opts.hideHeader);
  const scanning = Boolean(opts.scanning);
  const prov = getProvidersState();
  const clis = Array.isArray(prov.cli_agents) ? prov.cli_agents : [];
  const cliIcoFn = typeof cliIcon === 'function' ? cliIcon : () => ICONS.terminal;
  const installedList = clis.filter(c => c.installed);
  const enabledCount = installedList.filter(c => c.enabled).length;

  if (scanning) {
    return `<div class="lw-hub ${compact ? 'is-compact' : ''}">
      <div class="lw-scan-stage" role="status" aria-live="polite">
        <div class="lw-scan-radar" aria-hidden="true">
          <span class="lw-scan-ring"></span>
          <span class="lw-scan-ring is-delay"></span>
          <span class="lw-scan-core">${ICONS.spark}</span>
        </div>
        <strong>正在扫描本机已安装的 Agent…</strong>
        <small>自动发现 Codex、Claude Code、Antigravity 与 Gemini</small>
      </div>
    </div>`;
  }

  const isUnhealthyStatus = (hs) => ['auth_required', 'config_error', 'error', 'missing'].includes(hs);
  const isAgentChecking = (aid) => Boolean(onboardingUi.checkingAgentIds && onboardingUi.checkingAgentIds.has(aid));

  const renderHealthBadgeBtn = (aid, item, { isPending = false } = {}) => {
    if (isPending) return `<span class="lw-health-badge is-muted">待确认</span>`;
    if (isAgentChecking(aid)) {
      return `<button type="button" class="lw-health-badge is-loading" disabled aria-label="健康检查中"><span class="lw-health-spin" aria-hidden="true"></span><span>检查中…</span></button>`;
    }
    const hs = item.health_status || (item.verified_at ? 'healthy' : 'untested');
    const msNote = item.last_latency_ms ? `（${(item.last_latency_ms / 1000).toFixed(1)}s）` : '';
    if (hs === 'healthy') {
      return `<button type="button" class="lw-health-badge is-ok" data-cmd="testcustomagent" data-key="${esc(aid)}" title="健康检查正常${msNote}，点击复检"><i class="rc-dot is-on"></i><span>正常</span></button>`;
    }
    if (isUnhealthyStatus(hs)) {
      const tip = [item.health_summary || item.last_error || '健康检查异常', '点击复检'].filter(Boolean).join(' · ');
      return `<button type="button" class="lw-health-badge is-err" data-cmd="testcustomagent" data-key="${esc(aid)}" title="${esc(tip)}"><i class="rc-dot is-err"></i><span>异常</span></button>`;
    }
    return `<button type="button" class="lw-health-badge is-muted" data-cmd="testcustomagent" data-key="${esc(aid)}" title="尚未检查，点击开始健康检查"><i class="rc-dot is-off"></i><span>待检查</span></button>`;
  };

  const buildCliInlineModelControls = (c, title, { showModelRow, isOn, isBad, includeTrailingSep = true }) => {
    const pickerFn = typeof richPicker === 'function' ? richPicker : null;
    if (!showModelRow || !pickerFn) return { inlineCtrlsHtml: '', customRowHtml: '' };
    const ctx = typeof resolveModelParamsContext === 'function' ? resolveModelParamsContext(c.id) : null;
    const isCustom = onboardingUi.customCliModelAgent === c.id;
    const modelsList = (ctx && Array.isArray(ctx.models) && ctx.models.length) ? ctx.models : (Array.isArray(c.models) ? c.models : []);
    const caps = (ctx && ctx.capabilities) ? ctx.capabilities : (c.capabilities || c.model_capabilities || {});
    const supportsModelSelect = Boolean(c.supports_model_select ?? caps.model);
    const supportsModelRefresh = Boolean((ctx ? ctx.supportsModelRefresh : c.supports_model_refresh) || c.supports_model_refresh);
    const savedModel = String((ctx ? ctx.defaults?.model : c.model) || c.model || '');
    const savedEffort = String((ctx ? ctx.defaults?.effort : c.effort) || c.effort || '');
    const savedSpeed = String((ctx ? ctx.defaults?.speed : c.speed) || c.speed || '');
    const localDefModel = String((ctx ? ctx.localDefaultModel : c.local_default_model) || c.local_default_model || '');

    const families = typeof groupModelFamilies === 'function' ? groupModelFamilies(modelsList) : [];
    const effModelId = savedModel || localDefModel || (families[0] ? (families[0].mode === 'variant' ? families[0].defaultVariantId : families[0].id) : (modelsList[0]?.id || ''));
    const activeMatch = (effModelId && typeof findFamilyForModelId === 'function') ? findFamilyForModelId(families, effModelId) : null;
    const discoveredOpts = families.length
      ? families.map(fam => {
          const val = fam.mode === 'variant' ? `family:${fam.key}` : fam.id;
          const sel = Boolean(activeMatch && activeMatch.family.key === fam.key);
          return { value: val, label: fam.label, shortLabel: fam.label, selected: sel };
        })
      : modelsList.map(m => {
          const sel = effModelId === m.id;
          return { value: m.id, label: m.label || m.id, shortLabel: m.label || m.id, selected: sel };
        });
    const fallbackModelLabel = localDefModel || '默认模型';
    const modelOpts = discoveredOpts.length
      ? [
          ...discoveredOpts,
          { value: '__custom__', label: '自定义模型 ID…', shortLabel: '自定义', icon: 'compose', selected: false, sepBefore: true },
        ]
      : [
          { value: '', label: fallbackModelLabel, shortLabel: fallbackModelLabel, selected: !savedModel },
          { value: '__custom__', label: '自定义模型 ID…', shortLabel: '自定义', icon: 'compose', selected: false, sepBefore: true },
        ];

    let paramsHtml = '';
    const effs = Array.isArray(caps.efforts) ? caps.efforts : [];
    const hasFast = Array.isArray(caps.speeds) && caps.speeds.includes('fast');
    if (effs.length || hasFast) {
      const effMeta = typeof EFFORT_META !== 'undefined' ? EFFORT_META : { minimal: { short: '极简' }, low: { short: '低' }, medium: { short: '中' }, high: { short: '高' }, xhigh: { short: '超高' }, max: { short: '极深' } };
      const isVarFam = Boolean(activeMatch && activeMatch.family && activeMatch.family.mode === 'variant');
      const effList = isVarFam
        ? activeMatch.family.efforts
        : ((activeMatch?.family?.efforts?.length ? activeMatch.family.efforts : effs).filter(e => Boolean(effMeta[e])));
      const fallbackEff = savedEffort || activeMatch?.family?.defaultEffort || (effList.includes('medium') ? 'medium' : (effList[0] || ''));
      const effOpts = isVarFam
        ? effList.map(e => ({ value: e, label: effMeta[e]?.short || e, shortLabel: effMeta[e]?.short || e, selected: activeMatch.variant?.effort === e }))
        : effList.map(e => ({ value: e, label: effMeta[e]?.short || e, shortLabel: effMeta[e]?.short || e, selected: fallbackEff === e }));
      const isFast = savedSpeed === 'fast';
      paramsHtml = `<div class="lw-agent-params-row">
        ${effList.length ? pickerFn({ id: 'cliEffort_' + c.id, title: `${title} 思考深度`, ariaLabel: `${title} 思考深度`, layout: 'compact', align: 'right', extraClass: 'select-pill-inline select-pill-ghost lw-cli-param-picker', btnClass: 'composer-picker-btn composer-ghost-picker lw-compact-picker-btn', options: effOpts }) : ''}
        ${hasFast ? `<button type="button" class="lw-speed-chip ${isFast ? 'is-fast' : ''}" role="switch" aria-checked="${isFast}" data-cmd="toggleclispeed" data-key="${esc(c.id)}" title="1.5× 加速">${ICONS.bolt}<span>1.5×</span></button>` : ''}
      </div>`;
    }
    const modelPickerHtml = supportsModelSelect
      ? pickerFn({
          id: 'cliModel_' + c.id,
          title: `${title} 运行模型`,
          ariaLabel: `${title} 运行模型`,
          layout: 'compact',
          align: 'right',
          extraClass: 'select-pill-inline select-pill-ghost lw-cli-model-picker',
          btnClass: 'composer-picker-btn composer-ghost-picker lw-compact-picker-btn',
          options: modelOpts,
        })
      : '';
    const refreshModelBtnHtml = supportsModelRefresh
      ? `<button type="button" class="icon-btn-xs lw-model-refresh-btn" data-cmd="refreshclimodels" data-key="${esc(c.id)}" title="刷新可用模型列表" aria-label="刷新 ${esc(title)} 模型列表">${ICONS.refresh}</button>`
      : '';
    if (!modelPickerHtml && !paramsHtml && !refreshModelBtnHtml) {
      return { inlineCtrlsHtml: '', customRowHtml: '' };
    }
    const inlineCtrlsHtml = `<div class="lw-agent-inline-ctrls ${isOn && !isBad ? '' : 'is-muted'}">
        ${modelPickerHtml}
        ${paramsHtml}
        ${refreshModelBtnHtml}
      </div>${includeTrailingSep ? '<span class="lw-ctrl-sep" aria-hidden="true"></span>' : ''}`;
    const customRowHtml = supportsModelSelect && isCustom
      ? `<div class="lw-cli-model-custom">
          <input id="cliModelCustomInput_${esc(c.id)}" type="text" value="${esc(savedModel)}" placeholder="输入本地 CLI 支持的模型 ID" autocomplete="off">
          <button type="button" class="btn-sm primary" data-cmd="saveclimodelcustom" data-key="${esc(c.id)}">保存</button>
          <button type="button" class="btn-sm subtle" data-cmd="cancelclimodelcustom" data-key="${esc(c.id)}">取消</button>
        </div>`
      : '';
    return { inlineCtrlsHtml, customRowHtml };
  };

  const renderInstalledRow = c => {
    const isOn = Boolean(c.enabled);
    const title = cliDisplayName(c);
    const hs = c.health_status || (c.verified_at ? 'healthy' : 'untested');
    const isBad = isUnhealthyStatus(hs);
    const isChecking = isAgentChecking(c.id);
    const showModelRow = Boolean(c.supports_model_select && (!compact || isOn));
    const { inlineCtrlsHtml, customRowHtml } = buildCliInlineModelControls(c, title, { showModelRow, isOn, isBad });
    const builtinFixBtnHtml = (!compact && isBad && !isChecking && c.fix_command)
      ? (c.fix_kind === 'terminal_login'
          ? `<button type="button" class="btn-sm lw-diag-fix-btn" data-cmd="logincustomagent" data-key="${esc(c.id)}">${esc(c.fix_label || '终端登录')}</button>`
          : `<button type="button" class="btn-sm lw-diag-fix-btn" data-cmd="copyagentfix" data-key="${esc(c.id)}">${esc(c.fix_label || '复制命令')}</button>`)
      : '';
    const diagHtml = (!compact && isBad && !isChecking && (c.health_summary || c.last_error))
      ? `<div class="lw-agent-diag" title="${esc(c.last_error || c.health_summary || '')}">
          <span class="lw-agent-diag-msg">${esc(c.health_summary || c.last_error)}</span>
          <div class="lw-agent-diag-acts">
            ${c.fix_command ? `<button type="button" class="lw-agent-cmd-chip" data-cmd="copyagentfix" data-key="${esc(c.id)}" title="点击复制命令"><code>${esc(c.fix_command)}</code></button>` : ''}
            ${builtinFixBtnHtml}
          </div>
        </div>`
      : '';
    const tipText = [cliRoleShortDesc(c), c.path || c.executable].filter(Boolean).join(' · ') || title;
    return `<div class="lw-agent-card ${isOn && !isBad ? 'is-on' : ''} ${isBad ? 'is-unhealthy' : ''}" title="${esc(tipText)}">
      <div class="lw-agent-main-row">
        <div class="lw-agent-lead">
          <span class="lw-agent-ico" aria-hidden="true">${cliIcoFn(c.id)}</span>
          <strong class="lw-agent-name">${esc(title)}</strong>
          ${!compact ? renderHealthBadgeBtn(c.id, c) : ''}
        </div>
        <div class="lw-agent-right">
          ${inlineCtrlsHtml}
          <div class="lw-agent-ctrl">${renderAgentSwitchControl(c.id, isOn, title)}</div>
        </div>
      </div>
      ${customRowHtml}
      ${diagHtml}
    </div>`;
  };

  const customAgentsList = Array.isArray(getProvidersState().custom_agents) ? getProvidersState().custom_agents : [];
  const discoveredAgents = Array.isArray(onboardingUi.scanResult?.agents)
    ? onboardingUi.scanResult.agents.filter(a => a && a.installed && !a.already_added)
    : [];
  const detectedRuntimes = Array.isArray(onboardingUi.scanResult?.local_models)
    ? onboardingUi.scanResult.local_models.filter(lm => lm && (lm.installed || lm.running))
    : [];

  const renderDiscoveredCompactHtml = () => {
    const existingEcoHtml = customAgentsList.length
      ? customAgentsList.map(ca => {
          const isOn = Boolean(ca.enabled);
          const isPending = ca.status === 'pending';
          return `<div class="lw-agent-card ${isOn ? 'is-on' : ''}">
            <div class="lw-agent-main-row">
              <div class="lw-agent-lead">
                <span class="lw-agent-ico" aria-hidden="true">${typeof cliIcon === 'function' ? cliIcon(ca.id, ca.name) : ICONS.terminal}</span>
                <strong class="lw-agent-name">${esc(ca.name)}</strong>
                <span class="chip">${isOn ? '已开启' : (isPending ? '待确认' : '已接入')}</span>
              </div>
              <div class="lw-agent-right">
                <div class="lw-agent-ctrl">
                  ${isPending
                    ? `<button type="button" class="btn-sm primary" data-cmd="approvecustomagent" data-key="${esc(ca.id)}">确认启用</button>`
                    : `<button type="button" role="switch" aria-checked="${isOn ? 'true' : 'false'}" class="ap-switch ${isOn ? 'is-on' : ''}" data-cmd="togglecustomagent" data-key="${esc(ca.id)}:${isOn ? '0' : '1'}" aria-label="启用 ${esc(ca.name)}"><span class="ap-switch-thumb" aria-hidden="true"></span></button>`}
                </div>
              </div>
            </div>
          </div>`;
        }).join('')
      : '';
    const newEcoHtml = discoveredAgents.map(a => `<div class="lw-agent-card">
      <div class="lw-agent-main-row">
        <div class="lw-agent-lead">
          <span class="lw-agent-ico" aria-hidden="true">${typeof cliIcon === 'function' ? cliIcon(a.slug, a.name) : ICONS.terminal}</span>
          <div class="lw-eco-meta">
            <strong class="lw-agent-name">${esc(a.name)}</strong>
            <small>${esc(a.resolved_bin || a.command)}</small>
          </div>
        </div>
        <div class="lw-agent-right">
          <button type="button" class="btn-sm primary" data-cmd="addscannedagent" data-key="${esc(a.slug)}">接入并启用</button>
        </div>
      </div>
    </div>`).join('');
    if (!existingEcoHtml && !newEcoHtml) return '';
    return `<div class="lw-eco-discover-box">
      <div class="lw-subsec-head">
        <strong>发现本机扩展 CLI Agent</strong>
        <small>点击接入并启用后即可派工</small>
      </div>
      <div class="lw-agent-list">${existingEcoHtml}${newEcoHtml}</div>
    </div>`;
  };

  const renderLocalRuntimesHtml = () => {
    if (!detectedRuntimes.length) return '';
    return `<div class="lw-local-runtime-box">
      <div class="lw-subsec-head">
        <strong>本机推理引擎 (${detectedRuntimes.length})</strong>
        <small>检测到本机 Ollama / oMLX，点「接入」填端口与可选密钥即可使用</small>
      </div>
      <div class="lw-local-runtime-list">
        ${detectedRuntimes.map(lm => {
          const cnt = Array.isArray(lm.models) ? lm.models.length : 0;
          const runText = lm.running ? '运行中' : '已安装（未运行）';
          const cntText = cnt ? ` · 发现 ${cnt} 个模型` : '';
          const authText = lm.auth_required ? ' · 需本地 API Key' : ' · 本机免 Key';
          return `<div class="lw-local-runtime-row">
            <div class="lw-local-runtime-meta">
              <div class="lw-local-runtime-title">
                <strong>${esc(lm.label)}</strong>
                <span class="chip">${runText}</span>
              </div>
              <small>${esc(lm.base_url)}${cntText}${authText}</small>
            </div>
            <button type="button" class="btn-sm" data-cmd="connectlocalruntime" data-key="${esc(lm.preset)}">接入</button>
          </div>`;
        }).join('')}
      </div>
    </div>`;
  };

  const healthOrder = { healthy: 0, untested: 1, auth_required: 2, config_error: 2, error: 3, missing: 4 };
  const sortedCustomAgents = [...customAgentsList].sort((a, b) => {
    const pa = a.status === 'pending' ? 1 : (healthOrder[a.health_status || 'untested'] ?? 2);
    const pb = b.status === 'pending' ? 1 : (healthOrder[b.health_status || 'untested'] ?? 2);
    if (pa !== pb) return pa - pb;
    return String(a.name || a.id).localeCompare(String(b.name || b.id));
  });

  const renderUnifiedCustomAgentRow = (ca) => {
    const isPending = ca.status === 'pending';
    const isOn = Boolean(ca.enabled);
    const hs = isPending ? 'pending' : (ca.health_status || (ca.verified_at ? 'healthy' : 'untested'));
    const isBad = isUnhealthyStatus(hs);
    const isChecking = isAgentChecking(ca.id);
    const isRepairing = onboardingUi.repairingAgentId === ca.id;
    const badgeHtml = renderHealthBadgeBtn(ca.id, ca, { isPending });

    let fixBtnHtml = '';
    if (!isPending && isBad && !isChecking) {
      if (ca.fix_kind === 'auto_fix' && ca.fix_command) {
        fixBtnHtml = `<button type="button" class="btn-sm primary" data-cmd="repaircustomagent" data-key="${esc(ca.id)}" ${isRepairing ? 'disabled' : ''}>${isRepairing ? '修复中…' : esc(ca.fix_label || '一键修复')}</button>`;
      } else if (ca.fix_kind === 'terminal_login' && ca.fix_command) {
        fixBtnHtml = `<button type="button" class="btn-sm" data-cmd="logincustomagent" data-key="${esc(ca.id)}">${esc(ca.fix_label || '终端登录')}</button>`;
      } else if (ca.fix_command) {
        fixBtnHtml = `<button type="button" class="btn-sm" data-cmd="copyagentfix" data-key="${esc(ca.id)}">${esc(ca.fix_label || '复制命令')}</button>`;
      }
    }

    const diagHtml = (!isPending && isBad && !isChecking && (ca.health_summary || ca.last_error))
      ? `<div class="lw-agent-diag" title="${esc(ca.last_error || ca.health_summary || '')}">
          <span class="lw-agent-diag-msg">${esc(ca.health_summary || ca.last_error)}</span>
          ${ca.fix_command ? `<button type="button" class="lw-agent-cmd-chip" data-cmd="copyagentfix" data-key="${esc(ca.id)}" title="点击复制命令"><code>${esc(ca.fix_command)}</code></button>` : ''}
        </div>`
      : '';

    const tipText = [ca.description || '', `${ca.command} ${(ca.args || []).join(' ')}`.trim()].filter(Boolean).join(' · ') || ca.name;
    const caCaps = ca.capabilities || ca.model_capabilities || {};
    const hasParamCaps = Boolean(ca.supports_model_select || caCaps.model || (Array.isArray(caCaps.efforts) && caCaps.efforts.length) || (Array.isArray(caCaps.speeds) && caCaps.speeds.length));
    const showModelRow = Boolean(hasParamCaps && !isPending && (!isBad || (Array.isArray(ca.models) && ca.models.length) || ca.model));
    const { inlineCtrlsHtml, customRowHtml } = buildCliInlineModelControls(ca, ca.name || ca.id, { showModelRow, isOn, isBad, includeTrailingSep: false });
    return `<div class="lw-agent-card is-ext-agent ${isOn && !isBad ? 'is-on' : ''} ${isPending ? 'is-pending' : ''} ${isBad ? 'is-unhealthy' : ''}" title="${esc(tipText)}">
      <div class="lw-agent-main-row">
        <div class="lw-agent-lead">
          <span class="lw-agent-ico" aria-hidden="true">${cliIcoFn(ca.id, ca.name)}</span>
          <strong class="lw-agent-name">${esc(ca.name)}</strong>
          ${badgeHtml}
        </div>
        <div class="lw-agent-right">
          ${inlineCtrlsHtml}
          <div class="lw-agent-ext-acts">
            ${fixBtnHtml}
            <button type="button" class="icon-btn-xs lw-agent-rm-btn" data-cmd="deletecustomagent" data-key="${esc(ca.id)}" title="移除 ${esc(ca.name)}" aria-label="移除 ${esc(ca.name)}">×</button>
          </div>
          <span class="lw-ctrl-sep" aria-hidden="true"></span>
          <div class="lw-agent-ctrl">
            ${isPending
              ? `<button type="button" class="btn-sm primary" data-cmd="approvecustomagent" data-key="${esc(ca.id)}">确认启用</button>`
              : `<button type="button" role="switch" aria-checked="${isOn ? 'true' : 'false'}" class="ap-switch ${isOn ? 'is-on' : ''}" data-cmd="togglecustomagent" data-key="${esc(ca.id)}:${isOn ? '0' : '1'}" aria-label="启用 ${esc(ca.name)}"><span class="ap-switch-thumb" aria-hidden="true"></span></button>`}
          </div>
        </div>
      </div>
      ${customRowHtml}
      ${diagHtml}
    </div>`;
  };

  const unhealthyEnabledCount = installedList.filter(c => c.enabled && isUnhealthyStatus(c.health_status)).length
    + sortedCustomAgents.filter(ca => ca.enabled && isUnhealthyStatus(ca.health_status)).length;

  const renderUnifiedFooterHtml = () => {
    if (compact) return `${renderDiscoveredCompactHtml()}${renderLocalRuntimesHtml()}`;
    const leftItems = [];
    if (unhealthyEnabledCount > 0) {
      leftItems.push(`<button type="button" class="btn-sm subtle" data-cmd="disableunhealthyagents">停用异常项 (${unhealthyEnabledCount})</button>`);
    }
    if (discoveredAgents.length) {
      leftItems.push(...discoveredAgents.map(a => `<button type="button" class="rc-preset-btn" data-cmd="addscannedagent" data-key="${esc(a.slug)}" title="${esc(a.resolved_bin || a.command)}">+ 接入 ${esc(a.name)}</button>`));
    }
    const footBar = leftItems.length
      ? `<div class="lw-agent-foot-bar"><div class="lw-agent-foot-left">${leftItems.join('')}</div></div>`
      : '';
    return `${footBar}${renderLocalRuntimesHtml()}`;
  };

  const discoveredTotal = installedList.length + sortedCustomAgents.length + discoveredAgents.length;
  const allRowsHtml = compact
    ? installedList.map(renderInstalledRow).join('')
    : `${installedList.map(renderInstalledRow).join('')}${sortedCustomAgents.map(renderUnifiedCustomAgentRow).join('')}`;
  return `<div class="lw-hub ${compact ? 'is-compact' : ''}">
    <div class="lw-cli-box ${hideHeader ? 'is-flat' : ''}">
      ${hideHeader ? '' : `<div class="lw-cli-head">
        <div class="lw-subhead">
          <div>
            <strong>本机可用 Agent</strong>
            <small>${discoveredTotal ? `已发现 ${installedList.length + sortedCustomAgents.length} 个本机 Agent，打开开关即可派工` : '暂未检测到支持的本机 Agent，可重新扫描或点击「接入新 Agent +」'}</small>
          </div>
        </div>
        <div class="lw-cli-head-acts">
          <button type="button" class="btn-sm" data-cmd="rescanproviders">${ICONS.refresh}<span>重新扫描</span></button>
          <button type="button" class="btn-sm primary" data-cmd="openagentonboard" data-key="manual"><span>接入新 Agent +</span></button>
        </div>
      </div>`}
      ${allRowsHtml
        ? `<div class="lw-agent-list">${allRowsHtml}</div>`
        : `<div class="lw-agent-empty">未检测到本机 Agent，可点击右上角「接入新 Agent +」快速接入，或在「独立模型」接入 API。</div>`}
      ${renderUnifiedFooterHtml()}
    </div>
  </div>`;
}

function renderAgentOnboardModal() {
  const tab = ['scan', 'external', 'manual'].includes(onboardingUi.onboardTab) ? onboardingUi.onboardTab : 'manual';
  const tabsHtml = `<div class="lw-wizard-tabs" role="tablist" aria-label="新 Agent 接入方式">
    <button type="button" role="tab" aria-selected="${tab === 'manual'}" class="lw-wizard-tab ${tab === 'manual' ? 'is-active' : ''}" data-cmd="agentonboardtab" data-key="manual">快捷接入 CLI</button>
    <button type="button" role="tab" aria-selected="${tab === 'scan'}" class="lw-wizard-tab ${tab === 'scan' ? 'is-active' : ''}" data-cmd="agentonboardtab" data-key="scan">内置 Agent 扫描发现</button>
    <button type="button" role="tab" aria-selected="${tab === 'external'}" class="lw-wizard-tab ${tab === 'external' ? 'is-active' : ''}" data-cmd="agentonboardtab" data-key="external">外部 Agent 自助接入</button>
  </div>`;

  let bodyHtml = '';
  if (tab === 'scan') {
    const sr = onboardingUi.scanResult;
    const found = Array.isArray(sr?.agents) ? sr.agents : [];
    const localModels = Array.isArray(sr?.local_models) ? sr.local_models : [];
    bodyHtml = `<div class="oa-pane">
      <div class="oa-bar">
        <span>先即时探测本机 PATH 常见 CLI 与本地 Ollama/LM Studio，也可一键派已启用 Agent 深度排查：</span>
        <div class="oa-bar-acts">
          <button type="button" class="btn-sm" data-cmd="scanlocalagents" ${onboardingUi.scanBusy ? 'disabled' : ''}>${onboardingUi.scanBusy ? '探测中…' : '立即探测本机'}</button>
          <button type="button" class="btn-sm primary" data-cmd="dispatchagentscan">派内置 Agent 深度扫描</button>
        </div>
      </div>
      ${sr ? `<div class="oa-scan-list">
        ${found.map(a => `<div class="oa-scan-row ${a.installed ? 'is-found' : ''}">
          <div>
            <strong>${esc(a.name)}</strong> <code>${esc(a.command)}</code>
            <small>${a.installed ? (a.version || a.resolved_bin || '已安装') : '未在本机 PATH 发现'}</small>
          </div>
          ${a.already_added
            ? '<span class="chip">已加入列表</span>'
            : (a.installed
                ? `<button type="button" class="btn-sm primary" data-cmd="addscannedagent" data-key="${esc(a.slug)}">接入并启用</button>`
                : '<span class="hint">未安装</span>')}
        </div>`).join('')}
        ${localModels.map(lm => `<div class="oa-scan-row is-found">
          <div>
            <strong>${esc(lm.label)}</strong> <code>${esc(lm.base_url)}</code>
            <small>发现本地模型：${esc((lm.models || []).slice(0, 4).join(', '))}</small>
          </div>
          <button type="button" class="btn-sm primary" data-cmd="startnewmodelconn" data-key="${esc(lm.preset)}">一键导入模型池</button>
        </div>`).join('')}
      </div>` : '<div class="hint">点击「立即探测本机」查看本机可接入的 Aider / OpenCode / Goose / Kimi / Ollama 等工具。</div>'}
    </div>`;
  } else if (tab === 'external') {
    const kit = onboardingUi.onboardingKit;
    bodyHtml = `<div class="oa-pane">
      <div class="oa-bar">
        <span>把下面标准化 Prompt 或 Skill 交给外部 Agent（Cursor / Claude / 任意 CLI），它会自查参数并提交<strong>待确认注册草稿</strong>：</span>
        <div class="oa-bar-acts">
          <button type="button" class="btn-sm" data-cmd="refreshonboardkit">刷新 15 分钟令牌</button>
          <button type="button" class="btn-sm primary" data-cmd="installconnectskill">安装 veeco-connect Skill</button>
        </div>
      </div>
      ${kit ? `<div class="oa-kit-box">
        <div class="oa-kit-meta">
          <span>注册接口：<code>POST ${esc(kit.register_url)}</code></span>
          <span>一次性令牌：<code>${esc(kit.token)}</code></span>
          <span>Drop-in 目录：<code>${esc(kit.dropin_dir)}</code></span>
        </div>
        <label class="rc-field">
          <span>一键复制给外部 Agent 的接入 Prompt</span>
          <textarea id="onboardPromptBox" rows="6" readonly>${esc(kit.prompt_text)}</textarea>
        </label>
        <div class="oa-kit-foot">
          <button type="button" class="btn-sm primary" data-cmd="copyonboardprompt">复制接入 Prompt</button>
          <small class="hint">外部 Agent 提交后仍需你在本页面点击「确认启用」，不会绕过人工审批。</small>
        </div>
      </div>` : '<div class="hint">正在生成一次性接入凭证…</div>'}
    </div>`;
  } else {
    const pickerFn = typeof richPicker === 'function' ? richPicker : null;
    const inf = onboardingUi.inferResult;
    const d = inf?.draft || null;
    const caps = Array.isArray(onboardingUi.onboardCaps) ? onboardingUi.onboardCaps : ['code', 'analysis'];
    const allCaps = [['code', '代码研发'], ['analysis', '方案长文'], ['quick', '快速问答'], ['browser', '网页'], ['vision', '读图']];
    const modeVal = d?.prompt_mode || 'arg';
    const argsStr = Array.isArray(d?.args) ? d.args.join(' ') : '-p {prompt}';
    const srcLabelMap = {
      preset: '内置模板',
      help_parsed: '自动解析 --help',
      fallback: '通用模板',
      not_found: '未找到命令',
    };
    const previewCmd = d
      ? [d.command, ...(Array.isArray(d.args) ? d.args : [])].filter(Boolean).join(' ') + (d.prompt_mode === 'stdin' ? '  (stdin 输入)' : '')
      : '';
    const cands = Array.isArray(inf?.candidates) ? inf.candidates : [];
    const quickHints = ['aider', 'kimi', 'goose', 'cline', 'qwen'];
    bodyHtml = `<div class="oa-pane">
      <div class="oa-infer-bar">
        <input id="onboardCliKeyword" type="text" value="${esc(onboardingUi.inferKeyword || '')}" placeholder="输入 CLI 关键字即可，如 aider / kimi / goose / 自研命令名" autocomplete="off" autofocus>
        <button type="button" class="btn-sm primary" data-cmd="infercustomcli" ${onboardingUi.inferBusy ? 'disabled' : ''}>${onboardingUi.inferBusy ? '识别中…' : '智能识别'}</button>
      </div>
      ${!inf ? `<div class="oa-infer-examples">
        <span>试试：</span>
        ${quickHints.map(k => `<button type="button" class="oa-infer-chip" data-cmd="infercustomcli" data-key="${esc(k)}">${esc(k)}</button>`).join('')}
      </div>` : ''}
      ${inf && d ? `<div class="oa-infer-card ${inf.installed ? 'is-found' : 'is-missing'}">
        <div class="oa-infer-head">
          <div class="oa-infer-title">
            <strong>${esc(d.name)}</strong>
            <span class="pill-status ${inf.installed ? 'pill-ok' : 'pill-warn'}">${inf.installed ? '✓ 本机已找到' : '未在本机找到'}</span>
            <span class="chip">${esc(srcLabelMap[inf.matched_source] || '自动识别')}</span>
          </div>
          ${inf.already_added ? '<span class="chip">已在列表中</span>' : ''}
        </div>
        <div class="oa-infer-meta">
          <div class="oa-infer-line"><span>调用方式</span><code>${esc(previewCmd)}</code></div>
          ${inf.resolved_bin ? `<div class="oa-infer-line"><span>本机路径</span><code>${esc(inf.resolved_bin)}</code>${inf.version ? `<small>${esc(inf.version)}</small>` : ''}</div>` : ''}
        </div>
        ${cands.length > 1 ? `<div class="oa-infer-examples">
          <span>多个匹配：</span>
          ${cands.map(c => `<button type="button" class="oa-infer-chip ${c.command === d.command ? 'is-active' : ''}" data-cmd="infercustomcli" data-key="${esc(c.command)}">${esc(c.command)}</button>`).join('')}
        </div>` : ''}
        <p class="hint oa-infer-hint">${esc(inf.hint || '')}</p>
        <div class="oa-kit-foot">
          ${inf.installed
            ? `<button type="button" class="btn-sm primary" data-cmd="savemanualcustomagent">${inf.already_added ? '更新并启用' : '保存并启用'}</button>`
            : `<button type="button" class="btn-sm primary" data-cmd="dispatchagentscan">派内置 Agent 帮我找</button><button type="button" class="btn-sm" data-cmd="savemanualcustomagent">仍要保存配置</button>`}
        </div>
      </div>` : ''}
      <details class="oa-adv-fold" id="onboardAdvFold" ${onboardingUi.inferAdvOpen ? 'open' : ''}>
        <summary>高级参数（可选微调）</summary>
        <div class="oa-adv-body">
          <div class="lw-model-form-grid">
            <label class="lw-field"><span>显示名称</span><input id="onboardAgentName" type="text" value="${esc(d?.name || '')}" placeholder="如：Aider"></label>
            <label class="lw-field"><span>Agent 标识 (slug)</span><input id="onboardAgentSlug" type="text" value="${esc(d?.slug || '')}" placeholder="纯英文，如 aider"></label>
            <label class="lw-field"><span>可执行命令</span><input id="onboardAgentCmd" type="text" value="${esc(d?.command || '')}" placeholder="命令名或绝对路径，如 aider"></label>
            <label class="lw-field"><span>Prompt 传参方式</span>
              ${pickerFn ? pickerFn({
                id: 'onboardAgentMode', title: 'Prompt 传参方式', ariaLabel: 'Prompt 传参方式', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn',
                options: [
                  { value: 'arg', label: '命令行参数 {prompt}', shortLabel: '参数 {prompt}', selected: modeVal === 'arg' },
                  { value: 'file', label: '临时文件 {prompt_file}', shortLabel: '文件 {prompt_file}', selected: modeVal === 'file' },
                  { value: 'stdin', label: '标准输入 stdin', shortLabel: '标准输入 stdin', selected: modeVal === 'stdin' },
                ],
              }) : ''}
            </label>
            <label class="lw-field lw-field-span"><span>参数模板（空格分隔，支持 {prompt} / {prompt_file} / {workspace}）</span><input id="onboardAgentArgs" type="text" value="${esc(argsStr)}" placeholder="-p {prompt}"></label>
            <div class="lw-field lw-field-span">
              <span>擅长领域标签</span>
              <div class="oa-cap-row">
                ${allCaps.map(([ck, cl]) => `<button type="button" class="rc-preset-btn ${caps.includes(ck) ? 'is-saved' : ''}" data-cmd="toggleonboardcap" data-key="${ck}">${esc(cl)}</button>`).join('')}
              </div>
            </div>
            <label class="lw-field lw-field-span"><span>一句能力说明（可选）</span><input id="onboardAgentDesc" type="text" value="${esc(d?.description || '')}" placeholder="如：擅长仓库重构与单测修复"></label>
          </div>
          ${!inf ? `<div class="oa-kit-foot"><button type="button" class="btn-sm primary" data-cmd="savemanualcustomagent">保存并启用</button></div>` : ''}
        </div>
      </details>
    </div>`;
  }
  return `<div id="agentOnboardBody" class="oa-modal-body">${tabsHtml}${bodyHtml}</div>`;
}

function openAgentOnboardModal(initialTab = 'scan') {
  onboardingUi.onboardTab = ['scan', 'external', 'manual'].includes(initialTab) ? initialTab : 'scan';
  onboardingUi.inferBusy = false;
  show('接入新 Agent', renderAgentOnboardModal());
  if (typeof syncAllApPickers === 'function') syncAllApPickers(modal);
  if (onboardingUi.onboardTab === 'scan' && !onboardingUi.scanResult) {
    command('scanlocalagents', '');
  } else if (onboardingUi.onboardTab === 'external' && !onboardingUi.onboardingKit) {
    command('refreshonboardkit', '');
  } else if (onboardingUi.onboardTab === 'manual') {
    requestAnimationFrame(() => document.getElementById('onboardCliKeyword')?.focus());
  }
}

function renderStandaloneModelsSection(opts = {}) {
  const compact = Boolean(opts.compact);
  const prov = getProvidersState();
  const items = Array.isArray(prov.items) ? prov.items : [];
  const gatewayPresets = Array.isArray(prov.gateway_presets) ? prov.gateway_presets : [];
  const activePid = activeWizardProviderId();
  const draft = onboardingUi.newConnectionDraft;
  const cur = (activePid === '__new__' && draft)
    ? {
        id: '__new__',
        label: draft.label || '自定义连接',
        protocol: draft.protocol || 'openai',
        custom_connection: true,
        base_url: draft.base_url || '',
        model: draft.default_model || '',
        models: draft.default_model ? [draft.default_model] : [],
        pinned_models: [],
        key_optional: Boolean(draft.key_optional),
        key_configured: false,
        key_masked: '',
        hint: draft.hint || '',
        capabilities: { model: true, efforts: ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'], speeds: ['standard', 'fast'], context_windows: ['128k', '200k', '400k', '1m'] },
      }
    : (items.find(x => x.id === activePid) || items[0] || { id: 'openai', label: 'OpenAI (GPT)', base_url: '', model: '', models: [], pinned_models: [], hint: '' });
  const configuredItems = items.filter(p => p && p.manually_configured);
  const vIcon = typeof providerIcon === 'function' ? providerIcon : () => ICONS.server;
  const pickerFn = typeof richPicker === 'function' ? richPicker : null;
  const pinnedList = Array.isArray(onboardingUi.draftPinnedModels) ? onboardingUi.draftPinnedModels : (Array.isArray(cur.pinned_models) ? cur.pinned_models : []);
  const formOpen = Boolean(onboardingUi.modelFormOpen);

  const headHtml = `<div class="lw-model-head">
    <div class="lw-subhead">
      <div>
        <div class="lw-model-title-row">
          <strong>${configuredItems.length ? `已添加独立模型 (${configuredItems.length})` : '独立模型 API'}</strong>
        </div>
        <small>${configuredItems.length ? '开启开关即可参与派工；支持自定义协议、上下文窗口、采样参数与额外请求头/体' : '默认不自动扫描环境变量与未接入端口，需手动添加接口后启用'}</small>
      </div>
    </div>
    ${formOpen
      ? `<button type="button" class="btn-sm subtle" data-cmd="closemodelform">收起表单</button>`
      : `<button type="button" class="btn-sm primary" data-cmd="openmodelform">+ 添加独立模型</button>`}
  </div>`;

  const gatewayStripHtml = gatewayPresets.length && (formOpen || configuredItems.length === 0)
    ? `<div class="lw-gateway-strip">
        <span class="lw-gateway-lbl">快速模板：</span>
        <div class="lw-gateway-chips">
          ${gatewayPresets.map(gp => `<button type="button" class="rc-preset-btn ${activePid === '__new__' && draft?.id === gp.id ? 'is-saved' : ''}" data-cmd="startnewmodelconn" data-key="${esc(gp.id)}" title="${esc(gp.hint || '')}">+ ${esc(gp.label)}</button>`).join('')}
        </div>
      </div>`
    : '';

  const protoLabelMap = {
    openai: 'OpenAI Chat',
    openai_responses: 'OpenAI Responses',
    anthropic: 'Anthropic',
    gemini: 'Gemini 原生',
  };

  const activeListHtml = configuredItems.length
    ? `<div class="lw-model-active-list">${configuredItems.map(p => {
        const wOn = Boolean(p.worker_enabled);
        const nextFlag = wOn ? '0' : '1';
        const pPinnedCount = Array.isArray(p.pinned_models) ? p.pinned_models.filter(x => x && x !== p.model).length : 0;
        const pProto = protoLabelMap[p.protocol || 'openai'] || 'OpenAI Chat';
        return `<div class="lw-agent-card ${wOn ? 'is-on' : ''}">
          <div class="lw-agent-main-row">
            <div class="lw-agent-lead">
              <span class="lw-agent-ico" aria-hidden="true">${vIcon(p.id, p.model, p.base_url)}</span>
              <div class="lw-agent-meta">
                <div class="lw-agent-title-row">
                  <strong>${esc(p.label)}</strong>
                  <span class="chip">${esc(pProto)}</span>
                  ${pPinnedCount ? `<span class="chip">+${pPinnedCount} 画布模型</span>` : ''}
                  <span class="lw-agent-state ${wOn ? 'is-on' : ''}">${wOn ? '可派工' : '未派工'}</span>
                </div>
                <small>${esc(p.model)}${p.context_window ? ` · ${esc(String(p.context_window).toUpperCase())}` : ''}${p.key_masked ? ` · Key ${esc(p.key_masked)}` : ''}${p.verified_at ? ' · 已验通' : ''}</small>
              </div>
            </div>
            <div class="lw-agent-ctrl lw-model-row-ctrl">
              <button type="button" class="btn-sm subtle" data-cmd="editmodelprovider" data-key="${esc(p.id)}">编辑</button>
              <button type="button" role="switch" aria-checked="${wOn ? 'true' : 'false'}" aria-label="独立派工开关 ${esc(p.label)}" class="ap-switch ${wOn ? 'is-on' : ''}" data-cmd="togglemodelworker" data-key="${esc(p.id)}:${nextFlag}"><span class="ap-switch-thumb" aria-hidden="true"></span></button>
            </div>
          </div>
        </div>`;
      }).join('')}</div>`
    : (!formOpen ? `<div class="lw-model-empty">
        <strong>暂未手动添加独立模型</strong>
        <p class="hint">独立模型默认不自动扫描。点击右上角「+ 添加独立模型」，或直接选用下方常见入口填入配置。</p>
        <div class="lw-model-empty-acts">
          <button type="button" class="btn-sm primary" data-cmd="openmodelform">+ 添加独立模型</button>
          <button type="button" class="btn-sm" data-cmd="startnewmodelconn" data-key="ollama">+ 本机 Ollama</button>
          <button type="button" class="btn-sm" data-cmd="startnewmodelconn" data-key="omlx">+ 本机 oMLX</button>
          <button type="button" class="btn-sm" data-cmd="startnewmodelconn" data-key="openrouter">+ OpenRouter</button>
        </div>
      </div>` : '');

  const providerOpts = [
    ...items.map(p => ({
      value: p.id,
      label: p.label,
      shortLabel: p.label,
      badge: p.ready ? (p.worker_enabled ? '已启用' : '已配置') : (p.custom_connection ? '自定义连接' : ''),
      dot: p.ready ? 'ok' : 'off',
      selected: p.id === cur.id,
    })),
    ...(draft ? [{ value: '__new__', label: `+ 新增：${draft.label}`, shortLabel: `+ ${draft.label}`, badge: '新建', badgeTone: 'accent', selected: cur.id === '__new__' }] : []),
    { value: '__new_custom__', label: '+ 新建自定义连接 / 任意兼容接口…', shortLabel: '+ 自定义连接', icon: 'plus', badge: '自由配置', selected: false, sepBefore: true },
  ];
  const presetModels = Array.isArray(cur.models) ? cur.models : [];
  const modelPresetOpts = [
    ...presetModels.map(m => ({ value: m, label: m, shortLabel: m, selected: cur.model === m })),
    ...(cur.model && !presetModels.includes(cur.model) ? [{ value: cur.model, label: cur.model, shortLabel: cur.model, selected: true }] : []),
  ];
  const keyPlaceholder = cur.key_configured && cur.key_masked
    ? `已保存 (${cur.key_masked})，留空则保持不变`
    : (cur.key_optional ? '已开启免 Key（或本机服务），需要时再填' : `填写 ${cur.env_key || 'API Key'}`);

  const testNote = (onboardingUi.lastTestInfo && onboardingUi.lastTestInfo.provider === cur.id)
    ? `<span class="lw-model-test-ok">✓ 连通测试通过 (${Number(onboardingUi.lastTestInfo.ms || 0)}ms)</span>`
    : (cur.last_error ? `<span class="lw-model-test-err">${esc(cur.last_error)}</span>` : '');

  const pinCandidates = Array.from(new Set([...presetModels, ...pinnedList])).filter(m => m && m !== cur.model).slice(0, 32);
  const ctxPresetList = ['32k', '64k', '128k', '200k', '256k', '400k', '512k', '1m', '2m'];
  const ctxLabels = typeof CTX_LABELS !== 'undefined'
    ? { '32k': '32K', '64k': '64K', '128k': '128K', '200k': '200K', '256k': '256K', '400k': '400K', '512k': '512K', '1m': '1M', '2m': '2M', ...CTX_LABELS }
    : { '32k': '32K', '64k': '64K', '128k': '128K', '200k': '200K', '256k': '256K', '400k': '400K', '512k': '512K', '1m': '1M', '2m': '2M' };
  const curCtx = String(cur.context_window || '').trim().toLowerCase();
  const isCustomCtx = Boolean(onboardingUi.customContextOpen || (curCtx && !ctxPresetList.includes(curCtx)));

  const advTags = [];
  if (cur.max_tokens) advTags.push(`max ${cur.max_tokens}`);
  if (cur.temperature !== null && cur.temperature !== undefined && cur.temperature !== '') advTags.push(`temp ${cur.temperature}`);
  if (cur.top_p !== null && cur.top_p !== undefined && cur.top_p !== '') advTags.push(`top_p ${cur.top_p}`);
  if (cur.thinking_budget) advTags.push(`think ${cur.thinking_budget}`);
  if (cur.timeout_sec) advTags.push(`${cur.timeout_sec}s`);
  if (cur.api_key_header) advTags.push(cur.api_key_header);
  if (cur.extra_headers && Object.keys(cur.extra_headers).length) advTags.push(`Headers×${Object.keys(cur.extra_headers).length}`);
  if (cur.extra_body && Object.keys(cur.extra_body).length) advTags.push(`Body×${Object.keys(cur.extra_body).length}`);
  if (cur.pricing && Object.keys(cur.pricing).length) advTags.push('自定义费率');
  const advHasData = advTags.length > 0;
  const advHeadersStr = cur.extra_headers && Object.keys(cur.extra_headers).length ? JSON.stringify(cur.extra_headers, null, 2) : '';
  const advBodyStr = cur.extra_body && Object.keys(cur.extra_body).length ? JSON.stringify(cur.extra_body, null, 2) : '';
  const advPrice = cur.pricing && typeof cur.pricing === 'object' ? cur.pricing : {};

  return `<div class="lw-model-hub ${compact ? 'is-compact' : ''}">
    ${headHtml}
    ${activeListHtml}
    ${gatewayStripHtml}
    ${formOpen ? `<div class="lw-model-form">
      <div class="lw-model-form-head">
        <div class="lw-model-form-head-row">
          <div>
            <strong>${cur.id === '__new__' ? `新建连接 · ${esc(cur.label)}` : (configuredItems.length ? '新增或修改独立模型配置' : '接入独立模型 API')}</strong>
            <small>${esc(cur.hint || '支持任意模型 ID、协议、上下文窗口、采样参数、额外 Header/Body 与费率设定')}</small>
          </div>
          <button type="button" class="btn-sm subtle" data-cmd="closemodelform">收起</button>
        </div>
      </div>
      <div class="lw-model-form-grid">
        <label class="lw-field">
          <span>模型提供方 / 连接</span>
          ${pickerFn ? pickerFn({
            id: 'standaloneProviderPicker',
            title: '选择模型提供方',
            ariaLabel: '选择模型提供方',
            layout: 'compact',
            extraClass: 'is-block select-pill-form',
            btnClass: 'ap-form-picker-btn',
            options: providerOpts,
          }) : ''}
        </label>
        <label class="lw-field">
          <span>快速填入预设 / 已拉取模型</span>
          ${pickerFn ? pickerFn({
            id: 'standaloneModelPreset',
            title: '选择预设或已拉取模型',
            ariaLabel: '选择预设或已拉取模型',
            layout: 'compact',
            extraClass: 'is-block select-pill-form',
            btnClass: 'ap-form-picker-btn',
            options: modelPresetOpts.length ? modelPresetOpts : [{ value: '', label: '暂无预设，请在下方自由填写', shortLabel: '自由输入', selected: true }],
          }) : ''}
        </label>
        <label class="lw-field">
          <span>连接显示名称</span>
          <input id="standaloneConnLabel" type="text" maxlength="40" value="${esc(cur.label || '')}" placeholder="如：OpenRouter / 公司内网网关">
        </label>
        <label class="lw-field">
          <span>接口协议</span>
          ${pickerFn ? pickerFn({
            id: 'standaloneConnProtocol',
            title: '选择接口协议',
            ariaLabel: '选择接口协议',
            layout: 'compact',
            extraClass: 'is-block select-pill-form',
            btnClass: 'ap-form-picker-btn',
            options: [
              { value: 'openai', label: 'OpenAI Chat Completions (/chat/completions)', shortLabel: 'OpenAI Chat', selected: (cur.protocol || 'openai') === 'openai' },
              { value: 'openai_responses', label: 'OpenAI Responses API (/responses)', shortLabel: 'OpenAI Responses', selected: cur.protocol === 'openai_responses' },
              { value: 'anthropic', label: 'Anthropic Messages (/messages)', shortLabel: 'Anthropic Messages', selected: cur.protocol === 'anthropic' },
              { value: 'gemini', label: 'Google Gemini 原生 (:generateContent)', shortLabel: 'Gemini 原生', selected: cur.protocol === 'gemini' },
            ],
          }) : ''}
        </label>
        <label class="lw-field lw-field-span">
          <span>主模型 ID（可自由输入任意模型名，不受预设限制）</span>
          <div class="lw-input-with-btn">
            <input id="standaloneModelInput" type="text" value="${esc(cur.model || '')}" placeholder="如 deepseek/deepseek-r1、claude-opus-4-5、qwen3:32b 或任意自定义 ID" autocomplete="off">
            <button type="button" class="btn-sm" data-cmd="fetchprovidermodels" data-key="${esc(cur.id)}">拉取列表</button>
          </div>
        </label>
        <label class="lw-field lw-field-span">
          <span>接口地址 (Base URL)</span>
          <input id="standaloneBaseUrl" type="url" value="${esc(cur.base_url || '')}" placeholder="https://api.openai.com/v1（或完整端点 URL）" autocomplete="off">
          <small class="lw-field-note">填根地址将自动按所选协议补全路径；直接填完整路径（如 /chat/completions 或 /responses）则原样请求</small>
        </label>
        <label class="lw-field lw-field-span">
          <span>API Key${cur.key_optional ? '（已勾选免 Key / 本机可留空）' : ''}</span>
          <input id="standaloneApiKey" type="password" value="" placeholder="${esc(keyPlaceholder)}" autocomplete="new-password">
        </label>
        <div class="lw-field lw-field-span">
          <span>同连接额外挂载模型（可自由输入任意模型 ID 加入画布切换，逗号分隔批量添加）</span>
          <div class="lw-pin-add-row">
            <input id="standalonePinInput" type="text" value="" placeholder="输入额外模型 ID（如 o4-mini, gemini-2.5-pro）后点添加" autocomplete="off">
            <button type="button" class="btn-sm" data-cmd="addpinnedmodel" data-key="${esc(cur.id)}">+ 添加</button>
          </div>
          ${(pinnedList.length || pinCandidates.length) ? `<div class="lw-pin-model-chips">
            ${pinCandidates.map(pm => {
              const isPinned = pinnedList.includes(pm);
              return `<button type="button" class="rc-preset-btn ${isPinned ? 'is-saved' : ''}" data-cmd="togglepinnedmodel" data-key="${esc(cur.id)}::${esc(pm)}">${isPinned ? '✓ ' : '+ '}${esc(pm)}</button>`;
            }).join('')}
          </div>` : ''}
        </div>
        ${(() => {
          const caps = cur.capabilities || {};
          const effs = Array.isArray(caps.efforts) && caps.efforts.length ? caps.efforts : ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];
          const allEfforts = Array.from(new Set(['none', 'minimal', ...effs, 'low', 'medium', 'high', 'xhigh', 'max'])).filter(e => e === 'none' || e === 'minimal' || effs.includes(e) || ['xhigh', 'max'].includes(e));
          const hasFast = Array.isArray(caps.speeds) && caps.speeds.includes('fast');
          const effMeta = typeof EFFORT_META !== 'undefined' ? EFFORT_META : { none: { short: '关闭' }, minimal: { short: '极低' }, low: { short: '低' }, medium: { short: '中' }, high: { short: '高' }, xhigh: { short: '超高' }, max: { short: '极深' } };
          const curEffOpts = [{ value: '', label: '默认（不强制）', shortLabel: '默认', selected: !cur.effort }, ...allEfforts.map(e => ({ value: e, label: effMeta[e]?.short || e, shortLabel: effMeta[e]?.short || e, selected: cur.effort === e }))];
          const ctxOpts = [
            { value: '', label: '自动', shortLabel: '自动', selected: !curCtx && !isCustomCtx },
            ...ctxPresetList.map(w => ({ value: w, label: ctxLabels[w] || w.toUpperCase(), shortLabel: ctxLabels[w] || w.toUpperCase(), selected: !isCustomCtx && curCtx === w })),
            { value: '__custom__', label: '自定义数值…', shortLabel: curCtx && !ctxPresetList.includes(curCtx) ? curCtx.toUpperCase() : '自定义', icon: 'compose', sepBefore: true, selected: isCustomCtx },
          ];
          return (pickerFn ? `<label class="lw-field"><span>默认思考深度</span>${pickerFn({
            id: 'standaloneEffort', title: '默认思考深度', ariaLabel: '默认思考深度', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn',
            options: curEffOpts,
          })}</label>` : '') +
          (pickerFn ? `<div class="lw-field"><span>上下文窗口</span>${pickerFn({
            id: 'standaloneContext', title: '上下文窗口', ariaLabel: '上下文窗口', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn',
            options: ctxOpts,
          })}${isCustomCtx ? `<input id="standaloneContextCustom" class="lw-ctx-custom-input" type="text" value="${esc(cur.context_window || '')}" placeholder="输入如 64k / 256k / 2m / 131072" autocomplete="off">` : ''}</div>` : '') +
          (hasFast && pickerFn ? `<label class="lw-field"><span>生成速度</span>${pickerFn({
            id: 'standaloneSpeed', title: '生成速度', ariaLabel: '生成速度', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn',
            options: [{ value: '', label: '标准速度', shortLabel: '标准', selected: !cur.speed || cur.speed === 'standard' }, { value: 'fast', label: '1.5× 加速模式', shortLabel: '1.5× 加速', selected: cur.speed === 'fast' }],
          })}</label>` : '');
        })()}
      </div>
      <details class="lw-model-adv"${advHasData ? ' open' : ''}>
        <summary>
          <span>高级推理、协议覆盖与费用参数</span>
          <small>${advTags.length ? esc(advTags.join(' · ')) : 'max_tokens / Temperature / Top P / Header / JSON Body / 费率'}</small>
        </summary>
        <div class="lw-adv-grid">
          <label class="lw-field">
            <span>最大输出 Token (max_tokens)</span>
            <input id="standaloneMaxTokens" type="number" min="1" max="200000" step="1" value="${cur.max_tokens ? esc(String(cur.max_tokens)) : ''}" placeholder="留空自动（4096–16384）">
          </label>
          <label class="lw-field">
            <span>温度 Temperature (0–2)</span>
            <input id="standaloneTemperature" type="number" min="0" max="2" step="0.05" value="${cur.temperature !== null && cur.temperature !== undefined && cur.temperature !== '' ? esc(String(cur.temperature)) : ''}" placeholder="留空默认 0.2">
          </label>
          <label class="lw-field">
            <span>Top P (0–1)</span>
            <input id="standaloneTopP" type="number" min="0" max="1" step="0.05" value="${cur.top_p !== null && cur.top_p !== undefined && cur.top_p !== '' ? esc(String(cur.top_p)) : ''}" placeholder="留空不传">
          </label>
          <label class="lw-field">
            <span>思考预算 Thinking Budget</span>
            <input id="standaloneThinkingBudget" type="number" min="256" max="128000" step="256" value="${cur.thinking_budget ? esc(String(cur.thinking_budget)) : ''}" placeholder="留空按思考深度映射">
          </label>
          <label class="lw-field">
            <span>请求超时 (秒)</span>
            <input id="standaloneTimeoutSec" type="number" min="10" max="900" step="5" value="${cur.timeout_sec ? esc(String(cur.timeout_sec)) : ''}" placeholder="90">
          </label>
          <label class="lw-field">
            <span>自定义鉴权 Header 名</span>
            <input id="standaloneAuthHeader" type="text" maxlength="64" value="${esc(cur.api_key_header || '')}" placeholder="留空自动（如 api-key / X-API-Key）" autocomplete="off">
          </label>
          <div class="lw-field lw-field-span lw-adv-toggles">
            <label class="lw-check-opt"><input id="standaloneKeyOptional" type="checkbox" ${cur.key_optional ? 'checked' : ''}><span>允许免填 API Key（适用于内网白名单 / 无鉴权本地端点）</span></label>
            <label class="lw-check-opt"><input id="standaloneUseCua" type="checkbox" ${cur.use_cua === false ? '' : 'checked'}><span>允许参与电脑操控与专属浏览器任务 (CUA)</span></label>
          </div>
          <label class="lw-field">
            <span>附加请求头 Extra Headers (JSON)</span>
            <textarea id="standaloneExtraHeaders" rows="2" placeholder='{"X-Custom-Tenant":"team-a"}'>${esc(advHeadersStr)}</textarea>
          </label>
          <label class="lw-field">
            <span>附加请求体 Extra Body (JSON)</span>
            <textarea id="standaloneExtraBody" rows="2" placeholder='{"seed":42,"stop":["DONE"]}'>${esc(advBodyStr)}</textarea>
          </label>
          <div class="lw-field lw-field-span">
            <span>模型单价预设（USD / 1M tokens · 同步写入用量成本核算）</span>
            <div class="lw-price-row">
              <label class="lw-price-cell"><small>输入 Input</small><input id="standalonePriceIn" type="number" min="0" step="0.001" value="${advPrice.input !== undefined ? esc(String(advPrice.input)) : ''}" placeholder="例 2.5"></label>
              <label class="lw-price-cell"><small>输出 Output</small><input id="standalonePriceOut" type="number" min="0" step="0.001" value="${advPrice.output !== undefined ? esc(String(advPrice.output)) : ''}" placeholder="例 10"></label>
              <label class="lw-price-cell"><small>缓存命中 Cache</small><input id="standalonePriceCache" type="number" min="0" step="0.001" value="${advPrice.cache_read !== undefined ? esc(String(advPrice.cache_read)) : ''}" placeholder="例 0.25"></label>
            </div>
          </div>
        </div>
      </details>
      <div class="lw-model-form-actions">
        <div class="lw-model-form-btns">
          ${(() => {
            const provSt = getProvidersState();
            const isLocalCur = Boolean(cur.is_local || /ollama|omlx|lmstudio/.test(String(cur.id || '').toLowerCase()) || /^https?:\/\/(?:127\.0\.0\.1|localhost)/i.test(String(cur.base_url || '')));
            const hasHigher = Boolean((provSt.enabled_cli_agents || []).length || (provSt.enabled_custom_agents || []).length || (provSt.items || []).some(p => p && p.ready && !p.is_local && p.id !== cur.id));
            if (isLocalCur && hasHigher) {
              return `<button type="button" class="btn-sm primary" data-cmd="saveprovideronly" data-key="${esc(cur.id)}">保存（仅手动调用）</button>
                <button type="button" class="btn-sm" data-cmd="saveprovider" data-key="${esc(cur.id)}">设为默认对话模型</button>`;
            }
            return `<button type="button" class="btn-sm primary" data-cmd="saveprovider" data-key="${esc(cur.id)}">保存并设为默认</button>
              <button type="button" class="btn-sm" data-cmd="saveprovideronly" data-key="${esc(cur.id)}">仅保存</button>`;
          })()}
          <button type="button" class="btn-sm" data-cmd="testprovider" data-key="${esc(cur.id)}">测试连通</button>
          ${cur.key_configured || cur.custom_connection ? `<button type="button" class="btn-sm subtle" data-cmd="deleteprovider" data-key="${esc(cur.id)}">${cur.custom_connection ? '删除连接' : '清除配置'}</button>` : ''}
        </div>
        ${testNote}
      </div>
    </div>` : ''}
  </div>`;
}

function renderLaunchWizardStepContent(step) {
  const sources = scoped(data?.sources || []);
  const devices = Array.isArray(data?.devices) ? data.devices : [];
  const hasEnabled = hasEnabledCliAgent();

  if (step === 1) {
    const gateNote = onboardingUi.gateMode
      ? `<div class="lw-gate-banner" role="alert">
          <span class="lw-gate-ico" aria-hidden="true">${ICONS.alert}</span>
          <div>
            <strong>${esc(onboardingUi.gateReason || '需要至少启用 1 个本机 Agent 或独立模型才能执行任务')}</strong>
            <small>开启下方任意 Agent 或保存独立模型后即可立即继续</small>
          </div>
        </div>`
      : (!hasEnabled && !onboardingUi.scanning
        ? `<div class="lw-req-note">${ICONS.alert}<span>请至少开启 1 个本机 Agent 或独立模型，才能进行任务派发与执行。</span></div>`
        : '');
    const activeTab = onboardingUi.step1Tab === 'model' ? 'model' : 'cli';
    const tabBar = `<div class="lw-wizard-tabs" role="tablist" aria-label="接入方式">
      <button type="button" role="tab" aria-selected="${activeTab === 'cli' ? 'true' : 'false'}" class="lw-wizard-tab ${activeTab === 'cli' ? 'is-active' : ''}" data-cmd="wizardtab" data-key="cli">本机 Agent</button>
      <button type="button" role="tab" aria-selected="${activeTab === 'model' ? 'true' : 'false'}" class="lw-wizard-tab ${activeTab === 'model' ? 'is-active' : ''}" data-cmd="wizardtab" data-key="model">独立模型 API</button>
    </div>`;
    const tabBody = activeTab === 'model'
      ? renderStandaloneModelsSection({ compact: true })
      : renderProviderHubSection({ compact: true, scanning: onboardingUi.scanning });
    return `<div class="lw-step-pane">${gateNote}${tabBar}${tabBody}</div>`;
  }

  return `<div class="lw-step-pane">
    <div class="lw-banner">
      <strong>按需连接扩展渠道（可选）</strong>
      <p>可先跳过此步直接开始使用，之后随时可在「接入与设置」中补充绑定。</p>
    </div>
    <div class="lw-channel-grid is-two-col">
      <article class="lw-ch-card">
        <div class="lw-ch-card-head"><strong>消息渠道（飞书 / 钉钉 / 邮箱）</strong>${statusChip(sources.length ? 'ok' : 'off', sources.length ? `已接 ${sources.length} 个` : '未连接')}</div>
        <p class="hint">自动接收群聊待办与工作线索，确认后再交给 Agent 处理。</p>
        <div class="lw-ch-acts">
          <button type="button" class="btn-sm" data-cmd="imsource">绑定飞书</button>
          <button type="button" class="btn-sm" data-cmd="source">添加其他来源</button>
        </div>
      </article>
      <article class="lw-ch-card">
        <div class="lw-ch-card-head"><strong>手机远程协同</strong>${statusChip(devices.length > 1 ? 'ok' : 'off', devices.length > 1 ? `已连 ${devices.length} 台` : '未配对')}</div>
        <p class="hint">同一局域网扫码即可在手机上派活、审批确认与查看产物。</p>
        <div class="lw-ch-acts">
          <button type="button" class="btn-sm" data-cmd="connectmobile">扫码连接手机</button>
        </div>
      </article>
    </div>
    <div class="lw-line-card">
      <div class="lw-line-head">
        <div><strong>工作区组织线</strong><small class="hint">按业务线隔离任务与知识；默认已有「个人工作」。</small></div>
      </div>
      <div class="lw-line-tags">${(data?.lines || []).map(l => `<span class="chip">${esc(l.name)}</span>`).join('')}</div>
      <div class="lw-line-add">
        <input id="wizardLineInput" type="text" placeholder="可选：新增业务线名称（例如 产品研发）…" autocomplete="off">
        <button type="button" class="btn-sm" data-cmd="wizardaddline">＋ 添加</button>
      </div>
    </div>
  </div>`;
}

function renderLaunchWizardBody() {
  const wrap = document.getElementById('launchWizardBody');
  if (!wrap) return;
  const hasEnabled = hasEnabledCliAgent();
  if (onboardingUi.gateMode) {
    const footHtml = `<div class="lw-foot">
      <button type="button" class="btn-sm subtle" data-cmd="closemodal">取消</button>
      <div class="lw-foot-nav">
        <button type="button" class="btn-sm primary" data-cmd="wizardgatecontinue" ${hasEnabled ? '' : 'disabled'}>已启用，继续执行 →</button>
      </div>
    </div>`;
    wrap.innerHTML = `${renderLaunchWizardStepContent(1)}${footHtml}`;
    if (typeof syncAllApPickers === 'function') syncAllApPickers(modal);
    return;
  }

  const step = Math.max(1, Math.min(2, Number(onboardingUi.step || 1)));
  const stepperHtml = `<div class="lw-stepper-v2" role="tablist" aria-label="初始化步骤">
    <button type="button" class="lw-step-node ${step === 1 ? 'is-active' : 'is-done'}" data-cmd="wizardstep" data-key="1">
      <span class="lw-step-num">${step > 1 ? '✓' : '1'}</span>
      <span class="lw-step-txt">启用 Agent<em class="lw-step-tag is-req">必选</em></span>
    </button>
    <span class="lw-step-line ${step > 1 ? 'is-done' : ''}" aria-hidden="true"></span>
    <button type="button" class="lw-step-node ${step === 2 ? 'is-active' : ''}" data-cmd="wizardstep" data-key="2" ${hasEnabled ? '' : 'disabled'}>
      <span class="lw-step-num">2</span>
      <span class="lw-step-txt">扩展连接<em class="lw-step-tag">可选</em></span>
    </button>
  </div>`;

  const nextBtnLabel = hasEnabled ? '下一步 →' : '请先开启至少 1 个 Agent 或模型';
  const footHtml = `<div class="lw-foot">
    <button type="button" class="btn-sm subtle" data-cmd="wizarddismiss">先逛逛（暂不派工）</button>
    <div class="lw-foot-nav">
      ${step === 2 ? `<button type="button" class="btn-sm" data-cmd="wizardstep" data-key="1">← 上一步</button>` : ''}
      ${step === 1
        ? `<button type="button" class="btn-sm primary" data-cmd="wizardstep" data-key="2" ${hasEnabled ? '' : 'disabled'}>${nextBtnLabel}</button>`
        : `<button type="button" class="btn-sm primary" data-cmd="wizardfinish">开始使用 Veeco</button>`}
    </div>
  </div>`;
  wrap.innerHTML = `${stepperHtml}${renderLaunchWizardStepContent(step)}${footHtml}`;
  if (typeof syncAllApPickers === 'function') syncAllApPickers(modal);
}

function openLaunchWizard(initialStep = 1) {
  onboardingUi.gateMode = false;
  onboardingUi.gateReason = '';
  onboardingUi.onGateReady = null;
  let targetStep = Math.max(1, Math.min(2, Number(initialStep || data?.onboarding?.step || 1)));
  if (targetStep === 2 && !hasEnabledCliAgent()) targetStep = 1;
  onboardingUi.step = targetStep;
  show('欢迎使用 Veeco', '<div id="launchWizardBody"></div>');
  modal.classList.add('launch-wizard-modal');
  if (targetStep === 1 && !onboardingUi.hasScanned) {
    triggerWizardAgentScan(false);
  } else {
    renderLaunchWizardBody();
  }
}

function openAgentRequiredGate(reason, onReady) {
  onboardingUi.gateMode = true;
  onboardingUi.gateReason = String(reason || '请先开启至少 1 个本机 Agent 或独立模型才能执行任务');
  onboardingUi.onGateReady = typeof onReady === 'function' ? onReady : null;
  onboardingUi.step = 1;
  show('开启 Agent 后继续', '<div id="launchWizardBody"></div>');
  modal.classList.add('launch-wizard-modal');
  if (!onboardingUi.hasScanned) {
    triggerWizardAgentScan(false);
  } else {
    renderLaunchWizardBody();
  }
}

function ensureAgentReadyForAction(reason, resumeFn) {
  if (hasEnabledCliAgent()) return true;
  openAgentRequiredGate(reason || '尚未启用任何 Agent 或独立模型，开启后即可立即开始执行', resumeFn);
  return false;
}
