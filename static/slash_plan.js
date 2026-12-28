/* Unified Slash Commands, Plan Confirmation Form, and Goals 2.0 */
(function () {
  'use strict';
function planUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

  const AP_SLASH_COMMANDS = [
    { name: 'queue', label: '/queue', argHint: '<后续指令>', desc: '加入运行队列，待当前回合完成后自动接续执行', badge: '排队', icon: 'clock', keywords: '排队 队列 等待 接续 queue' },
    { name: 'steer', label: '/steer', argHint: '<插话要求>', desc: '立即插话并调整当前任务方向（不排队等待）', badge: '立即插话', icon: 'bolt', keywords: '插话 转向 立即 打断 steer' },
    { name: 'plan', label: '/plan', argHint: '<任务需求>', desc: '只读梳理步骤并弹出方案确认卡片，批准后再动手', badge: '方案规划', icon: 'list', keywords: '规划 方案 只读 计划' },
    { name: 'goal', label: '/goal', argHint: '<一句话目标>', desc: '生成成功标准与里程碑，批准后全自动推进', badge: '目标模式', icon: 'target', keywords: '目标 里程碑 全自动' },
    { name: 'schedule', label: '/schedule', argHint: '<周期与事项>', desc: '创建一次或周期性定时任务', badge: planUiText('定时'), icon: 'calendarCheck', keywords: '定时 周期 调度 cron' },
    { name: 'ask', label: '/ask', argHint: '<问题>', desc: '只读快速问答或调研分析，不改代码', badge: planUiText('只读'), icon: 'chat', keywords: '问答 咨询 分析 只读' },
    { name: 'review', label: '/review', argHint: '[核查重点]', desc: '独立视角核查当前任务或交付物', badge: '验收', icon: 'eye', keywords: '核查 验收 评审 检查' },
    { name: 'compact', label: '/compact', argHint: '', desc: '压缩当前会话上下文，保留关键结论与待办', badge: planUiText('会话'), icon: 'archive', keywords: '压缩 上下文 整理' },
    { name: 'stop', label: '/stop', argHint: '', desc: '立即停止当前运行中的任务', badge: '控制', icon: 'stop', keywords: '停止 中止 取消' },
  ];

  const _BUILTIN_CMD_SET = new Set(AP_SLASH_COMMANDS.map(c => c.name));
  const _planDraftStore = new Map();
  let _slashActiveInput = null;
  let _slashActiveInputId = '';
  let _slashToken = null;
  let _slashMatches = [];
  let _slashHiIdx = 0;
  let _slashRafId = 0;
  let _slashResizeBound = false;
  let _slashLastPointer = { x: -1, y: -1 };
  let _goalFilter = 'all';
  let _goalMenuCleanup = null;

  function _esc(s) {
    return typeof esc === 'function'
      ? esc(s)
      : String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function _ico(name) {
    return (typeof ICONS !== 'undefined' && ICONS[name]) ? ICONS[name] : '';
  }

  function _defaultLine() {
    if (typeof activeOmniLine === 'function' && page === 'office') return activeOmniLine();
    if (typeof line !== 'undefined' && line) return line;
    if (typeof defaultFallbackLine === 'function') return defaultFallbackLine();
    return (typeof data !== 'undefined' && data?.lines?.[0]?.id) || 'personal';
  }

  function _lineForInput(el) {
    if (!el) return _defaultLine();
    const id = el.id || '';
    const form = el.closest?.('form');
    if (id === 'todoDispatchInput') {
      return form?.querySelector?.('[name="line"]')?.value || _defaultLine();
    }
    if (id === 'ceoDispatchInput') {
      return form?.querySelector?.('[name="line"]')?.value || _defaultLine();
    }
    if (id === 'agentInput') {
      if (typeof activeThread !== 'undefined' && activeThread?.line) return String(activeThread.line);
      return _defaultLine();
    }
    if (id === 'sessionFollowupInput') {
      return form?.dataset?.originLine || _defaultLine();
    }
    if (id === 'officeBriefingReplyInput') {
      return form?.dataset?.taskLine || _defaultLine();
    }
    if (id === 'officeComposerInput') {
      const tid = form?.dataset?.taskId || '';
      const taskObj = tid ? (data?.tasks || []).find(t => t.id === tid) : null;
      return taskObj?.line || _defaultLine();
    }
    if (id === 'mcComposeInput') {
      if (typeof mobileCodexState !== 'undefined' && mobileCodexState?.compose?.line) {
        return String(mobileCodexState.compose.line);
      }
      return _defaultLine();
    }
    return _defaultLine();
  }

  function _slashTokenAtCursor(el) {
    if (!el || typeof el.value !== 'string') return null;
    const val = el.value;
    const pos = typeof el.selectionStart === 'number' ? el.selectionStart : val.length;
    const before = val.slice(0, pos);
    const m = before.match(/(?:^|[\s(（\[【])\/([^\s\/]*)$/);
    if (!m) return null;
    const slashStart = pos - m[1].length - 1;
    const prefix = val.slice(0, slashStart);
    return {
      query: m[1].toLowerCase(),
      start: slashStart,
      end: pos,
      atStart: prefix.trim() === '',
    };
  }

  function _resolveActiveSlashInput() {
    if (_slashActiveInput && _slashActiveInput.isConnected) return _slashActiveInput;
    if (_slashActiveInputId && typeof document !== 'undefined') {
      const el = document.getElementById(_slashActiveInputId);
      if (el && el.isConnected) {
        _slashActiveInput = el;
        return el;
      }
    }
    return null;
  }

  function isSlashPopoverOpen() {
    return Boolean(typeof document !== 'undefined' && document.getElementById('apSlashPopover'));
  }

  function isSlashMenuSelectable() {
    return isSlashPopoverOpen() && _slashMatches.length > 0;
  }

  function _stopSlashTracking() {
    if (_slashRafId && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(_slashRafId);
      _slashRafId = 0;
    }
    if (_slashResizeBound && typeof window !== 'undefined') {
      window.removeEventListener('resize', _repositionActiveSlashPopover);
      _slashResizeBound = false;
    }
  }

  function closeSlashPopover() {
    _stopSlashTracking();
    if (typeof document === 'undefined') return;
    const pop = document.getElementById('apSlashPopover');
    if (pop) pop.remove();
    _slashActiveInput = null;
    _slashActiveInputId = '';
    _slashToken = null;
    _slashMatches = [];
    _slashHiIdx = 0;
  }

  function _positionSlashPopover(pop, anchorEl) {
    if (!pop || !anchorEl || !anchorEl.isConnected) return;
    const card = anchorEl.closest('form, .composer-shell, .mc-compose-card, .briefing-composer-card, .session-composer-box, .todo-composer-card, .ceo-dispatch-box') || anchorEl;
    const rect = card.getBoundingClientRect();
    if (!rect.width && !rect.height) return;
    const vw = window.innerWidth || 1024;
    const vh = window.innerHeight || 768;
    const isMob = vw <= 560;
    const width = Math.max(Math.min(280, vw - 24), Math.min(Math.round(rect.width), vw - 24));
    pop.style.width = `${Math.round(width)}px`;
    const left = Math.max(12, Math.min(Math.round(rect.left), vw - width - 12));
    pop.style.left = `${left}px`;
    const capH = isMob ? 280 : 360;
    const spaceAbove = rect.top - 12;
    const spaceBelow = vh - rect.bottom - 12;
    const openAbove = spaceAbove >= 160 || spaceAbove >= spaceBelow;
    const maxH = Math.max(120, Math.min(capH, openAbove ? spaceAbove : spaceBelow));
    pop.style.maxHeight = `${Math.round(maxH)}px`;
    if (openAbove) {
      const finalH = Math.min(pop.scrollHeight || maxH, maxH);
      pop.style.top = `${Math.max(12, Math.round(rect.top - finalH - 8))}px`;
    } else {
      pop.style.top = `${Math.round(rect.bottom + 8)}px`;
    }
  }

  function _repositionActiveSlashPopover() {
    const pop = typeof document !== 'undefined' ? document.getElementById('apSlashPopover') : null;
    const el = _resolveActiveSlashInput();
    if (!pop || !el) return;
    _positionSlashPopover(pop, el);
  }

  function _startSlashTracking(pop, anchorEl) {
    _stopSlashTracking();
    if (typeof window !== 'undefined' && !_slashResizeBound) {
      window.addEventListener('resize', _repositionActiveSlashPopover);
      _slashResizeBound = true;
    }
    if (typeof requestAnimationFrame !== 'function') return;
    let frames = 0;
    const tick = () => {
      frames += 1;
      if (!pop.isConnected || !anchorEl.isConnected) {
        _slashRafId = 0;
        return;
      }
      _positionSlashPopover(pop, anchorEl);
      if (frames < 10) {
        _slashRafId = requestAnimationFrame(tick);
      } else {
        _slashRafId = 0;
      }
    };
    _slashRafId = requestAnimationFrame(tick);
  }

  function _eligibleSkillsForLine(lineId) {
    const rawItems = (typeof skillsState !== 'undefined' && Array.isArray(skillsState.items)) ? skillsState.items : [];
    const cleanLine = String(lineId || '').trim();
    const bySlug = new Map();
    for (const it of rawItems) {
      if (!it || it.enabled === false || it.broken) continue;
      const slug = String(it.slug || '').trim().toLowerCase();
      if (!slug || _BUILTIN_CMD_SET.has(slug)) continue;
      const isGlobal = it.scope === 'global';
      const isLineMatch = it.scope === 'project' && (!cleanLine || it.line === cleanLine);
      if (!isGlobal && !isLineMatch) continue;
      const prev = bySlug.get(slug);
      if (!prev || (prev.scope === 'global' && it.scope === 'project')) {
        bySlug.set(slug, it);
      }
    }
    return [...bySlug.values()];
  }

  function _scoreMode(c, q) {
    if (!q) return 100;
    const name = c.name.toLowerCase();
    const desc = (c.desc || '').toLowerCase();
    const badge = (c.badge || '').toLowerCase();
    const kw = (c.keywords || '').toLowerCase();
    if (name === q) return 0;
    if (name.startsWith(q)) return 1;
    if (name.includes(q)) return 2;
    if (badge.includes(q) || kw.includes(q) || desc.includes(q)) return 3;
    return -1;
  }

  function _scoreSkill(it, q) {
    if (!q) return 100;
    const slug = String(it.slug || '').toLowerCase();
    const normSlug = slug.replace(/[-_]+/g, '');
    const normQ = q.replace(/[-_]+/g, '');
    const name = String(it.name || '').toLowerCase();
    const desc = String(it.description || '').toLowerCase();
    const lineName = String(it.line_name || '').toLowerCase();
    if (slug === q) return 0;
    if (slug.startsWith(q)) return 1;
    if (normQ && normSlug.startsWith(normQ)) return 2;
    if (slug.includes(q) || name.startsWith(q) || name.includes(q)) return 3;
    if (desc.includes(q) || lineName.includes(q)) return 4;
    return -1;
  }

  function _skillToOption(it, sectionKey) {
    const slug = String(it.slug || '').trim();
    const displayName = String(it.name || '').trim();
    const hasAltTitle = displayName && displayName.toLowerCase() !== slug.toLowerCase();
    const rawDesc = String(it.description || '').replace(/\s+/g, ' ').trim();
    const desc = hasAltTitle && rawDesc ? `${displayName} · ${rawDesc}` : (rawDesc || displayName || '本地 Skill');
    const rightTag = it.scope === 'project' ? (it.line_name || planUiText('项目')) : '';
    return {
      kind: 'skill',
      section: sectionKey,
      cmd: slug,
      label: `/${slug}`,
      argHint: '',
      badge: rightTag,
      desc,
      icon: 'skills',
      skillId: it.id || '',
      scope: it.scope || 'global',
    };
  }

  function _buildSlashGroups(query, lineId, atStart) {
    const q = String(query || '').trim().toLowerCase();
    const groups = [];
    const flatItems = [];

    if (atStart) {
      const modeScored = AP_SLASH_COMMANDS
        .map((c, idx) => ({ c, idx, score: _scoreMode(c, q) }))
        .filter(x => x.score >= 0);
      if (q) modeScored.sort((a, b) => a.score - b.score || a.idx - b.idx);
      if (modeScored.length) {
        const items = modeScored.map(({ c }) => ({
          kind: 'mode',
          section: 'modes',
          cmd: c.name,
          label: c.label,
          argHint: c.argHint,
          badge: c.badge,
          desc: c.desc,
          icon: c.icon,
          skillId: '',
        }));
        groups.push({ key: 'modes', label: '内置模式', items });
        flatItems.push(...items);
      }
    }

    const eligible = _eligibleSkillsForLine(lineId);
    const byId = new Map();
    const bySlug = new Map();
    for (const it of eligible) {
      if (it.id) byId.set(it.id, it);
      bySlug.set(String(it.slug || '').toLowerCase(), it);
    }

    const recentList = (typeof skillsState !== 'undefined' && Array.isArray(skillsState.recent)) ? skillsState.recent : [];
    const recentSlugs = new Set();
    const recentMatched = [];
    recentList.forEach((entry, order) => {
      const slug = String(entry?.slug || '').toLowerCase();
      if (!slug || recentSlugs.has(slug)) return;
      const skill = (entry?.id && byId.get(entry.id)) || bySlug.get(slug);
      if (!skill) return;
      const score = _scoreSkill(skill, q);
      if (score < 0) return;
      recentSlugs.add(slug);
      recentMatched.push({ skill, score, order });
    });
    if (q) {
      recentMatched.sort((a, b) => (a.score <= 2 ? 0 : 1) - (b.score <= 2 ? 0 : 1) || a.order - b.order);
    }
    if (recentMatched.length) {
      const items = recentMatched.map(({ skill }) => _skillToOption(skill, 'recent'));
      groups.push({ key: 'recent', label: '最近使用', items });
      flatItems.push(...items);
    }

    const otherMatched = [];
    for (const it of eligible) {
      const slug = String(it.slug || '').toLowerCase();
      if (recentSlugs.has(slug)) continue;
      const score = _scoreSkill(it, q);
      if (score < 0) continue;
      otherMatched.push({ skill: it, score, slug });
    }
    if (q) {
      otherMatched.sort((a, b) => a.score - b.score || a.slug.localeCompare(b.slug));
    } else {
      otherMatched.sort((a, b) => (a.skill.scope === 'project' ? 0 : 1) - (b.skill.scope === 'project' ? 0 : 1) || a.slug.localeCompare(b.slug));
    }
    if (otherMatched.length) {
      const items = otherMatched.map(({ skill }) => _skillToOption(skill, 'skills'));
      groups.push({ key: 'skills', label: '全部 Skill', items });
      flatItems.push(...items);
    }

    return { groups, flatItems };
  }

  function _setSlashHighlight(nextIdx, scrollIntoView = false) {
    const pop = typeof document !== 'undefined' ? document.getElementById('apSlashPopover') : null;
    if (!pop || !_slashMatches.length) return;
    const total = _slashMatches.length;
    const idx = ((nextIdx % total) + total) % total;
    _slashHiIdx = idx;
    const prevBtn = pop.querySelector('.ap-slash-opt.is-highlighted');
    if (prevBtn) {
      prevBtn.classList.remove('is-highlighted');
      prevBtn.setAttribute('aria-selected', 'false');
    }
    const nextBtn = pop.querySelector(`.ap-slash-opt[data-slash-idx="${idx}"]`);
    if (nextBtn) {
      nextBtn.classList.add('is-highlighted');
      nextBtn.setAttribute('aria-selected', 'true');
      if (scrollIntoView) {
        try { nextBtn.scrollIntoView({ block: 'nearest' }); } catch {}
      }
    }
  }

  function _renderSlashPopover(inputEl, tokenInfo) {
    if (!inputEl || !tokenInfo) {
      closeSlashPopover();
      return;
    }
    if (typeof loadSkills === 'function' && typeof skillsState !== 'undefined' && !skillsState.loading) {
      const stale = !skillsState.loaded || (Date.now() - Number(skillsState.lastLoadedAt || 0) > 20000);
      if (stale) loadSkills(skillsState.loaded);
    }
    const lineId = _lineForInput(inputEl);
    const { groups, flatItems } = _buildSlashGroups(tokenInfo.query, lineId, tokenInfo.atStart);
    const isSkillsLoading = typeof skillsState !== 'undefined' && skillsState.loading && !skillsState.loaded;

    if (!flatItems.length && !isSkillsLoading) {
      closeSlashPopover();
      return;
    }

    _slashActiveInput = inputEl;
    _slashActiveInputId = inputEl.id || '';
    _slashToken = tokenInfo;
    _slashMatches = flatItems;
    if (_slashHiIdx >= flatItems.length) _slashHiIdx = 0;

    let pop = document.getElementById('apSlashPopover');
    if (!pop) {
      pop = document.createElement('div');
      pop.id = 'apSlashPopover';
      pop.setAttribute('role', 'listbox');
      pop.setAttribute('aria-label', '快捷模式与 Skill');
      const host = inputEl.closest('dialog') || (document.fullscreenElement && document.fullscreenElement.contains(inputEl) ? document.fullscreenElement : document.body);
      host.appendChild(pop);
    }
    const isDark = typeof isPickerDarkContext === 'function'
      ? isPickerDarkContext(inputEl)
      : (document.documentElement.dataset.theme === 'dark');
    pop.className = `ap-slash-popover ${isDark ? 'is-dark' : 'is-light'}`;

    const qHint = tokenInfo.query ? `筛选 “/${_esc(tokenInfo.query)}”` : '内置模式 · 最近 · 全部 Skill';
    let flatIdx = 0;
    const listHtml = groups.map(grp => {
      const rowsHtml = grp.items.map(it => {
        const idx = flatIdx++;
        const isHi = idx === _slashHiIdx;
        return `<button type="button" class="ap-slash-opt ${isHi ? 'is-highlighted' : ''}" role="option" aria-selected="${isHi ? 'true' : 'false'}" data-slash-idx="${idx}" data-slash-kind="${_esc(it.kind)}" data-slash-cmd="${_esc(it.cmd)}" data-skill-id="${_esc(it.skillId || '')}">` +
          `<span class="ap-slash-ico">${_ico(it.icon)}</span>` +
          `<span class="ap-slash-main">` +
            `<span class="ap-slash-title-row">` +
              `<strong class="mono">${_esc(it.label)}</strong>` +
              `${it.argHint ? `<span class="ap-slash-arg">${_esc(it.argHint)}</span>` : ''}` +
            `</span>` +
            `<span class="ap-slash-desc">${_esc(it.desc)}</span>` +
          `</span>` +
          `${it.badge ? `<span class="ap-slash-badge">${_esc(it.badge)}</span>` : ''}` +
        `</button>`;
      }).join('');
      return `<div class="ap-slash-group" data-slash-group="${_esc(grp.key)}">` +
        `<div class="ap-slash-sec"><span>${_esc(grp.label)}</span><span class="ap-slash-sec-cnt">${grp.items.length}</span></div>` +
        rowsHtml +
      `</div>`;
    }).join('');

    const loadingRow = isSkillsLoading
      ? `<div class="ap-slash-loading"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载本地 Skill 列表…</span></div>`
      : '';

    pop.innerHTML = `<div class="ap-slash-head"><span>${qHint}</span><span class="ap-slash-head-key">↑↓ · Enter</span></div>` +
      `<div class="ap-slash-list">${listHtml}${loadingRow}</div>`;
    _positionSlashPopover(pop, inputEl);
    _startSlashTracking(pop, inputEl);
  }

  function refreshOpenSlashPopover() {
    if (!isSlashPopoverOpen()) return;
    const el = _resolveActiveSlashInput();
    if (!el) {
      closeSlashPopover();
      return;
    }
    const token = _slashTokenAtCursor(el);
    if (!token) {
      closeSlashPopover();
      return;
    }
    _renderSlashPopover(el, token);
  }

  function _commitSlashSelection(item) {
    const el = _resolveActiveSlashInput();
    if (!el || !item || !item.cmd) {
      closeSlashPopover();
      return;
    }
    const token = _slashTokenAtCursor(el) || _slashToken;
    const val = String(el.value || '');
    const start = token ? token.start : 0;
    const end = token ? token.end : (typeof el.selectionStart === 'number' ? el.selectionStart : val.length);
    const before = val.slice(0, start);
    const after = val.slice(end).replace(/^[ \t]+/, '');
    const inserted = `/${item.cmd} `;
    const nextVal = before + inserted + after;
    const caretPos = before.length + inserted.length;
    el.value = nextVal;
    el.focus();
    try { el.setSelectionRange(caretPos, caretPos); } catch {}
    if (item.kind === 'skill' && typeof recordRecentSkillSelection === 'function') {
      recordRecentSkillSelection({ id: item.skillId || '', slug: item.cmd });
    }
    closeSlashPopover();
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function openSlashMenuFor(inputId) {
    const el = document.getElementById(inputId);
    if (!el) return;
    const cur = String(el.value || '');
    if (!cur.startsWith('/')) {
      el.value = '/' + cur.replace(/^\/+/, '');
      if (typeof syncKbMentionBackdrop === 'function') syncKbMentionBackdrop(el);
    }
    el.focus();
    try { el.setSelectionRange(1, 1); } catch {}
    _slashHiIdx = 0;
    const token = _slashTokenAtCursor(el) || { query: '', start: 0, end: 1, atStart: true };
    _renderSlashPopover(el, token);
  }

  function recordRecentSkillsFromText(rawText, lineId) {
    const text = String(rawText || '');
    if (!text.includes('/')) return;
    const re = /(?:^|[\s(（\[【])\/([A-Za-z0-9][A-Za-z0-9_-]{0,63})(?![A-Za-z0-9_\/-])/g;
    const slugs = [];
    const seen = new Set();
    let m;
    while ((m = re.exec(text)) !== null) {
      const slug = m[1].toLowerCase();
      if (!slug || _BUILTIN_CMD_SET.has(slug) || seen.has(slug)) continue;
      seen.add(slug);
      slugs.push(slug);
    }
    if (!slugs.length) return;
    const eligible = _eligibleSkillsForLine(lineId || _defaultLine());
    const bySlug = new Map(eligible.map(it => [String(it.slug || '').toLowerCase(), it]));
    const matched = [];
    for (const slug of slugs) {
      const found = bySlug.get(slug);
      if (found) matched.push({ id: found.id || '', slug });
      else if (typeof skillsState !== 'undefined' && !skillsState.loaded) matched.push({ id: '', slug });
    }
    if (matched.length && typeof recordRecentSkillSelection === 'function') {
      recordRecentSkillSelection(matched);
    }
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('focusin', e => {
      const t = e.target;
      if (!t?.matches?.('textarea[data-slash-input="1"]')) return;
      if (typeof loadSkills === 'function' && typeof skillsState !== 'undefined' && !skillsState.loading) {
        const stale = !skillsState.loaded || (Date.now() - Number(skillsState.lastLoadedAt || 0) > 20000);
        if (stale) loadSkills(skillsState.loaded);
      }
    });

    document.addEventListener('input', e => {
      const t = e.target;
      if (!t?.matches?.('textarea[data-slash-input="1"]')) return;
      const token = _slashTokenAtCursor(t);
      if (!token) {
        if (_slashActiveInput === t || (_slashActiveInputId && _slashActiveInputId === t.id)) closeSlashPopover();
        return;
      }
      _slashHiIdx = 0;
      _renderSlashPopover(t, token);
    });

    document.addEventListener('keydown', e => {
      if (!isSlashPopoverOpen()) return;
      const activeEl = _resolveActiveSlashInput();
      if (!activeEl || e.target !== activeEl) return;
      if (typeof window.isImeEnter === 'function' && window.isImeEnter(e)) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        closeSlashPopover();
        return;
      }
      if (!_slashMatches.length) return;
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        e.stopImmediatePropagation();
        _setSlashHighlight(_slashHiIdx + 1, true);
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        e.stopImmediatePropagation();
        _setSlashHighlight(_slashHiIdx - 1, true);
        return;
      }
      if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey)) {
        e.preventDefault();
        e.stopImmediatePropagation();
        const chosen = _slashMatches[_slashHiIdx] || _slashMatches[0];
        if (chosen) _commitSlashSelection(chosen);
      }
    }, true);

    document.addEventListener('pointermove', e => {
      const pop = document.getElementById('apSlashPopover');
      if (!pop || !pop.contains(e.target)) return;
      if (Math.abs(e.clientX - _slashLastPointer.x) < 2 && Math.abs(e.clientY - _slashLastPointer.y) < 2) return;
      _slashLastPointer = { x: e.clientX, y: e.clientY };
      const opt = e.target.closest?.('.ap-slash-opt[data-slash-idx]');
      if (!opt) return;
      const idx = Number(opt.dataset.slashIdx);
      if (Number.isInteger(idx) && idx !== _slashHiIdx) {
        _setSlashHighlight(idx, false);
      }
    });

    document.addEventListener('pointerdown', e => {
      const opt = e.target.closest?.('#apSlashPopover [data-slash-idx]');
      if (opt) {
        e.preventDefault();
        const idx = Number(opt.dataset.slashIdx);
        const item = Number.isInteger(idx) && _slashMatches[idx]
          ? _slashMatches[idx]
          : { kind: opt.dataset.slashKind || 'mode', cmd: opt.dataset.slashCmd || '', skillId: opt.dataset.skillId || '' };
        _commitSlashSelection(item);
        return;
      }
      const trig = e.target.closest?.('[data-slash-trigger]');
      if (trig) return;
      const activeEl = _resolveActiveSlashInput();
      if (isSlashPopoverOpen() && !e.target.closest?.('#apSlashPopover') && e.target !== activeEl) {
        closeSlashPopover();
      }
    });
  }

  function parseSlashInput(rawText) {
    const trimmed = String(rawText || '').trim();
    if (!trimmed.startsWith('/')) return null;
    const m = trimmed.match(/^\/([a-zA-Z_-]+)(?:(?:\s+|(?=[\u4e00-\u9fa5]))([\s\S]*))?$/);
    if (!m) return null;
    const cmd = m[1].toLowerCase();
    if (!AP_SLASH_COMMANDS.some(c => c.name === cmd)) return null;
    return { cmd, arg: String(m[2] || '').trim() };
  }

  function _clearComposerInput(ctx) {
    const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
    if (el) {
      el.value = '';
      if (typeof syncKbMentionBackdrop === 'function') syncKbMentionBackdrop(el);
      if (typeof syncComposerTextareaHeight === 'function') {
        syncComposerTextareaHeight(el, { keepScrollPinned: false });
      } else {
        el.style.height = '';
        el.style.overflowY = 'hidden';
      }
    }
    if (ctx?.taskId && typeof clearTaskComposerDraft === 'function') {
      clearTaskComposerDraft(ctx.taskId);
    }
    if (ctx?.inputId === 'agentInput') {
      const ds = String(el?.dataset?.draftScope || '').trim();
      if ((ds.startsWith('thread:') || ds.startsWith('bot:')) && typeof clearAgentScopeDraft === 'function') {
        clearAgentScopeDraft(ds);
        if (ds === 'bot:global' && typeof botState !== 'undefined') botState.draftInput = '';
      } else if (ds.startsWith('draft:') && typeof clearNewChatDraftText === 'function') {
        const dLine = ds.slice(6);
        clearNewChatDraftText(dLine === '__global__' ? '' : dLine);
        if (typeof activeThread !== 'undefined' && activeThread?.isDraft) activeThread.draftText = '';
      }
    }
    if (ctx?.source === 'officeOmni' && typeof officeState !== 'undefined') {
      officeState.omniDraft = '';
    } else if (ctx?.source === 'officeBriefing' && typeof officeState !== 'undefined') {
      officeState.briefingReplyDraft = '';
    } else if (ctx?.source === 'mobileCompose' && typeof mobileCodexState !== 'undefined' && mobileCodexState.compose) {
      mobileCodexState.compose.body = '';
    }
    closeSlashPopover();
  }

  function _switchComposerModeToPlan(ctx) {
    const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
    if (el) {
      el.value = '/plan ';
      if (typeof syncKbMentionBackdrop === 'function') syncKbMentionBackdrop(el);
      el.focus();
      el.setSelectionRange?.(el.value.length, el.value.length);
      if (typeof syncComposerTextareaHeight === 'function') {
        syncComposerTextareaHeight(el, { keepScrollPinned: false });
      }
    }
    if (typeof toast === 'function') toast('请输入任务需求，例如：/plan 重构审批流');
  }

  async function _dispatchTaskWithFeedback(payload, ctx, toastMsg) {
    const targetLine = payload.line || _defaultLine();
    if (typeof ensureAgentReadyForAction === 'function') {
      if (!ensureAgentReadyForAction('执行此指令前，请先开启至少 1 个本机 Agent')) return;
    }
    const onBotView = typeof page !== 'undefined' && (page === 'bot' || page === 'today') && typeof botState !== 'undefined';
    const slashOwnerBotId = onBotView ? (String(botState.activeBotId || 'master').trim() || 'master') : '';
    const submitted = await api('/api/candidate/run', {
      ...payload,
      line: targetLine,
      ...(slashOwnerBotId ? { owner_bot_id: slashOwnerBotId } : {}),
      target: '',
      request_id: crypto.randomUUID(),
    });
    _clearComposerInput(ctx);
    data = await api('/api/state');
    if (ctx?.source === 'officeOmni' || ctx?.source === 'officeBriefing') {
      if (typeof officeState !== 'undefined') {
        officeState.selected = { kind: 'task', id: submitted.id };
        officeState.briefingTaskId = submitted.id;
        officeState.taskDetail = null;
      }
      if (typeof render === 'function') render();
    } else if (typeof page !== 'undefined' && (page === 'bot' || page === 'today')) {
      if (typeof render === 'function') render();
      if (typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { keepSelection: true, quiet: true });
    } else if (typeof openSession === 'function') {
      await openSession('task', submitted.id, { traceReason: 'slashDispatch' });
    }
    if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
    toast(toastMsg);
  }

  async function dispatchSlashCommand(rawText, ctx = {}) {
    const targetLine = ctx.line || _defaultLine();
    recordRecentSkillsFromText(rawText, targetLine);
    const parsed = parseSlashInput(rawText);
    if (!parsed) return false;
    const { cmd, arg } = parsed;

    if (cmd === 'goal') {
      _clearComposerInput(ctx);
      if (typeof page !== 'undefined' && (page === 'bot' || page === 'today') && typeof botGoalsStartSlashGoal === 'function') {
        await botGoalsStartSlashGoal(arg, targetLine);
        return true;
      }
      if (arg) {
        await openGoalProposeFlow({ line: targetLine, intent: arg });
      } else {
        openGoalNewModal(targetLine);
      }
      return true;
    }

    if (cmd === 'schedule') {
      _clearComposerInput(ctx);
      const taskCtxId = ctx.taskId || ctx.followupTaskId || '';
      const threadCtxId = ctx.threadId || '';
      const sk = taskCtxId ? 'task' : (threadCtxId ? 'thread' : '');
      const sid = taskCtxId || threadCtxId || '';
      const stitle = ctx.sessionTitle || '';
      if (typeof openScheduleModal === 'function') {
        openScheduleModal({
          line: targetLine,
          sessionKind: sk,
          sessionId: sid,
          sessionTitle: stitle,
          preset: arg ? { title: arg.slice(0, 48), instructions: arg } : null,
        });
      }
      return true;
    }

    if (cmd === 'compact') {
      const kind = ctx.taskId ? 'task' : (ctx.followupTaskId ? 'task' : (ctx.threadId ? 'thread' : ''));
      const id = ctx.taskId || ctx.followupTaskId || ctx.threadId || '';
      if (!kind || !id) {
        toast('请在任务会话或对话中运行 /compact');
        return true;
      }
      _clearComposerInput(ctx);
      try {
        const res = await api('/api/session/compact', { kind, id });
        data = await api('/api/state');
        if (kind === 'thread' && res.thread && typeof activeThread !== 'undefined') {
          activeThread = res.thread;
        } else if (kind === 'task') {
          const fresh = await api('/api/task/' + id);
          if (typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === id) sessionTaskDetail = fresh;
          if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === id) officeState.taskDetail = fresh;
        }
        if (typeof render === 'function') render();
        toast('已压缩当前会话上下文');
      } catch (err) {
        toast(err?.message || '压缩上下文失败');
      }
      return true;
    }

    if (cmd === 'queue') {
      const qAttIds = Array.isArray(ctx.attachments) ? ctx.attachments.map(a => a?.id).filter(Boolean) : [];
      if (!arg && !qAttIds.length) {
        toast('请在 /queue 后输入要排队接续的指令');
        const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
        if (el) el.focus();
        return true;
      }
      const onBotPage = typeof page !== 'undefined' && (page === 'bot' || page === 'today');
      const botPinnedTid = (onBotPage && typeof botState !== 'undefined' && botState.rightMode === 'chat')
        ? String(botState.followupTaskId || '').trim()
        : '';
      const qTid = ctx.taskId
        || botPinnedTid
        || (ctx.noFallbackScan ? '' : (typeof activeStopTargetForOmni === 'function' ? activeStopTargetForOmni()?.id : ''))
        || (ctx.noFallbackScan ? '' : (data?.tasks || []).find(t => t.line === targetLine && ['running', 'queued', 'publishing', 'remote'].includes(t.status))?.id)
        || '';
      const qTask = qTid ? (data?.tasks || []).find(t => t.id === qTid) : null;
      if (qTid && qTask && ['running', 'queued', 'publishing', 'remote'].includes(qTask.status)) {
        try {
          const qScope = ctx.ctxScope
            || (ctx.source === 'officeBriefing' ? 'briefing'
              : (ctx.source === 'sessionSupplement' ? 'supplement'
                : (ctx.source === 'sessionFollowup' ? 'followup' : 'agent')));
          const qScopeKey = ctx.scopeKey
            || (qScope === 'agent'
              ? String(document.getElementById('agentInput')?.dataset?.draftScope || '')
              : qTid);
          const qText = typeof appendComposerCtxToText === 'function' ? appendComposerCtxToText(arg, qScope, qScopeKey) : arg;
          const snapshot=captureSubmission(qTid,qScope,qScopeKey);
          await api('/api/task/queue/add', { id: qTid, text: qText, ...(qAttIds.length ? { attachment_ids: qAttIds } : {}) });
          _apQueueCollapsedTasks.delete(qTid);
          if(snapshot.commit()&&typeof ctx.onSuccess==='function')ctx.onSuccess();
          if(snapshot.peer!==composerPeer())return true;
          const refreshed=await Promise.all([api('/api/state'),api('/api/task/'+qTid)]).catch(()=>null);
          if(snapshot.peer!==composerPeer())return true;
          if(!refreshed){toast('已加入排队，详情刷新失败，请刷新查看');return true;}
          const [state,fresh]=refreshed;
          data=state;
          if (typeof sessionTaskDetail !== 'undefined' && (sessionTarget?.id === qTid || sessionTaskDetail?.id === qTid || (typeof getBotEmbeddedTaskId === 'function' && getBotEmbeddedTaskId() === qTid))) sessionTaskDetail = fresh;
          if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === qTid) officeState.taskDetail = fresh;
          if (typeof editingTask !== 'undefined' && editingTask?.id === qTid) editingTask = fresh;
          if ((typeof page !== 'undefined' && (page === 'bot' || page === 'today')) && typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { keepSelection: true, quiet: true });
          if (typeof render === 'function') render();
          toast('已加入排队，当前回合结束后自动接续');
        } catch (err) {
          toast(err?.message || '加入排队失败');
        }
        return true;
      }
      toast('当前任务未在运行中，请直接发送或切换至运行中会话使用 /queue');
      return true;
    }

    if (cmd === 'steer') {
      const sAtts = Array.isArray(ctx.attachments) ? ctx.attachments : [];
      if (!arg && !sAtts.length) {
        toast('请在 /steer 后输入要立即插话的内容');
        const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
        if (el) el.focus();
        return true;
      }
      const onBotPage = typeof page !== 'undefined' && (page === 'bot' || page === 'today');
      const botPinnedTid = (onBotPage && typeof botState !== 'undefined' && botState.rightMode === 'chat')
        ? String(botState.followupTaskId || '').trim()
        : '';
      const sTid = ctx.taskId
        || botPinnedTid
        || (ctx.noFallbackScan ? '' : (typeof activeStopTargetForOmni === 'function' ? activeStopTargetForOmni()?.id : ''))
        || (ctx.noFallbackScan ? '' : (data?.tasks || []).find(t => t.line === targetLine && ['running', 'queued', 'remote', 'paused', 'blocked', 'waiting'].includes(t.status))?.id)
        || '';
      if (sTid && typeof submitOfficeSupplement === 'function') {
        const sScope = ctx.ctxScope
          || (ctx.source === 'officeBriefing' ? 'briefing'
            : (ctx.source === 'sessionSupplement' ? 'supplement'
              : (ctx.source === 'sessionFollowup' ? 'followup' : 'agent')));
        const sScopeKey = ctx.scopeKey
          || (sScope === 'agent'
            ? String(document.getElementById('agentInput')?.dataset?.draftScope || '')
            : sTid);
        try {
          const r = await submitOfficeSupplement(sTid, arg, {
            attachments: sAtts,
            ctxScope: sScope,
            ctxScopeKey: sScopeKey,
          });
          if (!r?.ok) return true;
        } catch (err) {
          toast(err?.message || '立即插话失败');
        }
        return true;
      }
      toast('当前没有可插话的进行中任务，请直接发送');
      return true;
    }

    if (cmd === 'stop') {
      _clearComposerInput(ctx);
      const stopId = ctx.taskId
        || (typeof activeStopTargetForOmni === 'function' ? activeStopTargetForOmni()?.id : '')
        || (data?.tasks || []).find(t => t.line === targetLine && ['running', 'queued', 'remote'].includes(t.status))?.id
        || '';
      if (!stopId) {
        toast('当前没有运行中的任务');
        return true;
      }
      if (typeof stopTaskById === 'function') {
        await stopTaskById(stopId);
      }
      return true;
    }

    if (cmd === 'plan') {
      if (!arg) {
        _clearComposerInput(ctx);
        _switchComposerModeToPlan(ctx);
        toast('已切换到「先规划确认」模式，输入任务描述即可生成方案表单');
        const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
        if (el) el.focus();
        return true;
      }
      if (ctx.followupTaskId) {
        if (typeof ensureAgentReadyForAction === 'function') {
          if (!ensureAgentReadyForAction('开启方案规划前，请先开启至少 1 个本机 Agent')) return true;
        }
        const snapshot=captureSubmission(ctx.followupTaskId,ctx.source==='officeBriefing'?'briefing':'followup');
        const res = await api('/api/task/followup', {
          id: ctx.followupTaskId,
          prompt: arg,
          exec_mode: 'full',
          plan_mode: true,
          ...(ctx.agent ? { agent: ctx.agent } : {}),
          revision: ctx.revision,
        });
        snapshot.commit();
        if(snapshot.peer!==composerPeer())return true;
        if (typeof clearWorkStreamOpen === 'function') clearWorkStreamOpen(ctx.followupTaskId);
        const refreshed=await Promise.all([
          api('/api/state'), api('/api/task/' + ctx.followupTaskId),
          typeof refreshBotMatterDetailIfActive === 'function'
            ? refreshBotMatterDetailIfActive(ctx.followupTaskId, { quiet: false, silent: true, refreshWorkspace: true })
            : Promise.resolve(null),
        ]).catch(()=>null);
        if(snapshot.peer!==composerPeer())return true;
        if(!refreshed){toast('已发送方案规划，详情刷新失败，请刷新查看');return true;}
        const [state,fresh]=refreshed;
        data=state;
        if (typeof officeState !== 'undefined' && (ctx.source === 'officeBriefing' || officeState.briefingTaskId === ctx.followupTaskId)) {
          officeState.taskDetail = fresh;
          officeState.briefingTaskId = ctx.followupTaskId;
        }
        if (typeof sessionTaskDetail !== 'undefined' && (sessionTarget?.id === ctx.followupTaskId || sessionTaskDetail?.id === ctx.followupTaskId || (typeof getBotEmbeddedTaskId === 'function' && getBotEmbeddedTaskId() === ctx.followupTaskId))) {
          sessionTaskDetail = fresh;
          if (typeof sessionTab !== 'undefined') sessionTab = 'process';
        }
        if (typeof refreshBotMatterDetailIfActive !== 'function' && (typeof page !== 'undefined' && (page === 'bot' || page === 'today')) && typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { keepSelection: true, quiet: true });
        if (typeof render === 'function') render();
        if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
        toast(`第 ${res.round} 轮已进入 Plan 只读调研`);
        return true;
      }
      const firstLine = arg.split(/\r?\n/)[0].replace(/^[#*\-\s]+/, '').trim();
      const title = (firstLine.length > 36 ? firstLine.slice(0, 35) + '…' : firstLine) || '方案规划任务';
      await _dispatchTaskWithFeedback(
        {
          line: targetLine,
          title,
          body: arg,
          flow: 'brief',
          criteria: '',
          agent: ctx.agent || 'auto',
          reviewer: 'auto',
          exec_mode: 'full',
          plan_mode: true,
        },
        ctx,
        '已进入 Plan 只读规划阶段，方案就绪后将弹出确认表单',
      );
      return true;
    }

    if (cmd === 'ask') {
      if (!arg) {
        toast('请在 /ask 后输入要咨询的问题');
        return true;
      }
      if (ctx.source === 'agent' && typeof activeThread !== 'undefined' && activeThread && !activeThread.isDraft && typeof sendAgentMessage === 'function') {
        _clearComposerInput(ctx);
        await sendAgentMessage(arg);
        return true;
      }
      const firstLine = arg.split(/\r?\n/)[0].trim();
      await _dispatchTaskWithFeedback(
        {
          line: targetLine,
          title: (firstLine.length > 36 ? firstLine.slice(0, 35) + '…' : firstLine) || '只读问答',
          body: arg,
          flow: 'quick',
          criteria: '',
          agent: ctx.agent || 'auto',
          reviewer: 'auto',
          exec_mode: 'sandbox',
        },
        ctx,
        '已以只读问答模式发送',
      );
      return true;
    }

    if (cmd === 'review') {
      const refTid = ctx.taskId || ctx.followupTaskId || '';
      const refTask = refTid ? (data?.tasks || []).find(t => t.id === refTid) : null;
      const focus = arg || '请从独立核查视角检查核心结论准确性、遗漏风险与待验证项。';
      const body = refTask
        ? `请独立核查任务「${refTask.title}」的方案或交付结果：\n\n核查重点：${focus}${refTask.delivery_excerpt ? `\n\n参考交付摘要：\n${refTask.delivery_excerpt}` : ''}`
        : `独立核查请求：\n${focus}`;
      await _dispatchTaskWithFeedback(
        {
          line: targetLine,
          title: refTask ? `核查：${refTask.title.slice(0, 28)}` : '独立核查任务',
          body,
          flow: 'research',
          criteria: '指出已验证通过项、潜在隐患与具体改进建议',
          agent: ctx.agent || 'auto',
          reviewer: 'auto',
          exec_mode: 'sandbox',
        },
        ctx,
        '已发起只读独立核查任务',
      );
      return true;
    }

    return false;
  }

  // ---------------------------------------------------------------------------
  // Inline Plan Confirmation Card
  // ---------------------------------------------------------------------------

  function _getPlanDraft(t, plan) {
    const key = `${t.id}:${plan.revision}`;
    if (!_planDraftStore.has(key)) {
      _planDraftStore.set(key, {
        criteria: (plan.criteria || []).map(c => ({ ...c })),
        questions: (plan.questions || []).map(q => ({ ...q, options: (q.options || []).map(o => ({ ...o })) })),
        steps: (plan.steps || []).map(s => ({ ...s })),
        autonomy: plan.autonomy || 'auto',
        user_note: plan.user_note || '',
        reviseOpen: Boolean(String(plan.user_note || '').trim()),
        critOpen: false,
      });
    }
    return _planDraftStore.get(key);
  }

  const _openTodoCards = new Set();

  function _todoStatusIconHtml(status) {
    if (status === 'done') {
      return '<span class="ap-todo-ico is-done" aria-hidden="true"><svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="6"/><path d="M5.5 8.1l1.7 1.7 3.3-3.5"/></svg></span>';
    }
    if (status === 'in_progress') {
      return '<span class="ap-todo-ico is-progress" aria-hidden="true"><span class="ap-todo-dots"><i></i><i></i><i></i><i></i></span></span>';
    }
    if (status === 'failed') {
      return '<span class="ap-todo-ico is-failed" aria-hidden="true"><svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="6"/><path d="M8 5.2v3.3M8 10.9h.01"/></svg></span>';
    }
    if (status === 'skipped') {
      return '<span class="ap-todo-ico is-skipped" aria-hidden="true"><svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="8" cy="8" r="6"/><path d="M5.5 8h5"/></svg></span>';
    }
    return '<span class="ap-todo-ico is-pending" aria-hidden="true"><svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4"><circle cx="8" cy="8" r="6"/></svg></span>';
  }

  function _renderTodoRowsHtml(items) {
    return `<div class="ap-todo-list" role="list">${items.map(it => {
      const st = ['done', 'in_progress', 'failed', 'skipped'].includes(it.status) ? it.status : 'pending';
      const title = _esc(it.title || '');
      const note = it.note ? `<small class="ap-todo-note">${_esc(it.note)}</small>` : '';
      const ag = it.agent ? `<span class="ap-todo-agent">${_esc(it.agent)}</span>` : '';
      return `<div class="ap-todo-row is-${st}" role="listitem">` +
        `${_todoStatusIconHtml(st)}` +
        `<div class="ap-todo-main"><span class="ap-todo-text">${title}</span>${note}</div>` +
        `${ag}` +
      `</div>`;
    }).join('')}</div>`;
  }

  function resolveTaskTodolist(t, detail) {
    if (!t || t.flow === 'archive' || t.flow === 'quick') return null;
    if (t.status === 'waiting' && t.reason === 'plan_confirm') return null;
    const dTodo = detail?.todolist;
    const tTodo = t.todolist;
    let todo = null;
    if (dTodo && tTodo) {
      const dVer = Number(dTodo.version || 0);
      const tVer = Number(tTodo.version || 0);
      const dAt = Number(dTodo.updated_at || 0);
      const tAt = Number(tTodo.updated_at || 0);
      todo = (tVer > dVer || (tVer === dVer && tAt > dAt)) ? tTodo : dTodo;
    } else {
      todo = dTodo || tTodo || null;
    }
    const items = Array.isArray(todo?.items) ? todo.items : [];
    if (!items.length) return null;
    const doneCount = items.filter(x => x.status === 'done' || x.status === 'skipped').length;
    const activeItem = items.find(x => x.status === 'in_progress') || null;
    return { todo, items, doneCount, total: items.length, activeItem };
  }

  function renderTaskTodolistCard(t, detail) {
    const resolved = resolveTaskTodolist(t, detail);
    if (!resolved) return '';
    const { todo, items, doneCount, total } = resolved;
    const brainLabel = planUiText(String(todo.brain_label || '调度大脑').trim());
    const suggested = todo.source === 'heuristic' && globalThis.ApliotI18n?.getLocale() === 'en';
    const summaryText = suggested ? 'Suggested steps' : String(todo.summary || '').trim();
    const displayItems = suggested ? items.map(item => ({...item, title: planUiText(item.title)})) : items;
    const isComplete = t.status === 'done';

    if (isComplete) {
      const isOpen = _openTodoCards.has(t.id);
      return `<details class="ap-todo-card is-complete" data-todo-done="${_esc(t.id)}" ${isOpen ? 'open' : ''}>` +
        `<summary class="ap-todo-complete-sum">` +
          `<span class="ap-todo-complete-l">${_todoStatusIconHtml('done')}<span>${_esc(brainLabel)}${planUiText('已完成')} ${doneCount}/${total} 环节</span></span>` +
          `<span class="ap-todo-complete-chev" aria-hidden="true">›</span>` +
        `</summary>` +
        `<div class="ap-todo-complete-body">${_renderTodoRowsHtml(displayItems)}</div>` +
      `</details>`;
    }

    return `<section class="ap-todo-card" data-todo-task="${_esc(t.id)}" data-todo-ver="${_esc(todo.version || 1)}" aria-label="${planUiText('调度任务拆解清单')}">` +
      `<header class="ap-todo-head">` +
        `<div class="ap-todo-head-l">` +
          `<span class="ap-todo-brain">${_esc(brainLabel)}</span>` +
          `${summaryText ? `<span class="ap-todo-summary">${_esc(summaryText)}</span>` : ''}` +
        `</div>` +
        `<span class="ap-todo-ratio">${doneCount}/${total}</span>` +
      `</header>` +
      `${_renderTodoRowsHtml(displayItems)}` +
    `</section>`;
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('toggle', e => {
      const det = e.target;
      const tid = det?.dataset?.todoDone;
      if (!tid) return;
      if (det.open) _openTodoCards.add(tid);
      else _openTodoCards.delete(tid);
    }, true);
  }

  function renderPlanConfirmCard(t, detail) {
    const plan = detail?.plan || t?.plan;
    if (!plan || !plan.status) return '';
    if (plan.status === 'planning' || plan.status === 'revising') {
      return `<div class="ap-plan-banner is-planning">
        <span class="ap-plan-pill">${plan.status === 'revising' ? '按意见修订方案中' : '正在整理执行方案'}</span>
        <span class="hint">正在梳理步骤与上下文，确认后再开始推进。</span>
      </div>`;
    }
    if (plan.status === 'cancelled') {
      return `<div class="ap-plan-banner is-muted">
        <span class="ap-plan-pill">方案已取消</span>
        <span class="hint">当前任务已停在暂停态，可随时重新发起规划。</span>
      </div>`;
    }
    if (plan.status === 'approved' || plan.status === 'executing') {
      const enabledSteps = (plan.steps || []).filter(s => s.enabled !== false);
      return `<details class="cf-trace ap-plan-approved-trace">
        <summary>已批准执行方案 · ${enabledSteps.length} 个步骤（${plan.autonomy === 'step_confirm' ? '关键节点提示' : planUiText('自动推进')}）›</summary>
        <div class="cf-trace-body">
          ${plan.summary ? `<p class="hint">${_esc(plan.summary)}</p>` : ''}
          <ol class="ap-plan-approved-list">${enabledSteps.map(s => `<li><strong>${_esc(s.title)}</strong>${s.detail && s.detail !== s.title ? `<small>${_esc(s.detail)}</small>` : ''}</li>`).join('')}</ol>
        </div>
      </details>`;
    }
    if (plan.status !== 'awaiting_confirm') return '';

    const draft = _getPlanDraft(t, plan);
    const riskBadge = r => r === 'external'
      ? '<span class="ap-risk-chip is-ext">外部动作</span>'
      : (r === 'write' ? '<span class="ap-risk-chip is-write">写文件</span>' : '');
    const enabledCount = draft.steps.filter(s => s.enabled !== false).length;
    const planIcon = (typeof ICONS !== 'undefined' && ICONS.list) ? ICONS.list : '';
    const permPickerHtml = typeof richPicker === 'function'
      ? richPicker({
          id: `apPlanAutonomy_${t.id}`,
          title: '批准后的执行权限',
          ariaLabel: '批准后的执行权限',
          layout: 'detailed',
          align: 'left',
          extraClass: 'select-pill-inline select-pill-plan-perm',
          btnClass: 'ap-plan-perm-btn',
          dataAttrs: `data-plan-autonomy-sel="${_esc(t.id)}"`,
          options: [
            {
              value: 'step_confirm',
              label: '关键点审批',
              shortLabel: '关键点审批',
              icon: 'lock',
              desc: '涉及高风险写入、外部动作或分歧时先向你请示。',
              selected: draft.autonomy === 'step_confirm',
            },
            {
              value: 'auto',
              label: '自动执行',
              shortLabel: '自动执行',
              badge: planUiText('默认'),
              icon: 'shieldAlert',
              desc: '批准后按方案自动推进直至完成，无需逐步确认。',
              selected: draft.autonomy !== 'step_confirm',
            },
          ],
        })
      : `<div class="ap-seg-group">
          <button type="button" class="ap-seg-btn ${draft.autonomy !== 'step_confirm' ? 'is-active' : ''}" data-plan-auto="auto">自动执行</button>
          <button type="button" class="ap-seg-btn ${draft.autonomy === 'step_confirm' ? 'is-active' : ''}" data-plan-auto="step_confirm">关键点审批</button>
        </div>`;

    const criteriaBlock = (draft.criteria.length || draft.critOpen)
      ? `<details class="ap-plan-crit-fold" data-plan-crit-fold="${_esc(t.id)}" ${draft.critOpen ? 'open' : ''}>
          <summary class="ap-plan-crit-sum">
            <span>${planUiText('验收标准')} (${draft.criteria.length})</span>
            <span class="ap-plan-crit-hint">可选调整 ›</span>
          </summary>
          <div class="ap-plan-crit-body">
            <div class="ap-plan-check-list">
              ${draft.criteria.map((c, idx) => `<label class="ap-plan-check-row">
                <input type="checkbox" data-plan-crit-chk="${idx}" ${c.checked !== false ? 'checked' : ''}>
                <input type="text" class="ap-plan-inline-inp" data-plan-crit-txt="${idx}" value="${_esc(c.text)}" maxlength="240">
              </label>`).join('')}
            </div>
            <button type="button" class="ap-plan-link-btn" data-plan-add-crit="${_esc(t.id)}">＋ 加一条标准</button>
          </div>
        </details>`
      : '';

    const showRevise = Boolean(draft.reviseOpen || String(draft.user_note || '').trim());

    return `<section class="ap-plan-card" data-plan-task="${_esc(t.id)}" data-plan-rev="${_esc(plan.revision)}">
      <header class="ap-plan-head">
        <div class="ap-plan-head-l">
          <span class="ap-plan-head-ico" aria-hidden="true">${planIcon}</span>
          <strong class="ap-plan-title">${planUiText('执行方案')}</strong>
          <span class="ap-plan-ver">v${_esc(plan.revision)}</span>
        </div>
        <span class="ap-plan-readonly">待你确认</span>
      </header>
      <p class="ap-plan-summary">${_esc(plan.summary)}</p>

      <div class="ap-plan-sec">
        <div class="ap-plan-sec-head">
          <span class="ap-plan-sec-lbl">执行步骤 <span class="ap-plan-count">${enabledCount}/${draft.steps.length}</span></span>
          ${(!draft.criteria.length && !draft.critOpen) ? `<button type="button" class="ap-plan-link-btn" data-plan-add-crit="${_esc(t.id)}">＋ 验收标准</button>` : ''}
        </div>
        <div class="ap-plan-step-list">
          ${draft.steps.map((s, si) => `<div class="ap-plan-step-row ${s.enabled === false ? 'is-off' : ''}">
            <label class="ap-plan-step-main">
              <input type="checkbox" data-plan-step-chk="${si}" ${s.enabled !== false ? 'checked' : ''}>
              <span class="ap-plan-step-num">${si + 1}.</span>
              <span class="ap-plan-step-title">${_esc(s.title)}</span>
              ${riskBadge(s.risk)}
            </label>
            ${s.detail && s.detail !== s.title ? `<div class="ap-plan-step-detail">${_esc(s.detail)}</div>` : ''}
          </div>`).join('')}
        </div>
      </div>

      ${draft.questions.length ? `<div class="ap-plan-sec">
        <div class="ap-plan-sec-head"><span class="ap-plan-sec-lbl">待拍板分支</span><span class="ap-plan-readonly">已预选推荐项</span></div>
        <div class="ap-plan-q-list">
          ${draft.questions.map((q, qi) => `<div class="ap-plan-q-item">
            <div class="ap-plan-q-title">${qi + 1}. ${_esc(q.question)}</div>
            <div class="ap-plan-q-opts">
              ${(q.options || []).map((opt, oi) => {
                const { cleanLabel, isRec } = _qaFormatOption(opt);
                return `<button type="button" class="ap-mcq-opt ${q.answer === opt.label ? 'is-selected' : ''}" data-plan-q="${qi}" data-plan-opt="${oi}">
                  ${isRec ? `<span class="ap-rec-tag">${planUiText('推荐')}</span>` : ''}
                  <span>${_esc(cleanLabel)}</span>
                </button>`;
              }).join('')}
            </div>
            <input type="text" class="ap-plan-custom-inp" data-plan-q-custom="${qi}" value="${_esc(q.custom || '')}" placeholder="或补充自定义要求（可选）" maxlength="240">
          </div>`).join('')}
        </div>
      </div>` : ''}

      ${criteriaBlock}

      ${showRevise ? `<div class="ap-plan-revise-box">
        <input type="text" class="ap-plan-note-inp" data-plan-note="1" value="${_esc(draft.user_note || '')}" placeholder="写下需要调整的地方，回车或点「提交修改」重新规划…" maxlength="1000">
        <button type="button" class="btn-sm ap-plan-revise-send" data-plan-action="revise">提交修改</button>
      </div>` : ''}

      <footer class="ap-plan-foot">
        <div class="ap-plan-foot-l">${permPickerHtml}</div>
        <div class="ap-plan-actions">
          <button type="button" class="btn-ghost btn-sm" data-plan-action="cancel">${planUiText('取消')}</button>
          <button type="button" class="btn-ghost btn-sm ${showRevise ? 'is-active' : ''}" data-plan-revise-toggle="1">${showRevise ? '收起修改' : '修改方案'}</button>
          <button type="button" class="primary btn-sm" data-plan-action="approve">批准并执行</button>
        </div>
      </footer>
    </section>`;
  }

  function _syncCardDraftFromEvent(e) {
    const card = e.target.closest?.('.ap-plan-card');
    if (!card) return null;
    const tid = card.dataset.planTask;
    const rev = Number(card.dataset.planRev || 1);
    const key = `${tid}:${rev}`;
    const draft = _planDraftStore.get(key);
    if (!draft) return null;

    if (e.target.dataset.planCritChk !== undefined) {
      const idx = Number(e.target.dataset.planCritChk);
      if (draft.criteria[idx]) draft.criteria[idx].checked = Boolean(e.target.checked);
    } else if (e.target.dataset.planCritTxt !== undefined) {
      const idx = Number(e.target.dataset.planCritTxt);
      if (draft.criteria[idx]) draft.criteria[idx].text = e.target.value;
    } else if (e.target.dataset.planStepChk !== undefined) {
      const idx = Number(e.target.dataset.planStepChk);
      if (draft.steps[idx]) draft.steps[idx].enabled = Boolean(e.target.checked);
      e.target.closest('.ap-plan-step-row')?.classList.toggle('is-off', !e.target.checked);
      const cntEl = card.querySelector('.ap-plan-count');
      if (cntEl) cntEl.textContent = `${draft.steps.filter(s => s.enabled !== false).length}/${draft.steps.length}`;
    } else if (e.target.dataset.planQCustom !== undefined) {
      const idx = Number(e.target.dataset.planQCustom);
      if (draft.questions[idx]) draft.questions[idx].custom = e.target.value;
    } else if (e.target.dataset.planNote !== undefined) {
      draft.user_note = e.target.value;
    } else if (e.target.dataset.planAutonomySel !== undefined) {
      draft.autonomy = e.target.value === 'step_confirm' ? 'step_confirm' : 'auto';
    }
    return { card, tid, rev, draft };
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('input', _syncCardDraftFromEvent);
    document.addEventListener('change', _syncCardDraftFromEvent);
    document.addEventListener('keydown', e => {
      if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
      const noteInp = e.target.closest?.('.ap-plan-card [data-plan-note]');
      if (!noteInp) return;
      e.preventDefault();
      noteInp.closest('.ap-plan-card')?.querySelector('[data-plan-action="revise"]')?.click();
    });
    document.addEventListener('toggle', e => {
      const det = e.target;
      const tid = det?.dataset?.planCritFold;
      if (!tid) return;
      const card = det.closest('.ap-plan-card');
      if (!card) return;
      const draft = _planDraftStore.get(`${tid}:${card.dataset.planRev}`);
      if (draft) draft.critOpen = Boolean(det.open);
    }, true);

    document.addEventListener('click', async e => {
      const addBtn = e.target.closest?.('[data-plan-add-crit]');
      if (addBtn) {
        const card = addBtn.closest('.ap-plan-card');
        if (!card) return;
        const key = `${card.dataset.planTask}:${card.dataset.planRev}`;
        const draft = _planDraftStore.get(key);
        if (!draft) return;
        draft.critOpen = true;
        draft.criteria.push({ id: `c${draft.criteria.length + 1}`, text: '补充验收条件', checked: true });
        if (typeof render === 'function') render();
        return;
      }

      const revToggle = e.target.closest?.('[data-plan-revise-toggle]');
      if (revToggle) {
        const card = revToggle.closest('.ap-plan-card');
        if (!card) return;
        const tid = card.dataset.planTask;
        const rev = card.dataset.planRev;
        const draft = _planDraftStore.get(`${tid}:${rev}`);
        if (!draft) return;
        draft.reviseOpen = !draft.reviseOpen;
        if (!draft.reviseOpen) draft.user_note = '';
        if (typeof render === 'function') render();
        if (draft.reviseOpen) {
          requestAnimationFrame(() => {
            document.querySelector(`.ap-plan-card[data-plan-task="${tid}"] [data-plan-note]`)?.focus();
          });
        }
        return;
      }

      const mcqBtn = e.target.closest?.('[data-plan-q][data-plan-opt]');
      if (mcqBtn) {
        const card = mcqBtn.closest('.ap-plan-card');
        if (!card) return;
        const key = `${card.dataset.planTask}:${card.dataset.planRev}`;
        const draft = _planDraftStore.get(key);
        const qi = Number(mcqBtn.dataset.planQ);
        const oi = Number(mcqBtn.dataset.planOpt);
        const q = draft?.questions?.[qi];
        const opt = q?.options?.[oi];
        if (!q || !opt) return;
        q.answer = opt.label;
        mcqBtn.closest('.ap-plan-q-opts')?.querySelectorAll('.ap-mcq-opt').forEach((b, idx) => b.classList.toggle('is-selected', idx === oi));
        return;
      }

      const autoBtn = e.target.closest?.('[data-plan-auto]');
      if (autoBtn) {
        const card = autoBtn.closest('.ap-plan-card');
        if (!card) return;
        const key = `${card.dataset.planTask}:${card.dataset.planRev}`;
        const draft = _planDraftStore.get(key);
        if (!draft) return;
        draft.autonomy = autoBtn.dataset.planAuto === 'step_confirm' ? 'step_confirm' : 'auto';
        card.querySelectorAll('[data-plan-auto]').forEach(b => b.classList.toggle('is-active', b === autoBtn));
        return;
      }

      const actBtn = e.target.closest?.('[data-plan-action]');
      if (actBtn) {
        const card = actBtn.closest('.ap-plan-card');
        if (!card || card.dataset.busy === '1') return;
        const tid = card.dataset.planTask;
        const rev = Number(card.dataset.planRev || 1);
        const decision = actBtn.dataset.planAction;
        const key = `${tid}:${rev}`;
        const draft = _planDraftStore.get(key) || {};
        if (decision === 'revise' && !String(draft.user_note || '').trim()) {
          toast('请先填写需要调整的意见，再点退回修改');
          card.querySelector('[data-plan-note]')?.focus();
          return;
        }
        card.dataset.busy = '1';
        card.querySelectorAll('button').forEach(b => { b.disabled = true; });
        try {
          await api('/api/task/plan/confirm', {
            id: tid,
            decision,
            revision: rev,
            criteria: draft.criteria,
            questions: draft.questions,
            steps: draft.steps,
            autonomy: draft.autonomy,
            user_note: draft.user_note || '',
            request_id: crypto.randomUUID(),
          });
          _planDraftStore.delete(key);
          data = await api('/api/state');
          const [fresh] = await Promise.all([
            api('/api/task/' + tid),
            typeof refreshBotMatterDetailIfActive === 'function'
              ? refreshBotMatterDetailIfActive(tid, { quiet: false, silent: true, refreshWorkspace: true })
              : Promise.resolve(null),
          ]);
          if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === tid) officeState.taskDetail = fresh;
          if (typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === tid) sessionTaskDetail = fresh;
          if (typeof refreshBotMatterDetailIfActive !== 'function' && (typeof page !== 'undefined' && (page === 'bot' || page === 'today')) && typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { keepSelection: true, quiet: true });
          if (typeof render === 'function') render();
          if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
          toast(decision === 'approve' ? '方案已批准，正在自动推进执行' : (decision === 'revise' ? '已退回重新调研修订方案' : '已取消当前执行方案'));
        } catch (err) {
          toast(err?.message || '操作失败');
        } finally {
          delete card.dataset.busy;
          card.querySelectorAll('button').forEach(b => { b.disabled = false; });
        }
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Goals 2.0 Page + AI Proposal Confirmation Card + Lifecycle Modals
  // ---------------------------------------------------------------------------

  function _goalStatusMeta(st) {
    return {
      planning: { label: '方案共创中', tone: 'run' },
      active: { label: planUiText('推进中'), tone: 'run' },
      blocked: { label: planUiText('待拍板'), tone: 'warn' },
      review: { label: '待终验', tone: 'run' },
      paused: { label: planUiText('已暂停'), tone: 'muted' },
      done: { label: planUiText('已达成'), tone: 'ok' },
      archived: { label: planUiText('已归档'), tone: 'muted' },
    }[st] || { label: planUiText('推进中'), tone: 'run' };
  }

  function goalsView() {
    const allGoals = typeof scoped === 'function' ? scoped(data?.goals || []) : (data?.goals || []);
    const counts = {
      all: allGoals.filter(g => g.status !== 'archived').length,
      active: allGoals.filter(g => g.status === 'active' || g.status === 'planning').length,
      blocked: allGoals.filter(g => g.status === 'blocked' || g.status === 'review').length,
      done: allGoals.filter(g => g.status === 'done').length,
      archived: allGoals.filter(g => g.status === 'archived').length,
    };
    const filtered = allGoals.filter(g => {
      if (_goalFilter === 'all') return g.status !== 'archived';
      if (_goalFilter === 'active') return g.status === 'active' || g.status === 'planning';
      if (_goalFilter === 'blocked') return g.status === 'blocked' || g.status === 'review';
      if (_goalFilter === 'done') return g.status === 'done';
      if (_goalFilter === 'archived') return g.status === 'archived';
      return true;
    });

    const filterBar = `<div class="goals-toolbar">
      <div class="goals-filters">
        ${[
          ['all', `${planUiText('进行与待办')} (${counts.all})`],
          ['active', `${planUiText('推进中')} (${counts.active})`],
          ['blocked', `${planUiText('待拍板/终验')} (${counts.blocked})`],
          ['done', `${planUiText('已达成')} (${counts.done})`],
          ['archived', `${planUiText('已归档')} (${counts.archived})`],
        ].map(([k, lbl]) => `<button type="button" class="goals-filter-pill ${_goalFilter === k ? 'is-active' : ''}" data-goal-filter="${k}">${_esc(lbl)}</button>`).join('')}
      </div>
    </div>`;

    const cardsHtml = filtered.map(g => {
      if (g.weekly) return renderWeeklyGoalHtml(g);
      const st = _goalStatusMeta(g.status);
      const total = Math.max(1, Number(g.total_count || 0));
      const done = Math.min(total, Number(g.done_count || 0));
      const criteriaList = Array.isArray(g.criteria) ? g.criteria.slice(0, 3) : [];
      const activeChip = g.blocked_task_id
        ? `<button type="button" class="goal-live-chip is-warn" data-cmd="session" data-key="task:${_esc(g.blocked_task_id)}">遇卡点 · 点此拍板</button>`
        : (g.active_task_id
          ? `<button type="button" class="goal-live-chip" data-cmd="session" data-key="task:${_esc(g.active_task_id)}">${planUiText('推进中')}：${_esc(g.active_task_title || '查看子任务')}</button>`
          : '');
      const mainBtn = g.status === 'planning'
        ? `<button type="button" class="primary btn-sm" data-cmd="botgoalopen" data-key="${_esc(g.id)}">在树图定稿</button>
           <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">${planUiText('查看详情')}</button>`
        : (g.status === 'review'
          ? `<button type="button" class="primary btn-sm" data-cmd="goalaction" data-key="complete:${_esc(g.id)}">验收达成</button>
             <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">${planUiText('查看详情')}</button>
             <button type="button" class="btn-ghost btn-sm" data-cmd="goalreopen" data-key="${_esc(g.id)}">补充返工</button>`
          : (g.status === 'blocked' && g.blocked_task_id
            ? `<button type="button" class="primary btn-sm" data-cmd="session" data-key="task:${_esc(g.blocked_task_id)}">处理卡点</button>
               <button type="button" class="btn-ghost btn-sm" data-cmd="goalaction" data-key="complete:${_esc(g.id)}">验收达成</button>
               <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">${planUiText('查看详情')}</button>`
            : (g.status === 'paused'
              ? `<button type="button" class="primary btn-sm" data-cmd="goalaction" data-key="resume:${_esc(g.id)}">恢复推进</button>
                 <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">${planUiText('查看详情')}</button>`
              : (g.status === 'done'
                ? `<button type="button" class="btn-ghost btn-sm" data-cmd="goalaction" data-key="reactivate:${_esc(g.id)}">恢复推进</button>
                   <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">${planUiText('查看详情')}</button>`
                : `<button type="button" class="btn-ghost btn-sm" data-cmd="goalaction" data-key="complete:${_esc(g.id)}">验收达成</button>
                   <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">${planUiText('查看详情')}</button>`))));

      return `<article class="block goal-card is-${_esc(g.status)}" data-goal-id="${_esc(g.id)}">
        <div class="goal-card-top">
          <div class="goal-card-badges">
            ${org(g.line)}
            ${pill(st.label, st.tone)}
            ${g.autonomy === 'auto' ? '<span class="chip">全自动</span>' : ''}
            ${g.schedule_id ? `<button type="button" class="chip goal-sched-chip" data-cmd="schedopen" data-key="${_esc(g.schedule_id)}" title="查看关联的定时复盘任务">自动复盘 ›</button>` : ''}
          </div>
          <button type="button" class="icon-btn goal-more-btn" data-goal-menu="${_esc(g.id)}" aria-label="目标更多操作" aria-haspopup="menu">${_ico('moreDots')}</button>
        </div>
        <h2 class="goal-card-title">${_esc(g.title)}</h2>
        ${g.summary ? `<p class="goal-card-summary">${_esc(g.summary)}</p>` : ''}
        ${criteriaList.length ? `<ul class="goal-criteria-preview">${criteriaList.map(c => `<li class="${c.checked === false ? 'is-unchecked' : ''}">${_ico('check')}<span>${_esc(c.text)}</span></li>`).join('')}</ul>` : (g.metric ? `<p class="hint">${_esc(g.metric)}</p>` : '')}
        <div class="goal-progress-wrap">
          <div class="goal-progress-head">
            <span>里程碑进度</span>
            <span class="mono">${Number(g.done_count || 0)} / ${Number(g.total_count || 0)}</span>
          </div>
          <progress class="goal-progress" max="${total}" value="${Number(g.done_count || 0) ? done : 0}"></progress>
        </div>
        ${activeChip}
        <div class="goal-card-foot">
          <span class="hint">${g.due ? `复盘 ${ _esc(g.due) }` : '无复盘日'} · ${Number(g.task_done_count || 0)}/${Number(g.task_total_count || 0)} 项交付</span>
          <div class="goal-card-acts">
            ${mainBtn}
            ${g.status === 'planning' ? '' : `<button type="button" class="btn-ghost btn-sm" data-cmd="newgoal" data-key="${_esc(g.id)}">＋ 子任务</button>`}
          </div>
        </div>
      </article>`;
    }).join('');

    const dockHtml = typeof renderContextualAgentDock === 'function' ? renderContextualAgentDock('projects') : '';
    const bodyHtml = `<section class="page-pad goals-page has-ctx-dock">
      <div class="goals-main-body">
        ${filterBar}
        ${cardsHtml ? `<div class="grid goals-grid">${cardsHtml}</div>` : empty(planUiText('尚无匹配的目标'), planUiText('直接在下方输入一句话目标，系统会自动补全成功标准与推进里程碑，全程自主推进只在卡点或终验时叫你。'))}
      </div>
      ${dockHtml}
    </section>`;
    return topbar(planUiText('目标'), button(planUiText('新增目标'), 'goal', '', 'primary')) + bodyHtml;
  }

  function openGoalNewModal(presetLine) {
    const chosenLine = presetLine || _defaultLine();
    const html = `<form id="goalProposeIntentForm" class="goal-intent-form">
      ${select('组织线', 'line', linePairs())}
      <label>你想达成什么目标？
        <textarea name="intent" rows="3" placeholder="用一句话说明期望结果即可，例如：在本周完成移动端任务验收体验优化并补齐回归测试" required maxlength="2000"></textarea>
      </label>
      <div class="goal-due-row">
        <label>复盘日期（可选）${typeof richDatePicker === 'function'
          ? richDatePicker({ id: 'goalNewDue', name: 'due', title: '复盘日期', ariaLabel: '复盘日期', placeholder: '选择日期', extraClass: 'is-block', btnClass: 'ap-form-date-btn' })
          : '<input type="date" name="due">'}</label>
        <label class="goal-chk-inline"><input type="checkbox" name="auto_schedule_review" checked><span>到复盘日自动出进度复盘摘要</span></label>
      </div>
      <div class="modal-actions goal-intent-actions">
        <button type="button" class="btn-ghost" data-cmd="goaldirectsave">直接快速保存</button>
        <button type="submit" class="primary">AI 生成标准与里程碑</button>
      </div>
    </form>`;
    show(planUiText('发起专项'), html, { compact: true });
    if (typeof setVal === 'function') setVal('line', chosenLine);
  }

  async function openGoalProposeFlow({ line: targetLine, intent, due = '', autoSchedule = true } = {}) {
    const cleanLine = targetLine || _defaultLine();
    const cleanIntent = String(intent || '').trim();
    if (!cleanIntent) {
      openGoalNewModal(cleanLine);
      return;
    }
    show('正在生成目标立项卡', `<div class="goal-loading-box"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span class="hint">正在结合「${_esc(lineName(cleanLine))}」上下文反推成功标准、权限边界与里程碑…</span></div>`, { compact: true });
    try {
      const proposal = await api('/api/goal/propose', {
        line: cleanLine,
        intent: cleanIntent,
        due,
        auto_schedule_review: autoSchedule,
      });
      _openGoalLaunchModal(proposal);
    } catch (err) {
      if (typeof close === 'function') close();
      toast(err?.message || '生成目标方案失败');
    }
  }

  function _openGoalLaunchModal(proposal) {
    const draft = {
      line: proposal.line,
      title: proposal.title || '',
      summary: proposal.summary || '',
      criteria: (proposal.criteria || []).map(c => ({ ...c })),
      boundaries: [...(proposal.boundaries || [])],
      questions: (proposal.questions || []).map(q => ({ ...q, options: (q.options || []).map(o => ({ ...o })) })),
      milestones: (proposal.milestones || []).map(m => ({ ...m, enabled: m.enabled !== false })),
      autonomy: proposal.autonomy || 'auto',
      due: proposal.due || '',
      auto_schedule_review: Boolean(proposal.auto_schedule_review),
      request_id: crypto.randomUUID(),
    };
    window._apGoalProposalDraft = draft;

    if (proposal.weekly_target) {
      draft.weekly_target = proposal.weekly_target;
      show('确认开始跟踪', `<form id="goalLaunchForm"><strong>${_esc(draft.title)}</strong>
        <p>每周本人打卡 ${proposal.weekly_target} 次${draft.due ? ` · 截止 ${_esc(draft.due)}` : ''}</p>
        <input type="hidden" name="due" value="${_esc(draft.due)}">
        <div class="modal-actions"><button type="button" data-cmd="closemodal">${planUiText('取消')}</button>
        <button type="submit" class="primary">确认开始跟踪</button></div></form>`);
      return;
    }
    const flowNames = { research: '调研', build: '研发', brief: '文稿', auto: planUiText('自动') };
    const html = `<form id="goalLaunchForm" class="goal-propose-form">
      <div class="goal-propose-meta">
        ${org(draft.line)}
        <span class="chip">${proposal.source === 'ai' ? 'AI 方案' : '智能方案'}</span>
      </div>
      <label>目标标题
        <input type="text" name="title" value="${_esc(draft.title)}" maxlength="180" required>
      </label>
      <div class="goal-prop-sec">
        <div class="ap-plan-sec-head">
          <strong>可核验成功标准</strong>
          <button type="button" class="btn-ghost btn-sm" id="goalPropAddCrit">＋ 加一条</button>
        </div>
        <div id="goalPropCritList" class="ap-plan-check-list">
          ${draft.criteria.map((c, idx) => `<label class="ap-plan-check-row">
            <input type="checkbox" data-gp-crit-chk="${idx}" ${c.checked !== false ? 'checked' : ''}>
            <input type="text" class="ap-plan-inline-inp" data-gp-crit-txt="${idx}" value="${_esc(c.text)}" maxlength="240">
          </label>`).join('')}
        </div>
      </div>

      ${draft.questions.length ? `<div class="goal-prop-sec">
        <div class="ap-plan-sec-head"><strong>可选校准题（可直接用推荐项）</strong></div>
        <div class="ap-plan-q-list">
          ${draft.questions.map((q, qi) => `<div class="ap-plan-q-item">
            <div class="ap-plan-q-title">${qi + 1}. ${_esc(q.question)}</div>
            <div class="ap-plan-q-opts">
              ${(q.options || []).map((opt, oi) => {
                const { cleanLabel, isRec } = _qaFormatOption(opt);
                return `<button type="button" class="ap-mcq-opt ${q.answer === opt.label ? 'is-selected' : ''}" data-gp-q="${qi}" data-gp-opt="${oi}">
                  ${isRec ? `<span class="ap-rec-tag">${planUiText('推荐')}</span>` : ''}
                  <span>${_esc(cleanLabel)}</span>
                </button>`;
              }).join('')}
            </div>
          </div>`).join('')}
        </div>
      </div>` : ''}

      <div class="goal-prop-sec">
        <div class="ap-plan-sec-head"><strong>自动推进里程碑</strong></div>
        <div class="ap-plan-step-list">
          ${draft.milestones.map((m, mi) => `<div class="ap-plan-step-row">
            <label class="ap-plan-step-main">
              <input type="checkbox" data-gp-ms-chk="${mi}" ${m.enabled !== false ? 'checked' : ''}>
              <span class="ap-plan-step-title">${mi + 1}. ${_esc(m.title)}</span>
              <span class="chip">${_esc(flowNames[m.flow] || planUiText('自动'))}</span>
            </label>
            <div class="ap-plan-step-detail">${_esc(m.criteria || m.body)}</div>
          </div>`).join('')}
        </div>
      </div>

      <div class="goal-prop-sec">
        <div class="ap-plan-sec-head"><strong>权限边界（遇以下情况必停下问你）</strong></div>
        <ul class="goal-boundary-list">${draft.boundaries.map(b => `<li>${_esc(b)}</li>`).join('')}</ul>
      </div>

      <div class="ap-plan-autonomy-row">
        <span class="ap-plan-sec-lbl">推进方式</span>
        <div class="ap-seg-group">
          <button type="button" class="ap-seg-btn ${draft.autonomy === 'auto' ? 'is-active' : ''}" data-gp-auto="auto">全自动连续推进</button>
          <button type="button" class="ap-seg-btn ${draft.autonomy === 'checkpoint' ? 'is-active' : ''}" data-gp-auto="checkpoint">每段里程碑停下确认</button>
        </div>
      </div>

      <div class="goal-due-row">
        <label>复盘日期${typeof richDatePicker === 'function'
          ? richDatePicker({ id: 'goalLaunchDue', name: 'due', title: '复盘日期', ariaLabel: '复盘日期', value: draft.due || '', placeholder: '选择日期', extraClass: 'is-block', btnClass: 'ap-form-date-btn' })
          : `<input type="date" name="due" value="${_esc(draft.due)}">`}</label>
        <label class="goal-chk-inline"><input type="checkbox" name="auto_schedule_review" ${draft.auto_schedule_review ? 'checked' : ''}><span>到复盘日自动出复盘摘要</span></label>
      </div>

      <div class="modal-actions">
        <button type="button" class="btn-ghost" data-cmd="closemodal">${planUiText('取消')}</button>
        <button type="submit" class="primary">批准并全自动推进</button>
      </div>
    </form>`;
    show('确认目标立项卡', html);
  }

  async function openGoalDetailModal(gid) {
    try {
      const g = await api('/api/goal/' + gid);
      const ms = Array.isArray(g.milestones) ? g.milestones : [];
      const st = _goalStatusMeta(g.status);
      const html = `<div class="goal-detail-modal">
        <div class="goal-propose-meta">
          ${org(g.line)} ${pill(st.label, st.tone)}
          ${g.due ? (g.schedule_id ? `<button type="button" class="chip goal-sched-chip" data-cmd="schedopen" data-key="${_esc(g.schedule_id)}">复盘 ${_esc(g.due)} ›</button>` : `<span class="chip">复盘 ${_esc(g.due)}</span>`) : ''}
        </div>
        <h3>${_esc(g.title)}</h3>
        ${g.summary ? `<p class="hint">${_esc(g.summary)}</p>` : ''}
        <div class="goal-prop-sec">
          <strong>${planUiText('成功标准')}</strong>
          <ul class="goal-criteria-preview">${(g.criteria || []).map(c => `<li>${_ico('check')}<span>${_esc(c.text)}</span></li>`).join('')}</ul>
        </div>
        ${ms.length ? `<div class="goal-prop-sec">
          <strong>里程碑与关联任务</strong>
          <div class="ap-plan-step-list">${ms.map((m, i) => `<div class="ap-plan-step-row">
            <div class="ap-plan-step-main">
              <span class="ap-plan-step-title">${i + 1}. ${_esc(m.title)}</span>
              <span class="chip">${_esc({ pending: '待启动', running: planUiText('推进中'), done: planUiText('已完成'), blocked: '受阻' }[m.status] || m.status)}</span>
              ${m.task_id ? `<button type="button" class="btn-ghost btn-sm" data-cmd="session" data-key="task:${_esc(m.task_id)}">打开任务</button>` : ''}
            </div>
            ${m.excerpt ? `<div class="ap-plan-step-detail">${_esc(m.excerpt)}</div>` : ''}
          </div>`).join('')}</div>
        </div>` : ''}
        <div class="modal-actions">
          <button type="button" class="btn-ghost" data-cmd="goaledit" data-key="${_esc(g.id)}">编辑目标</button>
          ${g.status === 'planning'
            ? `<button type="button" class="primary" data-cmd="botgoalopen" data-key="${_esc(g.id)}">去专项工作区聊方案并定稿</button>`
            : (g.status === 'done'
              ? `<button type="button" class="btn-ghost" data-cmd="goalaction" data-key="reactivate:${_esc(g.id)}">恢复推进</button>`
              : (g.status !== 'archived'
                ? `<button type="button" class="${g.status === 'review' ? 'primary' : 'btn-ghost'}" data-cmd="goalaction" data-key="complete:${_esc(g.id)}">验收达成</button>`
                : ''))}
        </div>
      </div>`;
      show('目标详情', html);
    } catch (err) {
      toast(err?.message || '读取目标详情失败');
    }
  }

  async function openGoalEditModal(gid) {
    try {
      const g = await api('/api/goal/' + gid);
      const metricText = (g.criteria || []).map(c => c.text).join('\n') || g.metric || '';
      const html = `<form id="goalEditForm" class="goal-edit-form" data-goal-id="${_esc(g.id)}" data-goal-rev="${_esc(g.revision || 1)}">
        <label>目标标题<input type="text" name="title" value="${_esc(g.title)}" maxlength="180" required></label>
        <label>成功标准（每行一条）<textarea name="metric" rows="4" required>${_esc(metricText)}</textarea></label>
        ${select('推进方式', 'autonomy', [['auto', '全自动连续推进'], ['checkpoint', '每段里程碑停下确认']])}
        <div class="goal-due-row">
          <label>复盘日期${typeof richDatePicker === 'function'
            ? richDatePicker({ id: 'goalEditDue', name: 'due', title: '复盘日期', ariaLabel: '复盘日期', value: g.due || '', placeholder: '选择日期', extraClass: 'is-block', btnClass: 'ap-form-date-btn' })
            : `<input type="date" name="due" value="${_esc(g.due || '')}">`}</label>
          <label class="goal-chk-inline"><input type="checkbox" name="auto_schedule_review" ${g.schedule_id ? 'checked' : ''}><span>自动创建复盘任务</span></label>
        </div>
        <div class="modal-actions">
          <button type="button" class="btn-ghost" data-cmd="closemodal">${planUiText('取消')}</button>
          <button type="submit" class="primary">${planUiText('保存修改')}</button>
        </div>
      </form>`;
      show('编辑专项', html, { compact: true });
      if (typeof setVal === 'function') setVal('autonomy', g.autonomy || 'auto');
    } catch (err) {
      toast(err?.message || '读取专项失败');
    }
  }

  function _closeGoalMenu() {
    if (typeof document === 'undefined') return;
    document.getElementById('apGoalMenu')?.remove();
    if (_goalMenuCleanup) {
      _goalMenuCleanup();
      _goalMenuCleanup = null;
    }
  }

  function _openGoalOverflowMenu(btn, gid) {
    _closeGoalMenu();
    const g = (data?.goals || []).find(x => x.id === gid);
    if (!g) return;
    const isDark = document.documentElement.dataset.theme === 'dark';
    const menu = document.createElement('div');
    menu.id = 'apGoalMenu';
    menu.className = `ap-org-menu ${isDark ? 'is-dark' : 'is-light'}`;
    menu.setAttribute('role', 'menu');
    menu.innerHTML = [
      `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="goaledit" data-key="${_esc(g.id)}">${_ico('compose')}<span>编辑目标与标准</span></button>`,
      g.status === 'paused'
        ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="goalaction" data-key="resume:${_esc(g.id)}">${_ico('play')}<span>恢复推进</span></button>`
        : (g.status === 'active' || g.status === 'blocked'
          ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="goalaction" data-key="pause:${_esc(g.id)}">${_ico('pause')}<span>暂停推进</span></button>`
          : ''),
      g.status === 'archived'
        ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="goalaction" data-key="unarchive:${_esc(g.id)}">${_ico('restore')}<span>${planUiText('取消归档')}</span></button>`
        : `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="goalaction" data-key="archive:${_esc(g.id)}">${_ico('archive')}<span>归档目标</span></button>`,
      `<div class="ap-org-menu-sep" role="separator"></div>`,
      `<button type="button" class="ap-org-menu-item is-danger" role="menuitem" data-cmd="goalaction" data-key="delete:${_esc(g.id)}">${_ico('trash')}<span>删除目标</span></button>`,
    ].filter(Boolean).join('');
    document.body.appendChild(menu);
    const r = btn.getBoundingClientRect();
    const mw = menu.offsetWidth || 180;
    const left = Math.max(12, Math.min(r.right - mw, (window.innerWidth || 1024) - mw - 12));
    menu.style.left = `${Math.round(left)}px`;
    menu.style.top = `${Math.round(r.bottom + 6)}px`;

    const onDown = ev => {
      if (!ev.target.closest?.('#apGoalMenu') && ev.target !== btn) _closeGoalMenu();
    };
    const onKey = ev => { if (ev.key === 'Escape') _closeGoalMenu(); };
    document.addEventListener('pointerdown', onDown, true);
    document.addEventListener('keydown', onKey, true);
    _goalMenuCleanup = () => {
      document.removeEventListener('pointerdown', onDown, true);
      document.removeEventListener('keydown', onKey, true);
    };
  }

  async function runGoalAction(action, gid) {
    _closeGoalMenu();
    const g = (data?.goals || []).find(x => x.id === gid);
    if (action === 'delete' && !window.confirm(`确认删除目标「${g?.title || gid}」？名下历史任务将保留为独立任务。`)) {
      return;
    }
    let note = '';
    if (action === 'reopen') {
      note = window.prompt('请输入需要补充或返工的要求：', '') || '';
      if (!note.trim()) return;
    }
    try {
      await api('/api/goal/action', { id: gid, action, revision: g?.revision, note });
      data = await api('/api/state');
      if (typeof loadBotWorkspace === 'function' && typeof botState !== 'undefined' && botState.loaded) {
        loadBotWorkspace(true, { quiet: true });
      }
      if (typeof modal !== 'undefined' && modal?.open) close();
      if (typeof render === 'function') render();
      toast({
        pause: '目标已暂停推进',
        resume: '目标已恢复推进',
        complete: '已验收达成并归档关联待验收',
        reactivate: '已恢复为推进中目标',
        reopen: '已追加返工里程碑继续推进',
        archive: '目标已归档',
        unarchive: '目标已恢复显示',
        delete: '目标已删除',
      }[action] || '已更新目标状态');
    } catch (err) {
      toast(err?.message || '目标操作失败');
    }
  }

  function _formatTokCount(n) {
    const num = Number(n || 0);
    if (num >= 1000000) return (num / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
    if (num >= 1000) return (num / 1000).toFixed(1).replace(/\.0$/, '') + 'k';
    return String(num);
  }

  const _apQueueCollapsedTasks = new Set();

  function toggleTaskQueueCollapsed(tid) {
    const id = String(tid || '').trim();
    if (!id) return false;
    if (_apQueueCollapsedTasks.has(id)) {
      _apQueueCollapsedTasks.delete(id);
      return false;
    }
    _apQueueCollapsedTasks.add(id);
    return true;
  }

  function renderTaskQueueBar(t, detail) {
    const items = detail?.queued_messages || t?.queued_messages || [];
    if (!Array.isArray(items) || !items.length) {
      if (t?.id) _apQueueCollapsedTasks.delete(t.id);
      return '';
    }
    const collapsed = _apQueueCollapsedTasks.has(t.id);
    const editIco = _ico('compose') || '✎';
    const delIco = _ico('trash') || '×';
    const minIco = _ico('minus') || '−';
    if (collapsed) {
      return `<div class="ap-queue-collapsed" data-queue-task="${_esc(t.id)}" aria-label="排队中的指令（已收起）">
        <button type="button" class="ap-queue-pill" data-cmd="queuetoggle" data-key="${_esc(t.id)}" title="展开排队中的指令">
          <span class="ap-queue-pill-lbl">${planUiText('排队中')}</span>
          <span class="ap-queue-pill-cnt">${items.length}</span>
        </button>
      </div>`;
    }
    return `<section class="ap-queue-bar" data-queue-task="${_esc(t.id)}" aria-label="运行中排队指令">
      <div class="ap-queue-head">
        <span class="ap-queue-title"><strong>${items.length} 条排队中</strong></span>
        <div class="ap-queue-head-acts">
          <button type="button" class="ap-queue-icon-btn" data-cmd="queuetoggle" data-key="${_esc(t.id)}" title="收起排队列表" aria-label="收起排队列表">${minIco}</button>
        </div>
      </div>
      <div class="ap-queue-list">
        ${items.map((it) => {
          const attCnt = Array.isArray(it.attachment_ids) ? it.attachment_ids.length : 0;
          const attBadge = attCnt > 0 ? `<span class="ap-queue-att-badge" title="附带 ${attCnt} 个附件">${attCnt} ${planUiText('附件')}</span>` : '';
          const parsedQ = typeof parseComposerCtxFromText === 'function' ? parseComposerCtxFromText(it.text || '') : { cleanText: it.text || '', taskRefs: [] };
          const qRefs = Array.isArray(parsedQ.taskRefs) ? parsedQ.taskRefs : [];
          const qRefHtml = qRefs.length
            ? `<span class="ap-queue-refs">${qRefs.map((r, rIdx) => {
              const rTag = String(r.tag || `#task${rIdx + 1}`).trim();
              const rMeta = typeof _resolveLiveTaskRefMeta === 'function' ? _resolveLiveTaskRefMeta(r.taskId, { title: r.title || '' }) : { title: r.title || rTag, lineName: '', status: '', statusLabel: '', summary: '', dotTone: 'info' };
              return `<button type="button" class="cf-task-ref-tag is-compact" data-cmd="opentaskref" data-key="${_esc(r.taskId)}" data-task-ref-id="${_esc(r.taskId)}" data-task-ref-tag="${_esc(rTag)}" data-task-ref-title="${_esc(rMeta.title)}" data-task-ref-line="${_esc(rMeta.lineName)}" data-task-ref-status="${_esc(rMeta.status)}" data-task-ref-status-label="${_esc(rMeta.statusLabel)}" data-task-ref-summary="${_esc(rMeta.summary)}" aria-label="引用任务 ${_esc(rTag)}：${_esc(rMeta.title)}"><span class="task-ref-dot is-${_esc(rMeta.dotTone)}" aria-hidden="true"></span><span>${_esc(rTag)}</span></button>`;
            }).join('')}</span>`
            : '';
          const cleanQ = String(parsedQ.cleanText || '').trim() || (qRefs.length ? '结合引用任务上下文继续推进' : String(it.text || ''));
          return `<div class="ap-queue-item" data-queue-id="${_esc(it.id)}">
          ${qRefHtml}
          <span class="ap-queue-txt" title="${_esc(cleanQ)}">${_esc(cleanQ)}</span>
          ${attBadge}
          <div class="ap-queue-acts">
            <button type="button" class="ap-queue-steer-btn" data-cmd="queuesteer" data-key="${_esc(t.id)}:${_esc(it.id)}" title="立即插话执行，不再排队等待">立即插话</button>
            <button type="button" class="ap-queue-icon-btn" data-cmd="queueedit" data-key="${_esc(t.id)}:${_esc(it.id)}" title="编辑排队指令" aria-label="编辑排队指令">${editIco}</button>
            <button type="button" class="ap-queue-icon-btn is-danger" data-cmd="queuedel" data-key="${_esc(t.id)}:${_esc(it.id)}" title="删除排队指令" aria-label="删除排队指令">${delIco}</button>
          </div>
        </div>`;
        }).join('')}
      </div>
    </section>`;
  }

  const _qaWizardStore = new Map();

  function _qaNormalizeItems(q) {
    if (!q || typeof q !== 'object') return [];
    const rawList = Array.isArray(q.questions) && q.questions.length ? q.questions : [
      {
        id: q.id || 'q1',
        question: q.question || '',
        context: q.context || '',
        options: Array.isArray(q.options) ? q.options : [],
        allow_freeform: q.allow_freeform !== false,
      },
    ];
    return rawList
      .filter(it => it && String(it.question || '').trim())
      .slice(0, 8)
      .map((it, idx) => ({
        id: String(it.id || `q${idx + 1}`),
        question: String(it.question || '').trim(),
        context: String(it.context || '').trim(),
        options: Array.isArray(it.options) ? it.options.filter(o => o && String(o.label || '').trim()) : [],
        allow_freeform: it.allow_freeform !== false,
      }));
  }

  function _getQaWizardState(tid, q, rev) {
    const items = _qaNormalizeItems(q);
    const key = `${tid}:${q?.id || rev}`;
    let st = _qaWizardStore.get(key);
    if (!st || st.items.length !== items.length) {
      st = {
        key,
        index: 0,
        collapsed: false,
        items: items.map(it => ({
          question: it.question,
          answer: '',
          custom: '',
          skipped: false,
        })),
      };
      if (q.grant_recovery && Array.isArray(q.prior_choices)) {
        st.items.forEach((answer, i) => {
          const idx = q.prior_choices[i];
          const selected = Number.isInteger(idx) && items[i].options[idx];
          if (selected) Object.assign(answer, { answer: selected.label, optionIndex: idx, optionId: selected.option_id || '' });
        });
      }
      _qaWizardStore.set(key, st);
      if (_qaWizardStore.size > 40) {
        const oldest = _qaWizardStore.keys().next().value;
        if (oldest) _qaWizardStore.delete(oldest);
      }
    }
    if (st.index < 0) st.index = 0;
    if (st.index >= items.length) st.index = Math.max(0, items.length - 1);
    return { st, items };
  }

  function renderAgentQuestionProseHtml(t, detail) {
    const q = detail?.pending_question || t?.pending_question;
    if (!q || !q.question) return '';
    if (t.status !== 'waiting' || (t.reason && t.reason !== 'agent_question')) return '';
    const detailBody = String(q.detail_body || '').trim();
    const fallbackCtx = !detailBody ? String(q.context || '').trim() : '';
    const proseSrc = detailBody || fallbackCtx;
    if (!proseSrc) return '';
    const rendered = typeof renderOfficeRichText === 'function'
      ? renderOfficeRichText(t.flow || 'brief', proseSrc)
      : `<p>${_esc(proseSrc)}</p>`;
    return `<div class="cf-agent a2ui-turn-flow ap-qa-lead-prose"><div class="cf-prose reading">${rendered}</div></div>`;
  }

  function _qaFormatOption(opt) {
    const rawLabel = String(opt?.label || '').trim();
    const recRe = /\s*[（(]\s*(?:推荐|Recommended)\s*[)）]\s*/gi;
    const hasRecText = recRe.test(rawLabel);
    const isRec = Boolean(opt?.recommended || hasRecText);
    const cleanLabel = rawLabel.replace(recRe, '').trim() || rawLabel;
    const rawDetail = String(opt?.detail || opt?.description || '').trim();
    const detail = rawDetail && rawDetail !== cleanLabel && rawDetail !== rawLabel ? rawDetail : '';
    return { rawLabel, cleanLabel, detail, isRec };
  }

  function _qaCollapsedMetaText(st) {
    if (!st || !Array.isArray(st.items) || !st.items.length) return '';
    const total = st.items.length;
    const answered = st.items.filter(it => Boolean(String(it.custom || it.answer || '').trim())).length;
    if (total > 1) return answered > 0 ? `已答 ${answered}/${total}` : `${st.index + 1}/${total}`;
    return answered > 0 ? '已选待发送' : '';
  }

  function _setQaCardCollapsed(card, collapsed) {
    if (!card) return;
    const key = card.dataset.qaKey || '';
    const st = _qaWizardStore.get(key);
    const next = Boolean(collapsed);
    if (st) st.collapsed = next;
    card.classList.toggle('is-collapsed', next);
    card.dataset.qaCollapsed = next ? '1' : '0';
    const metaEl = card.querySelector('.ap-qa-collapsed-meta');
    if (metaEl && st) metaEl.textContent = _qaCollapsedMetaText(st);
    const btn = card.querySelector('[data-qa-toggle]');
    if (btn) {
      btn.setAttribute('aria-expanded', next ? 'false' : 'true');
      btn.setAttribute('aria-label', next ? planUiText('展开提问卡') : planUiText('收起提问卡'));
      btn.setAttribute('title', next ? planUiText('展开提问卡继续回答') : planUiText('收起提问卡，先查看上下文'));
    }
    const footer = card.closest('.session-composer');
    if (footer && '_botDockTemplateHtml' in footer) {
      footer._botDockTemplateHtml = '';
    }
  }

  function renderAgentQuestionCard(t, detail) {
    if (t && t.status === 'waiting' && String(t.reason || '').startsWith('peer_inquiry:') && typeof window.renderTaskPeerInquiryCard === 'function') {
      return window.renderTaskPeerInquiryCard(detail?.peer_inquiry ? { ...t, peer_inquiry: detail.peer_inquiry } : t);
    }
    const q = detail?.pending_question || t?.pending_question;
    if (!q || !q.question) return '';
    const isWaitingQa = t.status === 'waiting' && (!t.reason || t.reason === 'agent_question');
    const isBlockedQa = t.status === 'blocked' && !detail?.takeover && !t?.takeover;
    if (!isWaitingQa && !isBlockedQa) return '';
    const rev = Number(detail?.revision ?? t?.revision ?? 1);
    const { st, items } = _getQaWizardState(t.id, q, rev);
    if (!items.length) return '';
    const total = items.length;
    const curIdx = st.index;
    const curQ = items[curIdx];
    const curAns = st.items[curIdx] || { question: curQ.question, answer: '', custom: '', skipped: false };
    const opts = curQ.options || [];
    const triage = (q.triage && typeof q.triage === 'object') ? q.triage : {};
    const cat = String(triage.category || q.category || '').toLowerCase();
    const isHighRisk = cat === 'high_risk' || q.kind === 'guard_block' || triage.risk === 'high';
    const isBrowserAuth = q.kind === 'browser_auth';
    const cardTone = isHighRisk ? ' is-high-risk' : (isBrowserAuth ? ' is-browser-auth' : '');
    const qMarkIco = isHighRisk
      ? '<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M10.3 3.9 2.4 17.5a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><line x1="12" y1="9.5" x2="12" y2="13.5"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>'
      : '<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M9.4 9.5a2.7 2.7 0 0 1 5.2.9c0 1.8-2.6 2.2-2.6 3.7"/><line x1="12" y1="17.2" x2="12.01" y2="17.2"/></svg>';
    const arrowIco = '<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>';
    const pencilIco = '<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>';
    const chevL = '<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>';
    const chevR = '<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg>';
    const chevDown = '<svg class="icon ap-qa-ico ap-qa-toggle-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>';
    const closeIco = '<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
    const isCollapsed = Boolean(st.collapsed);
    const collapsedMeta = _qaCollapsedMetaText(st);
    const isLast = curIdx >= total - 1;
    const subCtx = (curQ.context && curQ.context !== String(q.detail_body || '').trim())
      ? curQ.context
      : (total === 1 && !q.detail_body && q.context ? q.context : '');
    const answerHint = q.grant_recovery
      ? planUiText('上次答复已记录，任务尚未接续。请核对选项后提交，原任务的其他要求保持不变。')
      : q.grant_bound ? planUiText('提交后接着原任务执行，只调整本次答复涉及的事项。') : '';
    const activeVal = String(curAns.custom || curAns.answer || '').trim();
    const anyAnswered = st.items.some(it => Boolean(String(it.custom || it.answer || '').trim()));
    const canPrimary = isLast ? (Boolean(activeVal) || anyAnswered) : true;
    const pagerHtml = total > 1
      ? `<div class="ap-qa-pager" aria-label="问题翻页">
          <button type="button" class="ap-qa-nav-btn" data-qa-step="-1" ${curIdx <= 0 ? 'disabled' : ''} aria-label="${planUiText('上一题')}">${chevL}</button>
          <span class="ap-qa-pager-cnt">${curIdx + 1} / ${total}</span>
          <button type="button" class="ap-qa-nav-btn" data-qa-step="1" ${curIdx >= total - 1 ? 'disabled' : ''} aria-label="${planUiText('下一题')}">${chevR}</button>
        </div>`
      : '';
    const riskBadgeHtml = isHighRisk
      ? `<span class="ap-qa-risk-tag">${_esc(triage.badge || (q.kind === 'guard_block' ? '安全确认' : '高风险确认'))}</span>`
      : (isBrowserAuth
        ? `<span class="ap-qa-auth-tag">${_esc(triage.badge || '浏览器登录态授权')}${q.domain ? ' · ' + _esc(q.domain) : ''}</span>`
        : '');
    return `<section class="ap-qa-card ap-qa-dock${cardTone}${isCollapsed ? ' is-collapsed' : ''}" data-qa-task="${_esc(t.id)}" data-qa-rev="${_esc(rev)}" data-qa-key="${_esc(st.key)}" data-qa-idx="${curIdx}" data-qa-total="${total}" data-qa-collapsed="${isCollapsed ? '1' : '0'}">
      <header class="ap-qa-dock-head">
        <div class="ap-qa-dock-head-l">
          <span class="ap-qa-dock-ico-wrap" aria-hidden="true">${qMarkIco}</span>
          <p class="ap-qa-question">${riskBadgeHtml}<span>${_esc(curQ.question)}</span></p>
        </div>
        <div class="ap-qa-dock-head-r">
          ${pagerHtml}
          <span class="ap-qa-collapsed-meta">${_esc(collapsedMeta)}</span>
          <button type="button" class="ap-qa-toggle-btn" data-qa-toggle="1" aria-expanded="${isCollapsed ? 'false' : 'true'}" title="${isCollapsed ? planUiText('展开提问卡继续回答') : planUiText('收起提问卡，先查看上下文')}" aria-label="${isCollapsed ? planUiText('展开提问卡') : planUiText('收起提问卡')}"><span class="ap-qa-toggle-lbl">${planUiText('展开')}</span>${chevDown}</button>
          ${q.grant_bound ? '' : `<button type="button" class="ap-qa-close-btn" data-qa-dismiss="1" title="${planUiText('跳过并按推荐继续')}" aria-label="${planUiText('关闭提问卡')}">${closeIco}</button>`}
        </div>
      </header>
      ${subCtx ? `<p class="ap-qa-subctx">${_esc(subCtx)}</p>` : ''}
      ${answerHint ? `<p class="ap-qa-subctx">${_esc(answerHint)}</p>` : ''}
      <form id="apQaDockForm" class="ap-qa-form" data-qa-question-id="${_esc(q.id || '')}" data-qa-bound="${q.grant_bound ? '1' : '0'}" data-qa-task="${_esc(t.id)}" data-qa-rev="${_esc(rev)}" data-qa-key="${_esc(st.key)}" data-qa-idx="${curIdx}" data-qa-total="${total}" data-qa-kind="${_esc(q.kind || '')}">
        ${opts.length ? `<div class="ap-qa-opt-list">
          ${opts.map((opt, idx) => {
            const { cleanLabel, detail, isRec } = _qaFormatOption(opt);
            const isSel = !curAns.custom && curAns.optionIndex === idx && curAns.answer === opt.label;
            return `<button type="button" class="ap-qa-opt-row${isSel ? ' is-selected' : ''}${isRec ? ' is-rec' : ''}" data-qa-opt="${idx}" data-qa-opt-id="${_esc(opt.option_id || '')}" data-qa-label="${_esc(opt.label)}">
              <span class="ap-qa-opt-num" aria-hidden="true">${idx + 1}</span>
              <span class="ap-qa-opt-main">${isRec ? `<span class="ap-qa-opt-rec">${planUiText('推荐')}</span>` : ''}<span class="ap-qa-opt-lbl">${_esc(cleanLabel)}</span>${detail ? `<span class="ap-qa-opt-sep" aria-hidden="true">·</span><span class="ap-qa-opt-detail">${_esc(detail)}</span>` : ''}</span>
              <span class="ap-qa-opt-arrow" aria-hidden="true">${arrowIco}</span>
            </button>`;
          }).join('')}
        </div>` : ''}
        <div class="ap-qa-input-row">
          <span class="ap-qa-inp-ico" aria-hidden="true">${pencilIco}</span>
          <input type="text" class="ap-qa-custom-inp" name="answer" maxlength="2000" value="${_esc(curAns.custom || '')}" placeholder="${planUiText('输入自定义回复…')}" autocomplete="off">
          ${(typeof data !== 'undefined' && data?.team?.line_bindings?.[t.line]) ? `<button type="button" class="ap-qa-skip-btn" data-cmd="teamescalate" data-key="${_esc(t.id)}">转问同事…</button>` : ''}
          ${q.grant_bound ? '' : `<button type="button" class="ap-qa-skip-btn" data-qa-skip="1">${planUiText('跳过')}</button>`}
          ${isLast
            ? `<button type="submit" class="ap-qa-send-btn${canPrimary ? ' is-ready' : ''}">${q.grant_bound ? planUiText('确认并继续') : planUiText('发送')}</button>`
            : `<button type="button" class="ap-qa-send-btn is-ready" data-qa-next="1">${planUiText('下一步')}</button>`}
        </div>
      </form>
    </section>`;
  }

  function renderContextMeterPill(t, detail) {
    const meter = detail?.context_meter || t?.context_meter;
    if (!meter || !meter.max_tokens) return '';
    const toneCls = meter.status === 'high' ? 'is-high' : (meter.status === 'warn' ? 'is-warn' : '');
    const isActual = meter.source === 'actual';
    const srcLabel = isActual ? planUiText('实测') : planUiText('估算');
    const _engLbl = x => (typeof agentDisplayLabel === 'function' ? agentDisplayLabel(x) : x);
    const modelTip = meter.model ? ` · ${planUiText('模型')} ${meter.model}` : '';
    const handoffTip = meter.engine_switched
      ? ` · 已从 ${_engLbl(meter.prev_engine)} 无损交接至 ${_engLbl(meter.current_engine)}`
      : '';
    const usedNum = Number(meter.used_tokens || 0);
    const maxNum = Number(meter.max_tokens || 0);
    const tipLines = [
      globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Context (${srcLabel}): ${usedNum.toLocaleString()} / ${maxNum.toLocaleString()} tokens (${meter.pct}%)${modelTip}${handoffTip}` : `当前上下文占用（${srcLabel}）：${usedNum.toLocaleString()} / ${maxNum.toLocaleString()} tokens（${meter.pct}%）${modelTip}${handoffTip}`,
    ];
    const taskTot = Number(meter.task_total_tokens || 0);
    if (taskTot > 0) {
      const cachePart = Number(meter.task_cache_read_tokens || 0) > 0
        ? ` / 缓存读取 ${_formatTokCount(meter.task_cache_read_tokens)}`
        : '';
      const costPart = Number(meter.task_estimated_cost || 0) > 0
        ? ` · 约 $${Number(meter.task_estimated_cost).toFixed(4)}`
        : '';
      tipLines.push(
        `本任务累计消耗：${_formatTokCount(taskTot)} tokens（输入 ${_formatTokCount(meter.task_input_tokens)} / 输出 ${_formatTokCount(meter.task_output_tokens)}${cachePart}）${costPart}`
      );
    }
    const usedDisp = `${isActual ? '' : '~'}${_formatTokCount(usedNum)}`;
    const compactBtn = Number(meter.pct || 0) >= 60
      ? `<button type="button" class="ap-ctx-compact-btn" data-cmd="ctxcompact" data-key="${_esc(t.id)}" title="${planUiText('压缩历史对话节省上下文')}">${planUiText('压缩')}</button>`
      : '';
    return `<span class="ap-ctx-pill ${toneCls}" data-ctx-source="${isActual ? 'actual' : 'estimated'}" title="${_esc(tipLines.join('\n'))}">
      <span>${_esc(usedDisp)} / ${_esc(_formatTokCount(maxNum))} · ${_esc(meter.pct)}%</span>
      ${compactBtn}
    </span>`;
  }

  function _formatTokUpper(n) {
    const raw = _formatTokCount(n);
    return String(raw || '0').replace(/k$/i, 'K').replace(/m$/i, 'M');
  }

  function renderFootbarContextRing(t, detail) {
    const meter = detail?.context_meter || t?.context_meter;
    if (!meter || !meter.max_tokens) return '';
    const toneCls = meter.status === 'high' ? 'is-high' : (meter.status === 'warn' ? 'is-warn' : '');
    const isActual = meter.source === 'actual';
    const srcLabel = isActual ? planUiText('实测') : planUiText('估算');
    const _engLbl = x => (typeof agentDisplayLabel === 'function' ? agentDisplayLabel(x) : x);
    const modelTip = meter.model ? ` · ${planUiText('模型')} ${meter.model}` : '';
    const handoffTip = meter.engine_switched
      ? ` · 已从 ${_engLbl(meter.prev_engine)} 无损交接至 ${_engLbl(meter.current_engine)}`
      : '';
    const usedNum = Number(meter.used_tokens || 0);
    const maxNum = Number(meter.max_tokens || 0);
    const pct = Math.max(0, Math.min(100, Number(meter.pct || 0)));
    const tipLines = [
      globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Context (${srcLabel}): ${usedNum.toLocaleString()} / ${maxNum.toLocaleString()} tokens (${meter.pct}%)${modelTip}${handoffTip}` : `当前上下文占用（${srcLabel}）：${usedNum.toLocaleString()} / ${maxNum.toLocaleString()} tokens（${meter.pct}%）${modelTip}${handoffTip}`,
    ];
    const taskTot = Number(meter.task_total_tokens || 0);
    if (taskTot > 0) {
      const cachePart = Number(meter.task_cache_read_tokens || 0) > 0
        ? ` / 缓存读取 ${_formatTokCount(meter.task_cache_read_tokens)}`
        : '';
      const costPart = Number(meter.task_estimated_cost || 0) > 0
        ? ` · 约 $${Number(meter.task_estimated_cost).toFixed(4)}`
        : '';
      tipLines.push(
        `本任务累计消耗：${_formatTokCount(taskTot)} tokens（输入 ${_formatTokCount(meter.task_input_tokens)} / 输出 ${_formatTokCount(meter.task_output_tokens)}${cachePart}）${costPart}`
      );
    }
    const circ = 34.56;
    const visualPct = usedNum > 0 ? Math.max(4, pct) : 0;
    const dashOffset = (circ * (1 - visualPct / 100)).toFixed(2);
    const usedDisp = `${isActual ? '' : '~'}${_formatTokUpper(usedNum)}`;
    const maxDisp = _formatTokUpper(maxNum);
    const compactBtn = Number(meter.pct || 0) >= 60
      ? `<button type="button" class="ap-ctx-compact-btn" data-cmd="ctxcompact" data-key="${_esc(t.id)}" title="${planUiText('压缩历史对话节省上下文')}">${planUiText('压缩')}</button>`
      : '';
    return `<span class="ap-footbar-ctx ${toneCls}" data-ctx-source="${isActual ? 'actual' : 'estimated'}" title="${_esc(tipLines.join('\n'))}">
      <svg class="ap-ctx-ring" viewBox="0 0 16 16" aria-hidden="true">
        <circle class="ap-ctx-ring-track" cx="8" cy="8" r="5.5"/>
        <circle class="ap-ctx-ring-fill" cx="8" cy="8" r="5.5" stroke-dasharray="${circ}" stroke-dashoffset="${dashOffset}"/>
      </svg>
      <span class="ap-footbar-ctx-txt">${_esc(usedDisp)} / ${_esc(maxDisp)}</span>
      ${compactBtn}
    </span>`;
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('click', e => {
      const fBtn = e.target.closest?.('[data-goal-filter]');
      if (fBtn) {
        _goalFilter = fBtn.dataset.goalFilter || 'all';
        if (typeof render === 'function') render();
        return;
      }
      const menuBtn = e.target.closest?.('[data-goal-menu]');
      if (menuBtn) {
        e.stopPropagation();
        _openGoalOverflowMenu(menuBtn, menuBtn.dataset.goalMenu);
        return;
      }
      const slashBtn = e.target.closest?.('[data-slash-trigger]');
      if (slashBtn) {
        openSlashMenuFor(slashBtn.dataset.slashTrigger);
        return;
      }
      if (e.target.id === 'goalPropAddCrit') {
        const d = window._apGoalProposalDraft;
        const list = document.getElementById('goalPropCritList');
        if (!d || !list) return;
        const idx = d.criteria.length;
        d.criteria.push({ id: `c${idx + 1}`, text: '新增成功标准', checked: true });
        list.insertAdjacentHTML('beforeend', `<label class="ap-plan-check-row"><input type="checkbox" data-gp-crit-chk="${idx}" checked><input type="text" class="ap-plan-inline-inp" data-gp-crit-txt="${idx}" value="新增成功标准" maxlength="240"></label>`);
        return;
      }
      const gpQ = e.target.closest?.('[data-gp-q][data-gp-opt]');
      if (gpQ && window._apGoalProposalDraft) {
        const qi = Number(gpQ.dataset.gpQ);
        const oi = Number(gpQ.dataset.gpOpt);
        const q = window._apGoalProposalDraft.questions?.[qi];
        const opt = q?.options?.[oi];
        if (q && opt) {
          q.answer = opt.label;
          gpQ.closest('.ap-plan-q-opts')?.querySelectorAll('.ap-mcq-opt').forEach((b, idx) => b.classList.toggle('is-selected', idx === oi));
        }
        return;
      }
      const gpAuto = e.target.closest?.('[data-gp-auto]');
      if (gpAuto && window._apGoalProposalDraft) {
        window._apGoalProposalDraft.autonomy = gpAuto.dataset.gpAuto === 'checkpoint' ? 'checkpoint' : 'auto';
        gpAuto.closest('.ap-seg-group')?.querySelectorAll('[data-gp-auto]').forEach(b => b.classList.toggle('is-active', b === gpAuto));
        return;
      }
      const qaStepBtn = e.target.closest?.('[data-qa-step]');
      if (qaStepBtn) {
        const card = qaStepBtn.closest('.ap-qa-card');
        const st = card ? _qaWizardStore.get(card.dataset.qaKey || '') : null;
        if (st) {
          const delta = Number(qaStepBtn.dataset.qaStep || 0);
          const nextIdx = Math.max(0, Math.min(st.items.length - 1, st.index + delta));
          if (nextIdx !== st.index) {
            st.index = nextIdx;
            if (typeof render === 'function') render();
          }
        }
        return;
      }
      const qaNextBtn = e.target.closest?.('[data-qa-next]');
      if (qaNextBtn) {
        const card = qaNextBtn.closest('.ap-qa-card');
        const st = card ? _qaWizardStore.get(card.dataset.qaKey || '') : null;
        if (st && st.index < st.items.length - 1) {
          st.index += 1;
          if (typeof render === 'function') render();
        }
        return;
      }
      const qaSkipBtn = e.target.closest?.('[data-qa-skip]');
      if (qaSkipBtn) {
        const form = qaSkipBtn.closest('.ap-qa-form');
        const st = form ? _qaWizardStore.get(form.dataset.qaKey || '') : null;
        if (st) {
          const cur = st.items[st.index];
          if (cur) { cur.skipped = true; cur.answer = ''; cur.custom = ''; }
          if (st.index < st.items.length - 1) {
            st.index += 1;
            if (typeof render === 'function') render();
            return;
          }
          form.dataset.qaForceSubmit = '1';
          form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
        }
        return;
      }
      const qaToggleBtn = e.target.closest?.('[data-qa-toggle]');
      if (qaToggleBtn) {
        const card = qaToggleBtn.closest('.ap-qa-card');
        if (card) {
          const cur = card.classList.contains('is-collapsed');
          _setQaCardCollapsed(card, !cur);
        }
        return;
      }
      const qaDismissBtn = e.target.closest?.('[data-qa-dismiss]');
      if (qaDismissBtn) {
        const card = qaDismissBtn.closest('.ap-qa-card');
        const form = card?.querySelector('.ap-qa-form');
        if (form) {
          form.dataset.qaDismissed = '1';
          form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
        }
        return;
      }
      const qaCollapsedHead = e.target.closest?.('.ap-qa-card.is-collapsed .ap-qa-dock-head');
      if (qaCollapsedHead && !e.target.closest?.('button, a')) {
        const card = qaCollapsedHead.closest('.ap-qa-card');
        if (card) _setQaCardCollapsed(card, false);
        return;
      }
      const resolveQaInlineReplyInput = (btnEl) => {
        const selectors = [
          '.ap-qa-dock .ap-qa-custom-inp',
          '#sessionFollowupInput',
          '#officeBriefingReplyInput',
          '#officeComposerInput',
          '.session-composer textarea[name="body"]',
          '#agentInput',
        ];
        const isVisible = (el) => Boolean(el && !el.disabled && (el.offsetParent !== null || el.getClientRects?.().length));
        const scope = btnEl?.closest?.('.session-workspace, #officeBriefingBubble, .bot-v4-main, #main');
        if (scope) {
          for (const sel of selectors) {
            const cand = scope.querySelector(sel);
            if (isVisible(cand)) return cand;
          }
        }
        for (const sel of selectors) {
          const cand = document.querySelector(sel);
          if (isVisible(cand)) return cand;
        }
        for (const sel of selectors) {
          const cand = (scope && scope.querySelector(sel)) || document.querySelector(sel);
          if (cand && !cand.disabled) return cand;
        }
        return null;
      };
      const qaInlineFillBtn = e.target.closest?.('[data-qa-inline-fill]');
      if (qaInlineFillBtn) {
        const fillVal = String(qaInlineFillBtn.dataset.qaInlineFill || '').trim();
        const targetInp = resolveQaInlineReplyInput(qaInlineFillBtn);
        if (targetInp) {
          if (fillVal) {
            targetInp.value = fillVal;
            targetInp.dispatchEvent(new Event('input', { bubbles: true }));
          }
          targetInp.focus();
        }
        return;
      }
      const qaInlineFocusBtn = e.target.closest?.('[data-qa-inline-focus]');
      if (qaInlineFocusBtn) {
        const targetInp = resolveQaInlineReplyInput(qaInlineFocusBtn);
        if (targetInp) targetInp.focus();
        return;
      }
      const qaOptBtn = e.target.closest?.('[data-qa-opt]');
      if (qaOptBtn) {
        const form = qaOptBtn.closest('.ap-qa-form');
        if (form) {
          const key = form.dataset.qaKey || '';
          const st = _qaWizardStore.get(key);
          const lbl = qaOptBtn.dataset.qaLabel || '';
          const optIdxNum = Number(qaOptBtn.dataset.qaOpt || 0);
          const optIdStr = String(qaOptBtn.dataset.qaOptId || '').trim();
          const idx = Number(form.dataset.qaIdx || 0);
          const total = Number(form.dataset.qaTotal || 1);
          if (st && st.items[idx]) {
            st.items[idx].answer = lbl;
            st.items[idx].optionIndex = optIdxNum;
            st.items[idx].optionId = optIdStr;
            st.items[idx].custom = '';
            st.items[idx].skipped = false;
            if (idx < total - 1) {
              st.index = idx + 1;
              if (typeof render === 'function') render();
              return;
            }
          }
          form.querySelectorAll('[data-qa-opt]').forEach(b => {
            b.classList.toggle('is-selected', b === qaOptBtn);
          });
          const inp = form.querySelector('.ap-qa-custom-inp');
          if (inp) inp.value = '';
          const sendBtn = form.querySelector('.ap-qa-send-btn');
          if (sendBtn) sendBtn.classList.add('is-ready');
          if (form.dataset.qaKind === 'browser_auth' && total === 1 && optIdStr) {
            form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
          }
        }
      }
    });

    document.addEventListener('dblclick', e => {
      const qaOptBtn = e.target.closest?.('[data-qa-opt]');
      if (qaOptBtn) {
        const form = qaOptBtn.closest('.ap-qa-form');
        if (form) {
          const key = form.dataset.qaKey || '';
          const st = _qaWizardStore.get(key);
          const idx = Number(form.dataset.qaIdx || 0);
          const total = Number(form.dataset.qaTotal || 1);
          const lbl = qaOptBtn.dataset.qaLabel || '';
          if (st && st.items[idx]) {
            st.items[idx].answer = lbl;
            st.items[idx].optionIndex = Number(qaOptBtn.dataset.qaOpt);
            st.items[idx].optionId = qaOptBtn.dataset.qaOptId || '';
            st.items[idx].custom = '';
            st.items[idx].skipped = false;
          }
          if (idx >= total - 1) {
            form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
          }
        }
      }
    });

    document.addEventListener('input', e => {
      if (e.target?.classList?.contains('ap-qa-custom-inp')) {
        const form = e.target.closest('.ap-qa-form');
        const st = form ? _qaWizardStore.get(form.dataset.qaKey || '') : null;
        const idx = Number(form?.dataset?.qaIdx || 0);
        if (st && st.items[idx]) {
          st.items[idx].custom = e.target.value;
          st.items[idx].skipped = false;
          if (e.target.value) {
            st.items[idx].answer = '';
            delete st.items[idx].optionIndex;
            delete st.items[idx].optionId;
            form.querySelectorAll('[data-qa-opt].is-selected').forEach(b => b.classList.remove('is-selected'));
          }
          const anyAns = st.items.some(it => Boolean(String(it.custom || it.answer || '').trim()));
          const sendBtn = form.querySelector('.ap-qa-send-btn');
          if (sendBtn && idx >= st.items.length - 1) sendBtn.classList.toggle('is-ready', anyAns);
        }
        return;
      }
      const d = window._apGoalProposalDraft;
      if (!d || !e.target.closest?.('#goalLaunchForm')) return;
      if (e.target.dataset.gpCritTxt !== undefined) {
        const idx = Number(e.target.dataset.gpCritTxt);
        if (d.criteria[idx]) d.criteria[idx].text = e.target.value;
      } else if (e.target.dataset.gpCritChk !== undefined) {
        const idx = Number(e.target.dataset.gpCritChk);
        if (d.criteria[idx]) d.criteria[idx].checked = Boolean(e.target.checked);
      } else if (e.target.dataset.gpMsChk !== undefined) {
        const idx = Number(e.target.dataset.gpMsChk);
        if (d.milestones[idx]) d.milestones[idx].enabled = Boolean(e.target.checked);
      }
    });

    document.addEventListener('keydown', e => {
      if (!e.target?.classList?.contains('ap-qa-custom-inp')) return;
      if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
      if (typeof window.isImeEnter === 'function' && window.isImeEnter(e)) return;
      const form = e.target.closest('.ap-qa-form');
      if (!form) return;
      const idx = Number(form.dataset.qaIdx || 0);
      const total = Number(form.dataset.qaTotal || 1);
      if (idx < total - 1) {
        e.preventDefault();
        const st = _qaWizardStore.get(form.dataset.qaKey || '');
        if (st) {
          st.index = idx + 1;
          if (typeof render === 'function') render();
        }
      }
    });

    document.addEventListener('submit', async e => {
      const f = e.target;
      if (f?.classList?.contains('ap-qa-form')) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (f.dataset.busy === '1') return;
        const tid = f.dataset.qaTask || '';
        const rev = Number(f.dataset.qaRev || 1);
        const key = f.dataset.qaKey || '';
        const st = _qaWizardStore.get(key);
        const isDismissed = f.dataset.qaDismissed === '1';
        const isForceSubmit = f.dataset.qaForceSubmit === '1';
        delete f.dataset.qaDismissed;
        delete f.dataset.qaForceSubmit;

        const payload = { id: tid, revision: rev, question_id: f.dataset.qaQuestionId || '' };
        if (isDismissed) {
          payload.dismissed = true;
          payload.answer = '';
        } else if (st && st.items.length > 1) {
          const curIdx = Number(f.dataset.qaIdx || 0);
          const curCustom = String(f.elements.answer?.value || '').trim();
          if (st.items[curIdx] && curCustom) st.items[curIdx].custom = curCustom;
          const answersList = st.items.map(it => {
            const val = String(it.custom || it.answer || '').trim();
            const reply = { question: it.question, answer: val, skipped: !val || Boolean(it.skipped) };
            if (it.custom) reply.freeform = true;
            if (!it.custom && Number.isInteger(it.optionIndex)) {
              reply.option_index = it.optionIndex;
              if (it.optionId) reply.option_id = it.optionId;
            }
            return reply;
          });
          if (f.dataset.qaBound === '1' && answersList.some(a => a.skipped)) {
            st.index = answersList.findIndex(a => a.skipped);
            render();
            toast('请先答完剩下的问题，再接着原任务执行');
            return;
          }
          const hasAny = answersList.some(a => Boolean(a.answer));
          if (!hasAny && !isForceSubmit) {
            toast('请先选择选项或输入答复，或点「跳过」');
            f.querySelector('.ap-qa-custom-inp')?.focus();
            return;
          }
          payload.answers = answersList;
          payload.answer = answersList.filter(a => a.answer).map(a => `${a.question}\n${a.answer}`).join('\n\n');
          if (!hasAny) payload.dismissed = true;
        } else {
          const customTxt = String(f.elements.answer?.value || '').trim();
          const pickedItem = st?.items?.[0];
          const picked = pickedItem?.answer || '';
          const ans = customTxt || picked;
          if (!ans && !isForceSubmit) {
            toast(f.dataset.qaBound === '1' ? '请选择一个选项或输入回复' : '请选择一个选项或输入回复，或点「跳过」');
            f.querySelector('.ap-qa-custom-inp')?.focus();
            return;
          }
          payload.answer = ans;
          if (customTxt) payload.freeform = true;
          if (!customTxt && pickedItem) {
            if (Number.isInteger(pickedItem.optionIndex)) payload.option_index = pickedItem.optionIndex;
            if (pickedItem.optionId) payload.option_id = pickedItem.optionId;
          }
          if (!ans) payload.dismissed = true;
        }

        f.dataset.busy = '1';
        f.querySelectorAll('button').forEach(b => { b.disabled = true; });
        try {
          const ansRes = await api('/api/task/question/answer', payload);
          if (key) _qaWizardStore.delete(key);
          data = await api('/api/state');
          const [fresh] = await Promise.all([
            api('/api/task/' + tid),
            typeof refreshBotMatterDetailIfActive === 'function'
              ? refreshBotMatterDetailIfActive(tid, { quiet: false, silent: true, refreshWorkspace: true })
              : Promise.resolve(null),
          ]);
          if (typeof sessionTaskDetail !== 'undefined' && (sessionTarget?.id === tid || sessionTaskDetail?.id === tid || (typeof getBotEmbeddedTaskId === 'function' && getBotEmbeddedTaskId() === tid))) sessionTaskDetail = fresh;
          if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === tid) officeState.taskDetail = fresh;
          if (typeof editingTask !== 'undefined' && editingTask?.id === tid) editingTask = fresh;
          if (typeof refreshBotMatterDetailIfActive !== 'function' && (typeof page !== 'undefined' && (page === 'bot' || page === 'today')) && typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { keepSelection: true, quiet: true });
          if (typeof render === 'function') render();
          if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
          const nextStatus = String(ansRes?.task?.status || fresh?.status || '');
          toast(
            payload.dismissed
              ? '已跳过提问，按默认方案继续推进'
              : nextStatus === 'done'
                ? '已保留当前结果并完成交付'
                : nextStatus === 'publishing'
                  ? '已保留当前结果，等待授权目标交付'
                  : nextStatus === 'blocked'
                    ? '已记录答复，任务保持暂停'
                    : '已提交答复，任务恢复执行'
          );
        } catch (err) {
          toast(err?.message || '提交答复失败');
        } finally {
          delete f.dataset.busy;
          f.querySelectorAll('button').forEach(b => { b.disabled = false; });
        }
        return;
      }
      if (f?.id === 'goalProposeIntentForm') {
        e.preventDefault();
        e.stopImmediatePropagation();
        const fd = new FormData(f);
        await openGoalProposeFlow({
          line: String(fd.get('line') || _defaultLine()),
          intent: String(fd.get('intent') || ''),
          due: String(fd.get('due') || ''),
          autoSchedule: Boolean(f.elements.auto_schedule_review?.checked),
        });
        return;
      }
      if (f?.id === 'goalLaunchForm') {
        e.preventDefault();
        e.stopImmediatePropagation();
        const d = window._apGoalProposalDraft;
        if (!d || f.dataset.busy === '1') return;
        const fd = new FormData(f);
        const title = String(fd.get('title') || d.title).trim();
        if (!title) { toast('请填写目标标题'); return; }
        f.dataset.busy = '1';
        f.querySelectorAll('button').forEach(b => { b.disabled = true; });
        try {
          const res = await api('/api/goal/launch', {
            line: d.line,
            weekly_target: d.weekly_target,
            title,
            summary: d.summary,
            criteria: d.criteria,
            boundaries: d.boundaries,
            questions: d.questions,
            milestones: d.milestones,
            autonomy: d.autonomy,
            due: String(fd.get('due') || ''),
            auto_schedule_review: Boolean(f.elements.auto_schedule_review?.checked),
            request_id: d.request_id,
          });
          window._apGoalProposalDraft = null;
          data = await api('/api/state');
          if (typeof close === 'function') close();
          page = 'projects';
          _goalFilter = 'all';
          if (typeof render === 'function') render();
          if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
          toast(res.first_task_id ? '目标已立项，首个里程碑正在全自动推进' : '目标已立项');
        } catch (err) {
          toast(err?.message || '启动目标失败');
        } finally {
          delete f.dataset.busy;
          f.querySelectorAll('button').forEach(b => { b.disabled = false; });
        }
        return;
      }
      if (f?.id === 'goalEditForm') {
        e.preventDefault();
        e.stopImmediatePropagation();
        const fd = new FormData(f);
        const gid = f.dataset.goalId;
        const rev = Number(f.dataset.goalRev || 1);
        const lines = String(fd.get('metric') || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean);
        try {
          await api('/api/goal/update', {
            id: gid,
            revision: rev,
            title: String(fd.get('title') || ''),
            criteria: lines.map((txt, i) => ({ id: `c${i + 1}`, text: txt, checked: true })),
            autonomy: String(fd.get('autonomy') || 'auto'),
            due: String(fd.get('due') || ''),
            auto_schedule_review: Boolean(f.elements.auto_schedule_review?.checked),
          });
          data = await api('/api/state');
          if (typeof close === 'function') close();
          if (typeof render === 'function') render();
          toast('目标已更新');
        } catch (err) {
          toast(err?.message || '更新目标失败');
        }
      }
    });
  }

  window.AP_SLASH_COMMANDS = AP_SLASH_COMMANDS;
  window.slashTokenAtCursor = _slashTokenAtCursor;
  window.isSlashPopoverOpen = isSlashPopoverOpen;
  window.isSlashMenuSelectable = isSlashMenuSelectable;
  window.closeSlashPopover = closeSlashPopover;
  window.openSlashMenuFor = openSlashMenuFor;
  window.refreshOpenSlashPopover = refreshOpenSlashPopover;
  window.recordRecentSkillsFromText = recordRecentSkillsFromText;
  window.dispatchSlashCommand = dispatchSlashCommand;
  window.renderPlanConfirmCard = renderPlanConfirmCard;
  window.resolveTaskTodolist = resolveTaskTodolist;
  window.renderTaskTodolistCard = renderTaskTodolistCard;
  window.renderTaskQueueBar = renderTaskQueueBar;
  window.toggleTaskQueueCollapsed = toggleTaskQueueCollapsed;
  window.renderAgentQuestionCard = renderAgentQuestionCard;
  window.renderAgentQuestionProseHtml = renderAgentQuestionProseHtml;
  window.renderContextMeterPill = renderContextMeterPill;
  window.renderFootbarContextRing = renderFootbarContextRing;
  window.goalsView = goalsView;
  window.openGoalNewModal = openGoalNewModal;
  window.openGoalProposeFlow = openGoalProposeFlow;
  window.openGoalDetailModal = openGoalDetailModal;
  window.openGoalEditModal = openGoalEditModal;
  window.runGoalAction = runGoalAction;
})();
