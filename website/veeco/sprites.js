'use strict';

/* ============================================================================
   Apliot 16x16 SD RPG Chibi Pixel Sprite Engine (static/sprites.js)
   - Compact 16x16 Chibi RPG silhouettes with warm dark outlines (#261B2E)
   - Low-set sparkling 2x2 eyes with colored iris, natural blink & alert/sweat states
   - 5 Engine Teams x 3 Distinct Character Variants (15 hand-crafted pixel heroes)
   - Dynamic DIY 3-tone shirt shading + 6 aligned hats/eyewear + 4 animated pixel pets
   ============================================================================ */

(function (global) {
  const OUTLINE = '#261B2E';
  const CACHE = new Map();

  function clampByte(n) {
    return Math.max(0, Math.min(255, Math.round(n)));
  }

  function shadeHex(hex, delta) {
    const clean = String(hex || '#2563EB').replace('#', '');
    if (!/^[0-9A-Fa-f]{6}$/.test(clean)) return '#2563EB';
    const r = clampByte(parseInt(clean.slice(0, 2), 16) + delta);
    const g = clampByte(parseInt(clean.slice(2, 4), 16) + delta);
    const b = clampByte(parseInt(clean.slice(4, 6), 16) + delta);
    return '#' + [r, g, b].map(v => v.toString(16).padStart(2, '0')).join('');
  }

  function buildBitmap(rows, palette) {
    const h = rows.length;
    const w = rows[0] ? rows[0].length : 0;
    const key = rows.join('|') + '::' + Object.entries(palette).sort().map(([k, v]) => k + '=' + v).join(',');
    const hit = CACHE.get(key);
    if (hit) return hit;

    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    const g = c.getContext('2d');
    for (let y = 0; y < h; y++) {
      const row = rows[y];
      for (let x = 0; x < row.length; x++) {
        const ch = row[x];
        if (ch === '.' || ch === ' ') continue;
        const col = palette[ch];
        if (!col) continue;
        g.fillStyle = col;
        g.fillRect(x, y, 1, 1);
      }
    }
    if (CACHE.size > 600) CACHE.clear();
    CACHE.set(key, c);
    return c;
  }

  function drawMatrix(ctx, rows, palette, x, y, scale, flipX) {
    const bmp = buildBitmap(rows, palette);
    const w = bmp.width * scale;
    const h = bmp.height * scale;
    ctx.save();
    ctx.imageSmoothingEnabled = false;
    if (flipX) {
      ctx.translate(Math.round(x + w), Math.round(y));
      ctx.scale(-1, 1);
      ctx.drawImage(bmp, 0, 0, w, h);
    } else {
      ctx.drawImage(bmp, Math.round(x), Math.round(y), w, h);
    }
    ctx.restore();
  }

  // ---- Head Silhouettes (Rows 0..10, 16x11) ----
  // Placeholder markers in face:
  //   Row 7 (eyes top): '@' left eye col, '#' right eye col (replaced dynamically)
  //   Row 8 (eyes bot): '$' left iris col, '%' right iris col (replaced dynamically)
  //   Row 9 (cheeks/mouth): '!' mouth pair (cols 7,8) for surprised blocked frame
  const HEAD_SHAPES = {
    spikyGoggles: [
      '....OOOOOOOO....',
      '...OOhggggghOO..',
      '..OHhGGGGGGGhHO.',
      '..OHGWWGGGWWGHO.',
      '..OHHGGGGGGGHHO.',
      '.OHHhffffffffHO.',
      '.OHffffhhffffHO.',
      '.OHff@#ff@#ffHO.',
      '.OHff$%ff$%ffHO.',
      '..OHcff!!ffcfO..',
      '...OOffFFFFffO..',
    ],

    silverLong: [
      '....OOOOOOOO....',
      '...OhgggggghO...',
      '..OHgghhhhhghHO.',
      '.OHhhghhhhhghhHO',
      '.OHhhHffffffHhHO',
      '.OHHHffffffffHHO',
      '.OHHf@#ff@#ffHHO',
      '.OHHf@#ff@#ffHHO',
      '.OHHf$%ff$%ffHHO',
      '.OHHfcff!!ffcHHO',
      '..OOOffFFFFffOO.',
    ].map((r, i) => (i === 6 ? '.OHHffffffffHHO.' : r)),

    wavySide: [
      '....OOOOOOOO....',
      '...OhggghhhgO...',
      '..OHhgghghghhHO.',
      '.OHhhgghhhhhhhHO',
      '.OHhHffhhffHhHO.',
      '.OHffffffffffHO.',
      '.OHfffhhhhfffHO.',
      '.OHff@#ff@#ffHO.',
      '.OHff$%ff$%ffHO.',
      '..OHcff!!ffcfO..',
      '...OOffFFFFffO..',
    ],

    twinAqua: [
      '....OOOOOOOO....',
      '...OhggghhhgO...',
      '..OHhgghhhggghO.',
      '.OHhhPghhhhgPhHO',
      '.OHhhHfhhffHhHHO',
      '.OHHHffffffffHHO',
      '.OHHfffffffffHHO',
      '.OHHf@#ff@#ffHHO',
      '.OHHf$%ff$%ffHHO',
      '.OHHfcff!!ffcHHO',
      '..OOOffFFFFffOO.',
    ],

    botPod: [
      '....OOOOOOOO....',
      '...OhgggggghO...',
      '..OHhhhhhhhhhHO.',
      '.OHhGGGGGGGGGhHO',
      '.OHhGGGGGGGGGhHO',
      '.OHhOOOOOOOOOhHO',
      '.OHhOEEEEEEEohHO',
      '.OHhO@#EE@#EOhHO',
      '.OHhO$%EE$%EOhHO',
      '..OHhOOOOOOOOhO.',
      '...OOOOOOOOOOO..',
    ].map(r => r.replace('o', 'E')),

    mageBrim: [
      '.....OOOOOO.....',
      '....OhgggghO....',
      '..OOOHhhhhhHOOO.',
      '.OHhhhhhhhhhhhHO',
      '.OOOOOOOOOOOOOO.',
      '.OHHhhffffffHHHO',
      '.OHHffffhhfffHHO',
      '.OHHf@#ff@#ffHHO',
      '.OHHf$%ff$%ffHHO',
      '..OHcff!!ffcHHO.',
      '...OOOffFFFffOO.',
    ],

    catEarHair: [
      '..OOO......OOO..',
      '.OHPOOOOOOOOPHO.',
      '.OHhOhggggghOhO.',
      '..OHhghhhhghhHO.',
      '..OHhhHffHhhhHO.',
      '.OHffffffffffHO.',
      '.OHfffhhhhfffHO.',
      '.OHff@#ff@#ffHO.',
      '.OHff$%ff$%ffHO.',
      '..OHcff!!ffcfO..',
      '...OOffFFFFffO..',
    ],

    hoodedShadow: [
      '....OOOOOOOO....',
      '...OhhhhhhhhgO..',
      '..OHhhhhhhhhhHO.',
      '.OHhhOOOOOOOhhHO',
      '.OHhOEEEEEEEEOhO',
      '.OHhOEEEEEEEEOhO',
      '.OHhOEEEEEEEEOhO',
      '.OHhO@#EE@#EOhO.',
      '.OHhO$%EE$%EOhO.',
      '..OHhOOOOOOOOOh.',
      '...OOOOOOOOOOO..',
    ],

    tabbyCat: [
      '..OOO......OOO..',
      '.OHPOOOOOOOOPHO.',
      '.OHhOgHgHgHOghO.',
      '..OHhHHhHHhHHhO.',
      '.OHhhgggggggghHO',
      '.OHggghhhhhggHHO',
      '.OHhffffhhfffHO.',
      '.OHff@#ff@#ffHO.',
      '.OHff$%ff$%ffHO.',
      '..OHcff!!ffcfO..',
      '...OOffFFFFffO..',
    ],

    bearHood: [
      '..OOO......OOO..',
      '.OHgOOOOOOOOOgO.',
      '.OHhOHggggghOhO.',
      '..OHhhhhhhhhhHO.',
      '.OHhhffffffffhHO',
      '.OHffffffffffHO.',
      '.OHffffffffffHO.',
      '.OHff@#ff@#ffHO.',
      '.OHff$%ff$%ffHO.',
      '..OHcff!!ffcfO..',
      '...OOffFFFFffO..',
    ],
  };

  // ---- Compact 16x5 Chibi Bodies (Rows 11..15) ----
  const AGENT_ACTIONS = {
    auto: '随场景自动切换',
    coffee: '喝手冲咖啡',
    dumbbell: '举哑铃健身',
    treadmill: '跑步机慢跑',
    stretch: '瑜伽拉伸',
    chat: '社交聊天',
    read: '阅读资料',
    relax: '草坪晒太阳',
    petwatch: '逗猫散步',
    brainstorm: '头脑风暴',
    tinker: '实验调试',
    nap: '午休打盹',
  };

  const BODIES = {
    normal: [
      '..OOOWssssWOOO..',
      '.OsSTSSSSSSSTsO.',
      '.OfOSSSSSSSSOfO.',
      '..OOOPPPPPPPPO..',
      '...OBBO...OBBO..',
    ],
    walk0: [
      '..OOOWssssWOOO..',
      '.OsSTSSSSSSSTsO.',
      '.OfOSSSSSSSSdOO.',
      '..OOPPP...PPPO..',
      '..OBBO.....OBBO.',
    ],
    walk1: [
      '..OOOWssssWOOO..',
      '.OsSTSSSSSSSTsO.',
      '.OOdSSSSSSSSOfO.',
      '...OPPP...PPPO..',
      '...OBBO...OBBO..',
    ],
    idleMug: [
      '..OOOWssssWOOO..',
      '.OsSTSSSSSSSTsO.',
      '.OfOSSSSSSSSOWO.',
      '..OOOPPPPPPPOWO.',
      '...OBBO...OBBO..',
    ],
    coffeeSip: [
      '..OOOWssssWOOO..',
      '.OsSTSSSSSSSTfO.',
      '.OfOSSSSSSSSWWO.',
      '..OOOPPPPPPPPO..',
      '...OBBO...OBBO..',
    ],
    armsUp: [
      '.fOOOWssssWOOOf.',
      '.sOSTSSSSSSSTOs.',
      '..OOSSSSSSSSOO..',
      '..OOOPPPPPPPPO..',
      '...OBBO...OBBO..',
    ],
    armsSide: [
      '..OOOWssssWOOO..',
      'fsSSTSSSSSSSTSSf',
      '.OO.OSSSSSSO.OO.',
      '..OOOPPPPPPPPO..',
      '...OBBO...OBBO..',
    ],
    armPoint: [
      '..OOOWssssWOOO..',
      '.OsSTSSSSSSSTsf.',
      '.OfOSSSSSSSSSOO.',
      '..OOOPPPPPPPPO..',
      '...OBBO...OBBO..',
    ],
    blocked: [
      '.OfOOWssssWOOOf.',
      '.OsOSSSSSSSSOsO.',
      '..OOSTSSSSSTSO..',
      '...OOPPPPPPPPO..',
      '...OBBO...OBBO..',
    ],
  };

  // ---- 5 Engine Teams x 3 Distinct Character Variants ----
  const TEAM_VARIANTS = {
    codex: [
      {
        label: '研发主程 · 短发风镜',
        head: 'spikyGoggles',
        hair: { H: '#1E293B', h: '#334155', g: '#60A5FA', G: '#38BDF8', P: '#93C5FD' },
        iris: { Q: '#38BDF8', q: '#0284C7' },
        trim: '#E2E8F0',
      },
      {
        label: '架构学者 · 银发披肩',
        head: 'silverLong',
        hair: { H: '#64748B', h: '#CBD5E1', g: '#F8FAFC', G: '#94A3B8', P: '#38BDF8' },
        iris: { Q: '#60A5FA', q: '#1D4ED8' },
        trim: '#BFDBFE',
      },
      {
        label: '全栈工程 · 栗发卫衣',
        head: 'wavySide',
        hair: { H: '#78350F', h: '#B45309', g: '#FDE68A', G: '#F59E0B', P: '#60A5FA' },
        iris: { Q: '#22D3EE', q: '#0891B2' },
        trim: '#F8FAFC',
      },
    ],
    claude: [
      {
        label: '代码精修 · 暖陶眼镜',
        head: 'wavySide',
        hair: { H: '#7C2D12', h: '#EA580C', g: '#FED7AA', G: '#C2410C', P: '#FDBA74' },
        iris: { Q: '#F59E0B', q: '#B45309' },
        trim: '#FFEDD5',
      },
      {
        label: '系统推理 · 铜栗礼帽',
        head: 'mageBrim',
        hair: { H: '#431407', h: '#C2410C', g: '#FDBA74', G: '#9A3412', P: '#FDE68A' },
        iris: { Q: '#FB923C', q: '#C2410C' },
        trim: '#FEF3C7',
      },
      {
        label: '协作审查 · 琥珀短发',
        head: 'spikyGoggles',
        hair: { H: '#9A3412', h: '#F97316', g: '#FFEDD5', G: '#EA580C', P: '#FBBF24' },
        iris: { Q: '#38BDF8', q: '#0284C7' },
        trim: '#FFFFFF',
      },
    ],
    deepseek: [
      {
        label: '深思法师 · 冰蓝长发',
        head: 'twinAqua',
        hair: { H: '#0E7490', h: '#22D3EE', g: '#CFFAFE', G: '#67E8F9', P: '#F59E0B' },
        iris: { Q: '#34D399', q: '#059669' },
        trim: '#E0F2FE',
      },
      {
        label: '智能核心 · 像素机器人',
        head: 'botPod',
        hair: { H: '#64748B', h: '#CBD5E1', g: '#FFFFFF', G: '#94A3B8', P: '#38BDF8' },
        iris: { Q: '#22D3EE', q: '#0EA5E9' },
        trim: '#67E8F9',
      },
      {
        label: '推理贤者 · 尖帽齐发',
        head: 'mageBrim',
        hair: { H: '#1E3A8A', h: '#3B82F6', g: '#93C5FD', G: '#1D4ED8', P: '#FDE047' },
        iris: { Q: '#38BDF8', q: '#0369A1' },
        trim: '#FDE68A',
      },
    ],
    antigravity: [
      {
        label: '设计领航 · 金发飞行镜',
        head: 'spikyGoggles',
        hair: { H: '#B45309', h: '#F59E0B', g: '#FEF08A', G: '#EA580C', P: '#FCD34D' },
        iris: { Q: '#10B981', q: '#047857' },
        trim: '#FEF3C7',
      },
      {
        label: '视觉验收 · 琥珀猫耳',
        head: 'catEarHair',
        hair: { H: '#7C2D12', h: '#D97706', g: '#FBBF24', G: '#F59E0B', P: '#FDA4AF' },
        iris: { Q: '#F59E0B', q: '#B45309' },
        trim: '#FFFFFF',
      },
      {
        label: '体验精修 · 樱粉侧发',
        head: 'silverLong',
        hair: { H: '#BE185D', h: '#F472B6', g: '#FCE7F3', G: '#EC4899', P: '#FACC15' },
        iris: { Q: '#38BDF8', q: '#0284C7' },
        trim: '#FBCFE8',
      },
    ],
    grokbot: [
      {
        label: '幽影探员 · 兜帽密探',
        head: 'hoodedShadow',
        hair: { H: '#4C1D95', h: '#7C3AED', g: '#C4B5FD', G: '#5B21B6', P: '#38BDF8' },
        iris: { Q: '#FACC15', q: '#EA580C' },
        trim: '#C4B5FD',
      },
      {
        label: '线索侦查 · 橘纹猫侠',
        head: 'tabbyCat',
        hair: { H: '#9A3412', h: '#F97316', g: '#FED7AA', G: '#EA580C', P: '#FDA4AF' },
        iris: { Q: '#38BDF8', q: '#0284C7' },
        trim: '#FDE68A',
      },
      {
        label: '异步例程 · 紫发星探',
        head: 'twinAqua',
        hair: { H: '#581C87', h: '#A855F7', g: '#F3E8FF', G: '#9333EA', P: '#38BDF8' },
        iris: { Q: '#A855F7', q: '#6B21A8' },
        trim: '#E9D5FF',
      },
    ],
    local: [
      {
        label: '归档专员 · 薄荷短发',
        head: 'wavySide',
        hair: { H: '#065F46', h: '#34D399', g: '#A7F3D0', G: '#10B981', P: '#F59E0B' },
        iris: { Q: '#F59E0B', q: '#B45309' },
        trim: '#ECFDF5',
      },
      {
        label: '守护管家 · 小熊连帽',
        head: 'bearHood',
        hair: { H: '#452412', h: '#78350F', g: '#D97706', G: '#B45309', P: '#FDE68A' },
        iris: { Q: '#10B981', q: '#065F46' },
        trim: '#FEF3C7',
      },
      {
        label: '原文校对 · 森系圆帽',
        head: 'mageBrim',
        hair: { H: '#14532D', h: '#22C55E', g: '#BBF7D0', G: '#16A34A', P: '#FDA4AF' },
        iris: { Q: '#F472B6', q: '#BE185D' },
        trim: '#FEF08A',
      },
    ],
    ceo: [
      {
        label: '首席主理 · 黑发精干',
        head: 'wavySide',
        hair: { H: '#0F172A', h: '#334155', g: '#94A3B8', G: '#475569', P: '#F59E0B' },
        iris: { Q: '#38BDF8', q: '#1D4ED8' },
        trim: '#FDE68A',
      },
      {
        label: '银发创始人 · 披肩风衣',
        head: 'silverLong',
        hair: { H: '#475569', h: '#E2E8F0', g: '#FFFFFF', G: '#94A3B8', P: '#F59E0B' },
        iris: { Q: '#F59E0B', q: '#B45309' },
        trim: '#FDE68A',
      },
      {
        label: '策展主管 · 琥珀短发',
        head: 'spikyGoggles',
        hair: { H: '#78350F', h: '#D97706', g: '#FDE68A', G: '#B45309', P: '#F59E0B' },
        iris: { Q: '#10B981', q: '#047857' },
        trim: '#FEF3C7',
      },
    ],
  };

  // ---- 16x12 Hat / Eyewear Overlays (drawn at originY - 3*scale: row 3=hair top, row 10-11=eyes) ----
  const ACCESSORY_MATRICES = {
    headset: {
      palette: { O: OUTLINE, M: '#60A5FA', m: '#2563EB', C: '#1E293B', W: '#E0F2FE' },
      rows: [
        '................',
        '................',
        '....OOOOOOOO....',
        '...OMWWWWWWMO...',
        '..Omm......mmO..',
        '.OCm........mCO.',
        '.OCm........mCO.',
        '.OCm........mCO.',
        'OOCC........CCOO',
        'OCWC........CWCO',
        'OCWC........CWCO',
        '.OO..OmmmmO..OO.',
      ],
    },
    visor: {
      palette: { O: OUTLINE, V: 'rgba(34, 211, 238, 0.58)', W: 'rgba(236, 254, 255, 0.88)', F: '#334155' },
      rows: [
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '..OOOOOOOOOOOO..',
        '.OFVWWVVVVVVVFO.',
        '.OFVVVWVVVVVVFO.',
      ],
    },
    antenna: {
      palette: { O: OUTLINE, A: '#C4B5FD', a: '#7C3AED', G: '#38BDF8', W: '#E0F2FE' },
      rows: [
        '..OO........OO..',
        '.OGWO......OWGO.',
        '..OO........OO..',
        '...Oa......aO...',
        '....OO....OO....',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
      ],
    },
    glasses: {
      palette: { O: OUTLINE, R: '#0F172A', T: 'rgba(186, 230, 253, 0.42)', W: 'rgba(255, 255, 255, 0.80)' },
      rows: [
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
        '...RRRR..RRRR...',
        '..RRWTTRRTTWRR..',
        '...RTTT..TTTR...',
      ],
    },
    cap: {
      palette: { O: OUTLINE, R: '#EF4444', r: '#B91C1C', W: '#FFFFFF', V: '#DC2626' },
      rows: [
        '................',
        '....OOOOOOOO....',
        '...ORRWWWWWRRO..',
        '..ORRRRRRRRRRRO.',
        '..OVVVVVVVVVVVO.',
        '.OrrrrrrrrrrrrrO',
        '..OOOOOOOOOOOOOO',
        '................',
        '................',
        '................',
        '................',
        '................',
      ],
    },
    crown: {
      palette: { O: OUTLINE, Y: '#FACC15', y: '#CA8A04', W: '#FEF9C3', J: '#EF4444', B: '#38BDF8' },
      rows: [
        '...O...OO...O...',
        '..OYO.OYWO.OYO..',
        '..OYYOOYYOOYYO..',
        '..OYJYYBYYJYYO..',
        '..OyyyyyyyyyyO..',
        '...OOOOOOOOOO...',
        '................',
        '................',
        '................',
        '................',
        '................',
        '................',
      ],
    },
  };

  function resolveHeadRows(shapeName, mood, gazeOffset, blink, blockedPulse) {
    const raw = HEAD_SHAPES[shapeName] || HEAD_SHAPES.wavySide;
    const isShadow = shapeName === 'hoodedShadow' || shapeName === 'botPod';
    return raw.map((row, idx) => {
      let out = row;
      if (idx === 7) {
        if (blink) out = out.replace(/@#/g, isShadow ? 'EE' : 'ff');
        else if (gazeOffset < 0) out = out.replace(/@#/g, 'EW');
        else out = out.replace(/@#/g, 'WE');
      } else if (idx === 8) {
        if (blink) out = out.replace(/\$%/g, isShadow ? 'GG' : 'HH');
        else if (gazeOffset < 0) out = out.replace(/\$%/g, 'Qq');
        else out = out.replace(/\$%/g, 'qQ');
      } else if (idx === 9) {
        out = out.replace('!!', mood === 'blocked' && blockedPulse ? 'OO' : 'ff');
      }
      return out;
    });
  }

  function buildAgentPalette(variant, shirtHex) {
    return {
      O: OUTLINE,
      W: '#FFFFFF',
      f: '#FFDBAC',
      F: '#EDB98A',
      c: '#FF9E9E',
      E: '#1E1B2E',
      H: variant.hair.H,
      h: variant.hair.h,
      g: variant.hair.g,
      G: variant.hair.G,
      P: variant.hair.P,
      Q: variant.iris.Q,
      q: variant.iris.q,
      s: shadeHex(shirtHex, 28),
      S: shirtHex || '#2563EB',
      d: shadeHex(shirtHex, -36),
      T: variant.trim,
    };
  }

  function getVariantSpec(id, variantIdx) {
    const list = TEAM_VARIANTS[id] || TEAM_VARIANTS.codex;
    return list[Math.abs(Number(variantIdx || 0)) % list.length];
  }

  function drawAgent(ctx, opts) {
    const id = opts.id || 'codex';
    const scale = opts.scale || 2;
    const mood = opts.mood || 'idle';
    const flipX = Boolean(opts.facing === -1);
    const seated = Boolean(opts.seated);
    const t = opts.t || 0;
    const varIdx = opts.variant || 0;
    const variant = getVariantSpec(id, varIdx);
    const pal = buildAgentPalette(variant, opts.shirt || '#2563EB');

    const offsetMs = ((id.charCodeAt(0) + varIdx * 37) * 733) % 3600;
    const tm = t + offsetMs;
    const sipPhase = mood === 'coffee' && Math.floor(tm / 1000) % 3 === 2;
    const stretchPhase = mood === 'stretch' ? Math.floor(tm / 1550) % 3 : 0;
    const blinkCycle = tm % 4100;
    const blink = mood === 'nap'
      || (sipPhase && (tm % 1000) < 480)
      || (stretchPhase === 1 && (tm % 1550) < 750)
      || (blinkCycle > 3950 && mood !== 'blocked');

    const gazePhase = Math.floor(tm / 1350) % 4;
    const gaze = (mood === 'running' || mood === 'chat' || mood === 'relax' || mood === 'petwatch')
      ? (gazePhase === 1 ? -1 : gazePhase === 3 ? 1 : 0)
      : 0;

    const walkCadence = mood === 'treadmill' ? 115 : 150;
    const walkStep = Math.floor(t / walkCadence) % 2;
    const dumbUp = mood === 'dumbbell' && Math.floor(tm / 550) % 2 === 1;
    const bobY = (mood === 'walking' || mood === 'treadmill') ? (walkStep ? -scale : 0)
      : mood === 'dumbbell' ? (dumbUp ? -Math.round(scale * 0.5) : 0)
      : mood === 'petwatch' && (Math.floor(tm / 2200) % 4 === 0 && (tm % 2200) < 260) ? -scale
      : mood === 'done' ? Math.round(Math.sin(tm / 360) * (scale * 0.6))
      : (mood === 'idle' || mood === 'relax' || mood === 'nap') ? Math.round(Math.sin(tm / 520) * (scale * 0.45))
      : 0;

    const headRows = resolveHeadRows(variant.head, mood, gaze, blink, Math.floor(t / 340) % 2 === 0);
    const bodyKey = mood === 'blocked' ? 'blocked'
      : (mood === 'walking' || mood === 'treadmill') ? (walkStep ? 'walk1' : 'walk0')
      : mood === 'coffee' ? (sipPhase ? 'coffeeSip' : 'idleMug')
      : mood === 'dumbbell' ? (dumbUp ? 'armsUp' : 'normal')
      : mood === 'stretch' ? (['armsUp', 'armsSide', 'normal'][stretchPhase])
      : mood === 'chat' ? (Math.floor(tm / 650) % 2 === 1 ? 'armPoint' : 'normal')
      : mood === 'brainstorm' ? (Math.floor(tm / 720) % 2 === 1 ? 'armPoint' : 'normal')
      : mood === 'tinker' ? (Math.floor(tm / 420) % 2 === 1 ? 'armPoint' : 'normal')
      : 'normal';
    let fullRows = headRows.concat(BODIES[bodyKey]);
    if (seated) {
      // Behind desk: render 16-col head + upper chest (Rows 0..12 = 13 rows)
      fullRows = fullRows.slice(0, 13);
    }

    const originX = opts.x - (16 * scale) / 2;
    const originY = opts.y - (seated ? 13 : 16) * scale + bobY;

    if (!seated) {
      ctx.save();
      ctx.fillStyle = 'rgba(15, 23, 42, 0.22)';
      ctx.beginPath();
      ctx.ellipse(opts.x, opts.y, 6.2 * scale, 1.8 * scale, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    drawMatrix(ctx, fullRows, pal, originX, originY, scale, flipX);

    const acc = opts.accessory;
    if (acc && acc !== 'none' && ACCESSORY_MATRICES[acc]) {
      const spec = ACCESSORY_MATRICES[acc];
      drawMatrix(ctx, spec.rows, spec.palette, originX, originY - 3 * scale, scale, flipX);
    }

    if (mood === 'coffee' && !seated) {
      const mugX = originX + (flipX ? 1.5 : 13.2) * scale;
      const mugY = originY + (sipPhase ? 12 : 13.5) * scale;
      ctx.fillStyle = '#78350F';
      ctx.fillRect(Math.round(mugX), Math.round(mugY), Math.round(scale * 1.4), scale);
      for (let i = 0; i < 2; i++) {
        const sy = mugY - scale - ((t / 45 + i * 4.5) % 8);
        const alpha = Math.max(0, 1 - (mugY - sy) / 9) * 0.78;
        ctx.fillStyle = `rgba(255,255,255,${alpha.toFixed(2)})`;
        ctx.fillRect(Math.round(mugX + Math.sin(t / 220 + i) * 1.5), Math.round(sy), scale, scale);
      }
    }

    if (mood === 'dumbbell' && !seated) {
      const hy = originY + (dumbUp ? 10.2 : 13.2) * scale;
      [originX + 0.8 * scale, originX + 14.2 * scale].forEach(hx => {
        ctx.fillStyle = '#1E293B';
        ctx.fillRect(Math.round(hx - 1.6 * scale), Math.round(hy - 0.8 * scale), Math.round(1.1 * scale), Math.round(2.1 * scale));
        ctx.fillRect(Math.round(hx + 1.5 * scale), Math.round(hy - 0.8 * scale), Math.round(1.1 * scale), Math.round(2.1 * scale));
        ctx.fillStyle = '#CBD5E1';
        ctx.fillRect(Math.round(hx - 0.5 * scale), Math.round(hy - 0.2 * scale), Math.round(2 * scale), Math.round(0.9 * scale));
      });
      if (dumbUp) {
        ctx.fillStyle = '#38BDF8';
        ctx.fillRect(Math.round(originX + (flipX ? 2 : 13) * scale), Math.round(originY + 3.2 * scale), scale, scale * 1.6);
      }
    }

    if (mood === 'treadmill' && !seated) {
      const dropY = originY + (2.5 + (Math.floor(t / 240) % 2)) * scale;
      const dropX = originX + (flipX ? 1.5 : 13) * scale;
      ctx.fillStyle = '#38BDF8';
      ctx.fillRect(Math.round(dropX), Math.round(dropY), scale, scale * 1.8);
    }

    if (mood === 'stretch' && !seated) {
      const aura = (Math.sin(tm / 420) + 1) * 0.35 + 0.2;
      ctx.fillStyle = `rgba(52, 211, 153, ${aura.toFixed(2)})`;
      ctx.fillRect(Math.round(originX + 0.5 * scale), Math.round(originY + 5 * scale - ((tm / 90) % 8)), scale, scale);
      ctx.fillRect(Math.round(originX + 14.5 * scale), Math.round(originY + 7 * scale - (((tm + 400) / 90) % 8)), scale, scale);
    }

    if (mood === 'chat' && !seated) {
      const cx = Math.round(originX + (flipX ? -3.5 : 14) * scale);
      const cy = Math.round(originY + 1.5 * scale + Math.sin(tm / 280) * scale * 0.5);
      ctx.fillStyle = '#334155';
      ctx.fillRect(cx - 1, cy - 1, scale * 5 + 2, scale * 3 + 2);
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(cx, cy, scale * 5, scale * 3);
      const dotOn = Math.floor(tm / 260) % 3;
      for (let i = 0; i < 3; i++) {
        ctx.fillStyle = i === dotOn ? '#2563EB' : '#94A3B8';
        ctx.fillRect(cx + Math.round((0.8 + i * 1.4) * scale), cy + scale, scale, scale);
      }
    }

    if (mood === 'read' && !seated) {
      const bx = Math.round(originX + 4 * scale);
      const by = Math.round(originY + 11.4 * scale);
      ctx.fillStyle = '#78350F';
      ctx.fillRect(bx - 1, by - 1, scale * 8 + 2, scale * 3.4 + 2);
      ctx.fillStyle = '#FEF3C7';
      ctx.fillRect(bx, by, scale * 3.8, scale * 3);
      ctx.fillRect(bx + scale * 4.2, by, scale * 3.8, scale * 3);
      ctx.fillStyle = '#475569';
      ctx.fillRect(bx + scale, by + scale, scale * 2, Math.max(1, scale * 0.6));
      ctx.fillRect(bx + scale * 5, by + scale, scale * 2, Math.max(1, scale * 0.6));
    }

    if (mood === 'relax' && !seated) {
      const drift = (tm / 75) % 10;
      ctx.fillStyle = Math.floor(tm / 900) % 2 ? '#86EFAC' : '#FDE047';
      ctx.fillRect(Math.round(originX + (flipX ? 1 : 14) * scale), Math.round(originY + 6 * scale - drift * 0.6), scale, scale);
    }

    if (mood === 'petwatch' && !seated) {
      if (Math.floor(tm / 1600) % 2 === 0) {
        const lift = ((tm % 1600) / 1600) * 5 * scale;
        const hx = Math.round(originX + (flipX ? 1 : 13) * scale);
        const hy = Math.round(originY + 2 * scale - lift);
        ctx.fillStyle = '#FB7185';
        ctx.fillRect(hx, hy, scale, scale);
        ctx.fillRect(hx + scale * 2, hy, scale, scale);
        ctx.fillRect(hx + scale * 0.5, hy + scale * 0.8, scale * 2, scale);
        ctx.fillRect(hx + scale, hy + scale * 1.6, scale, scale);
      }
    }

    if (mood === 'brainstorm' && !seated) {
      const glow = Math.floor(tm / 420) % 2 === 0;
      const lx = Math.round(originX + 13 * scale);
      const ly = Math.round(originY + 0.5 * scale);
      ctx.fillStyle = '#92400E';
      ctx.fillRect(lx - 1, ly - 1, scale * 3 + 2, scale * 3 + 2);
      ctx.fillStyle = glow ? '#FEF08A' : '#FACC15';
      ctx.fillRect(lx, ly, scale * 3, scale * 2.4);
      ctx.fillStyle = '#94A3B8';
      ctx.fillRect(lx + scale * 0.6, ly + scale * 2.4, scale * 1.8, scale * 0.8);
    }

    if (mood === 'tinker' && !seated) {
      const sp = Math.floor(tm / 220) % 3;
      const tx = Math.round(originX + (flipX ? 0 : 14.5) * scale);
      const ty = Math.round(originY + (10 - sp) * scale);
      ctx.fillStyle = sp === 1 ? '#38BDF8' : '#F59E0B';
      ctx.fillRect(tx, ty, scale, scale);
      ctx.fillRect(tx + (flipX ? scale : -scale), ty + scale, scale, scale);
    }

    if (mood === 'nap' && !seated) {
      const zLift = ((tm % 1800) / 1800) * 6 * scale;
      ctx.fillStyle = '#94A3B8';
      ctx.font = `bold ${Math.max(8, Math.round(4.5 * scale))}px monospace`;
      ctx.textAlign = 'center';
      ctx.fillText(Math.floor(tm / 900) % 2 ? 'Z' : 'z', Math.round(originX + 14.5 * scale), Math.round(originY + 3 * scale - zLift));
    }

    if (mood === 'blocked') {
      const dropY = originY + (3 + (Math.floor(t / 280) % 2)) * scale;
      const dropX = originX + (flipX ? 1.5 : 13) * scale;
      ctx.fillStyle = '#38BDF8';
      ctx.fillRect(dropX, dropY, scale, scale * 2);
      ctx.fillStyle = '#E0F2FE';
      ctx.fillRect(dropX, dropY, scale, scale);
    }

    if (mood === 'done') {
      const bx = Math.round(originX + (seated ? 11.5 : 12) * scale);
      const by = Math.round(originY - 3 * scale + Math.sin(tm / 340) * scale * 0.6);
      ctx.fillStyle = '#065F46';
      ctx.fillRect(bx - 1, by - 1, scale * 5 + 2, scale * 5 + 2);
      ctx.fillStyle = '#10B981';
      ctx.fillRect(bx, by, scale * 5, scale * 5);
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(bx + scale, by + scale * 2.5, scale, scale);
      ctx.fillRect(bx + scale * 2, by + scale * 3.5, scale, scale);
      ctx.fillRect(bx + scale * 3, by + scale * 2, scale, scale);
      ctx.fillRect(bx + scale * 3.5, by + scale, scale, scale);
    }
  }

  function drawTypingHands(ctx, cx, deskY, mood, t) {
    if (mood === 'done') {
      ctx.save();
      ctx.fillStyle = OUTLINE;
      ctx.fillRect(cx - 10, deskY - 1, 6, 5);
      ctx.fillRect(cx + 4, deskY - 1, 6, 5);
      ctx.fillStyle = '#FFDBAC';
      ctx.fillRect(cx - 9, deskY, 4, 3);
      ctx.fillRect(cx + 5, deskY, 4, 3);
      ctx.fillStyle = '#059669';
      ctx.fillRect(cx + 12, deskY - 3, 7, 7);
      ctx.fillStyle = '#ECFDF5';
      ctx.fillRect(cx + 13, deskY - 2, 5, 5);
      ctx.fillStyle = '#10B981';
      ctx.fillRect(cx + 14, deskY, 1.5, 1.5);
      ctx.fillRect(cx + 15.5, deskY + 1, 1.5, 1.5);
      ctx.fillRect(cx + 16.5, deskY - 1, 1.5, 1.5);
      ctx.restore();
      return;
    }
    if (mood !== 'running' && mood !== 'waiting') return;
    const step = Math.floor(t / 130) % 2;
    const ly = mood === 'running' ? (step ? deskY - 2 : deskY + 1) : deskY;
    const ry = mood === 'running' ? (step ? deskY + 1 : deskY - 2) : deskY;
    ctx.save();
    ctx.fillStyle = OUTLINE;
    ctx.fillRect(cx - 10, ly - 1, 6, 5);
    ctx.fillRect(cx + 4, ry - 1, 6, 5);
    ctx.fillStyle = '#FFDBAC';
    ctx.fillRect(cx - 9, ly, 4, 3);
    ctx.fillRect(cx + 5, ry, 4, 3);
    if (mood === 'running') {
      const sparkOn = Math.floor(t / 180) % 3;
      ctx.fillStyle = sparkOn === 0 ? '#60A5FA' : sparkOn === 1 ? '#34D399' : '#FBBF24';
      ctx.fillRect(cx - 4 + sparkOn * 4, deskY - 4 - step * 2, 2, 2);
    }
    ctx.restore();
  }

  // ---- 16x14 Cute Multi-Frame Pixel Pets ----
  const PET_MATRICES = {
    'orange-cat': {
      palette: { O: OUTLINE, M: '#F97316', D: '#C2410C', L: '#FED7AA', P: '#FDA4AF', E: '#1E1B2E', W: '#FFFFFF' },
      walk0: [
        '................',
        '................',
        '.........OO..OO.',
        '........OMPOOPMO',
        '........OMMMMMMO',
        '.OO.....OMEMMEMO',
        'OMMO....OLLMLLLO',
        '.OMMO.OOMMMMMMO.',
        '..OMMMMMDMMDMDO.',
        '..OMMMMMMMMMMMO.',
        '...OMMOOOOOMMO..',
        '...OMO.....OMO..',
        '...OO.......OO..',
        '................',
      ],
      walk1: [
        '................',
        '................',
        '.........OO..OO.',
        '........OMPOOPMO',
        '........OMMMMMMO',
        '..OO....OMEMMEMO',
        '.OMMO...OLLMLLLO',
        '..OMMOOOMMMMMMO.',
        '..OMMMMMDMMDMDO.',
        '..OMMMMMMMMMMMO.',
        '...OMMOOOOOMMO..',
        '....OMO...OMO...',
        '....OO.....OO...',
        '................',
      ],
      nap: [
        '................',
        '................',
        '................',
        '................',
        '......OO..OO....',
        '.....OMPOOPMO...',
        '....OMMMMMMMMO..',
        '...OMDMMOMMEMO..',
        '..OMMMMMDMMMMMO.',
        '..OMLMMMDMMLMMO.',
        '..OMMMMMMMMMMMO.',
        '...OOOOOOOOOOO..',
        '................',
        '................',
      ],
    },
    'calico-cat': {
      palette: { O: OUTLINE, M: '#FFF7ED', D: '#1E293B', A: '#EA580C', L: '#FFEDD5', P: '#FDA4AF', E: '#1E1B2E' },
      walk0: [
        '................',
        '................',
        '.........OO..OO.',
        '........ODPOOPAO',
        '........ODDMMAAO',
        '.OO.....OMEMMEMO',
        'ODMO....OLMLLMLO',
        '.OMMO.OOMMMMMMO.',
        '..OMMMDDMMMAAAO.',
        '..OMMMMMMMMMMMO.',
        '...OMMOOOOOMMO..',
        '...OMO.....OMO..',
        '...OO.......OO..',
        '................',
      ],
      walk1: [
        '................',
        '................',
        '.........OO..OO.',
        '........ODPOOPAO',
        '........ODDMMAAO',
        '..OO....OMEMMEMO',
        '.ODMO...OLMLLMLO',
        '..OMMOOOMMMMMMO.',
        '..OMMMDDMMMAAAO.',
        '..OMMMMMMMMMMMO.',
        '...OMMOOOOOMMO..',
        '....OMO...OMO...',
        '....OO.....OO...',
        '................',
      ],
      nap: [
        '................',
        '................',
        '................',
        '................',
        '......OO..OO....',
        '.....ODPOOPAO...',
        '....ODDMMAAAMO..',
        '...OMMMMOMMEMO..',
        '..OMMMDDMAAAAMO.',
        '..OMMMMMMMMMMMO.',
        '..OMMMMMMMMMMMO.',
        '...OOOOOOOOOOO..',
        '................',
        '................',
      ],
    },
    shiba: {
      palette: { O: OUTLINE, M: '#D97706', D: '#B45309', W: '#FEF3C7', P: '#EF4444', E: '#1E1B2E' },
      walk0: [
        '................',
        '................',
        '.........OO..OO.',
        '........OMWOOWMO',
        '........OMMMMMMO',
        '..OO....OMEMMEMO',
        '.OMWO...OWWEWWWO',
        '..OMWOOOMWMWWWMO',
        '..OMMMMMMMWWWWO.',
        '..OMMMMMMMMMMMO.',
        '...OWWOOOOOWWO..',
        '...OWO.....OWO..',
        '...OO.......OO..',
        '................',
      ],
      walk1: [
        '................',
        '................',
        '.........OO..OO.',
        '........OMWOOWMO',
        '........OMMMMMMO',
        '...OO...OMEMMEMO',
        '..OMWO..OWWEWWWO',
        '..OMWOOOMWMWWWMO',
        '..OMMMMMMMWWWWO.',
        '..OMMMMMMMMMMMO.',
        '...OWWOOOOOWWO..',
        '....OWO...OWO...',
        '....OO.....OO...',
        '................',
      ],
      nap: [
        '................',
        '................',
        '................',
        '................',
        '......OO..OO....',
        '.....OMWOOWMO...',
        '....OMMMMMMMMO..',
        '...OMMMMOMMEMO..',
        '..OMWMWWWWWWWWO.',
        '..OMMMMMMMMMMMO.',
        '..OWWWWWWWWWMMO.',
        '...OOOOOOOOOOO..',
        '................',
        '................',
      ],
    },
    'robot-dog': {
      palette: { O: OUTLINE, M: '#94A3B8', D: '#475569', W: '#E2E8F0', G: '#38BDF8', A: '#F59E0B' },
      walk0: [
        '................',
        '...........O....',
        '..........OGO...',
        '........OOOOOO..',
        '.......OMMMMMMO.',
        '..OO...ODGGDGGO.',
        '.OGMO..OMMMMMMO.',
        '..OMMOOOMWWWWWMO',
        '..OMMMMMMMMMMMO.',
        '..ODDDDDDDDDDDO.',
        '...ODO.....ODO..',
        '...ODO.....ODO..',
        '...OO.......OO..',
        '................',
      ],
      walk1: [
        '................',
        '...........O....',
        '..........OGO...',
        '........OOOOOO..',
        '.......OMMMMMMO.',
        '...OO..ODGGDGGO.',
        '..OGMO.OMMMMMMO.',
        '..OMMOOOMWWWWWMO',
        '..OMMMMMMMMMMMO.',
        '..ODDDDDDDDDDDO.',
        '...ODO.....ODO..',
        '....ODO...ODO...',
        '....OO.....OO...',
        '................',
      ],
      nap: [
        '................',
        '................',
        '................',
        '.......O........',
        '......OGO.......',
        '.....OOOOOOOO...',
        '....OMMMMMMMMO..',
        '...OMMMMDGGDGO..',
        '..OMWWWWWWWWMMO.',
        '..ODDDDDDDDDDDO.',
        '..OMMMMMMMMMMMO.',
        '...OOOOOOOOOOO..',
        '................',
        '................',
      ],
    },
  };

  function drawPet(ctx, opts) {
    const kind = opts.kind || 'orange-cat';
    if (kind === 'none') return;
    const spec = PET_MATRICES[kind] || PET_MATRICES['orange-cat'];
    const scale = opts.scale || 2;
    const t = opts.t || 0;
    const state = opts.state || (opts.napping ? 'sleep' : 'walk');
    const happy = Boolean(opts.happy);
    const flipX = Boolean(opts.dir === -1);
    const step = state === 'walk'
      ? (Math.floor(t / 200) % 2)
      : state === 'play'
        ? (Math.floor(t / 180) % 2)
        : state === 'sit'
          ? ((t % 2600) > 2350 ? 1 : 0)
          : 0;
    const rows = state === 'sleep' ? spec.nap : (step ? spec.walk1 : spec.walk0);
    const hopY = (state === 'play' || happy)
      ? -Math.round(Math.abs(Math.sin(t / 170)) * 2.2 * scale)
      : state === 'sleep'
        ? (Math.sin(t / 900) > 0.35 ? -Math.round(0.5 * scale) : 0)
        : 0;
    const ox = opts.x - (16 * scale) / 2;
    const oy = opts.y - (13 * scale) / 2 + hopY;

    ctx.save();
    ctx.fillStyle = 'rgba(15, 23, 42, 0.18)';
    ctx.beginPath();
    ctx.ellipse(opts.x, opts.y + 6 * scale, 6 * scale, 1.8 * scale, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    drawMatrix(ctx, rows, spec.palette, ox, oy, scale, flipX);

    if (happy || state === 'play') {
      const lift = ((t % 1200) / 1200) * 5 * scale;
      const fx = Math.round(opts.x + (flipX ? -4 : 3) * scale);
      const fy = Math.round(oy + scale - lift);
      if (happy) {
        ctx.fillStyle = '#FB7185';
        ctx.fillRect(fx, fy, scale, scale);
        ctx.fillRect(fx + scale * 2, fy, scale, scale);
        ctx.fillRect(fx + scale * 0.5, fy + scale * 0.8, scale * 2, scale);
        ctx.fillRect(fx + scale, fy + scale * 1.6, scale, scale);
      } else {
        ctx.fillStyle = '#FACC15';
        ctx.fillRect(fx, fy, scale, scale);
      }
    }
  }

  global.PixelSprites = {
    shadeHex,
    drawMatrix,
    drawAgent,
    drawTypingHands,
    drawPet,
    AGENT_ACTIONS,
    TEAM_VARIANTS,
    getVariantSpec,
    _matrices: { HEAD_SHAPES, BODIES, ACCESSORY_MATRICES, PET_MATRICES, resolveHeadRows },
  };
})(window);
