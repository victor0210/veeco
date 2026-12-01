'use strict';

(function (global) {
  const SKIN_CATALOG = [
    {
      id: 'builtin-midnight-lab',
      nameZh: '深夜极客屋',
      nameEn: 'Midnight Lab',
      category: 'dark',
      palette: {
        wallBg: '#1E293B', wallTrim: '#334155', floorBg: '#111827', floorAccent: '#192338',
        outerBg: '#0B0F19', deskTop: '#334155', deskFront: '#1E293B', deskTrim: '#0F172A',
        plinthBg: 'rgba(15, 23, 42, 0.92)', plinthBorder: '#334155', plinthText: '#F8FAFC', plinthSub: '#94A3B8',
        ceoCarpet: '#172554', ceoDesk: '#334155', accentGlow: '#38BDF8', neonText: 'AI · LAB', isDark: true
      }
    },
    {
      id: 'builtin-warm-oak',
      nameZh: '暖木工作室',
      nameEn: 'Warm Oak Studio',
      category: 'light',
      palette: {
        wallBg: '#F5EFE4', wallTrim: '#DFD2BD', floorBg: '#EEDEC7', floorAccent: '#E7D3B5',
        outerBg: '#EAE4DA', deskTop: '#D99B58', deskFront: '#8F5B2D', deskTrim: '#5C3819',
        plinthBg: 'rgba(255, 251, 245, 0.94)', plinthBorder: '#D6C7B2', plinthText: '#1E293B', plinthSub: '#64748B',
        ceoCarpet: '#7F1D1D', ceoDesk: '#78350F', accentGlow: '#2563EB', neonText: 'AI · LIVE', isDark: false
      }
    },
    {
      id: 'builtin-kyoto-matcha',
      nameZh: '京都抹茶茶室',
      nameEn: 'Kyoto Matcha',
      category: 'light',
      palette: {
        wallBg: '#F2EFE4', wallTrim: '#8E846C', floorBg: '#D8E0C8', floorAccent: '#CBD5B7',
        outerBg: '#E6E4D8', deskTop: '#9E734B', deskFront: '#6B4729', deskTrim: '#3F2A17',
        plinthBg: 'rgba(249, 248, 241, 0.95)', plinthBorder: '#B8C4A3', plinthText: '#1F2937', plinthSub: '#4B5563',
        ceoCarpet: '#2D5A3D', ceoDesk: '#6B4729', accentGlow: '#65A30D', neonText: 'ZEN · AI', isDark: false
      }
    },
    {
      id: 'builtin-orbital-station',
      nameZh: '近地轨道空间站',
      nameEn: 'Orbital Station',
      category: 'dark',
      palette: {
        wallBg: '#162033', wallTrim: '#2C3E5E', floorBg: '#0D1526', floorAccent: '#162440',
        outerBg: '#070C17', deskTop: '#2A3F5F', deskFront: '#1B2A44', deskTrim: '#0D1626',
        plinthBg: 'rgba(13, 21, 38, 0.94)', plinthBorder: '#2C4A70', plinthText: '#F0F9FF', plinthSub: '#7DD3FC',
        ceoCarpet: '#164E63', ceoDesk: '#1E3A5F', accentGlow: '#22D3EE', neonText: 'ORBIT · 01', isDark: true
      }
    },
    {
      id: 'builtin-retro-arcade',
      nameZh: '复古像素街机厅',
      nameEn: 'Retro Arcade',
      category: 'dark',
      palette: {
        wallBg: '#1E1633', wallTrim: '#43326B', floorBg: '#241B3B', floorAccent: '#1B1330',
        outerBg: '#120C22', deskTop: '#43326B', deskFront: '#2A1E47', deskTrim: '#160F29',
        plinthBg: 'rgba(24, 17, 46, 0.94)', plinthBorder: '#6D28D9', plinthText: '#F5F3FF', plinthSub: '#C4B5FD',
        ceoCarpet: '#581C87', ceoDesk: '#3B0764', accentGlow: '#F472B6', neonText: 'ARCADE', isDark: true
      }
    },
    {
      id: 'builtin-roastery-cafe',
      nameZh: '手冲咖啡馆',
      nameEn: 'Roastery Cafe',
      category: 'light',
      palette: {
        wallBg: '#F3E8DC', wallTrim: '#C6A68D', floorBg: '#E6D5C3', floorAccent: '#D6C0A9',
        outerBg: '#E5DCD2', deskTop: '#9C6644', deskFront: '#6F4529', deskTrim: '#3E2414',
        plinthBg: 'rgba(255, 250, 245, 0.95)', plinthBorder: '#D1B59C', plinthText: '#291810', plinthSub: '#785846',
        ceoCarpet: '#7C2D12', ceoDesk: '#6F4529', accentGlow: '#D97706', neonText: 'CAFE · AI', isDark: false
      }
    },
    {
      id: 'builtin-trading-floor',
      nameZh: '量化交易大厅',
      nameEn: 'Quant Trading Floor',
      category: 'dark',
      palette: {
        wallBg: '#14181F', wallTrim: '#2A3241', floorBg: '#0E1218', floorAccent: '#171E2A',
        outerBg: '#080A0F', deskTop: '#27303F', deskFront: '#19202B', deskTrim: '#0C1017',
        plinthBg: 'rgba(15, 19, 27, 0.94)', plinthBorder: '#2A3547', plinthText: '#F8FAFC', plinthSub: '#94A3B8',
        ceoCarpet: '#064E3B', ceoDesk: '#1E293B', accentGlow: '#10B981', neonText: 'ALPHA · 24H', isDark: true
      }
    },
    {
      id: 'builtin-cyber-shinjuku',
      nameZh: '赛博新宿雨夜',
      nameEn: 'Cyber Shinjuku',
      category: 'dark',
      palette: {
        wallBg: '#16142A', wallTrim: '#312E6B', floorBg: '#0F1224', floorAccent: '#181D38',
        outerBg: '#080914', deskTop: '#2D2A5E', deskFront: '#1B193B', deskTrim: '#0B0A1A',
        plinthBg: 'rgba(15, 18, 36, 0.94)', plinthBorder: '#4338CA', plinthText: '#F8FAFC', plinthSub: '#F472B6',
        ceoCarpet: '#831843', ceoDesk: '#312E6B', accentGlow: '#F43F5E', neonText: 'NEO · TOKYO', isDark: true
      }
    }
  ];

  const DESK_SPECS = [
    {
      id: 'desk-1',
      seat: '#1',
      agent: 'codex',
      shirt: '#2563EB',
      variant: 0,
      status: 'running',
      lineZh: '官网研发',
      lineEn: 'Website Dev',
      titleZh: '官网交互与响应式适配',
      titleEn: 'Official site responsive & canvas UI',
      summaryZh: '正在执行第 5 环 · 已输出 3 套可切换预览并完成 DPR 像素校准。',
      summaryEn: 'Stage 5 executing · Built 3-mode stage with DPR-crisp sprites.',
      elapsed: '01:42'
    },
    {
      id: 'desk-2',
      seat: '#2',
      agent: 'antigravity',
      shirt: '#0284C7',
      variant: 0,
      status: 'blocked',
      lineZh: '产品交付',
      lineEn: 'Product Ops',
      titleZh: '飞书后台数据导出报表',
      titleEn: 'Feishu analytics CSV export',
      summaryZh: '已在隔离 Chrome 槽位 #9301 停靠，等待你完成一次扫码验证后交回。',
      summaryEn: 'Parked on isolated Chrome #9301 waiting for login verification.',
      elapsed: '03:18'
    },
    {
      id: 'desk-3',
      seat: '#3',
      agent: 'claude',
      shirt: '#D97706',
      variant: 0,
      status: 'done',
      lineZh: '后端工程',
      lineEn: 'Backend Core',
      titleZh: '重构缓存失活与并发锁策略',
      titleEn: 'Refactor cache invalidation & locking',
      summaryZh: '单元测试 146/146 通过，SHA-256 产物已归档至工作区，待你验收签收。',
      summaryEn: '146/146 tests passed. SHA-256 artifact archived and ready to accept.',
      elapsed: '04:09'
    },
    {
      id: 'desk-4',
      seat: '#4',
      agent: 'gemini',
      shirt: '#0D9488',
      variant: 0,
      status: 'running',
      lineZh: '客户洞察',
      lineEn: 'Support Digest',
      titleZh: '本周飞书群周报线索核对',
      titleEn: 'Feishu weekly group clue triage',
      summaryZh: '正在比对 38 条新增群消息，自动剔除重复编号与系统通知。',
      summaryEn: 'Triaging 38 new group messages with message-ID deduplication.',
      elapsed: '00:54'
    },
    {
      id: 'desk-5',
      seat: '#5',
      agent: 'deepseek',
      shirt: '#4F46E5',
      variant: 0,
      status: 'idle',
      lineZh: '经验知识库',
      lineEn: 'Knowledge RSI',
      titleZh: '待命 · 就绪承接下一批任务',
      titleEn: 'Standby · Ready for next dispatch',
      summaryZh: '已在休息区待命，有新指令派工时立即走回 #5 工位。',
      summaryEn: 'Resting in the lounge; returns immediately when dispatched.',
      elapsed: '—'
    },
    {
      id: 'desk-6',
      seat: '#6',
      agent: 'grokbot',
      shirt: '#7C3AED',
      variant: 0,
      status: 'idle',
      lineZh: '自动验收',
      lineEn: 'Auto Reviewer',
      titleZh: '待命 · 负责第 6 环交叉复核',
      titleEn: 'Standby · Stage 6 verifier',
      summaryZh: '与 #1 保持异构均衡，待产出就绪后自动接力验证。',
      summaryEn: 'Balanced cross-checker standing by for Stage 6 review.',
      elapsed: '—'
    }
  ];

  const state = {
    lang: 'zh',
    skinId: 'builtin-midnight-lab',
    notchMode: 'active', // 'active' | 'blocked' | 'idle'
    selectedDeskId: null,
    desks: DESK_SPECS.map(d => Object.assign({}, d)),
    deskBounds: [],
    onDeskSelect: null,
    onStateChange: null
  };

  function getSkin(id) {
    return SKIN_CATALOG.find(s => s.id === id) || SKIN_CATALOG[0];
  }

  function setupCanvas(canvas, cssW, cssH) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const targetW = Math.round(cssW * dpr);
    const targetH = Math.round(cssH * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingEnabled = false;
    return ctx;
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  function drawNotchWingSprites(canvas, mode, t) {
    if (!canvas || !global.PixelSprites) return;
    const w = 310;
    const h = 34;
    const ctx = setupCanvas(canvas, w, h);
    ctx.clearRect(0, 0, w, h);

    // Center black MacBook notch pill
    const notchW = 112;
    const notchX = (w - notchW) / 2;
    ctx.fillStyle = '#050507';
    ctx.beginPath();
    ctx.moveTo(notchX - 8, 0);
    ctx.quadraticCurveTo(notchX, 0, notchX, 8);
    ctx.lineTo(notchX, 22);
    ctx.quadraticCurveTo(notchX, 30, notchX + 10, 30);
    ctx.lineTo(notchX + notchW - 10, 30);
    ctx.quadraticCurveTo(notchX + notchW, 30, notchX + notchW, 22);
    ctx.lineTo(notchX + notchW, 8);
    ctx.quadraticCurveTo(notchX + notchW, 0, notchX + notchW + 8, 0);
    ctx.closePath();
    ctx.fill();

    // Subtle camera lens dot inside notch
    ctx.fillStyle = '#182235';
    ctx.beginPath();
    ctx.arc(w / 2, 14, 3.4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#38BDF8';
    ctx.globalAlpha = 0.45;
    ctx.beginPath();
    ctx.arc(w / 2 - 0.8, 13.2, 1.1, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalAlpha = 1;

    // Wing background capsule flanking notch
    const wingY = 3;
    const wingH = 26;
    const leftW = 88;
    const rightW = 88;
    const leftX = notchX - leftW + 4;
    const rightX = notchX + notchW - 4;

    ctx.fillStyle = '#09090C';
    ctx.strokeStyle = mode === 'blocked' ? 'rgba(245, 158, 11, 0.55)' : 'rgba(255, 255, 255, 0.14)';
    ctx.lineWidth = 1;
    drawRoundedRect(ctx, leftX, wingY, leftW + notchW + rightW - 8, wingH, 10);
    ctx.fill();
    ctx.stroke();

    // Re-fill notch over wing seam for seamless Apple silhouette
    ctx.fillStyle = '#050507';
    drawRoundedRect(ctx, notchX, 0, notchW, 29, 9);
    ctx.fill();
    ctx.fillStyle = '#182235';
    ctx.beginPath();
    ctx.arc(w / 2, 14, 3.2, 0, Math.PI * 2);
    ctx.fill();

    // Left wing sprites
    const runningDesks = state.desks.filter(d => d.status === 'running');
    const blockedDesks = state.desks.filter(d => d.status === 'blocked');
    const doneDesks = state.desks.filter(d => d.status === 'done');

    if (mode === 'idle') {
      global.PixelSprites.drawAgent(ctx, {
        id: 'ceo', x: leftX + 24, y: 27, scale: 1.35, mood: 'nap', facing: 1, t
      });
      ctx.fillStyle = '#94A3B8';
      ctx.font = '600 10px "JetBrains Mono", monospace';
      ctx.fillText('IDLE', leftX + 42, 19);
      ctx.fillStyle = '#64748B';
      ctx.fillText('0/6', rightX + 54, 19);
      global.PixelSprites.drawPet(ctx, {
        kind: 'orange-cat', x: rightX + 26, y: 21, scale: 1.15, t, state: 'sleep', dir: -1
      });
      return;
    }

    const leftAgentA = mode === 'blocked' ? (blockedDesks[0] || state.desks[1]) : (runningDesks[0] || state.desks[0]);
    const leftAgentB = runningDesks[1] || state.desks[3];

    global.PixelSprites.drawAgent(ctx, {
      id: leftAgentA.agent,
      shirt: leftAgentA.shirt,
      x: leftX + 22,
      y: 27,
      scale: 1.35,
      mood: mode === 'blocked' ? 'blocked' : 'running',
      facing: 1,
      t
    });
    if (leftAgentB && mode !== 'blocked') {
      global.PixelSprites.drawAgent(ctx, {
        id: leftAgentB.agent,
        shirt: leftAgentB.shirt,
        x: leftX + 46,
        y: 27,
        scale: 1.35,
        mood: 'running',
        facing: 1,
        t: t + 450
      });
    }

    // Running count cyan ring on left wing
    const runCount = runningDesks.length;
    ctx.strokeStyle = '#38BDF8';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(leftX + 70, 16, 7.5, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = '#E0F2FE';
    ctx.font = '700 9.5px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(runCount), leftX + 70, 16.5);

    // Right wing: alert/review agent + badges
    const alertSprite = blockedDesks[0] || doneDesks[0] || state.desks[2];
    const alertMood = blockedDesks.length > 0 ? 'blocked' : (doneDesks.length > 0 ? 'done' : 'idle');
    global.PixelSprites.drawAgent(ctx, {
      id: alertSprite.agent,
      shirt: alertSprite.shirt,
      x: rightX + 24,
      y: 27,
      scale: 1.35,
      mood: alertMood,
      facing: -1,
      t
    });

    // Amber blocked pill + green done pill
    const attCount = blockedDesks.length;
    const revCount = doneDesks.length;
    if (attCount > 0) {
      ctx.fillStyle = 'rgba(245, 158, 11, 0.22)';
      ctx.strokeStyle = '#F59E0B';
      ctx.lineWidth = 1;
      drawRoundedRect(ctx, rightX + 41, 8, 22, 16, 6);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#FCD34D';
      ctx.font = '700 9.5px "JetBrains Mono", monospace';
      ctx.fillText('!' + attCount, rightX + 52, 16.5);
    }
    if (revCount > 0) {
      const rx = attCount > 0 ? rightX + 67 : rightX + 45;
      ctx.fillStyle = 'rgba(46, 158, 114, 0.24)';
      ctx.strokeStyle = '#2E9E72';
      ctx.lineWidth = 1;
      drawRoundedRect(ctx, rx, 8, 18, 16, 6);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#6EE7B7';
      ctx.font = '700 9.5px "JetBrains Mono", monospace';
      ctx.fillText('✓', rx + 9, 16.5);
    }
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
  }

  function renderOfficeScene(canvas, skin, t, options) {
    const opts = options || {};
    const cssW = opts.width || 940;
    const cssH = opts.height || 440;
    const compact = Boolean(opts.compact);
    const isNarrow = !compact && cssW < 600;
    const ctx = setupCanvas(canvas, cssW, cssH);
    const pal = skin.palette;

    // Outer campus background
    ctx.fillStyle = pal.outerBg;
    ctx.fillRect(0, 0, cssW, cssH);

    // Subtle lawn border + stone path
    const pad = compact ? 8 : (isNarrow ? 10 : 16);
    const bX = pad;
    const bY = pad;
    const bW = cssW - pad * 2;
    const bH = cssH - pad * 2;

    // Garden frame
    ctx.fillStyle = pal.isDark ? '#11221B' : '#DCE7CE';
    drawRoundedRect(ctx, bX, bY, bW, bH, compact ? 6 : 12);
    ctx.fill();

    // Inner building footprint
    const m = compact ? 6 : (isNarrow ? 8 : 14);
    const roomX = bX + m;
    const roomY = bY + m;
    const roomW = bW - m * 2;
    const roomH = bH - m * 2;

    // Checkerboard floor
    const tile = compact ? 12 : (isNarrow ? 16 : 22);
    ctx.save();
    drawRoundedRect(ctx, roomX, roomY, roomW, roomH, compact ? 4 : 8);
    ctx.clip();
    ctx.fillStyle = pal.floorBg;
    ctx.fillRect(roomX, roomY, roomW, roomH);
    ctx.fillStyle = pal.floorAccent;
    for (let y = roomY; y < roomY + roomH; y += tile) {
      for (let x = roomX; x < roomX + roomW; x += tile) {
        if ((Math.floor((x - roomX) / tile) + Math.floor((y - roomY) / tile)) % 2 === 0) {
          ctx.fillRect(x, y, tile, tile);
        }
      }
    }

    // Top Wall
    const wallH = compact ? 22 : (isNarrow ? 34 : 46);
    ctx.fillStyle = pal.wallBg;
    ctx.fillRect(roomX, roomY, roomW, wallH);
    ctx.fillStyle = pal.wallTrim;
    ctx.fillRect(roomX, roomY + wallH - (compact ? 3 : 5), roomW, compact ? 3 : 5);

    // North CEO Suite strip (top center)
    const ceoW = isNarrow ? roomW * 0.56 : roomW * 0.42;
    const ceoX = roomX + (roomW - ceoW) / 2;
    const ceoY = roomY + wallH + (compact ? 4 : (isNarrow ? 8 : 10));
    const ceoH = compact ? 34 : (isNarrow ? 56 : 78);
    ctx.fillStyle = pal.ceoCarpet;
    ctx.globalAlpha = 0.88;
    drawRoundedRect(ctx, ceoX, ceoY, ceoW, ceoH, compact ? 4 : 8);
    ctx.fill();
    ctx.globalAlpha = 1;

    // CEO Suite golden rim
    ctx.strokeStyle = 'rgba(229, 186, 125, 0.45)';
    ctx.lineWidth = compact ? 1 : 1.5;
    drawRoundedRect(ctx, ceoX, ceoY, ceoW, ceoH, compact ? 4 : 8);
    ctx.stroke();

    // West Cafe Zone (solid woven rug)
    const wingW = isNarrow ? roomW * 0.16 : roomW * 0.22;
    const wingY = roomY + wallH + (compact ? 6 : 14);
    const wingH = roomH - wallH - (compact ? 14 : 28);
    ctx.fillStyle = pal.isDark ? '#2D211B' : '#DFC7A9';
    drawRoundedRect(ctx, roomX + (compact ? 5 : (isNarrow ? 6 : 14)), wingY, wingW, wingH, compact ? 4 : 8);
    ctx.fill();
    ctx.strokeStyle = pal.isDark ? '#543A2C' : '#B7936B';
    ctx.lineWidth = 1;
    drawRoundedRect(ctx, roomX + (compact ? 5 : (isNarrow ? 6 : 14)) + 3, wingY + 3, wingW - 6, wingH - 6, compact ? 3 : 6);
    ctx.stroke();

    // East Gym Zone (solid rubber mat)
    const eastX = roomX + roomW - wingW - (compact ? 5 : (isNarrow ? 6 : 14));
    ctx.fillStyle = pal.isDark ? '#1A2433' : '#CBD5E1';
    drawRoundedRect(ctx, eastX, wingY, wingW, wingH, compact ? 4 : 8);
    ctx.fill();

    if (!compact) {
      if (!isNarrow) {
        // Wall header telemetry boards
        ctx.fillStyle = '#0F172A';
        drawRoundedRect(ctx, roomX + 20, roomY + 9, 142, 26, 5);
        ctx.fill();
        ctx.fillStyle = '#2E9E72';
        ctx.beginPath();
        ctx.arc(roomX + 33, roomY + 22, 4, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#E2E8F0';
        ctx.font = '600 10.5px "JetBrains Mono", monospace';
        ctx.fillText(state.lang === 'zh' ? '飞书 · 已认证' : 'FEISHU · READY', roomX + 44, roomY + 25.5);

        // Right goals board
        ctx.fillStyle = '#0F172A';
        drawRoundedRect(ctx, roomX + roomW - 166, roomY + 9, 146, 26, 5);
        ctx.fill();
        ctx.fillStyle = '#E5BA7D';
        ctx.font = '600 10.5px "JetBrains Mono", monospace';
        ctx.fillText(state.lang === 'zh' ? '长期目标 · 2 自动中' : 'GOALS 2.0 · 2 AUTO', roomX + roomW - 154, roomY + 25.5);

        // Zone captions
        ctx.fillStyle = pal.plinthSub;
        ctx.font = '600 10px -apple-system, BlinkMacSystemFont, sans-serif';
        ctx.fillText(state.lang === 'zh' ? '街角咖啡厅' : 'Corner Cafe', roomX + 24, wingY + 20);
        ctx.fillText(state.lang === 'zh' ? '活力健身房' : 'Fitness Bay', eastX + 12, wingY + 20);
      }

      // Center neon plaque
      ctx.fillStyle = pal.accentGlow;
      ctx.font = (isNarrow ? '700 10px' : '700 12px') + ' "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText('VEECO · ' + pal.neonText, roomX + roomW / 2, roomY + (isNarrow ? 21 : 26));

      // CEO Suite label placed cleanly at top-left away from center sprite
      ctx.fillStyle = '#E5BA7D';
      ctx.font = '600 10px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.textAlign = 'left';
      ctx.fillText(state.lang === 'zh' ? 'CEO 行政套房' : 'CEO Suite', ceoX + 12, ceoY + 17);
    }

    // CEO desk + CEO sprite
    const ceoDeskW = compact ? 36 : (isNarrow ? 48 : 74);
    const ceoDeskH = compact ? 14 : (isNarrow ? 18 : 26);
    const ceoDeskX = ceoX + (ceoW - ceoDeskW) / 2;
    const ceoDeskY = ceoY + (compact ? 14 : (isNarrow ? 28 : 42));
    if (global.PixelSprites) {
      global.PixelSprites.drawAgent(ctx, {
        id: 'ceo',
        shirt: '#E5BA7D',
        x: ceoDeskX + ceoDeskW / 2,
        y: ceoDeskY + (compact ? 3 : 6),
        scale: compact ? 1.05 : (isNarrow ? 1.35 : 2.1),
        mood: 'chat',
        seated: true,
        t
      });
    }
    ctx.fillStyle = pal.ceoDesk;
    drawRoundedRect(ctx, ceoDeskX, ceoDeskY, ceoDeskW, ceoDeskH, 3);
    ctx.fill();

    // 6-desk grid in center main floor
    const gridX = roomX + wingW + (compact ? 12 : (isNarrow ? 12 : 28));
    const gridW = roomW - wingW * 2 - (compact ? 24 : (isNarrow ? 24 : 56));
    const gridY = ceoY + ceoH + (compact ? 10 : (isNarrow ? 16 : 26));
    const cols = 3;
    const colGap = gridW / cols;
    const rowGap = compact ? 42 : (isNarrow ? 76 : 110);
    const deskW = compact ? 34 : (isNarrow ? 50 : 92);
    const deskH = compact ? 14 : (isNarrow ? 18 : 30);

    const centers = [];
    if (!compact) state.deskBounds = [];

    state.desks.forEach((desk, idx) => {
      const col = idx % 3;
      const row = Math.floor(idx / 3);
      const cx = gridX + col * colGap + colGap / 2;
      const cy = gridY + row * rowGap + (compact ? 16 : (isNarrow ? 24 : 36));
      centers.push({ x: cx, y: cy, desk });

      if (!compact) {
        state.deskBounds.push({
          id: desk.id,
          x: cx - deskW / 2 - 10,
          y: cy - 48,
          w: deskW + 20,
          h: 92
        });
      }
    });

    // Collaboration lines between desks (parallel_shared #1 <-> #4, depends_on #1 <-> #3)
    if (!compact && centers.length >= 4) {
      ctx.save();
      ctx.setLineDash([6, 5]);
      ctx.lineDashOffset = -(t / 45);
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.55)';
      ctx.lineWidth = isNarrow ? 1.4 : 2;
      ctx.beginPath();
      ctx.moveTo(centers[0].x, centers[0].y + 8);
      ctx.lineTo(centers[3].x, centers[3].y - 12);
      ctx.stroke();

      ctx.strokeStyle = 'rgba(229, 186, 125, 0.52)';
      ctx.beginPath();
      ctx.moveTo(centers[0].x + (isNarrow ? 14 : 28), centers[0].y + 4);
      ctx.lineTo(centers[2].x - (isNarrow ? 14 : 28), centers[2].y + 4);
      ctx.stroke();
      ctx.restore();
    }

    // Draw desks & active seated agents
    centers.forEach(({ x: cx, y: cy, desk }) => {
      const isSelected = !compact && state.selectedDeskId === desk.id;
      if (isSelected) {
        ctx.save();
        ctx.strokeStyle = '#E5BA7D';
        ctx.lineWidth = 2;
        drawRoundedRect(ctx, cx - deskW / 2 - 8, cy - 44, deskW + 16, 84, 10);
        ctx.stroke();
        ctx.restore();
      }

      // Seated sprite behind desk when working/blocked/done
      if (desk.status !== 'idle' && global.PixelSprites) {
        global.PixelSprites.drawAgent(ctx, {
          id: desk.agent,
          shirt: desk.shirt,
          variant: desk.variant,
          x: cx,
          y: cy + (compact ? 2 : 5),
          scale: compact ? 1.0 : (isNarrow ? 1.35 : 2.1),
          mood: desk.status === 'blocked' ? 'blocked' : (desk.status === 'done' ? 'done' : 'running'),
          seated: true,
          t
        });
      }

      // Desk top & front
      const dx = cx - deskW / 2;
      const dy = cy;
      ctx.fillStyle = pal.deskTop;
      drawRoundedRect(ctx, dx, dy, deskW, deskH * 0.65, 3);
      ctx.fill();
      ctx.fillStyle = pal.deskFront;
      ctx.fillRect(dx + 1, dy + deskH * 0.6, deskW - 2, deskH * 0.4);
      ctx.fillStyle = pal.deskTrim;
      ctx.fillRect(dx + 1, dy + deskH - 2, deskW - 2, 2);

      // Dual monitor glow on desk
      const monW = compact ? 12 : (isNarrow ? 16 : 28);
      const monH = compact ? 6 : (isNarrow ? 8 : 13);
      const glowColor = desk.status === 'blocked'
        ? '#F59E0B'
        : (desk.status === 'done' ? '#2E9E72' : (desk.status === 'running' ? pal.accentGlow : '#475569'));
      ctx.fillStyle = '#0F172A';
      ctx.fillRect(cx - monW / 2, dy + 2, monW, monH);
      ctx.fillStyle = glowColor;
      ctx.fillRect(cx - monW / 2 + 1.5, dy + 3.5, monW - 3, monH - 3);

      if (!compact) {
        // Plinth label under desk
        const pw = isNarrow ? 58 : 104;
        const ph = isNarrow ? 17 : 22;
        const px = cx - pw / 2;
        const py = dy + deskH + 5;
        ctx.fillStyle = pal.plinthBg;
        ctx.strokeStyle = isSelected ? '#E5BA7D' : pal.plinthBorder;
        ctx.lineWidth = 1;
        drawRoundedRect(ctx, px, py, pw, ph, 5);
        ctx.fill();
        ctx.stroke();

        // Status dot
        ctx.fillStyle = glowColor;
        ctx.beginPath();
        ctx.arc(px + (isNarrow ? 7 : 10), py + ph / 2, isNarrow ? 2.5 : 3.3, 0, Math.PI * 2);
        ctx.fill();

        // Label text
        ctx.fillStyle = pal.plinthText;
        ctx.font = (isNarrow ? '600 8.5px' : '600 10px') + ' -apple-system, BlinkMacSystemFont, sans-serif';
        const lineName = state.lang === 'zh' ? desk.lineZh : desk.lineEn;
        const labelTxt = isNarrow ? `${desk.seat} ${desk.agent.slice(0, 5)}` : `${desk.seat} ${lineName}`;
        ctx.fillText(labelTxt, px + (isNarrow ? 13 : 18), py + (isNarrow ? 11.5 : 14.5));

        // Status badge above agent
        if (desk.status === 'done') {
          ctx.fillStyle = '#2E9E72';
          drawRoundedRect(ctx, cx - (isNarrow ? 18 : 24), cy - (isNarrow ? 34 : 50), isNarrow ? 36 : 48, isNarrow ? 12 : 15, 6);
          ctx.fill();
          ctx.fillStyle = '#FFFFFF';
          ctx.font = (isNarrow ? '700 7.5px' : '700 9px') + ' "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.fillText('DONE ✓', cx, cy - (isNarrow ? 25.5 : 39.5));
          ctx.textAlign = 'left';
        } else if (desk.status === 'blocked') {
          ctx.fillStyle = '#F59E0B';
          drawRoundedRect(ctx, cx - (isNarrow ? 20 : 27), cy - (isNarrow ? 34 : 50), isNarrow ? 40 : 54, isNarrow ? 12 : 15, 6);
          ctx.fill();
          ctx.fillStyle = '#111110';
          ctx.font = (isNarrow ? '700 7.5px' : '700 9px') + ' "JetBrains Mono", monospace';
          ctx.textAlign = 'center';
          ctx.fillText(isNarrow ? 'AUTH!' : 'TAKEOVER', cx, cy - (isNarrow ? 25.5 : 39.5));
          ctx.textAlign = 'left';
        }
      }
    });

    // Idle agents lounging in Cafe & Gym + orange cat pet "团子"
    if (global.PixelSprites) {
      const idleDesks = state.desks.filter(d => d.status === 'idle');
      if (idleDesks[0]) {
        global.PixelSprites.drawAgent(ctx, {
          id: idleDesks[0].agent,
          shirt: idleDesks[0].shirt,
          x: roomX + (compact ? 22 : (isNarrow ? 26 : 68)),
          y: wingY + wingH * 0.56,
          scale: compact ? 1.0 : (isNarrow ? 1.35 : 2.1),
          mood: 'coffee',
          facing: 1,
          t
        });
      }
      if (idleDesks[1]) {
        global.PixelSprites.drawAgent(ctx, {
          id: idleDesks[1].agent,
          shirt: idleDesks[1].shirt,
          x: eastX + (compact ? 20 : (isNarrow ? 24 : 68)),
          y: wingY + wingH * 0.58,
          scale: compact ? 1.0 : (isNarrow ? 1.35 : 2.1),
          mood: 'dumbbell',
          facing: -1,
          t
        });
      }

      // Orange cat walking around central hallway
      const catX = roomX + roomW * 0.34 + Math.sin(t / 1900) * (compact ? 14 : (isNarrow ? 18 : 42));
      const catDir = Math.cos(t / 1900) >= 0 ? 1 : -1;
      global.PixelSprites.drawPet(ctx, {
        kind: 'orange-cat',
        x: catX,
        y: ceoY + ceoH + (compact ? 6 : (isNarrow ? 10 : 16)),
        scale: compact ? 0.85 : (isNarrow ? 1.2 : 1.75),
        t,
        state: 'walk',
        dir: catDir,
        happy: !compact && Math.floor(t / 4000) % 2 === 0
      });
    }

    ctx.restore();
  }

  function renderBentoNotch(canvas, t) {
    if (!canvas || !global.PixelSprites) return;
    const w = 360;
    const h = 152;
    const ctx = setupCanvas(canvas, w, h);
    ctx.clearRect(0, 0, w, h);

    // Top simulated macOS bar
    ctx.fillStyle = '#070709';
    ctx.fillRect(0, 0, w, 34);

    // Notch pill
    const nw = 104;
    const nx = (w - nw) / 2;
    ctx.fillStyle = '#000000';
    drawRoundedRect(ctx, nx, 0, nw, 32, 9);
    ctx.fill();

    // Wing pill
    ctx.strokeStyle = 'rgba(229, 186, 125, 0.45)';
    ctx.lineWidth = 1;
    drawRoundedRect(ctx, nx - 86, 3, nw + 172, 28, 10);
    ctx.stroke();

    // Left Chibi sprites
    global.PixelSprites.drawAgent(ctx, { id: 'codex', shirt: '#2563EB', x: nx - 62, y: 29, scale: 1.45, mood: 'running', facing: 1, t });
    global.PixelSprites.drawAgent(ctx, { id: 'gemini', shirt: '#0D9488', x: nx - 36, y: 29, scale: 1.45, mood: 'running', facing: 1, t: t + 300 });
    // Right Chibi alert sprite
    global.PixelSprites.drawAgent(ctx, { id: 'antigravity', shirt: '#0284C7', x: nx + nw + 24, y: 29, scale: 1.45, mood: 'blocked', facing: -1, t });

    // Running ring & alert pill
    ctx.strokeStyle = '#38BDF8';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(nx - 14, 17, 7, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = '#E0F2FE';
    ctx.font = '700 9px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.fillText('2', nx - 14, 20);

    ctx.fillStyle = 'rgba(245, 158, 11, 0.25)';
    drawRoundedRect(ctx, nx + nw + 42, 9, 26, 16, 6);
    ctx.fill();
    ctx.fillStyle = '#FCD34D';
    ctx.fillText('!1', nx + nw + 55, 20);
    ctx.textAlign = 'left';

    // Dropdown card below notch
    const cardX = 24;
    const cardY = 44;
    const cardW = w - 48;
    const cardH = 98;
    ctx.fillStyle = 'rgba(20, 20, 19, 0.96)';
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.12)';
    ctx.lineWidth = 1;
    drawRoundedRect(ctx, cardX, cardY, cardW, cardH, 12);
    ctx.fill();
    ctx.stroke();

    // Row 1: Blocked task
    ctx.fillStyle = 'rgba(245, 158, 11, 0.14)';
    drawRoundedRect(ctx, cardX + 10, cardY + 10, cardW - 20, 34, 8);
    ctx.fill();
    global.PixelSprites.drawAgent(ctx, { id: 'antigravity', shirt: '#0284C7', x: cardX + 28, y: cardY + 39, scale: 1.45, mood: 'blocked', facing: 1, t });
    ctx.fillStyle = '#F8FAFC';
    ctx.font = '600 11px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText(state.lang === 'zh' ? '飞书后台导出报表 · 待接管' : 'Feishu CSV export · Takeover', cardX + 46, cardY + 25);
    ctx.fillStyle = '#FCD34D';
    ctx.font = '600 9.5px "JetBrains Mono", monospace';
    ctx.fillText('#9301 Chrome', cardX + 46, cardY + 38);

    // Row 2: Done task
    ctx.fillStyle = 'rgba(46, 158, 114, 0.12)';
    drawRoundedRect(ctx, cardX + 10, cardY + 52, cardW - 20, 34, 8);
    ctx.fill();
    global.PixelSprites.drawAgent(ctx, { id: 'claude', shirt: '#D97706', x: cardX + 28, y: cardY + 81, scale: 1.45, mood: 'done', facing: 1, t });
    ctx.fillStyle = '#F8FAFC';
    ctx.font = '600 11px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText(state.lang === 'zh' ? '缓存失活策略重构 · 待验收' : 'Cache refactor · Ready to accept', cardX + 46, cardY + 67);
    ctx.fillStyle = '#6EE7B7';
    ctx.font = '600 9.5px "JetBrains Mono", monospace';
    ctx.fillText('146/146 PASS', cardX + 46, cardY + 80);
  }

  function renderSkinThumbnails() {
    const canvases = document.querySelectorAll('canvas[data-skin-thumb]');
    canvases.forEach(c => {
      const skinId = c.getAttribute('data-skin-thumb');
      const skin = getSkin(skinId);
      const rect = c.getBoundingClientRect();
      const w = Math.max(220, Math.round(rect.width) || 260);
      const h = 148;
      renderOfficeScene(c, skin, 1200, { width: w, height: h, compact: true });
    });
  }

  let rafId = null;
  let heroOfficeCanvas = null;
  let heroNotchCanvas = null;
  let bentoNotchCanvas = null;

  function startLoop() {
    if (rafId) return;
    let lastDraw = 0;
    function tick(now) {
      if (now - lastDraw >= 95) {
        lastDraw = now;
        const t = now;
        if (heroNotchCanvas) {
          drawNotchWingSprites(heroNotchCanvas, state.notchMode, t);
        }
        if (heroOfficeCanvas && heroOfficeCanvas.offsetParent !== null) {
          const w = heroOfficeCanvas.clientWidth || 940;
          const h = heroOfficeCanvas.clientHeight || 440;
          renderOfficeScene(heroOfficeCanvas, getSkin(state.skinId), t, { width: w, height: h, compact: false });
        }
        if (bentoNotchCanvas) {
          renderBentoNotch(bentoNotchCanvas, t);
        }
      }
      rafId = requestAnimationFrame(tick);
    }
    rafId = requestAnimationFrame(tick);
  }

  function initHeroOffice(canvas, opts) {
    heroOfficeCanvas = canvas;
    if (opts && opts.onDeskSelect) state.onDeskSelect = opts.onDeskSelect;
    if (opts && opts.onStateChange) state.onStateChange = opts.onStateChange;

    canvas.addEventListener('click', (e) => {
      const rect = canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const hit = state.deskBounds.find(b => x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h);
      if (hit) {
        state.selectedDeskId = state.selectedDeskId === hit.id ? null : hit.id;
        const desk = state.desks.find(d => d.id === hit.id);
        if (state.onDeskSelect) state.onDeskSelect(state.selectedDeskId ? desk : null);
      } else {
        state.selectedDeskId = null;
        if (state.onDeskSelect) state.onDeskSelect(null);
      }
    });
    startLoop();
  }

  function initHeroNotch(canvas) {
    heroNotchCanvas = canvas;
    startLoop();
  }

  function initBentoNotch(canvas) {
    bentoNotchCanvas = canvas;
    startLoop();
  }

  function setSkin(skinId) {
    state.skinId = getSkin(skinId).id;
    if (heroOfficeCanvas) {
      const w = heroOfficeCanvas.clientWidth || 940;
      const h = heroOfficeCanvas.clientHeight || 440;
      renderOfficeScene(heroOfficeCanvas, getSkin(state.skinId), performance.now(), { width: w, height: h, compact: false });
    }
  }

  function setNotchMode(mode) {
    state.notchMode = mode;
    if (mode === 'blocked') {
      state.desks[1].status = 'blocked';
      state.desks[0].status = 'running';
    } else if (mode === 'idle') {
      state.desks.forEach(d => { d.status = 'idle'; });
    } else {
      state.desks[0].status = 'running';
      state.desks[1].status = 'blocked';
      state.desks[2].status = 'done';
      state.desks[3].status = 'running';
      state.desks[4].status = 'idle';
      state.desks[5].status = 'idle';
    }
    if (heroNotchCanvas) drawNotchWingSprites(heroNotchCanvas, state.notchMode, performance.now());
    if (state.onStateChange) state.onStateChange();
  }

  function setLang(lang) {
    state.lang = lang === 'en' ? 'en' : 'zh';
    renderSkinThumbnails();
  }

  function acceptDesk(deskId) {
    const d = state.desks.find(item => item.id === deskId);
    if (!d) return;
    d.status = 'idle';
    d.titleZh = '已验收签收 · 经验已自动回写线内文档';
    d.titleEn = 'Accepted · Lessons synced to org knowledge';
    if (state.onStateChange) state.onStateChange();
  }

  function resumeDesk(deskId) {
    const d = state.desks.find(item => item.id === deskId);
    if (!d) return;
    d.status = 'running';
    d.summaryZh = '已交回隔离浏览器 #9301，正在继续执行导出与 SHA-256 校验。';
    d.summaryEn = 'Handed back to isolated Chrome #9301; completing export & verification.';
    if (state.onStateChange) state.onStateChange();
  }

  function focusDesk(deskId) {
    state.selectedDeskId = deskId;
    const desk = state.desks.find(d => d.id === deskId) || null;
    if (state.onDeskSelect) state.onDeskSelect(desk);
  }

  global.VeecoPreview = {
    SKIN_CATALOG,
    getState: () => state,
    initHeroNotch,
    initHeroOffice,
    initBentoNotch,
    renderSkinThumbnails,
    setSkin,
    setNotchMode,
    setLang,
    acceptDesk,
    resumeDesk,
    focusDesk
  };
})(window);
