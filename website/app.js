'use strict';

(function () {
  const APP = {
    lang: 'zh',
    theme: document.documentElement.getAttribute('data-default-theme') === 'light' ? 'light' : 'dark',
    stageMode: 'office',
    selectedWfStage: 4,
    selectedRole: 'dev',
    selectedMobileStep: 'pair',
    wfSimTimer: null,
    toastTimer: null,
    notchExpanded: false,
    notchPinned: false,
    cmdkOpen: false,
    cmdkActiveIdx: 0
  };

  const WF_STAGES = [
    {
      idx: '01',
      zh: '消息接收',
      en: 'Ingest',
      engine: 'Feishu / IMAP / Manual',
      promptZh: '按组织线绑定来源会话与邮箱，严格以 message_id 去重并留存原文快照，未定归属时留在收件箱。',
      promptEn: 'Ingest scoped Feishu threads, IMAP, or manual input deduplicated by message_id.',
      skills: ['feishu-group-ingest', 'imap-dedup']
    },
    {
      idx: '02',
      zh: '加工处理',
      en: 'Triage',
      engine: 'Gemini 2.5 Flash',
      promptZh: '识别是否为现有任务的续接线索或新待办候选，提取交付物、影响范围与紧急度，不跨线猜测。',
      promptEn: 'Classify clues into updates or new candidates within the same org line without cross-line guessing.',
      skills: ['line-triage-v1']
    },
    {
      idx: '03',
      zh: '目标定制',
      en: 'Goal Spec',
      engine: 'Claude Sonnet 4',
      promptZh: '将一句话意图反推为结构化成功标准、权限边界与连续里程碑，批准后方可自动推进。',
      promptEn: 'Convert one-line intent into success criteria, boundaries, and milestones pending approval.',
      skills: ['goals-2.0-propose']
    },
    {
      idx: '04',
      zh: '任务拆解',
      en: 'Plan',
      engine: 'Codex · high',
      promptZh: '在只读沙盒下拆解执行步骤与写文件风险清单，生成内联 Plan 确认卡供 CEO 勾选与增删验收项。',
      promptEn: 'Generate a read-only execution plan and risk checklist as an inline confirmation card.',
      skills: ['plan-readonly', 'task-todolist']
    },
    {
      idx: '05',
      zh: '任务执行',
      en: 'Execute',
      engine: 'Antigravity / Codex',
      promptZh: '锁定持久化产物工作区与隔离 Chrome 槽位，遇登录或验证码自动停靠并推送刘海桌宠与手机接管。',
      promptEn: 'Execute inside persistent artifact workspace and isolated Chrome slots; pause on auth gates.',
      skills: ['isolated-chrome-cdp', 'cua-driver']
    },
    {
      idx: '06',
      zh: '自动验收',
      en: 'Review',
      engine: 'Claude / 异构引擎',
      promptZh: '优先指派异构引擎对照验收标准与单元测试实证复核，不通过则带具体缺项退回重做。',
      promptEn: 'Cross-check deliverables against acceptance criteria and test evidence with a distinct engine.',
      skills: ['diff-auditor', 'sha256-verify']
    },
    {
      idx: '07',
      zh: '经验沉淀',
      en: 'Distill',
      engine: 'RSI + 知识回写',
      promptZh: '从返工自动提炼防踩坑检查项（3 次一次通过转正），并将经验按 ID 对账写回飞书/钉钉/Markdown。',
      promptEn: 'Distill guardrails from rework (promoted after 3 passes) and write back to Feishu/DingTalk/Markdown.',
      skills: ['rsi-distill', 'feishu-doc-sync']
    }
  ];

  const ROLE_SCENARIOS = {
    dev: {
      inputZh: ['GitHub Issue + 本地项目目录', '自动导入已有 Codex / Claude / Antigravity 项目上下文'],
      inputEn: ['GitHub Issue + Local Repo', 'Auto-imported Codex / Claude / Antigravity workspace context'],
      engineZh: ['Codex + 异构 Claude 复核', '自动避开写冲突并共享上下文卡'],
      engineEn: ['Codex + Claude Reviewer', 'Auto-queues file conflicts & shares context cards'],
      gateZh: ['Plan 确认卡 + 验收签收', '沙盒只读出方案，按钮批准才改代码与运行测试'],
      gateEn: ['Plan Card + Sign-Off', 'Read-only planning first; explicit click before edits'],
      outputZh: ['Diff 补丁 + 产物工作区', '单测实证归档，防踩坑检查项回写项目文档'],
      outputEn: ['Diff Patch + Artifacts', 'Archived test evidence & distilled guardrails']
    },
    ops: {
      inputZh: ['飞书群周报自动采集', '按消息 ID 去重并标出新增差异，跳过无关附件'],
      inputEn: ['Feishu Group Auto-Digest', 'Deduplicates by message ID and highlights new diffs'],
      engineZh: ['Antigravity + 隔离浏览器 #9301', '自动导出后台数据，遇验证码手机一键接管'],
      engineEn: ['Antigravity + Chrome #9301', 'Exports dashboard metrics; phone takeover on auth'],
      gateZh: ['周报线索预览卡', '核对新增反馈与目标文档，本人点「确认并派工」'],
      gateEn: ['Weekly Clue Preview Card', 'Review highlighted clues and click Confirm to dispatch'],
      outputZh: ['飞书文档回写 + 摘要回执', '按组织线隔离交付，绝不自动发往未授权群聊'],
      outputEn: ['Feishu Doc Writeback', 'Line-isolated delivery with SHA-256 receipt']
    },
    support: {
      inputZh: ['IMAP 客服邮箱 + 指定会话', '新工单进入对应业务线候选池，不混入其他客户'],
      inputEn: ['IMAP Support Inbox + Thread', 'Routes strictly into its org line without cross-leakage'],
      engineZh: ['Gemini / 独立模型 + 只读手册', '挂载团队只读支持手册检索规范答复'],
      engineEn: ['Gemini + Read-Only Playbook', 'Reads authorized support manual as scoped context'],
      gateZh: ['P1 待拍板草拟回复', '手机端确认回复内容与客户目标后才触发发送'],
      gateEn: ['P1 Draft Approval on Mobile', 'Explicit mobile sign-off required before sending'],
      outputZh: ['个人复盘本自动追加', '解决路径按经验 ID 对账追加到指定复盘文档'],
      outputEn: ['Personal Retro Writeback', 'Appends verified resolution steps idempotently']
    },
    indie: {
      inputZh: ['手机一句话 Goals 2.0', '随时用 iOS / Android 下发长期目标'],
      inputEn: ['One-Line Goal on Mobile', 'Launch Goals 2.0 anytime from iOS or Android'],
      engineZh: ['OpenRouter + Ollama 混合网关', '高难度用云端大模型，常规调研自动切本地模型'],
      engineEn: ['OpenRouter + Local Ollama', 'Frontier models for architecture, local models for drafts'],
      gateZh: ['刘海屏桌宠 + P0/P2 提醒', '仅阻塞接管或最终验收时打断，其余里程碑自动推进'],
      gateEn: ['Notch Pet + P0/P2 Alerts', 'Interrupts only for takeovers or final acceptance'],
      outputZh: ['多格式在线产物库', 'Markdown / CSV / 图片在线预览，全流程可追溯'],
      outputEn: ['Artifact Workspace Library', 'Preview Markdown, CSV, diffs, and images inline']
    }
  };

  function dict() {
    return (window.VEECO_I18N && window.VEECO_I18N[APP.lang]) || window.VEECO_I18N.zh;
  }

  function showToast(msg) {
    const el = document.getElementById('siteToast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(APP.toastTimer);
    APP.toastTimer = setTimeout(() => {
      el.hidden = true;
    }, 2400);
  }

  function applyTheme(theme) {
    APP.theme = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', APP.theme);
  }

  function applyLang(lang) {
    APP.lang = lang === 'en' ? 'en' : 'zh';
    document.documentElement.lang = APP.lang === 'en' ? 'en' : 'zh-CN';
    const d = dict();
    document.title = d.pageTitle;
    const metaDesc = document.querySelector('meta[name="description"]');
    if (metaDesc) metaDesc.setAttribute('content', d.metaDesc);

    document.querySelectorAll('[data-i18n]').forEach(el => {
      const key = el.getAttribute('data-i18n');
      if (d[key] !== undefined) el.textContent = d[key];
    });
    document.querySelectorAll('[data-i18n-aria]').forEach(el => {
      const key = el.getAttribute('data-i18n-aria');
      if (d[key] !== undefined) el.setAttribute('aria-label', d[key]);
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
      const key = el.getAttribute('data-i18n-placeholder');
      if (d[key] !== undefined) el.setAttribute('placeholder', d[key]);
    });

    if (window.VeecoPreview) {
      window.VeecoPreview.setLang(APP.lang);
    }
    renderNotchDrawer();
    renderWorkflowHub();
    renderRoleScenario();
    renderMobilePreview();
    renderSkinGallery();
    if (APP.cmdkOpen) renderCmdkResults();
    updateQuickSkinLabels();
    updateCrumbLabel();
  }

  function renderMobilePreview() {
    const panel = document.getElementById('mobilePreviewPanel');
    if (!panel) return;
    const d = dict();
    const step = APP.selectedMobileStep || 'pair';
    const captionEl = document.getElementById('mobilePreviewCaption');
    const kickerEl = document.getElementById('mobilePreviewKicker');
    const titleEl = document.getElementById('mobilePreviewTitle');
    const bodyEl = document.getElementById('mobilePreviewBody');
    if (!kickerEl || !titleEl || !bodyEl) return;

    const specs = {
      pair: {
        kicker: '01 · SCAN TO PAIR',
        title: d.ph1Title,
        cap: d.mob1Cap,
        html: `
          <div class="mob-demo-pair">
            <div class="p-qr" aria-hidden="true"></div>
            <div class="mob-demo-meta">
              <span class="p-chip mono">https://192.168.1.24:8766</span>
              <small>${d.ph1Note}</small>
            </div>
          </div>`
      },
      inbox: {
        kicker: '02 · INBOX ZERO',
        title: d.ph2Title,
        cap: d.mob2Cap,
        html: `
          <div class="mob-demo-list">
            <div class="p-card is-p0"><b>${d.ph2P0}</b><span>${d.ph2P0Sub}</span></div>
            <div class="p-card is-p1"><b>${d.ph2P1}</b><span>${d.ph2P1Sub}</span></div>
            <div class="p-card is-p2"><b>${d.ph2P2}</b><span>${d.ph2P2Sub}</span></div>
          </div>`
      },
      takeover: {
        kicker: '03 · LIVE TAKEOVER',
        title: 'Chrome #9301',
        cap: d.mob3Cap,
        html: `
          <div class="mob-demo-takeover">
            <div class="p-browser-box"><span>${d.ph3View}</span><small>${d.ph3Sub}</small></div>
            <div class="p-btn-ok">${d.ph3Btn}</div>
          </div>`
      },
      weekly: {
        kicker: '04 · FEISHU WEEKLY',
        title: d.ph4Title,
        cap: d.mob4Cap,
        html: `
          <div class="mob-demo-list">
            <div class="p-clue">${d.ph4Clue1}</div>
            <div class="p-clue">${d.ph4Clue2}</div>
            <div class="p-btn-dark">${d.ph4Btn}</div>
          </div>`
      },
      goals: {
        kicker: '05 · GOALS 2.0',
        title: d.ph5Title,
        cap: d.mob5Cap,
        html: `
          <div class="mob-demo-list">
            <div class="p-milestone is-done">${d.ph5M1}</div>
            <div class="p-milestone is-run">${d.ph5M2}</div>
            <div class="p-milestone">${d.ph5M3}</div>
          </div>`
      }
    };
    const item = specs[step] || specs.pair;
    kickerEl.textContent = item.kicker;
    titleEl.textContent = item.title;
    bodyEl.innerHTML = item.html;
    if (captionEl) captionEl.textContent = item.cap;
  }

  function updateCrumbLabel() {
    const d = dict();
    const lbl = document.getElementById('wbActiveViewLabel');
    if (!lbl) return;
    const map = { office: d.modeOffice, workflow: d.modeWorkflow, session: d.modeSession };
    lbl.textContent = map[APP.stageMode] || d.modeOffice;
  }

  function updateQuickSkinLabels() {
    if (!window.VeecoPreview) return;
    const catalog = window.VeecoPreview.SKIN_CATALOG;
    document.querySelectorAll('[data-quick-skin]').forEach(btn => {
      const id = btn.getAttribute('data-quick-skin');
      const skin = catalog.find(s => s.id === id);
      if (skin) btn.textContent = APP.lang === 'zh' ? skin.nameZh : skin.nameEn;
    });
  }

  function setStageMode(mode) {
    APP.stageMode = mode;
    document.querySelectorAll('[data-stage-mode]').forEach(btn => {
      const active = btn.getAttribute('data-stage-mode') === mode;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    const panels = {
      office: document.getElementById('stagePanelOffice'),
      workflow: document.getElementById('stagePanelWorkflow'),
      session: document.getElementById('stagePanelSession')
    };
    Object.entries(panels).forEach(([k, el]) => {
      if (!el) return;
      const on = k === mode;
      el.hidden = !on;
      el.classList.toggle('is-active', on);
    });
    updateCrumbLabel();
  }

  function setNotchExpanded(expanded) {
    APP.notchExpanded = Boolean(expanded);
    const drawer = document.getElementById('heroNotchDrawer');
    const toggle = document.getElementById('heroNotchToggle');
    if (drawer) drawer.hidden = !APP.notchExpanded;
    if (toggle) toggle.setAttribute('aria-expanded', APP.notchExpanded ? 'true' : 'false');
  }

  function renderNotchDrawer() {
    const body = document.getElementById('heroNotchBody');
    if (!body || !window.VeecoPreview) return;
    const d = dict();
    const previewState = window.VeecoPreview.getState();
    const desks = previewState.desks;

    const attention = desks.filter(x => x.status === 'blocked');
    const running = desks.filter(x => x.status === 'running');
    const review = desks.filter(x => x.status === 'done');

    body.innerHTML = '';

    if (!attention.length && !running.length && !review.length) {
      const empty = document.createElement('div');
      empty.className = 'notch-row';
      empty.innerHTML = `<div class="notch-row-info"><strong>${APP.lang === 'zh' ? '当前全部工位空闲休息中' : 'All desks currently idle'}</strong><span>${APP.lang === 'zh' ? '派工或遇到阻塞时刘海小人会自动唤醒' : 'Notch agents wake automatically on dispatch or alerts'}</span></div>`;
      body.appendChild(empty);
      return;
    }

    function addGroup(label, items, cls, type) {
      if (!items.length) return;
      const lbl = document.createElement('div');
      lbl.className = 'notch-group-lbl';
      lbl.textContent = label;
      body.appendChild(lbl);
      items.forEach(item => {
        const row = document.createElement('div');
        row.className = `notch-row ${cls}`;

        const info = document.createElement('div');
        info.className = 'notch-row-info';
        const t = document.createElement('strong');
        t.textContent = APP.lang === 'zh' ? item.titleZh : item.titleEn;
        const s = document.createElement('span');
        s.textContent = `${item.seat} ${item.agent} · ${item.elapsed}`;
        info.append(t, s);

        const acts = document.createElement('div');
        acts.className = 'notch-row-acts';

        if (type === 'review') {
          const acc = document.createElement('button');
          acc.type = 'button';
          acc.className = 'notch-act-btn is-accept';
          acc.textContent = d.notchAcceptBtn;
          acc.addEventListener('click', (ev) => {
            ev.stopPropagation();
            window.VeecoPreview.acceptDesk(item.id);
            renderNotchDrawer();
            showToast(APP.lang === 'zh' ? `已通过刘海屏验收 ${item.seat}` : `Accepted ${item.seat} from Notch Pet`);
          });
          acts.appendChild(acc);
        }

        const focus = document.createElement('button');
        focus.type = 'button';
        focus.className = 'notch-act-btn';
        focus.textContent = d.notchFocusBtn;
        focus.addEventListener('click', () => {
          setStageMode('office');
          APP.notchPinned = false;
          setNotchExpanded(false);
          window.VeecoPreview.focusDesk(item.id);
        });
        acts.appendChild(focus);

        row.append(info, acts);
        body.appendChild(row);
      });
    }

    addGroup(d.notchGroupAttention, attention, 'is-attention', 'attention');
    addGroup(d.notchGroupRunning, running, '', 'running');
    addGroup(d.notchGroupReview, review, 'is-review', 'review');
  }

  function renderDeskBubble(desk) {
    const bubble = document.getElementById('officeBriefingBubble');
    if (!bubble) return;
    if (!desk) {
      bubble.hidden = true;
      return;
    }
    const d = dict();
    document.getElementById('briefingSeat').textContent = desk.seat;
    document.getElementById('briefingLine').textContent = APP.lang === 'zh' ? desk.lineZh : desk.lineEn;
    const statusMap = {
      running: APP.lang === 'zh' ? '运行中' : 'Running',
      blocked: APP.lang === 'zh' ? '待接管' : 'Blocked',
      done: APP.lang === 'zh' ? '待验收' : 'Review',
      idle: APP.lang === 'zh' ? '休息区待命' : 'Idle'
    };
    document.getElementById('briefingStatus').textContent = statusMap[desk.status] || desk.status;
    document.getElementById('briefingTitle').textContent = APP.lang === 'zh' ? desk.titleZh : desk.titleEn;
    document.getElementById('briefingSummary').textContent = APP.lang === 'zh' ? desk.summaryZh : desk.summaryEn;
    document.getElementById('briefingMeta').textContent = `${desk.agent} · ${desk.elapsed}`;

    const acts = document.getElementById('briefingActions');
    acts.innerHTML = '';
    if (desk.status === 'blocked') {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'briefing-act is-primary';
      btn.textContent = d.officeTakeoverBtn;
      btn.addEventListener('click', () => {
        setStageMode('session');
        bubble.hidden = true;
      });
      acts.appendChild(btn);
    } else if (desk.status === 'done') {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'briefing-act is-primary';
      btn.textContent = d.officeAcceptBtn;
      btn.addEventListener('click', () => {
        window.VeecoPreview.acceptDesk(desk.id);
        renderNotchDrawer();
        renderDeskBubble(desk);
      });
      acts.appendChild(btn);
    } else {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'briefing-act';
      btn.textContent = d.officeInspectBtn;
      btn.addEventListener('click', () => {
        setStageMode('session');
        bubble.hidden = true;
      });
      acts.appendChild(btn);
    }
    bubble.hidden = false;
  }

  function renderWorkflowHub(simStepIdx) {
    const track = document.getElementById('wfTrack');
    const ins = document.getElementById('wfInspector');
    if (!track || !ins) return;
    const d = dict();

    track.innerHTML = '';
    WF_STAGES.forEach((st, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'wf-node';
      if (idx === APP.selectedWfStage) btn.classList.add('is-selected');
      if (typeof simStepIdx === 'number') {
        if (idx < simStepIdx) btn.classList.add('is-sim-done');
        if (idx === simStepIdx) btn.classList.add('is-sim-active');
      }
      btn.innerHTML = `
        <span class="wf-node-idx">${st.idx}</span>
        <span class="wf-node-name">${APP.lang === 'zh' ? st.zh : st.en}</span>
        <span class="wf-node-eng">${st.engine}</span>
      `;
      btn.addEventListener('click', () => {
        APP.selectedWfStage = idx;
        renderWorkflowHub();
      });
      track.appendChild(btn);
    });

    const cur = WF_STAGES[APP.selectedWfStage] || WF_STAGES[0];
    ins.innerHTML = `
      <div>
        <div class="wf-ins-head">
          <span class="wf-ins-pill">${cur.idx} · ${APP.lang === 'zh' ? cur.zh : cur.en}</span>
          <span class="mono">${cur.engine}</span>
        </div>
        <h4>${d.wfPromptLabel}</h4>
        <p>${APP.lang === 'zh' ? cur.promptZh : cur.promptEn}</p>
      </div>
      <div>
        <h4>${d.wfSkillsLabel}</h4>
        <div class="wf-skills-list">
          ${cur.skills.map(s => `<span class="wf-skill-tag">${s}</span>`).join('')}
        </div>
      </div>
    `;
  }

  function runWorkflowSimulation() {
    const btn = document.getElementById('wfSimBtn');
    const d = dict();
    clearInterval(APP.wfSimTimer);
    let step = 0;
    if (btn) btn.textContent = d.wfSimRunning;
    renderWorkflowHub(step);
    APP.wfSimTimer = setInterval(() => {
      step += 1;
      APP.selectedWfStage = Math.min(step, WF_STAGES.length - 1);
      if (step >= WF_STAGES.length) {
        clearInterval(APP.wfSimTimer);
        renderWorkflowHub(WF_STAGES.length);
        if (btn) btn.textContent = d.wfSimDone;
        setTimeout(() => {
          if (btn) btn.textContent = dict().wfSimBtn;
        }, 2200);
        return;
      }
      renderWorkflowHub(step);
    }, 360);
  }

  function renderRoleScenario() {
    const card = document.getElementById('roleScenarioCard');
    if (!card) return;
    const d = dict();
    const sc = ROLE_SCENARIOS[APP.selectedRole] || ROLE_SCENARIOS.dev;
    const suffix = APP.lang === 'zh' ? 'Zh' : 'En';
    const blocks = [
      { lbl: d.roleInputLabel, pair: sc['input' + suffix] },
      { lbl: d.roleEngineLabel, pair: sc['engine' + suffix] },
      { lbl: d.roleGateLabel, pair: sc['gate' + suffix] },
      { lbl: d.roleOutputLabel, pair: sc['output' + suffix] }
    ];
    card.innerHTML = blocks.map(b => `
      <div class="role-step">
        <span class="role-step-lbl">${b.lbl}</span>
        <strong>${b.pair[0]}</strong>
        <p>${b.pair[1]}</p>
      </div>
    `).join('');
  }

  function renderSkinGallery() {
    const grid = document.getElementById('skinGalleryGrid');
    if (!grid || !window.VeecoPreview) return;
    const d = dict();
    const catalog = window.VeecoPreview.SKIN_CATALOG;
    const currentSkin = window.VeecoPreview.getState().skinId;

    grid.innerHTML = '';
    catalog.forEach(skin => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'skin-card' + (skin.id === currentSkin ? ' is-selected' : '');
      btn.setAttribute('data-skin-card', skin.id);

      const canvas = document.createElement('canvas');
      canvas.setAttribute('data-skin-thumb', skin.id);
      canvas.height = 148;

      const meta = document.createElement('div');
      meta.className = 'skin-card-meta';
      const title = document.createElement('strong');
      title.textContent = APP.lang === 'zh' ? skin.nameZh : skin.nameEn;
      const tag = document.createElement('span');
      tag.textContent = skin.category === 'dark' ? d.skinTagDark : d.skinTagLight;
      meta.append(title, tag);

      btn.append(canvas, meta);
      btn.addEventListener('click', () => {
        selectSkin(skin.id);
        showToast(d.toastSkinApplied + (APP.lang === 'zh' ? skin.nameZh : skin.nameEn));
      });
      grid.appendChild(btn);
    });

    window.VeecoPreview.renderSkinThumbnails();
  }

  function selectSkin(skinId) {
    if (!window.VeecoPreview) return;
    window.VeecoPreview.setSkin(skinId);
    document.querySelectorAll('[data-quick-skin]').forEach(b => {
      b.classList.toggle('is-active', b.getAttribute('data-quick-skin') === skinId);
    });
    document.querySelectorAll('[data-skin-card]').forEach(b => {
      b.classList.toggle('is-selected', b.getAttribute('data-skin-card') === skinId);
    });
  }

  function bindEvents() {
    // Theme toggle
    const themeBtn = document.getElementById('themeToggleBtn');
    if (themeBtn) {
      themeBtn.addEventListener('click', () => {
        applyTheme(APP.theme === 'dark' ? 'light' : 'dark');
      });
    }

    // Language toggle
    const langBtn = document.getElementById('langToggleBtn');
    if (langBtn) {
      langBtn.addEventListener('click', () => {
        applyLang(APP.lang === 'zh' ? 'en' : 'zh');
      });
    }
    document.querySelectorAll('[data-lang-toggle]').forEach(btn => {
      btn.addEventListener('click', () => {
        applyLang(APP.lang === 'zh' ? 'en' : 'zh');
      });
    });

    // Notch Pet toggle & hover
    const notchToggle = document.getElementById('heroNotchToggle');
    const notchHint = document.getElementById('notchHintTrigger');
    const notchHost = document.getElementById('heroNotchHost');
    if (notchToggle) {
      notchToggle.addEventListener('click', (e) => {
        e.stopPropagation();
        APP.notchPinned = !APP.notchPinned;
        setNotchExpanded(APP.notchPinned);
      });
    }
    if (notchHint) {
      notchHint.addEventListener('click', (e) => {
        e.stopPropagation();
        APP.notchPinned = !APP.notchPinned;
        setNotchExpanded(APP.notchPinned);
      });
    }
    if (notchHost) {
      notchHost.addEventListener('mouseenter', () => {
        if (!APP.notchPinned) setNotchExpanded(true);
      });
      notchHost.addEventListener('mouseleave', () => {
        if (!APP.notchPinned) setNotchExpanded(false);
      });
    }

    // Notch mode switcher buttons
    document.querySelectorAll('[data-notch-mode]').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const mode = btn.getAttribute('data-notch-mode');
        document.querySelectorAll('[data-notch-mode]').forEach(b => {
          b.classList.toggle('is-active', b.getAttribute('data-notch-mode') === mode);
        });
        if (window.VeecoPreview) {
          window.VeecoPreview.setNotchMode(mode);
          renderNotchDrawer();
        }
        showToast(dict().toastNotchDemo);
      });
    });

    // Stage mode switcher
    document.querySelectorAll('[data-stage-mode]').forEach(btn => {
      btn.addEventListener('click', () => {
        setStageMode(btn.getAttribute('data-stage-mode'));
      });
    });

    // Header jump-to-mode link
    document.querySelectorAll('[data-jump-mode]').forEach(link => {
      link.addEventListener('click', () => {
        setStageMode(link.getAttribute('data-jump-mode'));
      });
    });

    // Quick skin chips
    document.querySelectorAll('[data-quick-skin]').forEach(btn => {
      btn.addEventListener('click', () => {
        selectSkin(btn.getAttribute('data-quick-skin'));
      });
    });

    // Close briefing bubble
    const closeBubble = document.getElementById('briefingCloseBtn');
    if (closeBubble) {
      closeBubble.addEventListener('click', () => {
        document.getElementById('officeBriefingBubble').hidden = true;
      });
    }

    // Workflow simulator
    const simBtn = document.getElementById('wfSimBtn');
    if (simBtn) simBtn.addEventListener('click', runWorkflowSimulation);

    // Session takeover interactive buttons
    const takeoverPreviewBtn = document.getElementById('sessTakeoverPreviewBtn');
    const resumeBtn = document.getElementById('sessResumeBtn');
    if (takeoverPreviewBtn) {
      takeoverPreviewBtn.addEventListener('click', () => {
        const badge = document.getElementById('sessTakeoverBadge');
        const txt = document.getElementById('sessTakeoverViewportText');
        if (badge) badge.textContent = 'INTERACTIVE';
        if (txt) {
          txt.textContent = APP.lang === 'zh'
            ? '实时接管中 · 鼠标点击经坐标映射直接送入隔离槽位 #9301'
            : 'Live takeover active · Clicks forward directly to isolated Chrome #9301';
        }
      });
    }
    if (resumeBtn) {
      resumeBtn.addEventListener('click', () => {
        const d = dict();
        const badge = document.getElementById('sessTakeoverBadge');
        const title = document.getElementById('sessTakeoverTitle');
        const step2 = document.getElementById('sessTodoStep2');
        if (badge) {
          badge.textContent = 'RESUMED';
          badge.classList.add('is-ok');
        }
        if (title) title.textContent = d.sessResumedMsg;
        if (step2) {
          step2.classList.remove('is-active');
          step2.classList.add('is-done');
          const mark = step2.querySelector('.todo-mark');
          if (mark) mark.textContent = '✓';
        }
        if (window.VeecoPreview) {
          window.VeecoPreview.resumeDesk('desk-2');
          renderNotchDrawer();
        }
        showToast(APP.lang === 'zh' ? '已交回执行节点继续完成导出' : 'Handed back to worker');
      });
    }

    // Role scenario tabs
    document.querySelectorAll('[data-role]').forEach(btn => {
      btn.addEventListener('click', () => {
        APP.selectedRole = btn.getAttribute('data-role');
        document.querySelectorAll('[data-role]').forEach(b => {
          const active = b.getAttribute('data-role') === APP.selectedRole;
          b.classList.toggle('is-active', active);
          b.setAttribute('aria-selected', active ? 'true' : 'false');
        });
        renderRoleScenario();
      });
    });

    // Mobile companion stepped showcase
    document.querySelectorAll('[data-mobile-step]').forEach(btn => {
      btn.addEventListener('click', () => {
        APP.selectedMobileStep = btn.getAttribute('data-mobile-step') || 'pair';
        document.querySelectorAll('[data-mobile-step]').forEach(b => {
          const active = b.getAttribute('data-mobile-step') === APP.selectedMobileStep;
          b.classList.toggle('is-active', active);
          b.setAttribute('aria-selected', active ? 'true' : 'false');
        });
        renderMobilePreview();
      });
    });

    // Mobile navigation sheet toggle
    const navMenuBtn = document.getElementById('navMenuBtn');
    const mobileNavDrawer = document.getElementById('mobileNavDrawer');
    if (navMenuBtn && mobileNavDrawer) {
      navMenuBtn.addEventListener('click', () => {
        const nextOpen = mobileNavDrawer.hidden;
        mobileNavDrawer.hidden = !nextOpen;
        navMenuBtn.setAttribute('aria-expanded', nextOpen ? 'true' : 'false');
      });
      mobileNavDrawer.querySelectorAll('a').forEach(link => {
        link.addEventListener('click', () => {
          mobileNavDrawer.hidden = true;
          navMenuBtn.setAttribute('aria-expanded', 'false');
        });
      });
    }

    // Copy CLI buttons
    document.querySelectorAll('.dl-copy-btn').forEach(btn => {
      btn.addEventListener('click', async () => {
        const cmd = btn.getAttribute('data-copy-cmd') || '';
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(cmd);
          }
        } catch (_) {}
        btn.setAttribute('data-state', 'success');
        clearTimeout(btn._stateTimer);
        btn._stateTimer = setTimeout(() => {
          btn.removeAttribute('data-state');
        }, 1800);
        showToast((APP.lang === 'zh' ? '已复制命令：' : 'Copied: ') + cmd);
      });
    });

    // Feedback modal
    const dlg = document.getElementById('feedbackDialog');
    const openBtn = document.getElementById('openFeedbackBtn');
    const closeBtn = document.getElementById('closeFeedbackBtn');
    const cancelBtn = document.getElementById('cancelFeedbackBtn');
    const form = document.getElementById('feedbackForm');

    if (openBtn && dlg) {
      openBtn.addEventListener('click', () => dlg.showModal());
    }
    if (closeBtn && dlg) closeBtn.addEventListener('click', () => dlg.close());
    if (cancelBtn && dlg) cancelBtn.addEventListener('click', () => dlg.close());
    if (dlg) {
      dlg.addEventListener('click', (e) => {
        if (e.target === dlg) dlg.close();
      });
    }
    if (form && dlg) {
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        const d = dict();
        dlg.close();
        form.reset();
        showToast(d.modalThanksTitle);
      });
    }

    // Close notch drawer when clicking outside
    document.addEventListener('click', (e) => {
      if (APP.notchExpanded && notchHost && !notchHost.contains(e.target)) {
        APP.notchPinned = false;
        setNotchExpanded(false);
      }
    });

    // ⌘K command palette
    initCmdk();
  }

  function getCmdkCommands() {
    const d = dict();
    const isZh = APP.lang === 'zh';
    return [
      { id: 'nav-office', group: d.cmdkGroupNav, title: d.modeOffice, hint: '#heroStage', run: () => { setStageMode('office'); document.getElementById('heroStage')?.scrollIntoView({ behavior: 'smooth' }); } },
      { id: 'nav-wf', group: d.cmdkGroupNav, title: d.modeWorkflow, hint: '#heroStage', run: () => { setStageMode('workflow'); document.getElementById('heroStage')?.scrollIntoView({ behavior: 'smooth' }); } },
      { id: 'nav-sess', group: d.cmdkGroupNav, title: d.modeSession, hint: '#heroStage', run: () => { setStageMode('session'); document.getElementById('heroStage')?.scrollIntoView({ behavior: 'smooth' }); } },
      { id: 'nav-cap', group: d.cmdkGroupNav, title: d.navCap, hint: '#capabilities', run: () => document.getElementById('capabilities')?.scrollIntoView({ behavior: 'smooth' }) },
      { id: 'nav-mob', group: d.cmdkGroupNav, title: d.navMobile, hint: '#mobile', run: () => document.getElementById('mobile')?.scrollIntoView({ behavior: 'smooth' }) },
      { id: 'nav-skins', group: d.cmdkGroupNav, title: d.navSkins, hint: '#skins', run: () => document.getElementById('skins')?.scrollIntoView({ behavior: 'smooth' }) },
      { id: 'nav-dl', group: d.cmdkGroupNav, title: d.navDl, hint: '#download', run: () => document.getElementById('download')?.scrollIntoView({ behavior: 'smooth' }) },
      { id: 'act-theme', group: d.cmdkGroupAction, title: d.themeTip, hint: 'T', run: () => applyTheme(APP.theme === 'dark' ? 'light' : 'dark') },
      { id: 'act-lang', group: d.cmdkGroupAction, title: isZh ? 'Switch to English' : '切换中文', hint: 'L', run: () => applyLang(APP.lang === 'zh' ? 'en' : 'zh') },
      { id: 'act-skin-oak', group: d.cmdkGroupAction, title: isZh ? '切换皮肤：暖木工作室' : 'Skin: Warm Oak Studio', hint: 'skin', run: () => { selectSkin('builtin-warm-oak'); setStageMode('office'); } },
      { id: 'act-skin-matcha', group: d.cmdkGroupAction, title: isZh ? '切换皮肤：京都抹茶茶室' : 'Skin: Kyoto Matcha', hint: 'skin', run: () => { selectSkin('builtin-kyoto-matcha'); setStageMode('office'); } },
      { id: 'act-v2', group: d.cmdkGroupAction, title: d.verSwitchB, hint: 'v2.html', run: () => { window.location.href = './v2.html'; } }
    ];
  }

  let filteredCmds = [];

  function renderCmdkResults() {
    const list = document.getElementById('cmdkResults');
    const input = document.getElementById('cmdkInput');
    if (!list) return;
    const d = dict();
    const q = (input ? input.value : '').trim().toLowerCase();
    const all = getCmdkCommands();
    filteredCmds = q ? all.filter(c => c.title.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q)) : all;
    if (APP.cmdkActiveIdx >= filteredCmds.length) APP.cmdkActiveIdx = 0;

    list.innerHTML = '';
    if (!filteredCmds.length) {
      const empty = document.createElement('p');
      empty.className = 'cmdk-empty';
      empty.textContent = d.cmdkEmpty;
      list.appendChild(empty);
      return;
    }

    let lastGroup = null;
    filteredCmds.forEach((cmd, idx) => {
      if (cmd.group !== lastGroup) {
        lastGroup = cmd.group;
        const g = document.createElement('p');
        g.className = 'cmdk-group';
        g.textContent = cmd.group;
        list.appendChild(g);
      }
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cmdk-item' + (idx === APP.cmdkActiveIdx ? ' is-active' : '');
      const titleSpan = document.createElement('span');
      titleSpan.textContent = cmd.title;
      const hintSpan = document.createElement('kbd');
      hintSpan.className = 'mono';
      hintSpan.textContent = cmd.hint;
      btn.append(titleSpan, hintSpan);
      btn.addEventListener('click', () => {
        setCmdkOpen(false);
        cmd.run();
      });
      list.appendChild(btn);
    });
  }

  function setCmdkOpen(open) {
    const modal = document.getElementById('cmdk');
    const input = document.getElementById('cmdkInput');
    if (!modal) return;
    APP.cmdkOpen = Boolean(open);
    modal.hidden = !APP.cmdkOpen;
    modal.setAttribute('aria-hidden', APP.cmdkOpen ? 'false' : 'true');
    modal.classList.toggle('is-open', APP.cmdkOpen);
    if (APP.cmdkOpen) {
      APP.cmdkActiveIdx = 0;
      if (input) input.value = '';
      renderCmdkResults();
      requestAnimationFrame(() => input && input.focus());
    }
  }

  function initCmdk() {
    const modal = document.getElementById('cmdk');
    const trigger = document.getElementById('searchpill');
    const triggerMob = document.getElementById('searchpillMob');
    const input = document.getElementById('cmdkInput');
    if (!modal) return;

    if (trigger) trigger.addEventListener('click', () => setCmdkOpen(true));
    if (triggerMob) triggerMob.addEventListener('click', () => setCmdkOpen(true));
    modal.querySelectorAll('[data-cmdk-close]').forEach(el => {
      el.addEventListener('click', () => setCmdkOpen(false));
    });

    if (input) {
      input.addEventListener('input', () => {
        APP.cmdkActiveIdx = 0;
        renderCmdkResults();
      });
      input.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          if (filteredCmds.length) {
            APP.cmdkActiveIdx = (APP.cmdkActiveIdx + 1) % filteredCmds.length;
            renderCmdkResults();
          }
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          if (filteredCmds.length) {
            APP.cmdkActiveIdx = (APP.cmdkActiveIdx - 1 + filteredCmds.length) % filteredCmds.length;
            renderCmdkResults();
          }
        } else if (e.key === 'Enter' && filteredCmds[APP.cmdkActiveIdx]) {
          e.preventDefault();
          const chosen = filteredCmds[APP.cmdkActiveIdx];
          setCmdkOpen(false);
          chosen.run();
        }
      });
    }

    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdkOpen(!APP.cmdkOpen);
      } else if (e.key === 'Escape' && APP.cmdkOpen) {
        e.preventDefault();
        setCmdkOpen(false);
      }
    });
  }

  function initReveals() {
    const els = document.querySelectorAll('.reveal');
    if (!els.length) return;
    const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced || typeof IntersectionObserver === 'undefined') {
      els.forEach(el => el.classList.add('is-in'));
      return;
    }
    const io = new IntersectionObserver((entries) => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-in');
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -24px 0px' });
    els.forEach(el => io.observe(el));
  }

  function init() {
    applyTheme(APP.theme);
    if (window.VeecoPreview) {
      const heroNotchCanvas = document.getElementById('heroNotchCanvas');
      const heroOfficeCanvas = document.getElementById('heroOfficeCanvas');
      const bentoNotchCanvas = document.getElementById('bentoNotchCanvas');
      if (heroNotchCanvas) window.VeecoPreview.initHeroNotch(heroNotchCanvas);
      if (heroOfficeCanvas) {
        window.VeecoPreview.initHeroOffice(heroOfficeCanvas, {
          onDeskSelect: renderDeskBubble,
          onStateChange: renderNotchDrawer
        });
      }
      if (bentoNotchCanvas) window.VeecoPreview.initBentoNotch(bentoNotchCanvas);
    }
    bindEvents();
    applyLang('zh');
    initReveals();

    window.addEventListener('resize', () => {
      if (window.VeecoPreview) window.VeecoPreview.renderSkinThumbnails();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
