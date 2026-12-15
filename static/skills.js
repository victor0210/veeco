'use strict';
function skillsUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

const SKILL_AGENT_ORDER = ['agents', 'codex', 'claude', 'antigravity'];
const RECENT_SKILLS_STORAGE_KEY = 'apliot.recentSkills.v1';
const SKILL_BUILTIN_NAMES = new Set(['plan', 'goal', 'schedule', 'ask', 'review', 'compact', 'stop']);
const SKILL_AGENT_META = {
  agents: { short: 'Agents', get label() { return skillsUiText('通用 (.agents)'); } },
  codex: { short: 'Codex', label: 'Codex' },
  claude: { short: 'Claude', label: 'Claude' },
  antigravity: { short: 'Antigravity', label: 'Antigravity' },
  project: { short: '项目内', label: '项目内 (skills/)' },
};

function _readStoredRecentSkills() {
  try {
    const raw = localStorage.getItem(RECENT_SKILLS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function _writeStoredRecentSkills(list) {
  try {
    localStorage.setItem(RECENT_SKILLS_STORAGE_KEY, JSON.stringify((list || []).slice(0, 24)));
  } catch {}
}

function _normalizeRecentSkillList(list) {
  const seen = new Set();
  const out = [];
  for (const raw of Array.isArray(list) ? list : []) {
    const slug = String(raw?.slug || (typeof raw === 'string' ? raw : '') || '').trim().toLowerCase();
    const id = String(raw?.id || '').trim();
    if (!slug || SKILL_BUILTIN_NAMES.has(slug) || seen.has(slug)) continue;
    seen.add(slug);
    out.push({ id, slug, used_at: Number(raw?.used_at || 0) });
    if (out.length >= 24) break;
  }
  return out;
}

const skillsState = {
  loading: false,
  loaded: false,
  lastLoadedAt: 0,
  error: '',
  items: [],
  recent: _normalizeRecentSkillList(_readStoredRecentSkills()),
  summary: { total: 0, enabled: 0, global_count: 0, project_count: 0, agent_counts: {} },
  migration: null,
  migrateBusy: false,
  migrateBannerDismissed: false,
  roots: {},
  projects: [],
  scope: 'all',
  agent: 'all',
  query: '',
  limit: 80,
  detail: null,
  deleteConfirmId: '',
};

function recordRecentSkillSelection(input) {
  const arr = Array.isArray(input) ? input : [input];
  const nowSec = Math.floor(Date.now() / 1000);
  const incoming = arr
    .map(item => {
      if (typeof item === 'string') return { id: '', slug: item.trim().toLowerCase(), used_at: nowSec };
      const slug = String(item?.slug || '').trim().toLowerCase();
      return { id: String(item?.id || '').trim(), slug, used_at: Number(item?.used_at || nowSec) };
    })
    .filter(it => it.slug && !SKILL_BUILTIN_NAMES.has(it.slug));
  if (!incoming.length) return;
  skillsState.recent = _normalizeRecentSkillList([...incoming, ...(skillsState.recent || [])]);
  _writeStoredRecentSkills(skillsState.recent);
  if (typeof api === 'function') {
    api('/api/skills/recent', { items: incoming.map(it => ({ id: it.id, slug: it.slug })) })
      .then(res => {
        if (Array.isArray(res?.recent)) {
          skillsState.recent = _normalizeRecentSkillList(res.recent);
          _writeStoredRecentSkills(skillsState.recent);
          if (typeof window.refreshOpenSlashPopover === 'function') window.refreshOpenSlashPopover();
        }
      })
      .catch(() => {});
  }
}
if (typeof window !== 'undefined') window.recordRecentSkillSelection = recordRecentSkillSelection;

function isSkillsViewActive() {
  const sec = typeof normalizeSettingsSection === 'function' ? normalizeSettingsSection(settingsSection) : settingsSection;
  return page === 'skills' || ((settingsOpen || page === 'settings') && sec === 'set-sec-skills');
}

async function loadSkills(force = false) {
  if (skillsState.loading) return;
  if (skillsState.loaded && !force) return;
  skillsState.loading = true;
  skillsState.error = '';
  if (isSkillsViewActive() && !skillsState.loaded) {
    const reg = document.getElementById('skillsListRegion');
    if (reg) reg.innerHTML = renderSkillsListHtml();
  }
  try {
    const res = await api('/api/skills');
    skillsState.items = Array.isArray(res?.items) ? res.items : [];
    const srvRecent = _normalizeRecentSkillList(res?.recent);
    if (srvRecent.length) {
      skillsState.recent = srvRecent;
      _writeStoredRecentSkills(srvRecent);
    } else if (skillsState.recent.length && typeof api === 'function') {
      // Push local fallback if server has no recorded recent skills yet
      const validSlugs = new Set(skillsState.items.map(it => String(it.slug || '').toLowerCase()));
      const validLocal = skillsState.recent.filter(r => validSlugs.has(r.slug));
      skillsState.recent = validLocal;
      _writeStoredRecentSkills(validLocal);
      if (validLocal.length) {
        api('/api/skills/recent', { items: validLocal.map(it => ({ id: it.id, slug: it.slug })) }).catch(() => {});
      }
    }
    skillsState.summary = res?.summary || {};
    skillsState.migration = res?.migration || null;
    skillsState.roots = res?.roots || {};
    skillsState.projects = Array.isArray(res?.projects) ? res.projects : [];
    skillsState.loaded = true;
    skillsState.lastLoadedAt = Date.now();
    skillsState.error = '';
  } catch (err) {
    skillsState.error = err?.message || '加载 Skills 失败';
  } finally {
    skillsState.loading = false;
    if (isSkillsViewActive()) {
      const searchFocused = document.activeElement?.id === 'skillsSearchInput';
      const reg = document.getElementById('skillsListRegion');
      if (searchFocused && reg) {
        reg.innerHTML = renderSkillsListHtml();
      } else {
        render();
      }
    } else if (typeof page !== 'undefined' && (page === 'bot' || page === 'today') && typeof render === 'function') {
      render({ quietPoll: true });
    }
    if (typeof window.refreshOpenSlashPopover === 'function') {
      window.refreshOpenSlashPopover();
    }
    if (typeof syncAllKbMentionBackdrops === 'function') {
      syncAllKbMentionBackdrops();
    }
  }
}

function filteredSkills() {
  const scope = String(skillsState.scope || 'all');
  const agent = String(skillsState.agent || 'all');
  const q = String(skillsState.query || '').trim().toLowerCase();
  return (skillsState.items || []).filter(it => {
    if (scope !== 'all') {
      if (scope === 'global' && it.scope !== 'global') return false;
      if (scope !== 'global' && it.scope_key !== scope && it.line !== scope) return false;
    }
    if (agent !== 'all') {
      if (!Array.isArray(it.present_agents) || !it.present_agents.includes(agent)) return false;
    }
    if (q) {
      const hay = `${it.slug || ''} ${it.name || ''} ${it.description || ''} ${it.line_name || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderSkillRowHtml(it) {
  const badges = (it.present_agents || []).map(ag => {
    const meta = SKILL_AGENT_META[ag] || { short: ag };
    const info = it.agents?.[ag];
    const isLink = Boolean(info && info.is_symlink && info.same_target && !info.broken);
    const isBroken = Boolean(info && info.broken);
    const isConflict = Boolean(info && info.present && !info.same_target && !info.broken);
    const cls = isBroken ? 'is-broken' : (isConflict ? 'is-conflict' : (isLink ? 'is-link' : ''));
    const mark = isLink ? ' ↗' : (isConflict ? ' !' : (isBroken ? ' ×' : ''));
    return `<span class="sk-badge ${cls}">${esc(meta.short)}${mark}</span>`;
  }).join('');

  const showSlug = it.name && it.name.toLowerCase() !== it.slug.toLowerCase();
  return `<div class="sk-row ${it.enabled ? '' : 'is-disabled'}" data-skill-id="${esc(it.id)}">` +
    `<div class="sk-card-top">` +
      `<button type="button" class="sk-main" data-cmd="skillopen" data-key="${esc(it.id)}">` +
        `<div class="sk-title-line">` +
          `<strong class="sk-name">${esc(it.name || it.slug)}</strong>` +
          `${showSlug ? `<code class="sk-slug">${esc(it.slug)}</code>` : ''}` +
        `</div>` +
        `<p class="sk-desc">${esc(it.description || '暂无说明')}</p>` +
      `</button>` +
      `<div class="sk-actions">` +
        `<button type="button" role="switch" aria-checked="${Boolean(it.enabled)}" aria-label="${it.enabled ? skillsUiText('停用') : skillsUiText('启用')} ${esc(it.slug)}" class="ap-switch ${it.enabled ? 'is-on' : ''}" data-cmd="skilltoggle" data-key="${esc(it.id)}"><span class="ap-switch-thumb" aria-hidden="true"></span></button>` +
        `<button type="button" class="icon-btn-xs sk-more-btn" data-cmd="skillopen" data-key="${esc(it.id)}" title="查看详情与软链同步" aria-label="查看详情与软链同步 ${esc(it.slug)}">${ICONS.moreDots}</button>` +
      `</div>` +
    `</div>` +
    `${badges ? `<div class="sk-card-foot"><span class="sk-badges">${badges}</span></div>` : ''}` +
  `</div>`;
}

function renderSkillsListHtml() {
  if (skillsState.loading && !skillsState.loaded) {
    return `<div class="sk-state-card is-loading"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在扫描本机与项目 Skill 目录…</span></div>`;
  }
  if (skillsState.error && !skillsState.loaded) {
    return `<div class="sk-state-card is-error"><span>${esc(skillsState.error)}</span>${button(skillsUiText('重试'), 'skillrefresh', '', 'btn-sm')}</div>`;
  }
  const filtered = filteredSkills();
  if (!filtered.length) {
    const hasFilter = skillsState.scope !== 'all' || skillsState.agent !== 'all' || Boolean(skillsState.query.trim());
    return empty(
      hasFilter ? '没有匹配的 Skill' : skillsUiText('暂未发现任何 Skill'),
      hasFilter ? '尝试更换搜索关键词、作用域或 Agent 筛选条件。' : skillsUiText('点击右上角「＋ 新建 Skill」创建一个跨 Agent 软链同步的 Skill。'),
      hasFilter ? button('重置筛选', 'skillresetfilter', '', 'btn-sm') : button(skillsUiText('＋ 新建 Skill'), 'skillnew', '', 'primary btn-sm')
    );
  }

  const limit = Math.max(20, Number(skillsState.limit || 80));
  const shown = filtered.slice(0, limit);
  const groupsMap = new Map();
  for (const it of shown) {
    const gKey = it.scope_key || 'global';
    if (!groupsMap.has(gKey)) {
      groupsMap.set(gKey, {
        key: gKey,
        title: it.scope === 'global' ? 'User (全局)' : `项目 · ${it.line_name || it.line}`,
        items: [],
      });
    }
    groupsMap.get(gKey).items.push(it);
  }

  const groupsHtml = [...groupsMap.values()].map(g => {
    const totalInGroup = filtered.filter(x => (x.scope_key || 'global') === g.key).length;
    return `<section class="sk-group">` +
      `<div class="sk-group-head"><h2>${esc(g.title)}</h2><span class="sk-group-count">${totalInGroup}</span></div>` +
      `<div class="sk-list">${g.items.map(renderSkillRowHtml).join('')}</div>` +
    `</section>`;
  }).join('');

  const remaining = filtered.length - shown.length;
  const moreHtml = remaining > 0
    ? `<div class="sk-more-wrap">${button(`显示更多（剩余 ${remaining} 项）`, 'skillmore', '', 'btn-sm')}</div>`
    : '';
  return groupsHtml + moreHtml;
}

function renderSkillsActionsHtml() {
  return button(skillsUiText('刷新'), 'skillrefresh', '', 'btn-sm') +
    button(skillsUiText('一键同步本机 Skill'), 'skillblocksynclocal', '', 'btn-sm') +
    button(skillsUiText('一键软链同步'), 'skillsyncall', '', 'btn-sm') +
    button(skillsUiText('＋ 新建 Skill'), 'skillnew', '', 'primary btn-sm');
}

function renderSkillsMigrateBannerHtml() {
  const mig = skillsState.migration;
  const cnt = Number(mig?.migratable_count || 0);
  if (!mig || cnt <= 0 || skillsState.migrateBannerDismissed) return '';
  const pendingSources = (Array.isArray(mig.sources) ? mig.sources : []).filter(s => Number(s?.migratable || 0) > 0);
  const srcPills = pendingSources
    .slice(0, 4)
    .map(s => `<span class="sk-mig-pill">${esc(s.label)} · ${Number(s.migratable)}</span>`)
    .join('') + (pendingSources.length > 4 ? `<span class="sk-mig-pill">+${pendingSources.length - 4}</span>` : '');
  return `<section class="sk-migrate-banner is-compact" role="region" aria-label="${skillsUiText('本机')} Skills 同步">` +
    `<div class="sk-mig-title-row"><strong>发现 ${cnt} 个本机 Skills 待跨 CLI 同步</strong>${srcPills ? `<div class="sk-mig-pills">${srcPills}</div>` : ''}</div>` +
    `<div class="sk-mig-acts">` +
      `<button type="button" class="btn-sm primary" data-cmd="skillblocksynclocal" ${skillsState.migrateBusy ? 'disabled' : ''}>${skillsUiText('一键同步本机 Skill')}</button>` +
    `</div>` +
  `</section>`;
}

function renderSkillsPanelHtml(opts = {}) {
  const embedded = Boolean(opts?.embedded);
  if (!skillsState.loaded && !skillsState.loading) {
    setTimeout(() => { loadSkills(false); }, 0);
  }
  const sum = skillsState.summary || {};
  const counts = sum.agent_counts || {};
  const scopeOptions = [
    { value: 'all', label: `${skillsUiText('全部范围')} (${sum.total || 0})`, selected: skillsState.scope === 'all' },
    { value: 'global', label: `${skillsUiText('全局 User')} (${sum.global_count || 0})`, selected: skillsState.scope === 'global' },
    ...(skillsState.projects || []).map(p => ({
      value: `line:${p.line}`,
      label: `项目 · ${p.line_name}`,
      selected: skillsState.scope === `line:${p.line}`,
    })),
  ];

  const agentTabs = [
    ['all', skillsUiText('全部'), sum.total || 0],
    ['codex', 'Codex', counts.codex || 0],
    ['claude', 'Claude', counts.claude || 0],
    ['antigravity', 'Antigravity', counts.antigravity || 0],
    ['agents', skillsUiText('通用 (.agents)'), counts.agents || 0],
    ...(counts.project ? [['project', skillsUiText('项目内'), counts.project]] : []),
  ];

  return `<div class="${embedded ? 'sk-page is-embedded' : 'page-pad sk-page has-ctx-dock'}">` +
    `<section class="sk-toolbar">` +
      `<div class="sk-toolbar-top">` +
        `<div class="sk-search-wrap">` +
          `${ICONS.search}` +
          `<input id="skillsSearchInput" type="search" value="${esc(skillsState.query)}" placeholder="${skillsUiText('搜索 Skill 名称、标识或说明…')}" autocomplete="off">` +
        `</div>` +
        `<div class="sk-scope-wrap">` +
          richPicker({
            id: 'apSel_skillScope',
            name: 'skill_scope',
            title: skillsUiText('作用域筛选'),
            ariaLabel: skillsUiText('作用域筛选'),
            layout: 'compact',
            extraClass: 'sk-scope-picker',
            btnClass: 'ap-form-picker-btn',
            options: scopeOptions,
          }) +
        `</div>` +
      `</div>` +
      `<div class="sk-agent-tabs" role="tablist" aria-label="${skillsUiText('按 Agent 筛选')}">` +
        agentTabs.map(([k, lbl, cnt]) =>
          `<button type="button" role="tab" aria-selected="${skillsState.agent === k}" class="sk-agent-pill ${skillsState.agent === k ? 'is-active' : ''}" data-cmd="skillfilteragent" data-key="${esc(k)}"><span>${esc(lbl)}</span><small>${cnt}</small></button>`
        ).join('') +
      `</div>` +
    `</section>` +
    renderSkillsMigrateBannerHtml() +
    `<div id="skillsListRegion" class="sk-list-region">${renderSkillsListHtml()}</div>` +
    `${(!embedded && typeof renderContextualAgentDock === 'function') ? renderContextualAgentDock('skills') : ''}` +
  `</div>`;
}

function skillsView() {
  return topbar('Skills', renderSkillsActionsHtml()) + renderSkillsPanelHtml({ embedded: false });
}

function wireSkillsView(container) {
  if (!container) return;
  const searchEl = container.querySelector('#skillsSearchInput');
  if (searchEl) {
    searchEl.oninput = () => {
      skillsState.query = searchEl.value || '';
      skillsState.limit = 80;
      const reg = container.querySelector('#skillsListRegion') || document.getElementById('skillsListRegion');
      if (reg) reg.innerHTML = renderSkillsListHtml();
    };
  }
  const scopeSel = container.querySelector('#apSel_skillScope');
  if (scopeSel) {
    scopeSel.onchange = () => {
      skillsState.scope = scopeSel.value || 'all';
      skillsState.limit = 80;
      const reg = container.querySelector('#skillsListRegion') || document.getElementById('skillsListRegion');
      if (reg) reg.innerHTML = renderSkillsListHtml();
    };
  }
}

function skillTargetCheckboxesHtml(nameAttr = 'targets', checkedList = SKILL_AGENT_ORDER) {
  const checkedSet = new Set(checkedList || SKILL_AGENT_ORDER);
  return `<div class="sk-check-pills">` +
    SKILL_AGENT_ORDER.map(ag => {
      const lbl = SKILL_AGENT_META[ag]?.label || ag;
      return `<label class="sk-check-pill"><input type="checkbox" name="${esc(nameAttr)}" value="${esc(ag)}" ${checkedSet.has(ag) ? 'checked' : ''}><span>${esc(lbl)}</span></label>`;
    }).join('') +
  `</div>`;
}

function skillScopeSelectHtml(defaultVal = 'global', includeProjects = true) {
  const opts = [{ value: 'global', label: '全局 (User 目录)', selected: defaultVal === 'global' }];
  if (includeProjects) {
    for (const p of skillsState.projects || []) {
      const val = `line:${p.line}`;
      opts.push({ value: val, label: `项目 · ${p.line_name}`, selected: defaultVal === val });
    }
  }
  return `<label>作用域` +
    richPicker({
      id: 'apSel_skillModalScope',
      name: 'scope',
      title: '作用域',
      ariaLabel: '作用域',
      layout: 'compact',
      extraClass: 'is-block select-pill-form',
      btnClass: 'ap-form-picker-btn',
      options: opts,
    }) +
  `</label>`;
}

function openCreateSkillModal() {
  const defaultScope = (skillsState.scope && skillsState.scope.startsWith('line:')) ? skillsState.scope : 'global';
  const starterBody = `# 使用说明\n\n## 适用场景\n- 简要说明何时触发该 Skill\n\n## 执行步骤\n1. 先核对当前工作区上下文\n2. 按规范执行并给出可验证结果\n`;
  const html = `<form id="skillcreateform" class="sk-modal-form">` +
    skillScopeSelectHtml(defaultScope, true) +
    `<div class="sk-form-grid">` +
      `<label>Skill 标识 (slug)<input name="slug" required pattern="[a-z0-9][a-z0-9_-]{0,63}" placeholder="例如 api-review" autocomplete="off" autofocus></label>` +
      `<label>显示名称（可选）<input name="name" placeholder="默认同标识" autocomplete="off"></label>` +
    `</div>` +
    `<label>适用场景说明 (description)<textarea name="description" rows="2" required placeholder="简短描述何时使用该 Skill（会写入 YAML frontmatter）"></textarea></label>` +
    `<div class="sk-field-group"><span class="sk-field-label">同步目标 Agent（自动创建软链）</span>${skillTargetCheckboxesHtml('targets', SKILL_AGENT_ORDER)}${hint('实体文件保存在优先级最高的主目录（优先 .agents/skills），其余选中 Agent 自动创建软链，改一处全同步。')}</div>` +
    `<label>Skill 正文 (SKILL.md)<textarea name="body" rows="7" class="sk-code-editor">${esc(starterBody)}</textarea></label>` +
    `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${skillsUiText('取消')}</button><button type="submit" class="primary">创建并同步</button></div>` +
  `</form>`;
  show('新建 Skill', html);
  if (typeof syncAllApPickers === 'function') syncAllApPickers(modal);
}

function renderSkillDetailModalHtml(detail) {
  const d = detail || {};
  const isDelConfirm = skillsState.deleteConfirmId === d.id;
  const syncRowsHtml = SKILL_AGENT_ORDER.map(ag => {
    const info = d.agents?.[ag] || {};
    const label = SKILL_AGENT_META[ag]?.label || ag;
    let statusBadge = '<span class="sk-sync-tag is-missing">未同步</span>';
    let actionBtn = button('软链同步', 'skillsync', `${d.id}|${ag}`, 'btn-sm');
    if (info.broken) {
      statusBadge = '<span class="sk-sync-tag is-broken">软链失效</span>';
      actionBtn = button('修复软链', 'skillsync', `${d.id}|${ag}`, 'btn-sm');
    } else if (info.is_canonical) {
      statusBadge = '<span class="sk-sync-tag is-canonical">主目录</span>';
      actionBtn = '<span class="sk-sync-note">实体文件所在目录</span>';
    } else if (info.present && info.same_target && info.is_symlink) {
      statusBadge = '<span class="sk-sync-tag is-linked">已软链 ↗</span>';
      actionBtn = button('断开软链', 'skillunsync', `${d.id}|${ag}`, 'btn-sm subtle');
    } else if (info.present && !info.same_target) {
      statusBadge = '<span class="sk-sync-tag is-conflict">独立目录</span>';
      actionBtn = '<span class="sk-sync-note">已有同名实体，已跳过覆盖</span>';
    }
    return `<div class="sk-sync-cell">` +
      `<div class="sk-sync-cell-top"><strong>${esc(label)}</strong>${statusBadge}</div>` +
      `<div class="sk-sync-cell-act">${actionBtn}</div>` +
    `</div>`;
  }).join('');

  const filesHtml = (d.files && d.files.length)
    ? `<div class="sk-files-strip"><span class="sk-field-label">目录文件</span><div class="sk-file-chips">${d.files.slice(0, 12).map(f => `<code>${esc(f)}</code>`).join('')}${d.files.length > 12 ? `<small>+${d.files.length - 12}</small>` : ''}</div></div>`
    : '';

  const deleteHtml = isDelConfirm
    ? `<div class="sk-delete-confirm"><span>确认永久删除主目录及所有软链？</span>${button(skillsUiText('取消'), 'skilldeletecancel', d.id, 'btn-sm subtle')}${button(skillsUiText('确认删除'), 'skilldeleteconfirm', d.id, 'btn-sm btn-danger-ghost')}</div>`
    : button('删除 Skill', 'skilldelete', d.id, 'btn-sm btn-danger-ghost');

  return `<div class="sk-detail-modal">` +
    `<div class="sk-detail-meta">` +
      `<div class="sk-detail-tags">` +
        `<span class="chip">${esc(d.scope === 'global' ? '全局 (User)' : ('项目 · ' + (d.line_name || d.line)))}</span>` +
        `<span class="chip">${d.enabled ? skillsUiText('已启用') : '已停用'}</span>` +
      `</div>` +
      `<code class="sk-detail-path">${esc(d.canonical_path || '')}</code>` +
    `</div>` +
    `<section class="sk-detail-section">` +
      `<div class="sk-detail-sec-head"><h3>Agent 软链同步状态</h3></div>` +
      `<div class="sk-sync-grid">${syncRowsHtml}</div>` +
    `</section>` +
    filesHtml +
    `<form id="skilleditform" data-skill-id="${esc(d.id)}" class="sk-modal-form">` +
      `<label>SKILL.md 内容（保存后对所有软链 Agent 生效）<textarea name="content" rows="12" class="sk-code-editor" ${d.broken ? 'disabled' : ''}>${esc(d.content || '')}</textarea></label>` +
      `<div class="sk-detail-foot">` +
        `<div>${deleteHtml}</div>` +
        `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${skillsUiText('关闭')}</button><button type="submit" class="primary" ${d.broken ? 'disabled' : ''}>${skillsUiText('保存修改')}</button></div>` +
      `</div>` +
    `</form>` +
  `</div>`;
}

async function openSkillDetailModal(skillId) {
  skillsState.deleteConfirmId = '';
  try {
    const detail = await api('/api/skills/detail?id=' + encodeURIComponent(skillId));
    skillsState.detail = detail;
    show(detail.name || detail.slug || 'Skill 详情', renderSkillDetailModalHtml(detail));
  } catch (err) {
    toast(err?.message || '读取 Skill 详情失败');
  }
}

function openBatchSyncModal() {
  const defaultScope = (skillsState.scope && skillsState.scope.startsWith('line:')) ? skillsState.scope : 'global';
  const html = `<form id="skillbatchsyncform" class="sk-modal-form">` +
    skillScopeSelectHtml(defaultScope, true) +
    `<div class="sk-field-group"><span class="sk-field-label">同步到以下 Agent 目录</span>${skillTargetCheckboxesHtml('targets', SKILL_AGENT_ORDER)}${hint('仅在目标 Agent 缺少该 Skill 时建立软链；若目标已存在独立实目录，会自动跳过不覆盖。')}</div>` +
    `<label class="sk-check-inline"><input type="checkbox" name="only_enabled" checked><span>仅同步当前已启用的 Skill</span></label>` +
    `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${skillsUiText('取消')}</button><button type="submit" class="primary">开始软链同步</button></div>` +
  `</form>`;
  show('一键软链同步', html, { compact: true });
  if (typeof syncAllApPickers === 'function') syncAllApPickers(modal);
}

async function openSkillMigrateModal() {
  if (!skillsState.loaded && !skillsState.loading) {
    await loadSkills(true);
  } else {
    try {
      const mig = await api('/api/skills/migration');
      if (mig) skillsState.migration = mig;
    } catch {}
  }
  const mig = skillsState.migration || { sources: [], targets: ['agents', 'codex', 'claude'], migratable_count: 0 };
  const sources = Array.isArray(mig.sources) ? mig.sources : [];
  const defaultTargets = Array.isArray(mig.targets) && mig.targets.length ? mig.targets : ['agents', 'codex', 'claude'];
  const srcListHtml = sources.length
    ? `<div class="sk-mig-src-grid">` + sources.map(s => {
        const hasPending = Number(s.migratable || 0) > 0;
        const badge = hasPending ? `可迁移 ${s.migratable} / 共 ${s.total}` : `已同步 (${s.total})`;
        return `<label class="sk-mig-src-item ${hasPending ? 'has-pending' : ''}">` +
          `<input type="checkbox" name="sources" value="${esc(s.source)}" checked>` +
          `<span class="sk-mig-src-name">${esc(s.label)}</span>` +
          `<small class="sk-mig-src-cnt">${esc(badge)}</small>` +
        `</label>`;
      }).join('') + `</div>`
    : `<div class="oa-empty-note">暂未在 ~/.cursor、~/.claude、~/.codex、~/.hermes、~/.openclaw 等目录发现额外全局 Skills。</div>`;

  const html = `<form id="skillmigrateform" class="sk-modal-form">` +
    `<p class="oa-lead-desc">自动检索本机各 AI 工具的全局 Skill 目录，以<strong>无损软链</strong>汇总到 <code>~/.agents/skills</code> 并共享给所选 CLI，原目录文件保留不动、不覆盖同名目录。</p>` +
    `<div class="sk-field-group"><span class="sk-field-label">检测到的本机 Skill 来源</span>${srcListHtml}</div>` +
    `<div class="sk-field-group"><span class="sk-field-label">同步共享到以下目标</span>${skillTargetCheckboxesHtml('targets', defaultTargets)}</div>` +
    `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">${skillsUiText('关闭')}</button><button type="submit" class="primary" ${sources.length ? '' : 'disabled'}>一键无损迁移并同步</button></div>` +
  `</form>`;
  show('迁移与共享本机 Skills', html, { compact: true });
}

function _setSkillSyncModalLock(locked) {
  if (typeof modal === 'undefined' || !modal) return;
  if (locked) {
    modal.dataset.blockingSync = '1';
    modal.classList.add('is-blocking-sync');
  } else {
    delete modal.dataset.blockingSync;
    modal.classList.remove('is-blocking-sync');
  }
  const cBtn = document.getElementById('close');
  if (cBtn) cBtn.disabled = Boolean(locked);
}

function renderBlockingSkillSyncModalHtml(st) {
  const phase = st?.phase || 'scanning';
  const mig = st?.migration || null;
  const res = st?.result || null;
  const sources = Array.isArray(mig?.sources) ? mig.sources : [];
  const pillsHtml = sources.length
    ? `<div class="sk-bsync-pills">` + sources.slice(0, 6).map(s => {
        const cnt = Number(s.total || 0);
        return `<span class="sk-mig-pill">${esc(s.label)} · ${cnt}</span>`;
      }).join('') + (sources.length > 6 ? `<span class="sk-mig-pill">+${sources.length - 6}</span>` : '') + `</div>`
    : '';

  if (phase === 'scanning' || phase === 'syncing') {
    const isSync = phase === 'syncing';
    const cnt = Number(mig?.migratable_count || 0);
    return `<div id="skillBlockingSyncRoot" class="sk-bsync-box is-busy" role="status" aria-live="polite">` +
      `<div class="sk-bsync-head">` +
        `<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>` +
        `<strong>${isSync ? `正在同步 ${cnt} 个本机 Skills…` : '正在扫描本机 Skill 目录…'}</strong>` +
      `</div>` +
      `<div class="sk-bsync-track"><div class="sk-bsync-fill ${isSync ? 'is-step-2' : 'is-step-1'}"></div></div>` +
      `<p class="sk-bsync-sub">${isSync
        ? '正在通过无损软链汇总至 ~/.agents/skills 并分发给已启用 CLI，请稍候…'
        : '检索 ~/.claude · ~/.codex · ~/.cursor · ~/.hermes · ~/.openclaw 等全局目录…'}</p>` +
      pillsHtml +
    `</div>`;
  }

  if (phase === 'error') {
    return `<div id="skillBlockingSyncRoot" class="sk-bsync-box is-error">` +
      `<div class="sk-bsync-head"><strong>同步未完成</strong></div>` +
      `<p class="sk-bsync-sub">${esc(st?.error || '扫描或同步本机 Skills 失败')}</p>` +
      `<div class="modal-actions">` +
        `<button type="button" class="btn-ghost" data-close-modal="1">${skillsUiText('关闭')}</button>` +
        `<button type="button" class="primary" data-cmd="skillblocksynclocal">${skillsUiText('重试')}</button>` +
      `</div>` +
    `</div>`;
  }

  const totalDiscovered = sources.reduce((acc, s) => acc + Number(s?.total || 0), 0);
  const migCnt = Number(mig?.migratable_count || 0);
  const imported = Number(res?.imported_count || 0);
  const linked = Number(res?.linked_count || 0);
  const changed = imported + linked;
  let titleTxt = '本机 Skills 已全部同步就绪';
  let subTxt = `共核验 ${totalDiscovered || Number(res?.already_synced || 0)} 个全局 Skills，各 CLI 软链均已对齐。`;
  if (st?.isSim) {
    titleTxt = migCnt > 0 ? `扫描完成：发现 ${migCnt} 个可同步 Skills` : `扫描完成：共 ${totalDiscovered} 个本机 Skills 已对齐`;
    subTxt = '当前为新用户预览模式（未写入真实目录），退出预览后点击即可一键完成软链同步。';
  } else if (changed > 0) {
    titleTxt = `已完成本机 Skills 同步`;
    const parts = [];
    if (imported > 0) parts.push(`新增导入 ${imported} 项`);
    if (linked > 0) parts.push(`建立跨 CLI 软链 ${linked} 条`);
    subTxt = parts.join(' · ') + '（原目录文件保留不动）。';
  }

  return `<div id="skillBlockingSyncRoot" class="sk-bsync-box is-done">` +
    `<div class="sk-bsync-head">` +
      `<span class="sk-bsync-ok-dot" aria-hidden="true">✓</span>` +
      `<strong>${esc(titleTxt)}</strong>` +
    `</div>` +
    `<div class="sk-bsync-track"><div class="sk-bsync-fill is-done"></div></div>` +
    `<p class="sk-bsync-sub">${esc(subTxt)}</p>` +
    pillsHtml +
    `<div class="modal-actions"><button type="button" class="primary" data-close-modal="1" autofocus>${skillsUiText('完成')}</button></div>` +
  `</div>`;
}

async function runBlockingSkillSyncModal(opts = {}) {
  if (skillsState.migrateBusy) return null;
  const isSim = Boolean(opts?.isSim);
  skillsState.migrateBusy = true;
  const st = { phase: 'scanning', isSim, migration: null, result: null, error: '' };
  show('一键同步本机 Skill', renderBlockingSkillSyncModalHtml(st), { compact: true });
  _setSkillSyncModalLock(true);

  const updateModalDom = () => {
    const root = document.getElementById('skillBlockingSyncRoot');
    if (root) root.outerHTML = renderBlockingSkillSyncModalHtml(st);
  };

  try {
    const [mig] = await Promise.all([
      api('/api/skills/migration'),
      new Promise(r => setTimeout(r, 380)),
    ]);
    st.migration = mig || { sources: [], migratable_count: 0 };
    skillsState.migration = st.migration;
    const pendingCnt = Number(st.migration.migratable_count || 0);

    if (!isSim && pendingCnt > 0) {
      st.phase = 'syncing';
      updateModalDom();
      const [res] = await Promise.all([
        api('/api/skills/migrate', {}),
        new Promise(r => setTimeout(r, 280)),
      ]);
      st.result = res || {};
      if (res?.migration) skillsState.migration = res.migration;
      await loadSkills(true);
    }

    st.phase = 'done';
    _setSkillSyncModalLock(false);
    updateModalDom();
    document.querySelector('#skillBlockingSyncRoot [data-close-modal="1"]')?.focus({ preventScroll: true });

    const totalSourcesCnt = (Array.isArray(st.migration?.sources) ? st.migration.sources : [])
      .reduce((acc, s) => acc + Number(s?.total || 0), 0);
    return {
      migration: skillsState.migration,
      result: st.result,
      syncedCount: totalSourcesCnt || Number(st.result?.imported_count || 0) + Number(st.result?.already_synced || 0),
      pendingBefore: pendingCnt,
    };
  } catch (err) {
    st.phase = 'error';
    st.error = String(err?.message || '同步本机 Skills 失败');
    _setSkillSyncModalLock(false);
    updateModalDom();
    return null;
  } finally {
    skillsState.migrateBusy = false;
    if (typeof render === 'function') render();
  }
}

async function runQuickSkillMigrate() {
  return runBlockingSkillSyncModal({ isSim: false });
}

async function toggleSkillEnabled(skillId) {
  const item = (skillsState.items || []).find(x => x.id === skillId);
  if (!item) return;
  const next = !item.enabled;
  item.enabled = next;
  if (isSkillsViewActive()) {
    const row = document.querySelector(`.sk-row[data-skill-id="${CSS.escape(skillId)}"]`);
    const sw = row?.querySelector('.ap-switch');
    if (row) row.classList.toggle('is-disabled', !next);
    if (sw) {
      sw.classList.toggle('is-on', next);
      sw.setAttribute('aria-checked', String(next));
      sw.setAttribute('aria-label', `${next ? skillsUiText('停用') : skillsUiText('启用')} ${item.slug}`);
    }
  }
  try {
    await api('/api/skills/toggle', { id: skillId, enabled: next });
    toast(next ? `已启用 ${item.slug}` : `已停用 ${item.slug}`);
    if (skillsState.summary) {
      skillsState.summary.enabled = (skillsState.items || []).filter(x => x.enabled).length;
    }
    if (typeof window.refreshOpenSlashPopover === 'function') {
      window.refreshOpenSlashPopover();
    }
  } catch (err) {
    item.enabled = !next;
    if (isSkillsViewActive()) {
      const reg = document.getElementById('skillsListRegion');
      if (reg) reg.innerHTML = renderSkillsListHtml();
    }
    toast(err?.message || '切换 Skill 状态失败');
  }
}

async function syncSingleSkillAgent(compoundKey, action) {
  const parts = String(compoundKey || '').split('|');
  const agent = parts.pop() || '';
  const skillId = parts.join('|');
  if (!skillId || !agent) return;
  try {
    const res = await api('/api/skills/sync', { id: skillId, targets: [agent], action });
    if (res?.conflicts?.length) {
      toast(res.conflicts[0].reason || '目标目录存在独立实体，已跳过');
    } else if (action === 'unsync') {
      toast(`已断开 ${SKILL_AGENT_META[agent]?.short || agent} 软链`);
    } else {
      toast(`已软链同步到 ${SKILL_AGENT_META[agent]?.short || agent}`);
    }
    if (res?.detail) {
      skillsState.detail = res.detail;
      if (modal.open) {
        $('#modalBody').innerHTML = renderSkillDetailModalHtml(res.detail) + '<div class="feedback error" role="alert"></div>';
      }
    }
    await loadSkills(true);
  } catch (err) {
    toast(err?.message || '同步操作失败');
  }
}

async function deleteSkillById(skillId) {
  const target = (skillsState.items || []).find(x => x.id === skillId);
  try {
    await api('/api/skills/delete', { id: skillId });
    skillsState.deleteConfirmId = '';
    skillsState.detail = null;
    if (target) {
      skillsState.recent = (skillsState.recent || []).filter(r => r.id !== skillId && r.slug !== String(target.slug || '').toLowerCase());
      _writeStoredRecentSkills(skillsState.recent);
    }
    close();
    toast('已删除 Skill 及关联软链');
    await loadSkills(true);
  } catch (err) {
    toast(err?.message || '删除 Skill 失败');
  }
}

async function handleSkillsFormSubmit(f) {
  if (f.id === 'skillcreateform') {
    const fd = new FormData(f);
    const targets = fd.getAll('targets').map(x => String(x));
    const scopeVal = String(fd.get('scope') || 'global');
    const payload = {
      scope: scopeVal.startsWith('line:') ? 'project' : 'global',
      line: scopeVal.startsWith('line:') ? scopeVal.slice(5) : '',
      slug: String(fd.get('slug') || '').trim(),
      name: String(fd.get('name') || '').trim(),
      description: String(fd.get('description') || '').trim(),
      body: String(fd.get('body') || ''),
      targets,
    };
    await api('/api/skills/create', payload);
    close();
    toast('✓ Skill 已创建并同步软链');
    await loadSkills(true);
    return true;
  }
  if (f.id === 'skilleditform') {
    const skillId = f.dataset.skillId || '';
    const fd = new FormData(f);
    const detail = await api('/api/skills/update', {
      id: skillId,
      content: String(fd.get('content') || ''),
    });
    skillsState.detail = detail;
    if (modal.open) {
      $('#modalBody').innerHTML = renderSkillDetailModalHtml(detail) + '<div class="feedback error" role="alert"></div>';
    }
    toast('✓ SKILL.md 已保存');
    await loadSkills(true);
    return true;
  }
  if (f.id === 'skillbatchsyncform') {
    const fd = new FormData(f);
    const targets = fd.getAll('targets').map(x => String(x));
    const res = await api('/api/skills/sync-all', {
      scope: String(fd.get('scope') || 'global'),
      targets,
      only_enabled: Boolean(f.elements.only_enabled?.checked),
    });
    close();
    const msg = `已创建 ${res.created || 0} 条软链 · 已同步 ${res.already_synced || 0} 条` +
      (res.conflict_count ? ` · 跳过冲突 ${res.conflict_count} 条` : '');
    toast(msg);
    await loadSkills(true);
    return true;
  }
  if (f.id === 'skillmigrateform') {
    const fd = new FormData(f);
    const sources = fd.getAll('sources').map(x => String(x));
    const targets = fd.getAll('targets').map(x => String(x));
    const res = await api('/api/skills/migrate', { sources, targets });
    close();
    skillsState.migration = res?.migration || skillsState.migration;
    toast(`✓ 已迁移导入 ${res.imported_count || 0} 个 Skills · 建立 ${res.linked_count || 0} 条共享软链`);
    await loadSkills(true);
    return true;
  }
  return false;
}
