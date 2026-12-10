'use strict';

const SKILL_AGENT_ORDER = ['agents', 'codex', 'claude', 'antigravity'];
const RECENT_SKILLS_STORAGE_KEY = 'apliot.recentSkills.v1';
const SKILL_BUILTIN_NAMES = new Set(['plan', 'goal', 'schedule', 'ask', 'review', 'compact', 'stop']);
const SKILL_AGENT_META = {
  agents: { short: 'Agents', label: '通用 (.agents)' },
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
    }
    if (typeof window.refreshOpenSlashPopover === 'function') {
      window.refreshOpenSlashPopover();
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
        `<button type="button" role="switch" aria-checked="${Boolean(it.enabled)}" aria-label="${it.enabled ? '停用' : '启用'} ${esc(it.slug)}" class="ap-switch ${it.enabled ? 'is-on' : ''}" data-cmd="skilltoggle" data-key="${esc(it.id)}"><span class="ap-switch-thumb" aria-hidden="true"></span></button>` +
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
    return `<div class="sk-state-card is-error"><span>${esc(skillsState.error)}</span>${button('重试', 'skillrefresh', '', 'btn-sm')}</div>`;
  }
  const filtered = filteredSkills();
  if (!filtered.length) {
    const hasFilter = skillsState.scope !== 'all' || skillsState.agent !== 'all' || Boolean(skillsState.query.trim());
    return empty(
      hasFilter ? '没有匹配的 Skill' : '暂未发现任何 Skill',
      hasFilter ? '尝试更换搜索关键词、作用域或 Agent 筛选条件。' : '点击右上角「＋ 新建 Skill」创建一个跨 Agent 软链同步的 Skill。',
      hasFilter ? button('重置筛选', 'skillresetfilter', '', 'btn-sm') : button('＋ 新建 Skill', 'skillnew', '', 'primary btn-sm')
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
  return button('刷新', 'skillrefresh', '', 'btn-sm') +
    button('一键软链同步', 'skillsyncall', '', 'btn-sm') +
    button('＋ 新建 Skill', 'skillnew', '', 'primary btn-sm');
}

function renderSkillsPanelHtml(opts = {}) {
  const embedded = Boolean(opts?.embedded);
  if (!skillsState.loaded && !skillsState.loading) {
    setTimeout(() => { loadSkills(false); }, 0);
  }
  const sum = skillsState.summary || {};
  const counts = sum.agent_counts || {};
  const scopeOptions = [
    { value: 'all', label: `全部范围 (${sum.total || 0})`, selected: skillsState.scope === 'all' },
    { value: 'global', label: `全局 User (${sum.global_count || 0})`, selected: skillsState.scope === 'global' },
    ...(skillsState.projects || []).map(p => ({
      value: `line:${p.line}`,
      label: `项目 · ${p.line_name}`,
      selected: skillsState.scope === `line:${p.line}`,
    })),
  ];

  const agentTabs = [
    ['all', '全部', sum.total || 0],
    ['codex', 'Codex', counts.codex || 0],
    ['claude', 'Claude', counts.claude || 0],
    ['antigravity', 'Antigravity', counts.antigravity || 0],
    ['agents', '通用 (.agents)', counts.agents || 0],
    ...(counts.project ? [['project', '项目内', counts.project]] : []),
  ];

  return `<div class="${embedded ? 'sk-page is-embedded' : 'page-pad sk-page has-ctx-dock'}">` +
    `<section class="sk-toolbar">` +
      `<div class="sk-toolbar-top">` +
        `<div class="sk-search-wrap">` +
          `${ICONS.search}` +
          `<input id="skillsSearchInput" type="search" value="${esc(skillsState.query)}" placeholder="搜索 Skill 名称、标识或说明…" autocomplete="off">` +
        `</div>` +
        `<div class="sk-scope-wrap">` +
          richPicker({
            id: 'apSel_skillScope',
            name: 'skill_scope',
            title: '作用域筛选',
            ariaLabel: '作用域筛选',
            layout: 'compact',
            extraClass: 'sk-scope-picker',
            btnClass: 'ap-form-picker-btn',
            options: scopeOptions,
          }) +
        `</div>` +
      `</div>` +
      `<div class="sk-agent-tabs" role="tablist" aria-label="按 Agent 筛选">` +
        agentTabs.map(([k, lbl, cnt]) =>
          `<button type="button" role="tab" aria-selected="${skillsState.agent === k}" class="sk-agent-pill ${skillsState.agent === k ? 'is-active' : ''}" data-cmd="skillfilteragent" data-key="${esc(k)}"><span>${esc(lbl)}</span><small>${cnt}</small></button>`
        ).join('') +
      `</div>` +
    `</section>` +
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
    `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">取消</button><button type="submit" class="primary">创建并同步</button></div>` +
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
    ? `<div class="sk-delete-confirm"><span>确认永久删除主目录及所有软链？</span>${button('取消', 'skilldeletecancel', d.id, 'btn-sm subtle')}${button('确认删除', 'skilldeleteconfirm', d.id, 'btn-sm btn-danger-ghost')}</div>`
    : button('删除 Skill', 'skilldelete', d.id, 'btn-sm btn-danger-ghost');

  return `<div class="sk-detail-modal">` +
    `<div class="sk-detail-meta">` +
      `<div class="sk-detail-tags">` +
        `<span class="chip">${esc(d.scope === 'global' ? '全局 (User)' : ('项目 · ' + (d.line_name || d.line)))}</span>` +
        `<span class="chip">${d.enabled ? '已启用' : '已停用'}</span>` +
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
        `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">关闭</button><button type="submit" class="primary" ${d.broken ? 'disabled' : ''}>保存修改</button></div>` +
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
    `<div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">取消</button><button type="submit" class="primary">开始软链同步</button></div>` +
  `</form>`;
  show('一键软链同步', html, { compact: true });
  if (typeof syncAllApPickers === 'function') syncAllApPickers(modal);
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
      sw.setAttribute('aria-label', `${next ? '停用' : '启用'} ${item.slug}`);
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
  return false;
}
