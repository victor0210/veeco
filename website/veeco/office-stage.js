'use strict';

(function (global) {
  const SKIN_CATALOG = [
    {
      id: 'builtin-midnight-lab',
      nameZh: '深夜极客屋',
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
      palette: {
        wallBg: '#F2EFE4', wallTrim: '#8E846C', floorBg: '#D8E0C8', floorAccent: '#CBD5B7',
        outerBg: '#E6E4D8', deskTop: '#9E734B', deskFront: '#6B4729', deskTrim: '#3F2A17',
        plinthBg: 'rgba(249, 248, 241, 0.95)', plinthBorder: '#B8C4A3', plinthText: '#1F2937', plinthSub: '#4B5563',
        ceoCarpet: '#2D5A3D', ceoDesk: '#6B4729', accentGlow: '#65A30D', neonText: 'ZEN · AI', isDark: false
      }
    },
    {
      id: 'builtin-orbital-station',
      nameZh: '轨道空间站',
      palette: {
        wallBg: '#162033', wallTrim: '#2C3E5E', floorBg: '#0D1526', floorAccent: '#162440',
        outerBg: '#070C17', deskTop: '#2A3F5F', deskFront: '#1B2A44', deskTrim: '#0D1626',
        plinthBg: 'rgba(13, 21, 38, 0.94)', plinthBorder: '#2C4A70', plinthText: '#F0F9FF', plinthSub: '#7DD3FC',
        ceoCarpet: '#164E63', ceoDesk: '#1E3A5F', accentGlow: '#22D3EE', neonText: 'ORBIT · 01', isDark: true
      }
    },
    {
      id: 'builtin-trading-floor',
      nameZh: '量化交易厅',
      palette: {
        wallBg: '#14181F', wallTrim: '#2A3241', floorBg: '#0E1218', floorAccent: '#171E2A',
        outerBg: '#080A0F', deskTop: '#27303F', deskFront: '#19202B', deskTrim: '#0C1017',
        plinthBg: 'rgba(15, 19, 27, 0.94)', plinthBorder: '#2A3547', plinthText: '#F8FAFC', plinthSub: '#94A3B8',
        ceoCarpet: '#064E3B', ceoDesk: '#1E293B', accentGlow: '#10B981', neonText: 'ALPHA · 24H', isDark: true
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
      titleZh: '官网交互与像素舞台重构',
      summaryZh: '第 5 环执行中 · 正在完成 DPR 校准与离线资产打包。',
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
      titleZh: '飞书后台数据导出报表',
      summaryZh: '已在隔离 Chrome 槽位 9301 停靠，等待人工扫码验证后交回。',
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
      titleZh: '重构缓存失活与并发锁',
      summaryZh: '单元测试 146/146 通过，SHA-256 产物已归档待你验收。',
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
      titleZh: '飞书群周报线索核对',
      summaryZh: '正在比对 38 条新增群消息，按 message_id 去重并标出差异。',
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
      titleZh: '咖啡区待命 · 就绪派工',
      summaryZh: '点击「派发演示任务」或点此工位，看小人从咖啡角弧线跑回工位。',
      elapsed: '—'
    },
    {
      id: 'desk-6',
      seat: '#6',
      agent: 'grokbot',
      shirt: '#059669',
      variant: 0,
      status: 'idle',
      lineZh: '自动验收',
      titleZh: '健身区待命 · 第 6 环复核',
      summaryZh: '与 #1 保持异构均衡，待产出就绪后自动接力交叉验收。',
      elapsed: '—'
    }
  ];

  // Motion Design Skill: Brand Motion Constants (cubic ease-out & smooth arc interpolation)
  function easeOutCubic(u) {
    const t = Math.max(0, Math.min(1, u));
    return 1 - Math.pow(1 - t, 3);
  }
  function easeInOutSine(u) {
    const t = Math.max(0, Math.min(1, u));
    return -(Math.cos(Math.PI * t) - 1) / 2;
  }

  const state = {
    skinId: 'builtin-midnight-lab',
    notchMode: 'active',
    selectedDeskId: 'desk-1',
    desks: DESK_SPECS.map(d => Object.assign({}, d)),
    deskBounds: [],
    paused: false,
    dispatchAnim: null, // { deskId, startMs, fromX, fromY, toX, toY }
    skinFadeMs: 0,
    onDeskSelect: null,
    onStateChange: null
  };

  let rafId = null;
  let idleTimer = null;
  let officeDrawnOnce = false;
  let officeCanvas = null;
  let heroNotchCanvas = null;
  let capNotchCanvas = null;
  let officeVisible = false;
  let heroNotchVisible = true;
  let capNotchVisible = false;
  let lastOfficeW = 0;
  let lastOfficeH = 0;
  let officeBgCache = { key: '', canvas: null };

  function isReduced() {
    return typeof window !== 'undefined' &&
      window.matchMedia &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  function isPhone() {
    return typeof window !== 'undefined' && window.innerWidth < 640;
  }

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

  // Draw MacBook Notch Pet capsule (2x DPR)
  function drawNotchWingSprites(canvas, mode, t) {
    if (!canvas || !global.PixelSprites) return;
    const w = 310;
    const h = 36;
    const ctx = setupCanvas(canvas, w, h);
    ctx.clearRect(0, 0, w, h);

    const notchW = 110;
    const notchX = (w - notchW) / 2;
    const wingY = 3;
    const wingH = 28;
    const leftW = 90;
    const rightW = 90;
    const leftX = notchX - leftW + 4;
    const rightX = notchX + notchW - 4;

    ctx.fillStyle = '#09090C';
    ctx.strokeStyle = mode === 'blocked' ? 'rgba(245, 158, 11, 0.7)' : 'rgba(198, 241, 157, 0.35)';
    ctx.lineWidth = 1;
    drawRoundedRect(ctx, leftX, wingY, leftW + notchW + rightW - 8, wingH, 10);
    ctx.fill();
    ctx.stroke();

    // Center camera notch
    ctx.fillStyle = '#040507';
    drawRoundedRect(ctx, notchX, 0, notchW, 30, 9);
    ctx.fill();
    ctx.fillStyle = '#182235';
    ctx.beginPath();
    ctx.arc(w / 2, 14, 3.3, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#c6f19d';
    ctx.globalAlpha = 0.55;
    ctx.beginPath();
    ctx.arc(w / 2 - 0.8, 13.2, 1.1, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalAlpha = 1;

    const runningDesks = state.desks.filter(d => d.status === 'running');
    const blockedDesks = state.desks.filter(d => d.status === 'blocked');
    const doneDesks = state.desks.filter(d => d.status === 'done');

    if (mode === 'idle') {
      global.PixelSprites.drawAgent(ctx, { id: 'ceo', x: leftX + 24, y: 28, scale: 1.35, mood: 'nap', facing: 1, t });
      ctx.fillStyle = '#94A3B8';
      ctx.font = '600 10px "JetBrains Mono", monospace';
      ctx.fillText('IDLE', leftX + 42, 20);
      ctx.fillStyle = '#64748B';
      ctx.fillText('0/6', rightX + 54, 20);
      global.PixelSprites.drawPet(ctx, { kind: 'orange-cat', x: rightX + 26, y: 22, scale: 1.15, t, state: 'sleep', dir: -1 });
      return;
    }

    const leftAgentA = mode === 'blocked' ? (blockedDesks[0] || state.desks[1]) : (runningDesks[0] || state.desks[0]);
    const leftAgentB = runningDesks[1] || state.desks[3];

    global.PixelSprites.drawAgent(ctx, {
      id: leftAgentA.agent,
      shirt: leftAgentA.shirt,
      x: leftX + 22,
      y: 28,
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
        y: 28,
        scale: 1.35,
        mood: 'running',
        facing: 1,
        t: t + 450
      });
    }

    const runCount = runningDesks.length;
    ctx.strokeStyle = '#c6f19d';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(leftX + 72, 17, 7.5, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = '#ffffff';
    ctx.font = '700 9.5px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(runCount), leftX + 72, 17.5);

    const alertSprite = blockedDesks[0] || doneDesks[0] || state.desks[2];
    const alertMood = blockedDesks.length > 0 ? 'blocked' : (doneDesks.length > 0 ? 'done' : 'idle');
    global.PixelSprites.drawAgent(ctx, {
      id: alertSprite.agent,
      shirt: alertSprite.shirt,
      x: rightX + 24,
      y: 28,
      scale: 1.35,
      mood: alertMood,
      facing: -1,
      t
    });

    const attCount = blockedDesks.length;
    const revCount = doneDesks.length;
    if (attCount > 0) {
      ctx.fillStyle = 'rgba(245, 158, 11, 0.22)';
      ctx.strokeStyle = '#F59E0B';
      ctx.lineWidth = 1;
      drawRoundedRect(ctx, rightX + 41, 9, 22, 16, 6);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#FCD34D';
      ctx.font = '700 9.5px "JetBrains Mono", monospace';
      ctx.fillText('!' + attCount, rightX + 52, 17.5);
    }
    if (revCount > 0) {
      const rx = attCount > 0 ? rightX + 67 : rightX + 45;
      ctx.fillStyle = 'rgba(46, 158, 114, 0.24)';
      ctx.strokeStyle = '#2E9E72';
      ctx.lineWidth = 1;
      drawRoundedRect(ctx, rx, 9, 18, 16, 6);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#6EE7B7';
      ctx.font = '700 9.5px "JetBrains Mono", monospace';
      ctx.fillText('✓', rx + 9, 17.5);
    }
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
  }

  // Offscreen cache for static Pixel Office room geometry (0 redundant floor tile/text draws per tick)
  function getOfficeBgCanvas(skin, cssW, cssH, dpr, isNarrow) {
    const key = skin.id + '|' + cssW + 'x' + cssH + '@' + dpr;
    if (officeBgCache.key === key && officeBgCache.canvas) {
      return officeBgCache.canvas;
    }
    const off = officeBgCache.canvas || document.createElement('canvas');
    off.width = Math.round(cssW * dpr);
    off.height = Math.round(cssH * dpr);
    const ctx = off.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingEnabled = false;

    const pal = skin.palette;
    ctx.fillStyle = pal.outerBg;
    ctx.fillRect(0, 0, cssW, cssH);

    const pad = isNarrow ? 8 : 14;
    const bX = pad;
    const bY = pad;
    const bW = cssW - pad * 2;
    const bH = cssH - pad * 2;

    ctx.fillStyle = pal.isDark ? '#11221B' : '#DCE7CE';
    drawRoundedRect(ctx, bX, bY, bW, bH, 10);
    ctx.fill();

    const m = isNarrow ? 6 : 12;
    const roomX = bX + m;
    const roomY = bY + m;
    const roomW = bW - m * 2;
    const roomH = bH - m * 2;

    const tile = isNarrow ? 16 : 22;
    ctx.save();
    drawRoundedRect(ctx, roomX, roomY, roomW, roomH, 8);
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

    const wallH = isNarrow ? 32 : 42;
    ctx.fillStyle = pal.wallBg;
    ctx.fillRect(roomX, roomY, roomW, wallH);
    ctx.fillStyle = pal.wallTrim;
    ctx.fillRect(roomX, roomY + wallH - 4, roomW, 4);

    const ceoW = isNarrow ? roomW * 0.54 : roomW * 0.40;
    const ceoX = roomX + (roomW - ceoW) / 2;
    const ceoY = roomY + wallH + 8;
    const ceoH = isNarrow ? 50 : 68;
    ctx.fillStyle = pal.ceoCarpet;
    ctx.globalAlpha = 0.88;
    drawRoundedRect(ctx, ceoX, ceoY, ceoW, ceoH, 8);
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.strokeStyle = 'rgba(229, 186, 125, 0.45)';
    ctx.lineWidth = 1.4;
    drawRoundedRect(ctx, ceoX, ceoY, ceoW, ceoH, 8);
    ctx.stroke();

    const wingW = isNarrow ? roomW * 0.17 : roomW * 0.21;
    const wingY = roomY + wallH + 12;
    const wingH = roomH - wallH - 24;
    const westX = roomX + (isNarrow ? 6 : 12);
    const eastX = roomX + roomW - wingW - (isNarrow ? 6 : 12);

    ctx.fillStyle = pal.isDark ? '#2D211B' : '#DFC7A9';
    drawRoundedRect(ctx, westX, wingY, wingW, wingH, 8);
    ctx.fill();
    ctx.strokeStyle = pal.isDark ? '#543A2C' : '#B7936B';
    ctx.lineWidth = 1;
    drawRoundedRect(ctx, westX + 3, wingY + 3, wingW - 6, wingH - 6, 6);
    ctx.stroke();

    ctx.fillStyle = pal.isDark ? '#1A2433' : '#CBD5E1';
    drawRoundedRect(ctx, eastX, wingY, wingW, wingH, 8);
    ctx.fill();

    if (!isNarrow) {
      ctx.fillStyle = '#0F172A';
      drawRoundedRect(ctx, roomX + 16, roomY + 8, 124, 24, 5);
      ctx.fill();
      ctx.fillStyle = '#2E9E72';
      ctx.beginPath();
      ctx.arc(roomX + 28, roomY + 20, 3.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#E2E8F0';
      ctx.font = '600 10px "JetBrains Mono", monospace';
      ctx.fillText('FEISHU · SYNC', roomX + 38, roomY + 23.5);

      ctx.fillStyle = '#0F172A';
      drawRoundedRect(ctx, roomX + roomW - 144, roomY + 8, 128, 24, 5);
      ctx.fill();
      ctx.fillStyle = '#c6f19d';
      ctx.font = '600 10px "JetBrains Mono", monospace';
      ctx.fillText('GOALS 2.0 · LIVE', roomX + roomW - 134, roomY + 23.5);

      ctx.fillStyle = pal.plinthSub;
      ctx.font = '600 10px sans-serif';
      ctx.fillText('咖啡角', westX + 10, wingY + 18);
      ctx.fillText('健身区', eastX + 10, wingY + 18);
    }

    ctx.fillStyle = pal.accentGlow;
    ctx.font = (isNarrow ? '700 10px' : '700 11.5px') + ' "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.fillText('VEECO · ' + pal.neonText, roomX + roomW / 2, roomY + (isNarrow ? 19 : 24));
    ctx.fillStyle = '#E5BA7D';
    ctx.font = '600 10px sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText('CEO 行政套房', ceoX + 10, ceoY + 15);
    ctx.restore();

    officeBgCache = { key, canvas: off };
    return off;
  }

  // Draw full interactive 6-desk Pixel Office with Motion Design Skill choreography
  function renderOfficeScene(canvas, skin, t) {
    if (!canvas) return;
    const parent = canvas.parentElement;
    const cssW = Math.max(300, Math.round(lastOfficeW || (parent && parent.clientWidth) || canvas.clientWidth || 720));
    const cssH = Math.max(200, Math.round(lastOfficeH || (parent && parent.clientHeight) || canvas.clientHeight || 380));
    lastOfficeW = cssW;
    lastOfficeH = cssH;
    const isNarrow = cssW < 520;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const ctx = setupCanvas(canvas, cssW, cssH);
    const pal = skin.palette;

    const bgCanvas = getOfficeBgCanvas(skin, cssW, cssH, dpr, isNarrow);
    ctx.drawImage(bgCanvas, 0, 0, cssW, cssH);

    const pad = isNarrow ? 8 : 14;
    const m = isNarrow ? 6 : 12;
    const roomX = pad + m;
    const roomY = pad + m;
    const roomW = cssW - (pad + m) * 2;
    const roomH = cssH - (pad + m) * 2;
    const wallH = isNarrow ? 32 : 42;
    const ceoW = isNarrow ? roomW * 0.54 : roomW * 0.40;
    const ceoX = roomX + (roomW - ceoW) / 2;
    const ceoY = roomY + wallH + 8;
    const ceoH = isNarrow ? 50 : 68;
    const wingW = isNarrow ? roomW * 0.17 : roomW * 0.21;
    const wingY = roomY + wallH + 12;
    const wingH = roomH - wallH - 24;
    const westX = roomX + (isNarrow ? 6 : 12);
    const eastX = roomX + roomW - wingW - (isNarrow ? 6 : 12);

    ctx.save();
    drawRoundedRect(ctx, roomX, roomY, roomW, roomH, 8);
    ctx.clip();

    // Ambient Layer: Rising coffee steam particles in West Cafe
    if (!isNarrow) {
      for (let i = 0; i < 3; i++) {
        const phase = ((t * 0.00055) + i * 0.33) % 1;
        const sx = westX + wingW * 0.5 + Math.sin(phase * Math.PI * 2 + i) * 4;
        const sy = wingY + wingH * 0.42 - phase * 22;
        ctx.fillStyle = pal.isDark ? 'rgba(255,255,255,' + (0.45 * (1 - phase)).toFixed(2) + ')' : 'rgba(120,75,45,' + (0.35 * (1 - phase)).toFixed(2) + ')';
        ctx.fillRect(Math.round(sx), Math.round(sy), 2, 2);
      }
    }

    // CEO sprite & desk
    const ceoDeskW = isNarrow ? 46 : 68;
    const ceoDeskH = isNarrow ? 16 : 22;
    const ceoDeskX = ceoX + (ceoW - ceoDeskW) / 2;
    const ceoDeskY = ceoY + (isNarrow ? 24 : 36);
    if (global.PixelSprites) {
      global.PixelSprites.drawAgent(ctx, {
        id: 'ceo', shirt: '#E5BA7D',
        x: ceoDeskX + ceoDeskW / 2, y: ceoDeskY + 5,
        scale: isNarrow ? 1.3 : 1.9, mood: 'chat', seated: true, t
      });
    }
    ctx.fillStyle = pal.ceoDesk;
    drawRoundedRect(ctx, ceoDeskX, ceoDeskY, ceoDeskW, ceoDeskH, 3);
    ctx.fill();

    // 6-desk grid
    const gridX = westX + wingW + (isNarrow ? 8 : 18);
    const gridW = eastX - gridX - (isNarrow ? 8 : 18);
    const gridY = ceoY + ceoH + (isNarrow ? 14 : 24);
    const colGap = gridW / 3;
    const rowGap = isNarrow ? 74 : Math.min(106, Math.max(82, (roomH - (gridY - roomY) - 24) / 2));
    const deskW = isNarrow ? 48 : Math.min(86, colGap - 18);
    const deskH = isNarrow ? 16 : 26;

    const centers = [];
    state.deskBounds = [];
    state.desks.forEach((desk, idx) => {
      const col = idx % 3;
      const row = Math.floor(idx / 3);
      const cx = gridX + col * colGap + colGap / 2;
      const cy = gridY + row * rowGap + (isNarrow ? 22 : 30);
      centers.push({ x: cx, y: cy, desk });
      state.deskBounds.push({
        id: desk.id,
        x: cx - deskW / 2 - 8,
        y: cy - 42,
        w: deskW + 16,
        h: 82
      });
    });

    // Collaboration arcs (#1 <-> #4 parallel_shared, #1 <-> #3 sequence_conflict)
    if (centers.length >= 4) {
      ctx.save();
      ctx.setLineDash([5, 4]);
      ctx.lineDashOffset = -(t / 50);
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.52)';
      ctx.lineWidth = isNarrow ? 1.3 : 1.8;
      ctx.beginPath();
      ctx.moveTo(centers[0].x, centers[0].y + 6);
      ctx.lineTo(centers[3].x, centers[3].y - 14);
      ctx.stroke();

      ctx.strokeStyle = 'rgba(198, 241, 157, 0.45)';
      ctx.beginPath();
      ctx.moveTo(centers[0].x + 20, centers[0].y + 4);
      ctx.lineTo(centers[2].x - 20, centers[2].y + 4);
      ctx.stroke();
      ctx.restore();
    }

    // Active dispatch animation check (Motion Design Skill: Anticipation -> Arc -> Squash & Stretch)
    let animDeskId = null;
    let animProgress = 1;
    if (state.dispatchAnim) {
      const elapsed = t - state.dispatchAnim.startMs;
      if (elapsed >= 1050) {
        const d = state.desks.find(item => item.id === state.dispatchAnim.deskId);
        if (d) {
          d.status = 'running';
          d.titleZh = '新派工 · 自动解析 7 环上下文';
          d.summaryZh = '已完成工位接管，正在本地沙盒执行第 4 环拆解。';
          d.elapsed = '00:08';
        }
        state.dispatchAnim = null;
        if (state.onStateChange) state.onStateChange();
      } else {
        animDeskId = state.dispatchAnim.deskId;
        animProgress = Math.max(0, elapsed / 1050);
      }
    }

    centers.forEach(({ x: cx, y: cy, desk }) => {
      const isSelected = state.selectedDeskId === desk.id;
      if (isSelected) {
        ctx.save();
        ctx.strokeStyle = '#c6f19d';
        ctx.lineWidth = 2;
        drawRoundedRect(ctx, cx - deskW / 2 - 7, cy - 38, deskW + 14, 76, 9);
        ctx.stroke();
        ctx.restore();
      }

      // Seated agent at desk (skip if currently mid-flight in dispatchAnim)
      if (desk.status !== 'idle' && desk.id !== animDeskId && global.PixelSprites) {
        global.PixelSprites.drawAgent(ctx, {
          id: desk.agent, shirt: desk.shirt, variant: desk.variant,
          x: cx, y: cy + 4, scale: isNarrow ? 1.3 : 1.95,
          mood: desk.status === 'blocked' ? 'blocked' : (desk.status === 'done' ? 'done' : 'running'),
          seated: true, t
        });
      }

      // Squash & Stretch arrival bounce (last 140ms of dispatch)
      if (desk.id === animDeskId && animProgress > 0.86 && global.PixelSprites) {
        const landT = (animProgress - 0.86) / 0.14;
        const squash = Math.sin(landT * Math.PI) * 0.16;
        ctx.save();
        ctx.translate(cx, cy + 4);
        ctx.scale(1 + squash, 1 - squash * 0.8);
        global.PixelSprites.drawAgent(ctx, {
          id: desk.agent, shirt: desk.shirt, variant: desk.variant,
          x: 0, y: 0, scale: isNarrow ? 1.3 : 1.95,
          mood: 'running', seated: true, t
        });
        ctx.restore();
      }

      // Desk geometry
      const dx = cx - deskW / 2;
      const dy = cy;
      ctx.fillStyle = pal.deskTop;
      drawRoundedRect(ctx, dx, dy, deskW, deskH * 0.65, 3);
      ctx.fill();
      ctx.fillStyle = pal.deskFront;
      ctx.fillRect(dx + 1, dy + deskH * 0.6, deskW - 2, deskH * 0.4);
      ctx.fillStyle = pal.deskTrim;
      ctx.fillRect(dx + 1, dy + deskH - 2, deskW - 2, 2);

      // Monitor glow
      const monW = isNarrow ? 16 : 26;
      const monH = isNarrow ? 7 : 12;
      const glowColor = desk.status === 'blocked'
        ? '#F59E0B'
        : (desk.status === 'done' ? '#2E9E72' : (desk.status === 'running' ? pal.accentGlow : '#475569'));
      ctx.fillStyle = '#0F172A';
      ctx.fillRect(cx - monW / 2, dy + 2, monW, monH);
      ctx.fillStyle = glowColor;
      ctx.fillRect(cx - monW / 2 + 1.5, dy + 3.5, monW - 3, monH - 3);

      // Plinth
      const pw = isNarrow ? 54 : Math.min(98, colGap - 10);
      const ph = isNarrow ? 16 : 20;
      const px = cx - pw / 2;
      const py = dy + deskH + 5;
      ctx.fillStyle = pal.plinthBg;
      ctx.strokeStyle = isSelected ? '#c6f19d' : pal.plinthBorder;
      ctx.lineWidth = 1;
      drawRoundedRect(ctx, px, py, pw, ph, 5);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = glowColor;
      ctx.beginPath();
      ctx.arc(px + (isNarrow ? 6 : 9), py + ph / 2, isNarrow ? 2.4 : 3, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = pal.plinthText;
      ctx.font = (isNarrow ? '600 8px' : '600 9.5px') + ' sans-serif';
      const labelTxt = isNarrow ? `${desk.seat} ${desk.agent.slice(0, 4)}` : `${desk.seat} ${desk.lineZh}`;
      ctx.fillText(labelTxt, px + (isNarrow ? 12 : 16), py + (isNarrow ? 11 : 13.5));

      if (desk.status === 'done') {
        ctx.fillStyle = '#2E9E72';
        drawRoundedRect(ctx, cx - 22, cy - (isNarrow ? 30 : 44), 44, 14, 6);
        ctx.fill();
        ctx.fillStyle = '#FFFFFF';
        ctx.font = '700 8.5px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText('DONE ✓', cx, cy - (isNarrow ? 20 : 34));
        ctx.textAlign = 'left';
      } else if (desk.status === 'blocked') {
        ctx.fillStyle = '#F59E0B';
        drawRoundedRect(ctx, cx - 26, cy - (isNarrow ? 30 : 44), 52, 14, 6);
        ctx.fill();
        ctx.fillStyle = '#111110';
        ctx.font = '700 8.5px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText('AUTH!', cx, cy - (isNarrow ? 20 : 34));
        ctx.textAlign = 'left';
      }
    });

    // Idle agents & Arc Dispatch Choreography
    if (global.PixelSprites) {
      const cafePos = { x: westX + wingW * 0.5, y: wingY + wingH * 0.56 };
      const gymPos = { x: eastX + wingW * 0.5, y: wingY + wingH * 0.58 };
      const idleDesks = state.desks.filter(d => d.status === 'idle' && d.id !== animDeskId);

      if (idleDesks[0]) {
        global.PixelSprites.drawAgent(ctx, {
          id: idleDesks[0].agent, shirt: idleDesks[0].shirt,
          x: cafePos.x, y: cafePos.y, scale: isNarrow ? 1.3 : 1.95, mood: 'coffee', facing: 1, t
        });
      }
      if (idleDesks[1]) {
        global.PixelSprites.drawAgent(ctx, {
          id: idleDesks[1].agent, shirt: idleDesks[1].shirt,
          x: gymPos.x, y: gymPos.y, scale: isNarrow ? 1.3 : 1.95, mood: 'dumbbell', facing: -1, t
        });
      }

      // Render mid-flight curved Arc dispatch sprite (Anticipation 0..0.14 -> Arc 0.14..0.86)
      if (state.dispatchAnim && animProgress <= 0.86) {
        const animDesk = state.desks.find(d => d.id === animDeskId);
        const targetCenter = centers.find(c => c.desk.id === animDeskId);
        if (animDesk && targetCenter) {
          const sx = animDesk.id === 'desk-6' ? gymPos.x : cafePos.x;
          const sy = animDesk.id === 'desk-6' ? gymPos.y : cafePos.y;
          const ex = targetCenter.x;
          const ey = targetCenter.y + 4;

          if (animProgress < 0.14) {
            // Anticipation squash before takeoff
            const p = animProgress / 0.14;
            const sq = Math.sin(p * Math.PI) * 0.16;
            ctx.save();
            ctx.translate(sx, sy);
            ctx.scale(1 + sq, 1 - sq);
            global.PixelSprites.drawAgent(ctx, {
              id: animDesk.agent, shirt: animDesk.shirt, x: 0, y: 0,
              scale: isNarrow ? 1.3 : 1.95, mood: 'idle', facing: ex >= sx ? 1 : -1, t
            });
            ctx.restore();
          } else {
            // Curved arc travel with cubic ease-out
            const u = easeOutCubic((animProgress - 0.14) / 0.72);
            const arcLift = Math.sin(u * Math.PI) * 24;
            const curX = sx + (ex - sx) * u;
            const curY = sy + (ey - sy) * u - arcLift;
            // Draw soft shadow on floor beneath arc
            ctx.fillStyle = 'rgba(0,0,0,0.28)';
            ctx.beginPath();
            ctx.ellipse(curX, sy + (ey - sy) * u + 2, 8, 3, 0, 0, Math.PI * 2);
            ctx.fill();
            global.PixelSprites.drawAgent(ctx, {
              id: animDesk.agent, shirt: animDesk.shirt, x: curX, y: curY,
              scale: isNarrow ? 1.3 : 1.95, mood: 'walk', facing: ex >= sx ? 1 : -1, t
            });
          }
        }
      }

      // Orange cat patrolling hallway with smooth sine walk
      const catX = roomX + roomW * 0.34 + Math.sin(t / 1900) * (isNarrow ? 16 : 38);
      const catDir = Math.cos(t / 1900) >= 0 ? 1 : -1;
      global.PixelSprites.drawPet(ctx, {
        kind: 'orange-cat', x: catX, y: ceoY + ceoH + (isNarrow ? 9 : 14),
        scale: isNarrow ? 1.15 : 1.65, t, state: 'walk', dir: catDir,
        happy: Math.floor(t / 4000) % 2 === 0
      });
    }

    // Subtle skin transition cross-fade wash
    if (state.skinFadeMs > 0) {
      const age = t - state.skinFadeMs;
      if (age < 220) {
        const a = 0.25 * (1 - easeInOutSine(age / 220));
        ctx.fillStyle = pal.isDark ? `rgba(15,31,16,${a.toFixed(2)})` : `rgba(255,255,255,${a.toFixed(2)})`;
        ctx.fillRect(roomX, roomY, roomW, roomH);
      } else {
        state.skinFadeMs = 0;
      }
    }

    officeDrawnOnce = true;
    ctx.restore();
  }

  function renderAllStatic(t) {
    const stamp = typeof t === 'number' ? t : 1600;
    if (heroNotchCanvas && heroNotchVisible) drawNotchWingSprites(heroNotchCanvas, state.notchMode, stamp);
    if (capNotchCanvas && capNotchVisible) drawNotchWingSprites(capNotchCanvas, 'blocked', stamp);
    if (officeCanvas && officeVisible) {
      const pane = officeCanvas.closest('#veecoPaneOffice');
      if (!pane || !pane.hidden) {
        renderOfficeScene(officeCanvas, getSkin(state.skinId), stamp);
      }
    }
  }

  function stepDispatch(now) {
    if (state.paused || isReduced()) {
      rafId = null;
      return;
    }
    if (!document.hidden) {
      if (officeCanvas && officeVisible) {
        const pane = officeCanvas.closest('#veecoPaneOffice');
        if (!pane || !pane.hidden) {
          renderOfficeScene(officeCanvas, getSkin(state.skinId), now);
        }
      }
      if (heroNotchCanvas && heroNotchVisible) drawNotchWingSprites(heroNotchCanvas, state.notchMode, now);
    }
    if (state.dispatchAnim) {
      rafId = requestAnimationFrame(stepDispatch);
    } else {
      rafId = null;
      scheduleAmbient();
    }
  }

  function scheduleAmbient() {
    if (idleTimer || rafId || state.paused || isReduced() || isPhone()) return;
    idleTimer = setTimeout(() => {
      idleTimer = null;
      if (state.paused || isReduced() || isPhone()) return;
      if (state.dispatchAnim) {
        rafId = requestAnimationFrame(stepDispatch);
        return;
      }
      if (!document.hidden) {
        renderAllStatic(performance.now());
      }
      scheduleAmbient();
    }, 450);
  }

  function startLoop() {
    if (state.paused || isReduced() || isPhone()) {
      renderAllStatic(1600);
      return;
    }
    if (state.dispatchAnim) {
      if (idleTimer) { clearTimeout(idleTimer); idleTimer = null; }
      if (!rafId) rafId = requestAnimationFrame(stepDispatch);
    } else {
      scheduleAmbient();
    }
  }

  function setPaused(next) {
    state.paused = Boolean(next);
    if (state.paused) {
      if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
      if (idleTimer) { clearTimeout(idleTimer); idleTimer = null; }
      renderAllStatic(1600);
    } else {
      startLoop();
    }
  }

  function dispatchDemoTask(preferredId) {
    const target = (preferredId && state.desks.find(d => d.id === preferredId)) ||
      state.desks.find(d => d.status === 'idle') ||
      state.desks[4];
    if (!target) return null;
    target.status = 'idle';
    state.selectedDeskId = target.id;
    state.dispatchAnim = { deskId: target.id, startMs: performance.now() };
    if (isReduced() || isPhone() || state.paused) {
      target.status = 'running';
      target.titleZh = '新派工 · 自动解析 7 环上下文';
      target.summaryZh = '已完成工位接管，正在本地沙盒执行第 4 环拆解。';
      target.elapsed = '00:08';
      state.dispatchAnim = null;
      renderAllStatic(1600);
      if (state.onStateChange) state.onStateChange();
    } else {
      startLoop();
    }
    return target;
  }

  function resumeBlockedDesk() {
    const d = state.desks.find(item => item.id === 'desk-2');
    if (!d) return;
    d.status = d.status === 'blocked' ? 'running' : 'blocked';
    d.titleZh = d.status === 'running' ? '飞书后台导出报表 · 已交回' : '飞书后台数据导出报表';
    d.summaryZh = d.status === 'running'
      ? '已从 Chrome 9301 接回控制权，正在完成 SHA-256 对账。'
      : '已在隔离 Chrome 槽位 9301 停靠，等待人工扫码验证后交回。';
    state.notchMode = d.status === 'blocked' ? 'blocked' : 'active';
    renderAllStatic(performance.now());
    if (state.onStateChange) state.onStateChange();
  }

  function setSkin(skinId) {
    state.skinId = getSkin(skinId).id;
    state.skinFadeMs = performance.now();
    renderAllStatic(state.skinFadeMs);
  }

  function setNotchMode(mode) {
    state.notchMode = mode;
    if (mode === 'blocked') {
      state.desks[1].status = 'blocked';
    } else if (mode === 'idle') {
      state.desks.forEach(d => { d.status = 'idle'; });
    } else {
      state.desks[0].status = 'running';
      state.desks[1].status = 'blocked';
      state.desks[2].status = 'done';
      state.desks[3].status = 'running';
    }
    renderAllStatic(performance.now());
    if (state.onStateChange) state.onStateChange();
  }

  function init(opts) {
    officeCanvas = opts.officeCanvas || null;
    heroNotchCanvas = opts.heroNotchCanvas || null;
    capNotchCanvas = opts.capNotchCanvas || null;
    state.onDeskSelect = opts.onDeskSelect || null;
    state.onStateChange = opts.onStateChange || null;

    if (heroNotchCanvas) {
      heroNotchCanvas.style.cursor = 'pointer';
      heroNotchCanvas.addEventListener('click', () => {
        const order = ['active', 'blocked', 'idle'];
        const next = order[(order.indexOf(state.notchMode) + 1) % order.length];
        setNotchMode(next);
      });
      if ('IntersectionObserver' in window) {
        new IntersectionObserver((entries) => {
          const vis = entries.some(en => en.isIntersecting);
          if (vis && !heroNotchVisible) {
            heroNotchVisible = true;
            drawNotchWingSprites(heroNotchCanvas, state.notchMode, performance.now());
          } else {
            heroNotchVisible = vis;
          }
        }, { rootMargin: '0px', threshold: 0.05 }).observe(heroNotchCanvas);
      }
    }

    if (capNotchCanvas) {
      if ('IntersectionObserver' in window) {
        new IntersectionObserver((entries) => {
          const vis = entries.some(en => en.isIntersecting);
          if (vis && !capNotchVisible) {
            capNotchVisible = true;
            drawNotchWingSprites(capNotchCanvas, 'blocked', performance.now());
          } else {
            capNotchVisible = vis;
          }
        }, { rootMargin: '0px', threshold: 0.05 }).observe(capNotchCanvas);
      } else {
        capNotchVisible = true;
      }
    }

    if (officeCanvas) {
      if ('ResizeObserver' in window && officeCanvas.parentElement) {
        let resizeRaf = 0;
        const ro = new ResizeObserver((entries) => {
          const rect = entries[0] && entries[0].contentRect;
          const nw = rect ? Math.round(rect.width) : 0;
          const nh = rect ? Math.round(rect.height) : 0;
          if (!nw || !nh || (nw === lastOfficeW && nh === lastOfficeH)) return;
          lastOfficeW = nw;
          lastOfficeH = nh;
          if (!officeDrawnOnce || !officeVisible || resizeRaf) return;
          resizeRaf = requestAnimationFrame(() => {
            resizeRaf = 0;
            renderOfficeScene(officeCanvas, getSkin(state.skinId), performance.now());
          });
        });
        ro.observe(officeCanvas.parentElement);
      }
      officeCanvas.addEventListener('click', (e) => {
        const rect = officeCanvas.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const hit = state.deskBounds.find(b => x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h);
        if (hit) {
          const desk = state.desks.find(d => d.id === hit.id);
          if (desk && desk.status === 'idle') {
            dispatchDemoTask(desk.id);
          } else if (desk) {
            state.selectedDeskId = desk.id;
            officeVisible = true;
            renderOfficeScene(officeCanvas, getSkin(state.skinId), performance.now());
          }
          if (state.onDeskSelect && desk) state.onDeskSelect(desk);
        }
      });

      if ('IntersectionObserver' in window) {
        const io = new IntersectionObserver((entries) => {
          const vis = entries.some(en => en.isIntersecting);
          if (vis && !officeVisible) {
            officeVisible = true;
            const pane = officeCanvas.closest('#veecoPaneOffice');
            if (!pane || !pane.hidden) {
              renderOfficeScene(officeCanvas, getSkin(state.skinId), performance.now());
            }
          } else {
            officeVisible = vis;
          }
        }, { rootMargin: '0px', threshold: 0.05 });
        io.observe(officeCanvas);
      } else {
        officeVisible = true;
      }
    }

    requestAnimationFrame(() => {
      if (heroNotchCanvas) drawNotchWingSprites(heroNotchCanvas, state.notchMode, 1600);
    });
    if (document.readyState === 'complete') {
      setTimeout(startLoop, 300);
    } else {
      window.addEventListener('load', () => setTimeout(startLoop, 300), { once: true });
    }
  }

  global.VeecoStage = {
    SKIN_CATALOG,
    getState: () => state,
    init,
    setSkin,
    setNotchMode,
    setPaused,
    dispatchDemoTask,
    resumeBlockedDesk,
    selectDesk(id) {
      state.selectedDeskId = id;
      renderAllStatic(performance.now());
    },
    redraw: renderAllStatic
  };
})(window);
