'use strict';

(function () {
  const WF_STAGES = [
    { idx: '01', name: '消息接收', engine: 'Feishu / IMAP', desc: '按组织线绑定来源会话与邮箱，以 message_id 幂等去重并留存原文快照。' },
    { idx: '02', name: '加工处理', engine: 'Gemini Flash', desc: '识别线索归属与紧急度，严格不跨越当前组织线边界。' },
    { idx: '03', name: '目标定制', engine: 'Claude Sonnet', desc: '将自然语言反推为可核验里程碑与权限边界，批准后推进。' },
    { idx: '04', name: '任务拆解', engine: 'Codex · high', desc: '只读沙盒出方案与风险清单，生成内联确认卡等你本人按钮拍板。' },
    { idx: '05', name: '任务执行', engine: 'Antigravity', desc: '在持久化工作区与隔离 Chrome 9301–9304 运行，遇验证停靠接管。' },
    { idx: '06', name: '自动验收', engine: '异构模型复核', desc: '由异构引擎对照验收标准与测试实证复核，不通过则带缺项退回。' },
    { idx: '07', name: '经验沉淀', engine: 'RSI + 知识回写', desc: '3 次一次通过转正防踩坑规则，并按经验 ID 写回飞书或 Markdown。' }
  ];

  let activeStageIdx = 3;
  let simTimer = null;

  function updateDeskListUI() {
    if (!window.VeecoStage) return;
    const st = window.VeecoStage.getState();
    const rows = document.querySelectorAll('[data-desk-row]');
    rows.forEach(row => {
      const id = row.getAttribute('data-desk-row');
      const d = st.desks.find(x => x.id === id);
      if (!d) return;
      row.classList.toggle('is-selected', st.selectedDeskId === id);
      const badge = row.querySelector('[data-st]');
      const sub = row.querySelector('.ui-win__sub');
      if (sub) sub.textContent = d.titleZh;
      if (badge) {
        badge.classList.remove('is-you', 'is-done');
        if (d.status === 'blocked') {
          badge.textContent = '待接管';
          badge.classList.add('is-you');
        } else if (d.status === 'done') {
          badge.textContent = '待验收';
          badge.classList.add('is-done');
        } else if (d.status === 'running') {
          badge.textContent = '运行中';
        } else {
          badge.textContent = '待命';
        }
      }
    });

    const tkBadge = document.getElementById('veecoTakeoverState');
    const tkBtn = document.getElementById('veecoResumeBtn');
    const d2 = st.desks.find(x => x.id === 'desk-2');
    if (tkBadge && tkBtn && d2) {
      const isBlocked = d2.status === 'blocked';
      tkBadge.textContent = isBlocked ? 'PARKED · 9301' : 'RESUMED · 9301';
      tkBtn.textContent = isBlocked ? '我已完成，交回继续执行' : '演示重新停靠 9301';
    }
  }

  function renderWorkflowPanel() {
    const rail = document.getElementById('veecoWfRail');
    const detail = document.getElementById('veecoWfDetail');
    if (!rail || !detail) return;
    rail.innerHTML = '';
    WF_STAGES.forEach((s, i) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'veeco-wf-node' + (i === activeStageIdx ? ' is-active' : '');
      btn.innerHTML = `<span>${s.idx}</span>${s.name}`;
      btn.addEventListener('click', () => {
        activeStageIdx = i;
        renderWorkflowPanel();
      });
      rail.appendChild(btn);
    });
    const cur = WF_STAGES[activeStageIdx];
    detail.innerHTML = `
      <div class="veeco-takeover-row">
        <strong>${cur.idx} · ${cur.name}</strong>
        <span class="mono">${cur.engine}</span>
      </div>
      <p>${cur.desc}</p>
    `;
  }

  function bindWorkbenchControls() {
    const modeBtns = document.querySelectorAll('[data-stage-mode]');
    const panels = {
      office: document.getElementById('veecoPaneOffice'),
      workflow: document.getElementById('veecoPaneWorkflow'),
      takeover: document.getElementById('veecoPaneTakeover')
    };

    modeBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        const mode = btn.getAttribute('data-stage-mode');
        modeBtns.forEach(b => b.classList.toggle('is-active', b === btn));
        Object.entries(panels).forEach(([k, el]) => {
          if (el) el.hidden = k !== mode;
        });
        if (mode === 'office' && window.VeecoStage) {
          window.VeecoStage.redraw(performance.now());
        } else if (mode === 'workflow') {
          renderWorkflowPanel();
        }
      });
    });

    document.querySelectorAll('[data-desk-row]').forEach(row => {
      row.addEventListener('click', () => {
        const id = row.getAttribute('data-desk-row');
        if (!window.VeecoStage) return;
        const st = window.VeecoStage.getState();
        const d = st.desks.find(x => x.id === id);
        if (d && d.status === 'idle') {
          window.VeecoStage.dispatchDemoTask(id);
        } else {
          window.VeecoStage.selectDesk(id);
        }
        updateDeskListUI();
      });
    });

    document.querySelectorAll('[data-skin-id]').forEach(btn => {
      btn.addEventListener('click', () => {
        const id = btn.getAttribute('data-skin-id');
        document.querySelectorAll('[data-skin-id]').forEach(b => b.classList.toggle('is-active', b === btn));
        if (window.VeecoStage) window.VeecoStage.setSkin(id);
      });
    });

    const dispatchBtn = document.getElementById('veecoDispatchBtn');
    if (dispatchBtn) {
      dispatchBtn.addEventListener('click', () => {
        if (window.VeecoStage) {
          window.VeecoStage.dispatchDemoTask();
          updateDeskListUI();
        }
      });
    }

    const simBtn = document.getElementById('veecoWfSimBtn');
    if (simBtn) {
      simBtn.addEventListener('click', () => {
        if (simTimer) {
          clearInterval(simTimer);
          simTimer = null;
        }
        activeStageIdx = 0;
        renderWorkflowPanel();
        simTimer = setInterval(() => {
          activeStageIdx++;
          if (activeStageIdx >= WF_STAGES.length) {
            clearInterval(simTimer);
            simTimer = null;
            activeStageIdx = 6;
          }
          renderWorkflowPanel();
        }, 420);
      });
    }

    const resumeBtn = document.getElementById('veecoResumeBtn');
    if (resumeBtn) {
      resumeBtn.addEventListener('click', () => {
        if (window.VeecoStage) {
          window.VeecoStage.resumeBlockedDesk();
          updateDeskListUI();
        }
      });
    }

    // Hero Notch Pet mode pills
    document.querySelectorAll('[data-notch-mode]').forEach(btn => {
      btn.addEventListener('click', () => {
        const m = btn.getAttribute('data-notch-mode');
        document.querySelectorAll('[data-notch-mode]').forEach(b => b.classList.toggle('is-active', b === btn));
        if (window.VeecoStage) window.VeecoStage.setNotchMode(m);
        updateDeskListUI();
      });
    });

    // Pause button for office canvas (tasteskill loop-pause contract)
    const pauseBtn = document.getElementById('veecoOfficePauseBtn');
    if (pauseBtn && window.VeecoStage) {
      const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const phone = window.innerWidth < 640;
      if (reduced || phone) {
        pauseBtn.hidden = true;
      } else {
        pauseBtn.addEventListener('click', () => {
          const paused = pauseBtn.getAttribute('aria-pressed') === 'true';
          const next = !paused;
          pauseBtn.setAttribute('aria-pressed', String(next));
          pauseBtn.setAttribute('aria-label', next ? '播放动画' : '暂停动画');
          pauseBtn.innerHTML = next
            ? '<svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M3 2.2v7.6L10 6z" fill="currentColor"/></svg>'
            : '<svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M3 2h2.2v8H3zM6.8 2H9v8H6.8z" fill="currentColor"/></svg>';
          window.VeecoStage.setPaused(next);
        });
      }
    }

    // Download CLI copy buttons (in-place state swap, no fixed toast)
    document.querySelectorAll('[data-copy-cmd]').forEach(btn => {
      btn.addEventListener('click', () => {
        const cmd = btn.getAttribute('data-copy-cmd');
        const orig = btn.textContent;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(cmd).catch(() => {});
        }
        btn.textContent = '已复制命令';
        setTimeout(() => {
          btn.textContent = orig;
        }, 1800);
      });
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    bindWorkbenchControls();
    if (window.VeecoStage) {
      window.VeecoStage.init({
        officeCanvas: document.getElementById('heroOfficeCanvas'),
        heroNotchCanvas: document.getElementById('heroNotchCanvas'),
        capNotchCanvas: document.getElementById('capNotchCanvas'),
        onDeskSelect: () => updateDeskListUI(),
        onStateChange: () => updateDeskListUI()
      });
      updateDeskListUI();
    }
  });
})();
