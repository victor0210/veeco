'use strict';

(function initApliotI18n(globalScope) {
  const STORAGE_KEY = 'apliot_locale';
  const SUPPORTED_LOCALES = [
    { id: 'zh-CN', label: '简体中文', badge: '默认' },
    { id: 'en', label: 'English', badge: 'Preview' },
  ];

  const MESSAGES = {
    'zh-CN': {
      'app.name': 'Veeco',
      'nav.office': '像素办公室',
      'nav.skins': '皮肤市场',
      'nav.agent': 'Agent 工作台',
      'nav.today': '我的待办',
      'nav.team': '团队协作',
      'nav.schedules': '定时任务',
      'nav.projects': '目标',
      'nav.skills': 'Skills',
      'nav.knowledge': '知识库',
      'nav.usage': '用量',
      'nav.settings': '接入与设置',
      'sidebar.newSession': '新会话',
      'sidebar.newSessionShort': '新会话',
      'sidebar.newSessionTitle': '开启新会话',
      'sidebar.sessions': '对话会话',
      'sidebar.pinned': '置顶',
      'sidebar.projects': '项目',
      'sidebar.recents': '最近',
      'sidebar.recentTasks': '最近任务',
      'sidebar.priority': '优先关注',
      'sidebar.today': '今天',
      'sidebar.yesterday': '昨天',
      'sidebar.prev7Days': '近 7 天',
      'sidebar.weekday.0': '周日',
      'sidebar.weekday.1': '周一',
      'sidebar.weekday.2': '周二',
      'sidebar.weekday.3': '周三',
      'sidebar.weekday.4': '周四',
      'sidebar.weekday.5': '周五',
      'sidebar.weekday.6': '周六',
      'sidebar.earlier': '更早',
      'sidebar.archived': '已归档',
      'sidebar.pinEmptyHint': '点项目或会话 ··· 可置顶',
      'sidebar.allProjectsPinned': '全部项目已置顶',
      'sidebar.recentsEmpty': '暂无最近会话',
      'sidebar.emptyThreads': '点上方新会话开始交谈',
      'sidebar.pending': '待确认',
      'sidebar.blocked': '需处理',
      'sidebar.emptyTasks': '暂无任务',
      'sidebar.jumpTitle': '快速跳转 (⌘K)',
      'sidebar.jumpAria': '快速跳转',
      'sidebar.connectMobile': '手机连接',
      'sidebar.online': '服务在线',
      'sidebar.connecting': '连接中',
      'agent.heroTitle': '你好，接下来推进什么？',
      'agent.localHost': '本机电脑',
      'agent.allProjects': '全部项目',
      'agent.noProject': '不关联项目',
      'agent.newProject': '新建或导入项目',
      'agent.inputPlaceholder': '直接描述你想交办的任务、粘贴反馈，或选择 Agent 开始执行…',
      'settings.title': '接入与设置',
      'settings.languageTitle': '界面语言',
      'settings.languageDesc': '已预留多语言切换接口，后续将持续补全更多页面翻译',
      'settings.languageUpdated': '界面语言已切换为 {label}',
    },
    en: {
      'app.name': 'Veeco',
      'nav.office': 'Office',
      'nav.skins': 'Themes & Skins',
      'nav.agent': 'Agent Chat',
      'nav.today': 'To-Do',
      'nav.team': 'Team',
      'nav.schedules': 'Scheduled',
      'nav.projects': 'Projects',
      'nav.skills': 'Skills',
      'nav.knowledge': 'Knowledge',
      'nav.usage': 'Usage',
      'nav.settings': 'Settings & Agents',
      'sidebar.newSession': 'New Session',
      'sidebar.newSessionShort': 'New Session',
      'sidebar.newSessionTitle': 'Start a new session',
      'sidebar.sessions': 'Sessions',
      'sidebar.pinned': 'Pinned',
      'sidebar.projects': 'Projects',
      'sidebar.recents': 'Recents',
      'sidebar.recentTasks': 'Recent Tasks',
      'sidebar.priority': 'Priority',
      'sidebar.today': 'Today',
      'sidebar.yesterday': 'Yesterday',
      'sidebar.prev7Days': 'Previous 7 days',
      'sidebar.weekday.0': 'Sunday',
      'sidebar.weekday.1': 'Monday',
      'sidebar.weekday.2': 'Tuesday',
      'sidebar.weekday.3': 'Wednesday',
      'sidebar.weekday.4': 'Thursday',
      'sidebar.weekday.5': 'Friday',
      'sidebar.weekday.6': 'Saturday',
      'sidebar.earlier': 'Earlier',
      'sidebar.archived': 'Archived',
      'sidebar.pinEmptyHint': 'Use ··· on any project or session to pin',
      'sidebar.allProjectsPinned': 'All projects are pinned',
      'sidebar.recentsEmpty': 'No recent sessions',
      'sidebar.emptyThreads': 'Click New Session above to start',
      'sidebar.pending': 'Pending',
      'sidebar.blocked': 'Blocked',
      'sidebar.emptyTasks': 'No tasks yet',
      'sidebar.jumpTitle': 'Quick Jump (⌘K)',
      'sidebar.jumpAria': 'Quick Jump',
      'sidebar.connectMobile': 'Mobile Link',
      'sidebar.online': 'Online',
      'sidebar.connecting': 'Connecting',
      'agent.heroTitle': "Good to see you. What's next?",
      'agent.localHost': 'This Computer',
      'agent.allProjects': 'All Projects',
      'agent.noProject': 'No Project',
      'agent.newProject': 'New Project',
      'agent.inputPlaceholder': 'Ask anything, describe a task, or pick an Agent to start…',
      'settings.title': 'Settings & Agents',
      'settings.languageTitle': 'Interface Language',
      'settings.languageDesc': 'Multi-language i18n framework ready; more views will continue rolling out',
      'settings.languageUpdated': 'Language switched to {label}',
    },
  };

  function resolveLocale(raw) {
    const val = String(raw || '').trim();
    if (val === 'auto') {
      const navLang = (typeof navigator !== 'undefined' && (navigator.language || (navigator.languages && navigator.languages[0]))) || 'zh-CN';
      return /^en/i.test(navLang) ? 'en' : 'zh-CN';
    }
    if (/^en\b/i.test(val)) return 'en';
    if (/^zh\b/i.test(val)) return 'zh-CN';
    return 'zh-CN';
  }

  function storedPreference() {
    try {
      return (typeof localStorage !== 'undefined' && localStorage.getItem(STORAGE_KEY)) || '';
    } catch (_) {
      return '';
    }
  }

  let currentPref = storedPreference() || 'zh-CN';
  let activeLocale = resolveLocale(currentPref);

  function syncHtmlLang() {
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.lang = activeLocale;
    }
  }

  function format(template, params) {
    const str = String(template || '');
    if (!params || typeof params !== 'object') return str;
    return str.replace(/\{([a-zA-Z0-9_]+)\}/g, (_, k) => (k in params ? String(params[k]) : `{${k}}`));
  }

  function t(key, params = {}, fallback = '') {
    const dict = MESSAGES[activeLocale] || MESSAGES['zh-CN'];
    const base = MESSAGES['zh-CN'];
    const tpl = (dict && key in dict) ? dict[key] : ((base && key in base) ? base[key] : (fallback || key));
    return format(tpl, params);
  }

  function registerMessages(locale, dict) {
    const loc = resolveLocale(locale);
    if (!dict || typeof dict !== 'object') return;
    if (!MESSAGES[loc]) MESSAGES[loc] = {};
    Object.assign(MESSAGES[loc], dict);
  }

  function applyDOM(root) {
    if (typeof document === 'undefined') return;
    const scope = root || document;
    for (const el of scope.querySelectorAll('[data-i18n]')) {
      el.textContent = t(el.dataset.i18n, {}, el.textContent);
    }
    for (const el of scope.querySelectorAll('[data-i18n-title]')) {
      const tipText = t(el.dataset.i18nTitle, {}, el.dataset.tip || el.getAttribute('title') || '');
      el.dataset.tip = tipText;
      if (el.hasAttribute('title')) el.removeAttribute('title');
    }
    for (const el of scope.querySelectorAll('[data-i18n-aria]')) {
      el.setAttribute('aria-label', t(el.dataset.i18nAria, {}, el.getAttribute('aria-label') || ''));
    }
    for (const el of scope.querySelectorAll('[data-i18n-placeholder]')) {
      el.setAttribute('placeholder', t(el.dataset.i18nPlaceholder, {}, el.getAttribute('placeholder') || ''));
    }
  }

  function setLocale(nextPref) {
    currentPref = String(nextPref || 'zh-CN').trim() || 'zh-CN';
    activeLocale = resolveLocale(currentPref);
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(STORAGE_KEY, currentPref);
    } catch (_) {}
    syncHtmlLang();
    applyDOM();
    return activeLocale;
  }

  function syncFromServer(serverLocale) {
    if (!serverLocale) return activeLocale;
    const clean = String(serverLocale).trim();
    if (!clean) return activeLocale;
    if (clean !== currentPref) {
      return setLocale(clean);
    }
    return activeLocale;
  }

  function getLocale() {
    return activeLocale;
  }

  function getPreference() {
    return currentPref;
  }

  syncHtmlLang();

  const apiObj = {
    SUPPORTED_LOCALES,
    MESSAGES,
    t,
    registerMessages,
    applyDOM,
    setLocale,
    syncFromServer,
    getLocale,
    getPreference,
    resolveLocale,
  };

  globalScope.ApliotI18n = apiObj;
  globalScope.t = t;
})(typeof globalThis !== 'undefined' ? globalThis : window);
