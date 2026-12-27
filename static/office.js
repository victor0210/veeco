'use strict';
function officeUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }
function officeUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }

/* ============================================================================
   Apliot Pixel Office & Shared Station Engine (static/office.js)
   - Hot-desking shared workstations (default 6, DIY 2..9) decoupled from engines
   - Multi-instance concurrent task employees (e.g. Codex #1, Codex #2, DeepSeek #1)
   - Full live telemetry from /api/state (never fabricates tasks or offline agents)
   - Strict CSP compliance: zero inline style="..." attributes
   ============================================================================ */

const OFFICE_W = 960;
const OFFICE_H = 520;
const OFFICE_FRAME_TOP = -316;
const OFFICE_FRAME_H = 936;
const OFFICE_FRAME_CENTER_Y = OFFICE_FRAME_TOP + OFFICE_FRAME_H / 2;
const GRID_COLS = 24;
const GRID_ROWS = 13;
const CELL = 40;

const ENGINE_PROFILES = ['codex', 'claude', 'deepseek', 'antigravity', 'grokbot', 'local'];

const OFFICE_THEMES = {
  'warm-oak': {
    name: '暖木工作室',
    tag: '日常推荐',
    floor: 'oak',
    wall: 'cream',
    deskTop: '#D99B58',
    deskFront: '#8F5B2D',
    deskTrim: '#5C3819',
    plinthBg: 'rgba(255, 251, 245, 0.94)',
    plinthBorder: '#D6C7B2',
    plinthText: '#1E293B',
    plinthSub: '#64748B',
    rackFill: '#293548',
    atc: false,
  },
  'midnight-lab': {
    name: '深夜极客屋',
    tag: '深色护眼',
    floor: 'checker',
    wall: 'slate',
    deskTop: '#334155',
    deskFront: '#1E293B',
    deskTrim: '#0F172A',
    plinthBg: 'rgba(15, 23, 42, 0.92)',
    plinthBorder: '#334155',
    plinthText: '#F8FAFC',
    plinthSub: '#94A3B8',
    rackFill: '#0F172A',
    atc: false,
  },
  'sunlit-loft': {
    name: '阳光绿植阁楼',
    tag: '通透明亮',
    floor: 'terrazzo',
    wall: 'brick',
    deskTop: '#E7C9A9',
    deskFront: '#A47148',
    deskTrim: '#6F4E37',
    plinthBg: 'rgba(255, 255, 255, 0.95)',
    plinthBorder: '#CBD5E1',
    plinthText: '#0F172A',
    plinthSub: '#475569',
    rackFill: '#334155',
    atc: false,
  },
  'atc-deck': {
    name: '航空调度塔台',
    tag: '塔台雷达',
    floor: 'checker',
    wall: 'navy',
    deskTop: '#16243D',
    deskFront: '#0F1A2E',
    deskTrim: '#1E3A5F',
    plinthBg: 'rgba(10, 18, 34, 0.94)',
    plinthBorder: '#1E3A5F',
    plinthText: '#E2E8F0',
    plinthSub: '#93C5FD',
    rackFill: '#091120',
    atc: true,
  },
};

const FLOOR_NAMES = {
  oak: '暖橡木地板',
  checker: '间隔瓷砖',
  terrazzo: '北欧水磨石',
  'tech-grid': '科技微网格',
};

const WALL_NAMES = {
  cream: '奶油灰泥墙',
  slate: '深岩护墙板',
  brick: 'LOFT 浅砖墙',
  navy: '塔台深蓝舱壁',
};

const LIGHTING_NAMES = {
  auto: '跟随系统时间',
  day: '正午日光',
  sunset: '傍晚余晖',
  night: '深夜灯光',
};

const PET_CATALOG = {
  'orange-cat': '小橘猫',
  'calico-cat': '三花猫',
  shiba: '小柴犬',
  'robot-dog': '机械小狗',
  none: '不放宠物',
};

const ACCESSORY_NAMES = {
  headset: '降噪耳机',
  visor: '光学护目镜',
  antenna: '信号天线',
  glasses: '黑框眼镜',
  cap: '棒球鸭舌帽',
  crown: '金牌皇冠',
  none: '无配饰',
};

const SHIRT_PALETTE = [
  '#2563EB', '#0891B2', '#D97706', '#7C3AED',
  '#059669', '#E11D48', '#EA580C', '#475569',
];

const OFFICE_DECOR_CATALOG = {
  'plant-monstera': { label: '龟背竹绿植', zone: 'floor' },
  'plant-cactus': { label: '仙人掌盆栽', zone: 'floor' },
  'floor-lamp': { label: '暖光落地灯', zone: 'floor' },
  'bookshelf-mini': { label: '矮柜书架', zone: 'floor' },
  'coffee-table': { label: '原木矮桌', zone: 'floor' },
  beanbag: { label: '懒人沙发', zone: 'floor' },
  arcade: { label: '复古街机', zone: 'floor' },
  'whiteboard-mini': { label: '灵感白板', zone: 'floor' },
  'cat-bed': { label: '软垫宠物窝', zone: 'floor' },
  'neon-sign': { label: '墙面霓虹灯', zone: 'wall' },
  'water-cooler': { label: '直饮水机', zone: 'floor' },
  'trophy-stand': { label: '成果奖杯架', zone: 'floor' },
  'rug-warm': { label: '暖米编织毯', zone: 'rug' },
  'rug-blue': { label: '海蓝地垫', zone: 'rug' },
};

const OFFICE_ZONE_SLOTS = {
  west: { id: 'west', name: '西翼分区', defaultLabel: '街角咖啡厅', defaultKind: 'cafe', focusX: -160, focusY: 260 },
  east: { id: 'east', name: '东翼分区', defaultLabel: '活力健身房', defaultKind: 'gym', focusX: 1120, focusY: 260 },
  south: { id: 'south', name: '南侧分区', defaultLabel: '南侧花园草坪', defaultKind: 'garden', focusX: 480, focusY: 620 },
};

const OFFICE_ZONE_KINDS = {
  garden: '花园草坪',
  cafe: '精品咖啡厅',
  gym: '活力健身房',
  lounge: '休闲展厅',
  meeting: '协作会议室',
  lab: '研发实验区',
  archive: '资料档案室',
};

const DEFAULT_OFFICE_LAYOUT = {
  schema: 2,
  version: 0,
  theme: 'warm-oak',
  floor: 'oak',
  wall: 'cream',
  lighting: 'auto',
  skin_id: '',
  skin_palette: null,
  custom_elements: [],
  zones: [
    { id: 'west', label: '街角咖啡厅', kind: 'cafe' },
    { id: 'east', label: '活力健身房', kind: 'gym' },
    { id: 'south', label: '南侧花园草坪', kind: 'garden' },
  ],
  board_open: false,
  pet: { enabled: true, kind: 'orange-cat', name: '团子' },
  ceo: { alias: 'CEO', shirt: '#1E293B', accessory: 'crown', style_idx: 0, action: 'auto' },
  stations: [
    { id: 'ws-1', label: '工位 A1', gx: 6, gy: 2 },
    { id: 'ws-2', label: '工位 A2', gx: 12, gy: 2 },
    { id: 'ws-3', label: '工位 A3', gx: 18, gy: 2 },
    { id: 'ws-4', label: '工位 B1', gx: 6, gy: 8 },
    { id: 'ws-5', label: '工位 B2', gx: 12, gy: 8 },
    { id: 'ws-6', label: '工位 B3', gx: 18, gy: 8 },
  ],
  profiles: {
    codex: { alias: 'Codex', shirt: '#2563EB', accessory: 'headset', style_idx: 0, action: 'auto' },
    claude: { alias: 'Claude Code', shirt: '#D97757', accessory: 'glasses', style_idx: 0, action: 'auto' },
    deepseek: { alias: 'DeepSeek', shirt: '#0891B2', accessory: 'glasses', style_idx: 0, action: 'auto' },
    antigravity: { alias: 'Antigravity', shirt: '#D97706', accessory: 'visor', style_idx: 0, action: 'auto' },
    grokbot: { alias: 'Grok Bot', shirt: '#7C3AED', accessory: 'antenna', style_idx: 0, action: 'auto' },
    local: { alias: 'Local 本机', shirt: '#059669', accessory: 'cap', style_idx: 0, action: 'auto' },
  },
  decor: [
    { id: 'd-plant-1', kind: 'plant-monstera', gx: 22, gy: 2 },
    { id: 'd-book-1', kind: 'bookshelf-mini', gx: 10, gy: 2 },
    { id: 'd-lamp-1', kind: 'floor-lamp', gx: 16, gy: 2 },
    { id: 'd-bed-1', kind: 'cat-bed', gx: 6, gy: 11 },
    { id: 'd-neon-1', kind: 'neon-sign', gx: 11, gy: 1 },
  ],
};

const LOUNGE_SLOTS = [
  { x: 42, y: 170 },
  { x: 80, y: 170 },
  { x: 148, y: 134 },
  { x: 158, y: 176 },
  { x: 112, y: 134 },
];

const OFFICE_AGENT_ROLES = {
  ceo: '收集整理 / 决策拍板与任务下发',
  codex: '研发 / 报告与代码交付',
  claude: 'Claude Code CLI 研发与审查',
  deepseek: '直连推理 / 方案起草与验收',
  antigravity: '设计 / 浏览器与体验审核',
  grokbot: '资料调研与云端异步例程',
  local: '原文逐字校验与归档',
};

const STATUS_SEVERITY = {
  blocked: 0,
  publishing: 1,
  remote: 2,
  running: 3,
  waiting: 4,
  queued: 5,
  paused: 6,
};

const OFFICE_SEAT_STORAGE_KEY = 'apliot.officeSeats.v1';

function loadOfficeSeatMap() {
  try {
    const raw = localStorage.getItem(OFFICE_SEAT_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

function saveOfficeSeatMap() {
  try {
    localStorage.setItem(OFFICE_SEAT_STORAGE_KEY, JSON.stringify(officeState.seatMap || {}));
  } catch {}
}

const officeState = {
  stationPage: 0,
  selected: null, // { kind: 'ceo'|'candidate'|'task'|'done'|'station'|'rack', id }
  resultTab: 'summary', // 'summary'|'full'|'audit'
  theaterOpen: false,
  theaterTab: 'result', // 'result'|'trace'
  fullStage: false,
  wasNativeFs: false,
  drawerCollapsed: true,
  floatDrawerOpen: false,
  omniFocused: false,
  omniDraft: '',
  omniEnv: 'local',
  omniAgent: 'auto',
  omniParams: { model: '', effort: '', speed: '', context_window: '' },
  omniFlow: 'brief',
  omniMode: 'turbo',
  omniLine: null,
  omniAttachments: [],
  omniUploading: false,
  omniBusy: false,
  omniCollapsed: false,
  omniDraftKey: globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID() : '',
  ceoDraftKey: globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID() : '',
  ceoTab: 'dispatch', // 'dispatch' | 'channels' | 'goals'
  feishuAuth: null,
  feishuAuthCheckedAt: 0,
  feishuTestBusy: false,
  feishuFeedback: null,
  feishuPendingOAuth: null,
  feishuAppOpen: false,
  ceoChannelPlan: null,
  ceoChannelDraft: '',
  ceoChannelBusy: false,
  taskDetail: null,
  taskDetailLoading: '',
  seatMap: loadOfficeSeatMap(),
  preferredSlotIdx: null,
  briefingTaskId: '',
  briefingAnimateIn: false,
  briefingClosing: false,
  briefingDimAlpha: 0,
  briefingAttachments: [],
  briefingUploading: false,
  briefingReplyDraft: '',
  briefingReplyMode: 'turbo',
  returningAgents: [],
  idleRoster: [],
  diyMode: false,
  diyTab: 'style', // 'style'|'elements'|'decor'|'stations'|'profiles'|'blueprint'
  diyScope: null,
  diyDraft: null,
  diyUndoStack: [],
  diyRedoStack: [],
  diyDrag: null,
  diyPulse: null,
  diyForkedFrom: '',
  previewSkin: null,
  previewSkinMode: 'visual',
  publishDraft: null,
  diyActiveTool: 'plant-monstera',
  diyMoveStation: '',
  diyEditStation: 'ws-1',
  diyEditProfile: 'codex',
  diySelectedDecorId: '',
  diyBusy: false,
  hoverCell: null,
  hoverRegion: null,
  hoverKey: '',
  hoverSince: 0,
  hitRegions: [],
  camera: { cssW: OFFICE_W, cssH: OFFICE_H, baseScale: 1, baseOffsetX: 0, baseOffsetY: 0, coreCenterBaseX: OFFICE_W / 2, coreCenterBaseY: OFFICE_H / 2, zoom: 1, scale: 1, offsetX: 0, offsetY: 0, minX: 0, maxX: OFFICE_W, minY: 0, maxY: OFFICE_H },
  viewport: {
    zoom: 1,
    panX: 0,
    panY: 0,
    targetZoom: 1,
    targetPanX: 0,
    targetPanY: 0,
    dragging: false,
    dragMoved: false,
    dragStartX: 0,
    dragStartY: 0,
    dragOrigPanX: 0,
    dragOrigPanY: 0,
    spaceDown: false,
    suppressClickUntil: 0,
    activePointers: new Map(),
    pinchStartDist: 0,
    pinchStartZoom: 1,
  },
  observer: null,
  rafId: 0,
  taskAgents: {}, // taskId -> { x, y, dir }
  pet: {
    x: 260, y: 458, tx: 260, ty: 458, dir: 1, facing: 1,
    state: 'sleep', spotId: 'pet-bed', zoneId: 'main', zoneLabel: '软垫宠物窝',
    moving: false, nextSwitchAt: 0, happyUntil: 0, initialized: false,
  },
  steamParticles: Array.from({ length: 8 }, (_, i) => ({
    x: 44 + (i % 4) * 9,
    y: 108 - i * 4,
    phase: i * 0.85,
  })),
};

function isFloatInspector() {
  if (officeState.diyMode) return false;
  if (officeState.fullStage) return true;
  return Boolean(officeState.drawerCollapsed);
}

function toggleOfficeFullscreen(force = null) {
  officeState.fullStage = force === null ? !officeState.fullStage : Boolean(force);
  officeState.floatDrawerOpen = officeState.fullStage && officeState.diyMode ? false : Boolean(officeState.fullStage && officeState.floatDrawerOpen);
  if (!officeState.fullStage && document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
  render();
}

function layoutThemeIsDark(pal) {
  if (pal && pal.isDark !== undefined) return Boolean(pal.isDark);
  return pal.plinthText === '#F8FAFC' || pal.plinthText === '#E2E8F0';
}

function cloneObj(v) {
  return JSON.parse(JSON.stringify(v));
}

function officeScope() {
  return line || 'all';
}

function ownScopeLayoutMeta() {
  const scope = officeScope();
  const map = data?.office_layouts || {};
  return map[scope] || null;
}

function normalizeLayoutShape(raw) {
  const out = cloneObj(DEFAULT_OFFICE_LAYOUT);
  if (!raw || typeof raw !== 'object') return out;
  for (const k of ['theme', 'floor', 'wall', 'lighting', 'version', 'board_open', 'skin_id']) {
    if (raw[k] !== undefined) out[k] = raw[k];
  }
  if (raw.skin_palette && typeof raw.skin_palette === 'object') out.skin_palette = cloneObj(raw.skin_palette);
  if (Array.isArray(raw.custom_elements)) out.custom_elements = cloneObj(raw.custom_elements);
  if ('zones' in raw && Array.isArray(raw.zones)) {
    const seenZ = new Set();
    out.zones = raw.zones.filter(z => z && OFFICE_ZONE_SLOTS[z.id] && !seenZ.has(z.id) && seenZ.add(z.id)).map(z => ({
      id: z.id,
      label: String(z.label || OFFICE_ZONE_SLOTS[z.id].defaultLabel).slice(0, 16),
      kind: OFFICE_ZONE_KINDS[z.kind] ? z.kind : OFFICE_ZONE_SLOTS[z.id].defaultKind,
    }));
  }
  if (raw.pet && typeof raw.pet === 'object') out.pet = { ...out.pet, ...raw.pet };
  if (raw.ceo && typeof raw.ceo === 'object') out.ceo = { ...out.ceo, ...raw.ceo };
  if (Array.isArray(raw.stations) && raw.stations.length >= 2) {
    out.stations = raw.stations.map(s => ({ ...s }));
  }
  const srcProf = raw.profiles || raw.desks;
  if (srcProf && typeof srcProf === 'object') {
    for (const id of ENGINE_PROFILES) {
      if (srcProf[id]) out.profiles[id] = { ...out.profiles[id], ...srcProf[id] };
    }
  }
  if (Array.isArray(raw.decor)) out.decor = raw.decor.map(d => ({ ...d }));
  return out;
}

function savedOfficeLayout() {
  const scope = officeScope();
  const map = data?.office_layouts || {};
  const own = map[scope];
  if (scope !== 'all' && own && own.version > 0) return normalizeLayoutShape(own);
  if (map.all) return normalizeLayoutShape(map.all);
  return normalizeLayoutShape(DEFAULT_OFFICE_LAYOUT);
}

function currentSavePreviousVersion() {
  const own = ownScopeLayoutMeta();
  return own ? Number(own.version || 0) : 0;
}

function activeOfficeLayout() {
  if (officeState.diyMode && officeState.diyDraft) return officeState.diyDraft;
  const saved = savedOfficeLayout();
  if (officeState.previewSkin && typeof buildPreviewLayout === 'function') {
    return buildPreviewLayout(saved, officeState.previewSkin, officeState.previewSkinMode || 'visual');
  }
  return saved;
}

function resetOfficeDraftOnOrgSwitch() {
  if (officeState.diyMode) {
    officeState.diyMode = false;
    officeState.diyDraft = null;
    officeState.diyMoveStation = '';
    officeState.diySelectedDecorId = '';
  }
  officeState.selected = null;
  officeState.theaterOpen = false;
  officeState.floatDrawerOpen = false;
  officeState.omniAttachments = [];
  officeState.omniLine = null;
  if (typeof resolveDefaultExecForLine === 'function') {
    const defExec = resolveDefaultExecForLine(line || '');
    if (defExec && defExec.agent) {
      officeState.omniAgent = defExec.agent;
      officeState.omniParams = { ...(defExec.params || {}) };
    }
  }
  officeState.omniDraftKey = globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID() : '';
  officeState.taskDetail = null;
  officeState.stationPage = 0;
  officeState.preferredSlotIdx = null;
  officeState.briefingTaskId = '';
  officeState.briefingClosing = false;
  officeState.briefingDimAlpha = 0;
  officeState.briefingAttachments = [];
  officeState.briefingUploading = false;
  officeState.briefingReplyDraft = '';
  officeState.returningAgents = [];
}

function defaultOfficeCriteria(flow) {
  if (flow === 'quick') return '';
  if (flow === 'archive') return '内容与原始输入完全一致';
  if (flow === 'build') return '附真实构建验证与改动说明';
  return '核心结论直观清晰，注明依据与待验证事项';
}

function selectedOmniLine() {
  const raw = (officeState.omniLine !== null && officeState.omniLine !== undefined)
    ? String(officeState.omniLine)
    : String(line || '');
  if (!raw) return '';
  return (data?.lines || []).some(l => l.id === raw) ? raw : '';
}

function activeOmniLine() {
  return selectedOmniLine() || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal');
}

function officeScopeLineLabel() {
  if (!line) return '全部项目';
  return lineName(line);
}

function renderOfficeAttachments(list) {
  if (!Array.isArray(list) || !list.length) return '';
  return `<div class="office-att-strip">${list.map(a => {
    const aUrl = typeof peerAssetUrl === 'function' ? peerAssetUrl(a.url) : a.url;
    const pUrl = a.poster_url ? (typeof peerAssetUrl === 'function' ? peerAssetUrl(a.poster_url) : a.poster_url) : '';
    const isVid = typeof isVideoAttachment === 'function'
      ? isVideoAttachment(a)
      : String(a?.mime || '').toLowerCase().startsWith('video/');
    if (isVid) {
      const dur = typeof formatVideoDuration === 'function' ? formatVideoDuration(a.duration) : '';
      const thumb = pUrl
        ? `<img class="office-att-thumb" src="${esc(pUrl)}" alt="${esc(a.filename || '视频附件')}">`
        : `<span class="office-att-vid-ico">${ICONS.video}</span>`;
      return `<button type="button" class="office-att-link is-video" data-cmd="vidpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename || '视频附件')}" data-poster="${esc(pUrl)}" title="点击播放视频">
        ${thumb}
        <span>${esc(a.filename || '视频')}${dur ? ` (${esc(dur)})` : ''}</span>
      </button>`;
    }
    const isImg = typeof isImageAttachment === 'function'
      ? isImageAttachment(a)
      : String(a?.mime || '').toLowerCase().startsWith('image/');
    if (isImg) {
      return withImageCopy(`<button type="button" class="office-att-link" data-cmd="imgpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename || '图片附件')}" title="${officeUiText('点击查看大图')}">
        <img class="office-att-thumb" src="${esc(aUrl)}" alt="${esc(a.filename || '图片附件')}">
        <span>${esc(a.filename || '图片')}</span>
      </button>`);
    }
    const sz = typeof formatAttSize === 'function' ? formatAttSize(a.size) : '';
    return `<a class="office-att-link is-file" href="${esc(aUrl)}" download="${esc(a.filename || 'file')}" title="${esc(a.filename || '文件附件')}${sz ? ` (${sz})` : ''}">
      ${ICONS.fileText}
      <span>${esc(a.filename || '文件')}</span>
    </a>`;
  }).join('')}</div>`;
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsDataURL(file);
  });
}

async function uploadOfficeImageFiles(fileList, target = 'omni', explicitLine = '') {
  const isAllowed = typeof isSupportedComposerFile === 'function'
    ? isSupportedComposerFile
    : (typeof isLikelyImageFile === 'function'
      ? isLikelyImageFile
      : (f => Boolean(f && (!f.type || f.type.startsWith('image/')))));
  const files = Array.from(fileList || []).filter(isAllowed);
  if (!files.length) {
    if (fileList && fileList.length) toast('仅支持常见图片、视频（MP4/MOV/WEBM）、PDF、Markdown、表格与代码文件');
    return;
  }
  const isBrief = target === 'briefing';
  const briefTid = isBrief ? String(officeState.briefingTaskId || '') : '';
  const briefBucket = (isBrief && briefTid && typeof getComposerAttBucket === 'function') ? getComposerAttBucket('briefing', briefTid) : null;
  const curAtts = isBrief ? (briefBucket ? (briefBucket.items || []) : (officeState.briefingAttachments || [])) : (officeState.omniAttachments || []);
  const maxAtts = typeof CHAT_MAX_ATTACHMENTS === 'number' ? CHAT_MAX_ATTACHMENTS : 12;
  const slotsLeft = maxAtts - curAtts.length;
  if (slotsLeft <= 0) {
    toast(`单个指令最多附带 ${maxAtts} 个文件/图片`);
    return;
  }
  const targetLine = explicitLine || activeOmniLine();
  if (isBrief) officeState.briefingUploading = true;
  else officeState.omniUploading = true;
  render();
  try {
    for (const file of files.slice(0, slotsLeft)) {
      let prepared;
      if (typeof prepareComposerFilePayload === 'function') {
        try {
          prepared = await prepareComposerFilePayload(file);
        } catch (err) {
          toast(err?.message || '读取文件失败');
          continue;
        }
      } else if (typeof prepareImageUploadPayload === 'function') {
        try {
          prepared = { ...(await prepareImageUploadPayload(file)), kind: 'image' };
        } catch (err) {
          toast(err?.message || '读取图片失败');
          continue;
        }
      } else {
        if (file.size > 25 * 1024 * 1024) {
          toast(`${file.name} 超过 25MB 限制，已跳过`);
          continue;
        }
        prepared = { filename: file.name || 'image.png', dataUrl: await readFileAsDataUrl(file), kind: 'image' };
      }
      const uploaded = (prepared.binary && typeof uploadOfficeBinaryFile === 'function')
        ? await uploadOfficeBinaryFile(prepared.file, targetLine, prepared.kind)
        : await api('/api/office/upload', {
          line: targetLine,
          filename: prepared.filename,
          data_base64: prepared.dataUrl,
          ...(prepared.kind === 'file' ? { kind: 'file' } : {}),
        });
      if (isBrief) {
        if (briefTid && typeof addComposerAttachment === 'function') {
          addComposerAttachment('briefing', uploaded, briefTid, targetLine);
          officeState.briefingAttachments = [...(getComposerAttBucket('briefing', briefTid).items || [])];
        } else {
          officeState.briefingAttachments = officeState.briefingAttachments || [];
          officeState.briefingAttachments.push(uploaded);
        }
      } else {
        officeState.omniAttachments.push(uploaded);
      }
    }
  } catch (err) {
    toast(err.message || '附件上传失败');
  } finally {
    if (isBrief) officeState.briefingUploading = false;
    else officeState.omniUploading = false;
    render();
    const elId = isBrief ? 'officeBriefingReplyInput' : 'officeOmniInput';
    document.getElementById(elId)?.focus({ preventScroll: true });
  }
}

function engineAvailability() {
  const list = data?.agents || [];
  const grokLines = data?.grok_lines || [];
  const avail = {
    local: true,
    codex: list.includes('codex'),
    claude: list.includes('claude'),
    deepseek: list.includes('deepseek'),
    antigravity: list.includes('antigravity'),
    gemini: list.includes('gemini'),
    grokbot: list.includes('grokbot') || grokLines.some(l => !line || l === line),
  };
  for (const id of list) {
    if (typeof id === 'string' && (id.startsWith('model:') || id.startsWith('cli:') || id.startsWith('route:'))) avail[id] = true;
  }
  for (const ca of (Array.isArray(data?.providers?.custom_agents) ? data.providers.custom_agents : [])) {
    if (ca?.id && ca.enabled && ca.installed !== false && !['auth_required', 'config_error', 'error', 'missing'].includes(ca.health_status)) {
      avail[ca.id] = true;
    }
  }
  for (const pr of (Array.isArray(data?.providers?.routing?.profiles) ? data.providers.routing.profiles : [])) {
    if (pr?.id) avail['route:' + pr.id] = true;
  }
  return avail;
}

function profileForEngine(layout, engine) {
  const key = String(engine || 'local');
  const hit = layout?.profiles?.[key] || DEFAULT_OFFICE_LAYOUT.profiles[key];
  if (hit) return hit;
  const alias = typeof agentDisplayLabel === 'function' ? agentDisplayLabel(key) : key;
  return { ...DEFAULT_OFFICE_LAYOUT.profiles.codex, alias, style_idx: 1 };
}

function isQuickTaskDelivery(t, steps) {
  if (!t) return false;
  if (t.flow === 'quick') return true;
  const list = Array.isArray(steps) ? steps : (typeof taskPhases === 'function' ? taskPhases(t) : []);
  return list.length === 1 && !['核对原文', '验收', '测试与验收', '独立验收'].includes(list[0]);
}

function isValidEngineId(eng) {
  const s = String(eng || '').trim();
  return Boolean(s && (ENGINE_PROFILES.includes(s) || s.startsWith('model:') || s.startsWith('cli:')));
}

function resolveTaskEngine(t, avail) {
  if (!t) return 'local';
  if (t.flow === 'archive') return 'local';
  const steps = typeof taskPhases === 'function' ? taskPhases(t) : (data?.flows?.[t.flow] || []);
  const reviewPhaseRe = /^(?:核对原文|验收|测试与验收)$|验收|复核|审阅|review|verify/i;
  if (t.status === 'done') {
    if (Array.isArray(t.steps) && t.steps.length) {
      const hasMultiReview = t.steps.length > 1 && reviewPhaseRe.test(String(steps[t.steps.length - 1] || ''));
      const delivStep = hasMultiReview ? t.steps[t.steps.length - 2] : t.steps[t.steps.length - 1];
      if (isValidEngineId(delivStep?.agent)) return delivStep.agent;
    }
    if (isValidEngineId(t.delivery_agent)) return t.delivery_agent;
    if (typeof t.last_start === 'string' && t.last_start.includes(' · ')) {
      const actualDone = t.last_start.split(' · ').pop().trim();
      if (isValidEngineId(actualDone)) return actualDone;
    }
  }
  if (t.status !== 'done' && typeof t.last_start === 'string' && t.last_start.includes(' · ')) {
    const actual = t.last_start.split(' · ').pop().trim();
    if (isValidEngineId(actual)) return actual;
  }
  const phaseName = String(steps[t.stage] || '');
  const stageSpec = Array.isArray(t.stage_specs) ? t.stage_specs[t.stage] : null;
  const isFinalReview = stageSpec
    ? stageSpec.role === 'review'
    : (steps.length > 1 && t.stage >= steps.length - 1 && reviewPhaseRe.test(phaseName));
  const savedAgent = String(t.agent || '').trim().toLowerCase();
  const isConcreteAgent = Boolean(savedAgent && savedAgent !== 'auto' && savedAgent !== 'local' && !savedAgent.startsWith('route:'));
  const rawRev = String(t.reviewer || '').trim().toLowerCase();
  const explicit = isFinalReview ? ((rawRev && !(rawRev === 'auto' && isConcreteAgent)) ? rawRev : savedAgent) : t.agent;
  if (['codex', 'claude', 'deepseek', 'antigravity', 'grokbot'].includes(explicit) || String(explicit || '').startsWith('model:') || String(explicit || '').startsWith('cli:')) return explicit;
  const baseRouting = data?.providers?.routing;
  const routing = String(explicit || '').startsWith('route:')
    ? ((baseRouting?.profiles || []).find(p => p && p.id === explicit.slice(6)) || baseRouting)
    : baseRouting;
  if ((explicit === 'auto' || String(explicit || '').startsWith('route:')) && routing?.mode === 'role') {
    const isPlan = !isFinalReview && ['思考规划', '调研', '设计'].includes(phaseName);
    if (isPlan && routing.planner && routing.planner !== 'auto' && avail[routing.planner]) return routing.planner;
    if (isFinalReview && routing.reviewer && routing.reviewer !== 'auto' && avail[routing.reviewer]) return routing.reviewer;
    if (!isPlan && !isFinalReview) {
      if (routing.executor && routing.executor !== 'auto' && avail[routing.executor]) return routing.executor;
      if (routing.executor_fallback && !['auto', 'none'].includes(routing.executor_fallback) && avail[routing.executor_fallback]) {
        return routing.executor_fallback;
      }
    }
  }
  const defAgent = String(data?.providers?.default_engine?.agent || '').trim().toLowerCase();
  if (defAgent && defAgent !== 'auto' && defAgent !== 'local' && avail[defAgent]) return defAgent;
  const prefOrder = [
    ...(Array.isArray(data?.providers?.agent_order) ? data.providers.agent_order : []),
    ...(Array.isArray(routing?.agent_order) ? routing.agent_order : []),
    ...(Array.isArray(data?.providers?.enabled_cli_agents) ? data.providers.enabled_cli_agents : []),
    'codex', 'claude', 'antigravity', 'deepseek', 'grokbot',
  ];
  for (const cand of prefOrder) {
    const key = String(cand || '').trim().toLowerCase();
    if (key && key !== 'auto' && key !== 'local' && avail[key]) return key;
  }
  const modelList = typeof enabledModelAgentEntries === 'function' ? enabledModelAgentEntries() : [];
  if (modelList.length) return modelList[0].agent_id;
  return 'local';
}

function assignStations(layout, avail) {
  const g = groups();
  const reviewDone = g.done.filter(t => !t.acked_at);
  const floorTasks = [...g.blocked, ...g.active, ...reviewDone];

  // Prune only against all backend tasks so org line switches do not forget pinned seats.
  const allById = new Map((data?.tasks || []).map(t => [t.id, t]));
  let seatDirty = false;
  for (const tid of Object.keys(officeState.seatMap)) {
    const t = allById.get(tid);
    if (!t || t.archived_at > 0 || (t.status === 'done' && t.acked_at > 0)) {
      delete officeState.seatMap[tid];
      seatDirty = true;
    }
  }

  const usedSlots = new Set();
  const usedBadges = {};
  const addUsedBadge = (eng, n) => {
    if (!usedBadges[eng]) usedBadges[eng] = new Set();
    usedBadges[eng].add(n);
  };
  const nextFreeNum = usedSet => {
    let n = 0;
    while (usedSet.has(n)) n++;
    return n;
  };
  const nextFreeBadge = eng => {
    const s = usedBadges[eng] || new Set();
    let n = 1;
    while (s.has(n)) n++;
    return n;
  };

  const withEngine = floorTasks.map(task => ({ task, engine: resolveTaskEngine(task, avail) }));
  const assignedList = [];
  const unassignedList = [];
  for (const entry of withEngine) {
    const saved = officeState.seatMap[entry.task.id];
    if (saved && Number.isInteger(saved.slotIdx) && saved.slotIdx >= 0) {
      assignedList.push({ ...entry, saved });
    } else {
      unassignedList.push(entry);
    }
  }

  // Pass 1: Keep existing tasks locked to their seats & worker #N badges.
  assignedList.sort((a, b) => a.saved.slotIdx - b.saved.slotIdx || String(a.task.id).localeCompare(String(b.task.id)));
  const resolved = [];
  for (const entry of assignedList) {
    const { task, engine, saved } = entry;
    const prof = profileForEngine(layout, engine);
    let slotIdx = saved.slotIdx;
    if (usedSlots.has(slotIdx)) {
      slotIdx = nextFreeNum(usedSlots);
      seatDirty = true;
    }
    usedSlots.add(slotIdx);

    let badgeNum = saved.badgeNum;
    let variant = saved.variant;
    const badgeSet = usedBadges[engine] || new Set();
    if (saved.engine !== engine || !Number.isInteger(badgeNum) || badgeNum < 1 || badgeSet.has(badgeNum)) {
      badgeNum = nextFreeBadge(engine);
      variant = ((prof.style_idx || 0) + (badgeNum - 1)) % 3;
      seatDirty = true;
    }
    if (!Number.isInteger(variant) || variant < 0) {
      variant = ((prof.style_idx || 0) + (badgeNum - 1)) % 3;
      seatDirty = true;
    }
    addUsedBadge(engine, badgeNum);
    officeState.seatMap[task.id] = { slotIdx, engine, badgeNum, variant };
    resolved.push({ task, engine, prof, slotIdx, badgeNum, variant });
  }

  // Pass 2: Place newly arriving tasks (active/blocked before un-acked done, oldest created first).
  unassignedList.sort((a, b) => {
    const ad = a.task.status === 'done' ? 1 : 0;
    const bd = b.task.status === 'done' ? 1 : 0;
    if (ad !== bd) return ad - bd;
    if ((a.task.created || 0) !== (b.task.created || 0)) return (a.task.created || 0) - (b.task.created || 0);
    if ((a.task.seq || 0) !== (b.task.seq || 0)) return (a.task.seq || 0) - (b.task.seq || 0);
    return String(a.task.id).localeCompare(String(b.task.id));
  });
  for (const entry of unassignedList) {
    const { task, engine } = entry;
    const prof = profileForEngine(layout, engine);
    let slotIdx;
    if (Number.isInteger(officeState.preferredSlotIdx) && officeState.preferredSlotIdx >= 0 && !usedSlots.has(officeState.preferredSlotIdx)) {
      slotIdx = officeState.preferredSlotIdx;
      officeState.preferredSlotIdx = null;
    } else {
      slotIdx = nextFreeNum(usedSlots);
    }
    usedSlots.add(slotIdx);

    const badgeNum = nextFreeBadge(engine);
    addUsedBadge(engine, badgeNum);
    const variant = ((prof.style_idx || 0) + (badgeNum - 1)) % 3;
    officeState.seatMap[task.id] = { slotIdx, engine, badgeNum, variant };
    seatDirty = true;
    resolved.push({ task, engine, prof, slotIdx, badgeNum, variant });
  }

  if (seatDirty) saveOfficeSeatMap();

  const engineTotals = {};
  for (const item of resolved) engineTotals[item.engine] = (engineTotals[item.engine] || 0) + 1;

  const bySlot = new Map();
  let maxSlot = -1;
  for (const item of resolved) {
    if (item.slotIdx > maxSlot) maxSlot = item.slotIdx;
    const showNum = item.badgeNum > 1 || engineTotals[item.engine] > 1;
    bySlot.set(item.slotIdx, {
      task: item.task,
      engine: item.engine,
      profile: item.prof,
      slotIdx: item.slotIdx,
      instanceLabel: showNum ? `${item.prof.alias} #${item.badgeNum}` : item.prof.alias,
      variant: item.variant,
      configured: Boolean(avail[item.engine]),
    });
  }

  const stations = layout.stations || DEFAULT_OFFICE_LAYOUT.stations;
  const perPage = Math.max(1, stations.length);
  const totalPages = Math.max(1, Math.ceil((maxSlot + 1) / perPage));
  if (officeState.stationPage >= totalPages) officeState.stationPage = totalPages - 1;
  if (officeState.stationPage < 0) officeState.stationPage = 0;

  const start = officeState.stationPage * perPage;
  const slots = stations.map((station, i) => ({
    station,
    assigned: bySlot.get(start + i) || null,
  }));

  return {
    slots,
    totalTasks: resolved.length,
    reviewDoneCount: reviewDone.length,
    totalPages,
    pageIdx: officeState.stationPage,
    busyEngines: new Set(resolved.map(x => x.engine)),
    openIds: new Set(resolved.map(x => x.task.id)),
  };
}

function resolveLightingMode(layout) {
  if (layout.lighting && layout.lighting !== 'auto') return layout.lighting;
  const h = new Date().getHours();
  if (h >= 7 && h < 17) return 'day';
  if (h >= 17 && h < 20) return 'sunset';
  return 'night';
}

function stationsOverlap(a, b) {
  return Math.abs(a.gx - b.gx) < 4 && Math.abs(a.gy - b.gy) < 3;
}

function isStationOverlap(stations, stationId, gx, gy) {
  for (const st of stations) {
    if (st.id === stationId) continue;
    if (stationsOverlap(st, { gx, gy })) return true;
  }
  return false;
}

function stationContainsCell(stations, gx, gy) {
  for (const s of stations) {
    if (gx >= s.gx && gx < s.gx + 4 && gy >= s.gy && gy < s.gy + 3) return true;
  }
  return false;
}

function shirtClass(hex) {
  return 'swatch-' + String(hex || '#2563EB').replace('#', '').toUpperCase();
}

function stageProgressParts(t) {
  const steps = typeof taskPhases === 'function' ? taskPhases(t) : (data?.flows?.[t.flow] || []);
  const total = Math.max(1, steps.length);
  const doneCount = t.status === 'done' ? total : Math.min(total, Math.max(0, Number(t.stage || 0)));
  const currentStep = t.status === 'done' ? '已交付' : (steps[t.stage] || statuses[t.status] || '处理中');
  return { steps, total, doneCount, currentStep };
}

function fetchOfficeTaskDetail(id) {
  if (!id || officeState.taskDetailLoading === id) return;
  if (officeState.taskDetail && officeState.taskDetail.id === id) {
    const live = data?.tasks?.find(x => x.id === id);
    const stale = live && (typeof isTaskDetailStale === 'function' ? isTaskDetailStale(officeState.taskDetail, live) : live.revision !== officeState.taskDetail.revision);
    if (!live || !stale) return;
  }
  officeState.taskDetailLoading = id;
  api('/api/task/' + id)
    .then(detail => {
      if (officeState.briefingTaskId === id || (officeState.selected?.id === id && ['task', 'done'].includes(officeState.selected.kind))) {
        officeState.taskDetail = detail;
        if (page === 'office') {
          if (typeof patchOfficeInPlace !== 'function' || !patchOfficeInPlace()) render();
        }
      }
    })
    .catch(() => {})
    .finally(() => {
      if (officeState.taskDetailLoading === id) officeState.taskDetailLoading = '';
    });
}

function stripMdInline(s) {
  return String(s || '')
    .replace(/^#+\s*/, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/==([^=\n]+)==/g, '$1')
    .replace(/~~([^~\n]+)~~/g, '$1')
    .replace(/(^|[\s(（【「])_([^_\n]+)_([\s.,;:!?）)】」]|$)/g, '$1$2$3')
    .replace(/[*`>]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function extractResultDigest(rawText) {
  const src = String(rawText || '').replace(/\r/g, '').trim();
  if (!src) return { headline: '', headlineShort: '', highlights: [], cleanedBody: '', mainBody: '', metaBody: '' };
  const lines = src.split('\n');
  if (/^#*\s*(?:交付草稿|阶段产物)[：:]/.test(lines[0])) {
    lines[0] = lines[0].replace(/^(#*\s*)(?:交付草稿|阶段产物)[：:]\s*/, '$1');
  }
  const cleanedBody = lines.join('\n').trim();
  let headline = '';
  let headlineLineIdx = -1;
  const conclusionRx = /^[-*•\s#]*(?:\*{1,2})?(?:一句话结论|核心结论|最终结论|结论|总结)(?:\*{1,2})?\s*[：:]\s*(?:\*{1,2})?(.+)$/i;
  let inFence = false;
  for (let i = 0; i < lines.length; i++) {
    const t = lines[i].trim();
    if (/^```/.test(t)) { inFence = !inFence; continue; }
    if (inFence) continue;
    const m = t.match(conclusionRx);
    if (m && m[1]) {
      const candidate = stripMdInline(m[1]);
      if (candidate && candidate.length >= 4) {
        headline = candidate;
        headlineLineIdx = i;
        break;
      }
    }
  }
  if (!headline) {
    inFence = false;
    for (let i = 0; i < lines.length; i++) {
      const t = lines[i].trim();
      if (/^```/.test(t)) { inFence = !inFence; continue; }
      if (inFence) continue;
      if (!t || /^#+\s/.test(t) || /^[-*|:\s]+$/.test(t) || /^>\s*说明[：:]本阶段为/.test(t) || /^!\[/.test(t)) continue;
      if (t.startsWith('|')) continue;
      const clean = stripMdInline(t.replace(/^(?:[-*•]|\d+\.)\s+/, ''));
      if (clean.length >= 6) {
        headline = clean;
        headlineLineIdx = i;
        break;
      }
    }
  }

  const metaStartRx = /^(?:#{1,4}\s*|\*{2}\s*)(?:查询参数(?:与来源)?|依据与待验证事项|依据与备注|依据与说明|参考依据|数据来源|数据源|待验证事项|待核实事项|执行说明|校验说明|验证过程|附录)(?:\s*[：:*]*)$/;
  const mainLines = [];
  const metaLines = [];
  let inMeta = false;
  inFence = false;
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i];
    const t = raw.trim();
    if (/^```/.test(t)) {
      inFence = !inFence;
      if (inMeta) metaLines.push(raw);
      else mainLines.push(raw);
      continue;
    }
    if (inFence) {
      if (inMeta) metaLines.push(raw);
      else mainLines.push(raw);
      continue;
    }
    if (i === headlineLineIdx) continue;
    if (/^>\s*说明[：:]本阶段为/.test(t)) {
      metaLines.push(raw);
      continue;
    }
    if (metaStartRx.test(t)) {
      inMeta = true;
      metaLines.push(raw);
      continue;
    }
    if (inMeta && (/^#{1,4}\s+/.test(t) || /^\*{2}[^*\n]+\*{2}\s*$/.test(t))) {
      inMeta = false;
    }
    if (inMeta) metaLines.push(raw);
    else mainLines.push(raw);
  }
  const nonEmptyMain = mainLines.filter(l => l.trim());
  if (nonEmptyMain.length === 1 && /^#\s+/.test(nonEmptyMain[0].trim())) {
    mainLines.length = 0;
  }

  const mainBody = mainLines.join('\n').trim();
  const metaBody = metaLines.join('\n').trim();
  const highlights = [];
  inFence = false;
  for (const line of mainLines) {
    const t = line.trim();
    if (/^```/.test(t)) { inFence = !inFence; continue; }
    if (inFence) continue;
    if (/^(?:[-*•]|\d+\.)\s+/.test(t)) {
      const item = stripMdInline(t.replace(/^(?:[-*•]|\d+\.)\s+/, ''));
      if (!item || item === headline || /^(?:未执行|未调用|推断[：:]|待验证)/.test(item)) continue;
      highlights.push(item.length > 96 ? item.slice(0, 95) + '…' : item);
      if (highlights.length >= 3) break;
    }
  }
  const headlineShort = headline.length > 150 ? headline.slice(0, 149) + '…' : headline;
  return { headline, headlineShort, highlights, cleanedBody, mainBody, metaBody };
}

function diyProfileTarget(draft, selId) {
  if (!draft) return DEFAULT_OFFICE_LAYOUT.profiles.codex;
  if (selId === 'ceo') {
    draft.ceo = draft.ceo || cloneObj(DEFAULT_OFFICE_LAYOUT.ceo);
    return draft.ceo;
  }
  draft.profiles = draft.profiles || cloneObj(DEFAULT_OFFICE_LAYOUT.profiles);
  draft.profiles[selId] = draft.profiles[selId] || cloneObj(DEFAULT_OFFICE_LAYOUT.profiles[selId] || DEFAULT_OFFICE_LAYOUT.profiles.codex);
  return draft.profiles[selId];
}

async function fetchFeishuAuthStatus(force = false) {
  if (officeState.feishuAuthLoading) return officeState.feishuAuth;
  if (officeState.feishuAuth && !force && (Date.now() - (officeState.feishuAuthCheckedAt || 0) < 30000)) {
    return officeState.feishuAuth;
  }
  officeState.feishuAuthLoading = true;
  try {
    const res = await api('/api/im/feishu/status');
    officeState.feishuAuth = res || null;
    officeState.feishuAuthCheckedAt = Date.now();
    if (page === 'office' && officeState.selected?.kind === 'ceo' && officeState.ceoTab === 'channels') {
      render();
    }
    return officeState.feishuAuth;
  } catch {
    return officeState.feishuAuth;
  } finally {
    officeState.feishuAuthLoading = false;
  }
}

function mountCeoQrIfPresent() {
  if (typeof document === 'undefined') return;
  const cv = document.getElementById('ceoFeishuQrCanvas');
  const url = officeState.feishuPendingOAuth?.verification_url;
  if (cv && url && typeof window.renderQrCanvas === 'function') {
    window.renderQrCanvas(cv, url);
  }
}

function selectOfficeItem(kind, id, openTheater = false, extra = null) {
  const sameItem = officeState.selected?.kind === kind && officeState.selected?.id === id;
  officeState.selected = { kind, id };
  officeState.floatDrawerOpen = true;
  if (typeof setCtxPanelOpen === 'function' && isCtxPanelOpen()) setCtxPanelOpen(false);
  if (kind === 'ceo' && extra?.ceoTab) {
    officeState.ceoTab = extra.ceoTab;
  }
  if (kind === 'station') {
    const stations = activeOfficeLayout().stations || DEFAULT_OFFICE_LAYOUT.stations;
    const localIdx = stations.findIndex(s => s.id === id);
    officeState.preferredSlotIdx = localIdx >= 0 ? officeState.stationPage * Math.max(1, stations.length) + localIdx : null;
  } else {
    officeState.preferredSlotIdx = null;
  }
  if (!sameItem) {
    officeState.resultTab = 'summary';
    officeState.theaterTab = 'result';
  }
  if (!['task', 'done'].includes(kind)) {
    officeState.theaterOpen = false;
  } else if (openTheater) {
    officeState.theaterOpen = true;
  }
  if (kind === 'ceo' && officeState.ceoTab === 'channels') {
    fetchFeishuAuthStatus(true);
  }
  if (kind === 'task' || kind === 'done') {
    const live = data?.tasks?.find(x => x.id === id);
    if (!officeState.taskDetail || officeState.taskDetail.id !== id || (live && live.revision !== officeState.taskDetail.revision)) {
      if (officeState.taskDetail?.id !== id) officeState.taskDetail = null;
      fetchOfficeTaskDetail(id);
    }
  }
  render();
}

/* ============================================================================
   DIY State Mutations
   ============================================================================ */

function openOfficeBriefing(taskId) {
  if (!taskId) return;
  const changed = officeState.briefingTaskId !== taskId;
  const hadBubble = typeof document !== 'undefined' && Boolean(document.getElementById('officeBriefingBubble'));
  officeState.briefingTaskId = taskId;
  officeState.briefingAnimateIn = changed || !hadBubble;
  officeState.briefingClosing = false;
  officeState.selected = { kind: 'task', id: taskId };
  if (typeof resetOfficeViewport === 'function') resetOfficeViewport(false);
  officeState.floatDrawerOpen = false;
  officeState.theaterOpen = false;
  officeState.preferredSlotIdx = null;
  if (changed) {
    const savedBriefAtts = (typeof getComposerAttBucket === 'function') ? [...(getComposerAttBucket('briefing', taskId).items || [])] : [];
    const savedBriefDraft = (typeof loadTaskComposerDraft === 'function') ? loadTaskComposerDraft(taskId) : '';
    officeState.briefingAttachments = savedBriefAtts;
    officeState.briefingReplyDraft = savedBriefDraft;
    officeState.briefingUploading = false;
    officeState.briefingScrolledKey = '';
  }
  const live = data?.tasks?.find(x => x.id === taskId);
  if (!officeState.taskDetail || officeState.taskDetail.id !== taskId || (live && live.revision !== officeState.taskDetail.revision)) {
    if (officeState.taskDetail?.id !== taskId) officeState.taskDetail = null;
    fetchOfficeTaskDetail(taskId);
  }
  render();
}

function collectCampusHangoutSpots(layout) {
  const spots = [];
  const zones = layout?.zones || [];
  for (const z of zones) {
    const r = getWingRect(z.id);
    const lbl = z.label || OFFICE_ZONE_SLOTS[z.id]?.defaultLabel || z.id;
    if (z.kind === 'cafe') {
      if (z.id === 'south') {
        spots.push(
          { id: `${z.id}-1`, x: 165, y: 635, zoneId: z.id, zoneLabel: lbl, activity: '点手冲咖啡', facing: -1, activeMood: 'coffee' },
          { id: `${z.id}-2`, x: 760, y: 640, zoneId: z.id, zoneLabel: lbl, activity: '聊新灵感', facing: 1, activeMood: 'chat' },
          { id: `${z.id}-3`, x: 845, y: 625, zoneId: z.id, zoneLabel: lbl, activity: '看杂志小憩', facing: -1, activeMood: 'read' },
        );
      } else {
        spots.push(
          { id: `${z.id}-1`, x: r.x + 96, y: r.floorTop + 98, zoneId: z.id, zoneLabel: lbl, activity: '喝现磨拿铁', facing: -1, activeMood: 'coffee' },
          { id: `${z.id}-2`, x: r.x + 132, y: r.floorTop + 186, zoneId: z.id, zoneLabel: lbl, activity: '靠窗喝咖啡', facing: 1, activeMood: 'coffee' },
          { id: `${z.id}-3`, x: r.x + 122, y: r.floorTop + 318, zoneId: z.id, zoneLabel: lbl, activity: '社交聊天', facing: 1, activeMood: 'chat' },
          { id: `${z.id}-4`, x: r.x + 128, y: r.floorTop + 392, zoneId: z.id, zoneLabel: lbl, activity: '翻看画册', facing: -1, activeMood: 'read' },
        );
      }
    } else if (z.kind === 'gym') {
      if (z.id === 'south') {
        spots.push(
          { id: `${z.id}-1`, x: 121, y: 650, zoneId: z.id, zoneLabel: lbl, activity: '跑步机有氧', facing: 1, activeMood: 'treadmill' },
          { id: `${z.id}-2`, x: 238, y: 646, zoneId: z.id, zoneLabel: lbl, activity: '瑜伽拉伸', facing: -1, activeMood: 'stretch' },
          { id: `${z.id}-3`, x: 772, y: 656, zoneId: z.id, zoneLabel: lbl, activity: '举哑铃练肩', facing: -1, activeMood: 'dumbbell' },
        );
      } else {
        spots.push(
          { id: `${z.id}-1`, x: r.x + 67, y: r.floorTop + 100, zoneId: z.id, zoneLabel: lbl, activity: '跑步机热身', facing: 1, activeMood: 'treadmill' },
          { id: `${z.id}-2`, x: r.x + 110, y: r.floorTop + 224, zoneId: z.id, zoneLabel: lbl, activity: '举哑铃训练', facing: -1, activeMood: 'dumbbell' },
          { id: `${z.id}-3`, x: r.x + 98, y: r.floorTop + 296, zoneId: z.id, zoneLabel: lbl, activity: '瑜伽垫拉伸', facing: 1, activeMood: 'stretch' },
          { id: `${z.id}-4`, x: r.x + 216, y: r.floorTop + 296, zoneId: z.id, zoneLabel: lbl, activity: '核心拉伸放松', facing: -1, activeMood: 'stretch' },
        );
      }
    } else if (z.kind === 'garden') {
      if (z.id === 'south') {
        spots.push(
          { id: `${z.id}-1`, x: 138, y: 682, zoneId: z.id, zoneLabel: lbl, activity: '喷泉边晒太阳', facing: 1, activeMood: 'relax' },
          { id: `${z.id}-2`, x: 252, y: 636, zoneId: z.id, zoneLabel: lbl, activity: '长椅晒太阳', facing: -1, activeMood: 'relax' },
          { id: `${z.id}-3`, x: 770, y: 672, zoneId: z.id, zoneLabel: lbl, activity: '逗猫散步', facing: 1, activeMood: 'petwatch' },
          { id: `${z.id}-4`, x: 856, y: 638, zoneId: z.id, zoneLabel: lbl, activity: '花圃看猫', facing: -1, activeMood: 'petwatch' },
        );
      } else {
        spots.push(
          { id: `${z.id}-1`, x: r.x + 150, y: r.y + 116, zoneId: z.id, zoneLabel: lbl, activity: '喷泉边透气', facing: 1, activeMood: 'relax' },
          { id: `${z.id}-2`, x: r.x + 218, y: r.y + 272, zoneId: z.id, zoneLabel: lbl, activity: '草坪晒太阳', facing: -1, activeMood: 'relax' },
          { id: `${z.id}-3`, x: r.x + 150, y: r.y + 344, zoneId: z.id, zoneLabel: lbl, activity: '树荫逗猫', facing: 1, activeMood: 'petwatch' },
        );
      }
    } else {
      const actSpec = z.kind === 'meeting'
        ? { a1: '白板头脑风暴', m1: 'brainstorm', a2: '方案讨论', m2: 'chat' }
        : z.kind === 'lab'
          ? { a1: '实验台调试', m1: 'tinker', a2: '查阅实验日志', m2: 'read' }
          : z.kind === 'archive'
            ? { a1: '翻阅资料库', m1: 'read', a2: '整理文献', m2: 'read' }
            : { a1: '茶歇品咖啡', m1: 'coffee', a2: '沙发打盹', m2: 'nap' };
      if (z.id === 'south') {
        spots.push(
          { id: `${z.id}-1`, x: 165, y: 642, zoneId: z.id, zoneLabel: lbl, activity: actSpec.a1, facing: 1, activeMood: actSpec.m1 },
          { id: `${z.id}-2`, x: 785, y: 642, zoneId: z.id, zoneLabel: lbl, activity: actSpec.a2, facing: -1, activeMood: actSpec.m2 },
        );
      } else {
        spots.push(
          { id: `${z.id}-1`, x: r.x + 112, y: r.floorTop + 128, zoneId: z.id, zoneLabel: lbl, activity: actSpec.a1, facing: 1, activeMood: actSpec.m1 },
          { id: `${z.id}-2`, x: r.x + 206, y: r.floorTop + 275, zoneId: z.id, zoneLabel: lbl, activity: actSpec.a2, facing: -1, activeMood: actSpec.m2 },
        );
      }
    }
  }
  spots.push(
    { id: 'coffee-1', x: 52, y: 169, zoneId: 'coffee', zoneLabel: '咖啡待命区', activity: '手冲提神中', facing: 1, activeMood: 'coffee' },
    { id: 'coffee-2', x: 112, y: 169, zoneId: 'coffee', zoneLabel: '咖啡待命区', activity: '随时交流', facing: -1, activeMood: 'chat' },
    { id: 'read-1', x: 64, y: 368, zoneId: 'main', zoneLabel: '阅读讨论角', activity: '翻阅参考资料', facing: 1, activeMood: 'read' },
    { id: 'read-2', x: 142, y: 428, zoneId: 'main', zoneLabel: '阅读讨论角', activity: '讨论新方案', facing: -1, activeMood: 'brainstorm' },
    { id: 'ceo-sofa', x: 144, y: -136, zoneId: 'north', zoneLabel: 'CEO 办公室 · 会客沙发', activity: '沙发区汇报交流', facing: 1, activeMood: 'chat' },
    { id: 'ceo-table', x: 748, y: -158, zoneId: 'north', zoneLabel: 'CEO 办公室 · 战略桌', activity: '核对推进专项', facing: -1, activeMood: 'brainstorm' },
  );
  return spots;
}

function collectPetCampusSpots(layout) {
  const spots = [];
  const catBed = (layout?.decor || []).find(d => d.kind === 'cat-bed');
  const bedX = catBed ? catBed.gx * CELL + 20 : 260;
  const bedY = catBed ? catBed.gy * CELL + 18 : 458;
  spots.push(
    { id: 'pet-bed', x: bedX, y: bedY, zoneId: 'main', zoneLabel: catBed ? '软垫宠物窝' : '工作室角落', activity: '窝里呼呼大睡', preferredState: 'sleep' },
    { id: 'pet-coffee-mat', x: 146, y: 175, zoneId: 'main', zoneLabel: '咖啡待命区', activity: '蹭咖啡香打盹', preferredState: 'sit' },
    { id: 'pet-reading-rug', x: 96, y: 446, zoneId: 'main', zoneLabel: '阅读讨论角', activity: '在地毯打盹', preferredState: 'sleep' },
    { id: 'pet-ceo-rug', x: 204, y: -62, zoneId: 'north', zoneLabel: 'CEO 办公室沙发毯', activity: '在 CEO 沙发毯打盹', preferredState: 'sleep' },
    { id: 'pet-hall-west', x: 360, y: 496, zoneId: 'main', zoneLabel: '前厅走廊', activity: '巡视主厅', preferredState: 'sit' },
    { id: 'pet-hall-east', x: 650, y: 496, zoneId: 'main', zoneLabel: '前厅走廊', activity: '走廊扑影子', preferredState: 'play' },
  );
  for (const z of (layout?.zones || [])) {
    const r = getWingRect(z.id);
    const lbl = z.label || OFFICE_ZONE_SLOTS[z.id]?.defaultLabel || z.id;
    if (z.id === 'south') {
      if (z.kind === 'garden') {
        spots.push(
          { id: `${z.id}-pet-1`, x: 258, y: 668, zoneId: z.id, zoneLabel: lbl, activity: '草坪打滚', preferredState: 'play' },
          { id: `${z.id}-pet-2`, x: 742, y: 682, zoneId: z.id, zoneLabel: lbl, activity: '树荫晒太阳', preferredState: 'sleep' },
          { id: `${z.id}-pet-3`, x: 842, y: 610, zoneId: z.id, zoneLabel: lbl, activity: '花丛追蝴蝶', preferredState: 'play' },
        );
      } else {
        spots.push(
          { id: `${z.id}-pet-1`, x: 560, y: 646, zoneId: z.id, zoneLabel: lbl, activity: '溜达探险', preferredState: 'sit' },
          { id: `${z.id}-pet-2`, x: 760, y: 646, zoneId: z.id, zoneLabel: lbl, activity: '伸懒腰玩耍', preferredState: 'play' },
        );
      }
    } else if (z.kind === 'cafe') {
      spots.push(
        { id: `${z.id}-pet-1`, x: r.x + 150, y: r.floorTop + 230, zoneId: z.id, zoneLabel: lbl, activity: '咖啡桌下打盹', preferredState: 'sleep' },
        { id: `${z.id}-pet-2`, x: r.x + 84, y: r.floorTop + 360, zoneId: z.id, zoneLabel: lbl, activity: '咬逗猫棒', preferredState: 'play' },
      );
    } else if (z.kind === 'gym') {
      spots.push(
        { id: `${z.id}-pet-1`, x: r.x + 156, y: r.floorTop + 345, zoneId: z.id, zoneLabel: lbl, activity: '监督健身', preferredState: 'sit' },
        { id: `${z.id}-pet-2`, x: r.x + 156, y: r.floorTop + 296, zoneId: z.id, zoneLabel: lbl, activity: '霸占瑜伽垫小睡', preferredState: 'sleep' },
      );
    } else if (z.kind === 'garden') {
      spots.push(
        { id: `${z.id}-pet-1`, x: r.x + 150, y: r.y + 305, zoneId: z.id, zoneLabel: lbl, activity: '草坪追光点', preferredState: 'play' },
      );
    } else {
      spots.push(
        { id: `${z.id}-pet-1`, x: r.x + 152, y: r.floorTop + 220, zoneId: z.id, zoneLabel: lbl, activity: '安静伴读', preferredState: 'sit' },
      );
    }
  }
  return spots;
}

function zoneOfWorldPoint(x, y) {
  if (y < -20) return 'north';
  if (x < 0) return 'west';
  if (x > 960) return 'east';
  if (y > 530) return 'south';
  return 'main';
}

function clearAisleColumns(layout) {
  const lay = layout || (typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : DEFAULT_OFFICE_LAYOUT);
  const stations = lay?.stations || [];
  const candidates = [216, 440, 680, 924];
  const clear = candidates.filter(cx => !stations.some(s => cx >= s.gx * CELL - 12 && cx <= s.gx * CELL + 172));
  return clear.length ? clear : [200, 932];
}

function nearestClearCol(x, cols) {
  let best = cols[0] ?? 216;
  let bestD = Infinity;
  for (const c of cols) {
    const d = Math.abs(c - x);
    if (d < bestD) { bestD = d; best = c; }
  }
  return best;
}

function segmentCrossesSouthPond(x0, y0, x1, y1) {
  for (let k = 1; k <= 7; k++) {
    const t = k / 8;
    const sx = x0 + (x1 - x0) * t;
    const sy = y0 + (y1 - y0) * t;
    if (sx >= 64 && sx <= 214 && sy >= 570 && sy <= 658) return true;
  }
  return false;
}

function segmentCrossesMainObstacles(x0, y0, x1, y1, layout = null) {
  const lay = layout || (typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : DEFAULT_OFFICE_LAYOUT);
  const stations = lay?.stations || [];
  for (let k = 1; k <= 15; k++) {
    const f = k / 16;
    const sx = x0 + (x1 - x0) * f;
    const sy = y0 + (y1 - y0) * f;
    for (const s of stations) {
      const dx = s.gx * CELL;
      const dy = s.gy * CELL;
      if (sx >= dx - 6 && sx <= dx + 166 && sy >= dy - 4 && sy <= dy + 106) return true;
    }
  }
  return false;
}

function buildCampusPath(x0, y0, x1, y1, layout = null, opts = null) {
  const curZ = zoneOfWorldPoint(x0, y0);
  const dstZ = zoneOfWorldPoint(x1, y1);
  const cols = clearAisleColumns(layout);
  const westCol = cols[0] ?? 216;
  const northCol = cols.includes(440) ? 440 : nearestClearCol(458, cols);
  const eastCol = cols[cols.length - 1] ?? 924;
  const SOUTH_HALL_Y = 498;
  const portal = {
    west: { outside: { x: -34, y: 210 }, inside: { x: 24, y: 210 }, hall: { x: westCol, y: 210 } },
    east: { outside: { x: 996, y: 218 }, inside: { x: 938, y: 218 }, hall: { x: eastCol, y: 218 } },
    north: { outside: { x: 458, y: -54 }, inside: { x: northCol, y: 98 }, hall: { x: northCol, y: 112 } },
    south: { outside: { x: 480, y: 572 }, inside: { x: 480, y: SOUTH_HALL_Y }, hall: { x: 480, y: SOUTH_HALL_Y } },
  };
  const pts = [];
  const push = (px, py) => {
    const last = pts[pts.length - 1];
    const prevX = last ? last.x : x0;
    const prevY = last ? last.y : y0;
    if (Math.hypot(px - prevX, py - prevY) >= 6) pts.push({ x: px, y: py });
  };
  const pushPt = p => push(p.x, p.y);
  const isLounge = (x, y) => x < 196 && y < 238;

  if (curZ === dstZ) {
    if (curZ === 'south' && segmentCrossesSouthPond(x0, y0, x1, y1)) {
      push(224, 658);
    } else if (curZ === 'main' && isLounge(x0, y0) !== isLounge(x1, y1)) {
      if (isLounge(x0, y0)) {
        push(110, 210);
        push(westCol, 210);
        const col = nearestClearCol(x1, cols);
        if (col !== westCol) {
          push(westCol, SOUTH_HALL_Y);
          push(col, SOUTH_HALL_Y);
          push(col, y1);
        }
      } else {
        const col = nearestClearCol(x0, cols);
        if (col !== westCol) {
          push(col, y0);
          push(col, SOUTH_HALL_Y);
          push(westCol, SOUTH_HALL_Y);
        }
        push(westCol, 210);
        push(110, 210);
      }
    } else if (curZ === 'main' && !opts?.direct && segmentCrossesMainObstacles(x0, y0, x1, y1, layout)) {
      const startCol = nearestClearCol(x0, cols);
      const endCol = nearestClearCol(x1, cols);
      if (y0 < 475) push(startCol, y0);
      if (startCol !== endCol || y0 < 475 || y1 < 475) {
        push(startCol, SOUTH_HALL_Y);
        push(endCol, SOUTH_HALL_Y);
        if (y1 < 475) push(endCol, y1);
      }
    }
  } else if (curZ !== 'main' && dstZ !== 'main') {
    if (curZ === 'south' && segmentCrossesSouthPond(x0, y0, portal.south.outside.x, portal.south.outside.y)) {
      push(224, 658);
    }
    pushPt(portal[curZ].outside);
    pushPt(portal[curZ].inside);
    pushPt(portal[curZ].hall);
    if (curZ !== 'south') push(portal[curZ].hall.x, SOUTH_HALL_Y);
    if (dstZ !== 'south') push(portal[dstZ].hall.x, SOUTH_HALL_Y);
    pushPt(portal[dstZ].hall);
    pushPt(portal[dstZ].inside);
    pushPt(portal[dstZ].outside);
    if (dstZ === 'south' && segmentCrossesSouthPond(portal.south.outside.x, portal.south.outside.y, x1, y1)) {
      push(224, 658);
    }
  } else if (curZ !== 'main' && dstZ === 'main') {
    if (curZ === 'south' && segmentCrossesSouthPond(x0, y0, portal.south.outside.x, portal.south.outside.y)) {
      push(224, 658);
    }
    pushPt(portal[curZ].outside);
    pushPt(portal[curZ].inside);
    pushPt(portal[curZ].hall);
    if (isLounge(x1, y1)) {
      if (curZ !== 'west') {
        if (curZ !== 'south') push(portal[curZ].hall.x, SOUTH_HALL_Y);
        push(westCol, SOUTH_HALL_Y);
        push(westCol, 210);
      }
      push(110, 210);
    } else {
      const col = nearestClearCol(x1, cols);
      if (curZ === 'west' && col === westCol) {
        push(col, y1);
      } else if (curZ === 'east' && col === eastCol) {
        push(col, y1);
      } else if (curZ === 'north' && col === northCol) {
        push(col, y1);
      } else {
        if (curZ !== 'south') push(portal[curZ].hall.x, SOUTH_HALL_Y);
        push(col, SOUTH_HALL_Y);
        push(col, y1);
      }
    }
  } else {
    if (isLounge(x0, y0)) {
      push(110, 210);
      push(westCol, 210);
      if (dstZ !== 'west') push(westCol, SOUTH_HALL_Y);
    } else if (y0 < 475) {
      const startCol = nearestClearCol(x0, cols);
      if (dstZ === 'west' && startCol === westCol) {
        push(westCol, y0);
      } else if (dstZ === 'east' && startCol === eastCol) {
        push(eastCol, y0);
      } else if (dstZ === 'north' && startCol === northCol) {
        push(northCol, y0);
      } else {
        push(startCol, y0);
        push(startCol, SOUTH_HALL_Y);
      }
    }
    if (dstZ !== 'south' && !(dstZ === 'west' && (isLounge(x0, y0) || nearestClearCol(x0, cols) === westCol) && y0 < 475) && !(dstZ === 'east' && nearestClearCol(x0, cols) === eastCol && y0 < 475) && !(dstZ === 'north' && nearestClearCol(x0, cols) === northCol && y0 < 475)) {
      push(portal[dstZ].hall.x, SOUTH_HALL_Y);
    }
    pushPt(portal[dstZ].hall);
    pushPt(portal[dstZ].inside);
    pushPt(portal[dstZ].outside);
    if (dstZ === 'south' && segmentCrossesSouthPond(portal.south.outside.x, portal.south.outside.y, x1, y1)) {
      push(224, 658);
    }
  }

  const last = pts[pts.length - 1];
  if (!last || Math.hypot(x1 - last.x, y1 - last.y) >= 1) pts.push({ x: x1, y: y1 });
  return pts;
}

function stepCampusActor(actor, tx, ty, speedPx = 1.25, layout = null, opts = null) {
  const targetKey = `${Math.round(tx)},${Math.round(ty)}:${opts?.direct ? 1 : 0}`;
  if (actor._pathKey !== targetKey || !Array.isArray(actor._path)) {
    actor._path = buildCampusPath(actor.x, actor.y, tx, ty, layout, opts);
    actor._pathKey = targetKey;
  }
  const step = speedPx < 0.6 ? Math.max(1.0, speedPx * 28) : speedPx;
  while (actor._path.length) {
    const wp = actor._path[0];
    const vx = wp.x - actor.x;
    const vy = wp.y - actor.y;
    const dist = Math.hypot(vx, vy);
    if (dist <= step) {
      actor.x = wp.x;
      actor.y = wp.y;
      actor._path.shift();
      if (!actor._path.length) {
        actor.x = tx;
        actor.y = ty;
        return false;
      }
      continue;
    }
    actor.x += (vx / dist) * step;
    actor.y += (vy / dist) * step;
    if (Math.abs(vx) > 0.25) actor.facing = vx >= 0 ? 1 : -1;
    return true;
  }
  actor.x = tx;
  actor.y = ty;
  return false;
}

function pickCampusReturnSpot(layout, preferredEng = '') {
  const spots = collectCampusHangoutSpots(layout);
  const extSpots = spots.filter(s => s.zoneId !== 'coffee');
  const pool = extSpots.length ? extSpots : spots;
  const seed = preferredEng ? preferredEng.charCodeAt(0) : Math.floor(Math.random() * 99);
  return pool[(seed + Math.floor(performance.now() / 1700)) % pool.length] || LOUNGE_SLOTS[0];
}

function syncIdleCampusAgents(layout, assignmentInfo, avail, t) {
  const totalStations = Math.max(2, (layout?.stations || []).length);
  const busyCount = (assignmentInfo?.slots || []).filter(s => Boolean(s.assigned?.task)).length;
  const targetIdle = Math.max(0, totalStations - busyCount);
  const online = ENGINE_PROFILES.filter(e => avail[e]);
  const poolEngines = online.length ? online : ['codex', 'deepseek', 'antigravity', 'local'];
  const allSpots = collectCampusHangoutSpots(layout);
  const amenitySpots = allSpots.filter(s => s.zoneId !== 'coffee');
  const spawnPool = amenitySpots.length ? amenitySpots : allSpots;

  let roster = Array.isArray(officeState.idleRoster) ? officeState.idleRoster : [];
  const scope = typeof officeScope === 'function' ? officeScope() : 'all';
  if (officeState.actorScope && officeState.actorScope !== scope) {
    if (typeof saveCampusActors === 'function') saveCampusActors(officeState.actorScope, true);
    roster = [];
    officeState.idleRoster = [];
    officeState.idleRosterLoadedScope = '';
    if (officeState.pet) officeState.pet.initialized = false;
  }
  officeState.actorScope = scope;

  const spotById = new Map(allSpots.map(s => [s.id, s]));
  const profilePref = eng => {
    const act = layout?.profiles?.[eng]?.action;
    return act && act !== 'auto' ? act : '';
  };

  if (officeState.idleRosterLoadedScope !== scope && typeof loadSavedCampusActors === 'function') {
    officeState.idleRosterLoadedScope = scope;
    const saved = loadSavedCampusActors(scope);
    if (saved?.roster?.length) {
      const restored = [];
      for (let idx = 0; idx < saved.roster.length && restored.length < targetIdle; idx++) {
        const rec = saved.roster[idx];
        const rx = Number(rec?.x);
        const ry = Number(rec?.y);
        if (!Number.isFinite(rx) || !Number.isFinite(ry)) continue;
        const z = zoneOfWorldPoint(rx, ry);
        const zoneEnabled = z === 'main' || z === 'north' || (layout?.zones || []).some(item => item.id === z);
        if (!zoneEnabled || rx < -330 || rx > 1290 || ry < -280 || ry > 740) continue;
        const eng = ENGINE_PROFILES.includes(rec.eng) ? rec.eng : poolEngines[idx % poolEngines.length];
        const pref = profilePref(eng);
        const mapped = spotById.get(rec.spotId);
        const fallbackSpot = (pref ? spawnPool.find(s => s.activeMood === pref) : null) || spawnPool[idx % spawnPool.length];
        const spot = mapped || fallbackSpot;
        const dist = Math.hypot(spot.x - rx, spot.y - ry);
        restored.push({
          id: `idle-${Date.now().toString(36).slice(-4)}-${idx}`,
          eng,
          variant: Number.isFinite(Number(rec.variant)) ? (Number(rec.variant) % 3) : (Math.floor(idx / poolEngines.length) % 3),
          x: rx,
          y: ry,
          tx: spot.x,
          ty: spot.y,
          spotId: spot.id,
          zoneId: spot.zoneId,
          zoneLabel: spot.zoneLabel,
          activity: spot.activity,
          idleFacing: spot.facing || 1,
          activeMood: spot.activeMood || 'relax',
          effectiveMood: pref || spot.activeMood || 'relax',
          facing: rec.facing === -1 ? -1 : 1,
          moving: dist > 2,
          nextSwitchAt: dist > 2 ? 0 : (t + 24000 + ((idx * 6700) % 26000)),
        });
      }
      if (restored.length) roster = restored;
    }
  }
  roster.forEach((a, idx) => {
    const mapped = spotById.get(a.spotId);
    const pref = profilePref(a.eng);
    if (!mapped) {
      const prefMatch = pref ? spawnPool.find(s => s.activeMood === pref) : null;
      const nextSpot = prefMatch || spawnPool[idx % spawnPool.length];
      a.spotId = nextSpot.id;
      a.zoneId = nextSpot.zoneId;
      a.tx = nextSpot.x;
      a.ty = nextSpot.y;
      a.zoneLabel = nextSpot.zoneLabel;
      a.activity = nextSpot.activity;
      a.idleFacing = nextSpot.facing;
      a.activeMood = nextSpot.activeMood || 'relax';
      a.effectiveMood = pref || a.activeMood;
      a._pathKey = '';
      if (!a.nextSwitchAt) a.nextSwitchAt = t + 26000 + ((idx * 5300) % 24000);
    } else if (Math.abs((a.tx ?? 0) - mapped.x) > 1 || Math.abs((a.ty ?? 0) - mapped.y) > 1) {
      a.tx = mapped.x;
      a.ty = mapped.y;
      a.zoneId = mapped.zoneId;
      a.idleFacing = mapped.facing || 1;
      a.activeMood = mapped.activeMood || 'relax';
      a.effectiveMood = pref || a.activeMood;
      a._pathKey = '';
    } else {
      a.effectiveMood = pref || a.activeMood || 'relax';
    }
  });

  while (roster.length > targetIdle) roster.pop();
  while (roster.length < targetIdle) {
    const idx = roster.length;
    const eng = poolEngines[idx % poolEngines.length];
    const variant = Math.floor(idx / poolEngines.length) % 3;
    const pref = profilePref(eng);
    const usedIds = new Set(roster.map(r => r.spotId));
    const prefSpot = pref ? spawnPool.find(s => !usedIds.has(s.id) && s.activeMood === pref) : null;
    const spot = prefSpot || spawnPool.find(s => !usedIds.has(s.id)) || spawnPool[idx % spawnPool.length];
    roster.push({
      id: `idle-${Date.now().toString(36).slice(-4)}-${idx}`,
      eng,
      variant,
      x: spot.x,
      y: spot.y,
      tx: spot.x,
      ty: spot.y,
      spotId: spot.id,
      zoneId: spot.zoneId,
      zoneLabel: spot.zoneLabel,
      activity: spot.activity,
      idleFacing: spot.facing || 1,
      activeMood: spot.activeMood || 'relax',
      effectiveMood: pref || spot.activeMood || 'relax',
      facing: spot.facing || 1,
      moving: false,
      nextSwitchAt: t + 24000 + ((idx * 6700) % 26000),
    });
  }

  let walkingCount = roster.filter(r => r.moving).length;
  for (const a of roster) {
    const pref = profilePref(a.eng);
    a.effectiveMood = pref || a.activeMood || 'relax';
    if (!a.moving && a.nextSwitchAt && t >= a.nextSwitchAt && allSpots.length > 1) {
      if (walkingCount >= 2) {
        a.nextSwitchAt = t + 7000 + Math.floor(Math.random() * 6000);
      } else {
        const occupied = new Set(roster.filter(o => o !== a).map(o => o.spotId));
        const basePool = (amenitySpots.length >= 2 ? amenitySpots : allSpots).filter(s => s.id !== a.spotId && !occupied.has(s.id));
        const prefPool = pref ? basePool.filter(s => s.activeMood === pref) : [];
        const sameZonePool = basePool.filter(s => s.zoneId === a.zoneId);
        const crossZonePool = basePool.filter(s => s.zoneId !== a.zoneId);
        let choices = basePool;
        if (prefPool.length && Math.random() < 0.75) {
          choices = prefPool;
        } else if (sameZonePool.length && crossZonePool.length) {
          choices = Math.random() < 0.72 ? sameZonePool : crossZonePool;
        }
        if (!choices.length) choices = allSpots.filter(s => s.id !== a.spotId);
        const picked = choices[Math.floor(Math.random() * choices.length)] || allSpots[0];
        if (picked) {
          a.spotId = picked.id;
          a.zoneId = picked.zoneId;
          a.tx = picked.x;
          a.ty = picked.y;
          a.zoneLabel = picked.zoneLabel;
          a.activity = picked.activity;
          a.idleFacing = picked.facing || 1;
          a.activeMood = picked.activeMood || 'relax';
          a.effectiveMood = pref || a.activeMood;
          a._pathKey = '';
          a.nextSwitchAt = 0;
          walkingCount += 1;
        }
      }
    }
    const wasMoving = Boolean(a.moving);
    const moving = stepCampusActor(a, a.tx, a.ty, 1.15, layout);
    a.moving = moving;
    if (!moving) {
      a.facing = a.idleFacing || 1;
      if (!a.nextSwitchAt) a.nextSwitchAt = t + 30000 + Math.floor(Math.random() * 32000);
      if (wasMoving && typeof saveCampusActors === 'function') saveCampusActors(scope, true);
    }
  }

  officeState.idleRoster = roster;
  if (typeof saveCampusActors === 'function') saveCampusActors(scope, false);
  return roster;
}

const ACTOR_POS_STORAGE_KEY = 'apliot.office.actors.v1';

function readActorStorageMap() {
  try {
    if (typeof localStorage === 'undefined') return {};
    const raw = localStorage.getItem(ACTOR_POS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

function loadSavedCampusActors(scope = 'all') {
  const all = readActorStorageMap();
  const entry = all[scope || 'all'];
  return entry && typeof entry === 'object' ? entry : null;
}

function saveCampusActors(scope = 'all', force = false) {
  try {
    if (typeof localStorage === 'undefined') return;
    const nowMs = Date.now();
    if (!force && (nowMs - (officeState.lastActorsSaveAt || 0)) < 2500) return;
    const key = scope || (typeof officeScope === 'function' ? officeScope() : 'all');
    const p = officeState.pet || {};
    const roster = (officeState.idleRoster || []).map(a => ({
      eng: a.eng,
      variant: a.variant || 0,
      x: Math.round(Number(a.x || 0) * 10) / 10,
      y: Math.round(Number(a.y || 0) * 10) / 10,
      spotId: a.spotId || '',
      zoneId: a.zoneId || 'main',
      facing: a.facing === -1 ? -1 : 1,
    }));
    const all = readActorStorageMap();
    all[key] = {
      savedAt: nowMs,
      pet: p.initialized ? {
        x: Math.round(Number(p.x || 260) * 10) / 10,
        y: Math.round(Number(p.y || 458) * 10) / 10,
        spotId: p.spotId || 'pet-bed',
        zoneId: p.zoneId || 'main',
        state: p.state || 'sleep',
        dir: p.dir === -1 ? -1 : 1,
      } : null,
      roster,
    };
    localStorage.setItem(ACTOR_POS_STORAGE_KEY, JSON.stringify(all));
    officeState.lastActorsSaveAt = nowMs;
  } catch {
    /* ignore storage quota failures */
  }
}

const OFFICE_BROWSER_THUMBS = {};

function assignBrowserSlotsToStations(slots, browserSlots) {
  const out = new Map();
  const running = (Array.isArray(browserSlots) ? browserSlots : []).filter(b => b && b.running && b.slot);
  if (!running.length || !Array.isArray(slots) || !slots.length) return out;
  const used = new Set();
  for (const stSlot of slots) {
    const eng = stSlot.assigned?.engine;
    if (!eng) continue;
    const match = running.find(b => b.slot === eng && !used.has(b.slot));
    if (match) {
      out.set(stSlot.station.id, match);
      used.add(match.slot);
    }
  }
  const shared = running.find(b => b.slot === 'shared' && !used.has(b.slot));
  if (shared) {
    const occ = slots.find(s => s.assigned && !out.has(s.station.id));
    if (occ) {
      out.set(occ.station.id, shared);
      used.add(shared.slot);
    }
  }
  for (const b of running) {
    if (used.has(b.slot)) continue;
    const free = slots.find(s => !out.has(s.station.id));
    if (!free) break;
    out.set(free.station.id, b);
    used.add(b.slot);
  }
  return out;
}

function syncOfficeBrowserThumbs(stationBrowserMap, t) {
  const activeSlots = new Set();
  for (const b of stationBrowserMap.values()) activeSlots.add(b.slot);
  for (const k of Object.keys(OFFICE_BROWSER_THUMBS)) {
    if (!activeSlots.has(k)) delete OFFICE_BROWSER_THUMBS[k];
  }
  if (typeof document === 'undefined' || document.hidden || page !== 'office') return;
  for (const slot of activeSlots) {
    const rec = OFFICE_BROWSER_THUMBS[slot] || (OFFICE_BROWSER_THUMBS[slot] = {
      img: null, ready: false, lastFetchAt: 0, inFlight: false, failCount: 0,
    });
    const interval = rec.failCount ? 6000 : 2600;
    if (rec.inFlight || (t - rec.lastFetchAt) < interval) continue;
    rec.inFlight = true;
    rec.lastFetchAt = t;
    const nextImg = new Image();
    nextImg.onload = () => {
      rec.inFlight = false;
      if (nextImg.naturalWidth > 0 && nextImg.naturalHeight > 0) {
        rec.img = nextImg;
        rec.ready = true;
        rec.failCount = 0;
      }
    };
    nextImg.onerror = () => {
      rec.inFlight = false;
      rec.failCount += 1;
    };
    nextImg.src = `/api/browser/frame/${encodeURIComponent(slot)}?passive=1&ts=${Date.now()}`;
  }
}

function pullIdleAgentNear(eng, targetX, targetY) {
  const roster = officeState.idleRoster;
  if (!Array.isArray(roster) || !roster.length) return null;
  let bestIdx = roster.findIndex(a => a.eng === eng);
  if (bestIdx < 0) {
    let minD = Infinity;
    roster.forEach((a, i) => {
      const d = Math.hypot(a.x - targetX, a.y - targetY);
      if (d < minD) { minD = d; bestIdx = i; }
    });
  }
  if (bestIdx >= 0) {
    const picked = roster.splice(bestIdx, 1)[0];
    return { x: picked.x, y: picked.y };
  }
  return null;
}

const BRIEFING_SPEAK_OFFSET_Y = 20;
const BRIEFING_TAIL_DEFAULT_BOTTOM = 34;

function computeBriefingSpot(cam, cvEl = null, bubEl = null) {
  const safeCam = cam || { maxX: OFFICE_W, maxY: OFFICE_H, offsetX: 0, offsetY: 0, scale: 1 };
  const scale = safeCam.scale > 0 ? safeCam.scale : 1;
  let briefWorldX = Math.max(848, (safeCam.maxX || OFFICE_W) - 54 / scale);
  let briefWorldY = Math.min((safeCam.maxY || OFFICE_H) - 32 / scale, Math.max(468, (safeCam.maxY || OFFICE_H) - 42 / scale));
  let tailBottomPx = BRIEFING_TAIL_DEFAULT_BOTTOM;
  if (cvEl && bubEl && !bubEl.classList.contains('is-closing')) {
    const cvR = cvEl.getBoundingClientRect();
    const bbR = bubEl.getBoundingClientRect();
    const overlapsVertically = bbR.top < cvR.bottom - 40 && bbR.bottom > cvR.top + 40;
    if (cvR.width > 0 && cvR.height > 0 && bbR.width > 0 && bbR.height > 0 && overlapsVertically) {
      const minFromEdge = Math.max(bbR.right + 27, cvR.right - 46);
      const clampedClientX = Math.max(bbR.right + 26, Math.min(minFromEdge, bbR.right + 46));
      briefWorldX = Math.max(810, (clampedClientX - cvR.left - (safeCam.offsetX || 0)) / scale);
      const defaultArrowClientY = bbR.bottom - 11 - BRIEFING_TAIL_DEFAULT_BOTTOM;
      const minFeetBottomPad = Math.max(18, 16 * scale);
      const maxMouthClientY = cvR.bottom - minFeetBottomPad - BRIEFING_SPEAK_OFFSET_Y * scale;
      const minMouthClientY = Math.max(bbR.top + 36, cvR.top + 48 * scale);
      const targetMouthClientY = Math.max(minMouthClientY, Math.min(defaultArrowClientY, maxMouthClientY));
      const targetFeetClientY = targetMouthClientY + BRIEFING_SPEAK_OFFSET_Y * scale;
      briefWorldY = (targetFeetClientY - cvR.top - (safeCam.offsetY || 0)) / scale;
      const maxTailBottom = Math.max(24, bbR.height - 48);
      tailBottomPx = Math.max(22, Math.min(maxTailBottom, bbR.bottom - 11 - targetMouthClientY));
    }
  }
  return { x: briefWorldX, y: briefWorldY, tailBottomPx };
}

function syncBriefingTailPosition(bubEl, tailBottomPx) {
  if (!bubEl || bubEl.classList.contains('is-closing') || !Number.isFinite(tailBottomPx)) return;
  const val = `${Math.round(tailBottomPx * 2) / 2}px`;
  if (bubEl.dataset.tailBottom !== val) {
    bubEl.dataset.tailBottom = val;
    bubEl.style.setProperty('--briefing-tail-bottom', val);
  }
}

function animateCloseOfficeBriefing(accepted = false, taskSnapshot = null) {
  if (!officeState.briefingTaskId || officeState.briefingClosing) return Promise.resolve();
  officeState.briefingClosing = true;
  if (accepted && taskSnapshot) {
    const avail = engineAvailability();
    const layout = activeOfficeLayout();
    const eng = resolveTaskEngine(taskSnapshot, avail);
    const prof = profileForEngine(layout, eng);
    const seat = officeState.seatMap?.[taskSnapshot.id];
    const cur = officeState.taskAgents?.[taskSnapshot.id] || computeBriefingSpot(officeState.camera);
    const restSpot = pickCampusReturnSpot(layout, eng);
    officeState.returningAgents = officeState.returningAgents || [];
    officeState.returningAgents.push({
      id: eng,
      x: cur.x,
      y: cur.y,
      tx: restSpot.x,
      ty: restSpot.y,
      shirt: prof.shirt,
      accessory: prof.accessory,
      variant: seat?.variant ?? prof.style_idx ?? 0,
      facing: -1,
      startedAt: performance.now(),
      popText: '✓ 已验收',
    });
  }
  const el = document.getElementById('officeBriefingBubble');
  if (el) {
    el.classList.add('is-closing');
    if (accepted) el.classList.add('is-accepted');
  }
  const reduced = Boolean(globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
  const waitMs = el && !reduced ? 220 : 0;
  return new Promise(resolve => {
    setTimeout(() => {
      officeState.briefingTaskId = '';
      officeState.briefingClosing = false;
      officeState.briefingAttachments = [];
      officeState.briefingReplyDraft = '';
      officeState.briefingUploading = false;
      resolve();
    }, waitMs);
  });
}

function closeOfficeBriefing() {
  if (!officeState.briefingTaskId || officeState.briefingClosing) return;
  const prevId = officeState.briefingTaskId;
  animateCloseOfficeBriefing(false).then(() => {
    if (officeState.selected?.id === prevId) officeState.selected = null;
    render();
  });
}

function stationAtGrid(stations, gx, gy) {
  for (const s of (stations || [])) {
    if (gx >= s.gx && gx < s.gx + 4 && gy >= s.gy && gy < s.gy + 3) return s;
  }
  return null;
}

function decorSpecOf(layout, kind) {
  if (!kind) return null;
  if (OFFICE_DECOR_CATALOG[kind]) return OFFICE_DECOR_CATALOG[kind];
  const el = typeof findCustomElement === 'function' ? findCustomElement(layout, kind) : null;
  return el ? { label: el.label, zone: el.zone || 'floor', custom: true, el } : null;
}

function isDiyDirty() {
  if (!officeState.diyMode || !officeState.diyDraft) return false;
  try {
    return JSON.stringify(officeState.diyDraft) !== JSON.stringify(savedOfficeLayout());
  } catch {
    return false;
  }
}

function pushDiyUndo() {
  if (!officeState.diyDraft) return;
  officeState.diyUndoStack.push(cloneObj(officeState.diyDraft));
  if (officeState.diyUndoStack.length > 30) officeState.diyUndoStack.shift();
  officeState.diyRedoStack = [];
}

function undoDiy() {
  if (!officeState.diyMode || !officeState.diyUndoStack.length) {
    toast('没有可撤销的操作');
    return false;
  }
  officeState.diyRedoStack.push(cloneObj(officeState.diyDraft));
  officeState.diyDraft = officeState.diyUndoStack.pop();
  officeState.diyMoveStation = '';
  officeState.diyPulse = null;
  render();
  toast('已撤销上一步装修操作');
  return true;
}

function redoDiy() {
  if (!officeState.diyMode || !officeState.diyRedoStack.length) {
    toast('没有可重做的操作');
    return false;
  }
  officeState.diyUndoStack.push(cloneObj(officeState.diyDraft));
  officeState.diyDraft = officeState.diyRedoStack.pop();
  officeState.diyMoveStation = '';
  officeState.diyPulse = null;
  render();
  toast('已重做装修操作');
  return true;
}

function triggerDiyPulse(gx, gy, wCells = 1, hCells = 1, label = '') {
  officeState.diyPulse = {
    x: gx * CELL,
    y: gy * CELL,
    w: wCells * CELL,
    h: hCells * CELL,
    label: String(label || ''),
    until: performance.now() + 1800,
  };
}

function focusOfficeWorldPoint(wx, wy, opts = {}) {
  const step = () => {
    const canvas = document.getElementById('officeCanvas');
    if (!canvas) return;
    const r = canvas.getBoundingClientRect();
    const w = Math.max(200, r.width || OFFICE_W);
    const h = Math.max(160, r.height || OFFICE_H);
    const vp = officeState.viewport;
    let nextZ = clampOfficeZoom(vp.targetZoom || vp.zoom || 1);
    const minZ = opts.minZoom || 0.88;
    const maxZ = opts.maxZoom || 1.35;
    if (nextZ < minZ) nextZ = minZ;
    if (nextZ > maxZ) nextZ = maxZ;
    const m = getCameraBaseMetrics(w, h);
    const newScale = m.baseScale * nextZ;
    const target = clampOfficePan(
      (w / 2 - m.coreCenterBaseX) / newScale + (OFFICE_W / 2 - wx),
      (h / 2 - m.coreCenterBaseY) / newScale + (OFFICE_FRAME_CENTER_Y - wy),
      nextZ,
    );
    vp.targetZoom = nextZ;
    vp.targetPanX = target.x;
    vp.targetPanY = target.y;
    if (opts.immediate) {
      vp.zoom = nextZ;
      vp.panX = target.x;
      vp.panY = target.y;
    }
    syncOfficeZoomHud();
  };
  step();
  if (typeof requestAnimationFrame === 'function') requestAnimationFrame(step);
}

function enterDiyMode() {
  officeState.diyScope = officeScope();
  officeState.diyDraft = cloneObj(savedOfficeLayout());
  officeState.diyMode = true;
  officeState.diyUndoStack = [];
  officeState.diyRedoStack = [];
  officeState.diyDrag = null;
  officeState.diyPulse = null;
  officeState.diyForkedFrom = '';
  officeState.previewSkin = null;
  officeState.publishDraft = null;
  officeState.briefingTaskId = '';
  officeState.briefingClosing = false;
  officeState.briefingDimAlpha = 0;
  officeState.briefingAttachments = [];
  officeState.briefingReplyDraft = '';
  officeState.preferredSlotIdx = null;
  officeState.theaterOpen = false;
  officeState.floatDrawerOpen = false;
  if (typeof setCtxPanelOpen === 'function' && isCtxPanelOpen()) setCtxPanelOpen(false);
  officeState.diyMoveStation = '';
  officeState.diySelectedDecorId = '';
  const sts = officeState.diyDraft.stations || [];
  if (!sts.some(s => s.id === officeState.diyEditStation) && sts[0]) {
    officeState.diyEditStation = sts[0].id;
  }
  if (officeState.diyEditProfile !== 'ceo' && !officeState.diyDraft.profiles?.[officeState.diyEditProfile]) {
    officeState.diyEditProfile = 'codex';
  }
  render();
}

function exitDiyMode() {
  officeState.diyMode = false;
  officeState.diyDraft = null;
  officeState.diyUndoStack = [];
  officeState.diyRedoStack = [];
  officeState.diyDrag = null;
  officeState.diyPulse = null;
  officeState.diyMoveStation = '';
  officeState.diySelectedDecorId = '';
  officeState.floatDrawerOpen = false;
  resetOfficeViewport(false);
  render();
}

function findFreeStationSpot(stations) {
  const preferred = [
    [6, 2], [12, 2], [18, 2],
    [6, 8], [12, 8], [18, 8],
    [6, 5], [12, 5], [18, 5],
  ];
  for (const [gx, gy] of preferred) {
    if (!stations.some(s => stationsOverlap(s, { gx, gy }))) return { gx, gy };
  }
  for (let gy = 2; gy <= 9; gy++) {
    for (let gx = 5; gx <= 19; gx++) {
      if (!stations.some(s => stationsOverlap(s, { gx, gy }))) return { gx, gy };
    }
  }
  return null;
}

function addDiyStation(draft) {
  draft.stations = draft.stations || [];
  if (draft.stations.length >= 9) {
    toast('当前画布最多支持 9 个公共工位');
    return false;
  }
  const spot = findFreeStationSpot(draft.stations);
  if (!spot) {
    toast('房间网格空间已满，请调整现有工位留出空位');
    return false;
  }
  pushDiyUndo();
  let n = draft.stations.length + 1;
  while (draft.stations.some(s => s.id === 'ws-' + n)) n++;
  const sid = 'ws-' + n;
  const candidateLabels = ['工位 A1', '工位 A2', '工位 A3', '工位 B1', '工位 B2', '工位 B3', '工位 C1', '工位 C2', '工位 C3'];
  const usedLabels = new Set(draft.stations.map(s => s.label));
  const lbl = candidateLabels.find(name => !usedLabels.has(name)) || `工位 X${n}`;
  draft.stations.push({ id: sid, label: lbl, gx: spot.gx, gy: spot.gy });
  officeState.diyEditStation = sid;
  officeState.diyMoveStation = '';
  triggerDiyPulse(spot.gx, spot.gy, 4, 3, `✓ 新增 ${lbl}`);
  focusOfficeWorldPoint(spot.gx * CELL + 80, spot.gy * CELL + 60);
  toast(`已增设 ${lbl} (${spot.gx}, ${spot.gy})`);
  return true;
}

function toggleDiyCampusZone(draft, slot, forceEnable = false) {
  const meta = OFFICE_ZONE_SLOTS[slot];
  if (!draft || !meta) return false;
  draft.zones = Array.isArray(draft.zones) ? draft.zones : [];
  const idx = draft.zones.findIndex(z => z.id === slot);
  if (idx >= 0) {
    if (forceEnable) {
      focusOfficeWorldPoint(meta.focusX, meta.focusY, { minZoom: 0.68, maxZoom: 1.0 });
      return true;
    }
    pushDiyUndo();
    const removed = draft.zones.splice(idx, 1)[0];
    const vp = officeState.viewport;
    vp.targetZoom = clampOfficeZoom(vp.targetZoom, draft);
    vp.zoom = clampOfficeZoom(vp.zoom, draft);
    const p = clampOfficePan(vp.panX, vp.panY, vp.zoom);
    vp.panX = vp.targetPanX = p.x;
    vp.panY = vp.targetPanY = p.y;
    syncOfficeZoomHud();
    toast(`已收起「${removed.label || meta.defaultLabel}」`);
    return true;
  }
  pushDiyUndo();
  draft.zones.push({ id: slot, label: meta.defaultLabel, kind: meta.defaultKind });
  focusOfficeWorldPoint(meta.focusX, meta.focusY, { minZoom: 0.68, maxZoom: 1.0 });
  toast(`已扩建「${meta.defaultLabel}」，可改名或切换功能类型`);
  return true;
}

async function saveDiyLayout(reset = false) {
  if (officeState.diyBusy) return;
  officeState.diyBusy = true;
  try {
    const scope = officeScope();
    const prev = currentSavePreviousVersion();
    const payload = reset
      ? { scope, previous_version: prev, reset: true }
      : { scope, previous_version: prev, layout: officeState.diyDraft };
    const res = await api('/api/office/layout', payload);
    if (res.office_layouts) data.office_layouts = res.office_layouts;
    officeState.diyMode = false;
    officeState.diyDraft = null;
    officeState.diyUndoStack = [];
    officeState.diyRedoStack = [];
    officeState.diyDrag = null;
    officeState.diyPulse = null;
    officeState.diyMoveStation = '';
    resetOfficeViewport(false);
    toast(reset ? '已恢复官方默认工作室布局' : '已保存办公室装修方案');
    render();
  } catch (err) {
    toast(err.message || '保存装修失败');
    if (err.status === 409) await refresh();
  } finally {
    officeState.diyBusy = false;
  }
}

function handleDiyGridClick(gx, gy) {
  const draft = officeState.diyDraft;
  if (!draft) return;

  if (officeState.diyTab === 'stations') {
    if (officeState.diyMoveStation) {
      const st = (draft.stations || []).find(s => s.id === officeState.diyMoveStation);
      if (!st) return;
      if (gx < 5 || gx > 19 || gy < 2 || gy > 9) {
        toast('工位须在主工作区网格内（X: 5–19，Y: 2–9）');
        return;
      }
      if (isStationOverlap(draft.stations, st.id, gx, gy)) {
        toast('工位之间请至少留出过道，不可重叠');
        return;
      }
      pushDiyUndo();
      st.gx = gx;
      st.gy = gy;
      officeState.diyMoveStation = '';
      triggerDiyPulse(gx, gy, 4, 3, st.label);
      toast(`已移动 ${st.label} 到 (${gx}, ${gy})`);
      render();
      return;
    }
    const clickedSt = stationAtGrid(draft.stations, gx, gy);
    if (clickedSt) {
      officeState.diyEditStation = clickedSt.id;
      triggerDiyPulse(clickedSt.gx, clickedSt.gy, 4, 3, clickedSt.label);
      render();
      return;
    }
    toast('直接拖动画布上的工位即可挪位，或选中工位后点「在画布点击挪位」');
    return;
  }

  if (officeState.diyTab !== 'decor') {
    const clickedSt = stationAtGrid(draft.stations, gx, gy);
    if (clickedSt) {
      officeState.diyEditStation = clickedSt.id;
      triggerDiyPulse(clickedSt.gx, clickedSt.gy, 4, 3, clickedSt.label);
    } else {
      toast('请先切换到「摆件」或「工位」标签再编辑画布格点');
    }
    return;
  }

  const existingIdx = (draft.decor || []).findIndex(d => d.gx === gx && d.gy === gy);
  if (officeState.diyActiveTool === 'move') {
    if (existingIdx >= 0) {
      const hitD = draft.decor[existingIdx];
      officeState.diySelectedDecorId = hitD.id;
      const spec = decorSpecOf(draft, hitD.kind);
      triggerDiyPulse(gx, gy, 1, 1, spec?.label || hitD.kind);
      render();
    } else {
      officeState.diySelectedDecorId = '';
      render();
    }
    return;
  }

  if (officeState.diyActiveTool === 'erase') {
    if (existingIdx >= 0) {
      pushDiyUndo();
      const removed = draft.decor.splice(existingIdx, 1)[0];
      const spec = decorSpecOf(draft, removed.kind);
      toast(`已移除 ${spec?.label || removed.kind}`);
      render();
    } else {
      toast('该网格当前没有摆件');
    }
    return;
  }

  const tool = officeState.diyActiveTool;
  const spec = decorSpecOf(draft, tool);
  if (!spec) return;

  if (spec.zone === 'wall' && gy !== 1) {
    toast('墙面挂件请放在墙面第 1 行（顶部墙区）');
    return;
  }
  if (spec.zone !== 'wall' && (gy < 2 || gy > 11)) {
    toast('地面摆件请放在地板网格（Y: 2–11）');
    return;
  }

  if (spec.zone === 'rug') {
    const sameRugIdx = draft.decor.findIndex(d => d.gx === gx && d.gy === gy && decorSpecOf(draft, d.kind)?.zone === 'rug');
    if (sameRugIdx >= 0) {
      pushDiyUndo();
      draft.decor.splice(sameRugIdx, 1);
      render();
      return;
    }
  } else {
    if (existingIdx >= 0 && decorSpecOf(draft, draft.decor[existingIdx].kind)?.zone !== 'rug') {
      pushDiyUndo();
      draft.decor.splice(existingIdx, 1);
      toast('已移除原位置摆件');
      render();
      return;
    }
    if (spec.zone !== 'wall' && stationContainsCell(draft.stations || [], gx, gy)) {
      toast('不能直接放在办公桌下方，请选走道或工位旁');
      return;
    }
  }

  if (draft.decor.length >= 24) {
    toast('工作室最多摆 24 件物品，可先移除一些');
    return;
  }

  pushDiyUndo();
  const did = 'd-' + Date.now().toString(36).slice(-5);
  draft.decor.push({
    id: did,
    kind: tool,
    gx,
    gy,
  });
  officeState.diySelectedDecorId = did;
  triggerDiyPulse(gx, gy, 1, 1, spec.label);
  render();
}

/* ============================================================================
   Canvas Drawing Helpers & Scene Layers (L0 -> L6)
   ============================================================================ */

function roundRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath();
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, r);
  } else {
    ctx.rect(x, y, w, h);
  }
}

function pxText(ctx, text, x, y, maxW) {
  if (!text) return '';
  let s = String(text);
  if (maxW && ctx.measureText(s).width > maxW) {
    while (s.length > 1 && ctx.measureText(s + '…').width > maxW) {
      s = s.slice(0, -1);
    }
    s += '…';
  }
  ctx.fillText(s, x, y);
  return s;
}

function drawBubble(ctx, x, y, text, tone, t) {
  const bob = Math.sin(t / 280) * 2.2;
  const by = Math.max(OFFICE_FRAME_TOP + 6, y + bob);
  ctx.save();
  ctx.font = 'bold 10px "PingFang SC", system-ui, sans-serif';
  const tw = ctx.measureText(text).width;
  const bw = Math.min(176, Math.max(78, tw + 18));
  const bx = Math.max(-300, Math.min(OFFICE_W + 300 - bw, x - bw / 2));
  const bg = tone === 'warn' ? '#FFFBEB' : tone === 'ok' ? '#ECFDF5' : '#EFF6FF';
  const bd = tone === 'warn' ? '#D97706' : tone === 'ok' ? '#059669' : '#2563EB';
  const fg = tone === 'warn' ? '#92400E' : tone === 'ok' ? '#065F46' : '#1E40AF';

  ctx.fillStyle = 'rgba(15, 23, 42, 0.16)';
  roundRectPath(ctx, bx + 2, by + 2, bw, 20, 6);
  ctx.fill();

  ctx.fillStyle = bg;
  ctx.strokeStyle = bd;
  ctx.lineWidth = 1.5;
  roundRectPath(ctx, bx, by, bw, 20, 6);
  ctx.fill();
  ctx.stroke();

  const px = Math.max(bx + 10, Math.min(bx + bw - 10, x));
  ctx.fillStyle = bd;
  ctx.fillRect(px - 3, by + 20, 6, 4);
  ctx.fillStyle = bg;
  ctx.fillRect(px - 2, by + 19, 4, 3);

  ctx.fillStyle = fg;
  ctx.textAlign = 'center';
  pxText(ctx, text, bx + bw / 2, by + 13.5, bw - 10);
  ctx.restore();
}

function drawOfficeWindow(ctx, wallType, lightMode, t, wx, wy, ww, wh, seed) {
  ctx.fillStyle = wallType === 'slate' || wallType === 'navy' ? '#475569' : '#785233';
  ctx.fillRect(wx - 4, wy - 4, ww + 8, wh + 8);
  if (lightMode === 'night') {
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(wx, wy, ww, wh);
    ctx.fillStyle = '#FDE68A';
    for (let i = 0; i < 6; i++) {
      const sx = wx + 8 + ((i * 23 + seed * 11) % Math.max(8, ww - 16));
      const sy = wy + 8 + ((i * 17 + seed * 7) % Math.max(8, wh - 20));
      if (Math.sin(t / 500 + i + seed) > -0.3) ctx.fillRect(sx, sy, 2, 2);
    }
    if (seed === 1 || seed === 3 || seed === 5) {
      ctx.fillStyle = '#FEF08A';
      ctx.fillRect(wx + ww - 22, wy + 8, 10, 10);
      ctx.fillStyle = '#0F172A';
      ctx.fillRect(wx + ww - 18, wy + 9, 7, 7);
    }
  } else if (lightMode === 'sunset') {
    const grad = ctx.createLinearGradient(0, wy, 0, wy + wh);
    grad.addColorStop(0, '#7C3AED');
    grad.addColorStop(0.55, '#F97316');
    grad.addColorStop(1, '#FDE047');
    ctx.fillStyle = grad;
    ctx.fillRect(wx, wy, ww, wh);
    ctx.fillStyle = '#FEF3C7';
    ctx.fillRect(wx + ww / 2 - 8, wy + wh - 16, 16, 10);
  } else {
    ctx.fillStyle = '#93C5FD';
    ctx.fillRect(wx, wy, ww, wh);
    ctx.fillStyle = '#E0F2FE';
    ctx.fillRect(wx, wy + wh - 16, ww, 16);
    const cx = wx + 8 + Math.floor(((t / 90 + seed * 35) % Math.max(12, ww - 24)));
    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(cx, wy + 12, 18, 6);
    ctx.fillRect(cx + 4, wy + 8, 10, 5);
  }
  ctx.fillStyle = lightMode === 'night' ? '#1E293B' : 'rgba(51, 65, 85, 0.28)';
  const sillEnd = wx + ww - 16;
  for (let bx = wx + 4, idx = 0; bx < sillEnd; bx += 18, idx++) {
    const bh = 11 + ((idx * 5 + seed * 3) % 10);
    ctx.fillRect(bx, wy + wh - bh, 13, bh);
  }
  ctx.fillStyle = wallType === 'slate' || wallType === 'navy' ? '#475569' : '#785233';
  ctx.fillRect(wx + ww / 2 - 1, wy, 3, wh);
  ctx.fillRect(wx, wy + wh / 2 - 1, ww, 3);
  if (lightMode !== 'night') {
    ctx.fillStyle = lightMode === 'sunset' ? 'rgba(251, 146, 60, 0.11)' : 'rgba(255, 251, 235, 0.22)';
    ctx.beginPath();
    ctx.moveTo(wx, 82);
    ctx.lineTo(wx + ww, 82);
    ctx.lineTo(wx + ww + 28, 136);
    ctx.lineTo(wx + 18, 136);
    ctx.closePath();
    ctx.fill();
  }
}

const MAIN_STUDIO_RECT = {
  left: 0,
  right: 960,
  roofTop: -34,
  wallTop: -14,
  floorTop: 82,
  bottom: 528,
};

const NORTH_CEO_RECT = {
  id: 'north',
  x: 0,
  w: 960,
  roofTop: -314,
  wallTop: -294,
  floorTop: -206,
  bottom: -24,
};
const NORTH_DOOR_X = 414;
const NORTH_DOOR_W = 88;
const WEST_DOOR_Y = 186;
const WEST_DOOR_H = 48;
const EAST_DOOR_Y = 194;
const EAST_DOOR_H = 48;

function getWingRect(slot) {
  if (slot === 'west') return { id: 'west', x: -316, y: -14, w: 306, h: 542, wallTop: -14, floorTop: 82, roofTop: -34 };
  if (slot === 'east') return { id: 'east', x: 970, y: -14, w: 306, h: 542, wallTop: -14, floorTop: 82, roofTop: -34 };
  return { id: 'south', x: 0, y: 538, w: 960, h: 196, wallTop: 538, floorTop: 538, roofTop: 538 };
}

function drawWallAndFloorRegion(ctx, rx, ry, rw, rh, wallTop, floorTop, layout, pal, lightMode) {
  const wallType = layout.wall || pal.wall;
  const wallBg = pal.wallBg || ({ cream: '#F5EFE4', slate: '#1E293B', brick: '#F6EDE4', navy: '#0F1B30' }[wallType] || '#F5EFE4');
  const wallTrim = pal.wallTrim || ({ cream: '#DFD2BD', slate: '#334155', brick: '#D6B8A6', navy: '#1E3A5F' }[wallType] || '#DFD2BD');
  const isDarkRoom = Boolean(pal.isDark || pal.atc || wallType === 'slate' || wallType === 'navy');
  const wallH = Math.max(0, floorTop - wallTop);
  const floorH = Math.max(40, (ry + rh) - floorTop);

  ctx.save();
  ctx.beginPath();
  ctx.rect(rx, ry, rw, rh);
  ctx.clip();

  if (wallH >= 16) {
    ctx.fillStyle = wallBg;
    ctx.fillRect(rx, wallTop, rw, wallH);
    const wallPattern = pal.wallPattern || (wallType === 'brick' ? 'brick' : (wallType === 'slate' || wallType === 'navy' ? 'panel' : 'solid'));
    if (wallPattern === 'brick') {
      ctx.fillStyle = isDarkRoom ? 'rgba(255, 255, 255, 0.05)' : 'rgba(180, 120, 90, 0.14)';
      const brickStartX = Math.floor(rx / 36) * 36 - 36;
      for (let y = wallTop + 6; y < floorTop - 6; y += 14) {
        const offset = ((Math.round((y - wallTop) / 14)) % 2) * 18;
        for (let x = brickStartX + offset; x < rx + rw; x += 36) ctx.fillRect(x, y, 32, 10);
      }
    } else if (wallPattern === 'panel') {
      ctx.fillStyle = isDarkRoom ? 'rgba(255,255,255,0.035)' : 'rgba(15,23,42,0.05)';
      const seamStart = Math.floor(rx / 40) * 40;
      for (let x = seamStart; x < rx + rw; x += 40) ctx.fillRect(x, wallTop, 1, wallH - 4);
    } else if (wallPattern === 'wainscot') {
      ctx.fillStyle = wallTrim;
      ctx.fillRect(rx, floorTop - 34, rw, 28);
      ctx.fillStyle = 'rgba(15, 23, 42, 0.08)';
      const seamStart = Math.floor(rx / 48) * 48;
      for (let x = seamStart; x < rx + rw; x += 48) ctx.fillRect(x, floorTop - 32, 2, 24);
    }
    ctx.fillStyle = wallTrim;
    ctx.fillRect(rx, floorTop - 6, rw, 6);
    ctx.fillStyle = 'rgba(15, 23, 42, 0.14)';
    ctx.fillRect(rx, floorTop, rw, 5);
  }

  const floorType = pal.floorPattern || layout.floor || pal.floor;
  const floorBg = pal.floorBg || (floorType === 'checker' ? '#EAE5DB' : floorType === 'terrazzo' ? '#F3F1EC' : floorType === 'tech-grid' ? '#111827' : '#EEDEC7');
  const floorAcc = pal.floorAccent || (floorType === 'checker' ? '#D5D0C6' : floorType === 'oak' ? '#E7D3B5' : '#1F2937');
  if (floorType === 'oak') {
    ctx.fillStyle = floorBg;
    ctx.fillRect(rx, floorTop, rw, floorH);
    const colStart = Math.floor(rx / 64) * 64 - 64;
    for (let y = floorTop; y < ry + rh; y += 20) {
      ctx.fillStyle = (Math.round((y - floorTop) / 20) % 2) === 1 ? floorAcc : floorBg;
      ctx.fillRect(rx, y, rw, 19);
      ctx.fillStyle = isDarkRoom ? 'rgba(255,255,255,0.05)' : 'rgba(146, 98, 57, 0.13)';
      ctx.fillRect(rx, y + 19, rw, 1);
      const stagger = (Math.round((y - floorTop) / 20) % 2) ? 32 : 0;
      for (let x = colStart + stagger; x < rx + rw; x += 64) ctx.fillRect(x, y, 1, 19);
    }
  } else if (floorType === 'checker') {
    const gxStart = Math.floor(rx / CELL);
    const gxEnd = Math.ceil((rx + rw) / CELL);
    const gyStart = Math.floor(floorTop / CELL);
    const gyEnd = Math.ceil((ry + rh) / CELL);
    for (let gy = gyStart; gy < gyEnd; gy++) {
      for (let gx = gxStart; gx < gxEnd; gx++) {
        ctx.fillStyle = (((gx + gy) % 2) + 2) % 2 === 0 ? floorBg : floorAcc;
        ctx.fillRect(gx * CELL, gy * CELL, CELL, CELL);
      }
    }
  } else if (floorType === 'terrazzo') {
    ctx.fillStyle = floorBg;
    ctx.fillRect(rx, floorTop, rw, floorH);
    const specks = ['#D97706', '#2563EB', '#059669', '#94A3B8', '#E11D48'];
    const tx0 = Math.floor(rx / 480) * 480;
    const ty0 = Math.floor(floorTop / 420) * 420;
    for (let bx = tx0; bx < rx + rw; bx += 480) {
      for (let by = ty0; by < ry + rh; by += 420) {
        for (let i = 0; i < 84; i++) {
          const sx = bx + ((i * 137) % 468) + 6;
          const sy = by + ((i * 89) % 408) + 6;
          if (sy >= floorTop) {
            ctx.fillStyle = specks[i % specks.length] + '55';
            ctx.fillRect(sx, sy, (i % 3) + 2, (i % 2) + 2);
          }
        }
      }
    }
  } else {
    ctx.fillStyle = floorBg || (pal.atc ? '#0B1120' : '#111827');
    ctx.fillRect(rx, floorTop, rw, floorH);
    ctx.strokeStyle = pal.atc ? 'rgba(59,130,246,0.16)' : (isDarkRoom ? 'rgba(148,163,184,0.11)' : 'rgba(15,23,42,0.08)');
    ctx.lineWidth = 1;
    const xStart = Math.floor(rx / CELL) * CELL;
    for (let x = xStart; x <= rx + rw; x += CELL) {
      ctx.beginPath(); ctx.moveTo(x, floorTop); ctx.lineTo(x, ry + rh); ctx.stroke();
    }
    const yStart = Math.floor(floorTop / CELL) * CELL;
    for (let y = yStart; y <= ry + rh; y += CELL) {
      ctx.beginPath(); ctx.moveTo(rx, y); ctx.lineTo(rx + rw, y); ctx.stroke();
    }
  }

  if (lightMode === 'night' && !pal.atc) {
    ctx.fillStyle = 'rgba(15, 23, 42, 0.16)';
    ctx.fillRect(rx, floorTop, rw, floorH);
  }
  ctx.restore();
}

function drawStudioRoofAndBorder(ctx, x, y, w, h, roofTop, layout, pal, options = {}) {
  const wallType = layout.wall || pal.wall;
  const isDarkRoom = Boolean(pal.isDark || pal.atc || wallType === 'slate' || wallType === 'navy');
  const wallTrim = pal.wallTrim || (isDarkRoom ? '#334155' : '#DFD2BD');
  const roofFill = isDarkRoom ? '#1E293B' : '#475569';
  const roofHi = isDarkRoom ? '#334155' : '#64748B';
  const borderCol = isDarkRoom ? '#334155' : '#8C6D4F';

  ctx.fillStyle = isDarkRoom ? 'rgba(2, 6, 23, 0.44)' : 'rgba(20, 46, 24, 0.16)';
  roundRectPath(ctx, x + 5, roofTop + 5, w, (y + h) - roofTop, 9); ctx.fill();

  const fasciaH = y - roofTop;
  if (fasciaH >= 10) {
    ctx.fillStyle = roofFill;
    ctx.fillRect(x, roofTop, w, fasciaH);
    ctx.fillStyle = roofHi;
    ctx.fillRect(x, roofTop, w, 4);
    ctx.fillStyle = wallTrim;
    ctx.fillRect(x, y - 3, w, 3);
    const skylightCount = w > 700 ? 3 : 1;
    const skySpan = w / (skylightCount + 1);
    for (let i = 1; i <= skylightCount; i++) {
      const sx = Math.round(x + skySpan * i - 44);
      ctx.fillStyle = '#0F172A';
      ctx.fillRect(sx, roofTop + 5, 88, Math.max(6, fasciaH - 10));
      ctx.fillStyle = pal.atc ? 'rgba(56, 189, 248, 0.45)' : isDarkRoom ? 'rgba(125, 211, 252, 0.30)' : 'rgba(186, 230, 253, 0.65)';
      ctx.fillRect(sx + 2, roofTop + 7, 84, Math.max(3, fasciaH - 14));
    }
  }

  ctx.strokeStyle = borderCol;
  ctx.lineWidth = 4;
  ctx.strokeRect(x + 2, roofTop + 2, w - 4, (y + h) - roofTop - 4);

  if (options.doorBottom) {
    ctx.fillStyle = isDarkRoom ? '#1E293B' : '#E7D8C5';
    ctx.fillRect(422, y + h - 6, 116, 10);
    ctx.fillStyle = '#38BDF8';
    ctx.fillRect(426, y + h - 4, 50, 3);
    ctx.fillRect(484, y + h - 4, 50, 3);
  }
  if (options.doorNorth) {
    const dx = NORTH_DOOR_X;
    const dw = NORTH_DOOR_W;
    ctx.fillStyle = isDarkRoom ? '#1E293B' : '#78350F';
    roundRectPath(ctx, dx - 4, roofTop, dw + 8, 96 - roofTop, 6);
    ctx.fill();
    ctx.fillStyle = pal.floorBg || (isDarkRoom ? '#111827' : '#EEDEC7');
    ctx.fillRect(dx + 2, roofTop + 6, dw - 4, 92 - roofTop);
    ctx.fillStyle = pal.ceoCarpet || (isDarkRoom ? '#1E3A8A' : '#991B1B');
    ctx.fillRect(dx + 18, roofTop + 4, dw - 36, 94 - roofTop);
    ctx.fillStyle = isDarkRoom ? '#3B82F6' : '#F59E0B';
    ctx.fillRect(dx + 18, roofTop + 4, 2, 94 - roofTop);
    ctx.fillRect(dx + dw - 20, roofTop + 4, 2, 94 - roofTop);
    ctx.fillStyle = 'rgba(186, 230, 253, 0.38)';
    ctx.fillRect(dx + 4, 8, 12, 74);
    ctx.fillRect(dx + dw - 16, 8, 12, 74);
    ctx.strokeStyle = isDarkRoom ? '#60A5FA' : '#D97706';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(dx + 2, 6, dw - 4, 78);
  }
  if (options.doorWest) {
    ctx.fillStyle = pal.floorBg || '#EEDEC7';
    ctx.fillRect(x - 4, WEST_DOOR_Y, 10, WEST_DOOR_H);
  }
  if (options.doorEast) {
    ctx.fillStyle = pal.floorBg || '#EEDEC7';
    ctx.fillRect(x + w - 6, EAST_DOOR_Y, 10, EAST_DOOR_H);
  }
}

function drawPixelTree(ctx, cx, cy, isDark = false, variant = 0) {
  ctx.fillStyle = isDark ? 'rgba(0,0,0,0.35)' : 'rgba(20,83,45,0.20)';
  ctx.beginPath(); ctx.ellipse(cx, cy + 14, 15, 5, 0, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#78350F';
  ctx.fillRect(cx - 3, cy + 1, 6, 13);
  const cDark = isDark ? '#14532D' : (variant % 2 ? '#15803D' : '#166534');
  const cMid = isDark ? '#166534' : (variant % 2 ? '#22C55E' : '#16A34A');
  const cTop = isDark ? '#22C55E' : '#86EFAC';
  roundRectPath(ctx, cx - 15, cy - 15, 30, 19, 8);
  ctx.fillStyle = cDark; ctx.fill();
  roundRectPath(ctx, cx - 12, cy - 22, 24, 16, 7);
  ctx.fillStyle = cMid; ctx.fill();
  ctx.fillStyle = cTop;
  ctx.fillRect(cx - 7, cy - 19, 9, 5);
  ctx.fillRect(cx + 3, cy - 15, 5, 4);
}

function drawPixelShrub(ctx, x, y, w = 26, isDark = false, flowers = true) {
  ctx.fillStyle = isDark ? '#14532D' : '#16A34A';
  roundRectPath(ctx, x, y, w, 12, 6); ctx.fill();
  ctx.fillStyle = isDark ? '#166534' : '#4ADE80';
  ctx.fillRect(x + 4, y + 2, w - 8, 5);
  if (flowers) {
    ctx.fillStyle = '#FDE047'; ctx.fillRect(x + 6, y + 4, 3, 3);
    ctx.fillStyle = '#FB7185'; ctx.fillRect(x + w - 10, y + 5, 3, 3);
  }
}

function drawPixelFloorAndWalls(ctx, layout, pal, lightMode, t, cam) {
  const minX = Math.floor(cam?.minX ?? -360);
  const maxX = Math.ceil(cam?.maxX ?? 1320);
  const minY = Math.floor(cam?.minY ?? -120);
  const maxY = Math.ceil(cam?.maxY ?? 760);
  const spanW = Math.max(2000, maxX - minX);
  const spanH = Math.max(1050, maxY - minY);
  const wallType = layout.wall || pal.wall;
  const isDarkRoom = Boolean(pal.isDark || pal.atc || wallType === 'slate' || wallType === 'navy');
  const zones = layout?.zones || [];

  // L0a: Park Courtyard / Lawn Ground around buildings (replaces bare void!)
  if (pal.atc) {
    ctx.fillStyle = '#070E1C';
    ctx.fillRect(minX, minY, spanW, spanH);
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.12)';
    ctx.lineWidth = 1;
    for (let gx = Math.floor(minX / 80) * 80; gx <= maxX; gx += 80) {
      ctx.beginPath(); ctx.moveTo(gx, minY); ctx.lineTo(gx, maxY); ctx.stroke();
    }
    for (let gy = Math.floor(minY / 80) * 80; gy <= maxY; gy += 80) {
      ctx.beginPath(); ctx.moveTo(minX, gy); ctx.lineTo(maxX, gy); ctx.stroke();
    }
  } else {
    const lawnA = isDarkRoom ? '#11221B' : '#B7D39B';
    const lawnB = isDarkRoom ? '#0D1B15' : '#ACCA8E';
    const stripeH = 32;
    const y0 = Math.floor(minY / stripeH) * stripeH;
    for (let y = y0; y <= maxY; y += stripeH) {
      ctx.fillStyle = (Math.round(y / stripeH) % 2 === 0) ? lawnA : lawnB;
      ctx.fillRect(minX, y, spanW, stripeH);
    }
    ctx.fillStyle = isDarkRoom ? 'rgba(74, 222, 128, 0.12)' : 'rgba(21, 128, 61, 0.16)';
    for (let gy = Math.floor(minY / 48) * 48; gy <= maxY; gy += 48) {
      for (let gx = Math.floor(minX / 48) * 48; gx <= maxX; gx += 48) {
        ctx.fillRect(gx + 8, gy + 12, 2, 3);
        ctx.fillRect(gx + 28, gy + 30, 2, 2);
      }
    }
    // Stone garden perimeter walkway framing north & south sides
    ctx.fillStyle = isDarkRoom ? '#25313D' : '#DED6C6';
    roundRectPath(ctx, -330, 526, 1620, 20, 4); ctx.fill();
    roundRectPath(ctx, 418, 526, 124, 224, 6); ctx.fill();
    // North park strip trees & garden hedges framing North CEO Wing
    if (minY < -30) {
      drawPixelTree(ctx, -150, -140, isDarkRoom, 0);
      drawPixelTree(ctx, -240, -250, isDarkRoom, 1);
      drawPixelTree(ctx, 1100, -140, isDarkRoom, 0);
      drawPixelTree(ctx, 1190, -250, isDarkRoom, 1);
      if (minY < -314) {
        drawPixelTree(ctx, 165, -334, isDarkRoom, 0);
        drawPixelTree(ctx, 795, -334, isDarkRoom, 1);
      }
    }
  }

  // L0b: Framed Main 1F Studio Building (0..960, -34..528)
  const B = MAIN_STUDIO_RECT;
  const bw = B.right - B.left;
  const bh = B.bottom - B.wallTop;
  drawWallAndFloorRegion(ctx, B.left + 3, B.wallTop, bw - 6, bh - 3, B.wallTop, B.floorTop, layout, pal, lightMode);
  drawStudioRoofAndBorder(ctx, B.left, B.wallTop, bw, bh, B.roofTop, layout, pal, {
    doorBottom: true,
    doorNorth: true,
    doorWest: zones.some(z => z.id === 'west'),
    doorEast: zones.some(z => z.id === 'east'),
  });

  if (minY < -326) {
    const labelText = `VEECO STUDIO · 北翼 CEO 办公室 + 1F 主办公区${zones.length ? ` (+${zones.length} 园区设施)` : ''}`;
    ctx.font = 'bold 10px "PingFang SC", sans-serif';
    const tw = Math.min(360, ctx.measureText(labelText).width + 24);
    ctx.fillStyle = isDarkRoom ? 'rgba(15, 23, 42, 0.90)' : 'rgba(255, 255, 255, 0.92)';
    roundRectPath(ctx, 480 - tw / 2, -346, tw, 20, 99); ctx.fill();
    ctx.strokeStyle = isDarkRoom ? 'rgba(148, 163, 184, 0.28)' : 'rgba(20, 83, 45, 0.22)';
    ctx.lineWidth = 1; ctx.stroke();
    ctx.fillStyle = isDarkRoom ? '#E2E8F0' : '#1F2937';
    ctx.textAlign = 'center';
    ctx.fillText(labelText, 480, -332.5);
  }

  // Core studio back-wall windows
  drawOfficeWindow(ctx, wallType, lightMode, t, 64, 14, 88, 52, 1);
  drawOfficeWindow(ctx, wallType, lightMode, t, 542, 14, 90, 52, 2);
}

function drawWingHeaderPlaque(ctx, rx, ry, rw, title, isDarkRoom) {
  ctx.fillStyle = isDarkRoom ? 'rgba(15, 23, 42, 0.90)' : 'rgba(255, 251, 245, 0.94)';
  roundRectPath(ctx, rx + rw / 2 - 86, ry, 172, 22, 6); ctx.fill();
  ctx.strokeStyle = isDarkRoom ? '#475569' : '#D6C7B2';
  ctx.lineWidth = 1.2; ctx.stroke();
  ctx.fillStyle = isDarkRoom ? '#F8FAFC' : '#1E293B';
  ctx.font = 'bold 10px "PingFang SC", sans-serif'; ctx.textAlign = 'center';
  pxText(ctx, title, rx + rw / 2, ry + 14.5, 160);
}

function drawCafeWovenCarpet(ctx, rx, ry, rw, rh, isDarkRoom) {
  ctx.save();
  ctx.fillStyle = isDarkRoom ? 'rgba(0, 0, 0, 0.28)' : 'rgba(15, 23, 42, 0.12)';
  roundRectPath(ctx, rx, ry + 3, rw, rh, 8); ctx.fill();

  ctx.fillStyle = isDarkRoom ? '#472B1F' : '#E8D5B7';
  roundRectPath(ctx, rx, ry, rw, rh, 8); ctx.fill();
  ctx.strokeStyle = isDarkRoom ? '#2A1811' : '#B58958';
  ctx.lineWidth = 2; ctx.stroke();

  ctx.fillStyle = isDarkRoom ? '#5A3728' : '#DEC39B';
  roundRectPath(ctx, rx + 5, ry + 5, rw - 10, rh - 10, 5); ctx.fill();

  ctx.fillStyle = isDarkRoom ? '#43281D' : '#EAD9BE';
  roundRectPath(ctx, rx + 11, ry + 11, rw - 22, rh - 22, 3); ctx.fill();

  ctx.strokeStyle = isDarkRoom ? '#8D5B3E' : '#BA8349';
  ctx.lineWidth = 1.5;
  ctx.strokeRect(rx + 13, ry + 13, rw - 26, rh - 26);

  ctx.fillStyle = isDarkRoom ? '#C48A5A' : '#9A5B25';
  ctx.fillRect(rx + 16, ry + 16, 4, 4);
  ctx.fillRect(rx + rw - 20, ry + 16, 4, 4);
  ctx.fillRect(rx + 16, ry + rh - 20, 4, 4);
  ctx.fillRect(rx + rw - 20, ry + rh - 20, 4, 4);

  ctx.fillStyle = isDarkRoom ? '#513124' : '#DFC8A6';
  for (let y = ry + 24, row = 0; y < ry + rh - 24; y += 16, row++) {
    const off = (row % 2) * 12;
    for (let x = rx + 22 + off; x < rx + rw - 30; x += 24) {
      ctx.fillRect(x, y, 8, 2);
    }
  }

  ctx.fillStyle = isDarkRoom ? '#8A5A3E' : '#A87643';
  for (let x = rx + 8; x < rx + rw - 11; x += 9) {
    ctx.fillRect(x, ry - 3, 3, 3);
    ctx.fillRect(x, ry + rh, 3, 3);
  }
  ctx.restore();
}

function drawGymRubberMat(ctx, rx, ry, rw, rh, isDarkRoom) {
  ctx.save();
  ctx.fillStyle = isDarkRoom ? '#141F32' : '#CBD5E1';
  roundRectPath(ctx, rx, ry, rw, rh, 10); ctx.fill();
  ctx.strokeStyle = isDarkRoom ? '#283A56' : '#94A3B8';
  ctx.lineWidth = 2; ctx.stroke();

  roundRectPath(ctx, rx + 1, ry + 1, rw - 2, rh - 2, 9);
  ctx.clip();
  ctx.strokeStyle = isDarkRoom ? '#1C2B44' : '#BAC6D6';
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = rx + 44; x < rx + rw - 8; x += 44) {
    ctx.moveTo(x, ry); ctx.lineTo(x, ry + rh);
  }
  for (let y = ry + 44; y < ry + rh - 8; y += 44) {
    ctx.moveTo(rx, y); ctx.lineTo(rx + rw, y);
  }
  ctx.stroke();

  ctx.fillStyle = isDarkRoom ? '#253856' : '#E2E8F0';
  for (let y = ry + 14, row = 0; y < ry + rh - 10; y += 22, row++) {
    const off = (row % 2) * 14;
    for (let x = rx + 14 + off; x < rx + rw - 10; x += 28) {
      ctx.fillRect(x, y, 2, 2);
    }
  }
  ctx.restore();
}

function drawZoneFurnishings(ctx, zone, rect, layout, pal, lightMode, t) {
  const wallType = layout.wall || pal.wall;
  const isDarkRoom = Boolean(pal.isDark || pal.atc || wallType === 'slate' || wallType === 'navy');
  const kindLabel = OFFICE_ZONE_KINDS[zone.kind] || '';
  const plaqueTitle = `${zone.label || OFFICE_ZONE_SLOTS[zone.id]?.defaultLabel} · ${kindLabel}`;

  // Open-air outdoor Garden Courtyard (no roof/indoor wall!)
  if (zone.kind === 'garden') {
    const gx = rect.x + 8, gy = rect.y + 6, gw = rect.w - 16, gh = rect.h - 14;
    // Low trimmed boxwood garden border fence
    ctx.fillStyle = isDarkRoom ? 'rgba(20, 83, 45, 0.55)' : 'rgba(134, 239, 172, 0.34)';
    roundRectPath(ctx, gx, gy, gw, gh, 14); ctx.fill();
    ctx.strokeStyle = isDarkRoom ? '#166534' : '#4D7C0F';
    ctx.lineWidth = 3;
    ctx.setLineDash([10, 4]);
    ctx.stroke();
    ctx.setLineDash([]);

    if (rect.id === 'south') {
      // Cobblestone path center
      ctx.fillStyle = isDarkRoom ? '#334155' : '#E7DEC8';
      roundRectPath(ctx, 434, rect.y + 2, 92, rect.h - 10, 8); ctx.fill();
      // Left side pond/fountain + bench (clear of centered #officeOmniDock)
      ctx.fillStyle = '#0369A1';
      roundRectPath(ctx, 74, rect.y + 42, 128, 72, 24); ctx.fill();
      ctx.fillStyle = '#38BDF8';
      roundRectPath(ctx, 82, rect.y + 48, 112, 58, 20); ctx.fill();
      const wave = Math.sin(t / 320) * 6;
      ctx.fillStyle = '#E0F2FE';
      ctx.fillRect(120 + wave, rect.y + 66, 22, 4);
      ctx.fillRect(102 - wave * 0.5, rect.y + 82, 18, 3);
      ctx.fillStyle = '#78350F';
      roundRectPath(ctx, 222, rect.y + 72, 62, 18, 4); ctx.fill();
      ctx.fillStyle = '#B45309';
      ctx.fillRect(226, rect.y + 74, 54, 6);
      drawPixelTree(ctx, 36, rect.y + 58, isDarkRoom, 0);
      drawPixelShrub(ctx, 218, rect.y + 136, 44, isDarkRoom, true);
      // Right side flowerbed + oak picnic table + trees
      ctx.fillStyle = '#78350F';
      roundRectPath(ctx, 738, rect.y + 76, 66, 30, 5); ctx.fill();
      ctx.fillStyle = '#D99B58';
      roundRectPath(ctx, 742, rect.y + 72, 58, 20, 4); ctx.fill();
      drawPixelShrub(ctx, 720, rect.y + 34, 52, isDarkRoom, true);
      drawPixelTree(ctx, 906, rect.y + 48, isDarkRoom, 1);
      drawPixelShrub(ctx, 824, rect.y + 134, 48, isDarkRoom, true);
      drawWingHeaderPlaque(ctx, 58, rect.y + 12, 172, plaqueTitle, isDarkRoom);
    } else {
      drawPixelTree(ctx, rect.x + 62, rect.y + 72, isDarkRoom, 0);
      drawPixelTree(ctx, rect.x + 236, rect.y + 82, isDarkRoom, 1);
      ctx.fillStyle = '#0369A1';
      roundRectPath(ctx, rect.x + 74, rect.y + 148, 152, 92, 28); ctx.fill();
      ctx.fillStyle = '#38BDF8';
      roundRectPath(ctx, rect.x + 82, rect.y + 156, 136, 76, 22); ctx.fill();
      drawPixelShrub(ctx, rect.x + 48, rect.y + 290, 54, isDarkRoom, true);
      drawPixelShrub(ctx, rect.x + 190, rect.y + 290, 54, isDarkRoom, true);
      ctx.fillStyle = '#D99B58';
      roundRectPath(ctx, rect.x + 108, rect.y + 372, 84, 34, 6); ctx.fill();
      drawWingHeaderPlaque(ctx, rect.x, rect.y + 14, rect.w, plaqueTitle, isDarkRoom);
    }
    return;
  }

  // Indoor roofed rooms have wall window & plaque
  if (rect.wallTop < rect.floorTop) {
    drawOfficeWindow(ctx, wallType, lightMode, t, rect.x + 22, rect.wallTop + 18, 66, 46, rect.id === 'west' ? 7 : 8);
    drawWingHeaderPlaque(ctx, rect.x + 44, rect.wallTop + 18, rect.w - 54, plaqueTitle, isDarkRoom);
  } else {
    drawWingHeaderPlaque(ctx, 58, rect.y + 10, 172, plaqueTitle, isDarkRoom);
  }

  const fx0 = rect.x + 22;
  const fy0 = rect.floorTop + 22;
  if (zone.kind === 'cafe') {
    if (rect.id === 'south') {
      ctx.fillStyle = '#7C5836'; ctx.fillRect(72, fy0 + 28, 124, 36);
      ctx.fillStyle = '#C99663'; ctx.fillRect(70, fy0 + 24, 128, 8);
      ctx.fillStyle = '#334155'; ctx.fillRect(84, fy0 + 18, 30, 18);
      drawDecorSprite(ctx, { gx: 740 / CELL, gy: (fy0 + 24) / CELL, kind: 'coffee-table' }, lightMode, false, false, t);
      drawDecorSprite(ctx, { gx: 820 / CELL, gy: (fy0 + 24) / CELL, kind: 'beanbag' }, lightMode, false, false, t);
    } else {
      // Opaque woven cafe carpet bay
      drawCafeWovenCarpet(ctx, rect.x + 20, fy0 + 108, rect.w - 40, rect.h - 246, isDarkRoom);
      // Barista counter + espresso machine + steam
      ctx.fillStyle = '#261B2E'; ctx.fillRect(fx0, fy0 + 6, 154, 42);
      ctx.fillStyle = '#7C5836'; ctx.fillRect(fx0 + 3, fy0 + 11, 148, 34);
      ctx.fillStyle = '#D99B58'; ctx.fillRect(fx0 + 2, fy0 + 6, 150, 7);
      ctx.fillStyle = '#475569'; ctx.fillRect(fx0 + 16, fy0 + 2, 34, 22);
      ctx.fillStyle = '#E2E8F0'; ctx.fillRect(fx0 + 22, fy0 + 5, 22, 6);
      ctx.fillStyle = '#FDE047'; ctx.fillRect(fx0 + 70, fy0 + 14, 16, 10);
      ctx.fillStyle = '#F472B6'; ctx.fillRect(fx0 + 96, fy0 + 14, 16, 10);
      for (const p of officeState.steamParticles) {
        const sy = fy0 - ((t / 28 + p.phase * 18) % 20);
        const alpha = Math.max(0, 1 - (fy0 - sy) / 20) * 0.55;
        ctx.fillStyle = `rgba(255,255,255,${alpha.toFixed(2)})`;
        ctx.fillRect(fx0 + 28 + Math.sin(t / 300 + p.phase) * 3, sy, 3, 3);
      }
      drawDecorSprite(ctx, { gx: (fx0 + 188) / CELL, gy: (fy0 + 4) / CELL, kind: 'plant-monstera' }, lightMode, false, false, t);
      // 2 Bistro tables + seating
      drawDecorSprite(ctx, { gx: (fx0 + 36) / CELL, gy: (fy0 + 124) / CELL, kind: 'coffee-table' }, lightMode, false, false, t);
      drawDecorSprite(ctx, { gx: (fx0 + 150) / CELL, gy: (fy0 + 132) / CELL, kind: 'floor-lamp' }, lightMode, false, false, t);
      drawDecorSprite(ctx, { gx: (fx0 + 34) / CELL, gy: (fy0 + 250) / CELL, kind: 'beanbag' }, lightMode, false, false, t);
      drawDecorSprite(ctx, { gx: (fx0 + 140) / CELL, gy: (fy0 + 260) / CELL, kind: 'coffee-table' }, lightMode, false, false, t);
      drawDecorSprite(ctx, { gx: (fx0 + 190) / CELL, gy: (fy0 + 340) / CELL, kind: 'plant-cactus' }, lightMode, false, false, t);
    }
    return;
  }

  if (zone.kind === 'gym') {
    const drawTreadmill = (tx, ty) => {
      ctx.fillStyle = '#0F172A'; roundRectPath(ctx, tx, ty, 54, 72, 7); ctx.fill();
      ctx.fillStyle = '#1E293B'; ctx.fillRect(tx + 5, ty + 18, 44, 48);
      ctx.fillStyle = '#38BDF8'; ctx.fillRect(tx + 8, ty + 4, 38, 10);
      const beltOff = Math.floor((t / 90) % 10);
      ctx.fillStyle = '#475569';
      for (let by = ty + 22 + beltOff; by < ty + 64; by += 12) ctx.fillRect(tx + 10, by, 34, 3);
    };
    const drawDumbbellRack = (dx, dy) => {
      ctx.fillStyle = '#334155'; roundRectPath(ctx, dx, dy, 104, 34, 5); ctx.fill();
      ctx.fillStyle = '#0F172A'; ctx.fillRect(dx + 6, dy + 6, 92, 22);
      for (let i = 0; i < 4; i++) {
        const bx = dx + 14 + i * 22;
        ctx.fillStyle = '#94A3B8'; ctx.fillRect(bx, dy + 14, 14, 4);
        ctx.fillStyle = '#E2E8F0'; ctx.fillRect(bx - 2, dy + 11, 5, 10); ctx.fillRect(bx + 11, dy + 11, 5, 10);
      }
    };
    if (rect.id === 'south') {
      drawGymRubberMat(ctx, 72, fy0 + 20, 190, 96, isDarkRoom);
      drawTreadmill(94, fy0 + 32);
      drawDumbbellRack(720, fy0 + 44);
    } else {
      // Opaque gym rubber mat deck
      drawGymRubberMat(ctx, rect.x + 18, fy0 + 4, rect.w - 36, rect.h - 140, isDarkRoom);
      drawTreadmill(fx0 + 18, fy0 + 18);
      drawTreadmill(fx0 + 114, fy0 + 18);
      drawDecorSprite(ctx, { gx: (fx0 + 200) / CELL, gy: (fy0 + 22) / CELL, kind: 'water-cooler' }, lightMode, false, false, t);
      drawDumbbellRack(fx0 + 36, fy0 + 140);
      // Weight bench & yoga mats
      ctx.fillStyle = '#0F172A'; roundRectPath(ctx, fx0 + 168, fy0 + 132, 68, 42, 6); ctx.fill();
      ctx.fillStyle = '#EF4444'; ctx.fillRect(fx0 + 178, fy0 + 142, 48, 20);
      ctx.fillStyle = '#14B8A6'; roundRectPath(ctx, fx0 + 30, fy0 + 245, 92, 42, 6); ctx.fill();
      ctx.fillStyle = '#8B5CF6'; roundRectPath(ctx, fx0 + 148, fy0 + 245, 92, 42, 6); ctx.fill();
      drawDecorSprite(ctx, { gx: (fx0 + 24) / CELL, gy: (fy0 + 332) / CELL, kind: 'plant-monstera' }, lightMode, false, false, t);
    }
    return;
  }

  if (zone.kind === 'meeting') {
    const tw = Math.min(180, rect.w - 84), th = Math.min(96, Math.max(58, rect.h - 170));
    const tx = rect.x + (rect.w - tw) / 2, ty = fy0 + 64;
    ctx.fillStyle = pal.deskFront || '#78350F'; roundRectPath(ctx, tx, ty + 6, tw, th, 10); ctx.fill();
    ctx.fillStyle = pal.deskTop || '#D99B58'; roundRectPath(ctx, tx, ty, tw, th - 6, 10); ctx.fill();
    ctx.fillStyle = '#334155';
    for (let cx = tx + 20; cx < tx + tw - 20; cx += 42) {
      ctx.fillRect(cx, ty - 14, 20, 10);
      ctx.fillRect(cx, ty + th + 6, 20, 10);
    }
    drawDecorSprite(ctx, { gx: (fx0 + 4) / CELL, gy: (fy0 + 2) / CELL, kind: 'whiteboard-mini' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (rect.x + rect.w - 58) / CELL, gy: (fy0 + 2) / CELL, kind: 'plant-monstera' }, lightMode, false, false, t);
  } else if (zone.kind === 'lab') {
    drawDecorSprite(ctx, { gx: (fx0 + 8) / CELL, gy: (fy0 + 8) / CELL, kind: 'arcade' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (fx0 + 82) / CELL, gy: (fy0 + 8) / CELL, kind: 'whiteboard-mini' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (rect.x + rect.w - 64) / CELL, gy: (fy0 + 12) / CELL, kind: 'water-cooler' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (fx0 + 26) / CELL, gy: (fy0 + 96) / CELL, kind: 'floor-lamp' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (fx0 + 98) / CELL, gy: (fy0 + 96) / CELL, kind: 'coffee-table' }, lightMode, false, false, t);
  } else if (zone.kind === 'archive') {
    for (let bx = fx0 + 6; bx < rect.x + rect.w - 56; bx += 68) {
      drawDecorSprite(ctx, { gx: bx / CELL, gy: (fy0 + 4) / CELL, kind: 'bookshelf-mini' }, lightMode, false, false, t);
    }
    drawDecorSprite(ctx, { gx: (fx0 + 24) / CELL, gy: (fy0 + 86) / CELL, kind: 'trophy-stand' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (fx0 + 104) / CELL, gy: (fy0 + 86) / CELL, kind: 'coffee-table' }, lightMode, false, false, t);
  } else {
    drawDecorSprite(ctx, { gx: (fx0 + 20) / CELL, gy: (fy0 + 16) / CELL, kind: 'rug-warm' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (fx0 + 14) / CELL, gy: (fy0 + 12) / CELL, kind: 'beanbag' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (fx0 + 88) / CELL, gy: (fy0 + 16) / CELL, kind: 'coffee-table' }, lightMode, false, false, t);
    drawDecorSprite(ctx, { gx: (rect.x + rect.w - 64) / CELL, gy: (fy0 + 14) / CELL, kind: 'plant-monstera' }, lightMode, false, false, t);
  }
}

function drawCampusZones(ctx, layout, pal, lightMode, t, cam, hitRegions) {
  if (!cam) return;
  const zones = layout?.zones || [];
  const wallType = layout.wall || pal.wall;
  const isDarkRoom = Boolean(pal.isDark || pal.atc || wallType === 'slate' || wallType === 'navy');
  const hoveredKey = officeState.hoverRegion?.key || '';

  for (const slot of ['west', 'east', 'south']) {
    const r = getWingRect(slot);
    if (r.x > cam.maxX + 40 || r.x + r.w < cam.minX - 40 || r.roofTop > cam.maxY + 40 || r.y + r.h < cam.minY - 40) {
      continue;
    }
    const activeZone = zones.find(z => z.id === slot);
    if (activeZone) {
      if (activeZone.kind !== 'garden') {
        drawStudioRoofAndBorder(ctx, r.x, r.y, r.w, r.h, r.roofTop, layout, pal, {});
        drawWallAndFloorRegion(ctx, r.x + 3, r.y, r.w - 6, r.h - 3, r.wallTop, r.floorTop, layout, pal, lightMode);
        ctx.fillStyle = pal.floorBg || '#EEDEC7';
        if (slot === 'west') {
          ctx.fillRect(-14, WEST_DOOR_Y, 20, WEST_DOOR_H);
          ctx.fillStyle = isDarkRoom ? '#475569' : '#8C6D4F';
          ctx.fillRect(-14, WEST_DOOR_Y, 20, 2);
          ctx.fillRect(-14, WEST_DOOR_Y + WEST_DOOR_H - 2, 20, 2);
        } else if (slot === 'east') {
          ctx.fillRect(954, EAST_DOOR_Y, 20, EAST_DOOR_H);
          ctx.fillStyle = isDarkRoom ? '#475569' : '#8C6D4F';
          ctx.fillRect(954, EAST_DOOR_Y, 20, 2);
          ctx.fillRect(954, EAST_DOOR_Y + EAST_DOOR_H - 2, 20, 2);
        } else {
          ctx.fillRect(422, 524, 116, 20);
        }
      }
      drawZoneFurnishings(ctx, activeZone, r, layout, pal, lightMode, t);
      if (Array.isArray(hitRegions)) {
        hitRegions.push({
          key: 'zone-' + slot,
          x: r.x, y: r.y, w: r.w, h: r.h,
          tip: `${activeZone.label} · 装修 → 工位标签可改名或自由切换用途`,
        });
      }
      continue;
    }

    // Subtle dashed blueprint expansion plot on lawn (keep south CTA clear of #officeOmniDock)
    const hover = hoveredKey === 'expand-zone-' + slot;
    const bx = slot === 'west' ? r.x + 110 : slot === 'east' ? r.x + 16 : 64;
    const by = slot === 'south' ? r.y + 18 : 168;
    const bw = slot === 'south' ? 210 : 176;
    const bh = slot === 'south' ? 96 : 210;
    ctx.save();
    ctx.fillStyle = hover
      ? (isDarkRoom ? 'rgba(56, 189, 248, 0.16)' : 'rgba(255, 255, 255, 0.34)')
      : (isDarkRoom ? 'rgba(148, 163, 184, 0.08)' : 'rgba(255, 255, 255, 0.18)');
    roundRectPath(ctx, bx, by, bw, bh, 12); ctx.fill();
    ctx.strokeStyle = hover
      ? (isDarkRoom ? 'rgba(125, 211, 252, 0.65)' : 'rgba(24, 24, 27, 0.50)')
      : (isDarkRoom ? 'rgba(148, 163, 184, 0.25)' : 'rgba(20, 83, 45, 0.25)');
    ctx.lineWidth = 1.5;
    ctx.setLineDash([6, 5]);
    ctx.stroke();
    ctx.setLineDash([]);

    const pillW = 148, pillH = 28;
    const px = bx + (bw - pillW) / 2, py = by + (bh - pillH) / 2 - 8;
    ctx.fillStyle = hover ? (isDarkRoom ? '#F8FAFC' : '#18181B') : (isDarkRoom ? 'rgba(15, 23, 42, 0.88)' : 'rgba(255, 255, 255, 0.90)');
    roundRectPath(ctx, px, py, pillW, pillH, 99); ctx.fill();
    ctx.fillStyle = hover ? (isDarkRoom ? '#090D16' : '#FFFFFF') : (isDarkRoom ? '#E2E8F0' : '#27272A');
    ctx.font = 'bold 11px "PingFang SC", sans-serif'; ctx.textAlign = 'center';
    ctx.fillText(`＋ 扩展${OFFICE_ZONE_SLOTS[slot].name}`, bx + bw / 2, py + 18);
    ctx.fillStyle = isDarkRoom ? '#94A3B8' : '#3F6212';
    ctx.font = '9.5px "PingFang SC", sans-serif';
    ctx.fillText('点击自定义设施/房间', bx + bw / 2, py + 44);
    ctx.restore();
    if (Array.isArray(hitRegions)) {
      hitRegions.push({
        key: 'expand-zone-' + slot,
        x: bx, y: by, w: bw, h: bh,
        action: 'expandZone',
        zoneSlot: slot,
        tip: `点击在草坪规划 ${OFFICE_ZONE_SLOTS[slot].name}`,
      });
    }
  }
}

function drawOverscanWings(ctx, layout, pal, lightMode, t, cam, hitRegions) {
  drawCampusZones(ctx, layout, pal, lightMode, t, cam, hitRegions);
}

function drawWallTelemetry(ctx, layout, pal, g, avail, hitRegions, hoveredKey, t) {
  ctx.fillStyle = '#785233';
  ctx.fillRect(18, 18, 30, 38);
  ctx.fillStyle = '#FEF3C7';
  ctx.fillRect(21, 21, 24, 32);
  ctx.fillStyle = '#2563EB';
  ctx.fillRect(25, 26, 16, 12);
  ctx.fillStyle = '#F59E0B';
  ctx.fillRect(29, 30, 8, 6);
  ctx.fillStyle = '#475569';
  ctx.fillRect(25, 42, 16, 3);
  ctx.fillRect(27, 47, 12, 2);

  const nowDate = new Date();
  ctx.fillStyle = '#475569';
  ctx.beginPath(); ctx.arc(180, 34, 17, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#FFFFFF';
  ctx.beginPath(); ctx.arc(180, 34, 14, 0, Math.PI * 2); ctx.fill();
  const minA = (nowDate.getMinutes() / 60) * Math.PI * 2 - Math.PI / 2;
  const hrA = (((nowDate.getHours() % 12) + nowDate.getMinutes() / 60) / 12) * Math.PI * 2 - Math.PI / 2;
  ctx.strokeStyle = '#0F172A'; ctx.lineWidth = 2;
  ctx.beginPath(); ctx.moveTo(180, 34); ctx.lineTo(180 + Math.cos(hrA) * 7, 34 + Math.sin(hrA) * 7); ctx.stroke();
  ctx.lineWidth = 1.4;
  ctx.beginPath(); ctx.moveTo(180, 34); ctx.lineTo(180 + Math.cos(minA) * 10.5, 34 + Math.sin(minA) * 10.5); ctx.stroke();
  ctx.fillStyle = '#EF4444'; ctx.fillRect(179, 33, 2, 2);
  const hhmm = nowDate.toTimeString().slice(0, 5);
  ctx.fillStyle = '#0F172A';
  roundRectPath(ctx, 163, 55, 34, 13, 3); ctx.fill();
  ctx.fillStyle = '#86EFAC';
  ctx.font = 'bold 9.5px monospace'; ctx.textAlign = 'center';
  ctx.fillText(hhmm, 180, 64.5);

  const ac = data?.agent_core || {};
  const aiOk = Boolean(ac.provider_ready || ac.deepseek_key_configured || ac.codex_cli_detected);
  ctx.fillStyle = '#5C3A1B';
  roundRectPath(ctx, 214, 14, 174, 44, 6); ctx.fill();
  ctx.fillStyle = '#1E293B';
  roundRectPath(ctx, 218, 18, 166, 36, 4); ctx.fill();
  ctx.fillStyle = aiOk ? '#22C55E' : '#F59E0B';
  ctx.fillRect(226, 26, 7, 7);
  ctx.fillStyle = '#F8FAFC';
  ctx.font = 'bold 11.5px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
  pxText(ctx, 'Veeco · ' + (line ? lineName(line) : '全部组织线'), 238, 34, 140);
  ctx.fillStyle = '#94A3B8';
  ctx.font = '9.5px monospace';
  pxText(ctx, `${(layout.stations || []).length} 工位 · ${ac.preferred_runtime || 'local'}`, 226, 48, 152);

  const goals = scoped(data?.goals || []);
  const pinHover = hoveredKey === 'wall-goals';
  ctx.fillStyle = '#8B5A2B';
  roundRectPath(ctx, 666, 10, 104, 68, 5); ctx.fill();
  ctx.fillStyle = pinHover ? '#FEF3C7' : '#DFC39D';
  ctx.fillRect(670, 14, 96, 60);
  ctx.fillStyle = '#334155';
  ctx.font = 'bold 10px "PingFang SC", sans-serif'; ctx.textAlign = 'center';
  ctx.fillText(`专项推进 · ${goals.length}`, 718, 27);
  const pinCols = ['#FEF08A', '#BFDBFE', '#BBF7D0'];
  for (let i = 0; i < 3; i++) {
    ctx.fillStyle = pinCols[i];
    ctx.fillRect(678 + i * 28, 33, 22, 17);
    ctx.fillStyle = 'rgba(15,23,42,0.16)';
    ctx.fillRect(681 + i * 28, 39, 15, 1.5);
    ctx.fillRect(681 + i * 28, 43, 11, 1.5);
    ctx.fillStyle = '#EF4444';
    ctx.fillRect(688 + i * 28, 31, 3, 3);
  }
  ctx.fillStyle = pinHover ? 'rgba(180,83,9,0.16)' : 'rgba(120,53,15,0.10)';
  roundRectPath(ctx, 676, 56, 84, 14, 3); ctx.fill();
  ctx.fillStyle = '#78350F';
  ctx.font = '600 8.5px "PingFang SC", sans-serif';
  ctx.fillText('管理专项 →', 718, 66);
  hitRegions.push({
    key: 'wall-goals',
    x: 666, y: 10, w: 104, h: 68,
    action: 'openGoals',
    tip: `专项 (${goals.length}) · 点击前往专项页`,
  });

  const rackSel = officeState.selected?.kind === 'rack';
  const rackHover = hoveredKey === 'wall-rack';
  ctx.fillStyle = rackSel ? '#1D4ED8' : rackHover ? '#60A5FA' : '#0F172A';
  roundRectPath(ctx, 784, 10, 96, 68, 5); ctx.fill();
  ctx.fillStyle = pal.rackFill;
  ctx.fillRect(788, 14, 88, 60);
  const blink = Math.floor(t / 420) % 2 === 0;
  const activeCount = g.active.length;
  const enabledSources = scoped(data?.sources || []).filter(s => s.enabled).length;
  const onlineEngines = Object.values(avail).filter(Boolean).length;
  for (let i = 0; i < 3; i++) {
    const by = 18 + i * 18;
    ctx.fillStyle = '#1E293B';
    ctx.fillRect(794, by, 76, 14);
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(844, by + 4, 22, 6);
    const ledOn = i === 0 ? aiOk : i === 1 ? enabledSources > 0 : activeCount > 0;
    const ledColor = i === 2 && g.blocked.length ? '#F59E0B' : ledOn ? (blink ? '#22C55E' : '#4ADE80') : '#475569';
    ctx.fillStyle = ledColor;
    ctx.fillRect(798, by + 5, 5, 4);
    ctx.fillStyle = '#94A3B8';
    ctx.font = '8.5px monospace'; ctx.textAlign = 'left';
    ctx.fillText(i === 0 ? `ENG:${onlineEngines}/5` : i === 1 ? `SRC:${enabledSources}` : `RUN:${activeCount}`, 806, by + 10);
  }
  hitRegions.push({
    key: 'wall-rack',
    x: 784, y: 10, w: 96, h: 68,
    itemKind: 'rack', itemId: 'rack',
    tip: `实时机柜 · 引擎 ${onlineEngines}/5 · 来源 ${enabledSources} · 推进 ${activeCount}`,
  });

  // Symmetrical framed studio chart on far-right wall
  ctx.fillStyle = '#785233';
  ctx.fillRect(902, 18, 34, 40);
  ctx.fillStyle = '#ECFDF5';
  ctx.fillRect(905, 21, 28, 34);
  ctx.fillStyle = '#10B981';
  ctx.fillRect(910, 36, 5, 13);
  ctx.fillStyle = '#2563EB';
  ctx.fillRect(917, 30, 5, 19);
  ctx.fillStyle = '#F59E0B';
  ctx.fillRect(924, 26, 5, 23);
  ctx.fillStyle = '#475569';
  ctx.fillRect(909, 25, 12, 3);
}

function drawDecorSprite(ctx, d, lightMode, isSelected, isHover, t) {
  const cx = d.gx * CELL + CELL / 2;
  const x = d.gx * CELL;
  const y = d.gy * CELL;
  const kind = d.kind;
  const activeLay = typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : null;
  const customEl = typeof findCustomElement === 'function' ? findCustomElement(activeLay, kind) : null;

  ctx.save();
  if (customEl) {
    const isWallEl = customEl.zone === 'wall';
    if (customEl.zone === 'floor') {
      ctx.fillStyle = 'rgba(15, 23, 42, 0.14)';
      ctx.fillRect(x + 6, y + 32, 28, 6);
    }
    if (typeof drawCustomElement === 'function') {
      const elSize = isWallEl ? 28 : CELL;
      const elX = isWallEl ? (d.gx === 16 ? x - 6 : x + (CELL - elSize) / 2) : x;
      const elY = isWallEl ? 22 : y;
      drawCustomElement(ctx, customEl, elX, elY, elSize);
    }
    if (isSelected || isHover) {
      ctx.strokeStyle = isSelected ? '#2563EB' : '#60A5FA';
      ctx.lineWidth = 2;
      ctx.strokeRect(x + 2, y + 2, CELL - 4, CELL - 4);
    }
    ctx.restore();
    return;
  }
  if (kind === 'rug-warm' || kind === 'rug-blue') {
    const rw = 72, rh = 44;
    const rx = cx - rw / 2, ry = (d.gy * CELL + CELL / 2) - rh / 2;
    ctx.fillStyle = kind === 'rug-warm' ? '#F3DEC0' : '#DBEAFE';
    roundRectPath(ctx, rx, ry, rw, rh, 6); ctx.fill();
    ctx.strokeStyle = kind === 'rug-warm' ? '#D97706' : '#3B82F6';
    ctx.lineWidth = 2;
    ctx.strokeRect(rx + 4, ry + 4, rw - 8, rh - 8);
    ctx.fillStyle = kind === 'rug-warm' ? '#B45309' : '#1D4ED8';
    for (let i = rx + 4; i < rx + rw - 4; i += 8) {
      ctx.fillRect(i, ry - 2, 3, 2);
      ctx.fillRect(i, ry + rh, 3, 2);
    }
    if (isSelected || isHover) {
      ctx.strokeStyle = '#2563EB'; ctx.lineWidth = 2;
      ctx.strokeRect(x + 1, y + 1, CELL - 2, CELL - 2);
    }
    ctx.restore();
    return;
  }

  if (kind !== 'neon-sign') {
    ctx.fillStyle = 'rgba(15, 23, 42, 0.14)';
    ctx.fillRect(x + 7, y + 32, 26, 6);
  }

  switch (kind) {
    case 'plant-monstera': {
      ctx.fillStyle = '#C26D3D'; ctx.fillRect(x + 12, y + 23, 16, 12);
      ctx.fillStyle = '#9A4E24'; ctx.fillRect(x + 11, y + 21, 18, 4);
      ctx.fillStyle = '#15803D';
      ctx.fillRect(x + 7, y + 10, 12, 12);
      ctx.fillRect(x + 20, y + 8, 13, 13);
      ctx.fillStyle = '#22C55E';
      ctx.fillRect(x + 11, y + 4, 16, 12);
      ctx.fillStyle = '#86EFAC';
      ctx.fillRect(x + 14, y + 7, 4, 4);
      break;
    }
    case 'plant-cactus': {
      ctx.fillStyle = '#E11D48'; ctx.fillRect(x + 13, y + 24, 14, 11);
      ctx.fillStyle = '#BE123C'; ctx.fillRect(x + 12, y + 22, 16, 3);
      ctx.fillStyle = '#16A34A';
      ctx.fillRect(x + 16, y + 6, 8, 17);
      ctx.fillRect(x + 10, y + 12, 6, 4);
      ctx.fillRect(x + 10, y + 9, 4, 6);
      ctx.fillRect(x + 24, y + 14, 6, 4);
      ctx.fillRect(x + 26, y + 10, 4, 7);
      ctx.fillStyle = '#FEF08A';
      ctx.fillRect(x + 18, y + 4, 4, 3);
      break;
    }
    case 'floor-lamp': {
      if (lightMode === 'night' || lightMode === 'sunset') {
        const g = ctx.createRadialGradient(cx, y + 12, 4, cx, y + 12, 46);
        g.addColorStop(0, 'rgba(253, 224, 71, 0.42)');
        g.addColorStop(1, 'rgba(253, 224, 71, 0)');
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.arc(cx, y + 12, 46, 0, Math.PI * 2); ctx.fill();
      }
      ctx.fillStyle = '#475569'; ctx.fillRect(x + 14, y + 32, 12, 4);
      ctx.fillStyle = '#64748B'; ctx.fillRect(x + 19, y + 14, 2, 18);
      ctx.fillStyle = '#F59E0B';
      ctx.beginPath(); ctx.moveTo(x + 12, y + 15); ctx.lineTo(x + 28, y + 15);
      ctx.lineTo(x + 25, y + 5); ctx.lineTo(x + 15, y + 5); ctx.closePath(); ctx.fill();
      ctx.fillStyle = '#FEF08A'; ctx.fillRect(x + 16, y + 13, 8, 3);
      break;
    }
    case 'bookshelf-mini': {
      ctx.fillStyle = '#8B5A2B'; ctx.fillRect(x + 4, y + 6, 32, 29);
      ctx.fillStyle = '#5C3A1B'; ctx.fillRect(x + 6, y + 9, 28, 10);
      ctx.fillRect(x + 6, y + 22, 28, 10);
      const bookCols = ['#2563EB', '#EF4444', '#10B981', '#F59E0B', '#8B5CF6'];
      for (let i = 0; i < 4; i++) {
        ctx.fillStyle = bookCols[i]; ctx.fillRect(x + 8 + i * 6, y + 10, 4, 9);
        ctx.fillStyle = bookCols[(i + 2) % 5]; ctx.fillRect(x + 9 + i * 6, y + 23, 5, 9);
      }
      break;
    }
    case 'coffee-table': {
      ctx.fillStyle = '#A47148'; roundRectPath(ctx, x + 5, y + 15, 30, 14, 4); ctx.fill();
      ctx.fillStyle = '#6F4E37';
      ctx.fillRect(x + 9, y + 28, 4, 7); ctx.fillRect(x + 27, y + 28, 4, 7);
      ctx.fillStyle = '#FFFFFF'; ctx.fillRect(x + 14, y + 17, 6, 6);
      ctx.fillStyle = '#3B82F6'; ctx.fillRect(x + 23, y + 18, 7, 5);
      break;
    }
    case 'beanbag': {
      ctx.fillStyle = '#E11D48'; roundRectPath(ctx, x + 6, y + 12, 28, 22, 9); ctx.fill();
      ctx.fillStyle = '#FB7185'; roundRectPath(ctx, x + 9, y + 14, 18, 10, 6); ctx.fill();
      ctx.fillStyle = '#9F1239'; ctx.fillRect(x + 12, y + 30, 16, 4);
      break;
    }
    case 'arcade': {
      ctx.fillStyle = '#312E81'; ctx.fillRect(x + 7, y + 4, 26, 32);
      ctx.fillStyle = '#1E1B4B'; ctx.fillRect(x + 10, y + 9, 20, 12);
      ctx.fillStyle = Math.floor(t / 300) % 2 ? '#22D3EE' : '#F472B6';
      ctx.fillRect(x + 12, y + 11, 16, 8);
      ctx.fillStyle = '#F59E0B'; ctx.fillRect(x + 9, y + 5, 22, 3);
      ctx.fillStyle = '#EF4444'; ctx.fillRect(x + 13, y + 22, 3, 3);
      ctx.fillStyle = '#22C55E'; ctx.fillRect(x + 22, y + 22, 5, 2);
      break;
    }
    case 'whiteboard-mini': {
      ctx.fillStyle = '#475569';
      ctx.fillRect(x + 9, y + 25, 3, 10); ctx.fillRect(x + 28, y + 25, 3, 10);
      ctx.fillStyle = '#E2E8F0'; ctx.fillRect(x + 5, y + 5, 30, 21);
      ctx.fillStyle = '#FFFFFF'; ctx.fillRect(x + 7, y + 7, 26, 17);
      ctx.fillStyle = '#2563EB'; ctx.fillRect(x + 10, y + 10, 12, 2);
      ctx.fillStyle = '#10B981'; ctx.fillRect(x + 10, y + 15, 18, 2);
      ctx.fillStyle = '#F59E0B'; ctx.fillRect(x + 10, y + 19, 10, 2);
      break;
    }
    case 'cat-bed': {
      ctx.fillStyle = '#D97706'; roundRectPath(ctx, x + 6, y + 16, 28, 17, 7); ctx.fill();
      ctx.fillStyle = '#FEF3C7'; roundRectPath(ctx, x + 10, y + 19, 20, 11, 5); ctx.fill();
      ctx.fillStyle = '#B45309'; ctx.fillRect(x + 13, y + 23, 14, 2);
      break;
    }
    case 'neon-sign': {
      const glow = Math.sin(t / 400) * 0.25 + 0.75;
      const activePal = typeof resolveOfficePalette === 'function' ? resolveOfficePalette(activeLay) : {};
      const signLabel = (activePal.neonText || 'AI · LIVE').slice(0, 12);
      const isCenterArch = cx >= NORTH_DOOR_X - 20 && cx <= NORTH_DOOR_X + NORTH_DOOR_W + 20 && d.gy <= 1;
      const sx = isCenterArch ? (NORTH_DOOR_X + NORTH_DOOR_W / 2 - 36) : (cx - 36);
      const sy = isCenterArch ? -16 : 18;
      const sh = isCenterArch ? 20 : 28;
      ctx.fillStyle = '#0F172A';
      roundRectPath(ctx, sx, sy, 72, sh, 6); ctx.fill();
      ctx.strokeStyle = activePal.accentGlow || `rgba(236, 72, 153, ${glow})`;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.fillStyle = `rgba(34, 211, 238, ${glow})`;
      ctx.font = 'bold 10px monospace'; ctx.textAlign = 'center';
      ctx.fillText(signLabel, sx + 36, sy + sh / 2 + 3.5);
      break;
    }
    case 'water-cooler': {
      ctx.fillStyle = '#CBD5E1'; ctx.fillRect(x + 11, y + 17, 18, 19);
      ctx.fillStyle = '#38BDF8'; roundRectPath(ctx, x + 13, y + 4, 14, 13, 4); ctx.fill();
      ctx.fillStyle = '#BAE6FD'; ctx.fillRect(x + 15, y + 6, 4, 8);
      ctx.fillStyle = '#2563EB'; ctx.fillRect(x + 14, y + 20, 4, 3);
      ctx.fillStyle = '#EF4444'; ctx.fillRect(x + 22, y + 20, 4, 3);
      break;
    }
    case 'trophy-stand': {
      ctx.fillStyle = '#785233'; ctx.fillRect(x + 10, y + 21, 20, 14);
      ctx.fillStyle = '#F59E0B';
      ctx.fillRect(x + 15, y + 8, 10, 8);
      ctx.fillRect(x + 18, y + 16, 4, 4);
      ctx.fillStyle = '#FDE047'; ctx.fillRect(x + 17, y + 10, 6, 4);
      break;
    }
  }

  if (isSelected || isHover) {
    ctx.strokeStyle = isSelected ? '#2563EB' : '#60A5FA';
    ctx.lineWidth = 2;
    ctx.strokeRect(x + 2, y + 2, CELL - 4, CELL - 4);
  }
  ctx.restore();
}

function drawLoungeAndCeoOffice(ctx, layout, pal, g, hitRegions, hoveredKey, t) {
  ctx.save();
  const darkSurface = pal.atc || layoutThemeIsDark(pal);

  // ---- Top-Left: Compact Coffee Lounge (x=10..192, y=84..182, leaves y=184..240 clear for West Corridor) ----
  ctx.fillStyle = pal.atc ? 'rgba(30, 58, 95, 0.25)' : 'rgba(217, 119, 6, 0.14)';
  roundRectPath(ctx, 10, 84, 182, 98, 10); ctx.fill();
  ctx.strokeStyle = pal.atc ? '#1E3A5F' : '#E2D2B8';
  ctx.lineWidth = 1.5;
  ctx.stroke();

  ctx.fillStyle = darkSurface ? '#1E293B' : '#F6E7D1';
  roundRectPath(ctx, 18, 134, 166, 44, 7); ctx.fill();

  // Espresso bar counter (top edge y=87..117)
  ctx.fillStyle = '#261B2E'; ctx.fillRect(17, 87, 108, 30);
  ctx.fillStyle = '#7C5836'; ctx.fillRect(19, 92, 104, 23);
  ctx.fillStyle = '#C99663'; ctx.fillRect(19, 88, 104, 5);
  ctx.fillStyle = '#261B2E'; ctx.fillRect(25, 90, 28, 20);
  ctx.fillStyle = '#475569'; ctx.fillRect(27, 92, 24, 16);
  ctx.fillStyle = '#CBD5E1'; ctx.fillRect(30, 94, 18, 4);
  ctx.fillStyle = '#FFFFFF'; ctx.fillRect(35, 104, 8, 4);
  ctx.fillStyle = '#261B2E';
  ctx.fillRect(67, 96, 10, 8); ctx.fillRect(81, 96, 10, 8); ctx.fillRect(95, 96, 10, 8);
  ctx.fillStyle = '#EF4444'; ctx.fillRect(68, 97, 8, 6);
  ctx.fillStyle = '#3B82F6'; ctx.fillRect(82, 97, 8, 6);
  ctx.fillStyle = '#10B981'; ctx.fillRect(96, 97, 8, 6);
  for (const p of officeState.steamParticles) {
    const sy = 87 - ((t / 28 + p.phase * 18) % 20);
    const alpha = Math.max(0, 1 - (87 - sy) / 20) * 0.52;
    ctx.fillStyle = `rgba(255,255,255,${alpha.toFixed(2)})`;
    ctx.fillRect(35 + Math.sin(t / 300 + p.phase) * 3, sy, 3, 3);
  }

  // Lounge sofa & round table
  ctx.fillStyle = '#261B2E';
  roundRectPath(ctx, 18, 138, 86, 33, 6); ctx.fill();
  ctx.fillStyle = pal.atc ? '#1D4ED8' : '#3B82F6';
  roundRectPath(ctx, 21, 141, 80, 27, 4); ctx.fill();
  ctx.fillStyle = pal.atc ? '#1E40AF' : '#2563EB';
  ctx.fillRect(21, 139, 80, 8);
  ctx.fillRect(19, 147, 7, 20);
  ctx.fillRect(96, 147, 7, 20);
  ctx.fillStyle = '#1D4ED8'; ctx.fillRect(60, 149, 2, 17);
  ctx.fillStyle = '#FDE047'; ctx.fillRect(28, 148, 9, 8);
  ctx.fillStyle = '#FB7185'; ctx.fillRect(85, 148, 9, 8);

  ctx.fillStyle = '#261B2E';
  ctx.beginPath(); ctx.arc(140, 158, 14, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#8F5B2D';
  ctx.beginPath(); ctx.arc(140, 158, 12, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#D99B58';
  ctx.beginPath(); ctx.arc(140, 156, 10, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#FFFFFF'; ctx.fillRect(137, 153, 6, 5);

  ctx.fillStyle = darkSurface ? 'rgba(15, 23, 42, 0.82)' : 'rgba(255, 251, 245, 0.90)';
  roundRectPath(ctx, 18, 119, 74, 14, 4); ctx.fill();
  ctx.fillStyle = darkSurface ? '#E2E8F0' : '#78350F';
  ctx.font = 'bold 9.5px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
  ctx.fillText('☕ 咖啡待命区', 21, 129.5);

  // ---- Bottom-Left: Open Reading & Discussion Corner (x=14..186, y=266..504) ----
  const kbsAll = scoped(data?.knowledge_sources || []);
  const srcsAll = scoped(data?.sources || []);
  const readHover = hoveredKey === 'reading-corner';
  ctx.fillStyle = darkSurface ? 'rgba(30, 41, 59, 0.72)' : 'rgba(241, 245, 249, 0.88)';
  roundRectPath(ctx, 14, 266, 172, 238, 12); ctx.fill();
  ctx.strokeStyle = readHover ? '#2563EB' : (darkSurface ? '#334155' : '#CBD5E1');
  ctx.lineWidth = readHover ? 2 : 1.4;
  ctx.stroke();

  // Woven reading rug
  ctx.fillStyle = darkSurface ? '#1E293B' : '#EFE3D0';
  roundRectPath(ctx, 24, 316, 152, 122, 10); ctx.fill();
  ctx.strokeStyle = darkSurface ? '#475569' : '#D6B88D';
  ctx.lineWidth = 1;
  ctx.strokeRect(28, 320, 144, 114);

  // Wooden bookshelf along upper reading corner wall
  ctx.fillStyle = '#451A03';
  roundRectPath(ctx, 22, 274, 84, 32, 4); ctx.fill();
  ctx.fillStyle = '#78350F';
  ctx.fillRect(25, 277, 78, 26);
  const bookCols = ['#EF4444', '#3B82F6', '#10B981', '#F59E0B', '#8B5CF6', '#EC4899', '#14B8A6', '#F97316'];
  for (let i = 0; i < 8; i++) {
    ctx.fillStyle = bookCols[i % bookCols.length];
    ctx.fillRect(28 + i * 9, 280 + (i % 2), 6, 11 - (i % 2));
    ctx.fillStyle = bookCols[(i + 3) % bookCols.length];
    ctx.fillRect(28 + i * 9, 293, 6, 9);
  }

  // Standing warm floor lamp
  ctx.fillStyle = '#FDE68A';
  ctx.beginPath(); ctx.arc(154, 296, 14, 0, Math.PI * 2);
  ctx.globalAlpha = darkSurface ? 0.22 : 0.16; ctx.fill(); ctx.globalAlpha = 1;
  ctx.fillStyle = '#475569'; ctx.fillRect(153, 296, 2, 22);
  ctx.fillStyle = '#F59E0B';
  roundRectPath(ctx, 146, 282, 16, 12, 4); ctx.fill();
  ctx.fillStyle = '#FEF3C7'; ctx.fillRect(149, 286, 10, 5);

  // Two cozy lounge armchairs + round reading tea table
  for (const ax of [36, 134]) {
    ctx.fillStyle = '#1E293B';
    roundRectPath(ctx, ax, 356, 32, 30, 6); ctx.fill();
    ctx.fillStyle = darkSurface ? '#0F766E' : '#0D9488';
    roundRectPath(ctx, ax + 3, 359, 26, 24, 4); ctx.fill();
    ctx.fillStyle = darkSurface ? '#115E59' : '#14B8A6';
    ctx.fillRect(ax + 5, 361, 22, 6);
  }
  ctx.fillStyle = '#261B2E';
  ctx.beginPath(); ctx.arc(100, 374, 21, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#92400E';
  ctx.beginPath(); ctx.arc(100, 374, 18, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#D97706';
  ctx.beginPath(); ctx.arc(100, 372, 15, 0, Math.PI * 2); ctx.fill();
  // Open notebook on table
  ctx.fillStyle = '#FFFFFF';
  roundRectPath(ctx, 92, 366, 16, 11, 2); ctx.fill();
  ctx.fillStyle = '#94A3B8';
  ctx.fillRect(99, 367, 1, 9);

  // Bottom HUD plaque for Reading Corner
  ctx.fillStyle = darkSurface ? '#0F172A' : '#FFFFFF';
  roundRectPath(ctx, 24, 448, 152, 46, 8); ctx.fill();
  ctx.strokeStyle = darkSurface ? '#334155' : '#CBD5E1';
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.fillStyle = darkSurface ? '#F8FAFC' : '#0F172A';
  ctx.font = 'bold 10.5px "PingFang SC", sans-serif'; ctx.textAlign = 'center';
  ctx.fillText('📖 阅读讨论角', 100, 466);
  ctx.fillStyle = darkSurface ? '#94A3B8' : '#475569';
  ctx.font = '9.5px "PingFang SC", sans-serif';
  pxText(ctx, `文档 ${kbsAll.length} · 信息源 ${srcsAll.filter(s => s.enabled).length} · 点此管资料 →`, 100, 483, 140);

  hitRegions.push({
    key: 'reading-corner',
    x: 14, y: 266, w: 172, h: 238,
    itemKind: 'ceo',
    itemId: 'ceo',
    ceoTab: 'channels',
    tip: `📖 阅读讨论角 · 绑定文档 ${kbsAll.length} · 信息源 ${srcsAll.filter(s => s.enabled).length}（点击管理信息通道）`,
  });
  ctx.restore();
}

function drawNorthCeoWing(ctx, layout, pal, lightMode, g, hitRegions, hoveredKey, t) {
  const darkSurface = Boolean(pal.isDark || pal.atc || lightMode === 'night');
  const wallType = layout.wall || pal.wall;
  const r = NORTH_CEO_RECT;
  ctx.save();
  drawWallAndFloorRegion(ctx, r.x + 3, r.wallTop, r.w - 6, (r.bottom - r.wallTop) - 3, r.wallTop, r.floorTop, layout, pal, lightMode);
  drawStudioRoofAndBorder(ctx, r.x, r.wallTop, r.w, r.bottom - r.wallTop, r.roofTop, layout, pal, {});

  // Connecting crimson/navy runner carpet seamlessly joining North CEO Room through Center Archway into 1F
  ctx.fillStyle = pal.floorBg || (darkSurface ? '#111827' : '#EEDEC7');
  ctx.fillRect(NORTH_DOOR_X + 2, r.bottom - 6, NORTH_DOOR_W - 4, 22);
  ctx.fillStyle = pal.ceoCarpet || (darkSurface ? '#1E3A8A' : '#991B1B');
  ctx.fillRect(NORTH_DOOR_X + 18, r.bottom - 22, NORTH_DOOR_W - 36, 40);
  ctx.fillStyle = darkSurface ? '#3B82F6' : '#F59E0B';
  ctx.fillRect(NORTH_DOOR_X + 18, r.bottom - 22, 2, 40);
  ctx.fillRect(NORTH_DOOR_X + NORTH_DOOR_W - 20, r.bottom - 22, 2, 40);

  // Scoped metrics
  const ceoProf = layout.ceo || DEFAULT_OFFICE_LAYOUT.ceo;
  const cCount = g.candidates.length;
  const blkCount = g.blocked.length;
  const firstCand = g.candidates[0] || null;
  const latestDone = g.done[0] || null;
  const latestDigest = latestDone?.delivery_excerpt ? extractResultDigest(latestDone.delivery_excerpt).headlineShort : '';
  const kbs = scoped(data?.knowledge_sources || []);
  const sources = scoped(data?.sources || []);
  const goals = scoped(data?.goals || []);
  const enabledSources = sources.filter(s => s.enabled).length;
  const readonlyDocs = kbs.filter(s => !s.writable).length;
  const writableDocs = kbs.filter(s => s.writable).length;
  const fReady = Boolean(officeState.feishuAuth?.ready);

  // ============================================================================
  // TOP BACK WALL (y: -294..-206) — Windows + All Scanning & Status Telemetry
  // ============================================================================
  drawOfficeWindow(ctx, wallType, lightMode, t, 22, -278, 84, 52, 3);
  drawOfficeWindow(ctx, wallType, lightMode, t, 854, -278, 84, 52, 4);

  // Wall Monitor 1 (Left-Center, x: 120..346, y: -282..-218) -> 📡 Scanning & Channels
  const chSel = officeState.selected?.kind === 'ceo' && officeState.ceoTab === 'channels';
  const chHover = hoveredKey === 'ceo-channels';
  ctx.fillStyle = darkSurface ? '#090F1E' : '#0F172A';
  roundRectPath(ctx, 120, -282, 226, 64, 7); ctx.fill();
  ctx.strokeStyle = chHover || chSel ? '#38BDF8' : (darkSurface ? '#334155' : '#475569');
  ctx.lineWidth = chHover || chSel ? 2.2 : 1.5;
  ctx.stroke();

  // Animated cyan radar dish inside top wall monitor
  ctx.fillStyle = '#070D19';
  roundRectPath(ctx, 128, -274, 48, 48, 6); ctx.fill();
  ctx.strokeStyle = '#1E3A5F'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.arc(152, -250, 19, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.arc(152, -250, 11, 0, Math.PI * 2); ctx.stroke();
  const sweep = ((t / 1000) * 1.1) % (Math.PI * 2);
  ctx.fillStyle = 'rgba(56, 189, 248, 0.16)';
  ctx.beginPath();
  ctx.moveTo(152, -250);
  ctx.arc(152, -250, 18, sweep - 0.7, sweep);
  ctx.closePath();
  ctx.fill();
  ctx.strokeStyle = '#38BDF8'; ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(152, -250);
  ctx.lineTo(152 + Math.cos(sweep) * 18, -250 + Math.sin(sweep) * 18);
  ctx.stroke();
  ctx.fillStyle = '#38BDF8';
  ctx.beginPath(); ctx.arc(152, -250, 2, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = fReady ? '#22C55E' : '#F59E0B';
  ctx.beginPath(); ctx.arc(169, -267, 3.5, 0, Math.PI * 2); ctx.fill();

  ctx.fillStyle = '#F8FAFC';
  ctx.font = 'bold 10px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
  ctx.fillText('📡 情报扫描通道', 184, -262);
  ctx.fillStyle = '#93C5FD';
  ctx.font = '9.5px "PingFang SC", sans-serif';
  pxText(ctx, `IM ${enabledSources} · 只读文档 ${readonlyDocs}`, 184, -245, 152);
  ctx.fillStyle = fReady ? '#6EE7B7' : '#FCD34D';
  pxText(ctx, fReady ? '● 飞书已认证 · 对话配通道 →' : '○ 飞书待认证 · 扫码/配置 →', 184, -228, 152);

  hitRegions.push({
    key: 'ceo-channels',
    x: 120, y: -282, w: 226, h: 64,
    itemKind: 'ceo',
    itemId: 'ceo',
    ceoTab: 'channels',
    tip: `📡 情报扫描通道 · IM ${enabledSources} · 只读文档 ${readonlyDocs} · ${fReady ? '飞书已认证' : '待个人扫码授权'}`,
    card: {
      kind: 'ceo',
      agentId: 'ceo',
      shirt: ceoProf.shirt || '#1E293B',
      accessory: ceoProf.accessory || 'crown',
      variant: ceoProf.style_idx || 0,
      mood: 'brainstorm',
      title: '📡 情报扫描与信息通道',
      badge: fReady ? '飞书在线' : '待认证',
      badgeTone: fReady ? 'ok' : 'warn',
      subtitle: '飞书 / 钉钉 / 网页与腾讯文档接入',
      statusLine: `IM ${enabledSources} 个启用 · 只读文档 ${readonlyDocs} 份`,
      footer: '点击进入对话配置通道与飞书隔离授权',
    },
  });

  // Wall Plaque 2 (Center, x: 362..598, y: -282..-218) -> 👑 CEO Suite Header & Live Queue Ticker
  const wallSel = officeState.selected?.kind === 'ceo' && (!officeState.ceoTab || officeState.ceoTab === 'dispatch');
  const wallHov = hoveredKey === 'ceo-wall-status';
  ctx.fillStyle = darkSurface ? '#0F172A' : '#3B1806';
  roundRectPath(ctx, 362, -282, 236, 64, 7); ctx.fill();
  ctx.strokeStyle = wallHov || wallSel ? '#F59E0B' : '#B45309';
  ctx.lineWidth = wallHov || wallSel ? 2 : 1.5;
  ctx.stroke();
  ctx.fillStyle = '#FEF3C7';
  ctx.font = 'bold 10.5px "PingFang SC", sans-serif'; ctx.textAlign = 'center';
  pxText(ctx, `👑 ${ceoProf.alias || 'CEO'} 办公室 · 主理套房`, 480, -263, 218);
  ctx.fillStyle = '#FDE68A';
  ctx.font = 'bold 9.5px "PingFang SC", sans-serif';
  ctx.fillText(`待拍板 ${cCount} · 推进 ${g.active.length} · 交付 ${g.done.length}`, 480, -245);
  ctx.fillStyle = blkCount ? '#FCA5A5' : firstCand ? '#93C5FD' : '#6EE7B7';
  ctx.font = '9px "PingFang SC", sans-serif';
  pxText(
    ctx,
    blkCount ? `⚠ 例外：${g.blocked[0].title}` : firstCand ? `📋 待核：${firstCand.title}` : (latestDigest ? `✓ ${latestDigest}` : '收件箱已清空 · 随时收集下发 →'),
    480, -228, 218
  );

  hitRegions.push({
    key: 'ceo-wall-status',
    x: 362, y: -282, w: 236, h: 64,
    itemKind: 'ceo',
    itemId: 'ceo',
    ceoTab: 'dispatch',
    tip: `👑 CEO 指挥状态 · 待拍板 ${cCount} · 推进 ${g.active.length} · 交付 ${g.done.length}`,
  });

  // Wall Board 3 (Right-Center, x: 614..840, y: -282..-218) -> 🎯 OKR Corkboard + 📤 SYNC Share Board
  const gsSel = officeState.selected?.kind === 'ceo' && officeState.ceoTab === 'goals';
  const gsHover = hoveredKey === 'ceo-goals-share';
  ctx.fillStyle = darkSurface ? '#1E293B' : '#FEF3C7';
  roundRectPath(ctx, 614, -282, 108, 64, 6); ctx.fill();
  ctx.strokeStyle = gsHover || gsSel ? '#10B981' : '#D97706';
  ctx.lineWidth = gsHover || gsSel ? 2 : 1.4;
  ctx.stroke();
  const stickyColors = ['#FDE68A', '#BFDBFE', '#A7F3D0'];
  for (let i = 0; i < 3; i++) {
    ctx.fillStyle = stickyColors[i];
    ctx.fillRect(622 + i * 32, -273, 26, 22);
    ctx.fillStyle = '#334155';
    ctx.fillRect(625 + i * 32, -267, 16, 2);
    ctx.fillRect(625 + i * 32, -261, 12, 2);
  }
  ctx.fillStyle = darkSurface ? '#F8FAFC' : '#78350F';
  ctx.font = 'bold 9.5px "PingFang SC", sans-serif'; ctx.textAlign = 'center';
  ctx.fillText(`🎯 专项 · ${goals.length}`, 668, -229);

  ctx.fillStyle = '#090F1E';
  roundRectPath(ctx, 728, -282, 112, 64, 6); ctx.fill();
  ctx.strokeStyle = gsHover || gsSel ? '#10B981' : '#334155';
  ctx.lineWidth = gsHover || gsSel ? 2 : 1.4;
  ctx.stroke();
  ctx.fillStyle = '#10B981';
  roundRectPath(ctx, 738, -271, 34, 16, 4); ctx.fill();
  ctx.fillStyle = '#052E16';
  ctx.font = 'bold 8.5px monospace'; ctx.textAlign = 'center';
  ctx.fillText('SYNC', 755, -260);
  ctx.fillStyle = '#E2E8F0';
  ctx.font = 'bold 9.5px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
  ctx.fillText('共享汇报', 778, -260);
  ctx.fillStyle = '#6EE7B7';
  ctx.font = '9px "PingFang SC", sans-serif';
  pxText(ctx, `可写通道 ${writableDocs}`, 738, -242, 92);
  ctx.fillStyle = '#93C5FD';
  pxText(ctx, '目标与汇报 →', 738, -226, 92);

  hitRegions.push({
    key: 'ceo-goals-share',
    x: 614, y: -282, w: 226, h: 64,
    itemKind: 'ceo',
    itemId: 'ceo',
    ceoTab: 'goals',
    tip: `🎯 专项墙 & 共享汇报 · 专项 ${goals.length} · 可写共享文档 ${writableDocs}`,
    card: {
      kind: 'ceo',
      agentId: 'ceo',
      shirt: ceoProf.shirt || '#1E293B',
      accessory: ceoProf.accessory || 'crown',
      variant: ceoProf.style_idx || 0,
      mood: 'idle',
      title: '🎯 专项墙 & 共享汇报出口',
      badge: `专项 ${goals.length}`,
      badgeTone: 'ok',
      subtitle: '发起专项 · 本地 / 飞书共享汇报同步',
      statusLine: `专项 ${goals.length} 个 · 可写共享汇报 ${writableDocs} 个`,
      footer: '点击管理专项拆解与团队共享上报通道',
    },
  });

  // ============================================================================
  // SPACIOUS EXECUTIVE FLOOR (y: -206..-24) — Sofa Lounge, Executive Desk, Strategy Table
  // ============================================================================

  // ---- Zone A (Left, x: 24..314): 🛋️ 总裁会客沙发区 ----
  const loungeHover = hoveredKey === 'ceo-lounge';
  ctx.fillStyle = darkSurface ? '#1E293B' : '#E7D8C4';
  roundRectPath(ctx, 34, -186, 264, 144, 12); ctx.fill();
  ctx.strokeStyle = loungeHover ? '#2563EB' : (darkSurface ? '#475569' : '#C9AE8B');
  ctx.lineWidth = loungeHover ? 2 : 1.2;
  ctx.strokeRect(40, -180, 252, 132);

  // Corner potted palm / monstera plant (x: 24, y: -202)
  ctx.fillStyle = '#C26D3D'; ctx.fillRect(30, -172, 16, 12);
  ctx.fillStyle = '#9A4E24'; ctx.fillRect(29, -174, 18, 4);
  ctx.fillStyle = '#15803D';
  ctx.fillRect(25, -186, 12, 14);
  ctx.fillRect(39, -188, 13, 15);
  ctx.fillStyle = '#22C55E';
  ctx.fillRect(29, -194, 18, 14);

  // Warm brass standing floor lamp (x: 274, y: -194)
  ctx.fillStyle = '#FDE68A';
  ctx.beginPath(); ctx.arc(274, -174, 20, 0, Math.PI * 2);
  ctx.globalAlpha = darkSurface ? 0.24 : 0.18; ctx.fill(); ctx.globalAlpha = 1;
  ctx.fillStyle = '#64748B'; ctx.fillRect(273, -172, 2, 28);
  ctx.fillStyle = '#475569'; ctx.fillRect(268, -144, 12, 4);
  ctx.fillStyle = '#F59E0B';
  roundRectPath(ctx, 265, -186, 18, 13, 4); ctx.fill();
  ctx.fillStyle = '#FEF3C7'; ctx.fillRect(268, -182, 12, 5);

  // Plush 3-seat leather/navy executive sofa (x: 78, y: -176, w: 156, h: 42)
  ctx.fillStyle = '#1E1B2E';
  roundRectPath(ctx, 78, -176, 156, 42, 8); ctx.fill();
  ctx.fillStyle = darkSurface ? '#1E3A8A' : '#334155';
  roundRectPath(ctx, 82, -172, 148, 34, 6); ctx.fill();
  ctx.fillStyle = darkSurface ? '#172554' : '#1E293B';
  ctx.fillRect(82, -174, 148, 10);
  ctx.fillRect(80, -164, 10, 26);
  ctx.fillRect(222, -164, 10, 26);
  ctx.fillStyle = darkSurface ? '#3B82F6' : '#475569';
  ctx.fillRect(132, -162, 2, 22);
  ctx.fillRect(178, -162, 2, 22);
  // Throw accent pillows
  ctx.fillStyle = '#FDE047'; ctx.fillRect(94, -164, 10, 9);
  ctx.fillStyle = '#FB7185'; ctx.fillRect(208, -164, 10, 9);

  // Left & Right Executive Lounge Armchairs
  for (const ax of [48, 240]) {
    ctx.fillStyle = '#1E1B2E';
    roundRectPath(ctx, ax, -124, 34, 34, 6); ctx.fill();
    ctx.fillStyle = darkSurface ? '#0F766E' : '#854D0E';
    roundRectPath(ctx, ax + 3, -121, 28, 28, 5); ctx.fill();
    ctx.fillStyle = darkSurface ? '#115E59' : '#A16207';
    ctx.fillRect(ax + 5, -119, 24, 7);
  }

  // Walnut Low Coffee Table (x: 102, y: -116, w: 110, h: 44) with teapot, cups & tablet
  ctx.fillStyle = '#261B2E';
  roundRectPath(ctx, 102, -116, 110, 44, 7); ctx.fill();
  ctx.fillStyle = '#78350F';
  roundRectPath(ctx, 105, -111, 104, 36, 5); ctx.fill();
  ctx.fillStyle = '#B45309';
  roundRectPath(ctx, 105, -114, 104, 24, 5); ctx.fill();
  // Tea tray + cups + briefing tablet
  ctx.fillStyle = '#E2E8F0';
  roundRectPath(ctx, 116, -108, 34, 18, 3); ctx.fill();
  ctx.fillStyle = '#FFFFFF';
  ctx.beginPath(); ctx.arc(127, -99, 4.5, 0, Math.PI * 2); ctx.fill();
  ctx.beginPath(); ctx.arc(140, -99, 3.5, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#0F172A';
  roundRectPath(ctx, 166, -107, 32, 16, 3); ctx.fill();
  ctx.fillStyle = '#38BDF8';
  ctx.fillRect(169, -104, 26, 10);

  // Subtle room label pill on lounge rug corner
  ctx.fillStyle = darkSurface ? 'rgba(15, 23, 42, 0.85)' : 'rgba(255, 251, 245, 0.90)';
  roundRectPath(ctx, 46, -64, 88, 16, 4); ctx.fill();
  ctx.fillStyle = darkSurface ? '#E2E8F0' : '#78350F';
  ctx.font = 'bold 9.5px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
  ctx.fillText('🛋️ 会客沙发区', 51, -52.5);

  hitRegions.push({
    key: 'ceo-lounge',
    x: 24, y: -196, w: 290, h: 162,
    itemKind: 'ceo',
    itemId: 'ceo',
    ceoTab: 'dispatch',
    tip: '🛋️ CEO 办公室 · 会客沙发区（点击进入 CEO 指挥台）',
  });

  // ---- Zone B (Center, x: 332..628): 👑 总裁主理办公桌 ----
  const ceoSel = officeState.selected?.kind === 'ceo' && (!officeState.ceoTab || officeState.ceoTab === 'dispatch');
  const ceoHover = hoveredKey === 'ceo-office';

  // Executive crimson/navy gold-trimmed rug
  ctx.fillStyle = pal.ceoCarpet || (darkSurface ? '#172554' : '#7F1D1D');
  roundRectPath(ctx, 346, -190, 224, 150, 10); ctx.fill();
  ctx.strokeStyle = ceoHover || ceoSel ? '#38BDF8' : (darkSurface ? '#3B82F6' : '#F59E0B');
  ctx.lineWidth = ceoHover || ceoSel ? 2.2 : 1.3;
  ctx.strokeRect(352, -184, 212, 138);

  // High-back executive leather chair
  ctx.fillStyle = '#261B2E';
  roundRectPath(ctx, 440, -180, 36, 32, 6); ctx.fill();
  ctx.fillStyle = '#451A03';
  roundRectPath(ctx, 443, -177, 30, 26, 4); ctx.fill();
  ctx.fillStyle = '#B45309'; ctx.fillRect(446, -175, 24, 5);

  if (globalThis.PixelSprites) {
    PixelSprites.drawAgent(ctx, {
      id: 'ceo',
      x: 458,
      y: -138,
      shirt: ceoProf.shirt || '#1E293B',
      accessory: ceoProf.accessory || 'crown',
      variant: ceoProf.style_idx || 0,
      mood: (cCount || blkCount) ? 'running' : 'idle',
      facing: 1,
      seated: true,
      scale: 2,
      t,
    });
  }

  // Wide mahogany executive desk (x: 368..548, y: -140..-94)
  ctx.fillStyle = '#261B2E';
  roundRectPath(ctx, 368, -140, 180, 46, 6); ctx.fill();
  ctx.fillStyle = pal.ceoDesk || '#78350F';
  roundRectPath(ctx, 370, -130, 176, 34, 4); ctx.fill();
  ctx.fillStyle = '#B45309';
  roundRectPath(ctx, 370, -138, 176, 13, 4); ctx.fill();
  // Brass nameplate
  ctx.fillStyle = '#FDE68A';
  roundRectPath(ctx, 434, -108, 48, 12, 3); ctx.fill();
  ctx.fillStyle = '#78350F';
  ctx.font = 'bold 8.5px monospace'; ctx.textAlign = 'center';
  ctx.fillText('CEO · HQ', 458, -99);

  // Dual monitor + banker's desk lamp + brass seal + folder stack
  ctx.fillStyle = '#1E293B'; ctx.fillRect(378, -166, 46, 28);
  ctx.fillStyle = cCount ? '#1D4ED8' : blkCount ? '#B45309' : '#0F172A';
  ctx.fillRect(381, -163, 40, 22);
  ctx.fillStyle = cCount || blkCount ? '#FEF08A' : '#86EFAC';
  ctx.font = 'bold 9.5px monospace'; ctx.textAlign = 'center';
  ctx.fillText(cCount ? `IN:${cCount}` : blkCount ? `DEC:${blkCount}` : 'READY', 401, -148.5);
  ctx.fillStyle = '#F59E0B';
  ctx.beginPath(); ctx.arc(452, -140, 5, Math.PI, 0); ctx.fill();
  ctx.fillStyle = '#78350F'; ctx.fillRect(446, -140, 12, 3);
  // Green glass banker's lamp on right side of desk
  ctx.fillStyle = '#92400E'; ctx.fillRect(524, -142, 8, 4);
  ctx.fillStyle = '#D97706'; ctx.fillRect(527, -152, 2, 10);
  ctx.fillStyle = '#10B981';
  roundRectPath(ctx, 518, -160, 18, 9, 3); ctx.fill();
  const stackN = Math.min(4, cCount);
  for (let i = 0; i < stackN; i++) {
    const fy = -141 - i * 4.5;
    ctx.fillStyle = i === stackN - 1 ? '#FFFFFF' : '#E2E8F0';
    ctx.fillRect(478, fy, 34, 8);
    ctx.fillStyle = i % 2 === 0 ? '#2563EB' : '#F59E0B';
    ctx.fillRect(478, fy, 8, 3);
  }

  // Two guest chairs facing CEO desk, flanking the runner carpet
  for (const gx of [380, 506]) {
    ctx.fillStyle = '#1E1B2E';
    roundRectPath(ctx, gx, -78, 30, 26, 5); ctx.fill();
    ctx.fillStyle = darkSurface ? '#334155' : '#92400E';
    roundRectPath(ctx, gx + 3, -75, 24, 20, 4); ctx.fill();
  }

  const previousMaterial = new Set((data?.weekly_packets || []).map(p => p.candidate).filter(Boolean));
  const hasUpdatedMaterial = g.candidates.some(x => previousMaterial.has(x.id));
  if (blkCount > 0) {
    drawBubble(ctx, 458, -198, `需 CEO 决策 (${blkCount})`, 'warn', t);
  } else if (cCount > 0) {
    drawBubble(ctx, 458, -198, hasUpdatedMaterial ? `有更新 · 待拍板 (${cCount})` : `待 CEO 拍板 (${cCount})`, hasUpdatedMaterial ? 'warn' : 'info', t);
  }

  hitRegions.push({
    key: 'ceo-office',
    x: 342, y: -194, w: 232, h: 160,
    itemKind: 'ceo',
    itemId: 'ceo',
    ceoTab: 'dispatch',
    tip: `CEO 办公室 · 待拍板 ${cCount} · 推进 ${g.active.length} · 交付 ${g.done.length}（点击进入 CEO 指挥台）`,
    card: {
      kind: 'ceo',
      agentId: 'ceo',
      shirt: ceoProf.shirt || '#1E293B',
      accessory: ceoProf.accessory || 'crown',
      variant: ceoProf.style_idx || 0,
      mood: (cCount || blkCount) ? 'running' : 'brainstorm',
      title: `${ceoProf.alias || 'CEO'} · 主理人`,
      badge: blkCount ? `需决策 ${blkCount}` : cCount ? `待拍板 ${cCount}` : '指挥就绪',
      badgeTone: blkCount ? 'warn' : cCount ? 'run' : 'ok',
      subtitle: OFFICE_AGENT_ROLES.ceo || '收集整理 / 决策拍板与任务下发',
      statusLine: `推进 ${g.active.length} · 待拍板 ${cCount} · 已交付 ${g.done.length}`,
      footer: '点击进入 CEO 指挥台收集并下发',
    },
  });

  // ---- Zone C (Right, x: 646..936): 🎯 战略讨论桌 & 总裁书柜 ----
  const stratHover = hoveredKey === 'ceo-strategy';
  ctx.fillStyle = darkSurface ? '#1E293B' : '#E7DEC9';
  roundRectPath(ctx, 646, -186, 286, 144, 12); ctx.fill();
  ctx.strokeStyle = stratHover ? '#10B981' : (darkSurface ? '#475569' : '#C9AE8B');
  ctx.lineWidth = stratHover ? 2 : 1.2;
  ctx.strokeRect(652, -180, 274, 132);

  // Executive bookcase / credenza against upper-right wall (x: 842..926, y: -198..-160)
  ctx.fillStyle = '#451A03';
  roundRectPath(ctx, 840, -198, 86, 36, 4); ctx.fill();
  ctx.fillStyle = '#78350F';
  ctx.fillRect(844, -194, 78, 28);
  const shelfCols = ['#EF4444', '#3B82F6', '#10B981', '#F59E0B', '#8B5CF6', '#14B8A6', '#F97316'];
  for (let i = 0; i < 7; i++) {
    ctx.fillStyle = shelfCols[i % shelfCols.length];
    ctx.fillRect(848 + i * 10, -190, 7, 10);
    ctx.fillStyle = shelfCols[(i + 2) % shelfCols.length];
    ctx.fillRect(848 + i * 10, -177, 7, 8);
  }

  // 4 Wooden Conference Chairs (2 above, 2 below strategy table)
  for (const cx of [706, 782]) {
    for (const cy of [-160, -68]) {
      ctx.fillStyle = '#1E1B2E';
      roundRectPath(ctx, cx, cy, 26, 20, 4); ctx.fill();
      ctx.fillStyle = darkSurface ? '#065F46' : '#B45309';
      roundRectPath(ctx, cx + 3, cy + 3, 20, 14, 3); ctx.fill();
    }
  }

  // Rounded Walnut Strategy Conference Table (x: 672..838, y: -144..-72)
  ctx.fillStyle = '#261B2E';
  roundRectPath(ctx, 672, -144, 166, 72, 14); ctx.fill();
  ctx.fillStyle = '#78350F';
  roundRectPath(ctx, 675, -140, 160, 64, 12); ctx.fill();
  ctx.fillStyle = '#D99B58';
  roundRectPath(ctx, 678, -138, 154, 56, 10); ctx.fill();
  // Blueprint sheet + sticky cards + coffee mug on conference table
  ctx.fillStyle = '#EFF6FF';
  roundRectPath(ctx, 706, -128, 72, 36, 3); ctx.fill();
  ctx.strokeStyle = '#3B82F6'; ctx.lineWidth = 1; ctx.strokeRect(710, -124, 64, 28);
  ctx.fillStyle = '#93C5FD'; ctx.fillRect(716, -118, 42, 3);
  ctx.fillStyle = '#10B981'; ctx.fillRect(716, -110, 50, 3);
  ctx.fillStyle = '#F59E0B'; ctx.fillRect(716, -103, 30, 3);
  ctx.fillStyle = '#FDE047'; ctx.fillRect(788, -122, 18, 16);
  ctx.fillStyle = '#FFFFFF';
  ctx.beginPath(); ctx.arc(802, -94, 5, 0, Math.PI * 2); ctx.fill();

  // Corner plant bottom right (x: 896, y: -74)
  ctx.fillStyle = '#C26D3D'; ctx.fillRect(894, -68, 16, 12);
  ctx.fillStyle = '#9A4E24'; ctx.fillRect(893, -70, 18, 4);
  ctx.fillStyle = '#15803D';
  ctx.fillRect(889, -82, 12, 14);
  ctx.fillRect(903, -84, 13, 15);
  ctx.fillStyle = '#22C55E';
  ctx.fillRect(893, -90, 18, 14);

  // Subtle label pill on bottom-right rug corner
  ctx.fillStyle = darkSurface ? 'rgba(15, 23, 42, 0.85)' : 'rgba(255, 251, 245, 0.90)';
  roundRectPath(ctx, 658, -64, 96, 16, 4); ctx.fill();
  ctx.fillStyle = darkSurface ? '#E2E8F0' : '#065F46';
  ctx.font = 'bold 9.5px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
  ctx.fillText('🎯 战略讨论桌', 663, -52.5);

  hitRegions.push({
    key: 'ceo-strategy',
    x: 646, y: -196, w: 290, h: 162,
    itemKind: 'ceo',
    itemId: 'ceo',
    ceoTab: 'goals',
    tip: `🎯 CEO 办公室 · 战略讨论桌（点击管理目标 ${goals.length} 与共享汇报 ${writableDocs}）`,
  });

  ctx.restore();
}

function drawStationUnit(ctx, slot, pal, lightMode, hitRegions, hoveredKey, roamingAgents, t, stationBrowser = null) {
  const { station, assigned } = slot;
  const dx = station.gx * CELL;
  const dy = station.gy * CELL;
  const task = assigned ? assigned.task : null;
  const configured = assigned ? assigned.configured : true;
  const isBlocked = task && task.status === 'blocked';
  const isDoneReview = Boolean(task && task.status === 'done');
  const isPaused = task && task.status === 'paused';
  const isWaiting = task && ['waiting', 'remote', 'publishing'].includes(task.status);
  const isRunning = task && ['running', 'queued'].includes(task.status);
  const isBriefing = Boolean(task && !officeState.diyMode && officeState.briefingTaskId === task.id);
  const isSel = task
    ? (['task', 'done'].includes(officeState.selected?.kind) && officeState.selected?.id === task.id)
    : (officeState.selected?.kind === 'station' && officeState.selected?.id === station.id);
  const isHov = hoveredKey === 'station-' + station.id;

  // Move independent task agent sprite cleanly from CEO Office / desk to foreground briefing spot
  let seatedAtDesk = false;
  let mood = 'idle';
  if (assigned) {
    const tid = task.id;
    let ta = officeState.taskAgents[tid];
    if (!ta) {
      const pulled = pullIdleAgentNear(assigned.engine, dx + 80, dy + 44);
      ta = pulled
        ? { x: pulled.x, y: pulled.y, dir: 1, facing: 1 }
        : { x: NORTH_DOOR_X + NORTH_DOOR_W / 2, y: 14, dir: 1, facing: 1 };
      officeState.taskAgents[tid] = ta;
    }
    let targetPos;
    if (isBriefing) {
      const cam = officeState.camera || { maxX: OFFICE_W, maxY: OFFICE_H, offsetX: 0, offsetY: 0, scale: 1 };
      const cvEl = typeof document !== 'undefined' ? document.getElementById('officeCanvas') : null;
      const bubEl = typeof document !== 'undefined' ? document.getElementById('officeBriefingBubble') : null;
      const BRIEFING_SPOT = computeBriefingSpot(cam, cvEl, bubEl);
      syncBriefingTailPosition(bubEl, BRIEFING_SPOT.tailBottomPx);
      targetPos = BRIEFING_SPOT;
    } else {
      const loungeSpot = LOUNGE_SLOTS[0];
      targetPos = (configured && !isPaused) ? { x: dx + 80, y: dy + 44 } : loungeSpot;
    }
    const dist = Math.hypot(targetPos.x - ta.x, targetPos.y - ta.y);
    if (dist > 3) {
      stepCampusActor(ta, targetPos.x, targetPos.y, isBriefing ? 68 : 9.5, activeOfficeLayout(), { direct: isBriefing });
      ta.dir = ta.facing || 1;
      mood = 'walking';
    } else {
      ta.x = targetPos.x;
      ta.y = targetPos.y;
      ta.dir = isBriefing ? -1 : 1;
      if (isBlocked) mood = 'blocked';
      else if (isDoneReview) mood = 'done';
      else if (isWaiting) mood = 'waiting';
      else if (isBriefing) mood = 'idle';
      else if (!isPaused) mood = 'running';
      else mood = 'idle';
    }
    seatedAtDesk = configured && !isPaused && !isBriefing && dist <= 3;
    if (configured && !seatedAtDesk) {
      roamingAgents.push({
        id: assigned.engine,
        x: ta.x,
        y: ta.y,
        shirt: assigned.profile.shirt,
        accessory: assigned.profile.accessory,
        variant: assigned.variant,
        mood,
        facing: ta.dir || 1,
        isBriefingSpot: isBriefing,
        scale: isBriefing && dist <= 24 ? 2.6 : 2,
        spotlight: isBriefing ? (isBlocked ? 'warn' : isDoneReview ? 'ok' : 'run') : '',
      });
    }
  }

  ctx.save();
  if (lightMode === 'night' && assigned && configured && !isPaused) {
    const glow = ctx.createRadialGradient(dx + 80, dy + 34, 6, dx + 80, dy + 34, 70);
    glow.addColorStop(0, isBlocked ? 'rgba(245, 158, 11, 0.25)' : isDoneReview ? 'rgba(16, 185, 129, 0.24)' : 'rgba(96, 165, 250, 0.20)');
    glow.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = glow;
    ctx.beginPath(); ctx.arc(dx + 80, dy + 34, 70, 0, Math.PI * 2); ctx.fill();
  }

  if (isSel || isHov || isBlocked || isDoneReview) {
    ctx.fillStyle = isBlocked ? 'rgba(245, 158, 11, 0.10)' : isDoneReview ? 'rgba(16, 185, 129, 0.11)' : 'rgba(37, 99, 235, 0.08)';
    roundRectPath(ctx, dx + 4, dy + 2, 152, 118, 8); ctx.fill();
    ctx.strokeStyle = isSel ? '#2563EB' : isBlocked ? '#D97706' : isDoneReview ? '#10B981' : '#60A5FA';
    ctx.lineWidth = isSel ? 2.2 : isDoneReview ? 1.8 : 1.4;
    ctx.stroke();
  }

  // Chair back behind sprite
  ctx.fillStyle = '#261B2E';
  roundRectPath(ctx, dx + 64, dy + 17, 32, 26, 5); ctx.fill();
  ctx.fillStyle = assigned && configured ? '#475569' : '#334155';
  roundRectPath(ctx, dx + 66, dy + 19, 28, 22, 4); ctx.fill();
  ctx.fillStyle = assigned && configured ? '#64748B' : '#475569';
  ctx.fillRect(dx + 69, dy + 21, 22, 5);

  // Seated 16x16 RPG Chibi Employee
  if (seatedAtDesk && assigned && globalThis.PixelSprites) {
    PixelSprites.drawAgent(ctx, {
      id: assigned.engine,
      x: dx + 80,
      y: dy + 44,
      shirt: assigned.profile.shirt,
      accessory: assigned.profile.accessory,
      variant: assigned.variant,
      mood,
      facing: 1,
      seated: true,
      scale: 2,
      t,
    });
  }

  // Foreground desk
  const deskOnline = !assigned || configured;
  ctx.fillStyle = 'rgba(15, 23, 42, 0.18)';
  ctx.fillRect(dx + 18, dy + 63, 124, 6);
  ctx.fillStyle = '#261B2E';
  roundRectPath(ctx, dx + 14, dy + 42, 132, 23, 4); ctx.fill();
  ctx.fillStyle = deskOnline ? pal.deskTop : '#94A3B8';
  ctx.fillRect(dx + 16, dy + 44, 128, 12);
  ctx.fillStyle = 'rgba(255,255,255,0.22)';
  ctx.fillRect(dx + 16, dy + 44, 128, 2);
  ctx.fillStyle = deskOnline ? pal.deskFront : '#64748B';
  ctx.fillRect(dx + 16, dy + 56, 128, 7);
  ctx.fillStyle = pal.deskTrim;
  ctx.fillRect(dx + 20, dy + 63, 6, 7);
  ctx.fillRect(dx + 134, dy + 63, 6, 7);

  // Dual monitors flanking center gap (left 15..59, right 101..138)
  ctx.fillStyle = '#261B2E';
  ctx.fillRect(dx + 15, dy + 17, 45, 29);
  ctx.fillRect(dx + 101, dy + 20, 38, 25);
  ctx.fillStyle = '#1E293B';
  ctx.fillRect(dx + 17, dy + 19, 41, 25);
  ctx.fillRect(dx + 103, dy + 22, 34, 21);
  ctx.fillStyle = '#334155';
  ctx.fillRect(dx + 34, dy + 45, 7, 3);
  ctx.fillRect(dx + 116, dy + 44, 6, 3);

  const screenL = { x: dx + 19, y: dy + 21, w: 37, h: 20 };
  const screenR = { x: dx + 105, y: dy + 24, w: 30, h: 16 };
  if (!assigned) {
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
    ctx.fillRect(screenR.x, screenR.y, screenR.w, screenR.h);
    if (stationBrowser) {
      ctx.fillStyle = '#34D399';
      ctx.font = 'bold 8.5px monospace'; ctx.textAlign = 'center';
      ctx.fillText('WEB', screenR.x + 15, screenR.y + 11.5);
    } else {
      ctx.fillStyle = 'rgba(96, 165, 250, 0.55)';
      ctx.font = 'bold 9px monospace'; ctx.textAlign = 'center';
      ctx.fillText('OPEN', screenL.x + 18, screenL.y + 13);
      ctx.fillStyle = 'rgba(148, 163, 184, 0.40)';
      ctx.fillRect(screenR.x + 6, screenR.y + 7, 18, 2);
    }
  } else if (!configured) {
    ctx.fillStyle = '#2D1605';
    ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
    ctx.fillRect(screenR.x, screenR.y, screenR.w, screenR.h);
    ctx.fillStyle = '#F59E0B';
    ctx.font = 'bold 9px monospace'; ctx.textAlign = 'center';
    ctx.fillText('NO ENG', screenL.x + 18, screenL.y + 13);
    ctx.fillText('!', screenR.x + 15, screenR.y + 12);
  } else if (isBlocked) {
    ctx.fillStyle = '#451A03';
    ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
    ctx.fillRect(screenR.x, screenR.y, screenR.w, screenR.h);
    ctx.fillStyle = Math.floor(t / 350) % 2 ? '#F59E0B' : '#FCD34D';
    ctx.font = 'bold 10px monospace'; ctx.textAlign = 'center';
    ctx.fillText('! 停靠', screenL.x + 18, screenL.y + 13.5);
    ctx.fillStyle = '#F59E0B';
    ctx.fillRect(screenR.x + 4, screenR.y + 4, 22, 3);
    ctx.fillRect(screenR.x + 4, screenR.y + 9, 14, 3);
  } else if (isPaused) {
    ctx.fillStyle = '#1E293B';
    ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
    ctx.fillRect(screenR.x, screenR.y, screenR.w, screenR.h);
    ctx.fillStyle = '#F59E0B';
    ctx.fillRect(screenL.x + 13, screenL.y + 5, 4, 10);
    ctx.fillRect(screenL.x + 20, screenL.y + 5, 4, 10);
  } else if (isDoneReview) {
    ctx.fillStyle = '#052E16';
    ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
    ctx.fillRect(screenR.x, screenR.y, screenR.w, screenR.h);
    ctx.fillStyle = '#34D399';
    ctx.font = 'bold 9px monospace'; ctx.textAlign = 'center';
    ctx.fillText('DONE ✓', screenL.x + 18.5, screenL.y + 13);
    ctx.fillStyle = '#10B981';
    ctx.fillRect(screenR.x + 4, screenR.y + 4, 20, 2.5);
    ctx.fillRect(screenR.x + 4, screenR.y + 8.5, 16, 2.5);
    ctx.fillRect(screenR.x + 4, screenR.y + 13, 12, 2.5);
  } else if (isWaiting) {
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
    ctx.fillRect(screenR.x, screenR.y, screenR.w, screenR.h);
    const dotIdx = Math.floor(t / 300) % 3;
    for (let i = 0; i < 3; i++) {
      ctx.fillStyle = i === dotIdx ? '#38BDF8' : '#334155';
      ctx.fillRect(screenL.x + 9 + i * 8, screenL.y + 8, 4, 4);
    }
    ctx.fillStyle = '#38BDF8';
    ctx.fillRect(screenR.x + 5, screenR.y + 6, 20, 3);
  } else {
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
    ctx.fillRect(screenR.x, screenR.y, screenR.w, screenR.h);
    const shift = Math.floor(t / 240) % 4;
    if (task.flow === 'research') {
      [6, 11, 8, 14].forEach((bh, idx) => {
        ctx.fillStyle = idx === shift ? '#38BDF8' : '#A78BFA';
        ctx.fillRect(screenL.x + 5 + idx * 7, screenL.y + 17 - bh, 5, bh);
      });
    } else if (task.flow === 'archive') {
      ctx.fillStyle = '#10B981';
      ctx.fillRect(screenL.x + 6, screenL.y + 5, 24, 3);
      ctx.fillRect(screenL.x + 6, screenL.y + 11, 16, 3);
      ctx.fillStyle = '#34D399';
      ctx.font = 'bold 9.5px monospace'; ctx.textAlign = 'center';
      ctx.fillText('SHA✓', screenR.x + 15, screenR.y + 11.5);
    } else {
      const cCols = ['#60A5FA', '#34D399', '#FBBF24', '#F472B6'];
      for (let i = 0; i < 4; i++) {
        const lw = 10 + ((i * 7 + shift * 5) % 22);
        ctx.fillStyle = cCols[(i + shift) % 4];
        ctx.fillRect(screenL.x + 4, screenL.y + 3 + i * 4, lw, 2);
      }
      ctx.fillStyle = '#22D3EE';
      ctx.fillRect(screenR.x + 4, screenR.y + 4, 18, 2);
      ctx.fillRect(screenR.x + 4, screenR.y + 9, 12, 2);
    }
  }

  if (stationBrowser) {
    const bThumb = OFFICE_BROWSER_THUMBS[stationBrowser.slot];
    if (bThumb?.ready && bThumb.img) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(screenL.x, screenL.y, screenL.w, screenL.h);
      ctx.clip();
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(bThumb.img, screenL.x, screenL.y, screenL.w, screenL.h);
      ctx.fillStyle = 'rgba(255, 255, 255, 0.14)';
      ctx.fillRect(screenL.x, screenL.y, screenL.w, 1.5);
      ctx.restore();
    } else {
      ctx.fillStyle = '#0F172A';
      ctx.fillRect(screenL.x, screenL.y, screenL.w, screenL.h);
      ctx.fillStyle = '#2563EB';
      ctx.fillRect(screenL.x + 2, screenL.y + 2, screenL.w - 4, 3);
      ctx.fillStyle = '#E2E8F0';
      ctx.fillRect(screenL.x + 3, screenL.y + 7, 22, 3);
      ctx.fillRect(screenL.x + 3, screenL.y + 12, 16, 2);
      ctx.fillStyle = '#38BDF8';
      ctx.fillRect(screenL.x + 27, screenL.y + 7, 7, 8);
    }
    ctx.fillStyle = Math.floor(t / 450) % 2 ? '#10B981' : '#34D399';
    ctx.fillRect(dx + 54, dy + 18, 4, 4);
  }

  // Keyboard & Typing Hands
  ctx.fillStyle = '#0F172A'; ctx.fillRect(dx + 64, dy + 47, 32, 7);
  ctx.fillStyle = '#94A3B8'; ctx.fillRect(dx + 66, dy + 49, 28, 3);
  if (seatedAtDesk && assigned && globalThis.PixelSprites) {
    PixelSprites.drawTypingHands(ctx, dx + 80, dy + 47, mood, t);
  }
  ctx.fillStyle = '#261B2E'; ctx.fillRect(dx + 22, dy + 48, 8, 7);
  ctx.fillStyle = '#FFFFFF'; ctx.fillRect(dx + 23, dy + 49, 6, 5);
  ctx.fillStyle = '#FEF08A'; ctx.fillRect(dx + 129, dy + 48, 8, 7);

  // Micro-HUD Plinth (dy + 72 .. dy + 119)
  const px = dx + 6, py = dy + 72, pw = 148, ph = 47;
  ctx.fillStyle = pal.plinthBg;
  roundRectPath(ctx, px, py, pw, ph, 6); ctx.fill();
  ctx.strokeStyle = isBlocked || (!configured && assigned) ? '#D97706' : isSel ? '#2563EB' : isDoneReview ? '#10B981' : pal.plinthBorder;
  ctx.lineWidth = 1.2;
  ctx.stroke();

  if (assigned) {
    const dotCol = !configured ? '#F59E0B' : isBlocked ? '#D97706' : isDoneReview ? '#10B981' : isWaiting ? '#0EA5E9' : isPaused ? '#F59E0B' : isRunning ? '#2563EB' : '#10B981';
    ctx.fillStyle = dotCol;
    ctx.beginPath(); ctx.arc(px + 10, py + 11, 3.5, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = pal.plinthText;
    ctx.font = 'bold 10.5px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
    pxText(ctx, assigned.instanceLabel, px + 17, py + 14.5, 76);

    ctx.textAlign = 'right';
    ctx.font = 'bold 9.5px "PingFang SC", sans-serif';
    if (!configured) {
      ctx.fillStyle = '#B45309';
      ctx.fillText('缺执行入口', px + pw - 7, py + 14.5);
    } else if (isBriefing) {
      ctx.fillStyle = isDoneReview ? '#059669' : isBlocked ? '#B45309' : '#2563EB';
      ctx.fillText('汇报中…', px + pw - 7, py + 14.5);
    } else if (isDoneReview) {
      ctx.fillStyle = '#059669';
      ctx.fillText('待你验收', px + pw - 7, py + 14.5);
    } else {
      ctx.fillStyle = isBlocked ? '#B45309' : isWaiting ? '#0284C7' : isPaused ? '#B45309' : '#2563EB';
      ctx.fillText(statuses[task.status] || '推进中', px + pw - 7, py + 14.5);
    }

    ctx.textAlign = 'left';
    const flowTag = flows[task.flow] ? `[${flows[task.flow].slice(0, 2)}] ` : '';
    const activeTaskTitle = task.current_title || task.title || '';
    ctx.fillStyle = pal.plinthText;
    ctx.font = '10px "PingFang SC", sans-serif';
    pxText(ctx, flowTag + activeTaskTitle, px + 8, py + 28.5, pw - 16);

    const { total, doneCount, currentStep } = stageProgressParts(task);
    const barW = 68;
    const segGap = 2;
    const segW = Math.max(6, Math.floor((barW - segGap * (total - 1)) / total));
    for (let i = 0; i < total; i++) {
      const sx = px + 8 + i * (segW + segGap);
      ctx.fillStyle = i < doneCount ? '#10B981'
        : i === doneCount ? (isBlocked || !configured ? '#F59E0B' : isPaused ? '#94A3B8' : '#2563EB')
        : 'rgba(148, 163, 184, 0.30)';
      ctx.fillRect(sx, py + 36, segW, 5);
      if (i === doneCount && isRunning && configured && !isPaused && segW >= 10) {
        const travel = Math.max(4, segW - 6);
        const pulseX = sx + Math.floor((t / 75) % travel);
        ctx.fillStyle = '#93C5FD';
        ctx.fillRect(pulseX, py + 36, Math.min(8, segW - (pulseX - sx)), 5);
      }
    }
    ctx.fillStyle = pal.plinthSub;
    ctx.font = '9px "PingFang SC", sans-serif'; ctx.textAlign = 'right';
    pxText(ctx, isDoneReview ? `${total}/${total} 待验收` : `${Math.min(doneCount + 1, total)}/${total} ${currentStep}`, px + pw - 7, py + 41.5, 68);

    if (!isBriefing) {
      if (isBlocked) drawBubble(ctx, dx + 80, dy - 16, '需处理 · 点工位决策', 'warn', t);
      else if (!configured) drawBubble(ctx, dx + 80, dy - 16, `未配置 ${assigned.engine}`, 'warn', t);
      else if (isDoneReview) drawBubble(ctx, dx + 80, dy - 16, '✓ 待你验收 · 点工位查收', 'ok', t);
      else if (isWaiting) drawBubble(ctx, dx + 80, dy - 16, task.status === 'publishing' ? '核实发布回执中…' : '等待材料/回执中', 'info', t);
    }
  } else {
    ctx.fillStyle = '#94A3B8';
    ctx.beginPath(); ctx.arc(px + 10, py + 11, 3.5, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = pal.plinthText;
    ctx.font = 'bold 10.5px "PingFang SC", sans-serif'; ctx.textAlign = 'left';
    pxText(ctx, station.label || '空工位', px + 17, py + 14.5, 84);
    ctx.fillStyle = '#15803D';
    ctx.font = 'bold 9.5px "PingFang SC", sans-serif'; ctx.textAlign = 'right';
    ctx.fillText('空工位', px + pw - 7, py + 14.5);
    ctx.textAlign = 'left';
    ctx.fillStyle = pal.plinthSub;
    ctx.font = '9.5px "PingFang SC", sans-serif';
    pxText(ctx, '公共席位空闲', px + 8, py + 29, pw - 16);
    ctx.fillText('点击可派活给任意引擎', px + 8, py + 42);
  }

  const stProf = assigned ? profileForEngine(activeOfficeLayout(), assigned.engine) : null;
  const stSeat = assigned ? officeState.seatMap?.[task.id] : null;
  const stTaskTitle = task ? (task.current_title || task.title || '') : '';
  hitRegions.push({
    key: 'station-' + station.id,
    x: dx + 4, y: dy + 2, w: 152, h: 118,
    itemKind: task ? (isDoneReview ? 'done' : 'task') : 'station',
    itemId: task ? task.id : station.id,
    tip: task
      ? (isDoneReview
        ? `${station.label} · ${assigned.instanceLabel} · ${stTaskTitle} (已完成，点击验收查收)`
        : `${station.label} · ${assigned.instanceLabel} · ${stTaskTitle} (${statuses[task.status]})`)
      : `${station.label} · 空工位（点击快速派工）`,
    card: task
      ? {
        kind: 'agent',
        agentId: assigned.engine,
        shirt: stProf?.shirt || '#2563EB',
        accessory: stProf?.accessory || 'none',
        variant: stSeat?.variant ?? stProf?.style_idx ?? 0,
        mood: isBlocked ? 'blocked' : isDoneReview ? 'done' : 'running',
        title: `${assigned.instanceLabel || stProf?.alias || assigned.engine} · ${station.label}`,
        badge: isDoneReview ? '待验收' : isBlocked ? '需处理' : isPaused ? '已暂停' : (statuses[task.status] || '推进中'),
        badgeTone: isDoneReview ? 'ok' : (isBlocked || isPaused || !configured) ? 'warn' : 'run',
        subtitle: OFFICE_AGENT_ROLES[assigned.engine] || '共享工位执勤中',
        statusLine: `${flows[task.flow] ? `[${flows[task.flow]}] ` : ''}${stTaskTitle}`,
        footer: isDoneReview ? '点击打开汇报气泡并核对交付' : isBlocked ? '点击查看例外原因并处理' : '点击查看实时推进详情',
      }
      : {
        kind: 'station-empty',
        title: `${station.label || '空工位'} · 公共席位`,
        badge: stationBrowser ? '浏览器活跃' : '空闲可派',
        badgeTone: stationBrowser ? 'ok' : 'muted',
        subtitle: '所有引擎共享工位 · 先到先入座',
        statusLine: stationBrowser ? `已挂载 ${stationBrowser.label} 实时画面` : '当前无在岗任务',
        footer: '点击此空工位即可直接指定派工',
      },
  });
  if (stationBrowser) {
    hitRegions.push({
      key: 'station-browser-' + station.id,
      x: dx + 15, y: dy + 17, w: 45, h: 29,
      action: 'openBrowserSlot',
      browserSlot: stationBrowser.slot,
      tip: `${stationBrowser.label} 专属浏览器正在运行 · 点击放大实时接管`,
      card: {
        kind: 'browser',
        slot: stationBrowser.slot,
        title: `${stationBrowser.label || stationBrowser.slot} · 专属浏览器`,
        badge: '实时画面',
        badgeTone: 'ok',
        subtitle: `端口 :${stationBrowser.port || ''} · ${stationBrowser.mode === 'visible' ? '桌面独立窗口' : '后台托管视图'}`,
        statusLine: OFFICE_BROWSER_THUMBS[stationBrowser.slot]?.ready ? `已投屏至 ${station.label} 副屏` : `正在加载 ${station.label} 网页画面…`,
        footer: '点击左屏可直接弹出实时操作窗',
      },
    });
  }
  ctx.restore();
}

function drawOfficePet(ctx, layout, pal, t, hitRegions) {
  const petCfg = layout.pet || {};
  if (!petCfg.enabled || petCfg.kind === 'none') return;
  const spots = collectPetCampusSpots(layout);
  const bedSpot = spots[0] || { id: 'pet-bed', x: 260, y: 458, zoneId: 'main', zoneLabel: '软垫宠物窝', activity: '窝里呼呼大睡', preferredState: 'sleep' };
  const p = officeState.pet;
  const scope = typeof officeScope === 'function' ? officeScope() : 'all';
  if (!p.initialized) {
    const saved = typeof loadSavedCampusActors === 'function' ? loadSavedCampusActors(scope)?.pet : null;
    const sx = Number(saved?.x);
    const sy = Number(saved?.y);
    const savedZone = Number.isFinite(sx) && Number.isFinite(sy) ? zoneOfWorldPoint(sx, sy) : '';
    const savedValid = saved && Number.isFinite(sx) && Number.isFinite(sy) && sx >= -330 && sx <= 1290 && sy >= -280 && sy <= 740
      && (savedZone === 'main' || savedZone === 'north' || (layout.zones || []).some(z => z.id === savedZone));
    if (savedValid) {
      const mapped = spots.find(s => s.id === saved.spotId) || bedSpot;
      p.x = sx;
      p.y = sy;
      p.tx = mapped.x;
      p.ty = mapped.y;
      p.dir = saved.dir === -1 ? -1 : 1;
      p.facing = p.dir;
      p.spotId = mapped.id;
      p.zoneId = mapped.zoneId;
      p.zoneLabel = mapped.zoneLabel;
      p.activity = mapped.activity;
      p.preferredState = mapped.preferredState || saved.state || 'sleep';
      const dist = Math.hypot(p.tx - p.x, p.ty - p.y);
      p.moving = dist > 2;
      p.state = p.moving ? 'walk' : (saved.state || p.preferredState);
      p.nextSwitchAt = p.moving ? 0 : (t + 22000 + Math.floor(Math.random() * 14000));
      p._pathKey = '';
      p.initialized = true;
    } else {
      p.x = bedSpot.x;
      p.y = bedSpot.y;
      p.tx = bedSpot.x;
      p.ty = bedSpot.y;
      p.spotId = bedSpot.id;
      p.zoneId = bedSpot.zoneId;
      p.zoneLabel = bedSpot.zoneLabel;
      p.activity = bedSpot.activity;
      p.preferredState = bedSpot.preferredState;
      p.state = 'sleep';
      p.moving = false;
      p.initialized = true;
      p.nextSwitchAt = t + 22000 + Math.floor(Math.random() * 16000);
    }
  } else {
    const mapped = spots.find(s => s.id === p.spotId);
    if (!mapped) {
      p.spotId = bedSpot.id;
      p.zoneId = bedSpot.zoneId;
      p.zoneLabel = bedSpot.zoneLabel;
      p.activity = bedSpot.activity;
      p.preferredState = bedSpot.preferredState;
      p.tx = bedSpot.x;
      p.ty = bedSpot.y;
      p._pathKey = '';
      p.nextSwitchAt = 0;
    } else if (!p.moving && p.spotId === 'pet-bed' && (Math.abs(p.tx - mapped.x) > 1 || Math.abs(p.ty - mapped.y) > 1)) {
      p.tx = mapped.x;
      p.ty = mapped.y;
      p.zoneLabel = mapped.zoneLabel;
      p._pathKey = '';
    }
  }

  if (!p.moving && p.nextSwitchAt && t >= p.nextSwitchAt && spots.length > 1) {
    let nextSpot = null;
    if (p.spotId !== 'pet-bed' && Math.random() < 0.4) {
      nextSpot = bedSpot;
    } else {
      const choices = spots.filter(s => s.id !== p.spotId);
      nextSpot = choices[Math.floor(Math.random() * choices.length)] || bedSpot;
    }
    if (nextSpot) {
      p.spotId = nextSpot.id;
      p.zoneId = nextSpot.zoneId;
      p.zoneLabel = nextSpot.zoneLabel;
      p.activity = nextSpot.activity;
      p.preferredState = nextSpot.preferredState || 'sit';
      p.tx = nextSpot.x;
      p.ty = nextSpot.y;
      p._pathKey = '';
      p.nextSwitchAt = 0;
    }
  }

  const wasPetMoving = Boolean(p.moving);
  const moving = stepCampusActor(p, p.tx, p.ty, 0.95, layout);
  p.moving = moving;
  p.dir = p.facing || p.dir || 1;
  if (!moving) {
    p.state = p.preferredState || (p.spotId === 'pet-bed' ? 'sleep' : 'sit');
    if (!p.nextSwitchAt) {
      const dwell = p.state === 'sleep'
        ? (32000 + Math.floor(Math.random() * 30000))
        : (18000 + Math.floor(Math.random() * 18000));
      p.nextSwitchAt = t + dwell;
    }
    if (wasPetMoving && typeof saveCampusActors === 'function') saveCampusActors(scope, true);
  }

  const happy = t < (p.happyUntil || 0);
  const renderState = moving ? 'walk' : (happy ? 'play' : (p.state || 'sleep'));
  const px = Math.round(p.x), py = Math.round(p.y);

  ctx.save();
  if (globalThis.PixelSprites) {
    PixelSprites.drawPet(ctx, { kind: petCfg.kind, x: px, y: py, dir: p.dir, state: renderState, happy, scale: 2, t });
  }
  if (renderState === 'sleep' && Math.floor(t / 600) % 2) {
    ctx.fillStyle = pal.plinthSub;
    ctx.font = 'bold 9.5px monospace'; ctx.textAlign = 'center';
    ctx.fillText('zZ', px, py - 15);
  }
  if (Array.isArray(hitRegions)) {
    const breedLabel = PET_CATALOG?.[petCfg.kind] || '办公室伙伴';
    hitRegions.push({
      key: 'office-pet',
      x: px - 18, y: py - 20, w: 36, h: 38,
      action: 'petInteract',
      tip: `${petCfg.name || '团子'} · 正在${p.zoneLabel || '办公室'}（${moving ? '溜达中' : (p.activity || '小憩')}）· 点击摸摸它`,
      card: {
        kind: 'pet',
        petKind: petCfg.kind,
        petState: renderState,
        happy,
        title: `${petCfg.name || '团子'}`,
        badge: happy ? '超开心' : renderState === 'sleep' ? '午睡中' : moving ? '散步中' : renderState === 'play' ? '玩耍中' : '发呆中',
        badgeTone: happy ? 'ok' : renderState === 'sleep' ? 'muted' : 'run',
        subtitle: `${breedLabel} · 全园区自由活动`,
        statusLine: `${p.zoneLabel || '办公室'} · ${moving ? '沿走廊散步中' : (p.activity || '小憩')}`,
        footer: '点击摸摸它触发开心反应',
      },
    });
  }
  ctx.restore();
}

function drawAtcOverlay(ctx, layout, avail, slots, t) {
  const rcx = 470, rcy = 278;
  ctx.save();
  [70, 140, 210].forEach(r => {
    ctx.strokeStyle = 'rgba(59, 130, 246, 0.14)';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(rcx, rcy, r, 0, Math.PI * 2); ctx.stroke();
  });
  const sweep = (t / 1500) % (Math.PI * 2);
  ctx.strokeStyle = 'rgba(56, 189, 248, 0.25)';
  ctx.lineWidth = 1.8;
  ctx.beginPath();
  ctx.moveTo(rcx, rcy);
  ctx.lineTo(rcx + Math.cos(sweep) * 210, rcy + Math.sin(sweep) * 210);
  ctx.stroke();

  slots.forEach(({ station, assigned }) => {
    const cx = station.gx * CELL + 80;
    const cy = station.gy * CELL + 56;
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = assigned && assigned.configured ? 'rgba(56, 189, 248, 0.42)' : 'rgba(148, 163, 184, 0.16)';
    ctx.beginPath(); ctx.moveTo(86, 198); ctx.lineTo(cx, cy); ctx.stroke();
    ctx.setLineDash([]);
  });
  ctx.restore();
}

function drawDiyGridOverlay(ctx, layout) {
  ctx.save();
  ctx.strokeStyle = 'rgba(59, 130, 246, 0.20)';
  ctx.setLineDash([3, 3]);
  ctx.lineWidth = 1;
  for (let gx = 0; gx <= GRID_COLS; gx++) {
    ctx.beginPath(); ctx.moveTo(gx * CELL, CELL); ctx.lineTo(gx * CELL, OFFICE_H); ctx.stroke();
  }
  for (let gy = 1; gy <= GRID_ROWS; gy++) {
    ctx.beginPath(); ctx.moveTo(0, gy * CELL); ctx.lineTo(OFFICE_W, gy * CELL); ctx.stroke();
  }
  ctx.setLineDash([]);

  const drag = officeState.diyDrag;
  const showStationZone = officeState.diyTab === 'stations' || drag?.kind === 'station';
  if (showStationZone) {
    ctx.fillStyle = 'rgba(15, 23, 42, 0.14)';
    ctx.fillRect(0, CELL * 2, CELL * 5, CELL * 10);
    ctx.fillStyle = 'rgba(15, 23, 42, 0.72)';
    roundRectPath(ctx, 18, CELL * 6 - 10, 164, 22, 5); ctx.fill();
    ctx.fillStyle = '#F8FAFC';
    ctx.font = 'bold 10px "PingFang SC", sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('咖啡 / CEO 保留区', 100, CELL * 6 + 4.5);

    ctx.strokeStyle = 'rgba(16, 185, 129, 0.35)';
    ctx.setLineDash([5, 4]);
    ctx.lineWidth = 1.5;
    ctx.strokeRect(CELL * 5, CELL * 2, CELL * 18, CELL * 10);
    ctx.setLineDash([]);
  }

  const stations = layout.stations || [];
  for (const st of stations) {
    const isMoving = officeState.diyTab === 'stations' && officeState.diyMoveStation === st.id;
    const isSel = officeState.diyTab === 'stations' && officeState.diyEditStation === st.id;
    ctx.strokeStyle = isMoving ? '#F59E0B' : isSel ? '#10B981' : 'rgba(59, 130, 246, 0.45)';
    ctx.lineWidth = isMoving || isSel ? 2.5 : 1;
    ctx.strokeRect(st.gx * CELL + 2, st.gy * CELL + 2, CELL * 4 - 4, CELL * 3 - 4);
  }

  if (drag && drag.moved) {
    if (drag.kind === 'station') {
      const gx = drag.curGx, gy = drag.curGy;
      const valid = gx >= 5 && gx <= 19 && gy >= 2 && gy <= 9 && !isStationOverlap(stations, drag.id, gx, gy);
      ctx.fillStyle = valid ? 'rgba(16, 185, 129, 0.28)' : 'rgba(239, 68, 68, 0.32)';
      ctx.fillRect(gx * CELL, gy * CELL, CELL * 4, CELL * 3);
      ctx.strokeStyle = valid ? '#10B981' : '#EF4444';
      ctx.lineWidth = 2.5;
      ctx.strokeRect(gx * CELL, gy * CELL, CELL * 4, CELL * 3);
    } else if (drag.kind === 'decor') {
      const gx = drag.curGx, gy = drag.curGy;
      const valid = drag.zone === 'wall' ? gy === 1 : (gy >= 2 && gy <= 11 && (drag.zone === 'rug' || !stationContainsCell(stations, gx, gy)));
      ctx.fillStyle = valid ? 'rgba(16, 185, 129, 0.28)' : 'rgba(239, 68, 68, 0.32)';
      ctx.fillRect(gx * CELL, gy * CELL, CELL, CELL);
      ctx.strokeStyle = valid ? '#10B981' : '#EF4444';
      ctx.lineWidth = 2.5;
      ctx.strokeRect(gx * CELL + 1, gy * CELL + 1, CELL - 2, CELL - 2);
    }
  } else {
    const hc = officeState.hoverCell;
    if (hc && hc.gy >= 1 && hc.gy <= 11 && hc.gx >= 0 && hc.gx < GRID_COLS) {
      let valid = true;
      if (officeState.diyTab === 'stations' && officeState.diyMoveStation) {
        valid = hc.gx >= 5 && hc.gx <= 19 && hc.gy >= 2 && hc.gy <= 9
          && !isStationOverlap(stations, officeState.diyMoveStation, hc.gx, hc.gy);
        ctx.fillStyle = valid ? 'rgba(16, 185, 129, 0.24)' : 'rgba(239, 68, 68, 0.28)';
        ctx.fillRect(hc.gx * CELL, hc.gy * CELL, CELL * 4, CELL * 3);
        ctx.strokeStyle = valid ? '#10B981' : '#EF4444';
        ctx.lineWidth = 2;
        ctx.strokeRect(hc.gx * CELL, hc.gy * CELL, CELL * 4, CELL * 3);
      } else if (officeState.diyTab === 'decor') {
        const tool = officeState.diyActiveTool;
        if (tool !== 'erase' && tool !== 'move') {
          const spec = decorSpecOf(layout, tool);
          valid = spec?.zone === 'wall' ? hc.gy === 1 : (hc.gy >= 2 && hc.gy <= 11 && (spec?.zone === 'rug' || !stationContainsCell(stations, hc.gx, hc.gy)));
        }
        ctx.fillStyle = valid ? 'rgba(37, 99, 235, 0.22)' : 'rgba(239, 68, 68, 0.28)';
        ctx.fillRect(hc.gx * CELL, hc.gy * CELL, CELL, CELL);
        ctx.strokeStyle = valid ? '#2563EB' : '#EF4444';
        ctx.lineWidth = 2;
        ctx.strokeRect(hc.gx * CELL + 1, hc.gy * CELL + 1, CELL - 2, CELL - 2);
      }
    }
  }

  // Animated pulse locator beacon for newly added/selected stations & props
  const pulse = officeState.diyPulse;
  if (pulse && performance.now() < pulse.until) {
    const rem = (pulse.until - performance.now()) / 1800;
    const wave = 0.55 + 0.45 * Math.sin(performance.now() / 110);
    const pad = Math.round((1 - wave) * 6);
    ctx.strokeStyle = `rgba(16, 185, 129, ${Math.min(1, rem * 1.4).toFixed(2)})`;
    ctx.lineWidth = 3;
    roundRectPath(ctx, pulse.x - pad, pulse.y - pad, pulse.w + pad * 2, pulse.h + pad * 2, 10);
    ctx.stroke();
    if (pulse.label) {
      ctx.font = 'bold 10.5px "PingFang SC", sans-serif';
      const tw = ctx.measureText(pulse.label).width + 14;
      const lx = Math.max(8, Math.min(OFFICE_W - tw - 8, pulse.x + pulse.w / 2 - tw / 2));
      const ly = Math.max(6, pulse.y - 2);
      ctx.fillStyle = '#059669';
      roundRectPath(ctx, lx, ly, tw, 18, 99); ctx.fill();
      ctx.fillStyle = '#FFFFFF';
      ctx.textAlign = 'center';
      ctx.fillText(pulse.label, lx + tw / 2, ly + 12.5);
    }
  }
  ctx.restore();
}

function drawProfileNamecard(ctx, region, card, t, activePal) {
  const cam = officeState.camera || { minX: 0, maxX: OFFICE_W, minY: -20, maxY: OFFICE_H };
  const dark = Boolean(officeState.fullStage || activePal?.isDark || activePal?.atc || (typeof currentTheme === 'function' && currentTheme() === 'dark'));
  const w = 248;
  const h = 90;
  const cx = region.x + region.w / 2;
  const x = Math.max(cam.minX + 10, Math.min(cam.maxX - w - 10, Math.round(cx - w / 2)));
  const placeBelow = (region.y - h - 14) < (cam.minY + 6);
  const y = Math.round(placeBelow ? (region.y + region.h + 12) : (region.y - h - 12));
  const kx = Math.max(x + 16, Math.min(x + w - 16, Math.round(cx)));

  const bg = dark ? 'rgba(24, 24, 27, 0.96)' : 'rgba(255, 255, 255, 0.97)';
  const bd = dark ? 'rgba(63, 63, 70, 0.95)' : 'rgba(228, 228, 231, 0.95)';
  const insetBg = dark ? '#27272A' : '#F4F4F5';
  const titleCol = dark ? '#FAFAFA' : '#09090B';
  const subCol = dark ? '#A1A1AA' : '#71717A';
  const divCol = dark ? 'rgba(63, 63, 70, 0.72)' : 'rgba(228, 228, 231, 0.85)';

  const toneMap = {
    ok: {
      bg: dark ? 'rgba(16, 185, 129, 0.16)' : '#ECFDF5',
      fg: dark ? '#6EE7B7' : '#047857',
      dot: '#10B981',
    },
    run: {
      bg: dark ? 'rgba(59, 130, 246, 0.18)' : '#EFF6FF',
      fg: dark ? '#93C5FD' : '#1D4ED8',
      dot: '#3B82F6',
    },
    warn: {
      bg: dark ? 'rgba(245, 158, 11, 0.18)' : '#FFFBEB',
      fg: dark ? '#FCD34D' : '#B45309',
      dot: '#F59E0B',
    },
    muted: {
      bg: insetBg,
      fg: subCol,
      dot: '#94A3B8',
    },
  };
  const badgeStyle = toneMap[card.badgeTone || 'muted'] || toneMap.muted;

  ctx.save();
  // Drop shadow & frosted namecard container
  ctx.fillStyle = dark ? 'rgba(0, 0, 0, 0.42)' : 'rgba(15, 23, 42, 0.12)';
  roundRectPath(ctx, x, y + 3, w, h, 10); ctx.fill();
  ctx.fillStyle = bg;
  ctx.strokeStyle = bd;
  ctx.lineWidth = 1;
  roundRectPath(ctx, x, y, w, h, 10); ctx.fill(); ctx.stroke();

  // Subtle caret pointer
  ctx.fillStyle = bg;
  ctx.beginPath();
  if (placeBelow) {
    ctx.moveTo(kx - 5, y); ctx.lineTo(kx, y - 5); ctx.lineTo(kx + 5, y);
  } else {
    ctx.moveTo(kx - 5, y + h); ctx.lineTo(kx, y + h + 5); ctx.lineTo(kx + 5, y + h);
  }
  ctx.closePath();
  ctx.fill();

  // Left 46x46 portrait medallion
  const px = x + 12, py = y + 10, pSize = 42;
  ctx.fillStyle = insetBg;
  roundRectPath(ctx, px, py, pSize, pSize, 8); ctx.fill();
  ctx.strokeStyle = divCol;
  ctx.lineWidth = 1; ctx.stroke();

  ctx.save();
  ctx.beginPath();
  roundRectPath(ctx, px + 1, py + 1, pSize - 2, pSize - 2, 7);
  ctx.clip();
  if ((card.kind === 'agent' || card.kind === 'ceo') && globalThis.PixelSprites) {
    PixelSprites.drawAgent(ctx, {
      id: card.agentId || 'codex',
      x: px + pSize / 2,
      y: py + pSize - 4,
      shirt: card.shirt || '#2563EB',
      accessory: card.accessory || 'none',
      variant: card.variant || 0,
      mood: card.mood || 'idle',
      facing: 1,
      seated: false,
      scale: 1.9,
      t,
    });
  } else if (card.kind === 'pet' && globalThis.PixelSprites) {
    PixelSprites.drawPet(ctx, {
      kind: card.petKind || 'orange-cat',
      x: px + pSize / 2,
      y: py + pSize / 2 + 2,
      dir: 1,
      state: card.petState || 'sit',
      happy: Boolean(card.happy),
      scale: 1.85,
      t,
    });
  } else if (card.kind === 'browser') {
    const bThumb = OFFICE_BROWSER_THUMBS[card.slot];
    if (bThumb?.ready && bThumb.img) {
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(bThumb.img, px + 2, py + 8, pSize - 4, 26);
    } else {
      ctx.fillStyle = '#0F172A'; ctx.fillRect(px + 4, py + 9, pSize - 8, 24);
      ctx.fillStyle = '#2563EB'; ctx.fillRect(px + 5, py + 10, pSize - 10, 4);
      ctx.fillStyle = '#E2E8F0'; ctx.fillRect(px + 7, py + 17, 22, 3);
      ctx.fillStyle = '#38BDF8'; ctx.fillRect(px + 7, py + 23, 14, 3);
    }
  } else {
    ctx.fillStyle = '#334155'; ctx.fillRect(px + 7, py + 14, 28, 14);
    ctx.fillStyle = '#0F172A'; ctx.fillRect(px + 9, py + 16, 24, 10);
    ctx.fillStyle = '#60A5FA';
    ctx.font = 'bold 7.5px monospace'; ctx.textAlign = 'center';
    ctx.fillText('OPEN', px + pSize / 2, py + 23.5);
  }
  ctx.restore();

  // Right Row 1: Title + Semantic Badge
  const textX = x + 64;
  const textRight = x + w - 12;
  ctx.font = 'bold 9.5px "PingFang SC", sans-serif';
  const badgeText = String(card.badge || '').slice(0, 12);
  const badgeW = badgeText ? Math.min(82, ctx.measureText(badgeText).width + 12) : 0;
  if (badgeText) {
    ctx.fillStyle = badgeStyle.bg;
    roundRectPath(ctx, textRight - badgeW, y + 11, badgeW, 17, 99); ctx.fill();
    ctx.fillStyle = badgeStyle.fg;
    ctx.textAlign = 'center';
    pxText(ctx, badgeText, textRight - badgeW / 2, y + 22.5, badgeW - 6);
  }

  ctx.fillStyle = titleCol;
  ctx.font = 'bold 12px "PingFang SC", system-ui, sans-serif';
  ctx.textAlign = 'left';
  pxText(ctx, card.title || '', textX, y + 24, (textRight - badgeW - 6) - textX);

  // Right Row 2: Role / Basic info
  ctx.fillStyle = subCol;
  ctx.font = '10px "PingFang SC", system-ui, sans-serif';
  pxText(ctx, card.subtitle || '', textX, y + 40, textRight - textX);

  // Hairline Divider
  ctx.fillStyle = divCol;
  ctx.fillRect(x + 12, y + 56, w - 24, 1);

  // Bottom Status Row + Footer hint
  ctx.fillStyle = badgeStyle.dot;
  ctx.beginPath(); ctx.arc(x + 17, y + 68, 3, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = titleCol;
  ctx.font = '10.5px "PingFang SC", system-ui, sans-serif';
  pxText(ctx, card.statusLine || '', x + 25, y + 71.5, w - 38);

  if (card.footer) {
    ctx.fillStyle = subCol;
    ctx.font = '9.5px "PingFang SC", system-ui, sans-serif';
    pxText(ctx, card.footer, x + 25, y + 84.5, w - 38);
  }
  ctx.restore();
}

function drawCanvasTooltip(ctx, region, t = 0, activePal = null, alpha = 1) {
  if (!region) return;
  const clampedAlpha = Math.max(0, Math.min(1, Number(alpha)));
  if (clampedAlpha <= 0.01) return;
  if (region.card) {
    ctx.save();
    ctx.globalAlpha = clampedAlpha;
    drawProfileNamecard(ctx, region, region.card, t, activePal);
    ctx.restore();
    return;
  }
  if (!region.tip) return;
  const cam = officeState.camera || { minX: 0, maxX: OFFICE_W, minY: -20 };
  const dark = Boolean(officeState.fullStage || activePal?.isDark || activePal?.atc || (typeof currentTheme === 'function' && currentTheme() === 'dark'));
  ctx.save();
  ctx.globalAlpha = clampedAlpha;
  ctx.font = '11px "PingFang SC", system-ui, sans-serif';
  const text = region.tip;
  const w = Math.min(340, ctx.measureText(text).width + 22);
  const h = 25;
  const x = Math.max(cam.minX + 8, Math.min(cam.maxX - w - 8, region.x + region.w / 2 - w / 2));
  const placeBelow = (region.y - 32) < (cam.minY + 6);
  const y = placeBelow ? (region.y + region.h + 6) : (region.y - 31);
  ctx.fillStyle = dark ? 'rgba(24, 24, 27, 0.94)' : 'rgba(255, 255, 255, 0.96)';
  roundRectPath(ctx, x, y, w, h, 7); ctx.fill();
  ctx.strokeStyle = dark ? 'rgba(63, 63, 70, 0.9)' : 'rgba(228, 228, 231, 0.95)';
  ctx.lineWidth = 1; ctx.stroke();
  ctx.fillStyle = dark ? '#F4F4F5' : '#18181B';
  ctx.textAlign = 'center';
  pxText(ctx, text, x + w / 2, y + 16.5, w - 14);
  ctx.restore();
}

function drawCollabLinks(ctx, slots, collabLinks, t) {
  const list = Array.isArray(collabLinks) ? collabLinks : [];
  if (!list.length || !Array.isArray(slots) || !slots.length) return;
  const posByTask = new Map();
  for (const s of slots) {
    if (!s.assigned?.task?.id || !s.station) continue;
    posByTask.set(s.assigned.task.id, {
      x: s.station.gx * CELL + 80,
      y: s.station.gy * CELL + 44,
    });
  }
  const seen = new Set();
  for (const link of list) {
    const src = posByTask.get(link.src_task);
    const dst = posByTask.get(link.dst_task);
    if (!src || !dst) continue;
    const pairKey = [link.src_task, link.dst_task, link.kind].sort().join(':');
    if (seen.has(pairKey)) continue;
    seen.add(pairKey);

    const mx = (dst.x + src.x) * 0.5;
    const my = Math.min(dst.y, src.y) - 34;
    ctx.save();
    const isDep = link.kind === 'depends_on';
    const isSyn = link.kind === 'synthesizes';
    ctx.strokeStyle = isDep
      ? 'rgba(245, 158, 11, 0.55)'
      : isSyn
        ? 'rgba(129, 140, 248, 0.55)'
        : 'rgba(56, 189, 248, 0.50)';
    ctx.lineWidth = 1.6;
    ctx.setLineDash([5, 5]);
    ctx.lineDashOffset = -(t * 0.018);
    ctx.beginPath();
    ctx.moveTo(dst.x, dst.y);
    ctx.quadraticCurveTo(mx, my, src.x, src.y);
    ctx.stroke();
    ctx.setLineDash([]);

    const u = (t * 0.00055) % 1;
    const omt = 1 - u;
    const px = omt * omt * dst.x + 2 * omt * u * mx + u * u * src.x;
    const py = omt * omt * dst.y + 2 * omt * u * my + u * u * src.y;
    ctx.fillStyle = isDep ? '#FBBF24' : isSyn ? '#A5B4FC' : '#7DD3FC';
    ctx.beginPath();
    ctx.arc(px, py, 3, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }
}

function drawOfficeFrame(ctx, t) {
  if (!data) return;
  const layout = activeOfficeLayout();
  const pal = typeof resolveOfficePalette === 'function'
    ? resolveOfficePalette(layout)
    : (OFFICE_THEMES[layout.theme] || OFFICE_THEMES['warm-oak']);
  const lightMode = resolveLightingMode(layout);
  const g = groups();
  const avail = engineAvailability();
  const assignmentInfo = assignStations(layout, avail);
  const hitRegions = [];

  // Prune finished tasks from taskAgents trajectory map
  for (const tid of Object.keys(officeState.taskAgents)) {
    if (!assignmentInfo.openIds.has(tid)) delete officeState.taskAgents[tid];
  }

  // L0: Campus Mat, Framed 1F Building & Expansion Zones
  const cam = officeState.camera || { minX: -320, maxX: 1280, minY: -120, maxY: 700, scale: 1 };
  drawPixelFloorAndWalls(ctx, layout, pal, lightMode, t, cam);
  drawOverscanWings(ctx, layout, pal, lightMode, t, cam, hitRegions);
  if (pal.atc) drawAtcOverlay(ctx, layout, avail, assignmentInfo.slots, t);

  // L1: Wall Real-time Telemetry
  drawWallTelemetry(ctx, layout, pal, g, avail, hitRegions, officeState.hoverRegion?.key, t);

  // L1.5: Under-layer rugs (built-in + custom rug elements)
  for (const d of (layout.decor || [])) {
    const spec = decorSpecOf(layout, d.kind);
    if (spec?.zone === 'rug') {
      const isHov = officeState.hoverRegion?.key === 'decor-' + d.id;
      drawDecorSprite(ctx, d, lightMode, officeState.diySelectedDecorId === d.id, isHov, t);
      hitRegions.push({
        key: 'decor-' + d.id,
        x: d.gx * CELL, y: d.gy * CELL, w: CELL, h: CELL,
        decorId: d.id,
        tip: `${spec.label} (${d.gx},${d.gy})`,
      });
    }
  }

  // L2: North CEO Executive Wing + Fixed Main Lounge / Reading Corner
  drawNorthCeoWing(ctx, layout, pal, lightMode, g, hitRegions, officeState.hoverRegion?.key, t);
  drawLoungeAndCeoOffice(ctx, layout, pal, g, hitRegions, officeState.hoverRegion?.key, t);

  // L3: Foreground Decor & Wall Neon (built-in + custom wall/floor elements)
  for (const d of (layout.decor || [])) {
    const spec = decorSpecOf(layout, d.kind);
    if (spec && spec.zone !== 'rug') {
      const isHov = officeState.hoverRegion?.key === 'decor-' + d.id;
      drawDecorSprite(ctx, d, lightMode, officeState.diySelectedDecorId === d.id, isHov, t);
      hitRegions.push({
        key: 'decor-' + d.id,
        x: d.gx * CELL, y: d.gy * CELL, w: CELL, h: CELL,
        decorId: d.id,
        tip: `${spec.label || d.kind} (${d.gx},${d.gy})`,
      });
    }
  }

  // L4: Shared Stations + Seated Multi-Instance Employees + Live Desk Browser Screens
  const stationBrowserMap = assignBrowserSlotsToStations(assignmentInfo.slots, data?.browser_pool?.slots || []);
  syncOfficeBrowserThumbs(stationBrowserMap, t);
  const roamingAgents = [];
  for (const slot of assignmentInfo.slots) {
    drawStationUnit(ctx, slot, pal, lightMode, hitRegions, officeState.hoverRegion?.key, roamingAgents, t, stationBrowserMap.get(slot.station.id) || null);
  }
  drawCollabLinks(ctx, assignmentInfo.slots, data?.collab_links || [], t);

  // Station-count-scaled off-duty employees relaxing or walking through campus amenities
  const idleActors = syncIdleCampusAgents(layout, assignmentInfo, avail, t);
  for (const a of idleActors) {
    const prof = profileForEngine(layout, a.eng);
    const renderMood = a.moving ? 'walking' : (a.effectiveMood || a.activeMood || 'relax');
    roamingAgents.push({
      id: a.eng,
      x: a.x,
      y: a.y,
      shirt: prof.shirt,
      accessory: prof.accessory,
      variant: a.variant ?? prof.style_idx ?? 0,
      mood: renderMood,
      facing: a.facing || 1,
    });
    const actName = (globalThis.PixelSprites?.AGENT_ACTIONS?.[a.effectiveMood]) || a.activity || '休闲待命';
    hitRegions.push({
      key: 'idle-agent-' + a.id,
      x: a.x - 16, y: a.y - 34, w: 32, h: 38,
      action: 'summonIdle',
      idleEng: a.eng,
      zoneLabel: a.zoneLabel || '休闲区',
      tip: `${prof.alias} · 正在${a.zoneLabel || '休闲区'}（${a.activity || '待命'}）· 点击召回工位派活`,
      card: {
        kind: 'agent',
        agentId: a.eng,
        shirt: prof.shirt,
        accessory: prof.accessory,
        variant: a.variant ?? prof.style_idx ?? 0,
        mood: renderMood,
        title: prof.alias || a.eng,
        badge: a.moving ? '前往中' : actName,
        badgeTone: a.moving ? 'run' : 'ok',
        subtitle: OFFICE_AGENT_ROLES[a.eng] || '共享员工',
        statusLine: `${a.zoneLabel || '园区休闲区'} · ${a.moving ? '正走向休闲点' : (a.activity || '放松小憩中')}`,
        footer: '点击召回空闲工位并派发任务',
      },
    });
  }

  // L4.5: Lounge, Walking & Returning 16x16 RPG Chibi Agents (Y-sorted) + L5 Pet + Briefing Dimming Veil
  if (officeState.returningAgents?.length) {
    const alive = [];
    for (const r of officeState.returningAgents) {
      const dist = Math.hypot(r.tx - r.x, r.ty - r.y);
      const age = t - (r.startedAt || t);
      if (dist <= 6 || age > 7000) continue;
      const moving = stepCampusActor(r, r.tx, r.ty, 3.4, layout);
      if (!moving && Math.hypot(r.tx - r.x, r.ty - r.y) <= 6) continue;
      alive.push(r);
      roamingAgents.push({
        id: r.id,
        x: r.x,
        y: r.y,
        shirt: r.shirt,
        accessory: r.accessory,
        variant: r.variant,
        mood: 'walking',
        facing: r.facing || -1,
        scale: 2.15,
        popText: age <= 750 ? r.popText : '',
        popAge: age,
      });
    }
    officeState.returningAgents = alive;
  }

  const bgAgents = roamingAgents.filter(a => !a.isBriefingSpot);
  const fgBriefingAgents = roamingAgents.filter(a => a.isBriefingSpot);
  const drawAgentRow = ag => {
    if (ag.spotlight) {
      ctx.save();
      const beam = ctx.createRadialGradient(ag.x, ag.y - 12, 4, ag.x, ag.y - 12, 54);
      beam.addColorStop(0, ag.spotlight === 'ok' ? 'rgba(52, 211, 153, 0.34)' : ag.spotlight === 'warn' ? 'rgba(251, 191, 36, 0.34)' : 'rgba(96, 165, 250, 0.32)');
      beam.addColorStop(1, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = beam;
      ctx.beginPath();
      ctx.arc(ag.x, ag.y - 12, 54, 0, Math.PI * 2);
      ctx.fill();

      const spotCol = ag.spotlight === 'ok' ? 'rgba(16, 185, 129, 0.32)'
        : ag.spotlight === 'warn' ? 'rgba(245, 158, 11, 0.32)'
        : 'rgba(37, 99, 235, 0.28)';
      ctx.fillStyle = spotCol;
      ctx.beginPath();
      ctx.ellipse(ag.x, ag.y + 3, 28, 10, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = ag.spotlight === 'ok' ? '#34D399' : ag.spotlight === 'warn' ? '#FBBF24' : '#60A5FA';
      ctx.lineWidth = 1.6;
      ctx.stroke();
      ctx.restore();
    }
    PixelSprites.drawAgent(ctx, {
      id: ag.id,
      x: ag.x,
      y: ag.y,
      shirt: ag.shirt,
      accessory: ag.accessory,
      variant: ag.variant,
      mood: ag.mood,
      facing: ag.facing,
      seated: false,
      scale: ag.scale || 2,
      t,
    });
    if (ag.popText) {
      const alpha = Math.max(0, 1 - (ag.popAge || 0) / 750);
      const lift = ((ag.popAge || 0) / 750) * 16;
      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.font = 'bold 10.5px "PingFang SC", sans-serif';
      const tw = ctx.measureText(ag.popText).width + 12;
      ctx.fillStyle = '#059669';
      roundRectPath(ctx, ag.x - tw / 2, ag.y - 54 - lift, tw, 17, 8);
      ctx.fill();
      ctx.fillStyle = '#FFFFFF';
      ctx.textAlign = 'center';
      ctx.fillText(ag.popText, ag.x, ag.y - 42 - lift);
      ctx.restore();
    }
  };
  if (globalThis.PixelSprites) {
    bgAgents.sort((a, b) => a.y - b.y);
    for (const ag of bgAgents) drawAgentRow(ag);
  }

  // L5: Office Pet
  drawOfficePet(ctx, layout, pal, t, hitRegions);

  // L5.5: Cinematic Dimming Veil + Foreground Spotlight Employee
  const isDimDark = Boolean(officeState.fullStage || pal.atc || (typeof currentTheme === 'function' && currentTheme() === 'dark'));
  const targetDim = (officeState.briefingTaskId && !officeState.briefingClosing && !officeState.diyMode)
    ? (isDimDark ? 0.76 : 0.68)
    : 0;
  officeState.briefingDimAlpha = (officeState.briefingDimAlpha || 0) + (targetDim - (officeState.briefingDimAlpha || 0)) * 0.24;
  if (officeState.briefingDimAlpha < 0.01) officeState.briefingDimAlpha = 0;
  if (officeState.briefingDimAlpha > 0) {
    ctx.save();
    ctx.fillStyle = `rgba(9, 11, 16, ${officeState.briefingDimAlpha.toFixed(3)})`;
    ctx.fillRect(cam.minX, cam.minY, cam.maxX - cam.minX, cam.maxY - cam.minY);
    const spotAgent = fgBriefingAgents[0] || computeBriefingSpot(
      cam,
      typeof document !== 'undefined' ? document.getElementById('officeCanvas') : null,
      typeof document !== 'undefined' ? document.getElementById('officeBriefingBubble') : null,
    );
    const spot = ctx.createRadialGradient(spotAgent.x, spotAgent.y, 12, spotAgent.x, spotAgent.y, 130);
    spot.addColorStop(0, `rgba(255, 255, 255, ${(officeState.briefingDimAlpha * 0.08).toFixed(3)})`);
    spot.addColorStop(1, 'rgba(9, 11, 16, 0)');
    ctx.fillStyle = spot;
    ctx.fillRect(spotAgent.x - 140, spotAgent.y - 140, 280, 280);
    ctx.restore();
  }
  if (globalThis.PixelSprites && fgBriefingAgents.length) {
    for (const ag of fgBriefingAgents) drawAgentRow(ag);
  }

  // L6: DIY Grid + Canvas Hover Namecard / Tooltip
  if (officeState.diyMode) {
    drawDiyGridOverlay(ctx, layout);
  } else if (officeState.hoverRegion && !officeState.briefingTaskId) {
    const hoverAge = officeState.hoverSince ? (performance.now() - officeState.hoverSince) : 0;
    const tipDelay = officeState.hoverRegion.card ? 280 : 420;
    if (hoverAge >= tipDelay) {
      drawCanvasTooltip(ctx, officeState.hoverRegion, t, pal, Math.min(1, (hoverAge - tipDelay) / 120));
    }
  }

  officeState.hitRegions = hitRegions;
}

function unmountOfficeCanvas() {
  if (officeState.rafId) {
    cancelAnimationFrame(officeState.rafId);
    officeState.rafId = 0;
  }
  if (officeState.observer) {
    officeState.observer.disconnect();
    officeState.observer = null;
  }
}

function renderDiyMiniPreviews(t) {
  if (!officeState.diyMode || !officeState.diyDraft || !globalThis.PixelSprites) return;
  const draft = officeState.diyDraft;
  const avCanvas = document.getElementById('diyAvatarPreview');
  if (avCanvas && avCanvas.isConnected) {
    const ctx = avCanvas.getContext('2d');
    const selId = officeState.diyEditProfile || 'ceo';
    const curProf = diyProfileTarget(draft, selId);
    ctx.clearRect(0, 0, avCanvas.width, avCanvas.height);
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = '#E2E8F0';
    ctx.fillRect(10, 76, 68, 4);
    PixelSprites.drawAgent(ctx, {
      id: selId,
      x: 44,
      y: 76,
      shirt: curProf.shirt,
      accessory: curProf.accessory,
      variant: curProf.style_idx || 0,
      mood: (curProf.action && curProf.action !== 'auto') ? curProf.action : 'coffee',
      facing: 1,
      seated: false,
      scale: 4,
      t,
    });
  }
  const petCanvas = document.getElementById('diyPetPreview');
  if (petCanvas && petCanvas.isConnected) {
    const pctx = petCanvas.getContext('2d');
    const pet = draft.pet || {};
    pctx.clearRect(0, 0, petCanvas.width, petCanvas.height);
    pctx.imageSmoothingEnabled = false;
    if (pet.enabled !== false && pet.kind !== 'none') {
      PixelSprites.drawPet(pctx, {
        kind: pet.kind || 'orange-cat',
        x: 36,
        y: 38,
        dir: 1,
        napping: Math.floor(t / 3000) % 2 === 1,
        scale: 3,
        t,
      });
    } else {
      pctx.fillStyle = '#94A3B8';
      pctx.font = '11px "PingFang SC", sans-serif';
      pctx.textAlign = 'center';
      pctx.fillText('无宠物', 36, 34);
    }
  }
}

function renderBriefingAvatar(t) {
  if (!officeState.briefingTaskId || !globalThis.PixelSprites) return;
  const avCanvas = document.getElementById('briefingAvatarCanvas');
  if (!avCanvas || !avCanvas.isConnected) return;
  const task = (data?.tasks || []).find(x => x.id === officeState.briefingTaskId);
  if (!task) return;
  const avail = engineAvailability();
  const layout = activeOfficeLayout();
  const eng = resolveTaskEngine(task, avail);
  const seat = officeState.seatMap?.[task.id];
  const prof = profileForEngine(layout, eng);
  const ctx = avCanvas.getContext('2d');
  ctx.clearRect(0, 0, avCanvas.width, avCanvas.height);
  ctx.imageSmoothingEnabled = false;
  const mood = task.status === 'blocked' ? 'blocked'
    : task.status === 'done' ? 'done'
    : ['waiting', 'remote', 'publishing'].includes(task.status) ? 'waiting'
    : 'idle';
  PixelSprites.drawAgent(ctx, {
    id: eng,
    x: 22,
    y: 40,
    shirt: prof.shirt,
    accessory: prof.accessory,
    variant: seat?.variant ?? prof.style_idx ?? 0,
    mood,
    facing: 1,
    seated: false,
    scale: 2,
    t,
  });
}

const OFFICE_ZOOM_MIN_BASE = 0.68;
const OFFICE_ZOOM_MAX = 1.85;

function getOfficeMinZoom(layout) {
  return OFFICE_ZOOM_MIN_BASE;
}

function getOfficeWorldBounds(layout) {
  const lay = layout || (typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : null);
  const zones = lay?.zones || [];
  const hasWest = zones.some(z => z.id === 'west');
  const hasEast = zones.some(z => z.id === 'east');
  const hasSouth = zones.some(z => z.id === 'south');
  return {
    minX: hasWest ? -346 : -230,
    maxX: hasEast ? 1306 : 1190,
    minY: -364,
    maxY: hasSouth ? 880 : 740,
  };
}

function clampOfficeZoom(z, layout) {
  const minZ = getOfficeMinZoom(layout);
  return Math.max(minZ, Math.min(OFFICE_ZOOM_MAX, Number(z) || 1));
}

function getCameraBaseMetrics(cssW, cssH) {
  const w = Math.max(1, Number(cssW) || OFFICE_W);
  const h = Math.max(1, Number(cssH) || OFFICE_FRAME_H);
  const padX = w >= 900 ? 12 : 4;
  const padY = h >= 520 ? 10 : 4;
  const baseScale = Math.min((w - padX * 2) / OFFICE_W, (h - padY * 2) / OFFICE_FRAME_H);
  const baseOffsetX = (w - OFFICE_W * baseScale) / 2;
  const extraY = Math.max(0, h - OFFICE_FRAME_H * baseScale);
  const baseOffsetY = Math.max(4, Math.min(18, extraY * 0.25));
  return {
    w,
    h,
    baseScale,
    coreCenterBaseX: baseOffsetX + (OFFICE_W / 2) * baseScale,
    coreCenterBaseY: baseOffsetY + (OFFICE_FRAME_H / 2) * baseScale,
  };
}

function clampOfficePan(px, py, zoomOverride) {
  const layout = typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : null;
  const bounds = getOfficeWorldBounds(layout);
  const canvas = typeof document !== 'undefined' ? document.getElementById('officeCanvas') : null;
  const rect = canvas ? canvas.getBoundingClientRect() : null;
  const w = Math.max(200, rect?.width || officeState.camera?.cssW || OFFICE_W);
  const h = Math.max(140, rect?.height || officeState.camera?.cssH || OFFICE_FRAME_H);
  const m = getCameraBaseMetrics(w, h);
  const z = clampOfficeZoom(zoomOverride ?? officeState.viewport?.zoom ?? 1, layout);
  const scale = m.baseScale * z;
  const viewW = w / scale;
  const viewH = h / scale;
  const zeroMinX = OFFICE_W / 2 - m.coreCenterBaseX / scale;
  const zeroMinY = OFFICE_FRAME_CENTER_Y - m.coreCenterBaseY / scale;

  let minPanX = 0;
  let maxPanX = 0;
  if (viewW < bounds.maxX - bounds.minX) {
    maxPanX = zeroMinX - bounds.minX;
    minPanX = zeroMinX + viewW - bounds.maxX;
    if (minPanX > maxPanX) { minPanX = 0; maxPanX = 0; }
  }

  let minPanY = 0;
  let maxPanY = 0;
  if (viewH < bounds.maxY - bounds.minY) {
    maxPanY = zeroMinY - bounds.minY;
    minPanY = zeroMinY + viewH - bounds.maxY;
    if (minPanY > maxPanY) { minPanY = 0; maxPanY = 0; }
  }

  return {
    x: Math.max(minPanX, Math.min(maxPanX, Number(px) || 0)),
    y: Math.max(minPanY, Math.min(maxPanY, Number(py) || 0)),
  };
}

function computeOfficeCamera(cssW, cssH) {
  const layout = typeof activeOfficeLayout === 'function' ? activeOfficeLayout() : null;
  const m = getCameraBaseMetrics(cssW, cssH);
  const vp = officeState.viewport;
  const zoom = clampOfficeZoom(vp?.zoom || 1, layout);
  const scale = m.baseScale * zoom;
  const clampedPan = clampOfficePan(Number(vp?.panX) || 0, Number(vp?.panY) || 0, zoom);
  const offsetX = m.coreCenterBaseX - (OFFICE_W / 2) * scale + clampedPan.x * scale;
  const offsetY = m.coreCenterBaseY - OFFICE_FRAME_CENTER_Y * scale + clampedPan.y * scale;
  const baseOffsetX = m.coreCenterBaseX - (OFFICE_W / 2) * m.baseScale;
  const baseOffsetY = m.coreCenterBaseY - OFFICE_FRAME_CENTER_Y * m.baseScale;
  return {
    cssW: m.w,
    cssH: m.h,
    baseScale: m.baseScale,
    baseOffsetX,
    baseOffsetY,
    coreCenterBaseX: m.coreCenterBaseX,
    coreCenterBaseY: m.coreCenterBaseY,
    zoom,
    scale,
    offsetX,
    offsetY,
    minX: -offsetX / scale,
    maxX: (m.w - offsetX) / scale,
    minY: -offsetY / scale,
    maxY: (m.h - offsetY) / scale,
  };
}

function syncOfficeZoomHud() {
  const hud = typeof document !== 'undefined' ? document.getElementById('officeZoomHud') : null;
  if (!hud) return;
  const vp = officeState.viewport;
  const pct = Math.round(clampOfficeZoom(vp?.zoom || 1) * 100);
  const moved = Math.abs((vp?.zoom || 1) - 1) > 0.015 || Math.hypot(vp?.panX || 0, vp?.panY || 0) > 6;
  const lbl = document.getElementById('officeZoomPct');
  if (lbl && lbl.textContent !== pct + '%') lbl.textContent = pct + '%';
  hud.classList.toggle('is-transformed', moved);
}

function zoomOfficeAt(clientX, clientY, nextZoom, immediate = false) {
  const canvas = document.getElementById('officeCanvas');
  if (!canvas) return;
  const r = canvas.getBoundingClientRect();
  const cam = officeState.camera || computeOfficeCamera(r.width, r.height);
  const vp = officeState.viewport;
  const clamped = clampOfficeZoom(nextZoom);
  const px = clientX - r.left;
  const py = clientY - r.top;
  const wx = (px - cam.offsetX) / (cam.scale || 1);
  const wy = (py - cam.offsetY) / (cam.scale || 1);
  const newScale = cam.baseScale * clamped;
  const pan = clampOfficePan(
    (px - cam.coreCenterBaseX) / newScale + (OFFICE_W / 2 - wx),
    (py - cam.coreCenterBaseY) / newScale + (OFFICE_FRAME_CENTER_Y - wy),
    clamped,
  );
  vp.targetZoom = clamped;
  vp.targetPanX = pan.x;
  vp.targetPanY = pan.y;
  if (immediate) {
    vp.zoom = clamped;
    vp.panX = pan.x;
    vp.panY = pan.y;
  }
  syncOfficeZoomHud();
}

function zoomOfficeBy(factor, immediate = false) {
  const canvas = document.getElementById('officeCanvas');
  if (!canvas) return;
  const r = canvas.getBoundingClientRect();
  const baseZ = immediate ? officeState.viewport.zoom : officeState.viewport.targetZoom;
  zoomOfficeAt(r.left + r.width / 2, r.top + r.height / 2, baseZ * factor, immediate);
}

function panOfficeByCss(dxCss, dyCss, immediate = true) {
  const canvas = document.getElementById('officeCanvas');
  if (!canvas) return;
  const r = canvas.getBoundingClientRect();
  const cam = officeState.camera || computeOfficeCamera(r.width, r.height);
  const vp = officeState.viewport;
  const scale = cam.scale || 1;
  const zRef = immediate ? vp.zoom : vp.targetZoom;
  const next = clampOfficePan(vp.targetPanX + dxCss / scale, vp.targetPanY + dyCss / scale, zRef);
  vp.targetPanX = next.x;
  vp.targetPanY = next.y;
  if (immediate) {
    vp.panX = next.x;
    vp.panY = next.y;
  }
  syncOfficeZoomHud();
}

function resetOfficeViewport(immediate = false) {
  const vp = officeState.viewport;
  vp.targetZoom = 1;
  vp.targetPanX = 0;
  vp.targetPanY = 0;
  if (immediate) {
    vp.zoom = 1;
    vp.panX = 0;
    vp.panY = 0;
  }
  syncOfficeZoomHud();
}

function stepOfficeViewportSpring() {
  const vp = officeState.viewport;
  if (!vp || vp.dragging) return;
  const dz = vp.targetZoom - vp.zoom;
  const dx = vp.targetPanX - vp.panX;
  const dy = vp.targetPanY - vp.panY;
  if (Math.abs(dz) < 0.001 && Math.abs(dx) < 0.2 && Math.abs(dy) < 0.2) {
    if (dz !== 0 || dx !== 0 || dy !== 0) {
      vp.zoom = vp.targetZoom;
      vp.panX = vp.targetPanX;
      vp.panY = vp.targetPanY;
      syncOfficeZoomHud();
    }
    return;
  }
  vp.zoom += dz * 0.28;
  vp.panX += dx * 0.28;
  vp.panY += dy * 0.28;
  syncOfficeZoomHud();
}

window.officeViewportApi = {
  zoomBy: zoomOfficeBy,
  zoomAt: zoomOfficeAt,
  panBy: panOfficeByCss,
  resetView: resetOfficeViewport,
  getState: () => ({
    zoom: officeState.viewport.zoom,
    panX: officeState.viewport.panX,
    panY: officeState.viewport.panY,
    targetZoom: officeState.viewport.targetZoom,
  }),
};

function canvasPoint(canvas, ev) {
  const r = canvas.getBoundingClientRect();
  const cam = officeState.camera || computeOfficeCamera(r.width, r.height);
  return {
    x: (ev.clientX - r.left - cam.offsetX) / (cam.scale || 1),
    y: (ev.clientY - r.top - cam.offsetY) / (cam.scale || 1),
  };
}

window.officeWorldToClient = function officeWorldToClient(wx, wy) {
  const canvas = document.getElementById('officeCanvas');
  if (!canvas) return null;
  const r = canvas.getBoundingClientRect();
  const cam = officeState.camera || computeOfficeCamera(r.width, r.height);
  return {
    x: r.left + cam.offsetX + Number(wx) * cam.scale,
    y: r.top + cam.offsetY + Number(wy) * cam.scale,
  };
};

function findTopHit(x, y) {
  const list = officeState.hitRegions;
  for (let i = list.length - 1; i >= 0; i--) {
    const h = list[i];
    if (x >= h.x && x <= h.x + h.w && y >= h.y && y <= h.y + h.h) return h;
  }
  return null;
}

function syncOfficeCanvasScale(canvas) {
  const rect = canvas.getBoundingClientRect();
  const cssW = Math.max(200, Math.round(rect.width || canvas.clientWidth || OFFICE_W));
  const cssH = Math.max(140, Math.round(rect.height || canvas.clientHeight || OFFICE_H));
  const dpr = Math.min(2.5, Math.max(1, window.devicePixelRatio || 1));
  const targetW = Math.round(cssW * dpr);
  const targetH = Math.round(cssH * dpr);
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW;
    canvas.height = targetH;
  }
  officeState._canvasCssW = cssW;
  officeState._canvasCssH = cssH;
  officeState._canvasDpr = dpr;
  const cam = computeOfficeCamera(cssW, cssH);
  officeState.camera = cam;
  return { dpr, cam };
}

function mountOfficeCanvas() {
  unmountOfficeCanvas();
  const canvas = document.getElementById('officeCanvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  syncOfficeCanvasScale(canvas);
  if (!officeState.feishuAuth && !officeState.feishuAuthLoading) fetchFeishuAuthStatus(false);

  if (!canvas.dataset.bound) {
    canvas.dataset.bound = '1';
    canvas.addEventListener('wheel', ev => {
      if (page !== 'office' || officeState.briefingTaskId || officeState.theaterOpen) return;
      ev.preventDefault();
      const vp = officeState.viewport;
      if (ev.ctrlKey || ev.metaKey) {
        const delta = Math.max(-80, Math.min(80, ev.deltaY));
        const factor = Math.exp(-delta * 0.0085);
        zoomOfficeAt(ev.clientX, ev.clientY, vp.zoom * factor, true);
      } else {
        panOfficeByCss(-ev.deltaX, -ev.deltaY, true);
      }
    }, { passive: false });

    canvas.addEventListener('pointerdown', ev => {
      if (page !== 'office' || officeState.briefingTaskId || officeState.theaterOpen) return;
      const vp = officeState.viewport;
      if (ev.pointerType === 'touch') {
        vp.activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
        if (vp.activePointers.size === 2) {
          const [p1, p2] = Array.from(vp.activePointers.values());
          vp.pinchStartDist = Math.max(1, Math.hypot(p2.x - p1.x, p2.y - p1.y));
          vp.pinchStartZoom = vp.zoom;
          vp.dragging = true;
          vp.dragMoved = true;
        }
        return;
      }
      if (officeState.diyMode && ev.button === 0 && !vp.spaceDown && officeState.diyDraft) {
        const { x, y } = canvasPoint(canvas, ev);
        const gx = Math.floor(x / CELL);
        const gy = Math.floor(y / CELL);
        const draft = officeState.diyDraft;
        const hitSt = stationAtGrid(draft.stations, gx, gy);
        if (hitSt && !officeState.diyMoveStation) {
          officeState.diyDrag = {
            kind: 'station',
            id: hitSt.id,
            origGx: hitSt.gx,
            origGy: hitSt.gy,
            grabDx: gx - hitSt.gx,
            grabDy: gy - hitSt.gy,
            curGx: hitSt.gx,
            curGy: hitSt.gy,
            startClientX: ev.clientX,
            startClientY: ev.clientY,
            moved: false,
          };
          canvas.setPointerCapture?.(ev.pointerId);
          return;
        }
        if (officeState.diyTab === 'decor' && officeState.diyActiveTool === 'move') {
          const hitDecor = (draft.decor || []).slice().reverse().find(d => d.gx === gx && d.gy === gy);
          if (hitDecor) {
            const spec = decorSpecOf(draft, hitDecor.kind);
            officeState.diyDrag = {
              kind: 'decor',
              id: hitDecor.id,
              zone: spec?.zone || 'floor',
              origGx: hitDecor.gx,
              origGy: hitDecor.gy,
              curGx: hitDecor.gx,
              curGy: hitDecor.gy,
              startClientX: ev.clientX,
              startClientY: ev.clientY,
              moved: false,
            };
            canvas.setPointerCapture?.(ev.pointerId);
            return;
          }
        }
      }
      const canDrag = ev.button === 1 || (ev.button === 0 && (!officeState.diyMode || vp.spaceDown));
      if (!canDrag) return;
      vp.dragging = true;
      vp.dragMoved = false;
      vp.dragStartX = ev.clientX;
      vp.dragStartY = ev.clientY;
      vp.dragOrigPanX = vp.panX;
      vp.dragOrigPanY = vp.panY;
      canvas.setPointerCapture?.(ev.pointerId);
    });

    canvas.addEventListener('pointermove', ev => {
      const vp = officeState.viewport;
      if (officeState.diyDrag) {
        const drag = officeState.diyDrag;
        if (!drag.moved && Math.hypot(ev.clientX - drag.startClientX, ev.clientY - drag.startClientY) > 5) {
          drag.moved = true;
          canvas.classList.add('is-panning');
        }
        const { x, y } = canvasPoint(canvas, ev);
        const gx = Math.floor(x / CELL);
        const gy = Math.floor(y / CELL);
        if (drag.kind === 'station') {
          drag.curGx = Math.max(5, Math.min(19, gx - drag.grabDx));
          drag.curGy = Math.max(2, Math.min(9, gy - drag.grabDy));
        } else {
          drag.curGx = Math.max(0, Math.min(23, gx));
          drag.curGy = drag.zone === 'wall' ? 1 : Math.max(2, Math.min(11, gy));
        }
        return;
      }
      if (ev.pointerType === 'touch' && vp.activePointers.has(ev.pointerId)) {
        vp.activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
        if (vp.activePointers.size === 2 && vp.pinchStartDist > 0) {
          const [p1, p2] = Array.from(vp.activePointers.values());
          const dist = Math.hypot(p2.x - p1.x, p2.y - p1.y);
          zoomOfficeAt((p1.x + p2.x) / 2, (p1.y + p2.y) / 2, vp.pinchStartZoom * (dist / vp.pinchStartDist), true);
        }
        return;
      }
      if (!vp.dragging) return;
      const dxCss = ev.clientX - vp.dragStartX;
      const dyCss = ev.clientY - vp.dragStartY;
      if (!vp.dragMoved && Math.hypot(dxCss, dyCss) > 5) {
        vp.dragMoved = true;
        officeState.hoverKey = '';
        officeState.hoverSince = 0;
        canvas.classList.add('is-panning');
      }
      if (vp.dragMoved) {
        const scale = officeState.camera?.scale || 1;
        const clamped = clampOfficePan(vp.dragOrigPanX + dxCss / scale, vp.dragOrigPanY + dyCss / scale, vp.zoom);
        vp.panX = clamped.x;
        vp.panY = clamped.y;
        vp.targetPanX = clamped.x;
        vp.targetPanY = clamped.y;
        syncOfficeZoomHud();
      }
    });

    const endDrag = ev => {
      const vp = officeState.viewport;
      if (officeState.diyDrag) {
        const drag = officeState.diyDrag;
        officeState.diyDrag = null;
        canvas.classList.remove('is-panning');
        try { canvas.releasePointerCapture?.(ev.pointerId); } catch {}
        const draft = officeState.diyDraft;
        if (drag.moved && draft) {
          vp.suppressClickUntil = performance.now() + 160;
          if (drag.kind === 'station') {
            const st = (draft.stations || []).find(s => s.id === drag.id);
            if (st && drag.curGx >= 5 && drag.curGx <= 19 && drag.curGy >= 2 && drag.curGy <= 9 && !isStationOverlap(draft.stations, st.id, drag.curGx, drag.curGy)) {
              if (drag.curGx !== st.gx || drag.curGy !== st.gy) {
                pushDiyUndo();
                st.gx = drag.curGx;
                st.gy = drag.curGy;
                officeState.diyEditStation = st.id;
                triggerDiyPulse(st.gx, st.gy, 4, 3, st.label);
                toast(`已将 ${st.label} 拖移至 (${st.gx}, ${st.gy})`);
                render();
              }
            } else {
              toast('此处空间不足或与邻桌过近，已恢复原位');
            }
          } else if (drag.kind === 'decor') {
            const dItem = (draft.decor || []).find(d => d.id === drag.id);
            const blockedByDesk = drag.zone === 'floor' && stationContainsCell(draft.stations || [], drag.curGx, drag.curGy);
            const blockedByProp = (draft.decor || []).some(d => d.id !== drag.id && d.gx === drag.curGx && d.gy === drag.curGy && (decorSpecOf(draft, d.kind)?.zone === 'rug') === (drag.zone === 'rug'));
            if (dItem && !blockedByDesk && !blockedByProp) {
              if (drag.curGx !== dItem.gx || drag.curGy !== dItem.gy) {
                pushDiyUndo();
                dItem.gx = drag.curGx;
                dItem.gy = drag.curGy;
                officeState.diySelectedDecorId = dItem.id;
                triggerDiyPulse(dItem.gx, dItem.gy, 1, 1, decorSpecOf(draft, dItem.kind)?.label || '');
                render();
              }
            } else {
              toast('目标格子已有摆件或被工位占用');
            }
          }
        }
        return;
      }
      if (ev.pointerType === 'touch') {
        vp.activePointers.delete(ev.pointerId);
        if (vp.activePointers.size < 2) {
          vp.pinchStartDist = 0;
          vp.dragging = false;
          vp.suppressClickUntil = performance.now() + 120;
        }
        return;
      }
      if (!vp.dragging) return;
      const wasMoved = vp.dragMoved;
      vp.dragging = false;
      vp.dragMoved = false;
      canvas.classList.remove('is-panning');
      try { canvas.releasePointerCapture?.(ev.pointerId); } catch {}
      if (wasMoved) {
        vp.suppressClickUntil = performance.now() + 140;
      }
    };
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);
    canvas.addEventListener('contextmenu', ev => {
      if (!officeState.diyMode || officeState.diyTab !== 'decor' || !officeState.diyDraft) return;
      ev.preventDefault();
      const { x, y } = canvasPoint(canvas, ev);
      const gx = Math.floor(x / CELL);
      const gy = Math.floor(y / CELL);
      const draft = officeState.diyDraft;
      const idx = (draft.decor || []).findIndex(d => d.gx === gx && d.gy === gy);
      if (idx >= 0) {
        pushDiyUndo();
        const removed = draft.decor.splice(idx, 1)[0];
        toast(`已移除 ${decorSpecOf(draft, removed.kind)?.label || removed.kind}`);
        render();
      }
    });

    canvas.addEventListener('mousemove', ev => {
      if (officeState.viewport.dragging && officeState.viewport.dragMoved) return;
      const { x, y } = canvasPoint(canvas, ev);
      officeState.hoverCell = { gx: Math.floor(x / CELL), gy: Math.floor(y / CELL) };
      const nextRegion = findTopHit(x, y);
      const nextKey = nextRegion?.key || '';
      if (nextKey !== officeState.hoverKey) {
        officeState.hoverKey = nextKey;
        officeState.hoverSince = nextKey ? performance.now() : 0;
      }
      officeState.hoverRegion = nextRegion;
      canvas.classList.toggle('can-click', Boolean(officeState.diyMode || officeState.hoverRegion));
      canvas.classList.toggle('can-pan', Boolean(!officeState.diyMode && !officeState.briefingTaskId && !officeState.hoverRegion));
    });
    canvas.addEventListener('mouseleave', () => {
      officeState.hoverCell = null;
      officeState.hoverRegion = null;
      officeState.hoverKey = '';
      officeState.hoverSince = 0;
      canvas.classList.remove('can-click', 'can-pan');
    });
    canvas.addEventListener('click', ev => {
      if (performance.now() < officeState.viewport.suppressClickUntil) {
        ev.preventDefault();
        return;
      }
      const { x, y } = canvasPoint(canvas, ev);
      const gx = Math.floor(x / CELL);
      const gy = Math.floor(y / CELL);
      if (officeState.diyMode) {
        const topHit = findTopHit(x, y);
        if (topHit?.action === 'expandZone' && topHit.zoneSlot) {
          officeState.diyTab = 'stations';
          toggleDiyCampusZone(officeState.diyDraft, topHit.zoneSlot, true);
          render();
          return;
        }
        handleDiyGridClick(gx, gy);
        return;
      }
      if (officeState.briefingTaskId) {
        closeOfficeBriefing();
        return;
      }
      const hit = findTopHit(x, y);
      if (!hit) {
        const pet = officeState.pet;
        if (officeState.briefingTaskId) {
          closeOfficeBriefing();
        } else if (activeOfficeLayout().pet?.enabled && Math.hypot(x - pet.x, y - pet.y) < 28) {
          const g = groups();
          toast(`${activeOfficeLayout().pet.name || '团子'}：当前 ${g.candidates.length} 项待确认、${g.active.length} 项推进中、${g.blocked.length} 项需处理。`);
        } else if (isFloatInspector() && officeState.floatDrawerOpen && !officeState.diyMode) {
          officeState.floatDrawerOpen = false;
          render();
        }
        return;
      }
      if (hit.action === 'openGoals') {
        command('page', 'projects');
        return;
      }
      if (hit.action === 'openBrowserSlot' && hit.browserSlot) {
        if (typeof openBrowserLiveModal === 'function') openBrowserLiveModal(hit.browserSlot);
        return;
      }
      if (hit.action === 'petInteract') {
        const g = groups();
        const lay = activeOfficeLayout();
        officeState.pet.happyUntil = performance.now() + 3800;
        if (!officeState.pet.moving) officeState.pet.state = 'play';
        toast(`${lay.pet?.name || '团子'}在${officeState.pet.zoneLabel || '办公室'}开心地蹭了蹭你（待确认 ${g.candidates.length} · 推进 ${g.active.length} · 需处理 ${g.blocked.length}）`);
        return;
      }
      if (hit.action === 'expandZone' && hit.zoneSlot) {
        enterDiyMode();
        officeState.diyTab = 'stations';
        toggleDiyCampusZone(officeState.diyDraft, hit.zoneSlot, true);
        render();
        return;
      }
      if (hit.action === 'summonIdle') {
        const lay = activeOfficeLayout();
        const avail = engineAvailability();
        const info = assignStations(lay, avail);
        const freeSlot = info.slots.find(s => !s.assigned);
        const prof = profileForEngine(lay, hit.idleEng);
        if (avail[hit.idleEng]) officeState.omniAgent = hit.idleEng;
        if (freeSlot) {
          selectOfficeItem('station', freeSlot.station.id);
          toast(`已召回 ${prof?.alias || hit.idleEng}（刚在${hit.zoneLabel}）到「${freeSlot.station.label}」待命，可直接在右侧派活`);
        } else {
          selectOfficeItem('ceo', 'ceo');
          toast('当前工位已满，可在 CEO 控制台排队派活或进装修加开空工位');
        }
        return;
      }
      if (hit.decorId) {
        toast(`${hit.tip} · 点击右上「装修办公室」可移动或更换摆件`);
        return;
      }
      if (hit.itemKind) {
        if (['task', 'done'].includes(hit.itemKind) && isFloatInspector()) {
          openOfficeBriefing(hit.itemId);
        } else {
          selectOfficeItem(hit.itemKind, hit.itemId, false, hit.ceoTab ? { ceoTab: hit.ceoTab } : null);
        }
      }
    });
    canvas.addEventListener('dblclick', ev => {
      if (officeState.diyMode || officeState.briefingTaskId) return;
      const { x, y } = canvasPoint(canvas, ev);
      const hit = findTopHit(x, y);
      if (hit && ['task', 'done'].includes(hit.itemKind) && hit.itemId) {
        selectOfficeItem(hit.itemKind, hit.itemId, true);
        return;
      }
      if (!hit) {
        const vp = officeState.viewport;
        if (Math.abs(vp.zoom - 1) > 0.015 || Math.hypot(vp.panX, vp.panY) > 6) {
          resetOfficeViewport(false);
        }
      }
    });
  }

  const renderOnce = (t, forceRescale = false) => {
    try {
      stepOfficeViewportSpring();
      const { dpr, cam } = (forceRescale || !officeState._canvasDpr || !officeState.camera)
        ? syncOfficeCanvasScale(canvas)
        : { dpr: officeState._canvasDpr, cam: computeOfficeCamera(officeState._canvasCssW || OFFICE_W, officeState._canvasCssH || OFFICE_H) };
      officeState.camera = cam;
      ctx.save();
      try {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.setTransform(dpr * cam.scale, 0, 0, dpr * cam.scale, dpr * cam.offsetX, dpr * cam.offsetY);
        ctx.imageSmoothingEnabled = activeOfficeLayout().theme === 'atc-deck';
        drawOfficeFrame(ctx, t);
      } finally {
        ctx.restore();
      }
      renderDiyMiniPreviews(t);
      renderBriefingAvatar(t);
    } catch (err) {
      if (typeof console !== 'undefined' && console.error) console.error('[office render]', err);
    }
  };
  renderOnce(performance.now(), true);
  mountCeoQrIfPresent();
  if (typeof ResizeObserver === 'function') {
    const obsTarget = canvas.parentElement || canvas;
    officeState.observer = new ResizeObserver(() => {
      if (canvas.isConnected && page === 'office') renderOnce(performance.now(), true);
    });
    officeState.observer.observe(obsTarget);
  }
  let _lastOfficePaint = 0;
  const _isOfficeLoopPaused = () => (
    document.hidden
    || document.documentElement.classList.contains('is-win-bg')
    || (typeof settingsOpen !== 'undefined' && settingsOpen)
    || (typeof modal !== 'undefined' && modal?.open)
    || officeState.theaterOpen
  );
  function ensureOfficeLoop() {
    if (officeState.rafId || !canvas.isConnected || page !== 'office' || _isOfficeLoopPaused()) return;
    officeState.rafId = requestAnimationFrame(loop);
  }
  window.resumeOfficeLoopIfNeeded = ensureOfficeLoop;
  const loop = t => {
    if (!canvas.isConnected || page !== 'office' || _isOfficeLoopPaused()) {
      officeState.rafId = 0;
      return;
    }
    const vp = officeState.viewport;
    const isAnimatingCam = Boolean(vp && (Math.abs((vp.zoom || 1) - (vp.targetZoom || 1)) > 0.002 || Math.hypot((vp.panX || 0) - (vp.targetPanX || 0), (vp.panY || 0) - (vp.targetPanY || 0)) > 0.5));
    const minInterval = isAnimatingCam ? 16 : 33;
    if (!(_lastOfficePaint && (t - _lastOfficePaint) < minInterval)) {
      _lastOfficePaint = t;
      renderOnce(t, false);
    }
    officeState.rafId = requestAnimationFrame(loop);
  };
  ensureOfficeLoop();
}

/* ============================================================================
   Context Drawer + 5-Tab DIY Designer (Zero inline style)
   ============================================================================ */

function renderDiyDesigner() {
  const draft = officeState.diyDraft || cloneObj(savedOfficeLayout());
  const scopeLabel = officeScope() === 'all' ? '全部组织线默认' : `组织线：${lineName(officeScope())}`;
  const verLabel = currentSavePreviousVersion() > 0 ? `v${currentSavePreviousVersion()}` : '未自定义(继承默认)';
  const dirtyFlag = isDiyDirty();
  const tabs = [
    ['style', '风格'],
    ['elements', '元素'],
    ['decor', '摆件'],
    ['stations', '工位'],
    ['profiles', '员工'],
    ['blueprint', '发布'],
  ];

  let body = '';
  if (officeState.diyTab === 'style') {
    body = `
      <div class="diy-sec">
        <h3>主题皮肤预设</h3>
        <div class="diy-choice-grid">${Object.entries(OFFICE_THEMES).map(([id, cfg]) =>
          `<button type="button" class="diy-choice ${draft.theme === id && !draft.skin_palette ? 'active' : ''}" data-diy="theme:${esc(id)}"><strong>${esc(cfg.name)}</strong><small>${esc(cfg.tag)}</small></button>`
        ).join('')}</div>
      </div>
      ${typeof renderSkinPaletteSection === 'function' ? renderSkinPaletteSection(draft) : ''}
      <div class="diy-sec">
        <h3>光照时段</h3>
        <div class="diy-pills">${Object.entries(LIGHTING_NAMES).map(([k, v]) =>
          `<button type="button" class="diy-pill ${draft.lighting === k ? 'active' : ''}" data-diy="lighting:${k}">${esc(v)}</button>`
        ).join('')}</div>
      </div>
      <div class="diy-sec">
        <h3>办公宠物</h3>
        <div class="diy-preview-row">
          <canvas id="diyPetPreview" class="diy-preview-canvas" width="72" height="60" aria-label="宠物实时预览"></canvas>
          <div class="diy-pair">
            <label>宠物品种${richPicker({ id: 'diyPetKind', title: '宠物品种', ariaLabel: '宠物品种', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', dataAttrs: 'data-diy-select="petKind"', options: Object.entries(PET_CATALOG).map(([k, v]) => ({ value: k, label: v, selected: (draft.pet?.enabled === false ? 'none' : draft.pet?.kind) === k })) })}</label>
            <label>宠物昵称<input id="diyPetName" type="text" maxlength="16" value="${esc(draft.pet?.name || '团子')}"></label>
          </div>
        </div>
      </div>`;
  } else if (officeState.diyTab === 'elements') {
    body = typeof renderElementPainterSection === 'function'
      ? renderElementPainterSection(draft)
      : '<p class="hint ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>像素元素工坊加载中…</span></p>';
  } else if (officeState.diyTab === 'decor') {
    const customTools = (draft.custom_elements || []).map(el => [
      'custom:' + el.id,
      { label: el.label, zone: el.zone || 'floor', custom: true },
    ]);
    body = `
      <div class="diy-sec">
        <div class="row"><h3>选择摆件后点击左侧格子放置（右键可直删）</h3><button type="button" class="btn-sm btn-ghost" data-diy="tab:elements">＋ 画新元素</button></div>
        <div class="diy-tool-grid">
          <button type="button" class="diy-tool ${officeState.diyActiveTool === 'move' ? 'active' : ''}" data-diy="tool:move"><span class="diy-tool-lead"><canvas class="diy-tool-thumb" data-decor-thumb="move" width="24" height="24"></canvas><span>移动选中</span></span><small>拖拽</small></button>
          <button type="button" class="diy-tool ${officeState.diyActiveTool === 'erase' ? 'active danger' : ''}" data-diy="tool:erase"><span class="diy-tool-lead"><canvas class="diy-tool-thumb" data-decor-thumb="erase" width="24" height="24"></canvas><span>橡皮擦移除</span></span><small>拆除</small></button>
          ${customTools.map(([k, spec]) =>
            `<button type="button" class="diy-tool ${officeState.diyActiveTool === k ? 'active' : ''}" data-diy="tool:${esc(k)}"><span class="diy-tool-lead"><canvas class="diy-tool-thumb" data-decor-thumb="${esc(k)}" width="24" height="24"></canvas><span>${esc(spec.label)}</span></span><small>自制</small></button>`
          ).join('')}
          ${Object.entries(OFFICE_DECOR_CATALOG).map(([k, spec]) =>
            `<button type="button" class="diy-tool ${officeState.diyActiveTool === k ? 'active' : ''}" data-diy="tool:${k}"><span class="diy-tool-lead"><canvas class="diy-tool-thumb" data-decor-thumb="${k}" width="24" height="24"></canvas><span>${esc(spec.label)}</span></span><small>${spec.zone === 'wall' ? '墙面' : spec.zone === 'rug' ? '地毯' : '地板'}</small></button>`
          ).join('')}
        </div>
      </div>
      <div class="diy-sec">
        <h3>已放置摆件 (${(draft.decor || []).length}/24)</h3>
        <div class="diy-decor-list">${(draft.decor || []).map(d => {
          const sp = decorSpecOf(draft, d.kind);
          return `<div class="diy-decor-row"><span class="diy-decor-row-lead"><canvas class="diy-tool-thumb" data-decor-thumb="${esc(d.kind)}" width="22" height="22"></canvas><span>${esc(sp?.label || d.kind)} <small class="mono">(${d.gx},${d.gy})</small></span></span><span class="actions"><button type="button" class="btn-sm btn-ghost" data-diy="focusdecor:${esc(d.id)}">定位</button><button type="button" class="btn-sm subtle" data-diy="rmdecor:${esc(d.id)}">移除</button></span></div>`;
        }).join('') || '<p class="hint">暂无摆件，请在上方选择并在网格点击放置。</p>'}</div>
      </div>`;
  } else if (officeState.diyTab === 'stations') {
    const sts = draft.stations || [];
    const curSt = sts.find(s => s.id === officeState.diyEditStation) || sts[0];
    const zones = draft.zones || [];
    body = `
      <div class="diy-sec">
        <div class="row"><h3>公共工位池 (${sts.length}/9)</h3><button type="button" class="btn-sm primary" data-diy="addstation" ${sts.length >= 9 ? 'disabled' : ''}>＋ 增设空工位</button></div>
        <p class="hint">工位归所有任务动态共享；可直接在画布上按住工位拖移，或按空格键拖动画布平移。</p>
        <div class="diy-pills">${sts.map(s =>
          `<button type="button" class="diy-pill ${curSt?.id === s.id ? 'active' : ''}" data-diy="editstation:${esc(s.id)}">${esc(s.label)}</button>`
        ).join('')}</div>
      </div>
      ${curSt ? `<div class="diy-sec">
        <h3>当前选中：${esc(curSt.label)} <span class="mono">(${curSt.gx}, ${curSt.gy})</span></h3>
        <label>工位名牌<input id="diyStationLabel" type="text" maxlength="16" value="${esc(curSt.label)}"></label>
        <div class="actions">
          <button type="button" class="${officeState.diyMoveStation === curSt.id ? 'primary' : ''}" data-diy="movestation:${esc(curSt.id)}">${officeState.diyMoveStation === curSt.id ? '请在画布点击新位置…' : '在画布点击挪位'}</button>
          <button type="button" class="btn-sm" data-diy="nudgestation:-1,0">←</button>
          <button type="button" class="btn-sm" data-diy="nudgestation:1,0">→</button>
          <button type="button" class="btn-sm" data-diy="nudgestation:0,-1">↑</button>
          <button type="button" class="btn-sm" data-diy="nudgestation:0,1">↓</button>
          <button type="button" class="btn-sm subtle" data-diy="rmstation:${esc(curSt.id)}" ${sts.length <= 2 ? 'disabled' : ''}>移除此工位</button>
        </div>
      </div>` : ''}
      <div class="diy-sec">
        <div class="row"><h3>空间分区扩建 (${zones.length}/3)</h3></div>
        <p class="hint">默认保持紧凑单厅；团队或业务线增多后，可手动启用周边扩建分区并自定义用途。</p>
        <div class="diy-pills">${Object.values(OFFICE_ZONE_SLOTS).map(zs => {
          const active = zones.some(z => z.id === zs.id);
          return `<button type="button" class="diy-pill ${active ? 'active' : ''}" data-diy="togglezone:${zs.id}">${active ? '✓ ' : '＋ '}${esc(zs.name)}</button>`;
        }).join('')}</div>
        ${zones.length ? `<div class="diy-zone-list">${zones.map(z => `
          <div class="diy-zone-card">
            <div class="diy-zone-row">
              <label>分区名称<input type="text" maxlength="16" value="${esc(z.label)}" data-diy-zone-label="${esc(z.id)}"></label>
              <label>空间用途${richPicker({ id: `diyZoneKind-${z.id}`, title: '空间用途', ariaLabel: '空间用途', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', dataAttrs: `data-diy-select="zoneKind:${esc(z.id)}"`, options: Object.entries(OFFICE_ZONE_KINDS).map(([k, v]) => ({ value: k, label: v, selected: z.kind === k })) })}</label>
            </div>
          </div>`).join('')}</div>` : ''}
      </div>`;
  } else if (officeState.diyTab === 'profiles') {
    const selId = officeState.diyEditProfile || 'ceo';
    const curProf = diyProfileTarget(draft, selId);
    const variants = globalThis.PixelSprites?.TEAM_VARIANTS?.[selId] || [];
    body = `
      <div class="diy-sec">
        <h3>选择要定制的角色或员工战队</h3>
        <div class="diy-pills">
          <button type="button" class="diy-pill ${selId === 'ceo' ? 'active' : ''}" data-diy="editprofile:ceo">👑 ${esc(draft.ceo?.alias || 'CEO')}</button>
          ${ENGINE_PROFILES.map(id =>
            `<button type="button" class="diy-pill ${selId === id ? 'active' : ''}" data-diy="editprofile:${id}">${esc(draft.profiles?.[id]?.alias || id)}</button>`
          ).join('')}
        </div>
      </div>
      <div class="diy-preview-card">
        <canvas id="diyAvatarPreview" class="diy-preview-canvas" width="88" height="88" aria-label="像素员工近景预览"></canvas>
        <div class="diy-preview-meta">
          <strong>${esc(curProf.alias || selId)}</strong>
          <small class="hint">${esc(OFFICE_AGENT_ROLES[selId] || '')}</small>
          <small class="hint">配饰：${esc(ACCESSORY_NAMES[curProf.accessory] || '无配饰')}</small>
        </div>
      </div>
      ${variants.length ? `<div class="diy-sec">
        <div class="diy-field-label">首选造型变体（多实例并行会自动轮换 #1 / #2 / #3 分身）</div>
        <div class="diy-pills">${variants.map((v, i) =>
          `<button type="button" class="diy-pill ${(curProf.style_idx || 0) === i ? 'active' : ''}" data-diy="styleidx:${i}">${esc(v.label)}</button>`
        ).join('')}</div>
      </div>` : ''}
      <div class="diy-sec">
        <label>${selId === 'ceo' ? '角色称谓' : '战队名称'}<input id="diyProfileAlias" type="text" maxlength="24" value="${esc(curProf.alias || '')}"></label>
        <div class="diy-field-label">服饰配色</div>
        <div class="diy-swatches">${SHIRT_PALETTE.map(hex =>
          `<button type="button" class="diy-swatch ${shirtClass(hex)} ${curProf.shirt?.toUpperCase() === hex.toUpperCase() ? 'active' : ''}" aria-label="${esc(hex)}" data-diy="shirt:${hex}"></button>`
        ).join('')}</div>
        <label>头饰 / 装备${richPicker({ id: 'diyAccessory', title: '头饰 / 装备', ariaLabel: '头饰与装备', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', dataAttrs: 'data-diy-select="accessory"', options: Object.entries(ACCESSORY_NAMES).map(([k, v]) => ({ value: k, label: v, selected: curProf.accessory === k })) })}</label>
        <label>闲暇动作状态${richPicker({ id: 'diyProfileAction', title: '闲暇动作状态', ariaLabel: '闲暇动作状态', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', dataAttrs: 'data-diy-select="action"', options: Object.entries(globalThis.PixelSprites?.AGENT_ACTIONS || { auto: '随场景自动切换' }).map(([k, v]) => ({ value: k, label: v, selected: (curProf.action || 'auto') === k })) })}</label>
      </div>`;
  } else {
    body = typeof renderSkinPublishSection === 'function'
      ? renderSkinPublishSection(draft)
      : `<div class="diy-sec">
          <h3>导出与共享蓝图 (JSON)</h3>
          <div class="actions"><button type="button" data-diy="copyjson">复制配置 JSON</button><button type="button" class="subtle" data-diy="reset">恢复官方默认</button></div>
          <textarea id="diyBlueprintBox" rows="6" aria-label="办公室蓝图 JSON">${esc(JSON.stringify(draft, null, 2))}</textarea>
          <div class="actions"><button type="button" data-diy="importjson">应用此蓝图到预览</button></div>
        </div>`;
  }

  return `<aside class="office-drawer diy-panel" aria-label="装修工作室面板">
    <div class="office-drawer-head">
      <div><strong>装修与皮肤工坊${dirtyFlag ? ' · 未保存' : ''}</strong><small class="hint">${esc(scopeLabel)} · ${esc(verLabel)}</small></div>
      <div class="office-head-btns">
        <button type="button" class="btn-ghost btn-sm" data-diy="undo" title="撤销 (⌘Z)" ${officeState.diyUndoStack.length ? '' : 'disabled'}>撤销</button>
        <button type="button" class="btn-ghost btn-sm" data-diy="redo" title="重做 (⇧⌘Z)" ${officeState.diyRedoStack.length ? '' : 'disabled'}>重做</button>
        <button type="button" class="btn-ghost btn-sm" data-diy="exit" aria-label="关闭装修">×</button>
      </div>
    </div>
    <div class="diy-tabs">${tabs.map(([k, lbl]) =>
      `<button type="button" class="${officeState.diyTab === k ? 'active' : ''}" data-diy="tab:${k}">${esc(lbl)}</button>`
    ).join('')}</div>
    <div class="office-drawer-body diy-body">${body}</div>
    <div class="office-drawer-foot">
      <button type="button" class="primary" data-diy="save" ${officeState.diyBusy ? 'disabled' : ''}>${officeState.diyBusy ? '<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>保存中…</span>' : '保存装修'}</button>
      <button type="button" class="btn-ghost" data-diy="exit">取消</button>
    </div>
  </aside>`;
}

function officeStagesHtml(steps, t) {
  const exc = t.status === 'blocked';
  const colsClass = steps.length >= 4 ? 'cols-4' : 'cols-auto';
  return `<div class="office-stages ${colsClass}">${steps.map((s, i) => {
    const done = t.status === 'done' || i < t.stage;
    const cur = !done && i === t.stage;
    const cls = done ? 'done' : cur ? (exc ? 'halt' : 'current-stage') : '';
    const mark = done ? '✓' : cur ? (exc ? '!' : '●') : '○';
    return `<div class="pipe-box ${cls}"><div class="pipe-head"><small>阶段 ${i + 1}</small><span>${mark}</span></div><strong>${esc(s)}</strong></div>`;
  }).join('')}</div>`;
}

function renderOfficeRichText(flow, text, limit = 0, opts = {}) {
  const raw = String(text || '');
  const trimmed = limit > 0 && raw.length > limit ? raw.slice(0, limit).trimEnd() + '…' : raw;
  const suppressDiff = opts?.suppressDiff !== false;
  return flow === 'archive' ? `<pre class="office-pre">${esc(trimmed)}</pre>` : markdown(trimmed, { suppressDiff });
}

function latestIssueText(t, detail) {
  if (!t.reason) return '';
  const latestIssue = detail?.events?.find(e => e.kind === 'rejected' || e.kind === 'error');
  if (latestIssue?.body && latestIssue.body.startsWith(t.reason.slice(0, 60))) {
    return latestIssue.body;
  }
  return t.reason;
}

function briefingGuidance(t, detail, engOk, verifyReceipt, profAlias) {
  const { total, doneCount, currentStep } = stageProgressParts(t);
  const nowSec = Math.floor(Date.now() / 1000);
  const wakeAt = Number(t.wake || 0);
  const isBackoff = t.status === 'queued' && wakeAt > nowSec;
  const tries = Number(t.tries || 0);
  const retryChip = (tries > 1 && ['running', 'queued'].includes(t.status))
    ? `<span class="chip">第 ${Math.min(tries, 3)}/3 次尝试</span>`
    : '';
  const verdict = latestIssueText(t, detail);
  const lastEventErr = (detail?.events || []).find(e => e.kind === 'error' || e.kind === 'rejected')?.body || '';
  const curStageText = `第 ${Math.min(doneCount + 1, total)}/${total} 阶段 · ${currentStep}`;

  if (t.status === 'running') {
    return {
      pulse: true,
      isBackoff: false,
      retryChip,
      statusLabel: `正在执行${curStageText}`,
      nextTitle: '当前无需操作 · 后台自动推进中',
      nextDesc: `${profAlias} 正在本机实时执行本阶段（一般 15–90 秒），完成后会自动更新结果；若想补充要求或中断修改，直接在下方输入或点左下暂停。`,
      issueText: '',
      collapsedErr: tries > 1 ? lastEventErr : '',
      clockAttr: t.updated ? `data-live-elapsed="${esc(t.updated)}"` : '',
    };
  }
  if (isBackoff) {
    return {
      pulse: true,
      isBackoff: true,
      retryChip,
      statusLabel: `${curStageText} · 等待自动重试`,
      nextTitle: '正在冷却并自动重试（通常无需操作）',
      nextDesc: `上一轮执行异常（已尝试 ${Math.max(1, tries)}/3 次），系统将在倒计时结束后自动重派 ${profAlias}；也可直接在下方补充说明、或点左下暂停。`,
      issueText: verdict || lastEventErr,
      collapsedErr: '',
      clockAttr: `data-live-wake="${esc(wakeAt)}"`,
    };
  }
  if (t.status === 'publishing') {
    return {
      pulse: true,
      isBackoff: false,
      retryChip: '',
      statusLabel: '阶段验收已通过 · 正在发布与回读核实',
      nextTitle: '当前无需操作 · 正在确认外部回执',
      nextDesc: '已向授权目标发起交付，正在回读校验摘要，成功后自动结案并亮起完成提示。',
      issueText: '',
      collapsedErr: '',
      clockAttr: t.updated ? `data-live-elapsed="${esc(t.updated)}"` : '',
    };
  }
  if (t.status === 'queued') {
    return {
      pulse: engOk,
      isBackoff: false,
      retryChip,
      statusLabel: `${curStageText} · ${engOk ? '已进入队列等待领取' : '等待可用执行节点'}`,
      nextTitle: engOk ? '当前无需操作 · 队列自动领取中（约 1–3 秒）' : `需要检查「${profAlias}」执行入口`,
      nextDesc: engOk
        ? `${profAlias} 工作线程空闲后会立即领取推进；你可直接关闭弹窗，完成后工位会亮起绿色提示。`
        : (verdict || `未检测到「${profAlias}」可执行入口，请前往左侧「接入与设置」检查登录或 CLI 状态。`),
      issueText: engOk ? '' : verdict,
      collapsedErr: '',
      clockAttr: engOk && t.updated ? `data-live-elapsed="${esc(t.updated)}"` : '',
    };
  }
  if (t.status === 'blocked') {
    return {
      pulse: false,
      isBackoff: false,
      retryChip: '',
      statusLabel: verifyReceipt ? '发布回执待核实' : `${curStageText} · 已停靠等待你处理`,
      nextTitle: '需要你的下一步操作',
      nextDesc: verifyReceipt
        ? '外部发布已请求但未收到明确回执。留空直接点右下角发送按钮，或通过右上「··· → 重新核对回执」只读查询状态，避免重复发布。'
        : '请在下方输入框补充关键参数/说明后发送；若只是临时环境波动，留空直接点右下角发送按钮即可恢复执行。',
      issueText: verdict || lastEventErr,
      collapsedErr: '',
      clockAttr: '',
    };
  }
  if (t.status === 'paused') {
    return {
      pulse: false,
      isBackoff: false,
      retryChip: '',
      statusLabel: `${curStageText} · 已暂停`,
      nextTitle: '当前由你接管 · 随时可继续',
      nextDesc: '留空直接点右下角发送按钮按原计划推进，或在下方输入新的补充说明后发送恢复。',
      issueText: verdict,
      collapsedErr: '',
      clockAttr: '',
    };
  }
  if (t.status === 'waiting' && t.reason === 'plan_confirm') {
    return {
      pulse: false,
      isBackoff: false,
      retryChip: '',
      statusLabel: `${curStageText} · 方案待确认`,
      nextTitle: '执行方案已就绪 · 待你确认',
      nextDesc: '请在上方方案确认卡中点击「批准并执行」，或在下方输入修订意见后发送。',
      issueText: verdict,
      collapsedErr: '',
      clockAttr: '',
    };
  }
  if (t.status === 'waiting' && t.reason === 'agent_question') {
    return {
      pulse: false,
      isBackoff: false,
      retryChip: '',
      statusLabel: `${curStageText} · 等待你回答问题`,
      nextTitle: '需要你的补充信息',
      nextDesc: '请先在上方提问卡提交答复，或在下方输入回答内容后发送。',
      issueText: verdict,
      collapsedErr: '',
      clockAttr: '',
    };
  }
  return {
    pulse: false,
    isBackoff: false,
    retryChip: '',
    statusLabel: `${curStageText} · 等待复查或材料唤醒`,
    nextTitle: '到达设定时间或收到新材料后将自动继续',
    nextDesc: '如果想提前手动唤醒，留空直接点右下角发送按钮，或直接在下方输入指令并发送。',
    issueText: verdict,
    collapsedErr: '',
    clockAttr: '',
  };
}

function _formatTakeoverSlotLabel(slot) {
  const s = String(slot || '').trim().toLowerCase() || 'shared';
  const staticLabels = {
    claude: 'Claude Code (9300)',
    antigravity: 'Antigravity (9301)',
    codex: 'Codex (9302)',
    deepseek: 'DeepSeek (9303)',
    shared: 'Veeco 内置浏览器 (9304)',
  };
  if (staticLabels[s]) return staticLabels[s];
  if (typeof liveSlotDisplayName === 'function') {
    const metaSlot = (typeof data !== 'undefined' && Array.isArray(data?.browser_pool?.slots))
      ? data.browser_pool.slots.find(x => x.slot === s)
      : null;
    const base = liveSlotDisplayName(s);
    return metaSlot?.port ? `${base} (${metaSlot.port})` : base;
  }
  return s;
}

function detectBrowserTakeover(t, issueText = '', fallbackEng = '') {
  if (!t || t.status !== 'blocked') return null;
  if (t.takeover && t.takeover.slot) {
    const slot = String(t.takeover.slot).trim().toLowerCase() || 'shared';
    return {
      slot,
      label: _formatTakeoverSlotLabel(slot),
      blockedUrl: String(t.takeover.blocked_url || ''),
    };
  }
  const primaryTxt = [issueText, t.reason].filter(Boolean).join('\n').trim();
  const stepTxt = Array.isArray(t.steps) && t.steps.length ? String(t.steps[t.steps.length - 1]?.output || '') : '';
  const hay = primaryTxt || stepTxt.slice(0, 900);
  if (!hay) return null;
  const hasGate = /\/sorry\/index|recaptcha|hcaptcha|turnstile|人机验证|滑块验证|安全验证|扫码登录|2fa|双因素|验证码|实时接管|\[need_takeover|手动登录|登录墙|风控验证/i.test(hay);
  const hasHalt = /已立即停止|已停止|暂无法获取|无法继续|无法获取|无法完成|已暂停|需要人工|请先完成|请在\s*veeco|完成验证|完成登录|解除验证|防绕过|等待人工接管|\[need_takeover/i.test(hay);
  if (!hasGate || !hasHalt) return null;
  let slot = '';
  const mLine = hay.match(/\b(line_[a-z0-9][a-z0-9_-]{0,25})\b/i);
  if (mLine) slot = mLine[1].toLowerCase();
  if (!slot) {
    const mCmd = hay.match(/apliot-browser\s+(?:ensure|group-open|goto|visible|headless)\s+([a-z0-9_-]{2,32})\b/i);
    if (mCmd) slot = mCmd[1].toLowerCase();
  }
  if (!slot) {
    if (/\bshared\b|9304|通用浏览器|内置浏览器/i.test(hay)) slot = 'shared';
    else if (/\bclaude\b|9300/i.test(hay)) slot = 'claude';
    else if (/\bantigravity\b|9301/i.test(hay)) slot = 'antigravity';
    else if (/\bcodex\b|9302/i.test(hay)) slot = 'codex';
    else if (/\bdeepseek\b|9303/i.test(hay)) slot = 'deepseek';
    else {
      const scope = String((typeof data !== 'undefined' ? (data?.browser_pool?.slot_scope || data?.ui_prefs?.browser_slot_scope) : '') || 'shared').trim().toLowerCase();
      if (scope === 'line' && t.line && typeof resolveLineSlotId === 'function') {
        slot = resolveLineSlotId(t.line);
      } else if (scope === 'agent') {
        const eng = String(fallbackEng || t.agent || '').trim().toLowerCase();
        slot = ['antigravity', 'codex', 'claude', 'deepseek'].includes(eng) ? eng : 'shared';
      } else {
        slot = 'shared';
      }
    }
  }
  return { slot, label: _formatTakeoverSlotLabel(slot), blockedUrl: '' };
}

function formatTraceEvent(e) {
  const kind = String(e?.kind || '').trim().toLowerCase();
  const raw = String(e?.body || '').trim();
  const kindMap = {
    start: '开始',
    confirmed: '确认',
    followup: '追问',
    delivered: '交付',
    memory: '记忆',
    knowledge: '知识',
    project_context: '项目',
    turn_user: '提问',
    turn_assistant: '回复',
    stage_start: '阶段',
    plan_proposed: '方案',
    plan_approved: '批准',
    plan_rejected: '打回',
    material: '补充',
    config: '配置',
    rejected: '打回',
    pause: '暂停',
    stop: '停止',
    resume: '恢复',
    release: '发布',
    guard_blocked: '审批',
    agent_question: '提问',
    preflight_decision: '预检',
    takeover: '接管',
    collab: '协同',
    context_ref: '引用任务',
    reference: '引用',
  };
  const label = kindMap[kind] || kind || '事件';
  if (kind === 'project_context') {
    try {
      const parsed = JSON.parse(raw);
      const name = String(parsed?.name || parsed?.root_name || '').trim();
      const br = String(parsed?.git_branch || '').trim();
      const docs = Array.isArray(parsed?.docs) ? parsed.docs.length : 0;
      const parts = [name ? `已载入项目 ${name}` : '已载入项目上下文'];
      if (br) parts.push(`分支 ${br}`);
      if (docs) parts.push(`规范 ${docs} 份`);
      return { label, text: parts.join(' · ') };
    } catch {}
  }
  if (kind === 'memory') {
    try {
      const parsed = JSON.parse(raw);
      const items = Array.isArray(parsed?.items) ? parsed.items : [];
      if (!items.length) return { label, text: '已检索历史经验（无强相关命中）' };
      const names = items.map(it => String(it?.summary || '').replace(/\s+/g, ' ').trim().slice(0, 36)).filter(Boolean);
      return { label, text: `参考 ${items.length} 条历史经验${names[0] ? `（${names[0]}…）` : ''}` };
    } catch {}
  }
  if (kind === 'knowledge') {
    const jsonStart = raw.indexOf('[');
    if (jsonStart >= 0) {
      try {
        const arr = JSON.parse(raw.slice(jsonStart));
        if (Array.isArray(arr) && arr.length) {
          const names = arr.map(x => String(x?.name || '').trim()).filter(Boolean);
          if (names.length) return { label, text: `引用知识库：${names.join('、')}` };
        }
      } catch {}
    }
  }
  if (kind === 'preflight_decision') {
    try {
      const parsed = JSON.parse(raw);
      const chosen = String(parsed?.chosen || '').trim();
      const qTxt = String(parsed?.question || '').trim();
      if (chosen) return { label, text: `已自动按「${chosen}」推进${qTxt ? `（${qTxt.slice(0, 48)}）` : ''}` };
    } catch {}
  }
  if (kind === 'guard_blocked' || kind === 'agent_question') {
    try {
      const parsed = JSON.parse(raw);
      const txt = parsed?.question || (Array.isArray(parsed?.reasons) ? parsed.reasons.join('；') : '');
      if (txt) return { label, text: String(txt).slice(0, 140) };
    } catch {}
  }
  if (raw.startsWith('{') || raw.startsWith('[')) {
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        const txt = parsed.summary || parsed.message || parsed.title || parsed.prompt || parsed.name || parsed.text || '';
        if (txt) return { label, text: String(txt).replace(/\s+/g, ' ').trim().slice(0, 140) };
      }
      return { label, text: '已记录结构化上下文' };
    } catch {}
  }
  return { label, text: raw.slice(0, 140) };
}

const WORK_STEP_EXT_MAP = {
  ts: { tag: 'TS', cls: 'is-ts' },
  tsx: { tag: 'TSX', cls: 'is-ts' },
  js: { tag: 'JS', cls: 'is-js' },
  jsx: { tag: 'JSX', cls: 'is-js' },
  mjs: { tag: 'JS', cls: 'is-js' },
  cjs: { tag: 'JS', cls: 'is-js' },
  py: { tag: 'PY', cls: 'is-py' },
  css: { tag: 'CSS', cls: 'is-css' },
  scss: { tag: 'SCSS', cls: 'is-css' },
  html: { tag: 'HTML', cls: 'is-html' },
  md: { tag: 'MD', cls: 'is-md' },
  json: { tag: 'JSON', cls: 'is-json' },
  yml: { tag: 'YAML', cls: 'is-json' },
  yaml: { tag: 'YAML', cls: 'is-json' },
  sh: { tag: 'SH', cls: 'is-sh' },
  zsh: { tag: 'SH', cls: 'is-sh' },
  sql: { tag: 'SQL', cls: 'is-ts' },
  go: { tag: 'GO', cls: 'is-ts' },
  rs: { tag: 'RS', cls: 'is-js' },
  swift: { tag: 'SW', cls: 'is-js' },
};

function _workStepFileInfo(rawPath) {
  let clean = String(rawPath || '').trim().replace(/^["'`]|["'`]$/g, '');
  let range = '';
  const hashM = clean.match(/^(.*?)(#L\d+(?:-L?\d+)?)$/);
  if (hashM) {
    clean = hashM[1];
    range = hashM[2];
  } else {
    const colM = clean.match(/^(.*?):(\d+(?:-\d+)?)$/);
    if (colM && !/^[a-z]+:$/i.test(colM[1])) {
      clean = colM[1];
      range = `#L${colM[2]}`;
    }
  }
  const segs = clean.split('/').filter(Boolean);
  const base = segs.length ? segs[segs.length - 1] : clean;
  const display = base || clean;
  const dotIdx = base.lastIndexOf('.');
  const extKey = dotIdx > 0 ? base.slice(dotIdx + 1).toLowerCase() : '';
  const extMeta = WORK_STEP_EXT_MAP[extKey] || null;
  return { fullPath: clean, display, extMeta, range };
}

function _unwrapWorkStepShellCmd(rawCmd) {
  let s = String(rawCmd || '').trim();
  if (!s) return '';
  const m = s.match(/^(?:\/usr\/bin\/env\s+)?(?:\/bin\/|\/usr\/bin\/|\/opt\/homebrew\/bin\/)?(?:zsh|bash|sh)\s+-(?:lc|c)\s+([\s\S]+)$/);
  if (m) {
    let inner = m[1].trim();
    if (inner.length >= 2 && inner.startsWith("'") && inner.endsWith("'")) {
      inner = inner.slice(1, -1).replace(/'\\''/g, "'");
    } else if (inner.length >= 2 && inner.startsWith('"') && inner.endsWith('"')) {
      inner = inner.slice(1, -1).replace(/\\"/g, '"').replace(/\\\\/g, '\\');
    }
    if (inner.trim()) s = inner.trim();
  }
  return s;
}

function _isWorkStepNoise(s) {
  const txt = String(s || '').replace(/^[\uFFFD\s]+/, '').trim();
  if (!txt) return true;
  if (/^(?:(?:OpenAI Codex|workdir:|model:|provider:|approval:|sandbox:|reasoning\s|session id:|tokens used|mcp startup:|Reading additional input from stdin)|(?:codex|user|assistant|thinking|exec|system|[-=*_]{4,}|[\d,.\s%kKmMbB/+-]+)$)/i.test(txt)) return true;
  if (/^正在(?:通过 ACP|通过 Claude|通过 Codex|启动本地执行环境|准备 DeepSeek|读取上下文并分析|组织回复|调用\s+\S+…?$)/.test(txt)) return true;
  if (/(?:【项目上下文与工作目录】|【只读项目参考】|【浏览器强隔离规则|【已获用户明确授权|【同组织线协作上下文】|【跨引擎无损交接快照】|【调度大脑拆解清单】|【自定义调度模式|不得声称未执行的测试或上线|你正在用户授权的本机\s*macOS\s*环境中|请直接、自然、简洁地(?:用日常对话口吻|回答用户问题)|Codex is ignoring \d+ unrecognized)/i.test(txt)) return true;
  return false;
}

function parseWorkStepEntry(entry) {
  const isObj = entry && typeof entry === 'object';
  const rawStr = String(isObj ? (entry.label || entry.name || '') : (entry || ''))
    .replace(/^[\uFFFD\s]+/, '')
    .replace(/\s+/g, ' ')
    .trim();
  if (!rawStr || _isWorkStepNoise(rawStr)) return null;
  let status = isObj && entry.status
    ? (entry.status === 'running' ? 'running' : (entry.status === 'error' ? 'error' : 'done'))
    : 'done';
  let core = rawStr;
  if (/^正在执行\s*[:：]\s*/.test(core)) {
    if (!isObj || !entry.status) status = 'running';
    core = core.replace(/^正在执行\s*[:：]\s*/, '').trim();
  } else if (/^(?:已完成|执行完成)\s*[:：]\s*/.test(core)) {
    if (!isObj || !entry.status) status = 'done';
    core = core.replace(/^(?:已完成|执行完成)\s*[:：]\s*/, '').trim();
  } else if (/^(?:failed|error|失败|错误)\s*[:：]\s*/i.test(core)) {
    status = 'error';
    core = core.replace(/^(?:failed|error|失败|错误)\s*[:：]\s*/i, '').trim();
  }
  core = _unwrapWorkStepShellCmd(core);
  if (!core || _isWorkStepNoise(core)) return null;
  const callId = isObj ? String(entry.call_id || '').trim() : '';
  const metaCmd = isObj ? _unwrapWorkStepShellCmd(entry.cmd || '') : '';
  const metaCwd = isObj ? String(entry.cwd || '').trim() : '';
  const metaOut = isObj ? String(entry.output || '').trim() : '';
  const metaPath = isObj ? String(entry.path || '').trim() : '';
  const metaRange = isObj ? String(entry.range || '').trim() : '';
  const metaAdded = isObj ? Number(entry.added || 0) : 0;
  const metaRemoved = isObj ? Number(entry.removed || 0) : 0;

  // 1) File read / view / analyze
  const readM = core.match(/^(?:File|Read|View|Inspect|Analyze|Analyzed|read_file|查看文件|读取文件|查看|读取)\s+(.+)$/i);
  if (readM) {
    const fi = _workStepFileInfo(metaPath || readM[1]);
    const effRange = fi.range || metaRange;
    return {
      callId,
      status,
      verb: '查看',
      target: fi.display,
      fullText: fi.fullPath + (effRange ? ` ${effRange}` : ''),
      extMeta: fi.extMeta,
      range: effRange,
      added: 0,
      removed: 0,
      isPath: true,
      detailCmd: '',
      cwd: '',
      output: '',
      dedupeKey: `read:${fi.fullPath}:${effRange}`,
      count: 1,
    };
  }
  // 2) File edit / write
  const editM = core.match(/^(?:Edit|Edited|Write|Wrote|Modify|Modified|Patch|Update|edit_file|write_file|修改文件|写入文件|编辑|修改|写入)\s+(.+)$/i);
  if (editM) {
    const fi = _workStepFileInfo(metaPath || editM[1]);
    const effRange = fi.range || metaRange;
    return {
      callId,
      status,
      verb: '修改',
      target: fi.display,
      fullText: fi.fullPath + (effRange ? ` ${effRange}` : ''),
      extMeta: fi.extMeta,
      range: effRange,
      added: metaAdded,
      removed: metaRemoved,
      isPath: true,
      detailCmd: '',
      cwd: '',
      output: '',
      dedupeKey: `edit:${fi.fullPath}`,
      count: 1,
    };
  }
  // 3) Search / grep / glob
  const grepM = core.match(/^(?:git\s+grep|grep|rg|ag|fd|find|glob|glob_files|grep_files|search_web|search|搜索代码|检索文件|搜索|检索|查找)\b\s*(.*)$/i);
  if (grepM) {
    const rest = String(grepM[1] || '').trim();
    const cleaned = rest
      .replace(/(?:^|\s)--?[a-zA-Z0-9-]+(?==\S+)?(?=\s|$)/g, ' ')
      .replace(/\s+/g, ' ')
      .trim() || core;
    const summary = cleaned.length > 72 ? `${cleaned.slice(0, 71).trim()}…` : cleaned;
    const effCmd = metaCmd || (core.length > 44 ? core : '');
    return {
      callId,
      status,
      verb: '搜索',
      target: summary,
      fullText: metaCmd || core,
      extMeta: null,
      range: '',
      added: 0,
      removed: 0,
      isPath: false,
      detailCmd: effCmd,
      cwd: metaCwd,
      output: metaOut,
      dedupeKey: `search:${metaCmd || core}`,
      count: 1,
    };
  }
  // 4) Shell command
  const runPrefixM = core.match(/^(?:Ran|Run|Exec|run_shell|运行命令|执行命令|运行|执行)\s*[:：]?\s*(.+)$/i);
  const unwrappedCore = runPrefixM ? _unwrapWorkStepShellCmd(runPrefixM[1]) : core;
  const subGrepM = runPrefixM && !metaOut ? unwrappedCore.match(/^(?:git\s+grep|grep|rg|ag|fd|find)\b\s*(.*)$/i) : null;
  if (subGrepM) {
    const rest = String(subGrepM[1] || '').trim();
    const cleaned = rest
      .replace(/(?:^|\s)--?[a-zA-Z0-9-]+(?==\S+)?(?=\s|$)/g, ' ')
      .replace(/\s+/g, ' ')
      .trim() || unwrappedCore;
    const summary = cleaned.length > 72 ? `${cleaned.slice(0, 71).trim()}…` : cleaned;
    const effCmd = metaCmd || (unwrappedCore.length > 44 ? unwrappedCore : '');
    return {
      callId,
      status,
      verb: '搜索',
      target: summary,
      fullText: metaCmd || unwrappedCore,
      extMeta: null,
      range: '',
      added: 0,
      removed: 0,
      isPath: false,
      detailCmd: effCmd,
      cwd: metaCwd,
      output: metaOut,
      dedupeKey: `search:${metaCmd || unwrappedCore}`,
      count: 1,
    };
  }
  const isShellCmd = Boolean(runPrefixM) || Boolean(metaCmd) || /^(?:git|npm|pnpm|yarn|npx|node|python|python3|pytest|bash|sh|zsh|curl|ls|cat|head|tail|sed|awk|docker|make|cargo|go|swift|sqlite3|lsof|ps|mkdir|cp|mv|rm)\b/.test(core);
  if (isShellCmd) {
    const labelCmd = unwrappedCore.trim();
    const summary = labelCmd.length > 72 ? `${labelCmd.slice(0, 71).trim()}…` : labelCmd;
    const effCmd = metaCmd || (labelCmd.length > 44 ? labelCmd : (metaOut ? labelCmd : ''));
    return {
      callId,
      status,
      verb: '运行',
      target: summary,
      fullText: metaCmd || labelCmd,
      extMeta: null,
      range: '',
      added: 0,
      removed: 0,
      isPath: false,
      detailCmd: effCmd,
      cwd: metaCwd,
      output: metaOut,
      dedupeKey: `run:${metaCmd || labelCmd}`,
      count: 1,
    };
  }
  // 5) Tool / MCP / Browser
  const toolM = core.match(/^(?:桌面\/浏览器|MCP\s*工具|调用工具|浏览器)\s*[:：]?\s*(.+)$/i);
  if (toolM) {
    const tName = toolM[1].trim();
    return {
      callId,
      status,
      verb: '调用',
      target: tName,
      fullText: tName,
      extMeta: null,
      range: '',
      isPath: false,
      detailCmd: '',
      dedupeKey: `tool:${tName}`,
      count: 1,
    };
  }
  // 6) Skip raw internal monologue / chain-of-thought English prose walls
  const looksLikeProse = core.length > 48 && /[a-z]{3,}\s+[a-z]{3,}\s+[a-z]{3,}/i.test(core) && !/[\\/]/.test(core);
  if (looksLikeProse) {
    return { isThinkingProse: true, text: core };
  }
  // 7) Bare path with known extension
  if (/^[\w./-]+\.(?:ts|tsx|js|jsx|py|css|html|md|json|yml|yaml|sh|sql|go|rs|swift)(?:#L\d+(?:-L?\d+)?|:\d+(?:-\d+)?)?$/i.test(core)) {
    const fi = _workStepFileInfo(core);
    return {
      callId,
      status,
      verb: '查看',
      target: fi.display,
      fullText: fi.fullPath + (fi.range ? ` ${fi.range}` : ''),
      extMeta: fi.extMeta,
      range: fi.range,
      isPath: true,
      detailCmd: '',
      dedupeKey: `read:${fi.fullPath}:${fi.range}`,
      count: 1,
    };
  }
  // 8) Markdown bold reasoning summary heading (**...**) vs raw prose/reply lines
  if (core.startsWith('**') && core.endsWith('**') && core.length > 4 && core.length <= 100) {
    const cleanHead = core.replace(/^\*+|\*+$/g, '').trim();
    if (cleanHead) {
      return { isThinkingProse: true, thinkingHeadline: cleanHead, text: cleanHead };
    }
  }
  return { isThinkingProse: true, text: core };
}

function buildWorkSteps(t, detail, streamSnap) {
  const rawSources = [];
  const sseTools = Array.isArray(streamSnap?.tools) ? streamSnap.tools : [];
  const pollLines = Array.isArray(detail?.live_activity?.lines) ? detail.live_activity.lines : [];
  // Prefer authoritative chronological SSE tools when populated; fall back to poll lines for plain CLI
  if (sseTools.length) {
    for (const tl of sseTools) rawSources.push(tl);
  } else if (pollLines.length) {
    for (const ln of pollLines) rawSources.push(ln);
  }
  const steps = [];
  let hasThinkingProse = Boolean(streamSnap?.thinking);
  let thinkingHeadline = '';
  const rawTh = String(streamSnap?.thinking || '').trim();
  if (rawTh) {
    const thLines = rawTh.split('\n').map(x => x.trim()).filter(Boolean);
    for (let i = thLines.length - 1; i >= 0; i--) {
      const ln = thLines[i];
      if (ln.startsWith('**') && ln.endsWith('**') && ln.length > 4 && ln.length <= 100) {
        thinkingHeadline = ln.replace(/^\*+|\*+$/g, '').trim();
        break;
      }
    }
    if (!thinkingHeadline && typeof a2uiExtractThinkingSummary === 'function') {
      thinkingHeadline = a2uiExtractThinkingSummary(rawTh);
    }
  }
  if (sseTools.length && pollLines.length) {
    for (const ln of pollLines) {
      const pItem = parseWorkStepEntry(ln);
      if (pItem?.isThinkingProse) {
        hasThinkingProse = true;
        if (pItem.thinkingHeadline) thinkingHeadline = pItem.thinkingHeadline;
      }
    }
  }
  for (const src of rawSources) {
    const item = parseWorkStepEntry(src);
    if (!item) continue;
    if (item.isThinkingProse) {
      hasThinkingProse = true;
      if (item.thinkingHeadline) thinkingHeadline = item.thinkingHeadline;
      continue;
    }
    let merged = false;
    if (item.callId) {
      for (let i = steps.length - 1; i >= 0; i--) {
        if (steps[i].callId && steps[i].callId === item.callId) {
          steps[i].status = item.status;
          steps[i].target = item.target;
          steps[i].fullText = item.fullText;
          if (item.range) steps[i].range = item.range;
          if (item.detailCmd) steps[i].detailCmd = item.detailCmd;
          if (item.cwd) steps[i].cwd = item.cwd;
          if (item.output) steps[i].output = item.output;
          if (item.added) steps[i].added = item.added;
          if (item.removed) steps[i].removed = item.removed;
          merged = true;
          break;
        }
      }
    }
    if (!merged) {
      // Merge running -> done for same dedupeKey, and collapse repeated consecutive reads of the same file
      for (let i = steps.length - 1; i >= Math.max(0, steps.length - 4); i--) {
        if (steps[i].dedupeKey === item.dedupeKey) {
          if (steps[i].status === 'running' && item.status !== 'running') {
            steps[i].status = item.status;
            merged = true;
            break;
          }
          if (i === steps.length - 1 && item.verb === '查看') {
            if (steps[i].status === 'done' && item.status === 'running') {
              steps[i].status = 'running';
              steps[i].count = (steps[i].count || 1) + 1;
              merged = true;
              break;
            }
            if (steps[i].status === item.status) {
              steps[i].count = (steps[i].count || 1) + 1;
              merged = true;
              break;
            }
          } else if (steps[i].status === item.status) {
            merged = true;
            break;
          }
        }
      }
    }
    if (!merged) steps.push(item);
  }
  const capped = steps.slice(-14);
  const runningStep = [...capped].reverse().find(s => s.status === 'running');
  const latestStep = runningStep || capped[capped.length - 1] || null;
  let activeHeadline = '';
  if (latestStep) {
    const v = latestStep.verb ? (runningStep ? `正在${latestStep.verb}` : latestStep.verb) : '';
    activeHeadline = v ? `${v} ${latestStep.target}` : latestStep.target;
  }
  const hasRunningTool = Boolean(runningStep);
  const doneSteps = steps.filter(s => s.status !== 'running').length;
  return {
    steps: capped,
    totalSteps: steps.length,
    doneSteps,
    activeHeadline,
    thinkingHeadline,
    hasRunningTool,
    isThinking: Boolean(t?.status === 'running' && !hasRunningTool && (hasThinkingProse || capped.length > 0)),
  };
}

function resolveLiveWorkTitle(profAlias, opts = {}) {
  const { isVerify, stepsInfo, streamSnap } = opts || {};
  if (isVerify) return '正在核验结果';
  const total = Number(stepsInfo?.totalSteps || 0);
  if (stepsInfo?.hasRunningTool) {
    return total > 1 ? `${profAlias} 执行中 · 第 ${total} 步` : `${profAlias} 执行中`;
  }
  const blks = Array.isArray(streamSnap?.blocks) ? streamSnap.blocks : [];
  const tailBlk = blks.length ? blks[blks.length - 1] : null;
  const hasActiveFinalStream = blks.length
    ? Boolean(tailBlk?.type === 'text' && tailBlk.role !== 'commentary' && !streamSnap?._textClosed && String(tailBlk.text || '').trim())
    : Boolean(String(streamSnap?.text || '').trim());
  if (hasActiveFinalStream) return `${profAlias} 回复中`;
  if (total > 0) {
    return `${profAlias} 执行中 · 已完成 ${Number(stepsInfo?.doneSteps || total)} 步`;
  }
  return `${profAlias} ${globalThis.ApliotI18n?.label?.('思考中') || '思考中'}`;
}

function renderWorkStepsHtml(stepsInfo, t) {
  const steps = Array.isArray(stepsInfo?.steps) ? stepsInfo.steps : [];
  const rows = steps.map(s => {
    const cls = `cf-step-row is-${s.status}`;
    const verbHtml = s.verb ? `<span class="cf-step-verb">${esc(s.verb)}</span>` : '';
    const extHtml = s.extMeta ? `<span class="cf-ext-tag ${s.extMeta.cls}">${esc(s.extMeta.tag)}</span>` : '';
    const targetCls = `cf-step-target truncate${s.isPath ? ' is-path' : ''}`;
    const rangeHtml = s.range ? `<span class="cf-step-range">${esc(s.range)}</span>` : '';
    const diffHtml = (s.added || s.removed)
      ? `<span class="cf-step-diff"><span class="is-add">+${Number(s.added || 0)}</span><span class="is-del">-${Number(s.removed || 0)}</span></span>`
      : '';
    const cntHtml = s.count > 1 ? `<span class="cf-step-count">×${s.count}</span>` : '';
    if (s.detailCmd || s.output) {
      const cmdLine = s.detailCmd || s.fullText || s.target;
      const cwdPrefix = s.cwd ? `<span class="cf-term-cwd">${esc(s.cwd)}</span> ` : '';
      const outBlock = s.output ? `<pre class="cf-term-out">${esc(s.output)}</pre>` : '';
      const cmdKey = `${t?.id || ''}:${s.callId || s.dedupeKey || cmdLine.slice(0, 60)}`;
      const isCmdOpen = typeof openStepCmdKeys !== 'undefined' && openStepCmdKeys.has(cmdKey);
      return `<details class="cf-step-cmd" data-step-cmd-key="${esc(cmdKey)}"${isCmdOpen ? ' open' : ''}>
        <summary class="${cls}">${verbHtml}<span class="${targetCls}" title="${esc(s.fullText)}">${esc(s.target)}</span><span class="cf-step-chev" aria-hidden="true">›</span></summary>
        <div class="cf-step-term">
          <div class="cf-term-head">${cwdPrefix}<span class="cf-term-dollar">$</span> <span class="cf-term-cmd">${esc(cmdLine)}</span></div>
          ${outBlock}
        </div>
      </details>`;
    }
    return `<div class="${cls}">${verbHtml}${extHtml}<span class="${targetCls}" title="${esc(s.fullText)}">${esc(s.target)}</span>${rangeHtml}${diffHtml}${cntHtml}</div>`;
  });
  const thHead = String(stepsInfo?.thinkingHeadline || '').trim();
  if (stepsInfo?.isThinking && t?.status === 'running') {
    if (thHead) {
      const verb = rows.length > 0 ? '推进' : '思考';
      rows.push(`<div class="cf-step-row is-thinking"><span class="cf-step-verb">${verb}</span><span class="cf-step-target truncate" title="${esc(thHead)}">${esc(thHead)}</span></div>`);
    } else {
      const tailVerb = rows.length > 0 ? officeUiText('处理结果并推进下一步…') : officeUiText('思考中…');
      rows.push(`<div class="cf-step-row is-thinking"><span class="cf-step-verb">${tailVerb}</span></div>`);
    }
  }
  if (!rows.length) {
    if (t?.status === 'running' || t?.status === 'queued' || t?.status === 'publishing') {
      const idleLabel = thHead || (t?.flow === 'quick' ? officeUiText('正在组织回复…') : officeUiText('正在分析需求并准备上下文…'));
      return `<div class="cf-step-list"><div class="cf-step-row is-thinking"><span class="cf-step-verb">${esc(idleLabel)}</span></div></div>`;
    }
    return '';
  }
  const scrollCls = rows.length > 6 ? ' is-scrollable' : '';
  return `<div class="cf-step-list${scrollCls}" aria-label="实时执行环节">${rows.join('')}</div>`;
}

function formatPausedDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  if (s < 1) return '';
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m < 60) return rem === 0 ? `${m}m` : `${m}m ${String(rem).padStart(2, '0')}s`;
  const h = Math.floor(m / 60);
  const rm = m % 60;
  return rm === 0 ? `${h}h` : `${h}h ${rm}m`;
}

function resolvePausedWorkMeta(t, detail) {
  const events = Array.isArray(detail?.events) ? detail.events : [];
  const turns = Array.isArray(detail?.turns) ? detail.turns : [];
  const userTurns = turns.filter(x => x && x.role === 'user');
  const latestUserAt = userTurns.length ? Number(userTurns[userTurns.length - 1]?.at || 0) : 0;

  let stopAt = 0;
  for (const ev of events) {
    if (ev && (ev.kind === 'stop' || ev.kind === 'pause')) {
      const ts = Number(ev.created || 0);
      if (ts > stopAt) stopAt = ts;
    }
  }
  if (!stopAt) stopAt = Number(t?.updated || 0);

  let startAt = 0;
  for (const ev of events) {
    if (!ev) continue;
    if (['start', 'resume', 'confirm', 'followup'].includes(ev.kind)) {
      const ts = Number(ev.created || 0);
      if (ts > 0 && ts <= stopAt && (!latestUserAt || ts >= latestUserAt) && ts > startAt) {
        startAt = ts;
      }
    }
  }
  if (!startAt) startAt = latestUserAt || Number(t?.created || 0);
  const rawDur = (startAt > 0 && stopAt > startAt) ? (stopAt - startAt) : 0;
  const workedSec = (rawDur >= 1 && rawDur <= 86400) ? rawDur : 0;
  return { stopAt, workedSec, workedLabel: formatPausedDuration(workedSec) };
}

function resolvePausedMessage(t, guide) {
  const raw = String(t?.reason || guide?.issueText || '').trim();
  if (!raw) return { text: '已暂停本次执行。', isRich: false, isCancelled: false };
  if (raw === '已手动停止') return { text: '已手动取消执行。', isRich: false, isCancelled: true };
  if (raw === '已取消执行方案') return { text: '已取消当前执行方案。', isRich: false, isCancelled: true };
  if (raw === '目标已暂停') return { text: '所属长期目标已暂停。', isRich: false, isCancelled: false };
  return { text: raw, isRich: true, isCancelled: /取消|停止/.test(raw) };
}

function renderInlineWorkStream(t, detail, opts = {}) {
  const avail = engineAvailability();
  const eng = resolveTaskEngine(t, avail);
  const engOk = opts.engOk !== undefined ? opts.engOk : Boolean(avail[eng]);
  const profAlias = opts.profAlias || activeOfficeLayout().profiles?.[eng]?.alias || names[eng] || eng;
  const steps = Array.isArray(opts.steps) ? opts.steps : stageProgressParts(t).steps;
  const exc = t.status === 'blocked';
  const verifyReceipt = opts.verifyReceipt !== undefined ? opts.verifyReceipt : (t.release?.state === 'checking' && exc);
  const guide = briefingGuidance(t, detail, engOk, verifyReceipt, profAlias);
  const { doneCount } = stageProgressParts(t);
  const nowSec = Math.floor(Date.now() / 1000);
  const wakeAt = Number(t.wake || 0);
  const isBackoff = t.status === 'queued' && wakeAt > nowSec;
  const tone = exc || !engOk || isBackoff ? 'warn' : 'run';
  const latestDraft = detail?.steps?.length ? detail.steps[detail.steps.length - 1] : null;
  const draftDigest = latestDraft ? extractResultDigest(latestDraft.output) : null;
  const streamSnap = (typeof liveTaskStreams !== 'undefined') ? liveTaskStreams.get(t.id) : null;
  const stepsInfo = buildWorkSteps(t, detail, streamSnap);
  const rawRealLive = String(detail?.live_activity?.current || t.live_summary || '').trim();
  const parsedCurrent = parseWorkStepEntry(rawRealLive);
  const cleanCurrentLine = stepsInfo.activeHeadline
    || stepsInfo.thinkingHeadline
    || (parsedCurrent && !parsedCurrent.isThinkingProse
      ? (parsedCurrent.verb ? `${parsedCurrent.verb} ${parsedCurrent.target}` : parsedCurrent.target)
      : (parsedCurrent?.thinkingHeadline || ''));
  const hasLiveStreamReply = Boolean(String(streamSnap?.text || '').trim());

  let summaryTitle = '';
  let liveLineText = '';
  let actionHint = '';
  let isVerify = false;
  let isQuickFlow = false;
  if (t.status === 'running') {
    const stageIdx = Math.max(0, Number(t.stage || 0));
    const curPhaseName = String(steps[stageIdx] || '').trim();
    isVerify = steps.length > 1 && (
      /验收|复核|核对|审阅|review|verify/i.test(curPhaseName) ||
      (doneCount > 0 && stageIdx >= steps.length - 1)
    );
    isQuickFlow = t.flow === 'quick' || (steps.length <= 1 && /直接回复|直出/.test(curPhaseName));
    summaryTitle = resolveLiveWorkTitle(profAlias, {
      isVerify,
      isQuickFlow,
      stepsInfo,
      streamSnap,
      rawRealLive: cleanCurrentLine || rawRealLive,
    });
    if (hasLiveStreamReply) {
      liveLineText = '';
    } else if (isVerify) {
      liveLineText = cleanCurrentLine || '正在核对交付依据与验收项…';
    } else if (stepsInfo.hasRunningTool || stepsInfo.totalSteps > 0) {
      liveLineText = cleanCurrentLine || '正在推进任务步骤…';
    } else if (isQuickFlow) {
      liveLineText = cleanCurrentLine || officeUiText('正在组织回复…');
    } else {
      liveLineText = cleanCurrentLine || globalThis.ApliotI18n?.label?.('正在读取上下文并分析要求…') || '正在读取上下文并分析要求…';
    }
  } else if (isBackoff) {
    summaryTitle = `等待 ${profAlias} 自动重试`;
    liveLineText = cleanCurrentLine || '上一轮执行异常，冷却后自动重新调度…';
  } else if (t.status === 'publishing') {
    summaryTitle = '正在发布并核实回执';
    liveLineText = cleanCurrentLine || '正在写入目标并回读校验摘要…';
  } else if (t.status === 'queued') {
    summaryTitle = engOk ? `正在派给 ${profAlias}` : `缺少「${profAlias}」执行入口`;
    if (engOk) liveLineText = cleanCurrentLine || '正在启动工作线程…';
  } else if (t.status === 'blocked') {
    const hasBlockedQa = Boolean((detail?.pending_question || t?.pending_question)?.question) && !verifyReceipt;
    summaryTitle = verifyReceipt ? '发布回执待核实' : '已停靠 · 需要你处理';
    actionHint = verifyReceipt
      ? '留空直接点右下角发送按钮，或通过右上「··· → 重新核对回执」只读确认外部状态，避免重复发布。'
      : (hasBlockedQa
        ? '下方已将阻断项提炼为待处理选项，可逐项点选提交，或在输入框补充说明 / 留空直接点发送恢复执行。'
        : '在下方补充关键参数或说明后发送，或留空直接点右下角发送按钮恢复执行。');
  } else if (t.status === 'paused') {
    summaryTitle = '已暂停 · 随时可继续';
    actionHint = '可在下方发送新指令，或留空直接点右下角发送按钮按原计划继续。';
  } else if (t.status === 'waiting' && t.reason === 'plan_confirm') {
    summaryTitle = '执行方案已就绪 · 待你确认';
    actionHint = '请在上方方案确认卡中核对成功标准、步骤与可选项，点击「批准并执行」开始推进。';
  } else if (t.status === 'waiting' && t.reason === 'agent_question') {
    summaryTitle = '需要你回答问题';
    actionHint = '请先回答上方提问卡，或在下方输入答复内容后发送。';
  } else {
    summaryTitle = '等待触发条件';
    actionHint = '达到设定条件或收到新材料后自动继续，也可留空直接点右下角发送按钮提前唤醒。';
  }
  const takeover = detectBrowserTakeover(t, guide.issueText || guide.collapsedErr, eng);
  const toLocalDom = String(t?.takeover?.local_browser_domain || '').trim();
  const toLocalBName = String(t?.takeover?.local_browser_name || '本机已登录浏览器').trim();
  const showLocalGrantBtn = Boolean(toLocalDom && !(typeof activePeerId !== 'undefined' && activePeerId));
  const takeoverHtml = takeover
    ? `<div class="cf-takeover-bar">
        <div class="cf-takeover-head">
          <span class="cf-takeover-title">需要人工在浏览器中完成验证或登录</span>
          <span class="cf-takeover-slot">${esc(takeover.label)}</span>
        </div>
        <div class="cf-takeover-acts">
          ${showLocalGrantBtn ? `<button type="button" class="btn-sm primary" data-cmd="grantlocalbrowser" data-key="${esc(t.id)}:${esc(toLocalDom)}">${ICONS.globe || ICONS.laptop}<span>使用${esc(toLocalBName)}继续（${esc(toLocalDom)}）</span></button>` : ''}
          <button type="button" class="btn-sm${showLocalGrantBtn ? '' : ' primary'}" data-cmd="takeoverlive" data-key="${esc(takeover.slot)}:${esc(t.id)}">${ICONS.laptop}<span>立即实时接管</span></button>
          <button type="button" class="btn-sm" data-cmd="takeovervisible" data-key="${esc(takeover.slot)}:${esc(t.id)}">${ICONS.external}<span>弹出桌面窗口</span></button>
          <button type="button" class="btn-sm" data-cmd="takeoverresume" data-key="${esc(t.id)}">${ICONS.play}<span>我已完成，继续执行</span></button>
        </div>
      </div>`
    : '';
  if (takeover) {
    actionHint = '点上方按钮在专属浏览器完成验证/登录；解除后约 3 秒自动继续，也可点「我已完成，继续执行」立即交回。';
  }
  const revRec = (!takeover && !verifyReceipt && t.status === 'blocked' && detail?.review_recovery?.can_retry_review)
    ? detail.review_recovery
    : null;
  const revAlts = Array.isArray(revRec?.alternative_runners) ? revRec.alternative_runners : [];
  const reviewRecoveryHtml = revRec
    ? `<div class="cf-takeover-bar">
        <div class="cf-takeover-head">
          <span class="cf-takeover-title">仅重试验收节点（上一阶段产物已保留）</span>
          ${revRec.phase ? `<span class="cf-takeover-slot">${esc(revRec.phase)}</span>` : ''}
        </div>
        <div class="cf-takeover-acts">
          <button type="button" class="btn-sm primary" data-cmd="retryreview" data-key="${esc(t.id)}:${revRec.stage}:${revRec.revision}">${ICONS.play}<span>仅重试验收</span></button>
          ${revAlts.map(alt => {
            const altLbl = typeof agentDisplayLabel === 'function' ? agentDisplayLabel(alt) : (names[alt] || alt);
            return `<button type="button" class="btn-sm" data-cmd="retryreview" data-key="${esc(t.id)}:${revRec.stage}:${revRec.revision}:${esc(alt)}"><span>改用 ${esc(altLbl)} 重试验收</span></button>`;
          }).join('')}
        </div>
      </div>`
    : '';
  if (revRec) {
    actionHint = '上一阶段产物与独立验收门禁均已保留；不会自动升级客户端或切换额外付费服务，请修复原引擎后重试验收或改用已就绪本地引擎。';
  }
  const stageRec = !revRec && !takeover && !verifyReceipt && t.status === 'blocked' && detail?.stage_recovery?.can_retry_stage
    ? detail.stage_recovery : null;
  const stageRecoveryHtml = stageRec
    ? `<div class="cf-takeover-bar">
        <div class="cf-takeover-head"><span class="cf-takeover-title">仅恢复当前节点（前序产物与计划保留）</span>
          ${stageRec.phase ? `<span class="cf-takeover-slot">${esc(stageRec.phase)}</span>` : ''}</div>
        <div class="cf-takeover-acts">
          <button type="button" class="btn-sm primary" data-cmd="retrystage" data-key="${esc(t.id)}:${stageRec.stage}:${stageRec.revision}">${ICONS.play}<span>恢复当前节点</span></button>
          ${(Array.isArray(stageRec.alternative_runners) ? stageRec.alternative_runners : []).map(alt => {
            const label = typeof agentDisplayLabel === 'function' ? agentDisplayLabel(alt) : (names[alt] || alt);
            return `<button type="button" class="btn-sm" data-cmd="retrystage" data-key="${esc(t.id)}:${stageRec.stage}:${stageRec.revision}:${esc(alt)}"><span>改用 ${esc(label)} 恢复本节点</span></button>`;
          }).join('')}
        </div></div>` : '';
  const blockedStopHtml = t.status === 'blocked' && !detail?.release
    ? `<div class="cf-takeover-acts"><button type="button" class="btn-sm" data-cmd="stoptask" data-key="${esc(t.id)}"><span>停止此运行（保留产物，不影响定时计划）</span></button></div>` : '';
  if (stageRec) actionHint = '当前节点未交付；请先核实已执行动作与产物，再明确恢复或停止，不自动重试或切换付费引擎。';

  let clockHtml = '';
  if (isBackoff && wakeAt > 0) {
    const remTxt = wakeAt > nowSec ? `${fmtLiveDur(wakeAt - nowSec)} 后重试` : '即将重试…';
    clockHtml = `<span class="cf-work-clock" data-compact="1" data-live-wake="${esc(wakeAt)}">${esc(remTxt)}</span>`;
  } else if ((t.status === 'running' || t.status === 'publishing' || (t.status === 'queued' && engOk)) && t.updated) {
    clockHtml = `<span class="cf-work-clock" data-compact="1" data-live-elapsed="${esc(t.updated)}">${esc(fmtLiveDur(Math.max(0, nowSec - Number(t.updated))))}</span>`;
  } else if (t.updated || t.created) {
    clockHtml = `<span class="cf-work-clock">${time(t.updated || t.created)}</span>`;
  }

  const workRound = Math.max(
    1,
    Array.isArray(detail?.turns) ? detail.turns.filter(x => x && x.role === 'user').length : 0,
    Number(t.round_count || t.turn_count || 0) || 1
  );
  const workKey = `${t.id}:r${workRound}`;
  const isWorkOpen = typeof openWorkStreams !== 'undefined' && openWorkStreams.has(workKey);
  const stepsHtml = renderWorkStepsHtml(stepsInfo, t);
  const stepsHostHtml = stepsHtml
    ? `<div class="cf-work-steps-host" data-steps-tid="${esc(t.id)}">${stepsHtml}</div>`
    : '';
  const bodyParts = [
    stepsHostHtml,
    draftDigest?.headlineShort
      ? `<div class="briefing-draft-preview"><small>${isVerify ? '上一阶段初稿已产出，正在核验' : '上一阶段产出摘要'}</small><span>${esc(draftDigest.headlineShort)}</span></div>`
      : '',
    !guide.issueText && guide.collapsedErr
      ? `<div class="cf-work-err-note"><small>上次尝试报错（后台自动重试中）</small><div class="reading">${renderOfficeRichText('brief', guide.collapsedErr)}</div></div>`
      : '',
  ].filter(Boolean).join('');

  if (t.status === 'paused') {
    const pausedMeta = resolvePausedWorkMeta(t, detail);
    const pausedMsg = resolvePausedMessage(t, guide);
    const engIcon = typeof vendorIconHtml === 'function' ? vendorIconHtml(eng, profAlias) : ICONS.cpu;
    const hasTrace = Boolean(bodyParts);
    const traceSummaryLabel = pausedMeta.workedLabel
      ? `已执行 ${pausedMeta.workedLabel}`
      : '查看已执行过程';
    const topTraceHtml = hasTrace
      ? `<details class="cf-work-details" data-work-id="${esc(workKey)}" ${isWorkOpen ? 'open' : ''}>
          <summary class="cf-work-summary">
            <span class="cf-work-title" data-work-title-tid="${esc(t.id)}" data-work-alias="${esc(profAlias)}">${esc(traceSummaryLabel)}</span>
            <span class="cf-work-chev" aria-hidden="true">›</span>
          </summary>
          <div class="cf-work-body cf-trace-body">${bodyParts}</div>
        </details>`
      : (pausedMeta.workedLabel
          ? `<div class="cf-work-summary is-static"><span class="cf-work-title">${esc(traceSummaryLabel)}</span></div>`
          : '');
    const msgHtml = pausedMsg.isRich
      ? `<div class="cf-paused-msg reading">${renderOfficeRichText('brief', pausedMsg.text)}</div>`
      : `<p class="cf-paused-msg">${esc(pausedMsg.text)}</p>`;
    const tsHtml = pausedMeta.stopAt ? ` · ${time(pausedMeta.stopAt)}` : '';
    return `<div class="briefing-live-card cf-work-stream is-paused">
      ${topTraceHtml}
      ${msgHtml}
      <div class="cf-trace-line cf-paused-meta">${engIcon}<span>${esc(profAlias)}</span>${tsHtml}</div>
    </div>`;
  }

  const showSecondaryLive = Boolean(liveLineText && liveLineText !== summaryTitle);
  const interleavedCls = opts.hasInterleavedLive ? ' has-interleaved-live' : '';
  return `<div class="briefing-live-card cf-work-stream is-${tone}${interleavedCls}">
    <details class="cf-work-details${showSecondaryLive ? ' has-live-line' : ''}" data-work-id="${esc(workKey)}" ${isWorkOpen ? 'open' : ''}>
      <summary class="cf-work-summary">
        ${(guide.pulse && tone === 'warn') ? '<span class="live-pulse-dot" aria-hidden="true"></span>' : ''}
        <span class="cf-work-title" data-work-title-tid="${esc(t.id)}" data-work-alias="${esc(profAlias)}" data-work-verify="${isVerify ? '1' : '0'}" data-work-quick="${isQuickFlow ? '1' : '0'}">${esc(summaryTitle)}</span>
        ${guide.retryChip ? `<span class="cf-work-retry">${guide.retryChip}</span>` : ''}
        ${clockHtml ? clockHtml : ''}
        <span class="cf-work-chev" aria-hidden="true">›</span>
      </summary>
      <div class="cf-work-body cf-trace-body">${bodyParts}</div>
    </details>
    ${showSecondaryLive ? `<button type="button" class="cf-work-live-line ${t.status === 'running' || t.status === 'publishing' ? 'is-shimmer' : ''}" data-work-toggle="1">
      <span class="cf-work-live-text">${esc(liveLineText)}</span>
    </button>` : ''}
    ${guide.issueText ? `<div class="cf-callout-err reading">${renderOfficeRichText('brief', guide.issueText)}</div>` : ''}
    ${takeoverHtml}
    ${reviewRecoveryHtml}${stageRecoveryHtml}${blockedStopHtml}
    ${actionHint ? `<p class="cf-work-action-hint">${esc(actionHint)}</p>` : ''}
  </div>`;
}

function renderOfficeTheater(g, avail) {
  if (!officeState.theaterOpen || officeState.diyMode || !officeState.selected) return '';
  if (!['task', 'done'].includes(officeState.selected.kind)) return '';
  const live = data.tasks.find(x => x.id === officeState.selected.id);
  if (!live) return '';
  const detail = officeState.taskDetail?.id === live.id ? officeState.taskDetail : null;
  const t = detail ? { ...detail, ...live } : live;
  const { steps, total, doneCount, currentStep } = stageProgressParts(t);
  const exc = t.status === 'blocked';
  const eng = resolveTaskEngine(t, avail);
  const engOk = avail[eng];
  const prof = profileForEngine(activeOfficeLayout(), eng);
  const profAlias = prof?.alias || names[eng] || eng;
  const verdict = latestIssueText(t, detail);
  const canPause = !['done', 'paused', 'waiting', 'blocked'].includes(t.status) && (!detail?.release || detail.release.state === 'ready');
  const canResume = typeof isTaskResumable === 'function'
    ? isTaskResumable(t)
    : (['paused', 'waiting', 'blocked'].includes(t.status) && !(t.status === 'waiting' && (t.reason === 'plan_confirm' || t.reason === 'agent_question')));
  const verifyReceipt = detail?.release?.state === 'checking' && exc;

  const hasDelivery = t.status === 'done' && Boolean(detail?.delivery);
  const stepMessages = (detail?.steps || []).map(s => {
    const stepEng = s.agent || eng;
    const stepAlias = activeOfficeLayout().profiles?.[stepEng]?.alias || names[stepEng] || stepEng;
    const phaseName = steps[s.stage] || `阶段 ${s.stage + 1}`;
    const isPassStage = hasDelivery && s.stage === steps.length - 1;
    if (isPassStage) return '';
    return `<article class="theater-msg is-agent">
      <div class="theater-msg-head">
        <span class="theater-avatar">${esc(stepAlias.slice(0, 1).toUpperCase())}</span>
        <strong>${esc(stepAlias)}</strong>
        <span class="chip">${esc(phaseName)}</span>
        <span class="hint theater-time">${time(s.created)}</span>
      </div>
      <div class="theater-msg-body reading">${renderOfficeRichText(t.flow, s.output)}</div>
    </article>`;
  }).filter(Boolean).join('');

  const deliveryCard = hasDelivery
    ? `<article class="theater-msg is-delivery">
        <div class="theater-msg-head">
          <span class="theater-avatar is-ok">✓</span>
          <strong>最终交付产物</strong>
          <span class="chip">${esc(detail.release?.destination || '本工作台')}</span>
          <span class="hint theater-time">${time(detail.delivery.created)}</span>
        </div>
        <div class="theater-msg-body reading">${renderOfficeRichText(t.flow, detail.delivery.body)}</div>
        <details class="theater-hash"><summary>SHA-256 交付校验码</summary><code class="hash">${esc(detail.delivery.hash)}</code></details>
      </article>`
    : '';

  const isPaused = t.status === 'paused';
  const pausedMsg = isPaused ? resolvePausedMessage(t, null) : null;
  const issueCard = isPaused && !hasDelivery
    ? `<article class="theater-msg is-agent is-paused">
        <div class="theater-msg-head">
          <span class="theater-avatar is-paused">‖</span>
          <strong>${pausedMsg.isCancelled ? '已取消执行' : '已暂停执行'}</strong>
          <span class="hint theater-time">${time(t.updated)}</span>
        </div>
        <div class="theater-msg-body reading">${pausedMsg.isRich ? renderOfficeRichText('brief', pausedMsg.text) : `<p>${esc(pausedMsg.text)}</p>`}</div>
      </article>`
    : (verdict && !hasDelivery
      ? `<article class="theater-msg ${exc ? 'is-warn' : 'is-agent'}">
          <div class="theater-msg-head">
            <span class="theater-avatar ${exc ? 'is-warn' : ''}">${exc ? '!' : '●'}</span>
            <strong>${exc ? '需要你决策 · 验收未通过或执行停靠' : '最新阶段进展说明'}</strong>
            <span class="hint theater-time">${time(t.updated)}</span>
          </div>
          <div class="theater-msg-body reading">${renderOfficeRichText('brief', verdict)}</div>
        </article>`
      : '');

  const workingCard = !hasDelivery && !verdict && !isPaused
    ? `<article class="theater-msg is-live">
        <div class="theater-msg-head">
          <span class="theater-avatar">${esc(profAlias.slice(0, 1).toUpperCase())}</span>
          <strong>${esc(profAlias)}</strong>
          <span class="chip">第 ${Math.min(doneCount + 1, total)}/${total} 阶段 · ${esc(currentStep)}</span>
          <span class="hint theater-time">更新于 ${time(t.updated)}</span>
        </div>
        <div class="theater-msg-body">
          <p>${t.status === 'running' ? '正在执行本阶段分析与产出…' : '已排入调度队列，工作线程领取后立即推进。'}</p>
          ${detail?.events?.[0] ? `<p class="hint">最新轨迹：${time(detail.events[0].created)} · ${esc(detail.events[0].body || detail.events[0].kind)}</p>` : ''}
        </div>
      </article>`
    : '';

  const eventsHtml = detail?.events?.length
    ? `<details class="theater-trace"><summary>执行轨迹与系统事件 (${detail.events.length})</summary><div class="theater-trace-list">${detail.events.map(e =>
        `<div class="theater-trace-row"><span class="chip">${esc(e.kind)}</span><span>${esc((e.body || '').slice(0, 220))}</span><small class="hint">${time(e.created)}</small></div>`
      ).join('')}</div></details>`
    : '';

  const tTab = hasDelivery ? (officeState.theaterTab || 'result') : 'process';
  const isQuick = isQuickTaskDelivery(t, steps);
  const digest = hasDelivery ? extractResultDigest(detail.delivery.body) : null;
  const reviewStep = (hasDelivery && !isQuick && steps.length > 1) ? (detail.steps || []).find(s => s.stage === steps.length - 1) : null;

  const streamBody = hasDelivery && tTab === 'result'
    ? (isQuick
      ? `<div class="theater-stream-inner">
        <article class="theater-msg is-delivery">
          <div class="theater-msg-body reading">${renderOfficeRichText(t.flow, detail.delivery.body)}</div>
        </article>
        <div class="cf-trace-line">${esc(profAlias)} · ${time(detail.delivery.created)}</div>
      </div>`
      : `<div class="theater-stream-inner">
        <article class="theater-msg is-delivery">
          <div class="theater-msg-body reading">${renderOfficeRichText(t.flow, detail.delivery.body)}</div>
        </article>
        <details class="theater-audit-box"><summary>✓ 验收通过依据与 SHA-256 校验码</summary>
          ${reviewStep ? `<div class="reading">${renderOfficeRichText('brief', reviewStep.output)}</div>` : ''}
          <div class="theater-hash"><code class="hash">SHA-256: ${esc(detail.delivery.hash)}</code></div>
        </details>
        <div class="cf-trace-line">${esc(profAlias)} · ${esc(detail.release?.destination || '本工作台')} · ${time(detail.delivery.created)}</div>
      </div>`)
    : `<div class="theater-stream-inner">
        <article class="theater-msg is-user">
          <div class="theater-msg-head"><strong>你的交办</strong>${t.exec_mode === 'sandbox' ? '<span class="chip">🔒 离线沙盒</span>' : ''}<span class="hint theater-time">${time(t.created || t.updated)}</span></div>
          ${renderOfficeAttachments(t.attachments)}
          <div class="theater-msg-body"><pre class="theater-raw">${esc(t.body || t.title)}</pre></div>
          <div class="theater-meta-chips">
            ${t.criteria ? `<span class="chip">验收：${esc(t.criteria)}</span>` : ''}
            <span class="chip">交付：${esc(detail?.release?.destination || '本工作台')}</span>
          </div>
        </article>
        ${issueCard}
        ${workingCard}
        ${stepMessages ? (hasDelivery ? stepMessages : `<details class="theater-trace"><summary>已完成阶段草稿（复核中，展开可预览） ›</summary><div class="cf-trace-body">${stepMessages}</div></details>`) : ''}
        ${eventsHtml}
      </div>`;

  return `<div class="office-theater-backdrop" role="presentation">
    <section class="office-theater" role="dialog" aria-modal="true" aria-label="任务输出与对话详情">
      <header class="theater-head">
        <div class="theater-head-main">
          <div class="marks">${org(t.line)} ${pill(statuses[t.status] || t.status, t.status === 'done' ? 'ok' : exc || !engOk ? 'warn' : (t.status === 'paused' ? 'muted' : 'run'))} <span class="hint">承接引擎：${esc(profAlias)} · ${esc(flows[t.flow] || t.flow)}</span></div>
          <h2>${esc(t.current_title || t.title)}</h2>
        </div>
        <div class="actions theater-head-actions">
          ${hasDelivery ? button('复制正文', 'copy', t.id, 'btn-sm') : ''}
          ${button('全屏任务页', 'task', t.id, 'btn-sm')}
          <button type="button" class="btn-ghost btn-sm" data-office-theater="close" aria-label="关闭大屏输出">× 关闭</button>
        </div>
      </header>
      ${hasDelivery
        ? `<div class="theater-tabs">
            <button type="button" class="theater-tab ${tTab === 'result' ? 'active' : ''}" data-office-ttab="result">📄 交付结果</button>
            <button type="button" class="theater-tab ${tTab === 'trace' ? 'active' : ''}" data-office-ttab="trace">🔍 执行与验收过程 (${(detail.steps || []).length} 阶段 · ${(detail.events || []).length} 事件)</button>
          </div>`
        : `<div class="theater-stages">${officeStagesHtml(steps, t)}</div>`}
      <div class="theater-stream">${streamBody}</div>
      <footer class="theater-composer">
        ${t.status === 'done'
          ? `<div class="theater-foot-bar">
              <div class="actions">${button('复制正文', 'copy', t.id, 'primary')}${button('下载 .md', 'officetaskaction', 'download:' + t.id)}${button('记录使用反馈', 'officetaskaction', 'feedback:' + t.id)}${button('设定时任务', 'schedfromsession', 'task:' + t.id)}</div>
              <button type="button" class="btn-ghost" data-office-theater="close">返回办公室</button>
            </div>`
          : `<form id="officeComposerForm" class="theater-composer-form" data-task-id="${esc(t.id)}" data-task-line="${esc(t.line)}">
              ${typeof renderComposerAttStrip === 'function' ? renderComposerAttStrip('supplement', { taskId: t.id }) : ''}
              <div class="kb-mention-wrap">
                <div class="kb-mention-backdrop" aria-hidden="true"></div>
                <textarea id="officeComposerInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="${canResume ? officeUiText('补充说明后发送，或留空直接点发送 / 按 Enter 恢复执行…') : '直接补充参数、城市、背景材料或粘贴截图 (⌘V)…'}"></textarea>
              </div>
              <div class="theater-composer-bar">
                <div class="actions">
                  <input id="sessionSupplementFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT === 'string' ? CHAT_FILE_ACCEPT : 'image/*')}" multiple hidden>
                  <button type="button" class="composer-plus-btn" data-cmd="composerctx" data-key="supplement" title="${officeUiText('添加上下文（文件 / 目录 / @ / / / 浏览器）')}" aria-label="${officeUiText('添加上下文')}" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
                  ${canResume && verifyReceipt ? button('重新核对回执', 'officetaskaction', 'resume:' + t.id, 'btn-sm') : ''}
                  ${canPause ? button('暂停后续动作', 'officetaskaction', 'pause:' + t.id, 'btn-sm') : ''}
                </div>
                <button type="submit" class="primary">${canResume ? '恢复 / 发送 ↑' : '追加材料 ↑'}</button>
              </div>
            </form>`}
      </footer>
    </section>
  </div>`;
}

function renderCeoDesk(g, avail) {
  const layout = activeOfficeLayout();
  const ceoAlias = layout.ceo?.alias || 'CEO';
  const curTab = ['dispatch', 'channels', 'goals'].includes(officeState.ceoTab) ? officeState.ceoTab : 'dispatch';
  const targetLine = line || (typeof defaultFallbackLine === 'function' ? defaultFallbackLine() : 'personal');
  const sources = scoped(data?.sources || []);
  const kbs = scoped(data?.knowledge_sources || []);
  const goals = scoped(data?.goals || []);
  const writableDocs = kbs.filter(s => s.writable);
  const readonlyDocs = kbs.filter(s => !s.writable);
  const rMeta = typeof routingAutoSummary === 'function' ? routingAutoSummary() : { effective: false, summary: '', shortBadge: '' };
  const modelEntries = typeof enabledModelAgentEntries === 'function' ? enabledModelAgentEntries() : [];
  const engineOpts = [
    ['auto', rMeta.effective ? `自动调度 · ${rMeta.shortBadge}` : '自动调度 (推荐)'],
    ...ENGINE_PROFILES.filter(e => avail[e]).map(e => [e, layout.profiles?.[e]?.alias || names[e] || e]),
    ...modelEntries.map(p => [p.agent_id, `${p.label} · ${p.model}`]),
  ];
  const lineOpts = line ? [[line, lineName(line)]] : linePairs();
  const pendingRows = [
    ...g.blocked.map(t => ({
      kind: 'task',
      id: t.id,
      title: t.current_title || t.title,
      line: t.line,
      badge: '需处理',
      warn: true,
      sub: extractResultDigest(t.reason).headlineShort || '执行停靠，需你拍板处理',
      dispatchKey: '',
    })),
    ...g.candidates.map(c => ({
      kind: 'candidate',
      id: c.id,
      title: c.title,
      line: c.line,
      badge: '待拍板',
      warn: false,
      sub: (() => {
        const cl = issuePreview(linesOf(c));
        return cl[0]?.title ? `线索：${cl[0].title}` : stripMdInline((c.body || '').split('\n')[0]).slice(0, 72);
      })(),
      dispatchKey: data.weekly_packets?.some(p => p.candidate === c.id) ? '' : `${c.id}@${c.version}`,
    })),
  ].slice(0, 4);

  const recentDone = g.done.slice(0, 3);
  const firstAttention = g.blocked[0] || g.candidates[0] || g.active[0] || g.done[0];

  const enabledSources = sources.filter(s => s.enabled).length;
  const activeLineObj = data?.lines?.find(l => l.id === targetLine);
  const learnOn = Boolean(activeLineObj ? activeLineObj.learn : true);
  const nonWeeklyByLine = {};
  for (const c of g.candidates) {
    if (data?.weekly_packets?.some(p => p.candidate === c.id)) continue;
    (nonWeeklyByLine[c.line] = nonWeeklyByLine[c.line] || []).push(c);
  }
  const batchGroup = Object.values(nonWeeklyByLine).sort((a, b) => b.length - a.length)[0] || [];

  const tabsHtml = `<div class="ceo-tabs" role="tablist" aria-label="CEO 指挥台功能区">
    <button type="button" role="tab" class="ceo-tab ${curTab === 'dispatch' ? 'is-active' : ''}" aria-selected="${curTab === 'dispatch'}" data-cmd="ceotab" data-key="dispatch">👑 决策下发</button>
    <button type="button" role="tab" class="ceo-tab ${curTab === 'channels' ? 'is-active' : ''}" aria-selected="${curTab === 'channels'}" data-cmd="ceotab" data-key="channels">📡 信息通道 (${enabledSources + readonlyDocs.length})</button>
    <button type="button" role="tab" class="ceo-tab ${curTab === 'goals' ? 'is-active' : ''}" aria-selected="${curTab === 'goals'}" data-cmd="ceotab" data-key="goals">🎯 目标与共享 (${goals.length})</button>
  </div>`;

  let bodyHtml = '';
  if (curTab === 'dispatch') {
    bodyHtml = `
      <div class="ceo-kpi-strip">
        <button type="button" class="ceo-kpi ${g.candidates.length ? 'is-blue' : ''}" data-ceo-jump="candidate"><strong>${g.candidates.length}</strong><small>待拍板</small></button>
        <button type="button" class="ceo-kpi" data-ceo-jump="active"><strong>${g.active.length}</strong><small>推进中</small></button>
        <button type="button" class="ceo-kpi ${g.blocked.length ? 'is-warn' : ''}" data-ceo-jump="blocked"><strong>${g.blocked.length}</strong><small>需处理</small></button>
        <button type="button" class="ceo-kpi ${g.done.length ? 'is-ok' : ''}" data-ceo-jump="done"><strong>${g.done.length}</strong><small>已交付</small></button>
      </div>
      <div class="ceo-pipeline-strip">
        <button type="button" class="ceo-pipe-pill" data-cmd="ceotab" data-key="channels">来源 ${enabledSources} 启用</button>
        <button type="button" class="ceo-pipe-pill" data-cmd="learning">Autopilot 学习：${learnOn ? '开' : '关'}</button>
        ${batchGroup.length >= 2 ? `<button type="button" class="ceo-pipe-pill is-action" data-cmd="ceobatchconfirm" data-key="${esc(batchGroup[0].line)}">✓ 批量确认 (${batchGroup.length})</button>` : ''}
      </div>

      <form id="ceoDispatchForm" class="ceo-dispatch-box">
        <div class="ceo-sec-head"><strong>快速收集与下发</strong><small class="hint">Cmd/Ctrl+Enter 下发 · Agent 自动判定执行方式</small></div>
        <div class="kb-mention-wrap"><div class="kb-mention-backdrop" aria-hidden="true"></div><textarea id="ceoDispatchInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="输入需求、随想或待办，输入 / 选用模式或 Skill…"></textarea></div>
        <div class="ceo-dispatch-meta">
          ${richPicker({ id: 'ceoDispatchAgent', name: 'agent', title: '承接引擎', ariaLabel: '承接引擎', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', options: engineOpts.map(([v, lbl]) => ({ value: v, label: lbl, dot: v === 'auto' ? '' : 'ok', icon: v === 'auto' ? 'spark' : '', selected: v === 'auto' })) })}
          ${!line && lineOpts.length > 1 ? richPicker({ id: 'ceoDispatchLine', name: 'line', title: '所属组织线', ariaLabel: '所属组织线', layout: 'compact', extraClass: 'is-block select-pill-form ceo-dispatch-line', btnClass: 'ap-form-picker-btn', options: lineOpts.map(([v, lbl]) => ({ value: v, label: lbl, dot: orgDotClass(v), selected: v === targetLine })) }) : `<input type="hidden" name="line" value="${esc(targetLine)}">`}
        </div>
        <div class="ceo-dispatch-btns">
          <button type="submit" value="draft" class="btn-sm">暂存待确认</button>
          <button type="submit" value="run" class="primary btn-sm">确认并下发 →</button>
        </div>
      </form>

      ${pendingRows.length ? `<div>
        <div class="ceo-sec-head"><strong>收件箱与待决策 (${g.blocked.length + g.candidates.length})</strong>${firstAttention ? `<button type="button" class="textlink" data-office-next-alert="1">逐条过 →</button>` : ''}</div>
        <div class="ceo-inbox-list">${pendingRows.map(r => `<div class="ceo-inbox-item ${r.warn ? 'is-warn' : ''}">
          <div class="ceo-inbox-main">
            <div class="marks">${org(r.line)} ${pill(r.badge, r.warn ? 'warn' : 'muted')}</div>
            <strong>${esc(r.title)}</strong>
            ${r.sub ? `<p>${esc(r.sub)}</p>` : ''}
          </div>
          <div class="ceo-inbox-acts">
            <button type="button" class="btn-sm" data-office-select="${esc(r.kind)}:${esc(r.id)}">查看</button>
            ${r.dispatchKey ? button('下发 →', 'officedispatch', r.dispatchKey, 'btn-sm primary') : ''}
          </div>
        </div>`).join('')}</div>
      </div>` : ''}

      <div>
        <div class="ceo-sec-head"><strong>最新交付成果 (${g.done.length})</strong>${recentDone.length ? `<button type="button" class="textlink" data-cmd="summon" data-key="done">全部交付 →</button>` : ''}</div>
        ${recentDone.length ? `<div class="ceo-result-list">${recentDone.map(d => {
          const engId = resolveTaskEngine(d, avail);
          const engName = layout.profiles?.[engId]?.alias || names[engId] || engId;
          const headline = d.delivery_excerpt ? extractResultDigest(d.delivery_excerpt).headlineShort : '';
          return `<button type="button" class="ceo-result-card" data-office-select="done:${esc(d.id)}">
            <div class="ceo-result-top">${org(d.line)}<span>✓ ${esc(engName)} · ${time(d.delivered_at || d.updated)}</span></div>
            <strong>${esc(d.title)}</strong>
            <p class="ceo-result-snippet">${esc(headline || '点击查看完整交付结论与依据回执')}</p>
          </button>`;
        }).join('')}</div>` : '<p class="hint">尚无已交付结果，下发首项任务后结论会自动汇总到这里。</p>'}
      </div>`;
  } else if (curTab === 'channels') {
    const fAuth = officeState.feishuAuth;
    const fReady = Boolean(fAuth?.ready);
    const pendingOAuth = officeState.feishuPendingOAuth;
    const plan = officeState.ceoChannelPlan;
    const kindLabels = { im_source: 'IM 通道', doc_source: '只读文档', report_share: '共享汇报', goal: '专项', task_draft: '待确认任务' };
    bodyHtml = `
      <div class="ceo-auth-card">
        <div class="ceo-auth-head">
          <div>
            <strong>飞书个人隔离认证（推荐默认）</strong>
            <small>凭证只存本机 .runtime/（不入 Git、不跨人共享）</small>
          </div>
          ${pill(fAuth ? (fReady ? (fAuth.active_mode === 'user_oauth' ? '个人已扫码授权' : '自建应用已配置') : '待本人认证') : '检测中…', fReady ? 'ok' : 'warn')}
        </div>
        ${fAuth?.user_label || fAuth?.app_id_masked ? `<p class="hint">当前绑定：${esc([fAuth.user_label, fAuth.app_id_masked].filter(Boolean).join(' · '))}</p>` : ''}
        <div class="ceo-auth-acts">
          <button type="button" class="btn-sm primary" data-cmd="feishuoauthstart">${fAuth?.user_logged_in ? '重新扫码授权' : '个人飞书扫码授权'}</button>
          <button type="button" class="btn-sm" data-cmd="feishuapptoggle">${officeState.feishuAppOpen ? '收起凭证表单' : '自建应用凭证'}</button>
          <button type="button" class="btn-sm" data-cmd="feishutest"${officeState.feishuTestBusy ? ' disabled' : ''}>${officeState.feishuTestBusy ? '测试中…' : '测试连接'}</button>
        </div>
        ${(officeState.feishuTestBusy || officeState.feishuFeedback) ? (() => {
          const fb = officeState.feishuFeedback;
          const tone = officeState.feishuTestBusy ? 'is-busy' : (fb?.ok ? 'is-ok' : 'is-err');
          const msg = officeState.feishuTestBusy ? '正在校验飞书连通性…' : (fb?.message || '');
          const ts = !officeState.feishuTestBusy && fb?.at ? new Date(fb.at).toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
          return `<div class="ceo-auth-feedback ${tone}" role="status" aria-live="polite"><span class="ceo-auth-dot" aria-hidden="true"></span><span class="ceo-auth-fb-msg">${esc(msg)}</span>${ts ? `<span class="ceo-auth-fb-time">${esc(ts)}</span>` : ''}</div>`;
        })() : ''}
        ${pendingOAuth ? `<div class="ceo-qr-box">
          <canvas id="ceoFeishuQrCanvas" class="qr-canvas" width="144" height="144" aria-label="飞书个人授权二维码"></canvas>
          <div class="ceo-qr-meta">
            <strong>请用本人飞书扫码或打开链接授权</strong>
            <a href="${esc(pendingOAuth.verification_url)}" target="_blank" rel="noopener noreferrer">${esc(pendingOAuth.verification_url)}</a>
            ${pendingOAuth.user_code ? `<small>验证码：<code>${esc(pendingOAuth.user_code)}</code></small>` : ''}
            <button type="button" class="btn-sm primary" data-cmd="feishuoauthcomplete">✓ 我已扫码授权，完成绑定</button>
          </div>
        </div>` : ''}
        ${officeState.feishuAppOpen ? `<form id="ceoFeishuAppForm" class="ceo-app-form">
          <label>App ID（cli_ 开头）<input id="ceoFeishuAppId" name="app_id" type="text" placeholder="cli_xxxxxxxxxx" required></label>
          <label>App Secret<input id="ceoFeishuAppSecret" name="app_secret" type="password" placeholder="粘贴自建应用 Secret（仅本机 0600 保存）" required></label>
          <label class="ceo-check-line"><input type="checkbox" name="verify" checked> 保存前在线校验飞书开放平台连通性</label>
          <div class="ceo-dispatch-btns">
            ${fAuth?.app_configured ? '<button type="button" class="btn-sm subtle" data-cmd="feishuclearapp">清除凭证</button>' : ''}
            <button type="submit" class="btn-sm primary">保存应用凭证</button>
          </div>
        </form>` : ''}
      </div>

      <form id="ceoAgenticChannelForm" class="ceo-agentic-box">
        <div class="ceo-sec-head"><strong>✨ Agentic 对话配通道</strong><small class="hint">先解析确认卡，由你点击才生效</small></div>
        <textarea id="ceoAgenticChannelInput" name="message" rows="3" placeholder="例：把研发群 oc_xxx 飞书消息接进来，追踪腾讯文档 https://docs.qq.com/... ，共享汇报写入 team-sync.md ，新建目标：…">${esc(officeState.ceoChannelDraft || '')}</textarea>
        <div class="ceo-prompt-chips">
          <button type="button" class="ceo-pipe-pill" data-ceo-prompt="把研发群 oc_demo99 飞书消息接进来">＋ 飞书群消息</button>
          <button type="button" class="ceo-pipe-pill" data-ceo-prompt="追踪腾讯文档 https://docs.qq.com/doc/Ddemo123 作为只读参考">＋ 腾讯文档</button>
          <button type="button" class="ceo-pipe-pill" data-ceo-prompt="团队共享汇报上下文写入 team-sync.md">＋ 本地共享汇报</button>
        </div>
        <input type="hidden" name="line" value="${esc(targetLine)}">
        <div class="ceo-dispatch-btns">
          <button type="submit" class="primary btn-sm">✨ 解析生成配置卡</button>
        </div>
      </form>

      ${plan ? `<form id="ceoChannelPlanForm" class="ceo-plan-card">
        <div class="ceo-sec-head"><strong>待确认通道方案 (${(plan.actions || []).length})</strong><button type="button" class="textlink" data-cmd="ceoplanreset">清空</button></div>
        <p class="hint">${esc(plan.reply || '')}</p>
        ${(plan.auth_notices || []).map(n => `<div class="ceo-plan-warn">${esc(n)}</div>`).join('')}
        <div class="ceo-plan-items">${(plan.actions || []).map((act, idx) => `<label class="ceo-plan-item">
          <input type="checkbox" name="pick" value="${idx}" checked>
          <div class="ceo-plan-main">
            <div class="marks"><span class="chip">${esc(kindLabels[act.kind] || act.kind)}</span>${org(act.line || targetLine)}</div>
            <strong>${esc(act.summary || act.name || act.title || '')}</strong>
            ${act.locator || act.scope || act.metric ? `<small>${esc(act.locator || act.scope || act.metric)}</small>` : ''}
            ${act.risk_note ? `<small class="ceo-risk-text">${esc(act.risk_note)}</small>` : ''}
          </div>
        </label>`).join('')}</div>
        <div class="ceo-dispatch-btns">
          <button type="button" class="primary btn-sm" data-cmd="ceoplanapply">✓ 确认并生效</button>
        </div>
      </form>` : ''}

      <div>
        <div class="ceo-sec-head"><strong>已接 IM 与参考文档 (${sources.length + readonlyDocs.length})</strong>${button('＋ 手动来源', 'source', '', 'textlink')}</div>
        ${sources.length + readonlyDocs.length ? `<div class="ceo-ch-list">${sources.map(s => `<div class="ceo-ch-row">
          <div><div class="marks">${org(s.line)}<span class="chip">${esc(sourceNames[s.kind] || s.kind)}</span><span class="chip">${s.enabled ? esc(s.health || '已启用') : '已停用'}</span></div><strong>${esc(s.name)}</strong><small>${esc(s.scope)}</small></div>
          ${button(s.enabled ? '停用' : '启用', 'toggle', s.id, 'btn-sm')}
        </div>`).join('')}${readonlyDocs.map(d => `<div class="ceo-ch-row">
          <div><div class="marks">${org(d.line)}<span class="chip">${esc(kbProviders[d.provider] || d.provider)}</span><span class="chip">${esc(d.health || '只读')}</span></div><strong>${esc(d.name)}</strong><small>${esc(d.locator)}</small></div>
          ${d.enabled ? button('同步', 'kbrefresh', d.id, 'btn-sm') : ''}
        </div>`).join('')}</div>` : '<p class="hint">暂无接入，可在上方对话一键配置飞书、钉钉、腾讯文档或任意公网网址。</p>'}
      </div>`;
  } else {
    bodyHtml = `
      <form id="ceoGoalForm" class="ceo-dispatch-box">
        <div class="ceo-sec-head"><strong>🎯 发起专项</strong></div>
        <input id="ceoGoalTitle" name="title" type="text" maxlength="180" placeholder="输入需持续跟进与验收的专项（例：月底前完成 v0.3 联调与发版验收）" required>
        <input id="ceoGoalMetric" name="metric" type="text" maxlength="400" placeholder="验收衡量标准（留空默认同标题）">
        <input type="hidden" name="line" value="${esc(targetLine)}">
        <div class="ceo-dispatch-btns">
          <button type="submit" class="primary btn-sm">＋ 发起专项</button>
          <button type="button" class="btn-sm" data-cmd="goal">✨ AI 生成立项卡</button>
        </div>
      </form>

      <div>
        <div class="ceo-sec-head"><strong>当前专项 (${goals.length})</strong></div>
        ${goals.length ? `<div class="ceo-goal-list">${goals.map(gl => {
          const gTasks = data.tasks.filter(t => t.goal === gl.id);
          const doneN = gTasks.filter(t => t.status === 'done').length;
          const stLabel = { active: '推进中', blocked: '待拍板', review: '待终验', paused: '已暂停', done: '已达成', archived: '已归档' }[gl.status] || '推进中';
          return `<div class="ceo-goal-item">
            <div class="marks">${org(gl.line)}<span class="chip">${esc(stLabel)}</span><span class="chip">${doneN}/${gTasks.length} 已交付</span></div>
            <strong>${esc(gl.title)}</strong>
            <small>${esc(gl.summary || gl.metric)}</small>
            <div class="ceo-ch-acts">${button('专项详情', 'goaldetail', gl.id, 'btn-sm')}${button('拆解为候选', 'ceogoalplan', gl.id, 'btn-sm')}</div>
          </div>`;
        }).join('')}</div>` : '<p class="hint">尚无专项，可在上方直接发起或通过「信息通道」对话生成。</p>'}
      </div>

      <div>
        <div class="ceo-sec-head"><strong>📤 团队共享汇报出口 (${writableDocs.length})</strong>${button('＋ 添加共享文档', 'kbadd', '', 'textlink')}</div>
        ${writableDocs.length ? `<div class="ceo-share-list">${writableDocs.map(w => `<div class="ceo-ch-row">
          <div>
            <div class="marks">${org(w.line)}<span class="chip">${esc(kbProviders[w.provider] || w.provider)}</span><span class="chip">可回写上下文</span></div>
            <strong>${esc(w.name)}</strong>
            <small>${esc(w.locator)} · ${esc(w.health || '就绪')}${w.pending ? ` · 待写 ${w.pending}` : ''}</small>
          </div>
          <div class="ceo-ch-acts">
            ${w.enabled ? button('同步', 'kbrefresh', w.id, 'btn-sm') : ''}
            ${button('关回写', 'kbwritable', w.id, 'btn-sm subtle')}
          </div>
        </div>`).join('')}</div>` : `<div class="ceo-empty-box"><p class="hint">尚无开启回写的团队共享汇报出口（本地 Markdown 或飞书云文档）。</p><button type="button" class="btn-sm" data-cmd="ceotab" data-key="channels">✨ 去对话配置共享出口</button></div>`}
      </div>`;
  }

  return `<aside class="office-drawer" aria-label="CEO 办公室指挥台">
    <div class="office-drawer-head">
      <div><strong>👑 ${esc(ceoAlias)} 办公室 · 北翼中枢</strong><small class="hint">情报通道接入、任务拍板下发与团队共享出口</small></div>
      ${isFloatInspector() ? '<button type="button" class="btn-ghost btn-sm" data-office-clear="1" aria-label="收起侧栏">×</button>' : ''}
    </div>
    ${tabsHtml}
    <div class="office-drawer-body">${bodyHtml}</div>
    <div class="office-drawer-foot">
      ${button('＋ 完整交办单', 'new', '', 'btn-sm')}
      ${button('🎨 装修与定制 CEO', 'diydesk', 'ceo', 'btn-sm')}
    </div>
  </aside>`;
}

function summarizeTaskTriage(rawReason, rawDraft = '') {
  const src = String(rawReason || rawDraft || '').trim();
  if (!src) return { headline: '', detail: '', hasMore: false };
  const bodyPart = src.split(/\n#{1,4}\s*独立核验依据|\n\*{0,2}独立核验依据/i)[0] || src;
  const lines = bodyPart
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/https?:\/\/\S+/g, '')
    .split(/\r?\n/)
    .map(s => s.replace(/^[#>*\-\d.\s]+/, '').trim())
    .filter(s => s && !/^本机\s*date|^PID\b|^HTTP\b|^Chrome\//i.test(s));
  const firstRaw = (lines[0] || '').replace(/^验收结论[：:]\s*/, '').trim();
  const headline = firstRaw.length > 72 ? firstRaw.slice(0, 71) + '…' : firstRaw;
  const rest = lines.slice(1).join(' ').replace(/\s+/g, ' ').trim();
  const detail = rest.length > 110 ? rest.slice(0, 109) + '…' : rest;
  const hasMore = src.length > 130 || bodyPart.length < src.length || lines.length > 2;
  return { headline, detail, hasMore };
}

function renderOfficeInspector(g, avail) {
  if (officeState.diyMode) return renderDiyDesigner();

  const sel = officeState.selected;
  if (!sel || sel.kind === 'ceo') {
    return renderCeoDesk(g, avail);
  }

  if (sel.kind === 'rack') {
    return `<aside class="office-drawer" aria-label="机柜遥测">
      <div class="office-drawer-head">
        <div><strong>工作室连接与机柜状态</strong><small class="hint">来自本机真实检测，未接入项不伪造在线</small></div>
        <button type="button" class="btn-ghost btn-sm" data-office-clear="1">×</button>
      </div>
      <div class="office-drawer-body">
        <div class="block-lite"><strong>对话 Core</strong><div class="set-rows">${agentCorePanel()}</div></div>
        <div class="block-lite"><strong>后台阶段执行引擎</strong><div class="set-rows">${engineRows().map(settingRow).join('')}</div></div>
      </div>
      <div class="office-drawer-foot">${button('前往接入与设置', 'page', 'settings', 'primary')}</div>
    </aside>`;
  }

  if (sel.kind === 'station') {
    const layout = activeOfficeLayout();
    const stList = layout.stations || [];
    const st = stList.find(s => s.id === sel.id) || { id: sel.id, label: '空工位' };
    const slotIdx = stList.findIndex(s => s.id === st.id);
    const rMeta = typeof routingAutoSummary === 'function' ? routingAutoSummary() : { effective: false, summary: '', shortBadge: '' };
    const modelEntries = typeof enabledModelAgentEntries === 'function' ? enabledModelAgentEntries() : [];
    const engineOpts = [
      ['auto', rMeta.effective ? `自动调度 · ${rMeta.shortBadge}` : '自动调度'],
      ...ENGINE_PROFILES.filter(e => avail[e]).map(e => [e, layout.profiles?.[e]?.alias || names[e] || e]),
      ...modelEntries.map(p => [p.agent_id, `${p.label} · ${p.model}`]),
    ];
    return `<aside class="office-drawer" aria-label="空工位快速派工">
      <div class="office-drawer-head">
        <div><div class="marks">${pill('空工位可用', 'ok')}</div><h3>${esc(st.label)} · 快速派工</h3><small class="hint">同一引擎可同时承接多个并行任务，派工后员工立即就座</small></div>
        <button type="button" class="btn-ghost btn-sm" data-office-clear="1">×</button>
      </div>
      <div class="office-drawer-body">
        <form id="stationQuickForm" class="station-quick-form ceo-dispatch-box" data-station-id="${esc(st.id)}" data-slot-idx="${slotIdx}">
          <div class="ceo-sec-head"><strong>在此工位直接派活</strong><small class="hint">确认即入席</small></div>
          <div class="kb-mention-wrap"><div class="kb-mention-backdrop" aria-hidden="true"></div><textarea id="stationQuickInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="输入想交办的任务或 / 选用模式与 Skill，确认后员工直接坐上「${esc(st.label)}」…"></textarea></div>
          <div class="ceo-dispatch-meta">
            ${richPicker({ id: 'stationQuickAgent', name: 'agent', title: '承接引擎', ariaLabel: '承接引擎', layout: 'compact', extraClass: 'is-block select-pill-form', btnClass: 'ap-form-picker-btn', options: engineOpts.map(([v, lbl]) => ({ value: v, label: lbl, dot: v === 'auto' ? '' : 'ok', icon: v === 'auto' ? 'spark' : '', selected: v === 'auto' })) })}
          </div>
          <div class="ceo-dispatch-btns">
            <button type="button" class="btn-sm" data-cmd="officeassign" data-key="auto">完整表单…</button>
            <button type="submit" class="primary btn-sm">确认并派到此工位 →</button>
          </div>
        </form>
        <div class="block-lite"><strong>或点选员工直接带完整参数指派</strong>
          <div class="office-quick-grid">
            <button type="button" class="office-quick-btn primary" data-cmd="officeassign" data-key="auto"><div><strong>自动调度 (Auto)</strong><small>${esc(rMeta.effective ? rMeta.summary : '按本线学习记录挑选最优可用引擎')}</small></div><span>指派 →</span></button>
            ${ENGINE_PROFILES.filter(eng => eng !== 'deepseek' || avail.deepseek).map(eng => {
              const ready = avail[eng];
              const prof = profileForEngine(layout, eng);
              return ready
                ? `<button type="button" class="office-quick-btn" data-cmd="officeassign" data-key="${eng}"><div><strong>${esc(prof.alias)}</strong><small>${esc(OFFICE_AGENT_ROLES[eng] || '')}</small></div><span>派活 →</span></button>`
                : `<div class="office-quick-btn is-off"><div><strong>${esc(prof.alias)}</strong><small>${eng === 'grokbot' ? '未配置 APLIOT_GROKBOT_ADAPTER / APLIOT_GROK_ROUTINES' : '需在「接入与设置」手动启用或安装此 Agent'}</small></div>${statusChip('off', '未启用')}</div>`;
            }).join('')}
          </div>
        </div>
      </div>
      <div class="office-drawer-foot">
        ${button('前往接入与设置', 'page', 'settings', 'btn-ghost')}
        ${button('🎨 管理工位数量', 'diystation', esc(st.id))}
      </div>
    </aside>`;
  }

  if (sel.kind === 'candidate' || sel.kind === 'candidates') {
    const c = data.candidates.find(x => x.id === sel.id);
    if (!c) {
      officeState.selected = null;
      return renderOfficeInspector(g, avail);
    }
    const packet = data.weekly_packets?.find(p => p.candidate === c.id);
    const old = previousMaterial.get(c.id);
    const clues = packet ? issuePreview(linesOf(c)).slice(0, 3) : [];
    const targetAgent = c.flow === 'archive' ? '本机逐字校验' : `${names[c.agent] || c.agent} 执行 · ${names[c.reviewer] || c.reviewer} 验收`;
    return `<aside class="office-drawer" aria-label="待确认详情">
      <div class="office-drawer-head">
        <div><div class="marks">${org(c.line)} ${pill('待我确认', 'muted')}</div><h3>${esc(c.title)}</h3></div>
        <button type="button" class="btn-ghost btn-sm" data-office-clear="1">×</button>
      </div>
      <div class="office-drawer-body">
        ${packet
          ? `<p class="hint">${time(packet.start)} 至 ${time(packet.cutoff)} · 已收集 ${packet.included} 条正文（跳过 ${packet.skipped} 条图片/卡片）</p>
             <div class="block-lite"><strong>值得核对的问题线索 (${clues.length})</strong>
               ${clues.length ? `<ul class="office-clue-ul">${clues.map(cl => `<li><strong>${esc(cl.title)}</strong><p>${esc(cl.sentence.slice(0, 90))}</p></li>`).join('')}</ul>` : '<p class="hint">暂未识别到具体报错线索，请查看完整群消息。</p>'}
             </div>`
          : `<div class="block-lite"><strong>本次材料</strong>${renderOfficeAttachments(c.attachments)}<pre class="office-pre">${esc(c.body)}</pre></div>`}
        ${contract('流程与分工', (flows[c.flow] || c.flow) + ' · ' + targetAgent)}
        ${contract('验收条件', c.criteria)}
        ${old ? `<div class="warn-box"><strong>材料已更新</strong><p class="hint">版本已变更为 v${c.version}，请先点击查看最新材料。</p></div>` : ''}
      </div>
      <div class="office-drawer-foot">
        ${button(packet ? '查看本周群消息' : '查看全部材料', 'materials', c.id)}
        ${!packet ? button('编辑', 'edit', c.id) : ''}
        ${button('忽略', 'ignore', c.id, 'subtle')}
        ${button(packet ? '确认生成周报' : '确认并派工 →', 'officedispatch', c.id + '@' + c.version, 'primary')}
      </div>
    </aside>`;
  }

  const live = data.tasks.find(x => x.id === sel.id);
  if (!live) {
    officeState.selected = null;
    officeState.theaterOpen = false;
    return renderOfficeInspector(g, avail);
  }
  const rawDetail = officeState.taskDetail?.id === live.id ? officeState.taskDetail : null;
  const detailFresh = Boolean(rawDetail && (typeof isTaskDetailStale === 'function' ? !isTaskDetailStale(rawDetail, live) : rawDetail.revision === live.revision));
  if (!detailFresh) fetchOfficeTaskDetail(live.id);
  const detail = rawDetail;
  const t = typeof mergeTaskWithDetail === 'function' ? mergeTaskWithDetail(detail, live) : (detail ? { ...detail, ...live } : live);
  const { steps, total, doneCount, currentStep } = stageProgressParts(t);
  const exc = t.status === 'blocked';
  const eng = resolveTaskEngine(t, avail);
  const engOk = avail[eng];
  const profAlias = activeOfficeLayout().profiles?.[eng]?.alias || names[eng] || eng;
  const verdict = latestIssueText(t, detail);
  const latestDraft = detail?.steps?.length && t.status !== 'done' ? detail.steps[detail.steps.length - 1] : null;
  const isResumable = ['paused', 'waiting', 'blocked'].includes(t.status);
  const verifyReceipt = t.release?.state === 'checking' && exc;

  if (t.status === 'done' && detail?.delivery) {
    const isQuick = isQuickTaskDelivery(t, steps);
    const rTab = officeState.resultTab || 'summary';
    const digest = extractResultDigest(detail.delivery.body);
    const reviewStep = (!isQuick && steps.length > 1) ? (detail.steps || []).find(s => s.stage === steps.length - 1) : null;
    let bodyHtml = '';
    if (rTab === 'summary' || rTab === 'full') {
      bodyHtml = `<div class="office-drawer-doc reading">${renderOfficeRichText(t.flow, detail.delivery.body)}</div>`;
    } else {
      bodyHtml = `${t.criteria ? `<div class="block-lite"><strong>验收条件</strong><p class="hint">${esc(t.criteria)}</p></div>` : ''}
      ${reviewStep ? `<div class="block-lite"><strong>验收意见 (${esc(names[reviewStep.agent] || reviewStep.agent)})</strong><div class="office-drawer-doc reading">${renderOfficeRichText('brief', reviewStep.output)}</div></div>` : ''}
      <div class="block-lite"><strong>执行留痕与步骤</strong>${auditDetails(detail)}</div>
      <details><summary>SHA-256 交付校验码</summary><code class="hash">${esc(detail.delivery.hash)}</code></details>`;
    }

    return `<aside class="office-drawer" aria-label="交付结果">
      <div class="office-drawer-head">
        <div><div class="marks">${org(t.line)} ${pill(t.acked_at ? '已交付' : '新交付', 'ok')} ${t.exec_mode === 'sandbox' ? '<span class="chip">🔒 沙盒</span>' : ''}</div><h3>${esc(t.current_title || t.title)}</h3><small class="hint">${esc(profAlias)} · ${esc(detail.release?.destination || '本工作台')} · ${time(detail.delivery.created)}</small></div>
        <div class="office-head-btns">
          <button type="button" class="btn-ghost btn-sm" data-cmd="session" data-key="task:${esc(t.id)}" title="全宽会话窗口打开">💬</button>
          <button type="button" class="btn-ghost btn-sm" data-office-theater="open" title="大屏阅读完整报告">⤢ 展开</button>
          <button type="button" class="btn-ghost btn-sm" data-office-clear="1" aria-label="返回 CEO 办公室">×</button>
        </div>
      </div>
      <div class="office-drawer-body">
        <div class="office-done-strip"><span>✓ 已交付 · 可在会话继续追问</span><span>${steps.map(s => esc(s) + ' ✓').join(' → ')}</span></div>
        ${renderOfficeAttachments(t.attachments)}
        <div class="office-rtabs">
          <button type="button" class="${rTab === 'summary' ? 'active' : ''}" data-office-rtab="summary">结果摘要</button>
          <button type="button" class="${rTab === 'full' ? 'active' : ''}" data-office-rtab="full">完整正文</button>
          <button type="button" class="${rTab === 'audit' ? 'active' : ''}" data-office-rtab="audit">依据与回执</button>
        </div>
        ${bodyHtml}
      </div>
      <div class="office-drawer-foot">
        <div class="office-drawer-primary">
          <button type="button" class="primary icon-label-btn" data-cmd="session" data-key="task:${esc(t.id)}">${ICONS.chat}<span>会话窗口</span></button>
          ${t.acked_at ? '' : `<button type="button" class="icon-label-btn" data-cmd="acktask" data-key="${esc(t.id)}" data-tip="标为已读并消未读提醒">${ICONS.check}<span>已读</span></button>`}
          <button type="button" data-office-theater="open">⤢ 弹窗</button>
          ${button('复制', 'copy', t.id)}
          ${button('下载', 'officetaskaction', 'download:' + t.id)}
          ${button('反馈', 'officetaskaction', 'feedback:' + t.id)}
        </div>
      </div>
    </aside>`;
  }

  const inspTakeover = detectBrowserTakeover(t, t.reason || latestDraft?.output || '', eng);
  const triage = summarizeTaskTriage(verdict || t.reason, latestDraft?.output || '');
  const stepperHtml = `<div class="drawer-stepper" aria-label="阶段进度">${steps.map((stName, idx) => {
    const doneSt = idx < t.stage || t.status === 'done';
    const curSt = !doneSt && idx === t.stage;
    const cls = doneSt ? 'is-done' : curSt ? (exc ? 'is-warn' : 'is-cur') : '';
    const icon = doneSt ? '✓' : `${idx + 1}`;
    return `${idx > 0 ? '<span class="drawer-step-sep">→</span>' : ''}<span class="drawer-step ${cls}">${icon} ${esc(stName)}</span>`;
  }).join('')}</div>`;
  const draftSummary = latestDraft ? summarizeTaskTriage(latestDraft.output).headline : '';
  const heroActsHtml = inspTakeover
    ? `<div class="drawer-hero-acts">
        <button type="button" class="btn-sm primary" data-cmd="takeoverlive" data-key="${esc(inspTakeover.slot)}:${esc(t.id)}">${ICONS.laptop}<span>立即实时接管</span></button>
        <button type="button" class="btn-sm" data-cmd="takeovervisible" data-key="${esc(inspTakeover.slot)}:${esc(t.id)}">${ICONS.external}<span>弹出桌面窗口</span></button>
        <button type="button" class="btn-sm" data-cmd="takeoverresume" data-key="${esc(t.id)}">${ICONS.play}<span>我已完成，继续执行</span></button>
      </div>`
    : (isResumable
        ? `<div class="drawer-hero-acts">${button(verifyReceipt ? '重新核对回执' : '恢复执行', 'officetaskaction', 'resume:' + t.id, 'btn-sm primary')}${button('补充材料', 'officetaskaction', 'material:' + t.id, 'btn-sm')}</div>`
        : '');
  const isPausedTask = t.status === 'paused';
  const pausedInfo = isPausedTask ? resolvePausedMessage(t, null) : null;
  const heroTitle = isPausedTask
    ? pausedInfo.text.replace(/。$/, '')
    : (verdict
      ? (triage.headline || '需要你核对后决定下一步')
      : `正在第 ${Math.min(doneCount + 1, total)}/${total} 阶段 · ${currentStep}`);
  const heroDesc = isPausedTask
    ? `最近更新 ${time(t.updated)} · 可点击「恢复执行」或补充新指令继续`
    : (verdict
      ? (inspTakeover
          ? `在专属槽位 ${inspTakeover.label} 完成验证/登录后，点下方「我已完成，继续执行」自动交回。`
          : triage.detail)
      : `最近更新 ${time(t.updated)}${detail?.events?.[0] ? ' · ' + (detail.events[0].body || detail.events[0].kind).slice(0, 72) : ''}`);

  return `<aside class="office-drawer" aria-label="任务执行细节">
    <div class="office-drawer-head">
      <div><div class="marks">${org(t.line)} ${pill(statuses[t.status] || t.status, t.status === 'done' ? 'ok' : exc || !engOk ? 'warn' : (isPausedTask ? 'muted' : 'run'))} ${t.exec_mode === 'sandbox' ? '<span class="chip">🔒 离线沙盒</span>' : ''}</div><h3>${esc(t.current_title || t.title)}</h3><small class="hint">承接引擎：${esc(profAlias)} · ${esc(flows[t.flow] || t.flow)}</small></div>
      <div class="office-head-btns">
        <button type="button" class="btn-ghost btn-sm" data-cmd="session" data-key="task:${esc(t.id)}" title="全宽会话窗口打开">💬</button>
        <button type="button" class="btn-ghost btn-sm" data-office-theater="open" title="大屏对话式查看与回复">⤢ 展开</button>
        <button type="button" class="btn-ghost btn-sm" data-office-clear="1" aria-label="关闭细节">×</button>
      </div>
    </div>
    <div class="office-drawer-body">
      ${stepperHtml}
      ${!engOk && !['done', 'running', 'publishing'].includes(t.status) ? `<div class="warn-box"><strong>${eng === 'deepseek' ? '纯文本 DeepSeek 执行器已禁用' : '当前节点暂不可用：' + esc(typeof agentDisplayLabel === 'function' ? agentDisplayLabel(eng) : eng)}</strong><p class="hint">${eng === 'deepseek' ? '默认由具备本机环境的 Codex / Antigravity 承接任务；如需单独启用，请在启动环境设置 APLIOT_ENABLE_DEEPSEEK_WORKER=1。' : eng === 'grokbot' ? '请配置 APLIOT_GROKBOT_ADAPTER 或 APLIOT_GROK_ROUTINES 后重启服务，或联系支持切换可用引擎。' : '请前往「设置 → 本机 Agent」完成登录/修复，或在下方切换其他可用 Agent。'}</p><div>${button('前往本机 Agent 设置', 'opensettings', 'set-sec-ai', 'btn-sm')}</div></div>` : ''}
      <div class="drawer-triage-card ${exc ? 'is-warn' : (isPausedTask ? 'is-paused' : 'is-run')}">
        <div class="drawer-triage-head">
          <span class="drawer-triage-eyebrow">${exc ? '⚠ 需要你处理' : (isPausedTask ? (pausedInfo.isCancelled ? '已取消' : '已暂停') : '● 当前进展')}</span>
          <button type="button" class="textlink" data-office-theater="open">大屏汇报泡 ⤢</button>
        </div>
        <p class="drawer-triage-title">${esc(heroTitle)}</p>
        ${heroDesc ? `<p class="drawer-triage-desc">${esc(heroDesc)}</p>` : ''}
        ${heroActsHtml}
      </div>
      ${renderOfficeAttachments(t.attachments)}
      ${verdict && (triage.hasMore || verdict.length > 90) ? `<details class="drawer-fold">
        <summary><span>查看完整卡点与核验依据</span><small>点击展开</small></summary>
        <div class="drawer-fold-body"><div class="office-drawer-md reading">${renderOfficeRichText('brief', verdict, 1600)}</div></div>
      </details>` : ''}
      ${latestDraft ? `<details class="drawer-fold">
        <summary><span>${esc(steps[latestDraft.stage] || '阶段草稿')}预览</span><small>${esc(draftSummary || '展开查看')}</small></summary>
        <div class="drawer-fold-body"><div class="office-drawer-md reading">${renderOfficeRichText(t.flow, latestDraft.output, 1200)}</div></div>
      </details>` : ''}
      <details class="drawer-fold">
        <summary><span>步骤留痕、材料与验收条件</span><small>点击展开</small></summary>
        <div class="drawer-fold-body">
          ${t.criteria ? `<p class="drawer-criteria"><strong>验收条件：</strong>${esc(t.criteria)}</p>` : ''}
          ${detail ? auditDetails(detail) : '<p class="hint ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载最新执行轨迹…</span></p>'}
        </div>
      </details>
    </div>
    <div class="office-drawer-foot">
      <div class="office-drawer-actions">${officeTaskSecondaryButtons(t)}<button type="button" class="btn-sm" data-cmd="session" data-key="task:${esc(t.id)}">💬 会话</button></div>
    </div>
  </aside>`;
}

function officeTaskSecondaryButtons(t) {
  const canPause = !['paused', 'waiting', 'blocked'].includes(t.status) && (!t.release || t.release.state === 'ready');
  return (canPause ? button('暂停后续动作', 'officetaskaction', 'pause:' + t.id, 'btn-sm') : '')
    + button('调整优先级', 'officetaskaction', 'priority:' + t.id, 'btn-sm')
    + button('补充材料', 'officetaskaction', 'material:' + t.id, 'btn-sm');
}

function activeStopTargetForOmni() {
  const isStoppable = t => t && !t.archived_at && ['running', 'queued', 'remote'].includes(t.status) && (!t.release || t.release.state === 'ready');
  if (officeState.selected?.kind === 'task' && officeState.selected?.id) {
    const selTask = (data?.tasks || []).find(t => t.id === officeState.selected.id);
    if (isStoppable(selTask)) return selTask;
  }
  const pool = typeof scoped === 'function' ? scoped(data?.tasks || []) : (data?.tasks || []);
  const live = pool.filter(isStoppable);
  if (!live.length) return null;
  live.sort((a, b) => ((b.status === 'running' ? 1 : 0) - (a.status === 'running' ? 1 : 0)) || ((b.updated || b.created || 0) - (a.updated || a.created || 0)));
  return live[0];
}

function renderOfficeOmniDock(avail) {
  if (officeState.diyMode || officeState.briefingTaskId || officeState.previewSkin) return '';
  if (officeState.omniCollapsed) {
    return `<div id="officeOmniDock" class="office-omni-dock is-collapsed">
      <button type="button" class="omni-pill-btn" data-omni-toggle="1">${ICONS.spark}<span>给办公室下达指令…</span></button>
    </div>`;
  }
  const layout = activeOfficeLayout();
  const cu = computerUseCaps();
  const omniMode = (officeState.omniMode === 'computer_use' || !officeState.omniMode) ? 'turbo' : officeState.omniMode;
  const curEnv = (officeState.omniEnv === 'computer_use' && cu.enabled) ? 'computer_use' : 'local';
  const curLine = selectedOmniLine();
  const activeLineObj = curLine ? (data?.lines || []).find(l => l.id === curLine) : null;
  const atts = officeState.omniAttachments || [];
  const curAgent = officeState.omniAgent || 'auto';
  const busy = Boolean(officeState.omniBusy || officeState.omniUploading);
  const rMeta = typeof routingAutoSummary === 'function' ? routingAutoSummary() : { effective: false, summary: '', shortBadge: '' };
  const modelEntries = typeof enabledModelAgentEntries === 'function' ? enabledModelAgentEntries() : [];
  const localHostLabel = typeof tr === 'function' ? tr('agent.localHost', {}, '本机电脑') : '本机电脑';
  const noProjectLabel = typeof tr === 'function' ? tr('agent.noProject', {}, '不关联项目') : '不关联项目';
  const newProjectLabel = typeof tr === 'function' ? tr('agent.newProject', {}, '新建或导入项目') : '新建或导入项目';
  const envPickerOpts = [
    { value: 'local', label: localHostLabel, shortLabel: localHostLabel, desc: '在这台电脑上直接运行本机 Agent 与工具', icon: 'laptop', selected: curEnv === 'local' },
    { value: 'computer_use', label: '桌面与专属浏览器', shortLabel: '桌面与浏览器', desc: cu.enabled ? '授权通过 Cua 与隔离 Chrome 窗口执行' : '未启用电脑操控，请在设置检查驱动', icon: 'globe', badge: cu.enabled ? '就绪' : '未就绪', disabled: !cu.enabled, selected: curEnv === 'computer_use' },
    { value: '__browser_pool__', label: '专属浏览器实况…', shortLabel: '专属浏览器', desc: '查看或接管隔离浏览器窗口', icon: 'external', sepBefore: true, selected: false },
  ];
  const agentPickerOpts = [
    { value: 'auto', label: rMeta.effective ? `自动调度 · ${rMeta.summary}` : '自动调度 (Auto)', shortLabel: rMeta.effective ? `自动 · ${rMeta.shortBadge}` : '自动调度', badge: rMeta.effective ? '角色分工' : '推荐', badgeTone: 'accent', icon: 'spark', selected: curAgent === 'auto', disabled: false },
    { value: 'antigravity', label: `${layout.profiles?.antigravity?.alias || 'Antigravity'}${avail.antigravity ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.antigravity?.alias || 'Antigravity', badge: avail.antigravity ? '' : '未配置', dot: avail.antigravity ? 'ok' : 'off', selected: curAgent === 'antigravity', disabled: !avail.antigravity },
    { value: 'codex', label: `${layout.profiles?.codex?.alias || 'Codex'}${avail.codex ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.codex?.alias || 'Codex', badge: avail.codex ? '' : '未配置', dot: avail.codex ? 'ok' : 'off', selected: curAgent === 'codex', disabled: !avail.codex },
    { value: 'claude', label: `${layout.profiles?.claude?.alias || 'Claude Code'}${avail.claude ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.claude?.alias || 'Claude Code', badge: avail.claude ? '' : '未配置', dot: avail.claude ? 'ok' : 'off', selected: curAgent === 'claude', disabled: !avail.claude },
    { value: 'local', label: `${layout.profiles?.local?.alias || 'Local 本机'} (归档)`, shortLabel: `${layout.profiles?.local?.alias || 'Local 本机'}`, badge: '', dot: 'muted', selected: curAgent === 'local', disabled: false },
    { value: 'grokbot', label: `${layout.profiles?.grokbot?.alias || 'Grok Bot'}${avail.grokbot ? '' : ' (未配置)'}`, shortLabel: layout.profiles?.grokbot?.alias || 'Grok Bot', badge: avail.grokbot ? '' : '未配置', dot: avail.grokbot ? 'ok' : 'off', selected: curAgent === 'grokbot', disabled: !avail.grokbot },
    ...(avail.deepseek ? [{ value: 'deepseek', label: layout.profiles?.deepseek?.alias || 'DeepSeek', shortLabel: layout.profiles?.deepseek?.alias || 'DeepSeek', badge: '', dot: 'ok', selected: curAgent === 'deepseek', disabled: false }] : []),
    ...modelEntries.map(p => ({
      value: p.agent_id,
      label: `${p.label} · ${p.model}`,
      shortLabel: p.label,
      badge: '',
      dot: 'ok',
      selected: curAgent === p.agent_id,
      disabled: false,
    })),
  ];
  const linePickerOpts = [
    ...(data?.lines || []).map(l => ({
      value: l.id,
      label: l.name,
      shortLabel: l.name,
      badge: l.context?.root_path && l.context.path_exists === false ? '不可达' : '',
      icon: 'folder',
      selected: curLine === l.id,
    })),
    { value: '__new_project__', label: newProjectLabel, shortLabel: newProjectLabel, icon: 'plus', sepBefore: true, selected: false },
    { value: '', label: noProjectLabel, shortLabel: noProjectLabel, icon: 'minus', selected: !curLine },
  ];
  const branchLabel = '当前目录';
  const curGitMode = activeLineObj?.context?.git_mode || 'direct';
  const gitPickerOpts = activeLineObj?.context?.root_path ? [
    { value: 'direct', label: branchLabel, shortLabel: branchLabel, desc: '直接在当前目录执行（默认）', icon: 'branch', selected: curGitMode === 'direct' },
    { value: 'serial', label: '串行保护模式', shortLabel: `${branchLabel} · 串行`, desc: '同项目写操作排队执行，避免多任务冲突', icon: 'lock', sepBefore: true, selected: curGitMode === 'serial' },
    { value: 'readonly', label: '仅只读访问', shortLabel: `${branchLabel} · 只读`, desc: '仅阅读代码与文档，禁止修改仓库', icon: 'eye', selected: curGitMode === 'readonly' },
    { value: '__line_cfg__', label: '项目设置与目录…', shortLabel: branchLabel, icon: 'sliders', sepBefore: true, selected: false },
  ] : [];

  const omniCtxCount = typeof getComposerCtxItems === 'function' ? getComposerCtxItems('omni').length : 0;
  const isExpanded = Boolean((officeState.omniDraft || '').trim() || atts.length || omniCtxCount || officeState.omniUploading);
  const keepFocused = Boolean(officeState.omniFocused);
  const stopTask = activeStopTargetForOmni();
  const hasOmniDraft = Boolean((officeState.omniDraft || '').trim() || atts.length || omniCtxCount);
  return `<div id="officeOmniDock" class="office-omni-dock ${isExpanded ? 'is-expanded' : ''} ${keepFocused ? 'is-focused' : ''}">
    <div class="composer-shell omni-shell">
      <div class="composer-context-bar omni-context-bar">
        <div class="composer-ctx-left">
          ${richPicker({ id: 'officeOmniEnv', name: 'env', title: officeUiText('运行环境'), ariaLabel: officeUiText('切换运行环境'), layout: 'detailed', extraClass: 'select-pill-ctx', btnClass: 'composer-ctx-picker omni-ctx-picker', disabled: busy, options: envPickerOpts })}
          ${richPicker({ id: 'officeOmniLine', name: 'line', title: officeUiText('关联项目'), ariaLabel: officeUiText('切换项目上下文'), layout: 'compact', extraClass: 'select-pill-ctx select-pill-project', btnClass: 'composer-ctx-picker omni-ctx-picker', disabled: busy, options: linePickerOpts })}
          ${gitPickerOpts.length
            ? richPicker({ id: 'officeOmniGitMode', name: 'git_mode', title: activeLineObj.name, ariaLabel: '切换项目分支与隔离模式', layout: 'detailed', extraClass: 'select-pill-ctx', btnClass: 'composer-ctx-picker omni-ctx-picker', disabled: busy, options: gitPickerOpts })
            : ''}
        </div>
        <div class="omni-ctx-right">
          <button type="button" class="omni-min-btn" data-omni-toggle="1" data-tip="收起输入框" data-tip-pos="top" aria-label="收起输入框">${ICONS.chevronsDown}</button>
        </div>
      </div>
      <form id="officeOmniForm" class="composer-box omni-card ${stopTask ? 'is-running-task' : ''} ${hasOmniDraft ? 'has-draft' : ''}">
        ${(() => {
          const omniCtxHtml = typeof renderComposerCtxChipsHtml === 'function' ? renderComposerCtxChipsHtml('omni') : '';
          if (!atts.length && !officeState.omniUploading && !omniCtxHtml) return '';
          const imgCount = atts.filter(a => typeof isImageAttachment === 'function' ? isImageAttachment(a) : true).length;
          const vidCount = atts.filter(a => typeof isVideoAttachment === 'function' ? isVideoAttachment(a) : false).length;
          return `<div class="omni-att-strip">
            ${atts.map(a => {
              const aUrl = typeof peerAssetUrl === 'function' ? peerAssetUrl(a.url) : a.url;
              const pUrl = a.poster_url ? (typeof peerAssetUrl === 'function' ? peerAssetUrl(a.poster_url) : a.poster_url) : '';
              const isVid = typeof isVideoAttachment === 'function' ? isVideoAttachment(a) : false;
              if (isVid) {
                const dur = typeof formatVideoDuration === 'function' ? formatVideoDuration(a.duration) : '';
                const thumbHtml = pUrl
                  ? `<img src="${esc(pUrl)}" alt="${esc(a.filename || '视频')}">`
                  : `<span class="att-video-fallback is-omni">${ICONS.video}</span>`;
                return `<div class="omni-att-item is-video"><button type="button" class="omni-att-preview" data-cmd="vidpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename || '视频')}" data-poster="${esc(pUrl)}" title="点击播放视频：${esc(a.filename || '视频')}">${thumbHtml}<span class="att-video-play is-sm" aria-hidden="true">${ICONS.play}</span>${dur ? `<span class="att-video-dur is-sm">${esc(dur)}</span>` : ''}</button><button type="button" class="omni-att-rm" data-omni-rm="${esc(a.id)}" aria-label="移除视频">×</button></div>`;
              }
              const isImg = typeof isImageAttachment === 'function' ? isImageAttachment(a) : true;
              if (isImg) {
                return `<div class="omni-att-item"><img src="${esc(aUrl)}" alt="${esc(a.filename || '图片')}"><button type="button" class="omni-att-rm" data-omni-rm="${esc(a.id)}" aria-label="移除图片">×</button></div>`;
              }
              const sz = typeof formatAttSize === 'function' ? formatAttSize(a.size) : '';
              return `<span class="composer-ctx-chip is-file" title="${esc(a.filename || '文件')}${sz ? ` (${sz})` : ''}"><span class="composer-ctx-chip-ico">${ICONS.fileText}</span><span class="composer-ctx-chip-label truncate">${esc(a.filename || '文件')}</span>${sz ? `<small class="composer-ctx-chip-sub">${esc(sz)}</small>` : ''}<button type="button" class="composer-ctx-chip-rm" data-omni-rm="${esc(a.id)}" aria-label="移除文件">×</button></span>`;
            }).join('')}
            ${omniCtxHtml}
            ${officeState.omniUploading ? '<span class="omni-att-loading ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>上传附件中…</span></span>' : ''}
            ${!officeState.omniUploading && vidCount > 0 ? `<span class="omni-att-note">已附 ${vidCount} 段视频 · 支持预览与关键帧分析</span>` : ''}
            ${!officeState.omniUploading && !vidCount && imgCount > 0 && officeState.omniAgent === 'auto' && avail.antigravity
              ? `<span class="omni-att-note">已附 ${imgCount} 张图 · 自动优先派给 Antigravity 识图</span>`
              : ''}
          </div>`;
        })()}
        <div class="kb-mention-wrap">
          <div class="kb-mention-backdrop" aria-hidden="true">${typeof formatKbMentionsHtml === 'function' ? formatKbMentionsHtml(officeState.omniDraft || '', { mode: 'backdrop', lineId: selectedOmniLine() }) : ''}</div>
          <textarea id="officeOmniInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="描述你想交办的任务、输入 / 选用模式或 Skill，或粘贴截图 (⌘V)…">${esc(officeState.omniDraft)}</textarea>
        </div>
        <div class="composer-bar omni-bar">
          <div class="composer-meta omni-left">
            <input id="officeOmniFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT === 'string' ? CHAT_FILE_ACCEPT : 'image/*')}" multiple hidden>
            <button type="button" class="composer-plus-btn omni-icon-btn" data-cmd="composerctx" data-key="omni" data-tip="${officeUiText('添加上下文（文件 / 目录 / @ / / / 浏览器）')}" data-tip-pos="top" aria-label="${officeUiText('添加上下文')}" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
            ${typeof renderExecCascadePicker === 'function'
              ? (() => {
                const oLine = selectedOmniLine();
                const oDef = oLine && typeof getProjectDefaultExec === 'function' ? getProjectDefaultExec(oLine) : null;
                const oTemp = Boolean(oDef && typeof isSameExecConfig === 'function' && !isSameExecConfig(officeState.omniAgent || 'auto', officeState.omniParams, oDef.agent, oDef.params));
                return renderExecCascadePicker({ id: 'officeOmniAgent', scope: 'omni', lineId: oLine, isTempOverride: oTemp, agentId: officeState.omniAgent || 'auto', modelParams: officeState.omniParams, disabled: busy, useLogos: true, extraClass: 'select-pill-inline select-pill-ghost select-pill-omni', btnClass: 'composer-picker-btn composer-ghost-picker omni-select', includeLocal: true });
              })()
              : richPicker({ id: 'officeOmniAgent', title: '执行 Agent', ariaLabel: '选择执行 Agent', layout: 'compact', extraClass: 'select-pill-inline select-pill-ghost select-pill-omni', btnClass: 'composer-picker-btn composer-ghost-picker omni-select', options: agentPickerOpts })}
          </div>
          <div class="composer-actions omni-right">
            ${richPicker({ id: 'officeOmniMode', title: officeUiText('审批模式'), ariaLabel: officeUiText('审批模式'), layout: 'detailed', align: 'right', extraClass: `select-pill-inline select-pill-ghost select-pill-omni select-pill-mode mode-${esc(omniMode)}`, btnClass: `composer-picker-btn composer-ghost-picker omni-mode-select mode-${esc(omniMode)}`, options: officeModeOptions(cu.enabled, true, omniMode) })}
            ${stopTask ? `<button type="button" id="officeOmniStop" class="composer-stop-btn omni-stop-btn" data-cmd="stoptask" data-key="${esc(stopTask.id)}" data-tip="停止任务：${esc(stopTask.title)}" data-tip-pos="top" aria-label="停止任务 ${esc(stopTask.title)}">${ICONS.stop}</button>` : ''}
            <button type="submit" id="officeOmniSend" class="composer-send-btn omni-send-btn" data-tip="发送指令" data-tip-pos="top" ${busy ? 'disabled' : ''} aria-label="发送指令">${ICONS.send}</button>
          </div>
        </div>
      </form>
    </div>
  </div>`;
}

function renderOfficeBriefingBubble(g, avail) {
  if (officeState.diyMode || !officeState.briefingTaskId) return '';
  const live = (data?.tasks || []).find(x => x.id === officeState.briefingTaskId && !x.archived_at);
  if (!live) {
    officeState.briefingTaskId = '';
    return '';
  }
  const rawDetail = officeState.taskDetail?.id === live.id ? officeState.taskDetail : null;
  const detailStale = typeof isTaskDetailStale === 'function' ? isTaskDetailStale(rawDetail, live) : (!rawDetail || rawDetail.revision !== live.revision);
  if (detailStale) fetchOfficeTaskDetail(live.id);
  const detail = rawDetail;
  const t = typeof mergeTaskWithDetail === 'function' ? mergeTaskWithDetail(detail, live) : (detail ? { ...detail, ...live } : live);
  const availMap = avail || engineAvailability();
  const eng = resolveTaskEngine(t, availMap);
  const engOk = availMap[eng];
  const layout = activeOfficeLayout();
  const profAlias = layout.profiles?.[eng]?.alias || names[eng] || eng;
  const seat = officeState.seatMap?.[t.id];
  const speakerLabel = seat?.badgeNum > 1 ? `${profAlias} #${seat.badgeNum}` : profAlias;
  const nowSec = Math.floor(Date.now() / 1000);
  const isBackoff = t.status === 'queued' && Number(t.wake || 0) > nowSec;
  const exc = t.status === 'blocked';
  const tone = t.status === 'done' ? 'ok' : (exc || !engOk || isBackoff ? 'warn' : (t.status === 'paused' ? 'paused' : 'run'));
  const sayLabel = t.status === 'done'
    ? (t.acked_at ? '已交付 · 可随时追问' : '已完成，向您汇报')
    : exc ? '遇到卡点，需您拍板'
    : isBackoff ? '等待自动重试'
    : (t.status === 'waiting' && t.reason === 'plan_confirm') ? '方案已就绪，请确认后执行'
    : (t.status === 'waiting' && t.reason === 'agent_question') ? '有几个问题需要你确认'
    : t.status === 'waiting' ? '等待触发条件'
    : t.status === 'paused' ? (t.reason === '已手动停止' ? '已取消执行' : '已暂停')
    : '正在推进，向您汇报进度';

  const { steps, total, doneCount, currentStep } = stageProgressParts(t);
  const verifyReceipt = t.release?.state === 'checking' && exc;

  const cu = computerUseCaps();
  const turns = Array.isArray(detail?.turns) ? detail.turns : [];
  const userTurns = turns.filter(x => x.role === 'user');
  const roundCount = Math.max(userTurns.length, Number(t.turns_count || 1), 1);
  const roundChip = roundCount > 1 ? `<span class="chip">第 ${roundCount} 轮</span>` : '';
  const latestUser = userTurns.length ? userTurns[userTurns.length - 1] : null;
  const firstTurnAt = Number(userTurns[0]?.at || t.created || t.updated || 0);
  const latestUserText = String(latestUser?.text || t.body || t.title || '').trim();
  const materialAttIds = new Set();
  for (const ev of (detail?.events || [])) {
    if (ev.kind === 'material' && Array.isArray(ev.attachments)) {
      for (const a of ev.attachments) { if (a?.id) materialAttIds.add(a.id); }
    }
  }
  const latestUserAtts = Array.isArray(latestUser?.attachments)
    ? latestUser.attachments
    : (Array.isArray(t.attachments) ? t.attachments.filter(a => !materialAttIds.has(a?.id)) : []);

  const briefingTurnItems = [];
  let turnHistoryHtml = '';
  if (userTurns.length > 1 && latestUser) {
    const priorByRound = new Map();
    for (const item of turns) {
      if (item.round < latestUser.round) {
        if (!priorByRound.has(item.round)) priorByRound.set(item.round, {});
        priorByRound.get(item.round)[item.role] = item;
      }
    }
    const priorEntries = [...priorByRound.entries()].sort((a, b) => a[0] - b[0]);
    const priorHtml = priorEntries.map(([rno, pair]) => {
      const u = pair.user, a = pair.assistant;
      const aAlias = layout.profiles?.[a?.agent]?.alias || names[a?.agent] || a?.agent || profAlias;
      const aid = u ? `br-r-${rno}` : '';
      if (u) briefingTurnItems.push({ id: aid, text: String(u.text || ''), at: Number(u.at || 0), kind: '' });
      const pDurSec = (u?.at && a?.at && Number(a.at) >= Number(u.at)) ? Math.max(1, Number(a.at) - Number(u.at)) : 0;
      const priorPart = (a && typeof partitionTurnBlocks === 'function')
        ? partitionTurnBlocks(a.blocks, a.text || '', { keyPrefix: `br-p-${t.id}-${rno}`, flow: t.flow, separateFinalText: true, renderRichText: true, workedSec: pDurSec })
        : { leadHtml: '', finalText: a?.text || '', tailCardsHtml: '' };
      return `<div class="turn-pair cf-round"${aid ? ` data-turn-anchor="${esc(aid)}"` : ''}>
        ${u ? renderCfUserTurn(u.text, u.attachments, '', u.quotes || [], u.referenced_task_ids || []) : ''}
        ${a ? `<div class="cf-agent is-prior a2ui-turn-flow">
          ${priorPart.leadHtml}
          <div class="cf-prose reading">${typeof renderDistilledProseBlock === 'function' ? renderDistilledProseBlock(priorPart.finalText, t.flow, { distill: a.distill, proseKey: `br-p-${t.id}-${rno}`, taskId: t.id, allowQuickFollowup: false }) : renderOfficeRichText(t.flow, priorPart.finalText)}</div>
          ${priorPart.tailCardsHtml}
          ${typeof renderArtifactStrip === 'function' ? renderArtifactStrip(t, detail, { round: Number(rno), userTurns }) : ''}
          ${typeof renderTurnChangesCard === 'function' ? renderTurnChangesCard(t, detail, { round: Number(rno) }) : ''}
          <div class="cf-trace-line">${esc(aAlias)} · 第 ${rno} 轮${a.at ? ` · ${time(a.at)}` : ''}</div>
        </div>` : ''}
      </div>`;
    }).join('');
    if (priorHtml) turnHistoryHtml = `<div class="turn-history-thread">${priorHtml}</div>`;
  }

  const curArtOpts = userTurns.length ? { round: Number(latestUser?.round || 1), userTurns } : {};
  const planCardHtml = typeof renderPlanConfirmCard === 'function' ? renderPlanConfirmCard(t, detail) : '';
  const qaCardHtml = typeof renderAgentQuestionCard === 'function' ? renderAgentQuestionCard(t, detail) : '';
  const todoCardHtml = typeof renderTaskTodolistCard === 'function' ? renderTaskTodolistCard(t, detail) : '';
  const queueBarHtml = typeof renderTaskQueueBar === 'function' ? renderTaskQueueBar(t, detail) : '';
  const artStripInline = typeof renderArtifactStrip === 'function' ? renderArtifactStrip(t, detail, curArtOpts) : '';
  const turnChgInline = typeof renderTurnChangesCard === 'function' ? renderTurnChangesCard(t, detail, curArtOpts) : '';
  const collabStripInline = typeof renderCollabStrip === 'function' ? renderCollabStrip(t, detail) : '';
  let bodyHtml = '';
  if (t.status === 'done') {
    if (t.status === 'done' && detail?.delivery) {
      const latestAsst = [...turns].reverse().find(x => x && x.role === 'assistant' && (!latestUser || x.round >= latestUser.round)) || null;
      const curStartAt = Number(latestUser?.at || t.created || 0);
      const curEndAt = Number(latestAsst?.at || detail.delivery.created || t.updated || 0);
      const curDurSec = (curStartAt > 0 && curEndAt >= curStartAt) ? Math.max(1, curEndAt - curStartAt) : 0;
      const curTurnPart = (typeof partitionTurnBlocks === 'function' && latestAsst?.blocks?.length)
        ? partitionTurnBlocks(latestAsst.blocks, detail.delivery.body, { keyPrefix: `br-cur-${t.id}`, flow: t.flow, separateFinalText: true, renderRichText: true, workedSec: curDurSec })
        : { leadHtml: '', finalText: detail.delivery.body, tailCardsHtml: '' };
      const finalBodyTxt = curTurnPart.finalText || detail.delivery.body;
      const curDistill = detail?.delivery_distill || latestAsst?.distill || null;
      const renderCurBriefProse = () => (typeof renderDistilledProseBlock === 'function'
        ? renderDistilledProseBlock(finalBodyTxt, t.flow, { distill: curDistill, proseKey: `br-cur-${t.id}-${Number(latestUser?.round || 1)}`, taskId: t.id, allowQuickFollowup: t.status === 'done' })
        : renderOfficeRichText(t.flow, finalBodyTxt));
      if (t.flow === 'archive') {
        bodyHtml = `<div class="cf-agent a2ui-turn-flow">
          <pre class="office-pre">${esc(detail.delivery.body)}</pre>
          ${artStripInline}
          ${turnChgInline}
          ${collabStripInline}
          <details class="briefing-meta cf-trace"><summary>${esc(profAlias)} · 原文逐字归档校验通过 ›</summary><div class="cf-trace-body"><code class="hash">SHA-256: ${esc(detail.delivery.hash)}</code></div></details>
        </div>`;
      } else if (isQuickTaskDelivery(t, steps)) {
        bodyHtml = `<div class="cf-agent a2ui-turn-flow">
          ${todoCardHtml}
          ${curTurnPart.leadHtml}
          <div class="briefing-main cf-prose reading">${renderCurBriefProse()}</div>
          ${curTurnPart.tailCardsHtml}
          ${artStripInline}
          ${turnChgInline}
          ${collabStripInline}
          <div class="cf-trace-line">${esc(profAlias)} · ${time(detail.delivery.created)}</div>
        </div>`;
      } else {
        const reviewStep = steps.length > 1 ? (detail.steps || []).find(s => s.stage === steps.length - 1) : null;
        bodyHtml = `<div class="cf-agent a2ui-turn-flow">
          ${planCardHtml}
          ${todoCardHtml}
          ${curTurnPart.leadHtml}
          <div class="briefing-main cf-prose reading">${renderCurBriefProse()}</div>
          ${curTurnPart.tailCardsHtml}
          ${artStripInline}
          ${turnChgInline}
          ${collabStripInline}
          <details class="briefing-meta cf-trace">
            <summary>${esc(profAlias)} · ${time(detail.delivery.created)} · 依据与校验 ›</summary>
            <div class="cf-trace-body">
              ${reviewStep ? `<div class="reading">${renderOfficeRichText('brief', reviewStep.output)}</div>` : ''}
              ${t.criteria ? `<p class="hint">验收条件：${esc(t.criteria)}</p>` : ''}
              <div class="theater-hash"><code class="hash">SHA-256: ${esc(detail.delivery.hash)}</code></div>
            </div>
          </details>
        </div>`;
      }
    } else {
      const quick = t.delivery_excerpt ? extractResultDigest(t.delivery_excerpt).headlineShort : '';
      bodyHtml = `<div class="cf-agent a2ui-turn-flow">${quick ? `<div class="cf-lead">${esc(quick)}</div>` : ''}<p class="hint">正在整理完整汇报内容…</p></div>`;
    }
  } else if (t.status === 'waiting' && t.reason === 'plan_confirm' && planCardHtml) {
    bodyHtml = `<div class="cf-agent a2ui-turn-flow">${planCardHtml}</div>`;
  } else if (t.status === 'waiting' && t.reason === 'agent_question' && qaCardHtml) {
    const qaProse = typeof renderAgentQuestionProseHtml === 'function' ? renderAgentQuestionProseHtml(t, detail) : '';
    bodyHtml = `${qaProse}<div class="cf-agent a2ui-turn-flow">${qaCardHtml}</div>`;
  } else {
    const streamSnap = (typeof liveTaskStreams !== 'undefined') ? liveTaskStreams.get(t.id) : null;
    const rawStreamTxt = String(streamSnap?.text || '');
    const liveDraftText = (typeof streamSnap?.shownLen === 'number') ? rawStreamTxt.slice(0, streamSnap.shownLen) : rawStreamTxt;
    const hasLiveToolBlocks = Boolean(Array.isArray(streamSnap?.blocks) && streamSnap.blocks.some(b => b.type === 'tool_group'));
    const hasLiveStream = Boolean(liveDraftText.trim() || hasLiveToolBlocks);
    const liveSinceTs = Number(t.updated || t.created || 0);
    const liveInnerHtml = (liveDraftText || hasLiveToolBlocks)
      ? (typeof renderLiveInterleavedStreamHtml === 'function'
        ? renderLiveInterleavedStreamHtml(t.id, t.flow, streamSnap, { isLive: true, startedAt: liveSinceTs, alias: profAlias })
        : `<div class="a2ui-prose-seg reading">${renderOfficeRichText(t.flow, liveDraftText)}</div>`)
      : '';
    const liveDraftHtml = ['queued', 'running', 'publishing'].includes(t.status)
      ? `<div id="officeBriefingLiveDraft" class="session-live-draft a2ui-turn-flow${(liveDraftText || hasLiveToolBlocks) ? '' : ' is-empty'}${hasLiveToolBlocks ? ' is-interleaved' : ''}" data-stream-tid="${esc(t.id)}" data-flow="${esc(t.flow)}" data-live-since="${esc(liveSinceTs)}" data-live-alias="${esc(profAlias)}">${liveInnerHtml}</div>`
      : '';
    bodyHtml = `<div class="cf-agent a2ui-turn-flow">${planCardHtml}${qaCardHtml}${todoCardHtml}${renderInlineWorkStream(t, detail, { engOk, verifyReceipt, profAlias, steps, showEvents: true, hasInterleavedLive: hasLiveStream })}${liveDraftHtml}</div>`;
  }

  let materialMsgs = [];
  if (t.status !== 'done') {
    const latestRoundAt = Number(latestUser?.at || 0);
    materialMsgs = (detail?.events || [])
      .filter(ev => {
        const bStr = String(ev.body || '');
        return ev.kind === 'material'
          && !bStr.startsWith('验收返工：')
          && !bStr.startsWith('【用户已批准执行方案】')
          && !bStr.startsWith('【中枢预检已自动拍板】')
          && !bStr.startsWith('【未竟事项自审已自动续做】')
          && (userTurns.length <= 1 || Number(ev.created || 0) >= latestRoundAt);
      })
      .sort((a, b) => Number(a.created || 0) - Number(b.created || 0) || Number(a.id || 0) - Number(b.id || 0));
  }
  const lastStartAt = (detail?.events || []).reduce((mx, ev) => (ev.kind === 'start' ? Math.max(mx, Number(ev.created || 0)) : mx), 0);
  const curAnchorId = `br-r-${latestUser?.round || roundCount}`;
  briefingTurnItems.push({ id: curAnchorId, text: latestUserText, at: Number(latestUser?.at || t.created || 0), kind: '' });
  const renderSupItem = (ev, i) => {
    const supId = `br-sup-${ev.id || i}`;
    briefingTurnItems.push({ id: supId, text: String(ev.body || ''), at: Number(ev.created || 0), kind: 'supplement' });
    return `<div class="cf-round-cur" data-cf-supplement="1" data-turn-anchor="${esc(supId)}">${renderCfUserTurn(String(ev.body || ''), Array.isArray(ev.attachments) ? ev.attachments : [], `<div class="cf-meta-right"><span class="hint">补充说明 · ${time(ev.created)}</span></div>`)}</div>`;
  };
  const supplementBeforeHtml = materialMsgs.map(renderSupItem).join('');
  const supplementAfterHtml = '';

  const curUserHtml = `<div class="cf-round-cur" data-cf-latest="1" data-turn-anchor="${esc(curAnchorId)}">${renderCfUserTurn(latestUserText, latestUserAtts, '', latestUser?.quotes || [], latestUser?.referenced_task_ids || [])}</div>`;
  const hasInlineDoneArt = t.status === 'done' && Boolean(detail?.delivery);
  const artStripHtml = (!hasInlineDoneArt && typeof renderArtifactStrip === 'function') ? renderArtifactStrip(t, detail, curArtOpts) : '';
  const turnChgHtml = (!hasInlineDoneArt && typeof renderTurnChangesCard === 'function') ? renderTurnChangesCard(t, detail, curArtOpts) : '';
  const collabStripHtml = (!hasInlineDoneArt && typeof renderCollabStrip === 'function') ? renderCollabStrip(t, detail) : '';
  const streamHtml = `<div class="cf-stream">
    ${firstTurnAt ? `<div class="cf-date-sep">${esc(time(firstTurnAt))}</div>` : ''}
    ${turnHistoryHtml}
    ${curUserHtml}
    ${supplementBeforeHtml}
    ${bodyHtml}
    ${artStripHtml}
    ${turnChgHtml}
    ${collabStripHtml}
    ${supplementAfterHtml}
  </div>`;

  const skin = typeof currentBubbleSkin === 'function' ? currentBubbleSkin() : 'auto';
  const headActs = `<div class="briefing-head-acts">
    <button type="button" class="icon-btn" data-cmd="briefingmenu" data-key="${esc(t.id)}" data-tip="更多操作" data-tip-pos="bottom" aria-label="更多操作" aria-haspopup="menu" aria-expanded="false">${ICONS.moreDots}</button>
    <button type="button" class="icon-btn" data-cmd="session" data-key="task:${esc(t.id)}" data-tip="完整会话" data-tip-pos="bottom" aria-label="完整会话">${ICONS.expand}</button>
    <button type="button" class="icon-btn" data-office-briefing="close" data-tip="关闭汇报 (Esc)" data-tip-pos="bottom" aria-label="关闭汇报">${ICONS.close}</button>
  </div>`;

  const bAttBucket = typeof getComposerAttBucket === 'function' ? getComposerAttBucket('briefing', t.id) : null;
  const bAtts = bAttBucket ? (bAttBucket.items || []) : (officeState.briefingAttachments || []);
  const bCtxCount = typeof getComposerCtxItems === 'function' ? getComposerCtxItems('briefing', t.id).length : 0;
  let replyMode = (officeState.briefingReplyMode === 'computer_use' || !officeState.briefingReplyMode) ? 'turbo' : officeState.briefingReplyMode;
  const canResume = typeof isTaskResumable === 'function'
    ? isTaskResumable(t)
    : (['paused', 'waiting', 'blocked'].includes(t.status) && !(t.status === 'waiting' && (t.reason === 'plan_confirm' || t.reason === 'agent_question')));
  const canStop = ['running', 'queued', 'remote'].includes(t.status) && (!t.release || t.release.state === 'ready');
  const hasBriefDraft = Boolean((officeState.briefingReplyDraft || '').trim() || bAtts.length || bCtxCount);
  const briefingExecHtml = (t.flow !== 'archive' && typeof renderExecCascadePicker === 'function')
    ? renderExecCascadePicker({
      id: 'briefingTaskAgent',
      scope: 'briefing',
      taskId: t.id,
      agentId: (t.agent && t.agent !== 'local') ? t.agent : 'auto',
      modelParams: t.model_params,
      disabled: t.status === 'publishing',
      useLogos: true,
      extraClass: 'select-pill-briefing select-pill-ghost select-pill-exec',
      btnClass: 'composer-picker-btn composer-ghost-picker briefing-mode-select',
    })
    : '';
  const composerLeft = `<input id="officeBriefingFile" type="file" accept="${esc(typeof CHAT_FILE_ACCEPT === 'string' ? CHAT_FILE_ACCEPT : 'image/*')}" multiple hidden>
     <button type="button" class="composer-plus-btn" data-cmd="composerctx" data-key="briefing" title="${officeUiText('添加上下文（文件 / 目录 / @ / / / 浏览器）')}" aria-label="${officeUiText('添加上下文')}" aria-haspopup="menu" aria-expanded="false">${ICONS.plus}</button>
     ${briefingExecHtml}
     ${richPicker({ id: 'briefingReplyMode', title: officeUiText('审批模式'), ariaLabel: officeUiText('审批模式'), layout: 'detailed', extraClass: `select-pill-briefing select-pill-ghost select-pill-mode mode-${esc(replyMode)}`, btnClass: `composer-picker-btn composer-ghost-picker briefing-mode-select mode-${esc(replyMode)}`, disabled: t.status === 'publishing', options: officeModeOptions(cu.enabled, t.flow !== 'archive', replyMode) })}`;

  if (t.status === 'done' && !t.acked_at && typeof autoAckDeliveredTask === 'function') {
    autoAckDeliveredTask(t.id);
  }
  const acceptAct = '';

  const existingBubble = typeof document !== 'undefined' ? document.getElementById('officeBriefingBubble') : null;
  const isEntering = Boolean(officeState.briefingAnimateIn && (!existingBubble || existingBubble.dataset.taskId !== t.id));
  officeState.briefingAnimateIn = false;

  return `<section id="officeBriefingBubble" class="office-briefing-bubble is-${tone} skin-${esc(skin)}${isEntering ? ' is-entering' : ''}" data-task-id="${esc(t.id)}" role="dialog" aria-label="员工工作汇报">
    <header class="briefing-head">
      <div class="briefing-who">
        <canvas id="briefingAvatarCanvas" class="briefing-avatar" width="44" height="44"></canvas>
        <div class="briefing-title-wrap">
          <div class="briefing-who-line">
            <strong>${esc(speakerLabel)}</strong>
            <span class="briefing-say is-${tone}">${esc(sayLabel)}</span>
            ${execModeChip(t.exec_mode)}
            ${typeof formatModelParamsChips === 'function' ? formatModelParamsChips(t.model_params) : ''}
            ${roundChip}
          </div>
          <div class="briefing-task-sub truncate" title="${esc(t.current_title || t.title)}">关于：${esc(t.current_title || t.title)}</div>
        </div>
      </div>
      ${headActs}
    </header>
    <div class="briefing-body" data-scroll-key="${esc(`${t.id}:${turns.length}:${materialMsgs.length}:${t.status}`)}">${streamHtml}</div>
    ${typeof renderTurnDotRail === 'function' ? renderTurnDotRail(briefingTurnItems, 'briefingBody') : ''}
    <footer class="briefing-foot">
      ${queueBarHtml}
      ${typeof renderChatBranchFootbar === 'function' ? renderChatBranchFootbar({ lineId: t.line || '', task: t, detail, variant: 'briefing' }) : ''}
      <form id="officeBriefingReplyForm" class="briefing-composer-card ${canStop ? 'is-running-task' : ''} ${hasBriefDraft ? 'has-draft' : ''}" data-task-id="${esc(t.id)}" data-task-status="${esc(t.status)}" data-task-line="${esc(t.line)}">
        ${(() => {
          const bCtxHtml = typeof renderComposerCtxChipsHtml === 'function' ? renderComposerCtxChipsHtml('briefing', t.id) : '';
          if (!bAtts.length && !officeState.briefingUploading && !bCtxHtml) return '';
          return `<div class="briefing-att-strip">
            ${bAtts.map(a => {
              const aUrl = typeof peerAssetUrl === 'function' ? peerAssetUrl(a.url) : a.url;
              const pUrl = a.poster_url ? (typeof peerAssetUrl === 'function' ? peerAssetUrl(a.poster_url) : a.poster_url) : '';
              const isVid = typeof isVideoAttachment === 'function' ? isVideoAttachment(a) : false;
              if (isVid) {
                const dur = typeof formatVideoDuration === 'function' ? formatVideoDuration(a.duration) : '';
                const thumbHtml = pUrl
                  ? `<img src="${esc(pUrl)}" alt="${esc(a.filename || '视频')}">`
                  : `<span class="att-video-fallback is-omni">${ICONS.video}</span>`;
                return `<div class="omni-att-item is-video"><button type="button" class="omni-att-preview" data-cmd="vidpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename || '视频')}" data-poster="${esc(pUrl)}" title="点击播放视频：${esc(a.filename || '视频')}">${thumbHtml}<span class="att-video-play is-sm" aria-hidden="true">${ICONS.play}</span>${dur ? `<span class="att-video-dur is-sm">${esc(dur)}</span>` : ''}</button><button type="button" class="omni-att-rm" data-briefing-rm="${esc(a.id)}" aria-label="移除视频">×</button></div>`;
              }
              const isImg = typeof isImageAttachment === 'function' ? isImageAttachment(a) : true;
              if (isImg) {
                return `<div class="omni-att-item"><img src="${esc(aUrl)}" alt="${esc(a.filename || '图片')}"><button type="button" class="omni-att-rm" data-briefing-rm="${esc(a.id)}" aria-label="移除图片">×</button></div>`;
              }
              const sz = typeof formatAttSize === 'function' ? formatAttSize(a.size) : '';
              return `<span class="composer-ctx-chip is-file" title="${esc(a.filename || '文件')}${sz ? ` (${sz})` : ''}"><span class="composer-ctx-chip-ico">${ICONS.fileText}</span><span class="composer-ctx-chip-label truncate">${esc(a.filename || '文件')}</span>${sz ? `<small class="composer-ctx-chip-sub">${esc(sz)}</small>` : ''}<button type="button" class="composer-ctx-chip-rm" data-briefing-rm="${esc(a.id)}" aria-label="移除文件">×</button></span>`;
            }).join('')}
            ${bCtxHtml}
            ${officeState.briefingUploading ? '<span class="omni-att-loading ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>上传附件中…</span></span>' : ''}
          </div>`;
        })()}
        ${(() => {
          const defaultBrPh = t.status === 'done'
            ? '继续向他追问、输入 / 使用指令，或粘贴截图 (Enter 发送)…'
            : (canResume
              ? officeUiText('补充说明后发送，或留空直接点发送 / 按 Enter 恢复执行…')
              : officeUiText('补充要求立即插话（/queue 排队接续，/steer 显式插话）…'));
          const brHint = (t.status === 'done' && typeof resolveFollowupPlaceholder === 'function')
            ? resolveFollowupPlaceholder(t, detail, { isMobile: false, defaultPlaceholder: defaultBrPh })
            : { placeholder: defaultBrPh, suggestion: '', fp: '' };
          return `<div class="kb-mention-wrap"><div class="kb-mention-backdrop" aria-hidden="true">${typeof formatKbMentionsHtml === 'function' ? formatKbMentionsHtml(officeState.briefingReplyDraft || '', { mode: 'backdrop', lineId: t.line || '' }) : ''}</div><textarea id="officeBriefingReplyInput" name="body" rows="1" data-slash-input="1" data-kb-mention="1"${brHint.suggestion ? ` data-tab-suggestion="${esc(brHint.suggestion)}" data-tab-hint-fp="${esc(brHint.fp)}"` : ''} placeholder="${esc(brHint.placeholder || defaultBrPh)}">${esc(officeState.briefingReplyDraft || '')}</textarea></div>`;
        })()}
        <div class="briefing-composer-bar">
          <div class="briefing-composer-left">${composerLeft}</div>
          <div class="briefing-composer-right">
            ${acceptAct}
            ${canStop ? `<button type="button" class="composer-stop-btn" data-cmd="stoptask" data-key="${esc(t.id)}" data-tip="${officeUiText('停止当前任务')}" data-tip-pos="top" aria-label="${officeUiText('停止当前任务')}">${ICONS.stop}</button>` : ''}
            <button type="submit" class="composer-send-btn" ${officeState.briefingUploading ? 'disabled' : ''} data-tip="${canResume ? '留空直接恢复执行，或补充并恢复 (Enter)' : '发送给员工 (Enter)'}" data-tip-pos="top" aria-label="${canResume ? '恢复执行或补充材料' : '发送给员工'}">${ICONS.send}</button>
          </div>
        </div>
      </form>
    </footer>
  </section>`;
}

/* ============================================================================
   Main Page Entry View
   ============================================================================ */

function officeSkinTitle(layout, pal) {
  if (officeState.previewSkin?.name) return `实时预览：${officeState.previewSkin.name}`;
  const sid = layout?.skin_id || '';
  if (sid) {
    const matched = (data?.office_skins || []).find(s => s && s.id === sid);
    if (matched?.name) return matched.name;
  }
  return pal?.name || '暖木工作室';
}

function renderOfficeTopbarHtml(opts = {}) {
  const g = groups();
  const layout = activeOfficeLayout();
  const pal = OFFICE_THEMES[layout.theme] || OFFICE_THEMES['warm-oak'];
  const skinLabel = officeSkinTitle(layout, pal);
  const atc = Boolean(pal.atc);
  const needAttention = g.blocked.length + g.candidates.length;
  const reviewDone = g.done.filter(t => !t.acked_at);

  const skinsActive = Boolean(opts.skinsActive || page === 'skins');
  const diyActive = Boolean(!skinsActive && officeState.diyMode);
  const ceoActive = Boolean(!skinsActive && officeState.floatDrawerOpen && !officeState.diyMode && (!officeState.selected || officeState.selected.kind === 'ceo'));
  const bpRunning = Number(data?.browser_pool?.running_count || 0);
  const hasAgentReady = typeof hasEnabledCliAgent === 'function'
    ? hasEnabledCliAgent()
    : Boolean((data?.providers?.enabled_cli_agents || []).length || (data?.agents || []).some(a => a && a !== 'local' && a !== 'grokbot'));
  const showOnboardPill = !hasAgentReady || (!data?.onboarding?.completed && !data?.onboarding?.dismissed && !data?.providers?.any_ai_ready);

  const topActions = modeSwitcher('office') +
    `<span class="topbar-sep desktop-only" aria-hidden="true"></span>` +
    (showOnboardPill ? `<button type="button" class="topbar-pill ${hasAgentReady ? '' : 'is-warn'} desktop-only" data-cmd="launchwizard">${hasAgentReady ? '初始化引导' : '⚠ 请先启用 Agent →'}</button>` : '') +
    `<button type="button" class="icon-btn desktop-only ${bpRunning ? 'is-active has-bp-live' : ''}" data-cmd="browserpool" data-key="antigravity" data-tip="Agent 专属浏览器池与实时接管" data-tip-pos="bottom" aria-label="专属浏览器">${ICONS.laptop}</button>` +
    `<button type="button" class="icon-btn desktop-only ${atc ? 'is-active' : ''}" data-office-skin="1" data-tip="${atc ? '切回像素风' : '切换调度塔台'}" data-tip-pos="bottom" aria-label="${atc ? '切回像素风' : '切换调度塔台'}" aria-pressed="${atc}">${ICONS.radar}</button>` +
    `<button type="button" class="icon-btn desktop-only ${skinsActive ? 'is-active' : ''}" data-cmd="page" data-key="skins" data-tip="${skinsActive ? '收起皮肤市场，回到办公室' : '社区皮肤市场与一键换肤'}" data-tip-pos="bottom" aria-label="皮肤市场" aria-pressed="${skinsActive}">${ICONS.palette}</button>` +
    `<button type="button" class="icon-btn desktop-only ${diyActive ? 'is-active' : ''}" data-cmd="diyopen" data-tip="${diyActive ? '退出装修模式' : '装修办公室与创作皮肤'}" data-tip-pos="bottom" aria-label="装修" aria-pressed="${diyActive}">${ICONS.paintRoller}</button>` +
    `<button type="button" class="icon-btn desktop-only ${ceoActive ? 'is-active' : ''}" data-office-fs-ceo="1" data-tip="打开 CEO 指挥台" data-tip-pos="bottom" aria-label="CEO 台" aria-pressed="${ceoActive}">${ICONS.crown}</button>` +
    (reviewDone.length ? `<button type="button" class="topbar-pill is-ok" data-office-next-review="1" data-tip="查看并验收已交付结果" data-tip-pos="bottom">✓ 待验收 (${reviewDone.length})</button>` : '') +
    (reviewDone.length > 1 ? button('一键签收', 'ackall', '', 'btn-ghost btn-sm desktop-only') : '') +
    `<button type="button" class="topbar-pill desktop-only ${needAttention ? 'is-warn' : 'is-muted'}" data-office-next-alert="1" data-tip="逐条查看待确认与异常任务" data-tip-pos="bottom">${needAttention ? '<i class="pill-dot"></i>' : ''}待处理 (${needAttention})</button>` +
    `<button type="button" class="topbar-cta" data-cmd="new" data-key="" data-tip="打开完整交办单" data-tip-pos="bottom">${ICONS.plus}<span>交办</span></button>`;

  return topbar(skinsActive ? '皮肤市场' : '办公室调度', topActions, `${skinLabel} · ${officeScopeLineLabel()}`, { keepDesktopBar: true, hideDesktopTitle: true });
}
globalThis.renderOfficeTopbarHtml = renderOfficeTopbarHtml;

function officeView() {
  const g = groups();
  const avail = engineAvailability();
  const layout = activeOfficeLayout();
  const assignInfo = assignStations(layout, avail);
  const pal = OFFICE_THEMES[layout.theme] || OFFICE_THEMES['warm-oak'];
  const skinLabel = officeSkinTitle(layout, pal);
  const atc = Boolean(pal.atc);
  const isFull = officeState.fullStage;
  const isFloat = isFloatInspector();
  const reviewDone = g.done.filter(t => !t.acked_at);

  const pagerHtml = assignInfo.totalPages > 1
    ? `<div class="office-pager">
        <span>共 ${assignInfo.totalTasks} 个并列推进/待验任务（当前工位 ${(layout.stations || []).length} 个）</span>
        <div class="actions">
          <button type="button" class="btn-sm" data-office-page="${assignInfo.pageIdx - 1}" ${assignInfo.pageIdx <= 0 ? 'disabled' : ''}>‹ 上一页</button>
          <span class="mono">第 ${assignInfo.pageIdx + 1}/${assignInfo.totalPages} 页</span>
          <button type="button" class="btn-sm" data-office-page="${assignInfo.pageIdx + 1}" ${assignInfo.pageIdx >= assignInfo.totalPages - 1 ? 'disabled' : ''}>下一页 ›</button>
          ${(layout.stations || []).length < 9 ? button('＋ 扩建工位', 'diystation', '', 'btn-sm') : ''}
        </div>
      </div>`
    : '';

  const ceoActive = officeState.floatDrawerOpen && !officeState.diyMode && (!officeState.selected || officeState.selected.kind === 'ceo');
  const bpRunning = Number(data?.browser_pool?.running_count || 0);
  const fsBar = isFull
    ? `<header class="office-fs-bar">
        <div class="office-fs-left">
          <span class="office-fs-title">像素办公室</span>
          <span class="office-fs-meta">${esc(skinLabel)} · ${esc(officeScopeLineLabel())}</span>
          <div class="office-fs-chips">
            <button type="button" class="office-fs-chip ${g.candidates.length ? 'is-blue' : ''}" data-ceo-jump="candidate">待拍板 <strong>${g.candidates.length}</strong></button>
            <button type="button" class="office-fs-chip" data-ceo-jump="active">推进中 <strong>${g.active.length}</strong></button>
            ${reviewDone.length ? `<button type="button" class="office-fs-chip is-ok" data-ceo-jump="review">待验收 <strong>${reviewDone.length}</strong></button>` : ''}
            <button type="button" class="office-fs-chip ${g.blocked.length ? 'is-warn' : ''}" data-ceo-jump="blocked">需处理 <strong>${g.blocked.length}</strong></button>
            <button type="button" class="office-fs-chip ${g.done.length ? 'is-ok' : ''}" data-ceo-jump="done">已交付 <strong>${g.done.length}</strong></button>
          </div>
        </div>
        <div class="office-fs-right">
          <button type="button" class="btn-fs icon-label-btn" data-cmd="mode" data-key="session">${ICONS.chat}<span>会话</span></button>
          <button type="button" class="btn-fs icon-label-btn ${bpRunning ? 'is-active' : ''}" data-cmd="browserpool" data-key="antigravity">${ICONS.laptop}<span>浏览器${bpRunning ? ` (${bpRunning})` : ''}</span></button>
          <button type="button" class="btn-fs icon-label-btn ${ceoActive ? 'is-active' : ''}" data-office-fs-ceo="1">${ICONS.crown}<span>CEO 台</span></button>
          <button type="button" class="btn-fs icon-label-btn" data-cmd="page" data-key="skins">${ICONS.palette}<span>皮肤市场</span></button>
          <button type="button" class="btn-fs icon-label-btn ${officeState.diyMode ? 'is-active' : ''}" data-cmd="diyopen" aria-pressed="${Boolean(officeState.diyMode)}">${ICONS.paintRoller}<span>装修</span></button>
          <button type="button" class="btn-fs icon-label-btn" data-office-native-fs="1">${ICONS.expand}<span>${document.fullscreenElement ? '退出窗口全屏' : '窗口全屏'}</span></button>
          <button type="button" class="btn-fs icon-label-btn" data-office-fullscreen="exit">${ICONS.close}<span>退出全屏</span></button>
        </div>
      </header>`
    : '';

  const previewBanner = (officeState.previewSkin && !officeState.diyMode)
    ? `<div id="officeSkinPreviewBar" class="office-skin-preview-bar" role="region" aria-label="皮肤实时预览条">
        <div class="preview-bar-meta">
          <span class="pill-status pill-run">实时预览中</span>
          <strong>${esc(officeState.previewSkin.name)}</strong>
          <small class="hint">${esc(officeState.previewSkin.author?.name || '')}</small>
        </div>
        <div class="preview-bar-acts">
          <button type="button" class="btn-sm ${(officeState.previewSkinMode || 'visual') === 'visual' ? 'is-active' : ''}" data-skin-act="preview-mode:visual">保留现有工位</button>
          <button type="button" class="btn-sm ${officeState.previewSkinMode === 'full' ? 'is-active' : ''}" data-skin-act="preview-mode:full">预览推荐布局</button>
          <button type="button" class="btn-sm primary" data-skin-act="apply-${officeState.previewSkinMode === 'full' ? 'full' : 'visual'}:${esc(officeState.previewSkin.id)}">${officeState.previewSkinMode === 'full' ? '完整替换应用' : '应用皮肤（保留工位）'}</button>
          <button type="button" class="btn-sm" data-skin-act="fork:${esc(officeState.previewSkin.id)}">二创</button>
          <button type="button" class="btn-sm btn-ghost" data-skin-act="back-market">返回市场</button>
          <button type="button" class="btn-sm btn-ghost" data-skin-act="exit-preview">退出预览</button>
        </div>
      </div>`
    : '';

  const drawerEntering = Boolean(isFloat && (officeState.diyMode || officeState.floatDrawerOpen) && typeof document !== 'undefined' && !document.querySelector('.office-float-drawer'));
  const officeResizeHandleHtml = () => '<div class="ap-resize-handle is-right" data-resize-pane="office" role="separator" aria-orientation="vertical" aria-label="拖动调整右侧栏宽度，双击重置" tabindex="0"></div>';
  const attachOfficeDrawerResizeHandle = html => {
    const s = String(html || '');
    return s ? s.replace(/(<aside\b[^>]*>)/i, `$1${officeResizeHandleHtml()}`) : '';
  };
  const hasFloatOpen = Boolean(isFloat && (officeState.diyMode || officeState.floatDrawerOpen));
  const floatHtml = hasFloatOpen
    ? `<div class="office-float-drawer${drawerEntering ? ' is-entering' : ''}">${officeResizeHandleHtml()}${renderOfficeInspector(g, avail)}</div>`
    : '';

  const vpNow = officeState.viewport;
  const zoomPctNow = Math.round(clampOfficeZoom(vpNow?.zoom || 1) * 100);
  const hudTransformed = Math.abs((vpNow?.zoom || 1) - 1) > 0.015 || Math.hypot(vpNow?.panX || 0, vpNow?.panY || 0) > 6;
  const hudViewTools = !isFull
    ? `<span class="zoom-hud-sep" aria-hidden="true"></span>
       <button type="button" class="zoom-hud-btn ${officeState.drawerCollapsed ? '' : 'is-active'}" data-office-wide="1" data-tip="${officeState.drawerCollapsed ? '展开右侧栏' : '收起右侧栏'}" data-tip-pos="top" aria-label="${officeState.drawerCollapsed ? '展开右侧栏' : '收起右侧栏'}">${ICONS.sidebar}</button>`
      + `<button type="button" class="zoom-hud-btn" data-office-fullscreen="toggle" data-tip="全屏办公室 (F)" data-tip-pos="top" aria-label="全屏办公室">${ICONS.expand}</button>`
    : '';
  const zoomHudHtml = !officeState.briefingTaskId
    ? `<div id="officeZoomHud" class="office-zoom-hud desktop-only ${hudTransformed ? 'is-transformed' : ''}" role="toolbar" aria-label="画布缩放与视角控制">
        <button type="button" class="zoom-hud-btn" data-office-zoom="out" data-tip="缩小画布 (-)" data-tip-pos="top" aria-label="缩小画布">−</button>
        <button type="button" id="officeZoomPct" class="zoom-hud-pct" data-office-zoom="reset" data-tip="重置视角 (0)" data-tip-pos="top" aria-label="重置画布视角">${zoomPctNow}%</button>
        <button type="button" class="zoom-hud-btn" data-office-zoom="in" data-tip="放大画布 (+)" data-tip-pos="top" aria-label="放大画布">＋</button>
        ${hudViewTools}
      </div>`
    : '';

  return (isFull ? '' : renderOfficeTopbarHtml()) +
    `<div class="office-page ${atc ? 'theme-atc' : ''} ${isFull ? 'is-fullscreen' : ''}">
      ${fsBar}
      <div class="office-main ${isFloat ? 'is-wide' : ''} ${hasFloatOpen ? 'has-float-drawer' : ''}">
        <section class="office-stage-card">
          <div class="office-stage-viewport">
            <div class="office-canvas-frame">
              <canvas id="officeCanvas" width="${OFFICE_W}" height="${OFFICE_H}" aria-label="Veeco 像素办公室交互画布"></canvas>
            </div>
            ${previewBanner}
            ${renderOfficeBriefingBubble(g, avail)}
            ${renderOfficeOmniDock(avail)}
            ${zoomHudHtml}
          </div>
          ${pagerHtml}
        </section>
        ${isFloat ? '' : attachOfficeDrawerResizeHandle(renderOfficeInspector(g, avail))}
        ${floatHtml}
      </div>
      ${renderOfficeTheater(g, avail)}
    </div>`;
}

function patchOfficeInPlace() {
  if (typeof document === 'undefined' || page !== 'office') return false;
  if (officeState.diyMode || officeState.theaterOpen || officeState.briefingClosing || officeState.floatDrawerOpen || officeState.previewSkin) return false;
  if (document.getElementById('officeSkinPreviewBar')) return false;
  if (!document.getElementById('officeCanvas')) return false;
  const curPage = root?.querySelector('.office-page');
  const curMain = curPage?.querySelector('.office-main');
  if (!curPage || !curMain) return false;
  if (curPage.classList.contains('is-fullscreen') !== Boolean(officeState.fullStage)) return false;
  if (curMain.classList.contains('is-wide') !== isFloatInspector()) return false;

  const curBubble = document.getElementById('officeBriefingBubble');
  const curBid = curBubble?.dataset?.taskId || '';
  if (Boolean(curBubble) !== Boolean(officeState.briefingTaskId)) return false;
  if (curBubble && curBid !== officeState.briefingTaskId) return false;
  const curDock = document.getElementById('officeOmniDock');
  if (Boolean(curDock) !== Boolean(!officeState.briefingTaskId)) return false;

  if (typeof shell === 'function') shell();
  const tpl = document.createElement('template');
  tpl.innerHTML = officeView();
  const newTopbar = tpl.content.querySelector('.topbar');
  const curTopbar = root.querySelector('.topbar');
  if (Boolean(newTopbar) !== Boolean(curTopbar)) return false;
  if (newTopbar && curTopbar && curTopbar.innerHTML !== newTopbar.innerHTML) {
    curTopbar.innerHTML = newTopbar.innerHTML;
  }
  const newPage = tpl.content.querySelector('.office-page');
  if (!newPage) return false;
  if (curPage.className !== newPage.className) curPage.className = newPage.className;

  const newFsBar = newPage.querySelector('.office-fs-bar');
  const curFsBar = curPage.querySelector('.office-fs-bar');
  if (Boolean(newFsBar) !== Boolean(curFsBar)) return false;
  if (newFsBar && curFsBar && curFsBar.innerHTML !== newFsBar.innerHTML) {
    curFsBar.innerHTML = newFsBar.innerHTML;
  }

  const newPager = newPage.querySelector('.office-pager');
  const curPager = curPage.querySelector('.office-pager');
  if (Boolean(newPager) !== Boolean(curPager)) return false;
  if (newPager && curPager && curPager.innerHTML !== newPager.innerHTML) {
    curPager.innerHTML = newPager.innerHTML;
  }

  const curWide = curPage.querySelector('#officeZoomHud [data-office-wide]');
  const newWide = newPage.querySelector('#officeZoomHud [data-office-wide]');
  if (curWide && newWide) {
    curWide.className = newWide.className;
    curWide.title = newWide.title;
    curWide.setAttribute('aria-label', newWide.getAttribute('aria-label') || '');
  }

  const newBubble = newPage.querySelector('#officeBriefingBubble');
  if (Boolean(newBubble) !== Boolean(curBubble)) return false;
  if (curBubble && newBubble) {
    curBubble.className = newBubble.className.replace(/\bis-entering\b/g, '').trim();
    const curTitle = curBubble.querySelector('.briefing-title-wrap');
    const newTitle = newBubble.querySelector('.briefing-title-wrap');
    if (curTitle && newTitle && curTitle.innerHTML !== newTitle.innerHTML) {
      curTitle.innerHTML = newTitle.innerHTML;
    }
    const curActs = curBubble.querySelector('.briefing-head-acts');
    const newActs = newBubble.querySelector('.briefing-head-acts');
    if (curActs && newActs && curActs.innerHTML !== newActs.innerHTML) {
      curActs.innerHTML = newActs.innerHTML;
    }

    const curBody = curBubble.querySelector('.briefing-body');
    const newBody = newBubble.querySelector('.briefing-body');
    if (curBody && newBody) {
      const sKey = newBody.dataset.scrollKey || '';
      if (curBody.innerHTML !== newBody.innerHTML || curBody.dataset.scrollKey !== sKey) {
        const prevTop = curBody.scrollTop;
        const wasAtBottom = (curBody.scrollHeight - curBody.scrollTop - curBody.clientHeight) < 80;
        curBody.dataset.scrollKey = sKey;
        const curCfStream = curBody.querySelector(':scope > .cf-stream');
        const newCfStream = newBody.querySelector(':scope > .cf-stream');
        const patchedLive = Boolean(
          curCfStream
          && newCfStream
          && typeof patchLiveStreamChildrenInPlace === 'function'
          && patchLiveStreamChildrenInPlace(curCfStream, newCfStream, 'officeBriefingLiveDraft')
        );
        if (!patchedLive) {
          const openDetails = Array.from(curBody.querySelectorAll('details')).map(d => d.open);
          curBody.innerHTML = newBody.innerHTML;
          Array.from(curBody.querySelectorAll('details')).forEach((d, i) => {
            if (openDetails[i]) d.open = true;
          });
        }
        if (sKey && officeState.briefingScrolledKey !== sKey) {
          officeState.briefingScrolledKey = sKey;
          if (curBody.querySelector('[data-cf-supplement="1"]')) {
            curBody.scrollTop = curBody.scrollHeight;
          } else if (curBody.querySelector('.turn-history-thread')) {
            const curEl = curBody.querySelector('[data-cf-latest="1"]');
            if (curEl) {
              const delta = curEl.getBoundingClientRect().top - curBody.getBoundingClientRect().top;
              curBody.scrollTop = Math.max(0, curBody.scrollTop + delta - 12);
            }
          }
        } else {
          curBody.scrollTop = wasAtBottom ? curBody.scrollHeight : prevTop;
        }
      }
    }

    const curRail = curBubble.querySelector(':scope > .ap-turn-rail');
    const newRail = newBubble.querySelector(':scope > .ap-turn-rail');
    if (curRail && newRail) {
      if (curRail.innerHTML !== newRail.innerHTML) curRail.innerHTML = newRail.innerHTML;
    } else if (newRail && !curRail && curBody) {
      curBody.insertAdjacentElement('afterend', newRail.cloneNode(true));
    } else if (!newRail && curRail) {
      curRail.remove();
    }
    if (typeof bindTurnDotRails === 'function') bindTurnDotRails(curBubble);

    const curForm = curBubble.querySelector('#officeBriefingReplyForm');
    const newForm = newBubble.querySelector('#officeBriefingReplyForm');
    if (curForm && newForm) {
      curForm.classList.toggle('is-running-task', newForm.classList.contains('is-running-task'));
      curForm.classList.toggle('has-draft', newForm.classList.contains('has-draft'));
      curForm.dataset.taskStatus = newForm.dataset.taskStatus || '';
      curForm.dataset.taskLine = newForm.dataset.taskLine || '';
      const curAtt = curForm.querySelector('.briefing-att-strip');
      const newAtt = newForm.querySelector('.briefing-att-strip');
      const curTa = curForm.querySelector('#officeBriefingReplyInput');
      if (newAtt && curAtt) {
        if (curAtt.innerHTML !== newAtt.innerHTML) curAtt.innerHTML = newAtt.innerHTML;
      } else if (newAtt && !curAtt && curTa) {
        curForm.insertBefore(newAtt.cloneNode(true), curTa);
      } else if (!newAtt && curAtt) {
        curAtt.remove();
      }
      const newTa = newForm.querySelector('#officeBriefingReplyInput');
      if (curTa && newTa) {
        if (curTa.placeholder !== newTa.placeholder) curTa.placeholder = newTa.placeholder;
        if ((curTa.dataset.tabSuggestion || '') !== (newTa.dataset.tabSuggestion || '')) {
          if (newTa.dataset.tabSuggestion) curTa.dataset.tabSuggestion = newTa.dataset.tabSuggestion;
          else delete curTa.dataset.tabSuggestion;
        }
        if ((curTa.dataset.tabHintFp || '') !== (newTa.dataset.tabHintFp || '')) {
          if (newTa.dataset.tabHintFp) curTa.dataset.tabHintFp = newTa.dataset.tabHintFp;
          else delete curTa.dataset.tabHintFp;
        }
        if (typeof syncComposerTextareaHeight === 'function') {
          syncComposerTextareaHeight(curTa, { keepScrollPinned: false });
        }
      }
      const curLeft = curForm.querySelector('.briefing-composer-left');
      const newLeft = newForm.querySelector('.briefing-composer-left');
      if (curLeft && newLeft && curLeft.innerHTML !== newLeft.innerHTML) {
        curLeft.innerHTML = newLeft.innerHTML;
      }
      const curRight = curForm.querySelector('.briefing-composer-right');
      const newRight = newForm.querySelector('.briefing-composer-right');
      if (curRight && newRight && curRight.innerHTML !== newRight.innerHTML) {
        curRight.innerHTML = newRight.innerHTML;
      }
    }
  }

  if (curDock) {
    const curOmniForm = curDock.querySelector('#officeOmniForm');
    const newOmniForm = newPage.querySelector('#officeOmniForm');
    if (curOmniForm && newOmniForm) {
      curOmniForm.classList.toggle('is-running-task', newOmniForm.classList.contains('is-running-task'));
      curOmniForm.classList.toggle('has-draft', newOmniForm.classList.contains('has-draft'));
      const curStop = curOmniForm.querySelector('#officeOmniStop');
      const newStop = newOmniForm.querySelector('#officeOmniStop');
      const curRight = curOmniForm.querySelector('.omni-right');
      const curSend = curOmniForm.querySelector('#officeOmniSend');
      if (newStop && curStop) {
        curStop.dataset.key = newStop.dataset.key || '';
        curStop.dataset.tip = newStop.dataset.tip || '';
        curStop.setAttribute('aria-label', newStop.getAttribute('aria-label') || '');
      } else if (newStop && !curStop && curRight && curSend) {
        curRight.insertBefore(newStop.cloneNode(true), curSend);
      } else if (!newStop && curStop) {
        curStop.remove();
      }
    }
  }

  const curDrawer = curMain.querySelector(':scope > .office-drawer');
  const newDrawer = newPage.querySelector('.office-main > .office-drawer');
  if (Boolean(curDrawer) !== Boolean(newDrawer)) return false;
  if (curDrawer && newDrawer) {
    const activeInDrawer = document.activeElement && curDrawer.contains(document.activeElement) && document.activeElement.matches?.('input, textarea, [contenteditable="true"]');
    if (!activeInDrawer && curDrawer.innerHTML !== newDrawer.innerHTML) {
      const curScrollEl = curDrawer.querySelector('.office-drawer-body');
      const prevDrawerTop = curScrollEl ? curScrollEl.scrollTop : 0;
      const openDrawerDetails = Array.from(curDrawer.querySelectorAll('details')).map(d => d.open);
      curDrawer.innerHTML = newDrawer.innerHTML;
      Array.from(curDrawer.querySelectorAll('details')).forEach((d, i) => {
        if (openDrawerDetails[i]) d.open = true;
      });
      const nextScrollEl = curDrawer.querySelector('.office-drawer-body');
      if (nextScrollEl) nextScrollEl.scrollTop = prevDrawerTop;
    }
  }

  if (typeof updateLiveClocks === 'function') updateLiveClocks();
  if (typeof syncAllApPickers === 'function') syncAllApPickers(curPage);
  if (typeof syncTaskEventStream === 'function') syncTaskEventStream();
  return true;
}

/* ============================================================================
   Delegated DOM Event Listeners for Office & 5-Tab DIY Designer
   ============================================================================ */

document.addEventListener('click', ev => {
  if (page !== 'office') return;

  if (ev.target.classList.contains('office-theater-backdrop')) {
    officeState.theaterOpen = false;
    render();
    return;
  }

  const theaterBtn = ev.target.closest('[data-office-theater]');
  if (theaterBtn) {
    const mode = theaterBtn.dataset.officeTheater;
    officeState.theaterOpen = mode === 'open';
    if (officeState.theaterOpen && officeState.selected?.id) {
      officeState.theaterTab = 'result';
      fetchOfficeTaskDetail(officeState.selected.id);
      if (officeState.taskDetail?.id === officeState.selected.id) editingTask = officeState.taskDetail;
    }
    render();
    return;
  }

  const rTabBtn = ev.target.closest('[data-office-rtab]');
  if (rTabBtn) {
    officeState.resultTab = rTabBtn.dataset.officeRtab || 'summary';
    render();
    return;
  }

  const tTabBtn = ev.target.closest('[data-office-ttab]');
  if (tTabBtn) {
    officeState.theaterTab = tTabBtn.dataset.officeTtab || 'result';
    render();
    return;
  }

  if (ev.target.closest('[data-omni-pick]')) {
    const dock = ev.target.closest('#officeOmniDock');
    if (dock) dock.classList.add('is-focused');
    document.getElementById('officeOmniFile')?.click();
    return;
  }
  const rmAttBtn = ev.target.closest('[data-omni-rm]');
  if (rmAttBtn) {
    const aid = rmAttBtn.dataset.omniRm;
    officeState.omniAttachments = (officeState.omniAttachments || []).filter(a => a.id !== aid);
    render();
    return;
  }
  if (ev.target.closest('[data-briefing-pick]')) {
    document.getElementById('officeBriefingFile')?.click();
    return;
  }
  const rmBriefBtn = ev.target.closest('[data-briefing-rm]');
  if (rmBriefBtn) {
    const aid = rmBriefBtn.dataset.briefingRm;
    const bTid = String(officeState.briefingTaskId || '');
    if (bTid && typeof removeComposerAttachment === 'function') {
      removeComposerAttachment('briefing', aid, bTid);
      officeState.briefingAttachments = [...(getComposerAttBucket('briefing', bTid).items || [])];
    } else {
      officeState.briefingAttachments = (officeState.briefingAttachments || []).filter(a => a.id !== aid);
      render();
    }
    return;
  }
  if (ev.target.closest('[data-omni-toggle]')) {
    officeState.omniCollapsed = !officeState.omniCollapsed;
    render();
    if (!officeState.omniCollapsed) {
      document.getElementById('officeOmniInput')?.focus({ preventScroll: true });
    }
    return;
  }

  const ceoJump = ev.target.closest('[data-ceo-jump]');
  if (ceoJump) {
    const kind = ceoJump.dataset.ceoJump;
    const g = groups();
    const map = {
      candidate: ['candidate', g.candidates[0]],
      active: ['task', g.active[0]],
      review: ['done', g.done.find(t => !t.acked_at) || g.done[0]],
      blocked: ['task', g.blocked[0]],
      done: ['done', g.done[0]],
    };
    const [selKind, first] = map[kind] || [];
    if (first) selectOfficeItem(selKind, first.id);
    else if (kind === 'candidate') {
      if (isFloatInspector()) {
        officeState.diyMode = false;
        officeState.selected = { kind: 'ceo', id: 'ceo' };
        officeState.floatDrawerOpen = true;
        if (typeof setCtxPanelOpen === 'function' && isCtxPanelOpen()) setCtxPanelOpen(false);
        render();
      }
      document.getElementById('ceoDispatchInput')?.focus();
      toast('收件箱已清空，可直接下方收集整理并下发');
    } else toast('该队列当前为空');
    return;
  }

  if (ev.target.closest('[data-office-wide]')) {
    officeState.drawerCollapsed = !officeState.drawerCollapsed;
    officeState.floatDrawerOpen = false;
    if (!officeState.drawerCollapsed && typeof setCtxPanelOpen === 'function' && isCtxPanelOpen()) setCtxPanelOpen(false);
    render();
    return;
  }
  const fsBtn = ev.target.closest('[data-office-fullscreen]');
  if (fsBtn) {
    toggleOfficeFullscreen(fsBtn.dataset.officeFullscreen === 'exit' ? false : null);
    return;
  }
  const zoomBtn = ev.target.closest('[data-office-zoom]');
  if (zoomBtn) {
    const actZ = zoomBtn.dataset.officeZoom;
    if (actZ === 'in') zoomOfficeBy(1.22);
    else if (actZ === 'out') zoomOfficeBy(1 / 1.22);
    else if (actZ === 'reset') resetOfficeViewport(false);
    return;
  }
  if (ev.target.closest('[data-office-fs-ceo]')) {
    if (page === 'skins') page = 'office';
    if (!isFloatInspector()) {
      officeState.diyMode = false;
      officeState.ceoTab = 'dispatch';
      officeState.selected = { kind: 'ceo', id: 'ceo' };
      render();
      return;
    }
    const ceoAlreadyOpen = officeState.floatDrawerOpen && !officeState.diyMode && (!officeState.selected || officeState.selected.kind === 'ceo');
    if (ceoAlreadyOpen) {
      officeState.floatDrawerOpen = false;
    } else {
      officeState.diyMode = false;
      officeState.ceoTab = 'dispatch';
      officeState.selected = { kind: 'ceo', id: 'ceo' };
      officeState.floatDrawerOpen = true;
      if (typeof setCtxPanelOpen === 'function' && isCtxPanelOpen()) setCtxPanelOpen(false);
    }
    render();
    return;
  }
  if (ev.target.closest('[data-office-native-fs]')) {
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    } else if (document.documentElement.requestFullscreen) {
      document.documentElement.requestFullscreen().catch(() => toast('当前环境不支持浏览器窗口全屏'));
    }
    return;
  }

  const pageBtn = ev.target.closest('[data-office-page]');
  if (pageBtn && !pageBtn.disabled) {
    officeState.stationPage = Number(pageBtn.dataset.officePage || 0);
    render();
    return;
  }

  const selBtn = ev.target.closest('[data-office-select]');
  if (selBtn) {
    const [rawKind, id] = selBtn.dataset.officeSelect.split(':');
    const norm = rawKind === 'done' ? 'task' : (rawKind === 'candidates' ? 'candidate' : rawKind);
    if (!officeState.fullStage && officeState.drawerCollapsed && ['task', 'candidate'].includes(norm) && typeof openSession === 'function') {
      openSession(norm, id);
    } else {
      selectOfficeItem(rawKind === 'candidates' ? 'candidate' : rawKind, id);
    }
    return;
  }
  if (ev.target.closest('[data-office-clear]')) {
    officeState.selected = null;
    officeState.preferredSlotIdx = null;
    officeState.theaterOpen = false;
    officeState.floatDrawerOpen = false;
    render();
    return;
  }
  if (ev.target.closest('[data-office-skin]')) {
    if (page === 'skins') page = 'office';
    const cur = activeOfficeLayout();
    const targetTheme = cur.theme === 'atc-deck' ? 'warm-oak' : 'atc-deck';
    const next = cloneObj(cur);
    next.theme = targetTheme;
    next.floor = OFFICE_THEMES[targetTheme].floor;
    next.wall = OFFICE_THEMES[targetTheme].wall;
    next.skin_id = 'builtin-' + targetTheme;
    next.skin_palette = null;
    if (officeState.diyMode) {
      pushDiyUndo();
      officeState.diyDraft = next;
      render();
    } else {
      api('/api/office/layout', { scope: officeScope(), previous_version: currentSavePreviousVersion(), layout: next })
        .then(res => {
          if (res.office_layouts) data.office_layouts = res.office_layouts;
          toast(`已切换并保存：${OFFICE_THEMES[targetTheme].name}`);
          render();
        })
        .catch(err => toast(err.message || '切换失败'));
    }
    return;
  }
  if (ev.target.closest('[data-office-briefing="close"]')) {
    closeOfficeBriefing();
    return;
  }

  if (ev.target.closest('[data-office-next-review]')) {
    if (page === 'skins') page = 'office';
    const reviewList = groups().done.filter(t => !t.acked_at);
    if (!reviewList.length) {
      toast('当前没有待验收的交付任务');
      return;
    }
    const curId = officeState.briefingTaskId || officeState.selected?.id;
    const idx = reviewList.findIndex(t => curId === t.id);
    const nextItem = reviewList[(idx + 1) % reviewList.length];
    if (isFloatInspector()) {
      openOfficeBriefing(nextItem.id);
    } else {
      selectOfficeItem('done', nextItem.id);
    }
    return;
  }
  if (ev.target.closest('[data-office-next-alert]')) {
    if (page === 'skins') page = 'office';
    const g = groups();
    const alerts = [...g.blocked.map(t => ['task', t.id]), ...g.candidates.map(c => ['candidate', c.id])];
    if (!alerts.length) {
      toast('当前工作室运行平稳，暂无待确认或异常任务。');
      return;
    }
    const idx = alerts.findIndex(([, id]) => officeState.selected?.id === id);
    const [nextKind, nextId] = alerts[(idx + 1) % alerts.length];
    selectOfficeItem(nextKind, nextId);
    return;
  }

  const diyBtn = ev.target.closest('[data-diy]');
  if (!diyBtn) return;
  const spec = diyBtn.dataset.diy;
  const [act, ...rest] = spec.split(':');
  const val = rest.join(':');
  const draft = officeState.diyDraft;

  if (act === 'exit') { exitDiyMode(); return; }
  if (act === 'save') { saveDiyLayout(false); return; }
  if (act === 'reset') { saveDiyLayout(true); return; }
  if (act === 'undo') { undoDiy(); return; }
  if (act === 'redo') { redoDiy(); return; }
  if (!draft) return;

  if (act === 'tab') { officeState.diyTab = val; officeState.diyMoveStation = ''; render(); return; }
  if (act === 'theme' && OFFICE_THEMES[val]) {
    pushDiyUndo();
    draft.theme = val;
    draft.floor = OFFICE_THEMES[val].floor;
    draft.wall = OFFICE_THEMES[val].wall;
    draft.skin_id = 'builtin-' + val;
    draft.skin_palette = null;
    render();
    return;
  }
  if (act === 'resetpalette') {
    pushDiyUndo();
    draft.skin_palette = null;
    render();
    toast('已重置为当前预设主题配色');
    return;
  }
  if (act === 'lighting') { pushDiyUndo(); draft.lighting = val; render(); return; }
  if (act === 'tool') { officeState.diyActiveTool = val; render(); return; }
  if (act === 'focusdecor') {
    const found = (draft.decor || []).find(d => d.id === val);
    if (found) {
      officeState.diySelectedDecorId = found.id;
      const sp = decorSpecOf(draft, found.kind);
      triggerDiyPulse(found.gx, found.gy, 1, 1, sp?.label || '');
      focusOfficeWorldPoint(found.gx * CELL + 20, found.gy * CELL + 20);
      render();
    }
    return;
  }
  if (act === 'rmdecor') {
    pushDiyUndo();
    draft.decor = (draft.decor || []).filter(d => d.id !== val);
    render();
    return;
  }

  // Station Pool actions
  if (act === 'addstation') {
    if (addDiyStation(draft)) render();
    return;
  }
  if (act === 'togglezone') {
    if (toggleDiyCampusZone(draft, val)) render();
    return;
  }
  if (act === 'editstation') {
    officeState.diyEditStation = val;
    officeState.diyMoveStation = '';
    const st = (draft.stations || []).find(s => s.id === val);
    if (st) {
      triggerDiyPulse(st.gx, st.gy, 4, 3, st.label);
      focusOfficeWorldPoint(st.gx * CELL + 80, st.gy * CELL + 60);
    }
    render();
    return;
  }
  if (act === 'movestation') {
    officeState.diyMoveStation = officeState.diyMoveStation === val ? '' : val;
    const st = (draft.stations || []).find(s => s.id === val);
    if (st && officeState.diyMoveStation) {
      focusOfficeWorldPoint(st.gx * CELL + 80, st.gy * CELL + 60);
    }
    render();
    return;
  }
  if (act === 'nudgestation') {
    const [dx, dy] = val.split(',').map(Number);
    const cur = (draft.stations || []).find(s => s.id === officeState.diyEditStation);
    if (!cur) return;
    const nx = cur.gx + dx, ny = cur.gy + dy;
    if (nx < 5 || nx > 19 || ny < 2 || ny > 9) { toast('已到工作区边界'); return; }
    if (isStationOverlap(draft.stations, cur.id, nx, ny)) { toast('与另一工位重叠，请换方向'); return; }
    pushDiyUndo();
    cur.gx = nx; cur.gy = ny;
    triggerDiyPulse(nx, ny, 4, 3, cur.label);
    focusOfficeWorldPoint(nx * CELL + 80, ny * CELL + 60);
    render();
    return;
  }
  if (act === 'rmstation') {
    if ((draft.stations || []).length <= 2) { toast('至少保留 2 个公共工位'); return; }
    pushDiyUndo();
    draft.stations = draft.stations.filter(s => s.id !== val);
    officeState.diyEditStation = draft.stations[0]?.id || '';
    officeState.diyMoveStation = '';
    render();
    return;
  }

  // Executive & Engine Team Profile actions
  if (act === 'editprofile') {
    officeState.diyEditProfile = val;
    render();
    return;
  }
  if (act === 'styleidx') {
    pushDiyUndo();
    diyProfileTarget(draft, officeState.diyEditProfile || 'ceo').style_idx = Number(val) % 3;
    render();
    return;
  }
  if (act === 'shirt') {
    pushDiyUndo();
    diyProfileTarget(draft, officeState.diyEditProfile || 'ceo').shirt = val;
    render();
    return;
  }

  if (act === 'exportskin' && typeof buildCurrentSkinPack === 'function' && typeof downloadSkinPackFile === 'function') {
    const f = document.getElementById('skinPublishForm');
    const pack = buildCurrentSkinPack(draft, f ? {
      name: f.elements.name?.value,
      summary: f.elements.summary?.value,
      category: f.elements.category?.value,
      tags: f.elements.tags?.value,
      author: f.elements.author?.value,
      include_layout: Boolean(f.elements.include_layout?.checked),
    } : {});
    downloadSkinPackFile(pack);
    toast('已导出开放皮肤包 (.apliot-skin.json)');
    return;
  }
  if (act === 'copyjson') {
    const curText = document.getElementById('diyBlueprintBox')?.value || JSON.stringify(draft, null, 2);
    navigator.clipboard.writeText(curText)
      .then(() => toast('已复制办公室皮肤/蓝图 JSON'))
      .catch(() => toast('请手动复制下方文本框内容'));
    return;
  }
  if (act === 'importjson') {
    const box = document.getElementById('diyBlueprintBox');
    try {
      const parsed = JSON.parse(box?.value || '');
      if (parsed && parsed.format === (globalThis.OFFICE_SKIN_PACK_FORMAT || 'apliot.skin-pack.v1') && typeof buildPreviewLayout === 'function') {
        pushDiyUndo();
        officeState.diyDraft = buildPreviewLayout(draft, parsed, parsed.include_layout === false ? 'visual' : 'full');
        toast('已应用开放皮肤包到实时预览，点「保存装修」后生效');
        render();
        return;
      }
      if (!parsed || typeof parsed !== 'object' || (!parsed.stations && !parsed.desks)) {
        throw new Error('缺少 stations / desks 或 palette 字段');
      }
      pushDiyUndo();
      officeState.diyDraft = normalizeLayoutShape(parsed);
      toast('已应用蓝图到实时预览，点「保存装修」后生效');
      render();
    } catch (e) {
      toast('JSON 格式有误：' + (e.message || '请检查'));
    }
  }
});

document.addEventListener('change', async ev => {
  if (page !== 'office') return;
  if (ev.target.id === 'officeOmniEnv') {
    const val = String(ev.target.value || 'local');
    if (val === '__browser_pool__') {
      ev.target.value = officeState.omniEnv || 'local';
      if (typeof syncApPickerButton === 'function') syncApPickerButton(ev.target);
      if (typeof openBrowserLiveModal === 'function') await openBrowserLiveModal('antigravity');
      return;
    }
    officeState.omniFocused = true;
    officeState.omniEnv = val;
    if (val === 'computer_use' && officeState.omniMode === 'sandbox') officeState.omniMode = 'turbo';
    render();
    return;
  }
  if (ev.target.id === 'officeOmniFile') {
    if (ev.target.files?.length) uploadOfficeImageFiles(ev.target.files, 'omni');
    ev.target.value = '';
    return;
  }
  if (ev.target.id === 'officeBriefingFile') {
    const bForm = document.getElementById('officeBriefingReplyForm');
    if (ev.target.files?.length) uploadOfficeImageFiles(ev.target.files, 'briefing', bForm?.dataset.taskLine || '');
    ev.target.value = '';
    return;
  }
  if (ev.target.id === 'briefingReplyMode') {
    officeState.briefingReplyMode = ev.target.value || 'turbo';
    render();
    return;
  }
  if (ev.target.id === 'officeOmniAgent') {
    officeState.omniFocused = true;
    officeState.omniAgent = ev.target.value || 'auto';
    if (officeState.omniParams) officeState.omniParams.model = '';
    if (officeState.omniAgent === 'local') {
      if (officeState.omniMode === 'computer_use') officeState.omniMode = 'turbo';
    } else if (officeState.omniMode === 'computer_use' && !isComputerUseSupported(officeState.omniAgent)) {
      officeState.omniMode = 'turbo';
    }
    render();
    return;
  }
  if (ev.target.id === 'officeOmniMode') {
    officeState.omniFocused = true;
    officeState.omniMode = ev.target.value || 'turbo';
    if (officeState.omniMode === 'sandbox' && officeState.omniEnv === 'computer_use') {
      officeState.omniEnv = 'local';
    } else if (officeState.omniMode === 'computer_use') {
      if (!isComputerUseSupported(officeState.omniAgent)) officeState.omniAgent = 'auto';
    }
    render();
    return;
  }
  if (ev.target.id === 'officeOmniLine') {
    const prevLine = selectedOmniLine();
    const nextLine = String(ev.target.value || '');
    if (nextLine === '__new_project__') {
      ev.target.value = prevLine;
      if (typeof syncApPickerButton === 'function') syncApPickerButton(ev.target);
      if (typeof openLineModal === 'function') openLineModal(null);
      return;
    }
    officeState.omniFocused = true;
    if (nextLine !== prevLine && (officeState.omniAttachments || []).length) {
      officeState.omniAttachments = [];
      toast('已切换项目并清空原附带图片');
    }
    officeState.omniLine = nextLine;
    if (nextLine && line && line !== nextLine) line = nextLine;
    else if (!nextLine && line) line = '';
    if (typeof resolveDefaultExecForLine === 'function') {
      const resolved = resolveDefaultExecForLine(nextLine);
      if (resolved && resolved.agent) {
        officeState.omniAgent = resolved.agent;
        officeState.omniParams = { ...(resolved.params || {}) };
      }
    } else {
      const targetObj = nextLine ? data?.lines?.find(x => x.id === nextLine) : null;
      const ctx = targetObj?.context || {};
      if (ctx.default_agent) {
        const avail = engineAvailability();
        if (ctx.default_agent === 'auto' || avail[ctx.default_agent]) {
          officeState.omniAgent = ctx.default_agent;
          officeState.omniParams = { ...(ctx.default_model_params || {}) };
        }
      }
    }
    render();
    return;
  }
  if (ev.target.id === 'officeOmniGitMode') {
    const targetLineId = selectedOmniLine();
    const activeObj = targetLineId ? (data?.lines || []).find(l => l.id === targetLineId) : null;
    const prevMode = activeObj?.context?.git_mode || 'direct';
    const val = String(ev.target.value || 'direct');
    if (val === '__line_cfg__') {
      ev.target.value = prevMode;
      if (typeof syncApPickerButton === 'function') syncApPickerButton(ev.target);
      if (activeObj && typeof openLineModal === 'function') openLineModal(activeObj);
      return;
    }
    if (!activeObj?.context?.root_path || !['direct', 'serial', 'readonly'].includes(val)) return;
    try {
      const res = await api('/api/line/context', { line: activeObj.id, root_path: activeObj.context.root_path, git_mode: val });
      if (res?.context) activeObj.context = { ...activeObj.context, ...res.context };
      if (typeof ctxLineDetailCache !== 'undefined') ctxLineDetailCache.delete(activeObj.id);
      data = await api('/api/state');
      officeState.omniFocused = true;
      render();
      toast(val === 'serial' ? '已切换为串行保护模式' : (val === 'readonly' ? '已切换为仅只读访问' : '已切换为直接执行'));
    } catch (err) {
      ev.target.value = prevMode;
      if (typeof syncApPickerButton === 'function') syncApPickerButton(ev.target);
      toast(err?.message || '切换目录模式失败');
    }
    return;
  }
  if (!officeState.diyMode || !officeState.diyDraft) return;
  const draft = officeState.diyDraft;
  const selType = ev.target.dataset?.diySelect;
  if (selType === 'floor') { pushDiyUndo(); draft.floor = ev.target.value; render(); }
  else if (selType === 'wall') { pushDiyUndo(); draft.wall = ev.target.value; render(); }
  else if (selType === 'petKind') {
    pushDiyUndo();
    const val = ev.target.value;
    draft.pet = draft.pet || { enabled: true, kind: 'orange-cat', name: '团子' };
    draft.pet.enabled = val !== 'none';
    draft.pet.kind = val;
    render();
  } else if (selType === 'accessory') {
    pushDiyUndo();
    diyProfileTarget(draft, officeState.diyEditProfile || 'ceo').accessory = ev.target.value;
    render();
  } else if (selType === 'action') {
    pushDiyUndo();
    diyProfileTarget(draft, officeState.diyEditProfile || 'ceo').action = ev.target.value;
    render();
  } else if (selType && selType.startsWith('zoneKind:')) {
    const zid = selType.slice(9);
    const z = (draft.zones || []).find(item => item.id === zid);
    if (z && OFFICE_ZONE_KINDS[ev.target.value]) {
      pushDiyUndo();
      z.kind = ev.target.value;
      render();
    }
  }
});

document.addEventListener('input', ev => {
  if (page !== 'office') return;
  if (ev.target.id === 'officeOmniInput') {
    officeState.omniDraft = ev.target.value;
    const form = ev.target.closest('#officeOmniForm');
    if (form) form.classList.toggle('has-draft', Boolean(ev.target.value.trim() || (officeState.omniAttachments || []).length));
    return;
  }
  if (ev.target.id === 'officeBriefingReplyInput') {
    officeState.briefingReplyDraft = ev.target.value;
    const form = ev.target.closest('#officeBriefingReplyForm');
    if (form) form.classList.toggle('has-draft', Boolean(ev.target.value.trim() || (officeState.briefingAttachments || []).length));
    return;
  }
  if (!officeState.diyMode || !officeState.diyDraft) return;
  if (ev.target.id === 'diyPetName') {
    officeState.diyDraft.pet = officeState.diyDraft.pet || { enabled: true, kind: 'orange-cat', name: '团子' };
    officeState.diyDraft.pet.name = ev.target.value.slice(0, 16);
  } else if (ev.target.id === 'diyProfileAlias') {
    diyProfileTarget(officeState.diyDraft, officeState.diyEditProfile || 'ceo').alias = ev.target.value.slice(0, 24);
  } else if (ev.target.id === 'diyStationLabel') {
    const cur = (officeState.diyDraft.stations || []).find(s => s.id === officeState.diyEditStation);
    if (cur) cur.label = ev.target.value.slice(0, 16);
  } else if (ev.target.dataset?.diyZoneLabel) {
    const zid = ev.target.dataset.diyZoneLabel;
    const z = (officeState.diyDraft.zones || []).find(item => item.id === zid);
    if (z) z.label = ev.target.value.slice(0, 16);
  }
});

document.addEventListener('paste', ev => {
  if (page !== 'office') return;
  const el = ev.target instanceof Element ? ev.target : null;
  let targetKind = '';
  if (el?.id === 'officeBriefingReplyInput' || el?.closest?.('#officeBriefingReplyForm')) {
    targetKind = 'briefing';
  } else if (el?.id === 'officeOmniInput' || el?.closest?.('#officeOmniForm') || el?.closest?.('#officeOmniDock')) {
    targetKind = 'omni';
  } else if (!officeState.diyMode && !(typeof modal !== 'undefined' && modal?.open) && !(typeof settingsOpen !== 'undefined' && settingsOpen)) {
    const tag = el?.tagName;
    if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT' && !el?.isContentEditable && !document.getElementById('officeComposerForm')) {
      if (document.getElementById('officeBriefingReplyForm')) targetKind = 'briefing';
      else if (document.getElementById('officeOmniForm')) targetKind = 'omni';
    }
  }
  if (!targetKind) return;
  const isBrief = targetKind === 'briefing';
  const bForm = isBrief ? document.getElementById('officeBriefingReplyForm') : null;
  const targetLine = isBrief ? (bForm?.dataset.taskLine || '') : activeOmniLine();
  const targetTaskId = isBrief ? (bForm?.dataset.taskId || officeState.briefingTaskId || '') : '';
  const focusId = isBrief ? 'officeBriefingReplyInput' : 'officeOmniInput';
  if (typeof handleComposerPasteEvent === 'function') {
    handleComposerPasteEvent(ev, {
      scope: isBrief ? 'briefing' : 'omni',
      line: targetLine,
      taskId: targetTaskId,
      focusId,
      targetEl: el,
      uploadFilesFn: files => uploadOfficeImageFiles(files, isBrief ? 'briefing' : 'omni', isBrief ? (bForm?.dataset.taskLine || '') : ''),
      onUploadedAttachments: items => {
        const maxAtts = typeof CHAT_MAX_ATTACHMENTS === 'number' ? CHAT_MAX_ATTACHMENTS : 12;
        if (isBrief) {
          const cur = (targetTaskId && typeof getComposerAttBucket === 'function')
            ? (getComposerAttBucket('briefing', targetTaskId).items || [])
            : (officeState.briefingAttachments || []);
          const left = Math.max(0, maxAtts - cur.length);
          const next = items.slice(0, left);
          for (const item of next) {
            if (targetTaskId && typeof addComposerAttachment === 'function') {
              addComposerAttachment('briefing', item, targetTaskId, targetLine);
            } else {
              officeState.briefingAttachments = officeState.briefingAttachments || [];
              officeState.briefingAttachments.push(item);
            }
          }
          if (targetTaskId && typeof getComposerAttBucket === 'function') {
            officeState.briefingAttachments = [...(getComposerAttBucket('briefing', targetTaskId).items || [])];
          }
          render();
          return next.length;
        }
        officeState.omniAttachments = officeState.omniAttachments || [];
        const left = Math.max(0, maxAtts - officeState.omniAttachments.length);
        const next = items.slice(0, left);
        officeState.omniAttachments.push(...next);
        render();
        return next.length;
      },
    });
    return;
  }
  const files = typeof extractClipboardImageFiles === 'function'
    ? extractClipboardImageFiles(ev.clipboardData)
    : Array.from(ev.clipboardData?.items || []).filter(it => it.kind === 'file' && it.type.startsWith('image/')).map(it => it.getAsFile()).filter(Boolean);
  if (files.length) {
    ev.preventDefault();
    uploadOfficeImageFiles(files, isBrief ? 'briefing' : 'omni', bForm?.dataset.taskLine || '');
  }
});

document.addEventListener('dragover', ev => {
  if (page !== 'office') return;
  const host = ev.target?.closest?.('#officeOmniDock,#officeBriefingReplyForm');
  if (!host) return;
  const types = Array.from(ev.dataTransfer?.types || []);
  if (types.includes('Files') || types.includes('text/uri-list')) {
    ev.preventDefault();
    host.classList.add('is-dragover');
  }
});

document.addEventListener('dragleave', ev => {
  if (page !== 'office') return;
  const host = ev.target?.closest?.('#officeOmniDock,#officeBriefingReplyForm');
  if (host && !host.contains(ev.relatedTarget)) {
    host.classList.remove('is-dragover');
  }
});

document.addEventListener('drop', ev => {
  if (page !== 'office') return;
  const host = ev.target?.closest?.('#officeOmniDock,#officeBriefingReplyForm');
  if (!host) return;
  host.classList.remove('is-dragover');
  const isBrief = host.id === 'officeBriefingReplyForm';
  if (typeof handleComposerDropEvent === 'function') {
    handleComposerDropEvent(ev, {
      scope: isBrief ? 'briefing' : 'omni',
      line: isBrief ? (host.dataset.taskLine || '') : activeOmniLine(),
      taskId: isBrief ? (host.dataset.taskId || officeState.briefingTaskId || '') : '',
      focusId: isBrief ? 'officeBriefingReplyInput' : 'officeOmniInput',
      uploadFilesFn: files => uploadOfficeImageFiles(files, isBrief ? 'briefing' : 'omni', isBrief ? (host.dataset.taskLine || '') : ''),
    });
    return;
  }
  const files = typeof extractDropImageFiles === 'function'
    ? extractDropImageFiles(ev.dataTransfer)
    : Array.from(ev.dataTransfer?.files || []).filter(f => f.type.startsWith('image/'));
  if (files.length) {
    ev.preventDefault();
    uploadOfficeImageFiles(files, isBrief ? 'briefing' : 'omni', isBrief ? (host.dataset.taskLine || '') : '');
  }
});

document.addEventListener('fullscreenchange', () => {
  if (document.fullscreenElement) {
    officeState.wasNativeFs = true;
    if (page === 'office' && officeState.fullStage) render();
  } else if (officeState.wasNativeFs) {
    officeState.wasNativeFs = false;
    if (page === 'office' && officeState.fullStage) {
      officeState.fullStage = false;
      render();
    }
  }
});

document.addEventListener('focusin', ev => {
  const dock = ev.target?.closest?.('#officeOmniDock');
  if (dock && !ev.target?.closest?.('[data-omni-toggle]')) {
    officeState.omniFocused = true;
    dock.classList.add('is-focused');
  }
});

document.addEventListener('focusout', ev => {
  const dock = ev.target?.closest?.('#officeOmniDock');
  if (!dock) return;
  requestAnimationFrame(() => {
    const cur = document.getElementById('officeOmniDock');
    if (!cur) return;
    const pop = document.getElementById('apPopover');
    const stillInside = document.activeElement && cur.contains(document.activeElement);
    if (!stillInside && !pop) {
      officeState.omniFocused = false;
      cur.classList.remove('is-focused');
    }
  });
});

document.addEventListener('dblclick', ev => {
  if (page !== 'office') return;
  const row = ev.target.closest?.('[data-office-dbl]');
  const spec = row?.dataset?.officeDbl;
  if (!spec) return;
  const [kind, id] = spec.split(':');
  if (kind && id) selectOfficeItem(kind, id, true);
});

if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', () => saveCampusActors(officeScope(), true));
  window.addEventListener('beforeunload', () => saveCampusActors(officeScope(), true));
  window.officeCampusPathApi = {
    buildCampusPath,
    stepCampusActor,
    collectCampusHangoutSpots,
    collectPetCampusSpots,
    assignBrowserSlotsToStations,
    saveCampusActors,
    zoneOfWorldPoint,
    getBrowserThumbs: () => OFFICE_BROWSER_THUMBS,
    getState: () => ({
      roster: (officeState.idleRoster || []).map(a => ({
        id: a.id, eng: a.eng, zoneId: a.zoneId, spotId: a.spotId,
        x: a.x, y: a.y, tx: a.tx, ty: a.ty, moving: a.moving,
        nextSwitchAt: a.nextSwitchAt, activeMood: a.activeMood, effectiveMood: a.effectiveMood,
      })),
      pet: {
        x: officeState.pet.x, y: officeState.pet.y, tx: officeState.pet.tx, ty: officeState.pet.ty,
        spotId: officeState.pet.spotId, zoneId: officeState.pet.zoneId,
        state: officeState.pet.state, moving: officeState.pet.moving,
        happyUntil: officeState.pet.happyUntil, nextSwitchAt: officeState.pet.nextSwitchAt,
      },
    }),
  };
}
