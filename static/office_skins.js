'use strict';

/* ============================================================================
   Apliot Open Skin Studio, 16x16 Pixel Element Painter & Community Skin Market
   - Protocol: apliot.skin-pack.v1
   - Strict CSP compliant: ZERO inline style="..." attributes, ZERO data: URLs
   - Uses Canvas thumbnails & native <input type="color"> pickers for live preview
   ============================================================================ */

(function (global) {
  const SKIN_PACK_FORMAT = 'apliot.skin-pack.v1';
  const AUTHOR_STORAGE_KEY = 'apliot.skinAuthor.v1';

  const SKIN_CATEGORY_NAMES = {
    light: '浅色工作室',
    dark: '深色护眼',
    specialty: '特色主题',
  };

  const WALL_PATTERN_NAMES = {
    solid: '素色灰泥',
    panel: '科技护墙板',
    brick: '砖纹墙面',
    wainscot: '半高护墙木饰',
  };

  const FLOOR_PATTERN_NAMES = {
    oak: '暖橡木条纹',
    checker: '间隔瓷砖',
    terrazzo: '水磨石纹理',
    'tech-grid': '精密微网格',
  };

  const ELEMENT_ZONE_NAMES = {
    floor: '地板摆件',
    wall: '墙面挂件',
    rug: '地毯层（可叠加）',
  };

  const BASE_SKIN_DEFAULTS = {
    'warm-oak': {
      wallBg: '#F5EFE4', wallTrim: '#DFD2BD', wallPattern: 'solid',
      floorBg: '#EEDEC7', floorAccent: '#E7D3B5', floorPattern: 'oak', outerBg: '#EAE4DA',
      deskTop: '#D99B58', deskFront: '#8F5B2D', deskTrim: '#5C3819',
      plinthBg: 'rgba(255, 251, 245, 0.94)', plinthBorder: '#D6C7B2', plinthText: '#1E293B', plinthSub: '#64748B',
      rackFill: '#293548', ceoCarpet: '#7F1D1D', ceoDesk: '#78350F', accentGlow: '#2563EB',
      neonText: 'AI · LIVE', isDark: false, atc: false,
    },
    'midnight-lab': {
      wallBg: '#1E293B', wallTrim: '#334155', wallPattern: 'panel',
      floorBg: '#111827', floorAccent: '#192338', floorPattern: 'checker', outerBg: '#0B0F19',
      deskTop: '#334155', deskFront: '#1E293B', deskTrim: '#0F172A',
      plinthBg: 'rgba(15, 23, 42, 0.92)', plinthBorder: '#334155', plinthText: '#F8FAFC', plinthSub: '#94A3B8',
      rackFill: '#0F172A', ceoCarpet: '#172554', ceoDesk: '#334155', accentGlow: '#38BDF8',
      neonText: 'AI · LAB', isDark: true, atc: false,
    },
    'sunlit-loft': {
      wallBg: '#F6EDE4', wallTrim: '#D6B8A6', wallPattern: 'brick',
      floorBg: '#F3F1EC', floorAccent: '#E5E2DC', floorPattern: 'terrazzo', outerBg: '#ECE7DF',
      deskTop: '#E7C9A9', deskFront: '#A47148', deskTrim: '#6F4E37',
      plinthBg: 'rgba(255, 255, 255, 0.95)', plinthBorder: '#CBD5E1', plinthText: '#0F172A', plinthSub: '#475569',
      rackFill: '#334155', ceoCarpet: '#0F766E', ceoDesk: '#8B5A2B', accentGlow: '#10B981',
      neonText: 'LOFT · AI', isDark: false, atc: false,
    },
    'atc-deck': {
      wallBg: '#0F1B30', wallTrim: '#1E3A5F', wallPattern: 'panel',
      floorBg: '#0B1120', floorAccent: '#13203A', floorPattern: 'checker', outerBg: '#070D1A',
      deskTop: '#16243D', deskFront: '#0F1A2E', deskTrim: '#1E3A5F',
      plinthBg: 'rgba(10, 18, 34, 0.94)', plinthBorder: '#1E3A5F', plinthText: '#E2E8F0', plinthSub: '#93C5FD',
      rackFill: '#091120', ceoCarpet: '#1E3A5F', ceoDesk: '#16243D', accentGlow: '#38BDF8',
      neonText: 'ATC · OPS', isDark: true, atc: true,
    },
  };

  function getSavedAuthor() {
    try { return localStorage.getItem(AUTHOR_STORAGE_KEY) || '工作室创作者'; } catch { return '工作室创作者'; }
  }

  function saveAuthorPref(name) {
    try { if (name) localStorage.setItem(AUTHOR_STORAGE_KEY, String(name).slice(0, 32)); } catch {}
  }

  function resolveOfficePalette(layout) {
    const lay = layout || {};
    const themeKey = lay.theme || 'warm-oak';
    const themes = global.OFFICE_THEMES || {};
    const themeObj = themes[themeKey] || themes['warm-oak'] || {};
    const base = BASE_SKIN_DEFAULTS[themeKey] || BASE_SKIN_DEFAULTS['warm-oak'];
    const ov = (lay.skin_palette && typeof lay.skin_palette === 'object') ? lay.skin_palette : {};
    const wall = lay.wall || themeObj.wall || 'cream';
    const wallPatternFallback = ov.wallPattern || (wall === 'brick' ? 'brick' : (wall === 'slate' || wall === 'navy' ? 'panel' : base.wallPattern));
    const floorPatternFallback = ov.floorPattern || lay.floor || themeObj.floor || base.floorPattern;
    const isDark = ov.isDark !== undefined ? Boolean(ov.isDark)
      : (wall === 'slate' || wall === 'navy' || themeKey === 'midnight-lab' || themeKey === 'atc-deck');
    return {
      ...base,
      ...themeObj,
      ...ov,
      wallPattern: wallPatternFallback,
      floorPattern: floorPatternFallback,
      isDark,
      atc: ov.atc !== undefined ? Boolean(ov.atc) : Boolean(themeObj.atc),
      plinthText: ov.plinthText || (isDark ? '#F8FAFC' : '#1E293B'),
      plinthSub: ov.plinthSub || (isDark ? '#94A3B8' : '#64748B'),
      plinthBg: ov.plinthBg || (isDark ? 'rgba(15, 23, 42, 0.92)' : base.plinthBg),
      plinthBorder: ov.plinthBorder || (isDark ? '#334155' : base.plinthBorder),
      outerBg: ov.outerBg || (isDark ? '#0B0F19' : '#EAE4DA'),
    };
  }

  function findCustomElement(layout, kind) {
    if (!kind || typeof kind !== 'string' || !kind.startsWith('custom:')) return null;
    const eid = kind.slice(7);
    const list = layout?.custom_elements || [];
    return list.find(e => e && e.id === eid) || null;
  }

  function drawCustomElement(ctx, el, x, y, size) {
    if (!ctx || !el || !Array.isArray(el.rows) || !el.palette) return;
    const scale = Math.max(1, (size || 32) / 16);
    const pad = ((size || 40) - 16 * scale) / 2;
    if (global.PixelSprites?.drawMatrix) {
      global.PixelSprites.drawMatrix(ctx, el.rows, el.palette, x + pad, y + pad, scale, false);
    }
  }

  function computeComplementaryFloor(hex) {
    if (!global.PixelSprites?.shadeHex) return hex;
    return global.PixelSprites.shadeHex(hex, -14);
  }

  function applySkinPaletteField(draft, key, value) {
    if (!draft) return;
    const pal = resolveOfficePalette(draft);
    draft.skin_palette = { ...(draft.skin_palette || {}) };
    draft.skin_palette[key] = value;
    if (key === 'floorBg') {
      draft.skin_palette.floorAccent = computeComplementaryFloor(value);
    }
    if (key === 'wallBg') {
      draft.skin_palette.wallTrim = global.PixelSprites?.shadeHex
        ? global.PixelSprites.shadeHex(value, pal.isDark ? 24 : -26)
        : value;
      draft.skin_palette.outerBg = global.PixelSprites?.shadeHex
        ? global.PixelSprites.shadeHex(value, pal.isDark ? -14 : -10)
        : value;
      const clean = String(value || '').replace('#', '');
      if (/^[0-9A-Fa-f]{6}$/.test(clean)) {
        const r = parseInt(clean.slice(0, 2), 16);
        const g = parseInt(clean.slice(2, 4), 16);
        const b = parseInt(clean.slice(4, 6), 16);
        const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
        draft.skin_palette.isDark = lum < 0.44;
      }
    }
    if (key === 'deskTop' && global.PixelSprites?.shadeHex) {
      draft.skin_palette.deskFront = global.PixelSprites.shadeHex(value, -55);
      draft.skin_palette.deskTrim = global.PixelSprites.shadeHex(value, -90);
    }
  }

  // ---------------------------------------------------------------------------
  // Miniature Studio & Marketplace Canvas Previews (100% CSP Safe)
  // ---------------------------------------------------------------------------

  function renderOfficePreviewThumb(canvas, skinPack) {
    if (!canvas || !skinPack) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = canvas.clientWidth || Number(canvas.getAttribute('width')) || 280;
    const h = canvas.clientHeight || Number(canvas.getAttribute('height')) || 148;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext('2d');
    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingEnabled = false;

    const lay = {
      ...(skinPack.preset_layout || {}),
      skin_id: skinPack.id,
      skin_palette: skinPack.palette || skinPack.preset_layout?.skin_palette || null,
      custom_elements: skinPack.custom_elements || skinPack.preset_layout?.custom_elements || [],
    };
    const pal = resolveOfficePalette(lay);
    const wallH = Math.round(h * 0.24);

    // Back wall & pattern
    ctx.fillStyle = pal.wallBg;
    ctx.fillRect(0, 0, w, wallH);
    ctx.fillStyle = pal.wallTrim;
    ctx.fillRect(0, wallH - 3, w, 3);
    if (pal.wallPattern === 'brick') {
      ctx.fillStyle = 'rgba(180,120,90,0.16)';
      for (let by = 4; by < wallH - 4; by += 8) {
        const off = ((by / 8) % 2) * 10;
        for (let bx = off; bx < w; bx += 20) ctx.fillRect(bx, by, 16, 5);
      }
    } else if (pal.wallPattern === 'wainscot') {
      ctx.fillStyle = pal.wallTrim;
      ctx.fillRect(0, Math.round(wallH * 0.56), w, Math.round(wallH * 0.44) - 3);
    } else if (pal.wallPattern === 'panel') {
      ctx.fillStyle = 'rgba(255,255,255,0.06)';
      for (let px = 0; px < w; px += 18) ctx.fillRect(px, 0, 1, wallH - 3);
    }

    // Floor & pattern
    const fPattern = pal.floorPattern || lay.floor;
    ctx.fillStyle = pal.floorBg;
    ctx.fillRect(0, wallH, w, h - wallH);
    if (fPattern === 'checker') {
      const sz = 14;
      for (let fy = wallH; fy < h; fy += sz) {
        for (let fx = 0; fx < w; fx += sz) {
          if ((((fx / sz) | 0) + (((fy - wallH) / sz) | 0)) % 2 === 1) {
            ctx.fillStyle = pal.floorAccent;
            ctx.fillRect(fx, fy, sz, sz);
          }
        }
      }
    } else if (fPattern === 'tech-grid') {
      ctx.strokeStyle = pal.atc ? 'rgba(56,189,248,0.22)' : 'rgba(148,163,184,0.16)';
      ctx.lineWidth = 1;
      for (let gx = 0; gx < w; gx += 16) { ctx.beginPath(); ctx.moveTo(gx, wallH); ctx.lineTo(gx, h); ctx.stroke(); }
      for (let gy = wallH; gy < h; gy += 16) { ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(w, gy); ctx.stroke(); }
    } else if (fPattern === 'oak') {
      ctx.fillStyle = pal.floorAccent;
      for (let py = wallH; py < h; py += 10) {
        if (((py - wallH) / 10) % 2 === 1) ctx.fillRect(0, py, w, 9);
      }
    } else if (fPattern === 'terrazzo') {
      const sp = ['#D97706', '#2563EB', '#059669', '#E11D48'];
      for (let i = 0; i < 36; i++) {
        ctx.fillStyle = sp[i % sp.length] + '66';
        ctx.fillRect((i * 47) % (w - 6) + 3, wallH + 4 + ((i * 29) % Math.max(10, h - wallH - 8)), 3, 2);
      }
    }

    // Wall windows + Neon sign
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(Math.round(w * 0.08), 5, 34, wallH - 11);
    ctx.fillRect(Math.round(w * 0.56), 5, 34, wallH - 11);
    ctx.fillStyle = pal.isDark ? '#1E293B' : '#BAE6FD';
    ctx.fillRect(Math.round(w * 0.08) + 2, 7, 30, wallH - 15);
    ctx.fillRect(Math.round(w * 0.56) + 2, 7, 30, wallH - 15);

    ctx.fillStyle = '#0F172A';
    ctx.fillRect(Math.round(w * 0.36), 6, 46, 15);
    ctx.strokeStyle = pal.accentGlow || '#38BDF8';
    ctx.lineWidth = 1.2;
    ctx.strokeRect(Math.round(w * 0.36), 6, 46, 15);
    ctx.fillStyle = pal.accentGlow || '#38BDF8';
    ctx.font = 'bold 7.5px monospace';
    ctx.textAlign = 'center';
    ctx.fillText((pal.neonText || 'AI · LIVE').slice(0, 9), Math.round(w * 0.36) + 23, 16);

    // Mini Coffee Lounge & CEO zone on left
    ctx.fillStyle = pal.isDark ? 'rgba(30,41,59,0.75)' : 'rgba(255,251,235,0.85)';
    ctx.fillRect(6, wallH + 4, 46, 30);
    ctx.fillStyle = pal.ceoCarpet || '#7F1D1D';
    ctx.fillRect(6, wallH + 38, 46, h - wallH - 44);
    ctx.fillStyle = pal.ceoDesk || '#78350F';
    ctx.fillRect(11, wallH + 54, 36, 12);

    // Mini workstations matching actual skin desk palette
    const cols = [0.27, 0.51, 0.75];
    const rowsY = [wallH + 12, wallH + 58];
    for (const ry of rowsY) {
      for (const cxPct of cols) {
        const dx = Math.round(w * cxPct);
        ctx.fillStyle = '#0F172A';
        ctx.fillRect(dx + 6, ry, 14, 9);
        ctx.fillRect(dx + 28, ry + 1, 12, 8);
        ctx.fillStyle = pal.accentGlow || '#38BDF8';
        ctx.fillRect(dx + 8, ry + 2, 10, 5);
        ctx.fillStyle = pal.deskTop;
        ctx.fillRect(dx, ry + 8, 48, 7);
        ctx.fillStyle = pal.deskFront;
        ctx.fillRect(dx, ry + 15, 48, 4);
        ctx.fillStyle = pal.plinthBg;
        ctx.fillRect(dx + 2, ry + 21, 44, 10);
      }
    }

    // Showcase up to 3 custom 16x16 elements right inside thumbnail
    const customEls = lay.custom_elements || [];
    customEls.slice(0, 3).forEach((el, idx) => {
      const tx = el.zone === 'wall' ? Math.round(w * 0.86) : Math.round(w * (0.31 + idx * 0.24));
      const ty = el.zone === 'wall' ? 4 : h - 28;
      drawCustomElement(ctx, el, tx, ty, 24);
    });

    ctx.restore();
  }

  function renderDecorThumbCanvas(canvas, kind, customEl, layout) {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const w = canvas.width || 32;
    const h = canvas.height || 32;
    ctx.clearRect(0, 0, w, h);
    ctx.imageSmoothingEnabled = false;
    if (customEl) {
      drawCustomElement(ctx, customEl, 0, 0, w);
      return;
    }
    if (kind === 'erase') {
      ctx.strokeStyle = '#DC2626';
      ctx.lineWidth = 2.4;
      ctx.beginPath(); ctx.moveTo(8, 8); ctx.lineTo(w - 8, h - 8); ctx.moveTo(w - 8, 8); ctx.lineTo(8, h - 8); ctx.stroke();
      return;
    }
    if (kind === 'move') {
      ctx.strokeStyle = '#334155';
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(w / 2, 5); ctx.lineTo(w / 2, h - 5); ctx.moveTo(5, h / 2); ctx.lineTo(w - 5, h / 2); ctx.stroke();
      return;
    }
    if (typeof global.drawDecorSprite === 'function') {
      const gx = 0;
      const gy = kind === 'neon-sign' ? 0 : 0;
      ctx.save();
      ctx.scale(w / 40, h / 40);
      const fakeLight = 'day';
      if (kind === 'neon-sign') {
        ctx.translate(-gx, 0);
        const pal = resolveOfficePalette(layout);
        ctx.fillStyle = '#0F172A';
        ctx.fillRect(4, 9, 32, 20);
        ctx.strokeStyle = pal.accentGlow || '#EC4899';
        ctx.lineWidth = 1.6;
        ctx.strokeRect(4, 9, 32, 20);
        ctx.fillStyle = '#22D3EE';
        ctx.font = 'bold 7px monospace';
        ctx.textAlign = 'center';
        ctx.fillText('NEON', 20, 22);
      } else {
        global.drawDecorSprite(ctx, { id: '_thumb', kind, gx: 0, gy: 0 }, fakeLight, false, false, 1000);
      }
      ctx.restore();
    }
  }

  // ---------------------------------------------------------------------------
  // 16x16 Interactive Pixel Element Painter
  // ---------------------------------------------------------------------------

  const PAINTER_PALETTE_KEYS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L'];
  const DEFAULT_PAINTER_COLORS = {
    A: '#1E293B', B: '#FFFFFF', C: '#64748B', D: '#2563EB',
    E: '#38BDF8', F: '#10B981', G: '#84CC16', H: '#F59E0B',
    I: '#EF4444', J: '#F472B6', K: '#8B5CF6', L: '#78350F',
  };

  function emptyGrid16() {
    return Array.from({ length: 16 }, () => Array(16).fill('.'));
  }

  const PAINTER_TEMPLATES = {
    blank: { label: '空白画布', zone: 'floor', rows: null },
    cup: {
      label: '手冲咖啡',
      zone: 'floor',
      palette: { O: '#1E293B', W: '#FFFFFF', C: '#78350F', S: '#D97706' },
      rows: [
        '................', '................', '......S..S......', '.......SS.......',
        '.....OOOOOO.....', '....OWWWWWWO....', '....OWCCCCWOO...', '....OWWWWWWO.O..',
        '....OWWWWWWO.O..', '....OWWWWWWOO...', '.....OOOOOO.....', '...OOOOOOOOOO...',
        '....OOOOOOOO....', '................', '................', '................',
      ],
    },
    bonsai: {
      label: '桌面盆景',
      zone: 'floor',
      palette: { O: '#1F2937', G: '#15803D', g: '#4ADE80', T: '#78350F', P: '#475569' },
      rows: [
        '................', '....OOOOOO......', '..OOgGGGGGOO....', '.OgGGGGGGGGGO...',
        '..OOOGGGGGGO....', '......OOTOO.....', '..OOO..OTOO.....', '.OgGGO.OTOO.....',
        '.OGGGGOOTOO.....', '..OOOO.OTOO.....', '......OOTOO.....', '...OOOOOOOOOO...',
        '..OPPPPPPPPPPO..', '..OPPPPPPPPPPO..', '...OOOOOOOOOO...', '................',
      ],
    },
    lantern: {
      label: '墙面灯笼',
      zone: 'wall',
      palette: { O: '#292018', K: '#57534E', Y: '#FEF08A', A: '#F59E0B', E: '#DC2626' },
      rows: [
        '.......OO.......', '......OKKO......', '.....OOOOOO.....', '....OAAAAAAO....',
        '...OAYYYYYYAO...', '...OAYYYYYYAO...', '...OAYEEEYYAO...', '...OAYYYYYYAO...',
        '...OAAAAAAAYO...', '....OAAAAAAO....', '.....OOOOOO.....', '......OKKO......',
        '.......OO.......', '................', '................', '................',
      ],
    },
    tv: {
      label: '像素电视',
      zone: 'floor',
      palette: { O: '#0F172A', P: '#7C3AED', C: '#22D3EE', W: '#F8FAFC', K: '#334155' },
      rows: [
        '....O......O....', '.....O....O.....', '......OOOO......', '..OOOOOOOOOOOO..',
        '.OPPPPPPPPPPPPO.', '.OPOCCCCCCCCOPO.', '.OPOCWCCCCCCOPO.', '.OPOCCCCCCCCOPO.',
        '.OPOCCCCCCCCOPO.', '.OPOOOOOOOOOOPO.', '.OPPPPPPPKPPKPO.', '..OOOOOOOOOOOO..',
        '...OO......OO...', '................', '................', '................',
      ],
    },
    rug: {
      label: '拼接地毯',
      zone: 'rug',
      palette: { O: '#1E293B', B: '#38BDF8', C: '#FDE047', W: '#F8FAFC' },
      rows: [
        '................', '................', '..OOOOOOOOOOOO..', '.OBBBBBBBBBBBBO.',
        '.OBWWWWWWWWWWBO.', '.OBWCCCCCCCCWBO.', '.OBWCBBBBBBWCBO.', '.OBWCBBBBBBWCBO.',
        '.OBWCCCCCCCCWBO.', '.OBWWWWWWWWWWBO.', '.OBBBBBBBBBBBBO.', '..OOOOOOOOOOOO..',
        '................', '................', '................', '................',
      ],
    },
  };

  const ElementPainter = {
    editingId: '',
    label: '手冲咖啡',
    zone: 'floor',
    tool: 'draw',
    mirrorX: false,
    activeKey: 'A',
    palette: { ...DEFAULT_PAINTER_COLORS },
    grid: emptyGrid16(),
    painting: false,
    hoverCell: null,
    autoRemoveBg: true,
    initDone: false,
  };

  function normalizeInto12Palette(srcPal, srcRows) {
    const newPal = {};
    const hexToKey = {};
    const oldToNew = {};
    let slot = 0;
    for (const [ok, rawHex] of Object.entries(srcPal || {})) {
      const hex = String(rawHex || '').toUpperCase();
      if (!hex) continue;
      if (hexToKey[hex]) {
        oldToNew[ok] = hexToKey[hex];
      } else if (slot < PAINTER_PALETTE_KEYS.length) {
        const nk = PAINTER_PALETTE_KEYS[slot++];
        newPal[nk] = hex;
        hexToKey[hex] = nk;
        oldToNew[ok] = nk;
      }
    }
    for (const col of Object.values(DEFAULT_PAINTER_COLORS)) {
      if (slot >= PAINTER_PALETTE_KEYS.length) break;
      const hex = col.toUpperCase();
      if (!hexToKey[hex]) {
        const nk = PAINTER_PALETTE_KEYS[slot++];
        newPal[nk] = hex;
        hexToKey[hex] = nk;
      }
    }
    const grid = srcRows
      ? srcRows.slice(0, 16).map(r => r.split('').slice(0, 16).map(ch => (ch === '.' || ch === ' ') ? '.' : (oldToNew[ch] || '.')).join('').padEnd(16, '.').split(''))
      : emptyGrid16();
    while (grid.length < 16) grid.push(Array(16).fill('.'));
    return { palette: newPal, grid };
  }

  function loadPainterFromTemplate(tplKey) {
    const tpl = PAINTER_TEMPLATES[tplKey] || PAINTER_TEMPLATES.cup;
    ElementPainter.editingId = '';
    ElementPainter.label = tplKey === 'blank' ? '我的像素摆件' : tpl.label;
    ElementPainter.zone = tpl.zone || 'floor';
    const mapped = normalizeInto12Palette(tpl.palette || {}, tpl.rows);
    ElementPainter.palette = mapped.palette;
    ElementPainter.activeKey = Object.keys(tpl.palette || {}).length ? 'A' : 'D';
    ElementPainter.grid = mapped.grid;
    ElementPainter.initDone = true;
  }

  function loadPainterFromCustomElement(el) {
    if (!el) return;
    ElementPainter.editingId = el.id;
    ElementPainter.label = el.label || el.id;
    ElementPainter.zone = el.zone || 'floor';
    const mapped = normalizeInto12Palette(el.palette || {}, el.rows || []);
    ElementPainter.palette = mapped.palette;
    ElementPainter.activeKey = 'A';
    ElementPainter.grid = mapped.grid;
    ElementPainter.initDone = true;
  }

  function rgbDist(r1, g1, b1, r2, g2, b2) {
    const rmean = (r1 + r2) * 0.5;
    const dr = r1 - r2;
    const dg = g1 - g2;
    const db = b1 - b2;
    return Math.sqrt((((512 + rmean) * dr * dr) >> 8) + 4 * dg * dg + (((767 - rmean) * db * db) >> 8));
  }

  function hexFromRgb(r, g, b) {
    const h = n => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, '0').toUpperCase();
    return `#${h(r)}${h(g)}${h(b)}`;
  }

  function quantizeImageDataTo16(rgba, width, height, opts = {}) {
    const w = Math.max(1, Number(width) || 1);
    const h = Math.max(1, Number(height) || 1);
    const autoRemoveBg = opts.autoRemoveBg !== false;
    const maxColors = Math.max(1, Math.min(12, Number(opts.maxColors) || 12));
    const opaque = new Uint8Array(w * h);
    for (let i = 0; i < w * h; i++) {
      opaque[i] = (rgba[i * 4 + 3] || 0) >= 96 ? 1 : 0;
    }

    if (autoRemoveBg && w >= 3 && h >= 3) {
      const corners = [0, w - 1, (h - 1) * w, h * w - 1].filter(idx => opaque[idx]);
      if (corners.length >= 3) {
        const c0 = corners[0] * 4;
        const br = rgba[c0], bg = rgba[c0 + 1], bb = rgba[c0 + 2];
        const closeCount = corners.filter(idx => rgbDist(rgba[idx * 4], rgba[idx * 4 + 1], rgba[idx * 4 + 2], br, bg, bb) <= 45).length;
        if (closeCount >= 3) {
          const seen = new Uint8Array(w * h);
          const q = [];
          const pushEdge = idx => {
            if (!seen[idx] && opaque[idx]) {
              const p = idx * 4;
              if (rgbDist(rgba[p], rgba[p + 1], rgba[p + 2], br, bg, bb) <= 48) {
                seen[idx] = 1;
                q.push(idx);
              }
            }
          };
          for (let x = 0; x < w; x++) { pushEdge(x); pushEdge((h - 1) * w + x); }
          for (let y = 1; y < h - 1; y++) { pushEdge(y * w); pushEdge(y * w + w - 1); }
          for (let head = 0; head < q.length; head++) {
            const cur = q[head];
            opaque[cur] = 0;
            const cx = cur % w, cy = (cur - cx) / w;
            if (cx > 0) pushEdge(cur - 1);
            if (cx + 1 < w) pushEdge(cur + 1);
            if (cy > 0) pushEdge(cur - w);
            if (cy + 1 < h) pushEdge(cur + w);
          }
        }
      }
    }

    let minX = w, minY = h, maxX = -1, maxY = -1;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        if (opaque[y * w + x]) {
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }
    if (maxX < minX || maxY < minY) {
      return { palette: {}, rows: Array(16).fill('.'.repeat(16)), pixelCount: 0, colorCount: 0 };
    }

    const bw = maxX - minX + 1;
    const bh = maxY - minY + 1;
    const side = Math.max(bw, bh);
    const offX = (side - bw) / 2;
    const offY = (side - bh) / 2;
    const cells = [];
    for (let gy = 0; gy < 16; gy++) {
      const sy0 = minY + (gy / 16) * side - offY;
      const sy1 = minY + ((gy + 1) / 16) * side - offY;
      for (let gx = 0; gx < 16; gx++) {
        const sx0 = minX + (gx / 16) * side - offX;
        const sx1 = minX + ((gx + 1) / 16) * side - offX;
        const ix0 = Math.max(minX, Math.floor(sx0));
        const ix1 = Math.min(maxX, Math.ceil(sx1) - 1);
        const iy0 = Math.max(minY, Math.floor(sy0));
        const iy1 = Math.min(maxY, Math.ceil(sy1) - 1);
        let sr = 0, sg = 0, sb = 0, cnt = 0, total = 0;
        for (let py = iy0; py <= iy1; py++) {
          for (let px = ix0; px <= ix1; px++) {
            total++;
            const idx = py * w + px;
            if (opaque[idx]) {
              const p = idx * 4;
              sr += rgba[p]; sg += rgba[p + 1]; sb += rgba[p + 2];
              cnt++;
            }
          }
        }
        if (cnt > 0 && (cnt * 2 >= Math.max(1, total) || (bw <= 16 && bh <= 16))) {
          cells.push([Math.round(sr / cnt), Math.round(sg / cnt), Math.round(sb / cnt)]);
        } else {
          cells.push(null);
        }
      }
    }

    const nonEmpty = cells.filter(Boolean);
    if (!nonEmpty.length) {
      return { palette: {}, rows: Array(16).fill('.'.repeat(16)), pixelCount: 0, colorCount: 0 };
    }

    const unique = [];
    const seenHex = new Map();
    for (const c of nonEmpty) {
      const hx = hexFromRgb(c[0], c[1], c[2]);
      if (!seenHex.has(hx)) {
        seenHex.set(hx, unique.length);
        unique.push(c);
      }
    }

    let centers;
    if (unique.length <= maxColors) {
      centers = unique.map(c => c.slice());
    } else {
      // Deterministic farthest-first seed + K-Means refinement
      centers = [unique[0].slice()];
      while (centers.length < maxColors) {
        let bestIdx = 0, bestDist = -1;
        for (let i = 0; i < unique.length; i++) {
          let minD = Infinity;
          for (const ct of centers) {
            const d = rgbDist(unique[i][0], unique[i][1], unique[i][2], ct[0], ct[1], ct[2]);
            if (d < minD) minD = d;
          }
          if (minD > bestDist) { bestDist = minD; bestIdx = i; }
        }
        centers.push(unique[bestIdx].slice());
      }
      for (let iter = 0; iter < 10; iter++) {
        const sums = centers.map(() => [0, 0, 0, 0]);
        for (const px of nonEmpty) {
          let best = 0, bestD = Infinity;
          for (let ci = 0; ci < centers.length; ci++) {
            const d = rgbDist(px[0], px[1], px[2], centers[ci][0], centers[ci][1], centers[ci][2]);
            if (d < bestD) { bestD = d; best = ci; }
          }
          sums[best][0] += px[0]; sums[best][1] += px[1]; sums[best][2] += px[2]; sums[best][3] += 1;
        }
        for (let ci = 0; ci < centers.length; ci++) {
          if (sums[ci][3] > 0) {
            centers[ci] = [
              Math.round(sums[ci][0] / sums[ci][3]),
              Math.round(sums[ci][1] / sums[ci][3]),
              Math.round(sums[ci][2] / sums[ci][3]),
            ];
          }
        }
      }
    }

    const pal = {};
    const usedKeys = [];
    const centerHexMap = new Map();
    centers.forEach(c => {
      const hx = hexFromRgb(c[0], c[1], c[2]);
      if (!centerHexMap.has(hx) && usedKeys.length < PAINTER_PALETTE_KEYS.length) {
        const key = PAINTER_PALETTE_KEYS[usedKeys.length];
        pal[key] = hx;
        centerHexMap.set(hx, key);
        usedKeys.push({ key, rgb: c });
      }
    });

    const rows = [];
    let pixelCount = 0;
    for (let gy = 0; gy < 16; gy++) {
      let rowStr = '';
      for (let gx = 0; gx < 16; gx++) {
        const px = cells[gy * 16 + gx];
        if (!px) { rowStr += '.'; continue; }
        let bestKey = usedKeys[0].key, bestD = Infinity;
        for (const entry of usedKeys) {
          const d = rgbDist(px[0], px[1], px[2], entry.rgb[0], entry.rgb[1], entry.rgb[2]);
          if (d < bestD) { bestD = d; bestKey = entry.key; }
        }
        rowStr += bestKey;
        pixelCount++;
      }
      rows.push(rowStr);
    }
    return { palette: pal, rows, pixelCount, colorCount: usedKeys.length };
  }

  function loadPainterFromPixels({ palette, rows, label, zone }) {
    ElementPainter.editingId = '';
    ElementPainter.label = String(label || '导入像素画').trim().slice(0, 16) || '导入像素画';
    if (zone && ELEMENT_ZONE_NAMES[zone]) ElementPainter.zone = zone;
    const mapped = normalizeInto12Palette(palette || {}, rows || []);
    ElementPainter.palette = mapped.palette;
    ElementPainter.activeKey = 'A';
    ElementPainter.tool = 'draw';
    ElementPainter.grid = mapped.grid;
    ElementPainter.initDone = true;
    render();
    drawPainterCanvas();
  }

  async function imageFileToPixelElement(file, opts = {}) {
    if (!file || typeof createImageBitmap !== 'function') {
      if (typeof toast === 'function') toast('当前环境不支持本地图片像素化解析');
      return null;
    }
    let bmp;
    try {
      bmp = await createImageBitmap(file);
    } catch {
      if (typeof toast === 'function') toast('无法读取该图片，请换用 PNG / JPG / WebP');
      return null;
    }
    try {
      const scale = Math.min(1, 128 / Math.max(1, bmp.width, bmp.height));
      const tw = Math.max(1, Math.round(bmp.width * scale));
      const th = Math.max(1, Math.round(bmp.height * scale));
      const off = document.createElement('canvas');
      off.width = tw;
      off.height = th;
      const octx = off.getContext('2d');
      octx.imageSmoothingEnabled = bmp.width > 32 && bmp.height > 32;
      octx.drawImage(bmp, 0, 0, tw, th);
      const imgData = octx.getImageData(0, 0, tw, th);
      const res = quantizeImageDataTo16(imgData.data, tw, th, {
        autoRemoveBg: opts.autoRemoveBg !== undefined ? opts.autoRemoveBg : ElementPainter.autoRemoveBg !== false,
        maxColors: 12,
      });
      if (!res.pixelCount) {
        if (typeof toast === 'function') toast('未识别到有效图案像素（可尝试关闭自动抠背景）');
        return res;
      }
      const cleanName = String(file.name || '').replace(/\.[^.]+$/, '').replace(/[\x00-\x1f<>`]/g, '').trim().slice(0, 16) || '图片像素';
      loadPainterFromPixels({ palette: res.palette, rows: res.rows, label: cleanName });
      if (typeof toast === 'function') toast(`已像素化「${cleanName}」：${res.pixelCount} 格像素 · ${res.colorCount} 色，可微调后保存`);
      return res;
    } finally {
      bmp.close?.();
    }
  }

  function exportPainterElement(draft) {
    const usedKeys = new Set();
    for (const row of ElementPainter.grid) {
      for (const ch of row) {
        if (ch !== '.' && ch !== ' ' && ElementPainter.palette[ch]) usedKeys.add(ch);
      }
    }
    if (!usedKeys.size) {
      if (typeof toast === 'function') toast('画布还是空的，先点几格像素吧');
      return null;
    }
    const cleanPal = {};
    for (const k of usedKeys) cleanPal[k] = ElementPainter.palette[k];
    const cleanRows = ElementPainter.grid.map(r => r.map(ch => (ch !== '.' && cleanPal[ch]) ? ch : '.').join(''));
    const label = String(ElementPainter.label || '像素摆件').trim().slice(0, 16) || '像素摆件';
    let eid = ElementPainter.editingId;
    if (!eid) {
      const existing = (draft?.custom_elements || []).length;
      eid = 'el-' + Date.now().toString(36).slice(-5) + '-' + (existing + 1);
    }
    return {
      id: eid,
      label,
      zone: ElementPainter.zone || 'floor',
      grid: 16,
      palette: cleanPal,
      rows: cleanRows,
    };
  }

  function drawPainterCanvas() {
    const canvas = document.getElementById('diyPixelEditor');
    if (canvas && canvas.isConnected) {
      const ctx = canvas.getContext('2d');
      const sz = 256;
      const step = sz / 16;
      if (canvas.width !== sz || canvas.height !== sz) { canvas.width = sz; canvas.height = sz; }
      ctx.clearRect(0, 0, sz, sz);
      for (let y = 0; y < 16; y++) {
        for (let x = 0; x < 16; x++) {
          ctx.fillStyle = (x + y) % 2 === 0 ? '#F8FAFC' : '#EEF2F6';
          ctx.fillRect(x * step, y * step, step, step);
          const ch = ElementPainter.grid[y]?.[x] || '.';
          const col = ch !== '.' ? ElementPainter.palette[ch] : '';
          if (col) {
            ctx.fillStyle = col;
            ctx.fillRect(x * step, y * step, step, step);
          }
        }
      }
      ctx.strokeStyle = 'rgba(15, 23, 42, 0.12)';
      ctx.lineWidth = 1;
      for (let i = 0; i <= 16; i++) {
        const p = i * step + 0.5;
        ctx.beginPath(); ctx.moveTo(p, 0); ctx.lineTo(p, sz); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(0, p); ctx.lineTo(sz, p); ctx.stroke();
      }
      if (ElementPainter.hoverCell) {
        const { x, y } = ElementPainter.hoverCell;
        ctx.strokeStyle = '#18181B';
        ctx.lineWidth = 2;
        ctx.strokeRect(x * step + 1, y * step + 1, step - 2, step - 2);
        if (ElementPainter.mirrorX) {
          const mx = 15 - x;
          ctx.strokeStyle = 'rgba(37, 99, 235, 0.55)';
          ctx.strokeRect(mx * step + 1, y * step + 1, step - 2, step - 2);
        }
      }
    }

    const prev = document.getElementById('diyPixelLivePreview');
    if (prev && prev.isConnected) {
      const pctx = prev.getContext('2d');
      pctx.clearRect(0, 0, prev.width, prev.height);
      pctx.imageSmoothingEnabled = false;
      const scale = 3;
      const ox = Math.floor((prev.width - 16 * scale) / 2);
      const oy = Math.floor((prev.height - 16 * scale) / 2);
      for (let y = 0; y < 16; y++) {
        for (let x = 0; x < 16; x++) {
          const ch = ElementPainter.grid[y]?.[x] || '.';
          const col = ch !== '.' ? ElementPainter.palette[ch] : '';
          if (col) {
            pctx.fillStyle = col;
            pctx.fillRect(ox + x * scale, oy + y * scale, scale, scale);
          }
        }
      }
    }

    document.querySelectorAll('.ep-swatch-canvas[data-ep-key]').forEach(sw => {
      const k = sw.dataset.epKey;
      const sctx = sw.getContext('2d');
      sctx.clearRect(0, 0, sw.width, sw.height);
      sctx.fillStyle = ElementPainter.palette[k] || '#94A3B8';
      sctx.fillRect(0, 0, sw.width, sw.height);
    });
  }

  function applyPainterCell(gx, gy) {
    if (gx < 0 || gx >= 16 || gy < 0 || gy >= 16) return;
    if (ElementPainter.tool === 'pick') {
      const ch = ElementPainter.grid[gy][gx];
      if (ch && ch !== '.' && ElementPainter.palette[ch]) {
        ElementPainter.activeKey = ch;
        ElementPainter.tool = 'draw';
        render();
      }
      return;
    }
    if (ElementPainter.tool === 'fill') {
      const target = ElementPainter.grid[gy][gx];
      const next = ElementPainter.activeKey;
      if (target === next) return;
      const queue = [[gx, gy]];
      const visited = new Set();
      while (queue.length) {
        const [cx, cy] = queue.shift();
        const key = cx + ',' + cy;
        if (visited.has(key) || cx < 0 || cx >= 16 || cy < 0 || cy >= 16) continue;
        if (ElementPainter.grid[cy][cx] !== target) continue;
        visited.add(key);
        ElementPainter.grid[cy][cx] = next;
        queue.push([cx + 1, cy], [cx - 1, cy], [cx, cy + 1], [cx, cy - 1]);
      }
      drawPainterCanvas();
      return;
    }
    const val = ElementPainter.tool === 'erase' ? '.' : ElementPainter.activeKey;
    ElementPainter.grid[gy][gx] = val;
    if (ElementPainter.mirrorX) {
      ElementPainter.grid[gy][15 - gx] = val;
    }
    drawPainterCanvas();
  }

  function mountElementPainter() {
    const canvas = document.getElementById('diyPixelEditor');
    if (canvas && !canvas.dataset.bound) {
      canvas.dataset.bound = '1';
      const cellOf = ev => {
        const r = canvas.getBoundingClientRect();
        const x = Math.max(0, Math.min(15, Math.floor(((ev.clientX - r.left) / (r.width || 1)) * 16)));
        const y = Math.max(0, Math.min(15, Math.floor(((ev.clientY - r.top) / (r.height || 1)) * 16)));
        return { x, y };
      };
      canvas.addEventListener('pointerdown', ev => {
        ev.preventDefault();
        ElementPainter.painting = true;
        canvas.setPointerCapture?.(ev.pointerId);
        const { x, y } = cellOf(ev);
        ElementPainter.hoverCell = { x, y };
        applyPainterCell(x, y);
      });
      canvas.addEventListener('pointermove', ev => {
        const { x, y } = cellOf(ev);
        ElementPainter.hoverCell = { x, y };
        if (ElementPainter.painting && ['draw', 'erase'].includes(ElementPainter.tool)) {
          applyPainterCell(x, y);
        } else {
          drawPainterCanvas();
        }
      });
      const stopPaint = () => { ElementPainter.painting = false; };
      canvas.addEventListener('pointerup', stopPaint);
      canvas.addEventListener('pointercancel', stopPaint);
      canvas.addEventListener('mouseleave', () => {
        ElementPainter.hoverCell = null;
        drawPainterCanvas();
      });
    }
    drawPainterCanvas();

    document.querySelectorAll('.diy-tool-thumb[data-decor-thumb]').forEach(cv => {
      const kind = cv.dataset.decorThumb;
      const layout = typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : null;
      const customEl = findCustomElement(layout, kind);
      renderDecorThumbCanvas(cv, kind, customEl, layout);
    });
  }

  // ---------------------------------------------------------------------------
  // Studio Sections (Colors + 16x16 Element Designer + Publish)
  // ---------------------------------------------------------------------------

  function renderSkinPaletteSection(draft) {
    const pal = resolveOfficePalette(draft);
    const colorRow = (key, label, val) => `
      <label class="diy-color-chip">
        <span class="diy-color-meta"><strong>${esc(label)}</strong><small id="diyPalHex-${esc(key)}" class="mono">${esc(String(val).slice(0, 7).toUpperCase())}</small></span>
        <input type="color" class="diy-color-input" data-diy-pal="${esc(key)}" value="${esc(/^#[0-9A-Fa-f]{6}$/.test(val) ? val : '#3B82F6')}" aria-label="${esc(label)}">
      </label>`;
    return `
      <div class="diy-sec">
        <div class="row"><h3>开放视觉调色板</h3>${draft.skin_palette ? '<button type="button" class="btn-sm btn-ghost" data-diy="resetpalette">恢复预设色</button>' : ''}</div>
        <div class="diy-palette-grid">
          ${colorRow('wallBg', '墙面主色', pal.wallBg)}
          ${colorRow('floorBg', '地板主色', pal.floorBg)}
          ${colorRow('deskTop', '工位桌面', pal.deskTop)}
          ${colorRow('ceoCarpet', 'CEO 地毯', pal.ceoCarpet)}
          ${colorRow('accentGlow', '霓虹/光效', pal.accentGlow)}
        </div>
        <div class="diy-pair">
          <label>墙面肌理${richPicker({ id: 'diyWallPattern', title: '墙面肌理', ariaLabel: '墙面肌理', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', dataAttrs: 'data-diy-select="wallPattern"', options: Object.entries(WALL_PATTERN_NAMES).map(([k, v]) => ({ value: k, label: v, selected: pal.wallPattern === k })) })}</label>
          <label>地板肌理${richPicker({ id: 'diyFloorPattern', title: '地板肌理', ariaLabel: '地板肌理', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', dataAttrs: 'data-diy-select="floorPattern"', options: Object.entries(FLOOR_PATTERN_NAMES).map(([k, v]) => ({ value: k, label: v, selected: pal.floorPattern === k })) })}</label>
        </div>
        <label>墙面霓虹文字<input id="diyNeonText" type="text" maxlength="14" value="${esc(pal.neonText || 'AI · LIVE')}" placeholder="AI · LIVE"></label>
      </div>`;
  }

  function renderElementPainterSection(draft) {
    if (!ElementPainter.initDone) loadPainterFromTemplate('cup');
    const keys = Object.keys(ElementPainter.palette);
    const activeHex = ElementPainter.palette[ElementPainter.activeKey] || '#1E293B';
    const existingEls = draft?.custom_elements || [];
    return `
      <div class="diy-sec">
        <div class="row"><h3>16×16 像素元素工坊</h3><small class="hint">${existingEls.length}/24 个自制元素</small></div>
        <div class="diy-pills">
          ${Object.entries(PAINTER_TEMPLATES).map(([k, spec]) =>
            `<button type="button" class="diy-pill" data-ep-tpl="${k}">${esc(spec.label)}</button>`
          ).join('')}
        </div>
        <div class="ep-upload-row">
          <input type="file" id="epImageUpload" class="sr-only-file" accept="image/png,image/jpeg,image/webp,image/gif">
          <button type="button" class="btn-sm" data-ep-act="upload">上传图片转 16×16</button>
          <label class="diy-check-row ep-bg-toggle"><input type="checkbox" id="epAutoBgCheck" ${ElementPainter.autoRemoveBg !== false ? 'checked' : ''}><span>自动抠纯色背景</span></label>
        </div>
      </div>
      <div class="pixel-painter-wrap">
        <canvas id="diyPixelEditor" width="256" height="256" aria-label="16x16 像素画板"></canvas>
        <div class="pixel-painter-side">
          <div class="pixel-preview-box">
            <canvas id="diyPixelLivePreview" width="60" height="60" aria-label="像素实时效果预览"></canvas>
            <small class="hint">实时效果</small>
          </div>
          <div class="pixel-tool-bar">
            <button type="button" class="btn-sm ${ElementPainter.tool === 'draw' ? 'primary' : ''}" data-ep-tool="draw">画笔</button>
            <button type="button" class="btn-sm ${ElementPainter.tool === 'erase' ? 'primary' : ''}" data-ep-tool="erase">橡皮</button>
            <button type="button" class="btn-sm ${ElementPainter.tool === 'fill' ? 'primary' : ''}" data-ep-tool="fill">填充</button>
            <button type="button" class="btn-sm ${ElementPainter.tool === 'pick' ? 'primary' : ''}" data-ep-tool="pick">吸管</button>
            <button type="button" class="btn-sm ${ElementPainter.mirrorX ? 'is-active' : ''}" data-ep-act="mirror">左右对称</button>
          </div>
        </div>
      </div>
      <div class="diy-sec">
        <div class="row"><h3>调色盘（点选切换 / 取色改当前色）</h3><input type="color" id="diyPixelCustomColor" class="diy-color-input" value="${esc(activeHex)}" aria-label="修改当前画笔颜色"></div>
        <div class="pixel-swatches">
          ${keys.map(k =>
            `<button type="button" class="ep-swatch-btn ${ElementPainter.activeKey === k && ElementPainter.tool !== 'erase' ? 'active' : ''}" data-ep-color="${esc(k)}" title="色键 ${esc(k)}"><canvas class="ep-swatch-canvas" data-ep-key="${esc(k)}" width="20" height="20"></canvas></button>`
          ).join('')}
        </div>
      </div>
      <div class="diy-sec">
        <div class="diy-pair">
          <label>元素名称<input id="epLabelInput" type="text" maxlength="16" value="${esc(ElementPainter.label)}"></label>
          <label>放置层级${richPicker({ id: 'epZoneSelect', title: '放置层级', ariaLabel: '放置层级', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', dataAttrs: 'data-ep-zone="1"', options: Object.entries(ELEMENT_ZONE_NAMES).map(([k, v]) => ({ value: k, label: v, selected: ElementPainter.zone === k })) })}</label>
        </div>
        <div class="actions">
          <button type="button" class="primary" data-ep-act="save">保存到摆件栏并选用</button>
          <button type="button" class="btn-ghost" data-ep-act="clear">清空画板</button>
        </div>
      </div>
      ${existingEls.length ? `<div class="diy-sec">
        <h3>当前皮肤自带元素 (${existingEls.length})</h3>
        <div class="diy-decor-list">${existingEls.map(el =>
          `<div class="diy-decor-row"><span class="diy-decor-row-lead"><canvas class="diy-tool-thumb" data-decor-thumb="custom:${esc(el.id)}" width="24" height="24"></canvas>${esc(el.label)} <small class="hint">${esc(ELEMENT_ZONE_NAMES[el.zone] || el.zone)}</small></span><span class="actions"><button type="button" class="btn-sm" data-ep-use="${esc(el.id)}">放置</button><button type="button" class="btn-sm" data-ep-edit="${esc(el.id)}">编辑</button><button type="button" class="btn-sm subtle" data-ep-rm="${esc(el.id)}">删</button></span></div>`
        ).join('')}</div>
      </div>` : ''}`;
  }

  function renderSkinPublishSection(draft) {
    const pal = resolveOfficePalette(draft);
    const curPack = buildCurrentSkinPack(draft, {
      name: officeState.publishDraft?.name || `${pal.name || '我的'}定制皮肤`,
      summary: officeState.publishDraft?.summary || '',
      category: officeState.publishDraft?.category || (pal.atc ? 'specialty' : pal.isDark ? 'dark' : 'light'),
      tags: officeState.publishDraft?.tags || '',
      author: officeState.publishDraft?.author || getSavedAuthor(),
      include_layout: officeState.publishDraft?.include_layout !== false,
    });
    return `
      <form id="skinPublishForm" class="diy-sec skin-pub-form">
        <h3>发布到社区皮肤市场</h3>
        <p class="hint">打包当前色彩方案、自定义 16×16 像素元素与布局，发布后即可预览、共享与一键换肤（不含任何业务/隐私数据）。</p>
        <label>皮肤名称<input name="name" id="skinPubName" type="text" maxlength="32" required value="${esc(curPack.name)}" placeholder="例如：京都抹茶茶室"></label>
        <label>简介说明<input name="summary" id="skinPubSummary" type="text" maxlength="140" value="${esc(officeState.publishDraft?.summary || '')}" placeholder="一句话介绍这套工作台氛围与特色元素…"></label>
        <div class="diy-pair">
          <label>皮肤分类${richPicker({ id: 'skinPubCategory', name: 'category', title: '皮肤分类', ariaLabel: '皮肤分类', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', options: Object.entries(SKIN_CATEGORY_NAMES).map(([k, v]) => ({ value: k, label: v, selected: curPack.category === k })) })}</label>
          <label>作者署名<input name="author" id="skinPubAuthor" type="text" maxlength="32" value="${esc(curPack.author.name)}"></label>
        </div>
        <label>标签（逗号分隔，最多 6 个）<input name="tags" id="skinPubTags" type="text" maxlength="80" value="${esc(officeState.publishDraft?.tags || '')}" placeholder="和风, 护眼, 像素"></label>
        <label class="diy-check-row"><input type="checkbox" name="include_layout" ${curPack.include_layout ? 'checked' : ''}><span>同时附带当前工位与摆件布局</span></label>
        <div class="actions">
          <button type="submit" class="primary">发布到皮肤市场</button>
          <button type="button" data-diy="exportskin">导出 .json 皮肤包</button>
          <button type="button" class="btn-ghost" data-cmd="page" data-key="skins">浏览市场 →</button>
        </div>
      </form>
      <div class="diy-sec">
        <h3>高级 · 皮肤包 / 蓝图 JSON (${esc(SKIN_PACK_FORMAT)})</h3>
        <div class="actions"><button type="button" data-diy="copyjson">复制 JSON</button><button type="button" class="subtle" data-diy="reset">恢复官方默认</button></div>
        <textarea id="diyBlueprintBox" rows="5" aria-label="办公室皮肤包或蓝图 JSON">${esc(JSON.stringify(curPack, null, 2))}</textarea>
        <div class="actions"><button type="button" data-diy="importjson">应用此 JSON 到画布预览</button></div>
      </div>`;
  }

  function buildCurrentSkinPack(draft, meta = {}) {
    const pal = resolveOfficePalette(draft);
    const rawTags = Array.isArray(meta.tags)
      ? meta.tags
      : String(meta.tags || '').split(/[,，\s]+/).map(x => x.trim()).filter(Boolean).slice(0, 6);
    const authorName = String(meta.author || getSavedAuthor()).trim().slice(0, 32) || '工作室创作者';
    return {
      format: SKIN_PACK_FORMAT,
      id: (meta.id || draft?.skin_id || '').startsWith('builtin-') ? '' : (meta.id || draft?.skin_id || ''),
      name: String(meta.name || `${pal.name || '定制'}皮肤`).trim().slice(0, 32),
      summary: String(meta.summary || `${pal.name || '像素工作室'} · 自定义皮肤与 ${(draft?.custom_elements || []).length} 件元素`).trim().slice(0, 140),
      category: SKIN_CATEGORY_NAMES[meta.category] ? meta.category : (pal.atc ? 'specialty' : pal.isDark ? 'dark' : 'light'),
      tags: rawTags.length ? rawTags : [pal.isDark ? '深色' : '浅色', '自定义'],
      author: { name: authorName, handle: '@' + authorName.toLowerCase().replace(/[^a-z0-9_-]+/g, '_') },
      version: '1.0.0',
      license: 'CC-BY-4.0',
      forked_from: officeState.diyForkedFrom || '',
      base_theme: draft?.theme || 'warm-oak',
      include_layout: meta.include_layout !== false,
      palette: {
        wallBg: pal.wallBg,
        wallTrim: pal.wallTrim,
        wallPattern: pal.wallPattern,
        floorBg: pal.floorBg,
        floorAccent: pal.floorAccent,
        floorPattern: pal.floorPattern,
        outerBg: pal.outerBg,
        deskTop: pal.deskTop,
        deskFront: pal.deskFront,
        deskTrim: pal.deskTrim,
        plinthBg: pal.plinthBg,
        plinthBorder: pal.plinthBorder,
        plinthText: pal.plinthText,
        plinthSub: pal.plinthSub,
        rackFill: pal.rackFill,
        ceoCarpet: pal.ceoCarpet,
        ceoDesk: pal.ceoDesk,
        accentGlow: pal.accentGlow,
        neonText: pal.neonText || 'AI · LIVE',
        isDark: Boolean(pal.isDark),
        atc: Boolean(pal.atc),
      },
      custom_elements: (draft?.custom_elements || []).slice(0, 24),
      preset_layout: draft ? {
        theme: draft.theme,
        floor: draft.floor,
        wall: draft.wall,
        lighting: draft.lighting,
        pet: draft.pet,
        ceo: draft.ceo,
        zones: draft.zones || [],
        stations: draft.stations,
        profiles: draft.profiles,
        decor: draft.decor,
      } : {},
    };
  }

  function previewDecorZone(elMap, kind) {
    const k = String(kind || '');
    if (k.startsWith('custom:')) {
      const el = elMap.get(k.slice(7));
      return el?.zone || 'floor';
    }
    if (k === 'neon-sign') return 'wall';
    if (k === 'rug-warm' || k === 'rug-blue') return 'rug';
    return 'floor';
  }

  function previewDecorCollides(gx, gy, zone, stations, solidCells, rugCells) {
    const key = `${gx},${gy}`;
    if (zone === 'wall') return gy !== 1 || solidCells.has(key);
    if (gx < 0 || gx > 23 || gy < 2 || gy > 11) return true;
    if (zone === 'rug') return rugCells.has(key);
    if (solidCells.has(key)) return true;
    if (gx <= 4 && gy >= 2) return true;
    return (stations || []).some(s => gx >= s.gx && gx < s.gx + 4 && gy >= s.gy && gy < s.gy + 3);
  }

  function findFreeDecorCell(zone, stations, solidCells, rugCells) {
    if (zone === 'wall') {
      for (const gx of [16, 10, 12, 11, 13, 15, 7, 17, 19, 5]) {
        if (!solidCells.has(`${gx},1`)) return { gx, gy: 1 };
      }
      return null;
    }
    for (const gy of [2, 11, 5, 6, 10, 3, 4, 7, 8, 9]) {
      for (let gx = 5; gx <= 23; gx++) {
        if (!previewDecorCollides(gx, gy, zone, stations, solidCells, rugCells)) {
          return { gx, gy };
        }
      }
    }
    return null;
  }

  function buildPreviewLayout(baseLayout, skinPack, mode = 'visual') {
    const base = cloneObj(baseLayout || DEFAULT_OFFICE_LAYOUT);
    if (!skinPack) return base;
    const preset = cloneObj(skinPack.preset_layout || {});
    const customEls = cloneObj(skinPack.custom_elements || preset.custom_elements || []);
    if (mode === 'full' && Array.isArray(preset.stations) && preset.stations.length >= 2) {
      return {
        ...base,
        ...preset,
        skin_id: skinPack.id,
        skin_palette: cloneObj(skinPack.palette || preset.skin_palette || null),
        custom_elements: customEls,
      };
    }
    const elMap = new Map(customEls.map(e => [e.id, e]));
    const stations = base.stations || [];
    const solidCells = new Set();
    const rugCells = new Set();
    const keptDecor = [];
    for (const d of (base.decor || [])) {
      const k = String(d.kind || '');
      if (k.startsWith('custom:') && !elMap.has(k.slice(7))) continue;
      const z = previewDecorZone(elMap, k);
      keptDecor.push(d);
      if (z === 'rug') rugCells.add(`${d.gx},${d.gy}`);
      else solidCells.add(`${d.gx},${d.gy}`);
    }
    for (const pd of (preset.decor || [])) {
      if (keptDecor.length >= 24) break;
      const k = String(pd.kind || '');
      if (!k.startsWith('custom:') || !elMap.has(k.slice(7))) continue;
      if (keptDecor.some(d => d.kind === k)) continue;
      const z = previewDecorZone(elMap, k);
      let gx = pd.gx;
      let gy = pd.gy;
      if (previewDecorCollides(gx, gy, z, stations, solidCells, rugCells)) {
        const spot = findFreeDecorCell(z, stations, solidCells, rugCells);
        if (!spot) continue;
        gx = spot.gx;
        gy = spot.gy;
      }
      keptDecor.push({ ...pd, gx, gy });
      if (z === 'rug') rugCells.add(`${gx},${gy}`);
      else solidCells.add(`${gx},${gy}`);
    }
    return {
      ...base,
      theme: preset.theme || skinPack.base_theme || base.theme,
      floor: preset.floor || base.floor,
      wall: preset.wall || base.wall,
      lighting: preset.lighting || base.lighting,
      skin_id: skinPack.id,
      skin_palette: cloneObj(skinPack.palette || null),
      custom_elements: customEls,
      decor: keptDecor,
    };
  }

  // ---------------------------------------------------------------------------
  // Community Skin Marketplace Page (page === 'skins')
  // ---------------------------------------------------------------------------

  const skinMarketState = {
    query: '',
    filter: 'all', // all | builtin | community | light | dark | elements
    busy: false,
  };

  function skinMarketView() {
    const skins = Array.isArray(data?.office_skins) ? data.office_skins : [];
    const curLayout = typeof savedOfficeLayout === 'function' ? savedOfficeLayout() : {};
    const activeSkinId = curLayout.skin_id || ('builtin-' + (curLayout.theme || 'warm-oak'));
    const scopeText = line ? `目标范围：${lineName(line)}` : '目标范围：全部组织线默认';
    const q = skinMarketState.query.trim().toLowerCase();
    const f = skinMarketState.filter;

    const filtered = skins.filter(s => {
      if (f === 'builtin' && !s.builtin) return false;
      if (f === 'community' && s.builtin) return false;
      if (f === 'light' && (s.category === 'dark' || s.palette?.isDark === true)) return false;
      if (f === 'dark' && !(s.category === 'dark' || s.palette?.isDark === true)) return false;
      if (f === 'elements' && !(s.custom_elements || []).length) return false;
      if (!q) return true;
      const hay = [s.name, s.summary, s.author?.name, s.author?.handle, ...(s.tags || [])].join(' ').toLowerCase();
      return hay.includes(q);
    });

    const filters = [
      ['all', `全部 (${skins.length})`],
      ['builtin', '官方精选'],
      ['community', '自制与导入'],
      ['light', '浅色'],
      ['dark', '深色'],
      ['elements', '含自制元素'],
    ];

    const topActs = `<button type="button" class="btn-sm" data-skin-act="open-import">＋ 导入皮肤包 (.json)</button>`
      + `<button type="button" class="primary btn-sm" data-skin-act="new-studio">${ICONS.paintRoller}<span>创作新皮肤</span></button>`;
    const useOfficeBar = !(typeof isMobileViewport === 'function' && isMobileViewport()) && typeof renderOfficeTopbarHtml === 'function';
    const headerHtml = useOfficeBar
      ? renderOfficeTopbarHtml({ skinsActive: true })
      : topbar('皮肤市场', topActs, scopeText);

    const cardsHtml = filtered.map(s => {
      const isCur = activeSkinId === s.id;
      const elCount = (s.custom_elements || []).length;
      const badge = s.builtin ? pill('官方', 'muted') : pill(s.source === 'imported' ? '已导入' : '本地创作', 'run');
      return `<article class="skin-card ${isCur ? 'is-active' : ''}" data-skin-id="${esc(s.id)}">
        <div class="skin-card-preview">
          <canvas class="skin-card-canvas" data-skin-thumb="${esc(s.id)}" width="300" height="156" aria-label="${esc(s.name)} 实时缩略图"></canvas>
          ${isCur ? '<span class="skin-active-badge">当前使用中</span>' : ''}
        </div>
        <div class="skin-card-body">
          <div class="skin-card-head">
            <h3 class="truncate" title="${esc(s.name)}">${esc(s.name)}</h3>
            ${badge}
          </div>
          <p class="skin-card-summary">${esc(s.summary || '')}</p>
          <div class="skin-card-meta">
            <span>${esc(s.author?.name || '创作者')} · ${esc(s.author?.handle || '@creator')}</span>
            <span>${elCount ? `${elCount} 个自制元素` : '基础调色盘'}${s.applies ? ` · 已用 ${s.applies} 次` : ''}</span>
          </div>
          ${(s.tags || []).length ? `<div class="skin-card-tags">${s.tags.slice(0, 4).map(t => `<span class="chip">${esc(t)}</span>`).join('')}</div>` : ''}
        </div>
        <div class="skin-card-foot">
          <button type="button" class="btn-sm" data-skin-act="preview:${esc(s.id)}">实时预览</button>
          <button type="button" class="btn-sm primary" data-skin-act="apply-visual:${esc(s.id)}" ${skinMarketState.busy ? 'disabled' : ''}>${isCur ? '重新应用' : '一键应用'}</button>
          <button type="button" class="btn-sm btn-ghost" data-skin-act="fork:${esc(s.id)}">二创</button>
          <button type="button" class="btn-sm btn-ghost" data-skin-act="export:${esc(s.id)}">导出</button>
          ${!s.builtin ? `<button type="button" class="btn-sm btn-ghost danger-txt" data-skin-act="delete:${esc(s.id)}">删</button>` : ''}
        </div>
      </article>`;
    }).join('');

    return headerHtml + `<div class="page-pad skin-market-page">
      <div class="skin-market-bar">
        <div class="skin-market-search">
          <input id="skinMarketSearch" type="search" value="${esc(skinMarketState.query)}" placeholder="搜索皮肤名称、作者、标签或元素…" aria-label="搜索皮肤">
        </div>
        <div class="skin-market-filters" role="group" aria-label="筛选皮肤">
          ${filters.map(([k, lbl]) =>
            `<button type="button" class="diy-pill ${f === k ? 'active' : ''}" data-skin-filter="${k}">${esc(lbl)}</button>`
          ).join('')}
        </div>
        ${useOfficeBar ? `<div class="skin-market-acts">${topActs}</div>` : ''}
      </div>
      <p class="hint skin-market-note">开放皮肤包格式 <code>${SKIN_PACK_FORMAT}</code>：一键应用默认保留你现有的共享工位数量与排座，也可在预览中切换「完整布局替换」。</p>
      ${filtered.length ? `<div class="skin-market-grid">${cardsHtml}</div>`
        : empty('没有匹配的皮肤', '尝试清空搜索词，或点击右上「创作新皮肤」亲手设计第一套社区皮肤。', '<button type="button" class="primary" data-skin-act="new-studio">进入皮肤工坊</button>')}
    </div>`;
  }

  function mountSkinMarketThumbs() {
    if (page !== 'skins') return;
    const skins = data?.office_skins || [];
    const byId = new Map(skins.map(s => [s.id, s]));
    document.querySelectorAll('.skin-card-canvas[data-skin-thumb]').forEach(cv => {
      const pack = byId.get(cv.dataset.skinThumb);
      if (pack) renderOfficePreviewThumb(cv, pack);
    });
  }

  function downloadSkinPackFile(pack) {
    const clean = { ...pack };
    delete clean.applies;
    const slug = (pack.id || pack.name || 'apliot-skin').replace(/[^a-zA-Z0-9_-]+/g, '-');
    const blob = URL.createObjectURL(new Blob([JSON.stringify(clean, null, 2)], { type: 'application/json;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = blob;
    a.download = `${slug}.apliot-skin.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(blob), 2000);
  }

  function openImportSkinModal() {
    show('导入开放皮肤包', `<form id="skinImportForm" class="diy-sec">
      <p class="hint">选择本地 <code>.apliot-skin.json</code> 文件或直接粘贴社区皮肤包 JSON，校验通过后自动加入你的皮肤市场。</p>
      <label>选择本地 JSON 文件<input id="skinImportFile" type="file" accept=".json,application/json"></label>
      <label>或粘贴皮肤包 JSON<textarea id="skinImportText" name="raw" rows="7" placeholder='{"format":"${SKIN_PACK_FORMAT}","name":"...","palette":{...},"custom_elements":[]}'></textarea></label>
      <div class="modal-actions"><button type="button" class="btn-ghost" data-close-modal="1">取消</button><button type="submit" class="primary">校验并导入</button></div>
    </form>`, { compact: true });
    document.getElementById('skinImportFile')?.addEventListener('change', async ev => {
      const f = ev.target.files?.[0];
      if (!f) return;
      const box = document.getElementById('skinImportText');
      if (box) box.value = await f.text();
    });
  }

  async function applySkinToScope(skinId, mode = 'visual') {
    if (skinMarketState.busy) return;
    skinMarketState.busy = true;
    try {
      const scope = typeof officeScope === 'function' ? officeScope() : (line || 'all');
      const prev = typeof currentSavePreviousVersion === 'function' ? currentSavePreviousVersion() : 0;
      const res = await api('/api/office/skins/apply', {
        scope,
        previous_version: prev,
        skin_id: skinId,
        mode,
      });
      if (res.office_layouts) data.office_layouts = res.office_layouts;
      if (res.office_skins) data.office_skins = res.office_skins;
      if (typeof officeState !== 'undefined') {
        officeState.previewSkin = null;
        officeState.diyMode = false;
        officeState.diyDraft = null;
      }
      page = 'office';
      render();
      const target = (res.office_skins || data.office_skins || []).find(s => s.id === skinId);
      toast(`已应用皮肤：${target?.name || skinId}${mode === 'visual' ? '（已保留你的工位）' : '（含推荐布局）'}`);
    } catch (err) {
      toast(err.message || '应用皮肤失败');
      if (err.status === 409 && typeof refresh === 'function') await refresh();
    } finally {
      skinMarketState.busy = false;
    }
  }

  // ---------------------------------------------------------------------------
  // Global Delegated Event Handlers (Painter, Live Colors, Publish, Skin Market)
  // ---------------------------------------------------------------------------

  document.addEventListener('click', async ev => {
    // 1) Element Painter actions (DIY elements tab)
    const tplBtn = ev.target.closest('[data-ep-tpl]');
    if (tplBtn) {
      loadPainterFromTemplate(tplBtn.dataset.epTpl);
      render();
      return;
    }
    const toolBtn = ev.target.closest('[data-ep-tool]');
    if (toolBtn) {
      ElementPainter.tool = toolBtn.dataset.epTool;
      render();
      return;
    }
    const colBtn = ev.target.closest('[data-ep-color]');
    if (colBtn) {
      ElementPainter.activeKey = colBtn.dataset.epColor;
      if (ElementPainter.tool === 'erase') ElementPainter.tool = 'draw';
      render();
      return;
    }
    const actBtn = ev.target.closest('[data-ep-act]');
    if (actBtn) {
      const act = actBtn.dataset.epAct;
      if (act === 'mirror') { ElementPainter.mirrorX = !ElementPainter.mirrorX; render(); return; }
      if (act === 'clear') { ElementPainter.grid = emptyGrid16(); drawPainterCanvas(); return; }
      if (act === 'upload') { document.getElementById('epImageUpload')?.click(); return; }
      if (act === 'save' && officeState?.diyDraft) {
        const el = exportPainterElement(officeState.diyDraft);
        if (!el) return;
        if (typeof pushDiyUndo === 'function') pushDiyUndo();
        const list = officeState.diyDraft.custom_elements || [];
        const idx = list.findIndex(x => x.id === el.id);
        if (idx >= 0) list[idx] = el;
        else {
          if (list.length >= 24) { toast('最多保存 24 个自定义元素'); return; }
          list.push(el);
        }
        officeState.diyDraft.custom_elements = list;
        officeState.diyActiveTool = 'custom:' + el.id;
        officeState.diyTab = 'decor';
        ElementPainter.editingId = el.id;
        toast(`已保存「${el.label}」到摆件栏，点画布网格即可放置`);
        render();
        return;
      }
    }
    const editElBtn = ev.target.closest('[data-ep-edit]');
    if (editElBtn && officeState?.diyDraft) {
      const el = (officeState.diyDraft.custom_elements || []).find(x => x.id === editElBtn.dataset.epEdit);
      if (el) { loadPainterFromCustomElement(el); render(); }
      return;
    }
    const useElBtn = ev.target.closest('[data-ep-use]');
    if (useElBtn && officeState?.diyDraft) {
      officeState.diyActiveTool = 'custom:' + useElBtn.dataset.epUse;
      officeState.diyTab = 'decor';
      render();
      toast('已选中该自制元素，请点击画布格子放置');
      return;
    }
    const rmElBtn = ev.target.closest('[data-ep-rm]');
    if (rmElBtn && officeState?.diyDraft) {
      if (typeof pushDiyUndo === 'function') pushDiyUndo();
      const eid = rmElBtn.dataset.epRm;
      officeState.diyDraft.custom_elements = (officeState.diyDraft.custom_elements || []).filter(x => x.id !== eid);
      officeState.diyDraft.decor = (officeState.diyDraft.decor || []).filter(d => d.kind !== 'custom:' + eid);
      if (officeState.diyActiveTool === 'custom:' + eid) officeState.diyActiveTool = 'plant-monstera';
      if (ElementPainter.editingId === eid) ElementPainter.editingId = '';
      render();
      return;
    }

    // 2) Skin Market Filter & Actions
    const filtBtn = ev.target.closest('[data-skin-filter]');
    if (filtBtn) {
      skinMarketState.filter = filtBtn.dataset.skinFilter || 'all';
      render();
      return;
    }
    const skinBtn = ev.target.closest('[data-skin-act]');
    if (!skinBtn) return;
    const rawAct = skinBtn.dataset.skinAct;
    const [act, ...rest] = rawAct.split(':');
    const sid = rest.join(':');
    const skins = data?.office_skins || [];
    const pack = skins.find(s => s.id === sid);

    if (act === 'open-import') { openImportSkinModal(); return; }
    if (act === 'new-studio') {
      page = 'office';
      if (typeof enterDiyMode === 'function') enterDiyMode();
      else render();
      return;
    }
    if (act === 'exit-preview') {
      if (typeof officeState !== 'undefined') officeState.previewSkin = null;
      render();
      return;
    }
    if (act === 'preview-mode') {
      if (typeof officeState !== 'undefined' && officeState.previewSkin) {
        officeState.previewSkinMode = sid === 'full' ? 'full' : 'visual';
        render();
      }
      return;
    }
    if (act === 'back-market') {
      if (typeof officeState !== 'undefined') officeState.previewSkin = null;
      page = 'skins';
      render();
      return;
    }
    if (!pack && sid) return;

    if (act === 'preview') {
      officeState.previewSkin = pack;
      officeState.previewSkinMode = 'visual';
      officeState.diyMode = false;
      officeState.briefingTaskId = '';
      if (typeof resetOfficeViewport === 'function') resetOfficeViewport(false);
      page = 'office';
      render();
      toast(`正在实时预览：${pack.name}`);
      return;
    }
    if (act === 'apply-visual') { await applySkinToScope(pack.id, 'visual'); return; }
    if (act === 'apply-full') { await applySkinToScope(pack.id, 'full'); return; }
    if (act === 'fork') {
      page = 'office';
      if (typeof enterDiyMode === 'function') enterDiyMode();
      officeState.diyForkedFrom = pack.id;
      officeState.diyDraft = buildPreviewLayout(officeState.diyDraft, pack, 'full');
      officeState.diyDraft.skin_id = '';
      officeState.diyTab = 'style';
      officeState.publishDraft = {
        name: pack.name + ' 改版',
        summary: pack.summary,
        category: pack.category,
        tags: (pack.tags || []).join(', '),
        author: getSavedAuthor(),
        include_layout: true,
      };
      render();
      toast(`已载入「${pack.name}」为创作底稿`);
      return;
    }
    if (act === 'export') {
      downloadSkinPackFile(pack);
      toast(`已导出：${pack.name}`);
      return;
    }
    if (act === 'delete') {
      try {
        const res = await api('/api/office/skins/delete', { id: pack.id });
        if (res.office_skins) data.office_skins = res.office_skins;
        toast(`已删除皮肤：${pack.name}`);
        render();
      } catch (err) {
        toast(err.message || '删除失败');
      }
    }
  });

  document.addEventListener('input', ev => {
    if (ev.target.id === 'skinMarketSearch') {
      skinMarketState.query = ev.target.value;
      const pos = ev.target.selectionStart;
      render();
      const nx = document.getElementById('skinMarketSearch');
      if (nx) {
        nx.focus();
        try { nx.setSelectionRange(pos, pos); } catch {}
      }
      return;
    }
    if (ev.target.id === 'epLabelInput') {
      ElementPainter.label = ev.target.value.slice(0, 16);
      return;
    }
    if (ev.target.id === 'diyNeonText' && officeState?.diyDraft) {
      officeState.diyDraft.skin_palette = { ...(officeState.diyDraft.skin_palette || {}), neonText: ev.target.value.slice(0, 14) };
      return;
    }
    const palKey = ev.target.dataset?.diyPal;
    if (palKey && officeState?.diyDraft) {
      applySkinPaletteField(officeState.diyDraft, palKey, ev.target.value);
      const lbl = document.getElementById('diyPalHex-' + palKey);
      if (lbl) lbl.textContent = String(ev.target.value || '').toUpperCase();
      return;
    }
    if (ev.target.id === 'diyPixelCustomColor') {
      ElementPainter.palette[ElementPainter.activeKey] = ev.target.value.toUpperCase();
      drawPainterCanvas();
      return;
    }
    if (ev.target.closest?.('#skinPublishForm')) {
      const f = document.getElementById('skinPublishForm');
      if (f) {
        officeState.publishDraft = {
          name: f.elements.name?.value || '',
          summary: f.elements.summary?.value || '',
          category: f.elements.category?.value || 'light',
          tags: f.elements.tags?.value || '',
          author: f.elements.author?.value || '',
          include_layout: Boolean(f.elements.include_layout?.checked),
        };
      }
    }
  });

  document.addEventListener('change', ev => {
    if (ev.target.id === 'epImageUpload') {
      const file = ev.target.files?.[0];
      if (file) imageFileToPixelElement(file);
      ev.target.value = '';
      return;
    }
    if (ev.target.id === 'epAutoBgCheck') {
      ElementPainter.autoRemoveBg = Boolean(ev.target.checked);
      return;
    }
    if (ev.target.dataset?.epZone) {
      ElementPainter.zone = ev.target.value || 'floor';
      return;
    }
    if (ev.target.dataset?.diyPal && officeState?.diyDraft) {
      if (typeof pushDiyUndo === 'function') pushDiyUndo();
      return;
    }
    const sel = ev.target.dataset?.diySelect;
    if ((sel === 'wallPattern' || sel === 'floorPattern') && officeState?.diyDraft) {
      if (typeof pushDiyUndo === 'function') pushDiyUndo();
      officeState.diyDraft.skin_palette = { ...(officeState.diyDraft.skin_palette || {}), [sel]: ev.target.value };
      render();
    }
  });

  document.addEventListener('submit', async ev => {
    if (ev.target.id === 'skinPublishForm') {
      ev.preventDefault();
      if (!officeState?.diyDraft) return;
      const f = ev.target;
      const authorName = String(f.elements.author?.value || '').trim();
      saveAuthorPref(authorName);
      const pack = buildCurrentSkinPack(officeState.diyDraft, {
        name: f.elements.name?.value,
        summary: f.elements.summary?.value,
        category: f.elements.category?.value,
        tags: f.elements.tags?.value,
        author: authorName,
        include_layout: Boolean(f.elements.include_layout?.checked),
      });
      try {
        const res = await api('/api/office/skins/publish', { skin: pack });
        if (res.office_skins) data.office_skins = res.office_skins;
        if (res.skin?.id) officeState.diyDraft.skin_id = res.skin.id;
        toast(`已发布「${res.skin?.name || pack.name}」到皮肤市场`);
        render();
      } catch (err) {
        toast(err.message || '发布皮肤失败');
      }
      return;
    }
    if (ev.target.id === 'skinImportForm') {
      ev.preventDefault();
      const raw = String(ev.target.elements.raw?.value || '').trim();
      try {
        const parsed = JSON.parse(raw);
        const res = await api('/api/office/skins/import', { pack: parsed });
        if (res.office_skins) data.office_skins = res.office_skins;
        close();
        page = 'skins';
        render();
        toast(`已成功导入皮肤：${res.skin?.name || '自定义皮肤'}`);
      } catch (err) {
        toast('导入失败：' + (err.message || 'JSON 格式有误'));
      }
    }
  });

  document.addEventListener('dragover', ev => {
    const ed = ev.target?.closest?.('#diyPixelEditor');
    if (ed && Array.from(ev.dataTransfer?.types || []).includes('Files')) {
      ev.preventDefault();
    }
  });

  document.addEventListener('drop', ev => {
    const ed = ev.target?.closest?.('#diyPixelEditor');
    if (!ed) return;
    const f = Array.from(ev.dataTransfer?.files || []).find(item => item.type.startsWith('image/'));
    if (f) {
      ev.preventDefault();
      imageFileToPixelElement(f);
    }
  });

  global.OFFICE_SKIN_PACK_FORMAT = SKIN_PACK_FORMAT;
  global.officeSkinsApi = { quantizeImageDataTo16, imageFileToPixelElement, loadPainterFromPixels };
  global.resolveOfficePalette = resolveOfficePalette;
  global.findCustomElement = findCustomElement;
  global.drawCustomElement = drawCustomElement;
  global.renderOfficePreviewThumb = renderOfficePreviewThumb;
  global.renderDecorThumbCanvas = renderDecorThumbCanvas;
  global.renderSkinPaletteSection = renderSkinPaletteSection;
  global.renderElementPainterSection = renderElementPainterSection;
  global.renderSkinPublishSection = renderSkinPublishSection;
  global.buildCurrentSkinPack = buildCurrentSkinPack;
  global.buildPreviewLayout = buildPreviewLayout;
  global.downloadSkinPackFile = downloadSkinPackFile;
  global.skinMarketView = skinMarketView;
  global.mountSkinMarketThumbs = mountSkinMarketThumbs;
  global.mountElementPainter = mountElementPainter;
  global.loadPainterFromCustomElement = loadPainterFromCustomElement;
})(window);
