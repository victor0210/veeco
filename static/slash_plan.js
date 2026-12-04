/* Unified Slash Commands, Plan Confirmation Form, and Goals 2.0 */
(function () {
  'use strict';

  const AP_SLASH_COMMANDS = [
    { name: 'queue', label: '/queue', argHint: '<后续指令>', desc: '加入运行队列，待当前回合完成后自动接续执行', badge: '排队', icon: 'clock', keywords: '排队 队列 等待 接续 queue' },
    { name: 'steer', label: '/steer', argHint: '<插话要求>', desc: '立即插话并调整当前任务方向（不排队等待）', badge: '立即插话', icon: 'bolt', keywords: '插话 转向 立即 打断 steer' },
    { name: 'plan', label: '/plan', argHint: '<任务需求>', desc: '只读梳理步骤并弹出方案确认卡片，批准后再动手', badge: '方案规划', icon: 'list', keywords: '规划 方案 只读 计划' },
    { name: 'goal', label: '/goal', argHint: '<一句话目标>', desc: '生成成功标准与里程碑，批准后全自动推进', badge: '目标模式', icon: 'target', keywords: '目标 里程碑 全自动' },
    { name: 'schedule', label: '/schedule', argHint: '<周期与事项>', desc: '创建一次或周期性定时任务', badge: '定时', icon: 'calendarCheck', keywords: '定时 周期 调度 cron' },
    { name: 'ask', label: '/ask', argHint: '<问题>', desc: '只读快速问答或调研分析，不改代码', badge: '只读', icon: 'chat', keywords: '问答 咨询 分析 只读' },
    { name: 'review', label: '/review', argHint: '[核查重点]', desc: '独立视角核查当前任务或交付物', badge: '验收', icon: 'eye', keywords: '核查 验收 评审 检查' },
    { name: 'compact', label: '/compact', argHint: '', desc: '压缩当前会话上下文，保留关键结论与待办', badge: '会话', icon: 'archive', keywords: '压缩 上下文 整理' },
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
    const rightTag = it.scope === 'project' ? (it.line_name || '项目') : '';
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
      ? `<div class="ap-slash-loading">正在加载本地 Skill 列表…</div>`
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
    const m = trimmed.match(/^\/([a-zA-Z_-]+)(?:\s+([\s\S]*))?$/);
    if (!m) return null;
    const cmd = m[1].toLowerCase();
    if (!AP_SLASH_COMMANDS.some(c => c.name === cmd)) return null;
    return { cmd, arg: String(m[2] || '').trim() };
  }

  function _clearComposerInput(ctx) {
    const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
    if (el) {
      el.value = '';
      el.style.height = '';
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
      el.focus();
      el.setSelectionRange?.(el.value.length, el.value.length);
      if (typeof autoGrowTextarea === 'function') autoGrowTextarea(el);
    }
    if (typeof toast === 'function') toast('请输入任务需求，例如：/plan 重构审批流');
  }

  async function _dispatchTaskWithFeedback(payload, ctx, toastMsg) {
    const targetLine = payload.line || _defaultLine();
    if (typeof ensureAgentReadyForAction === 'function') {
      if (!ensureAgentReadyForAction('执行此指令前，请先开启至少 1 个本机 Agent')) return;
    }
    const submitted = await api('/api/candidate/run', {
      ...payload,
      line: targetLine,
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
    } else if (typeof openSession === 'function') {
      await openSession('task', submitted.id);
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
      if (!arg) {
        toast('请在 /queue 后输入要排队接续的指令');
        const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
        if (el) el.focus();
        return true;
      }
      const qTid = ctx.taskId
        || (typeof activeStopTargetForOmni === 'function' ? activeStopTargetForOmni()?.id : '')
        || (data?.tasks || []).find(t => t.line === targetLine && ['running', 'queued', 'publishing', 'remote'].includes(t.status))?.id
        || '';
      const qTask = qTid ? (data?.tasks || []).find(t => t.id === qTid) : null;
      if (qTid && qTask && ['running', 'queued', 'publishing', 'remote'].includes(qTask.status)) {
        try {
          await api('/api/task/queue/add', { id: qTid, text: arg });
          _apQueueCollapsedTasks.delete(qTid);
          _clearComposerInput(ctx);
          data = await api('/api/state');
          const fresh = await api('/api/task/' + qTid);
          if (typeof sessionTaskDetail !== 'undefined' && sessionTarget?.id === qTid) sessionTaskDetail = fresh;
          if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === qTid) officeState.taskDetail = fresh;
          if (typeof editingTask !== 'undefined' && editingTask?.id === qTid) editingTask = fresh;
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
      if (!arg) {
        toast('请在 /steer 后输入要立即插话的内容');
        const el = ctx?.inputId ? document.getElementById(ctx.inputId) : null;
        if (el) el.focus();
        return true;
      }
      const sTid = ctx.taskId
        || (typeof activeStopTargetForOmni === 'function' ? activeStopTargetForOmni()?.id : '')
        || (data?.tasks || []).find(t => t.line === targetLine && ['running', 'queued', 'remote', 'paused', 'blocked', 'waiting'].includes(t.status))?.id
        || '';
      if (sTid && typeof submitOfficeSupplement === 'function') {
        _clearComposerInput(ctx);
        try {
          await submitOfficeSupplement(sTid, arg, { attachments: Array.isArray(ctx.attachments) ? ctx.attachments : [] });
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
        const res = await api('/api/task/followup', {
          id: ctx.followupTaskId,
          prompt: arg,
          exec_mode: 'full',
          plan_mode: true,
          ...(ctx.agent ? { agent: ctx.agent } : {}),
          revision: ctx.revision,
        });
        if (typeof clearWorkStreamOpen === 'function') clearWorkStreamOpen(ctx.followupTaskId);
        _clearComposerInput(ctx);
        data = await api('/api/state');
        const fresh = await api('/api/task/' + ctx.followupTaskId);
        if (typeof officeState !== 'undefined' && (ctx.source === 'officeBriefing' || officeState.briefingTaskId === ctx.followupTaskId)) {
          officeState.taskDetail = fresh;
          officeState.briefingTaskId = ctx.followupTaskId;
        }
        if (typeof sessionTaskDetail !== 'undefined' && sessionTarget?.id === ctx.followupTaskId) {
          sessionTaskDetail = fresh;
          if (typeof sessionTab !== 'undefined') sessionTab = 'process';
        }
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

  function renderTaskTodolistCard(t, detail) {
    if (!t || t.flow === 'archive' || t.flow === 'quick') return '';
    if (t.status === 'waiting' && t.reason === 'plan_confirm') return '';
    const todo = detail?.todolist || t.todolist;
    const items = Array.isArray(todo?.items) ? todo.items : [];
    if (!items.length) return '';
    if (todo?.source === 'heuristic' && items.length <= 3 && items.every(x => Number(x?.stage || 0) === 0)) {
      const steps = typeof taskPhases === 'function' ? taskPhases(t) : (typeof data !== 'undefined' && data?.flows?.[t.flow] ? data.flows[t.flow] : []);
      if (steps.length <= 1) return '';
    }

    const doneCount = items.filter(x => x.status === 'done' || x.status === 'skipped').length;
    const total = items.length;
    const brainLabel = String(todo.brain_label || '调度大脑').trim();
    const summaryText = String(todo.summary || '').trim();
    const isComplete = t.status === 'done';

    if (isComplete) {
      const isOpen = _openTodoCards.has(t.id);
      return `<details class="ap-todo-card is-complete" data-todo-done="${_esc(t.id)}" ${isOpen ? 'open' : ''}>` +
        `<summary class="ap-todo-complete-sum">` +
          `<span class="ap-todo-complete-l">${_todoStatusIconHtml('done')}<span>${_esc(brainLabel)}已完成 ${doneCount}/${total} 环节</span></span>` +
          `<span class="ap-todo-complete-chev" aria-hidden="true">›</span>` +
        `</summary>` +
        `<div class="ap-todo-complete-body">${_renderTodoRowsHtml(items)}</div>` +
      `</details>`;
    }

    return `<section class="ap-todo-card" data-todo-task="${_esc(t.id)}" data-todo-ver="${_esc(todo.version || 1)}" aria-label="调度任务拆解清单">` +
      `<header class="ap-todo-head">` +
        `<div class="ap-todo-head-l">` +
          `<span class="ap-todo-brain">${_esc(brainLabel)}</span>` +
          `${summaryText ? `<span class="ap-todo-summary">${_esc(summaryText)}</span>` : ''}` +
        `</div>` +
        `<span class="ap-todo-ratio">${doneCount}/${total}</span>` +
      `</header>` +
      `${_renderTodoRowsHtml(items)}` +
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
        <summary>已批准执行方案 · ${enabledSteps.length} 个步骤（${plan.autonomy === 'step_confirm' ? '关键节点提示' : '自动推进'}）›</summary>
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
              badge: '默认',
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
            <span>验收标准 (${draft.criteria.length})</span>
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
          <strong class="ap-plan-title">执行方案</strong>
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
              ${(q.options || []).map((opt, oi) => `<button type="button" class="ap-mcq-opt ${q.answer === opt.label ? 'is-selected' : ''}" data-plan-q="${qi}" data-plan-opt="${oi}">
                <span>${_esc(opt.label)}</span>
                ${opt.recommended ? '<span class="ap-rec-tag">推荐</span>' : ''}
              </button>`).join('')}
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
          <button type="button" class="btn-ghost btn-sm" data-plan-action="cancel">取消</button>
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
          const fresh = await api('/api/task/' + tid);
          if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === tid) officeState.taskDetail = fresh;
          if (typeof sessionTaskDetail !== 'undefined' && sessionTaskDetail?.id === tid) sessionTaskDetail = fresh;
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
      active: { label: '推进中', tone: 'run' },
      blocked: { label: '待拍板', tone: 'warn' },
      review: { label: '待终验', tone: 'ok' },
      paused: { label: '已暂停', tone: 'muted' },
      done: { label: '已达成', tone: 'ok' },
      archived: { label: '已归档', tone: 'muted' },
    }[st] || { label: '推进中', tone: 'run' };
  }

  function goalsView() {
    const allGoals = typeof scoped === 'function' ? scoped(data?.goals || []) : (data?.goals || []);
    const counts = {
      all: allGoals.filter(g => g.status !== 'archived').length,
      active: allGoals.filter(g => g.status === 'active').length,
      blocked: allGoals.filter(g => g.status === 'blocked' || g.status === 'review').length,
      done: allGoals.filter(g => g.status === 'done').length,
      archived: allGoals.filter(g => g.status === 'archived').length,
    };
    const filtered = allGoals.filter(g => {
      if (_goalFilter === 'all') return g.status !== 'archived';
      if (_goalFilter === 'active') return g.status === 'active';
      if (_goalFilter === 'blocked') return g.status === 'blocked' || g.status === 'review';
      if (_goalFilter === 'done') return g.status === 'done';
      if (_goalFilter === 'archived') return g.status === 'archived';
      return true;
    });

    const filterBar = `<div class="goals-toolbar">
      <div class="goals-filters">
        ${[
          ['all', `进行与待办 (${counts.all})`],
          ['active', `推进中 (${counts.active})`],
          ['blocked', `待拍板/终验 (${counts.blocked})`],
          ['done', `已达成 (${counts.done})`],
          ['archived', `已归档 (${counts.archived})`],
        ].map(([k, lbl]) => `<button type="button" class="goals-filter-pill ${_goalFilter === k ? 'is-active' : ''}" data-goal-filter="${k}">${_esc(lbl)}</button>`).join('')}
      </div>
    </div>`;

    const cardsHtml = filtered.map(g => {
      const st = _goalStatusMeta(g.status);
      const total = Math.max(1, Number(g.total_count || 0));
      const done = Math.min(total, Number(g.done_count || 0));
      const criteriaList = Array.isArray(g.criteria) ? g.criteria.slice(0, 3) : [];
      const activeChip = g.blocked_task_id
        ? `<button type="button" class="goal-live-chip is-warn" data-cmd="session" data-key="task:${_esc(g.blocked_task_id)}">遇卡点 · 点此拍板</button>`
        : (g.active_task_id
          ? `<button type="button" class="goal-live-chip" data-cmd="session" data-key="task:${_esc(g.active_task_id)}">推进中：${_esc(g.active_task_title || '查看子任务')}</button>`
          : '');
      const mainBtn = g.status === 'review'
        ? `<button type="button" class="primary btn-sm" data-cmd="goalaction" data-key="complete:${_esc(g.id)}">确认达成</button>
           <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">查看详情</button>
           <button type="button" class="btn-ghost btn-sm" data-cmd="goalreopen" data-key="${_esc(g.id)}">补充返工</button>`
        : (g.status === 'blocked' && g.blocked_task_id
          ? `<button type="button" class="primary btn-sm" data-cmd="session" data-key="task:${_esc(g.blocked_task_id)}">处理卡点</button>
             <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">查看详情</button>`
          : (g.status === 'paused'
            ? `<button type="button" class="primary btn-sm" data-cmd="goalaction" data-key="resume:${_esc(g.id)}">恢复推进</button>
               <button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">查看详情</button>`
            : `<button type="button" class="btn-ghost btn-sm" data-cmd="goaldetail" data-key="${_esc(g.id)}">查看详情</button>`));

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
            <button type="button" class="btn-ghost btn-sm" data-cmd="newgoal" data-key="${_esc(g.id)}">＋ 子任务</button>
          </div>
        </div>
      </article>`;
    }).join('');

    const dockHtml = typeof renderContextualAgentDock === 'function' ? renderContextualAgentDock('projects') : '';
    const bodyHtml = `<section class="page-pad goals-page has-ctx-dock">
      <div class="goals-main-body">
        ${filterBar}
        ${cardsHtml ? `<div class="grid goals-grid">${cardsHtml}</div>` : empty('尚无匹配的目标', '直接在下方输入一句话目标，系统会自动补全成功标准与推进里程碑，全程自主推进只在卡点或终验时叫你。')}
      </div>
      ${dockHtml}
    </section>`;
    return topbar('目标', button('新增目标', 'goal', '', 'primary')) + bodyHtml;
  }

  function openGoalNewModal(presetLine) {
    const chosenLine = presetLine || _defaultLine();
    const html = `<form id="goalProposeIntentForm" class="goal-intent-form">
      ${select('组织线', 'line', linePairs())}
      <label>你想达成什么目标？
        <textarea name="intent" rows="3" placeholder="用一句话说明期望结果即可，例如：在本周完成移动端任务验收体验优化并补齐回归测试" required maxlength="2000"></textarea>
      </label>
      <div class="goal-due-row">
        <label>复盘日期（可选）<input type="date" name="due"></label>
        <label class="goal-chk-inline"><input type="checkbox" name="auto_schedule_review" checked><span>到复盘日自动出进度复盘摘要</span></label>
      </div>
      <div class="modal-actions goal-intent-actions">
        <button type="button" class="btn-ghost" data-cmd="goaldirectsave">直接快速保存</button>
        <button type="submit" class="primary">AI 生成标准与里程碑</button>
      </div>
    </form>`;
    show('新建长期目标', html, { compact: true });
    if (typeof setVal === 'function') setVal('line', chosenLine);
  }

  async function openGoalProposeFlow({ line: targetLine, intent, due = '', autoSchedule = true } = {}) {
    const cleanLine = targetLine || _defaultLine();
    const cleanIntent = String(intent || '').trim();
    if (!cleanIntent) {
      openGoalNewModal(cleanLine);
      return;
    }
    show('正在生成目标立项卡', `<div class="goal-loading-box"><span class="hint">正在结合「${_esc(lineName(cleanLine))}」上下文反推成功标准、权限边界与里程碑…</span></div>`, { compact: true });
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

    const flowNames = { research: '调研', build: '研发', brief: '文稿', auto: '自动' };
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
              ${(q.options || []).map((opt, oi) => `<button type="button" class="ap-mcq-opt ${q.answer === opt.label ? 'is-selected' : ''}" data-gp-q="${qi}" data-gp-opt="${oi}">
                <span>${_esc(opt.label)}</span>
                ${opt.recommended ? '<span class="ap-rec-tag">推荐</span>' : ''}
              </button>`).join('')}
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
              <span class="chip">${_esc(flowNames[m.flow] || '自动')}</span>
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
        <label>复盘日期<input type="date" name="due" value="${_esc(draft.due)}"></label>
        <label class="goal-chk-inline"><input type="checkbox" name="auto_schedule_review" ${draft.auto_schedule_review ? 'checked' : ''}><span>到复盘日自动出复盘摘要</span></label>
      </div>

      <div class="modal-actions">
        <button type="button" class="btn-ghost" data-cmd="closemodal">取消</button>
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
          <strong>成功标准</strong>
          <ul class="goal-criteria-preview">${(g.criteria || []).map(c => `<li>${_ico('check')}<span>${_esc(c.text)}</span></li>`).join('')}</ul>
        </div>
        ${ms.length ? `<div class="goal-prop-sec">
          <strong>里程碑与关联任务</strong>
          <div class="ap-plan-step-list">${ms.map((m, i) => `<div class="ap-plan-step-row">
            <div class="ap-plan-step-main">
              <span class="ap-plan-step-title">${i + 1}. ${_esc(m.title)}</span>
              <span class="chip">${_esc({ pending: '待启动', running: '推进中', done: '已完成', blocked: '受阻' }[m.status] || m.status)}</span>
              ${m.task_id ? `<button type="button" class="btn-ghost btn-sm" data-cmd="session" data-key="task:${_esc(m.task_id)}">打开任务</button>` : ''}
            </div>
            ${m.excerpt ? `<div class="ap-plan-step-detail">${_esc(m.excerpt)}</div>` : ''}
          </div>`).join('')}</div>
        </div>` : ''}
        <div class="modal-actions">
          <button type="button" class="btn-ghost" data-cmd="goaledit" data-key="${_esc(g.id)}">编辑目标</button>
          ${g.status === 'review' ? `<button type="button" class="primary" data-cmd="goalaction" data-key="complete:${_esc(g.id)}">确认达成</button>` : ''}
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
          <label>复盘日期<input type="date" name="due" value="${_esc(g.due || '')}"></label>
          <label class="goal-chk-inline"><input type="checkbox" name="auto_schedule_review" ${g.schedule_id ? 'checked' : ''}><span>自动创建复盘任务</span></label>
        </div>
        <div class="modal-actions">
          <button type="button" class="btn-ghost" data-cmd="closemodal">取消</button>
          <button type="submit" class="primary">保存修改</button>
        </div>
      </form>`;
      show('编辑长期目标', html, { compact: true });
      if (typeof setVal === 'function') setVal('autonomy', g.autonomy || 'auto');
    } catch (err) {
      toast(err?.message || '读取目标失败');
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
        ? `<button type="button" class="ap-org-menu-item" role="menuitem" data-cmd="goalaction" data-key="unarchive:${_esc(g.id)}">${_ico('restore')}<span>取消归档</span></button>`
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
      if (typeof modal !== 'undefined' && modal?.open) close();
      if (typeof render === 'function') render();
      toast({
        pause: '目标已暂停推进',
        resume: '目标已恢复推进',
        complete: '已确认目标达成',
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
          <span class="ap-queue-pill-lbl">排队中</span>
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
        ${items.map((it) => `<div class="ap-queue-item" data-queue-id="${_esc(it.id)}">
          <span class="ap-queue-txt" title="${_esc(it.text)}">${_esc(it.text)}</span>
          <div class="ap-queue-acts">
            <button type="button" class="ap-queue-steer-btn" data-cmd="queuesteer" data-key="${_esc(t.id)}:${_esc(it.id)}" title="立即插话执行，不再排队等待">立即插话</button>
            <button type="button" class="ap-queue-icon-btn" data-cmd="queueedit" data-key="${_esc(t.id)}:${_esc(it.id)}" title="编辑排队指令" aria-label="编辑排队指令">${editIco}</button>
            <button type="button" class="ap-queue-icon-btn is-danger" data-cmd="queuedel" data-key="${_esc(t.id)}:${_esc(it.id)}" title="删除排队指令" aria-label="删除排队指令">${delIco}</button>
          </div>
        </div>`).join('')}
      </div>
    </section>`;
  }

  function renderAgentQuestionCard(t, detail) {
    const q = detail?.pending_question || t?.pending_question;
    if (!q || !q.question) return '';
    if (t.status !== 'waiting' || (t.reason && t.reason !== 'agent_question')) return '';
    const opts = Array.isArray(q.options) ? q.options : [];
    const rev = Number(detail?.revision ?? t?.revision ?? 1);
    return `<section class="ap-qa-card" data-qa-task="${_esc(t.id)}" data-qa-rev="${_esc(rev)}">
      <header class="ap-plan-head">
        <div class="ap-plan-head-l">
          <span class="ap-plan-pill is-ready">子代理请求确认</span>
          ${q.asked_by ? `<span class="chip">${_esc(q.asked_by)}</span>` : ''}
        </div>
        <span class="hint">回答后自动恢复执行</span>
      </header>
      <p class="ap-qa-question">${_esc(q.question)}</p>
      <form class="ap-qa-form" data-qa-task="${_esc(t.id)}" data-qa-rev="${_esc(rev)}">
        ${opts.length ? `<div class="ap-plan-q-opts">
          ${opts.map((opt, idx) => `<button type="button" class="ap-mcq-opt ${idx === 0 ? 'is-selected' : ''}" data-qa-opt="${idx}" data-qa-label="${_esc(opt.label)}">
            <span>${_esc(opt.label)}</span>
            ${opt.recommended ? '<span class="ap-rec-tag">推荐</span>' : ''}
          </button>`).join('')}
        </div>` : ''}
        <div class="ap-qa-input-row">
          <input type="text" class="ap-plan-inline-inp" name="answer" maxlength="2000" value="${opts.length ? _esc(opts[0].label) : ''}" placeholder="${opts.length ? '可直接点击上方选项，或在此输入自定义答复…' : '输入给执行节点的答复内容…'}">
          <button type="submit" class="primary btn-sm">提交并继续</button>
        </div>
      </form>
    </section>`;
  }

  function renderContextMeterPill(t, detail) {
    const meter = detail?.context_meter || t?.context_meter;
    if (!meter || !meter.max_tokens) return '';
    const toneCls = meter.status === 'high' ? 'is-high' : (meter.status === 'warn' ? 'is-warn' : '');
    const isActual = meter.source === 'actual';
    const srcLabel = isActual ? '实测' : '估算';
    const _engLbl = x => (typeof agentDisplayLabel === 'function' ? agentDisplayLabel(x) : x);
    const modelTip = meter.model ? ` · 模型 ${meter.model}` : '';
    const handoffTip = meter.engine_switched
      ? ` · 已从 ${_engLbl(meter.prev_engine)} 无损交接至 ${_engLbl(meter.current_engine)}`
      : '';
    const usedNum = Number(meter.used_tokens || 0);
    const maxNum = Number(meter.max_tokens || 0);
    const tipLines = [
      `当前上下文占用（${srcLabel}）：${usedNum.toLocaleString()} / ${maxNum.toLocaleString()} tokens（${meter.pct}%）${modelTip}${handoffTip}`,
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
      ? `<button type="button" class="ap-ctx-compact-btn" data-cmd="ctxcompact" data-key="${_esc(t.id)}" title="压缩历史对话节省上下文">压缩</button>`
      : '';
    return `<span class="ap-ctx-pill ${toneCls}" data-ctx-source="${isActual ? 'actual' : 'estimated'}" title="${_esc(tipLines.join('\n'))}">
      <span>${_esc(usedDisp)} / ${_esc(_formatTokCount(maxNum))} · ${_esc(meter.pct)}%</span>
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
      const qaOptBtn = e.target.closest?.('[data-qa-opt]');
      if (qaOptBtn) {
        const form = qaOptBtn.closest('.ap-qa-form');
        if (form) {
          form.querySelectorAll('[data-qa-opt]').forEach(b => b.classList.toggle('is-selected', b === qaOptBtn));
          const inp = form.querySelector('input[name="answer"]');
          if (inp) inp.value = qaOptBtn.dataset.qaLabel || '';
        }
      }
    });

    document.addEventListener('input', e => {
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

    document.addEventListener('submit', async e => {
      const f = e.target;
      if (f?.classList?.contains('ap-qa-form')) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (f.dataset.busy === '1') return;
        const tid = f.dataset.qaTask || '';
        const rev = Number(f.dataset.qaRev || 1);
        const ans = String(f.elements.answer?.value || '').trim();
        if (!ans) { toast('请输入或选择有效答复'); return; }
        f.dataset.busy = '1';
        f.querySelectorAll('button').forEach(b => { b.disabled = true; });
        try {
          await api('/api/task/question/answer', { id: tid, answer: ans, revision: rev });
          data = await api('/api/state');
          const fresh = await api('/api/task/' + tid);
          if (typeof sessionTaskDetail !== 'undefined' && sessionTarget?.id === tid) sessionTaskDetail = fresh;
          if (typeof officeState !== 'undefined' && officeState.taskDetail?.id === tid) officeState.taskDetail = fresh;
          if (typeof editingTask !== 'undefined' && editingTask?.id === tid) editingTask = fresh;
          if (typeof render === 'function') render();
          if (typeof scheduleNextRefresh === 'function') scheduleNextRefresh();
          toast('已提交答复，任务恢复执行');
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
  window.isSlashPopoverOpen = isSlashPopoverOpen;
  window.isSlashMenuSelectable = isSlashMenuSelectable;
  window.closeSlashPopover = closeSlashPopover;
  window.openSlashMenuFor = openSlashMenuFor;
  window.refreshOpenSlashPopover = refreshOpenSlashPopover;
  window.recordRecentSkillsFromText = recordRecentSkillsFromText;
  window.dispatchSlashCommand = dispatchSlashCommand;
  window.renderPlanConfirmCard = renderPlanConfirmCard;
  window.renderTaskTodolistCard = renderTaskTodolistCard;
  window.renderTaskQueueBar = renderTaskQueueBar;
  window.toggleTaskQueueCollapsed = toggleTaskQueueCollapsed;
  window.renderAgentQuestionCard = renderAgentQuestionCard;
  window.renderContextMeterPill = renderContextMeterPill;
  window.goalsView = goalsView;
  window.openGoalNewModal = openGoalNewModal;
  window.openGoalProposeFlow = openGoalProposeFlow;
  window.openGoalDetailModal = openGoalDetailModal;
  window.openGoalEditModal = openGoalEditModal;
  window.runGoalAction = runGoalAction;
})();
