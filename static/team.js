'use strict';
function teamUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

const teamState = {
  loading: false,
  loaded: false,
  busy: false,
  feishuBusy: false,
  error: '',
  hubUrlDraft: '',
  setupPanel: '', // '' | 'join' | 'create' | 'feishu_app'
  feishuOAuth: null, // { verification_url, user_code, device_code, expires_in }
  selectedOrgId: '',
  section: 'hub', // 'hub' | 'kb' | 'lines' | 'members' | 'capabilities'
  kbTier: 'local_private', // 'local_private' | 'feishu_personal' | 'feishu_team'
  proxyBusy: false,
  proxyAutoScanned: false,
  proxyFilter: 'focus', // 'focus' | 'urgent' | 'reply' | 'task' | 'fyi' | 'filtered' | 'done'
  proxyQuery: '',
  proxySelectedId: '',
  proxyChatOpen: false,
  proxyDraftEdits: {},
  proxyMsgExpanded: new Set(),
  proxyScopeOAuth: null, // { scopes, verification_url, user_code, device_code, expires_in }
  proxyScopeConsoleUrl: '',
  proxyScopeChecking: false,
  proxyPendingReply: null, // { id, draft, rev }
  kbBusy: false,
  openFolds: new Set(),
  lastInvite: null,
  overview: {
    node_id: '',
    orgs: [],
    directories: {},
    lines: [],
    inbound_pending: [],
    inbound_recent: [],
    outbound: [],
    outbox_pending: 0,
    connections: {},
    feishu: null,
    feishu_proxy: null,
    kb: null,
  },
};

const TEAM_SECTIONS = [
  { id: 'hub', group: 'collab', label: '飞书与代理配置', shortLabel: '飞书配置', icon: 'feishu' },
  { id: 'kb', group: 'collab', label: '知识与经验库', shortLabel: '知识库', icon: 'book' },
  { id: 'lines', group: 'collab', label: '共享工作线', shortLabel: '共享线', icon: 'folder' },
  { id: 'members', group: 'org', label: '成员与角色', shortLabel: '成员', icon: 'users' },
  { id: 'capabilities', group: 'org', label: '职责路由', shortLabel: '职责', icon: 'branch' },
];

function _teamEsc(v) {
  return typeof esc === 'function'
    ? esc(v)
    : String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function _teamIcon(name) {
  if (typeof ICONS !== 'undefined' && ICONS[name]) return ICONS[name];
  if (typeof ICONS !== 'undefined' && ICONS.globe) return ICONS.globe;
  return '';
}

function _teamInitial(name) {
  const s = String(name || '').trim();
  if (!s) return 'T';
  return Array.from(s)[0].toUpperCase();
}

function _teamSelectedOrg() {
  const orgs = teamState.overview?.orgs || [];
  if (!orgs.length) return null;
  const hit = orgs.find(o => o.org_id === teamState.selectedOrgId);
  if (hit) return hit;
  teamState.selectedOrgId = orgs[0].org_id;
  return orgs[0];
}

function _teamActiveSection() {
  return TEAM_SECTIONS.some(s => s.id === teamState.section) ? teamState.section : 'hub';
}

function _teamFoldAttrs(foldKey) {
  const k = String(foldKey || '').trim();
  if (!k) return '';
  return ` data-team-fold="${_teamEsc(k)}" data-disclosure="${_teamEsc(k)}"${teamState.openFolds.has(k) ? ' open' : ''}`;
}

function _teamFmtTime(ts) {
  if (!ts) return '';
  if (typeof time === 'function') return time(ts);
  try {
    return new Date(Number(ts) * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

function _teamStatusLabel(st) {
  const map = {
    draft_confirm: '待确认发出',
    queued_outbox: '发送中',
    routed: '等待同事回复',
    delivered_to_peer: '已送达同事',
    distilling: '同事整理中',
    awaiting_peer_owner: teamUiText('待拍板'),
    answered: '已答复',
    closed: '已完成并唤醒',
    rejected: '已退回',
    expired: '已超时回退',
    canceled: teamUiText('已取消'),
    failed_fallback: '已转由自己处理',
  };
  return map[st] || st || '';
}

function _teamRoleLabel(role) {
  const map = {
    owner: '创建者',
    admin: '管理员',
    member: '成员',
    guest: '访客',
  };
  return map[role] || role || '成员';
}

function _teamOpenExternal(url) {
  const target = String(url || '').trim();
  if (!target) return;
  try {
    if (window.veecoDesktop?.openExternal) {
      window.veecoDesktop.openExternal(target);
      return;
    }
  } catch {}
  try {
    window.open(target, '_blank', 'noopener,noreferrer');
  } catch {}
}

let _teamLoadPromise = null;

async function loadTeamOverview(force = false) {
  if (_teamLoadPromise) {
    await _teamLoadPromise;
    if (!force) return;
  }
  if (teamState.loaded && !force) return;
  teamState.loading = true;
  teamState.error = '';
  const run = (async () => {
    try {
      const res = await api('/api/team/overview');
      if (res && typeof res === 'object') {
        teamState.overview = res;
        teamState.loaded = true;
        if (!teamState.selectedOrgId && (res.orgs || []).length) {
          teamState.selectedOrgId = res.orgs[0].org_id;
        }
        _maybeAutoFirstProxyScan();
      }
    } catch (err) {
      teamState.error = String(err?.message || err || '加载团队协作数据失败');
    } finally {
      teamState.loading = false;
      _teamLoadPromise = null;
      if (typeof render === 'function') render();
    }
  })();
  _teamLoadPromise = run;
  return run;
}

function _applyTeamOverviewResponse(res) {
  if (res?.overview) {
    const prevFeishu = teamState.overview?.feishu || null;
    const prevProxy = teamState.overview?.feishu_proxy || null;
    const prevKb = teamState.overview?.kb || null;
    teamState.overview = res.overview;
    if (!teamState.overview.feishu && (res.feishu || prevFeishu)) {
      teamState.overview.feishu = res.feishu || prevFeishu;
    }
    if (!teamState.overview.feishu_proxy && (res.proxy || prevProxy)) {
      teamState.overview.feishu_proxy = res.proxy || prevProxy;
    }
    if (!teamState.overview.kb && (res.kb || prevKb)) {
      teamState.overview.kb = res.kb || prevKb;
    }
    teamState.loaded = true;
    if (res.org?.org_id) teamState.selectedOrgId = res.org.org_id;
  } else {
    if (res?.feishu && teamState.overview) teamState.overview.feishu = res.feishu;
    if (res?.proxy && teamState.overview) teamState.overview.feishu_proxy = res.proxy;
    if (res?.kb && teamState.overview) teamState.overview.kb = res.kb;
  }
}

function _renderTeamTopbarActionsHtml(org, sec) {
  if (!org) {
    return `<button type="button" class="btn-sm" data-cmd="teamrefresh">${_teamIcon('refresh')}<span>${teamUiText('刷新')}</span></button>`;
  }
  const isAdmin = org.role === 'owner' || org.role === 'admin';
  const syncBtn = `<button type="button" class="btn-sm" data-cmd="teamsync" data-key="${_teamEsc(org.org_id)}" ${teamState.busy ? 'disabled' : ''}>${_teamIcon('refresh')}<span>同步</span></button>`;
  if (sec === 'proxy') {
    if (teamState.proxyChatOpen) return '';
    return (
      `<button type="button" class="btn-sm" data-cmd="fproxyopenchats">${_teamIcon('listFilter')}<span>管理会话</span></button>` +
      `<button type="button" class="btn-sm" data-cmd="fproxyopenpolicy">${_teamIcon('sliders')}<span>自治策略</span></button>`
    );
  }
  if (sec === 'kb') {
    return (
      `<button type="button" class="btn-sm" data-cmd="fkbopeninit" data-key="${_teamEsc(teamState.kbTier === 'local_private' ? 'feishu_team' : teamState.kbTier)}">${_teamIcon('folderPlus')}<span>绑定飞书目录</span></button>` +
      `<button type="button" class="btn-sm primary" data-cmd="fkbopennew"><span>＋ 记录经验</span></button>`
    );
  }
  if (sec === 'members') {
    return (
      syncBtn +
      (isAdmin ? `<button type="button" class="btn-sm" data-cmd="teamopenfeishu" data-key="${_teamEsc(org.org_id)}"><span>＋ 飞书成员</span></button>` : '') +
      (isAdmin ? `<button type="button" class="btn-sm primary" data-cmd="teaminvite" data-key="${_teamEsc(org.org_id)}"><span>邀请成员</span></button>` : '')
    );
  }
  if (sec === 'capabilities') {
    return (
      syncBtn +
      (isAdmin ? `<button type="button" class="btn-sm primary" data-cmd="teamopencap" data-key="${_teamEsc(org.org_id)}"><span>＋ 配置职责</span></button>` : '')
    );
  }
  if (sec === 'lines') {
    return (
      syncBtn +
      (isAdmin ? `<button type="button" class="btn-sm primary" data-cmd="teamopensharedline" data-key="${_teamEsc(org.org_id)}"><span>＋ 新建共享线</span></button>` : '')
    );
  }
  if (sec === 'hub') {
    return (
      syncBtn +
      `<button type="button" class="btn-sm primary" data-cmd="teamopenaddorg"><span>＋ 加入/${teamUiText('新建团队')}</span></button>`
    );
  }
  return (
    syncBtn +
    `<button type="button" class="btn-sm primary" data-cmd="teamopenask" data-key="${_teamEsc(org.org_id)}"><span>发起提问</span></button>`
  );
}

function renderTeamSettingsActionsHtml() {
  return _renderTeamTopbarActionsHtml(_teamSelectedOrg(), _teamActiveSection());
}

function _renderTeamInboundCardHtml(inq, { compact = false } = {}) {
  const card = inq.distilled_card || {};
  const opts = Array.isArray(card.options) && card.options.length
    ? card.options
    : (Array.isArray(inq.suggested_options) ? inq.suggested_options : []);
  const hits = Array.isArray(card.peer_context_hits) ? card.peer_context_hits : [];
  const isL2 = card.triage_level === 'L2_SENSITIVE_GUARD';
  const isDemo = Boolean(card.is_demo) || String(inq.id || '').startsWith('demo_inq_');
  const urgMap = { blocking: '阻塞确认', normal: '常规确认', low: '参考确认' };
  const urgText = urgMap[inq.urgency] || teamUiText('待拍板');
  const recIdx = Number.isInteger(card.recommended_option_index) ? card.recommended_option_index : 0;

  return `<section class="ap-qa-card team-inq-card${isL2 ? ' is-high-risk' : ' is-ready'}${compact ? ' is-compact' : ''}${isDemo ? ' is-demo' : ''}" data-team-inq="${_teamEsc(inq.id)}" data-team-rev="${_teamEsc(inq.revision || 1)}">
    <header class="ap-plan-head">
      <div class="ap-plan-head-l">
        <span class="ap-plan-pill ${isL2 ? 'is-high' : 'is-ready'}"><span>${isL2 ? '敏感拦截警示' : (isDemo ? '本地演练' : _teamEsc(urgText))}</span></span>
        <span class="chip">${_teamEsc(inq.org_name || teamUiText('团队'))}</span>
        <span class="chip">来自 ${_teamEsc(inq.peer_display_name || '同事')}</span>
        ${inq.target_capability_slug ? `<span class="chip">#${_teamEsc(inq.target_capability_slug)}</span>` : ''}
      </div>
      <span class="hint">${inq.source_task_title ? `任务：${_teamEsc(inq.source_task_title)}` : _teamFmtTime(inq.created_at)}</span>
    </header>
    ${isL2 ? `<div class="team-l2-banner">检测到高敏/越权关键词（${_teamEsc((card.safety_reasons || []).join(', '))}），已自动阻断共享上下文检索，请审慎核验或退回。</div>` : ''}
    <p class="ap-qa-question">${_teamEsc(inq.question)}</p>
    ${inq.context_summary ? `<div class="ap-qa-context"><p class="ap-qa-context-txt">${_teamEsc(inq.context_summary)}</p></div>` : ''}
    ${hits.length ? `<div class="team-hits-box"><div class="team-hits-label">参考共享上下文（仅来自共享工作线）</div>${hits.map(h => {
      const titleTxt = String(h.title || '共享记录').trim();
      const excerptTxt = String(h.excerpt || '').trim();
      const showExcerpt = excerptTxt && excerptTxt !== titleTxt;
      return `<div class="team-hit-row"><strong>${_teamEsc(titleTxt)}</strong>${showExcerpt ? `<span>${_teamEsc(excerptTxt)}</span>` : ''}</div>`;
    }).join('')}</div>` : ''}
    <form class="team-answer-form" data-team-inq="${_teamEsc(inq.id)}" data-team-rev="${_teamEsc(inq.revision || 1)}">
      ${opts.length ? `<div class="ap-plan-q-opts">${opts.map((opt, idx) => {
        const lbl = typeof opt === 'string' ? opt : String(opt.label || '');
        const det = typeof opt === 'object' ? String(opt.detail || '') : '';
        const isSel = idx === recIdx && !isL2;
        return `<button type="button" class="ap-mcq-opt${isSel ? ' is-selected' : ''}${opt.recommended ? ' is-rec' : ''}" data-team-opt="${idx}" data-team-opt-label="${_teamEsc(lbl)}">
          <span class="ap-mcq-opt-main">
            <span class="ap-mcq-opt-lbl">${_teamEsc(lbl)}</span>
            ${det ? `<span class="ap-mcq-opt-detail">${_teamEsc(det)}</span>` : ''}
          </span>
          ${opt.recommended ? `<span class="ap-rec-tag"><span>${teamUiText('推荐')}</span></span>` : ''}
        </button>`;
      }).join('')}</div>` : ''}
      <div class="ap-qa-input-row">
        <input type="text" class="ap-plan-inline-inp" name="answer_text" maxlength="1600" value="${_teamEsc(card.draft_answer || (opts[recIdx]?.label || ''))}" placeholder="输入拍板结论或补充说明…">
        <button type="button" class="btn-sm subtle" data-cmd="teamreject" data-key="${_teamEsc(inq.id)}" data-rev="${_teamEsc(inq.revision || 1)}">${isDemo ? '关闭演练' : '退回'}</button>
        <button type="submit" class="btn-sm primary">${isDemo ? '确认拍板（本地演练）' : '确认拍板并回传'}</button>
      </div>
    </form>
  </section>`;
}

function _renderTeamOutboundRowHtml(inq) {
  const isDraft = inq.status === 'draft_confirm';
  const isActive = ['draft_confirm', 'queued_outbox', 'routed', 'delivered_to_peer', 'awaiting_peer_owner'].includes(inq.status);
  const redactions = inq.distilled_card?.redactions || [];
  const hasSensitive = Boolean(inq.distilled_card?.has_sensitive_match);
  const ansText = inq.answer?.answer_text || inq.answer?.reason_text || '';
  return `<div class="team-out-card">
    <div class="team-out-head">
      <div class="team-out-meta">
        <span class="chip">${_teamEsc(_teamStatusLabel(inq.status))}</span>
        ${inq.target_capability_slug ? `<span class="chip">#${_teamEsc(inq.target_capability_slug)}</span>` : ''}
        ${inq.peer_display_name ? `<span class="chip">→ ${_teamEsc(inq.peer_display_name)}</span>` : ''}
        ${hasSensitive ? '<span class="chip warn">含敏感信息 · 须确认</span>' : (redactions.length ? `<span class="chip">已脱敏 ${redactions.length} 处</span>` : '')}
      </div>
      <span class="hint">${_teamFmtTime(inq.updated_at || inq.created_at)}</span>
    </div>
    <div class="team-out-q">${_teamEsc(inq.question)}</div>
    ${inq.context_summary ? `<div class="team-out-ctx">${_teamEsc(inq.context_summary)}</div>` : ''}
    ${ansText ? `<div class="team-out-ans"><strong>${teamUiText('回复')}：</strong>${_teamEsc(ansText)}</div>` : ''}
    ${isActive ? `<div class="team-out-acts">
      ${isDraft ? `<button type="button" class="btn-sm primary" data-cmd="teamsend" data-key="${_teamEsc(inq.id)}" data-rev="${_teamEsc(inq.revision || 1)}">确认发送给同事</button>` : ''}
      <button type="button" class="btn-sm subtle" data-cmd="teamcancel" data-key="${_teamEsc(inq.id)}">取消并转为自己拍板</button>
    </div>` : ''}
  </div>`;
}

function _renderFeishuOAuthPanelHtml() {
  const oa = teamState.feishuOAuth;
  if (!oa) return '';
  return `<div class="team-oauth-panel">
    <div class="team-oauth-head">
      <span class="team-pulse-dot" aria-hidden="true"></span>
      <strong>请在飞书页面确认授权</strong>
    </div>
    <p class="team-oauth-desc">已为你打开飞书授权确认页，完成扫码或点击同意后，点下方按钮即可自动启用团队空间。</p>
    ${oa.user_code ? `<div class="team-oauth-code"><span>确认码</span><code>${_teamEsc(oa.user_code)}</code></div>` : ''}
    <div class="team-oauth-acts">
      <button type="button" class="btn-sm primary" data-cmd="teamfeishocomplete" ${teamState.feishuBusy ? 'disabled' : ''}>${teamState.feishuBusy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在完成连接…</span>' : '我已完成授权，继续连接'}</button>
      <button type="button" class="btn-sm" data-cmd="teamfeishoreopen">重新打开授权页</button>
      <button type="button" class="btn-sm subtle" data-cmd="teamfeishocancel">${teamUiText('取消')}</button>
    </div>
  </div>`;
}

function _renderFeishuAppFormHtml({ compact = false } = {}) {
  return `<form id="teamFeishuAppForm" class="team-inline-form${compact ? ' is-compact' : ''}">
    <div class="team-inline-form-head">
      <strong>使用飞书企业应用连接</strong>
      <button type="button" class="team-text-btn" data-cmd="teamsetuppanel" data-key="">${teamUiText('收起')}</button>
    </div>
    <p class="team-inline-form-desc">填入飞书自建应用凭证后，内置 Org Hub 会自动建立飞书长连接（免公网域名/回调 URL）：在飞书后台开启「Bot」、开通消息权限并在「Events &amp; Callbacks」勾选长连接订阅 <code>card.action.trigger</code> 发布即可收发交互卡片 2.0。</p>
    <div class="team-field-grid">
      <label class="team-field">
        <span>App ID</span>
        <input type="text" name="app_id" maxlength="80" placeholder="cli_..." required>
      </label>
      <label class="team-field">
        <span>App Secret</span>
        <input type="password" name="app_secret" maxlength="160" placeholder="填入应用密钥" required>
      </label>
    </div>
    <div class="team-form-foot">
      <button type="submit" class="btn-sm primary" ${teamState.feishuBusy ? 'disabled' : ''}>${teamState.feishuBusy ? '正在验证并连接…' : '验证并连接飞书'}</button>
    </div>
  </form>`;
}

function _renderSecondarySetupFormHtml(mode, { inModal = false } = {}) {
  const isJoin = mode === 'join';
  const feishu = teamState.overview?.feishu || {};
  const defaultName = feishu.user_label || '';
  return `<form id="teamSetupForm" class="team-inline-form${inModal ? ' is-modal' : ''}" data-setup-mode="${isJoin ? 'join' : 'create'}">
    ${inModal ? `<div class="team-mode-tabs" role="tablist">
      <button type="button" class="team-tab-btn${!isJoin ? ' is-active' : ''}" data-cmd="teamsetupmode" data-key="create">创建新团队</button>
      <button type="button" class="team-tab-btn${isJoin ? ' is-active' : ''}" data-cmd="teamsetupmode" data-key="join">${teamUiText('凭邀请码加入')}</button>
    </div>` : `<div class="team-inline-form-head">
      <strong>${isJoin ? '凭邀请码加入团队' : '创建团队空间'}</strong>
      <button type="button" class="team-text-btn" data-cmd="teamsetuppanel" data-key="">${teamUiText('收起')}</button>
    </div>`}
    ${isJoin
      ? `<label class="team-field">
          <span>团队邀请码</span>
          <input type="text" name="invite_code" maxlength="120" placeholder="粘贴同事发来的邀请码" required>
        </label>
        <label class="team-field">
          <span>你的名字</span>
          <input type="text" name="display_name" maxlength="64" value="${_teamEsc(defaultName)}" placeholder="同事在协同卡片中看到的称呼" required>
        </label>
        <details class="team-adv-fold"${_teamFoldAttrs(inModal ? 'team-setup-join-modal-adv' : 'team-setup-join-adv')}>
          <summary>连接其他团队服务器（可选）</summary>
          <label class="team-field team-adv-field">
            <span>团队服务器地址</span>
            <input type="url" name="hub_url" value="${_teamEsc(teamState.hubUrlDraft)}" placeholder="默认留空，仅加入他人自建服务时填写">
          </label>
        </details>
        <div class="team-form-foot">
          <button type="submit" class="btn-sm primary" ${teamState.busy ? 'disabled' : ''}>${teamState.busy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加入…</span>' : '加入团队'}</button>
        </div>`
      : `<label class="team-field">
          <span>团队名称</span>
          <input type="text" name="name" maxlength="80" placeholder="例如：产品研发组" required>
        </label>
        <label class="team-field">
          <span>你的名字</span>
          <input type="text" name="owner_display_name" maxlength="64" value="${_teamEsc(defaultName)}" placeholder="例如：林默" required>
        </label>
        <details class="team-adv-fold"${_teamFoldAttrs(inModal ? 'team-setup-create-modal-adv' : 'team-setup-create-adv')}>
          <summary>更多选项（可选）</summary>
          <label class="team-field team-adv-field">
            <span>首个共享工作线</span>
            <input type="text" name="default_shared_line_name" maxlength="64" value="团队协作线">
          </label>
          <label class="team-field team-adv-field">
            <span>自定义团队服务器地址</span>
            <input type="url" name="hub_url" value="${_teamEsc(teamState.hubUrlDraft)}" placeholder="留空则自动启用本机内置服务">
          </label>
        </details>
        <div class="team-form-foot">
          <button type="submit" class="btn-sm primary" ${teamState.busy ? 'disabled' : ''}>${teamState.busy ? '正在创建…' : '创建并进入'}</button>
        </div>`}
  </form>`;
}

function _renderTeamSetupHtml() {
  const feishu = teamState.overview?.feishu || {};
  const feishuReady = Boolean(feishu.ready);
  const feishuLabel = feishu.user_label || (feishu.app_configured ? '企业应用已就绪' : '');
  const panel = teamState.setupPanel;

  let activeBody = '';
  if (teamState.feishuOAuth) {
    activeBody = _renderFeishuOAuthPanelHtml();
  } else if (panel === 'feishu_app') {
    activeBody = _renderFeishuAppFormHtml();
  } else {
    const ctaText = teamState.feishuBusy
      ? '正在连接飞书并准备空间…'
      : (feishu.user_logged_in && feishuLabel ? `一键用飞书连接（${feishuLabel}）` : teamUiText('一键连接飞书'));
    const ctaSub = feishu.user_logged_in
      ? '已检测到本机飞书登录态，点击即可开启团队协作并关联身份'
      : (feishu.app_configured
        ? '已检测到本机飞书应用凭证，点击即可自动开启团队空间'
        : teamUiText('点击后一键完成飞书授权，无需手动部署服务或填写地址'));

    activeBody = `<div class="team-feishu-primary">
      ${feishuReady ? `<div class="team-feishu-detected">
        <span class="team-conn-dot is-ok" aria-hidden="true"></span>
        <span>已识别飞书${feishuLabel ? ` · ${_teamEsc(feishuLabel)}` : ''}</span>
      </div>` : ''}
      <button type="button" class="team-feishu-hero-btn" data-cmd="teamconnectfeishu" ${teamState.feishuBusy || teamState.busy ? 'disabled' : ''}>
        <span class="team-feishu-hero-l">
          <span class="team-feishu-hero-ico" aria-hidden="true">${_teamIcon('feishu')}</span>
          <span class="team-feishu-hero-txt">${_teamEsc(ctaText)}</span>
        </span>
        <span class="team-feishu-hero-arr" aria-hidden="true">${_teamIcon('arrowRight')}</span>
      </button>
      <div class="team-feishu-subrow">
        <span class="team-feishu-sub">${_teamEsc(ctaSub)}</span>
        ${!feishu.app_configured ? `<button type="button" class="team-text-btn" data-cmd="teamsetuppanel" data-key="feishu_app">${teamUiText('改用企业应用凭证')}</button>` : ''}
      </div>
    </div>`;
  }

  return `<div class="team-onboard-stage">
    <div class="team-onboard-hero">
      <div class="team-lockup" aria-hidden="true">
        <span class="team-lockup-tile is-veeco">${_teamIcon('logo')}</span>
        <span class="team-lockup-bridge"><i></i><i></i><i></i></span>
        <span class="team-lockup-tile is-feishu">${_teamIcon('feishu')}</span>
      </div>
      <h2>${teamUiText('连接飞书，开启团队协作')}</h2>
      <p class="team-onboard-lead">${teamUiText('Agent 遇到跨职能缺口自动找对人提问，同事 3 秒点选即唤醒任务；你的个人工作线始终保持私密。')}</p>
    </div>

    <div class="team-connect-card">
      ${teamState.error ? `<div class="team-l2-banner">${_teamEsc(teamState.error)}</div>` : ''}
      ${activeBody}

      <div class="team-divider" role="separator"><span>${teamUiText('或者')}</span></div>

      <div class="team-alt-actions">
        <button type="button" class="team-alt-btn${panel === 'join' ? ' is-active' : ''}" data-cmd="teamsetuppanel" data-key="${panel === 'join' ? '' : 'join'}">
          ${_teamIcon('link')}
          <span>${teamUiText('凭邀请码加入')}</span>
        </button>
        <button type="button" class="team-alt-btn${panel === 'create' ? ' is-active' : ''}" data-cmd="teamsetuppanel" data-key="${panel === 'create' ? '' : 'create'}">
          ${_teamIcon('plus')}
          <span>${teamUiText('创建空白团队')}</span>
        </button>
      </div>

      ${panel === 'join' || panel === 'create' ? _renderSecondarySetupFormHtml(panel) : ''}
    </div>

    <div class="team-value-strip">
      <div class="team-value-item">
        <span class="team-value-ico" aria-hidden="true">${_teamIcon('lock')}</span>
        <strong>${teamUiText('个人默认私密')}</strong>
        <p>${teamUiText('仅你显式开启共享的工作线参与协作，本地路径与密钥自动脱敏。')}</p>
      </div>
      <div class="team-value-item">
        <span class="team-value-ico" aria-hidden="true">${_teamIcon('chat')}</span>
        <strong>${teamUiText('飞书内 3 秒拍板')}</strong>
        <p>${teamUiText('没装客户端的同事直接在飞书收交互卡片，点一下就能推进任务。')}</p>
      </div>
      <div class="team-value-item">
        <span class="team-value-ico" aria-hidden="true">${_teamIcon('branch')}</span>
        <strong>${teamUiText('按职责自动找人')}</strong>
        <p>${teamUiText('绑定职责标签后，跨部门确认自动路由给负责人，不再满群追问。')}</p>
      </div>
    </div>
  </div>`;
}

function _renderTeamInviteBannerHtml(org) {
  if (!teamState.lastInvite || teamState.lastInvite.org_id !== org.org_id) return '';
  return `<div class="team-invite-banner">
    <div class="team-invite-txt">
      <strong>邀请码已生成</strong>
      <span class="hint">（${_teamEsc(_teamRoleLabel(teamState.lastInvite.preset_role))} · 可用 ${teamState.lastInvite.max_uses} 次）</span>
      <code>${_teamEsc(teamState.lastInvite.invite_code)}</code>
    </div>
    <button type="button" class="btn-sm" data-cmd="teamcopyinvite" data-key="${_teamEsc(teamState.lastInvite.invite_code)}">${_teamIcon('copy')}<span>${teamUiText('复制')}</span></button>
  </div>`;
}

function _teamGuideDismissedKey(orgId) {
  return `veeco.teamGuideDismissed.v1.${String(orgId || 'default')}`;
}

function _isTeamGuideDismissed(orgId) {
  try {
    return localStorage.getItem(_teamGuideDismissedKey(orgId)) === '1';
  } catch {
    return false;
  }
}

function _renderTeamQuickstartHtml(org, ov, dir) {
  if (!org || _isTeamGuideDismissed(org.org_id)) return '';
  const localLines = ov.lines || [];
  const sharedLines = dir.shared_lines || [];
  const defaultSharedLine = sharedLines[0] || null;
  const boundLines = localLines.filter(ln => ln.share_scope === 'org_shared' && ln.org_id === org.org_id);
  const members = dir.members || [];
  const peers = members.filter(m => m.id !== org.member_id);
  const inboundPending = ov.inbound_pending || [];
  const inboundRecent = ov.inbound_recent || [];
  const outboundList = ov.outbound || [];
  const feishu = ov.feishu || {};
  const isAdmin = org.role === 'owner' || org.role === 'admin';

  const step1Done = boundLines.length > 0;
  const step2Done = peers.length > 0;
  const step3Done = (inboundPending.length + inboundRecent.length + outboundList.length) > 0;
  const doneCount = (step1Done ? 1 : 0) + (step2Done ? 1 : 0) + (step3Done ? 1 : 0);
  if (doneCount >= 3) return '';

  const candidateLines = localLines
    .filter(ln => !(ln.share_scope === 'org_shared' && ln.org_id === org.org_id))
    .sort((a, b) => (a.id === 'personal' ? 1 : b.id === 'personal' ? -1 : 0))
    .slice(0, 3);

  const step1Acts = step1Done
    ? `<span class="team-qs-done-txt">已开启「${_teamEsc(boundLines[0].name)}」${boundLines.length > 1 ? `等 ${boundLines.length} 条工作线` : ''}</span>`
    : (defaultSharedLine && candidateLines.length
        ? `<div class="team-qs-chips">
            ${candidateLines.map(ln => `<button type="button" class="team-qs-chip" data-cmd="teamquickbind" data-key="${_teamEsc(ln.id)}" data-org="${_teamEsc(org.org_id)}" data-sline="${_teamEsc(defaultSharedLine.id)}">${_teamIcon('plus')}<span>${teamUiText('开启')}「${_teamEsc(ln.name)}」</span></button>`).join('')}
            <button type="button" class="team-text-btn" data-cmd="teamsection" data-key="lines">${teamUiText('查看全部')}</button>
          </div>`
        : `<button type="button" class="btn-sm" data-cmd="teamsection" data-key="lines">去选择共享工作线</button>`);

  const step2Acts = step2Done
    ? `<span class="team-qs-done-txt">已拉入 ${peers.length} 位协作同事</span>`
    : `<div class="team-qs-acts">
        ${isAdmin ? `<button type="button" class="btn-sm primary" data-cmd="teamopenfeishu" data-key="${_teamEsc(org.org_id)}">${_teamIcon('feishu')}<span>${feishu.user_logged_in ? '从飞书通讯录导入' : '添加飞书同事'}</span></button>` : ''}
        ${isAdmin ? `<button type="button" class="btn-sm" data-cmd="teaminvite" data-key="${_teamEsc(org.org_id)}">生成邀请码</button>` : ''}
      </div>`;

  const step3Acts = step3Done
    ? `<span class="team-qs-done-txt">已体验过跨人协同流程</span>`
    : `<div class="team-qs-acts">
        <button type="button" class="btn-sm ${step1Done && step2Done ? '' : 'primary'}" data-cmd="teamdemo" data-key="${_teamEsc(org.org_id)}" ${teamState.busy ? 'disabled' : ''}>体验 3 秒拍板（本地演练）</button>
        <button type="button" class="btn-sm ${step1Done && step2Done ? 'primary' : ''}" data-cmd="teamopenask" data-key="${_teamEsc(org.org_id)}">向同事发起提问</button>
      </div>`;

  const activeStep = !step1Done ? 1 : (!step2Done ? 2 : 3);

  return `<section class="team-qs-card" aria-label="团队协作启动清单">
    <div class="team-qs-head">
      <div class="team-qs-head-l">
        <div class="team-qs-title-row">
          <h3>${feishu.ready ? '飞书已连接 · 3 步跑通团队协作' : '3 步开启团队协作'}</h3>
          <span class="team-qs-progress-pill">${doneCount} / 3</span>
        </div>
        <p class="team-qs-sub">选好共享项目并拉入同事后，你在共享线里的 Agent 遇跨职能问题会自动向同事发问，收到拍板即自动续跑。</p>
      </div>
      <div class="team-qs-head-r">
        <div class="team-qs-bars" aria-hidden="true">
          <span class="team-qs-bar${doneCount >= 1 ? ' is-done' : ''}"></span>
          <span class="team-qs-bar${doneCount >= 2 ? ' is-done' : ''}"></span>
          <span class="team-qs-bar${doneCount >= 3 ? ' is-done' : ''}"></span>
        </div>
        <button type="button" class="team-text-btn" data-cmd="teamdismissguide" data-key="${_teamEsc(org.org_id)}">稍后自行探索</button>
      </div>
    </div>

    <div class="team-qs-steps">
      <div class="team-qs-step${step1Done ? ' is-done' : (activeStep === 1 ? ' is-current' : '')}">
        <span class="team-qs-num" aria-hidden="true">${step1Done ? '✓' : '1'}</span>
        <div class="team-qs-step-body">
          <div class="team-qs-step-top">
            <strong>选 1 条工作线开启团队共享</strong>
            <span class="hint">仅开启共享的工作线会参与协作，个人工作线始终私密留在本机</span>
          </div>
          <div class="team-qs-step-ctl">${step1Acts}</div>
        </div>
      </div>

      <div class="team-qs-step${step2Done ? ' is-done' : (activeStep === 2 ? ' is-current' : '')}">
        <span class="team-qs-num" aria-hidden="true">${step2Done ? '✓' : '2'}</span>
        <div class="team-qs-step-body">
          <div class="team-qs-step-top">
            <strong>从飞书拉入协作同事</strong>
            <span class="hint">没装 Veeco 的同事可直接从飞书通讯录导入，收到提问卡片原地 3 秒回复</span>
          </div>
          <div class="team-qs-step-ctl">${step2Acts}</div>
        </div>
      </div>

      <div class="team-qs-step${step3Done ? ' is-done' : (activeStep === 3 ? ' is-current' : '')}">
        <span class="team-qs-num" aria-hidden="true">${step3Done ? '✓' : '3'}</span>
        <div class="team-qs-step-body">
          <div class="team-qs-step-top">
            <strong>体验一次 3 秒拍板或发起提问</strong>
            <span class="hint">本地演练不会向飞书外发消息，可放心先感受拍板卡片效果</span>
          </div>
          <div class="team-qs-step-ctl">${step3Acts}</div>
        </div>
      </div>
    </div>
  </section>`;
}

function _teamDelegStatusLabel(st) {
  const m = {
    draft_confirm: '待确认发出',
    queued_outbox: '投递中',
    pending_accept: '待接单',
    accepted: '已接单',
    running: teamUiText('推进中'),
    waiting_review: teamUiText('待验收'),
    completed: '已验收完成',
    rejected: '已退回',
    canceled: '已撤回',
  };
  return m[String(st || '').toLowerCase()] || String(st || '');
}

function _renderTeamInboundDelegationCardHtml(dl) {
  const isPending = dl.status === 'pending_accept';
  const statusLbl = _teamDelegStatusLabel(dl.status);
  return `<section class="ap-qa-card team-inq-card is-ready" data-team-deleg="${_teamEsc(dl.id)}" data-team-rev="${_teamEsc(dl.revision || 1)}">
    <header class="ap-plan-head">
      <div class="ap-plan-head-l">
        <span class="ap-plan-pill ${isPending ? 'is-ready' : ''}"><span>${_teamEsc(isPending ? '跨人委派 · 待接单' : `承接中 · ${statusLbl}`)}</span></span>
        <span class="chip">${_teamEsc(dl.org_name || teamUiText('团队'))}</span>
        <span class="chip">来自 ${_teamEsc(dl.peer_display_name || '同事')}</span>
        ${dl.due ? `<span class="chip">截止 ${_teamEsc(dl.due)}</span>` : ''}
      </div>
      <span class="hint">${_teamFmtTime(dl.updated_at || dl.created_at)}</span>
    </header>
    <p class="ap-qa-question">${_teamEsc(dl.title)}</p>
    ${dl.brief && dl.brief !== dl.title ? `<div class="ap-qa-context"><p class="ap-qa-context-txt">${_teamEsc(dl.brief)}</p></div>` : ''}
    ${dl.criteria ? `<div class="team-out-ans"><strong>验收口径：</strong>${_teamEsc(dl.criteria)}</div>` : ''}
    ${isPending
      ? `<div class="ap-qa-input-row">
          <span class="hint">点击确认接单后，将在你的本机对应共享工作线创建正式任务（源码与日志不上传）。</span>
          <button type="button" class="btn-sm subtle" data-cmd="teamdelegreject" data-key="${_teamEsc(dl.id)}" data-rev="${_teamEsc(dl.revision || 1)}">退回</button>
          <button type="button" class="btn-sm primary" data-cmd="teamdelegaccept" data-key="${_teamEsc(dl.id)}" data-rev="${_teamEsc(dl.revision || 1)}">确认接单并建本机任务</button>
        </div>`
      : `<form class="team-deleg-deliver-form" data-team-deleg="${_teamEsc(dl.id)}" data-team-rev="${_teamEsc(dl.revision || 1)}">
          <div class="ap-qa-input-row">
            <input type="text" class="ap-plan-inline-inp" name="delivery_summary" maxlength="1600" value="${_teamEsc(dl.delivery_summary || '')}" placeholder="输入脱敏交付摘要后提交给发起人验收…">
            ${dl.local_task_id ? `<button type="button" class="btn-sm subtle" data-cmd="botopentaskdetail" data-key="${_teamEsc(dl.local_task_id)}" data-kind="task">查看本机任务 ↗</button>` : ''}
            <button type="submit" class="btn-sm primary">提交脱敏交付</button>
          </div>
        </form>`}
  </section>`;
}

function _renderTeamOutboundDelegationRowHtml(dl) {
  const isVerify = dl.status === 'waiting_review';
  const isDraft = dl.status === 'draft_confirm';
  const isActive = ['queued_outbox', 'pending_accept', 'accepted', 'running'].includes(dl.status);
  return `<div class="team-out-card">
    <div class="team-out-head">
      <div class="team-out-meta">
        <span class="chip">${_teamEsc(_teamDelegStatusLabel(dl.status))}</span>
        <span class="chip">指派给 ${_teamEsc(dl.peer_display_name || dl.target_capability_slug || '同事')}</span>
        ${dl.due ? `<span class="chip">截止 ${_teamEsc(dl.due)}</span>` : ''}
      </div>
      <span class="hint">${_teamFmtTime(dl.updated_at || dl.created_at)}</span>
    </div>
    <div class="team-out-q">${_teamEsc(dl.title)}</div>
    ${dl.delivery_summary ? `<div class="team-out-ans"><strong>交付摘要：</strong>${_teamEsc(dl.delivery_summary)}</div>` : ''}
    ${dl.reject_reason && dl.status === 'rejected' ? `<div class="team-out-ans"><strong>退回说明：</strong>${_teamEsc(dl.reject_reason)}</div>` : ''}
    <div class="team-out-acts">
      ${isDraft ? `<button type="button" class="btn-sm primary" data-cmd="teamdelegsend" data-key="${_teamEsc(dl.id)}" data-rev="${_teamEsc(dl.revision || 1)}">确认发出委派</button>` : ''}
      ${isVerify ? `<button type="button" class="btn-sm primary" data-cmd="teamdelegverify" data-key="${_teamEsc(dl.id)}" data-dec="complete" data-rev="${_teamEsc(dl.revision || 1)}">验收通过</button>
        <button type="button" class="btn-sm subtle" data-cmd="teamdelegverify" data-key="${_teamEsc(dl.id)}" data-dec="revision" data-rev="${_teamEsc(dl.revision || 1)}">退回修改</button>` : ''}
      ${isActive ? `<button type="button" class="btn-sm" data-cmd="teamdelegnudge" data-key="${_teamEsc(dl.id)}">发送催办</button>` : ''}
      ${(isDraft || isActive) ? `<button type="button" class="btn-sm subtle" data-cmd="teamdelegcancel" data-key="${_teamEsc(dl.id)}" data-rev="${_teamEsc(dl.revision || 1)}">撤回</button>` : ''}
      ${dl.goal_id ? `<button type="button" class="btn-sm subtle" data-cmd="botgoalopen" data-key="${_teamEsc(dl.goal_id)}" data-node="${_teamEsc(dl.goal_node_id || '')}">查看目标树 ↗</button>` : ''}
    </div>
  </div>`;
}

function _renderTeamInboxSectionHtml(org, ov, dir = {}) {
  const inboundPending = ov.inbound_pending || [];
  const inboundRecent = ov.inbound_recent || [];
  const outboundList = ov.outbound || [];
  const inboundDelegs = ov.inbound_delegations || [];
  const outboundDelegs = ov.outbound_delegations || [];
  const pendingDelegCount = inboundDelegs.filter(d => d.status === 'pending_accept').length;
  const activeOutbound = outboundList.filter(x => ['draft_confirm', 'queued_outbox', 'routed', 'delivered_to_peer', 'awaiting_peer_owner'].includes(x.status));
  const activeOutboundDelegs = outboundDelegs.filter(d => !['completed', 'rejected', 'canceled'].includes(d.status));

  const qsHtml = _renderTeamQuickstartHtml(org, ov, dir);

  return `<div class="team-main-stack">
    <div class="team-kpi-bar">
      <div class="team-kpi-item"><span class="team-kpi-lbl">待我拍板/接单</span><strong class="team-kpi-val">${inboundPending.length + pendingDelegCount}</strong></div>
      <span class="team-kpi-sep" aria-hidden="true"></span>
      <div class="team-kpi-item"><span class="team-kpi-lbl">等待同事推进</span><strong class="team-kpi-val">${activeOutbound.length + activeOutboundDelegs.length}</strong></div>
      <span class="team-kpi-sep" aria-hidden="true"></span>
      <div class="team-kpi-item"><span class="team-kpi-lbl">已完成协同</span><strong class="team-kpi-val">${inboundRecent.length + outboundDelegs.filter(d => d.status === 'completed').length}</strong></div>
    </div>

    ${_renderTeamInviteBannerHtml(org)}
    ${qsHtml}

    ${inboundDelegs.length ? `<section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>跨人任务委派（待我接单 / 承接中）</h3>
          <p class="team-group-desc">同事从目标树或共享线发来的任务委派，确认接单后才在本机建任务，交付仅传脱敏摘要</p>
        </div>
        <span class="team-count-pill">${inboundDelegs.length}</span>
      </div>
      <div class="team-card-stack">${inboundDelegs.map(_renderTeamInboundDelegationCardHtml).join('')}</div>
    </section>` : ''}

    ${outboundDelegs.length ? `<section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>我发出的任务委派</h3>
          <p class="team-group-desc">目标树与共享工作线发出的跨人委派，对方接单或飞书卡片交付后自动同步进展</p>
        </div>
        <span class="team-count-pill">${outboundDelegs.length}</span>
      </div>
      <div class="team-card-stack">${outboundDelegs.slice(0, 20).map(_renderTeamOutboundDelegationRowHtml).join('')}</div>
    </section>` : ''}

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>待我拍板</h3>
          <p class="team-group-desc">同事发来的跨人确认请求，拍板后自动唤醒对方任务</p>
        </div>
        <span class="team-count-pill">${inboundPending.length}</span>
      </div>
      ${inboundPending.length
        ? `<div class="team-card-stack">${inboundPending.map(inq => _renderTeamInboundCardHtml(inq)).join('')}</div>`
        : `<div class="team-empty-panel">
            <span>目前没有待你拍板的团队询问，收到同事提问时这里和「我的待办」会实时提醒。</span>
            ${qsHtml ? '' : `<button type="button" class="btn-sm" data-cmd="teamdemo" data-key="${_teamEsc(org.org_id)}">生成 1 条演练卡体验</button>`}
          </div>`}
    </section>

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>我发出的询问</h3>
          <p class="team-group-desc">在共享工作线中发起的跨人提问与回复进度</p>
        </div>
        <button type="button" class="btn-sm" data-cmd="teamopenask" data-key="${_teamEsc(org.org_id)}">＋ 发起提问</button>
      </div>
      ${outboundList.length
        ? `<div class="team-card-stack">${outboundList.slice(0, 20).map(_renderTeamOutboundRowHtml).join('')}</div>`
        : `<div class="team-empty-panel">
            <span>还没有发出的跨人询问。在共享工作线内执行任务时 Agent 会自动按职责提问，也可以点右上角随时手动发起。</span>
          </div>`}
    </section>

    ${inboundRecent.length ? `<details class="team-recent-fold"${_teamFoldAttrs(`team-recent:${org.org_id}`)}>
      <summary>最近已处理的询问（${inboundRecent.length}）</summary>
      <div class="team-card-stack team-recent-list">
        ${inboundRecent.slice(0, 12).map(inq => `<div class="team-out-card">
          <div class="team-out-head">
            <div class="team-out-meta">
              <span class="chip">${_teamEsc(_teamStatusLabel(inq.status))}</span>
              <span class="chip">来自 ${_teamEsc(inq.peer_display_name || '同事')}</span>
              ${inq.target_capability_slug ? `<span class="chip">#${_teamEsc(inq.target_capability_slug)}</span>` : ''}
            </div>
            <span class="hint">${_teamFmtTime(inq.updated_at || inq.created_at)}</span>
          </div>
          <div class="team-out-q">${_teamEsc(inq.question)}</div>
          ${(inq.answer?.answer_text || inq.answer?.reason_text) ? `<div class="team-out-ans"><strong>我的回复：</strong>${_teamEsc(inq.answer.answer_text || inq.answer.reason_text)}</div>` : ''}
        </div>`).join('')}
      </div>
    </details>` : ''}
  </div>`;
}

function _renderTeamLinesSectionHtml(org, ov, dir, isAdmin) {
  const localLines = ov.lines || [];
  const sharedLines = dir.shared_lines || [];
  const boundLines = localLines.filter(ln => ln.share_scope === 'org_shared' && ln.org_id === org.org_id);

  const lineBindRows = localLines.length
    ? localLines.map(ln => {
        const isShared = ln.share_scope === 'org_shared' && ln.org_id === org.org_id;
        const curVal = isShared ? ln.shared_line_id : '';
        const opts = [
          { value: '', label: '仅个人私密', selected: !curVal },
          ...sharedLines.map(sl => ({ value: sl.id, label: `共享至：${sl.name}`, selected: curVal === sl.id })),
        ];
        const pickerHtml = typeof richPicker === 'function'
          ? richPicker({
              name: `team_line_bind_${ln.id}`,
              ariaLabel: `设置工作线 ${ln.name} 的协作范围`,
              extraClass: 'team-line-picker',
              dataAttrs: `data-team-bind-line="${_teamEsc(ln.id)}" data-team-bind-org="${_teamEsc(org.org_id)}"`,
              options: opts,
            })
          : '';
        return `<div class="team-list-row">
          <div class="team-row-lead">
            <span class="team-row-ico${isShared ? ' is-shared' : ''}" aria-hidden="true">${_teamIcon(isShared ? 'folderOpen' : 'lock')}</span>
            <div class="team-row-text">
              <strong>${_teamEsc(ln.name)}</strong>
              <span class="hint">${isShared ? '已开启团队协作' : '个人私密，不对外同步'}</span>
            </div>
          </div>
          <div class="team-row-right">${pickerHtml}</div>
        </div>`;
      }).join('')
    : '<div class="team-empty-row">当前还没有本地工作线。</div>';

  const sharedLineRows = sharedLines.length
    ? sharedLines.map(sl => {
        const mappedLocal = localLines.filter(ln => ln.share_scope === 'org_shared' && ln.org_id === org.org_id && ln.shared_line_id === sl.id);
        return `<div class="team-list-row">
          <div class="team-row-lead">
            <span class="team-row-ico is-shared" aria-hidden="true">${_teamIcon('folder')}</span>
            <div class="team-row-text">
              <strong>${_teamEsc(sl.name)}</strong>
              ${sl.description ? `<span class="hint">${_teamEsc(sl.description)}</span>` : ''}
            </div>
          </div>
          <div class="team-row-right">
            ${mappedLocal.length
              ? mappedLocal.map(ln => `<span class="chip ok">已关联：${_teamEsc(ln.name)}</span>`).join('')
              : '<span class="hint">未关联本地工作线</span>'}
          </div>
        </div>`;
      }).join('')
    : '<div class="team-empty-row">团队还没有共享工作线。</div>';

  return `<div class="team-main-stack">
    <div class="team-kpi-bar">
      <div class="team-kpi-item"><span class="team-kpi-lbl">已开启共享</span><strong class="team-kpi-val">${boundLines.length}</strong></div>
      <span class="team-kpi-sep" aria-hidden="true"></span>
      <div class="team-kpi-item"><span class="team-kpi-lbl">保持私密</span><strong class="team-kpi-val">${Math.max(0, localLines.length - boundLines.length)}</strong></div>
      <span class="team-kpi-sep" aria-hidden="true"></span>
      <div class="team-kpi-item"><span class="team-kpi-lbl">团队共享线</span><strong class="team-kpi-val">${sharedLines.length}</strong></div>
    </div>

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>本地工作线权限</h3>
          <p class="team-group-desc">决定哪些工作线可以与同事协同提问，其余工作线始终仅留本机</p>
        </div>
      </div>
      <div class="team-list-surface">${lineBindRows}</div>
    </section>

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>团队共享工作线</h3>
          <p class="team-group-desc">按项目或业务线划分协作空间</p>
        </div>
        ${isAdmin ? `<button type="button" class="btn-sm" data-cmd="teamopensharedline" data-key="${_teamEsc(org.org_id)}">＋ 新建共享线</button>` : ''}
      </div>
      <div class="team-list-surface">${sharedLineRows}</div>
    </section>
  </div>`;
}

function _renderTeamMembersSectionHtml(org, dir, isAdmin, conn = {}) {
  const members = dir.members || [];
  const isMemberOnline = m => m.member_kind !== 'feishu_virtual' && (Boolean(m.online) || (m.id === org.member_id && Boolean(conn.connected)));
  const onlineCount = members.filter(isMemberOnline).length;
  const feishuCount = members.filter(m => m.member_kind === 'feishu_virtual').length;

  const memberRows = members.length
    ? members.map(m => {
        const isFeishu = m.member_kind === 'feishu_virtual';
        const online = isMemberOnline(m);
        const hasFeishuBind = isFeishu || Boolean(m.external_identity?.feishu_open_id);
        return `<div class="team-list-row">
          <div class="team-row-lead">
            <span class="team-avatar${isFeishu ? ' is-feishu' : ''}">
              <span>${_teamEsc(_teamInitial(m.display_name || m.user_handle))}</span>
              <i class="team-avatar-dot${isFeishu ? ' is-feishu' : (online ? ' is-ok' : '')}" aria-hidden="true"></i>
            </span>
            <div class="team-row-text">
              <div class="team-row-title-line">
                <strong>${_teamEsc(m.display_name)}</strong>
                <span class="chip">${_teamEsc(_teamRoleLabel(m.role))}</span>
                ${hasFeishuBind ? `<span class="team-mini-feishu" aria-label="已关联飞书">${_teamIcon('feishu')}<span>${isFeishu ? '飞书轻成员' : '飞书'}</span></span>` : ''}
              </div>
              <span class="hint">${isFeishu ? '通过飞书卡片直接拍板' : (online ? '当前在线' : '离线 · 消息自动暂存')}</span>
            </div>
          </div>
          <div class="team-row-right">
            ${(m.capabilities || []).length
              ? (m.capabilities || []).map(c => `<span class="chip">#${_teamEsc(c.capability_slug)}</span>`).join('')
              : '<span class="hint">未分配职责</span>'}
          </div>
        </div>`;
      }).join('')
    : '<div class="team-empty-row">暂无成员记录，点右上角「同步」刷新列表。</div>';

  return `<div class="team-main-stack">
    <div class="team-kpi-bar">
      <div class="team-kpi-item"><span class="team-kpi-lbl">成员总数</span><strong class="team-kpi-val">${members.length}</strong></div>
      <span class="team-kpi-sep" aria-hidden="true"></span>
      <div class="team-kpi-item"><span class="team-kpi-lbl">当前在线</span><strong class="team-kpi-val">${onlineCount}</strong></div>
      <span class="team-kpi-sep" aria-hidden="true"></span>
      <div class="team-kpi-item"><span class="team-kpi-lbl">飞书轻成员</span><strong class="team-kpi-val">${feishuCount}</strong></div>
    </div>

    ${_renderTeamInviteBannerHtml(org)}

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>团队成员</h3>
          <p class="team-group-desc">已装客户端的同事可直接联动，未装客户端的同事也可添加为飞书轻成员接收拍板卡片</p>
        </div>
        ${isAdmin
          ? `<div class="team-sec-acts">
              <button type="button" class="btn-sm" data-cmd="teamopenfeishu" data-key="${_teamEsc(org.org_id)}">＋ 添加飞书成员</button>
              <button type="button" class="btn-sm primary" data-cmd="teaminvite" data-key="${_teamEsc(org.org_id)}">邀请成员</button>
            </div>`
          : ''}
      </div>
      <div class="team-list-surface">${memberRows}</div>
    </section>
  </div>`;
}

function _renderTeamCapabilitiesSectionHtml(org, dir, isAdmin) {
  const caps = dir.capabilities || [];
  const members = dir.members || [];

  const capRows = caps.length
    ? caps.map(c => {
        const holderNames = (c.holders || []).map(h => {
          const m = members.find(x => x.id === h.member_id);
          return m ? m.display_name : h.member_id;
        });
        const kws = Array.isArray(c.keywords) ? c.keywords : [];
        return `<div class="team-list-row is-top">
          <div class="team-cap-left">
            <div class="team-row-title-line">
              <strong>${_teamEsc(c.title)}</strong>
              <span class="team-tag-pill">#${_teamEsc(c.slug)}</span>
            </div>
            ${c.description ? `<p class="team-cap-desc">${_teamEsc(c.description)}</p>` : ''}
            ${kws.length ? `<div class="team-cap-kws">${kws.map(k => `<span class="chip">${_teamEsc(k)}</span>`).join('')}</div>` : ''}
          </div>
          <div class="team-row-right">
            ${holderNames.length
              ? holderNames.map(n => `<span class="chip ok">${_teamEsc(n)}</span>`).join('')
              : '<span class="hint">未指定负责人</span>'}
          </div>
        </div>`;
      }).join('')
    : '<div class="team-empty-row">还没有配置职责分工。添加职责并绑定负责人后，Agent 遇到对应问题会自动路由给对的人。</div>';

  return `<div class="team-main-stack">
    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>职责与路由分工</h3>
          <p class="team-group-desc">支持一人兼任多项职责，或多项职责配置主备负责人</p>
        </div>
        ${isAdmin ? `<button type="button" class="btn-sm primary" data-cmd="teamopencap" data-key="${_teamEsc(org.org_id)}">＋ 配置职责</button>` : ''}
      </div>
      <div class="team-list-surface">${capRows}</div>
    </section>
  </div>`;
}

function _renderTeamHubSectionHtml(org, ov, conn) {
  const orgs = ov.orgs || [];
  const feishu = ov.feishu || {};
  const feishuReady = Boolean(feishu.ready);
  const proxyCfg = ov.feishu_proxy?.config || {};
  const proxyPending = Number(ov.feishu_proxy?.stats?.pending_actionable || 0);
  const teamPending = Number((ov.inbound_pending || []).length);
  const totalBotPending = proxyPending + teamPending;
  const pollOn = Boolean(proxyCfg.poll_enabled);
  const feishuStatusTxt = feishu.user_logged_in
    ? `已连接 · ${feishu.user_label || '当前飞书账号'}`
    : (feishu.app_configured ? `已连接企业应用 · ${feishu.app_id_masked || '已配置'}` : '尚未连接');

  return `<div class="team-main-stack">
    ${_renderTeamInviteBannerHtml(org)}

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>消息处理已统一收口至 Veeco Bot</h3>
          <p class="team-group-desc">飞书个人代理消息与团队协同问询均在 Veeco Bot 4 桶状态台统一处理与 1 键拍板；本页专注渠道连接、监听范围、知识库与组织路由配置。</p>
        </div>
        <button type="button" class="btn-sm primary" data-cmd="page" data-key="bot">前往 Veeco Bot${totalBotPending ? ` (${totalBotPending})` : ''}</button>
      </div>
      <div class="team-list-surface">
        <div class="team-list-row">
          <div class="team-row-text">
            <div class="team-row-title-line">
              <strong>飞书代理监听与自治策略</strong>
              <span class="chip ${pollOn ? 'ok' : ''}">${pollOn ? '自动轮询已开启' : '手动同步模式'}</span>
            </div>
            <span class="hint">配置需要监听的飞书群/私聊白名单、免打扰折叠规则与分项目自治边界</span>
          </div>
          <div class="team-row-right">
            <button type="button" class="btn-sm" data-cmd="fproxyopenchats">${_teamIcon('listFilter')}<span>管理会话</span></button>
            <button type="button" class="btn-sm" data-cmd="fproxyopenpolicy">${_teamIcon('sliders')}<span>自治策略</span></button>
            <button type="button" class="btn-sm" data-cmd="fproxytogglepoll">${pollOn ? '暂停轮询' : '开启轮询'}</button>
            <button type="button" class="btn-sm" data-cmd="fproxyscan" ${teamState.proxyBusy ? 'disabled' : ''}>${teamState.proxyBusy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>同步中…</span>' : '立即同步'}</button>
          </div>
        </div>
      </div>
    </section>

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>飞书集成</h3>
          <p class="team-group-desc">连接飞书后，跨人提问可直接推送交互卡片给同事，原地 3 秒拍板回流</p>
        </div>
      </div>
      <div class="team-list-surface">
        <div class="team-list-row">
          <div class="team-row-lead">
            <span class="team-row-ico is-feishu" aria-hidden="true">${_teamIcon('feishu')}</span>
            <div class="team-row-text">
              <div class="team-row-title-line">
                <strong>飞书</strong>
                <span class="chip ${feishuReady ? 'ok' : ''}">${_teamEsc(feishuStatusTxt)}</span>
                ${feishu.app_configured ? `<span class="chip ${ov?.hub_health?.feishu_ws?.connected ? 'ok' : ''}">${ov?.hub_health?.feishu_ws?.connected ? '长连接在线 · 免公网回调' : (ov?.hub_health?.feishu_ws?.status === 'connecting' ? '长连接建立中…' : '长连接待连')}</span>` : (feishu.user_logged_in ? '<span class="chip ok">CLI 回复语义流转已开启</span>' : '')}
              </div>
              <span class="hint">${feishu.app_configured ? '支持交互卡片 2.0 推送与长连接双向回调唤醒目标树' : (feishu.user_logged_in ? '已支持个人飞书私聊委派/催办与回复语义自动流转（终态经你一键验收）；补充企业应用后可升级为交互卡片 2.0' : '一键授权即可开始飞书协作')}</span>
            </div>
          </div>
          <div class="team-row-right">
            ${feishuReady
              ? `<button type="button" class="btn-sm" data-cmd="teamsetuppanel" data-key="${teamState.setupPanel === 'feishu_app' ? '' : 'feishu_app'}">${feishu.app_configured ? '更新企业应用' : '补充企业应用'}</button>
                 <button type="button" class="btn-sm" data-cmd="teamfeishotest" ${teamState.feishuBusy ? 'disabled' : ''}>检查连通</button>`
              : `<button type="button" class="btn-sm primary" data-cmd="teamconnectfeishu" ${teamState.feishuBusy ? 'disabled' : ''}>${teamState.feishuBusy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>连接中…</span>' : teamUiText('一键连接飞书')}</button>`}
          </div>
        </div>
        ${teamState.feishuOAuth ? `<div class="team-list-subpane">${_renderFeishuOAuthPanelHtml()}</div>` : ''}
        ${teamState.setupPanel === 'feishu_app' ? `<div class="team-list-subpane">${_renderFeishuAppFormHtml({ compact: true })}</div>` : ''}
      </div>
    </section>

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>发送与隐私保护</h3>
          <p class="team-group-desc">跨人提问会自动脱敏本机路径与敏感凭据，命中敏感内容时始终交由你手动确认</p>
        </div>
      </div>
      <div class="team-list-surface">
        <div class="team-list-row">
          <div class="team-row-text">
            <strong>发前人工轻确认</strong>
            <span class="hint">${org.auto_send_inquiry ? '当前为自动发出：常规脱敏提问将直接发给同事，高敏项仍会拦截确认' : '推荐模式：Agent 拟好问题草稿后，由你 1 键预览再发出'}</span>
          </div>
          <div class="team-row-right">
            <button type="button" class="btn-sm ${org.auto_send_inquiry ? '' : 'primary'}" data-cmd="teamtoggleauto" data-key="${_teamEsc(org.org_id)}" data-val="${org.auto_send_inquiry ? '0' : '1'}">${org.auto_send_inquiry ? '改回发前确认' : '开启自动发出'}</button>
          </div>
        </div>
      </div>
    </section>

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>已加入的团队</h3>
          <p class="team-group-desc">可在同一台设备加入多个团队，各团队目录与共享空间相互隔离</p>
        </div>
        <button type="button" class="btn-sm" data-cmd="teamopenaddorg">＋ 加入或新建团队</button>
      </div>
      <div class="team-list-surface">
        ${orgs.map(o => `<div class="team-list-row">
          <div class="team-row-lead">
            <span class="team-avatar is-org"><span>${_teamEsc(_teamInitial(o.name))}</span></span>
            <div class="team-row-text">
              <div class="team-row-title-line">
                <strong>${_teamEsc(o.name)}</strong>
                <span class="chip">${_teamEsc(_teamRoleLabel(o.role))}</span>
              </div>
              <span class="hint">${o.org_id === org.org_id ? (conn.connected ? '当前团队 · 已连接' : '当前团队 · 同步中') : '点击切换查看'}</span>
            </div>
          </div>
          <div class="team-row-right">
            ${o.org_id === org.org_id
              ? '<span class="chip ok">当前查看</span>'
              : `<button type="button" class="btn-sm" data-cmd="teamselectorg" data-key="${_teamEsc(o.org_id)}">${teamUiText('切换')}</button>`}
          </div>
        </div>`).join('')}
      </div>
    </section>

    <details class="team-adv-fold team-tech-details"${_teamFoldAttrs(`team-tech:${org.org_id}`)}>
      <summary>高级与连接详情</summary>
      <div class="team-list-surface team-tech-kv">
        <div class="team-kv-line"><span>协作服务地址</span><code>${_teamEsc(org.hub_url)}</code></div>
        <div class="team-kv-line"><span>连接状态</span><span class="chip ${conn.connected ? 'ok' : ''}">${conn.connected ? teamUiText('在线') : '重连中'}</span></div>
        <div class="team-kv-line"><span>本机设备标识</span><code>${_teamEsc(ov.node_id || '—')}</code></div>
        <div class="team-kv-line"><span>待送达队列</span><strong>${Number(ov.outbox_pending || 0)}</strong></div>
      </div>
    </details>
  </div>`;
}

function _fproxyScopeLabel(mode) {
  const map = {
    selected: '私聊 + 勾选群',
    all_active: '全部活跃',
    all_including_muted: '全部(含免打扰)',
  };
  return map[mode] || '私聊 + 勾选群';
}

function _fproxyKindLabel(kind) {
  const map = {
    reply_draft: '待回复草稿',
    task_proposal: '拆解任务建议',
    followup: '跟进追踪',
    context_note: '可沉淀笔记',
    muted_digest: '免打扰静默摘要',
  };
  return map[kind] || kind || '沟通事项';
}

function _fkbTierMeta(tier) {
  const map = {
    local_private: {
      badge: '本机私密',
      title: 'L1 · 本机私密经验库（默认）',
      desc: '个人私聊提炼、个人工作线踩坑与未脱敏草稿默认仅存本机 SQLite 与 0600 私有 Markdown，绝不自动外传。',
      icon: 'lock',
    },
    feishu_personal: {
      badge: '个人飞书',
      title: 'L2 · 个人飞书私密目录（可选）',
      desc: '同步至你自己的飞书个人知识库专属目录（Veeco 个人知识库），仅本人可见，方便手机与多端随时翻阅。',
      icon: 'bookmark',
    },
    feishu_team: {
      badge: '团队公共',
      title: 'L3 · 团队飞书专属目录（Write Jail）',
      desc: '仅读写 Veeco 专属一级目录（Veeco 协作空间），组织原有文档严格只读；写入前强制脱敏路径、密钥与个人标识。',
      icon: 'users',
    },
  };
  return map[tier] || map.local_private;
}

function _fkbKindLabel(kind) {
  const map = {
    pitfall: '踩坑复盘',
    decision: '拍板记录',
    chat_digest: '沟通沉淀',
    snapshot: '现状快照',
    skill_draft: 'Skill 草稿',
  };
  return map[kind] || kind || '经验';
}

function _fproxyPriorityMeta(sr, itemKind) {
  const prio = sr?.priority || (sr?.urgent || sr?.risk === 'high' ? 'urgent' : (itemKind === 'task_proposal' || itemKind === 'reply_draft' ? 'action' : 'fyi'));
  if (prio === 'urgent') return { key: 'urgent', label: '紧急关注', cls: 'is-urgent' };
  if (itemKind === 'task_proposal') return { key: 'task', label: '待建任务', cls: 'is-task' };
  if (itemKind === 'reply_draft') return { key: 'reply', label: teamUiText('待回复'), cls: 'is-reply' };
  if (itemKind === 'muted_digest') return { key: 'muted', label: '免打扰摘要', cls: '' };
  return { key: 'fyi', label: '要点同步', cls: '' };
}

let proxyRefreshTimer = null;
let proxyRefreshPending = false;

function _proxyInboxVisible() {
  return !document.hidden && teamState.section === 'proxy' && !!document.querySelector('.fp-workspace');
}

function _scheduleProxyRefresh(delay = 10000) {
  if (proxyRefreshTimer !== null || proxyRefreshPending || document.hidden) return;
  proxyRefreshTimer = setTimeout(_refreshVisibleProxyInbox, delay);
}

async function _refreshVisibleProxyInbox() {
  proxyRefreshTimer = null;
  if (!_proxyInboxVisible()) return;
  const previous = teamState.overview?.feishu_proxy;
  const canRefresh = () => _proxyInboxVisible() && !teamState.proxyBusy && !teamState.loading &&
    !document.activeElement?.matches('input, textarea, [contenteditable="true"]') &&
    !document.querySelector('dialog[open]');
  proxyRefreshPending = true;
  try {
    if (!canRefresh() || !previous) return;
    const next = await api('/api/feishu/proxy/overview?since=' + encodeURIComponent(previous.inbox_version || ''));
    if (!Array.isArray(next.pending_items) || teamState.overview?.feishu_proxy !== previous || !canRefresh()) return;
    next.feishu = previous.feishu;
    teamState.overview.feishu_proxy = next;
    render();
  } catch {
    // A transient failure keeps the last inbox visible until the next poll.
  } finally {
    proxyRefreshPending = false;
    if (_proxyInboxVisible()) _scheduleProxyRefresh();
  }
}

function _maybeAutoFirstProxyScan() {
  if (teamState.section !== 'proxy' || teamState.proxyAutoScanned || teamState.proxyBusy) return;
  const ov = teamState.overview || {};
  const feishu = ov.feishu || ov.feishu_proxy?.feishu || {};
  const stats = ov.feishu_proxy?.stats || {};
  const cfg = ov.feishu_proxy?.config || {};
  if (feishu.user_logged_in && Number(stats.total_chats || 0) === 0 && !cfg.last_scan_at) {
    teamState.proxyAutoScanned = true;
    setTimeout(() => {
      if (teamState.section === 'proxy' && !teamState.proxyBusy) {
        _runFeishuProxyScan({ silent: true });
      }
    }, 80);
  }
}

async function _runFeishuProxyScan({ silent = false } = {}) {
  if (teamState.proxyBusy) return;
  teamState.proxyBusy = true;
  if (typeof render === 'function') render();
  try {
    const res = await api('/api/feishu/proxy/scan', { force: true, sync_chats: true });
    _applyTeamOverviewResponse(res);
    const sc = res.scan || {};
    if (!silent && typeof toast === 'function') {
      if (sc.skipped) {
        toast(sc.reason);
      } else {
        const added = Number(sc.new_items || 0) + Number(sc.updated_items || 0);
        const filt = Number(sc.filtered_total || 0);
        const parts = [`检查 ${sc.scanned_chats || 0} 个会话`];
        if (added > 0) parts.push(`提炼 ${added} 项重点`);
        else parts.push('暂无新增重点');
        if (filt > 0) parts.push(`已过滤 ${filt} 条低噪/机器人消息`);
        toast(`扫描完成：${parts.join('，')}`);
      }
    }
  } catch (err) {
    if (typeof toast === 'function') toast(String(err?.message || err || '扫描飞书失败'));
  } finally {
    teamState.proxyBusy = false;
    if (typeof render === 'function') render();
  }
}

function _fproxyShortTime(ts) {
  if (!ts) return '';
  try {
    const d = new Date(Number(ts) * 1000);
    if (Number.isNaN(d.getTime())) return '';
    const nowD = new Date();
    const sameDay = d.getFullYear() === nowD.getFullYear() && d.getMonth() === nowD.getMonth() && d.getDate() === nowD.getDate();
    if (sameDay) {
      return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    }
    if (d.getFullYear() === nowD.getFullYear()) {
      return `${d.getMonth() + 1}/${d.getDate()}`;
    }
    return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`;
  } catch {
    return '';
  }
}

function _fproxyCleanTitle(item) {
  return String(item?.summary || '')
    .replace(/^(?:【免打扰静默摘要】\s*)?(?:待回复建议|拆解待办建议|可沉淀上下文)[（(][^）)]+[）)][:：]\s*/u, '')
    .replace(/^(?:待回复建议|拆解待办建议|可沉淀上下文)[:：]\s*/u, '')
    .trim() || String(item?.summary || '沟通事项');
}

function _fproxyIsFyiItem(it) {
  const p = it?.self_review?.priority;
  if (p) return p === 'fyi';
  return it?.item_kind === 'context_note';
}

function _fproxyIsUrgentItem(it) {
  const sr = it?.self_review || {};
  return sr.priority === 'urgent' || sr.risk === 'high' || Boolean(it?.echo_guard_flag);
}

function _fproxyResearchHtml(research, foldKey, whyCare = '') {
  if (!research) return '';
  const researchGaps = (research?.missing || []).flatMap(point => research.partial?.[point] || [point]);
  return `<details${_teamFoldAttrs(foldKey)} class="fp-brief">
        <summary class="fp-brief-kicker"><strong>回复依据</strong><span class="fp-brief-why">${_teamEsc([research.topic || '当前事项', whyCare].filter(Boolean).join(' · '))}</span></summary>
        ${research.clue ? `<p>判断线索 · ${_teamEsc(research.clue)}</p>` : ''}
        ${(research.citations || []).map(c => `<div class="fp-brief-ev"><strong>${_teamEsc(c.question)}</strong><span>${_teamEsc(c.quote)} <small>${_teamEsc(c.title || c.source)}</small></span></div>`).join('')}
        ${research.conflicts?.length ? `<p>口径冲突 · ${_teamEsc(research.conflicts.join('、'))}</p>` : ''}
        ${researchGaps.length ? `<p>待核 · ${_teamEsc(researchGaps.join('、'))}</p>` : ''}
      </details>`;
}

function _fproxyDefaultReplyDraft(item) {
  const sr = item?.self_review || {};
  if (sr.reply_draft) return String(sr.reply_draft);
  if (item?.item_kind === 'reply_draft' && item?.draft_body) return String(item.draft_body);
  if (item?.item_kind === 'reply_draft') return '';
  if (sr.file_only) return '收到文件，我先看下。';
  return '收到，我核对一下后回复你。';
}

function _fproxyParseChatMessages(item) {
  const sr = item?.self_review || {};
  const fallbackSender = String(item?.chat_name || '对方').replace(/\s*·\s*私聊（本地演练）|（本地演练）|\(本地演练\)/gu, '').trim() || '对方';
  const out = [];

  if (Array.isArray(sr.chat_messages) && sr.chat_messages.length) {
    for (const m of sr.chat_messages) {
      const txt = String(m?.text || '').trim();
      if (!txt) continue;
      out.push({
        sender: String(m?.sender || fallbackSender).trim() || fallbackSender,
        text: txt,
        ts: Number(m?.ts || item?.updated_at || item?.created_at || 0),
        isSelf: Boolean(m?.is_self),
      });
    }
  } else {
    const raw = String(item?.source_excerpt || '').trim();
    if (raw) {
      const blocks = raw.split(/\n-{3,}\n/).map(b => b.trim()).filter(Boolean);
      const spkRe = /^([^\s:：]{1,18})[:：]\s*(.+)$/;
      const pivotRe = /^(?:收到|好的|明白|了解|另外|补充|还有|麻烦再|更新一下)[，,！!：:\s]/u;
      for (const blk of blocks) {
        const lines = blk.split(/\r?\n/).map(l => l.trim()).filter(Boolean);
        let cur = null;
        for (const ln of lines) {
          const spk = item?.chat_type === 'group' ? ln.match(spkRe) : null;
          if (spk && spk[2]) {
            if (cur) out.push(cur);
            cur = { sender: spk[1].trim(), text: spk[2].trim(), ts: Number(item?.updated_at || item?.created_at || 0), isSelf: false };
            continue;
          }
          if (cur && pivotRe.test(ln) && cur.text.length >= 24) {
            out.push(cur);
            cur = { sender: cur.sender, text: ln, ts: Number(item?.updated_at || item?.created_at || 0), isSelf: false };
            continue;
          }
          if (!cur) {
            cur = { sender: fallbackSender, text: ln, ts: Number(item?.updated_at || item?.created_at || 0), isSelf: false };
          } else {
            cur.text += `\n${ln}`;
          }
        }
        if (cur) out.push(cur);
      }
    }
  }

  if (item?.status === 'sent') {
    const sentTxt = String(sr.sent_reply_text || item?.draft_body || '').trim();
    if (sentTxt) {
      out.push({
        sender: '我',
        text: sentTxt,
        ts: Number(sr.sent_at || item?.updated_at || 0),
        isSelf: true,
      });
    }
  }
  return out;
}

function _fproxyGetBuckets(pov) {
  const pendingAll = pov?.pending_items || [];
  const focus = pendingAll.filter(it => it.item_kind !== 'muted_digest' && !_fproxyIsFyiItem(it));
  const urgent = focus.filter(_fproxyIsUrgentItem);
  const reply = focus.filter(it => it.item_kind === 'reply_draft');
  const task = focus.filter(it => it.item_kind === 'task_proposal');
  const fyi = pendingAll.filter(it => it.item_kind === 'muted_digest' || _fproxyIsFyiItem(it));
  const filtered = pov?.filtered_items || [];
  const done = pov?.recent_items || [];
  return { focus, urgent, reply, task, fyi, filtered, done };
}

function _fproxyMatchQuery(item, q) {
  if (!q) return true;
  const low = q.toLowerCase();
  const sr = item?.self_review || {};
  const hay = [
    item?.chat_name,
    item?.summary,
    item?.source_excerpt,
    sr.why_care,
    sr.filter_reason,
    ...(Array.isArray(sr.key_points) ? sr.key_points : []),
  ].filter(Boolean).join(' ').toLowerCase();
  return hay.includes(low);
}

function _renderFeishuOAuthStripHtml(feishu) {
  if (!feishu || !feishu.user_logged_in) return '';
  const oa = teamState.proxyScopeOAuth;
  const consoleUrl = String(teamState.proxyScopeConsoleUrl || '').trim();
  if (!oa && !consoleUrl) return '';

  if (oa) {
    return `<div class="fp-oauth-bar is-authorizing" role="status">
      <div class="fp-oauth-l">
        <span class="team-pulse-dot" aria-hidden="true"></span>
        <strong>请在飞书页面点击「同意授权」</strong>
        ${oa.user_code ? `<code class="team-cap-code">${_teamEsc(oa.user_code)}</code>` : ''}
        <span class="fp-oauth-sub">同意后切回 Veeco 自动生效</span>
      </div>
      <div class="fp-oauth-r">
        <button type="button" class="btn-sm primary" data-cmd="fproxygrantcomplete" ${teamState.feishuBusy ? 'disabled' : ''}>${teamState.feishuBusy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>核验中…</span>' : '我已完成授权'}</button>
        <button type="button" class="btn-sm" data-cmd="fproxygrantreopen">重新打开</button>
        <button type="button" class="btn-sm subtle" data-cmd="fproxygrantcancel">${teamUiText('取消')}</button>
      </div>
    </div>`;
  }

  return `<div class="fp-oauth-bar is-warn" role="status">
    <div class="fp-oauth-l">
      <span class="team-cap-warn-dot" aria-hidden="true"></span>
      <span>应用后台尚未开通代发消息权限，请先开通后再 1 键补充授权</span>
    </div>
    <div class="fp-oauth-r">
      <button type="button" class="btn-sm primary" data-cmd="fkbopenurl" data-key="${_teamEsc(consoleUrl)}">前往飞书后台</button>
      <button type="button" class="btn-sm" data-cmd="fproxygrantscopes" ${teamState.feishuBusy ? 'disabled' : ''}>重试授权</button>
      <button type="button" class="btn-sm subtle" data-cmd="fproxygrantcancel">${teamUiText('关闭')}</button>
    </div>
  </div>`;
}

const proxyIssueLabels = {
  resolved: '已处理', acknowledged: '已回应', promised: '待履约', due: '到期跟进',
  ambiguous: '需澄清', needs_context: '需补背景', context_added: '已补背景',
};

function _renderProxyInboxRowHtml(item, isSelected, bucketKey) {
  const sr = item.self_review || {};
  const chatName = String(item.chat_name || item.chat_id || '飞书会话');
  const isGroup = item.chat_type !== 'p2p';
  const prio = _fproxyPriorityMeta(sr, item.item_kind);
  const isUrgent = _fproxyIsUrgentItem(item) && item.status === 'pending';
  const isFiltered = item.status === 'filtered' || bucketKey === 'filtered';
  const isDone = ['sent', 'approved', 'dismissed', 'resolved'].includes(item.status) || bucketKey === 'done';
  const isFileOnly = Boolean(sr.file_only);
  const cleanTitle = _fproxyCleanTitle(item);
  const msgCount = Math.max(1, Number(sr.message_count || (item.source_msg_ids || []).length || 1));

  let dotCls = '';
  if (!isFiltered && !isDone) {
    if (isUrgent) dotCls = 'is-urgent';
    else if (item.item_kind === 'task_proposal') dotCls = 'is-task';
    else if (item.item_kind === 'reply_draft') dotCls = 'is-reply';
  }

  let tagLabel = isFileOnly ? teamUiText('文件') : prio.label;
  let tagCls = prio.cls;
  if (isFiltered) {
    tagLabel = '已过滤';
    tagCls = '';
  } else if (isDone) {
    tagLabel = item.status === 'sent' ? teamUiText('已回复') : (item.status === 'approved' ? (item.linked_task_id ? '已建任务' : '已存库') : '已忽略');
    tagCls = item.status === 'sent' || item.status === 'approved' ? 'is-reply' : '';
  } else if (item.item_kind === 'muted_digest') {
    tagLabel = '免打扰';
    tagCls = '';
  }

  if (proxyIssueLabels[sr.issue_state] && ['pending', 'resolved', 'sent'].includes(item.status)) {
    tagLabel = proxyIssueLabels[sr.issue_state];
  }
  let subHint = '';
  if (isFiltered) {
    subHint = sr.filter_reason || '低噪消息';
  } else if (isDone) {
    subHint = item.status === 'sent' ? String(sr.sent_reply_text || item.draft_body || '').slice(0, 40) : _fproxyKindLabel(item.item_kind);
  } else if (Array.isArray(sr.key_points) && sr.key_points.length) {
    subHint = `${sr.key_points.length} 项要点${msgCount > 1 ? ` · ${msgCount} 条` : ''}`;
  } else if (sr.why_care) {
    subHint = sr.why_care;
  } else if (msgCount > 1) {
    subHint = `${msgCount} 条消息`;
  }

  return `<div class="fp-row${isSelected ? ' is-selected' : ''}${isUrgent ? ' is-urgent' : ''}" role="option" aria-selected="${isSelected}" tabindex="0" data-cmd="fproxyselect" data-key="${_teamEsc(item.id)}" data-fproxy-item="${_teamEsc(item.id)}">
    <span class="fp-row-av${isGroup ? ' is-group' : ''}" aria-hidden="true">
      <span>${_teamEsc(_teamInitial(chatName))}</span>
      ${dotCls ? `<i class="fp-row-dot ${dotCls}"></i>` : ''}
    </span>
    <div class="fp-row-main">
      <div class="fp-row-top">
        <span class="fp-row-name truncate">${_teamEsc(chatName)}</span>
        ${isGroup ? '<span class="fp-row-kind">群</span>' : ''}
        <span class="fp-row-time">${_teamEsc(_fproxyShortTime(item.updated_at || item.created_at))}</span>
      </div>
      <div class="fp-row-title truncate">${_teamEsc(cleanTitle)}</div>
      <div class="fp-row-meta">
        <span class="fp-row-tag ${tagCls}">${_teamEsc(tagLabel)}</span>
        ${subHint ? `<span class="fp-row-hint truncate">${_teamEsc(subHint)}</span>` : ''}
      </div>
    </div>
    <div class="fp-row-acts">
      ${(isFiltered || item.status === 'dismissed')
        ? `<button type="button" class="fp-row-ico" data-cmd="fproxyrestore" data-key="${_teamEsc(item.id)}" title="恢复到重点" aria-label="恢复到重点">${_teamIcon('restore')}</button>`
        : (!isDone ? `<button type="button" class="fp-row-ico" data-cmd="fproxydismiss" data-key="${_teamEsc(item.id)}" data-rev="${_teamEsc(item.revision || 1)}" title="忽略 (E)" aria-label="忽略此项">${_teamIcon('close')}</button>` : '')}
    </div>
  </div>`;
}

let proxyThread = null;

function _proxyReadingPosition(stream) {
  if (!stream) return null;
  const pane = stream.closest('.fp-thread-scroll');
  const top = pane.scrollTop;
  const atEnd = pane.scrollHeight - pane.clientHeight - top <= 1;
  const bounds = pane.getBoundingClientRect();
  const anchor = top > 0 && !atEnd && [...stream.querySelectorAll('[data-message]')].find(node => {
    const rect = node.getBoundingClientRect();
    return node.dataset.message && rect.bottom > bounds.top && rect.top < bounds.bottom;
  });
  return { item: stream.dataset.item, chat: !!stream.closest('.is-chat-open'), top, atEnd,
    message: anchor?.dataset?.message, offset: anchor ? anchor.getBoundingClientRect().top - bounds.top : 0 };
}

function _restoreProxyReadingPosition(stream, position) {
  if (!stream || !position || stream.dataset.item !== position.item ||
      !!stream.closest('.is-chat-open') !== position.chat) return;
  const pane = stream.closest('.fp-thread-scroll');
  const anchor = position.message && stream.querySelector('[data-message="' + CSS.escape(position.message) + '"]');
  if (position.atEnd) pane.scrollTop = pane.scrollHeight;
  else if (anchor) pane.scrollTop += anchor.getBoundingClientRect().top - pane.getBoundingClientRect().top - position.offset;
  else pane.scrollTop = position.top;
}

function _proxyImageUrl(itemId, message, key) {
  return '/api/feishu/proxy/image?' + new URLSearchParams({ item: itemId, message, key });
}

function _proxyMessageStream(item, messages) {
  const groups = [];
  for (const msg of messages) {
    const photos = (msg.images || []).map(key => ({ message: msg.id, key }));
    const text = photos.length ? msg.text.replace(/!\[Image\]\(\[图片\]\)|\[图片\]/gi, '').trim() : msg.text;
    const previous = groups[groups.length - 1];
    if (photos.length && !text && previous?.photos.length && !previous.text &&
        previous.sender === msg.sender && previous.isSelf === msg.isSelf && msg.ts - previous.lastTs <= 180) {
      previous.photos.push(...photos);
      previous.lastTs = msg.ts;
    } else {
      groups.push({ ...msg, text, photos, lastTs: msg.ts });
    }
  }
  return groups.map((msg, index) => {
    const previous = groups[index - 1];
    const showTime = msg.ts && (!previous || msg.ts - previous.ts >= 300);
    const first = !previous || showTime || previous.sender !== msg.sender || previous.isSelf !== msg.isSelf;
    const key = `${item.id}:${msg.ts}:${index}`;
    const long = msg.text.length > 500;
    const folded = long && !teamState.proxyMsgExpanded.has(key);
    return `${showTime ? `<div class="fp-chat-time">${_teamEsc(_teamFmtTime(msg.ts))}</div>` : ''}
      <div data-message="${_teamEsc(msg.id || msg.message_id || '')}" class="fp-msg${msg.isSelf ? ' is-self' : ''}${first ? ' has-meta' : ''}">
        <span class="fp-msg-av${first ? '' : ' is-ghost'}" aria-hidden="true">${msg.isSelf ? '我' : _teamEsc(_teamInitial(msg.sender))}</span>
        <div class="fp-msg-col">
          ${first && item.chat_type !== 'p2p' && !msg.isSelf ? `<div class="fp-msg-meta">${_teamEsc(msg.sender)}</div>` : ''}
          <div class="fp-bubble${msg.isSelf ? ' is-self' : ''}">
            ${msg.text ? `<div class="fp-bubble-txt">${_teamEsc(folded ? msg.text.slice(0, 460) + '…' : msg.text)}</div>` : ''}
            ${msg.photos.length ? `<button type="button" class="fp-bubble-more" data-cmd="fproxyphotos" data-key="${_teamEsc(item.id)}" data-photos="${_teamEsc(JSON.stringify(msg.photos))}">查看 ${msg.photos.length} 张图片</button>` : ''}
            ${long ? `<button type="button" class="fp-bubble-more" data-cmd="fproxymsgexpand" data-key="${_teamEsc(key)}">${folded ? '展开全文' : teamUiText('收起')}</button>` : ''}
          </div>
        </div>
      </div>`;
  }).join('') || '<div class="fp-msg-empty">暂无可显示的消息</div>';
}

function _proxyThreadHtml(item, isDemo) {
  const excerpt = () => _proxyMessageStream(item, _fproxyParseChatMessages(item));
  if (!teamState.proxyChatOpen || isDemo) return excerpt();
  const scan = teamState.overview?.feishu_proxy?.config?.last_scan_at || 0;
  const key = `${item.id}:${item.revision}:${scan}`;
  if (proxyThread?.key !== key) {
    const state = { key, messages: proxyThread?.id === item.id ? proxyThread.messages : null, id: item.id, error: '' };
    const firstLoad = !state.messages;
    proxyThread = state;
    api('/api/feishu/proxy/thread?item=' + encodeURIComponent(item.id)).then(res => {
      if (!Array.isArray(res.messages)) throw new Error('未能读取飞书对话');
      state.messages = res.messages;
    }).catch(err => {
      state.error = err.message || '未能读取飞书对话';
    }).finally(() => {
      const stream = document.querySelector('.is-chat-open .fp-chat-stream');
      if (proxyThread !== state || stream?.dataset.item !== item.id) return;
      const pane = stream.closest('.fp-thread-scroll');
      const position = _proxyReadingPosition(stream);
      stream.innerHTML = _proxyThreadHtml(item, isDemo);
      if (firstLoad && position.top === 0 && state.messages) {
        const ids = item.source_msg_ids || [];
        const anchor = [...stream.querySelectorAll('[data-message]')].find(node => ids.includes(node.dataset.message));
        if (anchor) pane.scrollTop += anchor.getBoundingClientRect().top - pane.getBoundingClientRect().top - 16;
        else pane.scrollTop = pane.scrollHeight;
      } else _restoreProxyReadingPosition(stream, position);
    });
  }
  if (proxyThread.messages) return _proxyMessageStream(item, proxyThread.messages);
  const status = proxyThread.error ? `${_teamEsc(proxyThread.error)} · 显示本机摘录` : '正在读取最近对话…';
  return `<div class="fp-chat-time" role="status">${status}</div>` + excerpt();
}

function _renderProxyDetailPaneHtml(item, lines, feishu, buckets, ctx) {
  if (!item) {
    const { needsFirstScan, scopeMode, inScopeChats, cfg, activeFilter } = ctx;
    const isFocusEmpty = activeFilter === 'focus' && !teamState.proxyQuery;
    const fyiCnt = buckets.fyi.length;
    const doneCnt = buckets.done.length;
    const filtCnt = buckets.filtered.length;

    if (teamState.proxyBusy) {
      return `<div class="fp-empty-stage">
        <span class="ap-live-spinner" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
        <strong>正在扫描飞书会话并提炼重点…</strong>
        <p>自动跳过机器人刷屏、寒暄、验证码和已回复对话，只保留真正需要你决策或回复的事项。</p>
      </div>`;
    }

    return `<div class="fp-empty-stage">
      <span class="fp-empty-ico" aria-hidden="true">${_teamIcon(isFocusEmpty ? 'inbox' : 'search')}</span>
      <strong>${teamState.proxyQuery
        ? `未找到匹配「${_teamEsc(teamState.proxyQuery)}」的消息`
        : (needsFirstScan
          ? '扫描飞书，只看真正需要你处理的事'
          : (isFocusEmpty
            ? (feishu.user_logged_in ? '当前没有待跟进事项' : '尚未连接本人飞书账号')
            : '当前分类暂无消息'))}</strong>
      <p>${teamState.proxyQuery
        ? '试试换个关键词，或切换左侧分类查看顺手看、已过滤与已处理记录。'
        : (needsFirstScan
          ? '自动拉取你的私聊与勾选群，过滤机器人通知、寒暄和已回复对话，按 IM 会话流清爽呈现。'
          : (isFocusEmpty && feishu.user_logged_in
            ? `「${_teamEsc(_fproxyScopeLabel(scopeMode))}」覆盖 ${inScopeChats} 个会话。${cfg.last_scan_at ? `上次扫描 ${_teamEsc(_teamFmtTime(cfg.last_scan_at))}。` : '尚未完成扫描。'}${cfg.last_scan_summary?.errors?.length ? '部分会话读取失败，可重试。' : ''}`
            : '从左侧选择任意会话即可查看 AI 提炼要点、原始对话并就地回复。'))}</p>
      <div class="fp-empty-acts">
        ${teamState.proxyQuery
          ? '<button type="button" class="btn-sm primary" data-cmd="fproxyclearquery">清除搜索</button>'
          : (feishu.user_logged_in
            ? `<button type="button" class="btn-sm primary" data-cmd="fproxyscan" ${teamState.proxyBusy ? 'disabled' : ''}>${_teamIcon('refresh')}<span>${needsFirstScan ? '立即扫描飞书' : '扫描新消息'}</span></button>`
            : '<button type="button" class="btn-sm primary" data-cmd="teamconnectfeishu">一键连接飞书</button>')}
        ${isFocusEmpty && fyiCnt > 0 ? `<button type="button" class="btn-sm" data-cmd="fproxyfilter" data-key="fyi">顺手看 (${fyiCnt})</button>` : ''}
        ${isFocusEmpty && doneCnt > 0 ? `<button type="button" class="btn-sm" data-cmd="fproxyfilter" data-key="done">已处理 (${doneCnt})</button>` : ''}
        ${isFocusEmpty && !fyiCnt && filtCnt > 0 ? `<button type="button" class="btn-sm" data-cmd="fproxyfilter" data-key="filtered">查看已过滤 (${filtCnt})</button>` : ''}
        ${!teamState.proxyQuery ? '<button type="button" class="team-text-btn" data-cmd="fproxydemo">本地演练</button>' : ''}
      </div>
    </div>`;
  }

  const sr = item.self_review || {};
  const isDemo = Boolean(sr.is_demo) || String(item.id || '').startsWith('demo_fpi_');
  const hits = Array.isArray(sr.evidence_hits) ? sr.evidence_hits : [];
  const keyPoints = Array.isArray(sr.key_points) ? sr.key_points.filter(Boolean).slice(0, 4) : [];
  const mutedReasons = Array.isArray(sr.muted_gate_reasons) ? sr.muted_gate_reasons : [];
  const isTask = item.item_kind === 'task_proposal';
  const isMuted = item.item_kind === 'muted_digest';
  const isBot = Boolean(sr.is_bot_source);
  const isFileOnly = Boolean(sr.file_only);
  const isPending = item.status === 'pending';
  const isFiltered = item.status === 'filtered';
  const isDone = ['sent', 'approved', 'dismissed', 'resolved'].includes(item.status);
  const msgCount = Math.max(1, Number(sr.message_count || (item.source_msg_ids || []).length || 1));
  const msgLink = String(sr.message_link || '').trim();
  const whyCare = String(sr.why_care || '').trim();
  const prio = _fproxyPriorityMeta(sr, item.item_kind);
  const lineName = (lines || []).find(l => l.id === item.target_line_id)?.name || '';
  const chatName = String(item.chat_name || item.chat_id || '飞书会话');
  const canSend = isDemo || Boolean(feishu?.capabilities?.send_reply);
  const hasRiskWarn = sr.risk === 'high' || item.echo_guard_flag;
  const cleanTitle = _fproxyCleanTitle(item);
  const draftVal = Object.prototype.hasOwnProperty.call(teamState.proxyDraftEdits, item.id)
    ? teamState.proxyDraftEdits[item.id]
    : (teamState.proxyChatOpen && !sr.research ? '' : _fproxyDefaultReplyDraft(item));

  const canCompose = isPending && !isBot && !isMuted;

  return `<header class="fp-thread-head">
    <div class="fp-thread-head-l">
      <button type="button" class="fp-mob-back" data-cmd="fproxyback" aria-label="返回消息列表">${_teamIcon('arrowLeft')}<span>收件箱</span></button>
      <span class="fp-row-av${item.chat_type === 'p2p' ? '' : ' is-group'}" aria-hidden="true"><span>${_teamEsc(_teamInitial(chatName))}</span></span>
      <div class="fp-thread-who">
        <div class="fp-thread-name-row">
          <strong class="truncate">${_teamEsc(chatName)}</strong>
          <span class="fp-row-tag ${isPending ? prio.cls : (item.status === 'sent' || item.status === 'approved' ? 'is-reply' : '')}">${_teamEsc(
            isFiltered ? '已过滤' : (['pending','resolved','sent'].includes(item.status) && proxyIssueLabels[sr.issue_state]) || (isDone ? (item.status === 'sent' ? teamUiText('已回复') : (item.status === 'approved' ? (item.linked_task_id ? '已建任务' : '已存库') : '已忽略')) : (isFileOnly ? '文件同步' : prio.label))
          )}</span>
          ${isDemo ? '<span class="fp-meta-chip">演练</span>' : ''}
        </div>
        <div class="fp-thread-sub">
          <span>${item.chat_type === 'p2p' ? '私聊' : '群聊'}</span>
          ${lineName && item.target_line_id !== 'personal' ? `<span>· ${_teamEsc(lineName)}</span>` : ''}
          ${teamState.proxyChatOpen ? '' : `<span>· ${msgCount} 条跟进消息</span>`}
        </div>
      </div>
    </div>
    <div class="fp-thread-acts">
      ${!teamState.proxyChatOpen ? `<button type="button" class="btn-sm" data-cmd="fproxyselect" data-key="${_teamEsc(item.id)}">打开对话</button>` : ''}
      ${isPending ? `
        ${!isMuted && !isFileOnly ? `<button type="button" class="btn-sm${isTask ? ' primary' : ''}" data-cmd="fproxytotask" data-key="${_teamEsc(item.id)}" data-rev="${_teamEsc(item.revision || 1)}">${isTask ? '1 键建任务' : '转任务'}</button>` : ''}
        <button type="button" class="btn-sm" data-cmd="fproxytokb" data-key="${_teamEsc(item.id)}" data-rev="${_teamEsc(item.revision || 1)}">存私密库</button>
        ${msgLink ? `<button type="button" class="fp-ico-btn" data-cmd="fkbopenurl" data-key="${_teamEsc(msgLink)}" title="在飞书中打开">${_teamIcon('external')}</button>` : ''}
        <button type="button" class="fp-ico-btn" data-cmd="fproxydismiss" data-key="${_teamEsc(item.id)}" data-rev="${_teamEsc(item.revision || 1)}" title="忽略此项 (E)" aria-label="忽略此项">${_teamIcon('archive')}</button>
      ` : `
        ${(isFiltered || item.status === 'dismissed') ? `<button type="button" class="btn-sm primary" data-cmd="fproxyrestore" data-key="${_teamEsc(item.id)}">恢复到重点</button>` : ''}
        ${msgLink ? `<button type="button" class="fp-ico-btn" data-cmd="fkbopenurl" data-key="${_teamEsc(msgLink)}" title="在飞书中打开">${_teamIcon('external')}</button>` : ''}
      `}
    </div>
  </header>

  <div class="fp-thread-scroll">
    <div class="fp-thread-inner">
      <details${_teamFoldAttrs(`proxy-brief-${item.id}`)} class="fp-brief${hasRiskWarn ? ' is-warn' : ''}" aria-label="AI 提炼要点">
        <summary class="fp-brief-kicker">
          <span class="fp-brief-badge">${_teamIcon('spark')}<span>跟进要点</span></span>
          ${hasRiskWarn ? '<span>需人工核验</span>' : ''}
          ${whyCare ? `<span class="fp-brief-why">${_teamEsc(whyCare)}</span>` : ''}
          ${isFiltered && sr.filter_reason ? `<span class="fp-brief-why">· ${_teamEsc(sr.filter_reason)}</span>` : ''}
          ${sr.llm_distilled ? '<span class="fp-meta-chip">语义精炼</span>' : ''}
          ${mutedReasons.length ? `<span class="fp-meta-chip">命中：${_teamEsc(mutedReasons.join(' / '))}</span>` : ''}
        </summary>
        <div class="fp-brief-title">${_teamEsc(cleanTitle)}</div>
        ${keyPoints.length ? `<ol class="fp-brief-pts">
          ${keyPoints.map(pt => `<li>${_teamEsc(pt)}</li>`).join('')}
        </ol>` : ''}
        ${hasRiskWarn ? `<div class="fp-brief-warn">${item.echo_guard_flag ? '已触发防双代理互聊熔断，请人工核验后操作。' : '涉及敏感或高风险内容，请人工确认。'}</div>` : ''}
        ${hits.length ? `<div class="fp-brief-ev">
          <span class="fp-brief-ev-lbl">知识库参考</span>
          <span><strong>${_teamEsc(hits[0].title || '参考')}</strong> — ${_teamEsc(String(hits[0].excerpt || '').slice(0, 120))}</span>
        </div>` : ''}
        ${(sr.evidence || []).map(e => `<div class="fp-brief-ev"><span class="fp-brief-ev-lbl">${_teamEsc(({peer:'原请求', native_reply:'飞书回复', local_context:'本人补充', workbench_reply:'工作台回复'})[e.source] || '依据')}</span><span>${e.source === 'image' && e.key ? `<button type="button" class="fp-bubble-more" data-cmd="fproxyphotos" data-key="${_teamEsc(item.id)}" data-photos="${_teamEsc(JSON.stringify([{message:e.id,key:e.key}]))}">查看已引用图片</button>` : _teamEsc(e.text)} <small>${_teamEsc(_teamFmtTime(e.ts || e.collected_at))}</small></span></div>`).join('')}
        ${sr.due_at && ['promised','due'].includes(sr.issue_state) ? `<p>核对时间 · ${_teamEsc(_teamFmtTime(sr.due_at))}</p>` : ''}
        ${canCompose ? `<button type="button" class="btn-sm" data-cmd="fproxycontext" data-key="${_teamEsc(item.id)}" data-rev="${_teamEsc(item.revision)}">给 Agent 补充背景</button>` : ''}
      </details>
      ${_fproxyResearchHtml(sr.research, 'proxy-research-' + item.id, whyCare)}
      <div class="fp-chat-stream" data-item="${_teamEsc(item.id)}">${_proxyThreadHtml(item, isDemo)}</div>
    </div>
  </div>

  ${canCompose ? `<div class="fp-composer">
    <div class="fp-composer-box">
      <textarea class="fp-composer-ta" name="draft_body" rows="1" data-fproxy-draft="${_teamEsc(item.id)}" data-fproxy-rev="${_teamEsc(item.revision || 1)}" aria-label="回复内容" placeholder="给${_teamEsc(chatName)}发消息…">${_teamEsc(draftVal)}</textarea>
      <div class="fp-composer-foot">
        <div class="fp-composer-tools">
          <button type="button" class="fp-draft-tool" aria-label="使用拟稿" title="使用拟稿" data-cmd="fproxyusedraft" data-key="${_teamEsc(item.id)}">${_teamIcon('spark')}</button>
          <button type="button" class="fp-draft-tool fp-edit-tool" data-cmd="fproxycopydraft" data-key="${_teamEsc(item.id)}" aria-label="复制草稿" title="复制草稿">${_teamIcon('copy')}</button>
          <button type="button" class="fp-draft-tool fp-edit-tool" data-cmd="fproxycleardraft" data-key="${_teamEsc(item.id)}" aria-label="清空草稿" title="清空草稿">${_teamIcon('trash')}</button>
        </div>
        ${canSend
          ? `<button type="button" class="fp-send-btn" data-cmd="fproxyreply" data-key="${_teamEsc(item.id)}" data-rev="${_teamEsc(item.revision || 1)}" title="${isDemo ? '本地演练发送' : '以本人身份发送'} (⌘/Ctrl + Enter)"${draftVal.trim() ? '' : ' disabled'}>${isDemo ? '演练发送' : `<span class="sr-only">${teamUiText('发送')}</span>`}<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m21 3-7 18-3.2-7.8L3 10l18-7Z"/><path d="m10.8 13.2 6-6"/></svg></button>`
          : `<button type="button" class="fp-send-btn" data-cmd="fproxygrantscopes" data-key="${_teamEsc(item.id)}">授权发送</button>`}
      </div>
    </div>
  </div>` : `<div class="fp-composer-readonly">
    <span class="fp-composer-hint">${isFiltered
      ? `该消息因「${_teamEsc(sr.filter_reason || '低噪/机器人规则')}」自动过滤，可随时恢复至重点列表。`
      : (isMuted
        ? '免打扰会话低噪折叠摘要，无需立刻回复，可按需存入私密知识库。'
        : (isBot
          ? '应用/机器人通知不可直接回复，可转为任务或存入私密库。'
          : (item.status === 'sent'
            ? `已于 ${_teamEsc(_teamFmtTime(sr.sent_at || item.updated_at))} 回复该会话。`
            : (item.status === 'approved'
              ? (item.linked_task_id ? '已转为正式任务进入执行队列。' : '已沉淀到本机私密知识库（L1）。')
              : item.status === 'resolved' ? '已根据回复标为处理完成。' : '已忽略该消息，可随时恢复。'))))}</span>
    <div class="fp-composer-ro-acts">
      ${(isFiltered || item.status === 'dismissed') ? `<button type="button" class="btn-sm primary" data-cmd="fproxyrestore" data-key="${_teamEsc(item.id)}">恢复到重点</button>` : ''}
      ${isPending && (isBot || isMuted) ? `<button type="button" class="btn-sm" data-cmd="fproxytokb" data-key="${_teamEsc(item.id)}" data-rev="${_teamEsc(item.revision || 1)}">存私密库</button>` : ''}
    </div>
  </div>`}`;
}

function _renderTeamProxySectionHtml(org, ov) {
  _scheduleProxyRefresh();
  const pov = ov.feishu_proxy || {};
  const cfg = pov.config || { scope_mode: 'selected', auto_poll: false };
  const stats = pov.stats || {};
  const lines = ov.lines || [];
  const feishu = ov.feishu || pov.feishu || {};
  const scopeMode = cfg.scope_mode || 'selected';
  const totalChats = Number(stats.total_chats || 0);
  const inScopeChats = Number(stats.in_scope_count || 0);
  const unscannedInScope = Number(stats.unscanned_in_scope || 0);
  const filteredCount = Number(stats.filtered_count || (pov.filtered_items || []).length || 0);
  const missingHints = Array.isArray(feishu.missing_capability_hints) ? feishu.missing_capability_hints : [];
  const needsFirstScan = feishu.user_logged_in && totalChats === 0 && !cfg.last_scan_at;

  const buckets = _fproxyGetBuckets(pov);
  const validFilters = ['focus', 'urgent', 'reply', 'task', 'fyi', 'filtered', 'done'];
  const activeFilter = validFilters.includes(teamState.proxyFilter) ? teamState.proxyFilter : 'focus';
  let rawList = buckets[activeFilter] || buckets.focus;
  if (teamState.proxyChatOpen) {
    const all = [...buckets.focus, ...buckets.fyi, ...buckets.done, ...buckets.filtered];
    const selected = all.find(it => it.id === teamState.proxySelectedId);
    const contacts = new Map();
    for (const it of all.sort((a, b) => b.updated_at - a.updated_at)) {
      const id = it.chat_id || it.id;
      if ((!contacts.has(id) && it.status !== 'filtered') || it.id === selected?.id) contacts.set(id, it);
    }
    rawList = [...contacts.values()];
  }
  const query = String(teamState.proxyQuery || '').trim();
  const visibleItems = query && !teamState.proxyChatOpen ? rawList.filter(it => _fproxyMatchQuery(it, query)) : rawList;

  // Keep desktop detail pane populated automatically whenever active list has items
  let selectedItem = visibleItems.find(it => it.id === teamState.proxySelectedId) || null;
  if (!selectedItem && visibleItems.length) {
    selectedItem = visibleItems[0];
    teamState.proxySelectedId = selectedItem.id;
  } else if (!visibleItems.length) {
    teamState.proxySelectedId = '';
    teamState.proxyChatOpen = false;
  }

  const isFocusGroup = ['focus', 'urgent', 'reply', 'task'].includes(activeFilter);
  const primaryTabs = [
    { key: 'focus', label: '重点', cnt: buckets.focus.length, active: isFocusGroup },
    { key: 'fyi', label: '顺手看', cnt: buckets.fyi.length, active: activeFilter === 'fyi' },
    { key: 'filtered', label: '已过滤', cnt: filteredCount, active: activeFilter === 'filtered' },
    { key: 'done', label: '已处理', cnt: buckets.done.length, active: activeFilter === 'done' },
  ];
  const subFilters = [
    { key: 'focus', label: teamUiText('全部'), cnt: buckets.focus.length },
    { key: 'urgent', label: '紧急', cnt: buckets.urgent.length, urgent: buckets.urgent.length > 0 },
    { key: 'reply', label: teamUiText('待回复'), cnt: buckets.reply.length },
    { key: 'task', label: '待建任务', cnt: buckets.task.length },
  ];

  const oauthStripHtml = _renderFeishuOAuthStripHtml(feishu);
  const isActionBucket = isFocusGroup;

  return `<div class="fp-workspace${teamState.proxyChatOpen && selectedItem ? ' is-chat-open' : ''}">
    <div class="fp-toolbar">
      <div class="fp-toolbar-l">
        <div class="fp-scope-seg" role="tablist" aria-label="飞书监听范围切换">
          <button type="button" class="fp-scope-btn${scopeMode === 'selected' ? ' is-active' : ''}" role="tab" aria-selected="${scopeMode === 'selected'}" data-cmd="fproxyscope" data-key="selected">私聊 + 勾选群</button>
          <button type="button" class="fp-scope-btn${scopeMode === 'all_active' ? ' is-active' : ''}" role="tab" aria-selected="${scopeMode === 'all_active'}" data-cmd="fproxyscope" data-key="all_active">全部活跃</button>
          <button type="button" class="fp-scope-btn${scopeMode === 'all_including_muted' ? ' is-active' : ''}" role="tab" aria-selected="${scopeMode === 'all_including_muted'}" data-cmd="fproxyscope" data-key="all_including_muted">含免打扰</button>
        </div>
        ${totalChats > 0
          ? `<button type="button" class="fp-cov-btn" data-cmd="fproxyopenchats" title="管理飞书会话跟进范围">
              <span>${inScopeChats}/${totalChats} ${teamUiText('会话')}</span>
              <span class="fp-cov-arr">›</span>
            </button>`
          : `<button type="button" class="fp-cov-btn" data-cmd="fproxyscan" ${teamState.proxyBusy ? 'disabled' : ''}>尚未拉取会话 ›</button>`}
      </div>
      <div class="fp-toolbar-r">
        ${feishu.user_logged_in && missingHints.length && !teamState.proxyScopeOAuth
          ? `<button type="button" class="fp-perm-pill is-miss" data-cmd="fproxygrantscopes" ${teamState.feishuBusy ? 'disabled' : ''} title="点击 1 键增量补充代发消息权限"><i></i><span>缺代发权限 · 一键授权</span></button>`
          : ''}
        <button type="button" class="fp-poll-btn${cfg.auto_poll ? ' is-on' : ''}" data-cmd="fproxytogglepoll" data-val="${cfg.auto_poll ? '0' : '1'}" title="${_teamEsc(cfg.auto_poll ? `每 ${cfg.poll_interval_sec || 180} 秒巡检 · 上次扫描 ${_teamFmtTime(cfg.last_scan_at) || '尚无记录'}` : '开启后台自动巡检')}">
          <i aria-hidden="true"></i>
          <span>自动巡检</span>
        </button>
        ${feishu.user_logged_in
          ? `<button type="button" class="btn-sm primary fp-scan-btn" data-cmd="fproxyscan" ${teamState.proxyBusy ? 'disabled' : ''}>${teamState.proxyBusy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>' : _teamIcon('refresh')}<span>${teamState.proxyBusy ? teamUiText('扫描中…') : (unscannedInScope > 0 && totalChats > 0 ? `扫描 · ${unscannedInScope}新` : '扫描飞书')}</span></button>`
          : `<button type="button" class="btn-sm primary" data-cmd="teamconnectfeishu">连接飞书</button>`}
      </div>
    </div>

    ${oauthStripHtml}

    <div class="fp-split">
      <aside class="fp-list-pane" aria-label="飞书消息收件箱">
        ${teamState.proxyChatOpen ? '<div class="fp-contact-heading">联系人</div>' : ''}
        <div class="fp-list-head">
          <div class="fp-search-wrap">
            <span class="fp-search-ico" aria-hidden="true">${_teamIcon('search')}</span>
            <input type="search" id="fproxySearchInput" class="fp-search-inp" value="${_teamEsc(teamState.proxyQuery)}" placeholder="搜索人名、群名或关键词… ( / )" autocomplete="off">
            ${teamState.proxyQuery ? `<button type="button" class="fp-search-clear" data-cmd="fproxyclearquery" aria-label="清除搜索">×</button>` : ''}
          </div>
          <div class="fp-filter-tabs" role="tablist" aria-label="消息主分类">
            ${primaryTabs.map(t => `<button type="button" class="fp-ftab${t.active ? ' is-active' : ''}" role="tab" aria-selected="${t.active}" data-cmd="fproxyfilter" data-key="${t.key}"><span>${t.label}</span>${t.cnt > 0 ? `<em>${t.cnt}</em>` : ''}</button>`).join('')}
          </div>
          ${(isFocusGroup && buckets.focus.length > 0) ? `<div class="fp-subfilter-row" role="tablist" aria-label="重点快速过滤">
            <div class="fp-subfilter-chips">
              ${subFilters.map(f => `<button type="button" class="fp-subchip${activeFilter === f.key ? ' is-active' : ''}${f.urgent ? ' has-urgent' : ''}" role="tab" aria-selected="${activeFilter === f.key}" data-cmd="fproxyfilter" data-key="${f.key}"><span>${f.label}</span>${f.key !== 'focus' && f.cnt > 0 ? `<em>${f.cnt}</em>` : ''}</button>`).join('')}
            </div>
            <div class="fp-list-subacts">
              <button type="button" class="fp-mini-link" data-cmd="fproxyreclean" ${teamState.proxyBusy ? 'disabled' : ''} title="重新识别并过滤低噪与机器人消息">去噪</button>
              <button type="button" class="fp-mini-link" data-cmd="fproxydismissall" ${teamState.proxyBusy ? 'disabled' : ''} title="忽略全部重点消息">${teamUiText('清空')}</button>
            </div>
          </div>` : (query ? `<div class="fp-list-subbar"><span>匹配 ${visibleItems.length} 条</span></div>` : '')}
        </div>

        <div class="fp-list-scroll" role="listbox" aria-label="消息列表">
          ${visibleItems.length
            ? visibleItems.map(it => _renderProxyInboxRowHtml(it, selectedItem && selectedItem.id === it.id, teamState.proxyChatOpen ? '' : activeFilter)).join('')
            : `<div class="fp-list-empty">
                <strong>${teamState.proxyBusy ? '正在扫描…' : (query ? '无匹配结果' : (activeFilter === 'focus' ? '重点已清空' : teamUiText('暂无记录')))}</strong>
                <span>${teamState.proxyBusy
                  ? '正在提炼关键事项'
                  : (query
                    ? '可清空关键词或切换分类'
                    : (activeFilter === 'focus' && buckets.fyi.length
                      ? `还有 ${buckets.fyi.length} 条顺手看消息`
                      : (cfg.last_scan_at ? `上次扫描 ${_fproxyShortTime(cfg.last_scan_at)}` : '点击右上角扫描飞书')))}</span>
                ${!teamState.proxyBusy && !query && activeFilter === 'focus' && buckets.fyi.length
                  ? `<button type="button" class="fp-mini-link" data-cmd="fproxyfilter" data-key="fyi">切到顺手看 ›</button>`
                  : ''}
              </div>`}
        </div>
      </aside>

      <section class="fp-detail-pane" aria-label="消息对话详情">
        ${_renderProxyDetailPaneHtml(selectedItem, lines, feishu, buckets, {
          needsFirstScan,
          scopeMode,
          inScopeChats,
          cfg,
          filteredCount,
          activeFilter,
        })}
      </section>
    </div>
  </div>`;
}

function _renderKbEntryCardHtml(entry, lines, spacesByTier) {
  const tierMeta = _fkbTierMeta(entry.tier);
  const lineName = (lines || []).find(l => l.id === entry.line_id)?.name || teamUiText('个人工作');
  const hasRemote = Boolean(entry.remote_token);
  const redactions = Array.isArray(entry.redactions) ? entry.redactions : [];
  const hasTeamSpace = Boolean(spacesByTier?.feishu_team?.root_token);
  const hasPersonalSpace = Boolean(spacesByTier?.feishu_personal?.root_token);
  const previewBody = String(entry.content_md || '').slice(0, 360) + (String(entry.content_md || '').length > 360 ? '…' : '');

  return `<article class="team-kb-card" data-fkb-entry="${_teamEsc(entry.id)}">
    <header class="team-proxy-card-head">
      <div class="team-proxy-card-chips">
        <span class="chip ${entry.tier === 'feishu_team' ? 'ok' : ''}">${_teamEsc(tierMeta.badge)}</span>
        <span class="chip">${_teamEsc(_fkbKindLabel(entry.kind))}</span>
        <span class="chip">${_teamEsc(lineName)}</span>
        ${entry.validated_count ? `<span class="chip ok">已验证 ${Number(entry.validated_count)} 次</span>` : ''}
        ${entry.promote_status === 'recommended' ? '<span class="chip ok">推荐共享团队</span>' : ''}
        ${entry.promote_status === 'promoted' ? '<span class="chip">已晋升</span>' : ''}
        ${entry.promote_status === 'skill_published' ? '<span class="chip ok">已编译 Skill</span>' : ''}
        ${hasRemote ? `<span class="chip ok">已同步飞书 v${Number(entry.remote_rev || 1)}</span>` : ''}
      </div>
      <span class="hint">${_teamFmtTime(entry.updated_at)}</span>
    </header>
    <div class="team-kb-title">${_teamEsc(entry.title)}</div>
    <pre class="team-kb-excerpt">${_teamEsc(previewBody)}</pre>
    ${redactions.length ? `<div class="team-kb-redactions">检测到潜在敏感项：${redactions.map(t => `<code>${_teamEsc(t)}</code>`).join(' ')}（晋升至团队时将强制脱敏）</div>` : ''}
    <div class="team-proxy-acts">
      ${entry.tier !== 'feishu_team'
        ? `<button type="button" class="btn-sm primary" data-cmd="fkbpromotepreview" data-key="${_teamEsc(entry.id)}">脱敏预览并晋升到团队${hasTeamSpace ? '' : '（先入本地待同步）'}</button>`
        : `<button type="button" class="btn-sm primary" data-cmd="fkbsyncentry" data-key="${_teamEsc(entry.id)}" ${teamState.kbBusy ? 'disabled' : ''}>${hasRemote ? '增量追加到飞书文档' : '写入团队飞书目录'}</button>`}
      ${entry.tier === 'local_private'
        ? `<button type="button" class="btn-sm" data-cmd="fkbpromotepersonal" data-key="${_teamEsc(entry.id)}">${hasPersonalSpace ? '同步到个人飞书目录' : '归档至个人飞书层'}</button>`
        : ''}
      ${entry.tier === 'feishu_personal'
        ? `<button type="button" class="btn-sm" data-cmd="fkbsyncentry" data-key="${_teamEsc(entry.id)}" ${teamState.kbBusy ? 'disabled' : ''}>${hasRemote ? '追加更新个人飞书' : '写入个人飞书目录'}</button>`
        : ''}
      ${entry.kind !== 'skill_draft'
        ? `<button type="button" class="btn-sm" data-cmd="fkbcompileskill" data-key="${_teamEsc(entry.id)}">编译为 Skill</button>`
        : ''}
      <button type="button" class="btn-sm" data-cmd="fkbvalidate" data-key="${_teamEsc(entry.id)}">有效 +1</button>
      ${entry.remote_url ? `<button type="button" class="btn-sm" data-cmd="fkbopenurl" data-key="${_teamEsc(entry.remote_url)}">${_teamIcon('external')}<span>打开飞书文档</span></button>` : ''}
      <button type="button" class="btn-sm subtle" data-cmd="fkbdelete" data-key="${_teamEsc(entry.id)}">${teamUiText('删除')}</button>
    </div>
  </article>`;
}

function _renderTeamKbSectionHtml(org, ov) {
  const kb = ov.kb || { spaces_by_tier: {}, entries: [], counts: { local_private: 0, feishu_personal: 0, feishu_team: 0 } };
  const tier = ['local_private', 'feishu_personal', 'feishu_team'].includes(teamState.kbTier) ? teamState.kbTier : 'local_private';
  const counts = kb.counts || {};
  const spacesByTier = kb.spaces_by_tier || {};
  const activeSpace = spacesByTier[tier] || null;
  const tierMeta = _fkbTierMeta(tier);
  const lines = ov.lines || [];
  const entries = (kb.entries || []).filter(e => e.tier === tier);

  return `<div class="team-main-stack">
    <section class="team-kb-tier-bar" role="tablist" aria-label="三层隐私知识库切换">
      <button type="button" class="team-tier-tab${tier === 'local_private' ? ' is-active' : ''}" role="tab" aria-selected="${tier === 'local_private'}" data-cmd="fkbtier" data-key="local_private">
        <span class="team-tier-tab-top">${_teamIcon('lock')}<strong>L1 本机私密</strong><span class="chip">${Number(counts.local_private || 0)}</span></span>
        <span class="team-tier-tab-sub">默认沉淀地 · 永不自动上传</span>
      </button>
      <button type="button" class="team-tier-tab${tier === 'feishu_personal' ? ' is-active' : ''}" role="tab" aria-selected="${tier === 'feishu_personal'}" data-cmd="fkbtier" data-key="feishu_personal">
        <span class="team-tier-tab-top">${_teamIcon('bookmark')}<strong>L2 个人飞书目录</strong><span class="chip">${Number(counts.feishu_personal || 0)}</span></span>
        <span class="team-tier-tab-sub">个人云端空间 · 仅本人可见</span>
      </button>
      <button type="button" class="team-tier-tab${tier === 'feishu_team' ? ' is-active' : ''}" role="tab" aria-selected="${tier === 'feishu_team'}" data-cmd="fkbtier" data-key="feishu_team">
        <span class="team-tier-tab-top">${_teamIcon('users')}<strong>L3 团队公共目录</strong><span class="chip">${Number(counts.feishu_team || 0)}</span></span>
        <span class="team-tier-tab-sub">专属一级目录 · 脱敏共享</span>
      </button>
    </section>

    <section class="team-jail-banner">
      <div class="team-jail-l">
        <span class="team-jail-ico">${_teamIcon('shield')}</span>
        <div class="team-row-text">
          <div class="team-row-title-line">
            <strong>${_teamEsc(tierMeta.title)}</strong>
            <span class="chip ok">写入围栏已开启</span>
          </div>
          <span class="hint">${_teamEsc(tierMeta.desc)}</span>
          ${tier !== 'local_private' && activeSpace?.root_token
            ? `<div class="team-jail-meta">专属根目录：<strong>${_teamEsc(activeSpace.name)}</strong> · <code>${_teamEsc(activeSpace.root_token)}</code>（${activeSpace.root_kind === 'drive' ? '云盘文件夹' : 'Wiki 节点'}，子白名单 ${(activeSpace.allowed_tokens || []).length} 项）</div>`
            : ''}
        </div>
      </div>
      <div class="team-row-right">
        ${tier !== 'local_private'
          ? `${activeSpace?.root_url ? `<button type="button" class="btn-sm" data-cmd="fkbopenurl" data-key="${_teamEsc(activeSpace.root_url)}">${_teamIcon('external')}<span>打开目录</span></button>` : ''}
             <button type="button" class="btn-sm${activeSpace?.root_token ? '' : ' primary'}" data-cmd="fkbopeninit" data-key="${_teamEsc(tier)}">${activeSpace?.root_token ? '重新绑定目录' : '一键初始化专属目录'}</button>`
          : `<button type="button" class="btn-sm primary" data-cmd="fkbopennew">＋ 记录私密经验</button>`}
      </div>
    </section>

    <section class="team-group">
      <div class="team-group-head">
        <div>
          <h3>${_teamEsc(tierMeta.badge)}条目（${entries.length}）</h3>
          <p class="team-group-desc">${tier === 'local_private'
            ? '先在本机沉淀复盘，确认具备通用价值后再点击「脱敏预览并晋升到团队」'
            : (tier === 'feishu_personal'
              ? '个人飞书空间仅本人可见，支持追加更新并按需脱敏晋升到团队'
              : '团队经验在专属目录内增量追加（不覆盖人工手改），连续验证有效后可 1 键编译为团队 Skill')}</p>
        </div>
      </div>
      ${entries.length
        ? `<div class="team-card-stack">${entries.map(e => _renderKbEntryCardHtml(e, lines, spacesByTier)).join('')}</div>`
        : `<div class="team-empty-panel">
            <div class="team-empty-copy">
              <strong>当前层级还没有知识条目</strong>
              <span>${tier === 'feishu_team'
                ? '你可以先在「L1 本机私密」沉淀经验后经脱敏预览一键晋升，或直接点击右上角「＋ 记录经验」写入团队公共库。'
                : '从「飞书个人代理」一键保存沟通结论，或点击「＋ 记录经验」写下踩坑与复盘。'}</span>
            </div>
            <button type="button" class="btn-sm primary" data-cmd="fkbopennew">＋ 记录经验</button>
          </div>`}
    </section>
  </div>`;
}

function teamView() {
  const ov = teamState.overview || {};
  const orgs = ov.orgs || [];
  const org = _teamSelectedOrg();
  const sec = _teamActiveSection();
  const secMeta = TEAM_SECTIONS.find(s => s.id === sec) || TEAM_SECTIONS[0];

  if (teamState.loading && !teamState.loaded) {
    const head = typeof topbar === 'function' ? topbar(teamUiText('团队协作'), _renderTeamTopbarActionsHtml(null, sec)) : '';
    return `${head}<div class="team-empty-center"><span class="ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载团队协作…</span></span></div>`;
  }

  if (!orgs.length || !org) {
    const head = typeof topbar === 'function'
      ? topbar(teamUiText('团队协作'), _renderTeamTopbarActionsHtml(null, sec), '')
      : '';
    return `${head}<div class="team-page-empty">${_renderTeamSetupHtml()}</div>`;
  }

  const dir = (ov.directories || {})[org.org_id] || { members: [], capabilities: [], shared_lines: [] };
  const conn = (ov.connections || {})[org.org_id] || {};
  const feishu = ov.feishu || {};
  const isAdmin = org.role === 'owner' || org.role === 'admin';
  const inboundPending = ov.inbound_pending || [];
  const inboundDelegPending = (ov.inbound_delegations || []).filter(d => d.status === 'pending_accept');
  const proxyPending = Number(ov.feishu_proxy?.stats?.pending_actionable || 0);
  const kbTotal = Number((ov.kb?.counts?.local_private || 0) + (ov.kb?.counts?.feishu_personal || 0) + (ov.kb?.counts?.feishu_team || 0));
  const localLines = ov.lines || [];
  const sharedCount = localLines.filter(ln => ln.share_scope === 'org_shared' && ln.org_id === org.org_id).length;
  const members = dir.members || [];
  const caps = dir.capabilities || [];

  const counts = {
    hub: '',
    kb: kbTotal ? String(kbTotal) : '',
    lines: sharedCount ? String(sharedCount) : '',
    members: members.length ? String(members.length) : '',
    capabilities: caps.length ? String(caps.length) : '',
  };
  const botMsgPending = inboundPending.length + inboundDelegPending.length + proxyPending;

  const orgHeadCtrl = orgs.length > 1 && typeof richPicker === 'function'
    ? richPicker({
        name: 'team_org_switch',
        ariaLabel: '切换团队',
        extraClass: 'team-org-picker',
        dataAttrs: 'data-team-org-switch="1"',
        options: orgs.map(o => ({ value: o.org_id, label: o.name, selected: o.org_id === org.org_id })),
      })
    : `<div class="team-side-org-name truncate">${_teamEsc(org.name)}</div>`;

  const renderNavBtn = item => {
    const isAct = item.id === sec;
    const cnt = counts[item.id];
    const isAlert = (item.id === 'inbox' && (inboundPending.length + inboundDelegPending.length) > 0) || (item.id === 'proxy' && proxyPending > 0);
    const ico = item.id === 'hub' ? _teamIcon('feishu') : _teamIcon(item.icon);
    return `<button type="button" class="team-nav-item${isAct ? ' is-active' : ''}" data-cmd="teamsection" data-key="${_teamEsc(item.id)}" aria-current="${isAct ? 'page' : 'false'}">
      <span class="team-nav-lead">${ico}<span>${_teamEsc(item.label)}</span></span>
      ${cnt ? `<span class="team-nav-badge${isAlert ? ' is-alert' : ''}">${_teamEsc(cnt)}</span>` : ''}
    </button>`;
  };

  const collabNav = TEAM_SECTIONS.filter(s => s.group === 'collab').map(renderNavBtn).join('');
  const orgNav = TEAM_SECTIONS.filter(s => s.group === 'org').map(renderNavBtn).join('');

  const mobileTabsHtml = `<div class="team-mobile-tabs" role="tablist" aria-label="团队管理视图">${TEAM_SECTIONS.map(item => {
    const isAct = item.id === sec;
    const cnt = counts[item.id];
    return `<button type="button" class="team-mob-tab${isAct ? ' is-active' : ''}" role="tab" aria-selected="${isAct}" data-cmd="teamsection" data-key="${_teamEsc(item.id)}"><span>${_teamEsc(item.shortLabel)}</span>${cnt ? `<span class="team-mob-cnt">${_teamEsc(cnt)}</span>` : ''}</button>`;
  }).join('')}</div>`;

  let mainBody = '';
  if (sec === 'kb') mainBody = _renderTeamKbSectionHtml(org, ov);
  else if (sec === 'lines') mainBody = _renderTeamLinesSectionHtml(org, ov, dir, isAdmin);
  else if (sec === 'members') mainBody = _renderTeamMembersSectionHtml(org, dir, isAdmin, conn);
  else if (sec === 'capabilities') mainBody = _renderTeamCapabilitiesSectionHtml(org, dir, isAdmin);
  else mainBody = _renderTeamHubSectionHtml(org, ov, conn);

  const isMob = typeof isMobileViewport === 'function' && isMobileViewport();
  const head = typeof topbar === 'function'
    ? topbar(isMob ? '团队配置' : `团队配置 · ${secMeta.label}`, _renderTeamTopbarActionsHtml(org, sec), `${org.name} · ${conn.connected ? teamUiText('已连接') : '同步中'}`)
    : '';

  return `${head}<div class="team-shell">
    <aside class="team-side-pane" aria-label="团队配置菜单">
      <div class="team-side-org">
        <div class="team-side-org-row">
          <span class="team-org-badge-ico" aria-hidden="true">${_teamEsc(_teamInitial(org.name))}</span>
          <div class="team-side-org-info">
            ${orgHeadCtrl}
            <div class="team-side-org-meta">
              <span class="team-conn-dot${conn.connected ? ' is-ok' : ''}" aria-hidden="true"></span>
              <span>${conn.connected ? teamUiText('已连接') : '同步中'}</span>
              ${feishu.ready ? `<span class="team-side-feishu-pill">${_teamIcon('feishu')}<span>飞书</span></span>` : ''}
            </div>
          </div>
        </div>
      </div>
      <div class="team-side-scroll">
        <button type="button" class="team-bot-handoff-btn" data-cmd="page" data-key="bot">
          <span class="team-bot-handoff-main"><strong>Veeco Bot 消息台</strong><span class="hint">飞书与协同收件箱已收口至此</span></span>
          ${botMsgPending ? `<span class="team-nav-badge is-alert">${botMsgPending}</span>` : '<span class="team-bot-handoff-arr" aria-hidden="true">›</span>'}
        </button>
        <div class="team-side-group-label">渠道与知识配置</div>
        <nav class="team-side-nav">${collabNav}</nav>
        <div class="team-side-group-label">组织与路由配置</div>
        <nav class="team-side-nav">${orgNav}</nav>
      </div>
      <div class="team-side-foot">
        ${!feishu.ready ? `<button type="button" class="team-side-feishu-cta" data-cmd="teamconnectfeishu" ${teamState.feishuBusy ? 'disabled' : ''}>${_teamIcon('feishu')}<span>${teamState.feishuBusy ? '连接飞书中…' : teamUiText('一键连接飞书')}</span></button>` : ''}
        <button type="button" class="team-side-foot-btn" data-cmd="teamopenaddorg">${_teamIcon('plus')}<span>加入或新建团队</span></button>
      </div>
    </aside>
    <section class="team-main-pane">
      ${mobileTabsHtml}
      <div class="team-main-scroll">
        <div class="team-main-inner">
          ${teamState.error ? `<div class="team-l2-banner">${_teamEsc(teamState.error)}</div>` : ''}
          ${mainBody}
        </div>
      </div>
    </section>
  </div>`;
}

function renderTeamSettingsHtml() {
  const ov = teamState.overview || {};
  if (!(ov.orgs || []).length) return _renderTeamSetupHtml();
  const org = _teamSelectedOrg();
  const conn = (ov.connections || {})[org.org_id] || {};
  return _renderTeamHubSectionHtml(org, ov, conn);
}

function renderPeerInquiryTodoCards(teamSummary) {
  if (!teamSummary || !teamSummary.enabled) return [];
  const cards = [];
  for (const dl of (teamSummary.pending_delegations || [])) {
    if (dl.status === 'pending_accept') {
      cards.push(_renderTeamInboundDelegationCardHtml(dl));
    }
  }
  for (const dl of (teamSummary.outbound_delegations || [])) {
    if (dl.status === 'waiting_review') {
      cards.push(_renderTeamOutboundDelegationRowHtml(dl));
    }
  }
  for (const inq of (teamSummary.pending_inbound || [])) {
    cards.push(_renderTeamInboundCardHtml(inq, { compact: true }));
  }
  for (const d of (teamSummary.pending_drafts || [])) {
    cards.push(`<article class="todo-card team-draft-todo">
      <div class="todo-card-top">
        <span class="chip">待确认发出 · 跨人询问</span>
        <span class="chip">${_teamEsc(d.org_name || teamUiText('团队'))}</span>
        ${d.target_capability_slug ? `<span class="chip">#${_teamEsc(d.target_capability_slug)}</span>` : ''}
      </div>
      <div class="todo-card-title">${_teamEsc(d.question)}</div>
      ${d.context_summary ? `<p class="todo-card-sub">${_teamEsc(d.context_summary)}</p>` : ''}
      <div class="todo-card-acts">
        <button type="button" class="btn-sm primary" data-cmd="teamsend" data-key="${_teamEsc(d.id)}" data-rev="${_teamEsc(d.revision || 1)}">确认发送给同事</button>
        <button type="button" class="btn-sm subtle" data-cmd="teamcancel" data-key="${_teamEsc(d.id)}">取消并转为自己拍板</button>
      </div>
    </article>`);
  }
  return cards;
}

function renderTaskPeerInquiryCard(task) {
  if (!task || task.status !== 'waiting' || !String(task.reason || '').startsWith('peer_inquiry:')) return '';
  const inq = task.peer_inquiry;
  if (!inq) return '';
  const isDraft = inq.status === 'draft_confirm';
  const redactions = inq.distilled_card?.redactions || [];
  const hasSensitive = Boolean(inq.distilled_card?.has_sensitive_match);
  return `<section class="ap-qa-card is-ready team-task-wait-card" data-team-inq="${_teamEsc(inq.id)}">
    <header class="ap-plan-head">
      <div class="ap-plan-head-l">
        <span class="ap-plan-pill ${isDraft ? 'is-pref' : 'is-ready'}"><span>${isDraft ? '待确认发出 · 跨人询问' : '等待同事拍板'}</span></span>
        ${inq.target_capability_slug ? `<span class="chip">#${_teamEsc(inq.target_capability_slug)}</span>` : ''}
        ${inq.peer_display_name ? `<span class="chip">${_teamEsc(inq.peer_display_name)}</span>` : ''}
        ${hasSensitive ? '<span class="chip warn">检测到敏感项已自动脱敏</span>' : (redactions.length ? `<span class="chip">已脱敏 ${redactions.length} 处</span>` : '')}
      </div>
      <span class="hint">任务已暂停，收到同事答复后自动继续</span>
    </header>
    <p class="ap-qa-question">${_teamEsc(inq.question)}</p>
    ${inq.context_summary ? `<div class="ap-qa-context"><p class="ap-qa-context-txt">${_teamEsc(inq.context_summary)}</p></div>` : ''}
    <div class="team-out-acts">
      ${isDraft ? `<button type="button" class="btn-sm primary" data-cmd="teamsend" data-key="${_teamEsc(inq.id)}" data-rev="${_teamEsc(inq.revision || 1)}">确认发送给同事</button>` : ''}
      <button type="button" class="btn-sm subtle" data-cmd="teamcancel" data-key="${_teamEsc(inq.id)}">取消等待 · 改为我来拍板</button>
    </div>
  </section>`;
}

function _openTeamModal(title, bodyHtml, onSubmit) {
  if (typeof show !== 'function') return;
  show(title, bodyHtml);
  const f = document.querySelector('#modalBody form');
  if (f && typeof onSubmit === 'function') {
    f.addEventListener('submit', async ev => {
      ev.preventDefault();
      try {
        await onSubmit(new FormData(f), f);
      } catch (err) {
        const fb = document.querySelector('#modalBody .feedback');
        if (fb) fb.textContent = String(err?.message || err || '操作失败');
        else if (typeof toast === 'function') toast(String(err?.message || err || '操作失败'));
      }
    });
  }
}

async function _runOneClickFeishuConnect(extraPayload = {}) {
  if (teamState.feishuBusy) return;
  teamState.feishuBusy = true;
  teamState.error = '';
  if (typeof render === 'function') render();
  try {
    const res = await api('/api/team/connect/feishu', extraPayload);
    _applyTeamOverviewResponse(res);
    if (res.connected) {
      teamState.feishuOAuth = null;
      teamState.setupPanel = '';
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') {
        toast(res.mode === 'created' ? '已连接飞书并自动开启团队协作空间' : '飞书已连接');
      }
    } else if (res.mode === 'oauth_pending') {
      teamState.feishuOAuth = {
        verification_url: res.verification_url || '',
        user_code: res.user_code || '',
        device_code: res.device_code || '',
        expires_in: Number(res.expires_in || 300),
      };
      if (res.verification_url) _teamOpenExternal(res.verification_url);
      if (typeof toast === 'function') toast('请在打开的飞书页面完成授权');
    } else if (res.mode === 'need_app_creds') {
      teamState.setupPanel = 'feishu_app';
      if (typeof toast === 'function') toast('请填写飞书企业应用凭证完成连接');
    }
  } catch (err) {
    teamState.error = String(err?.message || err || '连接飞书失败');
    if (typeof toast === 'function') toast(teamState.error);
  } finally {
    teamState.feishuBusy = false;
    if (typeof render === 'function') render();
  }
}

async function openEscalateToPeerModal(taskId) {
  await loadTeamOverview(true);
  const t = (data?.tasks || []).find(x => x.id === taskId);
  if (!t) return;
  const binding = data?.team?.line_bindings?.[t.line];
  if (!binding) {
    if (typeof toast === 'function') toast('当前工作线为个人私密，请先在「团队协作 → 共享工作线」开启团队共享');
    return;
  }
  const dir = (teamState.overview?.directories || {})[binding.org_id] || { capabilities: [], members: [] };
  const capOpts = [['', '按成员指定'], ...(dir.capabilities || []).map(c => [c.slug, `#${c.slug} · ${c.title}`])];
  const memOpts = [['', '按职责自动选人'], ...(dir.members || []).map(m => [m.id, `${m.display_name}`])];
  const qText = t.pending_question?.question || t.title || '';
  const ctxText = t.pending_question?.context || '';

  const html = `<form id="teamEscalateForm" class="team-modal-form">
    <div class="team-field"><span>目标职责</span>${select('', 'target_capability', capOpts)}</div>
    <div class="team-field"><span>或指定同事</span>${select('', 'target_member_id', memOpts)}</div>
    <label class="team-field"><span>需要确认的问题</span><textarea name="question" rows="3" maxlength="1000" required>${_teamEsc(qText)}</textarea></label>
    <label class="team-field"><span>补充背景（自动脱敏本机路径与密钥）</span><textarea name="context_summary" rows="3" maxlength="2000">${_teamEsc(ctxText)}</textarea></label>
    <div class="team-form-foot"><button type="submit" class="btn-sm primary">发给同事确认</button></div>
    <div class="feedback error" role="alert"></div>
  </form>`;

  _openTeamModal('转问同事', html, async fd => {
    const res = await api('/api/team/inquiries/create', {
      source_task_id: taskId,
      line_id: t.line,
      target_capability: String(fd.get('target_capability') || ''),
      target_member_id: String(fd.get('target_member_id') || ''),
      question: String(fd.get('question') || ''),
      context_summary: String(fd.get('context_summary') || ''),
      auto_send: true,
    });
    _applyTeamOverviewResponse(res);
    if (typeof close === 'function') close();
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已向同事发起询问，收到回复后将自动继续任务');
  });
}

async function _openFeishuContactsModal(orgId) {
  const dir = (teamState.overview?.directories || {})[orgId] || { capabilities: [], members: [] };
  const capOpts = [['', '暂不绑定职责'], ...(dir.capabilities || []).map(c => [c.slug, `#${c.slug} · ${c.title}`])];
  const feishu = teamState.overview?.feishu || {};
  const canSearch = Boolean(feishu.user_logged_in);

  const html = `<div class="team-contacts-modal" data-org-id="${_teamEsc(orgId)}">
    <p class="hint">添加飞书同事后，即使对方暂未安装 Veeco，也能直接在飞书收到交互拍板卡片，3 秒点选即推进任务。</p>
    ${capOpts.length > 1 ? `<div class="team-field"><span>导入时顺带绑定职责（可选）</span>${select('', 'import_cap_slug', capOpts)}</div>` : ''}
    ${canSearch ? `<form id="teamFeishuSearchForm" class="team-contact-search">
      <input type="search" name="q" maxlength="64" placeholder="搜索飞书同事姓名或邮箱（默认显示最近常聊同事）…">
      <button type="submit" class="btn-sm">${teamUiText('搜索')}</button>
    </form>
    <div id="teamFeishuContactList" class="team-contact-list">
      <div class="team-contact-empty"><span class="ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在读取飞书通讯录…</span></span></div>
    </div>` : `<div class="team-contact-empty">当前设备未检测到飞书个人登录态，请展开下方手动添加，或改用「邀请成员」生成邀请码。</div>`}
    <details class="team-adv-fold"${canSearch ? '' : ' open'}>
      <summary>手动填写飞书用户 ID（open_id）</summary>
      <form id="teamManualFeishuForm" class="team-modal-form team-adv-field">
        <label class="team-field"><span>同事姓名</span><input type="text" name="display_name" maxlength="64" placeholder="例如：李法务" required></label>
        <label class="team-field"><span>飞书用户 ID（open_id）</span><input type="text" name="feishu_open_id" maxlength="100" placeholder="ou_..." required></label>
        <div class="team-field"><span>关联职责</span>${select('', 'cap_slug', capOpts)}</div>
        <div class="team-form-foot"><button type="submit" class="btn-sm primary">添加飞书成员</button></div>
      </form>
    </details>
    <div class="feedback error" role="alert"></div>
  </div>`;

  if (typeof show !== 'function') return;
  show('从飞书通讯录导入同事', html);

  const modalRoot = document.querySelector('#modalBody .team-contacts-modal');
  if (!modalRoot) return;
  const listEl = modalRoot.querySelector('#teamFeishuContactList');
  const fbEl = modalRoot.querySelector('.feedback');

  const getSelectedCap = () => {
    const inp = modalRoot.querySelector('[name="import_cap_slug"]');
    return inp ? String(inp.value || '').trim() : '';
  };

  const renderContacts = res => {
    if (!listEl) return;
    if (!res || !res.available) {
      listEl.innerHTML = `<div class="team-contact-empty">${_teamEsc(res?.message || '暂无法读取飞书通讯录，可使用下方手动添加。')}</div>`;
      return;
    }
    const items = Array.isArray(res.contacts) ? res.contacts : [];
    if (!items.length) {
      listEl.innerHTML = `<div class="team-contact-empty">${res.query ? `未找到匹配「${_teamEsc(res.query)}」的同事，换个关键词试试。` : '暂未找到最近聊过的同事，请在上方输入姓名搜索。'}</div>`;
      return;
    }
    listEl.innerHTML = items.map(c => {
      const subParts = [c.department, c.email].filter(Boolean);
      const subText = subParts.join(' · ') || (c.has_chatted ? '最近联系过' : '飞书同事');
      return `<div class="team-contact-row" data-oid="${_teamEsc(c.open_id)}">
        <div class="team-row-lead">
          <span class="team-avatar is-feishu"><span>${_teamEsc(_teamInitial(c.display_name))}</span></span>
          <div class="team-row-text">
            <strong>${_teamEsc(c.display_name)}</strong>
            <span class="hint truncate">${_teamEsc(subText)}</span>
          </div>
        </div>
        <div class="team-row-right">
          ${c.already_added
            ? '<span class="chip ok">已加入</span>'
            : `<button type="button" class="btn-sm primary" data-team-add-oid="${_teamEsc(c.open_id)}" data-team-add-name="${_teamEsc(c.display_name)}">${teamUiText('添加')}</button>`}
        </div>
      </div>`;
    }).join('');
  };

  const loadContacts = async (query = '') => {
    if (!listEl) return;
    listEl.innerHTML = `<div class="team-contact-empty"><span class="ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>${query ? `正在搜索「${_teamEsc(query)}」…` : '正在读取最近联系的飞书同事…'}</span></span></div>`;
    try {
      const url = `/api/team/feishu/contacts?org_id=${encodeURIComponent(orgId)}&q=${encodeURIComponent(query)}`;
      const res = await api(url);
      renderContacts(res);
    } catch (err) {
      listEl.innerHTML = `<div class="team-contact-empty">${_teamEsc(err?.message || '读取飞书通讯录失败，请稍后重试')}</div>`;
    }
  };

  const searchForm = modalRoot.querySelector('#teamFeishuSearchForm');
  if (searchForm) {
    searchForm.addEventListener('submit', async ev => {
      ev.preventDefault();
      const qVal = String(new FormData(searchForm).get('q') || '').trim();
      await loadContacts(qVal);
    });
  }

  if (listEl) {
    listEl.addEventListener('click', async ev => {
      const btn = ev.target?.closest?.('[data-team-add-oid]');
      if (!btn || btn.disabled) return;
      const oid = String(btn.dataset.teamAddOid || '').trim();
      const name = String(btn.dataset.teamAddName || '').trim();
      if (!oid || !name) return;
      btn.disabled = true;
      btn.textContent = '添加中…';
      if (fbEl) fbEl.textContent = '';
      try {
        const cap = getSelectedCap();
        const res = await api('/api/team/orgs/members/virtual', {
          org_id: orgId,
          display_name: name,
          feishu_open_id: oid,
          capability_slugs: cap ? [cap] : [],
        });
        _applyTeamOverviewResponse(res);
        const rightBox = btn.parentElement;
        if (rightBox) rightBox.innerHTML = '<span class="chip ok">已加入</span>';
        if (typeof render === 'function') render();
        if (typeof toast === 'function') toast(`已将「${name}」加入团队`);
      } catch (err) {
        btn.disabled = false;
        btn.textContent = teamUiText('添加');
        const msg = String(err?.message || err || '添加失败');
        if (fbEl) fbEl.textContent = msg;
        if (typeof toast === 'function') toast(msg);
      }
    });
  }

  const manualForm = modalRoot.querySelector('#teamManualFeishuForm');
  if (manualForm) {
    manualForm.addEventListener('submit', async ev => {
      ev.preventDefault();
      if (fbEl) fbEl.textContent = '';
      try {
        const fd = new FormData(manualForm);
        const cap = String(fd.get('cap_slug') || '').trim();
        const res = await api('/api/team/orgs/members/virtual', {
          org_id: orgId,
          display_name: String(fd.get('display_name') || ''),
          feishu_open_id: String(fd.get('feishu_open_id') || ''),
          capability_slugs: cap ? [cap] : [],
        });
        _applyTeamOverviewResponse(res);
        if (typeof close === 'function') close();
        if (typeof render === 'function') render();
        if (typeof toast === 'function') toast('已添加飞书成员');
      } catch (err) {
        const msg = String(err?.message || err || '添加失败');
        if (fbEl) fbEl.textContent = msg;
      }
    });
  }

  if (canSearch) {
    await loadContacts('');
  }
}

async function _openFeishuProxyChatsModal() {
  const ov = teamState.overview || {};
  const pov = ov.feishu_proxy || {};
  const chats = pov.chats || [];
  const lines = ov.lines || [];
  const lineOpts = [['', '不绑定工作线'], ...lines.map(l => [l.id, l.name])];
  const watchOpts = [
    ['inherit', '跟随全局范围'],
    ['include', '始终跟进（勾选）'],
    ['exclude', '永久静默忽略'],
  ];

  const renderRows = list => {
    if (!list.length) {
      return '<div class="team-empty-inline">尚未同步飞书会话，点击上方「同步飞书会话」拉取私聊与群列表。</div>';
    }
    return `<div class="team-list-surface team-modal-chat-list">${list.map(c => `<div class="team-list-row team-chat-row" data-fproxy-chat="${_teamEsc(c.chat_id)}">
      <div class="team-row-text">
        <div class="team-row-title-line">
          <strong>${_teamEsc(c.name || c.chat_id)}</strong>
          <span class="chip">${c.chat_type === 'p2p' ? '私聊' : '群聊'}</span>
          ${c.is_muted ? '<span class="chip">免打扰</span>' : ''}
          ${c.in_current_scope ? '<span class="chip ok">已纳入范围</span>' : ''}
        </div>
        <span class="hint">${c.last_polled_ts ? `上次扫描 ${_teamFmtTime(c.last_polled_ts)}` : '尚未扫描'}</span>
      </div>
      <div class="team-chat-ctrls">
        ${select(c.watch_mode || 'inherit', `watch_${c.chat_id}`, watchOpts, `data-fproxy-watch="${_teamEsc(c.chat_id)}"`)}
        ${select(c.bound_line_id || '', `line_${c.chat_id}`, lineOpts, `data-fproxy-line="${_teamEsc(c.chat_id)}"`)}
      </div>
    </div>`).join('')}</div>`;
  };

  const html = `<div class="team-modal-stack">
    <div class="team-modal-toolbar">
      <span class="hint">私聊默认自动跟进；勾选常用群后会在「私聊 + 勾选群」模式下持续跟进，也可随时把噪音群设为「永久静默忽略」。</span>
      <div class="team-head-acts">
        <button type="button" class="btn-sm" id="fproxySyncModalBtn">同步飞书会话</button>
        <button type="button" class="btn-sm primary" id="fproxyImportShortcutsBtn">一键导入常用群</button>
      </div>
    </div>
    <div id="fproxyChatsListWrap">${renderRows(chats)}</div>
    <div class="feedback error" role="alert"></div>
  </div>`;
  _openTeamModal('管理飞书会话跟进范围', html);

  const modalBody = document.querySelector('#modalBody');
  if (!modalBody) return;
  const wrap = modalBody.querySelector('#fproxyChatsListWrap');
  const fb = modalBody.querySelector('.feedback');

  const doSync = async importShortcuts => {
    if (fb) fb.textContent = '';
    try {
      const res = await api('/api/feishu/proxy/chats/sync', { import_shortcuts: importShortcuts });
      _applyTeamOverviewResponse(res);
      if (wrap) wrap.innerHTML = renderRows(res.proxy?.chats || []);
      if (typeof render === 'function') render();
      if (typeof toast === 'function') {
        toast(`已同步 ${res.sync?.discovered || 0} 个会话${importShortcuts ? `（导入常用群 ${res.sync?.shortcuts_imported || 0} 个）` : ''}`);
      }
    } catch (err) {
      if (fb) fb.textContent = String(err?.message || err || '同步失败');
    }
  };
  modalBody.querySelector('#fproxySyncModalBtn')?.addEventListener('click', () => doSync(false));
  modalBody.querySelector('#fproxyImportShortcutsBtn')?.addEventListener('click', () => doSync(true));
}

function _openFeishuProxyPolicyModal() {
  const ov = teamState.overview || {};
  const pov = ov.feishu_proxy || {};
  const policies = pov.policies || [];
  const gpol = pov.global_policy || { max_level: 'research_draft', cooldown_seconds: 15 };
  const lines = ov.lines || [];
  const chats = pov.chats || [];

  const levelOpts = [
    ['observe', 'A0 · 仅提炼观察（不预研、不拟稿）'],
    ['research_draft', 'A1 · 自动预研 + 拟稿（V1 默认，人类 1 键拍板）'],
    ['safe_execute', 'A2 · 低风险可逆推进（自 Review 通过才执行）'],
    ['delegated_reply', 'A3-lite · 白名单低风险自动回复（带冷静期与防互聊熔断）'],
  ];
  const scopeOpts = [
    ['global', '全局默认策略'],
    ['line', '指定工作线覆写'],
    ['chat', '指定飞书会话覆写'],
  ];
  const targetOpts = [
    ['', '全局（无需指定目标）'],
    ...lines.map(l => [`line:${l.id}`, `工作线 · ${l.name}`]),
    ...chats.slice(0, 30).map(c => [`chat:${c.chat_id}`, `会话 · ${c.name || c.chat_id}`]),
  ];

  const html = `<div class="team-modal-stack">
    <div class="team-list-surface">
      ${policies.map(p => `<div class="team-list-row">
        <div class="team-row-text">
          <div class="team-row-title-line">
            <strong>${p.scope_type === 'global' ? '全局默认' : (p.scope_type === 'line' ? `工作线 · ${lines.find(l => l.id === p.scope_id)?.name || p.scope_id}` : `会话 · ${chats.find(c => c.chat_id === p.scope_id)?.name || p.scope_id}`)}</strong>
            <span class="chip ok">${_teamEsc(p.meta?.code || p.max_level)}</span>
          </div>
          <span class="hint">${_teamEsc(p.meta?.desc || '')}</span>
        </div>
        <div class="team-row-right">
          ${p.scope_type !== 'global' ? `<button type="button" class="btn-sm subtle" data-cmd="fproxydelpolicy" data-key="${_teamEsc(p.id)}">移除覆写</button>` : '<span class="chip">基线</span>'}
        </div>
      </div>`).join('')}
    </div>
    <form class="team-modal-form">
      <div class="team-field"><span>作用域（优先级：${teamUiText('会话')} &gt; ${teamUiText('工作线')} &gt; 全局）</span>${select('global', 'scope_type', scopeOpts)}</div>
      <div class="team-field"><span>目标工作线或会话（仅覆写时选择）</span>${select('', 'scope_target', targetOpts)}</div>
      <div class="team-field"><span>最高自治等级</span>${select(gpol.max_level || 'research_draft', 'max_level', levelOpts)}</div>
      <label class="team-field"><span>冷静期（秒，仅 A3-lite 自动回复生效，防误发与互聊熔断）</span><input type="number" name="cooldown_seconds" min="5" max="300" value="${Number(gpol.cooldown_seconds || 15)}"></label>
      <div class="team-form-foot"><button type="submit" class="btn-sm primary">保存策略</button></div>
      <div class="feedback error" role="alert"></div>
    </form>
  </div>`;

  _openTeamModal('分级自治策略矩阵（A0 – A3-lite）', html, async fd => {
    let scopeType = String(fd.get('scope_type') || 'global');
    const rawTarget = String(fd.get('scope_target') || '').trim();
    let scopeId = '';
    if (scopeType !== 'global') {
      if (rawTarget.startsWith('line:')) {
        scopeType = 'line';
        scopeId = rawTarget.slice(5);
      } else if (rawTarget.startsWith('chat:')) {
        scopeType = 'chat';
        scopeId = rawTarget.slice(5);
      } else {
        throw new Error('请选择要覆写的工作线或飞书会话');
      }
    }
    const res = await api('/api/feishu/proxy/policies', {
      scope_type: scopeType,
      scope_id: scopeId,
      max_level: String(fd.get('max_level') || 'research_draft'),
      cooldown_seconds: Number(fd.get('cooldown_seconds') || 15),
    });
    _applyTeamOverviewResponse(res);
    if (typeof close === 'function') close();
    if (typeof render === 'function') render();
    if (typeof toast === 'function') toast('自治策略已更新');
  });
}

async function _openKbInitSpaceModal(tier) {
  const t = tier === 'feishu_personal' ? 'feishu_personal' : 'feishu_team';
  const defaultTitle = t === 'feishu_personal' ? 'Veeco 个人知识库' : 'Veeco 协作空间';
  let wikiSpaces = [];
  if (t === 'feishu_team') {
    try {
      const spRes = await api('/api/team/kb/wiki-spaces');
      wikiSpaces = spRes?.spaces || [];
    } catch {}
  }
  const wikiOpts = [['', '自动在飞书云盘创建专属一级文件夹'], ...wikiSpaces.map(s => [s.space_id, `Wiki 空间 · ${s.name}`])];
  const org = _teamSelectedOrg();
  const html = `<form class="team-modal-form">
    <div class="team-jail-note">Veeco 启用严格 <strong>写入围栏（Write Jail）</strong>：只允许在下方初始化或绑定的专属一级目录内增删改查文档，绝不修改组织原有其他内容。</div>
    <label class="team-field"><span>专属目录名称</span><input type="text" name="name" maxlength="64" value="${_teamEsc(defaultTitle)}" required></label>
    ${t === 'feishu_team' ? `<div class="team-field"><span>创建位置（推荐团队 Wiki 空间或云盘专属目录）</span>${select('', 'wiki_space_id', wikiOpts)}</div>` : '<div class="hint">将在你的飞书个人知识库（my_library）下创建仅本人可见的一级目录。</div>'}
    <label class="team-field"><span>或绑定已有专属目录链接 / Token（可选，填写则直接绑定不新建）</span><input type="text" name="existing_token_or_url" maxlength="240" placeholder="粘贴飞书云盘文件夹或 Wiki 节点链接"></label>
    <div class="team-form-foot"><button type="submit" class="btn-sm primary">确认初始化 / 绑定</button></div>
    <div class="feedback error" role="alert"></div>
  </form>`;

  _openTeamModal(t === 'feishu_personal' ? '绑定个人飞书私密目录（L2）' : '初始化团队飞书专属目录（L3）', html, async fd => {
    const wikiSpaceId = String(fd.get('wiki_space_id') || '').trim();
    const existing = String(fd.get('existing_token_or_url') || '').trim();
    const res = await api('/api/team/kb/spaces/init', {
      tier: t,
      org_id: org?.org_id || '',
      name: String(fd.get('name') || defaultTitle),
      root_kind: t === 'feishu_personal' ? 'wiki' : (wikiSpaceId ? 'wiki' : 'drive'),
      wiki_space_id: wikiSpaceId,
      existing_token_or_url: existing,
    });
    _applyTeamOverviewResponse(res);
    teamState.kbTier = t;
    if (typeof close === 'function') close();
    if (typeof render === 'function') render();
    if (typeof toast === 'function') toast(res.space?.created_remote ? '已在飞书创建专属目录并开启写入围栏' : '已绑定飞书专属目录并开启写入围栏');
  });
}

function _openKbNewEntryModal() {
  const ov = teamState.overview || {};
  const lines = ov.lines || [];
  const lineOpts = lines.length ? lines.map(l => [l.id, l.name]) : [['personal', teamUiText('个人工作')]];
  const tierOpts = [
    ['local_private', 'L1 · 本机私密（默认，永不自动外传）'],
    ['feishu_personal', 'L2 · 个人飞书目录（仅本人可见）'],
    ['feishu_team', 'L3 · 团队公共目录（自动脱敏后共享）'],
  ];
  const kindOpts = [
    ['pitfall', '踩坑与经验复盘'],
    ['decision', '重要拍板记录'],
    ['chat_digest', '沟通要点沉淀'],
    ['snapshot', '项目现状快照'],
  ];
  const html = `<form class="team-modal-form">
    <div class="team-field"><span>存储层级</span>${select(teamState.kbTier || 'local_private', 'tier', tierOpts)}</div>
    <div class="team-field"><span>经验类型</span>${select('pitfall', 'kind', kindOpts)}</div>
    <div class="team-field"><span>所属工作线</span>${select(lineOpts[0][0], 'line_id', lineOpts)}</div>
    <label class="team-field"><span>标题</span><input type="text" name="title" maxlength="140" placeholder="例如：SQLite WAL 热备必须走 VACUUM INTO" required></label>
    <label class="team-field"><span>正文内容（支持 Markdown）</span><textarea name="content_md" rows="5" maxlength="12000" placeholder="记录背景、踩坑根因、正确做法与验证标准…" required></textarea></label>
    <div class="team-form-foot"><button type="submit" class="btn-sm primary">保存条目</button></div>
    <div class="feedback error" role="alert"></div>
  </form>`;
  _openTeamModal('记录经验与上下文', html, async fd => {
    const tier = String(fd.get('tier') || 'local_private');
    const org = _teamSelectedOrg();
    const res = await api('/api/team/kb/entries/create', {
      tier,
      kind: String(fd.get('kind') || 'pitfall'),
      line_id: String(fd.get('line_id') || 'personal'),
      org_id: org?.org_id || '',
      title: String(fd.get('title') || ''),
      content_md: String(fd.get('content_md') || ''),
      sync_remote: tier !== 'local_private',
    });
    _applyTeamOverviewResponse(res);
    teamState.kbTier = tier;
    if (typeof close === 'function') close();
    if (typeof render === 'function') render();
    if (typeof toast === 'function') toast('经验已保存');
  });
}

async function _openKbPromotePreviewModal(entryId) {
  const prev = await api('/api/team/kb/entries/promote-preview', { id: entryId, target_tier: 'feishu_team' });
  const san = prev.sanitized || {};
  const changes = Array.isArray(san.diff_changes) ? san.diff_changes : [];
  const redactions = Array.isArray(san.redactions) ? san.redactions : [];
  const hasSpace = Boolean(prev.target_space?.root_token);

  const html = `<form class="team-modal-form">
    <div class="team-jail-note">
      <strong>脱敏预览（L1/L2 → L3 团队公共目录）</strong>：
      ${redactions.length
        ? `已自动抹除 ${redactions.length} 类敏感项（${redactions.map(r => `<code>${_teamEsc(r)}</code>`).join(' ')}）。`
        : '未检测到本地路径、密钥、手机号或个人邮箱。'}
      ${hasSpace ? `确认后将安全写入专属目录「${_teamEsc(prev.target_space.name)}」。` : '当前尚未绑定团队飞书目录，确认后会先进入 L3 列表，绑定目录后可一键同步。'}
    </div>
    ${changes.length ? `<div class="team-diff-box">${changes.map(c => `<div class="team-diff-row"><span class="team-diff-del">- L${Number(c.line)}: ${_teamEsc(c.before)}</span><span class="team-diff-add">+ L${Number(c.line)}: ${_teamEsc(c.after)}</span></div>`).join('')}</div>` : ''}
    <label class="team-field"><span>晋升标题（可微调）</span><input type="text" name="edited_title" maxlength="160" value="${_teamEsc(san.clean_title || prev.entry?.title || '')}" required></label>
    <label class="team-field"><span>脱敏后团队正文（可微调）</span><textarea name="edited_content" rows="6" maxlength="12000" required>${_teamEsc(san.clean_content || prev.entry?.content_md || '')}</textarea></label>
    <div class="team-form-foot"><button type="submit" class="btn-sm primary">确认晋升到团队共享库</button></div>
    <div class="feedback error" role="alert"></div>
  </form>`;

  _openTeamModal('脱敏预览并晋升到团队', html, async fd => {
    const res = await api('/api/team/kb/entries/promote', {
      id: entryId,
      target_tier: 'feishu_team',
      edited_title: String(fd.get('edited_title') || ''),
      edited_content: String(fd.get('edited_content') || ''),
      sync_remote: true,
    });
    _applyTeamOverviewResponse(res);
    teamState.kbTier = 'feishu_team';
    if (typeof close === 'function') close();
    if (typeof render === 'function') render();
    if (typeof toast === 'function') {
      toast(res.sync_error ? `已晋升到团队层（飞书同步待重试：${res.sync_error}）` : '已脱敏晋升到团队共享知识库');
    }
  });
}

async function handleTeamCommand(cmd, key, el) {
  if (cmd === 'fproxyscope') {
    try {
      const res = await api('/api/feishu/proxy/config', { scope_mode: key });
      _applyTeamOverviewResponse(res);
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast(`已切换飞书代理范围：${_fproxyScopeLabel(key)}`);
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '切换范围失败'));
    }
    return true;
  }
  if (cmd === 'fproxytogglepoll') {
    const want = el?.dataset?.val === '1';
    try {
      const res = await api('/api/feishu/proxy/config', { auto_poll: want });
      _applyTeamOverviewResponse(res);
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast(want ? '已开启飞书个人代理后台自动巡检' : '已暂停后台自动巡检（仍可随时手动扫描）');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '切换失败'));
    }
    return true;
  }
  if (cmd === 'fproxyscan') {
    await _runFeishuProxyScan({ silent: false });
    return true;
  }
  if (cmd === 'fproxyfilter') {
    if (['focus', 'urgent', 'reply', 'task', 'fyi', 'filtered', 'done'].includes(key)) {
      teamState.proxyFilter = key;
      teamState.proxySelectedId = '';
      teamState.proxyChatOpen = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxyselect') {
    const id = String(key || '');
    if (id) {
      teamState.proxySelectedId = id;
      teamState.proxyChatOpen = true;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxyback') {
    teamState.proxyChatOpen = false;
    proxyThread = null;
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'fproxyclearquery') {
    teamState.proxyQuery = '';
    if (typeof render === 'function') render();
    const inp = document.getElementById('fproxySearchInput');
    if (inp) inp.focus();
    return true;
  }
  if (cmd === 'fproxymsgexpand') {
    const expKey = String(key || '');
    if (expKey) {
      if (teamState.proxyMsgExpanded.has(expKey)) teamState.proxyMsgExpanded.delete(expKey);
      else teamState.proxyMsgExpanded.add(expKey);
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxyphotos') {
    const photos = JSON.parse(el.dataset.photos || '[]');
    const item = teamState.overview?.feishu_proxy?.pending_items?.find(it => it.id === key);
    const content = photos.map(({ message, key: imageKey }, i) => {
      const saved = item?.self_review?.evidence?.some(e => e.source === 'image' && e.id === message && e.key === imageKey);
      return `<figure class="fp-photo"><img loading="lazy" src="${_teamEsc(_proxyImageUrl(key, message, imageKey))}" alt="原图暂不可用，可回飞书查看">
        <figcaption>${teamUiText('图片')} ${i + 1} ${saved ? ' · 已引用' : item ? `<button type="button" class="btn-sm" data-cmd="fproxycitephoto" data-key="${_teamEsc(key)}" data-rev="${item.revision}" data-message="${_teamEsc(message)}" data-image="${_teamEsc(imageKey)}">引用到这件事</button>` : ''}</figcaption></figure>`;
    }).join('');
    _openTeamModal('会话图片', content);
    return true;
  }
  if (cmd === 'fproxycitephoto') {
    const res = await api('/api/feishu/proxy/image', { item: key, message: el.dataset.message, key: el.dataset.image, revision: Number(el.dataset.rev) });
    _applyTeamOverviewResponse(res);
    close();
    render();
    toast('图片已保存为当前事项的判断依据');
    return true;
  }
  if (cmd === 'fproxycontext') {
    const item = teamState.overview?.feishu_proxy?.pending_items?.find(it => it.id === key);
    if (!item) return true;
    _openTeamModal('给 Agent 补充背景', `<form class="team-modal-form">
      <strong>${_teamEsc(item.summary)}</strong>
      <label class="team-field"><span>${_teamEsc(item.self_review?.why_care || '这件事还需要哪些事实？')}</span>
      <textarea name="context" rows="3" maxlength="2000" placeholder="例如：这里说的是昨天讨论的产品"></textarea></label>
      <label class="team-field"><span>本次核对资料（可选，最多 16 KB）</span>
      <input type="file" name="document" accept=".md,.txt,text/plain,text/markdown"></label>
      <div class="team-form-foot"><button type="submit" class="btn-sm primary">保存并复核</button></div>
      <div class="feedback error" role="alert"></div></form>`, async fd => {
        const file = fd.get('document');
        if (file?.size > 16384) throw new Error('请选择不超过 16 KB 的文本资料');
        const document = file?.name ? { name: file.name, text: await file.text() } : undefined;
        const res = await api('/api/feishu/proxy/items/context', { id: key, revision: item.revision, context: String(fd.get('context') || ''), document });
        _applyTeamOverviewResponse(res);
        close();
        render();
        toast('背景已保存到这件事');
      });
    return true;
  }
  if (cmd === 'fproxyusedraft') {
    const item = teamState.overview?.feishu_proxy?.pending_items?.find(it => it.id === key);
    const ta = document.querySelector('.fp-composer-ta');
    if (item && ta?.dataset.fproxyDraft === key) {
      ta.setRangeText(_fproxyDefaultReplyDraft(item), ta.selectionStart, ta.selectionEnd, 'end');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      ta.focus();
    }
    return true;
  }
  if (cmd === 'fproxycleardraft') {
    const id = String(key || '');
    if (id) {
      teamState.proxyDraftEdits[id] = '';
      const ta = document.querySelector(`[data-fproxy-draft="${CSS.escape(id)}"]`);
      if (ta) {
        ta.value = '';
        ta.dispatchEvent(new Event('input', { bubbles: true }));
        ta.focus();
      }
    }
    return true;
  }
  if (cmd === 'fproxycopydraft') {
    const ta = document.querySelector(`[data-fproxy-draft="${CSS.escape(String(key || ''))}"]`);
    const text = ta ? ta.value : '';
    try {
      await navigator.clipboard.writeText(text);
      if (typeof toast === 'function') toast('草稿已复制到剪贴板');
    } catch {
      if (typeof toast === 'function') toast('复制失败，请手动选中复制');
    }
    return true;
  }
  if (cmd === 'fproxyreclean') {
    teamState.proxyBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/feishu/proxy/items/dismiss-batch', { scope: 'reclean' });
      _applyTeamOverviewResponse(res);
      const cleaned = Number(res.total_cleaned || 0);
      if (typeof toast === 'function') {
        toast(cleaned > 0 ? `已智能去噪：折叠 ${cleaned} 条低噪/机器人/重复卡片，保留 ${res.kept || 0} 项重点` : '当前重点列表已很精简');
      }
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '整理失败'));
    } finally {
      teamState.proxyBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxydismissall') {
    teamState.proxyBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/feishu/proxy/items/dismiss-batch', { scope: 'all_actionable' });
      _applyTeamOverviewResponse(res);
      teamState.proxySelectedId = '';
      teamState.proxyChatOpen = false;
      if (typeof toast === 'function') toast(`已清空 ${Number(res.dismissed || 0)} 条待处理事项`);
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '批量忽略失败'));
    } finally {
      teamState.proxyBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxyrestore') {
    try {
      const res = await api('/api/feishu/proxy/items/restore', { id: key });
      _applyTeamOverviewResponse(res);
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('已恢复到待处理列表');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '恢复失败'));
    }
    return true;
  }
  if (cmd === 'fproxyrecheck') {
    teamState.feishuBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/feishu/proxy/overview');
      if (res && teamState.overview) {
        teamState.overview.feishu_proxy = res;
        if (res.feishu) teamState.overview.feishu = res.feishu;
      }
      const miss = (res?.feishu?.missing_capability_hints || []).length;
      if (typeof toast === 'function') toast(miss ? `仍有 ${miss} 项飞书权限未补充` : '飞书读写权限已全部就绪');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '检测失败'));
    } finally {
      teamState.feishuBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxygrantscopes') {
    teamState.feishuBusy = true;
    teamState.proxyScopeConsoleUrl = '';
    if (typeof render === 'function') render();
    try {
      const missing = teamState.overview?.feishu?.missing_scopes || ['im:message.send_as_user'];
      const res = await api('/api/im/feishu/auth', { mode: 'grant_scopes', scopes: missing });
      teamState.proxyScopeOAuth = {
        scopes: res.scopes || missing,
        verification_url: res.verification_url || '',
        user_code: res.user_code || '',
        device_code: res.device_code || '',
        expires_in: res.expires_in || 300,
      };
      if (res.verification_url) _teamOpenExternal(res.verification_url);
      const sc = document.querySelector('.team-main-scroll');
      if (sc) sc.scrollTop = 0;
      if (typeof toast === 'function') toast('已打开飞书权限确认页，同意后切回 Veeco 将自动生效');
    } catch (err) {
      const cUrl = String(err?.data?.console_url || '').trim();
      if (cUrl) teamState.proxyScopeConsoleUrl = cUrl;
      if (typeof toast === 'function') toast(String(err?.message || err || '发起补充授权失败'));
    } finally {
      teamState.feishuBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxygrantreopen') {
    if (teamState.proxyScopeOAuth?.verification_url) {
      _teamOpenExternal(teamState.proxyScopeOAuth.verification_url);
    }
    return true;
  }
  if (cmd === 'fproxygrantcancel') {
    teamState.proxyScopeOAuth = null;
    teamState.proxyScopeConsoleUrl = '';
    teamState.proxyPendingReply = null;
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'fproxygrantcomplete') {
    const devCode = teamState.proxyScopeOAuth?.device_code || '';
    if (!devCode) {
      teamState.proxyScopeOAuth = null;
      if (typeof render === 'function') render();
      return true;
    }
    teamState.feishuBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/im/feishu/auth', { mode: 'user_oauth_complete', device_code: devCode });
      teamState.proxyScopeOAuth = null;
      teamState.proxyScopeConsoleUrl = '';
      if (res?.status && teamState.overview) {
        teamState.overview.feishu = res.status;
        if (teamState.overview.feishu_proxy) teamState.overview.feishu_proxy.feishu = res.status;
      }
      if (typeof toast === 'function') toast(res?.message || '飞书权限已补充生效，现在可直接发送回复');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '授权核验失败'));
    } finally {
      teamState.feishuBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxysyncchats') {
    teamState.proxyBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/feishu/proxy/chats/sync', { import_shortcuts: false });
      _applyTeamOverviewResponse(res);
      if (typeof toast === 'function') toast(`已同步 ${res.sync?.discovered || 0} 个飞书会话（含 ${res.sync?.muted_count || 0} 个免打扰）`);
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '同步会话失败'));
    } finally {
      teamState.proxyBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxydemo') {
    teamState.proxyBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/feishu/proxy/demo', {});
      _applyTeamOverviewResponse(res);
      teamState.proxyFilter = 'focus';
      teamState.proxyQuery = '';
      teamState.proxySelectedId = res?.items?.[0]?.id || '';
      if (typeof toast === 'function') toast('已生成 2 条本地演练会话（不会向飞书外发消息）');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '生成演练卡片失败'));
    } finally {
      teamState.proxyBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fproxyopenchats') {
    await _openFeishuProxyChatsModal();
    return true;
  }
  if (cmd === 'fproxyopenpolicy') {
    _openFeishuProxyPolicyModal();
    return true;
  }
  if (cmd === 'fproxydelpolicy') {
    try {
      const res = await api('/api/feishu/proxy/policies/delete', { id: key });
      _applyTeamOverviewResponse(res);
      if (typeof close === 'function') close();
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('已移除策略覆写');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '删除失败'));
    }
    return true;
  }
  if (cmd === 'fproxyreply') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const ta = document.querySelector(`[data-fproxy-draft="${CSS.escape(String(key || ''))}"]`);
    const draft = ta?.value.trim();
    if (!draft) { ta?.focus(); return true; }
    try {
      const res = await api('/api/feishu/proxy/items/reply', { id: key, reply_text: draft, revision: rev });
      _applyTeamOverviewResponse(res);
      delete teamState.proxyDraftEdits[String(key || '')];
      if (teamState.proxySelectedId === String(key || '')) {
        teamState.proxySelectedId = '';
        teamState.proxyChatOpen = false;
      }
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('飞书回复已确认发出');
    } catch (err) {
      const ed = err?.data || {};
      if (ed.error_code === 'missing_scope') {
        teamState.proxyPendingReply = { id: key, draft, rev };
        if (teamState.overview?.feishu) {
          const scopes = Array.isArray(ed.missing_scopes) && ed.missing_scopes.length ? ed.missing_scopes : ['im:message.send_as_user'];
          teamState.overview.feishu.missing_scopes = scopes;
          teamState.overview.feishu.capabilities = { ...(teamState.overview.feishu.capabilities || {}), send_reply: false };
          if (!(teamState.overview.feishu.missing_capability_hints || []).length) {
            teamState.overview.feishu.missing_capability_hints = [{
              key: 'send_reply',
              scope: scopes.join(' '),
              label: (ed.missing_labels || ['以本人身份发送飞书消息']).join('、'),
              desc: '授权后即可在 Veeco 中直接 1 键回复飞书消息',
            }];
          }
        }
        if (typeof render === 'function') render();
        const sc = document.querySelector('.team-main-scroll');
        if (sc) sc.scrollTop = 0;
        if (typeof toast === 'function') toast(String(err?.message || '缺少发送飞书消息权限，请点击上方「一键补充授权」'));
      } else if (typeof toast === 'function') {
        toast(String(err?.message || err || '发送回复失败'));
      }
    }
    return true;
  }
  if (cmd === 'fproxytotask') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    try {
      const res = await api('/api/feishu/proxy/items/to-task', { id: key, confirm_now: true, revision: rev });
      _applyTeamOverviewResponse(res);
      delete teamState.proxyDraftEdits[String(key || '')];
      if (teamState.proxySelectedId === String(key || '')) {
        teamState.proxySelectedId = '';
        teamState.proxyChatOpen = false;
      }
      if (typeof refresh === 'function') await refresh();
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('已确认为正式任务并加入执行队列');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '转任务失败'));
    }
    return true;
  }
  if (cmd === 'fproxytokb') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    try {
      const res = await api('/api/feishu/proxy/items/to-kb', { id: key, tier: 'local_private', revision: rev });
      _applyTeamOverviewResponse(res);
      delete teamState.proxyDraftEdits[String(key || '')];
      if (teamState.proxySelectedId === String(key || '')) {
        teamState.proxySelectedId = '';
        teamState.proxyChatOpen = false;
      }
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('已沉淀到本机私密知识库（L1）');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '保存失败'));
    }
    return true;
  }
  if (cmd === 'fproxydismiss') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    try {
      const res = await api('/api/feishu/proxy/items/dismiss', { id: key, revision: rev });
      _applyTeamOverviewResponse(res);
      delete teamState.proxyDraftEdits[String(key || '')];
      if (teamState.proxySelectedId === String(key || '')) {
        teamState.proxySelectedId = '';
        teamState.proxyChatOpen = false;
      }
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('已忽略该消息');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '操作失败'));
    }
    return true;
  }
  if (cmd === 'fkbtier') {
    if (['local_private', 'feishu_personal', 'feishu_team'].includes(key)) {
      teamState.kbTier = key;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fkbopeninit') {
    await _openKbInitSpaceModal(key || 'feishu_team');
    return true;
  }
  if (cmd === 'fkbopennew') {
    _openKbNewEntryModal();
    return true;
  }
  if (cmd === 'fkbpromotepreview') {
    try {
      await _openKbPromotePreviewModal(key);
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '加载脱敏预览失败'));
    }
    return true;
  }
  if (cmd === 'fkbpromotepersonal') {
    try {
      const res = await api('/api/team/kb/entries/promote', { id: key, target_tier: 'feishu_personal', sync_remote: true });
      _applyTeamOverviewResponse(res);
      teamState.kbTier = 'feishu_personal';
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast(res.sync_error ? `已归档至个人飞书层（待绑定目录同步）` : '已同步到个人飞书目录');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '操作失败'));
    }
    return true;
  }
  if (cmd === 'fkbsyncentry') {
    teamState.kbBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/team/kb/entries/sync', { id: key });
      _applyTeamOverviewResponse(res);
      if (typeof toast === 'function') toast('已安全同步至飞书专属目录（Write Jail 校验通过）');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '同步飞书文档失败'));
    } finally {
      teamState.kbBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'fkbvalidate') {
    try {
      const res = await api('/api/team/kb/entries/validate', { id: key });
      _applyTeamOverviewResponse(res);
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast(`已记录复用有效（累计 ${res.entry?.validated_count || 1} 次）`);
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '操作失败'));
    }
    return true;
  }
  if (cmd === 'fkbcompileskill') {
    try {
      const res = await api('/api/team/kb/entries/compile-skill', { id: key, sync_remote: false });
      _applyTeamOverviewResponse(res);
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('已编译生成结构化 SKILL.md 草稿');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '编译失败'));
    }
    return true;
  }
  if (cmd === 'fkbopenurl') {
    _teamOpenExternal(key);
    return true;
  }
  if (cmd === 'fkbdelete') {
    try {
      const res = await api('/api/team/kb/entries/delete', { id: key });
      _applyTeamOverviewResponse(res);
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('已删除知识条目');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '删除失败'));
    }
    return true;
  }
  if (cmd === 'teamquickfeishu') {
    if (typeof command === 'function') await command('page', 'team');
    await loadTeamOverview(true);
    if (!(teamState.overview?.orgs || []).length) {
      await _runOneClickFeishuConnect({});
    }
    return true;
  }
  if (cmd === 'teamdismissquick') {
    try { localStorage.setItem('veeco.sbFeishuDismissed.v1', '1'); } catch {}
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'teamconnectfeishu') {
    await _runOneClickFeishuConnect({});
    return true;
  }
  if (cmd === 'teamfeishocomplete') {
    const devCode = teamState.feishuOAuth?.device_code || '';
    if (!devCode) {
      await _runOneClickFeishuConnect({});
      return true;
    }
    await _runOneClickFeishuConnect({ device_code: devCode });
    return true;
  }
  if (cmd === 'teamfeishoreopen') {
    if (teamState.feishuOAuth?.verification_url) {
      _teamOpenExternal(teamState.feishuOAuth.verification_url);
    }
    return true;
  }
  if (cmd === 'teamfeishocancel') {
    teamState.feishuOAuth = null;
    teamState.error = '';
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'teamfeishotest') {
    teamState.feishuBusy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/im/feishu/auth', { mode: 'test' });
      if (res?.status && teamState.overview) teamState.overview.feishu = res.status;
      if (typeof toast === 'function') toast(res?.message || (res?.ok ? '飞书连通正常' : '飞书尚未连通'));
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '飞书检查失败'));
    } finally {
      teamState.feishuBusy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'teamsetuppanel') {
    teamState.setupPanel = key || '';
    teamState.error = '';
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'teamsection') {
    teamState.section = TEAM_SECTIONS.some(s => s.id === key) ? key : 'inbox';
    if (typeof render === 'function') render();
    const sc = document.querySelector('.team-main-scroll');
    if (sc) sc.scrollTop = 0;
    if (teamState.section === 'proxy') _maybeAutoFirstProxyScan();
    return true;
  }
  if (cmd === 'teamrefresh') {
    await loadTeamOverview(true);
    return true;
  }
  if (cmd === 'teamsetupmode') {
    const mode = key === 'join' ? 'join' : 'create';
    const mBody = document.querySelector('#modalBody');
    if (mBody && mBody.querySelector('#teamSetupForm')) {
      mBody.innerHTML = _renderSecondarySetupFormHtml(mode, { inModal: true }) + '<div class="feedback error" role="alert"></div>';
    }
    return true;
  }
  if (cmd === 'teamselectorg') {
    teamState.selectedOrgId = key || '';
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'teamsync') {
    teamState.busy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/team/orgs/sync', { org_id: key });
      _applyTeamOverviewResponse(res);
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') toast('团队数据已同步');
    } finally {
      teamState.busy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'teaminvite') {
    const res = await api('/api/team/orgs/invite', { org_id: key, preset_role: 'member', max_uses: 5 });
    teamState.lastInvite = { ...res, org_id: key };
    if (typeof render === 'function') render();
    if (typeof toast === 'function') toast('已生成邀请码');
    return true;
  }
  if (cmd === 'teamcopyinvite') {
    try {
      await navigator.clipboard.writeText(String(key || ''));
      if (typeof toast === 'function') toast('邀请码已复制');
    } catch {
      if (typeof toast === 'function') toast('请手动选中邀请码复制');
    }
    return true;
  }
  if (cmd === 'teamtoggleauto') {
    const want = el?.dataset?.val === '1';
    const res = await api('/api/team/orgs/prefs', { org_id: key, auto_send_inquiry: want });
    _applyTeamOverviewResponse(res);
    if (typeof render === 'function') render();
    if (typeof toast === 'function') toast(want ? '已开启自动发出' : '已切换为发前轻确认');
    return true;
  }
  if (cmd === 'teamopenaddorg') {
    _openTeamModal('加入或新建团队', _renderSecondarySetupFormHtml('create', { inModal: true }) + '<div class="feedback error" role="alert"></div>');
    return true;
  }
  if (cmd === 'teamopensharedline') {
    const html = `<form class="team-modal-form">
      <label class="team-field"><span>共享线名称</span><input type="text" name="name" maxlength="64" placeholder="例如：核心交易线" required></label>
      <label class="team-field"><span>说明（可选）</span><input type="text" name="description" maxlength="200" placeholder="该共享线承接的业务协作范围"></label>
      <div class="team-form-foot"><button type="submit" class="btn-sm primary">创建共享线</button></div>
      <div class="feedback error" role="alert"></div>
    </form>`;
    _openTeamModal('新建团队共享线', html, async fd => {
      const res = await api('/api/team/orgs/shared-lines', {
        org_id: key,
        name: String(fd.get('name') || ''),
        description: String(fd.get('description') || ''),
      });
      _applyTeamOverviewResponse(res);
      if (typeof close === 'function') close();
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('团队共享线已创建');
    });
    return true;
  }
  if (cmd === 'teamopencap') {
    const dir = (teamState.overview?.directories || {})[key] || { members: [] };
    const memOpts = [['', '暂不分配'], ...(dir.members || []).map(m => [m.id, `${m.display_name}`])];
    const html = `<form class="team-modal-form">
      <label class="team-field"><span>职责名称</span><input type="text" name="title" maxlength="64" placeholder="例如：订单结算口径" required></label>
      <label class="team-field"><span>职责说明</span><input type="text" name="description" maxlength="240" placeholder="什么类型的问题由该职责承接"></label>
      <label class="team-field"><span>关键词（逗号分隔）</span><input type="text" name="keywords" maxlength="200" placeholder="GMV, 退款, 对账"></label>
      <div class="team-field"><span>${teamUiText('负责人')}</span>${select('', 'member_id', memOpts)}</div>
      <div class="team-form-foot"><button type="submit" class="btn-sm primary">保存配置</button></div>
      <div class="feedback error" role="alert"></div>
    </form>`;
    _openTeamModal('配置职责与负责人', html, async fd => {
      const title = String(fd.get('title') || '').trim();
      const keywords = String(fd.get('keywords') || '').split(/[,，\s]+/).filter(Boolean);
      const memberId = String(fd.get('member_id') || '').trim();
      const res = await api('/api/team/orgs/capabilities', {
        org_id: key,
        capabilities: [{ slug: title, title, description: String(fd.get('description') || ''), keywords }],
        assignments: memberId ? [{ member_id: memberId, capability_slug: title, routing_weight: 100 }] : [],
      });
      _applyTeamOverviewResponse(res);
      if (typeof close === 'function') close();
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('职责分工已更新');
    });
    return true;
  }
  if (cmd === 'teamdismissguide') {
    try { localStorage.setItem(_teamGuideDismissedKey(key), '1'); } catch {}
    if (typeof render === 'function') render();
    return true;
  }
  if (cmd === 'teamquickbind') {
    const orgId = String(el?.dataset?.org || '').trim();
    const slineId = String(el?.dataset?.sline || '').trim();
    if (!key || !orgId || !slineId) return true;
    teamState.busy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/team/lines/bind', {
        line_id: key,
        org_id: orgId,
        shared_line_id: slineId,
      });
      _applyTeamOverviewResponse(res);
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') toast('已开启该工作线的团队共享');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '开启共享失败'));
    } finally {
      teamState.busy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'teamdemo') {
    teamState.busy = true;
    if (typeof render === 'function') render();
    try {
      const res = await api('/api/team/inquiries/demo', { org_id: key });
      _applyTeamOverviewResponse(res);
      teamState.section = 'inbox';
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') toast('已生成 1 条本地演练卡，可在下方体验 3 秒拍板');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '生成演练卡失败'));
    } finally {
      teamState.busy = false;
      if (typeof render === 'function') render();
    }
    return true;
  }
  if (cmd === 'teamopenfeishu') {
    await _openFeishuContactsModal(key);
    return true;
  }
  if (cmd === 'teamopenask') {
    const ov = teamState.overview || {};
    const org = (ov.orgs || []).find(o => o.org_id === key) || _teamSelectedOrg();
    const boundLines = (ov.lines || []).filter(l => l.share_scope === 'org_shared' && l.org_id === key);
    if (!boundLines.length) {
      teamState.section = 'lines';
      if (typeof render === 'function') render();
      if (typeof toast === 'function') toast('请先在「共享工作线」开启至少一条团队共享线');
      return true;
    }
    const dir = (ov.directories || {})[key] || { capabilities: [], members: [] };
    const peers = (dir.members || []).filter(m => !org || m.id !== org.member_id);
    if (!peers.length && !(dir.capabilities || []).length) {
      if (typeof toast === 'function') toast('团队里目前只有你 1 人，先从飞书通讯录拉入 1 位同事即可提问');
      await _openFeishuContactsModal(key);
      return true;
    }
    const lineOpts = boundLines.map(l => [l.id, l.name]);
    const capOpts = [['', '按成员指定'], ...(dir.capabilities || []).map(c => [c.slug, `#${c.slug} · ${c.title}`])];
    const memOpts = [['', '按职责自动选人'], ...peers.map(m => [m.id, `${m.display_name}`])];
    const html = `<form class="team-modal-form">
      <div class="team-field"><span>所在共享工作线</span>${select('', 'line_id', lineOpts)}</div>
      <div class="team-field"><span>目标职责</span>${select('', 'target_capability', capOpts)}</div>
      <div class="team-field"><span>或指定同事</span>${select('', 'target_member_id', memOpts)}</div>
      <label class="team-field"><span>需要确认的问题</span><textarea name="question" rows="3" maxlength="1000" placeholder="输入清晰的业务或技术确认问题" required></textarea></label>
      <label class="team-field"><span>补充背景（可选，自动脱敏路径与密钥）</span><textarea name="context_summary" rows="2" maxlength="2000"></textarea></label>
      <div class="team-form-foot"><button type="submit" class="btn-sm primary">发起提问</button></div>
      <div class="feedback error" role="alert"></div>
    </form>`;
    _openTeamModal('发起跨人提问', html, async fd => {
      const res = await api('/api/team/inquiries/create', {
        line_id: String(fd.get('line_id') || boundLines[0].id),
        target_capability: String(fd.get('target_capability') || ''),
        target_member_id: String(fd.get('target_member_id') || ''),
        question: String(fd.get('question') || ''),
        context_summary: String(fd.get('context_summary') || ''),
      });
      _applyTeamOverviewResponse(res);
      if (typeof close === 'function') close();
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') toast(res.inquiry?.status === 'draft_confirm' ? '已生成提问草稿，确认后即可发出' : '已发送给同事');
    });
    return true;
  }
  if (cmd === 'teamsend') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const res = await api('/api/team/inquiries/send', { id: key, revision: rev });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已发送给同事');
    return true;
  }
  if (cmd === 'teamreject') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const res = await api('/api/team/inquiries/reject', { id: key, revision: rev, reason_text: '暂由对方自行确认或转问其他负责人' });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已退回该询问');
    return true;
  }
  if (cmd === 'teamcancel') {
    const res = await api('/api/team/inquiries/cancel', { id: key });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已取消等待，转为自己拍板');
    return true;
  }
  if (cmd === 'teamescalate') {
    await openEscalateToPeerModal(key);
    return true;
  }
  if (cmd === 'teamdelegsend') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const res = await api('/api/team/delegations/send', { id: key, revision: rev });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已发出跨人委派');
    return true;
  }
  if (cmd === 'teamdelegaccept') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const res = await api('/api/team/delegations/accept', { id: key, revision: rev });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已确认接单，已在本机共享线创建执行任务');
    return true;
  }
  if (cmd === 'teamdelegreject') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const res = await api('/api/team/delegations/reject', { id: key, revision: rev, reason: '暂无法承接该委派，建议改派或沟通' });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已退回该委派');
    return true;
  }
  if (cmd === 'teamdelegverify') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const decision = String(el?.dataset?.dec || 'complete');
    const res = await api('/api/team/delegations/verify', { id: key, decision, revision: rev });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast(decision === 'complete' ? '已验收通过，关联目标树节点已更新' : '已退回修改并通知对方');
    return true;
  }
  if (cmd === 'teamdelegnudge') {
    const res = await api('/api/team/delegations/nudge', { id: key });
    _applyTeamOverviewResponse(res);
    if (typeof toast === 'function') toast('已通过团队/飞书通道发送进度提醒');
    return true;
  }
  if (cmd === 'teamdelegcancel') {
    const rev = el?.dataset?.rev ? Number(el.dataset.rev) : undefined;
    const res = await api('/api/team/delegations/cancel', { id: key, revision: rev });
    _applyTeamOverviewResponse(res);
    if (typeof refresh === 'function') await refresh();
    if (typeof toast === 'function') toast('已撤回该委派');
    return true;
  }
  return false;
}

if (typeof document !== 'undefined') {
  const _tryAutoCompleteProxyScope = async () => {
    const devCode = teamState.proxyScopeOAuth?.device_code || '';
    if (!devCode || teamState.proxyScopeChecking || teamState.feishuBusy) return;
    teamState.proxyScopeChecking = true;
    try {
      const res = await api('/api/im/feishu/auth', { mode: 'user_oauth_complete', device_code: devCode, quick: true });
      if (res && res.ok) {
        teamState.proxyScopeOAuth = null;
        teamState.proxyScopeConsoleUrl = '';
        if (res.status && teamState.overview) {
          teamState.overview.feishu = res.status;
          if (teamState.overview.feishu_proxy) teamState.overview.feishu_proxy.feishu = res.status;
        }
        if (typeof render === 'function') render();
        if (typeof toast === 'function') toast('飞书权限已自动生效，现在可直接发送回复');
      }
    } catch {} finally {
      teamState.proxyScopeChecking = false;
    }
  };
  if (typeof window !== 'undefined') {
    window.addEventListener('focus', () => {
      if (teamState.proxyScopeOAuth?.device_code) _tryAutoCompleteProxyScope();
    });
  }
  document.addEventListener('visibilitychange', () => {
    if (_proxyInboxVisible()) _scheduleProxyRefresh(0);
    if (!document.hidden && teamState.proxyScopeOAuth?.device_code) _tryAutoCompleteProxyScope();
  });

  document.addEventListener('toggle', ev => {
    const det = ev.target;
    const foldKey = det?.dataset?.teamFold;
    if (!foldKey) return;
    if (det.open) teamState.openFolds.add(foldKey);
    else teamState.openFolds.delete(foldKey);
  }, true);

  document.addEventListener('input', ev => {
    const el = ev.target;
    if (!el) return;
    if (el.id === 'fproxySearchInput') {
      const pos = typeof el.selectionStart === 'number' ? el.selectionStart : el.value.length;
      teamState.proxyQuery = String(el.value || '');
      if (typeof render === 'function') render();
      const nextInp = document.getElementById('fproxySearchInput');
      if (nextInp) {
        nextInp.focus();
        try { nextInp.setSelectionRange(pos, pos); } catch {}
      }
      return;
    }
    if (el.dataset?.fproxyDraft) {
      teamState.proxyDraftEdits[el.dataset.fproxyDraft] = String(el.value || '');
      const send = el.closest('.fp-composer-box')?.querySelector('[data-cmd="fproxyreply"]');
      if (send) send.disabled = !el.value.trim();
    }
  });

  document.addEventListener('keydown', ev => {
    const el = ev.target;
    if (el?.dataset?.fproxyDraft && (ev.metaKey || ev.ctrlKey) && ev.key === 'Enter') {
      const id = el.dataset.fproxyDraft;
      const sendBtn = document.querySelector(`.fp-send-btn[data-cmd="fproxyreply"][data-key="${CSS.escape(id)}"]`);
      if (sendBtn && !sendBtn.disabled) {
        ev.preventDefault();
        sendBtn.click();
      }
      return;
    }
    if (typeof page !== 'undefined' && page !== 'team') return;
    if (teamState.section !== 'proxy') return;
    if (document.querySelector('dialog[open]')) return;
    const tag = String(el?.tagName || '').toLowerCase();
    const isTyping = tag === 'input' || tag === 'textarea' || tag === 'select' || Boolean(el?.isContentEditable);
    if (isTyping) {
      if (el?.id === 'fproxySearchInput' && ev.key === 'Escape') {
        ev.preventDefault();
        if (teamState.proxyQuery) {
          teamState.proxyQuery = '';
          if (typeof render === 'function') render();
        }
        el.blur();
      }
      return;
    }
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    if (el?.classList?.contains('fp-row') && (ev.key === 'Enter' || ev.key === ' ')) {
      ev.preventDefault();
      el.click();
      return;
    }
    if (ev.key === 'Escape' && teamState.proxyChatOpen) {
      document.querySelector('.fp-mob-back')?.click();
      return;
    }
    if (ev.key === '/') {
      const inp = document.getElementById('fproxySearchInput');
      if (inp) {
        ev.preventDefault();
        inp.focus();
      }
      return;
    }
    const rows = Array.from(document.querySelectorAll('.fp-list-scroll .fp-row[data-fproxy-item]'));
    if (!rows.length) return;
    const curIdx = rows.findIndex(r => r.dataset.fproxyItem === teamState.proxySelectedId);
    if (ev.key === 'j' || ev.key === 'ArrowDown') {
      ev.preventDefault();
      const next = rows[Math.min(rows.length - 1, Math.max(0, curIdx + 1))];
      if (next) {
        teamState.proxySelectedId = next.dataset.fproxyItem || '';
        if (typeof render === 'function') render();
        document.querySelector(`.fp-row[data-fproxy-item="${CSS.escape(teamState.proxySelectedId)}"]`)?.scrollIntoView({ block: 'nearest' });
      }
      return;
    }
    if (ev.key === 'k' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const prev = rows[Math.max(0, curIdx <= 0 ? 0 : curIdx - 1)];
      if (prev) {
        teamState.proxySelectedId = prev.dataset.fproxyItem || '';
        if (typeof render === 'function') render();
        document.querySelector(`.fp-row[data-fproxy-item="${CSS.escape(teamState.proxySelectedId)}"]`)?.scrollIntoView({ block: 'nearest' });
      }
      return;
    }
    if (ev.key === 'e' || ev.key === 'E') {
      const dismissBtn = document.querySelector(`.fp-thread-acts [data-cmd="fproxydismiss"][data-key="${CSS.escape(teamState.proxySelectedId)}"]`);
      if (dismissBtn) {
        ev.preventDefault();
        dismissBtn.click();
      }
    }
  });

  document.addEventListener('click', ev => {
    const optBtn = ev.target?.closest?.('[data-team-opt]');
    if (!optBtn) return;
    const formEl = optBtn.closest('.team-answer-form');
    if (!formEl) return;
    formEl.querySelectorAll('[data-team-opt]').forEach(b => b.classList.remove('is-selected'));
    optBtn.classList.add('is-selected');
    formEl.dataset.selectedOpt = String(optBtn.dataset.teamOpt || '');
    const inp = formEl.querySelector('input[name="answer_text"]');
    if (inp) inp.value = String(optBtn.dataset.teamOptLabel || '');
  });

  document.addEventListener('change', async ev => {
    const sel = ev.target;
    if (!sel) return;
    if (sel.dataset?.teamOrgSwitch) {
      teamState.selectedOrgId = String(sel.value || '').trim();
      if (typeof render === 'function') render();
      return;
    }
    if (sel.dataset?.fproxyWatch) {
      const chatId = sel.dataset.fproxyWatch;
      try {
        const res = await api('/api/feishu/proxy/chats/watch', { chat_id: chatId, watch_mode: String(sel.value || 'inherit') });
        _applyTeamOverviewResponse(res);
        if (typeof render === 'function') render();
        if (typeof toast === 'function') toast('已更新该会话的跟进状态');
      } catch (err) {
        if (typeof toast === 'function') toast(String(err?.message || err || '更新失败'));
      }
      return;
    }
    if (sel.dataset?.fproxyLine) {
      const chatId = sel.dataset.fproxyLine;
      try {
        const res = await api('/api/feishu/proxy/chats/watch', { chat_id: chatId, bound_line_id: String(sel.value || '') });
        _applyTeamOverviewResponse(res);
        if (typeof render === 'function') render();
        if (typeof toast === 'function') toast('已更新会话绑定的工作线');
      } catch (err) {
        if (typeof toast === 'function') toast(String(err?.message || err || '更新失败'));
      }
      return;
    }
    if (!sel.dataset?.teamBindLine) return;
    const lineId = sel.dataset.teamBindLine;
    const orgId = sel.dataset.teamBindOrg || '';
    const sharedLineId = String(sel.value || '').trim();
    try {
      const res = await api('/api/team/lines/bind', {
        line_id: lineId,
        org_id: sharedLineId ? orgId : '',
        shared_line_id: sharedLineId,
      });
      _applyTeamOverviewResponse(res);
      if (typeof refresh === 'function') await refresh();
      if (typeof toast === 'function') toast(sharedLineId ? '已开启该工作线的团队共享' : '已切换为个人私密');
    } catch (err) {
      if (typeof toast === 'function') toast(String(err?.message || err || '设置失败'));
    }
  });

  document.addEventListener('submit', async ev => {
    const feishuForm = ev.target?.closest?.('#teamFeishuAppForm');
    if (feishuForm) {
      ev.preventDefault();
      const fd = new FormData(feishuForm);
      await _runOneClickFeishuConnect({
        app_id: String(fd.get('app_id') || '').trim(),
        app_secret: String(fd.get('app_secret') || '').trim(),
      });
      return;
    }

    const setupForm = ev.target?.closest?.('#teamSetupForm');
    if (setupForm) {
      ev.preventDefault();
      const mode = setupForm.dataset.setupMode === 'join' ? 'join' : 'create';
      const fd = new FormData(setupForm);
      const hubUrl = String(fd.get('hub_url') || '').trim();
      teamState.hubUrlDraft = hubUrl;
      teamState.busy = true;
      teamState.error = '';
      if (typeof render === 'function') render();
      try {
        const feishu = teamState.overview?.feishu || {};
        const res = mode === 'create'
          ? await api('/api/team/orgs/create', {
              hub_url: hubUrl,
              name: String(fd.get('name') || ''),
              owner_display_name: String(fd.get('owner_display_name') || ''),
              owner_feishu_open_id: String(feishu.user_open_id || ''),
              default_shared_line_name: String(fd.get('default_shared_line_name') || '团队协作线'),
            })
          : await api('/api/team/orgs/join', {
              hub_url: hubUrl,
              invite_code: String(fd.get('invite_code') || ''),
              display_name: String(fd.get('display_name') || ''),
              feishu_open_id: String(feishu.user_open_id || ''),
            });
        _applyTeamOverviewResponse(res);
        teamState.setupPanel = '';
        if (typeof close === 'function') close();
        if (typeof refresh === 'function') await refresh();
        if (typeof toast === 'function') toast(mode === 'create' ? '团队空间已开启' : '已加入团队');
      } catch (err) {
        teamState.error = String(err?.message || err || '操作失败');
        const fb = setupForm.closest('#modalBody')?.querySelector('.feedback');
        if (fb) fb.textContent = teamState.error;
        if (typeof toast === 'function') toast(teamState.error);
      } finally {
        teamState.busy = false;
        if (typeof render === 'function') render();
      }
      return;
    }

    const delegForm = ev.target?.closest?.('.team-deleg-deliver-form');
    if (delegForm) {
      ev.preventDefault();
      const delegId = delegForm.dataset.teamDeleg || '';
      const rev = delegForm.dataset.teamRev ? Number(delegForm.dataset.teamRev) : undefined;
      const fd = new FormData(delegForm);
      const summary = String(fd.get('delivery_summary') || '').trim();
      try {
        const res = await api('/api/team/delegations/deliver', {
          id: delegId,
          delivery_summary: summary,
          revision: rev,
        });
        _applyTeamOverviewResponse(res);
        if (typeof refresh === 'function') await refresh();
        if (typeof toast === 'function') toast('已提交脱敏交付摘要，等待发起人验收');
      } catch (err) {
        if (typeof toast === 'function') toast(String(err?.message || err || '提交失败'));
      }
      return;
    }

    const ansForm = ev.target?.closest?.('.team-answer-form');
    if (ansForm) {
      ev.preventDefault();
      const inqId = ansForm.dataset.teamInq || '';
      const rev = ansForm.dataset.teamRev ? Number(ansForm.dataset.teamRev) : undefined;
      const selOpt = ansForm.dataset.selectedOpt !== undefined && ansForm.dataset.selectedOpt !== ''
        ? Number(ansForm.dataset.selectedOpt)
        : undefined;
      const fd = new FormData(ansForm);
      const ansText = String(fd.get('answer_text') || '').trim();
      try {
        const res = await api('/api/team/inquiries/answer', {
          id: inqId,
          option_index: selOpt,
          answer_text: ansText,
          revision: rev,
        });
        _applyTeamOverviewResponse(res);
        if (typeof refresh === 'function') await refresh();
        if (typeof toast === 'function') toast('已拍板并回传给同事');
      } catch (err) {
        if (typeof toast === 'function') toast(String(err?.message || err || '提交失败'));
      }
    }
  });
}

if (typeof window !== 'undefined') {
  window.teamState = teamState;
  window.loadTeamOverview = loadTeamOverview;
  window.teamView = teamView;
  window.renderTeamSettingsHtml = renderTeamSettingsHtml;
  window.renderTeamSettingsActionsHtml = renderTeamSettingsActionsHtml;
  window.renderPeerInquiryTodoCards = renderPeerInquiryTodoCards;
  window.renderTaskPeerInquiryCard = renderTaskPeerInquiryCard;
  window.handleTeamCommand = handleTeamCommand;
}
