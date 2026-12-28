'use strict';
function viewUiText(source) { return globalThis.ApliotI18n?.label?.(source) ?? source; }
const ICONS = {
    logo: '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M3.8 6.2H7.9C8.6 6.2 9.2 6.6 9.5 7.2L12.4 13.7L15.4 9.2V4.5C15.4 3.4 16.5 2.8 17.4 3.4L21.3 6.1C21.9 6.5 22.1 7.3 21.8 8.0L16.0 19.8C15.6 20.5 14.9 21.0 14.1 21.0H9.7C8.9 21.0 8.2 20.5 7.8 19.8L2.3 8.4C1.8 7.3 2.6 6.2 3.8 6.2ZM21.5 7.2L15.7 9.6L9.7 20.5L16.2 10.6Z"/></svg>',
    spark: '<svg class="icon" viewBox="0 0 24 24"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 16l.9 2.1L22 19l-2.1.9L19 22l-.9-2.1L16 19l2.1-.9L19 16z"/></svg>',
    office: '<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="15" rx="2"/><path d="M3 10h18M9 10v9M15 10v9"/><path d="M6 7h.01M9 7h.01M12 7h5"/></svg>',
    officeWork: '<svg class="icon-color" viewBox="0 0 24 24" aria-hidden="true"><path d="M8.5 7V5.4A1.9 1.9 0 0 1 10.4 3.5h3.2a1.9 1.9 0 0 1 1.9 1.9V7" fill="none" stroke="#F59E0B" stroke-width="2.1" stroke-linecap="round"/><rect x="3" y="7" width="18" height="13.5" rx="3.2" fill="#4F46E5"/><path d="M3 10.2C3 8.43 4.43 7 6.2 7h11.6C19.57 7 21 8.43 21 10.2v2.1c0 .68-.46 1.27-1.12 1.43l-5.88 1.42a8 8 0 0 1-4 0L4.12 13.73A1.47 1.47 0 0 1 3 12.3v-2.1z" fill="#38BDF8"/><rect x="9.7" y="11.7" width="4.6" height="3.1" rx="1" fill="#FBBF24"/><circle cx="18.3" cy="8.4" r="2.1" fill="#10B981" stroke="var(--bg-sidebar-rail, #0E0F12)" stroke-width="1.2"/></svg>',
    inbox: '<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 13h5l2 3h4l2-3h5"/></svg>',
    flow: '<svg class="icon" viewBox="0 0 24 24"><circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M8.5 6h7M7.2 8.2l3.6 7.6M16.8 8.2l-3.6 7.6"/></svg>',
    target: '<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/></svg>',
    book: '<svg class="icon" viewBox="0 0 24 24"><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5a2.5 2.5 0 0 0-2.5 2.5z"/><path d="M4 5.5v15"/><path d="M9 8h7M9 12h5"/></svg>',
    barChart: '<svg class="icon" viewBox="0 0 24 24"><path d="M18 20V10M12 20V4M6 20v-6"/></svg>',
    skills: '<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M13 6.5L8.5 13h4l-1.5 4.5L15.5 11h-4z"/></svg>',
    settings: '<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09c-.66 0-1.25.4-1.51 1z"/></svg>',
    plus: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
    search: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>',
    check: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7"/></svg>',
    alert: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></svg>',
    bell: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>',
    arrow: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    chevronDown: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>',
    copy: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
    download: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 19h16"/></svg>',
    pause: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>',
    phone: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18h2"/></svg>',
    laptop: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 19h20"/></svg>',
    lock: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
    chat: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    close: '<svg class="icon" viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>',
    back: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg>',
    folder: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M3 6.5A2.5 2.5 0 0 1 5.5 4h4l2 2.5h7A2.5 2.5 0 0 1 21 9v8.5A2.5 2.5 0 0 1 18.5 20h-13A2.5 2.5 0 0 1 3 17.5z"/></svg>',
    folderOpen: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M6 14l1.45-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.55 6a2 2 0 0 1-1.94 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.93a2 2 0 0 1 1.66.9l.82 1.2a2 2 0 0 0 1.66.9H18a2 2 0 0 1 2 2v2"/></svg>',
    folderPlus: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 20H5.5A2.5 2.5 0 0 1 3 17.5v-11A2.5 2.5 0 0 1 5.5 4h4l2 2.5h7A2.5 2.5 0 0 1 21 9v3"/><path d="M18 14.5v6M15 17.5h6"/></svg>',
    layers: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="m12 3.2 8.8 4.4-8.8 4.4-8.8-4.4L12 3.2Z"/><path d="m3.2 12 8.8 4.4 8.8-4.4"/><path d="m3.2 16.4 8.8 4.4 8.8-4.4"/></svg>',
    briefcase: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="7" width="18" height="13" rx="2.4"/><path d="M8.5 7V5.2A1.7 1.7 0 0 1 10.2 3.5h3.6a1.7 1.7 0 0 1 1.7 1.7V7"/><path d="M3 12.2h18"/></svg>',
    chevronLeft: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg>',
    chevronRight: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
    archive: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/></svg>',
    restore: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M3 10a9 9 0 1 0 3-6.7L3 6"/><path d="M3 2v4h4"/></svg>',
    trash: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>',
    refresh: '<svg class="icon" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>',
    annotate: '<svg class="icon" viewBox="0 0 24 24"><path d="M5 3H4a1 1 0 0 0-1 1v2M3 10v4M3 18v2a1 1 0 0 0 1 1h2M10 3h4M18 3h2a1 1 0 0 1 1 1v2M21 10v2M10 21h2"/><path d="M14.5 14.5l6.5 2.5-2.8 1.2-1.2 2.8-2.5-6.5z"/></svg>',
    sun: '<svg class="icon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>',
    moon: '<svg class="icon" viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
    palette: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="13.5" cy="6.5" r=".75" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".75" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".75" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".75" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.83-.44-1.12-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.55-2.5 5.55-5.55C21.97 6.01 17.46 2 12 2z"/></svg>',
    paintRoller: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="2" y="2" width="16" height="6" rx="2"/><path d="M18 5h2a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2h-8a2 2 0 0 0-2 2v2"/><rect x="8" y="16" width="4" height="6" rx="1"/></svg>',
    expand: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>',
    send: '<svg class="icon icon-send" viewBox="0 0 24 24" aria-hidden="true"><rect x="3.7" y="9.8" width="2.4" height="9.0" rx="1.2" fill="currentColor" stroke="none"/><rect x="8.8" y="7.1" width="2.4" height="14.2" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.9" y="11.4" width="2.4" height="5.8" rx="1.2" fill="currentColor" stroke="none"/><path d="M17.85 1.5C18.4 3.85 19.55 5.0 21.95 5.6C19.55 6.2 18.4 7.35 17.85 9.7C17.3 7.35 16.15 6.2 13.75 5.6C16.15 5.0 17.3 3.85 17.85 1.5Z" fill="currentColor" stroke="none"/></svg>',
    image: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 15l-5-5L5 20"/></svg>',
    video: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="2" y="5" width="14" height="14" rx="2"/><polygon points="22 7 16 11 16 13 22 17 22 7"/></svg>',
    feedback: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 9h8M8 13h5"/></svg>',
    bookmark: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>',
    play: '<svg class="icon icon-sm" viewBox="0 0 24 24"><polygon points="6 4 20 12 6 20 6 4"/></svg>',
    sliders: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/></svg>',
    clock: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    calendar: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4.5" width="18" height="16.5" rx="2.5"/><path d="M8 2.5v4M16 2.5v4M3 9.5h18"/></svg>',
    calendarCheck: '<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="2.5"/><path d="M8 3v4M16 3v4M3 10h18"/><path d="M9 15l2 2 4-4"/></svg>',
    external: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6M10 14L21 3"/></svg>',
    diff: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 5h6M7 2v6M14 19h6"/><path d="M4 12h16" opacity=".45"/></svg>',
    minus: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M5 12h14"/></svg>',
    radar: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M7 20h10M12 16v4"/><path d="M7 10h3l2-3 2 6 1.5-3H17"/></svg>',
    crown: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M3 17l2-9 4.5 4L12 6l2.5 6L19 8l2 9H3z"/><path d="M4 20h16"/></svg>',
    sidebar: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/></svg>',
    officeDrawer: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M14 4v16"/><circle cx="8.5" cy="10" r="2"/><path d="M5.8 16c.6-1.4 1.6-2.1 2.7-2.1s2.1.7 2.7 2.1"/></svg>',
    overview: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9.5 8.5h7M9.5 12h7M9.5 15.5h4.5"/><circle cx="6.75" cy="8.5" r=".75" fill="currentColor" stroke="none"/><circle cx="6.75" cy="12" r=".75" fill="currentColor" stroke="none"/><circle cx="6.75" cy="15.5" r=".75" fill="currentColor" stroke="none"/></svg>',
    sidebarLeft: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>',
    arrowLeft: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>',
    arrowRight: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    panelBottom: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 15h18"/></svg>',
    bolt: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M13 2L4.5 13.5H12L11 22l8.5-11.5H12L13 2z"/></svg>',
    eye: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M2 12s3.8-7 10-7 10 7 10 7-3.8 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/></svg>',
    shield: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 3l7 3v5.5c0 4.6-3 8.5-7 9.5-4-1-7-4.9-7-9.5V6l7-3z"/></svg>',
    fileText: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/></svg>',
    code: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M8.5 7L3 12l5.5 5M15.5 7L21 12l-5.5 5"/></svg>',
    cpu: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M1 9h3M1 15h3M20 9h3M20 15h3"/></svg>',
    mcMenu: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M5 9h14M5 15h8.5"/></svg>',
    compose: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.37 2.63a2.12 2.12 0 1 1 3 3L12 15l-4 1 1-4Z"/></svg>',
    pencil: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M17.5 3.5a2.12 2.12 0 1 1 3 3L7.5 19.5 3 21l1.5-4.5Z"/><path d="M15 6l3 3"/></svg>',
    moreDots: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="6" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="18" cy="12" r="1.6" fill="currentColor" stroke="none"/></svg>',
    moreVertical: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="12" cy="5.5" r="1.5" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/><circle cx="12" cy="18.5" r="1.5" fill="currentColor" stroke="none"/></svg>',
    branch: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="6" cy="6" r="2.2"/><circle cx="18" cy="18" r="2.2"/><circle cx="18" cy="6" r="2.2"/><path d="M6 8.2v7.6a2 2 0 0 0 2 2h7.8M18 8.2v7.6M8.2 6h7.6"/></svg>',
    gitBranch: '<svg class="icon icon-sm" viewBox="0 0 24 24"><line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/></svg>',
    fork: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M3 12h5.6q1.6 0 2.8-1.1L19 4.8"/><path d="M14.2 4.8H19v4.8"/><path d="M12.6 14.1L19 19.2"/><path d="M14.2 19.2H19v-4.8"/></svg>',
    chevronsUD: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M8 9l4-4 4 4M8 15l4 4 4-4"/></svg>',
    chevronsDown: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M7 7l5 5 5-5M7 13l5 5 5-5"/></svg>',
    hand: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M18 11V6a2 2 0 0 0-4 0v5M14 10V4a2 2 0 0 0-4 0v6M10 10.5V6a2 2 0 0 0-4 0v8l-1.5-1.5a2 2 0 0 0-2.8 2.8l4.5 4.9A4 4 0 0 0 9.1 21H15a4 4 0 0 0 4-4v-6a2 2 0 0 0-1-1.7z"/></svg>',
    shieldAlert: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 3l7 3v5.5c0 4.6-3 8.5-7 9.5-4-1-7-4.9-7-9.5V6l7-3z"/><path d="M12 8.5v4.5M12 16h.01"/></svg>',
    camera: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>',
    paperclip: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>',
    link: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>',
    list: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/></svg>',
    clipboardCheck: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="8" y="2.5" width="8" height="4" rx="1.2"/><path d="M16 4.5h2a2 2 0 0 1 2 2V19.5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6.5a2 2 0 0 1 2-2h2"/><path d="M9 13.5l2 2 4.5-4.5"/></svg>',
    listFilter: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 7h16M7 12h10M10 17h4"/></svg>',
    grid: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
    openai: '<svg class="icon" viewBox="0 0 24 24"><path d="M12 2.8a4.4 4.4 0 0 1 3.8 2.2l3.1 5.4a4.4 4.4 0 0 1 0 4.4l-3.1 5.4a4.4 4.4 0 0 1-3.8 2.2 4.4 4.4 0 0 1-3.8-2.2L5.1 14.8a4.4 4.4 0 0 1 0-4.4L8.2 5A4.4 4.4 0 0 1 12 2.8z"/><circle cx="12" cy="12" r="3.2"/></svg>',
    anthropic: '<svg class="icon" viewBox="0 0 24 24"><path d="M14.5 4h2.7L22 20h-2.8l-1.1-3.8H14L12.9 20h-2.7L14.5 4z"/><path d="M9.5 4H6.8L2 20h2.8l3.5-11.5L9.8 14h2.5L9.5 4z"/></svg>',
    gemini: '<svg class="icon" viewBox="0 0 24 24"><path d="M12 2.5c.9 5.1 4.4 8.6 9.5 9.5-5.1.9-8.6 4.4-9.5 9.5-.9-5.1-4.4-8.6-9.5-9.5 5.1-.9 8.6-4.4 9.5-9.5z"/></svg>',
    deepseek: '<svg class="icon" viewBox="0 0 24 24"><path d="M3 13c2.5-5 6-7 10.5-6.5 3.6.4 6.2 2.4 7.5 5.5-2.1-.6-4.1-.2-5.7 1.1-1.9 1.6-4.1 2.9-7.1 2.9-2.2 0-3.9-1-5.2-3z"/><circle cx="14.5" cy="10.5" r="1" fill="currentColor" stroke="none"/></svg>',
    server: '<svg class="icon" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/></svg>',
    pet: '<svg class="icon" viewBox="0 0 24 24"><path d="M2.8 14.8C2.5 8.8 6.6 4.4 12.4 4.2C18.2 4.0 21.6 8.2 21.2 14.5C20.9 18.8 17.7 20.4 12.0 20.4C6.3 20.4 3.1 18.9 2.8 14.8Z"/><g transform="rotate(-16 13 11.8)"><rect x="8.8" y="9.8" width="2.5" height="4.1" rx="1.25" fill="currentColor" stroke="none"/><rect x="14.2" y="9.8" width="2.5" height="4.1" rx="1.25" fill="currentColor" stroke="none"/></g></svg>',
    petColor: '<svg class="icon-color icon-pet-mochi" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M2.8 14.8C2.5 8.8 6.6 4.4 12.4 4.2C18.2 4.0 21.6 8.2 21.2 14.5C20.9 18.8 17.7 20.4 12.0 20.4C6.3 20.4 3.1 18.9 2.8 14.8ZM8.59 11.88A1.4 1.4 0 0 1 11.29 11.10L11.81 12.92A1.4 1.4 0 0 1 9.11 13.70ZM14.19 10.48A1.4 1.4 0 0 1 16.89 9.70L17.41 11.52A1.4 1.4 0 0 1 14.71 12.30Z"/></svg>',
    terminal: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M7.5 9.5l3 2.5-3 2.5M12.5 14.5h4"/></svg>',
    globe: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8M12 3a13.5 13.5 0 0 1 0 18M12 3a13.5 13.5 0 0 0 0 18"/></svg>',
    plug: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M9 3v4M15 3v4M7 7h10v4a5 5 0 0 1-5 5v5M7 11a5 5 0 0 0 5 5"/></svg>',
    sendOut: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/></svg>',
    wrench: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.8-2.8 2.4-2.8z"/></svg>',
    robot: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="4" y="7" width="16" height="12" rx="3"/><path d="M12 3v4M9 13h.01M15 13h.01M9 16.5h6"/></svg>',
    mobileBoardTab: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="8.5" y="2.6" width="7" height="3.2" rx="1.6" stroke="currentColor" stroke-width="1.9" fill="none"/><path d="M8.5 4.4H7.2C5.2 4.4 3.8 5.8 3.8 7.8V17.2C3.8 19.4 5.4 21.0 7.6 21.0H16.4C18.6 21.0 20.2 19.4 20.2 17.2V7.8C20.2 5.8 18.8 4.4 16.8 4.4H15.5" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" fill="none"/><path d="M8.8 13.8L11.1 16.0L15.4 11.5" stroke="currentColor" stroke-width="2.0" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>',
    mobileBoardTabActive: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M10.00 2.20H14.00C14.99 2.20 15.80 3.01 15.80 4.00C15.80 4.99 14.99 5.80 14.00 5.80H10.00C9.01 5.80 8.20 4.99 8.20 4.00C8.20 3.01 9.01 2.20 10.00 2.20Z" fill="currentColor" stroke="none"/><path fill-rule="evenodd" clip-rule="evenodd" d="M7.6 4.4H6.8C4.7 4.4 3.4 5.7 3.4 7.8V17.4C3.4 19.8 5.0 21.4 7.4 21.4H16.6C19.0 21.4 20.6 19.8 20.6 17.4V7.8C20.6 5.7 19.3 4.4 17.2 4.4H16.4V5.1C16.4 6.5 15.3 7.5 13.9 7.5H10.1C8.7 7.5 7.6 6.5 7.6 5.1V4.4ZM16.05 11.45C16.48 11.84 16.51 12.51 16.12 12.94L11.98 17.46C11.58 17.90 10.90 17.92 10.48 17.51L8.15 15.25C7.73 14.84 7.72 14.17 8.13 13.75C8.54 13.33 9.21 13.32 9.63 13.73L11.18 15.23L14.56 11.52C14.95 11.09 15.62 11.06 16.05 11.45Z" fill="currentColor" stroke="none"/></svg>',
    mobileBotTab: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M11.25 5.4C11.25 4.98 11.58 4.65 12.0 4.65C12.42 4.65 12.75 4.98 12.75 5.4V7.8H11.25V5.4ZM12.0 5.9C12.2 3.6 14.2 2.2 16.9 2.5C16.6 4.9 14.7 6.3 12.2 6.1ZM11.8 6.1C11.1 4.3 9.5 3.3 7.5 3.7C8.0 5.4 9.6 6.4 11.6 6.2Z" fill="currentColor" stroke="none"/><path d="M3.8 14.8C3.8 10.4 7.2 7.6 12.0 7.6C16.8 7.6 20.2 10.4 20.2 14.8C20.2 18.7 17.0 20.7 12.0 20.7C7.0 20.7 3.8 18.7 3.8 14.8Z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" fill="none"/><path d="M9.00 12.52C9.65 12.52 10.18 13.18 10.18 14.00C10.18 14.82 9.65 15.48 9.00 15.48C8.35 15.48 7.82 14.82 7.82 14.00C7.82 13.18 8.35 12.52 9.00 12.52ZM15.00 12.52C15.65 12.52 16.18 13.18 16.18 14.00C16.18 14.82 15.65 15.48 15.00 15.48C14.35 15.48 13.82 14.82 13.82 14.00C13.82 13.18 14.35 12.52 15.00 12.52Z" fill="currentColor" stroke="none"/><path d="M10.45 16.45C11.2 17.3 12.8 17.3 13.55 16.45" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" fill="none"/></svg>',
    mobileBotTabActive: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M11.2 5.4C11.2 4.96 11.56 4.6 12.0 4.6C12.44 4.6 12.8 4.96 12.8 5.4V7.6H11.2V5.4ZM12.0 5.9C12.2 3.5 14.3 2.1 17.1 2.4C16.8 4.9 14.8 6.4 12.2 6.2ZM11.8 6.1C11.1 4.2 9.4 3.2 7.3 3.6C7.8 5.4 9.5 6.5 11.6 6.3Z" fill="currentColor" stroke="none"/><path fill-rule="evenodd" clip-rule="evenodd" d="M3.4 14.8C3.4 10.1 7.0 7.2 12.0 7.2C17.0 7.2 20.6 10.1 20.6 14.8C20.6 19.0 17.2 21.1 12.0 21.1C6.8 21.1 3.4 19.0 3.4 14.8ZM8.90 12.35C9.59 12.35 10.15 13.04 10.15 13.90C10.15 14.76 9.59 15.45 8.90 15.45C8.21 15.45 7.65 14.76 7.65 13.90C7.65 13.04 8.21 12.35 8.90 12.35ZM15.10 12.35C15.79 12.35 16.35 13.04 16.35 13.90C16.35 14.76 15.79 15.45 15.10 15.45C14.41 15.45 13.85 14.76 13.85 13.90C13.85 13.04 14.41 12.35 15.10 12.35ZM9.90 17.02C11.30 18.09 12.70 18.09 14.10 17.02C14.41 16.77 14.46 16.32 14.22 16.00C13.97 15.69 13.52 15.64 13.20 15.88C12.40 16.55 11.60 16.55 10.80 15.88C10.48 15.64 10.03 15.69 9.78 16.00C9.54 16.32 9.59 16.77 9.90 17.02Z" fill="currentColor" stroke="none"/></svg>',
    mobileWorkbenchTab: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3.2" y="4.2" width="17.6" height="15.6" rx="4.6" stroke="currentColor" stroke-width="1.9" fill="none"/><path d="M7.0 9.6H12.2M11.8 14.4H17.0" stroke="currentColor" stroke-width="2.0" stroke-linecap="round" fill="none"/><path d="M15.80 8.05C16.66 8.05 17.35 8.74 17.35 9.60C17.35 10.46 16.66 11.15 15.80 11.15C14.94 11.15 14.25 10.46 14.25 9.60C14.25 8.74 14.94 8.05 15.80 8.05ZM8.20 12.85C9.06 12.85 9.75 13.54 9.75 14.40C9.75 15.26 9.06 15.95 8.20 15.95C7.34 15.95 6.65 15.26 6.65 14.40C6.65 13.54 7.34 12.85 8.20 12.85Z" fill="currentColor" stroke="none"/></svg>',
    mobileWorkbenchTabActive: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path fill-rule="evenodd" clip-rule="evenodd" d="M7.40 3.80H16.60C19.14 3.80 21.20 5.86 21.20 8.40V15.60C21.20 18.14 19.14 20.20 16.60 20.20H7.40C4.86 20.20 2.80 18.14 2.80 15.60V8.40C2.80 5.86 4.86 3.80 7.40 3.80ZM7.40 8.40H11.60C12.26 8.40 12.80 8.94 12.80 9.60C12.80 10.26 12.26 10.80 11.60 10.80H7.40C6.74 10.80 6.20 10.26 6.20 9.60C6.20 8.94 6.74 8.40 7.40 8.40ZM16.00 7.85C16.97 7.85 17.75 8.63 17.75 9.60C17.75 10.57 16.97 11.35 16.00 11.35C15.03 11.35 14.25 10.57 14.25 9.60C14.25 8.63 15.03 7.85 16.00 7.85ZM8.00 12.65C8.97 12.65 9.75 13.43 9.75 14.40C9.75 15.37 8.97 16.15 8.00 16.15C7.03 16.15 6.25 15.37 6.25 14.40C6.25 13.43 7.03 12.65 8.00 12.65ZM12.40 13.20H16.60C17.26 13.20 17.80 13.74 17.80 14.40C17.80 15.06 17.26 15.60 16.60 15.60H12.40C11.74 15.60 11.20 15.06 11.20 14.40C11.20 13.74 11.74 13.20 12.40 13.20Z" fill="currentColor" stroke="none"/></svg>',
    botNav: '<svg class="icon icon-bot-mascot" viewBox="0 0 24 24"><g class="bot-av-float"><path d="M2.8 14.8C2.5 8.8 6.6 4.4 12.4 4.2C18.2 4.0 21.6 8.2 21.2 14.5C20.9 18.8 17.7 20.4 12.0 20.4C6.3 20.4 3.1 18.9 2.8 14.8Z"/><g transform="rotate(-15 13 11.7)"><g class="bot-av-eyes"><rect x="8.85" y="9.6" width="2.5" height="4.2" rx="1.25" fill="currentColor" stroke="none"/><rect x="14.45" y="9.6" width="2.5" height="4.2" rx="1.25" fill="currentColor" stroke="none"/></g></g></g></svg>',
    stop: '<svg class="icon icon-sm icon-stop" viewBox="0 0 24 24" aria-hidden="true"><rect x="5.5" y="5.5" width="13" height="13" rx="3" fill="currentColor" stroke="none"/></svg>',
    stopCircle: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><rect x="9" y="9" width="6" height="6" rx="1.2" fill="currentColor" stroke="none"/></svg>',
    pin: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>',
    pinOff: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M12 17v5"/><path d="M15 9.34V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H7.89"/><path d="M2 2l20 20"/><path d="M9 9v1.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h11"/></svg>',
    atSign: '<svg class="icon icon-sm" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-3.92 7.94"/></svg>',
    slashBox: '<svg class="icon icon-sm" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M9.5 16.5l5-9"/></svg>',
    wrapLines: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M3 6h18M3 12h15a3 3 0 1 1 0 6h-4"/><path d="M16 15l-3 3 3 3M3 18h7"/></svg>',
    minimize: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M4 14h6v6M20 10h-6V4M14 10l7-7M10 14l-7 7"/></svg>',
    quoteReply: '<svg class="icon icon-sm" viewBox="0 0 24 24"><path d="M10 11H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v6c0 2.67-1.33 4.33-4 5"/><path d="M19 11h-4a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v6c0 2.67-1.33 4.33-4 5"/></svg>',
    users: '<svg class="icon" viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    feishu: '<svg class="icon-feishu" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4.2 5.4c0-.66.74-1.05 1.28-.68l7.32 5.02a1.2 1.2 0 0 1 .27 1.74l-2.66 3.38a.9.9 0 0 1-1.31.12L4.52 10.6a1.4 1.4 0 0 1-.32-.9V5.4z" fill="#00D6B9"/><path d="M19.8 6.4c.58-.48 1.45-.06 1.45.7v4.78a3.2 3.2 0 0 1-1.22 2.52l-6.66 5.26a1.1 1.1 0 0 1-1.6-.25l-2.16-3.16a1 1 0 0 1 .2-1.36L19.8 6.4z" fill="#3370FF"/><path d="M9.6 15.6l3.48-2.84a1 1 0 0 1 1.4.16l1.74 2.26-4.56 3.6a1.1 1.1 0 0 1-1.6-.25L9.6 15.6z" fill="#1456F0"/></svg>'
  };
function tr(key,params={},fallback=''){
  return typeof t==='function'?t(key,params,fallback):(fallback||key);
}
function taskPhases(t){
  if(Array.isArray(t?.phases)&&t.phases.length)return t.phases;
  return data?.flows?.[t?.flow]||[];
}
function vendorIconHtml(idOrText,extraText=''){
  const s=`${idOrText||''} ${extraText||''}`.toLowerCase();
  const img=(slug,mono=false,alt='vendor')=>`<img class="vendor-ico-img${mono?' is-mono':''}" src="/icons/vendors/${slug}.svg" alt="${alt}">`;
  if(/\b(claudecode|claude-code|claude_code)\b/.test(s))return img('claudecode',false,'Claude Code');
  if(/\b(claude|anthropic)\b/.test(s))return img('claude',false,'Claude');
  if(/\b(openai|codex|chatgpt)\b|gpt[-_0-9]|(?:^|\s)o[134](?:-|\s|$)/.test(s))return img('openai',true,'OpenAI');
  if(/\b(grok|grokbot|xai)\b|x\.ai/.test(s))return img('grok',true,'Grok');
  if(/deepseek/.test(s))return img('deepseek',false,'DeepSeek');
  if(/qwen|dashscope|tongyi|通义/.test(s))return img('qwen',false,'Qwen');
  if(/\bgemini_cli\b/.test(s))return img('geminicli',false,'Gemini CLI');
  if(/gemini/.test(s))return img('gemini',false,'Gemini');
  if(/antigravity|\bagy\b/.test(s))return img('antigravity',false,'Antigravity');
  if(/kimi|moonshot/.test(s))return img('kimi',false,'Kimi');
  if(/chatglm|zhipu|\bglm\b/.test(s))return img('chatglm',false,'GLM');
  if(/ollama|11434/.test(s))return img('ollama',true,'Ollama');
  if(/llama|\bmeta\b/.test(s))return img('meta',false,'Meta');
  if(/\b(cursor_agent|cursor-agent|cursor)\b/.test(s))return img('cursor',true,'Cursor');
  if(/\bhermes\b/.test(s))return img('hermes',false,'Hermes');
  if(/\bopenclaw\b/.test(s))return img('openclaw',false,'OpenClaw');
  if(/\bopencode\b/.test(s))return img('opencode',true,'OpenCode');
  if(/\baider\b/.test(s))return img('aider',true,'Aider');
  if(/\bamp\b/.test(s))return img('amp',true,'Amp');
  if(/\bcline\b/.test(s))return img('cline',true,'Cline');
  if(/\bgoose\b/.test(s))return img('goose',true,'Goose');
  if(/\bkiro\b/.test(s))return img('kiro',true,'Kiro');
  if(/\bcrush\b/.test(s))return img('crush',true,'Crush');
  if(/\b(droid|factory[-_ ]?droid)\b/.test(s))return img('droid',true,'Factory Droid');
  if(/\bcopilot\b/.test(s))return img('copilot',true,'GitHub Copilot');
  if(/\bqoder\b/.test(s))return img('qoder',true,'Qoder');
  if(/\b(pi|pi_coding|pi-coding)\b/.test(s))return img('pi',true,'Pi');
  return ICONS.server;
}
function providerIcon(id,model='',baseUrl=''){
  if(id==='custom'){
    const hint=`${model||''} ${baseUrl||''}`.trim();
    return hint?vendorIconHtml(hint):ICONS.server;
  }
  return vendorIconHtml(id,model);
}
function cliIcon(id,label=''){
  const raw=String(id||'').replace(/^cli:/i,'').trim().toLowerCase();
  if(raw==='claude')return vendorIconHtml('claudecode');
  if(raw==='gemini_cli')return vendorIconHtml('gemini_cli');
  if(raw==='codex')return vendorIconHtml('codex');
  if(raw==='antigravity')return vendorIconHtml('antigravity');
  const resolved=vendorIconHtml(raw,label);
  return resolved!==ICONS.server?resolved:ICONS.terminal;
}
const THEME_STORAGE_KEY='apliot.theme.v1';
const BUBBLE_SKIN_STORAGE_KEY='apliot.bubbleSkin.v1';
const SIDEBAR_COLLAPSED_KEY='apliot.sidebarCollapsed.v1';
const CTX_PANEL_OPEN_KEY='apliot.ctxPanelOpen.v1';
const PANE_COLLAPSE_RATIO=0.10;
const PANE_RESIZE_CONFIG={
  ctx:{key:'apliot.ctxPanelWidth.v1',cssVar:'--ap-ctx-w',def:360,minRestore:200,dir:-1},
  ctxFile:{key:'apliot.ctxFileWidth.v1',cssVar:'--ap-ctx-file-w',def:480,minRestore:240,dir:-1},
  ctxBrowser:{key:'apliot.ctxBrowserWidth.v1',cssVar:'--ap-ctx-browser-w',def:520,minRestore:240,dir:-1},
  office:{key:'apliot.officeDrawerWidth.v1',cssVar:'--ap-office-drawer-w',def:400,minRestore:220,dir:-1},
  botTask:{key:'apliot.botTaskPanelWidth.v1',cssVar:'--ap-bot-task-w',def:304,minRestore:220,dir:-1},
};
function _readSavedPaneWidth(pane){
  const cfg=PANE_RESIZE_CONFIG[pane];
  if(!cfg)return 0;
  try{
    const n=Number(localStorage.getItem(cfg.key)||0);
    return Number.isFinite(n)&&n>0?Math.round(n):0;
  }catch{return 0;}
}
function _paneContainerWidth(pane){
  const vw=(typeof window!=='undefined'&&window.innerWidth)||1440;
  if(pane==='office'){
    const mainEl=typeof document!=='undefined'?document.querySelector('.office-main'):null;
    return Math.max(480,Math.round(mainEl?.clientWidth||Math.max(760,vw-300)));
  }
  if(pane==='botTask'){
    const shell=typeof document!=='undefined'?document.querySelector('.bot-v4-shell'):null;
    return Math.max(480,Math.round(shell?.clientWidth||Math.max(760,vw-64)));
  }
  return Math.max(480,Math.round(vw));
}
function _collapseThresholdPx(pane){
  return Math.max(80,Math.round(_paneContainerWidth(pane)*PANE_COLLAPSE_RATIO));
}
function isCtxMaximized(){
  return typeof document!=='undefined'&&Boolean(document.getElementById('workspace')?.classList.contains('ctx-maximized'));
}
function _schedulePaneBrowserSync(){
  const run=()=>{
    if(typeof syncLiveViewportNow==='function')syncLiveViewportNow(false);
    if(typeof syncNativeEmbeddedBrowserFrame==='function')syncNativeEmbeddedBrowserFrame();
  };
  if(typeof requestAnimationFrame==='function')requestAnimationFrame(run);
  else run();
}
function setCtxMaximized(flag){
  const v=Boolean(flag);
  if(typeof document==='undefined')return v;
  const ws=document.getElementById('workspace');
  if(!ws)return v;
  const changed=ws.classList.contains('ctx-maximized')!==v;
  ws.classList.toggle('ctx-maximized',v);
  if(changed){
    if(typeof refreshContextSideHead==='function')refreshContextSideHead();
    _schedulePaneBrowserSync();
  }
  return v;
}
function setOfficeStageCollapsed(flag){
  const v=Boolean(flag);
  if(typeof document==='undefined')return v;
  const main=document.querySelector('.office-main');
  if(main)main.classList.toggle('office-stage-collapsed',v);
  return v;
}
function _otherOpenPaneWidth(pane){
  if(typeof document==='undefined'||pane==='office')return 0;
  if(pane==='botTask'){
    const rail=document.querySelector('.bot-group-rail');
    return Math.round(rail?.getBoundingClientRect?.().width||64);
  }
  const ws=document.getElementById('workspace');
  const sbEl=document.getElementById('sidebar');
  const ctxEl=document.getElementById('contextSidePanel');
  const sbOpen=Boolean(ws&&sbEl&&!sbEl.hidden&&!ws.classList.contains('sidebar-collapsed'));
  const ctxOpen=Boolean(ws&&ctxEl&&!ctxEl.hidden&&ws.classList.contains('has-ctx-panel'));
  if(pane==='sidebar'&&ctxOpen){
    const ctxPane=(typeof ctxPanelMode!=='undefined'&&ctxPanelMode==='browser')?'ctxBrowser':((typeof ctxPanelMode!=='undefined'&&ctxPanelMode==='file')?'ctxFile':'ctx');
    return Math.round(ctxEl.getBoundingClientRect().width||_readSavedPaneWidth(ctxPane)||PANE_RESIZE_CONFIG[ctxPane].def);
  }
  if(pane==='ctx'||pane==='ctxFile'||pane==='ctxBrowser'){
    if(sbOpen)return Math.round(sbEl.getBoundingClientRect().width||64);
    return 0;
  }
  return 0;
}
function clampPaneWidth(pane,rawW,opts={}){
  const cfg=PANE_RESIZE_CONFIG[pane];
  if(!cfg)return Math.round(Number(rawW)||0);
  const w=Math.round(Number(rawW)||cfg.def);
  const containerW=_paneContainerWidth(pane);
  const thresh=_collapseThresholdPx(pane);
  const otherW=_otherOpenPaneWidth(pane);
  if(pane==='botTask'){
    const minFloor=opts.dragging?Math.max(48,Math.round(containerW*0.05)):Math.max(cfg.minRestore||220,thresh);
    const minCenter=opts.dragging?260:320;
    const maxW=Math.max(minFloor,Math.min(Math.round(containerW*0.65),containerW-otherW-minCenter));
    return Math.max(minFloor,Math.min(maxW,w));
  }
  const minFloor=opts.dragging?Math.max(48,Math.round(containerW*0.05)):thresh;
  const minCenter=opts.dragging?0:thresh;
  const maxW=Math.max(minFloor,containerW-otherW-minCenter);
  return Math.max(minFloor,Math.min(maxW,w));
}
function applySavedPaneWidths(){
  if(typeof document==='undefined')return;
  const rootStyle=document.documentElement.style;
  for(const [pane,cfg] of Object.entries(PANE_RESIZE_CONFIG)){
    const saved=_readSavedPaneWidth(pane);
    if(saved>0){
      rootStyle.setProperty(cfg.cssVar,`${clampPaneWidth(pane,saved)}px`);
    }else if(pane!=='office'){
      rootStyle.setProperty(cfg.cssVar,`${clampPaneWidth(pane,cfg.def)}px`);
    }else{
      rootStyle.removeProperty(cfg.cssVar);
    }
  }
}
function _syncBotGraphAfterPaneResize(){
  if(typeof document==='undefined'||typeof applyBotGraphGeometry!=='function'||typeof botState==='undefined'||!botState?.activeDetail?.graph)return;
  const h=document.querySelector('[data-graph-host]');
  if(h)applyBotGraphGeometry(h,botState.activeDetail.graph,botState.selectedNodeId);
}
function resetPaneWidth(pane){
  const cfg=PANE_RESIZE_CONFIG[pane];
  if(!cfg||typeof document==='undefined')return;
  try{localStorage.removeItem(cfg.key);}catch{}
  document.documentElement.style.removeProperty(cfg.cssVar);
  if(pane==='ctx'||pane==='ctxFile'||pane==='ctxBrowser')setCtxMaximized(false);
  if(pane==='office')setOfficeStageCollapsed(false);
  applySavedPaneWidths();
  if(pane==='ctx'||pane==='ctxBrowser')_schedulePaneBrowserSync();
  if(pane==='botTask')_syncBotGraphAfterPaneResize();
}
function _measurePaneWidth(pane){
  const cfg=PANE_RESIZE_CONFIG[pane];
  if(!cfg||typeof document==='undefined')return 0;
  let target=null;
  if(pane==='sidebar')target=document.getElementById('sidebar');
  else if(pane==='ctx'||pane==='ctxFile'||pane==='ctxBrowser')target=document.getElementById('contextSidePanel');
  else if(pane==='office')target=document.querySelector('.office-float-drawer')||document.querySelector('.office-main .office-drawer');
  else if(pane==='botTask')target=document.getElementById('botTaskPanel');
  let measured=target?target.getBoundingClientRect().width:0;
  if(target&&measured>0&&typeof getComputedStyle==='function'){
    const cs=getComputedStyle(target);
    measured+=(parseFloat(cs.marginLeft)||0)+(parseFloat(cs.marginRight)||0);
  }
  const rounded=Math.round(measured);
  return rounded>0?rounded:(_readSavedPaneWidth(pane)||cfg.def);
}
function initPaneResizers(){
  if(typeof document==='undefined'||typeof window==='undefined')return;
  applySavedPaneWidths();
  if(window.__apPaneResizeInit)return;
  window.__apPaneResizeInit=true;
  let drag=null;
  const endDrag=commit=>{
    if(!drag)return;
    const {pane,handle,cssVar,key,lastW}=drag;
    drag=null;
    document.body.classList.remove('is-resizing-pane');
    handle?.classList?.remove('is-dragging','is-collapse-soon');
    if(commit&&lastW>0){
      const finalW=pane==='botTask'?clampPaneWidth(pane,lastW):lastW;
      try{localStorage.setItem(key,String(finalW));}catch{}
      document.documentElement.style.setProperty(cssVar,`${finalW}px`);
    }
    if(pane==='botTask'){
      _syncBotGraphAfterPaneResize();
    }
    if(pane==='ctxBrowser'||pane==='ctx'||pane==='sidebar'){
      if(typeof syncNativeEmbeddedBrowserFrame==='function'){
        syncNativeEmbeddedBrowserFrame({immediate:true});
        setTimeout(()=>syncNativeEmbeddedBrowserFrame({immediate:true}),60);
      }
      _schedulePaneBrowserSync();
    }
  };
  document.addEventListener('pointerdown',e=>{
    if(e.button!==0)return;
    const handle=e.target?.closest?.('[data-resize-pane]');
    if(!handle)return;
    const pane=handle.dataset.resizePane||'';
    const cfg=PANE_RESIZE_CONFIG[pane];
    if(!cfg)return;
    e.preventDefault();
    if(typeof hideApTooltip==='function')hideApTooltip();
    if(typeof closeApPicker==='function')closeApPicker();
    const startW=_measurePaneWidth(pane);
    const prevSavedW=_readSavedPaneWidth(pane)||cfg.def;
    const wasMaximized=(pane==='ctx'||pane==='ctxBrowser')&&isCtxMaximized();
    const wasStageCollapsed=pane==='office'&&Boolean(document.querySelector('.office-main.office-stage-collapsed'));
    drag={pane,handle,cssVar:cfg.cssVar,key:cfg.key,dir:cfg.dir,startX:e.clientX,startW,prevSavedW,wasMaximized,wasStageCollapsed,lastW:clampPaneWidth(pane,startW,{dragging:true})};
    document.body.classList.add('is-resizing-pane');
    handle.classList.add('is-dragging');
    try{handle.setPointerCapture?.(e.pointerId);}catch{}
  });
  window.addEventListener('pointermove',e=>{
    if(!drag)return;
    const raw=drag.startW+(e.clientX-drag.startX)*drag.dir;
    const containerW=_paneContainerWidth(drag.pane);
    const thresh=_collapseThresholdPx(drag.pane);
    const nearThresh=Math.round(containerW*0.13);
    let otherW=_otherOpenPaneWidth(drag.pane);

    if(raw<thresh){
      const restoreW=Math.max(PANE_RESIZE_CONFIG[drag.pane].minRestore||180,Math.min(containerW-otherW-thresh,drag.prevSavedW));
      document.documentElement.style.setProperty(drag.cssVar,`${restoreW}px`);
      const collapsedPane=drag.pane;
      endDrag(false);
      if(collapsedPane==='ctx'||collapsedPane==='ctxFile'||collapsedPane==='ctxBrowser'){
        setCtxMaximized(false);
        setCtxPanelOpen(false);
        if(typeof render==='function')render();
        toast('已自动收起右侧面板');
      }else if(collapsedPane==='office'){
        setOfficeStageCollapsed(false);
        if(typeof officeState!=='undefined'){officeState.drawerCollapsed=true;officeState.floatDrawerOpen=false;}
        if(typeof render==='function')render();
        toast('已自动收起右侧抽屉');
      }else if(collapsedPane==='botTask'){
        if(typeof botState!=='undefined')botState.rightPanelOpen=false;
        if(typeof render==='function')render();
        toast('已自动收起右侧任务面板');
      }
      return;
    }

    if(drag.pane==='ctx'||drag.pane==='ctxFile'||drag.pane==='ctxBrowser'){
      if(drag.wasMaximized){
        if(containerW-otherW-raw<thresh)return;
        setCtxMaximized(false);
        drag.wasMaximized=false;
      }else if(containerW-otherW-raw<thresh){
        if(!isCtxPanelOpen())return;
        setCtxMaximized(true);
        const safeRestore=Math.max(drag.prevSavedW,Math.round(containerW*0.72));
        document.documentElement.style.setProperty(drag.cssVar,`${safeRestore}px`);
        endDrag(false);
        toast('主区已收起，向右拖动边缘或关闭右侧栏可还原');
        return;
      }
    }

    if(drag.pane==='sidebar'&&otherW>0&&containerW-otherW-raw<thresh){
      setCtxMaximized(false);
      setCtxPanelOpen(false);
      otherW=0;
      toast('已自动收起右侧面板');
    }

    if(drag.pane==='office'){
      if(drag.wasStageCollapsed){
        if(containerW-raw<thresh)return;
        setOfficeStageCollapsed(false);
        drag.wasStageCollapsed=false;
      }else if(containerW-raw<thresh){
        setOfficeStageCollapsed(true);
        endDrag(false);
        toast('主画布已收起，向右拖动边缘或双击可还原');
        return;
      }
    }

    const remainingCenter=containerW-otherW-raw;
    drag.handle?.classList?.toggle('is-collapse-soon',raw<nearThresh||remainingCenter<nearThresh);
    const nextW=clampPaneWidth(drag.pane,raw,{dragging:true});
    drag.lastW=nextW;
    document.documentElement.style.setProperty(drag.cssVar,`${nextW}px`);
    if(typeof syncNativeEmbeddedBrowserFrame==='function'){
      syncNativeEmbeddedBrowserFrame();
    }
  });
  window.addEventListener('pointerup',()=>endDrag(true));
  window.addEventListener('pointercancel',()=>endDrag(true));
  document.addEventListener('dblclick',e=>{
    const handle=e.target?.closest?.('[data-resize-pane]');
    if(!handle)return;
    const pane=handle.dataset.resizePane||'';
    if(PANE_RESIZE_CONFIG[pane])resetPaneWidth(pane);
  });
  document.addEventListener('keydown',e=>{
    const handle=e.target?.closest?.('[data-resize-pane]');
    if(!handle)return;
    const pane=handle.dataset.resizePane||'';
    const cfg=PANE_RESIZE_CONFIG[pane];
    if(!cfg)return;
    if(e.key==='Home'){
      e.preventDefault();
      resetPaneWidth(pane);
      return;
    }
    if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
    e.preventDefault();
    const step=(e.key==='ArrowRight'?16:-16)*cfg.dir;
    const nextW=clampPaneWidth(pane,_measurePaneWidth(pane)+step);
    try{localStorage.setItem(cfg.key,String(nextW));}catch{}
    document.documentElement.style.setProperty(cfg.cssVar,`${nextW}px`);
    if(pane==='ctxBrowser'||pane==='ctx')_schedulePaneBrowserSync();
    if(pane==='botTask')_syncBotGraphAfterPaneResize();
  });
  window.addEventListener('resize',()=>{applySavedPaneWidths();_schedulePaneBrowserSync();});
}
if(typeof window!=='undefined'){
  window.setCtxMaximized=setCtxMaximized;
  window.isCtxMaximized=isCtxMaximized;
}
const RAIL_ONLY_PAGES=new Set(['bot','schedules','workflow','today','team','projects','knowledge']);
let _railOnlyPaneOpenPage='';
function pageDefaultsRailOnly(){
  return false;
}
function isSidebarCollapsed(){
  return false;
}
function isSidebarPaneCollapsed(){
  return false;
}
function setSidebarCollapsed(){
  _railOnlyPaneOpenPage='';
  try{localStorage.removeItem(SIDEBAR_COLLAPSED_KEY);}catch{}
  if(typeof document!=='undefined'){
    const ws=document.getElementById('workspace');
    if(ws)ws.classList.remove('sidebar-collapsed');
  }
  return false;
}
function toggleSidebarPane(){
  return setSidebarCollapsed(false);
}
let ctxPanelMode='home',ctxBrowserOpen=false,ctxFilePreview=null,ctxReviewState=null,ctxTasksExpanded=false,ctxFilesExpanded=false,ctxFilesTab='workspace',ctxFileViewMode='preview',_ctxHeadCache='';
let ctxFileWrap=(()=>{try{return localStorage.getItem('apliot.filePreviewWrap.v1')!=='0';}catch{return true;}})();
const ctxTreeCache=new Map(),ctxTreeExpanded=new Map(),ctxWsSearchCache=new Map(),expandedTurnChanges=new Set();
function isCtxPanelOpen(){
  try{return localStorage.getItem(CTX_PANEL_OPEN_KEY)==='1';}catch{return false;}
}
function setCtxPanelOpen(flag){
  const v=Boolean(flag);
  try{localStorage.setItem(CTX_PANEL_OPEN_KEY,v?'1':'0');}catch{}
  if(typeof document!=='undefined'){
    const mob=typeof isMobileViewport==='function'&&isMobileViewport();
    const show=v&&!mob&&Boolean(typeof data!=='undefined'&&data);
    const ws=document.getElementById('workspace');
    const panel=document.getElementById('contextSidePanel');
    const prevOpen=Boolean(ws?.classList?.contains('has-ctx-panel'));
    const prevBrowser=Boolean(ws?.classList?.contains('has-ctx-browser'));
    const nextBrowser=show&&ctxPanelMode==='browser';
    if(ws){
      ws.classList.toggle('has-ctx-panel',show);
      ws.classList.toggle('has-ctx-browser',nextBrowser);
      ws.classList.toggle('has-ctx-file',show&&ctxPanelMode==='file');
      if(!show)ws.classList.remove('ctx-maximized');
    }
    if(panel){
      panel.hidden=!show;
      panel.classList.toggle('is-browser-mode',nextBrowser);
    }
    const resizeH=document.getElementById('ctxResizeHandle');
    if(resizeH)resizeH.dataset.resizePane=(ctxPanelMode==='browser')?'ctxBrowser':(ctxPanelMode==='file'?'ctxFile':'ctx');
    if(!show&&typeof detachBrowserLiveStream==='function')detachBrowserLiveStream();
    if(prevOpen!==show&&typeof handleBotRightPanelAutoYield==='function'){
      handleBotRightPanelAutoYield(show);
    }
    if((prevOpen!==show||prevBrowser!==nextBrowser)&&typeof data!=='undefined'&&data&&!$('#appTitlebar')?.hidden&&typeof renderAppTitlebar==='function'){
      renderAppTitlebar();
    }
  }
  return v;
}
function resolveActiveProjectLine(){
  if(typeof page!=='undefined'&&(page==='bot'||page==='today')&&typeof botState!=='undefined'){
    const embTid=typeof getBotEmbeddedTaskId==='function'?getBotEmbeddedTaskId():'';
    if(embTid&&typeof data!=='undefined'&&data){
      const obj=(data.tasks||[]).find(x=>x.id===embTid)||(data.candidates||[]).find(x=>x.id===embTid);
      if(obj?.line)return obj.line;
    }
    if(botState.activeDetail?.matter?.line)return botState.activeDetail.matter.line;
    if(botState.line)return botState.line;
  }
  if(typeof line==='string'&&line)return line;
  if(typeof page!=='undefined'){
    if(page==='session'&&typeof sessionTarget!=='undefined'&&sessionTarget?.id&&typeof data!=='undefined'&&data){
      const obj=(data.tasks||[]).find(x=>x.id===sessionTarget.id)||(data.candidates||[]).find(x=>x.id===sessionTarget.id);
      if(obj?.line)return obj.line;
    }
    if(page==='agent'&&typeof activeThread!=='undefined'&&activeThread?.line)return activeThread.line;
  }
  return '';
}
const BUBBLE_SKINS=[['auto','跟随主题'],['codex','Codex 暗黑'],['warm','暖木手账'],['glass','磨砂玻璃']];
function currentTheme(){
  try{
    const saved=localStorage.getItem(THEME_STORAGE_KEY);
    if(saved==='dark'||saved==='light')return saved;
  }catch{}
  try{
    if(typeof window!=='undefined'&&window.matchMedia?.('(prefers-color-scheme: dark)')?.matches)return 'dark';
  }catch{}
  return 'light';
}
function applyTheme(mode,persist=true){
  const m=mode==='dark'?'dark':'light';
  if(persist){try{localStorage.setItem(THEME_STORAGE_KEY,m);}catch{}}
  if(typeof document!=='undefined'){
    document.documentElement.dataset.theme=m;
    const meta=document.querySelector('meta[name="theme-color"]');
    if(meta)meta.setAttribute('content',m==='dark'?'#0F1013':'#F2F4F7');
    if(typeof _syncTaskIslandSurfaceTone==='function')_syncTaskIslandSurfaceTone();
    if(typeof refreshSettingsQuickMenuInPlace==='function'&&document.getElementById('apSettingsQuickMenu'))refreshSettingsQuickMenuInPlace();
  }
  return m;
}
function currentBubbleSkin(){
  try{
    const s=localStorage.getItem(BUBBLE_SKIN_STORAGE_KEY)||'auto';
    return BUBBLE_SKINS.some(([id])=>id===s)?s:'auto';
  }catch{return 'auto';}
}
function applyBubbleSkin(skin,persist=true){
  const valid=BUBBLE_SKINS.some(([id])=>id===skin)?skin:'auto';
  if(persist){try{localStorage.setItem(BUBBLE_SKIN_STORAGE_KEY,valid);}catch{}}
  if(typeof document!=='undefined'){
    document.documentElement.dataset.bubbleSkin=valid;
    if(typeof _syncTaskIslandSurfaceTone==='function')_syncTaskIslandSurfaceTone();
    if(typeof refreshSettingsQuickMenuInPlace==='function'&&document.getElementById('apSettingsQuickMenu'))refreshSettingsQuickMenuInPlace();
  }
  return valid;
}
if(typeof document!=='undefined'){
  applyTheme(currentTheme(),false);
  applyBubbleSkin(currentBubbleSkin(),false);
  try{
    const mq=window.matchMedia?.('(prefers-color-scheme: dark)');
    mq?.addEventListener?.('change',()=>{
      try{if(localStorage.getItem(THEME_STORAGE_KEY))return;}catch{}
      applyTheme(currentTheme(),false);
      if(typeof render==='function')render();
    });
  }catch{}
}
function bubbleSkinDotsHtml(extraClass=''){
  const cur=currentBubbleSkin();
  return `<div class="skin-dots ${extraClass}" role="group" aria-label="气泡皮肤">${BUBBLE_SKINS.map(([id,lbl])=>`<button type="button" class="skin-dot skin-dot-${id} ${cur===id?'active':''}" data-cmd="bubbleskin" data-key="${id}" title="气泡皮肤：${esc(lbl)}" aria-label="气泡皮肤：${esc(lbl)}" aria-pressed="${cur===id}"></button>`).join('')}</div>`;
}
const stageNames = {candidates:'待我确认',active:'自动推进',blocked:'例外停靠',done:'交付阅读'};
const stageHints = {candidates:'本人确认后才派工',active:'执行与验收',blocked:'等待你的决定',done:'结果与验收回执'};
const pageIcons = {bot:'botNav',agent:'chat',office:'office',workflow:'branch',skins:'palette',today:'botNav',team:'users',schedules:'calendarCheck',projects:'target',skills:'skills',knowledge:'book',usage:'barChart',settings:'settings'};
const runtimeNames = {'codex-deepseek':'Codex · DeepSeek','deepseek-direct':'DeepSeek 直连','provider-direct':'可插拔模型直连','local-deterministic':'本地确定性编排',briefing:'工作台简报'};
let focusedId='', detailId='', detailReturn='agent', readerPanel='body', showArchived=false, settingsOpen=false, settingsSection='set-sec-ai';
const previousMaterial=new Map();
const collapsedOrgs=new Set();
const expandedOrgLists=new Set();
const manualOrgToggle=new Set();
const SB_VIEW_KEY='apliot.sbView.v2';
const SB_VIEW_DEFAULTS={groupBy:'flat',itemSort:'updated',projectSort:'default',statusFilter:'all',projectFilter:'',archivedOnly:false};
function loadSbView(){
  const base={...SB_VIEW_DEFAULTS};
  try{
    if(typeof localStorage==='undefined')return base;
    const raw=localStorage.getItem(SB_VIEW_KEY);
    if(!raw)return base;
    const parsed=JSON.parse(raw);
    if(!parsed||typeof parsed!=='object')return base;
    if(['project','flat'].includes(parsed.groupBy))base.groupBy=parsed.groupBy;
  }catch(_){}
  return base;
}
let sbView=loadSbView();
function saveSbView(){
  try{if(typeof localStorage!=='undefined')localStorage.setItem(SB_VIEW_KEY,JSON.stringify(sbView));}catch(_){}
}
function isSbViewFiltered(){
  return Boolean(sbView.projectFilter)||sbView.itemSort!==SB_VIEW_DEFAULTS.itemSort||sbView.projectSort!==SB_VIEW_DEFAULTS.projectSort||sbView.statusFilter!==SB_VIEW_DEFAULTS.statusFilter||sbView.archivedOnly!==SB_VIEW_DEFAULTS.archivedOnly;
}
function isSbViewDefault(){
  return !isSbViewFiltered()&&sbView.groupBy===SB_VIEW_DEFAULTS.groupBy;
}
function resetSbView(){
  sbView={...SB_VIEW_DEFAULTS};
  saveSbView();
}
const SB_SECTIONS_KEY='apliot.sbSections.v1';
const SB_SECTION_IDS=['pinned','projects','recents'];
function loadCollapsedSbSections(){
  const set=new Set();
  try{
    if(typeof localStorage==='undefined')return set;
    const raw=localStorage.getItem(SB_SECTIONS_KEY);
    if(!raw)return set;
    const parsed=JSON.parse(raw);
    if(Array.isArray(parsed)){
      for(const k of parsed){if(SB_SECTION_IDS.includes(k))set.add(k);}
    }
  }catch(_){}
  return set;
}
const collapsedSbSections=loadCollapsedSbSections();
function saveCollapsedSbSections(){
  try{if(typeof localStorage!=='undefined')localStorage.setItem(SB_SECTIONS_KEY,JSON.stringify([...collapsedSbSections]));}catch(_){}
}
function toggleSbSection(secKey){
  if(!SB_SECTION_IDS.includes(secKey))return;
  if(collapsedSbSections.has(secKey))collapsedSbSections.delete(secKey);
  else collapsedSbSections.add(secKey);
  saveCollapsedSbSections();
}
function relativeTime(ts){
  if(!ts)return '';
  const diff=Math.max(0,Math.floor(Date.now()/1000)-Number(ts));
  if(diff<60)return '刚刚';
  if(diff<3600)return Math.floor(diff/60)+'m';
  if(diff<86400)return Math.floor(diff/3600)+'h';
  return Math.floor(diff/86400)+'d';
}
function modeSwitcher(activeMode){
  return `<div class="mode-switch" role="tablist" aria-label="主舞台视图切换">`+
    `<button type="button" role="tab" class="mode-tab ${activeMode==='office'?'active':''}" aria-selected="${activeMode==='office'}" data-cmd="mode" data-key="office" data-tip="像素办公室全景调度" data-tip-pos="bottom">${ICONS.office}<span>办公室调度</span></button>`+
    `<button type="button" role="tab" class="mode-tab ${activeMode==='session'?'active':''}" aria-selected="${activeMode==='session'}" data-cmd="mode" data-key="session" data-tip="沉浸式全屏任务会话" data-tip-pos="bottom">${ICONS.chat}<span>${viewUiText('会话')}</span></button>`+
    `</div>`;
}
function orgDotClass(id){
  const n=data.lines.findIndex(x=>x.id===id);
  return id==='personal'?'personal':n%2?'rnd':'support';
}
function org(id){
  const tone=orgDotClass(id);
  return `<span class="org-tag"><i class="org-dot dot-${tone}"></i>${esc(lineName(id))}</span>`;
}
function pill(label,tone='muted'){return `<span class="pill-status pill-${tone}">${esc(label)}</span>`;}
function selectPill(selectHtml,extraClass=''){return `<span class="select-pill ${extraClass}">${selectHtml}<span class="select-pill-caret" aria-hidden="true">${ICONS.chevronDown}</span></span>`;}
function modelRuntimeModeOptions(agentCoreOn=false){
  const sel=agentCoreOn?'core':'direct';
  return [
    {value:'direct',label:viewUiText('纯对话'),badge:viewUiText('默认'),icon:'chat',desc:viewUiText('纯模型流式对话，不调用本地文件或命令工具'),selected:sel==='direct'},
    {value:'core',label:viewUiText('带本地工具'),icon:'spark',desc:viewUiText('允许读取项目文件、执行命令与调用 MCP 工具'),selected:sel==='core'},
  ];
}
const _AP_APPROVAL_PICKER_IDS=new Set(['botApprovalMode','botStartPolicyPicker','agentExecMode','sessionFollowupMode','sessionActiveMode','officeOmniMode','briefingReplyMode']);
function officeModeOptions(cuEnabled,allowCu=true,selected='turbo'){
  const normSel=(selected==='computer_use'||selected==='plan'||!selected)?'turbo':selected;
  const turboDesc=cuEnabled?'可读写与联网（含已授权本机能力）':'无需确认，可读写本机与联网';
  return [
    {value:'turbo',label:viewUiText('自动推进'),badge:viewUiText('默认'),icon:'shieldAlert',desc:viewUiText(turboDesc),selected:normSel==='turbo'},
    {value:'review',label:viewUiText('每次审批'),icon:'hand',desc:viewUiText('先入待审清单，拍板后再执行'),selected:normSel==='review'},
    {value:'sandbox',label:viewUiText('离线沙盒'),icon:'shield',desc:viewUiText('仅基于已有输入分析；不能主动读取本机或 Gateway 实时数据'),selected:normSel==='sandbox'},
    {value:'read_only',label:viewUiText('受控只读工具（未启用）'),icon:'eye',desc:viewUiText('需经过验证的限定工具与路径权限；当前 CLI / Gateway 不支持，不会扩大权限'),disabled:true,baseDisabled:true},
  ];
}
function botModeOptions(cuEnabled,allowCu=true,selected='turbo'){
  const normSel=String(selected||'turbo').trim().toLowerCase()||'turbo';
  const base=officeModeOptions(cuEnabled,allowCu,normSel==='direct'?'__none__':normSel);
  return [
    {value:'direct',label:viewUiText('直连代理'),icon:'bolt',desc:viewUiText('跳过秘书与验收，直达所选 CLI/模型并原生自找项目上下文'),selected:normSel==='direct'},
    ...base.map(o=>normSel==='direct'?{...o,selected:false}:o),
  ];
}
function officeFlowOptions(curFlow='brief',isCu=false){
  return [
    {value:'brief',label:'文稿交付',icon:'fileText',desc:'提炼结构化结论与可执行建议',selected:curFlow==='brief'},
    {value:'research',label:'调研报告',icon:'search',desc:'多源检索核验并附依据来源',selected:curFlow==='research'},
    {value:'build',label:'研发交付',icon:'code',desc:'代码实现、测试回归与改动清单',selected:curFlow==='build'},
    {value:'archive',label:'原文归档',icon:'archive',desc:'逐字留存原文并生成索引摘要',selected:curFlow==='archive',disabled:Boolean(isCu),baseDisabled:Boolean(isCu)},
  ];
}
function priorityPickerOptions(cur=1){
  const v=String(Number(cur??1));
  return [
    {value:'2',label:'高优先级',shortLabel:'优先级 · 高',desc:'排在同线队列最前，空闲时优先领取',dot:'warn',selected:v==='2'},
    {value:'1',label:'普通优先级',shortLabel:'优先级 · 普通',desc:'按创建时间顺序正常排队',dot:'muted',selected:v==='1'},
    {value:'0',label:'低优先级',shortLabel:'优先级 · 低',desc:'让位于高优与普通任务后再执行',dot:'off',selected:v==='0'},
  ];
}
function apLeadHtml(icon,dot,logo){
  if(logo){
    const raw=String(logo).trim();
    let ico='';
    if(raw==='auto'||raw.startsWith('route:'))ico=ICONS.spark;
    else if(raw==='none')ico=ICONS.minus||'';
    else if(raw==='chat')ico=ICONS.chat;
    else if(raw==='local')ico=ICONS.laptop;
    else if(raw.startsWith('model:')){
      const body=raw.slice(6);
      const pid=body.split(':')[0]||'';
      ico=typeof providerIcon==='function'?providerIcon(pid,body):ICONS.server;
    }else if(typeof cliIcon==='function'){
      ico=cliIcon(raw);
    }else{
      ico=ICONS.terminal;
    }
    return `<span class="ap-opt-lead ap-opt-logo">${ico}</span>`;
  }
  if(dot)return `<span class="ap-opt-lead"><i class="ap-opt-dot dot-${esc(dot)}"></i></span>`;
  if(icon&&ICONS[icon])return `<span class="ap-opt-lead">${ICONS[icon]}</span>`;
  return '';
}
function richPicker(cfg){
  const opts=Array.isArray(cfg?.options)?cfg.options:[];
  const pickerId=cfg?.id||(cfg?.name?'apSel_'+cfg.name:'apSel_'+Math.random().toString(36).slice(2,8));
  const sel=opts.find(o=>o.selected)||opts.find(o=>!o.disabled)||opts[0]||{value:'',label:''};
  const optHtml=opts.map(o=>{
    const attrs=[
      `value="${esc(o.value)}"`,
      o.selected?'selected':'',
      o.disabled?'disabled':'',
      o.baseDisabled!==undefined?`data-base-disabled="${o.baseDisabled?'1':'0'}"`:'',
      o.shortLabel?`data-short="${esc(o.shortLabel)}"`:'',
      o.badge?`data-badge="${esc(o.badge)}"`:'',
      o.badgeTone?`data-badge-tone="${esc(o.badgeTone)}"`:'',
      o.optTone?`data-opt-tone="${esc(o.optTone)}"`:'',
      o.desc?`data-desc="${esc(o.desc)}"`:'',
      o.icon?`data-icon="${esc(o.icon)}"`:'',
      o.dot?`data-dot="${esc(o.dot)}"`:'',
      o.logo?`data-logo="${esc(o.logo)}"`:'',
      o.sepBefore?'data-sep-before="1"':'',
    ].filter(Boolean).join(' ');
    return `<option ${attrs}>${esc(o.label)}</option>`;
  }).join('');
  const attrs=[
    `id="${esc(pickerId)}"`,
    cfg.name?`name="${esc(cfg.name)}"`:'',
    cfg.btnClass?`class="${esc(cfg.btnClass)}"`:'',
    cfg.ariaLabel?`aria-label="${esc(cfg.ariaLabel)}"`:'',
    cfg.dataAttrs||'',
    cfg.disabled?'disabled':'',
  ].filter(Boolean).join(' ');
  const activeText=sel.shortLabel||sel.label||'';
  const activeLead=apLeadHtml(sel.icon,sel.dot,sel.logo);
  const caretSvg=(cfg?.extraClass&&String(cfg.extraClass).includes('select-pill-mc-ctx'))?ICONS.chevronsUD:ICONS.chevronDown;
  const anchorAttr=cfg?.anchorSelector?` data-picker-anchor="${esc(cfg.anchorSelector)}"`:'';
  const maxHNum=Number(cfg?.maxHeight);
  const maxHAttr=Number.isFinite(maxHNum)&&maxHNum>=160?` data-picker-max-height="${Math.round(maxHNum)}"`:'';
  return `<span class="select-pill is-custom-picker ${esc(cfg.extraClass||'')}" data-picker-title="${esc(cfg.title||cfg.ariaLabel||'')}" data-picker-layout="${esc(cfg.layout||'compact')}" data-picker-align="${esc(cfg.align||'left')}"${anchorAttr}${maxHAttr}>`
    +`<select ${attrs}>${optHtml}</select>` /* select: richPicker */
    +`<button type="button" class="ap-picker-btn ${esc(cfg.btnClass||'')}" data-picker-trigger="${esc(pickerId)}" aria-haspopup="listbox" aria-expanded="false" aria-label="${esc(cfg.ariaLabel||cfg.title||'')}" ${cfg.title?`title="${esc(cfg.title)}"`:''} ${cfg.disabled?'disabled':''}>`
    +activeLead
    +`<span class="ap-picker-label">${esc(activeText)}</span>`
    +`<span class="select-pill-caret" aria-hidden="true">${caretSvg}</span>`
    +`</button></span>`;
}
let _apOpenTrigger=null,_apPosRaf=0;
function syncApPickerButton(selectEl){
  if(!selectEl||typeof document==='undefined')return;
  const wrap=selectEl.closest?.('.select-pill.is-custom-picker');
  if(!wrap)return;
  const btn=wrap.querySelector('.ap-picker-btn');
  if(!btn)return;
  btn.disabled=Boolean(selectEl.disabled);
  if(wrap.classList.contains('is-exec-cascade')&&typeof syncExecCascadeTrigger==='function'){
    let p={};
    try{p=JSON.parse(wrap.dataset.cascadeParams||'{}');}catch(_){p={};}
    syncExecCascadeTrigger(btn,wrap.dataset.cascadeAgent||selectEl.value||'auto',p);
    return;
  }
  const opt=selectEl.options[selectEl.selectedIndex]||selectEl.options[0];
  if(opt){
    const textEl=btn.querySelector('.ap-picker-label');
    if(textEl)textEl.textContent=opt.dataset.short||opt.textContent||'';
    const oldLead=btn.querySelector('.ap-opt-lead');
    const html=apLeadHtml(opt.dataset.icon||'',opt.dataset.dot||'',opt.dataset.logo||'');
    if(html){
      if(oldLead)oldLead.outerHTML=html;
      else btn.insertAdjacentHTML('afterbegin',html);
    }else if(oldLead){
      oldLead.remove();
    }
  }
}
function syncAllApPickers(scope){
  if(typeof document==='undefined')return;
  for(const sel of (scope||document).querySelectorAll('.select-pill.is-custom-picker>select'))syncApPickerButton(sel);
  for(const inp of (scope||document).querySelectorAll('.ap-date-picker>input[type="hidden"]'))syncApDateButton(inp);
}
let _apDeferredRenderAfterPopover=false;
let _deferredInteractionRender=false,_deferredInteractionTimer=0;
let _apPickerDismissPointer=null;
function flushDeferredInteractionRender(){
  if(!_deferredInteractionRender||_deferredInteractionTimer||_apPickerDismissPointer!==null)return;
  _deferredInteractionTimer=setTimeout(()=>{
    _deferredInteractionTimer=0;
    if(_deferredInteractionRender)render({quietPoll:true,afterInteraction:true});
  },0);
}
function closeApPicker(){
  if(typeof document==='undefined')return;
  if(_apPosRaf){cancelAnimationFrame(_apPosRaf);_apPosRaf=0;}
  if(typeof _stopEffortStardust==='function')_stopEffortStardust();
  if(typeof _clearCascadeHoverTimer==='function')_clearCascadeHoverTimer();
  if(typeof _apCascadeCloseTimer!=='undefined'&&_apCascadeCloseTimer){clearTimeout(_apCascadeCloseTimer);_apCascadeCloseTimer=0;}
  if(typeof _apCascadeState!=='undefined'&&_apCascadeState){_apCascadeState=null;}
  if(typeof _apDatePickerState!=='undefined'&&_apDatePickerState){_apDatePickerState=null;}
  const pop=document.getElementById('apPopover');
  if(pop)pop.remove();
  if(_apOpenTrigger){
    _apOpenTrigger.setAttribute('aria-expanded','false');
    _apOpenTrigger.closest('.select-pill')?.classList.remove('is-open');
    _apOpenTrigger.closest('.ap-date-picker')?.classList.remove('is-open');
    const dock=_apOpenTrigger.closest('#officeOmniDock');
    if(dock){
      dock.classList.remove('has-open-picker');
      const activeInDock=document.activeElement&&dock.contains(document.activeElement);
      if(!activeInDock)dock.classList.remove('is-focused');
    }
    _apOpenTrigger=null;
  }
  for(const el of document.querySelectorAll('.select-pill.is-open'))el.classList.remove('is-open');
  for(const el of document.querySelectorAll('.ap-date-picker.is-open'))el.classList.remove('is-open');
  for(const el of document.querySelectorAll('.has-open-picker'))el.classList.remove('has-open-picker');
  if(_apDeferredRenderAfterPopover){
    _apDeferredRenderAfterPopover=false;
    _deferredInteractionRender=true;
  }
  flushDeferredInteractionRender();
}
function isPickerDarkContext(trigger){
  if(typeof document==='undefined'||!trigger)return false;
  if(document.documentElement.dataset.theme==='dark')return true;
  if(trigger.closest('.office-page.is-fullscreen, .theme-atc, .skin-codex'))return true;
  if(trigger.closest('#officeOmniDock'))return false;
  return false;
}
function webZoomFactor(){
  if(typeof document==='undefined')return 1;
  const raw=Number(document.documentElement?.dataset?.webZoom||100);
  return Number.isFinite(raw)&&raw>0?raw/100:1;
}
function zoomedRect(el){
  const r=el.getBoundingClientRect();
  const z=webZoomFactor();
  if(z===1)return r;
  return {left:r.left/z,right:r.right/z,top:r.top/z,bottom:r.bottom/z,width:r.width/z,height:r.height/z};
}
function zoomedViewport(){
  const z=webZoomFactor();
  return {w:(window.innerWidth||1280)/z,h:(window.innerHeight||800)/z};
}
function positionApPopover(pop,trigger,align,preferUp=true,maxHeightCap=340){
  const {w:vw,h:vh}=zoomedViewport();
  const margin=12,gap=8;
  const tr=zoomedRect(trigger);
  const pr=zoomedRect(pop);
  const popW=Math.min(pr.width||280,vw-margin*2);
  let left=align==='right'?(tr.right-popW):tr.left;
  left=Math.max(margin,Math.min(left,vw-popW-margin));
  const spaceAbove=tr.top-margin-gap;
  const spaceBelow=vh-tr.bottom-margin-gap;
  const naturalH=pop.scrollHeight||pr.height||240;
  const capH=Math.max(160,Number(maxHeightCap)||340);
  const openUp=preferUp?(spaceAbove>=Math.min(naturalH,210)||spaceAbove>=spaceBelow):(spaceBelow<Math.min(naturalH,180)&&spaceAbove>spaceBelow);
  pop.classList.toggle('open-up',openUp);
  pop.classList.toggle('open-down',!openUp);
  pop.style.left=Math.round(left)+'px';
  pop.style.right='auto';
  if(openUp){
    pop.style.top='auto';
    pop.style.bottom=Math.round(vh-tr.top+gap)+'px';
    pop.style.maxHeight=Math.min(capH,Math.max(160,Math.floor(spaceAbove)))+'px';
  }else{
    pop.style.bottom='auto';
    pop.style.top=Math.round(tr.bottom+gap)+'px';
    pop.style.maxHeight=Math.min(capH,Math.max(160,Math.floor(spaceBelow)))+'px';
  }
}
function openApPicker(trigger){
  if(typeof document==='undefined'||!trigger||trigger.disabled)return;
  const wrap=trigger.closest('.select-pill.is-custom-picker');
  if(wrap?.classList.contains('is-exec-cascade')&&typeof openExecCascadePopover==='function'){
    openExecCascadePopover(trigger);
    return;
  }
  if(_apOpenTrigger===trigger&&document.getElementById('apPopover')){closeApPicker();return;}
  closeApPicker();
  if(typeof closeGitBranchPopover==='function')closeGitBranchPopover();
  if(typeof closeModelParamsPopover==='function')closeModelParamsPopover();
  const selectEl=wrap?.querySelector('select');
  if(!wrap||!selectEl)return;
  const title=wrap.dataset.pickerTitle||'';
  const layout=wrap.dataset.pickerLayout||'compact';
  const align=wrap.dataset.pickerAlign||'left';
  const anchorSel=wrap.dataset.pickerAnchor||'';
  const anchorEl=(anchorSel&&trigger.closest(anchorSel))||trigger;
  const maxHeightCap=Number(wrap.dataset.pickerMaxHeight)||340;
  const dark=isPickerDarkContext(trigger);
  const pop=document.createElement('div');
  pop.id='apPopover';
  const isApprovalMode=_AP_APPROVAL_PICKER_IDS.has(selectEl.id||'');
  pop.className=`ap-popover ${dark?'is-dark':'is-light'} is-${layout}${isApprovalMode?' is-approval-mode':''}`;
  pop.setAttribute('role','listbox');
  if(title)pop.setAttribute('aria-label',title);
  pop.dataset.forSelect=selectEl.id||'';
  let optsHtml='';
  for(const opt of Array.from(selectEl.options)){
    const isSel=opt.value===selectEl.value;
    const isDis=Boolean(opt.disabled);
    const badge=opt.dataset.badge||'';
    const badgeTone=opt.dataset.badgeTone||'neutral';
    const optTone=opt.dataset.optTone||'';
    const desc=opt.dataset.desc||'';
    const lead=apLeadHtml(opt.dataset.icon||'',opt.dataset.dot||'',opt.dataset.logo||'');
    if(opt.dataset.sepBefore==='1')optsHtml+='<div class="ap-popover-sep" role="separator"></div>';
    optsHtml+=`<button type="button" class="ap-popover-opt${optTone?' tone-'+esc(optTone):''}${isSel?' is-selected is-highlighted':''}${isDis?' is-disabled':''}" role="option" aria-selected="${isSel?'true':'false'}" ${isDis?'disabled aria-disabled="true"':''} data-value="${esc(opt.value)}">`
      +lead
      +`<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${esc(opt.textContent||'')}</span>`
      +(badge?`<span class="ap-opt-badge tone-${esc(badgeTone)}">${esc(badge)}</span>`:'')
      +`</span>${desc?`<span class="ap-opt-desc">${esc(desc)}</span>`:''}</span>`
      +`<span class="ap-opt-check" aria-hidden="true">${isSel?ICONS.check:''}</span>`
      +`</button>`;
  }
  const footerHtml=(selectEl.id==='botV4LinePicker'&&typeof buildBotLinePickerFooterHtml==='function')
    ?String(buildBotLinePickerFooterHtml()||'')
    :'';
  pop.innerHTML=(title?`<div class="ap-popover-head">${esc(title)}</div>`:'')+`<div class="ap-popover-list">${optsHtml}</div>`+footerHtml;
  const mountHost=trigger.closest('dialog')||(document.fullscreenElement&&document.fullscreenElement.contains(trigger)?document.fullscreenElement:document.body);
  mountHost.appendChild(pop);
  wrap.classList.add('is-open');
  trigger.setAttribute('aria-expanded','true');
  const dock=trigger.closest('#officeOmniDock');
  if(dock){
    dock.classList.add('has-open-picker');
    dock.classList.add('is-focused');
  }
  _apOpenTrigger=trigger;
  positionApPopover(pop,anchorEl,align,true,maxHeightCap);
  if(dock&&typeof requestAnimationFrame==='function'){
    const startTs=performance.now();
    const track=()=>{
      if(_apOpenTrigger!==trigger||!document.getElementById('apPopover'))return;
      positionApPopover(pop,anchorEl,align,true,maxHeightCap);
      if(performance.now()-startTs<320)_apPosRaf=requestAnimationFrame(track);
      else _apPosRaf=0;
    };
    _apPosRaf=requestAnimationFrame(track);
  }
  const selOpt=pop.querySelector('.ap-popover-opt.is-selected');
  if(selOpt)selOpt.scrollIntoView({block:'nearest'});
}
function commitApPickerChoice(optBtn){
  const pop=document.getElementById('apPopover');
  if(!pop||!optBtn||optBtn.disabled)return;
  const val=optBtn.dataset.value??'';
  const trigger=_apOpenTrigger;
  const selectEl=(trigger?.closest('.select-pill.is-custom-picker')?.querySelector('select'))
    ||(pop.dataset.forSelect?document.getElementById(pop.dataset.forSelect):null);
  closeApPicker();
  if(!selectEl)return;
  const changed=selectEl.value!==val;
  selectEl.value=val;
  syncApPickerButton(selectEl);
  if(changed){
    selectEl.dispatchEvent(new Event('input',{bubbles:true}));
    selectEl.dispatchEvent(new Event('change',{bubbles:true}));
  }
  trigger?.focus({preventScroll:true});
}

// ── Custom Floating Date Picker (richDatePicker + #apPopover.is-date-picker) ──
let _apDatePickerState=null;
const _AP_DP_WEEKDAYS=['一','二','三','四','五','六','日'];
const _AP_DP_CN_DOW=['周日','周一','周二','周三','周四','周五','周六'];
function _apDpPad2(n){return String(n).padStart(2,'0');}
function _apDpFormatIso(y,m0,d){return `${y}-${_apDpPad2(m0+1)}-${_apDpPad2(d)}`;}
function _apDpParseIso(raw){
  const m=String(raw||'').trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if(!m)return null;
  const y=Number(m[1]),mo=Number(m[2]),d=Number(m[3]);
  if(mo<1||mo>12||d<1||d>31)return null;
  const dt=new Date(y,mo-1,d);
  if(dt.getFullYear()!==y||dt.getMonth()!==mo-1||dt.getDate()!==d)return null;
  return {y,m0:mo-1,d,dt,iso:_apDpFormatIso(y,mo-1,d)};
}
function _apDpToday(){
  const now=new Date();
  return {y:now.getFullYear(),m0:now.getMonth(),d:now.getDate(),iso:_apDpFormatIso(now.getFullYear(),now.getMonth(),now.getDate())};
}
function _apDpAddDays(baseDate,delta){
  const dt=new Date(baseDate.getFullYear(),baseDate.getMonth(),baseDate.getDate()+delta);
  return _apDpFormatIso(dt.getFullYear(),dt.getMonth(),dt.getDate());
}
function _apDpFormatPreview(iso){
  const p=_apDpParseIso(iso);
  if(!p)return '未选择日期';
  return `${p.y}年${p.m0+1}月${p.d}日 · ${_AP_DP_CN_DOW[p.dt.getDay()]}`;
}
function richDatePicker(cfg){
  const parsed=_apDpParseIso(cfg?.value);
  const cleanVal=parsed?parsed.iso:'';
  const inputId=cfg?.id||(cfg?.name?'apDate_'+cfg.name:'apDate_'+Math.random().toString(36).slice(2,8));
  const placeholder=cfg?.placeholder||'选择日期';
  const ariaLabel=cfg?.ariaLabel||cfg?.title||placeholder;
  const align=cfg?.align||'left';
  const clearable=cfg?.clearable!==false;
  const nameAttr=cfg?.name?` name="${esc(cfg.name)}"`:'';
  const disAttr=cfg?.disabled?' disabled':'';
  const titleAttr=cfg?.title?` title="${esc(cfg.title)}"`:'';
  return `<span class="ap-date-picker ${esc(cfg?.extraClass||'')}" data-date-title="${esc(ariaLabel)}" data-date-align="${esc(align)}" data-date-placeholder="${esc(placeholder)}" data-date-clearable="${clearable?'1':'0'}">`
    +`<input type="hidden" id="${esc(inputId)}"${nameAttr} value="${esc(cleanVal)}"${disAttr}>`
    +`<button type="button" class="ap-date-btn ${esc(cfg?.btnClass||'')}${cleanVal?'':' is-placeholder'}" data-date-trigger="${esc(inputId)}" aria-haspopup="dialog" aria-expanded="false" aria-label="${esc(ariaLabel)}"${titleAttr}${disAttr}>`
    +`<span class="ap-date-label">${esc(cleanVal||placeholder)}</span>`
    +`<span class="ap-date-ico" aria-hidden="true">${ICONS.calendar}</span>`
    +`</button></span>`;
}
function syncApDateButton(inputEl){
  if(!inputEl||typeof document==='undefined')return;
  const wrap=inputEl.closest?.('.ap-date-picker');
  if(!wrap)return;
  const btn=wrap.querySelector('.ap-date-btn');
  if(!btn)return;
  const placeholder=wrap.dataset.datePlaceholder||'选择日期';
  const parsed=_apDpParseIso(inputEl.value);
  const cleanVal=parsed?parsed.iso:'';
  if(inputEl.value!==cleanVal)inputEl.value=cleanVal;
  btn.disabled=Boolean(inputEl.disabled);
  btn.classList.toggle('is-placeholder',!cleanVal);
  const lbl=btn.querySelector('.ap-date-label');
  if(lbl)lbl.textContent=cleanVal||placeholder;
}
function _renderApDatePopoverBody(pop){
  const st=_apDatePickerState;
  if(!pop||!st)return;
  const today=_apDpToday();
  const todayDt=new Date(today.y,today.m0,today.d);
  const monthEndDt=new Date(today.y,today.m0+1,0);
  const isMonthEnd=today.d===monthEndDt.getDate();
  const endTargetDt=isMonthEnd?new Date(today.y,today.m0+2,0):monthEndDt;
  const presets=[
    {label:viewUiText('今天'),iso:today.iso},
    {label:'3 天后',iso:_apDpAddDays(todayDt,3)},
    {label:'1 周后',iso:_apDpAddDays(todayDt,7)},
    {label:isMonthEnd?'下月底':'本月底',iso:_apDpFormatIso(endTargetDt.getFullYear(),endTargetDt.getMonth(),endTargetDt.getDate())},
  ];
  const presetsHtml=`<div class="ap-dp-presets" role="group" aria-label="快捷日期">`
    +presets.map(p=>`<button type="button" class="ap-dp-preset${st.selectedIso===p.iso?' is-active':''}" data-dp-preset="${esc(p.iso)}">${esc(p.label)}</button>`).join('')
    +`</div>`;
  const isMonths=st.mode==='months';
  const ymLabel=isMonths?`${st.viewYear}年`:`${st.viewYear}年 ${st.viewMonth+1}月`;
  const headHtml=`<div class="ap-dp-head">`
    +`<button type="button" class="ap-dp-ym-btn${isMonths?' is-open':''}" data-dp-act="toggle-mode" aria-expanded="${isMonths?'true':'false'}"><span>${esc(ymLabel)}</span><span class="ap-dp-ym-caret" aria-hidden="true">${ICONS.chevronDown}</span></button>`
    +`<div class="ap-dp-nav">`
    +`<button type="button" class="ap-dp-nav-btn" data-dp-act="prev" aria-label="${isMonths?'上一年':'上个月'}">${ICONS.chevronLeft}</button>`
    +`<button type="button" class="ap-dp-nav-btn" data-dp-act="next" aria-label="${isMonths?'下一年':'下个月'}">${ICONS.chevronRight}</button>`
    +`</div></div>`;
  let bodyHtml='';
  if(isMonths){
    const selParsed=_apDpParseIso(st.selectedIso);
    bodyHtml=`<div class="ap-dp-months" role="grid" aria-label="选择月份">`
      +Array.from({length:12},(_,m0)=>{
        const isCur=st.viewYear===today.y&&m0===today.m0;
        const isSel=Boolean(selParsed&&selParsed.y===st.viewYear&&selParsed.m0===m0);
        const isViewing=m0===st.viewMonth;
        return `<button type="button" class="ap-dp-month${isCur?' is-today':''}${isSel?' is-selected':(isViewing?' is-viewing':'')}" data-dp-month="${m0}">${m0+1}月</button>`;
      }).join('')
      +`</div>`;
  }else{
    const firstOfMonth=new Date(st.viewYear,st.viewMonth,1);
    const startOffset=(firstOfMonth.getDay()+6)%7;
    const gridStart=new Date(st.viewYear,st.viewMonth,1-startOffset);
    const cells=[];
    for(let i=0;i<42;i++){
      const dt=new Date(gridStart.getFullYear(),gridStart.getMonth(),gridStart.getDate()+i);
      const y=dt.getFullYear(),m0=dt.getMonth(),d=dt.getDate();
      const iso=_apDpFormatIso(y,m0,d);
      const isOutside=m0!==st.viewMonth||y!==st.viewYear;
      const isToday=iso===today.iso;
      const isSelected=iso===st.selectedIso;
      const isFocused=iso===st.focusIso;
      const dow=dt.getDay();
      const isWeekend=dow===0||dow===6;
      cells.push(`<button type="button" class="ap-dp-day${isOutside?' is-outside':''}${isToday?' is-today':''}${isSelected?' is-selected':''}${isFocused?' is-focused':''}${isWeekend?' is-weekend':''}" data-dp-date="${esc(iso)}" aria-label="${y}年${m0+1}月${d}日" aria-pressed="${isSelected?'true':'false'}"><span>${d}</span></button>`);
    }
    bodyHtml=`<div class="ap-dp-weekdays" aria-hidden="true">`
      +_AP_DP_WEEKDAYS.map((w,idx)=>`<span class="${idx>=5?'is-weekend':''}">${w}</span>`).join('')
      +`</div><div class="ap-dp-grid" role="grid">${cells.join('')}</div>`;
  }
  const footHtml=`<div class="ap-dp-foot">`
    +`<span class="ap-dp-preview">${esc(_apDpFormatPreview(st.selectedIso))}</span>`
    +`<div class="ap-dp-acts">`
    +(st.clearable?`<button type="button" class="ap-dp-foot-btn is-muted" data-dp-act="clear"${st.selectedIso?'':' disabled'}>${viewUiText('清除')}</button>`:'')
    +`<button type="button" class="ap-dp-foot-btn" data-dp-act="today">${viewUiText('今天')}</button>`
    +`</div></div>`;
  pop.innerHTML=presetsHtml+headHtml+bodyHtml+footHtml;
}
function openApDatePicker(trigger){
  if(typeof document==='undefined'||!trigger||trigger.disabled)return;
  if(_apOpenTrigger===trigger&&document.getElementById('apPopover')){closeApPicker();return;}
  closeApPicker();
  if(typeof closeGitBranchPopover==='function')closeGitBranchPopover();
  if(typeof closeModelParamsPopover==='function')closeModelParamsPopover();
  const wrap=trigger.closest('.ap-date-picker');
  const inputEl=wrap?.querySelector('input[type="hidden"]');
  if(!wrap||!inputEl)return;
  const parsed=_apDpParseIso(inputEl.value);
  const today=_apDpToday();
  const align=wrap.dataset.dateAlign||'left';
  const clearable=wrap.dataset.dateClearable!=='0';
  const title=wrap.dataset.dateTitle||'选择日期';
  const dark=isPickerDarkContext(trigger);
  _apDatePickerState={
    trigger,
    wrap,
    inputEl,
    align,
    clearable,
    viewYear:parsed?parsed.y:today.y,
    viewMonth:parsed?parsed.m0:today.m0,
    selectedIso:parsed?parsed.iso:'',
    focusIso:'',
    mode:'days',
  };
  const pop=document.createElement('div');
  pop.id='apPopover';
  pop.className=`ap-popover is-date-picker ${dark?'is-dark':'is-light'}`;
  pop.setAttribute('role','dialog');
  pop.setAttribute('aria-label',title);
  pop.dataset.forDate=inputEl.id||'';
  _renderApDatePopoverBody(pop);
  const mountHost=trigger.closest('dialog')||(document.fullscreenElement&&document.fullscreenElement.contains(trigger)?document.fullscreenElement:document.body);
  mountHost.appendChild(pop);
  wrap.classList.add('is-open');
  trigger.setAttribute('aria-expanded','true');
  _apOpenTrigger=trigger;
  const {h:vh}=zoomedViewport();
  const tr=zoomedRect(trigger);
  const naturalH=pop.scrollHeight||340;
  const preferUp=(vh-tr.bottom-20)<naturalH&&(tr.top-20)>(vh-tr.bottom-20);
  positionApPopover(pop,trigger,align,preferUp,440);
}
function commitApDateChoice(rawIso){
  const st=_apDatePickerState;
  if(!st)return;
  const {trigger,inputEl}=st;
  const parsed=_apDpParseIso(rawIso);
  const nextVal=parsed?parsed.iso:'';
  closeApPicker();
  if(!inputEl)return;
  const changed=inputEl.value!==nextVal;
  inputEl.value=nextVal;
  syncApDateButton(inputEl);
  if(changed){
    inputEl.dispatchEvent(new Event('input',{bubbles:true}));
    inputEl.dispatchEvent(new Event('change',{bubbles:true}));
  }
  trigger?.focus({preventScroll:true});
}
function handleApDatePopoverClick(e){
  const pop=document.getElementById('apPopover');
  const st=_apDatePickerState;
  if(!pop||!st||!pop.classList.contains('is-date-picker'))return false;
  const dayBtn=e.target.closest?.('[data-dp-date]');
  if(dayBtn){
    e.preventDefault();e.stopPropagation();
    commitApDateChoice(dayBtn.dataset.dpDate||'');
    return true;
  }
  const presetBtn=e.target.closest?.('[data-dp-preset]');
  if(presetBtn){
    e.preventDefault();e.stopPropagation();
    commitApDateChoice(presetBtn.dataset.dpPreset||'');
    return true;
  }
  const monthBtn=e.target.closest?.('[data-dp-month]');
  if(monthBtn){
    e.preventDefault();e.stopPropagation();
    const m0=Number(monthBtn.dataset.dpMonth);
    if(Number.isInteger(m0)&&m0>=0&&m0<=11){
      st.viewMonth=m0;
      st.mode='days';
      _renderApDatePopoverBody(pop);
    }
    return true;
  }
  const actBtn=e.target.closest?.('[data-dp-act]');
  if(actBtn&&!actBtn.disabled){
    e.preventDefault();e.stopPropagation();
    const act=actBtn.dataset.dpAct;
    if(act==='clear'){commitApDateChoice('');return true;}
    if(act==='today'){commitApDateChoice(_apDpToday().iso);return true;}
    if(act==='toggle-mode'){
      st.mode=st.mode==='months'?'days':'months';
      _renderApDatePopoverBody(pop);
      return true;
    }
    if(act==='prev'||act==='next'){
      const dir=act==='next'?1:-1;
      if(st.mode==='months'){
        st.viewYear+=dir;
      }else{
        const dt=new Date(st.viewYear,st.viewMonth+dir,1);
        st.viewYear=dt.getFullYear();
        st.viewMonth=dt.getMonth();
      }
      _renderApDatePopoverBody(pop);
      return true;
    }
  }
  return true;
}
function handleApDatePopoverKeydown(e){
  const pop=document.getElementById('apPopover');
  const st=_apDatePickerState;
  if(!pop||!st||!pop.classList.contains('is-date-picker'))return false;
  if(e.key==='Escape'){
    e.preventDefault();e.stopImmediatePropagation();
    const t=_apOpenTrigger;closeApPicker();t?.focus({preventScroll:true});
    return true;
  }
  if(e.key==='Tab'){closeApPicker();return true;}
  if(st.mode==='days'){
    const deltaMap={ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7};
    if(Object.prototype.hasOwnProperty.call(deltaMap,e.key)){
      e.preventDefault();e.stopImmediatePropagation();
      const base=_apDpParseIso(st.focusIso)||_apDpParseIso(st.selectedIso)||_apDpParseIso(_apDpToday().iso);
      const baseDt=base?base.dt:new Date(st.viewYear,st.viewMonth,1);
      const nextIso=st.focusIso?_apDpAddDays(baseDt,deltaMap[e.key]):base.iso;
      const nextP=_apDpParseIso(nextIso);
      if(nextP){
        st.focusIso=nextP.iso;
        st.viewYear=nextP.y;
        st.viewMonth=nextP.m0;
        _renderApDatePopoverBody(pop);
      }
      return true;
    }
    if(e.key==='Enter'||e.key===' '){
      if(e.target?.closest?.('#apPopover button'))return false;
      e.preventDefault();e.stopImmediatePropagation();
      if(st.focusIso)commitApDateChoice(st.focusIso);
      return true;
    }
  }
  return false;
}
if(typeof document!=='undefined'&&!globalThis.__apPickerBound){
  globalThis.__apPickerBound=true;
  document.addEventListener('click',e=>{
    const pop=document.getElementById('apPopover');
    if(pop?.classList.contains('is-exec-cascade')&&pop.contains(e.target)){
      if(typeof handleExecCascadeClick==='function'&&handleExecCascadeClick(e))return;
    }
    if(pop?.classList.contains('is-date-picker')&&pop.contains(e.target)){
      if(handleApDatePopoverClick(e))return;
    }
    const opt=e.target.closest?.('#apPopover .ap-popover-opt');
    if(opt){e.preventDefault();e.stopPropagation();commitApPickerChoice(opt);return;}
    const dateTrig=e.target.closest?.('[data-date-trigger]');
    if(dateTrig){e.preventDefault();e.stopPropagation();openApDatePicker(dateTrig);return;}
    const lbl=e.target.closest?.('label[for]');
    if(lbl&&!e.target.closest?.('button,input,textarea,select,a')){
      const targetId=lbl.getAttribute('for');
      const targetEl=targetId?document.getElementById(targetId):null;
      const dpBtn=targetEl?.closest?.('.ap-date-picker')?.querySelector('.ap-date-btn');
      if(dpBtn&&!dpBtn.disabled){e.preventDefault();e.stopPropagation();openApDatePicker(dpBtn);return;}
    }
    const trig=e.target.closest?.('[data-picker-trigger]');
    if(trig){e.preventDefault();e.stopPropagation();openApPicker(trig);return;}
  });
  document.addEventListener('pointerdown',e=>{
    const pop=document.getElementById('apPopover');
    if(!pop)return;
    if(e.target.closest?.('#apPopover')||(_apOpenTrigger&&_apOpenTrigger.contains(e.target)))return;
    // Let the outside click finish before replacing the element being clicked.
    if(e.isPrimary)_apPickerDismissPointer=e.pointerId;
    closeApPicker();
  });
  const finishPickerDismiss=e=>{
    if(e.pointerId!==_apPickerDismissPointer)return;
    _apPickerDismissPointer=null;
    flushDeferredInteractionRender();
  };
  window.addEventListener('pointerup',finishPickerDismiss,true);
  window.addEventListener('pointercancel',finishPickerDismiss,true);
  window.addEventListener('blur',()=>{
    _apPickerDismissPointer=null;
    flushDeferredInteractionRender();
  });
  document.addEventListener('keydown',e=>{
    const pop=document.getElementById('apPopover');
    if(!pop)return;
    if(pop.classList.contains('is-exec-cascade')&&typeof handleExecCascadeKeydown==='function'){
      if(handleExecCascadeKeydown(e))return;
    }
    if(pop.classList.contains('is-date-picker')){
      if(handleApDatePopoverKeydown(e))return;
    }
    if(e.key==='Escape'){
      e.preventDefault();e.stopImmediatePropagation();
      const t=_apOpenTrigger;closeApPicker();t?.focus({preventScroll:true});return;
    }
    if(e.key==='Tab'){closeApPicker();return;}
    const enabled=Array.from(pop.querySelectorAll('.ap-popover-opt:not(:disabled), .ap-popover-action:not(:disabled)'));
    if(!enabled.length)return;
    let cur=pop.querySelector('.ap-popover-opt.is-highlighted, .ap-popover-action.is-highlighted');
    let idx=enabled.indexOf(cur);
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault();e.stopImmediatePropagation();
      const step=e.key==='ArrowDown'?1:-1;
      const nextIdx=idx<0?(step>0?0:enabled.length-1):(idx+step+enabled.length)%enabled.length;
      const next=enabled[nextIdx];
      if(cur)cur.classList.remove('is-highlighted');
      next.classList.add('is-highlighted');
      next.scrollIntoView({block:'nearest'});
      return;
    }
    if(e.key==='Enter'||e.key===' '){
      if(e.target?.closest?.('.ap-popover-scope-foot, .ap-popover-action'))return;
      if(cur){
        e.preventDefault();e.stopImmediatePropagation();
        if(pop.dataset.botV4Filter==='1'||cur.classList.contains('ap-popover-action')){cur.click();return;}
        commitApPickerChoice(cur);
      }
    }
  },true);
  window.addEventListener('resize',()=>{closeApPicker();});
}
const EFFORT_META={
  none:{get short(){return viewUiText('关闭')},get label(){return viewUiText('关闭')},get hint(){return viewUiText('关闭额外思考')}},
  minimal:{get short(){return viewUiText('极低')},get label(){return viewUiText('极低')},get hint(){return viewUiText('极简推理')}},
  low:{get short(){return viewUiText('低')},get label(){return viewUiText('低')},get hint(){return viewUiText('更快响应')}},
  medium:{get short(){return viewUiText('中')},get label(){return viewUiText('中')},get hint(){return viewUiText('均衡日常')}},
  high:{get short(){return viewUiText('高')},get label(){return viewUiText('高')},get hint(){return viewUiText('深度推理')}},
  xhigh:{get short(){return viewUiText('超高')},get label(){return viewUiText('超高')},get hint(){return viewUiText('复杂难题')}},
  max:{get short(){return viewUiText('极深')},get label(){return viewUiText('极深')},get hint(){return viewUiText('极限推理')}},
};
const EFFORT_ORDER=['none','minimal','low','medium','high','xhigh','max'];
function _isUltraEffort(effort){
  const e=String(effort||'').trim().toLowerCase();
  return e==='xhigh'||e==='max';
}
function _effortTierKey(effort){
  const e=String(effort||'').trim().toLowerCase();
  if(!e)return '';
  if(e==='none'||e==='minimal')return 'calm';
  if(e==='low'||e==='medium'||e==='high'||e==='xhigh'||e==='max')return e;
  return 'calm';
}
const CTX_LABELS={'32k':'32K','64k':'64K','128k':'128K','200k':'200K','256k':'256K','400k':'400K','512k':'512K','1m':'1M','2m':'2M'};
function formatCtxLabel(raw){
  const k=String(raw||'').trim().toLowerCase();
  if(!k)return '';
  return CTX_LABELS[k]||k.toUpperCase();
}
const SPEED_LABELS={standard:'标准',fast:'1.5×'};
let sessionFollowupParams={model:'',effort:'',speed:'',context_window:''};
let sessionFollowupAgentVal='';
let sessionFollowupTaskId='';
let sessionFollowupParamsTouched=false;
const sessionModeByTask={};
function resolveSessionModeForTask(task){
  const tid=String(task?.id||'');
  if(tid&&sessionModeByTask[tid])return sessionModeByTask[tid];
  return task?.exec_mode==='sandbox'?'sandbox':'turbo';
}
function resetSessionFollowupExecState(){
  sessionFollowupParams=emptyModelParams();
  sessionFollowupAgentVal='';
  sessionFollowupTaskId='';
  sessionFollowupParamsTouched=false;
}
function setSessionFollowupExecState(taskId,agent,params,{touched=true}={}){
  sessionFollowupTaskId=String(taskId||'');
  sessionFollowupAgentVal=String(agent||'').trim().toLowerCase();
  sessionFollowupParams=normalizeClientModelParams(params);
  sessionFollowupParamsTouched=Boolean(touched);
}
function taskComposerScene(t){
  const phases=t.phases||[];
  const stage=Math.min(Number(t.stage)||0,Math.max(0,phases.length-1));
  const spec=t.stage_specs?.[stage];
  return (spec?spec.role==='review':['核对原文','验收','测试与验收','独立验收'].includes(phases[stage]))?'review':'execute';
}
function resolveSessionFollowupExecState(task,overrideAgent=''){
  const t=task||{};
  const tid=String(t.id||'');
  const savedTaskAgent=(t.flow==='archive'||t.agent==='local')?'local':(String(t.agent||'auto').trim().toLowerCase()||'auto');
  const scene=taskComposerScene(t);
  const inherited=t.composer_models?.[scene];
  const isConcreteSaved=Boolean(savedTaskAgent&&savedTaskAgent!=='auto'&&savedTaskAgent!=='local'&&!savedTaskAgent.startsWith('route:'));
  const rawRev=String(t.reviewer||'').trim().toLowerCase();
  const effReviewer=(rawRev&&!(rawRev==='auto'&&isConcreteSaved))?rawRev:savedTaskAgent;
  const stageAgent=scene==='review'?effReviewer:savedTaskAgent;
  const fallbackAgent=inherited?.agent||(stageAgent==='local'?'auto':stageAgent);
  const sameTask=Boolean(tid&&sessionFollowupTaskId===tid);
  const explicitOverride=String(overrideAgent||'').trim().toLowerCase();
  const agent=explicitOverride||(sameTask&&sessionFollowupAgentVal?sessionFollowupAgentVal:fallbackAgent)||'auto';
  const isRouting=agent==='auto'||agent==='local'||agent==='chat'||agent==='none'||agent.startsWith('route:');
  if(isRouting){
    return {agent,params:emptyModelParams()};
  }
  if(sameTask&&sessionFollowupParamsTouched){
    return {agent,params:normalizeClientModelParams(sessionFollowupParams)};
  }
  if(agent!==fallbackAgent){
    return {agent,params:emptyModelParams()};
  }
  const baseParams=inherited?.params||(agent===savedTaskAgent?t.model_params:emptyModelParams());
  return {agent,params:normalizeClientModelParams(baseParams)};
}
let _apMparamsTrigger=null;
let _apMparamsScope='';
let _apMparamsAgent='';
let _apMparamsRaf=0;
const _apMparamsRefreshing=new Set();
const _apMparamsAutoRefreshed=new Set();

function parseVariantEffort(m){
  const id=String(m?.id||'').trim();
  const lbl=String(m?.label||id).trim();
  const idMatch=id.match(/^(.*)-(low|medium|high|xhigh|max)$/i);
  const lblMatch=lbl.match(/^(.*?)\s*\((low|medium|high|xhigh|max)\)$/i);
  if(!idMatch&&!lblMatch)return null;
  const effort=(idMatch?idMatch[2]:lblMatch[2]).toLowerCase();
  if(!EFFORT_META[effort])return null;
  const baseKey=(idMatch?idMatch[1]:id.replace(/\s+/g,'-')).toLowerCase();
  const baseLabel=(lblMatch?lblMatch[1].trim():lbl.replace(new RegExp(`-${effort}$`,'i'),'').trim())||baseKey;
  return {baseKey,baseLabel,effort};
}
function groupModelFamilies(models){
  const list=Array.isArray(models)?models:[];
  const families=[];
  const byKey=new Map();
  for(const m of list){
    if(!m||!m.id)continue;
    const id=String(m.id).trim();
    const label=String(m.label||id).trim()||id;
    const parsed=parseVariantEffort({id,label});
    if(parsed){
      let fam=byKey.get('v:'+parsed.baseKey);
      if(!fam){
        fam={
          key:'v:'+parsed.baseKey,
          label:parsed.baseLabel,
          mode:'variant',
          defaultVariantId:id,
          defaultEffort:parsed.effort,
          variants:[],
          efforts:[],
        };
        byKey.set(fam.key,fam);
        families.push(fam);
      }
      if(!fam.variants.some(v=>v.id===id)){
        fam.variants.push({effort:parsed.effort,id,label});
      }
    }else{
      if(byKey.has('p:'+id))continue;
      const effs=Array.isArray(m.efforts)?m.efforts.map(e=>String(e||'').toLowerCase()).filter(e=>EFFORT_META[e]):null;
      const defEff=String(m.default_effort||'').toLowerCase();
      const fam={
        key:'p:'+id,
        id,
        label,
        mode:'param',
        defaultEffort:EFFORT_META[defEff]?defEff:'',
        efforts:(effs&&effs.length)?effs:null,
      };
      byKey.set(fam.key,fam);
      families.push(fam);
    }
  }
  for(const fam of families){
    if(fam.mode==='variant'){
      fam.variants.sort((a,b)=>EFFORT_ORDER.indexOf(a.effort)-EFFORT_ORDER.indexOf(b.effort));
      fam.efforts=fam.variants.map(v=>v.effort);
    }
  }
  return families;
}
function findFamilyForModelId(families,modelId){
  const mid=String(modelId||'').trim();
  if(!mid||!Array.isArray(families))return null;
  for(const fam of families){
    if(fam.mode==='variant'){
      const v=fam.variants.find(x=>x.id===mid);
      if(v)return {family:fam,variant:v};
    }else if(fam.id===mid){
      return {family:fam,variant:null};
    }
  }
  return null;
}
function formatFriendlyModelLabel(ctx,modelId){
  const mid=String(modelId||'').trim();
  if(!mid)return {baseLabel:'',variantEffort:''};
  const families=groupModelFamilies(ctx?.models);
  const hit=findFamilyForModelId(families,mid);
  if(hit){
    return {
      baseLabel:hit.family.label,
      variantEffort:hit.variant?hit.variant.effort:'',
    };
  }
  return {baseLabel:mid,variantEffort:''};
}

function emptyModelParams(){
  return {model:'',effort:'',speed:'',context_window:'',agent_core:''};
}
function normalizeClientModelParams(raw){
  const src=(raw&&typeof raw==='object')?raw:{};
  const rawAc=src.agent_core;
  let agentCore='';
  if(rawAc===true||String(rawAc||'').trim().toLowerCase()==='on'||String(rawAc||'').trim().toLowerCase()==='1'||String(rawAc||'').trim().toLowerCase()==='true'||String(rawAc||'').trim().toLowerCase()==='core'){
    agentCore='on';
  }else if(rawAc===false||String(rawAc||'').trim().toLowerCase()==='off'||String(rawAc||'').trim().toLowerCase()==='0'||String(rawAc||'').trim().toLowerCase()==='false'||String(rawAc||'').trim().toLowerCase()==='direct'){
    agentCore='off';
  }
  return {
    model:String(src.model||'').trim(),
    effort:String(src.effort||'').trim().toLowerCase(),
    speed:String(src.speed||'').trim().toLowerCase(),
    context_window:String(src.context_window||'').trim().toLowerCase(),
    agent_core:agentCore,
  };
}
function compactClientModelParams(raw){
  const norm=normalizeClientModelParams(raw);
  const out={};
  for(const k of ['model','effort','speed','context_window','agent_core']){
    if(norm[k])out[k]=norm[k];
  }
  return out;
}
function findLocalCliAgentSpec(agentId,provOverride=null){
  const target=String(agentId||'').trim().toLowerCase();
  const prov=provOverride||data?.providers||{};
  const clis=Array.isArray(prov.cli_agents)?prov.cli_agents:[];
  const cList=Array.isArray(prov.custom_agents)?prov.custom_agents:[];
  const obDisc=(typeof workflowHubState!=='undefined'&&workflowHubState?.ob?.discovery)?workflowHubState.ob.discovery:null;
  const obBuiltins=Array.isArray(obDisc?.builtin_agents)?obDisc.builtin_agents:[];
  const obEco=Array.isArray(obDisc?.ecosystem_agents)?obDisc.ecosystem_agents:[];
  const cliNameMap={codex:'Codex',claude:'Claude Code',antigravity:'Antigravity',gemini:'Gemini'};
  if(target.startsWith('cli:')){
    const ca=cList.find(x=>x&&x.id===target)||null;
    const dc=obEco.find(x=>x&&x.id===target)||null;
    const src=ca||dc;
    const rawCaps=src?.capabilities||src?.model_capabilities||null;
    const caps=(rawCaps&&typeof rawCaps==='object')
      ?{
          model:Boolean(rawCaps.model),
          efforts:Array.isArray(rawCaps.efforts)?rawCaps.efforts:[],
          speeds:Array.isArray(rawCaps.speeds)?rawCaps.speeds:[],
          context_windows:Array.isArray(rawCaps.context_windows)?rawCaps.context_windows:[],
        }
      :{model:false,efforts:[],speeds:[],context_windows:[]};
    const models=(Array.isArray(ca?.models)&&ca.models.length)?ca.models:(Array.isArray(dc?.models)?dc.models:[]);
    return {
      found:Boolean(src),
      id:src?.id||target,
      label:src?.name||src?.label||target,
      isCustomCli:true,
      installed:Boolean(src?.installed),
      supportsModelSelect:Boolean(src?.supports_model_select??caps.model),
      supportsModelRefresh:Boolean(src?.supports_model_refresh),
      localDefaultModel:String(src?.local_default_model||''),
      localDefaultEffort:String(src?.local_default_effort||''),
      localDefaultSpeed:String(src?.local_default_speed||''),
      defaults:{
        model:String(src?.model||''),
        effort:String(src?.effort||src?.local_default_effort||''),
        speed:String(src?.speed||src?.local_default_speed||''),
        context_window:String(src?.context_window||''),
      },
      models,
      capabilities:caps,
      canSaveDefault:Boolean(src&&(caps.model||caps.efforts.length||caps.speeds.length||caps.context_windows.length)),
    };
  }
  const c=clis.find(x=>x&&x.id===target)||null;
  const dc=obBuiltins.find(x=>x&&x.id===target)||null;
  const src=c||dc;
  const defCaps={model:true,efforts:['low','medium','high'],speeds:[],context_windows:[]};
  const cModels=(Array.isArray(c?.models)&&c.models.length)?c.models:(Array.isArray(dc?.models)?dc.models:[]);
  const cCaps=(c?.capabilities&&Object.keys(c.capabilities).length)?c.capabilities:((dc?.capabilities&&Object.keys(dc.capabilities).length)?dc.capabilities:defCaps);
  return {
    found:Boolean(src),
    id:src?src.id:target,
    label:cliNameMap[target]||src?.label||target,
    isCustomCli:false,
    installed:Boolean(src?.installed),
    supportsModelSelect:Boolean(src?.supports_model_select??cCaps.model),
    supportsModelRefresh:Boolean(src?.supports_model_refresh),
    localDefaultModel:String(c?.local_default_model||dc?.local_default_model||''),
    localDefaultEffort:String(c?.local_default_effort||dc?.local_default_effort||''),
    localDefaultSpeed:String(c?.local_default_speed||dc?.local_default_speed||''),
    defaults:{
      model:String(c?.model||dc?.model||''),
      effort:String(c?.effort||dc?.effort||c?.local_default_effort||dc?.local_default_effort||''),
      speed:String(c?.speed||dc?.speed||c?.local_default_speed||dc?.local_default_speed||''),
      context_window:String(c?.context_window||dc?.context_window||''),
    },
    models:cModels,
    capabilities:cCaps,
    canSaveDefault:Boolean(src&&['codex','claude','antigravity','gemini'].includes(src.id)),
  };
}
function resolveModelParamsContext(agentId){
  const rawAgent=String(agentId||'auto').trim().toLowerCase()||'auto';
  const prov=data?.providers||{};
  const clis=Array.isArray(prov.cli_agents)?prov.cli_agents:[];
  const provItems=Array.isArray(prov.items)?prov.items:[];
  const obDisc=(typeof workflowHubState!=='undefined'&&workflowHubState?.ob?.discovery)?workflowHubState.ob.discovery:null;
  const obModels=Array.isArray(obDisc?.models)?obDisc.models:[];
  const routing=prov.routing||{};
  let target=rawAgent;
  const isAuto=rawAgent==='auto';
  if(isAuto){
    const rExec=String(routing.executor||'auto').toLowerCase();
    const rPlan=String(routing.planner||'auto').toLowerCase();
    if(rExec&&rExec!=='auto')target=rExec;
    else if(rPlan&&rPlan!=='auto')target=rPlan;
    else{
      const firstCli=clis.find(c=>c&&c.enabled&&c.worker_supported);
      const firstMod=provItems.find(p=>p&&p.ready&&p.worker_enabled);
      target=firstCli?firstCli.id:(firstMod?firstMod.agent_id:'codex');
    }
  }
  if(target.startsWith('model:')){
    const rest=target.slice(6);
    const cIdx=rest.indexOf(':');
    const pid=cIdx>=0?rest.slice(0,cIdx):rest;
    const pinnedModel=cIdx>=0?rest.slice(cIdx+1):'';
    const p=provItems.find(x=>x&&x.id===pid)||null;
    const dm=obModels.find(x=>x&&x.id===pid)||null;
    const src=p||dm;
    const rawList=[
      ...(Array.isArray(p?.models)?p.models:[]),
      ...(Array.isArray(dm?.models)?dm.models:[]),
      ...(Array.isArray(p?.pinned_models)?p.pinned_models:[]),
      ...(Array.isArray(dm?.pinned_models)?dm.pinned_models:[]),
    ];
    const models=[];
    const seenM=new Set();
    for(const m of rawList){
      const mid=String(m||'').trim();
      if(!mid||seenM.has(mid))continue;
      seenM.add(mid);
      models.push({id:mid,label:mid});
    }
    const defM=String(p?.model||dm?.model||'').trim();
    if(pinnedModel&&!seenM.has(pinnedModel)){seenM.add(pinnedModel);models.unshift({id:pinnedModel,label:pinnedModel});}
    if(defM&&!seenM.has(defM)){seenM.add(defM);models.unshift({id:defM,label:defM});}
    const caps=(p?.capabilities&&Object.keys(p.capabilities).length)?p.capabilities:((dm?.capabilities&&Object.keys(dm.capabilities).length)?dm.capabilities:{model:true,efforts:['low','medium','high'],speeds:[],context_windows:['128k','200k','400k']});
    return {
      isAuto,
      rawAgent,
      targetAgent:target,
      isProvider:true,
      providerId:pid,
      targetLabel:src?.label||pid||target,
      defaults:{
        model:pinnedModel||defM,
        effort:String(src?.effort||''),
        speed:String(src?.speed||''),
        context_window:String(src?.context_window||''),
      },
      models,
      capabilities:caps,
      canSaveDefault:Boolean(p),
    };
  }
  const spec=findLocalCliAgentSpec(target,prov);
  return {
    isAuto,
    rawAgent,
    targetAgent:spec.id,
    isProvider:false,
    providerId:'',
    targetLabel:spec.label,
    localDefaultModel:spec.localDefaultModel,
    localDefaultEffort:spec.localDefaultEffort,
    localDefaultSpeed:spec.localDefaultSpeed,
    supportsModelSelect:spec.supportsModelSelect,
    supportsModelRefresh:spec.supportsModelRefresh,
    installed:spec.installed,
    defaults:spec.defaults,
    models:spec.models,
    capabilities:spec.capabilities,
    canSaveDefault:spec.canSaveDefault,
  };
}
function getModelParamsForScope(scope){
  if(scope==='agent')return normalizeClientModelParams(typeof activeThread!=='undefined'?activeThread?.execParams:null);
  if(scope==='followup'){
    const t=(typeof sessionTaskDetail!=='undefined'&&sessionTaskDetail?.id&&sessionTaskDetail)
      ||((typeof data!=='undefined'&&typeof sessionTarget!=='undefined'&&sessionTarget?.id)?(data?.tasks||[]).find(x=>x.id===sessionTarget.id):null);
    return t?resolveSessionFollowupExecState(t).params:normalizeClientModelParams(sessionFollowupParams);
  }
  if(scope==='omni')return normalizeClientModelParams(typeof officeState!=='undefined'?officeState?.omniParams:null);
  if(scope==='mobile')return normalizeClientModelParams(typeof mobileCodexState!=='undefined'?mobileCodexState?.compose?.modelParams:null);
  return emptyModelParams();
}
function setModelParamsForScope(scope,next){
  const clean=normalizeClientModelParams(next);
  if(scope==='agent'&&typeof activeThread!=='undefined'&&activeThread)activeThread.execParams=clean;
  else if(scope==='followup'){
    const tid=(typeof sessionTarget!=='undefined'&&sessionTarget?.id)||sessionFollowupTaskId||'';
    setSessionFollowupExecState(tid,sessionFollowupAgentVal,clean,{touched:true});
  }
  else if(scope==='omni'&&typeof officeState!=='undefined')officeState.omniParams=clean;
  else if(scope==='mobile'&&typeof mobileCodexState!=='undefined'&&mobileCodexState.compose)mobileCodexState.compose.modelParams=clean;
}
function modelParamsSummary(agentId,rawParams,opts={}){
  const p=normalizeClientModelParams(rawParams);
  const ctx=resolveModelParamsContext(agentId);
  const effModel=p.model||ctx.defaults.model;
  const friendly=formatFriendlyModelLabel(ctx,effModel);
  const effEffort=p.effort||(!friendly.variantEffort?ctx.defaults.effort:'');
  const effSpeed=p.speed||ctx.defaults.speed;
  const supportsCtx=Array.isArray(ctx.capabilities?.context_windows)&&ctx.capabilities.context_windows.length>0;
  const effCtx=supportsCtx?(p.context_window||ctx.defaults.context_window):'';
  const hasCustom=Boolean(p.model||p.effort||p.speed||(supportsCtx&&p.context_window));
  const hasNonDefaultSetting=hasCustom||Boolean(effEffort||effCtx||effSpeed==='fast');
  const parts=[];
  if(p.model){
    parts.push(friendly.baseLabel||p.model);
    if(friendly.variantEffort)parts.push(EFFORT_META[friendly.variantEffort]?.short||friendly.variantEffort);
  }else if(!hasNonDefaultSetting&&effModel){
    parts.push(friendly.baseLabel||effModel);
    if(friendly.variantEffort)parts.push(EFFORT_META[friendly.variantEffort]?.short||friendly.variantEffort);
  }
  if(effEffort)parts.push(EFFORT_META[effEffort]?.short||effEffort);
  if(effCtx)parts.push(formatCtxLabel(effCtx));
  if(effSpeed==='fast')parts.push('1.5×');
  const label=parts.length?parts.join(' · '):(opts?.compact?'参数':'默认参数');
  return {label,hasCustom,isFast:effSpeed==='fast',effModel,effEffort,effSpeed,effCtx};
}
function renderModelParamsButton({id,scope,agentId='auto',params=null,disabled=false,extraClass=''}={}){
  const p=params!==null?normalizeClientModelParams(params):getModelParamsForScope(scope);
  const sum=modelParamsSummary(agentId,p,{compact:scope==='omni'});
  const isOpen=Boolean(_apMparamsTrigger&&_apMparamsTrigger.id===id&&document.getElementById('apModelParamsPopover'));
  return `<button type="button" id="${esc(id)}" class="composer-picker-btn composer-ghost-picker ap-mparams-btn ${sum.isFast?'is-fast':''} ${sum.hasCustom?'is-custom':''} ${isOpen?'is-open':''} ${extraClass}" data-cmd="openmparams" data-mparams-scope="${esc(scope)}" data-mparams-agent="${esc(agentId)}" data-tip="模型、思考深度、速度与上下文" data-tip-pos="top" aria-label="模型与常规参数：${esc(sum.label)}" aria-haspopup="dialog" aria-expanded="${isOpen}" ${disabled?'disabled':''}>`+
    `<span class="ap-opt-lead">${sum.isFast?ICONS.bolt:ICONS.sliders}</span>`+
    `<span class="ap-picker-label truncate">${esc(sum.label)}</span>`+
    `<span class="ap-picker-caret" aria-hidden="true">${ICONS.chevronDown}</span>`+
  `</button>`;
}
function formatModelParamsChips(rawParams){
  const p=compactClientModelParams(rawParams);
  const parts=[];
  if(p.model)parts.push(p.model);
  if(p.effort)parts.push(EFFORT_META[p.effort]?.short||p.effort);
  if(p.context_window)parts.push(formatCtxLabel(p.context_window));
  if(p.speed==='fast')parts.push('1.5×');
  return parts.length?`<span class="chip" title="自定义模型参数">${esc(parts.join(' · '))}</span>`:'';
}
function syncModelParamsTrigger(scope,agentId){
  const trig=(_apMparamsTrigger&&document.contains(_apMparamsTrigger))
    ?_apMparamsTrigger
    :document.querySelector(`[data-cmd="openmparams"][data-mparams-scope="${scope}"]`);
  if(!trig)return;
  const sum=modelParamsSummary(agentId,getModelParamsForScope(scope),{compact:scope==='omni'});
  trig.classList.toggle('is-fast',sum.isFast);
  trig.classList.toggle('is-custom',sum.hasCustom);
  trig.setAttribute('aria-label',`模型与常规参数：${sum.label}`);
  const lblEl=trig.querySelector('.ap-picker-label');
  if(lblEl)lblEl.textContent=sum.label;
  const leadEl=trig.querySelector('.ap-opt-lead');
  if(leadEl)leadEl.innerHTML=sum.isFast?ICONS.bolt:ICONS.sliders;
}
function closeModelParamsPopover(){
  if(typeof document==='undefined')return;
  if(_apMparamsRaf){cancelAnimationFrame(_apMparamsRaf);_apMparamsRaf=0;}
  const pop=document.getElementById('apModelParamsPopover');
  if(pop)pop.remove();
  if(_apMparamsTrigger){
    _apMparamsTrigger.setAttribute('aria-expanded','false');
    _apMparamsTrigger.classList.remove('is-open');
    const dock=_apMparamsTrigger.closest('#officeOmniDock');
    if(dock){
      dock.classList.remove('has-open-picker');
      const activeInDock=document.activeElement&&dock.contains(document.activeElement);
      if(!activeInDock)dock.classList.remove('is-focused');
    }
    _apMparamsTrigger=null;
  }
  _apMparamsScope='';
  _apMparamsAgent='';
}
function renderModelParamsPopoverHtml(scope,agentId){
  const ctx=resolveModelParamsContext(agentId);
  const p=getModelParamsForScope(scope);
  const caps=ctx.capabilities||{};
  const baseEfforts=Array.isArray(caps.efforts)?caps.efforts:[];
  const ctxWins=Array.isArray(caps.context_windows)?caps.context_windows:[];
  const hasFast=Array.isArray(caps.speeds)&&caps.speeds.includes('fast');
  const models=Array.isArray(ctx.models)?ctx.models:[];
  const allModels=(p.model&&!models.some(m=>m.id===p.model))?[{id:p.model,label:p.model},...models]:models;
  const families=groupModelFamilies(allModels);
  const defaultRefModel=ctx.defaults.model||(!ctx.isProvider?ctx.localDefaultModel:'');
  const effModelId=p.model||defaultRefModel||(families[0]?(families[0].mode==='variant'?families[0].defaultVariantId:families[0].id):'');
  const selectedMatch=effModelId?findFamilyForModelId(families,effModelId):null;
  const defaultMatch=defaultRefModel?findFamilyForModelId(families,defaultRefModel):null;

  const isRefreshing=!ctx.isProvider&&_apMparamsRefreshing.has(ctx.targetAgent);
  const effSpeed=p.speed||ctx.defaults.speed||'standard';
  const isFast=effSpeed==='fast';
  const hasOverride=Boolean(p.model||p.effort||p.speed||(ctxWins.length&&p.context_window));
  const settingsSec=ctx.isProvider?'set-sec-models':'set-sec-ai';
  const autoNote=ctx.isAuto?`<span class="ap-mp-autonote">自动调度 · 预设 ${esc(ctx.targetLabel)}</span>`:'';

  const activeFamily=selectedMatch?selectedMatch.family:null;
  const isVariantCascade=Boolean(activeFamily&&activeFamily.mode==='variant');
  const fallbackEfforts=(!activeFamily&&defaultMatch&&defaultMatch.family.mode==='param'&&defaultMatch.family.efforts?.length)
    ?defaultMatch.family.efforts
    :baseEfforts;
  const activeEfforts=isVariantCascade
    ?activeFamily.efforts
    :(activeFamily?.efforts?.length?activeFamily.efforts:fallbackEfforts).filter(e=>Boolean(EFFORT_META[e]));
  const cascadeTargetLbl=activeFamily?activeFamily.label:(ctx.targetLabel||'');
  const defaultParamEffort=activeFamily?.defaultEffort||(!activeFamily&&defaultMatch?.family?.defaultEffort)||'';

  let cascadeSectionHtml='';
  if(isVariantCascade){
    const singleOnly=activeFamily.variants.length<=1;
    cascadeSectionHtml=`<div class="ap-mp-sec is-cascade">`+
      `<div class="ap-mp-sec-title"><span>思考深度</span>${cascadeTargetLbl?`<span class="ap-mp-cascade-target truncate" title="${esc(cascadeTargetLbl)}">${esc(cascadeTargetLbl)}</span>`:''}</div>`+
      `<div class="ap-mp-cascade-list" role="listbox" aria-label="选择思考深度">`+
        activeFamily.variants.map(v=>{
          const act=effModelId===v.id;
          const meta=EFFORT_META[v.effort]||{short:v.effort,hint:''};
          const hintTxt=singleOnly?'仅支持当前档位':meta.hint;
          return `<button type="button" class="ap-mp-depth-opt ${act?'is-active':''}" role="option" aria-selected="${act}" data-cmd="mparamset" data-key="variant:${esc(v.id)}">`+
            `<span class="ap-mp-depth-main"><span class="ap-mp-depth-name">${esc(meta.short)}</span></span>`+
            `<span class="ap-mp-check">${act?ICONS.check:''}</span>`+
          `</button>`;
        }).join('')+
      `</div>`+
    `</div>`;
  }else if(activeEfforts.length){
    const fallbackEff=ctx.defaults.effort||defaultParamEffort||(activeEfforts.includes('medium')?'medium':activeEfforts[0]);
    const effActive=p.effort||fallbackEff;
    cascadeSectionHtml=`<div class="ap-mp-sec is-cascade">`+
      `<div class="ap-mp-sec-title"><span>思考深度</span>${cascadeTargetLbl?`<span class="ap-mp-cascade-target truncate" title="${esc(cascadeTargetLbl)}">${esc(cascadeTargetLbl)}</span>`:''}</div>`+
      `<div class="ap-mp-cascade-list" role="listbox" aria-label="选择思考深度">`+
        activeEfforts.map(e=>{
          const act=effActive===e;
          const meta=EFFORT_META[e]||{short:e,hint:''};
          return `<button type="button" class="ap-mp-depth-opt ${act?'is-active':''}" role="option" aria-selected="${act}" data-cmd="mparamset" data-key="effort:${esc(e)}">`+
            `<span class="ap-mp-depth-main"><span class="ap-mp-depth-name">${esc(meta.short)}</span></span>`+
            `<span class="ap-mp-check">${act?ICONS.check:''}</span>`+
          `</button>`;
        }).join('')+
      `</div>`+
    `</div>`;
  }

  return `<div class="ap-mp-grid">`+
    `<div class="ap-mp-col is-models">`+
      `<div class="ap-mp-head"><div class="ap-mp-head-row"><strong>${esc(ctx.targetLabel)} · 模型</strong>${(!ctx.isProvider&&ctx.supportsModelRefresh)?`<button type="button" class="icon-btn-xs ap-mp-refresh ${isRefreshing?'is-spinning':''}" data-cmd="mparamrefresh" data-key="${esc(ctx.targetAgent)}" title="从本地 CLI 重新识别模型" aria-label="${viewUiText('刷新')} ${esc(ctx.targetLabel)} 模型列表" ${isRefreshing?'disabled':''}>${isRefreshing?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}</button>`:''}</div>${autoNote}</div>`+
      `<div class="ap-mp-model-list" role="listbox" aria-label="选择运行模型">`+
        families.map(fam=>{
          const sel=Boolean(activeFamily&&activeFamily.key===fam.key);
          const cmdKey=fam.mode==='variant'?`family:${fam.key}`:`model:${fam.id}`;
          const hasCascade=fam.mode==='variant'?fam.variants.length>1:Boolean((fam.efforts?.length||baseEfforts.length)>0);
          return `<button type="button" class="ap-mp-opt ${sel?'is-selected':''}" role="option" aria-selected="${sel}" data-cmd="mparamset" data-key="${esc(cmdKey)}">`+
            `<span class="ap-mp-opt-main"><span class="ap-mp-opt-title truncate">${esc(fam.label)}</span></span>`+
            `<span class="ap-mp-opt-trail">${sel?`<span class="ap-mp-check">${ICONS.check}</span>`:''}${hasCascade?`<span class="ap-mp-chev" aria-hidden="true">${ICONS.chevronRight}</span>`:''}</span>`+
          `</button>`;
        }).join('')+
        (families.length===0?`<div class="ap-mp-empty${isRefreshing?' ap-loading-inline':''}">${isRefreshing?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在从本地 CLI 识别模型…</span>':'暂未识别到可用模型列表'}</div>`:'')+
      `</div>`+
      `<button type="button" class="ap-mp-manage" data-cmd="opensettings" data-key="${settingsSec}">${ICONS.sliders}<span>管理模型与默认设置…</span></button>`+
    `</div>`+
    `<div class="ap-mp-col is-params">`+
      cascadeSectionHtml+
      (ctxWins.length?`<div class="ap-mp-sec ${cascadeSectionHtml?'ap-mp-sec-runtime':''}"><div class="ap-mp-sec-title"><span>上下文长度</span>${ctx.defaults.context_window?`<small>${viewUiText('默认')} ${esc(formatCtxLabel(ctx.defaults.context_window))}</small>`:''}</div><div class="ap-mp-pills">`+
        `<button type="button" class="ap-mp-pill ${!p.context_window?'is-active':''}" data-cmd="mparamset" data-key="context_window:">${viewUiText('自动')}</button>`+
        ctxWins.map(w=>`<button type="button" class="ap-mp-pill ${p.context_window===w?'is-active':''}" data-cmd="mparamset" data-key="context_window:${esc(w)}">${esc(formatCtxLabel(w))}</button>`).join('')+
        (p.context_window&&!ctxWins.includes(p.context_window)?`<button type="button" class="ap-mp-pill is-active" data-cmd="mparamset" data-key="context_window:${esc(p.context_window)}">${esc(formatCtxLabel(p.context_window))}</button>`:'')+
      `</div></div>`:'')+
      (hasFast?`<div class="ap-mp-sec ${(!ctxWins.length&&cascadeSectionHtml)?'ap-mp-sec-runtime':''}"><div class="ap-mp-sec-title"><span>生成速度</span></div>`+
        `<button type="button" role="switch" aria-checked="${isFast}" class="ap-mp-speed-btn ${isFast?'is-fast':''}" data-cmd="mparamset" data-key="speed:${isFast?'standard':'fast'}">`+
          `<span class="ap-mp-speed-lead">${ICONS.bolt}<span><strong>1.5× 加速模式</strong><small>更快响应 · 消耗更多额度</small></span></span>`+
          `<span class="ap-switch ${isFast?'is-on':''}" aria-hidden="true"><span class="ap-switch-thumb"></span></span>`+
        `</button>`+
      `</div>`:'')+
      `<div class="ap-mp-foot">`+
        `<button type="button" class="ap-mp-foot-btn" data-cmd="mparamreset" ${hasOverride?'':'disabled'}>恢复默认</button>`+
        (ctx.canSaveDefault?`<button type="button" class="ap-mp-foot-btn is-primary" data-cmd="mparamsavedefault">设为默认</button>`:'')+
      `</div>`+
    `</div>`+
  `</div>`;
}
function openModelParamsPopover(trigger){
  if(typeof document==='undefined'||!trigger)return;
  if(_apMparamsTrigger===trigger&&document.getElementById('apModelParamsPopover')){closeModelParamsPopover();return;}
  closeApPicker();
  closeModelParamsPopover();
  const scope=trigger.dataset.mparamsScope||'agent';
  const agentId=trigger.dataset.mparamsAgent||'auto';
  const dark=isPickerDarkContext(trigger);
  const pop=document.createElement('div');
  pop.id='apModelParamsPopover';
  pop.className=`ap-popover ap-mparams-pop ${dark?'is-dark':'is-light'}`;
  pop.setAttribute('role','dialog');
  pop.setAttribute('aria-label','模型与常规参数');
  pop.dataset.scope=scope;
  pop.dataset.agent=agentId;
  pop.innerHTML=renderModelParamsPopoverHtml(scope,agentId);

  const openDialog=trigger.closest('dialog[open]');
  const fsEl=document.fullscreenElement;
  const host=(openDialog&&document.body.contains(openDialog))?openDialog:((fsEl&&fsEl.contains(trigger))?fsEl:document.body);
  host.appendChild(pop);

  _apMparamsTrigger=trigger;
  _apMparamsScope=scope;
  _apMparamsAgent=agentId;
  trigger.setAttribute('aria-expanded','true');
  trigger.classList.add('is-open');

  const dock=trigger.closest('#officeOmniDock');
  if(dock){dock.classList.add('is-focused');dock.classList.add('has-open-picker');}
  positionApPopover(pop,trigger,'left',true);
  if(dock){
    let frames=0;
    const track=()=>{
      if(!document.getElementById('apModelParamsPopover')||_apMparamsTrigger!==trigger){_apMparamsRaf=0;return;}
      positionApPopover(pop,trigger,'left',true);
      if(++frames<18)_apMparamsRaf=requestAnimationFrame(track);
      else _apMparamsRaf=0;
    };
    _apMparamsRaf=requestAnimationFrame(track);
  }
  const ctx=resolveModelParamsContext(agentId);
  if(!ctx.isProvider&&ctx.supportsModelRefresh&&ctx.installed&&(!ctx.models||ctx.models.length===0)&&!_apMparamsAutoRefreshed.has(ctx.targetAgent)&&!_apMparamsRefreshing.has(ctx.targetAgent)&&typeof refreshCliModelsForPopover==='function'){
    _apMparamsAutoRefreshed.add(ctx.targetAgent);
    refreshCliModelsForPopover(ctx.targetAgent,{silent:true});
  }
}
function refreshModelParamsPopoverInPlace(){
  const cascadePop=document.getElementById('apPopover');
  if(cascadePop?.classList.contains('is-exec-cascade')&&typeof refreshExecCascadePopoverInPlace==='function'){
    refreshExecCascadePopoverInPlace();
  }
  const pop=document.getElementById('apModelParamsPopover');
  if(!pop||!_apMparamsScope)return;
  const prevScroll=pop.querySelector('.ap-mp-model-list')?.scrollTop||0;
  pop.innerHTML=renderModelParamsPopoverHtml(_apMparamsScope,_apMparamsAgent);
  const nextList=pop.querySelector('.ap-mp-model-list');
  if(nextList)nextList.scrollTop=prevScroll;
  syncModelParamsTrigger(_apMparamsScope,_apMparamsAgent);
  if(_apMparamsTrigger&&document.contains(_apMparamsTrigger)){
    positionApPopover(pop,_apMparamsTrigger,'left',true);
  }
}

/* Unified 3-Mode Cascading Execution Selector (调度模式 / Agent / Model) */
let _apCascadeState=null;
let _apCascadeCloseTimer=0;

function isExecModelProviderReady(agentId){
  const aid=String(agentId||'').trim().toLowerCase();
  if(!aid.startsWith('model:'))return true;
  const pid=aid.slice(6).split(':')[0];
  const provItems=Array.isArray(data?.providers?.items)?data.providers.items:[];
  return provItems.some(p=>p&&p.id===pid&&p.ready);
}
function resolveModelAgentCoreEnabled(agentId,params){
  const aid=String(agentId||'').trim().toLowerCase();
  if(!aid.startsWith('model:'))return false;
  const p=normalizeClientModelParams(params);
  if(p.agent_core==='on')return true;
  if(p.agent_core==='off')return false;
  const pid=aid.slice(6).split(':')[0];
  const provItems=Array.isArray(data?.providers?.items)?data.providers.items:[];
  const hit=provItems.find(x=>x&&x.id===pid);
  return Boolean(hit&&hit.agent_core);
}

function resolveThreadExecState(thread,ac,isDraftNew=false){
  const t=thread||{};
  const core=ac||data?.agent_core||{};
  const empty=typeof emptyModelParams==='function'?emptyModelParams():{model:'',effort:'',speed:'',context_window:''};
  const norm=typeof normalizeClientModelParams==='function'?normalizeClientModelParams:(()=>empty);
  const provItems=Array.isArray(data?.providers?.items)?data.providers.items:[];
  const readyProviders=provItems.filter(p=>p&&p.ready);
  const pickFirstEngine=()=>{
    const defAgent=String(data?.providers?.default_engine?.agent||core?.default_engine?.agent||'').trim().toLowerCase();
    if(defAgent&&defAgent!=='auto'&&defAgent!=='local')return defAgent;
    const enabledClis=Array.isArray(data?.providers?.enabled_cli_agents)?data.providers.enabled_cli_agents:[];
    if(enabledClis.length)return String(enabledClis[0]).trim().toLowerCase();
    const enabledCustom=Array.isArray(data?.providers?.enabled_custom_agents)?data.providers.enabled_custom_agents:[];
    if(enabledCustom.length)return String(enabledCustom[0]).trim().toLowerCase();
    const cloudProv=readyProviders.find(p=>!p.is_local);
    if(cloudProv)return cloudProv.agent_id||('model:'+cloudProv.id);
    if(readyProviders.length)return readyProviders[0].agent_id||('model:'+readyProviders[0].id);
    return 'auto';
  };
  const routingRoleActive=Boolean(data?.providers?.routing?.mode==='role'&&data?.providers?.routing?.effective);
  if(isDraftNew){
    const rawDraft=String(t.execAgent||'').trim().toLowerCase();
    if(!rawDraft&&typeof resolveDefaultExecForLine==='function'){
      const resolved=resolveDefaultExecForLine(t.line||'');
      if(resolved&&resolved.agent){
        const mergedParams=t.execParams&&Object.values(norm(t.execParams)).some(Boolean)?norm(t.execParams):norm(resolved.params);
        return {agent:resolved.agent,params:mergedParams,stale:false};
      }
    }else if(!rawDraft&&typeof readLastExecSelection==='function'){
      const last=readLastExecSelection(t.line||'');
      if(last&&last.agent){
        const mergedParams=t.execParams&&Object.values(norm(t.execParams)).some(Boolean)?norm(t.execParams):norm(last.params);
        return {agent:last.agent,params:mergedParams,stale:false};
      }
    }
    const draftAgent=(!rawDraft||rawDraft==='chat'||(rawDraft==='auto'&&!routingRoleActive))?pickFirstEngine():rawDraft;
    return {agent:draftAgent,params:norm(t.execParams),stale:false};
  }
  const rawSaved=String(t.execAgent||t.exec_agent||'').trim().toLowerCase();
  let agent=rawSaved;
  let stale=false;
  if(!agent||agent==='chat'||(agent==='auto'&&!routingRoleActive)){
    agent=pickFirstEngine();
  }else if(!t.execAgent&&agent.startsWith('model:')&&!isExecModelProviderReady(agent)){
    agent=pickFirstEngine();
    stale=true;
  }
  let params=empty;
  if(t.execParams){
    params=norm(t.execParams);
  }else if(!stale&&t.exec_params&&Object.keys(t.exec_params).length){
    params=norm(t.exec_params);
  }else if(!stale&&agent.startsWith('model:')&&t.model){
    const ctx=resolveModelParamsContext(agent);
    const knownModels=Array.isArray(ctx?.models)?ctx.models:[];
    if(!knownModels.length||knownModels.some(m=>m&&m.id===t.model)){
      params=norm({model:t.model});
    }
  }
  return {agent,params,stale};
}

function formatExecCascadeTrigger(agentId,rawParams,opts={}){
  const aid=String(agentId||'auto').trim().toLowerCase()||'auto';
  const sameRunner=opts.composer&&opts.runningAgent===aid&&opts.runningParams;
  const p=normalizeClientModelParams(sameRunner?{...opts.runningParams,...compactClientModelParams(rawParams)}:rawParams);
  const routing=data?.providers?.routing||{};
  const profiles=Array.isArray(routing.profiles)?routing.profiles:[];
  const avail=typeof engineAvailability==='function'?engineAvailability():{};
  const layout=typeof activeOfficeLayout==='function'?activeOfficeLayout():{profiles:{}};
  const useLogos=Boolean(opts.useLogos);
  const logoFor=useLogos?aid:'';

  if(aid.startsWith('route:')){
    const pid=aid.slice(6);
    const hit=profiles.find(pr=>pr&&pr.id===pid);
    return {label:hit?hit.name:viewUiText('自定义调度'),icon:'spark',dot:'',logo:logoFor,isFast:false,hasCustom:false};
  }
  if(aid==='auto'){
    const defEng=data?.providers?.default_engine;
    if(opts.composer){
      const engine=opts.runningAgent||(routing.mode==='role'&&routing.effective?'':defEng?.agent);
      if(!engine||engine==='auto'||engine.startsWith('route:')){
        return {label:viewUiText('自动调度'),icon:'spark',logo:logoFor};
      }
      const resolved=formatExecCascadeTrigger(engine,opts.runningParams||p,{...opts,useLogos:true});
      const primaryLabel=resolved.primaryLabel||resolved.label;
      const metaLabel=[resolved.metaLabel,viewUiText('自动')].filter(Boolean).join(' · ');
      return {...resolved,primaryLabel,metaLabel,label:primaryLabel+' '+metaLabel,
        fullLabel:'自动调度 · '+(resolved.fullLabel||resolved.label),icon:'spark',logo:logoFor};
    }
    const rawDef=defEng?.agent&&defEng?.label?String(defEng.label).replace(/\s*CLI.*$/i,'').trim():'';
    const parenM=rawDef.match(/^(.+?)\s*\(([^)]+)\)\s*$/);
    if(parenM){
      const baseLbl=parenM[1].trim();
      const subModel=parenM[2].trim();
      return {label:`${baseLbl} ${subModel}`,primaryLabel:baseLbl,metaLabel:subModel,fullLabel:`${baseLbl} · ${subModel}`,icon:'spark',dot:'',logo:logoFor,isFast:false,hasCustom:false};
    }
    const defLbl=rawDef||viewUiText('自动调度');
    return {label:defLbl,primaryLabel:defLbl,metaLabel:'',fullLabel:defLbl,icon:'spark',dot:'',logo:logoFor,isFast:false,hasCustom:false};
  }
  if(aid==='none'){
    const noneLbl=String(opts.noneLabel||'').trim()||'不启用备选';
    return {label:noneLbl,primaryLabel:noneLbl,metaLabel:'',fullLabel:noneLbl,icon:'minus',dot:'',logo:'',isFast:false,hasCustom:false};
  }
  if(aid==='chat'){
    return {label:'对话助手',icon:'chat',dot:'',logo:logoFor,isFast:false,hasCustom:false};
  }
  if(aid==='local'){
    return {label:layout.profiles?.local?.alias||'Local 本机',icon:'',dot:'muted',logo:logoFor,isFast:false,hasCustom:false};
  }
  const formatCliCascadeResult=(alias,ctx,isOkDot)=>{
    const families=groupModelFamilies(ctx.models);
    const defaultRefModel=ctx.defaults.model||ctx.localDefaultModel||'';
    const fallbackFirstModel=(!defaultRefModel&&families.length)
      ?(families[0].mode==='variant'?families[0].defaultVariantId:families[0].id)
      :'';
    const effModel=p.model||(useLogos?(defaultRefModel||(opts.composer?'':fallbackFirstModel)):ctx.defaults.model);
    const friendly=formatFriendlyModelLabel(ctx,effModel);
    const hit=effModel?findFamilyForModelId(families,effModel):null;
    const activeFam=hit?hit.family:null;
    const baseEfforts=Array.isArray(ctx.capabilities?.efforts)?ctx.capabilities.efforts:[];
    const activeEfforts=(activeFam?.efforts?.length?activeFam.efforts:baseEfforts).filter(e=>Boolean(EFFORT_META[e]));
    const famDefEffort=(useLogos&&!opts.composer&&effModel&&activeEfforts.length)
      ?(activeFam?.defaultEffort||(activeEfforts.includes('medium')?'medium':activeEfforts[0]))
      :'';
    const effEffort=p.effort||(!friendly.variantEffort?(ctx.defaults.effort||famDefEffort):'');
    const effSpeed=p.speed||ctx.defaults.speed;
    const supportsCtx=Array.isArray(ctx.capabilities?.context_windows)&&ctx.capabilities.context_windows.length>0;
    const effCtx=supportsCtx?(p.context_window||ctx.defaults.context_window):'';
    const hasCustom=Boolean(p.model||p.effort||p.speed||(supportsCtx&&p.context_window));
    const showDetails=Boolean(useLogos||hasCustom);
    let modelBase='';
    const metaParts=[];
    if(showDetails){
      if(effModel){
        modelBase=friendly.baseLabel||effModel;
        if(friendly.variantEffort)metaParts.push(EFFORT_META[friendly.variantEffort]?.short||friendly.variantEffort);
      }
      if(opts.composer&&!effModel)metaParts.push(viewUiText('默认模型'));
      if(p.effort)metaParts.push(EFFORT_META[p.effort]?.short||p.effort);
      else if(!friendly.variantEffort&&effEffort)metaParts.push(EFFORT_META[effEffort]?.short||effEffort);
      if(effCtx)metaParts.push(CTX_LABELS[effCtx]||effCtx.toUpperCase());
      if(effSpeed==='fast')metaParts.push('1.5×');
    }else if(effSpeed==='fast'){
      metaParts.push('1.5×');
    }
    const omitAlias=Boolean(useLogos&&modelBase);
    const primaryLabel=omitAlias?modelBase:(modelBase?`${alias} ${modelBase}`:alias);
    const metaLabel=metaParts.join(' ');
    const fullParts=[alias,...(modelBase?[modelBase]:[]),...metaParts];
    const effectiveEffort=friendly.variantEffort||p.effort||effEffort||'';
    const isUltraEffort=_isUltraEffort(effectiveEffort);
    const effortTier=_effortTierKey(effectiveEffort);
    return {
      label:metaLabel?`${primaryLabel} ${metaLabel}`:primaryLabel,
      model:effModel,
      primaryLabel,
      metaLabel,
      fullLabel:fullParts.join(' · '),
      icon:'',
      dot:isOkDot?'ok':'off',
      logo:logoFor,
      isFast:effSpeed==='fast',
      isUltraEffort,
      effortTier,
      hasCustom,
    };
  };
  if(aid.startsWith('cli:')){
    const cList=Array.isArray(data?.providers?.custom_agents)?data.providers.custom_agents:[];
    const ca=cList.find(x=>x&&x.id===aid);
    const obEco=(typeof workflowHubState!=='undefined'&&Array.isArray(workflowHubState?.ob?.discovery?.ecosystem_agents))
      ?workflowHubState.ob.discovery.ecosystem_agents.find(x=>x&&x.id===aid)
      :null;
    const isOk=ca?Boolean(ca.enabled&&!['auth_required','config_error','error','missing'].includes(ca.health_status)):Boolean(obEco?.installed);
    const alias=ca?.name||obEco?.name||aid;
    const ctx=resolveModelParamsContext(aid);
    return formatCliCascadeResult(alias,ctx,isOk);
  }
  const ctx=resolveModelParamsContext(aid);
  if(aid.startsWith('model:')){
    const shortProv=String(ctx.targetLabel||aid).replace(/\s*模型$/,'');
    const effModel=p.model||ctx.defaults.model;
    const friendly=formatFriendlyModelLabel(ctx,effModel);
    const effEffort=p.effort||(!friendly.variantEffort?ctx.defaults.effort:'');
    const supportsCtx=Array.isArray(ctx.capabilities?.context_windows)&&ctx.capabilities.context_windows.length>0;
    const metaParts=[];
    if(friendly.variantEffort)metaParts.push(EFFORT_META[friendly.variantEffort]?.short||friendly.variantEffort);
    else if(effEffort)metaParts.push(EFFORT_META[effEffort]?.short||effEffort);
    if(supportsCtx&&p.context_window)metaParts.push(CTX_LABELS[p.context_window]||p.context_window.toUpperCase());
    const modelBase=effModel?(friendly.baseLabel||effModel):'';
    const primaryLabel=(useLogos&&modelBase)?modelBase:(modelBase?`${shortProv} ${modelBase}`:shortProv);
    const metaLabel=metaParts.join(' ');
    const fullParts=[shortProv,...(modelBase?[modelBase]:[]),...metaParts];
    const effectiveEffort=friendly.variantEffort||effEffort||'';
    return {
      label:metaLabel?`${primaryLabel} ${metaLabel}`:primaryLabel,
      primaryLabel,
      metaLabel,
      fullLabel:fullParts.join(' · '),
      icon:'',
      dot:isExecModelProviderReady(aid)?'ok':'off',
      logo:logoFor,
      isFast:false,
      isUltraEffort:_isUltraEffort(effectiveEffort),
      effortTier:_effortTierKey(effectiveEffort),
      hasCustom:Boolean(p.model||p.effort||(supportsCtx&&p.context_window)||p.agent_core),
    };
  }
  const alias=layout.profiles?.[aid]?.alias||ctx.targetLabel||aid;
  return formatCliCascadeResult(alias,ctx,Boolean(avail[aid]));
}

function getAgentQuota(agentId){
  const raw=String(agentId||'').trim().toLowerCase();
  if(!raw)return null;
  const byAgent=data?.agent_quotas?.by_agent;
  if(!byAgent||typeof byAgent!=='object')return null;
  if(byAgent[raw])return byAgent[raw];
  if(raw.startsWith('model:')){
    const base=`model:${raw.slice(6).split(':')[0]}`;
    if(byAgent[base])return byAgent[base];
  }
  return null;
}

function formatQuotaResetCountdown(resetAt){
  const ts=Number(resetAt||0);
  if(!Number.isFinite(ts)||ts<=86400)return '';
  const diff=Math.max(0,ts-Math.floor(Date.now()/1000));
  if(diff<=60)return '即将重置';
  const days=Math.floor(diff/86400);
  const hrs=Math.floor((diff%86400)/3600);
  const mins=Math.floor((diff%3600)/60);
  if(days>0)return hrs>0?`${days}天 ${hrs}h 后重置`:`${days}天后重置`;
  if(hrs>0)return mins>0?`${hrs}h ${mins}m 后重置`:`${hrs}h 后重置`;
  return `${Math.max(1,mins)}m 后重置`;
}

function quotaRingSvg(pct,status='ok'){
  const clamped=Math.max(0,Math.min(100,Number(pct||0)));
  const r=6;
  const c=2*Math.PI*r;
  const dashOff=(c*(1-clamped/100)).toFixed(2);
  const cls=status==='exhausted'?'is-exhausted':(status==='low'?'is-low':'is-ok');
  return `<svg class="ap-quota-ring ${cls}" viewBox="0 0 16 16" aria-hidden="true">`
    +`<circle class="ap-quota-ring-bg" cx="8" cy="8" r="${r}" fill="none" stroke-width="2"></circle>`
    +`<circle class="ap-quota-ring-fg" cx="8" cy="8" r="${r}" fill="none" stroke-width="2" stroke-linecap="round" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${dashOff}" transform="rotate(-90 8 8)"></circle>`
  +`</svg>`;
}

function hasUsableQuotaCredits(q){
  const c=q?.credits;
  if(!c||typeof c!=='object')return false;
  if(c.unlimited)return true;
  const amt=Number(c.amount);
  return Number.isFinite(amt)&&amt>0;
}

function quotaCreditsSummaryText(q){
  const c=q?.credits;
  if(!c||typeof c!=='object')return '';
  const disp=String(c.display||'').trim();
  if(c.unlimited){
    if(!disp)return '无限 credits';
    return /credits/i.test(disp)?disp:`${disp} credits`;
  }
  return disp;
}

function effectiveQuotaView(q,model=''){
  if(!q||!q.supported)return {summary:'',status:String(q?.status||'unsupported'),usingCredits:false};
  if(q.agent_id==='antigravity'){
    const groupName=/^(gemini|orchestrator)\b/i.test(model)?'Gemini Models'
      :(/^(claude|gpt)\b/i.test(model)?'Claude and GPT models':'');
    const group=q.groups?.find(g=>g.name?.toLowerCase()===groupName.toLowerCase());
    const windows=(group?.windows||[]).filter(w=>Number.isFinite(w.remaining_pct));
    if(!windows.length)return {summary:'',status:'ok'};
    const pct=Math.min(...windows.map(w=>w.remaining_pct));
    const detail=windows.map(w=>`${w.short_label||w.label} ${w.remaining_pct}%`).join(' · ');
    return {summary:`${pct}%`,pct,detail,group:group.name,status:pct<=0?'exhausted':(pct<=20?'low':'ok')};
  }
  const pct=q.min_remaining_pct;
  const pctDepleted=pct!==null&&pct!==undefined&&Number(pct)<=0;
  if(pctDepleted&&hasUsableQuotaCredits(q)){
    return {
      summary:quotaCreditsSummaryText(q)||String(q.summary_text||'').trim(),
      status:'ok',
      usingCredits:true,
    };
  }
  return {
    summary:String(q.summary_text||'').trim(),
    pct,
    status:String(q.status||'ok'),
    usingCredits:false,
  };
}

function quotaCreditsTone(q){
  const c=q?.credits;
  if(!c||typeof c!=='object')return '';
  if(c.unlimited)return '';
  const amt=Number(c.amount);
  if(Number.isFinite(amt)){
    if(amt<=0)return 'is-exhausted';
    const hasGroups=Array.isArray(q?.groups)&&q.groups.length>0;
    if(!hasGroups&&q?.status==='low')return 'is-low';
    return '';
  }
  return q?.status==='exhausted'?'is-exhausted':(q?.status==='low'?'is-low':'');
}

function quotaLowAlertFor(agentId,model){
  const q=getAgentQuota(agentId);
  if(!q||!q.supported)return null;
  const eff=effectiveQuotaView(q,model);
  if(eff.usingCredits)return null;
  const pct=eff.pct;
  const label=eff.group||q.label||agentId;
  if(eff.status==='exhausted'||(pct!==null&&pct!==undefined&&Number(pct)<=0)){
    return {level:'exhausted',tip:`${label} 额度已耗尽，${eff.group?'可切换模型组':'建议切换其他 Agent'}`};
  }
  if((pct!==null&&pct!==undefined&&Number(pct)<=15)||(q.credits&&eff.status==='low')){
    const detail=eff.summary?`（剩余 ${eff.summary}）`:'';
    return {level:'low',tip:`${label} 额度偏低${detail}，请留意剩余额度`};
  }
  return null;
}

function renderQuotaPillHtml(agentId,model='',showWindows=false){
  const q=getAgentQuota(agentId);
  if(!q||!q.supported)return '';
  const eff=effectiveQuotaView(q,model);
  if(!eff.summary)return '';
  const tone=eff.status==='exhausted'?'is-exhausted':(eff.status==='low'?'is-low':'');
  const hint=eff.group?` title="${esc(eff.group)} 剩余 · ${esc(eff.detail)}"`:'';
  return `<span class="ap-opt-quota ${tone}"${hint}>${esc((showWindows&&eff.detail)||eff.summary)}</span>`;
}

function _cascadeQuotaDetailHtml(agentId,{mobile=false,side=false}={}){
  const q=getAgentQuota(agentId);
  const ctx=resolveModelParamsContext(agentId);
  const title=ctx?.targetLabel||q?.label||agentId;
  const isRef=Boolean(typeof usageQuotaState!=='undefined'&&usageQuotaState.refreshing&&(!usageQuotaState.refreshingAgent||usageQuotaState.refreshingAgent===agentId));
  let html='';
  if(mobile){
    html+=`<div class="ap-cascade-head is-drill">`
      +`<button type="button" class="ap-cascade-back" data-cascade-back="2">${ICONS.back}<span>${viewUiText('返回')}</span></button>`
      +`<strong class="truncate">${esc(title)} · 额度</strong>`
      +`<button type="button" class="icon-btn-xs ap-mp-refresh ${isRef?'is-spinning':''}" data-cmd="usagequotarefresh" data-key="${esc(agentId)}" title="刷新额度" aria-label="${viewUiText('刷新')} ${esc(title)} 额度" ${isRef?'disabled':''}>${isRef?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}</button>`
    +`</div>`;
  }else{
    html+=`<div class="ap-cascade-head ap-quota-side-head">`
      +`<span class="ap-quota-head-lead">${side?apLeadHtml('','',agentId):''}<strong class="truncate">${esc(side?title:'实时额度')}</strong>${q?.plan?`<span class="ap-opt-badge">${esc(q.plan)}</span>`:''}</span>`
      +`<button type="button" class="icon-btn-xs ap-mp-refresh ${isRef?'is-spinning':''}" data-cmd="usagequotarefresh" data-key="${esc(agentId)}" title="刷新额度" aria-label="${viewUiText('刷新')} ${esc(title)} 额度" ${isRef?'disabled':''}>${isRef?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}</button>`
    +`</div>`;
  }

  html+=`<div class="ap-quota-panel-body">`;
  if(q&&q.supported){
    const groups=Array.isArray(q.groups)?q.groups:[];
    for(const g of groups){
      const wins=Array.isArray(g.windows)?g.windows:[];
      if(!wins.length)continue;
      html+=`<div class="ap-quota-grp">`;
      if(g.name&&(groups.length>1||g.name!==`${title} 额度`)){
        html+=`<div class="ap-quota-grp-title">${esc(g.name)}</div>`;
      }
      for(const w of wins){
        const rem=Math.max(0,Math.min(100,Number(w.remaining_pct??0)));
        const used=Math.max(0,Math.min(100,100-rem));
        const wStatus=rem<=0?'exhausted':(rem<=20?'low':'ok');
        const rst=formatQuotaResetCountdown(w.reset_at);
        html+=`<div class="ap-quota-win-block">`
          +`<div class="ap-quota-win-top">`
            +`<span class="ap-quota-win-name">${esc(w.label||'限额')}</span>`
            +`<span class="ap-quota-win-right"><span class="ap-quota-win-pct ${wStatus!=='ok'?'is-'+wStatus:''}">${rem}% 剩余</span></span>`
          +`</div>`
          +`<progress class="usage-prog ap-quota-bar ${wStatus!=='ok'?'is-'+wStatus:''}" value="${rem}" max="100" aria-label="${esc(title)} ${esc(w.label||'限额')} 剩余 ${rem}%"></progress>`
          +`<div class="ap-quota-win-sub"><span>已用 ${used}%</span>${rst?`<span>${esc(rst)}</span>`:'<span>无需重置</span>'}</div>`
        +`</div>`;
      }
      html+=`</div>`;
    }
    if(q.credits&&q.credits.display){
      const cTone=quotaCreditsTone(q);
      html+=`<div class="ap-quota-credit-row">`
        +`<div class="ap-quota-win-left"><span class="ap-quota-win-name">${esc(q.credits.label||'Credits')}</span>${q.credits.detail?`<small class="ap-quota-win-reset">${esc(q.credits.detail)}</small>`:''}</div>`
        +`<strong class="ap-quota-credit-val ${cTone}">${esc(q.credits.display)}</strong>`
      +`</div>`;
    }
    if(q.note){
      html+=`<div class="ap-quota-note">${esc(q.note)}</div>`;
    }
    if(q.error){
      html+=`<div class="ap-quota-note is-warn">${esc(q.error)}</div>`;
    }
  }else{
    html+=`<div class="ap-quota-empty">${esc(q?.note||'暂未获取到该 Agent 的实时额度')}</div>`;
  }
  html+=`</div>`;

  const updTxt=q?.updated_at?`更新于 ${relativeTime(q.updated_at)}`:'未更新';
  html+=`<div class="ap-quota-panel-foot">`
    +`<span class="ap-quota-updated">${esc(updTxt)}</span>`
    +`<span class="ap-quota-foot-links">`
      +(q?.manage_url?`<a class="ap-quota-foot-link" href="${esc(q.manage_url)}" target="_blank" rel="noopener noreferrer">管理</a>`:'')
      +`<button type="button" class="ap-quota-foot-link" data-cmd="openusage">全部用量</button>`
    +`</span>`
  +`</div>`;
  return html;
}

function _execCascadeLabelHtml(trig){
  const main=String(trig?.primaryLabel||trig?.label||'').trim();
  const meta=String(trig?.metaLabel||'').trim();
  if(!meta)return `<span class="ap-picker-label-main">${esc(main)}</span>`;
  return `<span class="ap-picker-label-main">${esc(main)}</span><span class="ap-picker-label-meta">${esc(meta)}</span>`;
}
function renderExecCascadePicker(cfg={}){
  const id=cfg.id||'apExecCascade';
  const name=cfg.name||'agent';
  const scope=cfg.scope||'agent';
  const agentId=String(cfg.agentId||'auto').trim().toLowerCase()||'auto';
  const modelParams=compactClientModelParams(cfg.modelParams);
  const taskId=String(cfg.taskId||'');
  const threadId=String(cfg.threadId||'');
  const routingSlot=String(cfg.routingSlot||'');
  const disabled=Boolean(cfg.disabled);
  const includeChat=Boolean(cfg.includeChat);
  const includeLocal=Boolean(cfg.includeLocal);
  const hideCustomRouting=Boolean(cfg.hideCustomRouting);
  const includeAuto=cfg.includeAuto!==undefined?Boolean(cfg.includeAuto):!hideCustomRouting;
  const includeNone=Boolean(cfg.includeNone);
  const noneLabel=String(cfg.noneLabel||'').trim();
  const lineId=String(cfg.lineId||'').trim();
  const isTempOverride=Boolean(cfg.isTempOverride);
  const allowOfflineCli=Boolean(cfg.allowOfflineCli);
  const useLogos=Boolean(cfg.useLogos);
  const catalogScope=String(cfg.catalogScope||'');
  const includeAddAgent=Boolean(cfg.includeAddAgent);
  const align=cfg.align||'left';
  const title=cfg.title||viewUiText('调度模式与执行引擎');
  const ariaLabel=cfg.ariaLabel||title;
  const avail=typeof engineAvailability==='function'?engineAvailability():{};
  const layout=typeof activeOfficeLayout==='function'?activeOfficeLayout():{profiles:{}};
  const provItems=Array.isArray(data?.providers?.items)?data.providers.items:[];
  const readyProviders=provItems.filter(p=>p&&p.ready);
  const routingProfiles=Array.isArray(data?.providers?.routing?.profiles)?data.providers.routing.profiles:[];
  const customAgents=Array.isArray(data?.providers?.custom_agents)?data.providers.custom_agents.filter(ca=>ca&&ca.enabled):[];

  let opts;
  if((catalogScope==='wf-main'||catalogScope==='wf-ob')&&typeof _wfAgentCatalog==='function'){
    const cat=_wfAgentCatalog(catalogScope==='wf-ob'?workflowHubState?.ob:null);
    opts=cat.map(a=>({value:a.id,label:a.label}));
  }else{
    opts=[
      {value:'auto',label:viewUiText('自动调度')},
      ...(includeNone?[{value:'none',label:noneLabel||'不启用备选'}]:[]),
      ...routingProfiles.map(pr=>({value:`route:${pr.id}`,label:pr.name})),
      {value:'antigravity',label:layout.profiles?.antigravity?.alias||'Antigravity',disabled:!allowOfflineCli&&!avail.antigravity},
      {value:'codex',label:layout.profiles?.codex?.alias||'Codex',disabled:!allowOfflineCli&&!avail.codex},
      {value:'claude',label:layout.profiles?.claude?.alias||'Claude Code',disabled:!allowOfflineCli&&!avail.claude},
      ...(avail.deepseek?[{value:'deepseek',label:layout.profiles?.deepseek?.alias||'DeepSeek'}]:[]),
      ...((avail.grokbot||allowOfflineCli)?[{value:'grokbot',label:layout.profiles?.grokbot?.alias||'Grok Bot'}]:[]),
      ...customAgents.map(ca=>({value:ca.id,label:ca.name,disabled:!allowOfflineCli&&(!ca.installed||['auth_required','config_error','error','missing'].includes(ca.health_status))})),
      ...readyProviders.map(p=>({value:p.agent_id,label:p.label})),
      ...(includeLocal?[{value:'local',label:layout.profiles?.local?.alias||'Local 本机'}]:[]),
      ...(includeChat?[{value:'chat',label:'工作台对话助手'}]:[]),
    ];
  }
  if(!opts.some(o=>o.value===agentId)){
    opts.push({value:agentId,label:agentId});
  }
  const optHtml=opts.map(o=>{
    const attrs=[
      `value="${esc(o.value)}"`,
      o.value===agentId?'selected':'',
      o.disabled?'disabled':'',
    ].filter(Boolean).join(' ');
    return `<option ${attrs}>${esc(o.label)}</option>`;
  }).join('');

  const composer=['bot','session-active','followup'].includes(scope);
  const trig=formatExecCascadeTrigger(agentId,modelParams,{compact:scope==='omni',useLogos,noneLabel,composer,runningAgent:cfg.runningAgent,runningParams:cfg.runningParams});
  const placeholderLabel=String(cfg.placeholderLabel||'').trim();
  const lead=placeholderLabel?'':((useLogos&&agentId!=='none')?apLeadHtml('','',agentId):apLeadHtml(trig.icon,trig.dot));
  const caretSvg=(cfg.extraClass&&String(cfg.extraClass).includes('select-pill-mc-ctx'))?ICONS.chevronsUD:ICONS.chevronDown;
  const isOpen=Boolean(_apOpenTrigger&&_apOpenTrigger.getAttribute('data-picker-trigger')===id&&document.getElementById('apPopover'));
  const btnCls=[
    'ap-picker-btn',
    cfg.btnClass||'',
    trig.isFast?'is-fast':'',
    trig.isUltraEffort?'is-ultra-effort':'',
    trig.hasCustom?'is-custom':'',
    isTempOverride?'is-temp-override':'',
    isOpen?'is-open':'',
  ].filter(Boolean).join(' ');
  const tipLabel=placeholderLabel||trig.fullLabel||trig.label;
  const qAlert=(placeholderLabel||agentId==='none')?null:quotaLowAlertFor(agentId,trig.model);
  const baseBtnTip=(tipLabel&&tipLabel!==title)?`${title} · ${tipLabel}`:title;
  const btnTip=qAlert?`${baseBtnTip} · ${qAlert.tip}`:baseBtnTip;
  const qAlertDotHtml=qAlert?`<i class="ap-quota-alert-dot is-${qAlert.level}" aria-hidden="true"></i>`:'';

  return `<span class="select-pill is-custom-picker is-exec-cascade ${esc(cfg.extraClass||'')}"`
    +` data-picker-kind="exec-cascade"`
    +` data-picker-title="${esc(title)}"`
    +` data-picker-align="${esc(align)}"`
    +` data-cascade-scope="${esc(scope)}" data-running-agent="${esc(cfg.runningAgent||'')}"`
    +(cfg.runningParams?` data-running-params="${esc(JSON.stringify(compactClientModelParams(cfg.runningParams)))}"`:'')
    +` data-cascade-task="${esc(taskId)}" data-model-scene="${esc(cfg.scene||'')}"`
    +` data-cascade-thread="${esc(threadId)}"`
    +` data-cascade-slot="${esc(routingSlot)}"`
    +` data-cascade-line="${esc(lineId)}"`
    +` data-cascade-chat="${includeChat?'1':'0'}"`
    +` data-cascade-local="${includeLocal?'1':'0'}"`
    +` data-cascade-hide-routing="${hideCustomRouting?'1':'0'}"`
    +` data-cascade-auto="${includeAuto?'1':'0'}"`
    +` data-cascade-none="${includeNone?'1':'0'}"`
    +` data-cascade-none-label="${esc(noneLabel)}"`
    +` data-cascade-allow-offline="${allowOfflineCli?'1':'0'}"`
    +` data-cascade-logos="${useLogos?'1':'0'}"`
    +` data-cascade-catalog="${esc(catalogScope)}"`
    +` data-cascade-add-agent="${includeAddAgent?'1':'0'}"`
    +` data-cascade-agent="${esc(agentId)}"`
    +` data-cascade-placeholder="${esc(placeholderLabel)}"`
    +` data-cascade-params="${esc(JSON.stringify(modelParams))}">`
    +`<select id="${esc(id)}" name="${esc(name)}" aria-label="${esc(ariaLabel)}" ${disabled?'disabled':''}>${optHtml}</select>` /* select: richPicker */
    +`<button type="button" class="${esc(btnCls)}" data-picker-trigger="${esc(id)}"${trig.effortTier?` data-effort-tier="${esc(trig.effortTier)}"`:''} aria-haspopup="menu" aria-expanded="${isOpen}" aria-label="${esc(ariaLabel)}：${esc(placeholderLabel||trig.label)}" title="${esc(btnTip)}" ${disabled?'disabled':''}>`
    +lead
    +`<span class="ap-picker-label truncate">${placeholderLabel?esc(placeholderLabel):_execCascadeLabelHtml(trig)}</span>`
    +qAlertDotHtml
    +`<span class="select-pill-caret" aria-hidden="true">${caretSvg}</span>`
    +`</button></span>`;
}

function _cascadeHasLevel3(ctx,fam){
  if(!ctx||!fam)return false;
  if(fam.mode==='variant')return fam.variants.length>0;
  const baseEfforts=Array.isArray(ctx.capabilities?.efforts)?ctx.capabilities.efforts:[];
  const effs=(fam.efforts?.length?fam.efforts:baseEfforts).filter(e=>Boolean(EFFORT_META[e]));
  const hasFast=Array.isArray(ctx.capabilities?.speeds)&&ctx.capabilities.speeds.includes('fast');
  const hasCtx=Array.isArray(ctx.capabilities?.context_windows)&&ctx.capabilities.context_windows.length>0;
  return Boolean(effs.length||hasFast||hasCtx);
}

function _cascadeLevel1Html(st){
  if((st.catalogScope==='wf-main'||st.catalogScope==='wf-ob')&&typeof _wfAgentCatalog==='function'){
    const catalog=_wfAgentCatalog(st.catalogScope==='wf-ob'?workflowHubState?.ob:null);
    const seen=new Set();
    let wfHtml='';
    for(const item of catalog){
      const id=String(item?.id||'');
      if(!id||seen.has(id))continue;
      if(id.startsWith('model:')){
        const parts=id.slice(6).split(':');
        if(parts.length>1)continue;
      }
      seen.add(id);
      const isAuto=id==='auto';
      const isModelCapable=!isAuto&&(item.kind==='model'||['codex','claude','antigravity','gemini'].includes(id));
      const isSel=st.agent===id||(id.startsWith('model:')&&st.agent.startsWith(`${id}:`));
      const isExp=st.activeL1===id;
      const lead=apLeadHtml('','',id);
      const badgeHtml=isAuto
        ?`<span class="ap-opt-badge tone-accent">${viewUiText('推荐')}</span>`
        :(!item.ready?'<span class="ap-opt-badge">未启用</span>':'');
      wfHtml+=`<div class="ap-cascade-row-wrap${isSel?' is-selected':''}${isExp?' is-expanded':''}" ${isModelCapable?`data-cascade-hover-l1="${esc(id)}"`:''}>`
        +`<button type="button" class="ap-popover-opt ap-cascade-l1-opt${isSel?' is-selected':''}" role="menuitemradio" aria-checked="${isSel}" data-value="${esc(id)}" ${isModelCapable?`data-cascade-l1="${esc(id)}"`:'data-cascade-leaf="1"'}>`
          +lead
          +`<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title truncate">${esc(item.label)}</span>${badgeHtml}</span></span>`
        +`</button>`
        +(isModelCapable?`<button type="button" class="ap-cascade-drill-btn" data-cascade-drill-l1="${esc(id)}" aria-label="${viewUiText('选择')} ${esc(item.label)} 模型版本">${ICONS.chevronRight}</button>`:'')
      +`</div>`;
    }
    if(st.includeAddAgent){
      wfHtml+=`<div class="ap-popover-sep" role="separator"></div>`
        +`<button type="button" class="ap-cascade-foot-btn" data-cascade-add-agent="1">${ICONS.plus}<span>扫描 / 接入更多 Agent…</span></button>`;
    }
    return wfHtml;
  }

  const avail=typeof engineAvailability==='function'?engineAvailability():{};
  const layout=typeof activeOfficeLayout==='function'?activeOfficeLayout():{profiles:{}};
  const provItems=Array.isArray(data?.providers?.items)?data.providers.items:[];
  const readyProviders=provItems.filter(p=>p&&p.ready);
  const routingProfiles=Array.isArray(data?.providers?.routing?.profiles)?data.providers.routing.profiles:[];
  const customAgents=Array.isArray(data?.providers?.custom_agents)?data.providers.custom_agents.filter(ca=>ca&&ca.enabled):[];
  const baseCli=['codex','claude','antigravity'];
  const savedOrder=Array.isArray(data?.providers?.agent_order)?data.providers.agent_order:[];
  const cliList=[
    ...savedOrder.filter(id=>baseCli.includes(id)),
    ...baseCli.filter(id=>!savedOrder.includes(id)),
  ];
  if(avail.deepseek)cliList.push('deepseek');
  if(avail.grokbot||st.allowOfflineCli)cliList.push('grokbot');

  let html='';
  if(st.hideCustomRouting){
    if(st.includeAuto){
      const isAuto=st.agent==='auto';
      html+=`<div class="ap-cascade-row-wrap${isAuto?' is-selected':''}"><button type="button" class="ap-popover-opt ap-cascade-l1-opt${isAuto?' is-selected':''}" role="menuitemradio" aria-checked="${isAuto}" data-value="auto" data-cascade-leaf="1"><span class="ap-opt-lead">${ICONS.spark}</span><span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${viewUiText('自动调度')}</span><span class="ap-opt-badge">${viewUiText('默认')}</span></span></span></button></div>`;
    }
    if(st.includeNone){
      const isNone=st.agent==='none';
      const noneLbl=String(st.noneLabel||'').trim()||'不启用备选';
      html+=`<div class="ap-cascade-row-wrap${isNone?' is-selected':''}"><button type="button" class="ap-popover-opt ap-cascade-l1-opt${isNone?' is-selected':''}" role="menuitemradio" aria-checked="${isNone}" data-value="none" data-cascade-leaf="1"><span class="ap-opt-lead">${ICONS.minus}</span><span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${esc(noneLbl)}</span></span></span></button></div>`;
    }
  }else{
    if(st.includeNone){
      const isNone=st.agent==='none';
      const noneLbl=String(st.noneLabel||'').trim()||'跟随全局（未指定）';
      html+=`<div class="ap-cascade-row-wrap${isNone?' is-selected':''}"><button type="button" class="ap-popover-opt ap-cascade-l1-opt${isNone?' is-selected':''}" role="menuitemradio" aria-checked="${isNone}" data-value="none" data-cascade-leaf="1"><span class="ap-opt-lead">${ICONS.minus}</span><span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title truncate">${esc(noneLbl)}</span></span></span></button></div>`;
      html+=`<div class="ap-popover-sep" role="separator"></div>`;
    }
    html+=`<div class="ap-cascade-sec-label">${viewUiText('调度')}</div>`;
    for(const pr of routingProfiles){
      const val=`route:${pr.id}`;
      const isSel=st.agent===val;
      const isExp=st.activeL1===val;
      html+=`<div class="ap-cascade-row-wrap${isSel?' is-selected':''}${isExp?' is-expanded':''}" data-cascade-hover-l1="${esc(val)}">`
        +`<button type="button" class="ap-popover-opt ap-cascade-l1-opt${isSel?' is-selected':''}" role="menuitemradio" aria-checked="${isSel}" data-value="${esc(val)}" data-cascade-l1="${esc(val)}">`
          +`<span class="ap-opt-lead">${ICONS.spark}</span>`
          +`<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title truncate">${esc(pr.name)}</span></span></span>`
        +`</button>`
        +`<button type="button" class="ap-cascade-drill-btn" data-cascade-drill-l1="${esc(val)}" aria-label="${viewUiText('预览')} ${esc(pr.name)} 调度配置">${ICONS.chevronRight}</button>`
      +`</div>`;
    }
    html+=`<button type="button" class="ap-cascade-foot-btn ap-cascade-add-route" data-cmd="newroutingprofilemodal">${ICONS.plus}<span>添加自定义调度…</span></button>`;
  }

  if(html)html+=`<div class="ap-popover-sep" role="separator"></div>`;
  html+=`<div class="ap-cascade-sec-label">Agent</div>`;
  const cliObjById=Object.fromEntries((Array.isArray(data?.providers?.cli_agents)?data.providers.cli_agents:[]).filter(Boolean).map(c=>[c.id,c]));
  const healthBadgeOf=(hs,installed=true)=>{
    if(!installed||hs==='missing')return '未安装';
    if(hs==='auth_required')return '未登录';
    if(hs==='config_error')return '配置异常';
    if(hs==='error')return viewUiText('不可用');
    return '';
  };
  const disabledTipOf=(name,hs,summary,fixCmd,installed=true)=>{
    const reason=summary||(!installed||hs==='missing'?'本机未检测到该 CLI':(hs==='auth_required'?'尚未登录或凭证已过期':(hs==='config_error'?'配置文件异常':'暂不可用')));
    const fixPart=fixCmd?`（${fixCmd}）`:'';
    return `${name}：${reason}${fixPart} · 点击右侧图标前往设置配置或移除`;
  };
  for(const aid of cliList){
    const ok=Boolean(avail[aid]);
    const cliObj=cliObjById[aid]||null;
    const hs=cliObj?.health_status||(ok?'untested':'missing');
    const cliBad=ok&&['auth_required','config_error','error','missing'].includes(hs);
    const usable=ok&&!cliBad;
    const clickable=usable||st.allowOfflineCli;
    const isSel=st.agent===aid;
    const isExp=st.activeL1===aid;
    const alias=layout.profiles?.[aid]?.alias||(aid==='codex'?'Codex':(aid==='claude'?'Claude Code':(aid==='antigravity'?'Antigravity':(aid==='deepseek'?'DeepSeek':'Grok Bot'))));
    const ctx=resolveModelParamsContext(aid);
    const hasSub=clickable&&(['antigravity','codex','claude','gemini'].includes(aid)||ctx.models.length>0);
    const badgeTxt=!ok?(st.allowOfflineCli?'未开启':viewUiText('未配置')):(cliBad?(healthBadgeOf(hs,true)||'异常'):'');
    const rowTip=!clickable?disabledTipOf(alias,hs,cliObj?.health_summary||'',cliObj?.fix_command||'',Boolean(cliObj?.installed!==false)):'';
    const quotaModel=aid==='antigravity'&&clickable?_cascadeLevel2Data(st,aid).effModelId:'';
    const qPillHtml=clickable?renderQuotaPillHtml(aid,quotaModel):'';
    html+=`<div class="ap-cascade-row-wrap${isSel?' is-selected':''}${isExp?' is-expanded':''}${clickable?'':' is-disabled'}" ${hasSub?`data-cascade-hover-l1="${esc(aid)}"`:''}${clickable&&getAgentQuota(aid)?` data-cascade-quota-hover="${esc(aid)}"`:''}${rowTip?` data-tip="${esc(rowTip)}" data-tip-pos="${hasSub?'left':'right'}" data-tip-wrap="1"`:''}>`
      +`<button type="button" class="ap-popover-opt ap-cascade-l1-opt${isSel?' is-selected':''}${clickable?'':' is-disabled'}" role="menuitemradio" aria-checked="${isSel}" ${clickable?'':'disabled aria-disabled="true"'} data-value="${esc(aid)}" ${hasSub?`data-cascade-l1="${esc(aid)}"`:''}>`
        +apLeadHtml('','',aid)
        +`<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title truncate">${esc(alias)}</span>${badgeTxt?`<span class="ap-opt-badge is-muted">${esc(badgeTxt)}</span>`:''}</span></span>`
        +qPillHtml
      +`</button>`
      +(hasSub?`<button type="button" class="ap-cascade-drill-btn" data-cascade-drill-l1="${esc(aid)}" aria-label="${viewUiText('展开')} ${esc(alias)} 模型与参数">${ICONS.chevronRight}</button>`
        :(!clickable?`<button type="button" class="ap-cascade-manage-btn" data-cmd="opensettings" data-key="set-sec-ai" data-tip="前往设置配置或移除" data-tip-pos="right" aria-label="前往设置配置或移除 ${esc(alias)}">${ICONS.settings}</button>`:''))
    +`</div>`;
  }
  const rankCustom=ca=>{
    const hs=ca?.health_status||'untested';
    if(!ca?.installed||['auth_required','config_error','error','missing'].includes(hs))return 2;
    return hs==='healthy'?0:1;
  };
  const sortedCustomAgents=[...customAgents].sort((a,b)=>rankCustom(a)-rankCustom(b));
  for(const ca of sortedCustomAgents){
    const aid=ca.id;
    const isSel=st.agent===aid;
    const isExp=st.activeL1===aid;
    const hs=ca.health_status||'untested';
    const isBad=!ca.installed||['auth_required','config_error','error','missing'].includes(hs);
    const isUntested=!isBad&&hs==='untested';
    const clickable=!isBad||st.allowOfflineCli;
    const ctx=resolveModelParamsContext(aid);
    const caQuota=clickable?getAgentQuota(aid):null;
    const hasSub=clickable&&Boolean(
      ctx.capabilities?.model
      ||(Array.isArray(ctx.capabilities?.efforts)&&ctx.capabilities.efforts.length>0)
      ||(Array.isArray(ctx.capabilities?.speeds)&&ctx.capabilities.speeds.length>0)
      ||(Array.isArray(ctx.capabilities?.context_windows)&&ctx.capabilities.context_windows.length>0)
      ||(Array.isArray(ctx.models)&&ctx.models.length>0)
      ||(caQuota&&caQuota.supported)
    );
    const hsBadge=isBad?(healthBadgeOf(hs,Boolean(ca.installed))||viewUiText('不可用')):(isUntested?'待检测':'');
    const qPillHtml=clickable?renderQuotaPillHtml(aid):'';
    const rowTip=isBad
      ?disabledTipOf(ca.name,hs,ca.health_summary||'',ca.fix_command||'',Boolean(ca.installed))
      :(isUntested?`${ca.name}：尚未完成连通检测，可直接试用或前往「设置 → 本机 Agent」一键检测`:'');
    html+=`<div class="ap-cascade-row-wrap${isSel?' is-selected':''}${isExp?' is-expanded':''}${clickable?'':' is-disabled'}" ${hasSub?`data-cascade-hover-l1="${esc(aid)}"`:''}${clickable&&getAgentQuota(aid)?` data-cascade-quota-hover="${esc(aid)}"`:''}${rowTip?` data-tip="${esc(rowTip)}" data-tip-pos="${hasSub?'left':'right'}" data-tip-wrap="1"`:''}>`
      +`<button type="button" class="ap-popover-opt ap-cascade-l1-opt${isSel?' is-selected':''}${clickable?'':' is-disabled'}" role="menuitemradio" aria-checked="${isSel}" ${clickable?'':'disabled aria-disabled="true"'} data-value="${esc(aid)}" ${hasSub?`data-cascade-l1="${esc(aid)}"`:'data-cascade-leaf="1"'}>`
        +apLeadHtml('','',aid)
        +`<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title truncate">${esc(ca.name)}</span>${hsBadge?`<span class="ap-opt-badge is-muted">${esc(hsBadge)}</span>`:''}</span></span>`
        +qPillHtml
      +`</button>`
      +(hasSub?`<button type="button" class="ap-cascade-drill-btn" data-cascade-drill-l1="${esc(aid)}" aria-label="${viewUiText('展开')} ${esc(ca.name)} 模型与参数">${ICONS.chevronRight}</button>`
        :(!clickable?`<button type="button" class="ap-cascade-manage-btn" data-cmd="opensettings" data-key="set-sec-ai" data-tip="前往设置配置或移除" data-tip-pos="right" aria-label="前往设置配置或移除 ${esc(ca.name)}">${ICONS.settings}</button>`:''))
    +`</div>`;
  }

  html+=`<div class="ap-popover-sep" role="separator"></div>`;
  html+=`<div class="ap-cascade-sec-label">Model</div>`;
  if(readyProviders.length){
    const orderedProvs=[...readyProviders.filter(p=>!p.is_local),...readyProviders.filter(p=>p.is_local)];
    for(const p of orderedProvs){
      const aid=p.agent_id;
      const isSel=st.agent===aid;
      const isExp=st.activeL1===aid;
      const qPillHtml=renderQuotaPillHtml(aid);
      html+=`<div class="ap-cascade-row-wrap${isSel?' is-selected':''}${isExp?' is-expanded':''}" data-cascade-hover-l1="${esc(aid)}"${getAgentQuota(aid)?` data-cascade-quota-hover="${esc(aid)}"`:''}>`
        +`<button type="button" class="ap-popover-opt ap-cascade-l1-opt${isSel?' is-selected':''}" role="menuitemradio" aria-checked="${isSel}" data-value="${esc(aid)}" data-cascade-l1="${esc(aid)}">`
          +apLeadHtml('','',aid)
          +`<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title truncate">${esc(p.label)}</span></span></span>`
          +qPillHtml
        +`</button>`
        +`<button type="button" class="ap-cascade-drill-btn" data-cascade-drill-l1="${esc(aid)}" aria-label="${viewUiText('展开')} ${esc(p.label)} 模型列表">${ICONS.chevronRight}</button>`
      +`</div>`;
    }
  }else{
    html+=`<button type="button" class="ap-cascade-foot-btn" data-cmd="opensettings" data-key="set-sec-models">${ICONS.sliders}<span>接入模型 API…</span></button>`;
  }

  if(st.includeChat||st.includeLocal){
    html+=`<div class="ap-popover-sep" role="separator"></div>`;
    if(st.includeLocal){
      const isLoc=st.agent==='local';
      html+=`<div class="ap-cascade-row-wrap${isLoc?' is-selected':''}"><button type="button" class="ap-popover-opt ap-cascade-l1-opt${isLoc?' is-selected':''}" role="menuitemradio" aria-checked="${isLoc}" data-value="local" data-cascade-leaf="1">${apLeadHtml('','','local')}<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">${esc(layout.profiles?.local?.alias||'Local 本机')}</span><span class="ap-opt-badge">${viewUiText('归档')}</span></span></span></button></div>`;
    }
    if(st.includeChat){
      const isChat=st.agent==='chat';
      html+=`<div class="ap-cascade-row-wrap${isChat?' is-selected':''}"><button type="button" class="ap-popover-opt ap-cascade-l1-opt${isChat?' is-selected':''}" role="menuitemradio" aria-checked="${isChat}" data-value="chat" data-cascade-leaf="1"><span class="ap-opt-lead">${ICONS.chat}</span><span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title">工作台对话助手</span><span class="ap-opt-badge">只读梳理</span></span></span></button></div>`;
    }
  }
  if(['bot','followup','session-active'].includes(st.scope))html+=composerRuleActions(st);
  if(st.lineId&&['agent','omni','mobile'].includes(st.scope)){
    const lineObj=(data?.lines||[]).find(l=>l&&l.id===st.lineId);
    if(lineObj){
      const projDef=(typeof getProjectDefaultExec==='function')?getProjectDefaultExec(st.lineId):null;
      const canPin=Boolean(st.agent&&!['local','chat','none'].includes(st.agent));
      const sameAsDef=Boolean(projDef&&typeof isSameExecConfig==='function'&&isSameExecConfig(st.agent,st.params,projDef.agent,projDef.params));
      let footRows='';
      if(projDef&&!sameAsDef){
        const defTrig=formatExecCascadeTrigger(projDef.agent,projDef.params,{compact:true});
        const resetLabel=`恢复项目默认（${defTrig.label||projDef.agent}）`;
        footRows+=`<button type="button" class="ap-cascade-foot-btn ap-cascade-line-act" data-cascade-reset-line-default="1" title="${esc(resetLabel)}">${ICONS.refresh}<span class="truncate">${esc(resetLabel)}</span></button>`;
      }
      if(canPin&&!sameAsDef){
        const pinLabel=`设为「${lineObj.name}」默认模型`;
        footRows+=`<button type="button" class="ap-cascade-foot-btn ap-cascade-line-act" data-cascade-set-line-default="1" title="${esc(pinLabel)}">${ICONS.sliders}<span class="truncate">${esc(pinLabel)}</span></button>`;
      }else if(projDef&&sameAsDef){
        footRows+=`<div class="ap-cascade-line-status"><span>当前为「${esc(lineObj.name)}」默认 · 临时切换仅限本次会话</span></div>`;
      }
      if(footRows){
        html+=`<div class="ap-popover-sep" role="separator"></div><div class="ap-cascade-line-foot">${footRows}</div>`;
      }
    }
  }
  return html;
}

function _cascadePipelinePreviewHtml(st,profileId,{mobile=false}={}){
  const profiles=Array.isArray(data?.providers?.routing?.profiles)?data.providers.routing.profiles:[];
  const prof=profiles.find(p=>p&&p.id===profileId);
  if(!prof)return '';
  const kindBadge=prof.kind==='skill_dispatch'
    ?'Skill 调度'
    :(prof.kind==='composite'
      ?(prof.compose_mode==='chain'?'串联组合':'引导组合')
      :(prof.kind==='orchestrator'?'统筹 + 执行':(prof.mode==='auto'?'智能调度':'分工流水线')));

  let html='';
  if(mobile){
    html+=`<div class="ap-cascade-head is-drill">`
      +`<button type="button" class="ap-cascade-back" data-cascade-back="1">${ICONS.back}<span>${viewUiText('返回')}</span></button>`
      +`<strong class="truncate">${esc(prof.name)}</strong>`
      +`<span class="ap-opt-badge">${esc(kindBadge)}</span>`
    +`</div>`;
  }else{
    html+=`<div class="ap-cascade-head"><strong class="truncate">${esc(prof.name)}</strong><span class="ap-opt-badge tone-accent">${esc(kindBadge)}</span></div>`;
  }

  html+=`<div class="ap-cascade-list ap-pipe-preview" role="region" aria-label="${esc(prof.name)} 调度流水线图">`;
  if(prof.kind==='skill_dispatch'){
    const pool=Array.isArray(prof.model_pool)?prof.model_pool:[];
    const thinkLbl=prof.thinking_model
      ?formatExecCascadeTrigger(prof.thinking_model,prof.thinking_model_params||{}).label
      :'未指定';
    const skillLines=String(prof.dispatch_skill||'').split('\n').map(s=>s.trim()).filter(s=>s&&!s.startsWith('#')&&!s.startsWith('<!--'));
    const skillPreview=skillLines.slice(0,2).join(' · ')||'按模型池与默认 Thinking 模型智能调度';
    html+=`<div class="ap-pipe-track">`
      +`<div class="ap-pipe-node">`
        +`<div class="ap-pipe-node-head"><span class="ap-pipe-node-title"><span class="ap-pipe-step-num">T</span><span>${viewUiText('默认')} Thinking</span></span><span class="ap-pipe-agent-chip">${esc(thinkLbl)}</span></div>`
      +`</div>`
      +`<div class="ap-pipe-node">`
        +`<div class="ap-pipe-node-head"><span class="ap-pipe-node-title"><span class="ap-pipe-step-num">${pool.length}</span><span>模型集合</span></span></div>`
        +(pool.length
          ?`<div class="ap-pipe-mini-chain">${pool.slice(0,6).map(m=>{
            const mLbl=formatExecCascadeTrigger(m.agent,m.model_params||{}).label||m.short_label||m.agent;
            return `<span class="ap-pipe-mini-pill">${esc(mLbl)}</span>`;
          }).join('')}${pool.length>6?`<span class="ap-pipe-mini-pill">+${pool.length-6}</span>`:''}</div>`
          :`<div class="ap-pipe-node-duty">尚未配置模型集合</div>`)
      +`</div>`
      +`<div class="ap-pipe-node">`
        +`<div class="ap-pipe-node-head"><span class="ap-pipe-node-title"><span class="ap-pipe-step-num">S</span><span>${viewUiText('调度')} Skill</span></span>${prof.dispatch_skill_slug?`<span class="ap-pipe-agent-chip">${esc(prof.dispatch_skill_slug)}</span>`:''}</div>`
        +`<div class="ap-pipe-node-duty">${esc(skillPreview.slice(0,110))}</div>`
      +`</div>`
    +`</div>`;
  }else if(prof.kind==='composite'){
    const nodes=Array.isArray(prof.compose_nodes)?prof.compose_nodes:[];
    html+=`<div class="ap-pipe-subhead">${prof.compose_mode==='chain'?'按顺序串联执行以下策略阶段：':'按任务特征与关键词自动引导至：'}</div>`;
    html+=`<div class="ap-pipe-track">`;
    if(!nodes.length){
      html+=`<div class="ap-mp-empty">尚未添加子调度策略，请在设置中添加</div>`;
    }else{
      nodes.forEach((nd,idx)=>{
        const condTxt=nd.condition?`关键词：${nd.condition}`:(nd.label||nd.domain_label||'通用');
        const chipLbl=prof.compose_mode==='chain'?`第 ${idx+1} 段`:condTxt;
        const stages=Array.isArray(nd.stage_nodes)?nd.stage_nodes:[];
        const mini=stages.length
          ?`<div class="ap-pipe-mini-chain">${stages.map((s,si)=>`${si>0?'<span>→</span>':''}<span class="ap-pipe-mini-pill">${esc(s.name)}·${esc(s.short_label)}</span>`).join('')}</div>`
          :(nd.summary?`<div class="ap-pipe-node-duty">${esc(nd.summary)}</div>`:'');
        if(idx>0&&prof.compose_mode==='chain')html+=`<div class="ap-pipe-arrow" aria-hidden="true">↓</div>`;
        html+=`<div class="ap-pipe-node">`
          +`<div class="ap-pipe-node-head"><span class="ap-pipe-node-title"><span class="ap-pipe-step-num">${idx+1}</span><span class="truncate">${esc(nd.profile_name)}</span></span><span class="ap-pipe-agent-chip">${esc(chipLbl)}</span></div>`
          +mini
        +`</div>`;
      });
    }
    html+=`</div>`;
  }else if(prof.mode==='role'){
    const nodes=Array.isArray(prof.stage_nodes)?prof.stage_nodes:[];
    html+=`<div class="ap-pipe-track">`;
    nodes.forEach((nd,idx)=>{
      if(idx>0)html+=`<div class="ap-pipe-arrow" aria-hidden="true">↓</div>`;
      const hasMp=nd.model_params&&Object.values(nd.model_params).some(Boolean);
      const chipTxt=hasMp?formatExecCascadeTrigger(nd.agent,nd.model_params).label:(nd.agent_label||nd.short_label||viewUiText('自动'));
      html+=`<div class="ap-pipe-node">`
        +`<div class="ap-pipe-node-head"><span class="ap-pipe-node-title"><span class="ap-pipe-step-num">${idx+1}</span><span class="truncate">${esc(nd.name)}</span></span><span class="ap-pipe-agent-chip">${esc(chipTxt)}</span></div>`
        +(nd.duty?`<div class="ap-pipe-node-duty truncate">${esc(nd.duty)}</div>`:'')
      +`</div>`;
    });
    html+=`</div>`;
  }else{
    const stratLbl={quality:'质量优先',balanced:'均衡调度',fast:'极速省钱'}[prof.strategy]||'均衡调度';
    html+=`<div class="ap-pipe-track">`
      +`<div class="ap-pipe-node"><div class="ap-pipe-node-head"><span class="ap-pipe-node-title"><span class="ap-pipe-step-num">1</span><span>进单特征识别</span></span><span class="ap-pipe-agent-chip">${esc(stratLbl)}</span></div>`
      +(prof.nl_preference?`<div class="ap-pipe-node-duty">${esc(prof.nl_preference)}</div>`:`<div class="ap-pipe-node-duty">按任务类型、历史通过率与并发负载选路</div>`)
      +`</div>`
    +`</div>`;
  }
  html+=`</div>`;
  html+=`<div class="ap-pipe-actions">`
    +`<button type="button" class="ap-cascade-foot-btn is-primary" data-cascade-pick-route="route:${esc(prof.id)}">选用此策略</button>`
    +`<button type="button" class="ap-cascade-foot-btn" data-cmd="editroutingprofile" data-key="${esc(prof.id)}">编辑…</button>`
  +`</div>`;
  return html;
}

function _cascadeLevel2Data(st,agentId){
  const ctx=resolveModelParamsContext(agentId);
  const curP=(st.agent===agentId)?st.params:emptyModelParams();
  const models=Array.isArray(ctx.models)?ctx.models:[];
  const allModels=(curP.model&&!models.some(m=>m.id===curP.model))?[{id:curP.model,label:curP.model},...models]:models;
  const families=groupModelFamilies(allModels);
  const defaultRefModel=ctx.defaults.model||(!ctx.isProvider?ctx.localDefaultModel:'');
  const effModelId=curP.model||defaultRefModel||(families[0]?(families[0].mode==='variant'?families[0].defaultVariantId:families[0].id):'');
  return {ctx,curP,families,defaultRefModel,effModelId};
}

const _apEffortAnim={raf:0,canvas:null,dock:null,stars:[],lastTs:0,curSpeed:0,phaseClock:0};
let _apEffortLastPointerCommitAt=0;

function _stopEffortStardust(){
  if(_apEffortAnim.raf){
    cancelAnimationFrame(_apEffortAnim.raf);
    _apEffortAnim.raf=0;
  }
  _apEffortAnim.canvas=null;
  _apEffortAnim.dock=null;
  _apEffortAnim.lastTs=0;
  _apEffortAnim.curSpeed=0;
}

function _buildEffortStars(count=34){
  const hash=n=>{
    const v=Math.sin(n)*43758.5453123;
    return v-Math.floor(v);
  };
  const stars=[];
  for(let i=0;i<count;i++){
    const r1=hash(i*12.9898+78.233);
    const r2=hash(i*93.9898+67.345);
    const r3=hash(i*45.164+19.191);
    const r4=hash(i*27.135+53.719);
    const r5=hash(i*71.317+11.413);
    const kind=i%3===0?'hero':(i%3===1?'mid':'micro');
    const depth=kind==='hero'?(0.85+r4*0.40):(kind==='mid'?(0.65+r4*0.35):(0.48+r4*0.30));
    const baseR=kind==='hero'?(2.45+r3*1.55):(kind==='mid'?(1.55+r3*0.95):(1.05+r3*0.60));
    stars.push({
      x:(i+0.15+r1*0.70)/count,
      y:0.14+r2*0.72,
      r:baseR,
      kind,
      depth,
      vx:(0.00020+r4*0.00024)*depth,
      vy:(hash(i*61.7+3.1)-0.5)*0.00006*depth,
      phase:r3*Math.PI*2,
      twinkle:0.0022+r1*0.0028,
      alpha:kind==='hero'?(0.62+r4*0.38):(0.42+r4*0.48),
      rot:r5*Math.PI*0.5,
      rotSpeed:(r5>0.5?1:-1)*(0.00035+r1*0.00055),
      hue:i%4,
    });
  }
  return stars;
}

const _EFFORT_STAR_PALETTES={
  calm:{speed:0.26,twinkleMul:0.45,boost:0.78,size:0.86,streak:0,colors:['255,255,255','226,232,240','203,213,225','148,163,184']},
  low:{speed:0.55,twinkleMul:0.68,boost:0.90,size:0.92,streak:0,colors:['255,255,255','226,232,240','203,213,225','148,163,184']},
  medium:{speed:1.25,twinkleMul:1.08,boost:1.0,size:1.0,streak:0.28,colors:['255,255,255','186,230,253','125,211,252','147,197,253']},
  high:{speed:2.35,twinkleMul:1.65,boost:1.08,size:1.06,streak:0.72,colors:['255,255,255','254,240,138','253,186,116','254,205,211']},
  xhigh:{speed:3.80,twinkleMul:2.30,boost:1.15,size:1.10,streak:1.22,colors:['255,255,255','233,213,255','251,207,232','186,230,253']},
  max:{speed:5.40,twinkleMul:3.00,boost:1.22,size:1.15,streak:1.75,colors:['255,255,255','165,243,252','245,208,254','253,224,71']},
};

function _drawFourPointStar(ctx2d,cx,cy,outerR,innerRatio,angle){
  const ir=outerR*innerRatio;
  ctx2d.save();
  ctx2d.translate(cx,cy);
  if(angle)ctx2d.rotate(angle);
  ctx2d.beginPath();
  ctx2d.moveTo(0,-outerR);
  ctx2d.quadraticCurveTo(ir,-ir,outerR,0);
  ctx2d.quadraticCurveTo(ir,ir,0,outerR);
  ctx2d.quadraticCurveTo(-ir,ir,-outerR,0);
  ctx2d.quadraticCurveTo(-ir,-ir,0,-outerR);
  ctx2d.closePath();
  ctx2d.fill();
  ctx2d.restore();
}

function _drawEffortStarsFrame(canvas,dock,ts,dt){
  const ctx2d=canvas.getContext('2d');
  if(!ctx2d)return;
  const track=dock.querySelector('.ap-effort-track');
  const cssW=Math.max(120,Math.round(track?.clientWidth||canvas.clientWidth||244));
  const cssH=Math.max(24,Math.round(track?.clientHeight||canvas.clientHeight||34));
  const dpr=Math.min(window.devicePixelRatio||1,2);
  const needW=Math.round(cssW*dpr);
  const needH=Math.round(cssH*dpr);
  if(canvas.width!==needW||canvas.height!==needH){
    canvas.width=needW;
    canvas.height=needH;
  }
  ctx2d.setTransform(dpr,0,0,dpr,0,0);
  ctx2d.clearRect(0,0,cssW,cssH);

  const isUltra=dock.classList.contains('is-ultra');
  const tierKey=dock.dataset.effortTier||(isUltra?'xhigh':'calm');
  const pal=_EFFORT_STAR_PALETTES[tierKey]||_EFFORT_STAR_PALETTES.calm;
  const stepMs=Math.min(48,Math.max(0,dt));
  if(!_apEffortAnim.curSpeed||stepMs<=0){
    _apEffortAnim.curSpeed=pal.speed;
  }else{
    const blend=1-Math.exp(-stepMs/160);
    _apEffortAnim.curSpeed+=(pal.speed-_apEffortAnim.curSpeed)*blend;
  }
  const speedMul=_apEffortAnim.curSpeed;
  if(stepMs>0){
    _apEffortAnim.phaseClock+=stepMs*pal.twinkleMul;
  }
  const phaseTime=_apEffortAnim.phaseClock||ts*pal.twinkleMul;
  const stars=_apEffortAnim.stars;

  for(let i=0;i<stars.length;i++){
    const s=stars[i];
    if(stepMs>0){
      const tick=stepMs/16.67;
      s.x+=s.vx*speedMul*tick;
      s.y+=s.vy*Math.min(2.2,speedMul)*tick;
      s.rot+=s.rotSpeed*pal.twinkleMul*stepMs;
      if(s.x>1.04)s.x=-0.04;
      if(s.y<0.12)s.y=0.88;
      if(s.y>0.88)s.y=0.12;
    }
    const px=s.x*cssW;
    const py=s.y*cssH;
    const tw=0.42+0.58*(0.5+0.5*Math.sin(phaseTime*s.twinkle+s.phase));
    const a=Math.min(1,s.alpha*tw*pal.boost);
    const rgb=pal.colors[s.hue%pal.colors.length];
    const outerR=s.r*pal.size*(0.78+0.32*tw);

    // Sleek sci-fi warp light-tail at higher effort speeds
    if(pal.streak>0&&s.kind!=='micro'&&tw>0.55){
      const tailLen=Math.min(22,outerR*2.2*pal.streak*s.depth);
      if(tailLen>1.5){
        const grad=ctx2d.createLinearGradient(px,py,px-tailLen,py);
        grad.addColorStop(0,`rgba(${rgb},${(a*0.58).toFixed(3)})`);
        grad.addColorStop(1,`rgba(${rgb},0)`);
        ctx2d.strokeStyle=grad;
        ctx2d.lineWidth=s.kind==='hero'?1.05:0.7;
        ctx2d.beginPath();
        ctx2d.moveTo(px,py);
        ctx2d.lineTo(px-tailLen,py);
        ctx2d.stroke();
      }
    }

    // Soft outer optical bloom for hero 4-point stars
    if(s.kind==='hero'&&tw>0.58){
      const glowR=outerR*1.55;
      const halo=ctx2d.createRadialGradient(px,py,0,px,py,glowR);
      halo.addColorStop(0,`rgba(${rgb},${(a*0.36).toFixed(3)})`);
      halo.addColorStop(1,`rgba(${rgb},0)`);
      ctx2d.fillStyle=halo;
      ctx2d.fillRect(px-glowR,py-glowR,glowR*2,glowR*2);
    }

    // Crisp 4-point concave sci-fi star (✦)
    ctx2d.fillStyle=`rgba(${rgb},${a.toFixed(3)})`;
    const innerRatio=s.kind==='hero'?0.18:(s.kind==='mid'?0.22:0.28);
    _drawFourPointStar(ctx2d,px,py,outerR,innerRatio,s.rot);

    // Pure white pinpoint star core on bright hero/mid stars
    if(s.kind!=='micro'&&tw>0.64){
      ctx2d.fillStyle=`rgba(255,255,255,${Math.min(1,a*1.12).toFixed(3)})`;
      _drawFourPointStar(ctx2d,px,py,outerR*0.44,0.34,s.rot);
    }
  }
}

function _startEffortStardust(dock){
  const canvas=dock?.querySelector('canvas.ap-effort-stars');
  if(!canvas||!dock){
    _stopEffortStardust();
    return;
  }
  if(_apEffortAnim.canvas===canvas&&_apEffortAnim.dock===dock&&_apEffortAnim.raf){
    return;
  }
  _stopEffortStardust();
  if(!_apEffortAnim.stars.length)_apEffortAnim.stars=_buildEffortStars(34);
  _apEffortAnim.canvas=canvas;
  _apEffortAnim.dock=dock;
  const reduced=Boolean(typeof window!=='undefined'&&window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
  _drawEffortStarsFrame(canvas,dock,performance.now(),0);
  if(reduced||typeof requestAnimationFrame!=='function')return;
  _apEffortAnim.lastTs=performance.now();
  const loop=ts=>{
    if(_apEffortAnim.canvas!==canvas||!document.contains(canvas)){
      _stopEffortStardust();
      return;
    }
    const dt=ts-(_apEffortAnim.lastTs||ts);
    _apEffortAnim.lastTs=ts;
    _drawEffortStarsFrame(canvas,dock,ts,dt);
    _apEffortAnim.raf=requestAnimationFrame(loop);
  };
  _apEffortAnim.raf=requestAnimationFrame(loop);
}

function _readEffortStopsFromDock(dock){
  if(!dock)return [];
  const btns=Array.from(dock.querySelectorAll('.ap-effort-stop'));
  return btns.map((btn,i)=>({
    idx:i,
    effort:btn.dataset.effortKey||btn.dataset.cascadeL3Effort||'',
    variantId:btn.dataset.cascadeL3Variant||'',
    modelId:btn.dataset.cascadeL3Model||'',
    label:btn.dataset.effortLabel||'',
  }));
}

function _applyEffortDockVisualState(dock,idx,{ratioOverride=null}={}){
  if(!dock)return;
  const stops=_readEffortStopsFromDock(dock);
  if(!stops.length)return;
  const count=stops.length;
  const safeIdx=Math.max(0,Math.min(count-1,Number(idx)||0));
  const stop=stops[safeIdx];
  const snapRatio=count>1?(safeIdx/(count-1)):1;
  const ratio=ratioOverride!==null?Math.max(0,Math.min(1,ratioOverride)):snapRatio;
  const ultra=_isUltraEffort(stop.effort);
  const tier=_effortTierKey(stop.effort)||'calm';

  const pal=_EFFORT_STAR_PALETTES[tier]||_EFFORT_STAR_PALETTES.calm;

  dock.style.setProperty('--eff-ratio',ratio.toFixed(4));
  dock.dataset.effortIdx=String(safeIdx);
  dock.dataset.effortVal=stop.effort;
  dock.dataset.effortTier=tier;
  dock.dataset.effortSpeed=String(pal.speed);
  dock.classList.toggle('is-ultra',ultra);

  const valEl=dock.querySelector('.ap-effort-dock-val');
  if(valEl&&stop.label)valEl.textContent=stop.label;
  const icoEl=dock.querySelector('.ap-effort-dock-ico');
  if(icoEl)icoEl.innerHTML=ultra?ICONS.bolt:ICONS.spark;

  const slider=dock.querySelector('.ap-effort-slider');
  if(slider){
    slider.setAttribute('aria-valuenow',String(safeIdx));
    slider.setAttribute('aria-valuetext',stop.label||stop.effort);
  }
  const stopBtns=dock.querySelectorAll('.ap-effort-stop');
  stopBtns.forEach((b,i)=>{
    b.classList.toggle('is-active',i===safeIdx);
    b.classList.toggle('is-passed',i<safeIdx);
  });
  const lblBtns=dock.querySelectorAll('.ap-effort-lbl');
  lblBtns.forEach((b,i)=>{
    b.classList.toggle('is-active',i===safeIdx);
  });
}

function _commitEffortFromDock(dock,idx){
  const st=_apCascadeState;
  if(!dock||!st)return;
  const stops=_readEffortStopsFromDock(dock);
  if(!stops.length)return;
  const safeIdx=Math.max(0,Math.min(stops.length-1,Number(idx)||0));
  const stop=stops[safeIdx];
  const aid=dock.dataset.effortAgent||st.activeL1||st.mobileAgent||st.agent||'auto';
  const mode=dock.dataset.effortMode||'param';
  const base=(st.agent===aid)?{...st.params}:emptyModelParams();
  if(mode==='variant'&&stop.variantId){
    base.model=stop.variantId;
    base.effort='';
  }else{
    if(stop.modelId)base.model=stop.modelId;
    base.effort=stop.effort;
  }
  _applyEffortDockVisualState(dock,safeIdx);

  const shouldClose=st.scope==='profile-modal-pool-add'||st.scope==='profile-modal-thinking';
  if(shouldClose){
    _commitExecCascadeAndClose(aid,base,{keepOpen:false});
    return;
  }

  const cleanAgent=String(aid||'auto').trim().toLowerCase()||'auto';
  const cleanParams=normalizeClientModelParams(base);
  st.agent=cleanAgent;
  st.params=cleanParams;
  const wrap=st.trigger?.closest('.select-pill.is-exec-cascade');
  if(wrap){
    wrap.dataset.cascadeAgent=cleanAgent;
    wrap.dataset.cascadeParams=JSON.stringify(compactClientModelParams(cleanParams));
  }

  const pop=document.getElementById('apPopover');
  if(pop){
    for(const l1 of pop.querySelectorAll('.ap-cascade-l1-opt')){
      const isSel=l1.dataset.value===cleanAgent;
      l1.classList.toggle('is-selected',isSel);
      l1.setAttribute('aria-checked',String(isSel));
      l1.closest('.ap-cascade-row-wrap')?.classList.toggle('is-selected',isSel);
    }
    const targetFam=dock.dataset.effortFam||'';
    for(const l2 of pop.querySelectorAll('.ap-cascade-l2-opt')){
      if(l2.dataset.cascadeL2Agent!==cleanAgent)continue;
      const isSel=Boolean(targetFam&&l2.dataset.cascadeFam===targetFam);
      l2.classList.toggle('is-selected',isSel);
      l2.setAttribute('aria-checked',String(isSel));
      l2.classList.remove('is-preview-focus');
      l2.closest('.ap-cascade-row-wrap')?.classList.toggle('is-selected',isSel);
    }
    const rstBtn=pop.querySelector('[data-cascade-l2-reset]');
    if(rstBtn&&rstBtn.dataset.cascadeL2Reset===cleanAgent){
      const hasCustom=Boolean(cleanParams.model||cleanParams.effort||cleanParams.speed||cleanParams.context_window);
      rstBtn.classList.toggle('is-hidden',!hasCustom);
    }
  }

  if(typeof commitExecCascadeSelection==='function'){
    commitExecCascadeSelection({
      scope:st.scope,
      taskId:st.taskId,
      threadId:st.threadId,
      routingSlot:st.routingSlot||'',
      agent:cleanAgent,
      modelParams:cleanParams,
      triggerEl:st.trigger,
      keepOpen:true,
    });
  }
}

function _mountEffortDock(pop,{instant=false}={}){
  if(!pop){_stopEffortStardust();return;}
  const dock=pop.querySelector('.ap-effort-dock');
  if(!dock){_stopEffortStardust();return;}
  const initIdx=Number(dock.dataset.effortIdx||0);
  if(instant){
    dock.classList.add('is-instant');
    _applyEffortDockVisualState(dock,initIdx);
    void dock.offsetWidth;
    dock.classList.remove('is-instant');
  }else{
    _applyEffortDockVisualState(dock,initIdx);
  }
  _startEffortStardust(dock);

  const slider=dock.querySelector('.ap-effort-slider');
  if(!slider||slider.dataset.effortBound==='1')return;
  slider.dataset.effortBound='1';

  let activePtrId=null;
  let lastDragIdx=initIdx;
  let moved=false;
  let startX=0;

  const ratioFromClientX=clientX=>{
    const track=dock.querySelector('.ap-effort-track');
    if(!track)return 0;
    const rect=track.getBoundingClientRect();
    const capR=(rect.height||34)/2;
    const span=Math.max(1,rect.width-capR*2);
    return Math.max(0,Math.min(1,(clientX-(rect.left+capR))/span));
  };

  slider.addEventListener('pointerdown',e=>{
    if(e.button!==0&&e.pointerType==='mouse')return;
    const stops=_readEffortStopsFromDock(dock);
    if(stops.length<=1)return;
    e.preventDefault();
    e.stopPropagation();
    activePtrId=e.pointerId;
    moved=false;
    startX=e.clientX;
    try{slider.setPointerCapture(e.pointerId);}catch(_){}
    dock.classList.add('is-dragging');
    const hitStop=e.target.closest?.('.ap-effort-stop');
    if(hitStop&&hitStop.dataset.effortStopIdx!==undefined){
      lastDragIdx=Number(hitStop.dataset.effortStopIdx)||0;
      _applyEffortDockVisualState(dock,lastDragIdx);
    }else{
      const r=ratioFromClientX(e.clientX);
      lastDragIdx=Math.round(r*(stops.length-1));
      _applyEffortDockVisualState(dock,lastDragIdx,{ratioOverride:r});
    }
  });

  slider.addEventListener('pointermove',e=>{
    if(activePtrId===null||e.pointerId!==activePtrId)return;
    const stops=_readEffortStopsFromDock(dock);
    if(stops.length<=1)return;
    if(Math.abs(e.clientX-startX)>3)moved=true;
    const r=ratioFromClientX(e.clientX);
    const nextIdx=Math.round(r*(stops.length-1));
    lastDragIdx=nextIdx;
    _applyEffortDockVisualState(dock,nextIdx,{ratioOverride:r});
  });

  const finishDrag=e=>{
    if(activePtrId===null||e.pointerId!==activePtrId)return;
    const pid=activePtrId;
    activePtrId=null;
    try{slider.releasePointerCapture(pid);}catch(_){}
    dock.classList.remove('is-dragging');
    const stops=_readEffortStopsFromDock(dock);
    if(stops.length<=1)return;
    if(moved){
      const r=ratioFromClientX(e.clientX);
      lastDragIdx=Math.round(r*(stops.length-1));
    }
    _apEffortLastPointerCommitAt=performance.now();
    _commitEffortFromDock(dock,lastDragIdx);
  };
  slider.addEventListener('pointerup',finishDrag);
  slider.addEventListener('pointercancel',finishDrag);
}

function _cascadeHasAutoSubpanel(agentId,{catalogScope='',allowOfflineCli=false}={}){
  const aid=String(agentId||'').trim().toLowerCase();
  if(!aid||aid==='auto'||aid==='none'||aid==='chat'||aid==='local')return '';
  if(catalogScope==='wf-main'||catalogScope==='wf-ob'){
    if(['codex','claude','antigravity','gemini'].includes(aid))return aid;
    if(aid.startsWith('model:'))return `model:${aid.slice(6).split(':')[0]}`;
    return '';
  }
  if(aid.startsWith('route:')){
    const profiles=Array.isArray(data?.providers?.routing?.profiles)?data.providers.routing.profiles:[];
    return profiles.some(p=>p&&`route:${p.id}`===aid)?aid:'';
  }
  if(aid.startsWith('model:')){
    const provItems=Array.isArray(data?.providers?.items)?data.providers.items:[];
    return provItems.some(p=>p&&p.ready&&p.agent_id===aid)?aid:'';
  }
  if(aid.startsWith('cli:')){
    const ca=(Array.isArray(data?.providers?.custom_agents)?data.providers.custom_agents:[]).find(x=>x&&x.id===aid&&x.enabled);
    if(!ca)return '';
    const bad=!ca.installed||['auth_required','config_error','error','missing'].includes(ca.health_status||'untested');
    if(bad&&!allowOfflineCli)return '';
    const ctx=resolveModelParamsContext(aid);
    const hasSub=Boolean(ctx.capabilities?.model||ctx.capabilities?.efforts?.length||ctx.capabilities?.speeds?.length||ctx.capabilities?.context_windows?.length||ctx.models?.length||getAgentQuota(aid)?.supported);
    return hasSub?aid:'';
  }
  const avail=typeof engineAvailability==='function'?engineAvailability():{};
  const ok=Boolean(avail[aid]);
  const cliObj=(Array.isArray(data?.providers?.cli_agents)?data.providers.cli_agents:[]).find(c=>c&&c.id===aid);
  const hs=cliObj?.health_status||(ok?'untested':'missing');
  const cliBad=ok&&['auth_required','config_error','error','missing'].includes(hs);
  const clickable=(ok&&!cliBad)||allowOfflineCli;
  if(!clickable)return '';
  const ctx=resolveModelParamsContext(aid);
  return (['antigravity','codex','claude','gemini'].includes(aid)||ctx.models.length>0)?aid:'';
}

function _cascadeFusedEffortState(st,agentId,ctx,curP,families,activeFamily,effModelId){
  const isSelAgent=st.agent===agentId;
  const baseEfforts=Array.isArray(ctx.capabilities?.efforts)?ctx.capabilities.efforts:[];
  const ctxWins=Array.isArray(ctx.capabilities?.context_windows)?ctx.capabilities.context_windows:[];
  const hasFast=Array.isArray(ctx.capabilities?.speeds)&&ctx.capabilities.speeds.includes('fast');
  const isVariant=Boolean(activeFamily&&activeFamily.mode==='variant');
  let effortStops=[];
  let activeEffort='';
  if(isVariant&&activeFamily.variants.length){
    effortStops=activeFamily.variants.map(v=>({
      effort:v.effort,
      variantId:v.id,
      modelId:v.id,
      label:EFFORT_META[v.effort]?.short||v.effort,
      hint:EFFORT_META[v.effort]?.hint||'',
    }));
    const mv=activeFamily.variants.find(v=>v.id===effModelId);
    activeEffort=mv?mv.effort:(activeFamily.defaultEffort||effortStops[0].effort);
  }else{
    const rawEffs=(activeFamily?.efforts?.length?activeFamily.efforts:baseEfforts).filter(e=>Boolean(EFFORT_META[e]));
    const targetMid=activeFamily?activeFamily.id:'';
    effortStops=rawEffs.map(e=>({
      effort:e,
      variantId:'',
      modelId:targetMid,
      label:EFFORT_META[e]?.short||e,
      hint:EFFORT_META[e]?.hint||'',
    }));
    if(effortStops.length){
      const fallbackEff=ctx.defaults.effort||activeFamily?.defaultEffort||(rawEffs.includes('medium')?'medium':rawEffs[0]);
      const rawCur=(isSelAgent&&curP.effort)?curP.effort:fallbackEff;
      activeEffort=rawEffs.includes(rawCur)?rawCur:fallbackEff;
    }
  }
  const activeIdx=Math.max(0,effortStops.findIndex(s=>s.effort===activeEffort));
  const effSpeed=(isSelAgent&&curP.speed)?curP.speed:(ctx.defaults.speed||'standard');
  const isFast=effSpeed==='fast';
  const curCtx=isSelAgent?(curP.context_window||''):'';
  const targetMid=activeFamily?(isVariant?(isSelAgent&&curP.model?curP.model:activeFamily.defaultVariantId):activeFamily.id):'';
  const hasCustomOverride=isSelAgent&&Boolean(curP.model||curP.effort||curP.speed||curP.context_window||curP.agent_core);
  return {
    isSelAgent,
    isVariant,
    effortStops,
    activeEffort,
    activeIdx,
    isUltra:_isUltraEffort(activeEffort),
    ctxWins,
    hasFast,
    isFast,
    curCtx,
    targetMid,
    hasCustomOverride,
  };
}

function _cascadeEffortDockHtml(agentId,activeFamily,fused){
  if(!fused||!fused.effortStops||!fused.effortStops.length)return '';
  const activeStop=fused.effortStops[fused.activeIdx]||fused.effortStops[0];
  const stopCount=fused.effortStops.length;
  const tier=_effortTierKey(fused.activeEffort)||'calm';
  const pal=_EFFORT_STAR_PALETTES[tier]||_EFFORT_STAR_PALETTES.calm;
  return `<div class="ap-effort-dock${fused.isUltra?' is-ultra':''}"`
    +` data-effort-agent="${esc(agentId)}"`
    +` data-effort-fam="${esc(activeFamily?activeFamily.key:'')}"`
    +` data-effort-mode="${fused.isVariant?'variant':'param'}"`
    +` data-effort-count="${stopCount}"`
    +` data-effort-idx="${fused.activeIdx}"`
    +` data-effort-val="${esc(fused.activeEffort)}"`
    +` data-effort-tier="${esc(tier)}"`
    +` data-effort-speed="${esc(String(pal.speed))}">`
    +`<div class="ap-effort-dock-head">`
      +`<span class="ap-effort-dock-title"><span class="ap-effort-dock-ico" aria-hidden="true">${fused.isUltra?ICONS.bolt:ICONS.spark}</span><span>思考深度</span></span>`
      +`<span class="ap-effort-dock-val">${esc(activeStop.label)}</span>`
    +`</div>`
    +`<div class="ap-effort-slider${stopCount<=1?' is-single':''}" role="slider" tabindex="0" aria-label="思考深度" aria-valuemin="0" aria-valuemax="${Math.max(0,stopCount-1)}" aria-valuenow="${fused.activeIdx}" aria-valuetext="${esc(activeStop.label)}">`
      +`<div class="ap-effort-track">`
        +`<div class="ap-effort-fill">`
          +`<div class="ap-effort-aurora" aria-hidden="true"></div>`
          +`<canvas class="ap-effort-stars" aria-hidden="true"></canvas>`
        +`</div>`
        +`<div class="ap-effort-stops">`
          +fused.effortStops.map((s,i)=>{
            const attrs=fused.isVariant
              ?`data-cascade-l3-variant="${esc(s.variantId)}"`
              :`data-cascade-l3-model="${esc(s.modelId)}" data-cascade-l3-effort="${esc(s.effort)}"`;
            return `<button type="button" class="ap-effort-stop${i===fused.activeIdx?' is-active':''}${i<fused.activeIdx?' is-passed':''}" data-effort-stop-idx="${i}" data-effort-key="${esc(s.effort)}" data-effort-label="${esc(s.label)}" data-cascade-l3-agent="${esc(agentId)}" ${attrs} aria-label="思考深度：${esc(s.label)}"><span class="ap-effort-dot" aria-hidden="true"></span></button>`;
          }).join('')
        +`</div>`
        +`<div class="ap-effort-thumb" aria-hidden="true"><span class="ap-effort-thumb-core"></span></div>`
      +`</div>`
    +`</div>`
    +`<div class="ap-effort-labels">`
      +fused.effortStops.map((s,i)=>{
        const attrs=fused.isVariant
          ?`data-cascade-l3-variant="${esc(s.variantId)}"`
          :`data-cascade-l3-model="${esc(s.modelId)}" data-cascade-l3-effort="${esc(s.effort)}"`;
        return `<button type="button" class="ap-effort-lbl${i===fused.activeIdx?' is-active':''}" data-effort-stop-idx="${i}" data-cascade-l3-agent="${esc(agentId)}" ${attrs}>${esc(s.label)}</button>`;
      }).join('')
    +`</div>`
  +`</div>`;
}

function _cascadeResolveEffortSpecForAgent(st,agentId){
  const aid=String(agentId||'').trim().toLowerCase();
  if(!aid||aid==='auto'||aid==='none'||aid==='chat'||aid==='local'||aid.startsWith('route:'))return null;
  const {ctx,curP,families,effModelId}=_cascadeLevel2Data(st,aid);
  const selectedMatch=effModelId?findFamilyForModelId(families,effModelId):null;
  const activeFamily=selectedMatch?selectedMatch.family:(families[0]||null);
  const fused=_cascadeFusedEffortState(st,aid,ctx,curP,families,activeFamily,effModelId);
  if(!fused.effortStops.length)return null;
  const stopSig=fused.effortStops.map(s=>`${s.effort}:${s.variantId||s.modelId}`).join(',');
  return {
    agentId:aid,
    activeFamily,
    fused,
    sig:`${aid}|${activeFamily?activeFamily.key:''}|${fused.isVariant?'v':'p'}|${stopSig}`,
    html:_cascadeEffortDockHtml(aid,activeFamily,fused),
  };
}

function _resolveL1EffortSpec(st){
  if(!st)return null;
  const primary=_cascadeResolveEffortSpecForAgent(st,st.agent);
  if(primary)return primary;
  if(!st.isMobile&&st.activeL1){
    return _cascadeResolveEffortSpecForAgent(st,st.activeL1);
  }
  return null;
}

function _cascadeLevel2Html(st,agentId,{mobile=false}={}){
  if(String(agentId||'').startsWith('route:')){
    return _cascadePipelinePreviewHtml(st,agentId.slice(6),{mobile});
  }
  const {ctx,curP,families,defaultRefModel,effModelId}=_cascadeLevel2Data(st,agentId);
  const isSelAgent=st.agent===agentId;
  const selectedMatch=effModelId?findFamilyForModelId(families,effModelId):null;
  const activeFamily=selectedMatch?selectedMatch.family:(families[0]||null);
  const isRefreshing=!ctx.isProvider&&_apMparamsRefreshing.has(ctx.targetAgent);
  const fused=_cascadeFusedEffortState(st,agentId,ctx,curP,families,activeFamily,effModelId);
  const agentQuota=getAgentQuota(agentId);

  if(!families.length&&!fused.effortStops.length&&!fused.ctxWins.length&&!fused.hasFast&&!isRefreshing&&agentQuota){
    return _cascadeQuotaDetailHtml(agentId,{mobile});
  }

  const headActionsHtml=`<span class="ap-cascade-head-actions">`
    +`<button type="button" class="icon-btn-xs ap-mp-reset${fused.hasCustomOverride?'':' is-hidden'}" data-cascade-l2-reset="${esc(agentId)}" title="恢复默认模型与深度" aria-label="${viewUiText('恢复')} ${esc(ctx.targetLabel)} 默认设置">${ICONS.restore}</button>`
    +((!ctx.isProvider&&ctx.supportsModelRefresh)?`<button type="button" class="icon-btn-xs ap-mp-refresh ${isRefreshing?'is-spinning':''}" data-cmd="mparamrefresh" data-key="${esc(ctx.targetAgent)}" title="重新识别模型" aria-label="${viewUiText('刷新')} ${esc(ctx.targetLabel)} 模型列表" ${isRefreshing?'disabled':''}>${isRefreshing?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}</button>`:'')
  +`</span>`;

  let html='';
  if(mobile){
    html+=`<div class="ap-cascade-head is-drill is-fused-head">`
      +`<button type="button" class="ap-cascade-back" data-cascade-back="1">${ICONS.back}<span>${viewUiText('返回')}</span></button>`
      +`<span class="ap-cascade-head-brand">${apLeadHtml('','',agentId)}<strong class="truncate">${esc(ctx.targetLabel)}</strong></span>`
      +headActionsHtml
    +`</div>`;
  }else{
    html+=`<div class="ap-cascade-head is-fused-head">`
      +`<span class="ap-cascade-head-brand">${apLeadHtml('','',agentId)}<strong class="truncate">${esc(ctx.targetLabel)}</strong></span>`
      +headActionsHtml
    +`</div>`;
  }

  html+=`<div class="ap-cascade-list is-fused-models" role="menu">`;
  const target=composerDefaultTarget(st);
  const defaultFamily=target?.rule?.agent===agentId
    ?findFamilyForModelId(families,target.rule.params?.model||defaultRefModel)?.family:null;
  for(const fam of families){
    const isActFam=Boolean(activeFamily&&activeFamily.key===fam.key);
    const sel=Boolean(isSelAgent&&isActFam);
    const previewFocus=Boolean(!isSelAgent&&isActFam);
    const cmdArg=fam.mode==='variant'?`family:${fam.key}`:`model:${fam.id}`;
    html+=`<div class="ap-cascade-row-wrap${sel?' is-selected':''}">`
      +`<button type="button" class="ap-popover-opt ap-cascade-l2-opt${sel?' is-selected':''}${previewFocus?' is-preview-focus':''}" role="menuitemradio" aria-checked="${sel}" data-cascade-l2-agent="${esc(agentId)}" data-cascade-l2-pick="${esc(cmdArg)}" data-cascade-fam="${esc(fam.key)}">`
        +`<span class="ap-opt-main"><span class="ap-opt-top"><span class="ap-opt-title truncate">${esc(fam.label)}</span></span></span>`
      +`</button>`
      +(target?composerDefaultStar(target.name,agentId,cmdArg,fam.label,fam===defaultFamily):'')
    +`</div>`;
  }
  if(!families.length){
    const emptyMsg=isRefreshing
      ?'正在从本地 CLI 识别模型…'
      :((fused.effortStops.length||fused.ctxWins.length||fused.hasFast)?`使用 ${ctx.targetLabel} 默认模型`:'暂未识别到可用模型列表');
    html+=`<div class="ap-mp-empty${(fused.effortStops.length||fused.ctxWins.length||fused.hasFast)?' is-compact':''}">${esc(emptyMsg)}</div>`;
  }
  html+=`</div>`;

  const includeEffortInL2=Boolean(mobile&&fused.effortStops.length);
  const showCoreToggle=Boolean(ctx.isProvider);
  const isAgentCoreOn=showCoreToggle?resolveModelAgentCoreEnabled(agentId,isSelAgent?curP:null):false;
  const hasRuntimeControls=Boolean(fused.ctxWins.length||fused.hasFast||showCoreToggle);
  const hasBottomControls=includeEffortInL2||hasRuntimeControls;
  const showUsageFoot=!st.catalogScope&&!String(st.scope||'').startsWith('profile-modal-')&&!String(st.scope||'').startsWith('routing-');

  if(hasBottomControls){
    html+=`<div class="ap-cascade-fused-dock${includeEffortInL2?'':' is-runtime-only'}">`;
    if(includeEffortInL2){
      html+=_cascadeEffortDockHtml(agentId,activeFamily,fused);
    }

    if(hasRuntimeControls){
      html+=`<div class="ap-cascade-runtime-bar${includeEffortInL2?'':' is-standalone'}">`;
      if(fused.ctxWins.length){
        html+=`<div class="ap-cascade-runtime-row">`
          +`<span class="ap-cascade-runtime-lbl">上下文</span>`
          +`<div class="ap-mp-pills is-compact">`
            +`<button type="button" class="ap-mp-pill${!fused.curCtx?' is-active':''}" data-cascade-l3-agent="${esc(agentId)}" data-cascade-l3-model="${esc(fused.targetMid)}" data-cascade-l3-ctx="">${viewUiText('自动')}</button>`
            +fused.ctxWins.map(w=>`<button type="button" class="ap-mp-pill${fused.curCtx===w?' is-active':''}" data-cascade-l3-agent="${esc(agentId)}" data-cascade-l3-model="${esc(fused.targetMid)}" data-cascade-l3-ctx="${esc(w)}">${esc(formatCtxLabel(w))}</button>`).join('')
            +(fused.curCtx&&!fused.ctxWins.includes(fused.curCtx)?`<button type="button" class="ap-mp-pill is-active" data-cascade-l3-agent="${esc(agentId)}" data-cascade-l3-model="${esc(fused.targetMid)}" data-cascade-l3-ctx="${esc(fused.curCtx)}">${esc(formatCtxLabel(fused.curCtx))}</button>`:'')
          +`</div>`
        +`</div>`;
      }
      if(fused.hasFast){
        html+=`<button type="button" role="switch" aria-checked="${fused.isFast}" class="ap-mp-speed-btn is-compact${fused.isFast?' is-fast':''}" data-cascade-l3-agent="${esc(agentId)}" data-cascade-l3-model="${esc(fused.targetMid)}" data-cascade-l3-speed="${fused.isFast?'standard':'fast'}">`
          +`<span class="ap-mp-speed-lead">${ICONS.bolt}<span><strong>1.5× 加速</strong></span></span>`
          +`<span class="ap-switch${fused.isFast?' is-on':''}" aria-hidden="true"><span class="ap-switch-thumb"></span></span>`
        +`</button>`;
      }
      if(showCoreToggle){
        html+=`<button type="button" role="switch" aria-checked="${isAgentCoreOn}" class="ap-mp-speed-btn ap-mp-core-btn is-compact${isAgentCoreOn?' is-on':''}" data-cascade-l3-agent="${esc(agentId)}" data-cascade-l3-model="${esc(fused.targetMid)}" data-cascade-l3-agent-core="${isAgentCoreOn?'off':'on'}" title="开启后允许调用本地文件、命令、MCP 与多步调度；关闭则仅走纯模型直连对话">`
          +`<span class="ap-mp-speed-lead">${ICONS.spark}<span><strong>Agent Core ${viewUiText('调度')}</strong></span></span>`
          +`<span class="ap-switch${isAgentCoreOn?' is-on':''}" aria-hidden="true"><span class="ap-switch-thumb"></span></span>`
        +`</button>`;
      }
      html+=`</div>`;
    }
    html+=`</div>`;
  }

  if(showUsageFoot){
    const qPill=renderQuotaPillHtml(agentId,effModelId,true);
    const drillQuota=Boolean(mobile&&agentQuota);
    html+=`<div class="ap-cascade-fused-foot">`
      +`<button type="button" class="ap-cascade-usage-btn" ${drillQuota?'data-cascade-drill-l2="__quota__"':'data-cmd="openusage"'}>`
        +`<span class="ap-cascade-usage-lead">${ICONS.barChart}<span>查看额度</span></span>`
        +`<span class="ap-cascade-usage-right">${qPill}<span class="ap-cascade-usage-chev" aria-hidden="true">${ICONS.chevronRight}</span></span>`
      +`</button>`
    +`</div>`;
  }
  return html;
}

function _cascadeLevel3Html(st,agentId,famKey,{mobile=false}={}){
  if(famKey==='__quota__'){
    return _cascadeQuotaDetailHtml(agentId,{mobile});
  }
  return '';
}

let _apCascadeHoverTimer=0;
let _apCascadeHoverPending=null;
const _apCascadePtr={x:0,y:0,px:0,py:0,has:false};

function _clearCascadeHoverTimer(){
  if(_apCascadeHoverTimer){
    clearTimeout(_apCascadeHoverTimer);
    _apCascadeHoverTimer=0;
  }
  _apCascadeHoverPending=null;
}

function _pointInTriangle(px,py,ax,ay,bx,by,cx,cy){
  const sign=(p1x,p1y,p2x,p2y,p3x,p3y)=>(p1x-p3x)*(p2y-p3y)-(p2x-p3x)*(p1y-p3y);
  const d1=sign(px,py,ax,ay,bx,by);
  const d2=sign(px,py,bx,by,cx,cy);
  const d3=sign(px,py,cx,cy,ax,ay);
  const hasNeg=(d1<0)||(d2<0)||(d3<0);
  const hasPos=(d1>0)||(d2>0)||(d3>0);
  return !(hasNeg&&hasPos);
}

function _isAimingAtCascadeL2(pop,prevX,prevY,curX,curY){
  const p2=pop?.querySelector('.ap-cascade-panel.is-level-2');
  if(!p2)return false;
  const r2=p2.getBoundingClientRect();
  if(!r2.width||!r2.height)return false;
  const padY=28;
  const movingRight=r2.left>=prevX-4&&curX>prevX+0.5;
  const movingLeft=r2.right<=prevX+4&&curX<prevX-0.5;
  if(!movingRight&&!movingLeft)return false;
  const edgeX=movingRight?r2.left:r2.right;
  return _pointInTriangle(curX,curY,prevX,prevY,edgeX,r2.top-padY,edgeX,r2.bottom+padY);
}

function _positionExecCascadePanels(){
  const pop=document.getElementById('apPopover');
  const st=_apCascadeState;
  if(!pop||!st||!st.trigger)return;
  if(st.isMobile){
    const mobAnchor=(st.trigger&&st.trigger.offsetWidth>4&&st.trigger.offsetHeight>4)
      ?st.trigger
      :(document.querySelector('#agentForm .bot-pill-plus-btn')||st.trigger);
    const maxHeight=st.mobileLevel===2&&pop.querySelector('.ap-model-star')?560:340;
    positionApPopover(pop,mobAnchor,pop.dataset.align||'left',true,maxHeight);
    return;
  }
  const {w:vw,h:vh}=zoomedViewport();
  const margin=12,gap=8;
  const p1=pop.querySelector('.ap-cascade-panel.is-level-1');
  if(!p1)return;
  const tr=zoomedRect(st.trigger);
  const r1=zoomedRect(p1);
  const w1=Math.min(r1.width||260,vw-margin*2);
  let l1=(pop.dataset.align==='right')?(tr.right-w1):tr.left;
  l1=Math.max(margin,Math.min(l1,vw-w1-margin));
  const spaceAbove=tr.top-margin-8;
  const spaceBelow=vh-tr.bottom-margin-8;
  const h1=p1.scrollHeight||r1.height||320;
  const openUp=spaceAbove>=Math.min(h1,280)||spaceAbove>=spaceBelow;
  p1.classList.toggle('open-up',openUp);
  p1.classList.toggle('open-down',!openUp);
  p1.style.left=Math.round(l1)+'px';
  p1.style.right='auto';
  if(openUp){
    p1.style.top='auto';
    p1.style.bottom=Math.round(vh-tr.top+8)+'px';
    p1.style.maxHeight=Math.min(620,Math.max(220,Math.floor(spaceAbove)))+'px';
  }else{
    p1.style.bottom='auto';
    p1.style.top=Math.round(tr.bottom+8)+'px';
    p1.style.maxHeight=Math.min(620,Math.max(220,Math.floor(spaceBelow)))+'px';
  }

  const p2=pop.querySelector('.ap-cascade-panel.is-level-2');
  if(p2&&st.activeL1){
    const rect1=zoomedRect(p1);
    const naturalH1=p1.offsetHeight||rect1.height||320;
    const naturalW1=p1.offsetWidth||rect1.width||260;
    const naturalW2=p2.offsetWidth||zoomedRect(p2).width||300;
    const w2=Math.min(naturalW2,vw-margin*2);
    const availH2=openUp?spaceAbove:spaceBelow;
    const maxH2=Math.min(420,Math.round(naturalH1),Math.max(220,Math.floor(availH2)));
    p2.style.height='';
    p2.style.maxHeight=maxH2+'px';
    const naturalH2=Math.min(maxH2,p2.offsetHeight||zoomedRect(p2).height||220);
    const p1Right=l1+Math.min(naturalW1,vw-margin*2);
    let l2Left=0;
    if(p1Right+gap+w2<=vw-margin){
      l2Left=p1Right+gap;
    }else if(l1-gap-w2>=margin){
      l2Left=l1-gap-w2;
    }else{
      l2Left=Math.max(margin,vw-w2-margin);
    }
    const trueBottom1=openUp?Math.round(tr.top-8):Math.round(tr.bottom+8+naturalH1);
    const trueTop1=openUp?(trueBottom1-Math.round(naturalH1)):Math.round(tr.bottom+8);
    let l2Top=trueTop1;
    let activeRow=null;
    for(const row of p1.querySelectorAll('.ap-cascade-row-wrap[data-cascade-hover-l1]')){
      if(row.dataset.cascadeHoverL1===st.activeL1){activeRow=row;break;}
    }
    if(activeRow){
      const ar=zoomedRect(activeRow);
      if(ar.bottom>l2Top+naturalH2){
        l2Top=Math.min(trueBottom1-naturalH2,Math.max(trueTop1,Math.round(ar.bottom-naturalH2)));
      }
    }
    l2Top=Math.max(margin,Math.min(l2Top,vh-naturalH2-margin));
    p2.style.left=Math.round(l2Left)+'px';
    p2.style.right='auto';
    p2.style.top=Math.round(l2Top)+'px';
    p2.style.bottom='auto';
    p2.classList.toggle('open-up',openUp);
    p2.classList.toggle('open-down',!openUp);
  }
}

function _syncL1EffortDockDom(container,spec){
  const existing=container.querySelector('.ap-cascade-fused-dock.is-l1-dock');
  if(!spec){
    if(existing)existing.remove();
    container.classList.remove('has-effort-dock');
    return false;
  }
  container.classList.add('has-effort-dock');
  if(existing&&existing.dataset.l1EffortSig===spec.sig){
    const dock=existing.querySelector('.ap-effort-dock');
    if(dock){
      _applyEffortDockVisualState(dock,spec.fused.activeIdx);
      return false;
    }
  }
  if(existing)existing.remove();
  const wrap=document.createElement('div');
  wrap.className='ap-cascade-fused-dock is-l1-dock';
  wrap.dataset.l1EffortSig=spec.sig;
  wrap.innerHTML=spec.html;
  container.appendChild(wrap);
  return true;
}

function composerDefaultTarget(st){
  if(st.scope==='bot'&&st.threadId&&!st.threadId.startsWith('matter:')){
    const member=_getActiveBotMember();
    const memberId=member?.id||'master';
    return {memberId,name:(member?.name||'Vixi')+' 执行默认',rule:botState.workspace?.config?.quick_models?.[memberId]};
  }
  if(['followup','session-active'].includes(st.scope)){
    const line=data?.lines?.find(item=>item.id===st.lineId);
    if(line)return {name:line.name+" " + viewUiText('项目')+(st.scene==='review'?'验收':viewUiText('执行')),rule:data?.project_model_rules?.[line.id]?.[st.scene]};
  }
  return null;
}

let composerDefaultSaving=false;

function composerDefaultStar(scope,agent,pick,label,active){
  const hint=active?`取消「${scope}」的默认模型 ${label}`:`将 ${label} 设为「${scope}」的默认模型`;
  return `<button type="button" class="ap-model-star" data-model-default="${esc(pick)}" data-cascade-l2-agent="${esc(agent)}" aria-pressed="${active}" aria-label="${esc(hint)}"${composerDefaultSaving?' disabled':''}>`
    +`<span aria-hidden="true">${active?'★':'☆'}</span><span class="ap-model-star-label">${active?viewUiText('默认'):'设为默认'}</span></button>`;
}

function composerRuleActions(st){
  const target=composerDefaultTarget(st);
  const botSelection=st.scope==='bot'?resolveBotComposerExec(st.threadId):null;
  let html='';
  // A retired model may have no row where the user can clear its saved rule.
  if(target?.rule){
    const {agent,params}=target.rule;
    const {families,ctx}=_cascadeLevel2Data(st,agent);
    if(!_cascadeHasAutoSubpanel(agent)||!findFamilyForModelId(families,params?.model||ctx.defaults.model||ctx.localDefaultModel)){
      html+=`<button type="button" class="ap-cascade-foot-btn" data-composer-rule="clear"><span>${viewUiText('清除')}「${esc(target.name)}」的模型规则</span></button>`;
    }
  }
  if(botSelection?.turn)html+=`<button type="button" class="ap-cascade-foot-btn" data-cascade-bot-default="reset">恢复当前对话的原有配置</button>`;
  return html?`<div class="ap-popover-sep" role="separator"></div><div class="ap-cascade-line-foot">${html}</div>`:'';
}

function _renderExecCascadeDom(forceFull=false){
  const pop=document.getElementById('apPopover');
  const st=_apCascadeState;
  if(!pop||!st)return;
  if(st.isMobile){
    pop.classList.add('is-mobile-drill');
    let inner='';
    if(st.mobileLevel===3&&st.mobileAgent&&st.mobileFamKey==='__quota__'){
      inner=_cascadeQuotaDetailHtml(st.mobileAgent,{mobile:true});
    }else if(st.mobileLevel===2&&st.mobileAgent){
      inner=_cascadeLevel2Html(st,st.mobileAgent,{mobile:true});
    }else{
      const headHtml=st.workflowPicker?`<div class="ap-cascade-head"><strong>${esc(st.title||'选择执行引擎')}</strong></div>`:'';
      const l1Eff=_resolveL1EffortSpec(st);
      const l1DockHtml=l1Eff?`<div class="ap-cascade-fused-dock is-l1-dock" data-l1-effort-sig="${esc(l1Eff.sig)}">${l1Eff.html}</div>`:'';
      inner=`${headHtml}<div class="ap-cascade-list" role="menu">${_cascadeLevel1Html(st)}</div>${l1DockHtml}`;
    }
    pop.innerHTML=`<div class="ap-cascade-panel is-mobile-panel">${inner}</div>`;
    _positionExecCascadePanels();
    _mountEffortDock(pop,{instant:true});
    return;
  }
  pop.classList.remove('is-mobile-drill');
  let p1=pop.querySelector('.ap-cascade-panel.is-level-1');
  const l1Spec=_resolveL1EffortSpec(st);
  let effortDockMountedFresh=false;
  if(!p1){
    p1=document.createElement('div');
    p1.className='ap-cascade-panel is-level-1 is-entering';
    p1.addEventListener('animationend',()=>p1.classList.remove('is-entering'),{once:true});
    const headHtml=st.workflowPicker?`<div class="ap-cascade-head"><strong>${esc(st.title||'选择执行引擎')}</strong></div>`:'';
    p1.innerHTML=`${headHtml}<div class="ap-cascade-list" role="menu">${_cascadeLevel1Html(st)}</div>`;
    effortDockMountedFresh=_syncL1EffortDockDom(p1,l1Spec);
    pop.appendChild(p1);
  }else if(forceFull){
    const l1List=p1.querySelector('.ap-cascade-list');
    const prevS1=l1List?.scrollTop||0;
    if(l1List){
      l1List.innerHTML=_cascadeLevel1Html(st);
      if(prevS1)l1List.scrollTop=prevS1;
    }
    effortDockMountedFresh=_syncL1EffortDockDom(p1,l1Spec);
  }else{
    for(const row of p1.querySelectorAll('.ap-cascade-row-wrap[data-cascade-hover-l1]')){
      row.classList.toggle('is-expanded',row.dataset.cascadeHoverL1===st.activeL1);
    }
    effortDockMountedFresh=_syncL1EffortDockDom(p1,l1Spec);
  }

  let p2=pop.querySelector('.ap-cascade-panel.is-level-2');
  const l2Html=st.activeL1?_cascadeLevel2Html(st,st.activeL1,{mobile:false}):'';
  if(l2Html){
    const prevAgent=p2?.dataset.agent||'';
    const prevS2=(prevAgent===st.activeL1)?(p2?.querySelector('.ap-cascade-list')?.scrollTop||0):0;
    if(!p2||forceFull||prevAgent!==st.activeL1){
      if(!p2){
        p2=document.createElement('div');
        p2.className='ap-cascade-panel is-level-2 is-entering';
        p2.addEventListener('animationend',()=>p2.classList.remove('is-entering'),{once:true});
        pop.appendChild(p2);
      }
      const isPipe=String(st.activeL1||'').startsWith('route:');
      p2.classList.toggle('is-pipeline-preview',isPipe);
      p2.classList.toggle('is-fused-panel',!isPipe);
      p2.dataset.agent=st.activeL1;
      p2.innerHTML=l2Html;
      const l2List=p2.querySelector('.ap-cascade-list');
      if(l2List&&prevS2)l2List.scrollTop=prevS2;
    }
  }else if(p2){
    p2.remove();
  }

  const p3=pop.querySelector('.ap-cascade-panel.is-level-3');
  if(p3)p3.remove();
  _positionExecCascadePanels();
  if(effortDockMountedFresh||!_apEffortAnim.raf||!document.contains(_apEffortAnim.canvas)){
    _mountEffortDock(pop,{instant:true});
  }
}

function _maybeAutoRefreshCascadeAgent(agentId){
  if(!agentId||agentId==='auto'||agentId.startsWith('model:')||agentId.startsWith('route:'))return;
  const ctx=resolveModelParamsContext(agentId);
  if(!ctx.isProvider&&ctx.supportsModelRefresh&&ctx.installed&&(!ctx.models||ctx.models.length===0)&&!_apMparamsAutoRefreshed.has(ctx.targetAgent)&&!_apMparamsRefreshing.has(ctx.targetAgent)&&typeof refreshCliModelsForPopover==='function'){
    _apMparamsAutoRefreshed.add(ctx.targetAgent);
    refreshCliModelsForPopover(ctx.targetAgent,{silent:true});
  }
}

function openExecCascadePopover(trigger){
  if(typeof document==='undefined'||!trigger||trigger.disabled)return;
  if(_apOpenTrigger===trigger&&document.getElementById('apPopover')){closeApPicker();return;}
  closeApPicker();
  if(typeof closeGitBranchPopover==='function')closeGitBranchPopover();
  if(typeof closeModelParamsPopover==='function')closeModelParamsPopover();
  const wrap=trigger.closest('.select-pill.is-custom-picker.is-exec-cascade');
  if(!wrap)return;
  let parsedParams={};
  try{parsedParams=JSON.parse(wrap.dataset.cascadeParams||'{}');}catch(_){parsedParams={};}
  const dark=isPickerDarkContext(trigger);
  const isMobile=(window.innerWidth||1280)<=760;
  const catalogScope=wrap.dataset.cascadeCatalog||'';
  const allowOfflineCli=wrap.dataset.cascadeAllowOffline==='1';
  const curAgent=String(wrap.dataset.cascadeAgent||'auto').trim().toLowerCase()||'auto';
  const autoOpenL1=(!isMobile)
    ?_cascadeHasAutoSubpanel(curAgent,{catalogScope,allowOfflineCli})
    :'';
  _apCascadeState={
    trigger,
    title:wrap.dataset.pickerTitle||viewUiText('调度模式与执行引擎'),
    scope:wrap.dataset.cascadeScope||'agent',
    scene:wrap.dataset.modelScene||'execute',
    taskId:wrap.dataset.cascadeTask||'',
    threadId:wrap.dataset.cascadeThread||'',
    routingSlot:wrap.dataset.cascadeSlot||'',
    lineId:wrap.dataset.cascadeLine||'',
    includeChat:wrap.dataset.cascadeChat==='1',
    includeLocal:wrap.dataset.cascadeLocal==='1',
    hideCustomRouting:wrap.dataset.cascadeHideRouting==='1',
    includeAuto:wrap.dataset.cascadeAuto==='1',
    includeNone:wrap.dataset.cascadeNone==='1',
    noneLabel:wrap.dataset.cascadeNoneLabel||'',
    allowOfflineCli,
    useLogos:wrap.dataset.cascadeLogos==='1',
    catalogScope,
    includeAddAgent:wrap.dataset.cascadeAddAgent==='1',
    agent:curAgent,
    params:normalizeClientModelParams(parsedParams),
    activeL1:autoOpenL1,
    activeL2FamKey:'',
    mobileLevel:1,
    mobileAgent:'',
    mobileFamKey:'',
    isMobile,
  };
  _apCascadePtr.has=false;

  const pop=document.createElement('div');
  pop.id='apPopover';
  pop.className=`ap-popover is-exec-cascade ${catalogScope?'is-wf-catalog ':''}${dark?'is-dark':'is-light'}`;
  pop.setAttribute('role','menu');
  pop.setAttribute('aria-label',_apCascadeState.title);
  pop.dataset.align=wrap.dataset.pickerAlign||'left';
  pop.dataset.forSelect=wrap.querySelector('select')?.id||'';

  const mountHost=trigger.closest('dialog[open]')||(document.fullscreenElement&&document.fullscreenElement.contains(trigger)?document.fullscreenElement:document.body);
  mountHost.appendChild(pop);
  wrap.classList.add('is-open');
  trigger.setAttribute('aria-expanded','true');
  const dock=trigger.closest('#officeOmniDock');
  if(dock){
    dock.classList.add('has-open-picker');
    dock.classList.add('is-focused');
  }
  _apOpenTrigger=trigger;

  const scheduleCascadeL1Switch=(targetL1,delayMs)=>{
    if(_apCascadeHoverPending===targetL1&&_apCascadeHoverTimer)return;
    _clearCascadeHoverTimer();
    _apCascadeHoverPending=targetL1;
    _apCascadeHoverTimer=setTimeout(()=>{
      _apCascadeHoverTimer=0;
      _apCascadeHoverPending=null;
      if(!_apCascadeState||_apCascadeState.isMobile)return;
      if(_apCascadeState.activeL1===targetL1)return;
      _apCascadeState.activeL1=targetL1;
      _apCascadeState.activeL2FamKey='';
      _renderExecCascadeDom();
      if(targetL1)_maybeAutoRefreshCascadeAgent(targetL1);
    },delayMs);
  };

  pop.addEventListener('pointermove',e=>{
    if(!_apCascadeState||_apCascadeState.isMobile)return;
    if(_apCascadeCloseTimer){clearTimeout(_apCascadeCloseTimer);_apCascadeCloseTimer=0;}
    const prevX=_apCascadePtr.has?_apCascadePtr.x:e.clientX;
    const prevY=_apCascadePtr.has?_apCascadePtr.y:e.clientY;
    _apCascadePtr.px=prevX;
    _apCascadePtr.py=prevY;
    _apCascadePtr.x=e.clientX;
    _apCascadePtr.y=e.clientY;
    _apCascadePtr.has=true;

    if(e.target.closest?.('.ap-cascade-panel.is-level-2')){
      _clearCascadeHoverTimer();
      return;
    }
    const aimingL2=_isAimingAtCascadeL2(pop,prevX,prevY,e.clientX,e.clientY);
    const l1Row=e.target.closest?.('[data-cascade-hover-l1]');
    if(l1Row){
      const nextL1=l1Row.dataset.cascadeHoverL1||'';
      if(!nextL1)return;
      if(_apCascadeState.activeL1===nextL1){
        _clearCascadeHoverTimer();
        return;
      }
      scheduleCascadeL1Switch(nextL1,aimingL2?220:75);
      return;
    }
    const leafL1=e.target.closest?.('[data-cascade-leaf="1"]');
    if(leafL1&&_apCascadeState.activeL1){
      scheduleCascadeL1Switch('',aimingL2?220:140);
      return;
    }
    if(e.target.closest?.('.ap-cascade-fused-dock.is-l1-dock')){
      _clearCascadeHoverTimer();
    }
  });
  pop.addEventListener('pointerleave',()=>{
    _clearCascadeHoverTimer();
    _apCascadePtr.has=false;
  });

  _renderExecCascadeDom();
  if(autoOpenL1)_maybeAutoRefreshCascadeAgent(autoOpenL1);
  if(dock&&typeof requestAnimationFrame==='function'){
    const startTs=performance.now();
    const track=()=>{
      if(_apOpenTrigger!==trigger||!document.getElementById('apPopover'))return;
      _positionExecCascadePanels();
      if(performance.now()-startTs<320)_apPosRaf=requestAnimationFrame(track);
      else _apPosRaf=0;
    };
    _apPosRaf=requestAnimationFrame(track);
  }
}

function refreshExecCascadePopoverInPlace(){
  if(!_apCascadeState||!document.getElementById('apPopover'))return;
  _renderExecCascadeDom(true);
}

function syncExecCascadeTrigger(trigger,agentId,params){
  if(!trigger)return;
  const wrap=trigger.closest?.('.select-pill.is-exec-cascade');
  const placeholderLabel=String(wrap?.dataset?.cascadePlaceholder||'').trim();
  if(placeholderLabel){
    const lbl=trigger.querySelector('.ap-picker-label');
    if(lbl)lbl.textContent=placeholderLabel;
    const oldLead=trigger.querySelector('.ap-opt-lead');
    if(oldLead)oldLead.remove();
    const oldAlertDot=trigger.querySelector('.ap-quota-alert-dot');
    if(oldAlertDot)oldAlertDot.remove();
    return;
  }
  const useLogos=wrap?.dataset.cascadeLogos==='1';
  const noneLabel=String(wrap?.dataset?.cascadeNoneLabel||'').trim();
  if(wrap){
    wrap.dataset.cascadeAgent=String(agentId||'auto').trim().toLowerCase()||'auto';
    wrap.dataset.cascadeParams=JSON.stringify(typeof compactClientModelParams==='function'?compactClientModelParams(params):{});
  }
  const scope=wrap?.dataset.cascadeScope||'agent';
  const composer=['bot','session-active','followup'].includes(scope);
  const runningParams=wrap?.dataset.runningParams?JSON.parse(wrap.dataset.runningParams):null;
  const trig=formatExecCascadeTrigger(agentId,params,{compact:scope==='omni',useLogos,noneLabel,composer,runningAgent:wrap?.dataset.runningAgent,runningParams});
  const lbl=trigger.querySelector('.ap-picker-label');
  if(lbl)lbl.innerHTML=_execCascadeLabelHtml(trig);
  const baseTitle=wrap?.dataset.pickerTitle||'';
  const qAlert=(agentId==='none')?null:quotaLowAlertFor(agentId,trig.model);
  if(baseTitle){
    const tipLabel=trig.fullLabel||trig.label;
    const baseTip=(tipLabel&&tipLabel!==baseTitle)?`${baseTitle} · ${tipLabel}`:baseTitle;
    trigger.title=qAlert?`${baseTip} · ${qAlert.tip}`:baseTip;
  }
  const oldAlertDot=trigger.querySelector('.ap-quota-alert-dot');
  if(qAlert){
    if(oldAlertDot){
      oldAlertDot.className=`ap-quota-alert-dot is-${qAlert.level}`;
    }else{
      const caret=trigger.querySelector('.select-pill-caret');
      const dotHtml=`<i class="ap-quota-alert-dot is-${qAlert.level}" aria-hidden="true"></i>`;
      if(caret)caret.insertAdjacentHTML('beforebegin',dotHtml);
      else trigger.insertAdjacentHTML('beforeend',dotHtml);
    }
  }else if(oldAlertDot){
    oldAlertDot.remove();
  }
  trigger.classList.toggle('is-fast',Boolean(trig.isFast));
  trigger.classList.toggle('is-ultra-effort',Boolean(trig.isUltraEffort));
  if(trig.effortTier)trigger.dataset.effortTier=trig.effortTier;
  else delete trigger.dataset.effortTier;
  trigger.classList.toggle('is-custom',Boolean(trig.hasCustom));
  const oldLead=trigger.querySelector('.ap-opt-lead');
  const leadHtml=(useLogos&&agentId!=='none')?apLeadHtml('','',agentId):apLeadHtml(trig.icon,trig.dot);
  if(leadHtml){
    if(oldLead)oldLead.outerHTML=leadHtml;
    else trigger.insertAdjacentHTML('afterbegin',leadHtml);
  }else if(oldLead){
    oldLead.remove();
  }
  const sel=wrap?.querySelector('select');
  if(sel&&sel.value!==agentId)sel.value=agentId;
}

function _commitExecCascadeAndClose(agent,modelParams,{keepOpen=false}={}){
  const st=_apCascadeState;
  if(!st)return;
  const cleanAgent=String(agent||'auto').trim().toLowerCase()||'auto';
  const cleanParams=(cleanAgent==='auto'||cleanAgent==='none'||cleanAgent==='chat'||cleanAgent==='local')
    ?emptyModelParams()
    :normalizeClientModelParams(modelParams);
  st.agent=cleanAgent;
  st.params=cleanParams;
  const snap={
    scope:st.scope,
    taskId:st.taskId,
    threadId:st.threadId,
    routingSlot:st.routingSlot||'',
    agent:cleanAgent,
    modelParams:cleanParams,
    triggerEl:st.trigger,
    keepOpen,
  };
  if(!keepOpen){
    const trig=st.trigger;
    closeApPicker();
    trig?.focus({preventScroll:true});
  }else{
    const wrap=st.trigger?.closest('.select-pill.is-exec-cascade');
    if(wrap){
      wrap.dataset.cascadeAgent=cleanAgent;
      wrap.dataset.cascadeParams=JSON.stringify(compactClientModelParams(cleanParams));
    }
    _renderExecCascadeDom(true);
  }
  if(typeof commitExecCascadeSelection==='function'){
    const inputId=st.trigger.closest('form')?.querySelector('textarea')?.id;
    const composer=['bot','followup','session-active'].includes(st.scope);
    Promise.resolve(commitExecCascadeSelection(snap)).then(()=>{
      if(composer&&!keepOpen&&inputId&&!_apCascadeState&&(!document.activeElement||document.activeElement===document.body||document.activeElement===st.trigger)){
        document.getElementById(inputId)?.focus({preventScroll:true});
      }
    });
  }
}

function cascadeModelPickParams(st,aid,pick){
  const {families,ctx}=_cascadeLevel2Data(st,aid);
  const base=(st.agent===aid)?{...st.params}:emptyModelParams();
  if(pick.startsWith('family:')){
    const fk=pick.slice(7);
    const fam=families.find(f=>f.key===fk&&f.mode==='variant');
    if(fam){
      const curHit=findFamilyForModelId(families,base.model);
      const targetEff=curHit?.variant?.effort||base.effort||ctx?.defaults?.effort||'';
      const chosen=fam.variants.find(v=>v.effort===targetEff)||fam.variants[0];
      base.model=chosen?chosen.id:fam.defaultVariantId;
      base.effort='';
    }
  }else if(pick.startsWith('model:')){
    const mid=pick.slice(6);
    base.model=mid;
    const hit=findFamilyForModelId(families,mid);
    if(hit?.family?.efforts?.length&&base.effort&&!hit.family.efforts.includes(base.effort)){
      base.effort='';
    }
  }
  return base;
}

async function updateComposerDefault(st,target,config,button){
  composerDefaultSaving=true;
  const restoreFocus=document.activeElement===button;
  try{
    let taskSwitchFailed=false;
    if(target.memberId){
      await saveBotComposerDefault(config,st.threadId,target.memberId);
      const resolved=resolveBotComposerExec(st.threadId);
      if(config){
        st.agent=resolved.agent;
        st.params=normalizeClientModelParams(resolved.params);
      }
      if(_apCascadeState===st&&st.trigger?.isConnected){
        const wrap=st.trigger.closest?.('.select-pill.is-exec-cascade');
        if(wrap){
          wrap.dataset.pickerTitle=resolved.turn
            ?viewUiText('模型 · 当前对话')
            :(resolved.quickRule?viewUiText('模型 · Bot 执行默认'):(resolved.saved?viewUiText('模型 · Bot 默认'):viewUiText('模型 · 跟随工作台')));
        }
        st.trigger.classList.toggle('is-temp-override',Boolean(resolved.turn));
        if(typeof syncExecCascadeTrigger==='function'){
          syncExecCascadeTrigger(st.trigger,st.agent,st.params);
        }
      }
    }else{
      const res=await api('/api/line/context',{line:st.lineId,model_scene:st.scene,scene_config:config});
      data.project_model_rules={...data.project_model_rules,[st.lineId]:res.scene_models};
      if(config){
        const nextAgent=String(config.agent||'auto').trim().toLowerCase()||'auto';
        const nextParams=normalizeClientModelParams(config.params);
        const same=typeof isSameExecConfig==='function'&&isSameExecConfig(st.agent,st.params,nextAgent,nextParams);
        if(!same&&typeof commitExecCascadeSelection==='function'){
          const prevAgent=st.agent;
          const prevParams=st.params;
          const ok=await commitExecCascadeSelection({
            scope:st.scope,
            taskId:st.taskId,
            threadId:st.threadId,
            routingSlot:st.routingSlot||'',
            agent:nextAgent,
            modelParams:nextParams,
            triggerEl:st.trigger,
            keepOpen:true,
          });
          if(ok===false){
            taskSwitchFailed=true;
            if(_apCascadeState===st&&st.trigger?.isConnected&&typeof syncExecCascadeTrigger==='function'){
              syncExecCascadeTrigger(st.trigger,prevAgent,prevParams);
            }
          }else{
            st.agent=nextAgent;
            st.params=nextParams;
          }
        }
      }
    }
    toast(config
      ?(taskSwitchFailed?'已设为「'+target.name+'」的默认模型，当前任务暂未切换':'已设为「'+target.name+'」的默认模型')
      :'已清除「'+target.name+'」的默认模型');
  }catch(err){
    toast(err?.message||'保存模型默认值失败');
  }finally{
    composerDefaultSaving=false;
    refreshExecCascadePopoverInPlace();
    if(restoreFocus&&_apCascadeState===st&&button.dataset.modelDefault){
      document.querySelector(`#apPopover [data-model-default="${CSS.escape(button.dataset.modelDefault)}"][data-cascade-l2-agent="${CSS.escape(button.dataset.cascadeL2Agent)}"]`)?.focus({preventScroll:true});
    }
  }
}

function handleExecCascadeClick(e){
  const st=_apCascadeState;
  if(!st)return false;

  const addAgentBtn=e.target.closest?.('[data-cascade-add-agent]');
  if(addAgentBtn){
    e.preventDefault();e.stopPropagation();
    closeApPicker();
    if(typeof command==='function')command('openagentonboard','');
    if(typeof render==='function')render();
    return true;
  }
  const newProfModalBtn=e.target.closest?.('[data-cmd="newroutingprofilemodal"]');
  if(newProfModalBtn){
    e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();
    const applyTarget={
      scope:st.scope||'',
      taskId:st.taskId||'',
      threadId:st.threadId||'',
      triggerId:st.trigger?.dataset?.pickerTrigger||'',
    };
    closeApPicker();
    if(typeof openRoutingProfileModal==='function'){
      openRoutingProfileModal({applyTarget});
    }else if(typeof command==='function'){
      command('newroutingprofile','',newProfModalBtn);
    }
    return true;
  }
  const settingsBtn=e.target.closest?.('[data-cmd="opensettings"]');
  if(settingsBtn){
    e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();
    const key=settingsBtn.dataset.key||'set-sec-routing';
    closeApPicker();
    if(typeof command==='function')command('opensettings',key,settingsBtn);
    return true;
  }
  const editProfBtn=e.target.closest?.('[data-cmd="editroutingprofile"]');
  if(editProfBtn){
    e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();
    const key=editProfBtn.dataset.key||'';
    const applyTarget={
      scope:st.scope||'',
      taskId:st.taskId||'',
      threadId:st.threadId||'',
      triggerId:st.trigger?.dataset?.pickerTrigger||'',
    };
    closeApPicker();
    if(typeof openRoutingProfileModal==='function'){
      openRoutingProfileModal({profileId:key,applyTarget});
    }else if(typeof command==='function'){
      command('editroutingprofile',key,editProfBtn);
    }
    return true;
  }
  const pickRouteBtn=e.target.closest?.('[data-cascade-pick-route]');
  if(pickRouteBtn){
    e.preventDefault();e.stopPropagation();
    _commitExecCascadeAndClose(pickRouteBtn.dataset.cascadePickRoute||'auto',emptyModelParams());
    return true;
  }
  const refBtn=e.target.closest?.('[data-cmd="mparamrefresh"]');
  if(refBtn){
    e.preventDefault();e.stopPropagation();
    const key=refBtn.dataset.key||st.activeL1||st.mobileAgent;
    if(typeof refreshCliModelsForPopover==='function')refreshCliModelsForPopover(key,{silent:false});
    return true;
  }
  const resetBtn=e.target.closest?.('[data-cascade-l2-reset]');
  if(resetBtn){
    e.preventDefault();e.stopPropagation();
    const aid=resetBtn.dataset.cascadeL2Reset||st.activeL1||st.mobileAgent||st.agent||'auto';
    _commitExecCascadeAndClose(aid,emptyModelParams(),{keepOpen:true});
    return true;
  }
  const qRefBtn=e.target.closest?.('[data-cmd="usagequotarefresh"]');
  if(qRefBtn){
    e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();
    const key=qRefBtn.dataset.key||st.quotaAgent||st.activeL1||st.mobileAgent||'';
    if(typeof refreshAgentQuotas==='function')refreshAgentQuotas(key,{silent:false});
    return true;
  }
  const openUsageBtn=e.target.closest?.('[data-cmd="openusage"]');
  if(openUsageBtn){
    e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();
    closeApPicker();
    if(typeof command==='function')command('opensettings','set-sec-usage',openUsageBtn);
    return true;
  }
  const ruleButton=e.target.closest?.('[data-model-default],[data-composer-rule="clear"]');
  if(ruleButton){
    e.preventDefault();e.stopPropagation();
    const target=composerDefaultTarget(st);
    if(!target||composerDefaultSaving)return true;
    const pick=ruleButton.dataset.modelDefault;
    const agent=ruleButton.dataset.cascadeL2Agent;
    const config=pick&&ruleButton.getAttribute('aria-pressed')!=='true'
      ?{agent,params:compactClientModelParams(cascadeModelPickParams(st,agent,pick))}:null;
    updateComposerDefault(st,target,config,ruleButton);
    return true;
  }
  const botDefaultBtn=e.target.closest?.('[data-cascade-bot-default]');
  if(botDefaultBtn&&st.scope==='bot'){
    e.preventDefault();e.stopPropagation();
    const action=botDefaultBtn.dataset.cascadeBotDefault;
    closeApPicker();
    if(action==='reset'){
      setBotConversationExec(st.threadId,null);
      render();
    }
    return true;
  }
  const resetLineDefBtn=e.target.closest?.('[data-cascade-reset-line-default]');
  if(resetLineDefBtn){
    e.preventDefault();e.stopPropagation();
    const projDef=(st.lineId&&typeof getProjectDefaultExec==='function')?getProjectDefaultExec(st.lineId):null;
    if(projDef){
      _commitExecCascadeAndClose(projDef.agent,projDef.params);
    }else{
      closeApPicker();
    }
    return true;
  }
  const setLineDefBtn=e.target.closest?.('[data-cascade-set-line-default]');
  if(setLineDefBtn){
    e.preventDefault();e.stopPropagation();
    const targetLineId=st.lineId||'';
    const pinAgent=st.agent||'';
    const pinParams=normalizeClientModelParams(st.params);
    closeApPicker();
    if(targetLineId&&pinAgent&&typeof saveProjectDefaultExec==='function'){
      saveProjectDefaultExec(targetLineId,pinAgent,pinParams);
    }
    return true;
  }

  const backBtn=e.target.closest?.('[data-cascade-back]');
  if(backBtn){
    e.preventDefault();e.stopPropagation();
    if(st.mobileLevel===3){st.mobileLevel=2;st.mobileFamKey='';}
    else{st.mobileLevel=1;st.mobileAgent='';st.mobileFamKey='';}
    _renderExecCascadeDom();
    return true;
  }

  const drillL1=e.target.closest?.('[data-cascade-drill-l1]');
  if(drillL1){
    e.preventDefault();e.stopPropagation();
    _clearCascadeHoverTimer();
    const aid=drillL1.dataset.cascadeDrillL1||'';
    if(st.isMobile){
      st.mobileLevel=2;st.mobileAgent=aid;st.mobileFamKey='';
    }else{
      st.activeL1=(st.activeL1===aid)?'':aid;
      st.activeL2FamKey='';
    }
    _renderExecCascadeDom();
    _maybeAutoRefreshCascadeAgent(aid);
    return true;
  }

  const drillL2=e.target.closest?.('[data-cascade-drill-l2]');
  if(drillL2){
    e.preventDefault();e.stopPropagation();
    const famKey=drillL2.dataset.cascadeDrillL2||'';
    if(st.isMobile&&famKey==='__quota__'){
      st.mobileLevel=3;st.mobileFamKey=famKey;
      _renderExecCascadeDom();
    }
    return true;
  }

  const l1Btn=e.target.closest?.('.ap-cascade-l1-opt');
  if(l1Btn&&!l1Btn.disabled){
    e.preventDefault();e.stopPropagation();
    const val=l1Btn.dataset.value||'auto';
    const kept=(st.agent===val)?st.params:emptyModelParams();
    _commitExecCascadeAndClose(val,kept);
    return true;
  }

  const defBtn=e.target.closest?.('[data-cascade-l2-default]');
  if(defBtn){
    e.preventDefault();e.stopPropagation();
    _commitExecCascadeAndClose(defBtn.dataset.cascadeL2Default,emptyModelParams(),{keepOpen:true});
    return true;
  }

  const l2Pick=e.target.closest?.('[data-cascade-l2-pick]');
  if(l2Pick){
    e.preventDefault();e.stopPropagation();
    const aid=l2Pick.dataset.cascadeL2Agent||'auto';
    const pick=l2Pick.dataset.cascadeL2Pick||'';
    const base=cascadeModelPickParams(st,aid,pick);
    const shouldClose=st.scope==='profile-modal-pool-add'||st.scope==='profile-modal-thinking';
    _commitExecCascadeAndClose(aid,base,{keepOpen:!shouldClose});
    return true;
  }

  const effStop=e.target.closest?.('[data-effort-stop-idx]');
  if(effStop){
    e.preventDefault();e.stopPropagation();
    if(effStop.classList.contains('ap-effort-stop')&&(performance.now()-_apEffortLastPointerCommitAt)<180){
      return true;
    }
    const dock=effStop.closest('.ap-effort-dock');
    const idx=Number(effStop.dataset.effortStopIdx||0);
    if(dock)_commitEffortFromDock(dock,idx);
    return true;
  }

  const l3Var=e.target.closest?.('[data-cascade-l3-variant]');
  if(l3Var){
    e.preventDefault();e.stopPropagation();
    const aid=l3Var.dataset.cascadeL3Agent||'auto';
    const vid=l3Var.dataset.cascadeL3Variant||'';
    const base=(st.agent===aid)?{...st.params}:emptyModelParams();
    base.model=vid;
    base.effort='';
    const shouldClose=st.scope==='profile-modal-pool-add'||st.scope==='profile-modal-thinking';
    _commitExecCascadeAndClose(aid,base,{keepOpen:!shouldClose});
    return true;
  }

  const l3Eff=e.target.closest?.('[data-cascade-l3-effort]');
  if(l3Eff){
    e.preventDefault();e.stopPropagation();
    const aid=l3Eff.dataset.cascadeL3Agent||'auto';
    const mid=l3Eff.dataset.cascadeL3Model||'';
    const eff=l3Eff.dataset.cascadeL3Effort||'';
    const base=(st.agent===aid)?{...st.params}:emptyModelParams();
    if(mid)base.model=mid;
    base.effort=eff;
    const shouldClose=st.scope==='profile-modal-pool-add'||st.scope==='profile-modal-thinking';
    _commitExecCascadeAndClose(aid,base,{keepOpen:!shouldClose});
    return true;
  }

  const l3Ctx=e.target.closest?.('[data-cascade-l3-ctx]');
  if(l3Ctx){
    e.preventDefault();e.stopPropagation();
    const aid=l3Ctx.dataset.cascadeL3Agent||'auto';
    const mid=l3Ctx.dataset.cascadeL3Model||'';
    const w=l3Ctx.dataset.cascadeL3Ctx||'';
    const base=(st.agent===aid)?{...st.params}:emptyModelParams();
    if(mid&&!base.model)base.model=mid;
    base.context_window=w;
    _commitExecCascadeAndClose(aid,base,{keepOpen:true});
    return true;
  }

  const l3Spd=e.target.closest?.('[data-cascade-l3-speed]');
  if(l3Spd){
    e.preventDefault();e.stopPropagation();
    const aid=l3Spd.dataset.cascadeL3Agent||'auto';
    const mid=l3Spd.dataset.cascadeL3Model||'';
    const spd=l3Spd.dataset.cascadeL3Speed||'standard';
    const base=(st.agent===aid)?{...st.params}:emptyModelParams();
    if(mid&&!base.model)base.model=mid;
    base.speed=spd;
    _commitExecCascadeAndClose(aid,base,{keepOpen:true});
    return true;
  }

  const l3Core=e.target.closest?.('[data-cascade-l3-agent-core]');
  if(l3Core){
    e.preventDefault();e.stopPropagation();
    const aid=l3Core.dataset.cascadeL3Agent||'auto';
    const mid=l3Core.dataset.cascadeL3Model||'';
    const acVal=l3Core.dataset.cascadeL3AgentCore==='on'?'on':'off';
    const base=(st.agent===aid)?{...st.params}:emptyModelParams();
    if(mid&&!base.model)base.model=mid;
    base.agent_core=acVal;
    _commitExecCascadeAndClose(aid,base,{keepOpen:true});
    return true;
  }

  return true;
}

function handleExecCascadeKeydown(e){
  const st=_apCascadeState;
  const pop=document.getElementById('apPopover');
  if(!st||!pop)return false;
  if(e.key==='Escape'){
    e.preventDefault();e.stopImmediatePropagation();
    const trig=st.trigger;
    closeApPicker();
    trig?.focus({preventScroll:true});
    return true;
  }
  if(e.key==='Tab'){closeApPicker();return false;}

  const activeSlider=document.activeElement?.closest?.('.ap-effort-slider');
  if(activeSlider){
    const dock=activeSlider.closest('.ap-effort-dock');
    const stops=_readEffortStopsFromDock(dock);
    const curIdx=Number(dock?.dataset.effortIdx||0);
    if(e.key==='ArrowLeft'||e.key==='ArrowDown'){
      e.preventDefault();e.stopImmediatePropagation();
      if(curIdx>0)_commitEffortFromDock(dock,curIdx-1);
      return true;
    }
    if(e.key==='ArrowRight'||e.key==='ArrowUp'){
      e.preventDefault();e.stopImmediatePropagation();
      if(curIdx<stops.length-1)_commitEffortFromDock(dock,curIdx+1);
      return true;
    }
    if(e.key==='Home'){
      e.preventDefault();e.stopImmediatePropagation();
      _commitEffortFromDock(dock,0);
      return true;
    }
    if(e.key==='End'){
      e.preventDefault();e.stopImmediatePropagation();
      _commitEffortFromDock(dock,stops.length-1);
      return true;
    }
    if(e.key==='Enter'){
      e.preventDefault();e.stopImmediatePropagation();
      const trig=st.trigger;
      closeApPicker();
      trig?.focus({preventScroll:true});
      return true;
    }
  }

  if(e.key==='ArrowRight'&&!st.isMobile){
    const activeEl=document.activeElement;
    const l1=activeEl?.closest?.('[data-cascade-l1]')?.dataset.cascadeL1;
    if(l1){
      e.preventDefault();e.stopImmediatePropagation();
      st.activeL1=l1;st.activeL2FamKey='';
      _renderExecCascadeDom();
      _maybeAutoRefreshCascadeAgent(l1);
      (pop.querySelector('.ap-cascade-panel.is-level-2 .ap-cascade-l2-opt')||pop.querySelector('.ap-cascade-panel.is-level-2 .ap-effort-slider'))?.focus({preventScroll:true});
      return true;
    }
  }
  if(e.key==='ArrowLeft'&&!st.isMobile){
    const activeEl=document.activeElement;
    if(activeEl?.closest?.('.ap-cascade-panel.is-level-2')){
      e.preventDefault();e.stopImmediatePropagation();
      const aid=st.activeL1;
      pop.querySelector(`.ap-cascade-panel.is-level-1 [data-cascade-l1="${CSS.escape(aid)}"]`)?.focus({preventScroll:true});
      return true;
    }
  }
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
    const panel=document.activeElement?.closest?.('.ap-cascade-panel')||pop.querySelector('.ap-cascade-panel.is-level-1,.ap-cascade-panel.is-mobile-panel');
    const items=panel?Array.from(panel.querySelectorAll('.ap-popover-opt:not(:disabled), .ap-model-star:not(:disabled), .ap-effort-slider, .ap-cascade-foot-btn, .ap-cascade-usage-btn')):[];
    if(!items.length)return false;
    e.preventDefault();e.stopImmediatePropagation();
    const idx=items.indexOf(document.activeElement);
    const step=e.key==='ArrowDown'?1:-1;
    const next=items[(idx+step+items.length)%items.length];
    next?.focus({preventScroll:true});
    return true;
  }
  return false;
}
function navButton(label,cmd,key,icon,current,count,extraClass=''){
  return `<button type="button" class="sb-item ${extraClass} ${current?'active':''}" aria-label="${esc(label)}" data-cmd="${cmd}" data-key="${esc(key)}" ${current?'aria-current="page"':''}><span class="sb-item-left">${icon}<span class="truncate">${esc(label)}</span></span>${count===undefined?'':`<span class="sb-count">${count}</span>`}</button>`;
}
function railButton(label,cmd,key,icon,current,badge=0,extraClass=''){
  return `<button type="button" class="sb-rail-btn ${extraClass} ${current?'active':''}" data-tip="${esc(label)}" data-tip-pos="right" aria-label="${esc(label)}" data-cmd="${cmd}" data-key="${esc(key)}" ${current?'aria-current="page"':''}>${icon}${badge?`<span class="sb-rail-badge">${badge>99?'99+':badge}</span>`:''}</button>`;
}
function agentBadgeLabel(){
  const clis=(data?.providers?.cli_agents||[]).filter(c=>c&&c.enabled);
  if(clis.length)return clis.map(c=>c.label.replace(' CLI','')).join(' · ');
  const ac=data?.agent_core;
  if(!ac)return 'Agent 未启用';
  if(ac.codex_cli_detected&&runtimeNames[ac.preferred_runtime])return runtimeNames[ac.preferred_runtime];
  return '暂未启用 Agent';
}
function sbCleanExcerpt(raw,title=''){
  const src=String(raw||'');
  if(!src.trim())return '';
  const cleaned=src
    .replace(/```[\s\S]*?```/g,' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g,' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g,'$1')
    .replace(/^#{1,6}\s+/gm,'')
    .replace(/^\s*[-*+•]\s+/gm,'')
    .replace(/^\s*>\s*/gm,'')
    .replace(/\|(?:\s*:?-{3,}:?\s*\|)+/g,' ')
    .replace(/\|/g,' ')
    .replace(/[`*_~]/g,'')
    .replace(/\s+/g,' ')
    .trim();
  if(!cleaned)return '';
  const normTitle=String(title||'').replace(/\s+/g,' ').trim();
  if(normTitle&&cleaned===normTitle)return '';
  return cleaned.length>140?(cleaned.slice(0,140)+'…'):cleaned;
}
function sbTaskExcerpt(t){
  let livePick='';
  if(t.status==='running'){
    const liveSt=(typeof liveTaskStreams!=='undefined')?liveTaskStreams.get(t.id):null;
    const liveTools=Array.isArray(liveSt?.tools)?liveSt.tools:[];
    const runningTool=[...liveTools].reverse().find(x=>x&&x.status==='running');
    const doneCnt=liveTools.filter(x=>x&&x.status!=='running').length;
    if(t.live_summary){
      const ps=typeof parseWorkStepEntry==='function'?parseWorkStepEntry(t.live_summary):null;
      if(ps&&!ps.isThinkingProse){
        livePick=ps.verb?`${ps.verb} ${ps.target}`:ps.target;
      }else if(ps?.thinkingHeadline){
        livePick=ps.thinkingHeadline;
      }else if(runningTool&&typeof a2uiHumanizeTool==='function'){
        const hp=a2uiHumanizeTool(runningTool);
        livePick=hp.verb?`${hp.verb} ${hp.target}`:hp.target;
      }else{
        livePick=doneCnt>0?`执行中 · 已完成 ${doneCnt} 步`:'思考中…';
      }
    }else if(runningTool&&typeof a2uiHumanizeTool==='function'){
      const hp=a2uiHumanizeTool(runningTool);
      livePick=hp.verb?`${hp.verb} ${hp.target}`:hp.target;
    }else if(doneCnt>0){
      livePick=`执行中 · 已完成 ${doneCnt} 步`;
    }
  }
  const curTurnPick=(t.current_title&&t.current_title!==t.title)?t.current_title:'';
  const picks=[
    livePick,
    t.status==='blocked'?t.reason:'',
    curTurnPick,
    t.delivery_excerpt,
    t.last_start,
    t.body_excerpt,
    t.criteria,
  ];
  for(const p of picks){
    const s=sbCleanExcerpt(p,t.title);
    if(s)return s;
  }
  return '';
}
function sbCandidateExcerpt(c){
  for(const p of [c.body,c.criteria,c.origin]){
    const s=sbCleanExcerpt(p,c.title);
    if(s)return s;
  }
  return '';
}
function sbThreadExcerpt(t){
  return sbCleanExcerpt(t.last_excerpt||'',t.title);
}
function sbTimeBucket(ts){
  const raw=Number(ts||0);
  if(!raw)return 'earlier';
  const sec=raw>1e12?Math.floor(raw/1000):raw;
  const dNow=new Date();
  const todayUtc=Date.UTC(dNow.getFullYear(),dNow.getMonth(),dNow.getDate());
  const dItem=new Date(sec*1000);
  const itemUtc=Date.UTC(dItem.getFullYear(),dItem.getMonth(),dItem.getDate());
  const diffDays=Math.round((todayUtc-itemUtc)/86400000);
  if(diffDays<=0)return 'today';
  if(diffDays===1)return 'yesterday';
  if(diffDays>=2&&diffDays<=6)return 'day-'+diffDays;
  return 'earlier';
}
function sbTimeBucketLabel(key,sampleTs){
  if(key==='today')return tr('sidebar.today',{},'今天');
  if(key==='yesterday')return tr('sidebar.yesterday',{},'昨天');
  if(key.startsWith('day-')){
    const raw=Number(sampleTs||0);
    const sec=raw>1e12?Math.floor(raw/1000):raw;
    const dow=new Date(sec*1000).getDay();
    const zhDays=['周日','周一','周二','周三','周四','周五','周六'];
    return tr('sidebar.weekday.'+dow,{},zhDays[dow]);
  }
  return tr('sidebar.earlier',{},'更早');
}
const TASK_HISTORY_PAGE_SIZE=24;
let taskHistoryLimit=TASK_HISTORY_PAGE_SIZE;
let taskHistoryOpen=false;
try{taskHistoryOpen=localStorage.getItem('veeco.taskHistory.bot')==='1';}catch{}
function setBotRecentSessionsOpen(flag){
  taskHistoryOpen=Boolean(flag);
  if(!taskHistoryOpen)taskHistoryLimit=TASK_HISTORY_PAGE_SIZE;
  try{localStorage.setItem('veeco.taskHistory.bot',taskHistoryOpen?'1':'0');}catch{}
  return taskHistoryOpen;
}
function _sbDisplayGoalTaskTitle(item, fallback=''){
  const raw=String(fallback||item?.title||'').trim();
  if(!raw)return '';
  if(typeof resolveMatterDisplayTitle==='function')return resolveMatterDisplayTitle(item,raw);
  return raw;
}
function collectRecentSessionItems({scopeLine='',botLine='',ownerBotId=''}={}){
  const cleanOwnerBot=String(ownerBotId||'').trim();
  const lineMatch=orgId=>(!scopeLine||orgId===scopeLine)&&(!botLine||orgId===botLine);
  const ownerMatch=it=>{
    if(!cleanOwnerBot)return true;
    const eff=String(it?.effective_owner_bot_id||it?.owner_bot_id||'master').trim()||'master';
    return eff===cleanOwnerBot;
  };
  const priorityRows=[];
  const normalRows=[];
  const pushItem=it=>{
    if(it.priority)priorityRows.push(it);
    else normalRows.push(it);
  };
  for(const t of (data?.tasks||[])){
    if(!t||!lineMatch(t.line||'')||!ownerMatch(t))continue;
    const tone=_taskRowTone(t);
    const archived=Boolean(t.archived_at);
    const pinnedAt=Number(t.pinned_at||0);
    const ts=Math.max(Number(t.updated||t.created||0),Number(t.delivered_at||0));
    pushItem({
      kind:'task',
      id:t.id,
      orgId:t.line||'',
      title:_sbDisplayGoalTaskTitle(t,t.title||t.current_title||viewUiText('未命名任务')),
      currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),
      excerpt:sbTaskExcerpt(t),
      background:t.background_activity,
      tone,
      archived,
      pinned_at:pinnedAt,
      priority:!archived&&(pinnedAt>0||['warn','spin','run','review'].includes(tone)),
      ts,
      seq:Number(t.seq||0),
    });
  }
  for(const c of (data?.candidates||[])){
    if(!c||c.archived_at||!lineMatch(c.line||'')||!ownerMatch(c))continue;
    pushItem({
      kind:'candidate',
      id:c.id,
      orgId:c.line||'',
      title:_sbDisplayGoalTaskTitle(c,c.title||'待确认事项'),
      currentTitle:'',
      excerpt:sbCandidateExcerpt(c),
      tone:'cand',
      archived:false,
      pinned_at:Number(c.pinned_at||0),
      priority:true,
      ts:Number(c.created||0),
      seq:0,
    });
  }
  for(const th of (data?.agent_threads||[])){
    if(cleanOwnerBot&&cleanOwnerBot!=='master')continue;
    if(!th||th.archived_at||!lineMatch(th.line||''))continue;
    const pinnedAt=Number(th.pinned_at||0);
    pushItem({
      kind:'thread',
      id:th.id,
      orgId:th.line||'',
      title:th.title||tr('sidebar.newSessionShort',{},'新会话'),
      currentTitle:'',
      excerpt:sbThreadExcerpt(th),
      tone:'chat',
      archived:false,
      pinned_at:pinnedAt,
      priority:pinnedAt>0,
      ts:Number(th.updated||th.created||0),
      seq:0,
    });
  }
  priorityRows.sort((a,b)=>{
    const pa=a.pinned_at>0?0:1,pb=b.pinned_at>0?0:1;
    if(pa!==pb)return pa-pb;
    if(a.pinned_at>0&&b.pinned_at>0&&a.pinned_at!==b.pinned_at)return b.pinned_at-a.pinned_at;
    return (b.ts-a.ts)||(b.seq-a.seq);
  });
  normalRows.sort((a,b)=>(b.ts-a.ts)||(b.seq-a.seq));
  return {all:[...priorityRows,...normalRows],priorityCount:priorityRows.length};
}
function renderTaskHistory({scopeLine='',botLine='',ownerBotId='',selectedId='',selectedCandidateId='',selectedThreadId=''}={}){
  const {all}=collectRecentSessionItems({scopeLine,botLine,ownerBotId});
  const visible=all.slice(0,taskHistoryLimit);
  const hideProject=Boolean(scopeLine||botLine);
  const visPriority=[];
  const dayGroups=new Map();
  for(const it of visible){
    if(it.priority){
      visPriority.push(it);
    }else{
      const bucket=sbTimeBucket(it.ts);
      if(!dayGroups.has(bucket))dayGroups.set(bucket,{label:sbTimeBucketLabel(bucket,it.ts),items:[]});
      dayGroups.get(bucket).items.push(it);
    }
  }
  const sections=[];
  if(visPriority.length)sections.push({key:'priority',label:tr('sidebar.priority',{},'优先关注'),items:visPriority});
  for(const [bucket,group] of dayGroups)sections.push({key:bucket,label:group.label,items:group.items});
  const fullStatusMap={warn:viewUiText('需处理'),spin:viewUiText('执行中'),run:viewUiText('排队中'),paused:viewUiText('已停止'),waiting:viewUiText('等待中'),cand:viewUiText('待拍板'),review:viewUiText('待验收'),ok:viewUiText('已完成'),chat:viewUiText('会话')};
  const tagLabelMap={warn:viewUiText('需处理'),cand:viewUiText('待拍板'),review:viewUiText('待验收'),paused:viewUiText('已停止'),waiting:viewUiText('等待中')};
  const renderRow=it=>{
    const isThread=it.kind==='thread';
    const isCand=it.kind==='candidate';
    const isSel=isThread?(Boolean(selectedThreadId)&&it.id===selectedThreadId):(isCand?(Boolean(selectedCandidateId)&&it.id===selectedCandidateId):(Boolean(selectedId)&&it.id===selectedId));
    const project=it.orgId?lineName(it.orgId):'';
    const activeLabel=it.background?backgroundLabel(it.background):'';
    const fullStatus=[activeLabel||fullStatusMap[it.tone]||viewUiText('任务'),it.archived?tr('sidebar.archived',{},'已归档'):''].filter(Boolean).join(' · ');
    const tagText=activeLabel||(it.archived?tr('sidebar.archived',{},'已归档'):(tagLabelMap[it.tone]||''));
    const tagCls=it.archived?' is-archived':(it.tone==='warn'?' is-danger':(isThread?' is-chat':''));
    const glyphHtml=isThread
      ?`<span class="bot-recent-glyph is-chat" aria-hidden="true">${ICONS.chat}</span>`
      :((['spin','run','warn','cand','review'].includes(it.tone)&&!it.archived)?`<span class="bot-recent-glyph" aria-hidden="true">${sbStatusIcon(it.tone)}</span>`:'');
    const rowCmd=isThread?'thread':'botopentaskdetail';
    const kindAttr=isThread?'':` data-kind="${isCand?'candidate':'task'}"`;
    const ageText=relativeTime(it.ts);
    const tipMeta=project
      ?((it.currentTitle&&it.currentTitle!==it.title)?`${project} · 当前：${it.currentTitle}`:project)
      :tr('agent.noProject',{},'不关联项目');
    const isPinned=Number(it.pinned_at||0)>0;
    const pinLabel=isPinned?viewUiText('取消置顶'):(isThread?'置顶会话':(isCand?'置顶条目':'置顶任务'));
    const pinBtn=!it.archived
      ?`<button type="button" class="bot-recent-pin-btn${isPinned?' is-pinned':''}" data-cmd="togglepin" data-key="${esc(it.kind)}:${esc(it.id)}" title="${esc(pinLabel)}" aria-label="${esc(pinLabel)} ${esc(it.title)}" aria-pressed="${isPinned?'true':'false'}">${isPinned?`<span class="bot-pin-dual"><span class="is-pin-on">${ICONS.pin}</span><span class="is-pin-off">${ICONS.pinOff}</span></span>`:ICONS.pin}</button>`
      :'';
    const projHtml=(!hideProject&&project)
      ?`<span class="bot-recent-proj">${esc(project)}</span>`
      :'';
    const trailingMetaHtml=tagText
      ?`<span class="bot-recent-meta">${projHtml}<span class="bot-recent-tag${tagCls}">${esc(tagText)}</span></span>`
      :(ageText
        ?`<span class="bot-recent-meta">${projHtml}<span class="bot-recent-age">${esc(ageText)}</span></span>`
        :(projHtml?`<span class="bot-recent-meta is-hover-only">${projHtml}</span>`:''));
    return `<div class="bot-recent-row${isPinned?' is-pinned':''}" data-bot-key="recent-wrap:${it.kind}:${esc(it.id)}">`+
      `<button type="button" class="bot-recent-item${isSel?' is-active':''}${it.archived?' is-archived':''}${it.tone==='warn'&&!it.archived?' is-danger':''}" data-bot-key="recent:${it.kind}:${esc(it.id)}" data-cmd="${rowCmd}" data-key="${esc(it.id)}"${kindAttr} aria-current="${isSel?'true':'false'}" title="${esc(it.title)}" data-tip="${esc(it.title)}" data-tip-card="1" data-tip-meta="${esc(tipMeta)}" data-tip-snippet="${esc(it.excerpt||'')}" data-tip-ts="${esc(it.ts||'')}" data-tip-age="${esc(ageText)}" data-tip-status="${esc(fullStatus)}" data-tip-tone="${esc(it.archived?'archived':it.tone)}">`+
        `${glyphHtml}`+
        `<span class="bot-recent-title">${esc(it.title)}</span>`+
        `${trailingMetaHtml}`+
      `</button>${pinBtn}</div>`;
  };
  const list=sections.map(sec=>`<section class="bot-recent-sec" data-bot-key="history:${esc(sec.key)}">
    <div class="bot-recent-sec-head"><span>${esc(sec.label)}</span></div>
    <div class="bot-recent-rows">${sec.items.map(renderRow).join('')}</div>
  </section>`).join('');
  const more=all.length>visible.length
    ?`<button type="button" class="bot-recent-more" data-cmd="taskhistorymore">查看更多</button>`
    :'';
  return `<div id="botRecentTasks" class="bot-recent-list" role="region" aria-label="最近会话">
    ${list||`<p class="bot-recent-empty">${esc(tr('sidebar.recentsEmpty',{},'暂无最近会话'))}</p>`}
    ${more}
  </div>`;
}
function sbIsPriorityRow(it){
  return !it.archived&&(Number(it.pinned_at||0)>0||['warn','spin','run','cand','review'].includes(it.tone));
}
function orgTreeRows(orgId){
  const wantArch=Boolean(sbView?.archivedOnly);
  const archMatch=x=>wantArch?Boolean(x.archived_at):!x.archived_at;
  const lTasks=data.tasks.filter(t=>t.line===orgId&&archMatch(t));
  const lCands=data.candidates.filter(c=>c.line===orgId&&archMatch(c));
  const lThreads=(data.agent_threads||[]).filter(t=>t.line===orgId&&archMatch(t));
  const blocked=lTasks.filter(t=>t.status==='blocked').sort((a,b)=>(b.updated||b.created)-(a.updated||a.created)).map(t=>({kind:'task',id:t.id,orgId,title:_sbDisplayGoalTaskTitle(t),currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),excerpt:sbTaskExcerpt(t),tone:'warn',ts:t.updated||t.created,pinned_at:Number(t.pinned_at||0),archivable:true,archived:wantArch,bucket:0}));
  const active=lTasks.filter(t=>!['done','blocked'].includes(t.status)).sort((a,b)=>(b.updated||b.created)-(a.updated||a.created)).map(t=>{
    const tone=['running','publishing','remote'].includes(t.status)?'spin':(t.status==='paused'?'paused':(t.status==='waiting'?'waiting':'run'));
    return {kind:'task',id:t.id,orgId,title:_sbDisplayGoalTaskTitle(t),currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),excerpt:sbTaskExcerpt(t),tone,ts:t.updated||t.created,pinned_at:Number(t.pinned_at||0),archivable:['paused','waiting'].includes(t.status),archived:wantArch,bucket:1};
  });
  const cands=lCands.slice().sort((a,b)=>(b.created||0)-(a.created||0)).map(c=>({kind:'candidate',id:c.id,orgId,title:_sbDisplayGoalTaskTitle(c),excerpt:sbCandidateExcerpt(c),tone:'cand',ts:c.created,pinned_at:Number(c.pinned_at||0),archivable:true,archived:wantArch,bucket:2}));
  const doneReview=lTasks.filter(t=>t.status==='done'&&!t.acked_at).sort((a,b)=>(b.delivered_at||b.updated||0)-(a.delivered_at||a.updated||0)).map(t=>({kind:'task',id:t.id,orgId,title:_sbDisplayGoalTaskTitle(t),currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),excerpt:sbTaskExcerpt(t),tone:'review',ts:t.delivered_at||t.updated||t.created,pinned_at:Number(t.pinned_at||0),needsReview:true,archivable:true,archived:wantArch,bucket:3}));
  const doneAcked=lTasks.filter(t=>t.status==='done'&&t.acked_at).sort((a,b)=>(b.delivered_at||b.updated||0)-(a.delivered_at||a.updated||0)).map(t=>({kind:'task',id:t.id,orgId,title:_sbDisplayGoalTaskTitle(t),currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),excerpt:sbTaskExcerpt(t),tone:'ok',ts:t.delivered_at||t.updated||t.created,pinned_at:Number(t.pinned_at||0),archivable:true,archived:wantArch,bucket:4}));
  const threads=lThreads.slice().sort((a,b)=>(b.updated||b.created||0)-(a.updated||a.created||0)).map(t=>({kind:'thread',id:t.id,orgId,title:t.title,excerpt:sbThreadExcerpt(t),tone:'chat',ts:t.updated||t.created,pinned_at:Number(t.pinned_at||0),archivable:true,archived:wantArch,bucket:5}));
  let rows=[...blocked,...active,...cands,...doneReview,...doneAcked,...threads];
  if(sbView?.statusFilter==='attention')rows=rows.filter(r=>['warn','cand','review'].includes(r.tone));
  else if(sbView?.statusFilter==='active')rows=rows.filter(r=>['spin','run'].includes(r.tone));
  else if(sbView?.statusFilter==='threads')rows=rows.filter(r=>r.kind==='thread');
  if(sbView?.itemSort==='updated')rows.sort((a,b)=>(b.ts||0)-(a.ts||0));
  return rows;
}
function flatOrgTreeRows(){
  const filterLine=sbView?.projectFilter||'';
  const wantArch=Boolean(sbView?.archivedOnly);
  const archMatch=x=>wantArch?Boolean(x.archived_at):!x.archived_at;
  const lineMatch=x=>!filterLine||x.line===filterLine;
  const rows=[];
  for(const t of (data.tasks||[])){
    if(!archMatch(t)||!lineMatch(t))continue;
    const tone=_taskRowTone(t);
    const bucket=t.status==='blocked'?0:(!['done','blocked'].includes(t.status)?1:(t.status==='done'&&!t.acked_at?3:4));
    const ts=t.status==='done'?(t.delivered_at||t.updated||t.created):(t.updated||t.created);
    rows.push({
      kind:'task',id:t.id,orgId:t.line||'',title:_sbDisplayGoalTaskTitle(t),currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),excerpt:sbTaskExcerpt(t),tone,
      ts:Number(ts||0),pinned_at:Number(t.pinned_at||0),needsReview:t.status==='done'&&!t.acked_at,
      archivable:t.status==='done'||t.status==='blocked'||['paused','waiting'].includes(t.status),archived:wantArch,bucket,
    });
  }
  for(const c of (data.candidates||[])){
    if(!archMatch(c)||!lineMatch(c))continue;
    rows.push({
      kind:'candidate',id:c.id,orgId:c.line||'',title:_sbDisplayGoalTaskTitle(c),excerpt:sbCandidateExcerpt(c),tone:'cand',
      ts:Number(c.created||0),pinned_at:Number(c.pinned_at||0),archivable:true,archived:wantArch,bucket:2,
    });
  }
  for(const t of (data.agent_threads||[])){
    if(!archMatch(t))continue;
    if(filterLine&&t.line!==filterLine)continue;
    rows.push({
      kind:'thread',id:t.id,orgId:t.line||'',title:t.title,excerpt:sbThreadExcerpt(t),tone:'chat',
      ts:Number(t.updated||t.created||0),pinned_at:Number(t.pinned_at||0),archivable:true,archived:wantArch,bucket:5,
    });
  }
  const filtered=_applySbStatusFilter(rows);
  if(sbView?.itemSort==='status'){
    filtered.sort((a,b)=>(a.bucket-b.bucket)||((b.ts||0)-(a.ts||0)));
  }else{
    filtered.sort((a,b)=>(b.ts||0)-(a.ts||0));
  }
  return filtered;
}
function _taskRowTone(t){
  if(t.status==='blocked')return 'warn';
  if(t.status==='done')return t.acked_at?'ok':'review';
  return ['running','publishing','remote'].includes(t.status)?'spin':(t.status==='paused'?'paused':(t.status==='waiting'?'waiting':'run'));
}
function _applySbStatusFilter(rows){
  if(sbView?.statusFilter==='attention')return rows.filter(r=>['warn','cand','review'].includes(r.tone));
  if(sbView?.statusFilter==='active')return rows.filter(r=>['spin','run'].includes(r.tone));
  if(sbView?.statusFilter==='threads')return rows.filter(r=>r.kind==='thread');
  return rows;
}
function recentSidebarRows(){
  const rows=[];
  for(const t of (data.tasks||[])){
    if(t.archived_at)continue;
    const tone=_taskRowTone(t);
    const ts=t.status==='done'?(t.delivered_at||t.updated||t.created):(t.updated||t.created);
    rows.push({kind:'task',id:t.id,orgId:t.line||'',title:_sbDisplayGoalTaskTitle(t),currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),tone,ts:Number(ts||0),pinned_at:Number(t.pinned_at||0),needsReview:t.status==='done'&&!t.acked_at,archivable:t.status==='done'||t.status==='blocked'||['paused','waiting'].includes(t.status),archived:false});
  }
  for(const c of (data.candidates||[])){
    if(c.archived_at)continue;
    rows.push({kind:'candidate',id:c.id,orgId:c.line||'',title:_sbDisplayGoalTaskTitle(c),tone:'cand',ts:Number(c.created||0),pinned_at:Number(c.pinned_at||0),archivable:true,archived:false});
  }
  for(const t of (data.agent_threads||[])){
    if(t.archived_at)continue;
    rows.push({kind:'thread',id:t.id,orgId:t.line||'',title:t.title,tone:'chat',ts:Number(t.updated||t.created||0),pinned_at:Number(t.pinned_at||0),archivable:true,archived:false});
  }
  const filtered=_applySbStatusFilter(rows);
  filtered.sort((a,b)=>(b.ts||0)-(a.ts||0));
  return filtered;
}
function pinnedSidebarItems(){
  const rows=[];
  for(const t of (data.tasks||[])){
    if(t.archived_at||!t.pinned_at)continue;
    const tone=_taskRowTone(t);
    const ts=t.status==='done'?(t.delivered_at||t.updated||t.created):(t.updated||t.created);
    rows.push({kind:'task',id:t.id,orgId:t.line||'',title:_sbDisplayGoalTaskTitle(t),currentTitle:_sbDisplayGoalTaskTitle(t,t.current_title||''),tone,ts:Number(ts||0),pinned_at:Number(t.pinned_at||0),needsReview:t.status==='done'&&!t.acked_at,archivable:t.status==='done'||t.status==='blocked'||['paused','waiting'].includes(t.status),archived:false});
  }
  for(const c of (data.candidates||[])){
    if(c.archived_at||!c.pinned_at)continue;
    rows.push({kind:'candidate',id:c.id,orgId:c.line||'',title:_sbDisplayGoalTaskTitle(c),tone:'cand',ts:Number(c.created||0),pinned_at:Number(c.pinned_at||0),archivable:true,archived:false});
  }
  for(const t of (data.agent_threads||[])){
    if(t.archived_at||!t.pinned_at)continue;
    rows.push({kind:'thread',id:t.id,orgId:t.line||'',title:t.title,tone:'chat',ts:Number(t.updated||t.created||0),pinned_at:Number(t.pinned_at||0),archivable:true,archived:false});
  }
  const filtered=_applySbStatusFilter(rows);
  filtered.sort((a,b)=>(b.pinned_at||0)-(a.pinned_at||0));
  return filtered;
}
function sbStatusIcon(tone){
  if(tone==='ok'||tone==='paused')return '';
  if(tone==='review')return '<span class="sb-st sb-st-review"></span>';
  if(tone==='spin')return '<span class="sb-st sb-st-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>';
  if(tone==='run')return '<span class="sb-st sb-st-run" aria-hidden="true"><i></i><i></i><i></i><i></i></span>';
  const glyphs={
    waiting:'<circle cx="8" cy="8" r="5.5" stroke-width="1.5"/><path d="M8 5.2V8l2 1.2" stroke-width="1.5"/>',
    cand:'<circle cx="8" cy="8" r="5.5" stroke-width="1.6"/><circle cx="8" cy="8" r="2" fill="currentColor" stroke="none"/>',
    warn:'<circle cx="8" cy="8" r="6" fill="currentColor" fill-opacity="0.18" stroke-width="1.5"/><path d="M8 4.8v3.6M8 11h.01" stroke-width="1.75"/>',
  };
  const body=glyphs[tone];
  if(!body)return '';
  return `<span class="sb-st sb-st-${esc(tone)}"><svg class="sb-st-svg" viewBox="0 0 16 16" aria-hidden="true">${body}</svg></span>`;
}
function renderSbPinBtn(kind,id,title,pinnedAt,{cls='sb-row-act'}={}){
  const isPinned=Number(pinnedAt||0)>0;
  const pinLabel=isPinned
    ?viewUiText('取消置顶')
    :(kind==='line'?'置顶项目':(kind==='thread'?'置顶会话':(kind==='candidate'?'置顶条目':'置顶任务')));
  const stateCls=isPinned?'is-unpin is-pinned':'is-pin';
  return `<button type="button" class="${cls} ${stateCls}" data-cmd="togglepin" data-key="${esc(kind)}:${esc(id)}" data-tip="${esc(pinLabel)}" data-tip-pos="top" aria-label="${esc(pinLabel)} ${esc(title)}" aria-pressed="${isPinned}">${isPinned?ICONS.pinOff:ICONS.pin}</button>`;
}
function renderSbTreeRow(it,orgTitle,selItemId,opts={}){
  const isThread=it.kind==='thread';
  const isSel=isThread?(page==='agent'&&activeThread?.id===it.id):(selItemId===it.id);
  const toneLabel=isThread?viewUiText('会话'):(({warn:viewUiText('需处理'),spin:viewUiText('推进中'),run:viewUiText('排队中'),paused:viewUiText('已停止'),waiting:viewUiText('等待中'),cand:viewUiText('待确认'),review:viewUiText('待验收'),ok:viewUiText('已交付')})[it.tone]||viewUiText('任务'));
  const stopBtn=(it.kind==='task'&&!it.archived&&['spin','run'].includes(it.tone))
    ?`<button type="button" class="sb-row-act is-stop" data-cmd="stoptask" data-key="${esc(it.id)}" data-tip="停止执行" data-tip-pos="top" aria-label="${viewUiText('停止')} ${esc(it.title)}">${ICONS.stopCircle}</button>`
    :'';
  const pinBtn=!it.archived?renderSbPinBtn(it.kind,it.id,it.title,it.pinned_at):'';
  const archBtn=(opts.context!=='pinned'&&!it.archived&&it.archivable)
    ?`<button type="button" class="sb-row-act" data-cmd="archive" data-key="${it.kind}:${esc(it.id)}" data-tip="归档并隐藏" data-tip-pos="top" aria-label="${viewUiText('归档')} ${esc(it.title)}">${ICONS.archive}</button>`
    :'';
  const restoreBtn=it.archived
    ?`<button type="button" class="sb-row-act is-always" data-cmd="unarchive" data-key="${it.kind}:${esc(it.id)}" data-tip="恢复显示" data-tip-pos="top" aria-label="${viewUiText('恢复')} ${esc(it.title)}">${ICONS.restore}</button>`
    :'';
  const moreBtn=`<button type="button" class="sb-row-act ${it.archived?'is-always':''}" data-cmd="itemmenu" data-key="${it.kind}:${esc(it.id)}" data-tip="${viewUiText('更多操作')}" data-tip-pos="top" aria-label="${viewUiText('更多操作')} ${esc(it.title)}" aria-haspopup="menu" aria-expanded="false">${ICONS.moreVertical}</button>`;
  const actBtns=`<div class="sb-row-acts ${it.archived?'is-always':''}">${stopBtn}${pinBtn}${archBtn}${restoreBtn}${moreBtn}</div>`;
  const leadIcon=`<span class="sb-tree-lead" aria-hidden="true">${isThread?'':sbStatusIcon(it.tone)}</span>`;
  const rowCmd=isThread?'thread':'session';
  const rowKey=isThread?esc(it.id):`${it.kind}:${esc(it.id)}`;
  const rowStableKey=isThread?`thread:${it.id}`:`session:${it.kind}:${it.id}`;
  const tipMeta=(it.currentTitle&&it.currentTitle!==it.title)?`${orgTitle} · 当前：${it.currentTitle}`:orgTitle;
  return `<div class="sb-tree-row ${it.archived?'is-archived':''} ${isSel?'is-active':''}" data-sb-row-key="${esc(rowStableKey)}" data-pinned="${it.pinned_at?'1':'0'}">`+
    `<button type="button" class="sb-tree-item ${isSel?'active':''}" data-cmd="${rowCmd}" data-key="${rowKey}" aria-label="${esc(it.title)} · ${esc(toneLabel)}" data-tip="${esc(it.title)}" data-tip-card="1" data-tip-meta="${esc(tipMeta)}" data-tip-ts="${esc(it.ts||'')}" data-tip-age="${esc(relativeTime(it.ts))}" data-tip-status="${esc(toneLabel)}" data-tip-tone="${esc(it.tone)}">`+
      leadIcon+
      `<span class="sb-tree-title truncate">${esc(it.title)}</span>`+
      `<span class="sb-tree-age">${esc(relativeTime(it.ts))}</span>`+
    `</button>${actBtns}</div>`;
}
function renderSbFeedRow(it,orgTitle,selItemId){
  const isThread=it.kind==='thread';
  const isSel=isThread?(page==='agent'&&activeThread?.id===it.id):(selItemId===it.id);
  const toneLabel=isThread?viewUiText('会话'):(({warn:viewUiText('需处理'),spin:viewUiText('推进中'),run:viewUiText('排队中'),paused:viewUiText('已停止'),waiting:viewUiText('等待中'),cand:viewUiText('待确认'),review:viewUiText('待验收'),ok:viewUiText('已交付')})[it.tone]||viewUiText('任务'));
  const stopBtn=(it.kind==='task'&&!it.archived&&['spin','run'].includes(it.tone))
    ?`<button type="button" class="sb-row-act is-stop" data-cmd="stoptask" data-key="${esc(it.id)}" data-tip="停止执行" data-tip-pos="top" aria-label="${viewUiText('停止')} ${esc(it.title)}">${ICONS.stopCircle}</button>`
    :'';
  const pinBtn=!it.archived?renderSbPinBtn(it.kind,it.id,it.title,it.pinned_at):'';
  const archBtn=(!it.archived&&it.archivable)
    ?`<button type="button" class="sb-row-act" data-cmd="archive" data-key="${it.kind}:${esc(it.id)}" data-tip="归档并隐藏" data-tip-pos="top" aria-label="${viewUiText('归档')} ${esc(it.title)}">${ICONS.archive}</button>`
    :'';
  const restoreBtn=it.archived
    ?`<button type="button" class="sb-row-act is-always" data-cmd="unarchive" data-key="${it.kind}:${esc(it.id)}" data-tip="恢复显示" data-tip-pos="top" aria-label="${viewUiText('恢复')} ${esc(it.title)}">${ICONS.restore}</button>`
    :'';
  const moreBtn=`<button type="button" class="sb-row-act ${it.archived?'is-always':''}" data-cmd="itemmenu" data-key="${it.kind}:${esc(it.id)}" data-tip="${viewUiText('更多操作')}" data-tip-pos="top" aria-label="${viewUiText('更多操作')} ${esc(it.title)}" aria-haspopup="menu" aria-expanded="false">${ICONS.moreVertical}</button>`;
  const actBtns=`<div class="sb-row-acts ${it.archived?'is-always':''}">${stopBtn}${pinBtn}${archBtn}${restoreBtn}${moreBtn}</div>`;
  const stIcon=isThread?'':sbStatusIcon(it.tone);
  const trailHtml=stIcon
    ?`<span class="sb-feed-trail" aria-hidden="true">${stIcon}</span>`
    :(Number(it.pinned_at||0)>0?`<span class="sb-feed-trail is-pin" aria-hidden="true">${ICONS.pin}</span>`:'');
  const rowCmd=isThread?'thread':'session';
  const rowKey=isThread?esc(it.id):`${it.kind}:${esc(it.id)}`;
  const rowStableKey=isThread?`thread:${it.id}`:`session:${it.kind}:${it.id}`;
  const ageText=relativeTime(it.ts);
  const snippetText=it.excerpt||'';
  const tipMeta=(it.currentTitle&&it.currentTitle!==it.title)?`${orgTitle} · 当前：${it.currentTitle}`:orgTitle;
  return `<div class="sb-tree-row sb-feed-row ${it.archived?'is-archived':''} ${isSel?'is-active':''}" data-sb-row-key="${esc(rowStableKey)}" data-pinned="${it.pinned_at?'1':'0'}">`+
    `<button type="button" class="sb-tree-item sb-feed-item ${isSel?'active':''}" data-cmd="${rowCmd}" data-key="${rowKey}" aria-label="${esc(it.title)} · ${esc(toneLabel)}" data-tip="${esc(it.title)}" data-tip-card="1" data-tip-meta="${esc(tipMeta)}" data-tip-snippet="${esc(snippetText)}" data-tip-ts="${esc(it.ts||'')}" data-tip-age="${esc(ageText)}" data-tip-status="${esc(toneLabel)}" data-tip-tone="${esc(it.tone)}">`+
      `<span class="sb-tree-title sb-feed-title truncate">${esc(it.title)}</span>`+
      trailHtml+
    `</button>${actBtns}</div>`;
}
function sbFeedGroupHeader(label,actsHtml=''){
  return `<div class="sb-section-label sb-feed-group-head">`+
    `<span class="sb-feed-group-title">${esc(label)}</span>`+
    `${actsHtml?`<div class="sb-sec-acts">${actsHtml}</div>`:''}`+
  `</div>`;
}
function sbSectionHeader(secKey,label,{collapsed=false,count=0,actsHtml=''}={}){
  return `<div class="sb-section-label">`+
    `<button type="button" class="sb-sec-toggle ${collapsed?'is-collapsed':''}" data-cmd="togglesbsec" data-key="${esc(secKey)}" aria-expanded="${!collapsed}">`+
      `<span>${esc(label)}</span>${ICONS.chevronDown}`+
    `</button>`+
    `${actsHtml?`<div class="sb-sec-acts">${actsHtml}</div>`:(collapsed&&count?`<span class="sb-org-count">${count}</span>`:'')}`+
  `</div>`;
}
function resolveActiveSidebarTarget(overrideCmd,overrideKey){
  let cmd=overrideCmd||'';
  let key=overrideKey||'';
  let id='';
  let orgId='';
  let archived=false;
  if(cmd){
    if(cmd==='thread'){
      id=String(key||'');
      const th=(data?.agent_threads||[]).find(x=>String(x.id)===id);
      orgId=String(th?.line||'');
      archived=Boolean(th?.archived_at);
    }else if(cmd==='session'){
      const [,...rest]=String(key||'').split(':');
      id=rest.join(':');
      const obj=(data?.tasks||[]).find(x=>String(x.id)===id)||(data?.candidates||[]).find(x=>String(x.id)===id);
      orgId=String(obj?.line||'');
      archived=Boolean(obj?.archived_at);
    }
  }else if(page==='agent'&&activeThread&&!activeThread.isDraft&&activeThread.id){
    id=String(activeThread.id);
    cmd='thread';
    key=id;
    orgId=String(activeThread.line||'');
    archived=Boolean(activeThread.archived_at);
  }else if(page==='session'&&sessionTarget?.id){
    id=String(sessionTarget.id);
    const kind=sessionTarget.kind||'task';
    cmd=kind==='thread'?'thread':'session';
    key=cmd==='thread'?id:`${kind}:${id}`;
    const obj=(data?.tasks||[]).find(x=>String(x.id)===id)||(data?.candidates||[]).find(x=>String(x.id)===id);
    orgId=String(obj?.line||'');
    archived=Boolean(obj?.archived_at);
  }else if(page==='office'&&typeof officeState!=='undefined'&&officeState?.selected?.id){
    id=String(officeState.selected.id);
    const kind=officeState.selected.kind||'task';
    cmd='session';
    key=`${kind}:${id}`;
    const obj=(data?.tasks||[]).find(x=>String(x.id)===id)||(data?.candidates||[]).find(x=>String(x.id)===id);
    orgId=String(obj?.line||'');
    archived=Boolean(obj?.archived_at);
  }
  return {hasItem:Boolean(cmd&&id),cmd,key,id,orgId,archived};
}
function renderOrgGroup(l,{getOrgRows,autoCollapseEmpty,DEFAULT_ORG_VISIBLE,matchesActiveRow,selItemId,activeTarget,archVisibleActive=false,inPinned=false}){
  const rows=getOrgRows(l.id);
  const openCount=rows.filter(r=>r.tone!=='ok'&&r.tone!=='chat').length;
  const autoCollapsed=autoCollapseEmpty&&rows.length===0&&line!==l.id&&!manualOrgToggle.has(l.id);
  const isOpen=!collapsedOrgs.has(l.id)&&!autoCollapsed;
  const showAll=expandedOrgLists.has(l.id);
  const limit=showAll?40:DEFAULT_ORG_VISIBLE;
  let visible=rows.slice(0,limit);
  if(!showAll&&rows.length>limit){
    const actIdx=rows.findIndex(matchesActiveRow);
    if(actIdx>=limit)visible=[...visible,rows[actIdx]];
  }
  const hasVisibleActiveChild=Boolean(isOpen&&activeTarget?.hasItem&&visible.some(matchesActiveRow));
  const effectiveOrgId=activeTarget?.hasItem?activeTarget.orgId:(line||'');
  const isHeadActive=Boolean(effectiveOrgId&&l.id===effectiveOrgId&&(!activeTarget?.hasItem||(!hasVisibleActiveChild&&!archVisibleActive)));
  const orgTitle=lineName(l.id);
  const ctx=l.context||{};
  const branchChip=ctx.root_path&&ctx.path_exists===false
    ?`<span class="sb-org-branch is-missing" title="目录不可达：${esc(ctx.root_path)}">!</span>`
    :'';
  const itemsHtml=visible.map(it=>renderSbTreeRow(it,orgTitle,selItemId)).join('');
  const moreBtn=rows.length>DEFAULT_ORG_VISIBLE
    ?(showAll
      ?`<button type="button" class="sb-more-btn" data-cmd="moreorg" data-key="${esc(l.id)}" data-more-state="expanded">${viewUiText('收起')}</button>`
      :`<button type="button" class="sb-more-btn" data-cmd="moreorg" data-key="${esc(l.id)}" data-more-state="collapsed">${viewUiText('查看全部')} (${rows.length})</button>`)
    :'';
  const isPinnedOrg=Number(l.pinned_at||0)>0;
  const pinOrgBtn=renderSbPinBtn('line',l.id,l.name,l.pinned_at,{cls:'sb-org-act'});
  return `<div class="sb-org-group ${line===l.id?'is-scoped':''} ${isOpen?'is-open':'is-collapsed'} ${inPinned?'is-pinned':''}" data-org-group="${esc(l.id)}" data-pinned="${isPinnedOrg?'1':'0'}">`+
    `<div class="sb-org-head ${isHeadActive?'is-active':''} ${isOpen?'is-open':'is-collapsed'}" data-pinned="${isPinnedOrg?'1':'0'}">`+
      `<button type="button" class="sb-org-toggle" data-cmd="toggleorg" data-key="${esc(l.id)}" aria-expanded="${isOpen}" aria-label="${isOpen?'折叠':viewUiText('展开')}${esc(l.name)}" data-tip="${isOpen?'折叠项目':'展开项目'}" data-tip-pos="right">${isOpen?ICONS.folderOpen:ICONS.folder}</button>`+
      `<button type="button" class="sb-org-btn ${isHeadActive?'active':''}" data-cmd="org" data-key="${esc(l.id)}">`+
        `<span class="sb-org-name truncate">${esc(l.name)}</span>`+
        `${branchChip}${openCount?`<span class="sb-org-count">${openCount}</span>`:''}`+
      `</button>`+
      `<div class="sb-org-acts">`+
        pinOrgBtn+
        `<button type="button" class="sb-org-act" data-cmd="orgmenu" data-key="${esc(l.id)}" data-tip="${viewUiText('更多操作')}" data-tip-pos="top" aria-label="${esc(l.name)} ${viewUiText('更多操作')}">${ICONS.moreVertical}</button>`+
        `<button type="button" class="sb-org-act" data-cmd="orgnewthread" data-key="${esc(l.id)}" data-tip="在此项目下新建会话" data-tip-pos="top" aria-label="在 ${esc(l.name)} 下新建会话">${ICONS.plus}</button>`+
      `</div>`+
    `</div>`+
    (isOpen?`<div class="sb-org-items">${itemsHtml||`<div class="sb-empty-hint">${viewUiText('暂无任务')}</div>`}${moreBtn}</div>`:'')+
    `</div>`;
}
let _desktopTitlebarSlot=null;
let _botTitlebarResizeObserver;
let _botTitlebarBoundsRaf=0;
let _taskIslandCacheVersion=0;
let _taskIslandSnapCache=new Map();
function bumpTaskIslandSnapshotCache(){
  _taskIslandCacheVersion++;
  _taskIslandSnapCache.clear();
}
function getActiveTitlebarClusterBotId(){
  if(typeof page==='undefined'||(page!=='bot'&&page!=='today'))return '';
  if(typeof botState==='undefined'||!botState||botState.rightMode!=='chat')return '';
  const members=Array.isArray(botState.workspace?.bot_group?.members)
    ?botState.workspace.bot_group.members
    :(Array.isArray(data?.bot?.members)?data.bot.members:(Array.isArray(data?.bot_group?.members)?data.bot_group.members:[]));
  if(!members.some(m=>m&&!m.is_master&&m.id!=='master'))return '';
  return String(botState.activeBotId||'master').trim()||'master';
}
if(typeof window!=='undefined'){
  window.getActiveTitlebarClusterBotId=getActiveTitlebarClusterBotId;
}
function _syncTaskIslandSurfaceTone(barEl){
  if(typeof document==='undefined')return false;
  let dark=false;
  if(typeof _isTaskIslandDarkSurface==='function'){
    dark=_isTaskIslandDarkSurface();
  }else if(document.documentElement?.dataset?.theme==='dark'){
    dark=true;
  }else if(typeof page!=='undefined'&&(page==='session'||page==='agent')){
    dark=document.documentElement?.dataset?.bubbleSkin==='codex'
      ||Boolean(document.querySelector('#workspace .session-shell.skin-codex, #workspace .agent-workspace.skin-codex'));
  }
  const tb=barEl||document.getElementById('appTitlebar');
  if(tb&&tb.classList.contains('is-dark-surface')!==dark)tb.classList.toggle('is-dark-surface',dark);
  return dark;
}
function _islandClipText(raw,limit=18){
  const txt=String(raw||'').replace(/\s+/g,' ').trim();
  if(!txt||txt.length<=limit)return txt;
  return txt.slice(0,Math.max(1,limit-1)).trimEnd()+'…';
}
function _islandAttentionSig(kind,obj){
  if(!obj)return '';
  if(kind==='candidate'){
    return `pending:${Number(obj.version||1)}:${Number(obj.created||0)}`;
  }
  if(kind==='workflow_gate'){
    const nk=String(obj.node_id||obj.node_title||'').trim();
    return `pending:${nk}:${Number(obj.started_at||0)}`;
  }
  return `${String(obj.status||'').trim()}:${Number(obj.revision||0)}:${Number(obj.updated||0)}:${String(obj.reason||'').trim().slice(0,80)}`;
}
function _islandIsAttentionSeen(stateObj,kind,id,obj){
  const key=`${kind}:${id}`;
  const sig=_islandAttentionSig(kind,obj);
  if(!sig)return false;
  const serverSig=stateObj?.notch_seen&&typeof stateObj.notch_seen==='object'?String(stateObj.notch_seen[key]||''):'';
  if(serverSig&&serverSig===sig)return true;
  if(typeof notchSeenRecent!=='undefined'&&notchSeenRecent&&notchSeenRecent.get(key)===sig)return true;
  return false;
}
function getInAppTaskIslandSnapshot(stateObj,opts={}){
  const st=stateObj||(typeof data!=='undefined'?data:null);
  const filterBotId=String(opts?.botId||'').trim();
  const scopeKey=filterBotId||'__all__';
  const rawFlash=(typeof _taskIslandFlash!=='undefined'&&_taskIslandFlash&&_taskIslandFlash.text)?_taskIslandFlash:null;
  let flash=rawFlash;
  if(flash&&filterBotId){
    let fOwner=String(flash.ownerBotId||'').trim();
    if(!fOwner&&flash.taskId&&st){
      const fTask=(Array.isArray(st.tasks)?st.tasks:[]).find(x=>x&&String(x.id)===String(flash.taskId));
      const fCand=!fTask?(Array.isArray(st.candidates)?st.candidates:[]).find(x=>x&&String(x.id)===String(flash.taskId)):null;
      if(fTask||fCand){
        fOwner=String((fTask||fCand).effective_owner_bot_id||(fTask||fCand).owner_bot_id||'master').trim()||'master';
      }
    }
    if(fOwner&&fOwner!==filterBotId)flash=null;
    else if(!fOwner&&filterBotId!=='master')flash=null;
  }
  const physicalNotchEnabled=st?.notch_pet?st.notch_pet.enabled!==false:true;
  if(!st){
    return {
      attention:[],review:[],running:[],
      attnCount:0,reviewCount:0,runCount:0,totalCount:0,
      flash,physicalNotchEnabled,hasActivity:Boolean(flash),
    };
  }
  const seenSize=typeof notchSeenRecent!=='undefined'&&notchSeenRecent?notchSeenRecent.size:0;
  const c=_taskIslandSnapCache.get(scopeKey);
  if(c&&c.st===st&&c.flash===flash&&c.ver===_taskIslandCacheVersion&&c.seenSize===seenSize&&c.notchSeen===st.notch_seen&&c.physicalNotchEnabled===physicalNotchEnabled){
    return c.snap;
  }
  const matchOwner=item=>{
    if(!filterBotId)return true;
    const eff=String(item?.effective_owner_bot_id||item?.owner_bot_id||'master').trim()||'master';
    return eff===filterBotId;
  };
  const tasks=Array.isArray(st.tasks)?st.tasks:[];
  const cands=Array.isArray(st.candidates)?st.candidates:[];
  const gates=(filterBotId&&filterBotId!=='master')?[]:(Array.isArray(st.pending_workflow_gates)?st.pending_workflow_gates:[]);
  const attention=[];
  const review=[];
  const running=[];
  const seenDaemonIds=new Set();
  for(const t of tasks){
    if(!t||!matchOwner(t))continue;
    if(Array.isArray(t.daemons)){
      const tTitle=String(t.current_title||t.title||t.id);
      for(const dm of t.daemons){
        if(!dm||!dm.id||dm.status!=='running'||seenDaemonIds.has(dm.id))continue;
        seenDaemonIds.add(dm.id);
        const bad=dm.health_ok===false&&Number(dm.health_fail_count||0)>=1;
        const dmSub=[t.archived_at?'已归档任务':'',dm.pid?`PID ${Number(dm.pid)}`:'',tTitle].filter(Boolean).join(' · ');
        (bad?attention:running).push({
          id:String(t.id),daemonId:String(dm.id),daemonPid:Number(dm.pid||0),daemonHealthBad:bad,
          kind:'daemon',bucket:bad?'attention':'running',
          status:bad?'blocked':'running',
          tag:bad?'常驻异常':'常驻',
          title:String(dm.label||dm.id),
          sub:dmSub,
          line:String(t.line||''),agent:'',
          updatedAt:Number(dm.started_at||t.updated||t.created||0),
        });
      }
    }
    if(t.archived_at)continue;
    const status=String(t.status||'');
    const rsn=String(t.reason||'').trim();
    const isWaitApproval=status==='waiting'&&(rsn==='plan_confirm'||rsn==='agent_question');
    if(status==='blocked'||isWaitApproval){
      if(_islandIsAttentionSeen(st,'task',t.id,t))continue;
      const tag=status==='blocked'?'需接管':(rsn==='plan_confirm'?'待批准':viewUiText('等你回答'));
      const sub=status==='blocked'
        ?(t.takeover?.summary||t.reason||'等待你的确认或补充信息')
        :(rsn==='plan_confirm'?'执行方案待批准 · 点击审批':'等待你的答复 · 点击回复');
      attention.push({
        id:String(t.id),kind:'task',bucket:'attention',
        status:status==='blocked'?'blocked':'pending',
        tag,title:String(t.current_title||t.title||viewUiText('未命名任务')),
        sub:String(sub||''),line:String(t.line||''),agent:String(t.agent||''),
        updatedAt:Number(t.updated||t.created||0),
      });
    }else if(status==='done'&&!t.acked_at){
      review.push({
        id:String(t.id),kind:'task',bucket:'review',status:'review',
        tag:viewUiText('新交付'),title:String(t.current_title||t.title||viewUiText('未命名任务')),
        sub:'已完成 · 点击查看交付',line:String(t.line||''),agent:String(t.agent||''),
        updatedAt:Number(t.delivered_at||t.updated||t.created||0),
      });
    }else if(status==='running'||status==='publishing'||status==='queued'||(status==='waiting'&&!isWaitApproval)){
      running.push({
        id:String(t.id),kind:'task',bucket:'running',
        status:status==='queued'?'queued':'running',
        tag:status==='queued'?viewUiText('排队中'):viewUiText('执行中'),
        title:String(t.current_title||t.title||viewUiText('未命名任务')),
        sub:status==='queued'?'排队等待执行':'正在推进任务…',
        line:String(t.line||''),agent:String(t.agent||''),
        updatedAt:Number(t.run_started_at||t.updated||t.created||0),
      });
    }
  }
  for(const c of cands){
    if(!c||c.archived_at||(c.status&&c.status!=='pending')||!matchOwner(c))continue;
    if(_islandIsAttentionSeen(st,'candidate',c.id,c))continue;
    attention.push({
      id:String(c.id),kind:'candidate',bucket:'attention',status:'pending',
      tag:viewUiText('待审批'),title:String(c.title||'未命名草案'),
      sub:'待审批 · 点击拍板派工',line:String(c.line||''),agent:String(c.agent||''),
      updatedAt:Number(c.created||0),
    });
  }
  for(const g of gates){
    if(!g)continue;
    const gid=`${g.workflow_id||''}:${g.run_id||''}`;
    if(_islandIsAttentionSeen(st,'workflow_gate',gid,g))continue;
    const wfName=String(g.workflow_name||'自定义流程');
    const nodeTitle=String(g.node_title||'人工审核');
    attention.push({
      id:gid,kind:'workflow_gate',bucket:'attention',status:'pending',
      tag:'待放行',title:`${wfName} · ${nodeTitle}`,
      sub:String(g.gate_prompt||'等待人工审核放行'),line:String(g.line||''),agent:'',
      updatedAt:Number(g.started_at||0),
    });
  }
  attention.sort((a,b)=>(a.status==='blocked'?0:1)-(b.status==='blocked'?0:1)||(b.updatedAt-a.updatedAt));
  review.sort((a,b)=>b.updatedAt-a.updatedAt);
  running.sort((a,b)=>(a.status==='queued'?1:0)-(b.status==='queued'?1:0)||(b.updatedAt-a.updatedAt));
  const attnCount=attention.length;
  const reviewCount=review.length;
  const runCount=running.length;
  const totalCount=attnCount+reviewCount+runCount;
  const snap={
    attention,review,running,
    attnCount,reviewCount,runCount,totalCount,
    flash,physicalNotchEnabled,
    hasActivity:totalCount>0||Boolean(flash),
  };
  _taskIslandSnapCache.set(scopeKey,{st,flash,ver:_taskIslandCacheVersion,seenSize,notchSeen:st.notch_seen,physicalNotchEnabled,snap});
  return snap;
}
function _renderTaskIslandTriggerHtml(snap,{inCluster=false,islandOpen=false}={}){
  if(!snap)return '';
  const flash=snap.flash;
  const showFlashDetails=Boolean(flash&&flash.tone==='warn'&&flash.showDetails!==false);
  const clsBase=inCluster?'tb-island-trigger':'tb-island-pill';
  const shimmerCls=flash?(flash.seq%2?' is-shimmer-a':' is-shimmer-b'):'';
  const flashCls=flash?` is-flashing is-tone-${flash.tone==='warn'?'warn':'ok'}${shimmerCls}`:'';
  const deliveryCls=snap.reviewCount>0&&(!flash||flash.tone!=='warn')?' is-has-delivery':'';
  const openCls=islandOpen?' is-open':'';
  const tipParts=[];
  if(snap.attnCount)tipParts.push(`${snap.attnCount} ${viewUiText('待处理')}`);
  if(snap.reviewCount)tipParts.push(`${snap.reviewCount} ${viewUiText('新交付')}`);
  if(snap.runCount)tipParts.push(`${snap.runCount} ${viewUiText('进行中')}`);
  const tip=showFlashDetails
    ?`${flash.fullTitle||flash.text}（点击立即查看）`
    :globalThis.ApliotI18n?.getLocale?.() === 'en' ? `Task activity: ${tipParts.join(' · ') || 'View status'}` : `任务动态：${tipParts.join(' · ')||'查看任务状态'}`;
  const flashAttrs=showFlashDetails&&flash.taskId
    ?` data-island-flash-id="${esc(flash.taskId)}" data-island-flash-kind="${esc(flash.kind||'task')}"`
    :'';
  let inner='';
  if(showFlashDetails){
    inner=`<span class="tb-island-flash-wrap"><i class="tb-island-dot is-warn" aria-hidden="true"></i><span class="tb-island-flash-txt">${esc(flash.text)}</span><span class="tb-island-flash-cta">查看</span></span>`;
  }else{
    const chips=[];
    if(snap.attnCount){
      chips.push(`<span class="tb-island-chip is-warn"><i class="tb-island-dot is-warn" aria-hidden="true"></i><span>${snap.attnCount}${!snap.reviewCount?`<span class="tb-island-lbl"> ${viewUiText('待处理')}</span>`:''}</span></span>`);
    }
    if(snap.reviewCount){
      chips.push(`<span class="tb-island-chip is-ok"><i class="tb-island-dot is-ok" aria-hidden="true"></i><span>${snap.reviewCount}<span class="tb-island-lbl"> ${viewUiText('新交付')}</span></span></span>`);
    }
    if(snap.runCount){
      chips.push(`<span class="tb-island-chip is-run"><i class="tb-island-dot is-run" aria-hidden="true"></i><span>${snap.runCount}${!snap.attnCount&&!snap.reviewCount?`<span class="tb-island-lbl"> ${viewUiText('运行中')}</span>`:''}</span></span>`);
    }
    if(!chips.length&&flash){
      chips.push(`<span class="tb-island-chip is-ok"><i class="tb-island-dot is-ok" aria-hidden="true"></i><span>${viewUiText('新交付')}</span></span>`);
    }
    inner=chips.join('')||'<span class="tb-island-chip"><i class="tb-island-dot is-idle" aria-hidden="true"></i><span>任务动态</span></span>';
  }
  return `<button type="button" id="apTaskIslandTrigger" class="${clsBase}${flashCls}${deliveryCls}${openCls}" data-cmd="taskisland"${flashAttrs} data-tip="${esc(tip)}" data-tip-pos="bottom" aria-label="${esc(tip)}" aria-expanded="${islandOpen}" aria-haspopup="dialog">${inner}</button>`;
}
function _setBarCssProp(target,name,val){
  if(target.style.getPropertyValue(name)===(val??''))return;
  if(val===null)target.style.removeProperty(name);
  else target.style.setProperty(name,val);
}
function _updateBotTitlebarBounds(bar){
  if(!bar||!bar.isConnected)return;
  // Batch ALL layout reads before any style writes (zero forced synchronous reflow).
  const bounds=zoomedRect(bar);
  if(!bounds.width)return;
  const navEl=bar.querySelector('.tb-nav-group');
  const actionsEl=bar.querySelector('.tb-right-wrap');
  if(!navEl||!actionsEl)return;
  const nav=zoomedRect(navEl);
  const actions=zoomedRect(actionsEl);
  if(!actions.width)return;
  const crumbEl=bar.querySelector('.tb-main-slot > .tb-crumb');
  const clusterEl=crumbEl?crumbEl.querySelector(':scope > .tb-island-cluster'):null;
  const hasBotCenter=Boolean(clusterEl||(crumbEl&&crumbEl.querySelector(':scope > .bot-tb-pill')));
  const islandSlot=bar.querySelector(':scope > #tbIslandCenter:not([hidden])');
  const pillEl=islandSlot?islandSlot.querySelector('#apTaskIslandTrigger'):null;
  const pillRect=pillEl?zoomedRect(pillEl):null;
  const crumbRect=islandSlot&&crumbEl?zoomedRect(crumbEl):null;

  const start=Math.round(nav.right-bounds.left+8);
  const end=Math.round(bounds.right-actions.left+8);
  const centerInset=Math.max(start,end);

  // Write custom properties directly onto target sub-elements so #appTitlebar
  // does not invalidate styles across all sibling slots & buttons.
  if(hasBotCenter&&crumbEl){
    const minTitleWidth=clusterEl?220:88;
    const bStart=Math.max(start,Math.min(centerInset,Math.round(bounds.width-end-minTitleWidth)));
    const bEnd=Math.max(end,Math.min(centerInset,Math.round(bounds.width-start-minTitleWidth)));
    _setBarCssProp(crumbEl,'--bot-titlebar-start',`${bStart}px`);
    _setBarCssProp(crumbEl,'--bot-titlebar-end',`${bEnd}px`);
  }else if(crumbEl){
    _setBarCssProp(crumbEl,'--bot-titlebar-start',null);
    _setBarCssProp(crumbEl,'--bot-titlebar-end',null);
  }
  if(islandSlot){
    const minCrumbWidth=96;
    const minIslandWidth=140;
    const maxStart=Math.floor(bounds.width-end-minIslandWidth);
    // Keep room for the project and some title text when side panels squeeze the center.
    const crumbStart=crumbRect?Math.ceil(crumbRect.left-bounds.left+minCrumbWidth):start;
    const islandStart=Math.max(start,Math.min(crumbStart,maxStart));
    const islandInset=Math.max(islandStart,end);
    const iStart=Math.max(islandStart,Math.min(islandInset,maxStart));
    const iEnd=Math.max(end,Math.min(islandInset,Math.floor(bounds.width-islandStart-minIslandWidth)));
    _setBarCssProp(islandSlot,'--island-titlebar-start',`${iStart}px`);
    _setBarCssProp(islandSlot,'--island-titlebar-end',`${iEnd}px`);
    if(pillRect&&pillRect.width&&crumbRect&&crumbEl){
      const slotW=Math.max(0,bounds.width-iStart-iEnd);
      const pillW=Math.min(pillRect.width,slotW);
      const predPillLeft=bounds.left+iStart+Math.max(0,(slotW-pillW)/2);
      const maxCrumb=Math.max(0,Math.floor(predPillLeft-crumbRect.left-12));
      _setBarCssProp(crumbEl,'--island-crumb-max-w',`${maxCrumb}px`);
    }else if(crumbEl){
      _setBarCssProp(crumbEl,'--island-crumb-max-w',null);
    }
  }else if(crumbEl){
    _setBarCssProp(crumbEl,'--island-crumb-max-w',null);
  }
}
function _scheduleBotTitlebarBounds(bar){
  if(typeof requestAnimationFrame!=='function'){
    _updateBotTitlebarBounds(bar);
    return;
  }
  if(_botTitlebarBoundsRaf)return;
  _botTitlebarBoundsRaf=requestAnimationFrame(()=>{
    _botTitlebarBoundsRaf=0;
    _updateBotTitlebarBounds(bar);
  });
}
function _syncBotTitlebarBounds(bar,layoutChanged){
  const crumbEl=bar.querySelector('.tb-main-slot > .tb-crumb');
  const needsCenter=Boolean(
    bar.classList.contains('has-bot-pill')
    ||bar.classList.contains('has-bot-cluster')
    ||bar.classList.contains('has-center-island')
  );
  const missingIslandBound=Boolean(
    bar.classList.contains('has-center-island')
    &&crumbEl
    &&!crumbEl.style.getPropertyValue('--island-crumb-max-w')
  );
  if(!layoutChanged&&!missingIslandBound)return;
  if(!needsCenter){
    _botTitlebarResizeObserver?.disconnect();
    bar._tbObservedTargets=null;
    if(crumbEl){
      _setBarCssProp(crumbEl,'--island-crumb-max-w',null);
      _setBarCssProp(crumbEl,'--bot-titlebar-start',null);
      _setBarCssProp(crumbEl,'--bot-titlebar-end',null);
    }
    return;
  }
  // Defer bounds measurement to next rAF so renderAppTitlebar() never triggers forced synchronous layout.
  _scheduleBotTitlebarBounds(bar);
  if(typeof ResizeObserver==='undefined')return;
  // Exclude #tbIslandCenter to prevent feedback loops when we update its inset-inline vars.
  // Observe the pill trigger itself so font loads or label width changes keep crumb clearance exact.
  const targets=[bar,...bar.querySelectorAll('.tb-sidebar-slot, .tb-right-wrap, .tb-ctx-slot, .tb-browser-slot, #tbIslandCenter:not([hidden]) #apTaskIslandTrigger')];
  const prev=bar._tbObservedTargets;
  const same=Array.isArray(prev)&&prev.length===targets.length&&prev.every((n,i)=>n===targets[i]);
  if(same)return;
  _botTitlebarResizeObserver?.disconnect();
  _botTitlebarResizeObserver??=new ResizeObserver(()=>_scheduleBotTitlebarBounds(bar));
  for(const el of targets)_botTitlebarResizeObserver.observe(el);
  bar._tbObservedTargets=targets;
}
function renderAppTitlebar(){
  if(typeof document==='undefined')return;
  const el=$('#appTitlebar');
  if(!el)return;
  el.hidden=false;
  const ws=$('#workspace');
  if(_railOnlyPaneOpenPage&&_railOnlyPaneOpenPage!==page)_railOnlyPaneOpenPage='';
  try{if(localStorage.getItem(SIDEBAR_COLLAPSED_KEY)!==null)localStorage.removeItem(SIDEBAR_COLLAPSED_KEY);}catch{}
  if(ws)ws.classList.remove('sidebar-collapsed');
  let effectiveLine=line||'';
  let sessionObj=null;
  if(page==='session'&&typeof sessionTarget!=='undefined'&&sessionTarget?.id){
    sessionObj=(data?.tasks||[]).find(x=>x.id===sessionTarget.id)||(data?.candidates||[]).find(x=>x.id===sessionTarget.id)||null;
    if(sessionObj)effectiveLine=sessionObj.line||'';
  }else if(page==='agent'&&typeof activeThread!=='undefined'&&activeThread){
    effectiveLine=activeThread.line||'';
  }else if(page==='bot'){
    effectiveLine=(typeof botState!=='undefined'&&botState.line)?botState.line:'';
  }else if(page==='today'){
    effectiveLine=typeof todayScopeLine==='function'?todayScopeLine():'';
  }
  const rootLabel=effectiveLine?lineName(effectiveLine):'';
  let curLabel=menus[page]||'Veeco';
  if(page==='office'||page==='skins'){
    const bt=page==='office'&&typeof officeState!=='undefined'&&officeState?.briefingTaskId
      ? data?.tasks?.find(x=>x.id===officeState.briefingTaskId&&!x.archived_at)
      : null;
    curLabel=bt?_sbDisplayGoalTaskTitle(bt):'办公室调度';
  }else if(page==='session'){
    curLabel=sessionObj?_sbDisplayGoalTaskTitle(sessionObj):'任务会话';
  }else if(page==='agent'){
    curLabel=activeThread?.title||tr('sidebar.newSessionShort',{},'新会话');
  }else if(_desktopTitlebarSlot?.title){
    curLabel=_desktopTitlebarSlot.title;
  }
  const slot=_desktopTitlebarSlot;
  const backHtml=slot?.hasBack?`<button type="button" class="tb-crumb-back" data-cmd="backdetail">‹ ${viewUiText('返回')}</button>`:'';
  const metaHtml=slot?.meta?`<span class="tb-crumb-sep" aria-hidden="true">·</span><span class="tb-crumb-meta truncate">${esc(slot.meta)}</span>`:'';
  const pageActionsHtml=slot?.actions?`<div class="tb-page-actions">${slot.actions}</div><span class="tb-sep" aria-hidden="true"></span>`:'';
  const sidebarRightHtml=slot?.sidebarRightHtml?`<div class="tb-sb-right-acts">${slot.sidebarRightHtml}</div>`:'';
  const showDefaultSearch=!slot?.hideDefaultSearch;
  const canBack=typeof canNavBack==='function'&&canNavBack();
  const canFwd=typeof canNavForward==='function'&&canNavForward();
  const overviewOpen=Boolean(document.getElementById('apOverviewPopover'));
  const islandOpen=Boolean(document.getElementById('apTaskIslandPopover'));
  const sessionMenuOpen=Boolean(document.getElementById('apSessionMenu'));
  const omniOpen=page==='office'&&typeof officeState!=='undefined'&&!officeState.omniCollapsed&&!officeState.diyMode&&!officeState.briefingTaskId;
  const officeDrawerOpen=page==='office'&&typeof officeState!=='undefined'&&(!officeState.drawerCollapsed||officeState.floatDrawerOpen);
  const mob=typeof isMobileViewport==='function'&&isMobileViewport();
  const ctxPanelOpen=!mob&&isCtxPanelOpen();
  const browserInTitlebar=ctxPanelOpen&&typeof ctxPanelMode!=='undefined'&&ctxPanelMode==='browser';
  const ctxInTitlebar=ctxPanelOpen&&!browserInTitlebar;
  const ctxMaximized=Boolean(ws&&ws.classList.contains('ctx-maximized'));
  const hasBotPill=Boolean(slot?.customCrumbHtml&&slot.customCrumbHtml.includes('bot-tb-pill'));
  const clusterBotId=hasBotPill&&typeof getActiveTitlebarClusterBotId==='function'?getActiveTitlebarClusterBotId():'';
  const islandSnap=!mob&&!ctxMaximized?getInAppTaskIslandSnapshot(data,clusterBotId?{botId:clusterBotId}:undefined):null;
  const showIsland=Boolean(islandSnap&&islandSnap.hasActivity);
  const showBotCluster=Boolean(hasBotPill&&showIsland);
  const isTaskDetail=page==='session'||(slot?.isBotUnified&&['matter','task','tracking'].includes(botState.rightMode));
  const showCenterIsland=Boolean(islandSnap&&!hasBotPill&&(showIsland||isTaskDetail));
  const hasUnreadDelivery=Boolean(islandSnap&&islandSnap.reviewCount>0);
  const flashActive=Boolean(islandSnap?.flash);
  const flashWarn=Boolean(flashActive&&islandSnap.flash.tone==='warn');
  const flashOk=Boolean(flashActive&&islandSnap.flash.tone!=='warn');
  const deliveryGlow=Boolean(hasUnreadDelivery&&!flashWarn);
  const islandTone=flashWarn
    ?'warn'
    :((flashOk||hasUnreadDelivery)?'ok':(islandSnap?.attnCount?'warn':(islandSnap?.runCount?'run':'idle')));
  const clusterShimmerCls=islandSnap?.flash?(islandSnap.flash.seq%2?' is-shimmer-a':' is-shimmer-b'):'';
  const clusterFlashCls=islandSnap?.flash?` is-flashing is-tone-${islandSnap.flash.tone==='warn'?'warn':'ok'}${clusterShimmerCls}`:` is-tone-${islandTone}`;
  const crumbInnerHtml=showBotCluster
    ? `<div class="tb-island-cluster${islandOpen?' is-open':''}${clusterFlashCls}">${slot.customCrumbHtml}<span class="tb-island-sep" aria-hidden="true"></span>${_renderTaskIslandTriggerHtml(islandSnap,{inCluster:true,islandOpen})}</div>`
    : (slot?.customCrumbHtml
      ? slot.customCrumbHtml
      : `${backHtml}
        ${rootLabel?`<button type="button" class="tb-crumb-root" data-cmd="page" data-key="bot" data-tip="${viewUiText('回到 Veeco Bot')}" data-tip-pos="bottom">${esc(rootLabel)}</button><span class="tb-crumb-sep" aria-hidden="true">/</span>`:''}
        <span class="tb-crumb-cur truncate" data-tip="${esc(curLabel)}" data-tip-pos="bottom">${esc(curLabel)}</span>
        ${metaHtml}`);
  const centerIslandHtml=showCenterIsland?_renderTaskIslandTriggerHtml(islandSnap,{inCluster:false,islandOpen}):'';
  const showPureBotPill=Boolean(hasBotPill&&!showBotCluster);
  if(el.classList.contains('has-bot-pill')!==showPureBotPill)el.classList.toggle('has-bot-pill',showPureBotPill);
  if(el.classList.contains('has-bot-cluster')!==showBotCluster)el.classList.toggle('has-bot-cluster',showBotCluster);
  if(el.classList.contains('has-center-island')!==showCenterIsland)el.classList.toggle('has-center-island',showCenterIsland);
  if(el.classList.contains('is-island-delivery')!==deliveryGlow)el.classList.toggle('is-island-delivery',deliveryGlow);
  if(el.classList.contains('is-island-flash-ok')!==flashOk)el.classList.toggle('is-island-flash-ok',flashOk);
  if(el.classList.contains('is-island-flash-warn')!==flashWarn)el.classList.toggle('is-island-flash-warn',flashWarn);
  _syncTaskIslandSurfaceTone(el);
  const titlebarTpl=`<div class="tb-sidebar-slot${slot?.isBotUnified?' is-bot-slot':''}">
    <span class="app-traffic-lights" aria-hidden="true"><i></i><i></i><i></i></span>
    <button type="button" class="tb-btn tb-fs-exit-btn" data-cmd="togglefullscreen" data-tip="${viewUiText('退出全屏')} (⌃⌘F)" data-tip-pos="bottom" aria-label="${viewUiText('退出全屏')}">${ICONS.minimize}</button>
    <div class="tb-nav-group">
      <button type="button" class="tb-btn" data-cmd="navback" data-tip="${viewUiText('后退')} (⌘[)" data-tip-pos="bottom" aria-label="${viewUiText('后退')}" ${canBack?'':'disabled'}>${ICONS.arrowLeft}</button>
      <button type="button" class="tb-btn" data-cmd="navforward" data-tip="${viewUiText('前进')} (⌘])" data-tip-pos="bottom" aria-label="${viewUiText('前进')}" ${canFwd?'':'disabled'}>${ICONS.arrowRight}</button>
      ${showDefaultSearch?`<button type="button" class="tb-btn" data-cmd="jump" data-tip="${viewUiText('快速跳转 (⌘K)')}" data-tip-pos="bottom" aria-label="${viewUiText('搜索与快速跳转')}">${ICONS.search}</button>`:''}
    </div>
    ${sidebarRightHtml}
  </div>
  <div class="tb-main-slot${slot?.isBotUnified?' is-bot-main-slot':''}">
    <div class="tb-crumb">
      ${crumbInnerHtml}
    </div>
    <div class="tb-right-wrap">
      ${pageActionsHtml}
      <div class="tb-right">
        ${(()=>{
          const peerActive=typeof activePeerId!=='undefined'&&Boolean(activePeerId);
          const peerList=typeof localPeersRoster!=='undefined'&&Array.isArray(localPeersRoster)?localPeersRoster:[];
          const ovPeers=typeof peersOverviewState!=='undefined'&&Array.isArray(peersOverviewState.peers)?peersOverviewState.peers:[];
          const hasPeers=peerActive||peerList.length>0||ovPeers.length>0;
          if(!hasPeers||mob)return '';
          const hostOpen=Boolean(document.getElementById('apHostSwitcherPopover'));
          const curPeer=peerActive?(typeof getActivePeerRecord==='function'?getActivePeerRecord():null):null;
          const selfLbl=(typeof peersOverviewState!=='undefined'&&peersOverviewState.self?.display_name)||localHostTerminal?.device_name||localHostTerminal?.hostname||viewUiText('本机');
          const pillLbl=peerActive?(curPeer?.name||'远端电脑'):selfLbl;
          const totalAttn=typeof peersOverviewState!=='undefined'?Number(peersOverviewState.total_attention||0):0;
          const attnChip=totalAttn>0?`<span class="tb-host-attn">${totalAttn>99?'99+':totalAttn}</span>`:'';
          const backBtn=peerActive?`<button type="button" class="tb-host-back-btn" data-cmd="switchpeer" data-key="" data-tip="一键切回本机工作台" data-tip-pos="bottom">${viewUiText('切回本机')}</button>`:'';
          return `<div class="tb-host-cluster">${backBtn}<button type="button" class="tb-host-pill ${peerActive?'is-remote':''} ${hostOpen?'is-active':''}" data-cmd="hostswitcher" data-tip="切换多端电脑工作台与跨机待拍板" data-tip-pos="bottom" aria-haspopup="dialog" aria-expanded="${hostOpen}"><i class="tb-host-dot ${peerActive?'is-remote':'is-local'}" aria-hidden="true"></i><span class="tb-host-lbl truncate">${esc(pillLbl)}</span>${attnChip}${ICONS.chevronDown}</button></div>`;
        })()}
        ${(page==='session'||page==='agent')?`<button type="button" class="tb-btn ${sessionMenuOpen?'is-active':''}" data-cmd="sessionmenu" data-tip="${viewUiText('当前会话更多操作')}" data-tip-pos="bottom" aria-label="${viewUiText('当前会话更多操作')}" aria-expanded="${sessionMenuOpen}">${ICONS.moreDots}</button>`:''}
        <button type="button" class="tb-btn ${overviewOpen?'is-active':''}" data-cmd="artifacts" data-tip="${viewUiText('项目总览与文件产物')}" data-tip-pos="bottom" aria-label="${viewUiText('项目总览与文件产物')}" aria-expanded="${overviewOpen}">${ICONS.overview}</button>
        ${(page==='office'||page==='skins')?`<button type="button" class="tb-btn ${omniOpen?'is-active':''}" data-cmd="tbofficeomni" data-tip="${viewUiText('展开')}/收起底部指令栏" data-tip-pos="bottom" aria-label="展开或收起底部指令栏" aria-pressed="${omniOpen}">${ICONS.panelBottom}</button>`:''}
        ${(page==='office'||page==='skins')?`<button type="button" class="tb-btn ${officeDrawerOpen?'is-active':''}" data-cmd="tbofficedrawer" data-tip="切换办公室指挥抽屉" data-tip-pos="bottom" aria-label="切换办公室指挥抽屉" aria-pressed="${officeDrawerOpen}">${ICONS.officeDrawer}</button>`:''}
        ${(()=>{
          if(ctxPanelOpen)return '';
          const bpList=Array.isArray(data?.browser_pool?.slots)?data.browser_pool.slots:[];
          const activeTabs=bpList.reduce((acc,s)=>acc+(s.running?Number(s.tabs_count||0):0),0);
          const hasActive=activeTabs>0;
          const tip=hasActive?globalThis.ApliotI18n?.getLocale?.() === 'en' ? `View browser tabs (${activeTabs} · ⇧⌘B)` : `展开右侧面板查看运行中的浏览器 (${activeTabs} 页 · ⇧⌘B)`:viewUiText('切换项目上下文面板 (⇧⌘B)');
          return `<button type="button" class="tb-btn ${hasActive?'has-live-dot':''}" data-cmd="tbrightpanel" data-tip="${esc(tip)}" data-tip-pos="bottom" aria-label="${viewUiText('切换项目上下文面板')}" aria-pressed="false">${ICONS.sidebar}${hasActive?'<i class="tb-live-dot" aria-hidden="true"></i>':''}</button>`;
        })()}
      </div>
    </div>
  </div>
  <div id="tbIslandCenter" class="tb-island-center is-tone-${islandTone}${islandSnap?.flash?' is-flashing':''}" ${showCenterIsland?'':'hidden'}>${centerIslandHtml}</div>
  <div id="tbCtxSlot" class="tb-ctx-slot" ${ctxInTitlebar?'':'hidden'}></div>
  <div id="tbBrowserSlot" class="tb-browser-slot" ${browserInTitlebar?'':'hidden'}></div>`;
  const tplChanged=el._lastTitlebarTpl!==titlebarTpl||!el.firstElementChild;
  let titlebarMountedFresh=false;
  if(tplChanged){
    el._lastTitlebarTpl=titlebarTpl;
    const curSbSlot=el.querySelector(':scope > .tb-sidebar-slot');
    const curMainSlot=el.querySelector(':scope > .tb-main-slot');
    const curIslandSlot=el.querySelector(':scope > #tbIslandCenter');
    const curCtxSlot=el.querySelector(':scope > #tbCtxSlot');
    const curBrSlot=el.querySelector(':scope > #tbBrowserSlot');
    if(curSbSlot&&curMainSlot&&curIslandSlot&&curCtxSlot&&curBrSlot){
      const tpl=document.createElement('template');
      tpl.innerHTML=titlebarTpl;
      const nextSbSlot=tpl.content.querySelector('.tb-sidebar-slot');
      const nextMainSlot=tpl.content.querySelector('.tb-main-slot');
      const nextIslandSlot=tpl.content.querySelector('#tbIslandCenter');
      const nextCtxSlot=tpl.content.querySelector('#tbCtxSlot');
      const nextBrSlot=tpl.content.querySelector('#tbBrowserSlot');
      if(nextSbSlot&&nextMainSlot&&nextIslandSlot&&nextCtxSlot&&nextBrSlot){
        _patchSidebarElInPlace(curSbSlot,nextSbSlot);
        _patchSidebarElInPlace(curMainSlot,nextMainSlot);
        _patchSidebarElInPlace(curIslandSlot,nextIslandSlot);
        if(curIslandSlot.hidden!==nextIslandSlot.hidden)curIslandSlot.hidden=nextIslandSlot.hidden;
        if(curCtxSlot.hidden!==nextCtxSlot.hidden)curCtxSlot.hidden=nextCtxSlot.hidden;
        if(curBrSlot.hidden!==nextBrSlot.hidden)curBrSlot.hidden=nextBrSlot.hidden;
      }else{
        el.innerHTML=titlebarTpl;
        titlebarMountedFresh=true;
      }
    }else{
      el.innerHTML=titlebarTpl;
      titlebarMountedFresh=true;
    }
  }
  if(typeof refreshContextSideHead==='function')refreshContextSideHead(titlebarMountedFresh);
  if(typeof renderBrowserTitlebarTabs==='function')renderBrowserTitlebarTabs();
  _syncBotTitlebarBounds(el,tplChanged);
  if(tplChanged&&typeof _syncBotMascotColors==='function')_syncBotMascotColors(el);
  if(typeof _syncBotTitlebarWorkModeNow==='function')_syncBotTitlebarWorkModeNow();
}
function syncSidebarActiveSelection(overrideCmd,overrideKey){
  if(typeof document==='undefined')return false;
  const sb=document.getElementById('sidebar');
  if(!sb)return false;
  const activeTarget=resolveActiveSidebarTarget(overrideCmd,overrideKey);
  const targetCmd=activeTarget.cmd;
  const targetKey=activeTarget.key;
  let matched=false;
  sb.querySelectorAll('.sb-tree-row').forEach(row=>{
    const btn=row.querySelector('.sb-tree-item');
    const hit=Boolean(targetCmd&&btn&&btn.dataset.cmd===targetCmd&&btn.dataset.key===targetKey);
    row.classList.toggle('is-active',hit);
    if(btn)btn.classList.toggle('active',hit);
    if(hit)matched=true;
  });
  const archVisibleActive=Boolean(sb.querySelector('#sbArchived .sb-tree-row.is-active'));
  const effectiveOrgId=activeTarget.hasItem?activeTarget.orgId:(line||'');
  let missingInOpenTreeGroup=false;
  sb.querySelectorAll('.sb-org-group').forEach(grp=>{
    const orgBtn=grp.querySelector('.sb-org-btn[data-cmd="org"]');
    const oid=orgBtn?.dataset.key||'';
    const isScoped=Boolean(oid&&line===oid);
    grp.classList.toggle('is-scoped',isScoped);
    const isOpen=grp.classList.contains('is-open');
    const hasVisibleActiveChild=Boolean(isOpen&&grp.querySelector('.sb-org-items .sb-tree-row.is-active'));
    if(isOpen&&activeTarget.hasItem&&!activeTarget.archived&&!sbView.archivedOnly&&oid===activeTarget.orgId&&!hasVisibleActiveChild){
      missingInOpenTreeGroup=true;
    }
    const isHeadActive=Boolean(effectiveOrgId&&oid===effectiveOrgId&&(!activeTarget.hasItem||(!hasVisibleActiveChild&&!archVisibleActive)));
    const head=grp.querySelector('.sb-org-head');
    if(head)head.classList.toggle('is-active',isHeadActive);
    if(orgBtn)orgBtn.classList.toggle('active',isHeadActive);
  });
  for(const cId of ['sbPinned','orgs','sbThreads']){
    const cEl=document.getElementById(cId);
    if(cEl)cEl._lastSbHtml=null;
  }
  return matched&&!missingInOpenTreeGroup;
}
const _SB_STRUCT_CLASSES=['bot-group-rail','bot-group-pinned','bot-group-list','bot-group-foot','bot-status-pip','bot-shortcut-badge','bot-foot-dot','sb-feed','sb-org-tree','sb-flat-list','sb-nav','sb-pin-body','sb-pin-items','sb-pin-projects','sb-org-head','sb-org-acts','sb-org-items','sb-arch-list','sb-section-label','sb-feed-filter-bar','sb-more-btn','sb-empty-state','sb-empty-hint','sb-pin-empty','sb-tree-item','sb-row-acts','sb-feed-trail','sb-tree-lead','sb-tree-title','sb-tree-age','tb-sidebar-slot','tb-main-slot','tb-nav-group','tb-sb-right-acts','tb-crumb','tb-right-wrap','tb-page-actions','tb-right','tb-island-cluster','tb-island-center','bot-tb-mascot-wrap','bot-tb-work-fx','bot-v4-top-crumb','bot-v4-top-node','tb-live-dot','ap-todo-dots'];
function _setHtmlIfChanged(el,html){
  if(!el)return;
  const next=String(html||'');
  if(el._lastHtml===next&&el.childNodes.length>0)return;
  if(el._lastHtml===next&&!next)return;
  el._lastHtml=next;
  el.innerHTML=next;
}
function _sbElKey(el){
  if(!el||el.nodeType!==1)return '';
  if(el.dataset?.sbRowKey)return 'row:'+el.dataset.sbRowKey;
  if(el.dataset?.feedGroup)return 'fg:'+el.dataset.feedGroup;
  if(el.dataset?.orgGroup)return 'og:'+el.dataset.orgGroup;
  if(el.id)return 'id:'+el.id;
  if(el.classList.contains('sb-st')){
    return 'st:'+(el.classList.contains('sb-st-spin')?'spin':(el.classList.contains('sb-st-run')?'run':el.className));
  }
  if(el.classList.contains('bg-st-ico')){
    return 'bgst:'+(el.classList.contains('is-running')?'running':el.getAttribute('class'));
  }
  if(el.tagName==='BUTTON'&&el.dataset?.cmd)return 'btn:'+el.dataset.cmd+':'+(el.dataset.key||'');
  for(const cls of _SB_STRUCT_CLASSES){
    if(el.classList.contains(cls))return 'c:'+cls;
  }
  return '';
}
function _syncElAttrsCalm(curEl,nextEl){
  const keepMenuOpen=(curEl.classList.contains('sb-tree-row')||curEl.classList.contains('sb-org-head'))&&curEl.classList.contains('is-menu-open');
  const keepExpanded=curEl.dataset?.cmd==='itemmenu'&&curEl.getAttribute('aria-expanded')==='true'&&Boolean(curEl.closest?.('.sb-tree-row.is-menu-open'));
  const keepMascotStyle=curEl.hasAttribute('data-bot-mascot-color')&&nextEl.hasAttribute('data-bot-mascot-color');
  // These elements own layout custom properties outside the rendered template.
  const keepTitlebarBounds=curEl.id==='tbIslandCenter'||curEl.classList.contains('tb-crumb');
  const nextNames=new Set();
  for(const attr of Array.from(nextEl.attributes)){
    nextNames.add(attr.name);
    let val=attr.value;
    if(attr.name==='class'&&keepMenuOpen&&!val.split(/\s+/).includes('is-menu-open'))val=val?`${val} is-menu-open`:'is-menu-open';
    else if(attr.name==='aria-expanded'&&keepExpanded)val='true';
    if(curEl.getAttribute(attr.name)!==val)curEl.setAttribute(attr.name,val);
  }
  for(const attr of Array.from(curEl.attributes)){
    if(attr.name==='style'&&(keepMascotStyle||keepTitlebarBounds))continue;
    if(!nextNames.has(attr.name))curEl.removeAttribute(attr.name);
  }
}
function _hasMixedDirectText(el){
  if(!el||!el.childElementCount)return false;
  for(const n of Array.from(el.childNodes)){
    if(n.nodeType===3&&n.nodeValue&&n.nodeValue.trim())return true;
  }
  return false;
}
function _assignSbChildKeys(children){
  const seen=new Map();
  return children.map((el,i)=>{
    const base=_sbElKey(el)||('pos:'+el.tagName+'#'+i);
    const cnt=(seen.get(base)||0)+1;
    seen.set(base,cnt);
    return cnt===1?base:`${base}#${cnt}`;
  });
}
function _patchSbChildrenInPlace(curParent,nextParent){
  const curChildren=Array.from(curParent.children);
  const nextChildren=Array.from(nextParent.children);
  const curKeys=_assignSbChildKeys(curChildren);
  const nextKeys=_assignSbChildKeys(nextChildren);
  const nextKeySet=new Set(nextKeys);
  const curByKey=new Map();
  for(let i=0;i<curChildren.length;i++){
    if(!nextKeySet.has(curKeys[i]))curChildren[i].remove();
    else curByKey.set(curKeys[i],curChildren[i]);
  }
  for(let i=0;i<nextChildren.length;i++){
    const key=nextKeys[i];
    const nextCh=nextChildren[i];
    const curCh=curByKey.get(key)||null;
    if(curCh&&curCh.namespaceURI===nextCh.namespaceURI&&curCh.tagName===nextCh.tagName){
      const liveNode=_patchSidebarElInPlace(curCh,nextCh);
      const ref=curParent.children[i]||null;
      if(liveNode&&ref!==liveNode)curParent.insertBefore(liveNode,ref);
    }else{
      if(curCh)curCh.remove();
      curParent.insertBefore(nextCh.cloneNode(true),curParent.children[i]||null);
    }
  }
  while(curParent.children.length>nextChildren.length){
    curParent.lastElementChild.remove();
  }
}
function _patchSidebarElInPlace(curEl,nextEl){
  if(curEl.classList.contains('bg-st-ico')&&curEl.getAttribute('class')===nextEl.getAttribute('class'))return curEl;
  if(curEl.classList.contains('bot-closeup-avatar')&&nextEl.classList.contains('bot-closeup-avatar')
    &&curEl.className===nextEl.className
    &&curEl.dataset?.botShape===nextEl.dataset?.botShape
    &&curEl.dataset?.botMascotColor===nextEl.dataset?.botMascotColor
    &&curEl.querySelector('source')?.getAttribute('srcset')===nextEl.querySelector('source')?.getAttribute('srcset')
    &&curEl.querySelector('img')?.getAttribute('src')===nextEl.querySelector('img')?.getAttribute('src'))return curEl;
  if(!curEl.classList.contains('is-menu-open')&&!curEl.querySelector?.('.is-menu-open')&&curEl.outerHTML===nextEl.outerHTML)return curEl;
  if(curEl.namespaceURI!==nextEl.namespaceURI||curEl.tagName!==nextEl.tagName||curEl.namespaceURI!=='http://www.w3.org/1999/xhtml'){
    const cloned=nextEl.cloneNode(true);
    curEl.replaceWith(cloned);
    return cloned;
  }
  _syncElAttrsCalm(curEl,nextEl);
  if(curEl.childElementCount===0&&nextEl.childElementCount===0){
    if(curEl.textContent!==nextEl.textContent)curEl.textContent=nextEl.textContent;
    return curEl;
  }
  if(_hasMixedDirectText(curEl)||_hasMixedDirectText(nextEl)){
    if(curEl.innerHTML!==nextEl.innerHTML)curEl.innerHTML=nextEl.innerHTML;
    return curEl;
  }
  _patchSbChildrenInPlace(curEl,nextEl);
  return curEl;
}
function _patchSidebarContainer(hostEl,nextHtml){
  if(!hostEl)return;
  const html=String(nextHtml||'');
  if(hostEl._lastSbHtml===html&&(!html||hostEl.firstElementChild)){
    if(!html&&hostEl.childNodes.length)hostEl.innerHTML='';
    return;
  }
  if(!html){
    hostEl.innerHTML='';
    hostEl._lastSbHtml='';
    return;
  }
  const tpl=document.createElement('template');
  tpl.innerHTML=html;
  if(!hostEl.firstElementChild){
    hostEl.innerHTML=html;
  }else{
    _patchSbChildrenInPlace(hostEl,tpl.content);
  }
  hostEl._lastSbHtml=html;
}
function shell(opts={}){
  if(typeof syncNativeActiveView==='function')syncNativeActiveView();
  const sbEl=$('#sidebar');
  if(sbEl)sbEl.hidden=false;
  const mobNavEl=$('#mobileNav');
  if(mobNavEl)mobNavEl.hidden=false;
  if(!opts?.skipTitlebar)renderAppTitlebar();
  const refBtn=$('#refresh');
  if(refBtn){refBtn.hidden=false;_setHtmlIfChanged(refBtn,ICONS.refresh);}

  const isMob=typeof isMobileViewport==='function'&&isMobileViewport();
  if(!isMob&&sbEl){
    if(typeof window!=='undefined'&&typeof window.ensureBotWorkspaceLoaded==='function'){
      window.ensureBotWorkspaceLoaded();
    }
    if(typeof window!=='undefined'&&typeof window.renderUnifiedBotRailHtml==='function'&&!(typeof window.isBotRailReordering==='function'&&window.isBotRailReordering())){
      _patchSidebarContainer(sbEl,window.renderUnifiedBotRailHtml({inSidebar:true}));
      if(typeof _syncBotMascotColors==='function')_syncBotMascotColors(sbEl);
    }
  }else if(isMob&&sbEl&&sbEl.firstElementChild){
    _patchSidebarContainer(sbEl,'');
  }
  if(typeof refreshSettingsQuickMenuInPlace==='function')refreshSettingsQuickMenuInPlace();

  const tdLine=typeof todayScopeLine==='function'?todayScopeLine():'';
  const g=groups(tdLine);
  const pendingGates=(data?.pending_workflow_gates||[]).filter(x=>!tdLine||!x.line||x.line===tdLine);
  const waitingApprovals=(data?.tasks||[]).filter(t=>!t.archived_at&&(!tdLine||t.line===tdLine)&&t.status==='waiting'&&(t.reason==='plan_confirm'||t.reason==='agent_question'));
  const teamPendingCount=Number(data?.team?.pending_count||0);
  const todoCount=g.candidates.length+pendingGates.length+g.blocked.length+waitingApprovals.length+teamPendingCount;
  const botCounts=data?.bot?.counts||{};
  const botActionCount=(data?.bot&&typeof botCounts.action_required==='number')?Number(botCounts.action_required):todoCount;

  _setHtmlIfChanged(mobNavEl,[
    ['bot','Bot','botNav',botActionCount],
    ['agent',viewUiText('会话'),'chat',0],
    ['knowledge','知识','book',0],
    ['settings','接入','settings',0],
  ].map(([k,label,icon,cnt])=>{
    const active=k==='agent'?(page==='agent'||page==='session'):(k==='bot'?(page==='bot'||page==='today'):page===k);
    return `<button type="button" class="${active?'active':''}" data-cmd="page" data-key="${k}">${ICONS[icon]}<span>${label}${cnt?` (${cnt})`:''}</span></button>`;
  }).join(''));
  document.body.classList.toggle('detail-open',!!detailId);
}
function topbar(title,actions,meta='',opts={}){
  const isDark=currentTheme()==='dark';
  const keepDesktopBar=Boolean(opts&&opts.keepDesktopBar);
  const hideDesktopTitle=Boolean(opts&&opts.hideDesktopTitle);
  if(!keepDesktopBar){
    _desktopTitlebarSlot={title:title||'',actions:actions||'',meta:meta||'',hasBack:Boolean(detailId)};
  }else{
    _desktopTitlebarSlot=null;
  }
  const drawerBtn=detailId?'':`<button type="button" class="icon-btn mobile-only mc-drawer-btn" data-cmd="mopendrawer" title="菜单" aria-label="打开菜单">${ICONS.mcMenu}</button>`;
  const mobileThemeBtn=`<button type="button" class="icon-btn mobile-only" data-cmd="toggletheme" title="${isDark?'切换浅色主题':'切换暗色皮肤'}" aria-label="${isDark?'切换浅色主题':'切换暗色皮肤'}">${isDark?ICONS.sun:ICONS.moon}</button>`;
  const headerCls=`topbar${keepDesktopBar?(hideDesktopTitle?' is-office-bar':''):' mobile-only'}`;
  const titleCls=`topbar-title${hideDesktopTitle?' mobile-only':''}`;
  const topbarLine=page==='bot'?(typeof botState!=='undefined'?botState.line:''):(page==='today'&&typeof todayScopeLine==='function'?todayScopeLine():line);
  return `<header class="${headerCls}"><div class="topbar-left">${detailId?button('‹ 返回','backdetail','','phone-back'):''}${drawerBtn}<h1 class="${titleCls}">${esc(title)}</h1>${detailId?'':button(topbarLine?lineName(topbarLine):viewUiText('全部项目'),'mobilemenu','','mobile-only org-selector')}${meta?`<span class="topbar-meta">${esc(meta)}</span>`:''}</div><div class="topbar-right">${mobileThemeBtn}${actions||''}</div></header>`;
}
function groups(scopeLine){
  const useLine=scopeLine!==undefined?String(scopeLine||''):(line||'');
  const match=x=>!useLine||x.line===useLine;
  const tasks=(data?.tasks||[]).filter(t=>!t.archived_at&&match(t));
  return {candidates:(data?.candidates||[]).filter(c=>!c.archived_at&&match(c)),active:tasks.filter(t=>!['done','blocked'].includes(t.status)),blocked:tasks.filter(t=>t.status==='blocked'),done:tasks.filter(t=>t.status==='done')};
}
function pipeline(g){
  return `<div class="flow-strip">${Object.keys(stageNames).map((k,i)=>`<button type="button" data-cmd="tab" data-key="${k}" class="flow-step ${tab===k?'active':''} ${k==='blocked'&&g.blocked.length?'warn':''}" aria-pressed="${tab===k}"><div class="step-inner"><span class="flow-step-num">${k==='blocked'&&g.blocked.length?'!':i+1}</span><div><span class="flow-step-name">${stageNames[k]} (${g[k].length})</span><span class="flow-step-sub desktop-only">${stageHints[k]}</span></div></div></button>`).join(`<span class="flow-arrow">${ICONS.arrow}</span>`)}</div>`;
}
function linesOf(c){
  // Weekly snapshots store a numbered, unmodified excerpt after the collection metadata.
  const start=c.body.indexOf('\n\n[1] ');
  return start<0?[]:c.body.slice(start+2).split(/(?:^|\n\n)\[\d+\] /).filter(Boolean);
}
// This pre-confirmation view runs locally. Keep every excerpt linked to its original snapshot row.
function readableMessage(raw){
  return raw.replace(/!\[[^\]]*\]\([^)]+\)|<(?:image|img|file|video|audio)\b[^>]*\/?>/gi,' ')
    .replace(/\[([^\]]*)\]\(https?:\/\/[^)\s]+\)/gi,'$1')
    .replace(/https?:\/\/[^\s<>)]+/gi,' ')
    .replace(/<\/(?:p|div|li)>|<br\s*\/?>/gi,'\n').replace(/<[^>\n]+>/g,' ')
    .replace(/&nbsp;/gi,' ').replace(/&amp;/gi,'&').replace(/[*`]/g,'')
    .replace(/(?:AKIA|ASIA)[A-Z0-9]{16}\b|\b(?:img|file)_v\d+_[\w-]+\b/g,' ')
    .replace(/@[\p{L}\p{N}_.-]+/gu,' ').replace(/[ \t]+/g,' ').trim();
}
const issueSignals=[
  [/报错|错误弹窗|error\b|exception\b/i,'报错'],
  [/超时|timed?\s*out/i,'超时'],
  [/卡住|卡死|无响应|stuck|frozen/i,'卡住'],
  [/失败|无法(?:登录|导出|上传|下载|提交|打开|保存|播放)|不能(?:登录|上传|提交)|failed\b/i,'失败'],
  [/错位|不同步|out.of.sync/i,'不同步'],
  [/丢失|缺失|缺字|乱码|missing\b/i,'显示或保存异常'],
  [/延迟|延时|delay(?:ed)?\b/i,'延迟'],
  [/不支持|不兼容|unsupported/i,'兼容性'],
];
const issueSubjects=[
  [/落地页|landing page/i,'落地页'],[/导出|export/i,'导出'],[/字幕|subtitle/i,'字幕'],
  [/邮件|email/i,'邮件'],[/通知|notification/i,'通知'],[/筛选|filter/i,'筛选'],
  [/账单|invoice/i,'账单'],[/登录|login/i,'登录'],[/上传|upload/i,'上传'],
  [/下载|download/i,'下载'],[/播放|playback/i,'播放'],[/任务|进度|跑出来|处理过程/,'任务处理'],[/页面|网页/,'页面'],
];
function issuePreview(lines){
  const ranked=new Map();
  const text=lines.map(readableMessage);
  const ticket=text.map(x=>x.match(/\b[A-Z][A-Z0-9]{0,9}-\d{2,10}\b/)?.[0]);
  text.forEach((message,index)=>{
    if(!message||/^[【\s]*(?:.{0,35}日报|daily (?:usage|quality|metrics) report)/i.test(message))return;
    const sentences=message.split(/(?<=[。！？!?])|\n/).map(s=>s.trim()).filter(Boolean);
    let best;
    for(const [position,sentence] of sentences.entries()){
      if(/(?:没有|未(?:出现|发现|遇到)|不会|无)(?:任何|再|明显)?(?:报错|错误|失败|超时|延迟|卡住|异常|问题)/.test(sentence))continue;
      const symptom=issueSignals.find(([rx])=>rx.test(sentence));
      if(!symptom)continue;
      const direct=issueSubjects.find(([rx])=>rx.test(sentence));
      const subject=direct||issueSubjects.find(([rx])=>rx.test(sentences[position-1]||''));
      const permissions=symptom[1]==='报错'&&/entitlements?|权限不足|缺少权限|permission denied/i.test(sentence);
      const impact=/(?:客户|用户|影响|复现|反馈|customer|users? affected)/i.test(message);
      if(!subject&&!ticket[index]&&!impact&&symptom[1]!=='卡住')continue;
      const score=(direct?6:subject?4:0)+(ticket[index]?4:0)+(impact?2:0)+(/日志|提交|反馈|影响|弹窗/.test(sentence)?1:0);
      const title=subject?subject[1]+(permissions?'权限报错':symptom[1]):ticket[index]?'工单 '+ticket[index]+' · '+symptom[1]:'反馈提到「'+(sentence.match(symptom[0])?.[0]||symptom[1])+'」';
      const topic=permissions&&(!subject||['落地页','页面'].includes(subject[1]))?'页面权限报错':title;
      if(!best||score>best.score)best={title,topic,score,sentence};
    }
    if(!best)return;
    const key=ticket[index]||best.topic;
    const group=ranked.get(key)||{...best,index,refs:[]};
    group.refs.push(index);
    if(best.score>group.score)Object.assign(group,best,{index});
    ranked.set(key,group);
  });
  for(const [key,group] of ranked){
    if(ticket.includes(key))group.refs=ticket.flatMap((value,i)=>value===key?[i]:[]);
  }
  return [...ranked.values()].sort((a,b)=>b.score-a.score||b.refs.length-a.refs.length||a.index-b.index);
}
function weeklyFocus(c,packet,old){
  const lines=linesOf(c),groups=issuePreview(lines);
  const topics=groups.slice(0,3);
  const summary=topics.length?`<ol class="issue-list">${topics.map(t=>{
    const q=t.sentence.length>115?t.sentence.slice(0,112)+'…':t.sentence;
    return `<li><div class="issue-heading"><strong>${esc(t.title)}</strong>${button('看依据 · '+t.refs.length+' 条','evidence',c.id+'@'+c.version+'@'+t.index,'textlink')}</div><p>${esc(q)}</p></li>`;
  }).join('')}</ol>`:
    `<p class="no-clues">这批消息里暂未识别出明确的问题描述。可以先看全部材料，再决定是否生成周报。</p>`;
  return `<article class="focus-stage decision-card weekly-review"><div class="decision-head"><div>
    <div class="marks">${org(c.line)} · ${esc(c.origin)}</div><h2 class="decision-title">${esc(c.title.replace(/ · \d{4}-\d\d-\d\d$/,''))}</h2>
    <p class="hint">${time(packet.start)} 至 ${time(packet.cutoff)} · 已收集 ${packet.included} 条正文，跳过 ${packet.skipped} 条</p></div>
    ${button(old?'查看更新差异':'查看本周群消息','materials',c.id,'btn-ghost')}</div>
    <section class="weekly-clues"><h3>${topics.length?'值得核对的问题线索':'材料预览'}</h3>${summary}</section>
    <div class="weekly-footer"><div><strong>生成本周客户问题周报</strong>${hint('按问题合并反馈，整理影响和下一步。仅交付到本工作台。')}
    <details data-disclosure="rules-${esc(c.id)}"><summary>查看验收条件和执行范围</summary>${hint(c.criteria)}${hint('执行 / 验收：'+names[c.agent]+' / '+names[c.reviewer]+'。确认后使用本次快照中的全部正文。')}</details></div>
    <div class="actions">${button('忽略','ignore',c.id,'subtle')}${button('确认生成周报','dispatch',c.id+'@'+c.version,'primary btn-hero')}</div></div></article>`;
}

function trackMaterials(oldState,state){
  for(const c of state.candidates){
    const old=oldState?.candidates.find(x=>x.id===c.id);
    if(old&&old.version!==c.version)previousMaterial.set(c.id,old);
  }
  for(const id of previousMaterial.keys())if(!state.candidates.some(c=>c.id===id))previousMaterial.delete(id);
}
function focusCard(c){
  const packet=data.weekly_packets?.find(p=>p.candidate===c.id);
  if(packet)return weeklyFocus(c,packet,previousMaterial.get(c.id));
  const modeTag=execModeChip(c.exec_mode);
  return `<article class="focus-stage decision-card"><div class="decision-head"><div>
    <div class="marks">${org(c.line)} · ${esc(c.origin)}${modeTag?' '+modeTag:''}</div>
    <h2 class="decision-title">${esc(c.title)}</h2></div>${button('查看全部材料','materials',c.id,'btn-ghost')}</div>
    <div class="excerpt-panel"><div class="row"><strong>本次材料</strong><small>快照 v${c.version}</small></div>
    <div class="excerpt-item"><span class="avatar-mini">1</span><span>${esc(c.body)}</span></div></div>
    <div class="contract-bar">${contract('执行 / 验收',c.flow==='archive'?'本机逐字校验':names[c.agent]+' / '+names[c.reviewer])}${contract('验收条件',c.criteria)}${contract('交付去向',targetName(c.target))}
    <div class="contract-actions">${button('忽略','ignore',c.id,'subtle')}${button('确认并派工 →','dispatch',c.id+'@'+c.version,'primary btn-hero')}</div></div>
    <details><summary>调整范围与预判</summary><div class="actions">${button(viewUiText('编辑'),'edit',c.id)}${button('查看并确认','candidate',c.id)}<label class="inline"><input type="checkbox" class="check" data-check="${esc(c.id)}" ${selected.has(c.id)?'checked':''}>加入批量确认</label></div></details></article>`;
}
function contract(key,value){return `<div><div class="contract-k">${esc(key)}</div><div class="contract-v">${esc(value)}</div></div>`;}
function materialSheet(c,topic=null){
  const packet=data.weekly_packets?.find(p=>p.candidate===c.id);
  const arr=packet?linesOf(c):[c.body],old=previousMaterial.get(c.id),before=old?(packet?linesOf(old):[old.body]):[];
  const changed=old?arr.filter(x=>!before.includes(x)):[], removed=old?before.filter(x=>!arr.includes(x)):[];
  const rows=list=>list.map((x,i)=>`<div class="evidence-row"><small>${list===arr?'群消息 #'+(i+1):'变更材料'}</small><p class="material-text">${esc(packet?(readableMessage(x)||'这条消息只有编号、链接或附件标记。'):x)}</p>${packet&&readableMessage(x)!==x?`<details><summary>原始文本</summary><pre>${esc(x)}</pre></details>`:''}</div>`).join('');
  if(topic){
    show('线索依据',chips(lineName(c.line),c.origin,'快照 v'+c.version)+`<h3>${esc(topic.title)}</h3>`+
      topic.refs.map(i=>`<article class="evidence-row"><small>群消息 #${i+1}</small><p class="material-text">${esc(readableMessage(arr[i])||'此消息没有可显示的文字')}</p></article>`).join('')+
      button('查看本周全部群消息','materials',c.id));
    modal.classList.add('sheet');modal.dataset.material=c.id;return;
  }
  const cta=`<div class="mobile-cta sheet-cta">${button(viewUiText('稍后再说'),'closemodal','','subtle')}${button(packet?'确认生成周报':'确认并派工 →','dispatch',c.id+'@'+c.version,'primary')}</div>`;
  if(!packet){
    show('交办材料',chips(lineName(c.line),c.origin,'版本 v'+c.version)+`<h3>${esc(c.title)}</h3>`+
      `<p class="sheet-explain">确认后，执行 Agent 会以下面这份材料为输入，按验收条件交付。</p>`+
      (old?`<section class="diff"><strong>v${old.version} → v${c.version} · 新增或变更 ${changed.length} 条，移出 ${removed.length} 条</strong></section>`:'')+
      `<section class="stack"><div class="evidence-row"><p class="material-text">${esc(c.body)}</p></div></section>`+cta);
    modal.classList.add('sheet');modal.dataset.material=c.id;return;
  }
  // Weekly packet: lead with messages that carry issue signals, collapse noise.
  const clueOf=new Map();
  for(const t of issuePreview(arr))for(const i of t.refs)clueOf.set(i,t.title);
  const fresh=new Set(arr.flatMap((x,i)=>old&&!before.includes(x)?[i]:[]));
  const noise=i=>{const t=readableMessage(arr[i]);return !t||/^[\d\s\-_.]+$/.test(t)||/^[【\s]*(?:.{0,35}日报|daily (?:usage|quality|metrics) report)/i.test(t);};
  const idx=arr.map((_,i)=>i);
  const related=idx.filter(i=>clueOf.has(i)),other=idx.filter(i=>!clueOf.has(i)&&!noise(i)),junk=idx.filter(i=>!clueOf.has(i)&&noise(i));
  const msg=i=>{const t=readableMessage(arr[i]);return `<div class="msg-item ${fresh.has(i)?'is-new':''}"><div class="msg-meta"><span class="msg-no">#${i+1}</span>${fresh.has(i)?`<span class="tag-new">${viewUiText('新增')}</span>`:''}${clueOf.has(i)?`<span class="tag-clue">${esc(clueOf.get(i))}</span>`:''}</div><p class="material-text">${esc(t||'只有编号、链接或附件，没有可读文字')}</p>${t!==arr[i]?`<details><summary>原文</summary><pre>${esc(arr[i])}</pre></details>`:''}</div>`;};
  const block=(title,hintText,list,open=true)=>list.length?`<details class="msg-group" ${open||list.some(i=>fresh.has(i))?'open':''}><summary><strong>${esc(title)}</strong><span>${list.length} 条${list.some(i=>fresh.has(i))?` · ${list.filter(i=>fresh.has(i)).length} 条新增`:''}</span>${hintText?`<small>${esc(hintText)}</small>`:''}</summary>${list.map(msg).join('')}</details>`:'';
  show('本周群消息',chips(lineName(c.line),c.origin,'版本 v'+c.version)+`<h3>${esc(c.title)}</h3>`+
    `<p class="sheet-explain">这是确认后交给 Agent 生成周报的全部群消息：共 ${arr.length} 条${packet.skipped?`，另有 ${packet.skipped} 条图片或卡片未纳入`:''}。点「确认生成周报」之前不会开始生成。</p>`+
    (old?`<section class="diff"><strong>你打开后又同步到新消息：新增或变更 ${changed.length} 条，移出 ${removed.length} 条</strong><span>已在下方标为「${viewUiText('新增')}」，核对后再确认。</span>${removed.length?`<details><summary>查看移出的 ${removed.length} 条</summary>${rows(removed)}</details>`:''}</section>`:'')+
    block('和问题线索相关','工作台从这些消息里识别出报错、超时等具体问题',related)+
    block('其他消息','',other,!related.length)+
    block('编号、附件或日报','通常不影响周报内容',junk,false)+cta);
  modal.classList.add('sheet');modal.dataset.material=c.id;
}
function queueRow(t,kind){
  const tone={candidates:'muted',active:'run',blocked:'warn',done:'ok'}[kind];
  return `<div class="quiet-row ${kind==='blocked'?'alert-row':''}">${pill(stageNames[kind],tone)}${org(t.line)}<span class="row-label">${esc(t.title)}</span>${button(({candidates:'查看范围',active:viewUiText('查看进度'),blocked:'去核对',done:'阅读报告'})[kind],kind==='candidates'?'focus':'task',t.id,'textlink')}</div>`;
}
function statusChip(tone,label){
  const mark={ok:'✓',warn:'!',off:'○',info:'•'}[tone]||'•';
  return `<span class="status-chip ${tone}"><i aria-hidden="true">${mark}</i>${esc(label)}</span>`;
}
function settingRow(r){
  const iconHtml=r.icon?`<span class="set-row-icon" aria-hidden="true">${r.icon}</span>`:'';
  const tagHtml=r.tag?`<code class="set-mono-tag">${esc(r.tag)}</code>`:'';
  const chipHtml=(r.hideChip||!r.label)?'':statusChip(r.tone,r.label);
  return `<div class="set-row ${r.tone==='warn'?'is-warn':''}"><div class="set-row-lead">${iconHtml}<div class="set-row-main"><div class="set-row-title"><strong>${esc(r.name)}</strong>${tagHtml}</div>${r.desc?`<small>${esc(r.desc)}</small>`:''}</div></div><div class="set-row-side">${chipHtml}${r.action||''}</div></div>`;
}
function computerUseCaps(){
  const d=(typeof data!=='undefined'&&data)?data:null;
  return (d&&d.computer_use)||{enabled:false,host_exec_mode:'full',preferred:'',supported:[],engines:{}};
}
function isComputerUseSupported(agent){
  const caps=computerUseCaps();
  if(!caps.enabled)return false;
  if(!agent||agent==='auto')return (caps.supported||[]).length>0;
  return !!(caps.engines&&caps.engines[agent]&&caps.engines[agent].supported);
}
function execModeChip(mode){
  const m=String(mode||'full').toLowerCase();
  if(m==='computer_use')return '<span class="chip is-cu" title="已授权操作本机电脑（支持 Cua Driver 后台操控）">授权操作电脑</span>';
  if(m==='sandbox')return '<span class="chip">离线沙盒</span>';
  return '';
}
function engineRows(){
  const cuEngines=computerUseCaps().engines||{};
  const modelEntries=typeof enabledModelAgentEntries==='function'?enabledModelAgentEntries():[];
  const baseRows=agentPairs.filter(([id])=>id!=='auto'&&(id!=='deepseek'||data.agents.includes('deepseek'))).map(([id,name])=>{
    const receipts=scoped(data.engine_receipts||[]).filter(x=>x.agent===id);
    const configured=data.agents.includes(id)||(id==='grokbot'&&data.grok_lines.some(x=>!line||x===line));
    const last=receipts.length?Math.max(...receipts.map(x=>x.verified)):0;
    const cu=cuEngines[id];
    const cuNote=cu?(cu.supported?` · 操作电脑: ${cu.label}`:` · 不支持操作电脑(${cu.label})`):'';
    const icon=id==='deepseek'?vendorIconHtml('deepseek'):id==='grokbot'?vendorIconHtml('grok'):cliIcon(id);
    if(!configured){
      return {icon,name,desc:'未启用或本机未安装（可在上方手动开启）'+cuNote,tone:'off',label:'未启用'};
    }
    return last?{icon,name,desc:'最近一次交付回执 '+time(last)+cuNote,tone:'ok',label:'已验通'}
      :{icon,name,desc:'已启用，尚无交付记录'+cuNote,tone:'off',label:'待首次交付'};
  });
  const modelRows=modelEntries.map(p=>{
    const id=p.agent_id;
    const receipts=scoped(data.engine_receipts||[]).filter(x=>x.agent===id);
    const last=receipts.length?Math.max(...receipts.map(x=>x.verified)):0;
    const cu=cuEngines[id];
    const cuNote=cu?(cu.supported?` · 操作电脑: ${cu.label}`:` · ${cu.label}`):'';
    const icon=providerIcon(p.id,p.model,p.base_url);
    return last
      ?{icon,name:`${p.label} (${p.model})`,desc:'最近一次交付回执 '+time(last)+cuNote,tone:'ok',label:'已验通'}
      :{icon,name:`${p.label} (${p.model})`,desc:'已启用独立执行'+cuNote,tone:'ok',label:viewUiText('已启用')};
  });
  return [...baseRows,...modelRows];
}
function engines(){return engineRows().map(settingRow).join('');}
function agentRows(){
  const ac=data.agent_core||{};
  const rt=ac.preferred_runtime||'local-deterministic';
  const cx=ac.codex_verified||0;
  const clis=Array.isArray(data.providers?.cli_agents)?data.providers.cli_agents:[];
  const customs=Array.isArray(data.providers?.custom_agents)?data.providers.custom_agents:[];
  const detectedCount=clis.filter(c=>c&&c.installed).length+customs.filter(c=>c&&c.installed).length;
  const unhealthyStatuses=['auth_required','config_error','error','missing'];
  const enabledClis=clis.filter(c=>c&&c.enabled);
  const enabledHealthyClis=enabledClis.filter(c=>!unhealthyStatuses.includes(c.health_status));
  const enabledHealthyCustoms=customs.filter(c=>c&&c.enabled&&!unhealthyStatuses.includes(c.health_status));
  const enabledAllLabels=[...enabledHealthyClis.map(c=>c.label),...enabledHealthyCustoms.map(c=>c.name)];
  const poolRow=enabledAllLabels.length
    ?{icon:cliIcon(enabledHealthyClis[0]?.id||enabledHealthyCustoms[0]?.id||''),name:'已启用 Agent 执行池',desc:enabledAllLabels.join(' · '),tone:'ok',label:`${enabledAllLabels.length} 个在岗`}
    :{icon:ICONS.robot,name:'尚未手动启用 Agent',desc:detectedCount?`已检测到 ${detectedCount} 个候选 Agent，请在上方启用任一 Agent`:'本机暂未检测到可用 Agent',tone:'warn',label:'待启用'};
  return [
    poolRow,
    !enabledClis.some(c=>c.id==='codex')
      ?{icon:cliIcon('codex'),name:'Codex 对话链路',desc:'尚未启用 Codex CLI（手动启用后可用于对话与派工）',tone:'off',label:'未启用'}
      :cx?{icon:cliIcon('codex'),name:'Codex 对话链路',desc:'最近一次成功对话 '+time(cx),tone:'ok',label:'已验通'}
        :{icon:cliIcon('codex'),name:'Codex 对话链路',desc:'CLI 已启用，首次对话成功后自动验通',tone:'off',label:'待首次对话'},
    {icon:ICONS.sliders,name:'当前编排模式',desc:rt==='local-deterministic'?'按工作台确定性规则本地编排':'优先通过已启用 Agent 反向代理链路执行',tone:rt==='local-deterministic'?'off':'info',label:runtimeNames[rt]||rt},
  ];
}
function agentCorePanel(){
  return `<div class="set-rows">${agentRows().map(settingRow).join('')}</div>`;
}
function sourceTone(s){
  if(!s.enabled)return ['off','已停用'];
  if(/已接收|条正文|已同步/.test(s.health||''))return ['ok','正常'];
  if(/待接收|待同步/.test(s.health||''))return ['off','等待首条消息'];
  return ['warn',viewUiText('需处理')];
}
function todoSt(tone,label){
  return `<span class="todo-st is-${esc(tone)}"><i class="todo-st-dot" aria-hidden="true"></i><span>${esc(label)}</span></span>`;
}
function todoBlockedCard(t){
  const reasonRaw=t.reason||statuses[t.status]||'执行已停靠，需要你拍板处理';
  const reasonSummary=(typeof extractResultDigest==='function'?extractResultDigest(reasonRaw).headlineShort:'')||reasonRaw;
  const ts=t.updated||t.created;
  const takeover=typeof detectBrowserTakeover==='function'?detectBrowserTakeover(t,reasonRaw,t.agent):null;
  const isReleaseVerify=/回执|核实|核对|发布/.test(reasonRaw);
  let acts='';
  if(takeover){
    const lbDom=String(t.takeover?.local_browser_domain||'').trim();
    const lbBtn=(lbDom&&!(typeof activePeerId!=='undefined'&&activePeerId))
      ?`<button type="button" class="btn-sm primary" data-cmd="grantlocalbrowser" data-key="${esc(t.id)}:${esc(lbDom)}">使用本机已登录浏览器 (${esc(lbDom)})</button>`
      :'';
    acts=lbBtn+
      `<button type="button" class="btn-sm ${lbBtn?'btn-ghost':'primary'}" data-cmd="takeoverlive" data-key="${esc(takeover.slot)}:${esc(t.id)}">${ICONS.laptop}<span>立即实时接管</span></button>`+
      `<button type="button" class="btn-sm btn-ghost" data-cmd="takeovervisible" data-key="${esc(takeover.slot)}:${esc(t.id)}">弹出窗口</button>`+
      `<button type="button" class="btn-sm btn-ghost" data-cmd="takeoverresume" data-key="${esc(t.id)}">${viewUiText('继续执行')}</button>`;
  }else if(isReleaseVerify){
    acts=button('查看会话','session','task:'+t.id,'btn-ghost btn-sm')+button('重新核对回执','resumetask',t.id,'primary btn-sm');
  }else{
    acts=button('查看会话','session','task:'+t.id,'btn-ghost btn-sm')+button('恢复执行','resumetask',t.id,'primary btn-sm');
  }
  const metaParts=[org(t.line),esc(agentDisplayLabel(t.agent)),ts?time(ts):'',takeover?esc(takeover.label):''].filter(Boolean).join('<span class="todo-dot-sep">·</span>');
  return `<article class="todo-card is-blocked" data-todo-kind="blocked" data-todo-id="${esc(t.id)}">`+
    `<div class="todo-row-main">`+
      `<div class="todo-row-top">${todoSt('warn','需接管')}<button type="button" class="todo-card-title" data-cmd="session" data-key="task:${esc(t.id)}">${esc(_sbDisplayGoalTaskTitle(t))}</button><span class="todo-row-meta">${metaParts}</span></div>`+
      `<div class="todo-row-sub"><p class="todo-card-summary">${esc(reasonSummary)}</p></div>`+
    `</div>`+
    `<div class="todo-card-acts">${acts}</div>`+
    `</article>`;
}
function todoCandidateCard(c,totalCandidates){
  const packet=data.weekly_packets?.find(p=>p.candidate===c.id);
  if(packet)return weeklyFocus(c,packet,previousMaterial.get(c.id));
  const modeTag=execModeChip(c.exec_mode);
  const bodyText=String(c.body||'').trim();
  const snippet=typeof stripMdInline==='function'?stripMdInline(bodyText):bodyText;
  const batchHtml=totalCandidates>1?`<input type="checkbox" class="check todo-row-check" aria-label="加入批量确认" data-check="${esc(c.id)}" ${selected.has(c.id)?'checked':''}>`:'';
  const routeMeta=c.flow==='archive'?'本机校验':agentDisplayLabel(c.agent);
  const metaParts=[org(c.line),c.origin?esc(c.origin):'',`v${c.version}`,esc(routeMeta),c.target?esc(targetName(c.target)):'',modeTag].filter(Boolean).join('<span class="todo-dot-sep">·</span>');
  return `<article class="todo-card is-candidate" data-todo-kind="candidate" data-todo-id="${esc(c.id)}">`+
    `<div class="todo-row-main">`+
      `<div class="todo-row-top">${batchHtml}${todoSt('info',viewUiText('待拍板'))}<button type="button" class="todo-card-title" data-cmd="materials" data-key="${esc(c.id)}">${esc(_sbDisplayGoalTaskTitle(c))}</button><span class="todo-row-meta">${metaParts}</span></div>`+
      (snippet?`<div class="todo-row-sub"><p class="todo-card-summary">${esc(snippet)}</p></div>`:'')+
    `</div>`+
    `<div class="todo-card-acts">${button('查看全部材料','materials',c.id,'btn-ghost btn-sm')}${button(viewUiText('编辑'),'edit',c.id,'btn-ghost btn-sm')}${button('忽略','ignore',c.id,'btn-ghost btn-sm')}${button('确认并派工 →','dispatch',c.id+'@'+c.version,'primary btn-sm')}</div>`+
    `</article>`;
}
function todoApprovalTaskCard(t){
  const isPlan=t.reason==='plan_confirm';
  const ts=t.updated||t.created;
  const metaParts=[org(t.line),isPlan?'执行方案待批准':'环节待确认',ts?time(ts):''].filter(Boolean).join('<span class="todo-dot-sep">·</span>');
  const summary=isPlan?'只读方案已生成，批准后开始自动推进':'环节触发审批或需你确认关键条件后继续';
  return `<article class="todo-card is-candidate is-task-gate" data-todo-kind="task_gate" data-todo-id="${esc(t.id)}">`+
    `<div class="todo-row-main">`+
      `<div class="todo-row-top">${todoSt('info',isPlan?'方案审批':'环节审批')}<button type="button" class="todo-card-title" data-cmd="session" data-key="task:${esc(t.id)}">${esc(_sbDisplayGoalTaskTitle(t))}</button><span class="todo-row-meta">${metaParts}</span></div>`+
      `<div class="todo-row-sub"><p class="todo-card-summary">${esc(summary)}</p></div>`+
    `</div>`+
    `<div class="todo-card-acts">${button('去审批 →','session','task:'+t.id,'primary btn-sm')}</div>`+
    `</article>`;
}
function todoReviewCard(t){
  const ts=t.delivered_at||t.updated||t.created;
  const engId=t.delivery_agent||t.agent||'';
  const engLabel=engId?agentDisplayLabel(engId):'';
  const rawExcerpt=t.delivery_excerpt||'';
  const digest=typeof extractResultDigest==='function'?extractResultDigest(rawExcerpt):null;
  const fallbackExcerpt=(typeof stripMdInline==='function'?stripMdInline(rawExcerpt):rawExcerpt).trim();
  const summary=(digest&&digest.headlineShort)||fallbackExcerpt||'结果已送达，点击查看或继续追问';
  const metaParts=[org(t.line),engLabel?esc(engLabel):'',ts?time(ts):'',t.turns_count>1?`${t.turns_count} 轮`:'',t.artifacts_count?`${t.artifacts_count} 产物`:''].filter(Boolean).join('<span class="todo-dot-sep">·</span>');
  const reviewLbl=(typeof isInfoSummaryTask==='function'&&isInfoSummaryTask(t)&&typeof getTaskStatusLabel==='function')?getTaskStatusLabel(t,'done'):viewUiText('新交付');
  return `<article class="todo-card is-review" data-todo-kind="notice" data-todo-id="${esc(t.id)}">`+
    `<div class="todo-row-main">`+
      `<div class="todo-row-top">${todoSt('ok',reviewLbl)}<button type="button" class="todo-card-title" data-cmd="session" data-key="task:${esc(t.id)}">${esc(_sbDisplayGoalTaskTitle(t))}</button><span class="todo-row-meta">${metaParts}</span></div>`+
      `<div class="todo-row-sub"><p class="todo-card-summary">${esc(summary)}</p></div>`+
    `</div>`+
    `<div class="todo-card-acts">${button('标为已读','acktask',t.id,'btn-ghost btn-sm')}${button('查看','session','task:'+t.id,'primary btn-sm')}</div>`+
    `</article>`;
}
function todoDoneRow(t){
  const ts=t.delivered_at||t.updated||t.created;
  const rawExcerpt=t.delivery_excerpt||'';
  const digest=typeof extractResultDigest==='function'?extractResultDigest(rawExcerpt):null;
  const fallbackExcerpt=(typeof stripMdInline==='function'?stripMdInline(rawExcerpt):rawExcerpt).trim();
  const summary=(digest&&digest.headlineShort)||fallbackExcerpt||'';
  const metaParts=[org(t.line),esc(agentDisplayLabel(t.delivery_agent||t.agent||'auto')),ts?time(ts):''].filter(Boolean).join('<span class="todo-dot-sep">·</span>');
  const doneSemLbl=typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t,'done'):viewUiText('已交付');
  const unackedLbl=(typeof isInfoSummaryTask==='function'&&isInfoSummaryTask(t))?doneSemLbl:viewUiText('新交付');
  return `<article class="todo-card is-done" data-todo-kind="done" data-todo-id="${esc(t.id)}">`+
    `<div class="todo-row-main">`+
      `<div class="todo-row-top">${todoSt(t.acked_at?'muted':'ok',t.acked_at?doneSemLbl:unackedLbl)}<button type="button" class="todo-card-title" data-cmd="session" data-key="task:${esc(t.id)}">${esc(_sbDisplayGoalTaskTitle(t))}</button><span class="todo-row-meta">${metaParts}</span></div>`+
      (summary?`<div class="todo-row-sub"><p class="todo-card-summary">${esc(summary)}</p></div>`:'')+
    `</div>`+
    `<div class="todo-card-acts">${t.acked_at?'':button(viewUiText('已读'),'acktask',t.id,'btn-ghost btn-sm')}${button('查看','session','task:'+t.id,'btn-ghost btn-sm')}</div>`+
    `</article>`;
}
function todoComposerHtml(){
  const rMeta=typeof routingAutoSummary==='function'?routingAutoSummary():{effective:false,shortBadge:''};
  const availSet=new Set(Array.isArray(data?.agents)?data.agents:[]);
  const clis=Array.isArray(data?.providers?.cli_agents)?data.providers.cli_agents:[];
  const enabledCliIds=clis.filter(c=>c&&c.enabled).map(c=>c.id);
  const modelEntries=typeof enabledModelAgentEntries==='function'?enabledModelAgentEntries():[];
  const engineOpts=[
    {value:'auto',label:rMeta.effective?`自动调度 · ${rMeta.shortBadge}`:'自动调度 (推荐)',shortLabel:rMeta.effective?`自动 · ${rMeta.shortBadge}`:viewUiText('自动调度'),icon:'spark',selected:true},
    ...['codex','claude','antigravity','deepseek','grokbot'].filter(id=>availSet.has(id)||enabledCliIds.includes(id)).map(id=>({
      value:id,label:agentDisplayLabel(id),shortLabel:agentDisplayLabel(id),dot:'ok',selected:false,
    })),
    ...modelEntries.map(p=>({
      value:p.agent_id,label:`${p.label} · ${p.model}`,shortLabel:p.label,dot:'ok',selected:false,
    })),
  ];
  const scopeLine=typeof todayScopeLine==='function'?todayScopeLine():'';
  const targetLine=scopeLine||line||(typeof defaultFallbackLine==='function'?defaultFallbackLine():'personal');
  const lPairs=linePairs();
  const lineControlHtml=!scopeLine&&lPairs.length>1
    ?richPicker({id:'todoDispatchLine',name:'line',title:'所属项目',ariaLabel:'所属项目',layout:'compact',extraClass:'select-pill-inline select-pill-ghost',btnClass:'composer-picker-btn composer-ghost-picker',options:lPairs.map(([v,lbl])=>({value:v,label:lbl,dot:orgDotClass(v),selected:v===targetLine}))})
    :`<input type="hidden" name="line" value="${esc(targetLine)}">`;
  return `<form id="todoDispatchForm" class="todo-composer-card">`+
    `<div class="kb-mention-wrap"><div class="kb-mention-backdrop" aria-hidden="true"></div><textarea id="todoDispatchInput" name="body" rows="2" data-slash-input="1" data-kb-mention="1" placeholder="交代一件现在要办的事，输入 / 选用模式或 Skill… (⌘/Ctrl+Enter 派工)"></textarea></div>`+
    `<div class="todo-composer-bar">`+
      `<div class="todo-composer-meta">${lineControlHtml}${richPicker({id:'todoDispatchAgent',name:'agent',title:'承接引擎',ariaLabel:'承接引擎',layout:'compact',extraClass:'select-pill-inline select-pill-ghost',btnClass:'composer-picker-btn composer-ghost-picker',options:engineOpts})}</div>`+
      `<div class="todo-composer-acts"><button type="submit" value="draft" class="btn-ghost btn-sm">存待拍板</button><button type="submit" value="run" class="primary btn-sm">立即派工 →</button></div>`+
    `</div>`+
  `</form>`;
}
function todoWorkflowGateCard(g){
  const preview=(g.preview||g.gate_prompt||'等待你确认放行后继续执行').replace(/\s+/g,' ').trim();
  const metaParts=[g.line?org(g.line):'',esc(g.node_title||'人工审核'),g.started_at?time(g.started_at):''].filter(Boolean).join('<span class="todo-dot-sep">·</span>');
  const gateKey=`${g.run_id}:${Number(g.revision||1)}`;
  return `<article class="todo-card is-candidate is-wf-gate" data-todo-kind="workflow_gate" data-todo-id="${esc(g.run_id)}">`+
    `<div class="todo-row-main">`+
      `<div class="todo-row-top">${todoSt('info','流程审核')}<button type="button" class="todo-card-title" data-cmd="mwopengate" data-key="${esc(g.workflow_id)}">${esc(g.workflow_name||'自定义流程')}</button><span class="todo-row-meta">${metaParts}</span></div>`+
      `<div class="todo-row-sub"><p class="todo-card-summary">${esc(preview)}</p></div>`+
    `</div>`+
    `<div class="todo-card-acts">${button('查看流程','mwopengate',g.workflow_id,'btn-ghost btn-sm')}${button('打回','todowfgatereject',gateKey,'btn-ghost btn-sm')}${button('✓ 放行继续','todowfgateapprove',gateKey,'primary btn-sm')}</div>`+
    `</article>`;
}
function todoAutopilotStripHtml(){
  const dig=data?.autopilot_digest||{};
  const mode=String(data?.workflow_hub?.autopilot_mode||dig.autopilot_mode||'checkpoint')==='full_auto'?'full_auto':'checkpoint';
  const isFull=mode==='full_auto';
  const modeLabel=isFull?'全自动托管':'关键点确认';
  const done24=Number(dig.done_24h||0);
  const running=Number(dig.running_tasks||0);
  const sched24=Number(dig.schedule_runs_24h||0);
  const wf24=Number(dig.workflow_runs_24h||0);
  const goals=Number(dig.active_goals||0);
  const parts=[
    running?`运行中 ${running}`:'',
    done24?`24h 完成 ${done24}`:'',
    sched24?`定时触发 ${sched24}`:'',
    wf24?`流程运行 ${wf24}`:'',
    goals?`活跃目标 ${goals}`:'',
  ].filter(Boolean);
  const summaryText=parts.length?parts.join(' · '):'常规收集、拆解与自检静默推进，关键节点汇总于此';
  return `<div class="todo-autopilot-strip">`+
    `<button type="button" class="todo-ap-mode-btn ${isFull?'is-warn':''}" data-cmd="autopilotmenu" aria-haspopup="menu" title="切换默认推进挡位">`+
      `<i class="todo-ap-dot ${isFull?'is-warn':''}" aria-hidden="true"></i>`+
      `<span>${esc(modeLabel)}</span>`+
      `<span class="todo-ap-caret" aria-hidden="true">${ICONS.chevronDown}</span>`+
    `</button>`+
    `<span class="todo-ap-summary truncate">${esc(summaryText)}</span>`+
    `<button type="button" class="todo-ap-link" data-cmd="mwopenhub">默认流程 ›</button>`+
  `</div>`;
}
function todayView(){
  const scopeLine=typeof todayScopeLine==='function'?todayScopeLine():'';
  const g=groups(scopeLine),cs=g.candidates;
  const pendingGates=(data?.pending_workflow_gates||[]).filter(x=>!scopeLine||!x.line||x.line===scopeLine);
  const dateMeta=new Date().toLocaleDateString('zh-CN',{month:'long',day:'numeric',weekday:'long'});
  const topActions=button('回到对话','page','agent','btn-ghost')+button('最近交付','tab','done','btn-ghost')+button('＋ 新建交办','new');
  if(detailId){
    return topbar('执行进度与例外干预',topActions,dateMeta)+monitorView(g);
  }
  const activeTab=['all','blocked','candidates','review','done','active'].includes(tab)?tab:'all';
  if(activeTab==='active'){
    return topbar('我的待办',topActions,dateMeta)+monitorView(g);
  }
  const blocked=g.blocked;
  const waitingApprovals=(data?.tasks||[]).filter(t=>!t.archived_at&&(!scopeLine||t.line===scopeLine)&&t.status==='waiting'&&(t.reason==='plan_confirm'||t.reason==='agent_question'));
  const teamTodoCards=typeof renderPeerInquiryTodoCards==='function'?renderPeerInquiryTodoCards(data?.team):[];
  const review=g.done.filter(t=>!t.acked_at);
  const candTotal=cs.length+pendingGates.length+waitingApprovals.length+teamTodoCards.length;
  const totalTodo=blocked.length+candTotal;
  const hasEngine=typeof hasEnabledCliAgent==='function'
    ?hasEnabledCliAgent()
    :((data?.agents||[]).some(a=>a&&a!=='local'&&a!=='grokbot')||(typeof enabledModelAgentEntries==='function'&&enabledModelAgentEntries().length>0));
  const alertHtml=hasEngine?'':`<div class="todo-engine-alert"><span>当前未启用任何执行引擎，派工前需先开启至少 1 个本机 Agent 或独立模型。</span>${button('前往设置启用','page','settings','btn-sm')}</div>`;
  const filterItems=[
    {k:'all',label:'全部待办',count:totalTodo,tone:''},
    {k:'blocked',label:'需接管',count:blocked.length,tone:blocked.length?'has-warn':''},
    {k:'candidates',label:viewUiText('待审批'),count:candTotal,tone:candTotal?'has-info':''},
    {k:'review',label:'消息提醒',count:review.length,tone:review.length?'has-ok':''},
    ...(activeTab==='done'?[{k:'done',label:'最近交付',count:g.done.length,tone:''}]:[]),
  ];
  const filterPillsHtml=filterItems.map(it=>`<button type="button" data-cmd="tab" data-key="${it.k}" class="todo-filter-pill ${activeTab===it.k?'is-active':''} ${it.tone}" aria-pressed="${activeTab===it.k}"><i class="todo-pill-dot" aria-hidden="true"></i><span>${it.label}</span><span class="todo-pill-count">${it.count}</span></button>`).join('');
  const scopePickerHtml=(data?.lines||[]).length>1
    ?richPicker({
      id:'todoScopeLine',
      title:'筛选项目范围',
      ariaLabel:'筛选项目范围',
      layout:'compact',
      align:'right',
      extraClass:`select-pill-inline select-pill-ghost todo-scope-picker${scopeLine?' is-filtered':''}`,
      btnClass:'composer-picker-btn composer-ghost-picker todo-scope-btn',
      options:[
        {value:'',label:viewUiText('全部项目'),shortLabel:viewUiText('全部项目'),icon:'folder',selected:!scopeLine},
        ...(data?.lines||[]).map(l=>({value:l.id,label:l.name,shortLabel:l.name,dot:orgDotClass(l.id),selected:scopeLine===l.id})),
      ],
    })
    :'';
  const filterRightHtml=(selected.size?button('确认所选 '+selected.size+' 项','batch','','btn-sm primary'):'')+
    (review.length>=2&&activeTab==='review'?button('全部标为已读','ackall','','btn-ghost btn-sm'):'')+
    scopePickerHtml;
  const filterBarHtml=`<div class="todo-filter-bar"><div class="todo-filter-pills" role="tablist" aria-label="待办筛选">${filterPillsHtml}</div>${filterRightHtml?`<div class="todo-filter-acts">${filterRightHtml}</div>`:''}</div>`;
  let sections=[];
  if(activeTab==='done'){
    if(g.done.length)sections.push(`<div class="todo-list-group">${g.done.map(todoDoneRow).join('')}</div>`);
  }else{
    const showBlocked=activeTab==='all'||activeTab==='blocked';
    const showCand=activeTab==='all'||activeTab==='candidates';
    const showReview=activeTab==='review';
    const weeklyPackets=data.weekly_packets||[];
    const normalCands=showCand?cs.filter(c=>!weeklyPackets.some(p=>p.candidate===c.id)):[];
    const weeklyCands=showCand?cs.filter(c=>weeklyPackets.some(p=>p.candidate===c.id)):[];
    const candRows=[
      ...(showCand?teamTodoCards:[]),
      ...(showCand?pendingGates.map(todoWorkflowGateCard):[]),
      ...(showCand?waitingApprovals.map(todoApprovalTaskCard):[]),
      ...normalCands.map(c=>todoCandidateCard(c,cs.length)),
    ];
    const activeGroups=[
      showBlocked&&blocked.length?{label:'需接管',count:blocked.length,rows:blocked.map(todoBlockedCard),extra:''}:null,
      showCand&&candTotal?{label:viewUiText('待审批'),count:candTotal,rows:candRows,extra:weeklyCands.map(c=>todoCandidateCard(c,cs.length)).join('')}:null,
      showReview&&review.length?{label:'新交付消息',count:review.length,rows:review.map(todoReviewCard),extra:''}:null,
    ].filter(Boolean);
    const showHeads=activeTab==='all'&&activeGroups.length>1;
    sections=activeGroups.map(grp=>{
      const head=showHeads?`<div class="todo-group-head"><span>${esc(grp.label)}</span><span class="todo-group-cnt">${grp.count}</span></div>`:'';
      const list=grp.rows.length?`<div class="todo-list-group">${grp.rows.join('')}</div>`:'';
      return `<section class="todo-group-sec">${head}${list}${grp.extra}</section>`;
    });
  }
  const emptyMap={
    all:['当下没有需要你处理的事','一切都在顺畅推进，常规已完成交付不再打扰你。',review.length?button(`查看 ${review.length} 条新交付消息`,'tab','review','btn-ghost btn-sm'):''],
    blocked:['暂无需要接管的事项','没有执行阻塞或人工验证停靠。',''],
    candidates:['暂无待审批事项','所有草稿、方案审批与流程审核节点均已处理。',''],
    review:['暂无未读交付消息','任务完成后会在此提醒，点进会话查看即自动标为已读。',''],
    done:['暂无交付结果','已完成的任务交付会出现在这里。',''],
  };
  const [empTitle,empDesc,empAct]=emptyMap[activeTab]||emptyMap.all;
  const feedHtml=sections.length
    ?`<div class="todo-feed">${sections.join('')}</div>`
    :`<div class="todo-feed"><div class="todo-zen-empty"><h3>${esc(empTitle)}</h3><p>${esc(empDesc)}</p>${empAct}</div></div>`;
  return topbar('我的待办',topActions,dateMeta)+`<div class="todo-workspace"><div class="todo-scroll"><div class="todo-scroll-inner">${alertHtml}${todoAutopilotStripHtml()}${filterBarHtml}${feedHtml}</div></div><div class="todo-composer-dock">${todoComposerHtml()}</div></div>`;
}
function monitorView(g){
  const items=g[tab],t=items.find(x=>x.id===detailId)||items[0];
  if(!t)return `<section class="page-pad">${empty('当前没有'+stageNames[tab]+'事项','其他工作可从顶部步骤查看。')}</section>`;
  const release=editingTask?.id===t.id&&editingTask.release;
  const exception=t.status==='blocked';
  const phases=taskPhases(t);
  return `<div class="master-detail"><aside class="md-list"><h2>${stageNames[tab]} (${items.length})</h2>${items.map(x=>`<button type="button" class="md-item ${x.id===t.id?'active':''}" data-cmd="task" data-key="${esc(x.id)}">${org(x.line)}<strong>${esc(x.title)}</strong>${pill(statuses[x.status],x.status==='blocked'?'warn':'run')}</button>`).join('')}</aside>
    <section class="md-detail"><article class="focus-stage"><div class="row">${org(t.line)}${pill(statuses[t.status],t.status==='blocked'?'warn':'run')}</div><h2>${esc(_sbDisplayGoalTaskTitle(t))}</h2>
    <div class="pipeline-4">${phases.map((s,i)=>`<div class="pipe-box ${i<t.stage?'done':i===t.stage?(exception?'halt':'current-stage'):''}"><small>阶段 ${i+1}</small><strong>${esc(s)}</strong></div>`).join('')}</div>
    <div class="three-step-decision"><div class="decision-col"><strong>${exception?'已发生':'当前状态'}</strong>${hint(t.reason||statuses[t.status])}</div><div class="decision-col"><strong>${exception?'影响范围':'验收条件'}</strong>${hint(exception?(release?'发布至 '+release.destination+'，尚未确认交付':'当前任务停在 '+(phases[t.stage]||'交付')):t.criteria)}</div><div class="decision-col"><strong>${exception?'建议动作':'执行与验收'}</strong>${hint(exception?(release?.state==='checking'?'核对目标回执，避免重复发布':'核对失败原因后恢复当前任务'):names[t.agent]+' / '+names[t.reviewer])}</div></div>
    ${editingTask?.id===t.id?taskControls(editingTask):button('查看任务详情','task',t.id)}
    ${editingTask?.id===t.id?auditDetails(editingTask):''}</article></section></div>`;
}
function taskControls(t){
  const verify=t.release?.state==='checking'&&t.status==='blocked';
  return `<div class="actions">${['paused','waiting','blocked'].includes(t.status)?button(verify?'重新核对回执':'恢复执行','resume','','primary'):(t.release&&t.release.state!=='ready'?'':button('暂停后续动作','pause'))}${button('调整优先级','priority')}${t.release?'':button('等待或复查','wait')}${button('补充材料','material')}${data.notes.length?button('引用知识','reference'):''}</div>`;
}
function formatAuditEventBody(e){
  if(e.kind==='memory'){
    try{
      const parsed=JSON.parse(e.body||'{}');
      const items=Array.isArray(parsed?.items)?parsed.items:[];
      if(items.length){
        return `自动参考 ${items.length} 条历史经验：`+items.map(it=>it.summary||'').filter(Boolean).join('；');
      }
    }catch{}
  }
  return e.body||e.kind;
}
function auditDetails(t){
  const phases=taskPhases(t);
  return `<details data-disclosure="source-${esc(t.id)}"><summary>原始材料</summary><pre>${esc(t.body)}</pre></details>`+
    t.steps.map(s=>`<details data-disclosure="step-${t.id}-${s.stage}"><summary>${esc(phases[s.stage]||('阶段 '+(s.stage+1)))} · ${esc(names[s.agent]||s.agent)}</summary><pre>${esc(s.output)}</pre></details>`).join('')+
    `<details data-disclosure="log-${t.id}"><summary>执行日志 (${t.events.length})</summary>${t.events.map(e=>hint(time(e.created)+' · '+formatAuditEventBody(e))).join('')}</details>`;
}
function cleanMdUrlSpec(rawSpec){
  const spec=String(rawSpec||'').trim();
  if(!spec)return '';
  if(spec.startsWith('<')&&spec.includes('>'))return spec.slice(1,spec.indexOf('>')).trim();
  return spec.replace(/\s+(?:"[^"]*"|'[^']*')\s*$/,'').trim();
}
function isSafeLocalImageUrl(url){
  return /^\/api\/(?:peers\/[^/?#]+\/proxy\/api\/)?office\/upload\/[0-9a-f]{24}(?:\?[^#]*)?$/.test(url)||/^\/[a-zA-Z0-9._/-]+\.(?:png|jpe?g|webp|gif)$/i.test(url);
}
function withImageCopy(preview,variant=''){
  return `<span class="image-copy-wrap${variant?' '+variant:''}">${preview}<button type="button" class="image-copy-btn" data-image-copy aria-label="${viewUiText('复制图片')}" data-tip="${viewUiText('复制图片')}"><span aria-hidden="true">${ICONS.copy}</span></button></span>`;
}
function _tokenizeCodeParts(raw,lang=''){
  const src=String(raw||'');
  const normLang=String(lang||'').toLowerCase();
  const hashCommentLangs=new Set(['py','python','sh','bash','zsh','shell','yml','yaml','toml','rb','ruby','ini','conf']);
  const isHashLang=hashCommentLangs.has(normLang);
  const allowRegex=new Set(['js','javascript','mjs','cjs','ts','typescript','jsx','tsx','']).has(normLang);
  const comPart=isHashLang?'#[^\\n]*|\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/':'\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/';
  const strPart=isHashLang
    ?'"""[\\s\\S]*?"""|\'\'\'[\\s\\S]*?\'\'\'|"(?:\\\\.|[^"\\n])*"|\'(?:\\\\.|[^\'\\n])*\'|`(?:\\\\.|[^`])*`'
    :'"(?:\\\\.|[^"\\n])*"|\'(?:\\\\.|[^\'\\n])*\'|`(?:\\\\.|[^`])*`';
  const rxPart=allowRegex?'(\\/(?![/*\\s])(?:\\\\.|\\[(?:\\\\.|[^\\]\\n])*\\]|[^/\\\\\\n])+\\/[dgimsuvy]*)':'((?!))';
  const tokenRx=new RegExp(
    `(${comPart})`
    +`|(${strPart})`
    +`|${rxPart}`
    +`|(@[A-Za-z_]\\w*)`
    +`|\\b(return|if|else|elif|for|while|await|import|from|export|default|try|except|catch|finally|raise|throw|with|as|pass|yield|match|case|switch|break|continue)\\b`
    +`|\\b(const|let|var|function|async|class|def|lambda|and|or|not|is|in|of|self|cls|this|super|True|False|None|true|false|null|undefined|SELECT|FROM|WHERE|JOIN|LEFT|RIGHT|INNER|OUTER|GROUP|ORDER|BY|LIMIT|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|TABLE|INDEX|AND|OR|NOT|IN|ON|AS|new|typeof|instanceof|void|static|public|private|protected|readonly|interface|type|extends|implements|func|pub|fn|struct|enum|impl|mut)\\b`
    +`|\\b([a-z_$][A-Za-z0-9_$]*)(?=\\s*\\()`
    +`|\\b([a-z_$][A-Za-z0-9_$-]*)(?=:(?!:))`
    +`|\\b(0x[0-9a-fA-F]+|\\d+(?:_\\d+)*(?:\\.\\d+)?)\\b`
    +`|\\b(bool|int|str|float|dict|list|set|tuple|bytes|any|string|number|boolean|unknown|never|[A-Z][A-Za-z0-9_]{1,})\\b`,
    'g'
  );
  const parts=[];
  let lastIdx=0,m;
  while((m=tokenRx.exec(src))!==null){
    if(m[3]){
      const before=src.slice(0,m.index).replace(/[ \t]+$/,'');
      const prevCh=before?before[before.length-1]:'';
      const okRx=!prevCh||'=(:,[!&|?{};\n'.includes(prevCh)||/\b(?:return|throw|case|yield|typeof|in|of)$/.test(before);
      if(!okRx){
        tokenRx.lastIndex=m.index+1;
        continue;
      }
    }
    if(m.index>lastIdx)parts.push(['',src.slice(lastIdx,m.index)]);
    const cls=m[1]?'tok-com'
      :m[2]?'tok-str'
      :m[3]?'tok-regex'
      :m[4]?'tok-meta'
      :m[5]?'tok-ctrl'
      :m[6]?'tok-kw'
      :m[7]?'tok-fn'
      :m[8]?'tok-prop'
      :m[9]?'tok-num'
      :'tok-type';
    parts.push([cls,m[0]]);
    lastIdx=tokenRx.lastIndex;
  }
  if(lastIdx<src.length)parts.push(['',src.slice(lastIdx)]);
  return parts;
}
function highlightCode(raw,lang=''){
  return _tokenizeCodeParts(raw,lang).map(([cls,txt])=>cls?`<span class="${cls}">${esc(txt)}</span>`:esc(txt)).join('');
}
function highlightCodeLines(raw,lang='',startLine=1,focusStart=0,focusEnd=0){
  const norm=String(raw||'').replace(/\r\n/g,'\n').replace(/\r/g,'\n');
  const base=Math.max(1,Number(startLine||1));
  const fStart=Number(focusStart||0);
  const fEnd=Math.max(fStart,Number(focusEnd||fStart));
  const lineBufs=[''];
  for(const [cls,txt] of _tokenizeCodeParts(norm,lang)){
    const segs=txt.split('\n');
    for(let i=0;i<segs.length;i++){
      if(i>0)lineBufs.push('');
      if(segs[i]){
        lineBufs[lineBufs.length-1]+=cls?`<span class="${cls}">${esc(segs[i])}</span>`:esc(segs[i]);
      }
    }
  }
  return lineBufs.map((inner,idx)=>{
    const ln=base+idx;
    const isHl=fStart>0&&ln>=fStart&&ln<=fEnd;
    return `<span class="code-line${isHl?' is-hl':''}" data-ln="${ln}">${inner}</span>`;
  }).join('');
}
function codeLangDisplayName(lang=''){
  const l=String(lang||'').trim().toLowerCase();
  const names={
    py:'python',js:'javascript',mjs:'javascript',cjs:'javascript',
    ts:'typescript',tsx:'tsx',jsx:'jsx',md:'markdown',
    sh:'shell',zsh:'zsh',bash:'bash',yml:'yaml',yaml:'yaml',
    json:'json',jsonl:'jsonl',sql:'sql',css:'css',scss:'scss',
    html:'html',htm:'html',xml:'xml',toml:'toml',csv:'csv',tsv:'tsv',
    txt:'text',log:'log',rs:'rust',go:'go',rb:'ruby',kt:'kotlin',
  };
  return names[l]||l||'code';
}
function codeLangIconHtml(lang=''){
  const l=String(lang||'').trim().toLowerCase();
  const map={
    py:'a.py',python:'a.py',
    js:'a.js',javascript:'a.js',mjs:'a.js',cjs:'a.js',
    ts:'a.ts',typescript:'a.ts',tsx:'a.ts',
    jsx:'a.jsx',
    html:'a.html',htm:'a.html',xml:'a.html',
    css:'a.css',scss:'a.css',less:'a.css',
    json:'a.json',jsonl:'a.json',
    yml:'a.yml',yaml:'a.yml',toml:'a.yml',ini:'a.yml',conf:'a.yml',
    sh:'a.sh',bash:'a.sh',zsh:'a.sh',shell:'a.sh',
    sql:'a.sql',sqlite:'a.sql',postgres:'a.sql',mysql:'a.sql',
    md:'a.md',markdown:'a.md',
    csv:'a.csv',tsv:'a.csv',
    svg:'a.svg',log:'a.log',txt:'a.txt',text:'a.txt',plaintext:'a.txt',
  };
  if(map[l])return fileTypeIconHtml(map[l]);
  return fileTypeIconHtml(l&&l.includes('.')?l:'','code');
}
const LOCAL_SRC_EXTS=new Set([
  'py','js','mjs','cjs','ts','tsx','jsx','css','scss','less','html','htm',
  'md','markdown','json','jsonl','yml','yaml','toml','ini','conf','cfg',
  'sh','zsh','bash','sql','csv','tsv','txt','log','svg','png','jpg','jpeg',
  'webp','gif','pdf','go','rs','java','kt','swift','c','cc','cpp','h','hpp',
  'rb','php','xml','vue','svelte','lock','env',
  'wav','mp3','m4a','ogg','oga','flac','aac','mp4','m4v','webm','mov'
]);
const NATIVE_OPEN_EXTS=new Set(['xcodeproj','xcworkspace','playground','app','command','pkg','dmg']);
const NATIVE_OPEN_ROOT_EXTS=new Set(['command']);
const LOCAL_SRC_BASENAMES=new Set(['dockerfile','makefile','rakefile','gemfile','procfile','license','readme']);
function isNativeOpenPath(rawPath){
  const norm=String(rawPath||'').trim().replace(/\\/g,'/').replace(/(?!^)\/+$/,'');
  const fileName=norm.split('/').filter(Boolean).pop()||'';
  const dot=fileName.lastIndexOf('.');
  if(dot<=0)return false;
  return NATIVE_OPEN_EXTS.has(fileName.slice(dot+1).toLowerCase());
}
function shortenLocalSourcePath(cleanPath){
  const norm=String(cleanPath||'').replace(/\\/g,'/');
  if(!norm)return '';
  try{
    const linesList=(typeof data!=='undefined'&&data&&Array.isArray(data.lines))?data.lines:[];
    let bestRel='';
    for(const l of linesList){
      const root=String(l?.context?.root_path||'').replace(/\\/g,'/').replace(/\/+$/,'');
      if(!root)continue;
      if(norm===root)continue;
      if(norm.startsWith(root+'/')){
        const rel=norm.slice(root.length+1);
        if(!bestRel||rel.length<bestRel.length)bestRel=rel;
      }
    }
    if(bestRel)return bestRel;
  }catch{}
  if(!norm.startsWith('/')&&!/^[a-z]:\//i.test(norm))return norm.replace(/^\.\//,'');
  const parts=norm.split('/').filter(Boolean);
  if(parts.length<=2)return norm;
  return parts.slice(-2).join('/');
}
function parseLocalSourceRef(rawSpec,opts={}){
  let s=String(rawSpec||'').trim();
  if(!s||/^(?:https?:|javascript:|data:|vbscript:|mailto:|#)/i.test(s))return null;
  if(/^\/(?:api|static)\//i.test(s))return null;
  let lineStart=0,lineEnd=0;
  let explicitHost=false;
  if(/^file:\/\//i.test(s)){
    explicitHost=true;
    const hashIdx=s.indexOf('#');
    let frag='';
    if(hashIdx>=0){frag=s.slice(hashIdx+1);s=s.slice(0,hashIdx);}
    s=s.replace(/^file:\/\/(?:localhost)?/i,'');
    try{s=decodeURIComponent(s);}catch{}
    if(/^\/[a-z]:\//i.test(s))s=s.slice(1);
    if(frag){
      const fm=frag.match(/^L?(\d+)(?:\s*-\s*L?(\d+))?$/i);
      if(fm){
        lineStart=parseInt(fm[1],10)||0;
        lineEnd=fm[2]?(parseInt(fm[2],10)||lineStart):lineStart;
      }
    }
  }
  if(!lineStart){
    const hm=s.match(/#L?(\d+)(?:-L?(\d+))?$/i);
    if(hm){
      lineStart=parseInt(hm[1],10)||0;
      lineEnd=hm[2]?(parseInt(hm[2],10)||lineStart):lineStart;
      s=s.slice(0,hm.index);
    }
  }
  if(!lineStart){
    const cm=s.match(/:(\d+)(?:-(\d+)|:(\d+))?$/);
    if(cm&&!/^[a-z]:$/i.test(s.slice(0,cm.index+1))){
      lineStart=parseInt(cm[1],10)||0;
      lineEnd=cm[2]?(parseInt(cm[2],10)||lineStart):lineStart;
      s=s.slice(0,cm.index);
    }
  }
  let rawClean=s.trim();
  if(!explicitHost&&opts.allowParentRel&&rawClean.includes('%')){
    try{rawClean=decodeURIComponent(rawClean);}catch{}
    if(/^(?:https?:|javascript:|data:|blob:|vbscript:|mailto:|\/\/)/i.test(rawClean))return null;
  }
  const cleanPath=rawClean.replace(/(?!^)\/+$/,'');
  if(!cleanPath)return null;
  if(!explicitHost){
    if(/^(?:[a-z]:[\\/]|\/(?:Users|Volumes|home|private|tmp|mnt|var|etc|opt|workspace)\/)/i.test(cleanPath)||(/^\/(?!\/).+/.test(cleanPath)&&lineStart>0)){
      explicitHost=true;
    }
  }
  const normSlash=cleanPath.replace(/\\/g,'/');
  const fileName=normSlash.split('/').filter(Boolean).pop()||'';
  if(!fileName)return null;
  const dot=fileName.lastIndexOf('.');
  const ext=dot>0?fileName.slice(dot+1).toLowerCase():'';
  const isNativeExt=Boolean(ext&&NATIVE_OPEN_EXTS.has(ext));
  if(!explicitHost){
    if(!opts.allowRelative)return null;
    const badRelRe=opts.allowParentRel?/[<>'"`()[\]{}*?]/:/[<>'"`()[\]{}*?]|^\.\.|\/\.\.\//;
    if(badRelRe.test(normSlash))return null;
    if(!opts.allowSpaces&&/\s/.test(normSlash))return null;
    const hasDir=normSlash.includes('/');
    if(opts.requireDir&&!hasDir&&!NATIVE_OPEN_ROOT_EXTS.has(ext))return null;
    const okExt=ext?(LOCAL_SRC_EXTS.has(ext)||isNativeExt):LOCAL_SRC_BASENAMES.has(fileName.toLowerCase());
    if(!okExt)return null;
    // Avoid mistaking hostnames like api.x.ai/v1/models or bare Python.app for local files.
    if(WEB_TLDS.has(ext)&&!hasDir)return null;
  }
  const shortPath=shortenLocalSourcePath(cleanPath)||fileName;
  const lineLabel=lineStart?(lineEnd>lineStart?`:${lineStart}-${lineEnd}`:`:${lineStart}`):'';
  return {rawPath:cleanPath,fileName,shortPath,lineStart,lineEnd,lineLabel,isHost:explicitHost,nativeOpen:isNativeExt};
}
function renderSourceFileChip(ref,customLabel=''){
  if(!ref)return '';
  const rawLbl=String(customLabel||'').trim();
  const normLbl=rawLbl.replace(/\\/g,'/').replace(/^\.\//,'').replace(/(?!^)\/+$/,'');
  const normShort=String(ref.shortPath||'').replace(/\\/g,'/');
  const normFile=String(ref.fileName||'');
  const normLblNoLoc=normLbl.replace(/(?:#L?\d+(?:-L?\d+)?|:\d+(?:[-:]\d+)?)$/i,'');
  let prefixHtml='';
  let displayName=normFile;
  if(!normLbl){
    displayName=normShort||normFile;
  }else if(normLblNoLoc===normShort||normLblNoLoc===ref.rawPath){
    displayName=normShort||normFile;
  }else if(normLblNoLoc===normFile){
    displayName=normFile;
  }else{
    prefixHtml=`${esc(rawLbl)} `;
    displayName=normFile;
  }
  const tipPath=ref.shortPath!==ref.rawPath?`${ref.shortPath}${ref.lineLabel} (${ref.rawPath})`:`${ref.rawPath}${ref.lineLabel}`;
  const locHtml=ref.lineLabel?`<span class="md-file-ref-loc">${esc(ref.lineLabel)}</span>`:'';
  const lsAttr=ref.lineStart?` data-line-start="${ref.lineStart}"`:'';
  const leAttr=ref.lineEnd?` data-line-end="${ref.lineEnd}"`:'';
  const isNativeOpen=Boolean(ref.nativeOpen);
  const nativeAttr=isNativeOpen?' data-native-open="1"':'';
  const chipCls=isNativeOpen?'md-file-ref is-native-open':'md-file-ref';
  const extArrow=isNativeOpen?'<span class="md-file-ref-ext" aria-hidden="true">↗</span>':'';
  const tipAction=isNativeOpen?'点击用系统默认应用打开':'点击预览源码';
  return `${prefixHtml}<button type="button" class="${chipCls}" data-cmd="ctxpreviewsrc" data-src-path="${esc(ref.rawPath)}"${lsAttr}${leAttr}${nativeAttr} title="${esc(tipPath+' · '+tipAction)}"><span class="md-file-ref-ico" aria-hidden="true">${fileTypeIconHtml(ref.fileName)}</span><span class="md-file-ref-name">${esc(displayName)}</span>${locHtml}${extArrow}</button>`;
}
function renderCodeHeadFileLink(ref){
  if(!ref)return '';
  const label=ref.shortPath||ref.fileName;
  const lsAttr=ref.lineStart?` data-line-start="${ref.lineStart}"`:'';
  const leAttr=ref.lineEnd?` data-line-end="${ref.lineEnd}"`:'';
  const locHtml=ref.lineLabel?`<span class="md-code-file-loc">${esc(ref.lineLabel)}</span>`:'';
  return `<button type="button" class="md-code-file-btn" data-cmd="ctxpreviewsrc" data-src-path="${esc(ref.rawPath)}"${lsAttr}${leAttr} title="${esc('点击在右侧预览 '+label+ref.lineLabel)}"><span class="md-code-file-name">${esc(label)}</span>${locHtml}<span class="md-link-arrow" aria-hidden="true">↗</span></button>`;
}
function extractCodeBlockFileRef(fenceMeta,codeStr){
  const meta=String(fenceMeta||'').trim();
  if(meta){
    const tok=meta.split(/\s+/)[0].replace(/^(?:file|path)=/i,'').replace(/^["']|["']$/g,'');
    const ref=parseLocalSourceRef(tok,{allowRelative:true,requireDir:false});
    if(ref)return ref;
  }
  const firstLine=String(codeStr||'').split('\n').find(l=>l.trim().length>0)||'';
  const trimmed=firstLine.trim();
  let commentBody='';
  if(/^#\s+/.test(trimmed))commentBody=trimmed.replace(/^#+\s+/,'').trim();
  else if(/^\/\/\s*/.test(trimmed))commentBody=trimmed.replace(/^\/\/\s*/,'').trim();
  else if(/^\/\*\s*([\s\S]*?)\s*\*\/$/.test(trimmed))commentBody=trimmed.replace(/^\/\*\s*|\s*\*\/$/g,'').trim();
  else if(/^<!--\s*([\s\S]*?)\s*-->$/.test(trimmed))commentBody=trimmed.replace(/^<!--\s*|\s*-->$/g,'').trim();
  else if(/^--\s+/.test(trimmed))commentBody=trimmed.replace(/^--\s+/,'').trim();
  if(!commentBody)return null;
  const cand=commentBody.replace(/^(?:file|path)\s*:\s*/i,'').split(/\s+/)[0].replace(/[,;)]+$/,'');
  return parseLocalSourceRef(cand,{allowRelative:true,requireDir:true});
}
function renderDiffBlock(codeStr){
  const lines=String(codeStr||'').split('\n');
  let fileName='',adds=0,dels=0,hunkStart=0;
  for(const l of lines){
    if(!fileName&&l.startsWith('+++ ')){
      const cand=l.slice(4).trim().replace(/^[ab]\//,'');
      if(cand&&cand!=='/dev/null')fileName=cand;
    }else if(!fileName&&l.startsWith('diff --git ')){
      const parts=l.split(/\s+/);
      const cand=(parts[3]||parts[2]||'').replace(/^[ab]\//,'');
      if(cand)fileName=cand;
    }
    if(!hunkStart&&l.startsWith('@@')){
      const hm=l.match(/\+(\d+)/);
      if(hm)hunkStart=parseInt(hm[1],10)||0;
    }
    if(l.startsWith('+')&&!l.startsWith('+++'))adds++;
    else if(l.startsWith('-')&&!l.startsWith('---'))dels++;
  }
  const rowsHtml=lines.map(l=>{
    const cls=(l.startsWith('diff --git ')||l.startsWith('index ')||l.startsWith('--- ')||l.startsWith('+++ '))?'is-meta'
      :l.startsWith('@@')?'is-hunk'
      :l.startsWith('+')?'is-add'
      :l.startsWith('-')?'is-del'
      :'is-ctx';
    return `<div class="diff-line ${cls}">${esc(l||' ')}</div>`;
  }).join('');
  const fileEl=fileName
    ?`<button type="button" class="md-diff-file-btn" data-cmd="ctxpreviewsrc" data-src-path="${esc(fileName)}"${hunkStart?` data-line-start="${hunkStart}"`:''} title="${esc('点击在右侧预览 '+fileName)}">${fileTypeIconHtml(fileName)}<code class="md-diff-file">${esc(fileName)}</code><span class="md-link-arrow" aria-hidden="true">↗</span></button>`
    :`${ICONS.diff}<code class="md-diff-file">代码改动</code>`;
  return `<div class="md-diff-card"><div class="md-diff-head"><span class="md-diff-title">${fileEl}<span class="diff-stat-add">+${adds}</span><span class="diff-stat-del">-${dels}</span></span><button type="button" class="icon-btn-xs" data-copy-code="1" title="复制补丁" aria-label="复制补丁">${ICONS.copy}</button></div><div class="md-diff-body"><div class="md-diff-inner">${rowsHtml}</div></div></div>`;
}
const WEB_TLDS=new Set(['com','org','net','io','ai','dev','app','co','cn','gov','edu','me','tv','gg','xyz','cloud','tech','site','info','biz','uk','jp','de','fr','kr','hk','tw','sg','au','ca','eu','in','us','pro','chat','page','wiki','live','online','news','blog','docs','store','shop','work','team','studio','design']);
function resolveInlineLink(raw){
  const s=String(raw||'').trim();
  if(!s||/[\s<>'"]/.test(s))return null;
  if(/^(?:javascript|data|vbscript):/i.test(s))return null;
  if(/^https?:\/\/[^\s<>'"]+$/i.test(s))return {href:s,label:s};
  const m=s.match(/^((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,12}))(?::\d{2,5})?(?:\/[^\s<>'"]*)?$/i);
  if(!m)return null;
  const host=m[1],tld=m[2].toLowerCase();
  if(!WEB_TLDS.has(tld))return null;
  if(tld==='app'&&host.split('.').length===2&&/^[A-Z]/.test(host))return null;
  return {href:'https://'+s,label:s};
}
function splitUrlTrailing(raw){
  let url=raw,tail='';
  while(url){
    const ch=url.slice(-1);
    if(ch===')'){
      const opens=(url.match(/\(/g)||[]).length,closes=(url.match(/\)/g)||[]).length;
      if(closes>opens){tail=ch+tail;url=url.slice(0,-1);continue;}
      break;
    }
    if(/[.,;:!?}\]。，；：！？）】》」』、]/.test(ch)){tail=ch+tail;url=url.slice(0,-1);continue;}
    break;
  }
  return [url,tail];
}
function classifyInlineCodeKind(rawCode){
  const s=String(rawCode||'').trim();
  if(!s)return '';
  if(/^(?:(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+\/\S+|\/(?:api|health|ws|static|v\d)\b\S*|(?:127\.0\.0\.1|localhost)(?::\d+)?(?:\/\S*)?|(?:file|https?|wss?):\/\/)$/i.test(s)){
    return 'is-route';
  }
  if(/(?:=\s*(?:ok|pass(?:ed)?|true)\s*$)|^(?:200\s*OK|OK|PASS(?:ED)?|\d+\/\d+\s+(?:OK|Pass))$/i.test(s)){
    return 'is-ok';
  }
  if(/^(?:(?:python3?|node|npm|npx|pnpm|yarn|uv|pip3?|git|curl|bash|zsh|sh|chmod|mkdir|rm|cp|mv|ls|cat|grep|rg|sed|awk|lsof|ps|kill|sqlite3|pytest|playwright)\s+\S|(?:PRAGMA|SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP)\s+\S)/i.test(s)){
    return 'is-cmd';
  }
  if(/^(?:\.[a-z0-9_-]+\/\S+|~\/\S+|(?:\S+\/)?[a-z0-9._-]+\.(?:sqlite3?|db|pid|sock|lock|env))$/i.test(s)){
    return 'is-path';
  }
  return '';
}
function maskMarkdownCodeSpans(rawText,opts={}){
  const src=String(rawText||'');
  if(!src||(!src.includes('`')&&!src.includes('~')))return src;
  let masked=src.replace(/(^|\n)([ \t]*(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:\n[ \t]*\3[ \t]*(?=\n|$)|$))/g,(_,lead,block)=>lead+block.replace(/[^\n]/g,' '));
  if(masked.includes('`')){
    masked=masked.replace(/(`+)(?!`)([^`\n]+?(?:\n(?!\s*\n)[^`\n]+?)*)(?<!`)\1(?!`)/g,m=>m.replace(/[^\n]/g,' '));
    if(opts&&opts.streaming){
      masked=masked.replace(/(`+)(?!`)[^`\n]*$/g,m=>m.replace(/[^\n]/g,' '));
    }
  }
  return masked;
}
function hasStreamingQuestionTag(rawText){
  const src=String(rawText||'');
  if(!src||!/\[veeco_question/i.test(src))return false;
  const masked=maskMarkdownCodeSpans(src,{streaming:true});
  return /\[VEECO_QUESTIONS?\b/i.test(masked);
}
function _findFirstUncoveredProtocolOpen(masked,closedSpans,includeVeeco){
  const openTagRe=includeVeeco
    ?/(?:\[VEECO_(?:QUESTIONS?|SUMMARY|PEER_INQUIRY)\]|<\s*(?:[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls|invoke|parameter)\b|(?:antml:)?(?:function_calls|tool_call)\b)[^>]*>)/gi
    :/<\s*(?:[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls|invoke|parameter)\b|(?:antml:)?(?:function_calls|tool_call)\b)[^>]*>/gi;
  let om;
  while((om=openTagRe.exec(masked))!==null){
    const idx=om.index;
    if(!closedSpans.some(([cs,ce])=>idx>=cs&&idx<ce))return idx;
  }
  return -1;
}
function stripStreamingProtocolTags(rawText){
  const src=String(rawText||'');
  if(!src||(!src.includes('[')&&!src.includes('<')))return src;
  const masked=maskMarkdownCodeSpans(src,{streaming:true});
  if(!masked.includes('[')&&!masked.includes('<'))return src;
  const closedSpans=[];
  const closedSpecs=[
    /\[VEECO_(?:QUESTIONS?|SUMMARY|PEER_INQUIRY)\][\s\S]*?\[(?:\/|\\)VEECO_(?:QUESTIONS?|SUMMARY|PEER_INQUIRY)\]/gi,
    /<\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls)\b[^>]*>[\s\S]*?<\/\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls)\s*>/gi,
    /<\s*(?:antml:)?(?:function_calls|tool_call)\b[^>]*>[\s\S]*?<\/\s*(?:antml:)?(?:function_calls|tool_call)\s*>/gi,
    /<\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:invoke|parameter)\b[^>]*>[\s\S]*?<\/\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:invoke|parameter)\s*>/gi,
  ];
  for(const re of closedSpecs){
    let m;
    while((m=re.exec(masked))!==null){
      closedSpans.push([m.index,m.index+m[0].length]);
    }
  }
  const spans=closedSpans.slice();
  const unclosedIdx=_findFirstUncoveredProtocolOpen(masked,closedSpans,true);
  if(unclosedIdx>=0){
    spans.push([unclosedIdx,src.length]);
  }else{
    const maxClosedEnd=closedSpans.reduce((mx,sp)=>Math.max(mx,sp[1]),0);
    const tailMasked=masked.slice(maxClosedEnd);
    const partTail=tailMasked.match(/(?:\[(?:VEECO(?:_(?:Q(?:U(?:E(?:S(?:T(?:I(?:O(?:N(?:S)?)?)?)?)?)?)?)?|S(?:U(?:M(?:M(?:A(?:R(?:Y)?)?)?)?)?)?|P(?:E(?:E(?:R(?:_(?:I(?:N(?:Q(?:U(?:I(?:R(?:Y)?)?)?)?)?)?)?)?)?)?)?)?)?|V(?:E(?:E(?:C)?)?)?)?|<\s*(?:\/\s*)?(?:[|｜│]+[\s|｜│A-Za-z0-9_="'-]*|ant(?:m(?:l(?::[A-Za-z_]*)?)?)?|func(?:t(?:i(?:o(?:n(?:_(?:c(?:a(?:l(?:l(?:s)?)?)?)?)?)?)?)?)?)?|tool_(?:c(?:a(?:l(?:l)?)?)?)?))$/i);
    if(partTail&&typeof partTail.index==='number'){
      spans.push([maxClosedEnd+partTail.index,src.length]);
    }
  }
  const orphanTagRe=/<\/?\s*[|｜│]+\s*DSML\s*[|｜│]+[^>]*>/gi;
  let om;
  while((om=orphanTagRe.exec(masked))!==null){
    spans.push([om.index,om.index+om[0].length]);
  }
  if(!spans.length)return src;
  spans.sort((a,b)=>a[0]-b[0]||(b[1]-a[1]));
  let out='';
  let cur=0;
  for(const [sIdx,eIdx] of spans){
    if(eIdx<=cur)continue;
    if(sIdx>cur)out+=src.slice(cur,sIdx);
    cur=Math.max(cur,eIdx);
  }
  if(cur<src.length)out+=src.slice(cur);
  return out.replace(/\n{3,}/g,'\n\n').trimEnd();
}
function _escapeJsonControlCharsInStrings(rawJson){
  let out='',inStr=false,escNext=false;
  for(let i=0;i<rawJson.length;i++){
    const ch=rawJson[i];
    if(inStr){
      if(escNext){out+=ch;escNext=false;}
      else if(ch==='\\'){out+=ch;escNext=true;}
      else if(ch==='"'){out+=ch;inStr=false;}
      else if(ch==='\n'){out+='\\n';}
      else if(ch==='\r'){out+='\\r';}
      else if(ch==='\t'){out+='\\t';}
      else{out+=ch;}
    }else{
      if(ch==='"')inStr=true;
      out+=ch;
    }
  }
  return out;
}
function parseQuestionJson(text){
  try{return JSON.parse(text);}catch{
    const repaired=_escapeJsonControlCharsInStrings(text).replace(/,\s*([}\]])/g,'$1');
    try{return JSON.parse(repaired);}catch{return null;}
  }
}
function parseInlineVeecoQuestionPayload(innerRaw){
  let s=String(innerRaw||'').trim();
  if(!s||/^[.。…\s\-_*]+$/.test(s)||/^<[^>\n]{1,40}>$/.test(s))return null;
  const unwrapped=s.replace(/^\s*(?:`{3,}|~{3,})[a-z0-9_-]*[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*(?:`{3,}|~{3,})\s*$/i,'$1').trim();
  if(unwrapped.startsWith('{')||unwrapped.startsWith('[')){
    let parsed=parseQuestionJson(unwrapped);
    if(parsed===null){
      // A single-question response may omit both closing delimiters of the batch wrapper.
      const wrapper=unwrapped.match(/^\{\s*"questions"\s*:\s*\[\s*(?=\{)/);
      if(wrapper)parsed=parseQuestionJson(unwrapped.slice(wrapper[0].length));
    }
    if(Array.isArray(parsed)&&parsed.length)parsed={questions:parsed};
    if(parsed&&typeof parsed==='object'){
      const normOpts=rawOpts=>Array.isArray(rawOpts)?rawOpts.slice(0,6).map((o,idx)=>{
        if(typeof o==='string'&&o.trim())return {label:o.trim(),detail:'',recommended:idx===0};
        if(o&&typeof o==='object'){
          const lbl=String(o.label||o.title||'').trim();
          if(!lbl)return null;
          return {label:lbl,detail:String(o.detail||o.desc||o.description||'').trim(),recommended:Boolean(o.recommended)};
        }
        return null;
      }).filter(Boolean):[];
      const rawItems=Array.isArray(parsed.questions)&&parsed.questions.length?parsed.questions:null;
      const qList=[];
      if(rawItems){
        for(const it of rawItems.slice(0,8)){
          if(typeof it==='string'&&it.trim())qList.push({question:it.trim(),context:'',options:[]});
          else if(it&&typeof it==='object'){
            const qt=String(it.question||it.prompt||it.title||it.text||'').trim();
            if(qt)qList.push({question:qt,context:String(it.context||it.summary||'').trim(),options:normOpts(it.options)});
          }
        }
      }else{
        const qt=String(parsed.question||parsed.prompt||parsed.text||parsed.ask||parsed.message||parsed.title||'').trim();
        if(qt)qList.push({question:qt,context:String(parsed.context||parsed.summary||'').trim(),options:normOpts(parsed.options)});
      }
      if(qList.length){
        return {
          questions:qList,
          context:String(parsed.context||parsed.summary||'').trim(),
          category:String(parsed.category||'').trim().toLowerCase(),
          risk:String(parsed.risk||'').trim().toLowerCase(),
        };
      }
    }
  }
  if(/^\{\s*"|^\[\s*\{/.test(unwrapped)){
    return {questions:[{question:'提问数据不完整，请补充答复或让助手重新列出选项。',options:[]}],category:'missing_info'};
  }
  const clean=unwrapped.replace(/\r/g,'').trim();
  if(!clean||/^[.。…\s\-_*]+$/.test(clean))return null;
  const rawLines=clean.split('\n').map(l=>l.trim()).filter(Boolean);
  if(!rawLines.length)return null;
  const optRe=/^(?:[-*•]\s+|\d+[.、)]\s+)(?:\*{1,2})?(?:((?:方案|选项)\s*[A-F1-4一二三四]|[A-F1-4])(?![A-Za-z0-9_])(?:\s*[（(]\s*(推荐|默认|建议|recommended)\s*[)）]\s*[：:.、)）·—–\-\s]*|\s*[：:.、)）·—–\-]\s*|\s+))?(.+)$/i;
  const hasBullet=rawLines.some(l=>/^[-*•]\s+/.test(l));
  const numItems=[];
  const leadLines=[];
  for(const ln of rawLines){
    const nm=ln.match(/^\d+[.、)]\s+(.+)$/);
    if(nm)numItems.push(nm[1].trim());
    else if(!numItems.length)leadLines.push(ln.replace(/^#{1,6}\s+/,'').trim());
  }
  const qLikeCnt=numItems.filter(x=>/[?？]$/.test(x)||/(?:什么|哪|是否|多少|如何|怎么|吗|请提供|发我)/.test(x)).length;
  if(!hasBullet&&numItems.length>=2&&qLikeCnt>=2){
    return {
      questions:numItems.slice(0,8).map((q,idx)=>({question:q,context:idx===0?leadLines.join(' '):'',options:[]})),
      context:leadLines.join(' '),
      category:'missing_info',
      risk:'low',
    };
  }
  const opts=[];
  const nonOpt=[];
  for(const ln of rawLines){
    const om=ln.match(optRe);
    if(om&&(hasBullet||!/[?？]$/.test(ln))){
      let body=String(om[3]||'').replace(/^\*{1,2}|\*{1,2}$/g,'').trim();
      const isRec=Boolean(om[2])||/[（(\[]\s*(?:推荐|默认|建议|recommended)\s*[)）\]]/i.test(body);
      body=body.replace(/[（(\[]\s*(?:推荐|默认|建议|recommended)\s*[)）\]]/gi,'').trim();
      let lbl=body,det='';
      for(const sep of ['：',':',' — ',' - ']){
        const pos=body.indexOf(sep);
        if(pos>=2&&pos<=44&&body.length-pos-sep.length>=4){
          lbl=body.slice(0,pos).trim();
          det=body.slice(pos+sep.length).trim();
          break;
        }
      }
      if(lbl)opts.push({label:lbl,detail:det,recommended:isRec});
    }else{
      nonOpt.push(ln.replace(/^(?:#{1,6}\s+|>\s+)/,'').trim());
    }
  }
  if(opts.length>=2){
    const qLine=[...nonOpt].reverse().find(x=>/[?？:：]$/.test(x))||nonOpt[nonOpt.length-1]||'请确认以下选项：';
    const ctx=nonOpt.filter(x=>x!==qLine).join(' ').trim();
    return {questions:[{question:qLine,context:ctx,options:opts.slice(0,6)}],context:ctx,category:'decision',risk:'low'};
  }
  const paras=clean.split(/\n\s*\n/).map(p=>p.replace(/^(?:#{1,6}\s+|>\s+)/gm,'').replace(/\s*\n\s*/g,' ').trim()).filter(Boolean);
  if(!paras.length)return null;
  let qTxt='',ctxTxt='';
  if(paras.length===1){
    qTxt=paras[0];
  }else if(paras.join(' ').length<=180&&/[?？]/.test(paras[0])){
    qTxt=paras.join(' ');
  }else{
    let qIdx=paras.length-1;
    for(let k=paras.length-1;k>=0;k--){
      if(/[?？]/.test(paras[k])||/(?:请|发我|提供|补充|确认|告诉)/.test(paras[k])){qIdx=k;break;}
    }
    qTxt=paras[qIdx];
    ctxTxt=paras.filter((_,idx)=>idx!==qIdx).join(' ');
  }
  return {questions:[{question:qTxt,context:ctxTxt,options:[]}],context:ctxTxt,category:'missing_info',risk:'low'};
}
function extractSettledProtocolBlocks(rawText){
  const src=String(rawText||'');
  const settledProtoRe=/\[veeco_(?:questions?|summary|peer_inquiry)|<\s*(?:\/?\s*[|｜│]+\s*dsml\s*[|｜│]+|(?:antml:)?(?:function_calls|tool_call)\b)/i;
  if(!src||!settledProtoRe.test(src))return {text:src,qaBlocks:[]};
  const masked=maskMarkdownCodeSpans(src,{streaming:false});
  if(!settledProtoRe.test(masked))return {text:src,qaBlocks:[]};
  const actions=[];
  const closedToolSpans=[];
  const closedBlockSpecs=[
    /\[VEECO_SUMMARY\][\s\S]*?\[(?:\/|\\)VEECO_SUMMARY\]/gi,
    /\[VEECO_PEER_INQUIRY\][\s\S]*?\[(?:\/|\\)VEECO_PEER_INQUIRY\]/gi,
    /<\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls)\b[^>]*>[\s\S]*?<\/\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls)\s*>/gi,
    /<\s*(?:antml:)?(?:function_calls|tool_call)\b[^>]*>[\s\S]*?<\/\s*(?:antml:)?(?:function_calls|tool_call)\s*>/gi,
    /<\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:invoke|parameter)\b[^>]*>[\s\S]*?<\/\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:invoke|parameter)\s*>/gi,
  ];
  for(const re of closedBlockSpecs){
    let m;
    while((m=re.exec(masked))!==null){
      closedToolSpans.push([m.index,m.index+m[0].length]);
      actions.push({start:m.index,end:m.index+m[0].length,kind:'strip'});
    }
  }
  const unclosedSettledIdx=_findFirstUncoveredProtocolOpen(masked,closedToolSpans,false);
  if(unclosedSettledIdx>=0){
    actions.push({start:unclosedSettledIdx,end:src.length,kind:'strip'});
  }
  const orphanSettledRe=/<\/?\s*[|｜│]+\s*DSML\s*[|｜│]+[^>]*>/gi;
  let osm;
  while((osm=orphanSettledRe.exec(masked))!==null){
    actions.push({start:osm.index,end:osm.index+osm[0].length,kind:'strip'});
  }
  const qRe=/\[VEECO_QUESTIONS?\]([\s\S]*?)\[(?:\/|\\)VEECO_QUESTIONS?\]/gi;
  let qm;
  let hasClosedQ=false;
  while((qm=qRe.exec(masked))!==null){
    const bStart=qm.index,bEnd=qm.index+qm[0].length;
    const tagOpenLen=masked.slice(bStart).indexOf(']')+1;
    const tagCloseIdx=masked.lastIndexOf('[',bEnd-1);
    const innerOrig=src.slice(bStart+tagOpenLen,tagCloseIdx);
    const trimmedInner=innerOrig.trim();
    const atLineStart=bStart===0||src[bStart-1]==='\n'||!src.slice(0,bStart).split('\n').pop().trim();
    const isLikelyReal=trimmedInner.startsWith('{')||trimmedInner.startsWith('[')||/^`{3,}/m.test(trimmedInner)||((innerOrig.includes('\n')||atLineStart)&&trimmedInner.length>=4)||(trimmedInner.length>=6&&/[?？]|(?:请|哪|什么|是否|确认|选择|提供|补充|发我|告诉我)/.test(trimmedInner));
    if(!isLikelyReal)continue;
    const parsed=parseInlineVeecoQuestionPayload(innerOrig);
    if(!parsed)continue;
    hasClosedQ=true;
    actions.push({start:bStart,end:bEnd,kind:'qa',parsed});
  }
  if(!hasClosedQ){
    const um=masked.match(/(?:^|\n)[ \t]*\[VEECO_QUESTIONS?\][ \t]*(?:\r?\n([\s\S]+)|(\{[\s\S]+))$/i);
    if(um&&typeof um.index==='number'){
      const leadNl=src[um.index]==='\n'?1:0;
      const bStart=um.index+leadNl;
      const openEnd=src.indexOf(']',bStart)+1;
      const innerOrig=src.slice(openEnd);
      const parsed=parseInlineVeecoQuestionPayload(innerOrig);
      if(parsed){
        actions.push({start:bStart,end:src.length,kind:'qa',parsed});
      }
    }
  }
  if(!actions.length)return {text:src,qaBlocks:[]};
  actions.sort((a,b)=>(a.start-b.start)||(b.end-a.end));
  const qaBlocks=[];
  let out='',cur=0;
  for(const act of actions){
    if(act.end<=cur)continue;
    if(act.start<cur){
      if(act.kind==='strip'){cur=Math.max(cur,act.end);}
      continue;
    }
    out+=src.slice(cur,act.start);
    if(act.kind==='qa'){
      const idx=qaBlocks.length;
      qaBlocks.push(act.parsed);
      out+=`\n\n@@VEECO_QA_INLINE_${idx}@@\n\n`;
    }
    cur=act.end;
  }
  if(cur<src.length)out+=src.slice(cur);
  return {text:out.replace(/\n{3,}/g,'\n\n').trim(),qaBlocks};
}
function renderInlineProtocolQuestionCard(parsed,inlineFn){
  if(!parsed||!Array.isArray(parsed.questions)||!parsed.questions.length)return '';
  const isHighRisk=parsed.category==='high_risk'||parsed.risk==='high';
  const toneCls=isHighRisk?' is-high-risk':'';
  const qMarkIco=isHighRisk
    ?'<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M10.3 3.9 2.4 17.5a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><line x1="12" y1="9.5" x2="12" y2="13.5"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>'
    :'<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M9.4 9.5a2.7 2.7 0 0 1 5.2.9c0 1.8-2.6 2.2-2.6 3.7"/><line x1="12" y1="17.2" x2="12.01" y2="17.2"/></svg>';
  const arrowIco='<svg class="icon ap-qa-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></svg>';
  const renderQText=txt=>typeof inlineFn==='function'?inlineFn(String(txt||'')):esc(String(txt||''));
  const itemsHtml=parsed.questions.map((qItem,qIdx)=>{
    const opts=Array.isArray(qItem.options)?qItem.options:[];
    const hasOpts=opts.length>0;
    const subCtx=qItem.context||(qIdx===0&&parsed.context!==qItem.question?parsed.context:'')||'';
    const replyBtn=(!hasOpts&&qIdx===parsed.questions.length-1)
      ?'<div class="ap-qa-dock-head-r"><button type="button" class="ap-qa-inline-reply-btn" data-qa-inline-focus="1" title="定位到下方输入框补充回复">去回复</button></div>'
      :'';
    const optsHtml=hasOpts
      ?`<div class="ap-qa-opt-list">${opts.map((opt,idx)=>{
          const rawLbl=String(opt.label||'').trim();
          const recRe=/\s*[（(]\s*(?:推荐|Recommended)\s*[)）]\s*/gi;
          const isRec=Boolean(opt.recommended||recRe.test(rawLbl));
          const cleanLbl=rawLbl.replace(recRe,'').trim()||rawLbl;
          const det=String(opt.detail||'').trim();
          const showDet=det&&det!==cleanLbl&&det!==rawLbl;
          return `<button type="button" class="ap-qa-opt-row${isRec?' is-rec':''}" data-qa-inline-fill="${esc(cleanLbl)}">
            <span class="ap-qa-opt-num" aria-hidden="true">${idx+1}</span>
            <span class="ap-qa-opt-main">${isRec?`<span class="ap-qa-opt-rec">${viewUiText('推荐')}</span>`:''}<span class="ap-qa-opt-lbl">${esc(cleanLbl)}</span>${showDet?`<span class="ap-qa-opt-sep" aria-hidden="true">·</span><span class="ap-qa-opt-detail">${esc(det)}</span>`:''}</span>
            <span class="ap-qa-opt-arrow" aria-hidden="true">${arrowIco}</span>
          </button>`;
        }).join('')}</div>`
      :'';
    return `<div class="ap-qa-inline-item">
      <header class="ap-qa-dock-head">
        <div class="ap-qa-dock-head-l">
          <span class="ap-qa-dock-ico-wrap" aria-hidden="true">${qMarkIco}</span>
          <p class="ap-qa-question">${parsed.questions.length>1?`<span class="ap-qa-inline-idx">${qIdx+1}.</span>`:''}<span>${renderQText(qItem.question)}</span></p>
        </div>
        ${replyBtn}
      </header>
      ${subCtx?`<p class="ap-qa-subctx">${renderQText(subCtx)}</p>`:''}
      ${optsHtml}
    </div>`;
  }).join('');
  return `<section class="ap-qa-inline-card${toneCls}" aria-label="待确认问题">${itemsHtml}</section>`;
}
function stabilizeStreamingMarkdown(rawText){
  const raw=stripStreamingProtocolTags(String(rawText||'').replace(/\r/g,''));
  if(!raw)return '';
  const lines=raw.split('\n');
  let inFence=false;
  let fenceLineIdx=-1;
  for(let i=0;i<lines.length;i++){
    if(lines[i].trim().startsWith('```')){
      if(!inFence){inFence=true;fenceLineIdx=i;}
      else{inFence=false;fenceLineIdx=-1;}
    }
  }
  if(inFence){
    // Inside an open fenced code/diff block: strip partial closing backtick line (` or ``) so it does not flash inside code.
    if(lines.length-1>fenceLineIdx&&/^\s*`{1,2}\s*$/.test(lines[lines.length-1])){
      lines.pop();
    }
    return lines.join('\n');
  }
  // Outside code fences: suppress unstable trailing block openers that would flash as plain <p> then jump into cards/headings/tables.
  while(lines.length){
    const tailTrim=lines[lines.length-1].trim();
    if(!tailTrim)break;
    if(/^`{1,2}$/.test(tailTrim)||/^#{1,6}$/.test(tailTrim)||/^[-*+]$/.test(tailTrim)||/^\d+\.$/.test(tailTrim)){
      lines.pop();
      continue;
    }
    // Partial table separator right after a pipe header row -> auto-complete separator so table mounts on first frame.
    if(lines.length>=2&&lines[lines.length-2].includes('|')&&/^\|?[\s:-]+\|?[\s|:-]*$/.test(tailTrim)&&!lines[lines.length-2].trim().startsWith('>')){
      if(!/^\|?\s*:?-{3,}:?\s*\|/.test(tailTrim)){
        const cols=Math.max(2,lines[lines.length-2].trim().replace(/^\||\|$/g,'').split('|').length);
        lines[lines.length-1]='| '+Array.from({length:cols},()=>'---').join(' | ')+' |';
      }
      break;
    }
    // Standalone unconfirmed pipe header row (no separator line yet, previous line not a table row) -> hold 1 line to avoid <p> -> <table> jump.
    const prevLine=lines.length>=2?lines[lines.length-2].trim():'';
    if(/^\s*\|?.+\|.+\|?\s*$/.test(lines[lines.length-1])&&!prevLine.includes('|')&&!/^[-*+]\s|^\d+\.\s/.test(tailTrim)){
      lines.pop();
      continue;
    }
    break;
  }
  if(!lines.length)return '';
  let last=lines[lines.length-1];
  // 1) Strip/stabilize unclosed markdown image or link at tail so 120-char raw `(file:///...)` URLs never explode and collapse.
  last=last.replace(/!\[[^\]]*\]\([^)\n]*$/,'').replace(/!\[[^\]]*$/,'');
  last=last.replace(/\[([^\]]+)\]\([^)\n]*$/,'$1');
  // 2) Stabilize unclosed inline backtick spans on the active trailing line.
  const tickRuns=[];
  const tickRe=/`+/g;
  let tm;
  while((tm=tickRe.exec(last))!==null){
    tickRuns.push({idx:tm.index,len:tm[0].length});
  }
  let openTick=null;
  for(const r of tickRuns){
    if(!openTick)openTick=r;
    else if(r.len===openTick.len)openTick=null;
  }
  if(openTick){
    const afterOpen=last.slice(openTick.idx+openTick.len);
    if(!afterOpen.trim()){
      last=last.slice(0,openTick.idx);
    }else{
      last=last+'`'.repeat(openTick.len);
    }
  }
  // 3) Auto-close unclosed **bold**, ~~del~~, ==mark== outside backtick spans on the active trailing line.
  const outsideCode=last.replace(/(`+)(?!`)(.+?)(?<!`)\1(?!`)/g,'');
  for(const delim of ['**','~~','==']){
    const escD=delim.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
    const count=(outsideCode.match(new RegExp(escD,'g'))||[]).length;
    if(count%2===1){
      const lastPos=last.lastIndexOf(delim);
      if(lastPos>=0){
        const afterD=last.slice(lastPos+delim.length);
        if(!afterD.trim())last=last.slice(0,lastPos);
        else last=last+delim;
      }
    }
  }
  lines[lines.length-1]=last;
  return lines.join('\n');
}
function markdown(text,opts={}){
  const suppressDiff=Boolean(opts&&opts.suppressDiff);
  let suppressedDiffs=0;
  const protoExtracted=extractSettledProtocolBlocks(String(text||'').replace(/\r/g,''));
  const qaInlineBlocks=protoExtracted.qaBlocks;
  const lines=protoExtracted.text.split('\n'),html=[];
  const inline=rawText=>{
    const tokens=[];
    const plainTokens=[];
    const stash=(markup,plain='')=>{const idx=tokens.length;tokens.push(markup);plainTokens.push(plain);return `\uE000${idx}\uE001`;};
    const unwrapLabel=rawLbl=>String(rawLbl||'').replace(/\uE000(\d+)\uE001/g,(_,i)=>plainTokens[Number(i)]||'').trim();
    let s=String(rawText||'');
    s=s.replace(/(`+)(?!`)(.+?)(?<!`)\1(?!`)/g,(_,ticks,rawCode)=>{
      let code=rawCode;
      if(ticks.length>=2&&code.length>=2&&code.startsWith(' ')&&code.endsWith(' ')&&code.trim().length>0){
        code=code.slice(1,-1);
      }
      const link=resolveInlineLink(code);
      if(link)return stash(`<a class="md-code-link" href="${esc(link.href)}" target="_blank" rel="noopener noreferrer"><code>${esc(link.label)}</code><span class="md-link-arrow" aria-hidden="true">↗</span></a>`,code);
      const srcRef=parseLocalSourceRef(code,{allowRelative:true,requireDir:true});
      if(srcRef)return stash(renderSourceFileChip(srcRef),code);
      const semCls=classifyInlineCodeKind(code);
      return stash(`<code class="md-inline-code${semCls?' '+semCls:''}">${esc(code)}</code>`,code);
    });
    s=s.replace(/<br\s*\/?>/gi,()=>stash('<br>',' '));
    s=s.replace(/!\[([^\]]*)\]\(([^)\n]+)\)/g,(full,alt,rawSpec)=>{
      const url=cleanMdUrlSpec(rawSpec);
      if(isSafeLocalImageUrl(url)){
        const resolvedUrl=typeof peerAssetUrl==='function'?peerAssetUrl(url):url;
        return stash(withImageCopy(`<button type="button" class="md-img-trigger is-inline" data-cmd="imgpreview" data-key="${esc(resolvedUrl)}" data-caption="${esc(alt||viewUiText('图片预览'))}" title="${viewUiText('点击查看大图')}"><img class="md-img-inline" src="${esc(resolvedUrl)}" alt="${esc(alt)}" loading="lazy"></button>`,'is-inline'),alt);
      }
      if(/^https?:\/\//i.test(url))return stash(`<a class="md-ext-img" href="${esc(url)}" target="_blank" rel="noopener noreferrer">🖼 ${esc(alt||'查看图片')} ↗</a>`,alt);
      return stash(esc(full),alt);
    });
    s=s.replace(/\[([^\]]+)\]\(([^)\n]+)\)/g,(_,label,rawSpec)=>{
      const url=cleanMdUrlSpec(rawSpec);
      const cleanLbl=unwrapLabel(label);
      const srcRef=parseLocalSourceRef(url,{allowRelative:true,requireDir:false,allowSpaces:true,allowParentRel:true});
      if(srcRef){
        return stash(renderSourceFileChip(srcRef,cleanLbl),cleanLbl);
      }
      if(/^(?:https?:\/\/|\/)/i.test(url))return stash(`<a class="md-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(cleanLbl||label)}</a>`,cleanLbl);
      return stash(esc(cleanLbl||label),cleanLbl);
    });
    s=s.replace(/\bfile:\/\/[^\s<>'"\uE000\uE001]+/gi,raw=>{
      const [url,tail]=splitUrlTrailing(raw);
      const srcRef=parseLocalSourceRef(url,{allowRelative:false});
      if(!srcRef)return raw;
      return stash(renderSourceFileChip(srcRef),url)+tail;
    });
    s=s.replace(/\bhttps?:\/\/[^\s<>'"\uE000\uE001]+/gi,raw=>{
      const [url,tail]=splitUrlTrailing(raw);
      const link=resolveInlineLink(url);
      if(!link)return raw;
      return stash(`<a class="md-link" href="${esc(link.href)}" target="_blank" rel="noopener noreferrer">${esc(link.label)}<span class="md-link-arrow" aria-hidden="true">↗</span></a>`,link.label)+tail;
    });
    s=s.replace(/(?<![@\w/.-])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,12}(?::\d{2,5})?(?:\/[^\s<>'"\uE000\uE001]*)?)/gi,raw=>{
      const [url,tail]=splitUrlTrailing(raw);
      const link=resolveInlineLink(url);
      if(!link)return raw;
      return stash(`<a class="md-link" href="${esc(link.href)}" target="_blank" rel="noopener noreferrer">${esc(link.label)}<span class="md-link-arrow" aria-hidden="true">↗</span></a>`,link.label)+tail;
    });
    s=esc(s)
      .replace(/==([^=\n]+)==/g,'<mark class="md-mark">$1</mark>')
      .replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')
      .replace(/~~([^~\n]+)~~/g,'<del class="md-del">$1</del>')
      .replace(/(?<![\w*])\*([^\s*](?:[^*\n]*?[^\s*])?)\*(?![\w*])/g,'<em>$1</em>');
    return s.replace(/\uE000(\d+)\uE001/g,(_,i)=>tokens[Number(i)]||'');
  };
  const splitCells=t=>t.trim().replace(/^\||\|$/g,'').split('|').map(s=>s.trim());
  const plainCellLen=raw=>{
    const segs=String(raw||'').split(/<br\s*\/?>/gi);
    return Math.max(0,...segs.map(seg=>seg.replace(/\[([^\]]+)\]\([^)]+\)/g,'$1').replace(/[`*~_=]/g,'').trim().length));
  };
  for(let i=0;i<lines.length;){
    const rawLine=lines[i++],s=rawLine.trim();
    if(!s)continue;
    if(s.startsWith('```')){
      const fenceRest=s.slice(3).trim();
      const firstSp=fenceRest.search(/\s/);
      let langTok=firstSp>=0?fenceRest.slice(0,firstSp):fenceRest;
      let fenceMeta=firstSp>=0?fenceRest.slice(firstSp+1).trim():'';
      if(langTok.includes(':')&&!fenceMeta){
        const colonIdx=langTok.indexOf(':');
        fenceMeta=langTok.slice(colonIdx+1).trim();
        langTok=langTok.slice(0,colonIdx);
      }
      const lang=langTok.toLowerCase();
      const code=[];
      while(i<lines.length&&!lines[i].trim().startsWith('```'))code.push(lines[i++]);
      if(i<lines.length&&lines[i].trim().startsWith('```'))i++;
      const codeStr=code.join('\n');
      const isDiff=lang==='diff'||lang==='patch'||(!lang&&(/^(?:diff --git |---\s+a\/)/m.test(codeStr)||(/^(?:diff --git |---\s+\S)/m.test(codeStr)&&/^\+\+\+\s+\S/m.test(codeStr)&&/^@@\s+/m.test(codeStr))));
      if(isDiff){
        if(suppressDiff){
          suppressedDiffs++;
        }else{
          html.push(renderDiffBlock(codeStr));
        }
      }else{
        const codeRef=extractCodeBlockFileRef(fenceMeta,codeStr);
        const headIcon=codeRef?fileTypeIconHtml(codeRef.fileName):codeLangIconHtml(lang);
        const fileLinkHtml=codeRef?renderCodeHeadFileLink(codeRef):'';
        html.push(`<div class="md-code-card"><div class="md-code-head"><span class="md-code-head-left">${headIcon}<span class="md-code-lang">${esc(lang||'code')}</span>${fileLinkHtml}</span><button type="button" class="icon-btn-xs" data-copy-code="1" title="复制代码" aria-label="复制代码">${ICONS.copy}</button></div><pre class="md-code-pre"><code>${highlightCode(codeStr,lang)}</code></pre></div>`);
      }
      continue;
    }
    const qaSentinelMatch=qaInlineBlocks.length?s.match(/^@@VEECO_QA_INLINE_(\d+)@@$/):null;
    if(qaSentinelMatch){
      const qaCardHtml=renderInlineProtocolQuestionCard(qaInlineBlocks[Number(qaSentinelMatch[1])],inline);
      if(qaCardHtml)html.push(qaCardHtml);
      continue;
    }
    const imgMatch=s.match(/^!\[([^\]]*)\]\(([^)\n]+)\)$/);
    if(imgMatch){
      const figs=[];
      const renderStandaloneImg=(altRaw,specRaw)=>{
        const alt=altRaw.trim(),url=cleanMdUrlSpec(specRaw);
        if(isSafeLocalImageUrl(url)){
          const resolvedUrl=typeof peerAssetUrl==='function'?peerAssetUrl(url):url;
          const preview=withImageCopy(`<button type="button" class="md-img-trigger" data-cmd="imgpreview" data-key="${esc(resolvedUrl)}" data-caption="${esc(alt||viewUiText('图片预览'))}" title="${viewUiText('点击查看大图')}"><img class="md-img" src="${esc(resolvedUrl)}" alt="${esc(alt)}" loading="lazy"></button>`);
          return `<figure class="md-figure">${preview}${alt?`<figcaption title="${esc(alt)}">${esc(alt)}</figcaption>`:''}</figure>`;
        }
        return null;
      };
      const firstFig=renderStandaloneImg(imgMatch[1],imgMatch[2]);
      if(firstFig){
        figs.push(firstFig);
        while(i<lines.length){
          let k=i;
          while(k<lines.length&&!lines[k].trim())k++;
          if(k>=lines.length)break;
          const nextMatch=lines[k].trim().match(/^!\[([^\]]*)\]\(([^)\n]+)\)$/);
          if(!nextMatch)break;
          const nextFig=renderStandaloneImg(nextMatch[1],nextMatch[2]);
          if(!nextFig)break;
          figs.push(nextFig);
          i=k+1;
        }
        html.push(figs.length>1?`<div class="md-figure-row">${figs.join('')}</div>`:figs[0]);
        continue;
      }
      const alt=imgMatch[1].trim(),url=cleanMdUrlSpec(imgMatch[2]);
      if(/^https?:\/\//i.test(url)){
        html.push(`<p><a class="md-ext-img" href="${esc(url)}" target="_blank" rel="noopener noreferrer">🖼 ${esc(alt||'查看外部图片')} ↗</a></p>`);
        continue;
      }
    }
    if(s.includes('|')&&/^\|?\s*:?-{3,}:?\s*\|/.test((lines[i]||'').trim())){
      const sepRaw=splitCells(lines[i++]);
      const aligns=sepRaw.map(cell=>{
        const left=/^:/.test(cell),right=/:$/.test(cell);
        return left&&right?'col-center':right?'col-right':'';
      });
      const headRaw=splitCells(s);
      const bodyRaw=[];
      while(i<lines.length&&lines[i].includes('|'))bodyRaw.push(splitCells(lines[i++]));
      const colCount=Math.max(headRaw.length,...bodyRaw.map(r=>r.length));
      const maxLen=Array.from({length:colCount},(_,idx)=>Math.max(plainCellLen(headRaw[idx]),...bodyRaw.map(r=>plainCellLen(r[idx]))));
      const cellCls=(idx,isBody)=>{
        const cls=[];
        if(aligns[idx])cls.push(aligns[idx]);
        if(maxLen[idx]>0&&maxLen[idx]<=12)cls.push('col-compact');
        else if(maxLen[idx]>12&&maxLen[idx]<=24)cls.push('col-label');
        else if(isBody&&maxLen[idx]>=26)cls.push('col-wide');
        return cls.length?` class="${cls.join(' ')}"`:'';
      };
      const tblCls=colCount===2?'doc-table is-two-col':'doc-table';
      html.push(`<div class="table-scroll"><table class="${tblCls}"><thead><tr>`+headRaw.map((x,idx)=>`<th${cellCls(idx,false)}>${inline(x)}</th>`).join('')+'</tr></thead><tbody>'+bodyRaw.map(r=>'<tr>'+r.map((x,idx)=>`<td${cellCls(idx,true)}>${inline(x)}</td>`).join('')+'</tr>').join('')+'</tbody></table></div>');continue;
    }
    const hMatch=s.match(/^(#{1,6})\s+(.+)$/);
    if(hMatch){
      const lvl=hMatch[1].length;
      const cls=lvl===1?'md-h1':lvl===2?'md-h2':lvl===3?'md-h3':'md-h4';
      const tag=lvl===1?'h2':lvl===2?'h3':lvl===3?'h4':'h5';
      html.push(`<${tag} class="${cls}">${inline(hMatch[2])}</${tag}>`);
      continue;
    }
    if(/^[-*]\s+\[(?:x|X| )\]\s+/.test(s)){
      const items=[s];
      while(i<lines.length&&/^[-*]\s+\[(?:x|X| )\]\s+/.test(lines[i].trim()))items.push(lines[i++].trim());
      html.push('<ul class="md-checklist">'+items.map(it=>{
        const m=it.match(/^[-*]\s+\[(x|X| )\]\s+(.+)$/);
        const done=m&&m[1].toLowerCase()==='x';
        return `<li class="${done?'is-done':'is-todo'}"><span class="md-chk">${done?'✓':''}</span><span>${inline(m?m[2]:it)}</span></li>`;
      }).join('')+'</ul>');
      continue;
    }
    if(/^\s*(?:[-*+]|\d+\.)\s+/.test(rawLine)){
      const listLines=[];
      let curRaw=rawLine;
      while(true){
        const m=curRaw.match(/^(\s*)([-*+]|\d+\.)\s+(.*)$/);
        if(!m)break;
        const indent=m[1].replace(/\t/g,'  ').length;
        const ordered=/^\d+\./.test(m[2]);
        const startNum=ordered?parseInt(m[2],10):1;
        listLines.push({indent,ordered,startNum,text:m[3]});
        if(i>=lines.length||!/^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i]))break;
        curRaw=lines[i++];
      }
      const renderList=(items,startIdx,baseIndent)=>{
        const firstOrdered=items[startIdx].ordered;
        const firstNum=items[startIdx].startNum||1;
        const tag=firstOrdered?'ol':'ul';
        const openTag=(firstOrdered&&firstNum>1)?`<ol start="${firstNum}">`:`<${tag}>`;
        let out=openTag;
        let k=startIdx;
        while(k<items.length){
          const it=items[k];
          if(it.indent<baseIndent)break;
          if(it.indent===baseIndent&&it.ordered!==firstOrdered)break;
          let liHtml=inline(it.text);
          k++;
          while(k<items.length&&items[k].indent>baseIndent){
            const sub=renderList(items,k,items[k].indent);
            liHtml+=sub.html;
            k=sub.nextIdx;
          }
          out+=`<li>${liHtml}</li>`;
        }
        out+=`</${tag}>`;
        return {html:out,nextIdx:k};
      };
      let idx=0;
      while(idx<listLines.length){
        const built=renderList(listLines,idx,listLines[idx].indent);
        html.push(built.html);
        idx=built.nextIdx;
      }
      continue;
    }
    if(/^---+$/.test(s)){html.push('<hr>');continue;}
    if(s.startsWith('>')){
      const qLines=[s.replace(/^>\s?/,'')];
      while(i<lines.length&&lines[i].trim().startsWith('>'))qLines.push(lines[i++].trim().replace(/^>\s?/,''));
      const callMatch=qLines[0].match(/^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/i);
      if(callMatch){
        const rawKind=callMatch[1].toUpperCase();
        const kindMap={NOTE:'note',TIP:'tip',IMPORTANT:'imp',WARNING:'warn',CAUTION:'caution'};
        const labelMap={NOTE:viewUiText('说明'),TIP:'提示',IMPORTANT:'重点',WARNING:'注意',CAUTION:'风险警示'};
        const rest=[callMatch[2],...qLines.slice(1)].filter(Boolean);
        html.push(`<aside class="md-callout is-${kindMap[rawKind]||'note'}"><div class="md-callout-title">${labelMap[rawKind]||rawKind}</div>${rest.length?`<div class="md-callout-body">${rest.map(x=>'<p>'+inline(x)+'</p>').join('')}</div>`:''}</aside>`);
      }else{
        html.push('<blockquote>'+qLines.filter(Boolean).map(x=>'<p>'+inline(x)+'</p>').join('')+'</blockquote>');
      }
      continue;
    }
    html.push('<p>'+inline(s)+'</p>');
  }
  if(!html.length&&suppressedDiffs>0){
    return '<p class="hint">代码改动补丁已收起，请在改动审查或结果页查看。</p>';
  }
  return html.join('');
}
function readerView(t){
  const d=t.delivery,target=t.release?.destination||'本工作台',phases=taskPhases(t);
  if(t.status==='done'&&!t.acked_at&&typeof autoAckDeliveredTask==='function')autoAckDeliveredTask(t.id);
  const topActs=[
    button(viewUiText('返回对话'),'session','task:'+t.id,'btn-ghost btn-sm'),
    button(viewUiText('复制'),'copy','','btn-ghost btn-sm'),
    button(viewUiText('下载 .md'),'download','','btn-ghost btn-sm'),
    button(viewUiText('反馈'),'feedback','','btn-ghost btn-sm desktop-only'),
    button(viewUiText('设定时任务'),'schedfromsession','task:'+t.id,'btn-ghost btn-sm desktop-only'),
  ].filter(Boolean).join('');
  const readerDoneLbl=typeof getTaskStatusLabel==='function'?getTaskStatusLabel(t,'done'):viewUiText('已交付');
  const readerTitle=_sbDisplayGoalTaskTitle(t);
  return topbar(viewUiText(readerDoneLbl===viewUiText('已交付')?'交付阅读':'结果阅读'),topActs,readerTitle)+
    `<div class="mobile-only reader-switch"><button type="button" data-cmd="readerpanel" data-key="body" aria-pressed="${readerPanel==='body'}">报告正文</button><button type="button" data-cmd="readerpanel" data-key="audit" aria-pressed="${readerPanel==='audit'}">回执与轨迹</button></div><div class="reader-shell panel-${readerPanel}"><section class="reader-canvas"><article class="reader-paper"><div class="reader-meta-line">${org(t.line)}<span class="reader-meta-sep">·</span>${backgroundButton(data.tasks.find(x=>x.id===t.id))||pill(readerDoneLbl,'ok')}<span class="reader-meta-sep">·</span><span>${esc(target)}</span><span class="reader-meta-sep">·</span><span>${time(d.created)}</span></div><h2 class="reader-title">${esc(readerTitle)}</h2><div class="reading">${t.flow==='archive'?'<pre>'+esc(d.body)+'</pre>':markdown(d.body)}</div></article></section>
    <aside class="audit"><h2>交付凭证</h2>${contract('交付时间',time(d.created))}${contract('交付目的地',target)}${t.release?contract('外部回执',t.release.receipt||'待核对'):''}<details data-disclosure="hash"><summary>内容校验 · SHA-256</summary><code class="hash">${esc(d.hash)}</code></details><h2>执行与验收轨迹</h2>${t.steps.map(s=>`<div class="tl-item"><span class="tl-dot">✓</span><div><strong>${esc(phases[s.stage]||('阶段 '+(s.stage+1)))}</strong>${hint((names[s.agent]||s.agent)+' · '+time(s.created))}</div></div>`).join('')}
    ${t.comparison.expected?hint('预判 · '+t.comparison.expected+'　实际 · '+t.comparison.actual):''}${auditDetails(t)}</aside></div>`;
}
function formatCompactTokens(n){
  const v=Math.max(0,Number(n||0));
  if(v>=1000000)return `${(v/1000000).toFixed(2)}M`;
  if(v>=1000)return `${(v/1000).toFixed(1)}k`;
  return String(Math.round(v));
}
function renderKnowledgePanelHtml(opts={}){
  const embedded=Boolean(opts?.embedded);
  const sources=scoped(data?.knowledge_sources||[]);
  const enabledCount=sources.filter(s=>s.enabled).length;
  const lineLbl=line?lineName(line):viewUiText('全部组织线');
  return `<div class="kb-lite-bar${embedded?' is-embedded':''}">`+
      `<div class="kb-lite-meta">`+
        `<span class="kb-lite-stat">${viewUiText('已接入')} <strong>${sources.length}</strong></span>`+
        `<span class="kb-lite-sep" aria-hidden="true">·</span>`+
        `<span class="kb-lite-stat">${viewUiText('启用中')} <strong>${enabledCount}</strong></span>`+
        `<span class="kb-lite-sep" aria-hidden="true">·</span>`+
        `<span class="kb-lite-scope">${esc(lineLbl)}</span>`+
      `</div>`+
    `</div>`+
    `<section class="kb-section${embedded?' is-embedded':''}">`+
      `${kbCards()}`+
    `</section>`;
}
function knowledgeView(){
  const dockHtml=typeof renderContextualAgentDock==='function'?renderContextualAgentDock('knowledge'):'';
  return topbar(viewUiText('上下文与知识库'),button(viewUiText('添加知识源'),'kbadd','','btn-ghost btn-sm'))+
    `<div class="page-pad kb-page has-ctx-dock" id="knowledgePage">`+
      `<div class="kb-main-scroll">`+
        renderKnowledgePanelHtml({embedded:false})+
      `</div>`+
      `${dockHtml}`+
    `</div>`;
}
function renderUsageTrendSvg(byDay){
  const list=Array.isArray(byDay)?byDay:[];
  const maxTok=Math.max(0,...list.map(d=>Number(d.tokens||0)));
  if(!list.length||maxTok<=0){
    return `<div class="usage-empty-row"><span>${viewUiText('所选时间段内暂无消耗记录')}</span><small>${viewUiText('通过模型或支持用量回传的 CLI 执行任务后，每日消耗趋势将自动绘制于此。')}</small></div>`;
  }
  const W=640,H=108,padTop=10,padBottom=4;
  const plotH=H-padTop-padBottom;
  const n=list.length;
  const step=W/Math.max(1,n);
  const gap=n>45?1.2:(n>14?3:6);
  const barW=Math.max(2,Math.min(28,step-gap));
  const bars=list.map((d,i)=>{
    const tok=Number(d.tokens||0);
    const ratio=tok/maxTok;
    const h=tok>0?Math.max(3,Math.round(ratio*plotH)):2;
    const x=(i*step+(step-barW)/2).toFixed(1);
    const y=(padTop+(plotH-h)).toFixed(1);
    const cls=tok>0?'usage-bar is-active':'usage-bar is-zero';
    const tip=`${d.date} · ${formatCompactTokens(tok)} tokens · $${Number(d.cost||0).toFixed(4)} (${Number(d.records||0)} 次)`;
    return `<rect class="${cls}" x="${x}" y="${y}" width="${barW.toFixed(1)}" height="${h}" rx="2"><title>${esc(tip)}</title></rect>`;
  }).join('');
  const firstLbl=list[0]?.label||'';
  const midLbl=list.length>=3?(list[Math.floor(list.length/2)]?.label||''):'';
  const lastLbl=list[list.length-1]?.label||'';
  return `<div class="usage-chart-wrap">`+
    `<svg class="usage-chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${viewUiText('每日')} Token 消耗趋势">`+
      `<line class="usage-chart-axis-line" x1="0" y1="${H-1}" x2="${W}" y2="${H-1}"></line>`+
      bars+
    `</svg>`+
    `<div class="usage-chart-labels"><span>${esc(firstLbl)}</span><span>${esc(midLbl)}</span><span>${esc(lastLbl)}</span></div>`+
  `</div>`;
}
function renderUsagePanelHtml(opts={}){
  const embedded=Boolean(opts?.embedded);
  const curDays=Number(usageViewState?.days||30);
  const curLine=String(usageViewState?.line||'');
  const uSum=(usageViewState?.data && Number(usageViewState.data.days||30)===curDays && String(usageViewState.data.line||'')===curLine)
    ?usageViewState.data
    :(curDays===30&&!curLine?(data?.usage_summary||{}):(usageViewState?.data||data?.usage_summary||{}));
  const uTot=uSum.totals||{};
  const uTok=Number(uTot.total_tokens||0);
  const uIn=Number(uTot.input_tokens||0);
  const uOut=Number(uTot.output_tokens||0);
  const uCostLbl=`$${Number(uTot.estimated_cost||0).toFixed(4)}`;
  const uSavedLbl=`$${Number(uTot.cache_saved_cost||0).toFixed(4)}`;
  const uHitLbl=uTot.cache_reported_records?`${Number(uTot.cache_hit_rate||0).toFixed(1)}%`:'—';
  const uByModel=Array.isArray(uSum.by_model)?uSum.by_model:[];
  const uByLine=Array.isArray(uSum.by_line)?uSum.by_line:[];
  const uByDay=Array.isArray(uSum.by_day)?uSum.by_day:[];
  const uRecent=Array.isArray(uSum.recent)?uSum.recent:[];
  const maxModelTok=Math.max(1,...uByModel.map(m=>Number(m.tokens||0)));
  const maxLineTok=Math.max(1,...uByLine.map(l=>Number(l.tokens||0)));
  const peakDayTok=Math.max(0,...uByDay.map(d=>Number(d.tokens||0)));

  const lineOptions=[
    {value:'',label:viewUiText('全部组织线'),shortLabel:viewUiText('全部组织线'),selected:!curLine},
    ...(data?.lines||[]).map(l=>({value:l.id,label:l.name,shortLabel:l.name,selected:curLine===l.id})),
  ];
  const linePickerHtml=richPicker({
    id:'usageLinePicker',
    title:viewUiText('按组织线筛选用量'),
    ariaLabel:viewUiText('按组织线筛选用量'),
    layout:'compact',
    align:'right',
    extraClass:'usage-line-picker',
    btnClass:'ap-form-picker-btn',
    options:lineOptions,
  });

  const rangeBtns=[7,30,90].map(d=>
    `<button type="button" class="usage-seg-btn ${curDays===d?'is-active':''}" data-cmd="usagedays" data-key="${d}" aria-pressed="${curDays===d}">${tr('usage.window',{days:d},'近 '+d+' 天')}</button>`
  ).join('');

  const modelsHtml=uByModel.length
    ?`<div class="usage-dist-list">${uByModel.slice(0,10).map(m=>{
        const mTok=Number(m.tokens||0);
        const engLower=String(m.engine||'').toLowerCase();
        const isLocal=engLower.includes('ollama')||engLower.includes('local')||engLower.includes('lmstudio');
        const costTag=isLocal?'本地免费':`$${Number(m.cost||0).toFixed(4)}`;
        return `<div class="usage-dist-row">`+
          `<div class="usage-dist-meta">`+
            `<div class="usage-dist-title"><strong>${esc(m.model)}</strong><span class="usage-tag">${esc(m.engine)}</span></div>`+
            `<span class="usage-dist-nums">${esc(formatCompactTokens(mTok))} · ${esc(costTag)}</span>`+
          `</div>`+
          `<progress class="usage-prog" value="${mTok}" max="${maxModelTok}" aria-label="${esc(m.model)} ${viewUiText('用量')}"></progress>`+
        `</div>`;
      }).join('')}</div>`
    :`<div class="usage-empty-row"><span>${viewUiText('暂无模型消耗记录')}</span><small>${viewUiText('模型调用完成后自动按模型汇总。')}</small></div>`;

  const linesHtml=uByLine.length
    ?`<div class="usage-dist-list">${uByLine.map(l=>{
        const lTok=Number(l.tokens||0);
        return `<div class="usage-dist-row">`+
          `<div class="usage-dist-meta">`+
            `<div class="usage-dist-title"><strong>${esc(l.name||l.line)}</strong><span class="usage-tag">${Number(l.records||0)} 次</span></div>`+
            `<span class="usage-dist-nums">${esc(formatCompactTokens(lTok))} · $${Number(l.cost||0).toFixed(4)}</span>`+
          `</div>`+
          `<progress class="usage-prog" value="${lTok}" max="${maxLineTok}" aria-label="${esc(l.name||l.line)} ${viewUiText('用量')}"></progress>`+
        `</div>`;
      }).join('')}</div>`
    :`<div class="usage-empty-row"><span>${viewUiText('暂无组织线消耗记录')}</span><small>${viewUiText('按各业务线独立归集用量与成本。')}</small></div>`;

  const recentHtml=uRecent.length
    ?`<div class="usage-recent-list">`+
      `<div class="usage-recent-head"><span>${viewUiText('任务')} / 来源</span><span>${viewUiText('模型')}</span><span>Token</span><span>费用</span><span>${viewUiText('时间')}</span></div>`+
      uRecent.map(r=>{
        const tot=Number(r.total_tokens||(Number(r.input_tokens||0)+Number(r.output_tokens||0)+Number(r.cache_read_tokens||0)));
        const taskLabel=r.task_title||r.task||'系统调用';
        const titleCell=r.task
          ?`<button type="button" class="usage-task-link" data-cmd="session" data-key="task:${esc(r.task)}">${esc(taskLabel)}</button>`
          :`<span class="usage-task-plain">${esc(taskLabel)}</span>`;
        const cacheTag=Number(r.cache_read_tokens||0)>0?` · 缓存 ${formatCompactTokens(r.cache_read_tokens)}`:'';
        return `<div class="usage-recent-row">`+
          `<div class="usage-recent-task">${titleCell}<span class="usage-tag">${esc(r.line_name||r.line)}</span></div>`+
          `<div class="usage-recent-model truncate">${esc(r.model||r.engine)}</div>`+
          `<div class="usage-recent-tok mono" title="输入 ${Number(r.input_tokens||0)} / 输出 ${Number(r.output_tokens||0)}${esc(cacheTag)}">${esc(formatCompactTokens(tot))}</div>`+
          `<div class="usage-recent-cost mono">$${Number(r.estimated_cost||0).toFixed(4)}</div>`+
          `<div class="usage-recent-time">${esc(r.created?relativeTime(r.created):'—')}</div>`+
        `</div>`;
      }).join('')+
    `</div>`
    :`<div class="usage-empty-row"><span>${viewUiText('暂无调用明细')}</span><small>${viewUiText('支持用量回传的执行记录会按时间倒序列出。')}</small></div>`;

function renderUsageQuotasSection(){
  const qSnap=data?.agent_quotas||{};
  const allItems=Array.isArray(qSnap.items)?qSnap.items:[];
  const supported=allItems.filter(it=>it&&it.supported);
  const unsupported=allItems.filter(it=>it&&!it.supported);
  const isRefAll=Boolean((typeof usageQuotaState!=='undefined'&&usageQuotaState.refreshing&&!usageQuotaState.refreshingAgent)||qSnap.refreshing);
  const updTxt=qSnap.updated_at?`更新于 ${relativeTime(qSnap.updated_at)}`:(isRefAll?viewUiText('正在读取本机 Agent 额度…'):viewUiText('尚未读取'));

  let bodyHtml='';
  if(supported.length){
    bodyHtml+=`<div class="usage-quota-grid">`+supported.map(q=>{
      const aid=String(q.agent_id||'');
      const isRefOne=Boolean(typeof usageQuotaState!=='undefined'&&usageQuotaState.refreshing&&(!usageQuotaState.refreshingAgent||usageQuotaState.refreshingAgent===aid));
      const groups=Array.isArray(q.groups)?q.groups:[];
      let rowsHtml='';
      for(const g of groups){
        const wins=Array.isArray(g.windows)?g.windows:[];
        if(!wins.length)continue;
        if(g.name&&(groups.length>1||g.name!==`${q.label} 额度`)){
          rowsHtml+=`<div class="usage-quota-grp-name">${esc(g.name)}</div>`;
        }
        for(const w of wins){
          const rem=Math.max(0,Math.min(100,Number(w.remaining_pct??0)));
          const tone=rem<=0?'is-exhausted':(rem<=20?'is-low':'');
          const rst=formatQuotaResetCountdown(w.reset_at);
          rowsHtml+=`<div class="usage-quota-win">`
            +`<div class="usage-quota-win-meta">`
              +`<span class="usage-quota-win-label">${esc(w.label||'限额')}${rst?`<small>${esc(rst)}</small>`:''}</span>`
              +`<span class="usage-quota-win-num ${tone}">${rem}%</span>`
            +`</div>`
            +`<progress class="usage-prog usage-quota-prog ${tone}" value="${rem}" max="100" aria-label="${esc(q.label)} ${esc(w.label||'限额')} 剩余 ${rem}%"></progress>`
          +`</div>`;
        }
      }
      const eff=effectiveQuotaView(q);
      if(q.credits&&q.credits.display){
        const cTone=quotaCreditsTone(q);
        rowsHtml+=`<div class="usage-quota-credit">`
          +`<span>${esc(q.credits.label||'Credits')}${q.credits.detail?`<small>${esc(q.credits.detail)}</small>`:''}</span>`
          +`<strong class="${cTone}">${esc(q.credits.display)}</strong>`
        +`</div>`;
      }
      const cardTone=eff.status==='exhausted'?'is-exhausted':(eff.status==='low'?'is-low':'');
      return `<article class="usage-quota-card ${cardTone}" data-quota-agent="${esc(aid)}">`
        +`<header class="usage-quota-card-head">`
          +`<div class="usage-quota-card-title">${apLeadHtml('','',aid)}<strong>${esc(q.label||aid)}</strong>${q.plan?`<span class="usage-tag">${esc(q.plan)}</span>`:''}</div>`
          +`<button type="button" class="icon-btn-xs ap-mp-refresh ${isRefOne?'is-spinning':''}" data-cmd="usagequotarefresh" data-key="${esc(aid)}" title="${viewUiText('刷新')} ${esc(q.label||aid)} 额度" aria-label="${viewUiText('刷新')} ${esc(q.label||aid)} 额度" ${isRefOne?'disabled':''}>${isRefOne?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}</button>`
        +`</header>`
        +`<div class="usage-quota-card-body">${rowsHtml}</div>`
        +(q.note||q.error||q.manage_url?`<footer class="usage-quota-card-foot"><span class="truncate">${esc(q.error||q.note||'')}</span>${q.manage_url?`<a class="usage-quota-manage" href="${esc(q.manage_url)}" target="_blank" rel="noopener noreferrer">管理用量</a>`:''}</footer>`:'')
      +`</article>`;
    }).join('')+`</div>`;
  }else{
    bodyHtml+=`<div class="usage-empty-row${isRefAll?' is-loading':''}"><span>${isRefAll?`<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>${viewUiText('正在探测已登录 Coding Agent 实时额度…')}</span>`:viewUiText('暂无可读取实时额度的 Coding Agent')}</span><small>${viewUiText('支持展示 Codex、官方 Claude Code、Antigravity 与 Cursor 订阅额度。')}</small></div>`;
  }

  if(unsupported.length){
    bodyHtml+=`<div class="usage-quota-unsupported-bar" aria-label="暂不支持自动读取额度的 Agent">`
      +`<span class="usage-quota-unsupported-lbl">未开放实时接口</span>`
      +`<div class="usage-quota-unsupported-list">${unsupported.map(u=>{
        const planPart=u.plan?` · ${u.plan}`:'';
        const tip=u.note||'该 CLI 暂未开放额度查询接口';
        const inner=`${esc(u.label||u.agent_id)}${esc(planPart)}`;
        return u.manage_url
          ?`<a class="usage-quota-unsup-chip" href="${esc(u.manage_url)}" target="_blank" rel="noopener noreferrer" title="${esc(tip)}">${inner}</a>`
          :`<span class="usage-quota-unsup-chip" title="${esc(tip)}">${inner}</span>`;
      }).join('')}</div>`
    +`</div>`;
  }

  return `<section class="usage-section usage-quotas-sec" id="usageQuotasSection" aria-label="${viewUiText('Coding Agent 实时额度')}">`
    +`<div class="usage-section-head">`
      +`<h2>${viewUiText('Coding Agent 实时额度')}</h2>`
      +`<div class="usage-quota-head-actions">`
        +`<span class="usage-section-meta">${esc(updTxt)}</span>`
        +`<button type="button" class="btn-ghost btn-xs usage-quota-ref-btn ${isRefAll?'is-spinning':''}" data-cmd="usagequotarefresh" data-key="" ${isRefAll?'disabled':''}>${isRefAll?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}<span>${isRefAll?viewUiText('刷新中…'):'刷新额度'}</span></button>`
      +`</div>`
    +`</div>`
    +bodyHtml
  +`</section>`;
}

  return `<div class="${embedded?'usage-page is-embedded':'page-pad usage-page'}" id="usagePage">`+
      renderUsageQuotasSection()+
      `<div class="usage-toolbar">`+
        `<div class="usage-seg" role="group" aria-label="${viewUiText('统计时间范围')}">${rangeBtns}</div>`+
        `<div class="usage-toolbar-right">${linePickerHtml}</div>`+
      `</div>`+
      `<section class="usage-summary-strip" aria-label="${viewUiText('用量核心指标')}">`+
        `<div class="usage-metric"><span>${viewUiText('总 Token')}</span><strong>${esc(formatCompactTokens(uTok))}</strong><small>${viewUiText('输入')} ${esc(formatCompactTokens(uIn))} · ${viewUiText('输出')} ${esc(formatCompactTokens(uOut))}</small></div>`+
        `<div class="usage-metric"><span>${viewUiText('预估费用')}</span><strong>${esc(uCostLbl)}</strong><small>${viewUiText('USD 基准 · 本地免费')}</small></div>`+
        `<div class="usage-metric"><span>${viewUiText('缓存命中率')}</span><strong>${esc(uHitLbl)}</strong><small>${uTot.cache_reported_records?`已节省 ${esc(uSavedLbl)}`:viewUiText('未上报缓存不计入分母')}</small></div>`+
        `<div class="usage-metric"><span>${viewUiText('调用次数')}</span><strong>${Number(uTot.records||0)}</strong><small>${tr('usage.window',{days:Number(uSum.days||curDays)},'近 '+Number(uSum.days||curDays)+' 天')}${curLine?' · '+esc(lineName(curLine)):''}</small></div>`+
      `</section>`+
      `<section class="usage-section">`+
        `<div class="usage-section-head"><h2>${viewUiText('每日消耗趋势')}</h2><span class="usage-section-meta">${peakDayTok>0?`单日峰值 ${esc(formatCompactTokens(peakDayTok))} tokens`:`${tr('usage.window',{days:Number(uSum.days||curDays)},'近 '+Number(uSum.days||curDays)+' 天')}`}</span></div>`+
        `${renderUsageTrendSvg(uByDay)}`+
      `</section>`+
      `<section class="usage-split">`+
        `<div class="usage-section">`+
          `<div class="usage-section-head"><h2>${viewUiText('按模型消耗')}</h2><span class="usage-section-meta">${uByModel.length} ${viewUiText('个模型')}</span></div>`+
          `${modelsHtml}`+
        `</div>`+
        `<div class="usage-section">`+
          `<div class="usage-section-head"><h2>${viewUiText('按组织线消耗')}</h2><span class="usage-section-meta">${uByLine.length} ${viewUiText('条组织线')}</span></div>`+
          `${linesHtml}`+
        `</div>`+
      `</section>`+
      `<section class="usage-section">`+
        `<div class="usage-section-head"><h2>${viewUiText('近期调用明细')}</h2><span class="usage-section-meta">${uRecent.length} ${viewUiText('条记录')}</span></div>`+
        `${recentHtml}`+
      `</section>`+
    `</div>`;
}
function usageView(){
  return topbar(viewUiText('用量'),button(viewUiText('自定义费率'),'usagepricing','','btn-sm'))+renderUsagePanelHtml({embedded:false});
}
const mcpHubUi={formOpen:false,editingId:'',draft:null,busyId:'',probingAll:false,discovering:false,filter:'all',query:''};
function _mcpDefaultDraft(srv=null){
  if(srv){
    const envLines=Object.entries(srv.env||{}).map(([k,v])=>`${k}=${v}`).join('\n');
    return {
      id:srv.id||'',
      name:srv.name||srv.id||'',
      transport:srv.transport==='http'?'http':'stdio',
      url:srv.url||'',
      bearer_token:'',
      bearer_token_env_var:srv.bearer_token_env_var||'',
      command:srv.command||'',
      args:Array.isArray(srv.args)?srv.args.join(' '):'',
      cwd:srv.cwd||'',
      env_text:envLines,
      scope:srv.scope==='lines'?'lines':'global',
      lines:Array.isArray(srv.lines)?[...srv.lines]:[],
      access_mode:srv.access_mode||'confirm_write',
      load_policy:srv.load_policy||'always',
      enabled:Boolean(srv.enabled),
      has_secrets:Boolean(srv.has_secrets),
      secret_header_hints:srv.secret_header_hints||{},
    };
  }
  return {
    id:'',name:'',transport:'http',url:'',bearer_token:'',bearer_token_env_var:'',
    command:'',args:'',cwd:'',env_text:'',scope:'global',lines:[],
    access_mode:'confirm_write',load_policy:'always',enabled:true,has_secrets:false,secret_header_hints:{},
  };
}
function renderMcpServerListHtml(servers){
  const list=Array.isArray(servers)?servers:[];
  if(!list.length){
    return `<div class="lw-model-empty mcp-empty-card">
      <strong>${viewUiText('尚未纳管外部 MCP 服务')}</strong>
      <p class="hint">${viewUiText('点击「扫描发现」可一键盘点本机 Codex / Claude / Gemini 已配置的 MCP（默认关闭，需逐一确认授权与组织线），或手动接入新服务。')}</p>
      <div class="lw-model-empty-acts">
        <button type="button" class="btn-sm primary" data-cmd="mcpdiscover">${ICONS.refresh}<span>${viewUiText('扫描本机 MCP')}</span></button>
        <button type="button" class="btn-sm" data-cmd="mcpopenform">${viewUiText('+ 手动接入 MCP')}</button>
      </div>
    </div>`;
  }
  const srcLabels={codex:'Codex',claude:'Claude',gemini:'Gemini',manual:viewUiText('手动'),builtin:'内置'};
  const accessLabels={read_only:viewUiText('仅只读'),confirm_write:'写入需确认',full:'完全授权'};
  const stageMeta=s=>{
    if(s.private_host_only)return ['off','宿主私有'];
    if(s.health_status==='auth_required')return ['warn','需认证'];
    if(s.health_status==='error')return ['err','连接异常'];
    if(s.stage==='verified')return ['ok',`已验通 · ${s.tool_count||0} 工具`];
    if(s.health_status==='ok'||s.stage==='healthy')return ['ok',`健康 · ${s.tool_count||0} 工具`];
    if(s.stage==='authorized')return ['info','已授权 · 待检测'];
    return ['off','已发现'];
  };
  const rankOf=s=>{
    if(s.private_host_only)return 4;
    if(s.enabled)return 0;
    if(s.health_status==='ok'||s.stage==='healthy'||s.stage==='verified')return 1;
    if(s.health_status==='auth_required'||s.health_status==='error')return 2;
    return 3;
  };
  const flt=mcpHubUi.filter||'all';
  const q=String(mcpHubUi.query||'').trim().toLowerCase();
  const filtered=[...list]
    .filter(s=>{
      if(flt==='enabled')return Boolean(s.enabled)&&!s.private_host_only;
      if(flt==='attention')return !s.private_host_only&&(s.health_status==='auth_required'||s.health_status==='error');
      return true;
    })
    .filter(s=>{
      if(!q)return true;
      const endpoint=s.transport==='http'?(s.url||''):[s.command,...(Array.isArray(s.args)?s.args:[])].filter(Boolean).join(' ');
      return `${s.name||''} ${s.id||''} ${s.source||''} ${s.transport||''} ${endpoint}`.toLowerCase().includes(q);
    })
    .sort((a,b)=>(rankOf(a)-rankOf(b))||String(a.name||a.id||'').localeCompare(String(b.name||b.id||'')));

  if(!filtered.length){
    return `<div class="mcp-filter-empty">没有匹配当前筛选条件的 MCP 服务</div>`;
  }
  return `<div class="set-rows-card mcp-list-card">${filtered.map(s=>{
    const [stTone,stLbl]=stageMeta(s);
    const on=Boolean(s.enabled)&&!s.private_host_only;
    const probing=mcpHubUi.busyId===s.id||mcpHubUi.probingAll;
    const isEditing=Boolean(mcpHubUi.formOpen&&mcpHubUi.editingId===s.id);
    const srcLbl=srcLabels[s.source]||s.source||viewUiText('手动');
    const protoLbl=s.transport==='http'?'HTTP':'Stdio';
    const endpointTxt=s.transport==='http'
      ?(s.url||'未填 URL')
      :[s.command,...(Array.isArray(s.args)?s.args:[])].filter(Boolean).join(' ');
    const extraTags=[];
    if(s.scope==='lines'&&Array.isArray(s.lines)&&s.lines.length){
      extraTags.push(s.lines.map(lid=>lineName(lid)).join('、'));
    }
    if(s.access_mode==='read_only'||s.access_mode==='full'){
      extraTags.push(accessLabels[s.access_mode]);
    }
    if(s.load_policy==='on_demand'){
      extraTags.push('按需');
    }
    const secHints=Object.entries(s.secret_header_hints||{}).map(([k,v])=>`${k}: ${v}`).join(' · ');
    const statusTip=[stLbl,s.last_error||'',secHints?`凭证 ${secHints}`:''].filter(Boolean).join(' — ');
    const subTip=[`${srcLbl} · ${protoLbl}`,endpointTxt,s.last_error||''].filter(Boolean).join(' · ');
    return `<div class="mcp-server-card ${on?'is-on':''} ${s.private_host_only?'is-private':''} ${isEditing?'is-editing':''}">
      <div class="mcp-srv-main">
        <span class="mcp-srv-ico ${on?'is-on':''}" aria-hidden="true">${ICONS.plug}</span>
        <div class="mcp-srv-body">
          <div class="mcp-srv-top">
            <strong class="mcp-srv-name">${esc(s.name||s.id)}</strong>
            <span class="mcp-srv-status is-${stTone}" title="${esc(statusTip)}"><i class="mcp-status-dot" aria-hidden="true"></i><span>${esc(stLbl)}</span></span>
            ${extraTags.map(t=>`<span class="mcp-meta-tag">${esc(t)}</span>`).join('')}
          </div>
          <div class="mcp-srv-sub" title="${esc(subTip)}">
            <span class="mcp-origin-tag">${esc(srcLbl)} · ${esc(protoLbl)}</span>
            <span class="mcp-meta-dot" aria-hidden="true">·</span>
            <span class="mcp-endpoint">${esc(endpointTxt)}</span>
          </div>
        </div>
      </div>
      <div class="mcp-row-ctrl">
        ${s.private_host_only?'':`<button type="button" class="icon-btn mcp-act-btn" data-cmd="mcpprobe" data-key="${esc(s.id)}" data-tip="健康检测" aria-label="检测 ${esc(s.name||s.id)}" ${probing?'disabled':''}>${probing?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}</button>`}
        <button type="button" class="icon-btn mcp-act-btn" data-cmd="mcpedit" data-key="${esc(s.id)}" data-tip="${viewUiText('配置')}" aria-label="${viewUiText('配置')} ${esc(s.name||s.id)}">${ICONS.sliders}</button>
        <button type="button" class="icon-btn mcp-act-btn is-danger" data-cmd="mcpdelete" data-key="${esc(s.id)}" data-tip="${viewUiText('删除')}" aria-label="${viewUiText('删除')} ${esc(s.name||s.id)}">${ICONS.trash}</button>
        <span class="mcp-ctrl-sep" aria-hidden="true"></span>
        <button type="button" role="switch" aria-checked="${on?'true':'false'}" aria-label="${viewUiText('启用')} MCP ${esc(s.name||s.id)}" class="ap-switch ${on?'is-on':''}" data-cmd="mcptoggle" data-key="${esc(s.id)}:${on?'0':'1'}" ${s.private_host_only?'disabled':''}><span class="ap-switch-thumb" aria-hidden="true"></span></button>
      </div>
    </div>`;
  }).join('')}</div>`;
}
function _renderMcpListBlock(servers){
  const list=Array.isArray(servers)?servers:[];
  if(!list.length)return renderMcpServerListHtml(list);
  const enabledN=list.filter(s=>Boolean(s.enabled)&&!s.private_host_only).length;
  const attnN=list.filter(s=>!s.private_host_only&&(s.health_status==='auth_required'||s.health_status==='error')).length;
  const curFlt=mcpHubUi.filter||'all';
  const showSearch=list.length>=4||Boolean(mcpHubUi.query);
  const tabs=[
    ['all',`全部 ${list.length}`],
    ['enabled',`已启用 ${enabledN}`],
    ...(attnN>0?[['attention',`需处理 ${attnN}`]]:[]),
  ];
  return `<div class="mcp-list-bar">
    <div class="mcp-filter-tabs" role="tablist" aria-label="MCP 状态筛选">
      ${tabs.map(([k,lbl])=>`<button type="button" role="tab" aria-selected="${curFlt===k?'true':'false'}" class="mcp-filter-tab ${curFlt===k?'is-active':''}" data-cmd="mcpfilter" data-key="${k}">${esc(lbl)}</button>`).join('')}
    </div>
    ${showSearch?`<label class="mcp-search-box">${ICONS.search}<input id="mcpSearchInput" type="search" autocomplete="off" placeholder="筛选名称或地址…" value="${esc(mcpHubUi.query||'')}" aria-label="${viewUiText('筛选')} MCP 服务"></label>`:''}
  </div>
  <div id="mcpListMount">${renderMcpServerListHtml(list)}</div>`;
}
function renderMcpHubSection(){
  const hub=data?.mcp_hub||{};
  const servers=Array.isArray(hub.servers)?hub.servers:[];
  const policy=hub.policy||{isolate_cli_mcp:true,passthrough_native_cli:false};
  const audit=Array.isArray(hub.audit)?hub.audit:[];
  const isolateOn=policy.isolate_cli_mcp!==false&&!policy.passthrough_native_cli;
  const allLines=Array.isArray(data?.lines)?data.lines:[];

  const policyCard=`<div class="set-rows-card mcp-policy-card">`+settingRow({
    icon:ICONS.shield,
    name:viewUiText('统一收敛模式（Veeco MCP Hub）'),
    desc:isolateOn
      ?viewUiText('各 Agent 经 Veeco Hub 按组织线挂载，未登录或故障 MCP 不阻塞思考流')
      :'兼容透传模式：本机 CLI 直接读取各自原生配置文件（如 ~/.codex/config.toml）',
    tone:isolateOn?'ok':'warn',
    hideChip:true,
    label:isolateOn?'已开启':'未开启',
    action:`<span class="mcp-policy-badge is-${isolateOn?'ok':'warn'}"><i class="mcp-status-dot" aria-hidden="true"></i>${isolateOn?viewUiText('已隔离 CLI 杂项'):'透传原生 CLI'}</span><button type="button" role="switch" aria-checked="${isolateOn?'true':'false'}" aria-label="统一收敛模式开关" class="ap-switch ${isolateOn?'is-on':''}" data-cmd="mcptoggleisolate"><span class="ap-switch-thumb" aria-hidden="true"></span></button>`,
  })+`</div>`;

  let formHtml='';
  if(mcpHubUi.formOpen){
    const d=mcpHubUi.draft||_mcpDefaultDraft();
    const isHttp=d.transport==='http';
    const isLines=d.scope==='lines';
    const secHintKeys=Object.entries(d.secret_header_hints||{}).map(([k,v])=>`${k}: ${v}`).join(' · ');
    const transportPicker=richPicker({
      id:'mcpTransportPicker',name:'transport',title:'传输协议',ariaLabel:'MCP 传输协议',
      extraClass:'mcp-picker-wrap',btnClass:'mcp-picker',
      options:[
        {value:'http',selected:d.transport==='http',label:'远程 HTTP (Streamable HTTP)',shortLabel:'HTTP 远程',desc:'通过 URL + Bearer Token 连接远程 MCP'},
        {value:'stdio',selected:d.transport==='stdio',label:'本地 Stdio 进程',shortLabel:'Stdio 本地',desc:'通过本机命令启动 stdio MCP 进程'},
      ],
    });
    const scopePicker=richPicker({
      id:'mcpScopePicker',name:'scope',title:'组织线作用域',ariaLabel:'MCP 作用域',
      extraClass:'mcp-picker-wrap',btnClass:'mcp-picker',
      options:[
        {value:'global',selected:d.scope!=='lines',label:'全部组织线（全局可用）',shortLabel:viewUiText('全部组织线'),desc:'所有组织线均可调用此 MCP'},
        {value:'lines',selected:d.scope==='lines',label:'指定组织线隔离',shortLabel:'指定组织线',desc:'仅授权选中的业务线使用，防越界'},
      ],
    });
    const accessPicker=richPicker({
      id:'mcpAccessPicker',name:'access_mode',title:'写操作风控',ariaLabel:'MCP 访问模式',
      extraClass:'mcp-picker-wrap',btnClass:'mcp-picker',
      options:[
        {value:'confirm_write',selected:d.access_mode==='confirm_write',label:'写入需人工确认（推荐）',shortLabel:'写入需确认',desc:'读工具直接执行，写/发送/支付工具先出确认卡'},
        {value:'read_only',selected:d.access_mode==='read_only',label:'仅开放只读工具',shortLabel:viewUiText('仅只读'),desc:'自动屏蔽所有写操作，也可用于沙盒模式'},
        {value:'full',selected:d.access_mode==='full',label:'完全授权（读写直通）',shortLabel:'完全授权',desc:'读写工具均自动执行，全程记审计日志'},
      ],
    });
    const loadPicker=richPicker({
      id:'mcpLoadPicker',name:'load_policy',title:'挂载时机',ariaLabel:'MCP 加载策略',
      extraClass:'mcp-picker-wrap',btnClass:'mcp-picker',
      options:[
        {value:'always',selected:d.load_policy!=='on_demand',label:'始终挂载到授权组织线',shortLabel:'始终挂载',desc:'每次对话自动提供该 MCP 工具'},
        {value:'on_demand',selected:d.load_policy==='on_demand',label:'按需发现（@mcp 或目录展开）',shortLabel:'按需发现',desc:'平时零上下文占用，需要时由 Hub 按需调起'},
      ],
    });
    const linesPickerHtml=isLines
      ?`<div class="mcp-field mcp-field-full">
          <label class="mcp-lbl">授权组织线</label>
          <div class="mcp-line-chips">
            ${allLines.map(l=>{
              const on=(d.lines||[]).includes(l.id);
              return `<button type="button" class="mcp-line-chip ${on?'is-on':''}" data-cmd="mcptoggleline" data-key="${esc(l.id)}">${esc(l.name||l.id)}</button>`;
            }).join('')}
          </div>
        </div>`
      :'';
    const editingSrv=d.id?servers.find(x=>x.id===d.id):null;
    const editErrHtml=editingSrv&&editingSrv.last_error
      ?`<div class="mcp-form-alert is-${editingSrv.health_status==='auth_required'?'warn':'err'}">${esc(editingSrv.last_error)}</div>`
      :'';
    formHtml=`<form id="mcpServerForm" class="mcp-form-card">
      <div class="mcp-form-head">
        <strong>${d.id?`配置 MCP · ${esc(d.name||d.id)}`:'接入新 MCP 服务'}</strong>
        <button type="button" class="btn-sm subtle" data-cmd="mcpcloseform">${viewUiText('收起')}</button>
      </div>
      ${editErrHtml}
      <div class="mcp-form-grid">
        <div class="mcp-field">
          <label class="mcp-lbl" for="mcpNameInput">服务名称</label>
          <input id="mcpNameInput" name="name" type="text" required placeholder="例如 cloudflare / github / 内部网关" value="${esc(d.name||'')}">
        </div>
        <div class="mcp-field">
          <label class="mcp-lbl">传输协议</label>
          ${transportPicker}
        </div>
        ${isHttp?`
          <div class="mcp-field mcp-field-full">
            <label class="mcp-lbl" for="mcpUrlInput">服务 URL</label>
            <input id="mcpUrlInput" name="url" type="url" required placeholder="https://mcp.example.com/mcp" value="${esc(d.url||'')}">
          </div>
          <div class="mcp-field">
            <label class="mcp-lbl" for="mcpTokenInput">Bearer Token / 认证密钥</label>
            <input id="mcpTokenInput" name="bearer_token" type="password" autocomplete="off" placeholder="${d.has_secrets?'已加密保存在本机 · 留空保持不变':'留空表示免认证或改用环境变量'}" value="">
            ${secHintKeys?`<small class="mcp-field-hint">已保存凭证：${esc(secHintKeys)}</small>`:''}
          </div>
          <div class="mcp-field">
            <label class="mcp-lbl" for="mcpBearerEnvInput">Token 环境变量名（可选）</label>
            <input id="mcpBearerEnvInput" name="bearer_token_env_var" type="text" placeholder="例如 CLOUDFLARE_API_TOKEN" value="${esc(d.bearer_token_env_var||'')}">
          </div>
        `:`
          <div class="mcp-field">
            <label class="mcp-lbl" for="mcpCmdInput">启动命令（command）</label>
            <input id="mcpCmdInput" name="command" type="text" required placeholder="例如 npx / uvx / python3" value="${esc(d.command||'')}">
          </div>
          <div class="mcp-field">
            <label class="mcp-lbl" for="mcpArgsInput">启动参数（空格分隔）</label>
            <input id="mcpArgsInput" name="args" type="text" placeholder="例如 -y @modelcontextprotocol/server-filesystem /path" value="${esc(d.args||'')}">
          </div>
          <div class="mcp-field mcp-field-full">
            <label class="mcp-lbl" for="mcpCwdInput">工作目录（可选）</label>
            <input id="mcpCwdInput" name="cwd" type="text" placeholder="/path/to/workdir" value="${esc(d.cwd||'')}">
          </div>
          <div class="mcp-field mcp-field-full">
            <label class="mcp-lbl" for="mcpEnvInput">环境变量（每行 KEY=VALUE，敏感项自动隔离存密）</label>
            <textarea id="mcpEnvInput" name="env_text" rows="2" placeholder="API_KEY=xxx">${esc(d.env_text||'')}</textarea>
          </div>
        `}
        <div class="mcp-policy-row mcp-field-full">
          <div class="mcp-field">
            <label class="mcp-lbl">组织线作用域</label>
            ${scopePicker}
          </div>
          <div class="mcp-field">
            <label class="mcp-lbl">写操作风控</label>
            ${accessPicker}
          </div>
          <div class="mcp-field">
            <label class="mcp-lbl">挂载时机</label>
            ${loadPicker}
          </div>
        </div>
        ${linesPickerHtml}
      </div>
      <div class="mcp-form-foot">
        <button type="button" class="btn-sm subtle" data-cmd="mcpcloseform">${viewUiText('取消')}</button>
        <button type="submit" class="btn-sm primary">保存配置</button>
      </div>
    </form>`;
  }

  const listHtml=_renderMcpListBlock(servers);

  const enabledWithTools=servers.filter(s=>s.enabled&&Array.isArray(s.tools_cache)&&s.tools_cache.length);
  const toolsBlock=enabledWithTools.length
    ?enabledWithTools.map(s=>`<div class="mcp-tools-group">
        <div class="mcp-tools-head"><strong>${esc(s.name||s.id)}</strong><span>${s.tools_cache.length} 项工具</span></div>
        <div class="mcp-tools-chips">${s.tools_cache.slice(0,24).map(t=>`<span class="mcp-tool-chip" title="${esc(t.description||t.name)}">${esc(t.name)}</span>`).join('')}${s.tools_cache.length>24?`<span class="mcp-tool-chip">+${s.tools_cache.length-24}</span>`:''}</div>
      </div>`).join('')
    :'<p class="hint">启用并检测通过后的 MCP 工具会缓存显示在此。</p>';

  const auditBlock=audit.length
    ?`<div class="mcp-audit-list">${audit.slice(0,12).map(a=>`<div class="mcp-audit-row">
        <span class="mcp-audit-dot ${a.ok?'is-ok':'is-err'}" aria-hidden="true"></span>
        <span class="mcp-audit-tool">${esc(a.server_id)} / ${esc(a.tool)}</span>
        <span class="chip">${esc(lineName(a.line||'personal'))}</span>
        <span class="mcp-audit-meta">${esc(a.runner||'hub')} · ${Number(a.duration_ms||0)}ms${a.detail&&a.detail!=='ok'?' · '+esc(a.detail):''}</span>
      </div>`).join('')}</div>`
    :'<p class="hint">尚无 Hub 工具调用记录。</p>';

  const diagFold=`<details class="set-diag-fold" data-disclosure="set-diag-mcp">
    <summary>${ICONS.wrench}<span>${viewUiText('已挂载工具与 Hub 调用审计')}</span><small>${enabledWithTools.reduce((n,s)=>n+s.tools_cache.length,0)} 项工具 · ${audit.length} 条记录</small></summary>
    <div class="set-diag-body">
      <div class="set-sub">已缓存工具目录</div>
      ${toolsBlock}
      <div class="set-sub">近期调用审计</div>
      ${auditBlock}
    </div>
  </details>`;

  return `<div class="mcp-hub-wrap">${policyCard}${formHtml}${listHtml}${diagFold}</div>`;
}
function sourceRowIcon(kind){
  if(kind==='feishu'||kind==='dingtalk'||kind==='wechat')return ICONS.chat;
  if(kind==='imap')return ICONS.inbox;
  return ICONS.plug;
}
function deviceRowIcon(name){
  return /iphone|android|mobile|手机|ipad|pixel|xiaomi|huawei/i.test(String(name||''))?ICONS.phone:ICONS.laptop;
}
function normalizeSettingsSection(sec){
  if(sec==='set-sec-computer')return 'set-sec-devices';
  if(sec==='set-sec-channels')return 'set-sec-sources';
  if(sec==='knowledge'||sec==='kb'||sec==='context')return 'set-sec-knowledge';
  return sec||'set-sec-ai';
}
function languagePicker(id) {
  const curLocale=(typeof ApliotI18n!=='undefined'?ApliotI18n.getLocale():(data?.ui_prefs?.locale==='en'?'en':'zh-CN'));
  const localeChoices=(typeof ApliotI18n!=='undefined'&&Array.isArray(ApliotI18n.SUPPORTED_LOCALES))
    ?ApliotI18n.SUPPORTED_LOCALES
    :[{id:'zh-CN',label:'简体中文',badge:viewUiText('默认')},{id:'en',label:'English',badge:'Preview'}];
  return richPicker({
      id,
      title:tr('settings.languageTitle',{},viewUiText('界面语言')),
      ariaLabel:tr('settings.languageTitle',{},viewUiText('界面语言')),
      layout:'compact',
      align:'right',
      extraClass:'select-pill-form',
      btnClass:'ap-form-picker-btn',
      options:localeChoices.map(loc=>({
        value:loc.id,
        label:loc.label,
        shortLabel:loc.label,
        badge:viewUiText(loc.badge||''),
        selected:curLocale===loc.id,
      })),
    });
}
function settingsView(opts={}){
  const isModal=Boolean(opts?.modal);
  const sources=scoped(data.sources),targets=scoped(data.targets);
  const notchOn=data?.notch_pet?.enabled!==false;
  const notchAutoExpand=data?.notch_pet?.auto_expand!==false;
  const notchRow={
    icon:ICONS.pet,
    name:viewUiText('刘海屏 Agent 桌宠'),
    tag:notchOn?viewUiText('桌面常驻'):viewUiText('已隐藏'),
    desc:viewUiText('在 Mac 顶部刘海或状态栏以灵动岛桌宠实时展示各 Agent 状态，悬停看动态、点击直达任务'),
    tone:notchOn?'ok':'off',
    hideChip:true,
    label:notchOn?'已开启':viewUiText('已隐藏'),
    action:`<button type="button" role="switch" aria-checked="${notchOn}" aria-label="刘海屏 Agent 桌宠开关" class="ap-switch ${notchOn?'is-on':''}" data-cmd="togglenotchpet"><span class="ap-switch-thumb" aria-hidden="true"></span></button>`,
  };
  const notchAutoExpandRow={
    icon:ICONS.bell,
    name:viewUiText('刘海桌宠 · 新待处理与完成自动展开'),
    tag:notchAutoExpand?viewUiText('默认展开'):viewUiText('仅悬停展开'),
    desc:notchOn?viewUiText('收到新的待审批方案、待答复提问、受阻提醒或任务完成新交付时，灵动岛自动展开提醒'):viewUiText('请先开启「刘海屏 Agent 桌宠」，开启后收到新待处理或完成交付将自动展开提醒'),
    tone:(notchOn&&notchAutoExpand)?'ok':'off',
    hideChip:true,
    label:notchAutoExpand?'自动展开':viewUiText('已关闭'),
    action:`<button type="button" role="switch" aria-checked="${notchAutoExpand}" aria-label="新待处理消息自动展开开关" class="ap-switch ${notchAutoExpand?'is-on':''}" data-cmd="togglenotchautoexpand" ${notchOn?'':'disabled'}><span class="ap-switch-thumb" aria-hidden="true"></span></button>`,
  };
  const subHealth=data.subsystem_health||{};
  const degradedSubs=Object.entries(subHealth).filter(([,v])=>v&&v.status==='degraded').map(([k,v])=>({
    icon:ICONS.wrench,name:`可选后台通道 · ${k}`,desc:v.detail||'初始化异常（已自动隔离，不阻塞工作台运行）',tone:'off',label:'已跳过',
  }));
  const pluggableSection=typeof renderProviderHubSection==='function'?renderProviderHubSection({hideHeader:true}):'';
  const standaloneSection=typeof renderStandaloneModelsSection==='function'?renderStandaloneModelsSection({hideHeader:true}):'';
  const routingSection=typeof renderRoutingPolicySection==='function'?renderRoutingPolicySection({standalone:true}):'';
  const prov=data.providers||{};
  const allClis=Array.isArray(prov.cli_agents)?prov.cli_agents:[];
  const enabledClis=allClis.filter(c=>c&&c.enabled);
  const enabledModels=typeof enabledModelAgentEntries==='function'?enabledModelAgentEntries():[];
  const routingProfiles=Array.isArray(prov?.routing?.profiles)?prov.routing.profiles:[];
  const staleDesktopCount=(data.devices||[]).filter(d=>!d.current&&(d.name==='本机桌面'||d.name==='桌面浏览器')).length;
  const duplicateDeviceCount=(data.devices||[]).filter(d=>!d.current&&Boolean(d.is_duplicate)).length;
  const otherDeviceCount=(data.devices||[]).filter(d=>!d.current).length;
  const provReady=enabledClis.length>0||enabledModels.length>0;
  const curLocale=(typeof ApliotI18n!=='undefined'?ApliotI18n.getLocale():(data?.ui_prefs?.locale==='en'?'en':'zh-CN'));
  const localeRow={
    icon:ICONS.globe,
    name:tr('settings.languageTitle',{},viewUiText('界面语言')),
    tag:curLocale==='en'?'EN':'ZH',
    desc:tr('settings.languageDesc',{},'选择界面语言。项目名、消息和文件保留原文。'),
    tone:'ok',
    hideChip:true,
    label:curLocale==='en'?'English':'简体中文',
    action:languagePicker('uiLocalePicker'),
  };
  const curTheme=currentTheme();
  const curSkin=currentBubbleSkin();
  const skinMeta={
    auto:viewUiText('随浅/暗主题自动切换'),
    codex:viewUiText('深炭灰高对比代码阅读视图'),
    warm:viewUiText('暖米纸张手账阅读视图'),
    glass:viewUiText('轻透磨砂层次感阅读视图'),
  };
  const appearanceBody=`<div class="set-appearance-body">
    <div class="set-app-block">
      <div class="set-app-head"><strong>${viewUiText('颜色主题')}</strong><small>${viewUiText('全局工作台浅色 / 暗色模式')}</small></div>
      <div class="set-theme-grid" role="group" aria-label="${viewUiText('颜色主题')}">
        ${[['light',viewUiText('浅色模式'),viewUiText('Slate 明亮工作台'),'is-light'],['dark',viewUiText('暗色模式'),viewUiText('深炭灰低眩光对比'),'is-dark']].map(([mode,lbl,desc,sw])=>`
          <button type="button" class="set-choice-card ${curTheme===mode?'is-active':''}" data-cmd="settheme" data-key="${mode}" aria-pressed="${curTheme===mode}">
            <span class="ap-skin-swatch ${sw}" aria-hidden="true"></span>
            <span class="set-choice-copy"><strong>${viewUiText(lbl)}</strong><small>${viewUiText(desc)}</small></span>
            <span class="set-choice-check" aria-hidden="true">${ICONS.check}</span>
          </button>`).join('')}
      </div>
    </div>
    <div class="set-app-block">
      <div class="set-app-head"><strong>${viewUiText('会话阅读皮肤')}</strong><small>${viewUiText('作用于任务会话与对话工作区')}</small></div>
      <div class="set-skin-grid" role="group" aria-label="${viewUiText('会话阅读皮肤')}">
        ${BUBBLE_SKINS.map(([id,lbl])=>`
          <button type="button" class="set-choice-card ${curSkin===id?'is-active':''}" data-cmd="bubbleskin" data-key="${id}" aria-pressed="${curSkin===id}">
            <span class="ap-skin-swatch is-${esc(id)}" aria-hidden="true"></span>
            <span class="set-choice-copy"><strong>${esc(viewUiText(lbl))}</strong><small>${esc(viewUiText(skinMeta[id]||''))}</small></span>
            <span class="set-choice-check" aria-hidden="true">${ICONS.check}</span>
          </button>`).join('')}
      </div>
    </div>
  </div>`;
  const tabGrants=Array.isArray(data?.tab_grants)?data.tab_grants:[];
  const rScreenSessions=Array.isArray(data?.remote_screen_sessions)?data.remote_screen_sessions:[];
  const browserSlotScope=String(data?.browser_pool?.slot_scope||data?.ui_prefs?.browser_slot_scope||'shared').trim().toLowerCase();
  const isSharedScope=browserSlotScope!=='line';
  const browserScopeRow={
    icon:ICONS.globe,
    name:viewUiText('任务默认浏览器模式'),
    tag:isSharedScope?viewUiText('推荐'):'Cookie 强隔离',
    desc:isSharedScope
      ?viewUiText('常规调研统一运行在右栏内置 Chromium，按彩色标签组隔离，绝不弹外部窗口，展开右栏即可 120Hz 实时查看')
      :'每个项目分配独立无头浏览器槽位（--headless=new），绝不弹外部窗口，展开右栏可实时投屏接管',
    tone:'ok',
    label:isSharedScope?viewUiText('右栏内置共享'):'按项目无头隔离',
    action:button(isSharedScope?viewUiText('切按项目隔离'):'切右栏内置共享','browserscope',isSharedScope?'line':'shared','btn-sm'),
  };
  const tabRows=[
    ...tabGrants.map(g=>({
      icon:ICONS.globe,
      name:g.title||g.origin,
      tag:g.origin,
      desc:`组织线：${lineName(g.line_id)} · Tab ${g.tab_id}${g.last_snapshot?' · 已同步快照':''}`,
      tone:g.active?'ok':'off',
      label:g.active?'单页已授权':'已失效',
      action:g.active?button('撤销','tabrevoke',g.grant_id,'btn-sm subtle'):'',
    })),
    ...(!tabGrants.length?[{
      icon:ICONS.globe,
      name:viewUiText('单标签页显式授权（Chrome 扩展）'),
      tag:'Opt-In',
      desc:viewUiText('仅对手动授权的指定网页读取只读摘要，任务完成自动收回'),
      tone:'info',
      label:viewUiText('按需启用'),
      action:button(viewUiText('新建授权'),'tabgrant','','btn-sm'),
    }]:[]),
  ];
  const rScreenRows=[
    ...rScreenSessions.map(s=>({
      icon:ICONS.laptop,
      name:s.mode==='desktop'?'整机按需接管会话':`单窗接管 · ${s.window_title||'活动窗口'}`,
      tag:`${s.remaining_sec}s 后自动断流`,
      desc:`组织线：${lineName(s.line_id)} · 低帧率按需保护`,
      tone:'ok',
      label:'接管中',
      action:button('立即断流','rscreenstop',s.session_id,'btn-sm subtle'),
    })),
    ...(!rScreenSessions.length?[{
      icon:ICONS.laptop,
      name:viewUiText('受控桌面接管（按需低帧率）'),
      tag:'≤2 FPS',
      desc:viewUiText('遇到非浏览器桌面弹窗时按需开启，120s 无操作自动断流，不常驻录屏'),
      tone:'info',
      label:viewUiText('按需启用'),
      action:button(viewUiText('开启接管'),'rscreenstart','','btn-sm'),
    }]:[]),
  ];
  const platInfo=data?.platform_os||{};
  const sshNodes=Array.isArray(data?.ssh_nodes)?data.ssh_nodes:[];
  const relayCfg=data?.remote_relay||{};
  const platRow={
    icon:ICONS.laptop,
    name:platInfo.os==='linux'?'Linux 工作站 / 服务环境':viewUiText('macOS 桌面环境'),
    tag:platInfo.manager||'launchd',
    desc:`${platInfo.native_shell||'Web 工作台'} · ${platInfo.chrome_available?viewUiText('已检测到 Chrome'):'未检测到 Chrome'}`,
    tone:'ok',
    label:platInfo.os==='linux'?'Linux':'macOS',
  };
  const sshRows=[
    ...sshNodes.map(n=>({
      icon:ICONS.terminal,
      name:n.name,
      tag:`${n.user?n.user+'@':''}${n.host}:${n.port||22}`,
      desc:`组织线：${lineName(n.line)} · ${n.platform||n.workdir||'~'}${n.last_error?` · ${n.last_error}`:''}`,
      tone:n.last_status==='ok'?'ok':(n.last_status==='error'?'warn':'info'),
      label:n.last_status==='ok'?'已连通':(n.last_status==='error'?'异常':'待测试'),
      action:button('测试','sshtest',n.id,'btn-sm')+button('同步 Skills','sshsync',n.id,'btn-sm')+button(viewUiText('删除'),'sshdel',n.id,'btn-sm subtle'),
    })),
    ...(!sshNodes.length?[{
      icon:ICONS.terminal,
      name:viewUiText('尚未添加远程 SSH 执行节点'),
      tag:viewUiText('中央 SQLite'),
      desc:viewUiText('主库保留在本机，支持将 Linux / macOS SSH 主机挂载为组织线执行节点并自动同步 Skills'),
      tone:'info',
      label:viewUiText('可扩展'),
      action:button(viewUiText('添加 SSH 节点'),'sshnew','','btn-sm'),
    }]:[]),
  ];
  const relayRow={
    icon:ICONS.bell,
    name:viewUiText('移动推送与可选自托管中继（iOS / Android）'),
    tag:relayCfg.enabled?viewUiText('已启用'):viewUiText('私网优先'),
    desc:relayCfg.enabled
      ?`推送目标：${relayCfg.device_label||'Veeco Mobile'} · ${relayCfg.push_webhook_url?'Webhook 已配置':'仅中继'}`
      :viewUiText('默认零中心服务器成本（LAN QR + Tailscale Serve），可按需配置 HTTPS 推送与中继'),
    tone:relayCfg.enabled?'ok':'info',
    label:relayCfg.enabled?viewUiText('已启用'):viewUiText('默认直连'),
    action:button(viewUiText('配置'),'relaycfg','','btn-sm')+(relayCfg.enabled&&relayCfg.push_webhook_url?button('测试推送','relaytest','','btn-sm'):''),
  };
  const installedClis=(data?.providers?.cli_agents||[]).filter(c=>c&&c.installed);
  const customAgentList=Array.isArray(data?.providers?.custom_agents)?data.providers.custom_agents:[];
  const unhealthyAgentStatuses=['auth_required','config_error','error','missing'];
  const healthyCliOnCount=enabledClis.filter(c=>!unhealthyAgentStatuses.includes(c.health_status)).length;
  const healthyCustomOnCount=customAgentList.filter(ca=>ca&&ca.enabled&&!unhealthyAgentStatuses.includes(ca.health_status)).length;
  const totalHealthyAgentCount=healthyCliOnCount+healthyCustomOnCount;
  const checkAllBusy=typeof onboardingUi!=='undefined'&&Boolean(onboardingUi.checkAllBusy);
  const hasAnyLocalAgent=installedClis.length+customAgentList.length>0;
  const aiHeadActions=(hasAnyLocalAgent?`<button type="button" class="btn-sm" data-cmd="checkallcustomagents" ${checkAllBusy?'disabled':''}>${checkAllBusy?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.check}<span>${checkAllBusy?'检查中…':viewUiText('健康检查')}</span></button>`:'')
    +`<button type="button" class="btn-sm" data-cmd="rescanproviders">${ICONS.refresh}<span>${viewUiText('重新扫描')}</span></button>`
    +`<button type="button" class="btn-sm primary" data-cmd="openagentonboard" data-key="manual"><span>${viewUiText('接入新 Agent +')}</span></button>`;
  const mcpSummary=data?.mcp_hub?.summary||{};
  const mcpEnabledCount=Number(mcpSummary.enabled||0);
  const mcpHeadActions=(Number(mcpSummary.total||0)>0?`<button type="button" class="btn-sm" data-cmd="mcpprobeall" ${mcpHubUi.probingAll?'disabled':''}>${mcpHubUi.probingAll?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.check}<span>${mcpHubUi.probingAll?'检测中…':viewUiText('健康检查')}</span></button>`:'')
    +`<button type="button" class="btn-sm" data-cmd="mcpdiscover" ${mcpHubUi.discovering?'disabled':''}>${mcpHubUi.discovering?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}<span>${mcpHubUi.discovering?viewUiText('扫描中…'):viewUiText('扫描发现')}</span></button>`
    +`<button type="button" class="btn-sm primary" data-cmd="mcpopenform"><span>${viewUiText('接入新 MCP +')}</span></button>`;
  const mcpHubSection=renderMcpHubSection();
  const skillsTotalCount=typeof skillsState!=='undefined'&&skillsState?.loaded?Number(skillsState.summary?.total||0):0;
  const kbSources=scoped(data?.knowledge_sources||[]);
  const kbEnabledCount=kbSources.filter(s=>s.enabled).length;
  const groups=[
    {id:'set-sec-ai',navLabel:viewUiText('本机 Agent'),navIcon:ICONS.terminal,navCount:totalHealthyAgentCount?String(totalHealthyAgentCount):'',
      title:viewUiText('本机 Agent'),desc:viewUiText('自动发现本机已安装的 Agent，支持健康检查与模型设定；关闭或异常的不会接手任务'),
      actions:aiHeadActions,
      customBody:pluggableSection,
      sections:[],
      foot:''},
    {id:'set-sec-models',navLabel:viewUiText('独立模型'),navIcon:ICONS.server,navCount:enabledModels.length?String(enabledModels.length):'',
      title:viewUiText('独立模型'),desc:viewUiText('自动发现本机运行中的模型一键智能接入；云端模型 API 可按需手动添加'),
      actions:`<button type="button" class="btn-sm" data-cmd="scanlocalmodels" ${typeof onboardingUi!=='undefined'&&(onboardingUi.localModelsScanBusy||onboardingUi.scanBusy)?'disabled':''}>${typeof onboardingUi!=='undefined'&&(onboardingUi.localModelsScanBusy||onboardingUi.scanBusy)?'<span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span>':ICONS.refresh}<span>${typeof onboardingUi!=='undefined'&&(onboardingUi.localModelsScanBusy||onboardingUi.scanBusy)?viewUiText('扫描中…'):viewUiText('重新扫描')}</span></button>`
        +(typeof onboardingUi!=='undefined'&&onboardingUi.modelFormOpen
          ?'<button type="button" class="btn-sm subtle" data-cmd="closemodelform">收起表单</button>'
          :`<button type="button" class="btn-sm" data-cmd="openmodelform">${viewUiText('+ 手动配置')}</button>`),
      customBody:standaloneSection,
      sections:[],
      foot:''},
    {id:'set-sec-mcp',navLabel:viewUiText('MCP 工具'),navIcon:ICONS.plug,navCount:mcpEnabledCount?String(mcpEnabledCount):'',
      title:viewUiText('MCP 工具'),desc:viewUiText('统一纳管外部 MCP，按组织线隔离授权、故障不污染对话'),
      actions:mcpHeadActions,
      customBody:mcpHubSection,
      sections:[],
      foot:''},
    {id:'set-sec-skills',navLabel:'Skills',navIcon:ICONS.skills,navCount:skillsTotalCount?String(skillsTotalCount):'',
      title:'Skills',desc:viewUiText('统一管理全局与项目 Skill，支持启停切换、编辑 SKILL.md 与跨 Agent 软链同步'),
      actions:typeof renderSkillsActionsHtml==='function'?renderSkillsActionsHtml():'',
      customBody:typeof renderSkillsPanelHtml==='function'?renderSkillsPanelHtml({embedded:true}):'',
      sections:[],
      foot:''},
    {id:'set-sec-habits',navLabel:viewUiText('Bot 习惯'),navIcon:ICONS.robot,
      title:viewUiText('Bot 习惯'),desc:viewUiText('为单个 Bot 设置偏好，或管理所有 Bot 共用的规则'),
      sections:[['',[
        {name:viewUiText('当前 Bot'),desc:viewUiText('查看专属习惯、通用习惯和纠偏经验'),action:button(viewUiText('管理习惯'),'botopenrules','bot','btn-sm')},
        {name:viewUiText('全局规则'),desc:viewUiText('管理交付与归档、自动外发审批、项目自动归属和信息箱降噪'),action:button(viewUiText('管理规则'),'botopenrules','global','btn-sm')},
      ]]]},
    {id:'set-sec-knowledge',navLabel:viewUiText('上下文与知识库'),navIcon:ICONS.book,navCount:kbSources.length?String(kbEnabledCount||kbSources.length):'',
      title:viewUiText('上下文与知识库'),desc:viewUiText('统一纳管各项目上下文文档、飞书知识源与长期参考资料，供 Bot 与执行 Agent 自动检索引用'),
      actions:`<button type="button" class="btn-sm primary" data-cmd="kbadd">${ICONS.plus}<span>${viewUiText('添加知识源')}</span></button>`,
      customBody:renderKnowledgePanelHtml({embedded:true}),
      sections:[],
      foot:''},
    {id:'set-sec-routing',navLabel:viewUiText('调度策略'),navIcon:ICONS.sliders,navCount:routingProfiles.length?String(routingProfiles.length):'',
      title:viewUiText('调度策略'),desc:viewUiText('配置默认派工方式，或创建常用策略在输入框一键切换'),
      customBody:routingSection,
      sections:[],
      foot:''},
    {id:'set-sec-appearance',navLabel:viewUiText('外观与界面'),navIcon:ICONS.palette,navCount:'',
      title:viewUiText('外观与界面'),desc:viewUiText('统一配置全局颜色主题、任务会话阅读皮肤、刘海屏桌宠与界面语言'),
      customBody:appearanceBody,
      sections:[['',[notchRow,notchAutoExpandRow,localeRow]]],
      foot:''},
    {id:'set-sec-usage',navLabel:viewUiText('用量与额度'),navIcon:ICONS.barChart,navCount:'',
      title:viewUiText('用量与额度'),desc:viewUiText('查看各 Coding Agent 实时订阅额度、Token 消耗趋势、模型与组织线分布及预估费用'),
      actions:button(viewUiText('自定义费率'),'usagepricing','','btn-sm'),
      customBody:renderUsagePanelHtml({embedded:true}),
      sections:[],
      foot:''},
    {id:'set-sec-sources',navLabel:viewUiText('消息来源'),navIcon:ICONS.inbox,navCount:sources.length?String(sources.length):'',
      title:viewUiText('消息来源'),desc:viewUiText('飞书群、周报或邮箱线索进入待确认池，经你确认才变正式任务'),
      actions:button(viewUiText('绑定飞书会话'),'imsource','','btn-sm')+button(viewUiText('绑定周报群'),'weeklybind','','btn-sm')+button(viewUiText('添加来源'),'source','','btn-sm'),
      sections:[['',sources.map(s=>{const [tone,label]=sourceTone(s);return {icon:sourceRowIcon(s.kind),name:s.name,tag:sourceNames[s.kind]||s.kind,desc:[lineName(s.line),tone==='ok'?'':s.health].filter(Boolean).join(' · '),tone,label,action:button(s.enabled?viewUiText('停用'):viewUiText('启用'),'toggle',s.id,'btn-sm')};})]],
      empty:viewUiText('还没有接入消息来源。可以直接在 Veeco Bot 对话派活，或按需绑定飞书会话 / 周报群。')},
    {id:'set-sec-targets',navLabel:viewUiText('交付目标'),navIcon:ICONS.sendOut,navCount:String(targets.length+1),
      title:viewUiText('交付目标'),desc:viewUiText('验收通过的成果默认留在本工作台，也可按组织线授权外部发送/归档位置'),
      sections:[['',[{icon:ICONS.fileText,name:viewUiText('本工作台'),tag:viewUiText('默认'),desc:viewUiText('默认交付位置，支持在线阅读、对比与下载产物'),tone:'ok',label:viewUiText('默认')},
        ...targets.map(t=>({icon:ICONS.sendOut,name:t.name,tag:t.kind,desc:lineName(t.line)+' · 授权回写目标',tone:'ok',label:'已授权'}))]]]},
    {id:'set-sec-devices',navLabel:viewUiText('设备与安全'),navIcon:ICONS.shield,navCount:((data.devices||[]).length+(typeof localPeersRoster!=='undefined'?localPeersRoster.length:0))?String((data.devices||[]).length+(typeof localPeersRoster!=='undefined'?localPeersRoster.length:0)):'',
      title:viewUiText('设备与安全'),desc:viewUiText('管理多台电脑双向互联、手机多机切换、本机浏览器登录态复用与运行环境'),
      actions:button(viewUiText('连接手机与配对'),'connectmobile','','btn-sm')+button(viewUiText('添加 SSH 节点'),'sshnew','','btn-sm')+(duplicateDeviceCount?button(`清理冗余记录 (${duplicateDeviceCount})`,'cleanupdevices','duplicates','btn-sm subtle'):(staleDesktopCount?button(`清理旧桌面会话 (${staleDesktopCount})`,'cleanupdevices','stale_desktop','btn-sm subtle'):''))+(otherDeviceCount>1?button('清理其他设备','cleanupdevicesconfirm','','btn-sm subtle'):''),
      customBody:(()=>{
        if(normalizeSettingsSection(settingsSection)==='set-sec-devices'&&typeof loadDevicesSecurityState==='function'&&typeof browserAuthPolicyState!=='undefined'&&!browserAuthPolicyState.loaded&&!browserAuthPolicyState.loading){
          setTimeout(()=>loadDevicesSecurityState(false),0);
        }
        const isPeerRemote=typeof activePeerId!=='undefined'&&Boolean(activePeerId);
        const selfDisp=esc((typeof peersOverviewState!=='undefined'&&peersOverviewState.self?.display_name)||localHostTerminal?.device_name||data?.terminal?.device_name||data?.terminal?.hostname||'本机 Mac');
        const peersList=(typeof peersOverviewState!=='undefined'&&Array.isArray(peersOverviewState.peers)&&peersOverviewState.peers.length)?peersOverviewState.peers:(typeof localPeersRoster!=='undefined'?localPeersRoster:[]);
        const discovered=(typeof lanDiscoveredPeers!=='undefined'&&Array.isArray(lanDiscoveredPeers))?lanDiscoveredPeers:[];
        const peerRowsHtml=peersList.length
          ?peersList.map(p=>{
            const isAct=typeof activePeerId!=='undefined'&&activePeerId===p.id;
            const reach=peerReachability(p),isOn=reach.online;
            const chLbl=isOn?(p.active_channel==='lan'?viewUiText('局域网直连'):(p.active_channel==='relay'?viewUiText('云中继'):(p.active_channel==='remote'?'Tailscale':reach.label))):reach.label+reach.lastSuccess;
            const scopeLbl=p.access_scope==='lines'?`同事协作线 (${(p.allowed_lines||[]).join(', ')||'受限'})`:'本人设备 · 全部工作线';
            const latLbl=isOn&&p.last_latency_ms?` · ${p.last_latency_ms}ms`:'';
            const statLbl=isOn?`运行 ${Number(p.running_count||0)} · 待拍板 ${Number(p.attention_count||0)}`:reach.label;
            return `<div class="set-mesh-peer-row ${isAct?'is-active':''}">
              <div class="set-mesh-peer-main">
                <div class="set-mesh-peer-head">
                  <span class="host-pop-dot ${reach.dot}" aria-hidden="true"></span>
                  <strong>${esc(p.name)}</strong>
                  <span class="set-mesh-chip">${esc(chLbl)}${esc(latLbl)}</span>
                  <span class="set-mesh-chip is-muted">${esc(scopeLbl)}</span>
                </div>
                <small>${esc(statLbl)}${p.lan_url?` · ${esc(p.lan_url)}`:''}</small>
              </div>
              <div class="set-mesh-peer-acts">
                <button type="button" class="btn-sm ${isAct?'btn-ghost':'primary'}" data-cmd="switchpeer" data-key="${esc(isAct?'':p.id)}">${isAct?viewUiText('切回本机'):viewUiText('进入工作台')}</button>
                <button type="button" class="btn-sm subtle" data-cmd="removepeer" data-key="${esc(p.id)}">${viewUiText('解除互联')}</button>
              </div>
            </div>`;
          }).join('')
          :`<div class="set-mesh-empty">${viewUiText('尚未互联其他电脑。可点击「连接其他电脑」输入对方配对码（勾选双向互配后一步互通），或点击「生成配对码」授权本人设备与同事协作工作线。')}</div>`;
        const discHtml=discovered.length
          ?`<div class="set-mesh-disc">
              <span class="set-mesh-disc-lbl">局域网发现 (${discovered.length})：</span>
              ${discovered.map(d=>`<button type="button" class="btn-sm btn-ghost" data-cmd="connectpeer" title="${esc(d.lan_url||d.host||'')}">${ICONS.laptop}<span>${esc(d.name||d.host||'Veeco Mac')} · 去配对</span></button>`).join('')}
            </div>`
          :'';
        const meshPanel=`<div class="set-mesh-panel">
          <div class="set-mesh-top">
            <div class="set-mesh-self">
              <strong>${viewUiText('多端电脑互联')}</strong>
              <small>${viewUiText('本机名称：')}<span class="mono">${selfDisp}</span> <button type="button" class="set-inline-act" data-cmd="setdevicename">${viewUiText('改名')}</button> · 切换查看其他电脑时，本机后台任务与桌宠保持独立运行</small>
            </div>
            <div class="set-mesh-top-acts">
              ${!isPeerRemote
                ?`<button type="button" class="btn-sm primary" data-cmd="scopedpairmodal">${viewUiText('生成配对码')}</button>
                  <button type="button" class="btn-sm" data-cmd="connectpeer">${viewUiText('连接其他电脑')}</button>
                  <button type="button" class="btn-sm btn-ghost" data-cmd="discoverlanpeers">${viewUiText('扫描局域网')}</button>`
                :`<button type="button" class="btn-sm primary" data-cmd="switchpeer" data-key="">${viewUiText('切回本机')} (${selfDisp})</button>`}
            </div>
          </div>
          <div class="set-mesh-list">${peerRowsHtml}</div>
          ${discHtml}
        </div>`;
        if(isPeerRemote)return meshPanel;
        const bState=(typeof browserAuthPolicyState!=='undefined'&&browserAuthPolicyState)||{};
        const probe=bState.probe||{};
        const curMode=String(bState.global_default_mode||'ask_on_auth_wall');
        const extReady=Boolean(probe.ext_connected||probe.extension_connected);
        const browsers=Array.isArray(probe.installed_browsers)?probe.installed_browsers:[];
        const browserList=browsers.map(b=>b.browser||b.label||b.id).filter(Boolean);
        const fullBrowserNames=browserList.join(' / ')||'未检测到 Chromium 浏览器';
        const shortBrowserNames=browserList.length>2
          ?`${browserList.slice(0,2).join(' / ')} 等 ${browserList.length} 款浏览器`
          :fullBrowserNames;
        const connNames=Array.isArray(probe.connected_browsers)&&probe.connected_browsers.length
          ?probe.connected_browsers.join(' / ')
          :'';
        const extDir=String(probe.extension_dir||'extensions/veeco-tab-bridge');
        const guideOpen=Boolean(bState.guideOpen);
        const modePickerHtml=richPicker({
          id:'browserAuthDefaultModePicker',
          name:'global_default_mode',
          title:'复用本机浏览器登录态默认策略',
          ariaLabel:'复用本机浏览器登录态默认策略',
          layout:'detailed',
          align:'right',
          options:[
            {value:'ask_on_auth_wall',label:viewUiText('遇未登录时询问（推荐）'),shortLabel:viewUiText('遇未登录时询问'),desc:'默认走右栏内置隔离浏览器；遇 401/未登录自动探测本机浏览器并弹出 1 键授权卡',selected:curMode==='ask_on_auth_wall'},
            {value:'auto_allowlist',label:viewUiText('白名单域名自动借用'),shortLabel:viewUiText('白名单域名自动借用'),desc:'当前工作线白名单内的域名直接复用本机浏览器后台 Tab Group，其余域名遇登录墙询问',selected:curMode==='auto_allowlist'},
            {value:'isolated_only',label:viewUiText('仅用内置隔离浏览器'),shortLabel:'仅内置隔离浏览器',desc:'从不探测或连接本机日常浏览器，所有网页均在右栏隔离环境手动登录',selected:curMode==='isolated_only'},
          ],
        });
        const allLines=Array.isArray(data?.lines)?data.lines:[];
        const fallbackLineId=allLines.some(l=>l.id==='personal')?'personal':(allLines[0]?.id||'personal');
        const activeBauthLine=(bState.selectedLine&&allLines.some(l=>l.id===bState.selectedLine))
          ?bState.selectedLine
          :((typeof line==='string'&&line&&line!=='all'&&allLines.some(l=>l.id===line))?line:fallbackLineId);
        const lOpts=allLines.map(l=>({value:l.id,label:l.name,shortLabel:l.name,dot:orgDotClass(l.id),selected:l.id===activeBauthLine}));
        const linePickerHtml=lOpts.length?richPicker({
          id:'browserAuthLinePicker',
          name:'bauth_line',
          title:'选择生效工作线',
          ariaLabel:'选择生效工作线',
          layout:'compact',
          extraClass:'set-bauth-line-picker',
          btnClass:'set-bauth-line-btn',
          options:lOpts,
        }):'';
        const ruleRows=Array.isArray(bState.rules)?bState.rules:[];
        const rulesHtml=ruleRows.length
          ?`<div class="set-bauth-rules">${ruleRows.map(r=>`<div class="set-bauth-rule">
              <span class="set-bauth-rule-main">${org(r.line)}<strong class="mono">${esc(r.domain)}</strong><span class="set-mesh-chip">${r.channel==='isolated'?'强制隔离浏览器':'自动复用本机已登录会话'}</span></span>
              <button type="button" class="btn-sm subtle" data-cmd="browserauthdel" data-key="${esc(r.line)}:${esc(r.id||r.domain)}">${viewUiText('移除')}</button>
            </div>`).join('')}</div>`
          :`<div class="set-bauth-empty">暂无预设域名。任务遇到未登录网页时可在对话卡片一键「记住该域名」，也可在此提前添加（如 <code class="md-inline-code">github.com</code>）。</div>`;
        const extBarHtml=`<div class="set-bauth-ext-bar ${extReady?'is-ok':''}">
          <div class="set-bauth-ext-info">
            <span class="host-pop-dot ${extReady?'is-ok':'is-warn'}" aria-hidden="true"></span>
            <div class="set-bauth-ext-copy">
              ${extReady
                ?`<strong>扩展桥已连接${connNames?`（${esc(connNames)}）`:''}</strong><span>后台 Veeco 标签组就绪，需要时可安静借用已登录会话</span>`
                :`<strong>${viewUiText('浏览器扩展未连接')}</strong><span title="${esc(fullBrowserNames)}">已检测到 ${esc(shortBrowserNames)} · 首次使用需加载扩展（约 30 秒）</span>`}
            </div>
          </div>
          <div class="set-bauth-ext-acts">
            ${!extReady
              ?`<button type="button" class="btn-sm" data-cmd="browserextreveal">${viewUiText('打开扩展目录')}</button>
                <button type="button" class="btn-sm btn-ghost" data-cmd="browserextguide" aria-expanded="${guideOpen}">${guideOpen?'收起步骤':viewUiText('安装步骤')}</button>
                <button type="button" class="btn-sm btn-ghost" data-cmd="browserauthprobe">${viewUiText('重新检测')}</button>`
              :`<button type="button" class="btn-sm btn-ghost" data-cmd="browserauthprobe">${viewUiText('重新检测')}</button>`}
          </div>
        </div>
        ${(guideOpen&&!extReady)?`<div class="set-bauth-guide">
          <div class="set-bauth-step"><span>1. 在日常浏览器地址栏打开 <code class="md-inline-code">chrome://extensions</code> 并开启右上角「开发者模式」</span><button type="button" class="btn-sm btn-ghost" data-copy-val="chrome://extensions">复制地址</button></div>
          <div class="set-bauth-step"><span>2. 点击「加载已解压的扩展程序」，选择 Veeco 扩展目录</span><div class="set-bauth-step-acts"><button type="button" class="btn-sm btn-ghost" data-cmd="browserextreveal">打开目录</button><button type="button" class="btn-sm btn-ghost" data-copy-val="${esc(extDir)}">复制路径</button></div></div>
          <div class="set-bauth-step"><span>3. 加载完成后扩展会自动连接本机 Veeco，点击右上角「重新检测」确认连接</span></div>
        </div>`:''}`;
        const bauthPanel=`<div class="set-bauth-panel">
          <div class="set-bauth-head">
            <div>
              <strong>${viewUiText('复用本机浏览器登录态')}</strong>
              <small>${viewUiText('当内置隔离浏览器遇到未登录网页时，按域名借用日常浏览器的已登录会话（后台专属标签组运行，不读钥匙串、不复制 Cookie）')}</small>
            </div>
            <div class="set-bauth-mode">${modePickerHtml}</div>
          </div>
          ${extBarHtml}
          <div class="set-bauth-allow-sec">
            <div class="set-bauth-subhead">
              <strong>${viewUiText('免询问域名白名单')}</strong>
              <small>${viewUiText('加入后，对应工作线访问该网站将自动借用本机已登录会话，无需每次确认')}</small>
            </div>
            <div class="set-bauth-add-bar">
              ${linePickerHtml}
              <input id="browserAuthDomainInput" type="text" class="set-bauth-input" placeholder="输入免询问域名，如 github.com 或 feishu.cn">
              <button type="button" class="btn-sm set-bauth-add-btn" data-cmd="browserauthadd">${viewUiText('添加域名')}</button>
            </div>
            ${rulesHtml}
          </div>
        </div>`;
        return meshPanel+bauthPanel;
      })(),
      sections:[
        [viewUiText('已配对终端'),(data.devices||[]).map(d=>{
          const scopeDesc=d.access_scope==='lines'
            ?`协作受限（仅工作线：${(d.allowed_lines||[]).map(lineName).join('、')||'无'}）`
            :viewUiText('全部工作线权限');
          const baseDesc=d.current?viewUiText('正在使用的这台设备'):(Number(d.last_seen_at||0)>0?`最近活跃 ${time(d.last_seen_at)} · 到期 ${time(d.until)}`:`配对到期 ${time(d.until)}`);
          const rowLabel=d.current?viewUiText('当前设备'):(d.is_duplicate?'冗余重复':'已配对');
          return {icon:deviceRowIcon(d.name),name:d.name,tag:d.access_scope==='lines'?viewUiText('协作受限'):viewUiText('全量权限'),desc:`${baseDesc} · ${scopeDesc}`,tone:d.current?'ok':(d.access_scope==='lines'?'warn':'info'),label:rowLabel,action:d.current?'':button('断开设备','revoke',d.id,'btn-sm subtle')};
        })],
        [viewUiText('运行环境与移动推送'),[platRow,relayRow]],
        [viewUiText('远程 SSH 执行节点（Linux / macOS）'),sshRows],
        [viewUiText('按需单页授权与桌面接管'),[browserScopeRow,...tabRows,...rScreenRows]],
      ],
      foot:button(viewUiText('退出此设备'),'logout','','btn-sm subtle')},
  ];
  for(const g of groups){
    const all=[...g.sections,...(g.diagSections||[])].flatMap(([,r])=>r);
    g.warn=all.filter(r=>r.tone==='warn').length;
    g.ok=all.filter(r=>r.tone==='ok').length;
    g.count=all.length;
  }
  const allRows=groups.flatMap(g=>[...g.sections,...(g.diagSections||[])].flatMap(([,r])=>r));
  const warnRows=allRows.filter(r=>r.tone==='warn'),okCount=allRows.filter(r=>r.tone==='ok').length;
  const effectiveOk=okCount+totalHealthyAgentCount+(provReady?1:0);
  const first=warnRows[0];
  const firstGroupId=first?(groups.find(g=>[...g.sections,...(g.diagSections||[])].some(([,r])=>r.includes(first)))?.id||''):'';
  const normSection=normalizeSettingsSection(settingsSection);
  const activeId=groups.some(g=>g.id===normSection)?normSection:groups[0].id;
  const activeGroup=groups.find(g=>g.id===activeId)||groups[0];

  const navItemsHtml=groups.map(g=>{
    const isAct=g.id===activeGroup.id;
    const badgeHtml=g.warn>0
      ?`<span class="set-nav-dot is-warn" title="${g.warn} 项待处理" aria-hidden="true"></span>`
      :(g.navCount?`<span class="set-nav-count">${esc(g.navCount)}</span>`:'');
    return `<button type="button" class="set-nav-item ${isAct?'is-active':''}" role="tab" aria-selected="${isAct}" data-cmd="settingsjump" data-key="${esc(g.id)}">`
      +`<span class="set-nav-ico" aria-hidden="true">${g.navIcon}</span>`
      +`<span class="set-nav-label">${esc(g.navLabel)}</span>`
      +badgeHtml
      +`</button>`;
  }).join('');

  const warnStripHtml=first
    ?`<div class="set-warn-strip">
        <div class="set-warn-strip-lead">
          <span class="set-warn-dot" aria-hidden="true"></span>
          <strong>${esc(first.name)}</strong>
          <span class="set-warn-desc">${esc(first.desc)}</span>
        </div>
        <div class="set-warn-acts">
          ${first.action||(firstGroupId&&firstGroupId!==activeGroup.id?button('前往处理','settingsjump',firstGroupId,'btn-sm'):'')}
        </div>
      </div>`
    :'';

  const body=activeGroup.sections.map(([sub,r])=>r.length?`${sub?`<div class="set-sub">${esc(viewUiText(sub))}</div>`:''}<div class="set-rows-card">${r.map(settingRow).join('')}</div>`:'').join('');
  const diagHtml=Array.isArray(activeGroup.diagSections)&&activeGroup.diagSections.length
    ?`<details class="set-diag-fold" data-disclosure="set-diag-${esc(activeGroup.id)}"><summary>${ICONS.wrench}<span>底层链路与运行诊断</span><small>接口核验 · 阶段回执 · 通道隔离状态</small></summary><div class="set-diag-body">${activeGroup.diagSections.map(([sub,r])=>r.length?`${sub?`<div class="set-sub">${esc(sub)}</div>`:''}<div class="set-rows">${r.map(settingRow).join('')}</div>`:'').join('')}</div></details>`
    :'';
  const emptyHtml=(!activeGroup.customBody&&!body&&!diagHtml)?`<p class="set-empty">${esc(activeGroup.empty||'暂无')}</p>`:'';
  const paneBodyHtml=`
    ${(activeGroup.id==='set-sec-ai'||activeGroup.warn>0)?warnStripHtml:''}
    <section id="${esc(activeGroup.id)}" class="set-pane-section">
      ${activeGroup.customBody||''}${body}${diagHtml}${emptyHtml}
      ${activeGroup.foot?`<footer class="set-pane-foot">${activeGroup.foot.startsWith('<')?activeGroup.foot:esc(activeGroup.foot)}</footer>`:''}
    </section>`;

  if(isModal){
    const navFootHtml=`<div class="set-modal-nav-foot">
      <button type="button" class="set-nav-status-btn ${warnRows.length?'is-warn':'is-ok'}" data-cmd="settingsjump" data-key="${esc(firstGroupId||'set-sec-ai')}">
        <i class="set-status-dot" aria-hidden="true"></i>
        <span>${warnRows.length?`${warnRows.length} ${globalThis.ApliotI18n?.getLocale()==='en'?'pending':'项待处理'}`:`${effectiveOk} ${globalThis.ApliotI18n?.getLocale()==='en'?'ready':'项已就绪'}`}</span>
      </button>
      <button type="button" class="btn-sm set-wizard-btn" data-cmd="launchwizard">${ICONS.spark}<span>${viewUiText('配置向导')}</span></button>
      <button type="button" class="btn-sm subtle set-sim-ob-btn" data-cmd="botobsimstart"><span>${viewUiText('模拟新用户')}</span></button>
    </div>`;
    return `<aside class="settings-modal-nav" aria-label="${viewUiText('设置目录')}">
        <div class="set-modal-kicker">${viewUiText('设置')}</div>
        <nav class="settings-nav-list" role="tablist" aria-label="${viewUiText('设置分类')}">${navItemsHtml}</nav>
        ${navFootHtml}
      </aside>
      <div class="settings-modal-body">
        <header class="set-pane-head">
          <div class="set-pane-head-copy">
            <h2 class="set-pane-title">${esc(activeGroup.title)}</h2>
            <p class="set-pane-desc">${esc(activeGroup.desc)}</p>
          </div>
          <div class="set-pane-head-acts">
            ${activeGroup.actions||''}
            <button type="button" class="icon-btn set-modal-close" data-cmd="closesettings" title="${viewUiText('关闭设置')} (Esc)" aria-label="${viewUiText('关闭设置')}">${ICONS.close}</button>
          </div>
        </header>
        <div class="set-pane-scroll" data-section="${esc(activeGroup.id)}">${paneBodyHtml}</div>
      </div>`;
  }

  return topbar(viewUiText('接入与设置'),button(viewUiText('配置向导'),'launchwizard','','btn-sm primary'))+`<div class="page-pad settings-page">
    <div class="settings-shell">
      <nav class="settings-nav-list is-mobile" role="tablist" aria-label="设置目录">${navItemsHtml}</nav>
      <div class="settings-modal-body is-page">
        <header class="set-pane-head">
          <div class="set-pane-head-copy">
            <h2 class="set-pane-title">${esc(activeGroup.title)}</h2>
            <p class="set-pane-desc">${esc(activeGroup.desc)}</p>
          </div>
          ${activeGroup.actions?`<div class="set-pane-head-acts">${activeGroup.actions}</div>`:''}
        </header>
        <div class="set-pane-scroll" data-section="${esc(activeGroup.id)}">${paneBodyHtml}</div>
      </div>
    </div>
  </div>`;
}
function renderSettingsModal(){
  const sm=document.getElementById('settingsModalRoot');
  if(!sm)return;
  if(!settingsOpen){
    if(!sm.hidden){sm.hidden=true;sm.innerHTML='';}
    return;
  }
  if(typeof closeSettingsQuickMenu==='function')closeSettingsQuickMenu();
  const prevScrollEl=sm.querySelector('.set-pane-scroll');
  const prevSec=prevScrollEl?.dataset.section||'';
  const prevTop=prevScrollEl?.scrollTop||0;
  const diagOpen=Boolean(sm.querySelector('.set-diag-fold')?.open);
  const advOpen=Boolean(sm.querySelector('.lw-model-adv')?.open);
  const prevProvId=sm.querySelector('#standaloneProviderPicker')?.value||'';
  const draftIds=['standaloneModelInput','standaloneBaseUrl','standaloneApiKey','standaloneConnLabel','standaloneContextCustom','standalonePinInput','standaloneMaxTokens','standaloneTemperature','standaloneTopP','standaloneThinkingBudget','standaloneTimeoutSec','standaloneAuthHeader','standaloneExtraHeaders','standaloneExtraBody','standalonePriceIn','standalonePriceOut','standalonePriceCache','browserAuthDomainInput'];
  const drafts={};
  for(const id of draftIds){
    const el=document.getElementById(id);
    if(el&&sm.contains(el))drafts[id]=el.value;
  }
  const draftSelects={};
  for(const sid of ['standaloneConnProtocol','standaloneEffort','standaloneContext','standaloneSpeed']){
    const selEl=document.getElementById(sid);
    if(selEl&&sm.contains(selEl))draftSelects[sid]=selEl.value;
  }
  const draftChecks={};
  for(const cid of ['standaloneKeyOptional','standaloneUseCua']){
    const chkEl=document.getElementById(cid);
    if(chkEl&&sm.contains(chkEl))draftChecks[cid]=Boolean(chkEl.checked);
  }
  const activeEl=document.activeElement;
  const activeId=(activeEl&&sm.contains(activeEl)&&activeEl.id)?activeEl.id:'';
  const selStart=activeEl&&typeof activeEl.selectionStart==='number'?activeEl.selectionStart:null;
  const selEnd=activeEl&&typeof activeEl.selectionEnd==='number'?activeEl.selectionEnd:null;

  sm.hidden=false;
  sm.innerHTML=`<div class="settings-modal-backdrop" data-cmd="closesettings" aria-hidden="true"></div><div class="settings-dialog" role="dialog" aria-modal="true" aria-label="${viewUiText('设置')}">${settingsView({modal:true})}</div>`;
  if(typeof syncAllApPickers==='function')syncAllApPickers(sm);
  if(typeof wireProviderFormEvents==='function')wireProviderFormEvents(sm);
  if(typeof wireSkillsView==='function')wireSkillsView(sm);
  const nextScrollEl=sm.querySelector('.set-pane-scroll');
  if(nextScrollEl&&prevSec===nextScrollEl.dataset.section)nextScrollEl.scrollTop=prevTop;
  if(diagOpen){const df=sm.querySelector('.set-diag-fold');if(df)df.open=true;}
  const nextProvId=sm.querySelector('#standaloneProviderPicker')?.value||'';
  if(prevProvId&&nextProvId===prevProvId){
    for(const [id,val] of Object.entries(drafts)){
      const el=document.getElementById(id);
      if(el&&sm.contains(el)&&val!==undefined&&el.value!==val)el.value=val;
    }
    for(const [sid,sval] of Object.entries(draftSelects)){
      const selEl=document.getElementById(sid);
      if(selEl&&sm.contains(selEl)&&sval!==undefined&&selEl.value!==sval){
        selEl.value=sval;
        if(typeof syncApPickerButton==='function')syncApPickerButton(selEl);
      }
    }
    for(const [cid,cval] of Object.entries(draftChecks)){
      const chkEl=document.getElementById(cid);
      if(chkEl&&sm.contains(chkEl))chkEl.checked=Boolean(cval);
    }
    if(advOpen){const advEl=sm.querySelector('.lw-model-adv');if(advEl)advEl.open=true;}
  }
  if(activeId){
    const restoreEl=document.getElementById(activeId);
    if(restoreEl&&sm.contains(restoreEl)&&!modal.open){
      restoreEl.focus({preventScroll:true});
      if(selStart!==null&&typeof restoreEl.setSelectionRange==='function'){
        try{restoreEl.setSelectionRange(selStart,selEnd??selStart);}catch{}
      }
    }
  }
}
function formatBytes(bytes){
  const n=Number(bytes||0);
  if(n<1024)return n+' B';
  if(n<1024*1024)return (n/1024).toFixed(1).replace(/\.0$/,'')+' KB';
  return (n/(1024*1024)).toFixed(1).replace(/\.0$/,'')+' MB';
}
function artifactKindIcon(kind){
  if(kind==='image')return ICONS.image;
  if(kind==='code')return ICONS.code;
  if(kind==='table'||kind==='markdown'||kind==='text')return ICONS.fileText;
  return ICONS.folder;
}
function fileTypeIconHtml(name,kind=''){
  const n=String(name||'').trim().toLowerCase();
  const base=n.includes('/')?n.slice(n.lastIndexOf('/')+1):n;
  const dot=base.lastIndexOf('.');
  const ext=dot>0?base.slice(dot+1):'';
  if(base==='license'||base.startsWith('license.'))return `<span class="ft-ico is-license" aria-hidden="true">${ICONS.shield}</span>`;
  if(base==='version')return '<span class="ft-ico is-ver" aria-hidden="true">v#</span>';
  if(base==='makefile'||base==='justfile')return '<span class="ft-ico is-sh" aria-hidden="true">$_</span>';
  if(base==='dockerfile'||base.startsWith('dockerfile.'))return `<span class="ft-ico is-ts" aria-hidden="true">${ICONS.server}</span>`;
  if(base==='.env'||base.startsWith('.env.')||ext==='env')return '<span class="ft-ico is-yml" aria-hidden="true">⚙</span>';
  if(ext==='md'||ext==='markdown')return '<span class="ft-ico is-md" aria-hidden="true">M↓</span>';
  if(ext==='js'||ext==='mjs'||ext==='cjs')return '<span class="ft-ico is-js" aria-hidden="true">JS</span>';
  if(ext==='ts'||ext==='tsx')return '<span class="ft-ico is-ts" aria-hidden="true">TS</span>';
  if(ext==='jsx')return '<span class="ft-ico is-ts" aria-hidden="true">JX</span>';
  if(ext==='py')return '<span class="ft-ico is-py" aria-hidden="true">PY</span>';
  if(ext==='swift')return '<span class="ft-ico is-html" aria-hidden="true">SW</span>';
  if(ext==='go')return '<span class="ft-ico is-sql" aria-hidden="true">GO</span>';
  if(ext==='rs')return '<span class="ft-ico is-html" aria-hidden="true">RS</span>';
  if(ext==='vue')return '<span class="ft-ico is-img" aria-hidden="true">VU</span>';
  if(ext==='html'||ext==='htm'||ext==='xml')return '<span class="ft-ico is-html" aria-hidden="true">&lt;/&gt;</span>';
  if(ext==='css'||ext==='scss'||ext==='less')return '<span class="ft-ico is-css" aria-hidden="true">#</span>';
  if(ext==='json'||ext==='jsonl')return '<span class="ft-ico is-json" aria-hidden="true">{}</span>';
  if(ext==='yml'||ext==='yaml'||ext==='toml'||ext==='ini'||ext==='conf')return '<span class="ft-ico is-yml" aria-hidden="true">⚙</span>';
  if(ext==='xcodeproj'||ext==='xcworkspace'||ext==='playground')return '<span class="ft-ico is-xcode" aria-hidden="true">XC</span>';
  if(ext==='app'||ext==='pkg'||ext==='dmg')return '<span class="ft-ico is-app" aria-hidden="true">APP</span>';
  if(ext==='sh'||ext==='zsh'||ext==='bash'||ext==='command')return '<span class="ft-ico is-sh" aria-hidden="true">$_</span>';
  if(ext==='csv'||ext==='tsv'||kind==='table')return '<span class="ft-ico is-csv" aria-hidden="true">⊞</span>';
  if(ext==='sql')return '<span class="ft-ico is-sql" aria-hidden="true">DB</span>';
  if(ext==='pdf')return '<span class="ft-ico is-pdf" aria-hidden="true">PDF</span>';
  if(ext==='svg')return '<span class="ft-ico is-svg" aria-hidden="true">◇</span>';
  if(['png','jpg','jpeg','webp','gif','icns','ico','bmp'].includes(ext)||kind==='image')return `<span class="ft-ico is-img" aria-hidden="true">${ICONS.image}</span>`;
  if(ext==='log')return `<span class="ft-ico is-log" aria-hidden="true">${ICONS.fileText}</span>`;
  if(ext==='txt')return `<span class="ft-ico is-txt" aria-hidden="true">${ICONS.fileText}</span>`;
  if(kind==='code')return `<span class="ft-ico is-code" aria-hidden="true">${ICONS.code}</span>`;
  return `<span class="ft-ico is-generic" aria-hidden="true">${ICONS.fileText}</span>`;
}
function isScratchLogArtifact(a){
  if(!a)return false;
  if(Number(a.size||0)<=0)return true;
  const n=String(a.name||'').trim().toLowerCase();
  const rel=String(a.rel_path||'').trim().toLowerCase();
  return /\.(?:log|tmp|temp|bak|swp|swo|lock|pid|pyc|pyo)$/i.test(n)||/(?:^|\/)(?:tmp|temp|logs|__pycache__|\.cache)\//i.test(rel);
}
function artifactKindTag(kind){
  return {table:'CSV/表格',markdown:'Markdown',code:'代码',image:viewUiText('图片'),text:'文本',audio:'音频',file:viewUiText('文件')}[kind]||viewUiText('文件');
}
function isChatVisibleArtifact(a){
  if(!a)return false;
  const size=Number(a.size||0);
  if(size<=0)return false;
  const name=String(a.name||'').trim().toLowerCase();
  const rel=String(a.rel_path||'').trim().toLowerCase();
  if(!name)return false;
  if(/\.(?:log|tmp|temp|bak|swp|swo|lock|pid|pyc|pyo|orig|rej)$/i.test(name))return false;
  if(/(?:^|\/)(?:tmp|temp|logs|__pycache__|\.cache)\//i.test(rel))return false;
  return true;
}
function resolveArtifactRound(a,userTurns){
  const sorted=(Array.isArray(userTurns)?userTurns:[]).slice().sort((x,y)=>Number(x.round||0)-Number(y.round||0));
  if(!sorted.length)return Math.max(1,Number(a?.round||1));
  if(sorted.length===1)return Number(sorted[0].round||1);
  const artTs=Number(a?.updated||a?.created||0);
  if(artTs>0){
    let byTs=null;
    for(const u of sorted){
      const uAt=Number(u.at||0);
      if(uAt>0&&uAt<=artTs+2)byTs=u;
    }
    if(byTs){
      const sameSec=sorted.filter(u=>Math.abs(Number(u.at||0)-Number(byTs.at||0))<=2);
      if(sameSec.length>1){
        const exact=sameSec.find(u=>Number(u.round||0)===Number(a?.round||0));
        if(exact)return Number(exact.round||1);
      }
      return Number(byTs.round||1);
    }
  }
  const explicit=sorted.find(u=>Number(u.round||0)===Number(a?.round||0));
  return explicit?Number(explicit.round||1):Number(sorted[0].round||1);
}
function renderArtifactStrip(task,detail,opts={}){
  const rawItems=Array.isArray(opts.items)?opts.items:(Array.isArray(detail?.artifacts)?detail.artifacts:[]);
  const scopedItems=(typeof opts.round==='number'&&Array.isArray(opts.userTurns)&&opts.userTurns.length)
    ?rawItems.filter(a=>resolveArtifactRound(a,opts.userTurns)===opts.round)
    :rawItems;
  const items=scopedItems.filter(isChatVisibleArtifact);
  const sourcePeer=typeof activePeerId==='undefined'?'':activePeerId;
  if(!items.length)return '';
  const isNative=Boolean(typeof window!=='undefined'&&window.apliotNative?.isNative);
  const hasWs=Boolean(detail?.workspace_dir);
  const expandKey=typeof opts.round==='number'?`${task.id}:r${opts.round}`:task.id;
  const expanded=Boolean(typeof mobileCodexState!=='undefined'&&mobileCodexState.expandedArtifacts?.has(expandKey));
  const limit=4;
  const protoItem=items.find(a=>/\.(?:html?|htm|svg)$/i.test(String(a.name||'')))||null;
  const previewImages=items.filter(a=>a.kind==='image'&&a.download_url&&!/\.svg$/i.test(String(a.name||''))).slice(0,2);
  const featuredIds=new Set([
    ...(protoItem?[protoItem.id]:[]),
    ...previewImages.map(img=>img.id),
  ]);
  const restItems=items.filter(a=>!featuredIds.has(a.id));
  const visible=(expanded||restItems.length<=limit)?restItems:restItems.slice(0,limit);
  const extraCount=restItems.length-visible.length;

  const protoLeadHtml=protoItem
    ?`<div class="cf-art-proto-row">
        <button type="button" class="a2ui-proto-link" data-cmd="ctxpreviewartifact" data-key="${esc(protoItem.id)}" data-peer-id="${esc(sourcePeer)}" ${protoItem.abs_path?`data-abs-path="${esc(protoItem.abs_path)}"`:''}>
          <svg class="icon a2ui-ico" viewBox="0 0 24 24" aria-hidden="true"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/><line x1="14" y1="4" x2="10" y2="20"/></svg>
          <span class="a2ui-proto-link-title">打开可点击原型</span>
        </button>
        <span class="a2ui-proto-sep" aria-hidden="true">·</span>
        <span class="a2ui-proto-desc truncate">${esc(protoItem.name)} · ${esc(formatBytes(protoItem.size))}</span>
      </div>`
    :'';

  const thumbsHtml=previewImages.length
    ?`<div class="cf-art-thumbs">${previewImages.map(img=>{
      const rawImgUrl=img.raw_url||img.download_url||'';
      const imgUrl=typeof peerAssetUrl==='function'?peerAssetUrl(rawImgUrl,sourcePeer):rawImgUrl;
      const imgName=String(img.name||'').trim();
      const caption=imgName||viewUiText('图片预览');
      const tip=imgName?`${imgName} · ${viewUiText('点击查看大图')}`:viewUiText('点击查看大图');
      return withImageCopy(`<button type="button" class="cf-art-thumb-card" data-cmd="imgpreview" data-key="${esc(imgUrl)}" data-caption="${esc(caption)}" data-artifact-id="${esc(img.id)}" title="${esc(tip)}">
        <img src="${esc(imgUrl)}" alt="${esc(imgName)}" loading="lazy">
      </button>`,'is-art-thumb');
    }).join('')}</div>`
    :'';

  const isMob=Boolean(typeof isMobileViewport==='function'&&isMobileViewport());
  const rowsHtml=visible.map(a=>`<button type="button" class="cf-art-chip mc-art-row" data-cmd="ctxpreviewartifact" data-key="${esc(a.id)}" data-peer-id="${esc(sourcePeer)}" ${a.abs_path?`data-abs-path="${esc(a.abs_path)}"`:''} title="${esc(a.rel_path+' · '+formatBytes(a.size))}">`+
    `<span class="mc-art-row-main">${fileTypeIconHtml(a.name,a.kind)}<span class="cf-art-name">${esc(a.name)}</span></span>`+
    `<span class="mc-art-row-meta"><span class="cf-art-kind">${esc(artifactKindTag(a.kind))}</span><small class="cf-art-size">${esc(formatBytes(a.size))}</small></span>`+
  `</button>`).join('');
  const moreHtml=restItems.length>limit
    ?`<button type="button" class="mc-art-more" data-cmd="martexpand" data-key="${esc(expandKey)}"><span>${expanded?'收起其余文件':`查看另外 ${extraCount} 个文件`}</span>${expanded?ICONS.chevronDown:ICONS.chevronRight}</button>`
    :'';
  let listWrapHtml='';
  if(restItems.length){
    if(isMob){
      listWrapHtml=`<div class="cf-art-inline-list">
        <div class="mc-art-list">${rowsHtml}${moreHtml}</div>
      </div>`;
    }else if(restItems.length===1&&!thumbsHtml){
      const single=restItems[0];
      listWrapHtml=`<div class="cf-art-compact-row">
        <button type="button" class="cf-art-chip mc-art-row is-compact" data-cmd="ctxpreviewartifact" data-key="${esc(single.id)}" data-peer-id="${esc(sourcePeer)}" ${single.abs_path?`data-abs-path="${esc(single.abs_path)}"`:''} title="${esc(single.rel_path+' · '+formatBytes(single.size))}">
          <span class="mc-art-row-main">${fileTypeIconHtml(single.name,single.kind)}<span class="cf-art-name">${esc(single.name)}</span></span>
          <span class="mc-art-row-meta"><span class="cf-art-kind">${esc(artifactKindTag(single.kind))}</span><small class="cf-art-size">${esc(formatBytes(single.size))}</small></span>
        </button>
      </div>`;
    }else{
      const lbl=thumbsHtml?`其余 ${restItems.length} 个产物文件`:`${restItems.length} 个产物文件`;
      listWrapHtml=`<div class="cf-art-drawer-row">
        <button type="button" class="cf-art-drawer-link" data-cmd="openctxartifacts" data-key="${esc(task.id)}" title="在右侧面板查看本轮产物与工作区文件">
          ${ICONS.folder}<span>${esc(lbl)}</span><span class="cf-art-drawer-hint">右侧查看 ›</span>
        </button>
      </div>`;
    }
  }
  return `<div class="cf-artifact-strip is-a2ui">
    ${protoLeadHtml}
    ${thumbsHtml}
    ${listWrapHtml}
  </div>`;
}
function renderTurnChangesCard(task,detail,opts={}){
  const list=Array.isArray(detail?.turn_changes)?detail.turn_changes:[];
  if(!list.length)return '';
  const targetRound=(typeof opts.round==='number'&&opts.round>0)?opts.round:null;
  const entry=targetRound!==null
    ?list.find(x=>Number(x?.round||0)===targetRound)
    :list[list.length-1];
  const files=Array.isArray(entry?.files)?entry.files:[];
  if(!entry||!files.length)return '';
  const tid=String(task?.id||detail?.id||'');
  const rno=Number(entry.round||1);
  const cardKey=`${tid}:r${rno}`;
  const isOpen=expandedTurnChanges.has(cardKey);
  const filesCount=Number(entry.files_count||files.length);
  const added=Number(entry.added||0);
  const removed=Number(entry.removed||0);
  const statusMap={A:viewUiText('新增'),D:viewUiText('删除'),R:viewUiText('重命名')};
  const listHtml=isOpen
    ?`<div class="cf-chg-list">${files.map(f=>{
        const st=String(f.status||'M').toUpperCase();
        const stBadge=(st&&st!=='M')?`<span class="cf-chg-badge is-${esc(st.toLowerCase())}" title="${esc(statusMap[st]||st)}">${esc(st)}</span>`:'';
        const statsHtml=f.binary
          ?'<span class="cf-chg-bin">Binary</span>'
          :`<span class="cf-chg-add">+${Number(f.added||0)}</span><span class="cf-chg-del">-${Number(f.removed||0)}</span>`;
        return `<button type="button" class="cf-chg-file" data-cmd="openctxreviewfile" data-key="${esc(tid)}" data-round="${esc(String(rno))}" data-path="${esc(f.path||'')}" title="${esc(f.path||f.name||'')}">
          <span class="cf-chg-file-main">
            ${fileTypeIconHtml(f.name||f.path||'','code')}
            <span class="cf-chg-file-name">${esc(f.name||f.path||'')}</span>
            ${f.dir?`<span class="cf-chg-file-dir truncate">${esc(f.dir)}</span>`:''}
            ${stBadge}
          </span>
          <span class="cf-chg-file-stats">${statsHtml}</span>
        </button>`;
      }).join('')}</div>`
    :'';
  return `<div class="cf-chg-card${isOpen?' is-open':''}" data-chg-card="${esc(cardKey)}" data-chg-task="${esc(tid)}" data-chg-round="${esc(String(rno))}">
    <div class="cf-chg-head">
      <button type="button" class="cf-chg-summary" data-cmd="toggleturnchanges" data-key="${esc(cardKey)}" aria-expanded="${isOpen?'true':'false'}">
        <span class="cf-chg-count">${filesCount} 个文件变更</span>
        <span class="cf-chg-stats"><span class="cf-chg-add">+${added}</span><span class="cf-chg-del">-${removed}</span></span>
        <span class="cf-chg-chev" aria-hidden="true">${isOpen?ICONS.chevronDown:ICONS.chevronRight}</span>
      </button>
      <button type="button" class="cf-chg-review-btn" data-cmd="openctxreview" data-key="${esc(tid)}" data-round="${esc(String(rno))}" title="在右侧 Review 面板查看本轮逐行代码差异">
        <svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="9" y1="15" x2="15" y2="15"/><line x1="12" y1="12" x2="12" y2="18"/></svg>
        <span>Review</span>
      </button>
    </div>
    ${listHtml}
  </div>`;
}
function buildTurnReviewBodyHtml(reviewData,opts={}){
  const isWorkingTree=reviewData?.scope==='working_tree';
  const lineId=String(reviewData?.line||opts.line||'');
  if(!reviewData||!Array.isArray(reviewData.files)||!reviewData.files.length){
    if(isWorkingTree){
      const subLbl=String(reviewData?.subrepo_label||'').trim();
      const emptyHint=reviewData?.unborn
        ?'当前 Git 仓库尚未建立首次提交（0 commits），仅展示已暂存（git add）的代码变更。'
        :(subLbl
          ?`Worktree「${esc(subLbl)}」当前分支工作区干净，暂无未提交的代码变更。`
          :'当前分支工作区干净，暂无未提交的代码变更。');
      return `<div class="ctx-rev-empty-state"><p class="hint">${emptyHint}</p>${lineId?`<button type="button" class="btn-ghost btn-xs" data-cmd="refreshgitdiff" data-key="${esc(lineId)}">${viewUiText('刷新')}</button>`:''}</div>`;
    }
    return '<div class="ctx-rev-empty-state"><p class="hint">本任务暂无可 Review 的代码变更记录。</p></div>';
  }
  const tid=String(reviewData.task_id||opts.taskId||'');
  const rounds=Array.isArray(reviewData.rounds)?reviewData.rounds:[];
  const selRound=reviewData.selected_round;
  const collapsedSet=opts.collapsedFiles instanceof Set?opts.collapsedFiles:new Set();
  const focusPath=String(opts.focusPath||'');
  const isNative=Boolean(typeof window!=='undefined'&&window.apliotNative?.isNative);
  const allCollapsed=reviewData.files.length>0&&reviewData.files.every(f=>collapsedSet.has(f.path));
  const wrapLines=opts.wrapLines!==false;
  const roundPillsHtml=isWorkingTree
    ?'<span class="ctx-rev-round-tag">未提交变更</span>'
    :(rounds.length>1
      ?`<div class="ctx-rev-rounds" role="tablist" aria-label="选择变更轮次">
          ${rounds.map(r=>`<button type="button" class="ctx-rev-round-pill${String(selRound)===String(r.round)?' is-active':''}" data-cmd="switchreviewround" data-key="${esc(tid)}" data-round="${esc(String(r.round))}" role="tab" aria-selected="${String(selRound)===String(r.round)?'true':'false'}">第 ${Number(r.round)} 轮</button>`).join('')}
          <button type="button" class="ctx-rev-round-pill${selRound==='all'?' is-active':''}" data-cmd="switchreviewround" data-key="${esc(tid)}" data-round="all" role="tab" aria-selected="${selRound==='all'?'true':'false'}">${viewUiText('全部')}</button>
        </div>`
      :`<span class="ctx-rev-round-tag">${selRound==='all'?'全部变更':`第 ${Number(selRound||1)} 轮`}</span>`);
  const refreshBtnHtml=(isWorkingTree&&lineId)
    ?`<button type="button" class="btn-ghost btn-xs ctx-rev-foldall" data-cmd="refreshgitdiff" data-key="${esc(lineId)}" title="重新读取当前分支未提交变更">${viewUiText('刷新')}</button>`
    :'';
  const subrepoRel=String(reviewData.subrepo||'').trim().replace(/\/+$/,'');
  const subrepoLabel=String(reviewData.subrepo_label||'').trim();
  const subrepoBadgeHtml=(isWorkingTree&&subrepoLabel)
    ?`<span class="ctx-rev-subrepo" title="${esc(subrepoRel||subrepoLabel)}">${ICONS.folder}<span class="truncate">${esc(subrepoLabel)}</span></span>`
    :'';
  const barHtml=`<div class="ctx-rev-bar">
    <div class="ctx-rev-bar-left">
      ${roundPillsHtml}
      ${subrepoBadgeHtml}
      ${reviewData.branch?`<span class="ctx-rev-branch">${ICONS.branch}<span class="truncate">${esc(reviewData.branch)}</span></span>`:''}
    </div>
    <div class="ctx-rev-bar-right">
      <span class="ctx-rev-total"><strong>${Number(reviewData.files_count||reviewData.files.length)}</strong> ${viewUiText('文件')} <span class="cf-chg-add">+${Number(reviewData.added||0)}</span> <span class="cf-chg-del">-${Number(reviewData.removed||0)}</span></span>
      ${refreshBtnHtml}
      <button type="button" class="btn-ghost btn-xs ctx-rev-foldall" data-cmd="togglereviewwrap" aria-pressed="${wrapLines?'true':'false'}" title="${wrapLines?'当前自动换行，点击切换为单行横向滚动':'当前单行横向滚动，点击切换为自动换行'}">${wrapLines?'不换行':'自动换行'}</button>
      <button type="button" class="btn-ghost btn-xs ctx-rev-foldall" data-cmd="togglereviewall" data-key="${allCollapsed?'expand':'collapse'}">${allCollapsed?'全部展开':'全部折叠'}</button>
    </div>
  </div>`;
  const filesHtml=reviewData.files.map(f=>{
    const fPath=String(f.path||'');
    const isFold=collapsedSet.has(fPath);
    const isFocus=Boolean(focusPath&&focusPath===fPath);
    const st=String(f.status||'M').toUpperCase();
    const stBadge=(st&&st!=='M')?`<span class="cf-chg-badge is-${esc(st.toLowerCase())}">${esc(st)}</span>`:'';
    const statsHtml=f.binary
      ?'<span class="cf-chg-bin">Binary</span>'
      :`<span class="cf-chg-add">+${Number(f.added||0)}</span><span class="cf-chg-del">-${Number(f.removed||0)}</span>`;
    let bodyHtml='';
    if(!isFold){
      if(f.binary){
        bodyHtml='<div class="ctx-rev-msg hint">二进制文件，不展示文本逐行差异</div>';
      }else if(!Array.isArray(f.hunks)||!f.hunks.length){
        bodyHtml='<div class="ctx-rev-msg hint">无文本行差异</div>';
      }else{
        const hunksHtml=f.hunks.map(h=>{
          const gapHtml=Number(h.gap_lines||0)>0
            ?`<div class="ctx-rev-gap"><div class="ctx-rev-gap-inner"><span>+${Number(h.gap_lines)} 行未变更</span>${h.heading?`<code class="truncate">${esc(h.heading)}</code>`:''}</div></div>`
            :'';
          const linesHtml=(h.lines||[]).map(ln=>{
            const t=ln.type==='add'?'add':(ln.type==='del'?'del':'ctx');
            const sign=t==='add'?'+':(t==='del'?'-':' ');
            const oNo=(ln.old_no!==null&&ln.old_no!==undefined)?String(ln.old_no):'';
            const nNo=(ln.new_no!==null&&ln.new_no!==undefined)?String(ln.new_no):'';
            return `<div class="ctx-rev-ln is-${t}"><span class="ctx-rev-gutter"><span class="ctx-rev-no">${oNo}</span><span class="ctx-rev-no">${nNo}</span><span class="ctx-rev-sign">${sign}</span></span><span class="ctx-rev-code">${esc(ln.text||'')}</span></div>`;
          }).join('');
          return `${gapHtml}<div class="ctx-rev-hunk">${linesHtml}</div>`;
        }).join('');
        const truncHtml=f.truncated?'<div class="ctx-rev-gap"><div class="ctx-rev-gap-inner"><span>差异较长已截断，可点右上角查看完整文件</span></div></div>':'';
        bodyHtml=`<div class="ctx-rev-diff"><div class="ctx-rev-diff-inner">${hunksHtml}${truncHtml}</div></div>`;
      }
    }
    const canPreviewWs=Boolean(lineId&&fPath&&st!=='D');
    const wsPreviewPath=(isWorkingTree&&subrepoRel)?`${subrepoRel}/${fPath}`:fPath;
    return `<section class="ctx-rev-file${isFold?' is-folded':''}${isFocus?' is-focused':''}" data-rev-file-path="${esc(fPath)}">
      <div class="ctx-rev-file-head">
        <button type="button" class="ctx-rev-file-toggle" data-cmd="togglereviewfile" data-key="${esc(fPath)}" aria-expanded="${isFold?'false':'true'}" title="${esc(fPath)}">
          <span class="ctx-rev-file-chev" aria-hidden="true">${isFold?ICONS.chevronRight:ICONS.chevronDown}</span>
          ${fileTypeIconHtml(f.name||fPath,'code')}
          <span class="ctx-rev-file-name">${esc(f.name||fPath)}</span>
          ${f.dir?`<span class="ctx-rev-file-dir truncate">${esc(f.dir)}</span>`:''}
          ${stBadge}
        </button>
        <div class="ctx-rev-file-right">
          <span class="ctx-rev-file-stats">${statsHtml}</span>
          ${canPreviewWs?`<button type="button" class="icon-btn" data-cmd="ctxpreviewwsfile" data-line="${esc(lineId)}" data-key="${esc(wsPreviewPath)}" title="查看完整文件" aria-label="查看完整文件"><svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg></button>`:''}
          ${isNative&&f.abs_path?`<button type="button" class="icon-btn" data-cmd="nativereveal" data-key="${esc(f.abs_path)}" title="在 Finder 中显示" aria-label="在 Finder 中显示">${ICONS.external}</button>`:''}
        </div>
      </div>
      ${bodyHtml}
    </section>`;
  }).join('');
  const truncBannerHtml=reviewData.truncated
    ?`<div class="ctx-rev-trunc-hint">未跟踪或变更文件较多，仅统计并展示前 ${reviewData.files.length} 个文件。</div>`
    :'';
  return `<div class="ctx-rev-wrap${wrapLines?'':' is-nowrap'}">${barHtml}${truncBannerHtml}<div class="ctx-rev-scroll">${filesHtml}</div></div>`;
}
function renderCollabStrip(task){
  const waitingDep=task?.status==='waiting'&&String(task.reason||'').startsWith('dep:');
  if(!waitingDep)return '';
  return '<div class="cf-collab-wait hint">存在文件或目标冲突，前置任务完成后将自动唤醒并继续执行。</div>';
}
function isVideoAttachment(att){
  if(!att)return false;
  const k=String(att.kind||'').toLowerCase();
  if(k==='video')return true;
  const m=String(att.mime||'').toLowerCase();
  if(m.startsWith('video/'))return true;
  return CHAT_VIDEO_EXT_RE.test(String(att.filename||''));
}
function isImageAttachment(att){
  if(!att)return false;
  if(isVideoAttachment(att))return false;
  const k=String(att.kind||'').toLowerCase();
  if(k==='file')return false;
  if(k==='image')return true;
  const m=String(att.mime||'').toLowerCase();
  if(m.startsWith('image/'))return true;
  return CHAT_IMAGE_EXT_RE.test(String(att.filename||''));
}
function formatVideoDuration(sec){
  const n=Math.round(Number(sec||0));
  if(!Number.isFinite(n)||n<=0)return '';
  const m=Math.floor(n/60);
  const s=n%60;
  return `${m}:${String(s).padStart(2,'0')}`;
}
function formatAttSize(bytes){
  const n=Number(bytes||0);
  if(!n||n<0)return '';
  if(n<1024)return `${n}B`;
  if(n<1024*1024)return `${(n/1024).toFixed(n<10240?1:0)}KB`;
  return `${(n/(1024*1024)).toFixed(1)}MB`;
}
function renderCfAttachments(atts){
  const list=Array.isArray(atts)?atts:[];
  if(!list.length)return '';
  const mediaCount=list.reduce((n,a)=>n+(isImageAttachment(a)||isVideoAttachment(a)?1:0),0);
  const densityCls=mediaCount>=9
    ?' is-ultra-dense is-max-dense'
    :(mediaCount>=7?' is-ultra-dense':(mediaCount>=5?' is-dense':(mediaCount>=4?' is-row-4':'')));
  return `<div class="cf-user-atts${densityCls}">${list.map(a=>{
    const aUrl=typeof peerAssetUrl==='function'?peerAssetUrl(a.url):a.url;
    const pUrl=a.poster_url?(typeof peerAssetUrl==='function'?peerAssetUrl(a.poster_url):a.poster_url):'';
    if(isVideoAttachment(a)){
      const dur=formatVideoDuration(a.duration);
      const sz=formatAttSize(a.size);
      const badgeTxt=dur||sz;
      const thumbHtml=pUrl
        ?`<img class="office-att-thumb" src="${esc(pUrl)}" alt="${esc(a.filename||'视频')}" decoding="async">`
        :`<span class="att-video-fallback is-cf">${ICONS.video}<span class="truncate">${esc(a.filename||'视频')}</span></span>`;
      return `<button type="button" class="cf-user-att is-video" data-cmd="vidpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename||'视频')}" data-poster="${esc(pUrl)}" title="点击播放视频：${esc(a.filename||'视频')}">${thumbHtml}<span class="att-video-play is-lg" aria-hidden="true">${ICONS.play}</span>${badgeTxt?`<span class="att-video-dur">${esc(badgeTxt)}</span>`:''}</button>`;
    }
    if(isImageAttachment(a)){
      return withImageCopy(`<button type="button" class="cf-user-att" data-cmd="imgpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename||viewUiText('图片'))}" title="${viewUiText('点击查看大图')}"><img class="office-att-thumb" src="${esc(aUrl)}" alt="${esc(a.filename||viewUiText('图片'))}" decoding="async"></button>`);
    }
    const sz=formatAttSize(a.size);
    return `<a class="cf-user-file" href="${esc(aUrl)}" download="${esc(a.filename||'file')}" title="${esc(a.filename||viewUiText('附件'))}${sz?` (${sz})`:''}">${ICONS.fileText}<span class="truncate">${esc(a.filename||viewUiText('文件'))}</span>${sz?`<small>${esc(sz)}</small>`:''}</a>`;
  }).join('')}</div>`;
}
function _cleanUiAnnClassName(cls){
  let s=String(cls||'').trim();
  if(!s)return '';
  s=s.replace(/___[A-Za-z0-9_-]{4,}$/g,'').replace(/__[A-Za-z0-9]{5,}$/g,'');
  const mi=s.indexOf('-module__');
  if(mi>=0)s=s.slice(mi+9);
  s=s.replace(/^[A-Za-z0-9]+_[A-Za-z0-9]+__/,'').replace(/^_+/,'').trim();
  return s.length>=2?s.slice(0,36):'';
}
function _shortenUiAnnSelector(sel){
  const raw=String(sel||'').trim();
  if(!raw)return '';
  if(raw.length<=56&&!raw.includes('-module__')&&!raw.includes('___'))return raw;
  const parts=raw.split(/\s*>\s*/).slice(-2).map(part=>part
    .replace(/:nth-of-type\(\d+\)/g,'')
    .replace(/\.([A-Za-z0-9_-]+)/g,(_m,c)=>{
      const cc=_cleanUiAnnClassName(c);
      return cc?'.'+cc:'';
    }));
  return parts.join(' > ').slice(0,68);
}
function parseUiAnnotationsFromText(rawText){
  const raw=String(rawText||'');
  const m=raw.match(/(?:^|\n)(?:---\n)?\[veeco-ui-annotations\]\s*\n([\s\S]*?)\n\[\/veeco-ui-annotations\]/);
  if(m){
    let payload=null;
    try{payload=JSON.parse(m[1]);}catch{}
    const cleanText=(raw.slice(0,m.index)+raw.slice(m.index+m[0].length)).trim();
    if(payload&&Array.isArray(payload.items)&&payload.items.length){
      return {cleanText,payload};
    }
  }
  const leg=raw.match(/^针对浏览器页面 UI 批注(?:（([^）]+)）)?：\n([\s\S]+)$/);
  if(leg){
    const metaParts=String(leg[1]||'').split(' · ').map(s=>s.trim()).filter(Boolean);
    let url='',vp=null,title='';
    for(const part of metaParts){
      if(/^https?:\/\//i.test(part))url=part;
      else if(/^\d+×\d+$/.test(part)){
        const [w,h]=part.split('×').map(Number);
        vp={w,h};
      }else if(!title)title=part;
    }
    let host='';
    try{host=url?new URL(url).host:'';}catch{}
    const items=[];
    const blockRe=/^(\d+)\.\s+\[(元素|框选区域)\s+([^\]]+)\]\s*(.*)$/gm;
    const matches=Array.from(leg[2].matchAll(blockRe));
    matches.forEach((bm,i)=>{
      const start=bm.index+bm[0].length;
      const end=i+1<matches.length?matches[i+1].index:leg[2].length;
      const detail=leg[2].slice(start,end);
      const isArea=bm[2]==='框选区域';
      const inner=bm[3];
      const selMatch=inner.match(/`([^`]+)`/);
      const rectMatch=inner.match(/(\d+),(\d+)\s+(\d+)×(\d+)/);
      const txtMatch=detail.match(/(?:文本|区域文本):\s*"([^"]*)"/);
      const styMatch=detail.match(/样式:\s*(.+)/);
      const rawSel=selMatch?selMatch[1]:'';
      const tag=isArea?'area':((rawSel.match(/^([a-zA-Z][a-zA-Z0-9-]*)/)||[])[1]||'el').toLowerCase();
      const shortSel=_shortenUiAnnSelector(rawSel)||tag;
      const txt=txtMatch?txtMatch[1]:'';
      const comment=String(bm[4]||'').trim();
      const styles={};
      if(styMatch){
        styMatch[1].split(/,\s*(?=[a-zA-Z]+:)/).forEach(kv=>{
          const sep=kv.indexOf(':');
          if(sep<=0)return;
          const k=kv.slice(0,sep).trim();
          const v=kv.slice(sep+1).trim();
          if(k&&v&&['fontSize','fontWeight','color','backgroundColor','padding','borderRadius'].includes(k))styles[k]=v;
        });
      }
      items.push({
        num:Number(bm[1]||i+1),
        kind:isArea?'area':'element',
        comment,
        tag,
        text:txt,
        selector:shortSel,
        label:txt?`${tag} · ${txt.slice(0,36)}`:shortSel,
        rect:rectMatch?{x:Number(rectMatch[1]),y:Number(rectMatch[2]),w:Number(rectMatch[3]),h:Number(rectMatch[4])}:null,
        ...(Object.keys(styles).length?{styles}:{}),
      });
    });
    if(items.length){
      const comments=items.map(it=>({num:it.num,text:it.comment})).filter(x=>x.text);
      const cleanText=comments.length===1&&items.length===1
        ?comments[0].text
        :comments.map(c=>`${c.num}. ${c.text}`).join('\n');
      return {cleanText,payload:{page:{title,url,host,...(vp?{viewport:vp}:{})},items}};
    }
  }
  return {cleanText:raw,payload:null};
}
function renderUiAnnotationsCardHtml(payload){
  const items=Array.isArray(payload?.items)?payload.items:[];
  if(!items.length)return '';
  const page=payload?.page||{};
  const count=items.length;
  const first=items[0]||{};
  const leadTarget=count===1
    ?(first.text?`<${first.tag||'el'}> ${first.text.slice(0,28)}`:(first.label||first.selector||'页面元素'))
    :(page.host||page.title||'浏览器页面');
  const vpStr=page.viewport?.w&&page.viewport?.h?`${page.viewport.w}×${page.viewport.h}`:'';
  const pageLine=[page.host||page.title,vpStr].filter(Boolean).join(' · ');
  const rows=items.map((it,idx)=>{
    const num=Number(it.num||idx+1);
    const tag=String(it.tag||(it.kind==='area'?'area':'el'));
    const sel=_shortenUiAnnSelector(it.selector||'')||tag;
    const dim=it.rect&&it.rect.w&&it.rect.h?`${it.rect.w}×${it.rect.h}`:'';
    const pos=it.rect&&Number.isFinite(Number(it.rect.x))?`${it.rect.x},${it.rect.y}`:'';
    const sty=it.styles&&typeof it.styles==='object'?it.styles:{};
    const fmtColor=raw=>{
      const m=String(raw||'').match(/^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\s*\)$/i);
      if(!m)return String(raw||'');
      if(m[4]!==undefined&&Number(m[4])<1)return raw;
      return '#'+[m[1],m[2],m[3]].map(n=>Math.max(0,Math.min(255,Number(n))).toString(16).padStart(2,'0')).join('').toUpperCase();
    };
    const stylePills=[];
    if(sty.fontSize)stylePills.push(sty.fontSize);
    if(sty.fontWeight&&sty.fontWeight!=='400')stylePills.push(`w${sty.fontWeight}`);
    if(sty.color)stylePills.push(fmtColor(sty.color));
    if(sty.backgroundColor)stylePills.push(`bg ${fmtColor(sty.backgroundColor)}`);
    if(sty.padding)stylePills.push(`pad ${sty.padding}`);
    if(sty.borderRadius)stylePills.push(`r ${sty.borderRadius}`);
    return `<div class="ui-ann-item">
      <div class="ui-ann-item-head">
        <span class="ui-ann-num">${num}</span>
        <code class="ui-ann-tag">&lt;${esc(tag)}&gt;</code>
        ${it.text?`<span class="ui-ann-text truncate" title="${esc(it.text)}">${esc(it.text)}</span>`:''}
        ${dim?`<span class="ui-ann-dim">${esc(dim)}</span>`:''}
      </div>
      ${count>1&&it.comment?`<div class="ui-ann-comment">${esc(it.comment)}</div>`:''}
      <div class="ui-ann-meta">
        ${sel?`<code class="ui-ann-sel truncate" title="${esc(it.raw_selector||it.selector||sel)}">${esc(sel)}</code>`:''}
        ${pos?`<span class="ui-ann-kv">@ ${esc(pos)}</span>`:''}
        ${stylePills.slice(0,3).map(s=>`<span class="ui-ann-kv">${esc(s)}</span>`).join('')}
      </div>
    </div>`;
  }).join('');
  return `<details class="ui-ann-card">
    <summary class="ui-ann-pill" title="${esc(page.url||leadTarget)}">
      <span class="ui-ann-pill-ico" aria-hidden="true">${ICONS.chat}</span>
      <span class="ui-ann-pill-count">${count} 条页面批注</span>
      <span class="ui-ann-pill-target truncate">${esc(leadTarget)}</span>
      <span class="ui-ann-pill-chev" aria-hidden="true">${ICONS.chevronRight}</span>
    </summary>
    <div class="ui-ann-body">
      ${pageLine?`<div class="ui-ann-page" title="${esc(page.url||'')}">${ICONS.globe}<span class="truncate">${esc(pageLine)}</span></div>`:''}
      <div class="ui-ann-list">${rows}</div>
    </div>
  </details>`;
}
function _taskRefStatusTone(status){
  const st=String(status||'').toLowerCase();
  if(st==='done')return 'ok';
  if(st==='blocked'||st==='failed')return 'danger';
  if(st==='waiting'||st==='needs_review'||st==='pending_confirm'||st==='candidate'||st==='paused')return 'warn';
  return 'info';
}
function _taskRefStatusLabel(taskObj,fallbackLabel=''){
  if(taskObj){
    const st=String(taskObj.status||'').toLowerCase();
    if(st==='done')return typeof getTaskStatusLabel==='function'?getTaskStatusLabel(taskObj,'done'):viewUiText('已完成');
    if(st==='blocked'||st==='failed')return '阻塞';
    if(st==='waiting'||st==='needs_review'||st==='pending_confirm'||st==='candidate')return viewUiText('待处理');
    if(st==='paused')return viewUiText('已暂停');
    if(st==='queued')return viewUiText('排队中');
    return viewUiText('进行中');
  }
  return String(fallbackLabel||viewUiText('任务'));
}
function _resolveLiveTaskRefMeta(taskId,fallback={}){
  const tid=String(taskId||'').trim();
  const tasks=typeof data!=='undefined'&&Array.isArray(data?.tasks)?data.tasks:[];
  const cands=typeof data!=='undefined'&&Array.isArray(data?.candidates)?data.candidates:[];
  const live=tid?(tasks.find(x=>x&&x.id===tid)||cands.find(x=>x&&x.id===tid)||null):null;
  const rawTitle=String(live?.current_title||live?.title||fallback.title||tid||viewUiText('任务')).replace(/\s+/g,' ').trim();
  const title=_sbDisplayGoalTaskTitle(live,rawTitle)||rawTitle;
  const status=String(live?.status||fallback.status||'').toLowerCase();
  const statusLabel=_taskRefStatusLabel(live,fallback.statusLabel||'');
  const dotTone=_taskRefStatusTone(status||(fallback.status||''));
  const lineId=String(live?.line||fallback.line||'');
  const lineLbl=lineId&&typeof lineName==='function'?(lineName(lineId)||lineId):String(fallback.lineName||'');
  let phase='';
  if(live&&status!=='done'){
    const phases=typeof taskPhases==='function'?taskPhases(live):(typeof data!=='undefined'&&data?.flows?.[live.flow]?data.flows[live.flow]:[]);
    const stIdx=Number(live.stage||0);
    if(Array.isArray(phases)&&stIdx>=0&&stIdx<phases.length)phase=String(phases[stIdx]||'');
  }
  const agent=String(live?.agent||fallback.agent||'');
  const updated=Number(live?.updated||live?.created||fallback.updated||0);
  const rawSummary=String(live?.delivery_excerpt||live?.reason||live?.body||fallback.summary||'').trim();
  const cleanSummary=rawSummary
    ?String(typeof stripSystemContextFooter==='function'?stripSystemContextFooter(rawSummary):rawSummary).replace(/\s+/g,' ').trim()
    :'';
  const summary=(cleanSummary&&cleanSummary!==title)?cleanSummary.slice(0,180):'';
  return {taskId:tid,title,status,statusLabel,dotTone,lineId,lineName:lineLbl,phase,agent,updated,summary,exists:Boolean(live)};
}
function parseComposerCtxFromText(text){
  const raw=String(text||'');
  const m=raw.match(/(?:^|\n+)\[附带上下文\]\n([^\n]+(?:\n- [^\n]+)*)(?=\n\n|$)/);
  if(!m)return {cleanText:raw,folders:[],browsers:[],taskRefs:[],others:[]};
  const blockLines=String(m[1]||'').split(/\r?\n/);
  const folders=[];
  const browsers=[];
  const taskRefs=[];
  const others=[];
  for(const ln of blockLines){
    const s=ln.trim();
    if(!s.startsWith('- '))continue;
    const body=s.slice(2).trim();
    if(body.startsWith('本地目录：')){
      const p=body.slice('本地目录：'.length).trim();
      if(p){
        const parts=p.replace(/[\\/]+$/,'').split(/[\\/]/).filter(Boolean);
        folders.push({path:p,label:parts[parts.length-1]||p});
      }
    }else if(body.startsWith('浏览器页面：')){
      const rest=body.slice('浏览器页面：'.length).trim();
      const um=rest.match(/^(.*?)\s*\((https?:\/\/[^\s)]+)\)$/);
      if(um)browsers.push({title:um[1].trim()||um[2],url:um[2]});
      else if(/^https?:\/\//i.test(rest))browsers.push({title:rest,url:rest});
      else others.push(s);
    }else if(body.startsWith('引用任务')){
      const rest=body.slice('引用任务'.length).trim();
      const tm=rest.match(/^(?:#(task\d+)\s*[：:]\s*)?(.+?)\s*\(task:([A-Za-z0-9_-]{4,80})\)$/);
      if(tm){
        const tag=tm[1]?`#${tm[1]}`:`#task${taskRefs.length+1}`;
        taskRefs.push({tag,title:tm[2].trim(),taskId:tm[3].trim()});
      }else{
        others.push(s);
      }
    }else{
      others.push(s);
    }
  }
  if(!folders.length&&!browsers.length&&!taskRefs.length)return {cleanText:raw,folders:[],browsers:[],taskRefs:[],others:[]};
  const keepBlock=others.length?`[附带上下文]\n${others.join('\n')}`:'';
  const before=raw.slice(0,m.index).trimEnd();
  const after=raw.slice(m.index+m[0].length).trimStart();
  const cleanText=[before,keepBlock,after].filter(Boolean).join('\n\n').trim();
  return {cleanText,folders,browsers,taskRefs,others};
}
function renderCfContextCardsHtml(folders,browsers,taskRefs=[]){
  const fList=Array.isArray(folders)?folders.filter(f=>f&&f.path):[];
  const bList=Array.isArray(browsers)?browsers.filter(b=>b&&b.url):[];
  const tList=Array.isArray(taskRefs)?taskRefs.filter(r=>r&&r.taskId):[];
  if(!fList.length&&!bList.length&&!tList.length)return '';
  const tHtml=tList.map((r,idx)=>{
    const tag=String(r.tag||`#task${idx+1}`).trim();
    const meta=_resolveLiveTaskRefMeta(r.taskId,{title:r.title||''});
    return `<button type="button" class="cf-task-ref-tag" data-cmd="opentaskref" data-key="${esc(r.taskId)}" data-task-ref-id="${esc(r.taskId)}" data-task-ref-tag="${esc(tag)}" data-task-ref-title="${esc(meta.title)}" data-task-ref-line="${esc(meta.lineName)}" data-task-ref-status="${esc(meta.status)}" data-task-ref-status-label="${esc(meta.statusLabel)}" data-task-ref-summary="${esc(meta.summary)}" aria-label="引用任务 ${esc(tag)}：${esc(meta.title)}">`+
      `<span class="task-ref-dot is-${esc(meta.dotTone)}" aria-hidden="true"></span>`+
      `<span class="cf-task-ref-label">${esc(tag)}</span>`+
    `</button>`;
  }).join('');
  const fHtml=fList.map(f=>`<button type="button" class="cf-folder-card" data-cmd="openfolderctx" data-key="${esc(f.path)}" title="${esc(f.path)}">
    <span class="cf-folder-ico" aria-hidden="true">${ICONS.folder}</span>
    <span class="cf-folder-meta">
      <span class="cf-folder-name truncate">${esc(f.label||f.path)}</span>
      <span class="cf-folder-sub">文件夹</span>
    </span>
  </button>`).join('');
  const bHtml=bList.map(b=>{
    let host='';
    try{host=new URL(b.url).hostname.replace(/^www\./,'');}catch{}
    return `<a class="cf-user-file is-browser" href="${esc(b.url)}" target="_blank" rel="noopener noreferrer" title="${esc(b.url)}">${ICONS.globe}<span class="truncate">${esc(b.title||host||b.url)}</span>${host?`<small>${esc(host)}</small>`:''}</a>`;
  }).join('');
  return `<div class="cf-user-ctx-strip">${tHtml}${fHtml}${bHtml}</div>`;
}
function stripSystemContextFooter(text){
  const raw=String(text||'');
  const idx=raw.search(/\n\n---\n(?:延续参考对话|延续参考任务|当前聚焦上下文)：/);
  const base=idx>0?raw.slice(0,idx).trimEnd():raw;
  const parsedAnn=parseUiAnnotationsFromText(base);
  const afterAnn=parsedAnn.payload?parsedAnn.cleanText:base;
  const parsedCtx=parseComposerCtxFromText(afterAnn);
  if(parsedCtx.folders.length||parsedCtx.browsers.length||parsedCtx.taskRefs.length){
    if(parsedCtx.cleanText)return parsedCtx.cleanText;
    if(parsedCtx.taskRefs.length)return `结合 ${parsedCtx.taskRefs.map(r=>r.tag).join(' ')} 继续推进`;
    if(parsedCtx.folders.length)return `目录：${parsedCtx.folders.map(f=>f.label).join('、')}`;
    return parsedCtx.browsers[0].title||parsedCtx.browsers[0].url;
  }
  if(parsedAnn.payload){
    if(parsedAnn.cleanText)return parsedAnn.cleanText;
    const cnt=parsedAnn.payload.items?.length||1;
    const first=parsedAnn.payload.items?.[0];
    return `${cnt} 条页面批注${first?.text?` · ${first.text.slice(0,28)}`:''}`;
  }
  return base;
}
function renderCfQuoteRefs(quotes){
  const list=Array.isArray(quotes)?quotes.filter(q=>q&&Number(q.round||0)>=1):[];
  if(!list.length)return '';
  return `<div class="cf-user-quotes">${list.map(q=>{
    const rno=Number(q.round||1);
    const anchor=String(q.anchor||`ses-r-${rno}`);
    const preview=String(q.excerpt||q.title||'').replace(/\s+/g,' ').trim();
    const tip=preview?`点击跳转回第 ${rno} 轮：${preview.slice(0,220)}`:`点击跳转回第 ${rno} 轮`;
    return `<button type="button" class="cf-quote-ref" data-turn-jump="${esc(anchor)}" title="${esc(tip)}">`+
      `<span class="cf-quote-ref-ico" aria-hidden="true">${ICONS.quoteReply}</span>`+
      `<span class="cf-quote-ref-tag">第 ${rno} 轮</span>`+
      (preview?`<span class="cf-quote-ref-txt truncate">${esc(preview.slice(0,90))}</span>`:'')+
    `</button>`;
  }).join('')}</div>`;
}
const AUTO_ATTACHMENT_PLACEHOLDERS=new Set([
  '结合附带文件与图片补充处理',
  '结合附带文件与图片继续处理',
  '结合附带图片补充处理',
  '结合附带图片继续处理',
  '结合附带视频补充处理',
  '结合附带视频继续处理',
  '分析所附文件与图片内容并给出结论',
  '分析所附图片内容并给出结论',
  '分析所附视频内容并给出结论',
  '请分析附带图片',
  '请分析附带视频',
  '请分析附带文件与图片',
  '请分析附带视频与内容',
  '请分析附带内容',
]);
function defaultAttachmentPrompt(atts,kind='analyze'){
  const list=Array.isArray(atts)?atts:[];
  const hasVid=list.some(isVideoAttachment);
  const hasImg=list.some(isImageAttachment);
  const hasFile=list.some(a=>!isVideoAttachment(a)&&!isImageAttachment(a));
  if(kind==='supplement'){
    if(hasVid&&!hasImg&&!hasFile)return '结合附带视频补充处理';
    return '结合附带文件与图片补充处理';
  }
  if(kind==='followup'){
    if(hasVid&&!hasImg&&!hasFile)return '结合附带视频继续处理';
    return '结合附带文件与图片继续处理';
  }
  if(kind==='chat'){
    if(hasVid&&!hasImg&&!hasFile)return '请分析附带视频';
    return '请分析附带文件与图片';
  }
  if(hasVid&&!hasImg&&!hasFile)return '分析所附视频内容并给出结论';
  return '分析所附文件与图片内容并给出结论';
}
function isAutoAttachmentPlaceholder(text,atts){
  const clean=String(text||'').trim();
  if(!clean)return false;
  if(!Array.isArray(atts)||!atts.length)return false;
  return AUTO_ATTACHMENT_PLACEHOLDERS.has(clean);
}
function formatUserTextWithTaskRefs(visibleText,taskRefs){
  const text=String(visibleText||'');
  const fmtSeg=(s,atStart=true)=>(typeof formatKbMentionsHtml==='function'?formatKbMentionsHtml(s,{mode:'pill',atStart}):esc(s));
  const refs=Array.isArray(taskRefs)?taskRefs.filter(r=>r&&r.taskId):[];
  if(!text||!refs.length||!/#task\d+/i.test(text))return fmtSeg(text,true);
  const byTag=new Map();
  refs.forEach((r,idx)=>{
    const tag=String(r.tag||`#task${idx+1}`).trim().toLowerCase();
    if(tag&&!byTag.has(tag))byTag.set(tag,{...r,tag});
  });
  const re=/#task\d+\b/gi;
  let out='',last=0,m;
  while((m=re.exec(text))!==null){
    const rawTok=m[0];
    const hit=byTag.get(rawTok.toLowerCase());
    if(!hit)continue;
    out+=fmtSeg(text.slice(last,m.index),last===0);
    const meta=_resolveLiveTaskRefMeta(hit.taskId,{title:hit.title||''});
    out+=`<button type="button" class="cf-task-ref-inline" data-cmd="opentaskref" data-key="${esc(hit.taskId)}" data-task-ref-id="${esc(hit.taskId)}" data-task-ref-tag="${esc(hit.tag)}" data-task-ref-title="${esc(meta.title)}" data-task-ref-line="${esc(meta.lineName)}" data-task-ref-status="${esc(meta.status)}" data-task-ref-status-label="${esc(meta.statusLabel)}" data-task-ref-summary="${esc(meta.summary)}" aria-label="引用任务 ${esc(hit.tag)}：${esc(meta.title)}">${esc(hit.tag)}</button>`;
    last=m.index+rawTok.length;
  }
  out+=fmtSeg(text.slice(last),last===0);
  return out;
}
function renderCfUserTurn(text,atts,extraHtml='',quotes=[],extraTaskRefIds=[],{foldLongPrompt=false}={}){
  const raw=String(text||'');
  const idx=raw.search(/\n\n---\n(?:延续参考对话|延续参考任务|当前聚焦上下文)：/);
  const trimmed=idx>0?raw.slice(0,idx).trimEnd():raw;
  const parsed=parseUiAnnotationsFromText(trimmed);
  const annHtml=parsed.payload?renderUiAnnotationsCardHtml(parsed.payload):'';
  const afterAnn=parsed.payload?parsed.cleanText:trimmed;
  const ctxParsed=parseComposerCtxFromText(afterAnn);
  const mergedTaskRefs=[...(ctxParsed.taskRefs||[])];
  if(Array.isArray(extraTaskRefIds)&&extraTaskRefIds.length){
    const seenIds=new Set(mergedTaskRefs.map(r=>String(r?.taskId||'').trim()).filter(Boolean));
    for(const rawId of extraTaskRefIds){
      const tid=String(rawId||'').trim();
      if(!tid||seenIds.has(tid))continue;
      seenIds.add(tid);
      mergedTaskRefs.push({tag:`#task${mergedTaskRefs.length+1}`,title:'',taskId:tid});
    }
  }
  const ctxHtml=renderCfContextCardsHtml(ctxParsed.folders,ctxParsed.browsers,mergedTaskRefs);
  const rawVisible=ctxParsed.cleanText;
  const visibleText=isAutoAttachmentPlaceholder(rawVisible,atts)?'':rawVisible;
  const bodyHtml=visibleText?formatUserTextWithTaskRefs(visibleText,mergedTaskRefs):'';
  let bubbleHtml=bodyHtml?`<div class="cf-user-pill">${bodyHtml}</div>`:'';
  if(foldLongPrompt&&visibleText.length>4000){
    const chars=Array.from(visibleText);
    if(chars.length>4000){
      const preview=esc(chars.slice(0,180).join('').replace(/\s+/g,' ').trimEnd());
      bubbleHtml=`<details class="cf-user-pill session-long-prompt"><summary><span>${preview}… 展开全文</span><span>收起全文</span></summary>${bodyHtml}</details>`;
    }
  }
  return `<div class="cf-user">${renderCfQuoteRefs(quotes)}${renderCfAttachments(atts)}${ctxHtml}${annHtml}${bubbleHtml}${extraHtml}</div>`;
}

const CHAT_IMAGE_EXT_RE=/\.(png|jpe?g|webp|gif|bmp|tiff?|avif|heic|jfif)$/i;
const CHAT_VIDEO_EXT_RE=/\.(mp4|mov|m4v|webm|mkv|avi|ogv)$/i;
const CHAT_FILE_EXT_RE=/\.(pdf|txt|md|markdown|csv|tsv|json|jsonl|ya?ml|xml|toml|ini|conf|log|diff|patch|sql|py|mjs|cjs|jsx?|tsx?|css|scss|html?|sh|bash|zsh|go|rs|java|kt|swift|c|h|cpp|hpp|rb|php|r|ipynb|docx?|xlsx?|pptx?|rtf|zip|tar|gz)$/i;
const CHAT_FILE_ACCEPT='image/png,image/jpeg,image/webp,image/gif,image/avif,image/heic,video/mp4,video/quicktime,video/webm,.mp4,.mov,.m4v,.webm,.mkv,.avi,.ogv,.pdf,.txt,.md,.markdown,.csv,.tsv,.json,.jsonl,.yaml,.yml,.xml,.toml,.ini,.conf,.log,.diff,.patch,.sql,.py,.js,.mjs,.cjs,.ts,.tsx,.jsx,.css,.scss,.html,.htm,.sh,.bash,.zsh,.go,.rs,.java,.kt,.swift,.c,.h,.cpp,.hpp,.rb,.php,.r,.ipynb,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.rtf,.zip,.tar,.gz';
const CHAT_NATIVE_IMAGE_MIMES=new Set(['image/png','image/jpeg','image/webp','image/gif']);
const CHAT_MAX_IMAGE_BYTES=25*1024*1024;
const CHAT_MAX_FILE_BYTES=25*1024*1024;
const CHAT_MAX_VIDEO_BYTES=120*1024*1024;
const CHAT_MAX_ATTACHMENTS=12;

function isLikelyVideoFile(file){
  if(!file)return false;
  const type=String(file.type||'').toLowerCase();
  if(type.startsWith('video/'))return true;
  const name=String(file.name||'');
  return CHAT_VIDEO_EXT_RE.test(name);
}
function isLikelyImageFile(file){
  if(!file)return false;
  if(isLikelyVideoFile(file))return false;
  const type=String(file.type||'').toLowerCase();
  if(type.startsWith('image/'))return true;
  const name=String(file.name||'');
  return CHAT_IMAGE_EXT_RE.test(name);
}
function isSupportedComposerFile(file){
  if(!file)return false;
  if(isLikelyImageFile(file)||isLikelyVideoFile(file))return true;
  const name=String(file.name||'');
  if(CHAT_FILE_EXT_RE.test(name))return true;
  const type=String(file.type||'').toLowerCase();
  return type==='application/pdf'||type==='application/json'||type.startsWith('text/');
}

function hasDirectoryEntryInTransfer(dt){
  const names=[];
  if(!dt)return names;
  for(const item of Array.from(dt.items||[])){
    if(!item||item.kind!=='file')continue;
    try{
      const entry=typeof item.webkitGetAsEntry==='function'?item.webkitGetAsEntry():null;
      if(entry&&entry.isDirectory){
        names.push(String(entry.name||'文件夹'));
      }
    }catch{}
  }
  return names;
}

function _isLikelyLocalPathLine(line){
  const s=String(line||'').trim();
  if(!s||s.length>512)return false;
  if(/^https?:\/\//i.test(s)||s.startsWith('//')||s.startsWith('/*'))return false;
  if(/^file:\/\//i.test(s))return true;
  let unq=s;
  if(s.length>=2&&s[0]===s[s.length-1]&&(s[0]==="'"||s[0]==='"')){
    unq=s.slice(1,-1);
  }
  if(!unq||unq.startsWith('//')||unq.startsWith('/*'))return false;
  if(/^~(?:\/|$)/.test(unq))return true;
  if(/^[A-Za-z]:[\\/]/.test(unq))return true;
  if(unq.startsWith('/')){
    // Reject obvious multi-sentence prose starting with slash commands like "/plan build something".
    if(/\s/.test(unq)&&!(s[0]==="'"||s[0]==='"'||/\\ /.test(s)||/^\/(?:Users|Volumes|Applications|Library|System|private|tmp|var|opt|home|root|mnt|srv|data|workspace)\//i.test(unq))){
      return false;
    }
    return unq.length>=2;
  }
  return false;
}

function extractCandidateLocalPaths(rawText){
  const text=String(rawText||'').trim();
  if(!text||text.length>8192)return [];
  const lines=text.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  if(!lines.length||lines.length>16)return [];
  if(!lines.every(_isLikelyLocalPathLine))return [];
  return lines;
}

const CLIPBOARD_IMAGE_PLACEHOLDER_RE=/^(?:\s*\[(?:图片|照片|截图|动画表情|表情|Image|Photo|Picture|Screenshot)\]\s*)+$/i;
const CLIPBOARD_IMAGE_PLACEHOLDER_TOKEN_RE=/\[(?:图片|照片|截图|动画表情|表情|Image|Photo|Picture|Screenshot)\]/gi;

function isImagePlaceholderClipboardText(rawText){
  const s=String(rawText||'').trim();
  return Boolean(s&&CLIPBOARD_IMAGE_PLACEHOLDER_RE.test(s));
}

function _isSupportedLocalFilePath(filePath){
  const s=String(filePath||'').trim();
  if(!s)return false;
  return CHAT_IMAGE_EXT_RE.test(s)||CHAT_VIDEO_EXT_RE.test(s)||CHAT_FILE_EXT_RE.test(s);
}

function _decodeDataUrlToFile(dataUrl,idx=0){
  const raw=String(dataUrl||'').trim();
  const m=raw.match(/^data:(image\/[a-z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$/i);
  if(!m)return null;
  const mime=String(m[1]||'image/png').toLowerCase();
  const b64=String(m[2]||'').replace(/\s+/g,'');
  if(!b64||b64.length>36000000||typeof atob!=='function'||typeof File!=='function')return null;
  try{
    const bin=atob(b64);
    const bytes=new Uint8Array(bin.length);
    for(let i=0;i<bin.length;i++)bytes[i]=bin.charCodeAt(i);
    const ext=mime==='image/jpeg'?'.jpg':(mime==='image/webp'?'.webp':(mime==='image/gif'?'.gif':'.png'));
    const suffix=idx>0?`-${idx+1}`:'';
    return new File([bytes],`pasted-image${suffix}${ext}`,{type:mime});
  }catch{
    return null;
  }
}

function extractHtmlClipboardImages(rawHtml){
  const html=String(rawHtml||'');
  const out={dataFiles:[],localPaths:[],hasRemoteImg:false};
  if(!html||html.length>40000000||!/<img\b/i.test(html))return out;
  const seenSrc=new Set();
  const imgRe=/<img\b[^>]*\bsrc\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))/gi;
  let m;
  let idx=0;
  while((m=imgRe.exec(html))!==null){
    const rawSrc=String(m[1]||m[2]||m[3]||'').replace(/&amp;/gi,'&').trim();
    if(!rawSrc||seenSrc.has(rawSrc))continue;
    seenSrc.add(rawSrc);
    if(/^data:image\//i.test(rawSrc)){
      const f=_decodeDataUrlToFile(rawSrc,idx++);
      if(f)out.dataFiles.push(f);
    }else if(/^file:\/\//i.test(rawSrc)){
      out.localPaths.push(rawSrc);
    }else if(/^(?:https?|blob|wxfile|lark|feishu|applewebdata):/i.test(rawSrc)){
      out.hasRemoteImg=true;
    }
    if(out.dataFiles.length+out.localPaths.length>=CHAT_MAX_ATTACHMENTS)break;
  }
  return out;
}

function appendUploadedComposerAttachments(uploadedList,scope,meta={}){
  const list=Array.isArray(uploadedList)?uploadedList.filter(a=>a&&typeof a==='object'&&a.id):[];
  if(!list.length)return 0;
  if(typeof meta.onUploadedAttachments==='function'){
    const added=meta.onUploadedAttachments(list);
    if(meta.focusId)document.getElementById(meta.focusId)?.focus({preventScroll:true});
    return Number(added||list.length);
  }
  const scopeKey=meta.scopeKey||meta.taskId||'';
  const bucketKey=resolveComposerBucketKey(scope,scopeKey);
  const bucket=getComposerAttBucket(scope,scopeKey);
  const existing=Array.isArray(bucket.items)?bucket.items:[];
  const slotsLeft=CHAT_MAX_ATTACHMENTS-existing.length;
  if(slotsLeft<=0){
    if(typeof toast==='function')toast(`单条消息最多附带 ${CHAT_MAX_ATTACHMENTS} 个文件/图片`);
    return 0;
  }
  const addedItems=list.slice(0,slotsLeft);
  bucket.items=[...existing,...addedItems];
  const fallbackLine=typeof defaultFallbackLine==='function'?defaultFallbackLine():'personal';
  const targetLine=String(meta.line||'').trim()||fallbackLine;
  if(scope==='agent')bucket.line=targetLine;
  if(scope==='followup'||scope==='supplement')bucket.taskId=meta.taskId||bucket.taskId||'';
  bucket.updatedAt=Date.now();
  persistComposerAttBuckets();
  if(!syncComposerAttStripDom(scope,scopeKey||bucketKey)){
    if(typeof render==='function')render();
  }
  if(meta.focusId&&resolveComposerBucketKey(scope)===bucketKey){
    document.getElementById(meta.focusId)?.focus({preventScroll:true});
  }
  return addedItems.length;
}

function isLikelyFinderFolderClipboard(clipboardData){
  if(!clipboardData)return false;
  if(hasDirectoryEntryInTransfer(clipboardData).length>0)return true;
  const items=Array.from(clipboardData.items||[]);
  const fileItems=items.filter(it=>it&&it.kind==='file');
  for(const it of fileItems){
    const f=it.getAsFile?.();
    if(f&&!f.type&&Number(f.size||0)===0&&String(f.name||'').trim())return true;
  }
  const plain=String(clipboardData.getData?.('text/plain')||'').trim();
  if(!plain||plain.length>1024)return false;
  if(isImagePlaceholderClipboardText(plain))return false;
  const rawFiles=Array.from(clipboardData.files||[]);
  if((fileItems.length>0||rawFiles.length>0)&&!/[\r\n].*[\r\n].*[\r\n]/.test(plain)){
    // macOS Finder Cmd+C on a folder places plain folder name(s) alongside an icon image/png or file entry.
    const lines=plain.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    if(lines.length>=1&&lines.length<=16&&lines.every(ln=>ln.length<=180&&!/[\/\\]/.test(ln))){
      if(lines.every(ln=>_isSupportedLocalFilePath(ln)))return false;
      return true;
    }
  }
  return false;
}

function extractClipboardImageFiles(clipboardData){
  if(!clipboardData)return [];
  const files=[];
  const seen=new Set();
  const pushUnique=f=>{
    if(!f||!isSupportedComposerFile(f))return;
    // Exclude lastModified: Chromium/Electron synthesizes Date.now() per access.
    const key=`${f.name||''}:${f.size||0}:${f.type||''}`;
    if(seen.has(key))return;
    seen.add(key);
    files.push(f);
  };
  for(const item of Array.from(clipboardData.items||[])){
    if(item.kind!=='file')continue;
    try{
      const entry=typeof item.webkitGetAsEntry==='function'?item.webkitGetAsEntry():null;
      if(entry&&entry.isDirectory)continue;
    }catch{}
    const f=item.getAsFile?.();
    if(f&&((item.type&&(item.type.startsWith('image/')||item.type.startsWith('video/')))||isSupportedComposerFile(f)))pushUnique(f);
  }
  if(!files.length){
    for(const f of Array.from(clipboardData.files||[])){
      pushUnique(f);
    }
  }
  if(files.length>1){
    const isGenericShot=f=>!f.name||/^image\.[a-z0-9]+$/i.test(String(f.name).trim());
    const nativeShots=files.filter(f=>isGenericShot(f)&&CHAT_NATIVE_IMAGE_MIMES.has(String(f.type||'').toLowerCase()));
    const hasOnlyGeneric=files.every(isGenericShot);
    if(hasOnlyGeneric&&nativeShots.length){
      return [nativeShots[0]];
    }
  }
  return files;
}

function extractDropImageFiles(dataTransfer){
  if(!dataTransfer)return [];
  const files=[];
  const seen=new Set();
  const pushUnique=f=>{
    if(!f||!isSupportedComposerFile(f))return;
    const key=`${f.name||''}:${f.size||0}:${f.type||''}:${f.lastModified||0}`;
    if(seen.has(key))return;
    seen.add(key);
    files.push(f);
  };
  const items=Array.from(dataTransfer.items||[]);
  if(items.length){
    for(const item of items){
      if(item.kind!=='file')continue;
      try{
        const entry=typeof item.webkitGetAsEntry==='function'?item.webkitGetAsEntry():null;
        if(entry&&entry.isDirectory)continue;
      }catch{}
      const f=item.getAsFile?.();
      if(f)pushUnique(f);
    }
  }
  if(!files.length&&!hasDirectoryEntryInTransfer(dataTransfer).length){
    for(const f of Array.from(dataTransfer.files||[]))pushUnique(f);
  }
  return files;
}

function insertTextAtInputCursor(el,text){
  if(!el||!text||typeof el.value!=='string')return;
  const val=el.value;
  const start=typeof el.selectionStart==='number'?el.selectionStart:val.length;
  const end=typeof el.selectionEnd==='number'?el.selectionEnd:val.length;
  el.value=val.slice(0,start)+text+val.slice(end);
  const pos=start+text.length;
  try{el.setSelectionRange(pos,pos);}catch{}
  el.dispatchEvent(new Event('input',{bubbles:true}));
}

function attachFolderItemsToComposer(scope,dirItems,opts={}){
  const list=Array.isArray(dirItems)?dirItems.filter(it=>it&&it.path):[];
  if(!list.length)return 0;
  let addedCount=0;
  const labels=[];
  const sk=opts.scopeKey||opts.taskId||'';
  for(const it of list){
    const clean=String(it.path||'').trim();
    if(!clean)continue;
    const parts=clean.replace(/[\\/]+$/,'').split(/[\\/]/).filter(Boolean);
    const label=String(it.name||parts[parts.length-1]||clean).trim();
    const added=addComposerCtxItem(scope,{kind:'folder',label,path:clean},sk);
    if(added){
      addedCount++;
      labels.push(label);
    }
  }
  if(!syncComposerAttStripDom(scope,sk)){
    if(typeof render==='function')render();
  }
  if(opts.focusId){
    document.getElementById(opts.focusId)?.focus({preventScroll:true});
  }
  if(typeof toast==='function'){
    if(addedCount>1)toast(`已添加 ${addedCount} 个文件夹`);
    else if(addedCount===1)toast(`已添加文件夹：${labels[0]}`);
    else if(list.length)toast(`文件夹已在上下文中：${list[0].name||list[0].path}`);
  }
  return addedCount;
}

function _filterOutFinderIconFiles(files,dirItems){
  if(!Array.isArray(files)||!files.length)return [];
  if(!Array.isArray(dirItems)||!dirItems.length)return files;
  const dirNames=new Set(dirItems.map(d=>String(d.name||'').toLowerCase()).filter(Boolean));
  return files.filter(f=>{
    const mime=String(f.type||'').toLowerCase();
    const nm=String(f.name||'').trim().toLowerCase();
    if(mime.startsWith('image/')){
      if(!nm||/^image\.[a-z0-9]+$/.test(nm))return false;
      const stem=nm.replace(/\.[a-z0-9]+$/,'');
      if(dirNames.has(stem))return false;
    }
    return true;
  });
}

function _matchKnownLineFolderByName(folderName){
  const want=String(folderName||'').trim().toLowerCase();
  if(!want||typeof data==='undefined'||!Array.isArray(data?.lines))return '';
  const hits=[];
  for(const l of data.lines){
    const rp=String(l?.context?.root_path||l?.context?.managed_root_path||'').trim();
    if(!rp)continue;
    const parts=rp.replace(/[\\/]+$/,'').split(/[\\/]/).filter(Boolean);
    const base=String(parts[parts.length-1]||'').toLowerCase();
    if(base===want&&!hits.includes(rp))hits.push(rp);
  }
  return hits.length===1?hits[0]:'';
}

function handleComposerPasteEvent(ev,meta){
  if(!ev||!meta||!ev.clipboardData)return false;
  const dt=ev.clipboardData;
  const scope=meta.scope||'agent';
  const uploadFn=typeof meta.uploadFilesFn==='function'?meta.uploadFilesFn:null;
  const inputEl=(meta.targetEl&&typeof meta.targetEl.value==='string')?meta.targetEl:(meta.focusId?document.getElementById(meta.focusId):null);
  const plain=String(dt.getData?.('text/plain')||'');
  const html=String(dt.getData?.('text/html')||'');
  const plainTrim=plain.trim();
  const isImgPlaceholder=isImagePlaceholderClipboardText(plainTrim);
  const hasImgPlaceholderToken=Boolean(plainTrim&&(isImgPlaceholder||new RegExp(CLIPBOARD_IMAGE_PLACEHOLDER_TOKEN_RE.source,'i').test(plainTrim)));
  const htmlImgs=extractHtmlClipboardImages(html);
  let uploadFiles=extractClipboardImageFiles(dt);
  if(!uploadFiles.length&&htmlImgs.dataFiles.length){
    uploadFiles=htmlImgs.dataFiles;
  }
  const dirNames=hasDirectoryEntryInTransfer(dt);
  const candidates=extractCandidateLocalPaths(plain);
  const fallbackLine=typeof defaultFallbackLine==='function'?defaultFallbackLine():'personal';
  const targetLine=String(meta.line||'').trim()||fallbackLine;

  const insertCleanedPlain=()=>{
    if(!inputEl||!plain)return;
    const cleaned=plain.replace(CLIPBOARD_IMAGE_PLACEHOLDER_TOKEN_RE,'').trim();
    if(cleaned)insertTextAtInputCursor(inputEl,cleaned);
  };
  const fallbackNoMedia=({remoteHtmlOnly=false}={})=>{
    if(isImgPlaceholder&&remoteHtmlOnly){
      if(typeof toast==='function'){
        toast('剪贴板仅包含来源应用的占位文本或受限网络图，请在原应用右键「复制图片」或截图后再粘贴');
      }
      return;
    }
    if(plain&&inputEl)insertTextAtInputCursor(inputEl,plain);
  };
  const relayLocalAttachmentsToActivePeer=async atts=>{
    if(!(typeof activePeerId!=='undefined'&&activePeerId)||!Array.isArray(atts)||!atts.length)return atts;
    const out=[];
    for(const a of atts){
      try{
        const resp=await fetch(a.url,{credentials:'same-origin'});
        if(!resp.ok)continue;
        const blob=await resp.blob();
        const f=new File([blob],a.filename||'paste.png',{type:a.mime||blob.type||'application/octet-stream'});
        const kind=isVideoAttachment(a)?'video':(isImageAttachment(a)?'image':'file');
        const up=await uploadOfficeBinaryFile(f,targetLine,kind);
        const remoteAtt=up?.attachment||(Array.isArray(up?.attachments)?up.attachments[0]:null);
        if(remoteAtt)out.push(remoteAtt);
      }catch{}
    }
    return out;
  };
  const importViaClipboardMedia=(fallbackOpts={})=>{
    if(typeof api!=='function'){
      fallbackNoMedia(fallbackOpts);
      return;
    }
    const localStageLine=(typeof activePeerId!=='undefined'&&activePeerId)?'personal':targetLine;
    api('/api/composer/clipboard-media',{line:localStageLine},{localHost:true}).then(async res=>{
      let atts=(res&&res.ok&&Array.isArray(res.attachments))?res.attachments:[];
      if(atts.length){
        atts=await relayLocalAttachmentsToActivePeer(atts);
        if(atts.length){
          appendUploadedComposerAttachments(atts,scope,{...meta,line:targetLine});
          if(plainTrim&&!isImgPlaceholder)insertCleanedPlain();
          return;
        }
      }
      fallbackNoMedia(fallbackOpts);
    }).catch(()=>{
      fallbackNoMedia(fallbackOpts);
    });
  };
  const importViaLocalPaths=(paths,fallbackOpts={})=>{
    if(!paths.length||typeof api!=='function'){
      importViaClipboardMedia(fallbackOpts);
      return;
    }
    const localStageLine=(typeof activePeerId!=='undefined'&&activePeerId)?'personal':targetLine;
    api('/api/composer/import-local-files',{line:localStageLine,paths},{localHost:true}).then(async res=>{
      let atts=(res&&res.ok&&Array.isArray(res.attachments))?res.attachments:[];
      if(atts.length){
        atts=await relayLocalAttachmentsToActivePeer(atts);
        if(atts.length){
          appendUploadedComposerAttachments(atts,scope,{...meta,line:targetLine});
          if(plainTrim&&!isImgPlaceholder)insertCleanedPlain();
          return;
        }
      }
      importViaClipboardMedia(fallbackOpts);
    }).catch(()=>{
      importViaClipboardMedia(fallbackOpts);
    });
  };

  // 1. Electron / native synchronous OS clipboard file/folder check (zero latency, catches Finder Cmd+C folders & WeChat/Feishu file-URL images)
  const syncClip=typeof window!=='undefined'&&typeof window.apliotNative?.getClipboardPathsSync==='function'
    ?window.apliotNative.getClipboardPathsSync()
    :null;
  if(syncClip&&syncClip.ok&&Array.isArray(syncClip.items)&&syncClip.items.length){
    const dirs=syncClip.items.filter(it=>it&&it.exists&&it.is_dir);
    if(dirs.length){
      ev.preventDefault();
      attachFolderItemsToComposer(scope,dirs,meta);
      const realFiles=_filterOutFinderIconFiles(uploadFiles,dirs);
      if(realFiles.length&&uploadFn)uploadFn(realFiles);
      return true;
    }
    if(!uploadFiles.length){
      let localFiles=syncClip.items.filter(it=>it&&it.exists&&!it.is_dir&&it.path&&_isSupportedLocalFilePath(it.path));
      if(!localFiles.length&&(isImgPlaceholder||hasImgPlaceholderToken||!plainTrim)){
        localFiles=syncClip.items.filter(it=>it&&it.exists&&!it.is_dir&&it.path);
      }
      if(localFiles.length){
        ev.preventDefault();
        importViaLocalPaths(localFiles.map(x=>x.path),{remoteHtmlOnly:htmlImgs.hasRemoteImg});
        return true;
      }
    }
  }

  // 2. Electron / native synchronous local path text check (e.g. Finder Cmd+Option+C Copy as Pathname)
  if(candidates.length&&!uploadFiles.length&&typeof window!=='undefined'&&typeof window.apliotNative?.inspectPathsSync==='function'){
    const syncInsp=window.apliotNative.inspectPathsSync(candidates);
    const items=(syncInsp&&syncInsp.ok&&Array.isArray(syncInsp.items))?syncInsp.items:[];
    const dirs=items.filter(it=>it&&it.exists&&it.is_dir);
    if(dirs.length){
      ev.preventDefault();
      attachFolderItemsToComposer(scope,dirs,meta);
      const dirRaws=new Set(dirs.map(d=>String(d.raw||'').trim()));
      const leftover=candidates.filter(c=>!dirRaws.has(c.trim()));
      if(leftover.length&&inputEl)insertTextAtInputCursor(inputEl,leftover.join('\n'));
      return true;
    }
  }

  // 3. Local Web / WKWebView Finder Cmd+C folder paste (skip when Electron syncClip already confirmed zero dirs)
  if(!(syncClip&&syncClip.ok)&&(dirNames.length>0||isLikelyFinderFolderClipboard(dt))){
    ev.preventDefault();
    const fetchClip=async()=>{
      if(typeof window!=='undefined'&&window.apliotNative?.capabilities?.clipboardPaths&&typeof window.apliotNative?.readClipboardPaths==='function'){
        try{return await window.apliotNative.readClipboardPaths();}catch{}
      }
      if(typeof api==='function'){
        try{return await api('/api/composer/clipboard-paths',{});}catch{}
      }
      return {ok:false,items:[]};
    };
    fetchClip().then(res=>{
      const dirs=(res&&res.ok&&Array.isArray(res.items))?res.items.filter(it=>it&&it.exists&&it.is_dir):[];
      if(dirs.length){
        attachFolderItemsToComposer(scope,dirs,meta);
        const realFiles=_filterOutFinderIconFiles(uploadFiles,dirs);
        if(realFiles.length&&uploadFn)uploadFn(realFiles);
        return;
      }
      if(dirNames.length){
        const matched=dirNames.map(n=>({name:n,path:_matchKnownLineFolderByName(n)})).filter(x=>x.path);
        if(matched.length){
          attachFolderItemsToComposer(scope,matched,meta);
          return;
        }
        if(typeof toast==='function'){
          toast(`检测到文件夹「${dirNames[0]}」，当前浏览器无法读取本机路径，请用 ⌘⌥C 复制路径粘贴或在桌面端粘贴`);
        }
        if(typeof _openWebFolderContextModal==='function')_openWebFolderContextModal(scope);
        return;
      }
      if(uploadFiles.length&&uploadFn){
        uploadFn(uploadFiles);
        return;
      }
      const localFiles=(res&&res.ok&&Array.isArray(res.items))
        ?res.items.filter(it=>it&&it.exists&&!it.is_dir&&it.path&&_isSupportedLocalFilePath(it.path))
        :[];
      if(localFiles.length){
        importViaLocalPaths(localFiles.map(x=>x.path),{remoteHtmlOnly:htmlImgs.hasRemoteImg});
        return;
      }
      if(isImgPlaceholder){
        importViaClipboardMedia({remoteHtmlOnly:htmlImgs.hasRemoteImg});
        return;
      }
      if(plain&&inputEl){
        insertTextAtInputCursor(inputEl,plain);
      }
    }).catch(()=>{
      if(uploadFiles.length&&uploadFn)uploadFn(uploadFiles);
      else if(plain&&inputEl&&!isImgPlaceholder)insertTextAtInputCursor(inputEl,plain);
    });
    return true;
  }

  // 4. Local Web / WKWebView pasted local folder path text (e.g. /Users/.../gpt-sample or ~/gpt-sample)
  if(candidates.length&&!uploadFiles.length&&typeof api==='function'){
    ev.preventDefault();
    api('/api/composer/inspect-paths',{paths:candidates}).then(res=>{
      const items=(res&&res.ok&&Array.isArray(res.items))?res.items:[];
      const dirs=items.filter(it=>it&&it.exists&&it.is_dir);
      if(dirs.length){
        attachFolderItemsToComposer(scope,dirs,meta);
        const dirRaws=new Set(dirs.map(d=>String(d.raw||'').trim()));
        const leftover=candidates.filter(c=>!dirRaws.has(c.trim()));
        if(leftover.length&&inputEl)insertTextAtInputCursor(inputEl,leftover.join('\n'));
      }else if(inputEl){
        insertTextAtInputCursor(inputEl,plain);
      }
    }).catch(()=>{
      if(inputEl)insertTextAtInputCursor(inputEl,plain);
    });
    return true;
  }

  // 5. Regular pasted images, HTML data:image/*, or supported files
  if(uploadFiles.length&&uploadFn){
    ev.preventDefault();
    uploadFn(uploadFiles);
    if(htmlImgs.dataFiles.length&&plainTrim&&!isImgPlaceholder){
      insertCleanedPlain();
    }
    return true;
  }

  // 6. HTML file:// image URLs (WeChat/Feishu rich copy) or [图片] placeholder / empty-text native OS clipboard image fallback
  if(htmlImgs.localPaths.length&&typeof api==='function'){
    ev.preventDefault();
    importViaLocalPaths(htmlImgs.localPaths,{remoteHtmlOnly:htmlImgs.hasRemoteImg});
    return true;
  }
  if((isImgPlaceholder||hasImgPlaceholderToken||(!plainTrim&&!html.trim()))&&typeof api==='function'){
    ev.preventDefault();
    importViaClipboardMedia({remoteHtmlOnly:htmlImgs.hasRemoteImg});
    return true;
  }
  return false;
}

function handleComposerDropEvent(ev,meta){
  if(!ev||!meta||!ev.dataTransfer)return false;
  const dt=ev.dataTransfer;
  const scope=meta.scope||'agent';
  const uploadFn=typeof meta.uploadFilesFn==='function'?meta.uploadFilesFn:null;
  const dirNames=hasDirectoryEntryInTransfer(dt);
  const rawFiles=Array.from(dt.files||[]);
  const uploadFiles=extractDropImageFiles(dt);

  const nativePaths=[];
  if(typeof window!=='undefined'&&typeof window.apliotNative?.getPathForFile==='function'){
    for(const f of rawFiles){
      const p=window.apliotNative.getPathForFile(f);
      if(p&&!nativePaths.includes(p))nativePaths.push(p);
    }
  }
  const uriList=String(dt.getData?.('text/uri-list')||'');
  for(const ln of uriList.split(/\r?\n/)){
    const s=ln.trim();
    if(s.toLowerCase().startsWith('file://')&&!nativePaths.includes(s))nativePaths.push(s);
  }
  const plainPaths=extractCandidateLocalPaths(String(dt.getData?.('text/plain')||''));
  for(const p of plainPaths){
    if(!nativePaths.includes(p))nativePaths.push(p);
  }

  if(nativePaths.length){
    ev.preventDefault();
    const handleResolved=items=>{
      const dirs=(items||[]).filter(it=>it&&it.exists&&it.is_dir);
      if(dirs.length)attachFolderItemsToComposer(scope,dirs,meta);
      const dirPaths=new Set(dirs.map(d=>d.path));
      const nonDirFiles=uploadFiles.filter(f=>{
        const fp=typeof window!=='undefined'&&typeof window.apliotNative?.getPathForFile==='function'?window.apliotNative.getPathForFile(f):'';
        return !fp||!dirPaths.has(fp);
      });
      if(nonDirFiles.length&&uploadFn)uploadFn(nonDirFiles);
    };
    const syncRes=(typeof window!=='undefined'&&typeof window.apliotNative?.inspectPathsSync==='function')
      ?window.apliotNative.inspectPathsSync(nativePaths)
      :null;
    if(syncRes&&syncRes.ok){
      handleResolved(syncRes.items);
    }else if(typeof api==='function'){
      api('/api/composer/inspect-paths',{paths:nativePaths}).then(res=>{
        handleResolved(res?.ok?res.items:[]);
      }).catch(()=>{
        if(uploadFiles.length&&uploadFn)uploadFn(uploadFiles);
      });
    }else if(uploadFiles.length&&uploadFn){
      uploadFn(uploadFiles);
    }
    return true;
  }

  if(dirNames.length){
    ev.preventDefault();
    const matched=dirNames.map(n=>({name:n,path:_matchKnownLineFolderByName(n)})).filter(x=>x.path);
    if(matched.length){
      attachFolderItemsToComposer(scope,matched,meta);
    }else{
      if(typeof toast==='function'){
        toast(`浏览器未暴露「${dirNames[0]}」完整路径，请粘贴路径或在 Veeco 桌面端直接拖入`);
      }
      if(typeof _openWebFolderContextModal==='function')_openWebFolderContextModal(scope);
    }
    if(uploadFiles.length&&uploadFn)uploadFn(uploadFiles);
    return true;
  }

  if(uploadFiles.length&&uploadFn){
    ev.preventDefault();
    uploadFn(uploadFiles);
    return true;
  }
  return false;
}

function readBlobAsDataUrl(blob){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result||''));
    reader.onerror=()=>reject(new Error('读取图片失败'));
    reader.readAsDataURL(blob);
  });
}

function normalizeImageFilename(rawName,ext){
  const base=String(rawName||'').trim().replace(/^.*[/\\]/,'');
  if(!base)return `pasted-image${ext}`;
  if(CHAT_IMAGE_EXT_RE.test(base))return base.replace(CHAT_IMAGE_EXT_RE,ext);
  return `${base}${ext}`;
}

async function prepareImageUploadPayload(file){
  if(!file)throw new Error('无效图片文件');
  const mime=String(file.type||'').toLowerCase();
  const isNative=CHAT_NATIVE_IMAGE_MIMES.has(mime);
  if(isNative&&file.size>0&&file.size<=CHAT_MAX_IMAGE_BYTES){
    const ext=mime==='image/jpeg'?'.jpg':(mime==='image/webp'?'.webp':(mime==='image/gif'?'.gif':'.png'));
    return {
      filename:file.name&&file.name.trim()?file.name.trim():`pasted-image${ext}`,
      dataUrl:await readBlobAsDataUrl(file),
    };
  }
  const canCanvas=typeof createImageBitmap==='function'&&typeof document!=='undefined';
  if(canCanvas&&mime!=='image/gif'){
    let bmp=null;
    try{
      bmp=await createImageBitmap(file);
      const maxDim=file.size>CHAT_MAX_IMAGE_BYTES?2560:4096;
      const scale=Math.min(1,maxDim/Math.max(bmp.width||1,bmp.height||1));
      const w=Math.max(1,Math.round((bmp.width||1)*scale));
      const h=Math.max(1,Math.round((bmp.height||1)*scale));
      const canvas=document.createElement('canvas');
      canvas.width=w;
      canvas.height=h;
      const ctx=canvas.getContext('2d');
      if(ctx){
        ctx.drawImage(bmp,0,0,w,h);
        const toBlobAsync=(type,q)=>new Promise(res=>canvas.toBlob(b=>res(b),type,q));
        let outBlob=await toBlobAsync('image/png');
        let outExt='.png';
        if(!outBlob||outBlob.size>CHAT_MAX_IMAGE_BYTES){
          outBlob=await toBlobAsync('image/jpeg',0.88);
          outExt='.jpg';
        }
        if(outBlob&&outBlob.size>CHAT_MAX_IMAGE_BYTES){
          outBlob=await toBlobAsync('image/jpeg',0.74);
          outExt='.jpg';
        }
        if(outBlob&&outBlob.size>0&&outBlob.size<=CHAT_MAX_IMAGE_BYTES){
          return {
            filename:normalizeImageFilename(file.name,outExt),
            dataUrl:await readBlobAsDataUrl(outBlob),
          };
        }
      }
    }catch(_){
      // Fall through to raw bytes if file is already under size limit and backend magic bytes recognize it.
    }finally{
      if(bmp&&typeof bmp.close==='function')bmp.close();
    }
  }
  if(file.size>CHAT_MAX_IMAGE_BYTES){
    throw new Error(`${file.name||viewUiText('图片')} 超过 25MB 限制，已跳过`);
  }
  return {
    filename:file.name&&file.name.trim()?file.name.trim():'pasted-image.png',
    dataUrl:await readBlobAsDataUrl(file),
  };
}

const _COMPOSER_ATTS_STORAGE_KEY='veeco_composer_atts.v1';
const _COMPOSER_CTX_STORAGE_KEY='veeco_composer_ctx.v1';
const _COMPOSER_STORE_MAX_KEYS=40;

const _composerAttBuckets=new Map();
const _composerCtxBuckets=new Map();
let _composerStoresHydrated=false;

function resolveActiveAgentDraftScope(opts={}){
  const explicit=String(opts.draftScope||opts.scopeKey||'').trim();
  if(explicit&&/^(?:bot|draft|thread):/.test(explicit))return explicit;
  const isBot=(opts.isBot!==undefined)
    ?Boolean(opts.isBot)
    :Boolean(typeof page!=='undefined'&&(page==='bot'||page==='today'));
  if(isBot){
    if(opts.mode==='rules'||(!opts.matterId&&!opts.matter&&typeof botState!=='undefined'&&botState.rightMode==='rules'))return 'bot:rules';
    const hasExplicitMatter=opts.matterId!==undefined||opts.matter!==undefined;
    const inMatterMode=typeof botState!=='undefined'&&(botState.rightMode==='matter'||botState.rightMode==='tracking');
    const mid=String(
      hasExplicitMatter
        ?(opts.matterId||opts.matter?.id||'')
        :(inMatterMode?(botState.activeDetail?.matter?.id||botState.selectedMatterId||''):'')
    ).trim();
    if(mid)return `bot:matter:${mid}`;
    const bid=String(
      opts.botId
      ||(typeof botState!=='undefined'?(botState.activeBotId||''):'')
    ).trim();
    return (bid&&bid!=='master')?`bot:member:${bid}`:'bot:global';
  }
  const th=opts.thread||(typeof activeThread!=='undefined'?activeThread:null);
  const isDraftNew=(opts.isDraft!==undefined)
    ?Boolean(opts.isDraft)
    :Boolean(!th||th.isDraft||!th.id);
  if(!isDraftNew&&th?.id){
    return 'thread:'+String(th.id);
  }
  const rawLine=(opts.line!==undefined&&opts.line!==null)
    ?opts.line
    :(th?.line!==undefined&&th?.line!==null?th.line:(typeof line!=='undefined'?line:''));
  const lineKey=typeof _draftLineKey==='function'
    ?_draftLineKey(rawLine)
    :(String(rawLine||'').trim()||'__global__');
  return 'draft:'+lineKey;
}

function resolveComposerBucketKey(scope,scopeKey=''){
  const cleanScope=String(scope||'agent').trim()||'agent';
  const rawKey=String(scopeKey||'').trim();
  if(cleanScope==='followup'||cleanScope==='supplement'||cleanScope==='briefing'){
    if(rawKey.startsWith('task:'))return rawKey;
    const tid=rawKey
      ||(cleanScope==='briefing'&&typeof officeState!=='undefined'?String(officeState.briefingTaskId||''):'')
      ||(typeof sessionTarget!=='undefined'&&sessionTarget?.kind==='task'?String(sessionTarget.id||''):'')
      ||(typeof document!=='undefined'
        ?(document.getElementById('sessionFollowupForm')?.dataset?.originTask
          ||document.getElementById('officeComposerForm')?.dataset?.taskId
          ||document.getElementById('officeBriefingReplyForm')?.dataset?.taskId
          ||'')
        :'');
    return tid?`task:${typeof taskDraftKey==='function'?taskDraftKey(tid):tid}`:`${cleanScope}:__default__`;
  }
  if(cleanScope==='agent'){
    if(rawKey.startsWith('peer:'))return rawKey;
    const scoped=k=>typeof activePeerId!=='undefined'&&activePeerId?'peer:'+JSON.stringify([activePeerId,k]):k;
    if(rawKey&&/^(?:bot|draft|thread):/.test(rawKey))return scoped(rawKey);
    const domScope=typeof document!=='undefined'
      ?String(document.getElementById('agentInput')?.dataset?.draftScope||'').trim()
      :'';
    if(domScope&&/^(?:bot|draft|thread):/.test(domScope))return scoped(domScope);
    return scoped(resolveActiveAgentDraftScope());
  }
  if(cleanScope==='omni'){
    return rawKey?`omni:${rawKey}`:'omni:__default__';
  }
  return rawKey?`${cleanScope}:${rawKey}`:`${cleanScope}:__default__`;
}

function _hydrateComposerStoresOnce(){
  if(_composerStoresHydrated)return;
  _composerStoresHydrated=true;
  if(typeof localStorage==='undefined')return;
  try{
    const rawAtt=localStorage.getItem(_COMPOSER_ATTS_STORAGE_KEY);
    const parsedAtt=rawAtt?JSON.parse(rawAtt):null;
    if(parsedAtt&&typeof parsedAtt==='object'){
      for(const [k,rec] of Object.entries(parsedAtt)){
        if(!k||!rec||!Array.isArray(rec.items))continue;
        const cleanItems=rec.items.filter(a=>a&&typeof a==='object'&&a.id&&(a.url||a.filename));
        if(!cleanItems.length)continue;
        _composerAttBuckets.set(k,{
          items:cleanItems,
          uploading:false,
          taskId:k.startsWith('task:')?k.slice(5):String(rec.taskId||''),
          line:String(rec.line||''),
          scopeKey:k,
          updatedAt:Number(rec.updatedAt||Date.now()),
        });
      }
    }
  }catch{}
  try{
    const rawCtx=localStorage.getItem(_COMPOSER_CTX_STORAGE_KEY);
    const parsedCtx=rawCtx?JSON.parse(rawCtx):null;
    if(parsedCtx&&typeof parsedCtx==='object'){
      for(const [k,rec] of Object.entries(parsedCtx)){
        if(!k||!rec||!Array.isArray(rec.items))continue;
        const cleanItems=rec.items.filter(it=>it&&typeof it==='object'&&it.kind);
        if(!cleanItems.length)continue;
        _composerCtxBuckets.set(k,{
          items:cleanItems,
          scopeKey:k,
          updatedAt:Number(rec.updatedAt||Date.now()),
        });
      }
    }
  }catch{}
}

function persistComposerAttBuckets(){
  if(typeof localStorage==='undefined')return;
  const entries=[];
  for(const [k,b] of _composerAttBuckets.entries()){
    const items=Array.isArray(b?.items)?b.items.filter(a=>a&&typeof a==='object'&&a.id&&(a.url||a.filename)):[];
    if(!items.length)continue;
    entries.push([k,{items,taskId:b.taskId||'',line:b.line||'',updatedAt:Number(b.updatedAt||Date.now())}]);
  }
  entries.sort((a,b)=>(b[1].updatedAt||0)-(a[1].updatedAt||0));
  const out={};
  for(const [k,v] of entries.slice(0,_COMPOSER_STORE_MAX_KEYS))out[k]=v;
  try{
    if(Object.keys(out).length)localStorage.setItem(_COMPOSER_ATTS_STORAGE_KEY,JSON.stringify(out));
    else localStorage.removeItem(_COMPOSER_ATTS_STORAGE_KEY);
  }catch{}
}

function persistComposerCtxBuckets(){
  if(typeof localStorage==='undefined')return;
  const entries=[];
  for(const [k,b] of _composerCtxBuckets.entries()){
    const items=Array.isArray(b?.items)?b.items.filter(it=>it&&typeof it==='object'&&it.kind):[];
    if(!items.length)continue;
    entries.push([k,{items,updatedAt:Number(b.updatedAt||Date.now())}]);
  }
  entries.sort((a,b)=>(b[1].updatedAt||0)-(a[1].updatedAt||0));
  const out={};
  for(const [k,v] of entries.slice(0,_COMPOSER_STORE_MAX_KEYS))out[k]=v;
  try{
    if(Object.keys(out).length)localStorage.setItem(_COMPOSER_CTX_STORAGE_KEY,JSON.stringify(out));
    else localStorage.removeItem(_COMPOSER_CTX_STORAGE_KEY);
  }catch{}
}

const chatComposerAtts={
  get agent(){return getComposerAttBucket('agent');},
  get followup(){return getComposerAttBucket('followup');},
  get supplement(){return getComposerAttBucket('supplement');},
  get briefing(){return getComposerAttBucket('briefing');},
};

const chatComposerCtx={
  get agent(){return getComposerCtxBucket('agent');},
  get followup(){return getComposerCtxBucket('followup');},
  get supplement(){return getComposerCtxBucket('supplement');},
  get omni(){return getComposerCtxBucket('omni');},
  get briefing(){return getComposerCtxBucket('briefing');},
};

function getComposerCtxBucket(scope,scopeKey=''){
  _hydrateComposerStoresOnce();
  const key=resolveComposerBucketKey(scope,scopeKey);
  let b=_composerCtxBuckets.get(key);
  if(!b){
    b={items:[],scopeKey:key,updatedAt:Date.now()};
    _composerCtxBuckets.set(key,b);
  }
  return b;
}

function getComposerCtxItems(scope,scopeKey=''){
  return getComposerCtxBucket(scope,scopeKey).items||[];
}

function _composerCtxDedupKey(item){
  if(!item)return '';
  if(item.kind==='task_ref'){
    const tid=String(item.taskId||item.task_id||'').trim();
    return tid?`task_ref:${tid}`:'';
  }
  if(item.kind==='quote'){
    const r=Number(item.round||0);
    const role=String(item.role||'assistant');
    const ex=String(item.excerpt||'').replace(/\s+/g,' ').trim().slice(0,60);
    return r>=1?`quote:${r}:${role}:${ex}`:'';
  }
  if(item.kind==='ui_annotations'){
    return `ui_annotations:${item.id||Date.now()}`;
  }
  return item.kind==='folder'?`folder:${item.path||''}`:`browser:${item.url||''}`;
}

function _nextComposerTaskRefTag(items){
  const used=new Set();
  for(const it of (items||[])){
    if(!it||it.kind!=='task_ref')continue;
    const m=String(it.tag||'').trim().match(/^#?task(\d+)$/i);
    if(m)used.add(Number(m[1]));
  }
  let n=1;
  while(used.has(n))n++;
  return `#task${n}`;
}

function getComposerTaskRefIds(scope,scopeKey=''){
  const items=getComposerCtxItems(scope,scopeKey);
  return items.filter(x=>x&&x.kind==='task_ref'&&x.taskId).map(x=>String(x.taskId));
}

function addComposerCtxItem(scope,item,scopeKey=''){
  const b=getComposerCtxBucket(scope,scopeKey);
  if(!b||!item)return false;
  const key=_composerCtxDedupKey(item);
  if(!key||key.endsWith(':'))return false;
  if(b.items.some(x=>_composerCtxDedupKey(x)===key)){
    return false;
  }
  if(item.kind==='quote'){
    const qCount=b.items.filter(x=>x.kind==='quote').length;
    if(qCount>=4)return false;
  }
  if(item.kind==='task_ref'){
    const tCount=b.items.filter(x=>x.kind==='task_ref').length;
    if(tCount>=6)return false;
    const tag=(item.tag&&/^#task\d+$/i.test(String(item.tag).trim()))
      ?String(item.tag).trim().toLowerCase()
      :_nextComposerTaskRefTag(b.items);
    const tid=String(item.taskId||item.task_id||'').trim();
    b.items.push({
      id:item.id||('ctx-'+Date.now()+'-'+Math.random().toString(36).slice(2,6)),
      ...item,
      taskId:tid,
      tag,
      label:String(item.title||item.label||tag).trim(),
    });
    b.updatedAt=Date.now();
    persistComposerCtxBuckets();
    return true;
  }
  b.items.push({id:item.id||('ctx-'+Date.now()+'-'+Math.random().toString(36).slice(2,6)),...item});
  b.updatedAt=Date.now();
  persistComposerCtxBuckets();
  return true;
}

function syncComposerAttStripDom(scope,scopeKey=''){
  if(typeof document==='undefined')return false;
  const formSel=scope==='agent'?'#agentForm':(scope==='followup'?'#sessionFollowupForm':(scope==='supplement'?'#officeComposerForm':''));
  const form=formSel?document.querySelector(formSel):null;
  if(!form)return false;
  const expectedKey=resolveComposerBucketKey(scope,scopeKey);
  const domKey=scope==='agent'
    ?resolveComposerBucketKey('agent',String(form.querySelector('#agentInput')?.dataset?.draftScope||'').trim())
    :resolveComposerBucketKey(scope,scope==='followup'?(form.dataset?.originTask||''):(form.dataset?.taskId||''));
  if(expectedKey&&domKey&&expectedKey!==domKey)return false;
  const opts=scope==='agent'?{scopeKey:expectedKey}:{taskId:expectedKey,scopeKey:expectedKey};
  const html=typeof renderComposerAttStrip==='function'?renderComposerAttStrip(scope,opts):'';
  const existing=form.querySelector(`[data-composer-att-strip="${scope}"]`);
  if(scope==='supplement'){
    const ta=form.querySelector('textarea');
    const hasDraft=Boolean((ta&&ta.value.trim())||html);
    form.classList.toggle('has-draft',hasDraft);
  }
  if(!html){
    if(existing)existing.remove();
    const ta=form.querySelector('textarea');
    if(ta&&typeof syncComposerTextareaHeight==='function')syncComposerTextareaHeight(ta,{keepScrollPinned:false});
    return true;
  }
  const tpl=document.createElement('template');
  tpl.innerHTML=html.trim();
  const nextEl=tpl.content.firstElementChild;
  if(!nextEl)return false;
  if(existing)existing.replaceWith(nextEl);
  else form.insertBefore(nextEl,form.firstChild);
  const ta=form.querySelector('textarea');
  if(ta&&typeof syncComposerTextareaHeight==='function')syncComposerTextareaHeight(ta,{keepScrollPinned:false});
  return true;
}

function moveComposerDraftScope(prevScopeKey,nextScopeKey,nextLine=''){
  _hydrateComposerStoresOnce();
  const fromKey=prevScopeKey&&resolveComposerBucketKey('agent',prevScopeKey);
  const toKey=nextScopeKey&&resolveComposerBucketKey('agent',nextScopeKey);
  if(!fromKey||!toKey||fromKey===toKey)return false;
  let moved=false;
  const fromAtt=_composerAttBuckets.get(fromKey);
  const toAtt=_composerAttBuckets.get(toKey);
  if(fromAtt&&Array.isArray(fromAtt.items)&&fromAtt.items.length&&!(toAtt&&Array.isArray(toAtt.items)&&toAtt.items.length)){
    _composerAttBuckets.set(toKey,{
      ...fromAtt,
      items:[...fromAtt.items],
      line:String(nextLine||fromAtt.line||'').trim(),
      scopeKey:toKey,
      updatedAt:Date.now(),
    });
    _composerAttBuckets.delete(fromKey);
    persistComposerAttBuckets();
    moved=true;
  }
  const fromCtx=_composerCtxBuckets.get(fromKey);
  const toCtx=_composerCtxBuckets.get(toKey);
  if(fromCtx&&Array.isArray(fromCtx.items)&&fromCtx.items.length&&!(toCtx&&Array.isArray(toCtx.items)&&toCtx.items.length)){
    _composerCtxBuckets.set(toKey,{
      items:[...fromCtx.items],
      scopeKey:toKey,
      updatedAt:Date.now(),
    });
    _composerCtxBuckets.delete(fromKey);
    persistComposerCtxBuckets();
    moved=true;
  }
  return moved;
}

function removeComposerCtxItem(scope,cid,scopeKey=''){
  const key=resolveComposerBucketKey(scope,scopeKey);
  const b=_composerCtxBuckets.get(key);
  if(!b)return;
  b.items=(b.items||[]).filter(x=>x.id!==cid);
  b.updatedAt=Date.now();
  if(!b.items.length)_composerCtxBuckets.delete(key);
  persistComposerCtxBuckets();
  if(typeof hideTaskRefHoverCard==='function')hideTaskRefHoverCard(true);
  if(!syncComposerAttStripDom(scope,scopeKey||key))render();
}

function clearComposerCtxItems(scope,scopeKey=''){
  _hydrateComposerStoresOnce();
  const key=resolveComposerBucketKey(scope,scopeKey);
  const b=_composerCtxBuckets.get(key);
  if(b){
    b.items=[];
    _composerCtxBuckets.delete(key);
  }
  persistComposerCtxBuckets();
  if(typeof hideTaskRefHoverCard==='function')hideTaskRefHoverCard(true);
}

function splitComposerQuoteItems(scope,scopeKey=''){
  const items=getComposerCtxItems(scope,scopeKey);
  const quotes=[];
  const others=[];
  for(const it of items){
    if(it&&it.kind==='quote'){
      quotes.push({
        round:Number(it.round||1),
        role:String(it.role||'assistant'),
        title:String(it.title||it.label||'').slice(0,120),
        excerpt:String(it.excerpt||'').slice(0,800),
        anchor:String(it.anchor||`ses-r-${Number(it.round||1)}`),
      });
    }else if(it){
      others.push(it);
    }
  }
  return {quotes,others};
}

function formatComposerCtxBlock(items){
  const list=Array.isArray(items)?items.filter(Boolean):[];
  if(!list.length)return '';
  const uiAnnBlocks=[];
  const lines=list.map(it=>{
    if(it.kind==='ui_annotations'&&it.payload){
      uiAnnBlocks.push(`---\n[veeco-ui-annotations]\n${JSON.stringify(it.payload)}\n[/veeco-ui-annotations]`);
      return '';
    }
    if(it.kind==='task_ref'&&it.taskId){
      const tag=String(it.tag||'#task1').trim();
      const title=String(it.title||it.label||it.taskId).replace(/[\r\n]+/g,' ').trim();
      return `- 引用任务 ${tag}：${title} (task:${it.taskId})`;
    }
    if(it.kind==='folder')return `- 本地目录：${it.path}`;
    if(it.kind==='browser')return `- 浏览器页面：${it.title?`${it.title} (`:''}${it.url}${it.title?')':''}`;
    if(it.kind==='quote'){
      const ex=String(it.excerpt||it.title||it.label||'').replace(/\s+/g,' ').trim();
      return `- 引用第 ${Number(it.round||1)} 轮：${ex}`;
    }
    return `- ${it.label||''}`;
  }).filter(Boolean);
  const parts=[];
  if(lines.length)parts.push(`[附带上下文]\n${lines.join('\n')}`);
  if(uiAnnBlocks.length)parts.push(uiAnnBlocks.join('\n\n'));
  return parts.join('\n\n');
}

function appendComposerCtxToText(rawText,scope,scopeKey='',opts={}){
  const allItems=getComposerCtxItems(scope,scopeKey);
  const items=opts?.excludeQuotes?allItems.filter(x=>x&&x.kind!=='quote'):allItems;
  const block=formatComposerCtxBlock(items);
  const base=String(rawText||'').trim();
  if(!block)return base;
  return base?`${base}\n\n${block}`:block;
}

function renderComposerCtxChipsHtml(scope,scopeKey=''){
  const items=getComposerCtxItems(scope,scopeKey);
  if(!items.length)return '';
  return items.map(it=>{
    if(it.kind==='task_ref'&&it.taskId){
      const tag=String(it.tag||'#task1').trim();
      const meta=_resolveLiveTaskRefMeta(it.taskId,{
        title:it.title||it.label||'',
        line:it.line||'',
        lineName:it.lineName||'',
        status:it.status||'',
        statusLabel:it.statusLabel||'',
        summary:it.summary||'',
        agent:it.agent||'',
        updated:it.updated||0,
      });
      return `<span class="composer-ctx-chip is-task-ref" data-task-ref-id="${esc(it.taskId)}" data-task-ref-tag="${esc(tag)}" data-task-ref-title="${esc(meta.title)}" data-task-ref-line="${esc(meta.lineName)}" data-task-ref-status="${esc(meta.status)}" data-task-ref-status-label="${esc(meta.statusLabel)}" data-task-ref-summary="${esc(meta.summary)}" tabindex="0" aria-label="引用任务 ${esc(tag)}：${esc(meta.title)}">`+
        `<span class="task-ref-dot is-${esc(meta.dotTone)}" aria-hidden="true"></span>`+
        `<span class="composer-ctx-chip-tag is-task-ref-tag">${esc(tag)}</span>`+
        `<button type="button" class="composer-ctx-chip-rm" data-composer-ctx-rm="${esc(scope)}" data-ctx-id="${esc(it.id)}" aria-label="移除引用任务 ${esc(tag)}">×</button>`+
      `</span>`;
    }
    if(it.kind==='quote'){
      const rno=Number(it.round||1);
      const anchor=String(it.anchor||`ses-r-${rno}`);
      const preview=String(it.excerpt||it.title||it.label||'').replace(/\s+/g,' ').trim();
      const tip=`引用第 ${rno} 轮${preview?'：'+preview.slice(0,220):''}（点击跳转定位）`;
      return `<span class="composer-ctx-chip is-quote" title="${esc(tip)}">`+
        `<button type="button" class="composer-ctx-chip-jump" data-turn-jump="${esc(anchor)}">`+
          `<span class="composer-ctx-chip-ico">${ICONS.quoteReply}</span>`+
          `<span class="composer-ctx-chip-tag">第 ${rno} 轮</span>`+
          `<span class="composer-ctx-chip-label truncate">${esc(preview||`第 ${rno} 轮内容`)}</span>`+
        `</button>`+
        `<button type="button" class="composer-ctx-chip-rm" data-composer-ctx-rm="${esc(scope)}" data-ctx-id="${esc(it.id)}" aria-label="移除引用">×</button>`+
      `</span>`;
    }
    if(it.kind==='ui_annotations'){
      const sub=it.host||'页面批注';
      return `<span class="composer-ctx-chip is-ui-ann" title="${esc(it.label||'页面批注')}">
        <span class="composer-ctx-chip-ico">${ICONS.annotate||ICONS.chat}</span>
        <span class="composer-ctx-chip-label truncate">${esc(it.label||'页面批注')}</span>
        <small class="composer-ctx-chip-sub">${esc(sub)}</small>
        <button type="button" class="composer-ctx-chip-rm" data-composer-ctx-rm="${esc(scope)}" data-ctx-id="${esc(it.id)}" aria-label="移除批注">×</button>
      </span>`;
    }
    if(it.kind==='folder'){
      const tip=it.path||it.label||'文件夹';
      return `<div class="composer-folder-card" data-folder-path="${esc(it.path||'')}" title="${esc(tip)}">
        <span class="composer-folder-ico" aria-hidden="true">${ICONS.folder}</span>
        <span class="composer-folder-meta">
          <span class="composer-folder-name truncate">${esc(it.label||tip)}</span>
          <span class="composer-folder-sub">文件夹</span>
        </span>
        <button type="button" class="composer-folder-rm" data-composer-ctx-rm="${esc(scope)}" data-ctx-id="${esc(it.id)}" aria-label="移除文件夹">×</button>
      </div>`;
    }
    const ico=ICONS.globe;
    const tip=it.url||it.label;
    const sub=it.host||'网页';
    return `<span class="composer-ctx-chip is-${esc(it.kind)}" title="${esc(tip)}">
      <span class="composer-ctx-chip-ico">${ico}</span>
      <span class="composer-ctx-chip-label truncate">${esc(it.label||tip)}</span>
      <small class="composer-ctx-chip-sub">${esc(sub)}</small>
      <button type="button" class="composer-ctx-chip-rm" data-composer-ctx-rm="${esc(scope)}" data-ctx-id="${esc(it.id)}" aria-label="移除上下文">×</button>
    </span>`;
  }).join('');
}

(function initTaskRefHoverCard(){
  if(typeof document==='undefined'||window.__veecoTaskRefHoverInit)return;
  window.__veecoTaskRefHoverInit=true;
  const st={
    showTimer:0,
    hideTimer:0,
    triggerEl:null,
    pointerInTrigger:false,
    pointerInCard:false,
  };
  function fmtRelAge(ts){
    const n=Number(ts||0);
    if(!n)return '';
    const diff=Math.max(0,Math.floor(Date.now()/1000)-n);
    if(diff<60)return '刚刚';
    if(diff<3600)return `${Math.floor(diff/60)} 分钟前`;
    if(diff<86400)return `${Math.floor(diff/3600)} 小时前`;
    if(diff<86400*14)return `${Math.floor(diff/86400)} 天前`;
    return typeof time==='function'?time(n):'';
  }
  function clearTimers(){
    if(st.showTimer){clearTimeout(st.showTimer);st.showTimer=0;}
    if(st.hideTimer){clearTimeout(st.hideTimer);st.hideTimer=0;}
  }
  function ensureCardEl(triggerEl){
    let el=document.getElementById('apTaskRefHoverCard');
    const mount=(document.fullscreenElement&&triggerEl&&document.fullscreenElement.contains(triggerEl))
      ?document.fullscreenElement
      :(triggerEl?.closest?.('dialog')||document.querySelector('dialog[open]')||document.body);
    if(!el){
      el=document.createElement('div');
      el.id='apTaskRefHoverCard';
      el.className='ap-task-ref-hover-card';
      el.setAttribute('role','tooltip');
      el.setAttribute('aria-label','引用任务基础信息');
      el.addEventListener('pointerenter',()=>{
        st.pointerInCard=true;
        if(st.hideTimer){clearTimeout(st.hideTimer);st.hideTimer=0;}
      });
      el.addEventListener('pointerleave',e=>{
        st.pointerInCard=false;
        const rel=e.relatedTarget?.closest?.('[data-task-ref-id]');
        if(rel&&rel===st.triggerEl){st.pointerInTrigger=true;return;}
        scheduleHide(180);
      });
      el.addEventListener('click',e=>{
        const btn=e.target?.closest?.('[data-cmd]');
        if(btn)setTimeout(()=>hideCard(true),0);
      });
    }
    if(el.parentNode!==mount)mount.appendChild(el);
    return el;
  }
  function hideCard(force=false){
    if(!force&&(st.pointerInTrigger||st.pointerInCard))return;
    clearTimers();
    st.triggerEl=null;
    st.pointerInTrigger=false;
    st.pointerInCard=false;
    const el=document.getElementById('apTaskRefHoverCard');
    if(el)el.classList.remove('is-open');
  }
  function scheduleHide(delay=180){
    if(st.showTimer){clearTimeout(st.showTimer);st.showTimer=0;}
    if(st.hideTimer)clearTimeout(st.hideTimer);
    st.hideTimer=setTimeout(()=>{
      st.hideTimer=0;
      if(st.pointerInTrigger||st.pointerInCard)return;
      hideCard(true);
    },delay);
  }
  function showCardFor(triggerEl){
    if(!triggerEl||!triggerEl.isConnected)return;
    const tid=String(triggerEl.dataset.taskRefId||'').trim();
    if(!tid)return;
    const tag=String(triggerEl.dataset.taskRefTag||'#task1').trim();
    const meta=_resolveLiveTaskRefMeta(tid,{
      title:triggerEl.dataset.taskRefTitle||'',
      lineName:triggerEl.dataset.taskRefLine||'',
      status:triggerEl.dataset.taskRefStatus||'',
      statusLabel:triggerEl.dataset.taskRefStatusLabel||'',
      summary:triggerEl.dataset.taskRefSummary||'',
    });
    const el=ensureCardEl(triggerEl);
    const isDark=typeof isPickerDarkContext==='function'
      ?isPickerDarkContext(triggerEl)
      :(document.documentElement.dataset.theme==='dark'||document.body.classList.contains('skin-codex'));
    el.className=`ap-task-ref-hover-card ${isDark?'is-dark':'is-light'}`;
    const metaParts=[];
    if(meta.phase)metaParts.push(meta.phase);
    if(meta.agent&&meta.agent!=='auto'){
      const aKey=String(meta.agent).trim().toLowerCase();
      const aMap={codex:'Codex',claude:'Claude Code',antigravity:'Antigravity',gemini:'Gemini',deepseek:'DeepSeek',local:'本地'};
      const aLbl=(typeof data!=='undefined'&&data?.office?.profiles?.[aKey]?.alias)||aMap[aKey]||meta.agent;
      metaParts.push(String(aLbl));
    }
    const age=fmtRelAge(meta.updated);
    if(age)metaParts.push(age);
    el.innerHTML=`<div class="trhc-head">`+
      `<div class="trhc-badges">`+
        `<span class="trhc-tag">${esc(tag)}</span>`+
        `<span class="trhc-status is-${esc(meta.dotTone)}"><span class="task-ref-dot is-${esc(meta.dotTone)}" aria-hidden="true"></span><span>${esc(meta.statusLabel||viewUiText('任务'))}</span></span>`+
        (meta.lineName?`<span class="trhc-line truncate">${esc(meta.lineName)}</span>`:'')+
      `</div>`+
    `</div>`+
    `<div class="trhc-title">${esc(meta.title)}</div>`+
    (metaParts.length?`<div class="trhc-meta">${metaParts.map(p=>`<span>${esc(p)}</span>`).join('<span class="trhc-sep" aria-hidden="true">·</span>')}</div>`:'')+
    (meta.summary?`<div class="trhc-summary">${esc(meta.summary)}</div>`:'')+
    `<div class="trhc-foot">`+
      `<span class="trhc-hint">将结合此任务上下文继续推进</span>`+
      (meta.exists?`<button type="button" class="trhc-open-btn" data-cmd="opentaskref" data-key="${esc(tid)}">查看原任务</button>`:'')+
    `</div>`;
    st.triggerEl=triggerEl;
    const rect=typeof zoomedRect==='function'?zoomedRect(triggerEl):triggerEl.getBoundingClientRect();
    const vp=typeof zoomedViewport==='function'?zoomedViewport():{w:window.innerWidth,h:window.innerHeight};
    const vpW=Number(vp.w||vp.width||window.innerWidth);
    const vpH=Number(vp.h||vp.height||window.innerHeight);
    const cardW=Math.min(320,Math.max(220,vpW-20));
    el.style.width=cardW+'px';
    el.style.left='-9999px';
    el.style.top='-9999px';
    el.classList.add('is-open');
    const cardH=Math.min(320,el.offsetHeight||136);
    const openUp=rect.top>cardH+16;
    const top=openUp?Math.max(10,rect.top-cardH-8):Math.min(vpH-cardH-10,rect.bottom+8);
    const isRightAligned=Boolean(triggerEl.closest?.('.bot-chat-msg.is-user,.cf-user,.msg-user'));
    const preferLeft=isRightAligned?(rect.right-cardW):rect.left;
    const left=Math.max(10,Math.min(vpW-cardW-10,preferLeft));
    el.classList.toggle('is-open-up',openUp);
    el.classList.toggle('is-open-down',!openUp);
    el.style.left=Math.round(left)+'px';
    el.style.top=Math.round(top)+'px';
  }
  window.hideTaskRefHoverCard=hideCard;
  document.addEventListener('pointerover',e=>{
    const chip=e.target?.closest?.('[data-task-ref-id]');
    if(!chip)return;
    if(e.target?.closest?.('.composer-ctx-chip-rm'))return;
    if(st.triggerEl&&!st.triggerEl.isConnected){
      st.triggerEl=null;
      const staleEl=document.getElementById('apTaskRefHoverCard');
      if(staleEl)staleEl.classList.remove('is-open');
    }
    st.pointerInTrigger=true;
    if(st.hideTimer){clearTimeout(st.hideTimer);st.hideTimer=0;}
    if(st.triggerEl===chip&&document.getElementById('apTaskRefHoverCard')?.classList.contains('is-open'))return;
    if(st.showTimer)clearTimeout(st.showTimer);
    st.showTimer=setTimeout(()=>{
      st.showTimer=0;
      if(chip.isConnected)showCardFor(chip);
    },120);
  });
  document.addEventListener('pointerout',e=>{
    const chip=e.target?.closest?.('[data-task-ref-id]');
    if(!chip)return;
    if(e.relatedTarget&&chip.contains(e.relatedTarget))return;
    if(e.relatedTarget?.closest?.('#apTaskRefHoverCard')){st.pointerInTrigger=false;st.pointerInCard=true;return;}
    st.pointerInTrigger=false;
    scheduleHide(180);
  });
  document.addEventListener('focusin',e=>{
    const chip=e.target?.closest?.('[data-task-ref-id]');
    if(!chip||e.target?.closest?.('.composer-ctx-chip-rm'))return;
    showCardFor(chip);
  });
  document.addEventListener('focusout',e=>{
    const chip=e.target?.closest?.('[data-task-ref-id]');
    if(!chip)return;
    if(e.relatedTarget?.closest?.('#apTaskRefHoverCard'))return;
    scheduleHide(120);
  });
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape')hideCard(true);
  });
  document.addEventListener('pointerdown',e=>{
    if(e.target?.closest?.('#apTaskRefHoverCard')||e.target?.closest?.('[data-task-ref-id]'))return;
    hideCard(true);
  },true);
  document.addEventListener('pointermove',e=>{
    if(st.triggerEl&&!st.triggerEl.isConnected&&!st.pointerInCard&&!st.showTimer&&!e.target?.closest?.('[data-task-ref-id]'))hideCard(true);
  },{passive:true});
  document.addEventListener('scroll',()=>{hideCard(true);},true);
})();

function getComposerAttBucket(scope,scopeKey=''){
  _hydrateComposerStoresOnce();
  const key=resolveComposerBucketKey(scope,scopeKey);
  let bucket=_composerAttBuckets.get(key);
  if(!bucket){
    bucket={
      items:[],
      uploading:false,
      taskId:key.startsWith('task:')?key.slice(5):'',
      line:'',
      scopeKey:key,
      updatedAt:Date.now(),
    };
    _composerAttBuckets.set(key,bucket);
  }
  return bucket;
}

function addComposerAttachment(scope,uploaded,scopeKey='',lineId=''){
  if(!uploaded||typeof uploaded!=='object')return false;
  const bucket=getComposerAttBucket(scope,scopeKey);
  bucket.items=bucket.items||[];
  if(uploaded.id&&bucket.items.some(a=>a&&a.id===uploaded.id))return false;
  if(lineId)bucket.line=String(lineId).trim();
  bucket.items.push(uploaded);
  bucket.updatedAt=Date.now();
  persistComposerAttBuckets();
  return true;
}

function clearComposerAttachments(scope,scopeKey=''){
  _hydrateComposerStoresOnce();
  const key=resolveComposerBucketKey(scope,scopeKey);
  const bucket=_composerAttBuckets.get(key);
  if(bucket){
    bucket.items=[];
    bucket.uploading=false;
    _composerAttBuckets.delete(key);
  }
  persistComposerAttBuckets();
}

function removeComposerAttachment(scope,aid,scopeKey=''){
  _hydrateComposerStoresOnce();
  const key=resolveComposerBucketKey(scope,scopeKey);
  const bucket=_composerAttBuckets.get(key);
  if(!bucket)return;
  bucket.items=(bucket.items||[]).filter(a=>a.id!==aid);
  bucket.updatedAt=Date.now();
  if(!bucket.items.length&&!bucket.uploading)_composerAttBuckets.delete(key);
  persistComposerAttBuckets();
  if(!syncComposerAttStripDom(scope,scopeKey||key))render();
}

function renderComposerAttItemHtml(a,rmAttrName,rmAttrVal){
  const aUrl=typeof peerAssetUrl==='function'?peerAssetUrl(a.url):a.url;
  const pUrl=a.poster_url?(typeof peerAssetUrl==='function'?peerAssetUrl(a.poster_url):a.poster_url):'';
  if(isVideoAttachment(a)){
    const dur=formatVideoDuration(a.duration);
    const thumbHtml=pUrl
      ?`<img src="${esc(pUrl)}" alt="${esc(a.filename||'视频')}">`
      :`<span class="att-video-fallback">${ICONS.video}</span>`;
    return `<div class="composer-att-item is-video">
      <button type="button" class="composer-att-preview" data-cmd="vidpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename||'视频')}" data-poster="${esc(pUrl)}" title="点击播放视频：${esc(a.filename||'视频')}">${thumbHtml}<span class="att-video-play" aria-hidden="true">${ICONS.play}</span>${dur?`<span class="att-video-dur">${esc(dur)}</span>`:''}</button>
      <button type="button" class="composer-att-rm" ${rmAttrName}="${esc(rmAttrVal)}" data-att-id="${esc(a.id)}" aria-label="移除视频">×</button>
    </div>`;
  }
  if(isImageAttachment(a)){
    return `<div class="composer-att-item">
      <button type="button" class="composer-att-preview" data-cmd="imgpreview" data-key="${esc(aUrl)}" data-caption="${esc(a.filename||viewUiText('图片'))}" title="${viewUiText('点击查看大图')}"><img src="${esc(aUrl)}" alt="${esc(a.filename||viewUiText('图片'))}"></button>
      <button type="button" class="composer-att-rm" ${rmAttrName}="${esc(rmAttrVal)}" data-att-id="${esc(a.id)}" aria-label="移除附件">×</button>
    </div>`;
  }
  const sz=formatAttSize(a.size);
  return `<span class="composer-ctx-chip is-file" title="${esc(a.filename||viewUiText('文件'))}${sz?` (${sz})`:''}">
    <span class="composer-ctx-chip-ico">${ICONS.fileText}</span>
    <span class="composer-ctx-chip-label truncate">${esc(a.filename||viewUiText('文件'))}</span>
    ${sz?`<small class="composer-ctx-chip-sub">${esc(sz)}</small>`:''}
    <button type="button" class="composer-ctx-chip-rm" ${rmAttrName}="${esc(rmAttrVal)}" data-att-id="${esc(a.id)}" aria-label="移除文件">×</button>
  </span>`;
}

function renderComposerAttStrip(scope,opts={}){
  const rawScopeKey=opts.scopeKey||opts.taskId||'';
  const bucketKey=resolveComposerBucketKey(scope,rawScopeKey);
  const bucket=getComposerAttBucket(scope,rawScopeKey);
  const atts=bucket.items||[];
  const ctxHtml=renderComposerCtxChipsHtml(scope,rawScopeKey);
  if(!atts.length&&!bucket.uploading&&!ctxHtml)return '';
  const imgCount=atts.filter(isImageAttachment).length;
  const vidCount=atts.filter(isVideoAttachment).length;
  let note='';
  if(!bucket.uploading){
    if(vidCount>0&&imgCount>0&&opts.showVisionHint){
      note=`<span class="composer-att-note">已附 ${imgCount} 图 · ${vidCount} 段视频 · 支持关键帧分析</span>`;
    }else if(vidCount>0){
      note=`<span class="composer-att-note">已附 ${vidCount} 段视频 · 支持预览与关键帧分析</span>`;
    }else if(opts.showVisionHint&&imgCount>0){
      note=`<span class="composer-att-note">已附 ${imgCount} 张图 · 自动优先派给 Antigravity 识图</span>`;
    }
  }
  return `<div class="composer-att-strip" data-composer-att-strip="${esc(scope)}" data-composer-scope-key="${esc(bucketKey)}">
    ${atts.map(a=>renderComposerAttItemHtml(a,'data-composer-att-rm',scope)).join('')}
    ${ctxHtml}
    ${bucket.uploading?'<span class="composer-att-loading ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>上传附件中…</span></span>':''}
    ${note}
  </div>`;
}

async function uploadOfficeBinaryFile(file,targetLine,kind='video'){
  const signal=(typeof AbortSignal!=='undefined'&&typeof AbortSignal.timeout==='function')
    ?AbortSignal.timeout(180000)
    :undefined;
  const rawType=String(file?.type||'').trim().toLowerCase();
  const ctype=rawType&&rawType!=='application/json'?rawType:'application/octet-stream';
  const uploadUrl=typeof peerApiPath==='function'?peerApiPath('/api/office/upload'):'/api/office/upload';
  const res=await fetch(uploadUrl,{
    method:'POST',
    headers:{
      'Content-Type':ctype,
      'X-Veeco-Line':String(targetLine||'').trim(),
      'X-Veeco-Filename':encodeURIComponent(file?.name||'video.mp4'),
      'X-Veeco-Kind':String(kind||'video'),
    },
    body:file,
    ...(signal?{signal}:{}),
  });
  const txt=await res.text();
  let result={};
  if(txt){
    try{result=JSON.parse(txt);}
    catch{
      if(!res.ok){const e=new Error(`上传失败 (HTTP ${res.status})`);e.status=res.status;throw e;}
      throw new Error('服务返回了非 JSON 响应');
    }
  }
  if(!res.ok){const e=new Error(result.error||`上传失败 (HTTP ${res.status})`);e.status=res.status;throw e;}
  return result;
}

async function prepareComposerFilePayload(file){
  if(!file)throw new Error('无效文件');
  if(isLikelyVideoFile(file)){
    if(file.size<=0)throw new Error(`${file.name||'视频'} 文件为空`);
    if(file.size>CHAT_MAX_VIDEO_BYTES){
      throw new Error(`${file.name||'视频'} 超过 120MB 限制，已跳过`);
    }
    return {
      filename:file.name&&file.name.trim()?file.name.trim():'video.mp4',
      file,
      kind:'video',
      binary:true,
    };
  }
  if(isLikelyImageFile(file)){
    const img=await prepareImageUploadPayload(file);
    return {...img,kind:'image'};
  }
  if(!isSupportedComposerFile(file)){
    throw new Error(`暂不支持该文件格式：${file.name||'未知文件'}`);
  }
  if(file.size>CHAT_MAX_FILE_BYTES){
    throw new Error(`${file.name||viewUiText('文件')} 超过 10MB 限制，已跳过`);
  }
  return {
    filename:file.name&&file.name.trim()?file.name.trim():'file.txt',
    dataUrl:await readBlobAsDataUrl(file),
    kind:'file',
  };
}

async function uploadComposerImageFiles(fileList,scope,opts={}){
  const files=Array.from(fileList||[]).filter(isSupportedComposerFile);
  if(!files.length){
    if(fileList&&fileList.length)toast('仅支持常见图片、视频（MP4/MOV/WEBM）、PDF、Markdown、表格与代码文件');
    return false;
  }
  const scopeKey=opts.scopeKey||opts.taskId||'';
  const bucketKey=resolveComposerBucketKey(scope,scopeKey);
  const bucket=getComposerAttBucket(scope,scopeKey);
  const slotsLeft=CHAT_MAX_ATTACHMENTS-(bucket.items||[]).length;
  if(slotsLeft<=0){
    toast(`单条消息最多附带 ${CHAT_MAX_ATTACHMENTS} 个文件/图片`);
    return false;
  }
  const fallbackLine=typeof defaultFallbackLine==='function'?defaultFallbackLine():'personal';
  const targetLine=String(opts.line||'').trim()||fallbackLine;
  bucket.uploading=true;
  if(scope==='agent')bucket.line=targetLine;
  if(scope==='followup'||scope==='supplement')bucket.taskId=opts.taskId||bucket.taskId||'';
  render();
  let uploadedCount=0;
  try{
    for(const file of files.slice(0,slotsLeft)){
      let prepared;
      try{
        prepared=await prepareComposerFilePayload(file);
      }catch(err){
        toast(err?.message||'读取文件失败');
        continue;
      }
      const uploaded=prepared.binary
        ?await uploadOfficeBinaryFile(prepared.file,targetLine,prepared.kind)
        :await api('/api/office/upload',{
          line:targetLine,
          filename:prepared.filename,
          data_base64:prepared.dataUrl,
          ...(prepared.kind==='file'?{kind:'file'}:{}),
        });
      bucket.items=bucket.items||[];
      bucket.items.push(uploaded);
      bucket.updatedAt=Date.now();
      persistComposerAttBuckets();
      uploadedCount++;
    }
  }catch(err){
    toast(err?.message||'附件上传失败');
  }finally{
    bucket.uploading=false;
    if(!(bucket.items||[]).length)_composerAttBuckets.delete(bucketKey);
    persistComposerAttBuckets();
    render();
    if(opts.focusId&&resolveComposerBucketKey(scope)===bucketKey){
      document.getElementById(opts.focusId)?.focus({preventScroll:true});
    }
  }
  return uploadedCount>0;
}
const SCHEDULE_PRESETS = [
  {id:'ai-brief',icon:'cpu',title:'AI 工程与工具动态速递',desc:'每周一汇总 AI Agent 编排、开发工具链与模型发布重要更新。',repeat_kind:'weekly',weekday:1,time_of_day:'09:00',instructions:'搜集本周 AI 编码助手、Agent 编排框架与主流大模型的重要更新，按影响范围和可执行建议整理一份简报。'},
  {id:'weekly-issues',icon:'inbox',title:'每周客户反馈与工单汇总',desc:'每周五梳理本周客户反馈、去重同类工单并列出优先处理项。',repeat_kind:'weekly',weekday:5,time_of_day:'17:00',instructions:'汇总本周客户反馈与问题单，按问题类型合并去重，标出重复频次和影响范围，输出待处理优先级清单。'},
  {id:'cert-check',icon:'shield',title:'站点证书与域名巡检',desc:'每天定时检查关键服务 HTTPS 证书有效期与线上可用性。',repeat_kind:'daily',time_of_day:'08:30',instructions:'检查关键站点与 CDN 域名的 HTTPS 证书剩余有效期及健康状态；若发现即将过期或状态异常，明确标出告警原因。'},
  {id:'repo-digest',icon:'code',title:'代码仓每日变更与构建巡检',desc:'工作日早上总结最新提交动态、测试结果与待跟进风险。',repeat_kind:'daily',time_of_day:'09:30',instructions:'检查当前项目目录近 24 小时提交记录、未解决 TODO 与测试状态，生成简洁的工作日晨间研发摘要。'},
  {id:'price-watch',icon:'radar',title:'竞品动态与价格变动跟踪',desc:'每周定期巡检关注产品的版本公告、定价调整与功能更新。',repeat_kind:'weekly',weekday:3,time_of_day:'10:00',instructions:'检查关注竞品的最新更新日志、功能发布与价格变动，与上周记录对比并提炼对我们有价值的参考点。'},
  {id:'weekend-plan',icon:'spark',title:'周末阅读与专题整理',desc:'每周末推送一份深度技术或行业专题阅读提纲与思考问题。',repeat_kind:'weekly',weekday:6,time_of_day:'10:00',instructions:'精选近期值得深入阅读的工程架构或产品设计主题，整理核心脉络、延伸资料和 3 个思考问题。'},
];
function formatScheduleNext(s){
  if(!s)return '';
  if(s.status==='paused')return viewUiText('已暂停');
  if(s.status==='completed')return viewUiText('已完成');
  const ts=Number(s.next_run_at||0);
  if(!ts)return '等待触发';
  const d=new Date(ts*1000);
  const diff=ts-Math.floor(Date.now()/1000);
  const dtStr=d.toLocaleString('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});
  if(diff<=0)return '即将执行';
  return `下次 ${dtStr}`;
}
function schedulesView(){
  const all=scoped(data.schedules||[]);
  const active=all.filter(s=>s.status==='active');
  const paused=all.filter(s=>s.status==='paused');
  const completed=all.filter(s=>s.status==='completed');
  const cur=all.find(s=>s.id===selectedScheduleId)||null;
  const renderListRow=s=>{
    const sel=cur?.id===s.id;
    const srcKind=s.source_kind||(s.session_kind==='workflow'?'workflow':(s.session_kind==='goal'?'goal':(s.session_id?'session':'standalone')));
    const srcLbl=s.source_label||(srcKind==='workflow'?'自定义流程':(srcKind==='goal'?'目标复盘':(srcKind==='session'?'关联会话':'轻定时')));
    const sessTag=s.session_id?(s.session_exists?(s.session_title||srcLbl):'原关联对象已移除'):'';
    return `<button type="button" class="sched-list-item ${sel?'is-active':''}" data-cmd="schedselect" data-key="${esc(s.id)}">
      <div class="sched-list-row-top"><strong class="truncate">${esc(s.title)}</strong>${srcKind!=='standalone'?`<span class="sched-src-tag is-${esc(srcKind)}">${esc(srcLbl)}</span>`:''}${s.status==='paused'?`<span class="sched-state-dot is-paused" title="${viewUiText('已暂停')}"></span>`:(s.status==='completed'?`<span class="sched-state-dot is-done" title="${viewUiText('已完成')}"></span>`:`<span class="sched-state-dot is-active" title="${viewUiText('运行中')}"></span>`)}</div>
      <div class="sched-list-meta truncate">${esc(s.summary||'')} · ${esc(formatScheduleNext(s))}</div>
      ${sessTag?`<div class="sched-list-sess truncate">${ICONS.link}<span>${esc(sessTag)}</span></div>`:''}
    </button>`;
  };
  const renderPresetGrid=()=>`<div class="sched-hero">
    <div class="sched-hero-ico" aria-hidden="true">${ICONS.calendarCheck}</div>
    <h2>${viewUiText('定时任务')}</h2>
    <p class="hint">${viewUiText('统一管理所有按时间自动触发的事项：10 秒建轻定时（随时可升级为自定义流程），同时自动汇总带定时触发的自定义流程与目标复盘。')}</p>
    <div class="sched-preset-grid">
      ${SCHEDULE_PRESETS.map(p=>`<button type="button" class="sched-preset-card" data-cmd="schedpreset" data-key="${esc(p.id)}">
        <span class="sched-preset-ico" aria-hidden="true">${ICONS[p.icon]||ICONS.calendarCheck}</span>
        <div class="sched-preset-body"><strong>${esc(viewUiText(p.title))}</strong><small>${esc(viewUiText(p.desc))}</small></div>
      </button>`).join('')}
    </div>
  </div>`;
  let mainHtml='';
  if(cur){
    const tone=cur.status==='active'?'ok':(cur.status==='paused'?'muted':'ok');
    const stLabel=cur.status==='active'?viewUiText('运行中'):(cur.status==='paused'?viewUiText('已暂停'):viewUiText('已完成'));
    const srcKind=cur.source_kind||(cur.session_kind==='workflow'?'workflow':(cur.session_kind==='goal'?'goal':(cur.session_id?'session':'standalone')));
    const srcLbl=cur.source_label||(srcKind==='workflow'?'自定义流程':(srcKind==='goal'?'目标复盘':(srcKind==='session'?'关联会话':'轻定时')));
    const sessBtn=cur.session_kind&&cur.session_id&&cur.session_exists
      ?(cur.session_kind==='workflow'
        ?`<button type="button" class="sched-session-link" data-cmd="mwopenworkflow" data-key="${esc(cur.session_id)}">${ICONS.branch}<span>关联自定义流程 · ${esc(cur.session_title||cur.session_id)}</span><span class="sched-link-go">打开流程画布 ›</span></button>`
        :(cur.session_kind==='goal'
          ?`<button type="button" class="sched-session-link" data-cmd="page" data-key="projects">${ICONS.target}<span>所属长期目标 · ${esc(cur.session_title||cur.session_id)}</span><span class="sched-link-go">查看目标 ›</span></button>`
          :(cur.session_kind==='task'
            ?`<button type="button" class="sched-session-link" data-cmd="session" data-key="task:${esc(cur.session_id)}">${ICONS.link}<span>关联任务会话 · ${esc(cur.session_title||cur.session_id)}</span><span class="sched-link-go">打开会话 ›</span></button>`
            :`<button type="button" class="sched-session-link" data-cmd="thread" data-key="${esc(cur.session_id)}">${ICONS.link}<span>关联对话 · ${esc(cur.session_title||cur.session_id)}</span><span class="sched-link-go">打开对话 ›</span></button>`)))
      :(cur.session_id?`<div class="sched-session-link is-missing">${ICONS.link}<span>关联对象已删除，后续将作为独立任务执行</span></div>`:'');
    const runs=Array.isArray(cur.recent_runs)?cur.recent_runs:[];
    mainHtml=`<article class="sched-detail">
      <div class="sched-detail-head">
        <div>
          <div class="marks">${org(cur.line)}${pill(stLabel,tone)}<span class="chip">${esc(srcLbl)}</span><span class="chip">${esc(cur.summary||'')}</span>${srcKind==='workflow'?'':`<span class="chip">${esc(agentDisplayLabel(cur.agent||'auto'))}</span><span class="chip">${cur.confirm_mode==='pending'?'先入待确认':'到期自动执行'}</span>`}</div>
          <h2>${esc(cur.title)}</h2>
          <p class="hint">${esc(formatScheduleNext(cur))}${cur.run_count?` · 已触发 ${cur.run_count} 次`:''}${cur.last_run_at?` · 上次 ${time(cur.last_run_at)}`:''}</p>
        </div>
        <div class="actions">
          ${button('立即运行','schedrunnow',cur.id,'primary')}
          ${srcKind==='standalone'?button('升级为自定义流程','schedupgrade',cur.id):''}
          ${srcKind==='workflow'?button('编辑流程','mwopenworkflow',cur.session_id):button(viewUiText('编辑'),'schededit',cur.id)}
          ${cur.status!=='completed'?button(cur.status==='active'?viewUiText('暂停'):viewUiText('恢复'),'schedtoggle',cur.id):''}
          ${button(viewUiText('删除'),'scheddelete',cur.id,'btn-danger-ghost')}
        </div>
      </div>
      ${cur.last_error?`<div class="warn-note">上次调度提示：${esc(cur.last_error)}</div>`:''}
      ${sessBtn}
      <div class="sched-inst-card">
        <div class="sched-inst-label">${srcKind==='workflow'?'触发输入说明':'执行指令'}</div>
        <pre class="sched-inst-body">${esc(cur.instructions)}</pre>
      </div>
      <div class="sched-runs-sec">
        <div class="sched-runs-head"><h3>最近执行记录</h3>${runs.length?`<small class="hint">${viewUiText('最近')} ${runs.length} 次</small>`:''}</div>
        ${runs.length?`<div class="sched-runs-list">${runs.map(r=>{
          const rLbl=r.status==='pending'?'待审核/确认':'已触发';
          const canOpen=Boolean(r.task_id);
          const openBtn=srcKind==='workflow'&&cur.session_id
            ?button('查看流程运行','mwopengate',cur.session_id,'btn-ghost btn-sm')
            :(canOpen?button('查看会话','session','task:'+r.task_id,'btn-ghost btn-sm'):'');
          const taskStatus = ({blocked:'需处理',paused:'已停止',done:'已交付',running:'执行中',queued:'待执行',waiting:'等待'})[r.task_status] || '';
          const stopBtn = r.task_id && ['blocked','waiting','running','queued','remote'].includes(r.task_status)
            ? button('停止此运行（保留产物）','stoptask',r.task_id,'btn-ghost btn-sm') : '';
          return `<div class="sched-run-row">
            <div class="sched-run-info"><strong>${esc(r.task_title||cur.title)}</strong><small>${time(r.started_at)} · ${esc(r.summary||rLbl)}${taskStatus?' · '+esc(taskStatus):''}</small></div>
            ${openBtn}${stopBtn}
          </div>`;
        }).join('')}</div>`:`<p class="hint">尚未触发过。点击右上角「立即运行」可立刻测试一次。</p>`}
      </div>
    </article>`;
  }else{
    mainHtml=renderPresetGrid();
  }
  return topbar(viewUiText('定时任务'),button(viewUiText('＋ 新建定时任务'),'schednew','','primary'))+
    `<div class="sched-shell">
      <aside class="sched-list-pane">
        <div class="sched-list-head">
          <button type="button" class="sched-new-row" data-cmd="schednew">${ICONS.plus}<span>${viewUiText('新建定时任务')}</span></button>
        </div>
        <div class="sched-list-scroll">
          <div class="sched-sec-label">${viewUiText('运行中')} ${active.length?`(${active.length})`:''}</div>
          ${active.length?active.map(renderListRow).join(''):`<div class="sched-empty-note">${viewUiText('暂无运行中的定时任务')}</div>`}
          ${paused.length?`<details class="sched-group" data-disclosure="sched-group-paused" open><summary>${viewUiText('已暂停')} (${paused.length})</summary><div class="sched-group-items">${paused.map(renderListRow).join('')}</div></details>`:''}
          ${completed.length?`<details class="sched-group" data-disclosure="sched-group-completed"><summary>${viewUiText('已完成')} (${completed.length})</summary><div class="sched-group-items">${completed.map(renderListRow).join('')}</div></details>`:''}
        </div>
      </aside>
      <section class="sched-main-pane has-ctx-dock"><div class="sched-main-body">${mainHtml}</div>${typeof renderContextualAgentDock==='function'?renderContextualAgentDock('schedules'):''}</section>
    </div>`;
}
function _stampSessionHistoryHtml(rootEl){
  const hist=rootEl?.querySelector?.('#sessionScroll .session-stream > .turn-history-thread');
  if(!hist)return;
  for(const p of Array.from(hist.children)){
    p._renderedHtml=p.outerHTML;
  }
}
function _patchTurnHistoryThreadInPlace(curHist,nextHist){
  const curPairs=Array.from(curHist.children);
  const nextPairs=Array.from(nextHist.children);
  const shared=Math.min(curPairs.length,nextPairs.length);
  for(let i=0;i<shared;i++){
    const nextHtml=nextPairs[i].outerHTML;
    const curHtml=typeof curPairs[i]._renderedHtml==='string'?curPairs[i]._renderedHtml:curPairs[i].outerHTML;
    if(curHtml!==nextHtml){
      const cloned=nextPairs[i].cloneNode(true);
      cloned._renderedHtml=nextHtml;
      curPairs[i].replaceWith(cloned);
    }
  }
  for(let i=curPairs.length-1;i>=nextPairs.length;i--){
    curPairs[i].remove();
  }
  for(let i=shared;i<nextPairs.length;i++){
    const nextHtml=nextPairs[i].outerHTML;
    const cloned=nextPairs[i].cloneNode(true);
    cloned._renderedHtml=nextHtml;
    curHist.appendChild(cloned);
  }
}
function _patchWorkStreamInPlace(curWork,nextWork){
  if(!curWork||!nextWork)return false;
  if(curWork.outerHTML===nextWork.outerHTML)return true;
  const toneOf=el=>['is-run','is-warn','is-paused','is-ok'].find(c=>el.classList.contains(c))||'';
  if(toneOf(curWork)!==toneOf(nextWork))return false;
  const curDet=curWork.querySelector('.cf-work-details');
  const nextDet=nextWork.querySelector('.cf-work-details');
  if(!curDet||!nextDet||(curDet.dataset.workId||'')!==(nextDet.dataset.workId||''))return false;
  for(const sel of ['.cf-callout-err','.cf-takeover-bar','.cf-work-action-hint','.cf-work-retry','.briefing-draft-preview','.cf-work-err-note','.live-pulse-dot']){
    const a=curWork.querySelector(sel),b=nextWork.querySelector(sel);
    if(Boolean(a)!==Boolean(b))return false;
    if(a&&b&&a.outerHTML!==b.outerHTML)return false;
  }
  const curClock=curDet.querySelector('.cf-work-clock');
  const nextClock=nextDet.querySelector('.cf-work-clock');
  if(Boolean(curClock)!==Boolean(nextClock))return false;
  if(curWork.className!==nextWork.className)curWork.className=nextWork.className;
  if(curDet.className!==nextDet.className)curDet.className=nextDet.className;
  const curTitle=curDet.querySelector('.cf-work-title');
  const nextTitle=nextDet.querySelector('.cf-work-title');
  if(curTitle&&nextTitle){
    if(curTitle.textContent!==nextTitle.textContent)curTitle.textContent=nextTitle.textContent;
    for(const k of ['workAlias','workVerify','workQuick']){
      const nv=nextTitle.dataset?.[k]||'';
      if((curTitle.dataset?.[k]||'')!==nv){
        if(nv)curTitle.dataset[k]=nv;
        else delete curTitle.dataset[k];
      }
    }
  }
  if(curClock&&nextClock){
    if(curClock.className!==nextClock.className)curClock.className=nextClock.className;
    const elapsedChanged=(curClock.dataset.liveElapsed||'')!==(nextClock.dataset.liveElapsed||'');
    const wakeChanged=(curClock.dataset.liveWake||'')!==(nextClock.dataset.liveWake||'');
    for(const k of ['compact','liveElapsed','liveWake']){
      const nv=nextClock.dataset?.[k]||'';
      if((curClock.dataset?.[k]||'')!==nv){
        if(nv)curClock.dataset[k]=nv;
        else delete curClock.dataset[k];
      }
    }
    if(elapsedChanged||wakeChanged||(!nextClock.dataset.liveElapsed&&!nextClock.dataset.liveWake)){
      if(curClock.textContent!==nextClock.textContent)curClock.textContent=nextClock.textContent;
    }
  }
  const curBody=curDet.querySelector('.cf-work-body');
  const nextBody=nextDet.querySelector('.cf-work-body');
  if(curBody&&nextBody){
    const curSteps=curBody.querySelector('.cf-work-steps-host');
    const nextSteps=nextBody.querySelector('.cf-work-steps-host');
    if(curSteps&&nextSteps){
      if(curSteps.dataset.stepsTid!==nextSteps.dataset.stepsTid)curSteps.dataset.stepsTid=nextSteps.dataset.stepsTid||'';
      if(curSteps.innerHTML!==nextSteps.innerHTML)curSteps.innerHTML=nextSteps.innerHTML;
    }else if(Boolean(curSteps)!==Boolean(nextSteps)){
      if(curBody.innerHTML!==nextBody.innerHTML)curBody.innerHTML=nextBody.innerHTML;
    }
  }
  const curLine=curWork.querySelector('.cf-work-live-line');
  const nextLine=nextWork.querySelector('.cf-work-live-line');
  if(curLine&&nextLine){
    if(curLine.className!==nextLine.className)curLine.className=nextLine.className;
    if(curLine.hidden!==nextLine.hidden)curLine.hidden=nextLine.hidden;
    const curTxt=curLine.querySelector('.cf-work-live-text');
    const nextTxt=nextLine.querySelector('.cf-work-live-text');
    if(curTxt&&nextTxt&&curTxt.textContent!==nextTxt.textContent)curTxt.textContent=nextTxt.textContent;
  }else if(!curLine&&nextLine){
    curDet.insertAdjacentElement('afterend',nextLine.cloneNode(true));
  }else if(curLine&&!nextLine){
    curLine.remove();
  }
  return true;
}
function _cfAgentChildKey(el,idx){
  if(!el)return `pos:${idx}`;
  if(el.id==='sessionLiveDraft'||el.id==='officeBriefingLiveDraft')return `live:${el.dataset?.streamTid||''}`;
  if(el.classList.contains('cf-work-stream')){
    const wid=el.querySelector?.('.cf-work-details')?.dataset?.workId||'';
    return `work:${wid}`;
  }
  if(el.classList.contains('ap-todo-card'))return `todo:${el.dataset?.todoTask||el.dataset?.todoDone||''}`;
  if(el.classList.contains('session-stage-drafts'))return `stage-drafts:${el.dataset?.stageDraftTask||''}`;
  if(el.classList.contains('ap-plan-approved-trace')||el.classList.contains('ap-plan-banner')||el.classList.contains('ap-plan-card'))return 'plan';
  if(el.classList.contains('ap-qa-card'))return `qa:${el.dataset?.qaTask||''}`;
  return `pos:${el.tagName}:${idx}`;
}
function _patchLiveAgentContainer(curAgent,nextAgent,liveDraftId){
  if(!curAgent||!nextAgent)return;
  if(curAgent.className!==nextAgent.className)curAgent.className=nextAgent.className;
  const curLive=curAgent.querySelector(`#${CSS.escape(liveDraftId)}`);
  const nextLive=nextAgent.querySelector(`#${CSS.escape(liveDraftId)}`);
  const curChildren=Array.from(curAgent.children);
  const nextChildren=Array.from(nextAgent.children);
  const curMap=new Map();
  const nextKeySet=new Set();
  nextChildren.forEach((el,i)=>nextKeySet.add(_cfAgentChildKey(el,i)));
  curChildren.forEach((el,i)=>{
    const k=_cfAgentChildKey(el,i);
    if(!nextKeySet.has(k)){
      if(el!==curLive)el.remove();
    }else{
      curMap.set(k,el);
    }
  });
  for(let i=0;i<nextChildren.length;i++){
    const nextCh=nextChildren[i];
    const k=_cfAgentChildKey(nextCh,i);
    const curCh=curMap.get(k)||null;
    const ref=curAgent.children[i]||null;
    if(curCh&&curCh===curLive&&nextCh===nextLive){
      const tid=String(curLive.dataset?.streamTid||'');
      if(curLive.className!==nextLive.className)curLive.className=nextLive.className;
      for(const dk of ['flow','liveSince','liveAlias']){
        const nv=nextLive.dataset?.[dk]||'';
        if((curLive.dataset?.[dk]||'')!==nv)curLive.dataset[dk]=nv;
      }
      const st=(typeof liveTaskStreams!=='undefined'&&tid)?liveTaskStreams.get(tid):null;
      const hasStContent=Boolean(st&&(String(st.text||'').trim()||(Array.isArray(st.blocks)&&st.blocks.some(b=>b.type==='tool_group'))));
      if(hasStContent&&typeof patchLiveInterleavedStreamDom==='function'){
        patchLiveInterleavedStreamDom(curLive,tid,curLive.dataset.flow||'quick',st,{
          isLive:true,
          startedAt:Number(curLive.dataset.liveSince||0),
          alias:String(curLive.dataset.liveAlias||''),
        });
      }else if(curLive.innerHTML!==nextLive.innerHTML){
        _patchSidebarElInPlace(curLive,nextLive);
      }
      continue;
    }
    if(curCh){
      let replaced=false;
      if(curCh.classList.contains('cf-work-stream')&&nextCh.classList.contains('cf-work-stream')){
        if(!_patchWorkStreamInPlace(curCh,nextCh)){
          const cloned=nextCh.cloneNode(true);
          curCh.replaceWith(cloned);
          curMap.set(k,cloned);
          replaced=true;
        }
      }else if(curCh.classList.contains('ap-todo-card')&&nextCh.classList.contains('ap-todo-card')){
        const patched=_patchSidebarElInPlace(curCh,nextCh);
        if(patched&&patched!==curCh){
          curMap.set(k,patched);
          replaced=true;
        }
      }else if(curCh.outerHTML!==nextCh.outerHTML){
        const cloned=nextCh.cloneNode(true);
        curCh.replaceWith(cloned);
        curMap.set(k,cloned);
        replaced=true;
      }
      const activeNode=curMap.get(k);
      if(!replaced&&curLive&&activeNode!==curLive&&curAgent.children[i]!==activeNode){
        curAgent.insertBefore(activeNode,ref);
      }
    }else{
      const cloned=nextCh.cloneNode(true);
      if(curLive&&ref===curLive)curAgent.insertBefore(cloned,curLive);
      else curAgent.insertBefore(cloned,ref);
    }
  }
}
function _patchSiblingSliceBefore(parent,curEls,nextEls,anchorNode){
  const shared=Math.min(curEls.length,nextEls.length);
  for(let i=0;i<shared;i++){
    const nextHtml=nextEls[i].outerHTML;
    const curHtml=typeof curEls[i]._renderedHtml==='string'?curEls[i]._renderedHtml:curEls[i].outerHTML;
    if(curHtml!==nextHtml){
      const cloned=nextEls[i].cloneNode(true);
      cloned._renderedHtml=nextHtml;
      curEls[i].replaceWith(cloned);
    }
  }
  for(let i=curEls.length-1;i>=nextEls.length;i--){
    curEls[i].remove();
  }
  for(let i=shared;i<nextEls.length;i++){
    const nextHtml=nextEls[i].outerHTML;
    const cloned=nextEls[i].cloneNode(true);
    cloned._renderedHtml=nextHtml;
    if(anchorNode&&anchorNode.parentNode===parent)parent.insertBefore(cloned,anchorNode);
    else parent.appendChild(cloned);
  }
}
function patchLiveStreamChildrenInPlace(curStream,nextStream,liveDraftId){
  if(!curStream||!nextStream||!liveDraftId)return false;
  const sel=`#${CSS.escape(liveDraftId)}`;
  const curLive=curStream.querySelector(sel);
  const nextLive=nextStream.querySelector(sel);
  if(!curLive||!nextLive)return false;
  const curTid=String(curLive.dataset?.streamTid||'');
  const nextTid=String(nextLive.dataset?.streamTid||'');
  if(!curTid||curTid!==nextTid)return false;
  const curChildren=Array.from(curStream.children);
  const nextChildren=Array.from(nextStream.children);
  const curAgentIdx=curChildren.findIndex(ch=>ch===curLive||ch.contains(curLive));
  const nextAgentIdx=nextChildren.findIndex(ch=>ch===nextLive||ch.contains(nextLive));
  if(curAgentIdx<0||nextAgentIdx<0)return false;
  const curLiveAgent=curChildren[curAgentIdx];
  const nextLiveAgent=nextChildren[nextAgentIdx];

  const curBefore=curChildren.slice(0,curAgentIdx);
  const nextBefore=nextChildren.slice(0,nextAgentIdx);
  const curHistIdx=curBefore.findIndex(el=>el.classList.contains('turn-history-thread'));
  const nextHistIdx=nextBefore.findIndex(el=>el.classList.contains('turn-history-thread'));
  if(curHistIdx>=0&&nextHistIdx>=0){
    const curHist=curBefore[curHistIdx];
    const nextHist=nextBefore[nextHistIdx];
    _patchSiblingSliceBefore(curStream,curBefore.slice(0,curHistIdx),nextBefore.slice(0,nextHistIdx),curHist);
    _patchTurnHistoryThreadInPlace(curHist,nextHist);
    _patchSiblingSliceBefore(curStream,curBefore.slice(curHistIdx+1),nextBefore.slice(nextHistIdx+1),curLiveAgent);
  }else if(curHistIdx<0&&nextHistIdx>=0){
    _patchSiblingSliceBefore(curStream,curBefore,nextBefore,curLiveAgent);
    const insertedHist=curStream.querySelector(':scope > .turn-history-thread');
    if(insertedHist)for(const p of Array.from(insertedHist.children))p._renderedHtml=p.outerHTML;
  }else{
    _patchSiblingSliceBefore(curStream,curBefore,nextBefore,curLiveAgent);
  }

  _patchLiveAgentContainer(curLiveAgent,nextLiveAgent,liveDraftId);

  const curAfter=curChildren.slice(curAgentIdx+1);
  const nextAfter=nextChildren.slice(nextAgentIdx+1);
  _patchSiblingSliceBefore(curStream,curAfter,nextAfter,null);
  return true;
}
function _patchSessionStreamInPlace(curSc,nextSc){
  const curStream=curSc.querySelector('.session-stream');
  const nextStream=nextSc.querySelector('.session-stream');
  if(!curStream||!nextStream){
    if(curSc.innerHTML!==nextSc.innerHTML)curSc.innerHTML=nextSc.innerHTML;
    return;
  }
  if(patchLiveStreamChildrenInPlace(curStream,nextStream,'sessionLiveDraft')){
    return;
  }
  const curHist=curStream.querySelector(':scope > .turn-history-thread');
  const nextHist=nextStream.querySelector(':scope > .turn-history-thread');
  if(curHist&&nextHist){
    const curChildren=Array.from(curStream.children);
    const nextChildren=Array.from(nextStream.children);
    const curHistIdx=curChildren.indexOf(curHist);
    const nextHistIdx=nextChildren.indexOf(nextHist);
    _patchSiblingSliceBefore(curStream,curChildren.slice(0,curHistIdx),nextChildren.slice(0,nextHistIdx),curHist);
    _patchTurnHistoryThreadInPlace(curHist,nextHist);
    _patchSiblingSliceBefore(curStream,curChildren.slice(curHistIdx+1),nextChildren.slice(nextHistIdx+1),null);
    return;
  }
  if(curSc.innerHTML!==nextSc.innerHTML){
    curSc.innerHTML=nextSc.innerHTML;
    _stampSessionHistoryHtml(curSc.closest('.session-shell')||document);
  }
}
function tryPatchSessionViewInPlace(root,bodyHtml,opts={}){
  if(typeof document==='undefined'||!root||!bodyHtml)return null;
  const curShell=root.querySelector('.session-shell');
  const curWs=curShell?.querySelector('.session-workspace');
  const curSc=document.getElementById('sessionScroll');
  const curFooter=curWs?.querySelector('footer.session-composer');
  if(!curShell||!curWs||!curSc||!curFooter||!curWs.contains(curSc))return null;
  const tpl=document.createElement('template');
  tpl.innerHTML=bodyHtml;
  const nextShell=tpl.content.querySelector('.session-shell');
  const nextWs=nextShell?.querySelector('.session-workspace');
  const nextSc=tpl.content.querySelector('#sessionScroll');
  const nextFooter=nextWs?.querySelector('footer.session-composer');
  if(!nextShell||!nextWs||!nextSc||!nextFooter)return null;
  if(String(curSc.dataset.taskId||'')!==String(nextSc.dataset.taskId||''))return null;

  if(curFooter.querySelector('[data-departed-peer]'))return null;
  if(curShell.className!==nextShell.className)curShell.className=nextShell.className;
  const curTopbar=curShell.querySelector('header.session-topbar');
  const nextTopbar=nextShell.querySelector('header.session-topbar');
  if(curTopbar&&nextTopbar&&curTopbar.innerHTML!==nextTopbar.innerHTML){
    curTopbar.innerHTML=nextTopbar.innerHTML;
  }
  const oldActivity=curWs.querySelector(':scope > .task-background');
  const newActivity=nextWs.querySelector(':scope > .task-background');
  if(oldActivity&&!newActivity)oldActivity.remove();
  else if(newActivity&&oldActivity?.outerHTML!==newActivity.outerHTML){
    if(oldActivity)oldActivity.replaceWith(newActivity);
    else curSc.before(newActivity);
  }
  curSc.dataset.tab=nextSc.dataset.tab||'';
  curSc.dataset.taskStatus=nextSc.dataset.taskStatus||'';
  curSc.dataset.taskReason=nextSc.dataset.taskReason||'';
  _patchSessionStreamInPlace(curSc,nextSc);

  const curRail=curWs.querySelector('.ap-turn-rail');
  const nextRail=nextWs.querySelector('.ap-turn-rail');
  if(curRail&&nextRail){
    if(curRail.innerHTML!==nextRail.innerHTML)curRail.replaceWith(nextRail);
  }else if(curRail&&!nextRail){
    curRail.remove();
  }else if(!curRail&&nextRail){
    curSc.insertAdjacentElement('afterend',nextRail);
  }

  const hasOpenPop=Boolean(
    document.getElementById('apPopover')
    ||document.getElementById('apModelParamsPopover')
    ||document.getElementById('apAtPopover')
    ||document.getElementById('apSessionMenu')
    ||document.getElementById('apMsgActionsMenu')
    ||document.getElementById('apAgentPlusMenu')
    ||document.getElementById('apGitBranchPopover')
  );
  const activeEl=document.activeElement;
  const footerHasFocus=Boolean(activeEl&&curFooter.contains(activeEl));
  const curFormId=curFooter.querySelector('#sessionFollowupForm,#officeComposerForm')?.id||curFooter.querySelector('form')?.id||'';
  const nextFormId=nextFooter.querySelector('#sessionFollowupForm,#officeComposerForm')?.id||nextFooter.querySelector('form')?.id||'';
  const curQaKey=curFooter.querySelector('.ap-qa-card')?.dataset?.qaKey||'';
  const nextQaKey=nextFooter.querySelector('.ap-qa-card')?.dataset?.qaKey||'';
  const curHasStop=Boolean(curFooter.querySelector('.composer-stop-btn'));
  const nextHasStop=Boolean(nextFooter.querySelector('.composer-stop-btn'));
  let composerPreserved=false;

  if(hasOpenPop){
    composerPreserved=true;
    if(curFormId!==nextFormId||curQaKey!==nextQaKey||curHasStop!==nextHasStop||curFooter.innerHTML!==nextFooter.innerHTML){
      _apDeferredRenderAfterPopover=true;
    }
  }else if(opts?.quietPoll&&footerHasFocus&&curFormId&&curFormId===nextFormId&&curQaKey===nextQaKey&&curHasStop===nextHasStop){
    composerPreserved=true;
    const oldReceipt=curFooter.querySelector('.task-receipts');
    const newReceipt=nextFooter.querySelector('.task-receipts');
    if(oldReceipt&&newReceipt&&oldReceipt.innerHTML!==newReceipt.innerHTML)oldReceipt.replaceWith(newReceipt);
    else if(!oldReceipt&&newReceipt)curFooter.prepend(newReceipt);
    const curFolTa=curFooter.querySelector('#sessionFollowupInput');
    const nextFolTa=nextFooter.querySelector('#sessionFollowupInput');
    if(curFolTa&&nextFolTa){
      if(curFolTa.placeholder!==nextFolTa.placeholder)curFolTa.placeholder=nextFolTa.placeholder;
      if((curFolTa.dataset.tabSuggestion||'')!==(nextFolTa.dataset.tabSuggestion||'')){
        if(nextFolTa.dataset.tabSuggestion)curFolTa.dataset.tabSuggestion=nextFolTa.dataset.tabSuggestion;
        else delete curFolTa.dataset.tabSuggestion;
      }
      if((curFolTa.dataset.tabHintFp||'')!==(nextFolTa.dataset.tabHintFp||'')){
        if(nextFolTa.dataset.tabHintFp)curFolTa.dataset.tabHintFp=nextFolTa.dataset.tabHintFp;
        else delete curFolTa.dataset.tabHintFp;
      }
    }
    const curQ=curFooter.querySelector('.session-queue-bar');
    const nextQ=nextFooter.querySelector('.session-queue-bar');
    if(curQ&&nextQ){
      if(curQ.innerHTML!==nextQ.innerHTML)curQ.replaceWith(nextQ);
    }else if(curQ&&!nextQ){
      curQ.remove();
    }else if(!curQ&&nextQ){
      const anchor=curFooter.querySelector('.ap-chat-footbar')||curFooter.querySelector('form');
      if(anchor)anchor.insertAdjacentElement('beforebegin',nextQ);
    }
    const curFootbar=curFooter.querySelector('.ap-chat-footbar');
    const nextFootbar=nextFooter.querySelector('.ap-chat-footbar');
    if(curFootbar&&nextFootbar){
      if(curFootbar.innerHTML!==nextFootbar.innerHTML)curFootbar.replaceWith(nextFootbar);
    }else if(curFootbar&&!nextFootbar){
      curFootbar.remove();
    }else if(!curFootbar&&nextFootbar){
      const fEl=curFooter.querySelector('form');
      if(fEl)fEl.insertAdjacentElement('beforebegin',nextFootbar);
    }
    const curFormEl=curFooter.querySelector('form');
    const nextFormEl=nextFooter.querySelector('form');
    if(curFormEl&&nextFormEl){
      const curStrip=curFormEl.querySelector('[data-composer-att-strip]');
      const nextStrip=nextFormEl.querySelector('[data-composer-att-strip]');
      if(curStrip&&nextStrip){
        if(curStrip.outerHTML!==nextStrip.outerHTML)curStrip.replaceWith(nextStrip);
      }else if(curStrip&&!nextStrip){
        curStrip.remove();
      }else if(!curStrip&&nextStrip){
        curFormEl.insertBefore(nextStrip,curFormEl.firstChild);
      }
    }
  }else if(curFooter.innerHTML!==nextFooter.innerHTML){
    const curTa=curFooter.querySelector('textarea');
    const prevDraftVal=String(curTa?.value||'');
    const focusedTa=(footerHasFocus&&activeEl&&curTa&&activeEl===curTa)
      ?{
        start:typeof activeEl.selectionStart==='number'?activeEl.selectionStart:null,
        end:typeof activeEl.selectionEnd==='number'?activeEl.selectionEnd:null,
      }
      :null;
    const focusedBtn=(footerHasFocus&&activeEl&&!['TEXTAREA','INPUT'].includes(activeEl.tagName))
      ?{
        picker:activeEl.getAttribute('data-picker-trigger')||'',
        cmd:activeEl.dataset?.cmd||'',
        key:activeEl.dataset?.key||'',
      }
      :null;
    curFooter.innerHTML=nextFooter.innerHTML;
    const nextTa=curFooter.querySelector('textarea');
    if(prevDraftVal&&nextTa&&!nextTa.value){
      nextTa.value=prevDraftVal;
      nextTa.closest('form')?.classList.add('has-draft');
      if(typeof syncComposerTextareaHeight==='function')syncComposerTextareaHeight(nextTa,{keepScrollPinned:false});
    }
    if(focusedTa&&nextTa&&!nextTa.disabled){
      try{
        nextTa.focus({preventScroll:true});
        if(focusedTa.start!==null&&focusedTa.end!==null&&typeof nextTa.setSelectionRange==='function'){
          nextTa.setSelectionRange(focusedTa.start,focusedTa.end);
        }
      }catch{}
    }else if(focusedBtn){
      let nextBtn=null;
      if(focusedBtn.picker)nextBtn=curFooter.querySelector(`[data-picker-trigger="${CSS.escape(focusedBtn.picker)}"]`);
      else if(focusedBtn.cmd)nextBtn=Array.from(curFooter.querySelectorAll('[data-cmd]')).find(x=>x.dataset.cmd===focusedBtn.cmd&&String(x.dataset.key||'')===focusedBtn.key);
      if(nextBtn&&typeof nextBtn.focus==='function'){
        try{nextBtn.focus({preventScroll:true});}catch{}
      }
    }
  }else{
    composerPreserved=true;
  }
  if(curFooter.className!==nextFooter.className)curFooter.className=nextFooter.className;
  return {patched:true,composerPreserved};
}
function _syncRunningLoadDataset(){
  try{
    const taskRunning=Array.isArray(data?.tasks)?data.tasks.reduce((n,t)=>n+(t&&t.status==='running'?1:0),0):0;
    const botRunning=typeof botState!=='undefined'?Number(botState?.workspace?.counts?.tracking_running||0):0;
    const next=Math.max(taskRunning,botRunning)>=3?'high':'normal';
    if(document.documentElement.dataset.runningLoad!==next){
      document.documentElement.dataset.runningLoad=next;
    }
  }catch{}
}
function render(opts={}){
  _syncRunningLoadDataset();
  const keepLiveTips=Boolean(opts?.quietPoll||opts?.syncSidebarOnly);
  if(!keepLiveTips&&typeof hideApTooltip==='function'){
    hideApTooltip({preserveBotHover:page==='bot'||page==='today'});
  }
  if(!data){
    const sm=document.getElementById('settingsModalRoot');
    if(sm&&!settingsOpen){sm.hidden=true;sm.innerHTML='';}
    return;
  }
  const focused=document.activeElement,focusKey=focused?.dataset.cmd,focusId=focused?.dataset.key;
  const isBotPage=page==='bot'||page==='today';
  const pickerOpen=_apOpenTrigger?.isConnected;
  const keepPickerOpen=pickerOpen&&!opts.allowWhilePickerOpen&&(opts.afterInteraction||(isBotPage&&root.contains(_apOpenTrigger)));
  // Replacing the active editor ends native IME composition even if we restore its text and focus.
  const touchingCard=(page==='mhome'||page==='mdeliveries')&&typeof mobileSwipes!=='undefined'&&mobileSwipes?.touchingCard;
  if(touchingCard||keepPickerOpen||_apPickerDismissPointer!==null||(_imeCompositionTarget&&focused===_imeCompositionTarget)){
    _deferredInteractionRender=true;
    return;
  }
  _deferredInteractionRender=false;
  if(typeof ApliotI18n!=='undefined'&&data?.ui_prefs?.locale)ApliotI18n.syncFromServer(data.ui_prefs.locale);
  const disclosures=new Map(Array.from(root.querySelectorAll('details[data-disclosure]'),x=>[x.dataset.disclosure,Boolean(x.open)]));
  const oldAgentInput=document.getElementById('agentInput')?.dataset?.departedPeer?null:document.getElementById('agentInput');
  const draftText=oldAgentInput?.value;
  const draftScope=oldAgentInput?.dataset?.draftScope||'';
  if(oldAgentInput&&draftScope){
    if((draftScope.startsWith('thread:')||draftScope.startsWith('bot:'))&&typeof saveAgentScopeDraft==='function'){
      saveAgentScopeDraft(draftScope,draftText||'');
      if(draftScope==='bot:global'&&typeof botState!=='undefined')botState.draftInput=draftText||'';
    }else if(draftScope.startsWith('draft:')&&typeof saveNewChatDraft==='function'){
      const dLine=draftScope.slice(6);
      const normLine=dLine==='__global__'?'':dLine;
      saveNewChatDraft(normLine,{text:draftText||''});
      if(activeThread?.isDraft&&(typeof _draftLineKey==='function'?_draftLineKey(activeThread.line||''):(String(activeThread.line||'').trim()||'__global__'))===dLine){
        activeThread.draftText=draftText||'';
      }
    }
  }
  const oldCompEl=document.getElementById('officeComposerInput')?.dataset?.departedPeer?null:document.getElementById('officeComposerInput');
  const oldFolEl=document.getElementById('sessionFollowupInput')?.dataset?.departedPeer?null:document.getElementById('sessionFollowupInput');
  const oldBrEl=document.getElementById('officeBriefingReplyInput')?.dataset?.departedPeer?null:document.getElementById('officeBriefingReplyInput');
  const officeCompDraft=oldCompEl?.value;
  const officeCompTaskId=oldCompEl?.closest?.('form')?.dataset?.taskId||'';
  const followupDraft=oldFolEl?.value;
  const followupTaskId=oldFolEl?.closest?.('form')?.dataset?.originTask||'';
  const briefingDraft=oldBrEl?.value;
  const briefingTaskId=oldBrEl?.closest?.('form')?.dataset?.taskId||'';
  if(officeCompTaskId&&typeof saveTaskComposerDraft==='function')saveTaskComposerDraft(officeCompTaskId,officeCompDraft||'');
  if(followupTaskId&&typeof saveTaskComposerDraft==='function')saveTaskComposerDraft(followupTaskId,followupDraft||'');
  if(briefingTaskId&&!(typeof officeState!=='undefined'&&officeState.briefingClosing)&&typeof saveTaskComposerDraft==='function')saveTaskComposerDraft(briefingTaskId,briefingDraft||'');
  const mcDraft=document.getElementById('mcComposeInput')?.value;
  const todoDraft=document.getElementById('todoDispatchInput')?.value;
  const stationDraft=document.getElementById('stationQuickInput')?.value;
  const savedScrolls=[];
  const proxyReading=page==='team'&&typeof _proxyReadingPosition==='function'
    ?_proxyReadingPosition(root.querySelector('.fp-chat-stream')):null;
  const botInputFocused=(isBotPage&&['botDispatchInput','botV4SearchInput','agentInput','sessionFollowupInput','officeComposerInput'].includes(focused?.id))||(page==='agent'&&focused?.id==='agentInput');
  const botFocusId=botInputFocused?focused.id:'';
  const botPickerId=isBotPage&&root.contains(focused)?focused?.dataset.pickerTrigger:'';
  const botSelStart=botInputFocused&&typeof focused.selectionStart==='number'?focused.selectionStart:null;
  const botSelEnd=botInputFocused&&typeof focused.selectionEnd==='number'?focused.selectionEnd:null;
  for(const sel of ['#root','#chatScroll','.bot-feed-scroll','.bot-drawer-scroll','.bot-v4-list-scroll','.bot-v4-stream-scroll','.bot-node-term-box','.todo-scroll','.kb-main-scroll','.sched-list-scroll','.sched-main-body','.team-side-scroll','.team-main-scroll','.mc-feed-scroll','.office-drawer-body']){
    const el=sel==='#root'?root:root?.querySelector?.(sel);
    if(el&&el.scrollTop>0)savedScrolls.push([sel,el.scrollTop,el.dataset?.scrollScope||'']);
  }
  const oldSc=typeof getChatScrollEl==='function'?getChatScrollEl(root):document.getElementById('chatScroll');
  const oldScKey=oldSc?.dataset?.chatScrollKey||'';
  const oldScHeight=oldSc?oldSc.scrollHeight:0;
  const oldScDist=oldSc?(oldSc.scrollHeight-oldSc.scrollTop-oldSc.clientHeight):0;
  const oldScNearBottom=Boolean(oldSc&&!(typeof _chatUserScrolledUp!=='undefined'&&_chatUserScrolledUp)&&oldScDist<=32);
  const oldSes=document.getElementById('sessionScroll');
  const oldSesTask=oldSes?.dataset.taskId||'',oldSesTab=oldSes?.dataset.tab||'',oldSesTop=oldSes?.scrollTop||0,oldSesHeight=oldSes?.scrollHeight||0;
  const oldSesPin=Boolean(oldSes&&!_streamUserScrolledUp&&(oldSes.scrollHeight-oldSes.scrollTop-oldSes.clientHeight)<=32);
  const oldBr=document.querySelector('#officeBriefingBubble .briefing-body');
  const oldBrTask=oldBr?.dataset.scrollKey?.split(':')[0]||'',oldBrTop=oldBr?.scrollTop||0;
  const oldBrPin=Boolean(oldBr&&!_streamUserScrolledUp&&(oldBr.scrollHeight-oldBr.scrollTop-oldBr.clientHeight)<80);
  if(typeof recordNavSnapshot==='function')recordNavSnapshot();
  shell({skipTitlebar:true,syncSidebarOnly:Boolean(opts?.syncSidebarOnly)});
  if(typeof renderContextSidePanel==='function')renderContextSidePanel();
  if(page!=='office'&&typeof officeState!=='undefined'&&officeState.fullStage){
    officeState.fullStage=false;officeState.floatDrawerOpen=false;
    if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
  }
  _desktopTitlebarSlot=null;
  let body;
  if(page==='mhome'&&typeof mobileHomeView==='function')body=mobileHomeView();
  else if(page==='mcompose'&&typeof mobileComposeView==='function')body=mobileComposeView();
  else if(page==='mdeliveries'&&typeof mobileDeliveriesView==='function')body=mobileDeliveriesView();
  else if(page==='mterminal'&&typeof mobileTerminalView==='function')body=mobileTerminalView();
  else if(page==='agent')body=agentView();
  else if(page==='session')body=sessionView();
  else if(page==='office')body=officeView();
  else if(page==='workflow'&&typeof myWorkflowsView==='function')body=myWorkflowsView();
  else if(page==='workflow'&&typeof workflowHubView==='function')body=workflowHubView();
  else if(page==='skins'&&typeof skinMarketView==='function')body=skinMarketView();
  else if((page==='bot'||page==='today')&&detailId&&editingTask?.id===detailId&&editingTask.delivery)body=readerView(editingTask);
  else if((page==='bot'||page==='today')&&typeof botView==='function')body=botView();
  else if(page==='today')body=todayView();
  else if(page==='team'&&typeof teamView==='function')body=teamView();
  else if(page==='schedules'||page==='flows')body=schedulesView();
  else if(page==='skills'&&typeof skillsView==='function')body=skillsView();
  else if(page==='knowledge')body=knowledgeView();
  else if(page==='usage')body=usageView();
  else if(page==='debug'&&typeof debugPanelView==='function')body=debugPanelView();
  else if(page==='settings')body=settingsView({modal:false});
  else body=typeof goalsView==='function'?goalsView():(topbar(viewUiText('目标'),button(viewUiText('新增目标'),'goal','','primary'))+'<section class="page-pad"><div class="grid">'+empty('尚无长期目标','设置成功标准后可以逐项确认任务。')+'</div></section>');
  renderAppTitlebar();
  const inPlaceSes=(page==='session')?tryPatchSessionViewInPlace(root,body,{quietPoll:Boolean(opts?.quietPoll)}):null;
  const inPlaceBot=(!inPlaceSes&&(page==='bot'||page==='today')&&typeof tryPatchBotViewInPlace==='function')
    ?tryPatchBotViewInPlace(root,body,{quietPoll:Boolean(opts?.quietPoll)}):null;
  const sessionComposerPreserved=Boolean(inPlaceSes?.composerPreserved||inPlaceBot?.composerPreserved);
  if(!inPlaceSes&&!inPlaceBot){
    root.innerHTML=body;
    if(typeof mobileSwipes!=='undefined')mobileSwipes?.restore(root);
    if(page==='session')_stampSessionHistoryHtml(root);
  }
  _syncTaskIslandSurfaceTone();
  if(typeof renderMobileDrawer==='function')renderMobileDrawer();
  if(typeof renderMobileTabbar==='function')renderMobileTabbar();
  if(typeof renderSettingsModal==='function'&&!(opts?.quietPoll&&settingsOpen))renderSettingsModal();
  if(typeof renderRoutingFullscreenStudio==='function')renderRoutingFullscreenStudio();
  if(typeof renderWorkflowOnboardingOverlay==='function')renderWorkflowOnboardingOverlay();
  if(typeof document!=='undefined'&&document.getElementById('apPopover')&&(!_apOpenTrigger||!_apOpenTrigger.isConnected))closeApPicker();
  if(typeof syncAllApPickers==='function'&&!sessionComposerPreserved)syncAllApPickers(root);
  if((page==='bot'||page==='today')&&typeof postRenderBotWorkspace==='function')postRenderBotWorkspace(root,{patchedInPlace:Boolean(inPlaceBot),graphDirty:Boolean(!inPlaceBot||inPlaceBot.graphDirty)});
  if(typeof reconcileApTooltipsAfterRender==='function')reconcileApTooltipsAfterRender();
  if(botFocusId){
    const pairedId=botFocusId==='officeComposerInput'?'sessionFollowupInput':(botFocusId==='sessionFollowupInput'?'officeComposerInput':'');
    const bfEl=document.getElementById(botFocusId)||(pairedId?document.getElementById(pairedId):null);
    if(bfEl&&typeof bfEl.focus==='function'&&!(sessionComposerPreserved&&document.activeElement===bfEl)){
      try{
        bfEl.focus({preventScroll:true});
        if(botSelStart!==null&&botSelEnd!==null&&typeof bfEl.setSelectionRange==='function')bfEl.setSelectionRange(botSelStart,botSelEnd);
      }catch{}
    }
  }else if(botPickerId&&!focused.isConnected){
    root.querySelector(`[data-picker-trigger="${CSS.escape(botPickerId)}"]`)?.focus({preventScroll:true});
  }
  if(page==='settings'){
    root.querySelector('.settings-nav-list.is-mobile .set-nav-item.is-active')?.scrollIntoView({block:'nearest',inline:'nearest'});
    if(typeof wireProviderFormEvents==='function')wireProviderFormEvents(root);
  }
  if((page==='skills'||page==='settings')&&typeof wireSkillsView==='function')wireSkillsView(root);
  if(page==='workflow'&&typeof wireMyWorkflowsEvents==='function')wireMyWorkflowsEvents(root);
  else if(page==='workflow'&&typeof wireWorkflowHubEvents==='function')wireWorkflowHubEvents(root);
  if(typeof updateLiveClocks==='function')updateLiveClocks();
  if(typeof syncTaskEventStream==='function')syncTaskEventStream();
  if(typeof a2uiScrollOpenLiveDrawers==='function')a2uiScrollOpenLiveDrawers(root);
  if(page==='office'&&typeof officeState!=='undefined'&&officeState.briefingTaskId){
    const bBody=document.querySelector('#officeBriefingBubble .briefing-body');
    const sKey=bBody?.dataset.scrollKey||'';
    if(bBody&&sKey&&officeState.briefingScrolledKey!==sKey){
      officeState.briefingScrolledKey=sKey;
      if(bBody.querySelector('[data-cf-supplement="1"]')){
        bBody.scrollTop=bBody.scrollHeight;
      }else if(bBody.querySelector('.turn-history-thread')){
        const curEl=bBody.querySelector('[data-cf-latest="1"]');
        if(curEl){
          const delta=curEl.getBoundingClientRect().top-bBody.getBoundingClientRect().top;
          bBody.scrollTop=Math.max(0,bBody.scrollTop+delta-12);
        }
      }
    }else if(bBody&&oldBr&&sKey.split(':')[0]===oldBrTask){
      bBody.scrollTop=oldBrPin?bBody.scrollHeight:oldBrTop;
    }
  }
  if(page==='session'||(isBotPage&&document.getElementById('sessionScroll'))){
    const sc=document.getElementById('sessionScroll');
    if(sc){
      if(oldSes&&(sc.dataset.taskId||'')===oldSesTask){
        if(oldSesPin){
          if(sc!==oldSes||sc.scrollHeight>oldSesHeight+1){
            if(typeof scrollSessionPane==='function')scrollSessionPane(true);
            else sc.scrollTop=sc.scrollHeight;
          }
        }else if(Math.abs(sc.scrollTop-oldSesTop)>1){
          if(typeof _markProgrammaticScroll==='function')_markProgrammaticScroll(120,{el:sc,top:oldSesTop,toBottom:false});
          sc.scrollTop=oldSesTop;
        }
      }else if(typeof scrollSessionPane==='function'){
        scrollSessionPane(true);
      }
    }
  }
  if(typeof bindTurnDotRails==='function')bindTurnDotRails(root);
  if(page==='office'&&typeof mountOfficeCanvas==='function')mountOfficeCanvas();
  else if(typeof unmountOfficeCanvas==='function')unmountOfficeCanvas();
  if(page==='skins'&&typeof mountSkinMarketThumbs==='function')mountSkinMarketThumbs();
  if(page==='office'&&typeof officeState!=='undefined'&&officeState.diyMode&&typeof mountElementPainter==='function')mountElementPainter();
  for(const el of root.querySelectorAll('details[data-disclosure]')){
    const dk=el.dataset.disclosure;
    if(dk&&disclosures.has(dk)){
      const want=Boolean(disclosures.get(dk));
      if(el.open!==want)el.open=want;
    }
  }
  const input=document.getElementById('agentInput');
  if(input&&!(inPlaceBot?.composerPreserved&&input===oldAgentInput)){
    const nextScope=input.dataset.draftScope||'';
    const promotedDraftToThread=Boolean(draftText&&draftScope.startsWith('draft:')&&nextScope.startsWith('thread:'));
    if(draftText&&(!draftScope||nextScope===draftScope||promotedDraftToThread)){
      if(input.value!==draftText){
        input.value=draftText;
        if(botFocusId==='agentInput'&&document.activeElement===input&&botSelStart!==null&&botSelEnd!==null&&typeof input.setSelectionRange==='function'){
          try{input.setSelectionRange(botSelStart,botSelEnd);}catch{}
        }
      }
      if(promotedDraftToThread&&typeof saveAgentScopeDraft==='function')saveAgentScopeDraft(nextScope,draftText);
    }else if(nextScope&&nextScope!==draftScope&&!input.value){
      if((nextScope.startsWith('thread:')||nextScope.startsWith('bot:'))&&typeof loadAgentScopeDraft==='function'){
        const restored=loadAgentScopeDraft(nextScope);
        if(restored)input.value=restored;
      }else if(nextScope.startsWith('draft:')&&typeof readNewChatDraft==='function'){
        const dLine=nextScope.slice(6);
        const restored=readNewChatDraft(dLine==='__global__'?'':dLine)?.text||'';
        if(restored)input.value=restored;
      }
    }
  }
  if(!sessionComposerPreserved){
    const compEl=document.getElementById('officeComposerInput');
    const compTid=compEl?.closest?.('form')?.dataset?.taskId||'';
    const nextCompVal=(compTid&&compTid===officeCompTaskId&&officeCompDraft)
      ?officeCompDraft
      :((compTid&&compTid===followupTaskId&&followupDraft)
        ?followupDraft
        :(compTid&&typeof loadTaskComposerDraft==='function'?loadTaskComposerDraft(compTid):(!compTid?officeCompDraft:'')));
    if(compEl&&nextCompVal){
      compEl.value=nextCompVal;
      compEl.closest('form')?.classList.add('has-draft');
    }
    const folEl=document.getElementById('sessionFollowupInput');
    const folTid=folEl?.closest?.('form')?.dataset?.originTask||'';
    const nextFolVal=(folTid&&folTid===followupTaskId&&followupDraft)
      ?followupDraft
      :((folTid&&folTid===officeCompTaskId&&officeCompDraft)
        ?officeCompDraft
        :(folTid&&typeof loadTaskComposerDraft==='function'?loadTaskComposerDraft(folTid):(!folTid?followupDraft:'')));
    if(folEl&&nextFolVal)folEl.value=nextFolVal;
  }
  const mcEl=document.getElementById('mcComposeInput');
  if(mcEl&&mcDraft&&!(typeof mobileCodexState!=='undefined'&&mobileCodexState.compose.busy))mcEl.value=mcDraft;
  const todoEl=document.getElementById('todoDispatchInput');
  if(todoEl&&todoDraft)todoEl.value=todoDraft;
  const stationEl=document.getElementById('stationQuickInput');
  if(stationEl&&stationDraft)stationEl.value=stationDraft;
  for(const [sel,topVal,scopeVal] of savedScrolls){
    const el=sel==='#root'?root:root?.querySelector?.(sel);
    if(!el)continue;
    if(scopeVal&&(el.dataset?.scrollScope||'')!==scopeVal)continue;
    if(Math.abs(el.scrollTop-topVal)>1){
      if((sel==='#chatScroll'||el.matches?.('[data-chat-scroll="1"]'))&&typeof _markChatProgrammaticScroll==='function'){
        _markChatProgrammaticScroll(120,{el,top:topVal,toBottom:false});
      }
      el.scrollTop=topVal;
    }
  }
  if(proxyReading)_restoreProxyReadingPosition(root.querySelector('.fp-chat-stream'),proxyReading);
  if(typeof syncAllComposerTextareaHeights==='function'&&!sessionComposerPreserved)syncAllComposerTextareaHeights(root,{keepScrollPinned:false});
  if(typeof syncAllKbMentionBackdrops==='function')syncAllKbMentionBackdrops(root);
  const nextSc=typeof getChatScrollEl==='function'?getChatScrollEl(root):document.getElementById('chatScroll');
  const nextScKey=nextSc?.dataset?.chatScrollKey||'';
  const sameChatSc=Boolean(oldSc&&nextSc&&oldScKey===nextScKey);
  const sameChatNeedsFollow=Boolean(
    !opts?.suppressChatAutoFollow
    &&oldScNearBottom
    &&(nextSc!==oldSc||nextSc.scrollHeight>oldScHeight+1)
  );
  const userScrolledUp=Boolean(typeof _chatUserScrolledUp!=='undefined'&&_chatUserScrolledUp);
  const shouldPin=Boolean(
    nextSc
    &&(page==='agent'||page==='bot'||page==='today')
    &&(!sameChatSc||(!userScrolledUp&&(pinChatBottom||sameChatNeedsFollow)))
  );
  if(shouldPin){pinChatBottom=false;scrollChatBottom();}
  else if(sameChatSc&&userScrolledUp&&pinChatBottom){pinChatBottom=false;}
  if(focusKey&&!focused.isConnected&&!modal.open){
    const el=Array.from(document.querySelectorAll('[data-cmd]')).find(x=>x.dataset.cmd===focusKey&&x.dataset.key===focusId&&x.offsetWidth);
    el?.focus({preventScroll:true});
  }
}
function highlightJumpText(text,terms){
  const raw=String(text||'');
  if(!raw)return '';
  const cleanTerms=[...new Set((Array.isArray(terms)?terms:[]).map(t=>String(t||'').trim()).filter(Boolean))].sort((a,b)=>b.length-a.length);
  if(!cleanTerms.length)return esc(raw);
  const pattern=cleanTerms.map(t=>t.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|');
  const re=new RegExp(`(${pattern})`,'gi');
  let out='';
  let last=0;
  for(const m of raw.matchAll(re)){
    const idx=m.index??0;
    if(idx>last)out+=esc(raw.slice(last,idx));
    out+=`<mark class="jump-hit-mark">${esc(m[0])}</mark>`;
    last=idx+m[0].length;
  }
  if(last<raw.length)out+=esc(raw.slice(last));
  return out;
}
function formatJumpTime(ts){
  const raw=Number(ts||0);
  if(!Number.isFinite(raw)||raw<=0)return '';
  const sec=raw>1e12?Math.floor(raw/1000):raw;
  const d=new Date(sec*1000);
  if(Number.isNaN(d.getTime()))return '';
  const now=new Date();
  const startOf=x=>new Date(x.getFullYear(),x.getMonth(),x.getDate()).getTime();
  const dayDiff=Math.round((startOf(now)-startOf(d))/86400000);
  const hhmm=d.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false});
  if(dayDiff===0)return viewUiText('今天') + " "+hhmm;
  if(dayDiff===1)return viewUiText('昨天') + " "+hhmm;
  if(d.getFullYear()===now.getFullYear())return `${d.getMonth()+1}月${d.getDate()}日 ${hhmm}`;
  return `${d.getFullYear()}/${d.getMonth()+1}/${d.getDate()}`;
}
function jumpMenuIcon(id){
  const map={
    agent:ICONS.chat,
    office:ICONS.office,
    workflow:ICONS.flow,
    skins:ICONS.palette,
    today:ICONS.inbox,
    team:ICONS.users,
    schedules:ICONS.calendarCheck,
    projects:ICONS.target,
    skills:ICONS.skills,
    knowledge:ICONS.book,
    usage:ICONS.barChart,
    debug:ICONS.code,
    settings:ICONS.settings,
  };
  return map[id]||ICONS.arrow;
}
function jumpChatKindMeta(kind){
  if(kind==='thread')return {cmd:'thread',keyPrefix:'',label:viewUiText('对话'),icon:ICONS.chat};
  if(kind==='candidate')return {cmd:'session',keyPrefix:'candidate:',label:viewUiText('待确认'),icon:ICONS.inbox};
  return {cmd:'session',keyPrefix:'task:',label:viewUiText('任务'),icon:ICONS.overview};
}
function renderJumpLocalItem(item,terms,opts={}){
  const hl=terms.length?highlightJumpText(item.label,terms):esc(item.label);
  const hideBadge=Boolean(opts?.hideBadge);
  return `<button type="button" class="jump-row-item${item.archived?' is-archived':''}" data-cmd="${esc(item.cmd)}" data-key="${esc(item.key)}">`+
    `<span class="jump-item-ico" aria-hidden="true">${item.icon||ICONS.arrow}</span>`+
    `<span class="jump-row-main">`+
      `<span class="jump-row-title truncate">${hl}</span>`+
      `${item.sub?`<span class="jump-row-sub truncate" aria-hidden="true">${esc(item.sub)}</span>`:''}`+
    `</span>`+
    `${item.timeStr?`<span class="jump-row-time" aria-hidden="true">${esc(item.timeStr)}</span>`:''}`+
    `${!hideBadge&&item.badge?`<span class="jump-row-badge" aria-hidden="true">${esc(item.badge)}</span>`:''}`+
    `<span class="jump-row-enter" aria-hidden="true">↵</span>`+
  `</button>`;
}
function renderJumpSkeleton(){
  const row='<div class="jump-skeleton-item"><span class="jump-skeleton-ico"></span><div class="jump-skeleton-lines"><span class="jump-skeleton-line is-title"></span><span class="jump-skeleton-line is-sub"></span></div></div>';
  return `<div class="jump-skeleton-list" aria-hidden="true">${row}${row}${row}</div>`;
}
function renderJumpChatItem(hit,terms,searchScope){
  const kind=String(hit?.kind||'task');
  const id=String(hit?.id||'');
  const meta=jumpChatKindMeta(kind);
  const anchorAttr=hit?.anchor?` data-jump-anchor="${esc(hit.anchor)}"`:'';
  const msgAttr=hit?.message_id?` data-jump-msg="${esc(hit.message_id)}"`:'';
  const showLineTag=Boolean(searchScope==='all'&&hit?.line_name);
  const showBody=Boolean(hit?.snippet&&(hit.role==='user'||hit.role==='assistant'));
  const roleLabel=hit?.role==='user'?'我：':'回复：';
  const matchCount=Number(hit?.match_count||0);
  const timeStr=formatJumpTime(hit?.at);
  const metaTextParts=[`<span class="jump-meta-item">${meta.label}</span>`];
  if(kind==='task'&&(hit?.source==='supplement'||hit?.source==='material')){
    metaTextParts.push('<span class="jump-meta-item">补充材料</span>');
  }else if(kind==='task'&&Number(hit?.round||0)>1){
    metaTextParts.push(`<span class="jump-meta-item">第 ${Number(hit.round)} 轮</span>`);
  }
  if(showLineTag)metaTextParts.push(`<span class="jump-meta-item is-line">${esc(hit.line_name)}</span>`);
  const metaPills=[];
  if(hit?.archived)metaPills.push(`<span class="jump-meta-pill is-archived">${viewUiText('已归档')}</span>`);
  if(matchCount>1)metaPills.push(`<span class="jump-meta-count">共 ${matchCount} 处</span>`);
  const metaHtml=metaTextParts.join('<span class="jump-meta-sep" aria-hidden="true">·</span>')+metaPills.join('');
  return `<button type="button" class="jump-chat-item${hit?.archived?' is-archived':''}" data-cmd="${meta.cmd}" data-key="${esc(meta.keyPrefix+id)}"${anchorAttr}${msgAttr}>`+
    `<span class="jump-item-ico jump-chat-ico is-${esc(kind)}" aria-hidden="true">${meta.icon}</span>`+
    `<span class="jump-chat-main">`+
      `<span class="jump-chat-head">`+
        `<span class="jump-chat-title truncate">${highlightJumpText(hit?.title||'未命名会话',terms)}</span>`+
        `${timeStr?`<span class="jump-chat-time">${esc(timeStr)}</span>`:''}`+
      `</span>`+
      `${showBody?`<span class="jump-chat-body"><span class="jump-chat-role">${roleLabel}</span>${highlightJumpText(hit.snippet,terms)}</span>`:''}`+
      `<span class="jump-chat-foot">`+
        `<span class="jump-chat-meta">${metaHtml}</span>`+
        `<span class="jump-row-enter" aria-hidden="true">↵</span>`+
      `</span>`+
    `</span>`+
  `</button>`;
}
function jump(){
  if(typeof closeSettingsQuickMenu==='function')closeSettingsQuickMenu();
  const hasActiveLine=Boolean(line);
  const activeLineLabel=hasActiveLine?lineName(line):'';
  let searchScope=hasActiveLine?'line':'all';
  const scopeControlHtml=hasActiveLine
    ?`<div class="jump-scope-bar" role="group" aria-label="搜索范围">
        <button type="button" class="jump-scope-btn is-active" data-jump-scope="line">当前项目 · ${esc(activeLineLabel)}</button>
        <button type="button" class="jump-scope-btn" data-jump-scope="all">${viewUiText('全部项目')}</button>
      </div>`
    :`<span class="jump-scope-static">${viewUiText('全部项目')}</span>`;
  const bodyHtml=`<div class="jump-search-head">`+
    `<span class="jump-search-ico" id="jumpSearchIco" aria-hidden="true"><span class="jump-search-glyph">${ICONS.search}</span><span class="lw-health-spin jump-search-spin"><i></i><i></i><i></i><i></i></span></span>`+
    `<label for="jumpQuery" class="jump-sr-only">搜索页面、流程或任务（支持聊天记录）</label>`+
    `<input id="jumpQuery" class="jump-search-input" type="search" autocomplete="off" spellcheck="false" placeholder="搜索聊天记录、对话、任务或快捷指令…">`+
    `<button type="button" id="jumpClearBtn" class="jump-clear-btn" aria-label="${viewUiText('清空搜索')}" hidden><span class="jump-clear-pill" aria-hidden="true">${ICONS.close}</span></button>`+
    `<button type="button" class="jump-close-btn" data-cmd="closemodal" aria-label="关闭快速跳转"><kbd class="jump-close-kbd" aria-hidden="true">ESC</kbd><span class="jump-close-cancel" aria-hidden="true">${viewUiText('取消')}</span></button>`+
  `</div>`+
  `<div class="jump-toolbar">${scopeControlHtml}<span id="jumpToolbarMeta" class="jump-toolbar-meta" aria-live="polite"></span></div>`+
  `<div id="jumpResults" class="jump-list"></div>`+
  `<div class="jump-footer">`+
    `<div class="jump-footer-keys">`+
      `<span class="jump-key-hint"><kbd class="jump-kbd">↑</kbd><kbd class="jump-kbd">↓</kbd><span>${viewUiText('选择')}</span></span>`+
      `<span class="jump-key-hint"><kbd class="jump-kbd">↵</kbd><span>跳转</span></span>`+
      `<span class="jump-key-hint"><kbd class="jump-kbd">Esc</kbd><span>${viewUiText('关闭')}</span></span>`+
    `</div>`+
    `<span class="jump-footer-note">支持多词检索与原消息定位</span>`+
  `</div>`;
  show('快速跳转',bodyHtml,{jump:true});
  const quickActs=[
    {label:'初始化向导（启用本机 Agent · 扩展连接）',cmd:'launchwizard',key:'',icon:ICONS.spark,badge:'向导'},
    {label:data?.notch_pet?.enabled!==false?'隐藏刘海屏 Agent 桌宠':'显示刘海屏 Agent 桌宠',cmd:'togglenotchpet',key:'',icon:ICONS.eye,badge:'开关'},
    {label:data?.notch_pet?.auto_expand!==false?'关闭刘海桌宠新待处理自动展开':'开启刘海桌宠新待处理自动展开',cmd:'togglenotchautoexpand',key:'',icon:ICONS.bell,badge:'开关'},
    {label:'连接手机端（扫码配对）',cmd:'connectmobile',key:'',icon:ICONS.phone,badge:'配对'},
    {label:'全站文件产物库',cmd:'artifacts',key:'',icon:ICONS.folder,badge:'视图'},
    {label:viewUiText('新建定时任务'),cmd:'schednew',key:'',icon:ICONS.calendarCheck,badge:'操作'},
    {label:'打开完整交办表单',cmd:'new',key:'',icon:ICONS.plus,badge:'交办'},
  ];
  const hiddenJumpPages=new Set(['workflow','projects','office','skins','agent']);
  const idlePageOrder=['bot','schedules','team','knowledge','settings'];
  function buildLocalList(){
    const scopeLine=(hasActiveLine&&searchScope==='line')?line:'';
    const scopeFilter=it=>!scopeLine||it.line===scopeLine;
    const pageItems=Object.entries(menus).filter(([id])=>!hiddenJumpPages.has(id)).map(([id,title])=>({
      group:'page',
      entryKind:'nav',
      entityKey:'',
      cmd:'page',
      key:id,
      pageId:id,
      label:title,
      sub:'',
      badge:'页面',
      icon:jumpMenuIcon(id),
      hay:title,
      sortAt:0,
      archived:false,
    }));
    const actionItems=quickActs.map(act=>({
      group:'action',
      entryKind:'nav',
      entityKey:'',
      cmd:act.cmd,
      key:act.key,
      label:act.label,
      sub:'',
      badge:act.badge,
      icon:act.icon,
      hay:act.label,
      sortAt:0,
      archived:false,
    }));
    const schedItems=(data.schedules||[]).filter(scopeFilter).map(s=>({
      group:'action',
      entryKind:'nav',
      entityKey:'',
      cmd:'schedopen',
      key:s.id,
      label:s.title||viewUiText('定时任务'),
      sub:'',
      badge:viewUiText('定时'),
      icon:ICONS.calendarCheck,
      hay:`定时任务 ${s.title||''}`,
      sortAt:0,
      archived:false,
    }));
    const recentItems=[
      ...(data.agent_threads||[]).filter(th=>scopeFilter(th)).map(th=>({
        group:'recent',
        entryKind:'entity',
        entityKey:'thread:'+th.id,
        cmd:'thread',
        key:th.id,
        label:th.title||viewUiText('新会话'),
        sub:typeof sbThreadExcerpt==='function'?sbThreadExcerpt(th):'',
        timeStr:formatJumpTime(th.updated||th.created),
        badge:th.archived_at?'对话 · 已归档':viewUiText('对话'),
        icon:ICONS.chat,
        hay:`${th.title||''} ${th.last_excerpt||''}`,
        sortAt:Number(th.updated||th.created||0),
        archived:Boolean(th.archived_at),
      })),
      ...(data.candidates||[]).filter(scopeFilter).slice(0,12).map(c=>{
        const cTitle=_sbDisplayGoalTaskTitle(c,c.title||'待确认事项');
        const cGoal=typeof findGoalTitleForItem==='function'?findGoalTitleForItem(c):'';
        return {
          group:'recent',
          entryKind:'entity',
          entityKey:'candidate:'+c.id,
          cmd:'session',
          key:'candidate:'+c.id,
          label:cTitle,
          sub:typeof sbCandidateExcerpt==='function'?sbCandidateExcerpt(c):'',
          timeStr:formatJumpTime(c.created),
          badge:viewUiText('待确认'),
          icon:ICONS.inbox,
          hay:`待确认 ${cTitle} ${c.title||''} ${cGoal}`,
          sortAt:Number(c.created||0),
          archived:Boolean(c.archived_at),
        };
      }),
      ...(data.tasks||[]).filter(t=>scopeFilter(t)).map(t=>{
        const tTitle=_sbDisplayGoalTaskTitle(t,t.title||viewUiText('未命名任务'));
        const tGoal=typeof findGoalTitleForItem==='function'?findGoalTitleForItem(t):'';
        return {
          group:'recent',
          entryKind:'entity',
          entityKey:'task:'+t.id,
          cmd:'session',
          key:'task:'+t.id,
          label:tTitle,
          sub:typeof sbTaskExcerpt==='function'?sbTaskExcerpt(t):'',
          timeStr:formatJumpTime(t.delivered_at||t.updated||t.created),
          badge:t.archived_at?'任务 · 已归档':viewUiText('任务'),
          icon:ICONS.overview,
          hay:`${tTitle} ${t.title||''} ${t.current_title||''} ${tGoal}`,
          sortAt:Number(t.delivered_at||t.updated||t.created||0),
          archived:Boolean(t.archived_at),
        };
      }),
    ].sort((a,b)=>{
      if(a.archived!==b.archived)return a.archived?1:-1;
      return (b.sortAt||0)-(a.sortAt||0);
    });
    return {recentItems,pageItems,actionItems,all:[...pageItems,...actionItems,...recentItems,...schedItems]};
  }
  let debounceTimer=0;
  let reqSeq=0;
  let abortCtrl=null;
  let activeIdx=-1;
  let chatState={query:'',loading:false,items:[],terms:[],total:0,truncated:false,error:''};
  const jumpToken=Symbol('jump');
  modal._jumpToken=jumpToken;
  const cleanup=()=>{
    if(modal.open&&modal._jumpToken===jumpToken){
      modal.addEventListener('close',cleanup,{once:true});
      return;
    }
    if(debounceTimer){clearTimeout(debounceTimer);debounceTimer=0;}
    if(abortCtrl){abortCtrl.abort();abortCtrl=null;}
  };
  modal.addEventListener('close',cleanup,{once:true});

  function renderResults(){
    const queryEl=document.getElementById('jumpQuery');
    const resultsEl=document.getElementById('jumpResults');
    const clearBtnEl=document.getElementById('jumpClearBtn');
    const searchIcoEl=document.getElementById('jumpSearchIco');
    const toolbarMetaEl=document.getElementById('jumpToolbarMeta');
    if(!queryEl||!resultsEl)return;
    const rawQuery=queryEl.value.trim();
    if(clearBtnEl)clearBtnEl.hidden=!queryEl.value;
    if(searchIcoEl)searchIcoEl.classList.toggle('is-loading',Boolean(rawQuery&&chatState.loading));
    const tokens=rawQuery.toLowerCase().split(/\s+/).filter(Boolean);
    const localSets=buildLocalList();

    if(!rawQuery){
      if(toolbarMetaEl)toolbarMetaEl.textContent='最近记录与快捷导航';
      const recentSlice=localSets.recentItems.filter(it=>!it.archived).slice(0,5);
      const pageMap=new Map(localSets.pageItems.map(it=>[it.pageId,it]));
      const pageSlice=idlePageOrder.map(id=>pageMap.get(id)).filter(Boolean).slice(0,6);
      const actionSlice=localSets.actionItems.slice(0,5);
      const secs=[];
      const addSec=(title,items,opts={})=>{
        if(!items.length)return;
        secs.push(`<div class="jump-sec-label"><span>${esc(title)}</span><span class="jump-sec-meta">${items.length}</span></div>`+items.map(it=>renderJumpLocalItem(it,[],opts)).join(''));
      };
      addSec('最近会话',recentSlice);
      addSec('页面导航',pageSlice,{hideBadge:true});
      addSec('快捷操作',actionSlice);
      resultsEl.innerHTML=secs.join('')||'<div class="jump-status-hint jump-empty-card"><span>暂无快捷项</span></div>';
      activeIdx=-1;
      return;
    }

    const chatMatchedKeys=new Set(
      chatState.query===rawQuery
        ?(chatState.items||[]).map(it=>`${it.kind}:${it.id}`)
        :[]
    );
    const localMatched=localSets.all.filter(it=>{
      if(it.entryKind==='entity'&&it.entityKey&&chatMatchedKeys.has(it.entityKey))return false;
      const hayLow=(it.hay||it.label||'').toLowerCase();
      return tokens.every(tok=>hayLow.includes(tok));
    }).slice(0,6);

    const localHtml=localMatched.length
      ?`<div class="jump-sec-label"><span>导航与快捷操作</span><span class="jump-sec-meta">${localMatched.length} 项</span></div>`+
        localMatched.map(it=>renderJumpLocalItem(it,tokens)).join('')
      :'';

    let chatHtml='';
    if(chatState.loading){
      if(toolbarMetaEl)toolbarMetaEl.textContent='检索中…';
      chatHtml=`<div class="jump-sec-label"><span>聊天记录</span><span class="jump-sec-meta">检索中…</span></div>`+renderJumpSkeleton();
    }else if(chatState.error){
      if(toolbarMetaEl)toolbarMetaEl.textContent='检索失败';
      chatHtml=`<div class="jump-sec-label"><span>聊天记录</span></div><div class="jump-status-hint is-error">${esc(chatState.error)}</div>`;
    }else if(chatState.items.length){
      const countText=chatState.truncated?`${chatState.items.length}+ / ${chatState.total} 条`:`${chatState.items.length} 条`;
      if(toolbarMetaEl)toolbarMetaEl.textContent=`命中 ${countText}聊天记录`;
      chatHtml=`<div class="jump-sec-label"><span>聊天记录</span><span class="jump-sec-meta">${esc(countText)}</span></div>`+
        chatState.items.map(it=>renderJumpChatItem(it,chatState.terms,searchScope)).join('');
    }else{
      const canSwitchAll=Boolean(hasActiveLine&&searchScope==='line');
      const switchBtnHtml=canSwitchAll
        ?'<button type="button" class="jump-empty-action" data-jump-scope-switch="all">切换到全部项目搜索</button>'
        :'';
      if(localMatched.length){
        if(toolbarMetaEl)toolbarMetaEl.textContent=`命中 ${localMatched.length} 个快捷项`;
        const emptyTip=canSwitchAll?'当前项目下无匹配聊天记录':'未找到匹配的聊天记录';
        chatHtml=`<div class="jump-sec-label"><span>聊天记录</span><span class="jump-sec-meta">0 条</span></div><div class="jump-status-hint jump-empty-card is-compact"><span class="jump-empty-msg">${emptyTip}</span>${switchBtnHtml}</div>`;
      }else{
        if(toolbarMetaEl)toolbarMetaEl.textContent='0 条结果';
        const emptyMsg=canSwitchAll?'当前项目下没有匹配结果':'未找到匹配的聊天记录或快捷项';
        chatHtml=`<div class="jump-status-hint jump-empty-card"><span class="jump-empty-ico" aria-hidden="true">${ICONS.search}</span><span class="jump-empty-msg">${emptyMsg}</span>${switchBtnHtml}</div>`;
      }
    }

    resultsEl.innerHTML=localHtml+chatHtml;
    const btns=Array.from(resultsEl.querySelectorAll('button[data-cmd]'));
    if(btns.length){
      activeIdx=0;
      btns[0].classList.add('is-jump-active');
    }else{
      activeIdx=-1;
    }
  }

  function scheduleChatSearch(immediate=false){
    const queryEl=document.getElementById('jumpQuery');
    if(!queryEl)return;
    const rawQuery=queryEl.value.trim();
    activeIdx=-1;
    if(debounceTimer){clearTimeout(debounceTimer);debounceTimer=0;}
    if(abortCtrl){abortCtrl.abort();abortCtrl=null;}
    const seq=++reqSeq;
    if(!rawQuery){
      chatState={query:'',loading:false,items:[],terms:[],total:0,truncated:false,error:''};
      renderResults();
      return;
    }
    chatState={query:rawQuery,loading:true,items:[],terms:[],total:0,truncated:false,error:''};
    renderResults();
    const runFetch=async()=>{
      if(seq!==reqSeq||!modal.open)return;
      abortCtrl=new AbortController();
      const scopeLine=(hasActiveLine&&searchScope==='line')?line:'';
      const params=new URLSearchParams({q:rawQuery,limit:'20',include_archived:'1'});
      if(scopeLine)params.set('line',scopeLine);
      try{
        const res=await api('/api/search/chats?'+params.toString(),undefined,{signal:abortCtrl.signal});
        if(seq!==reqSeq||!modal.open)return;
        chatState={
          query:rawQuery,
          loading:false,
          items:Array.isArray(res?.items)?res.items:[],
          terms:Array.isArray(res?.terms)?res.terms:[],
          total:Number(res?.total||0),
          truncated:Boolean(res?.truncated),
          error:'',
        };
        renderResults();
      }catch(err){
        if(err?.name==='AbortError'||seq!==reqSeq||!modal.open)return;
        chatState={
          query:rawQuery,
          loading:false,
          items:[],
          terms:[],
          total:0,
          truncated:false,
          error:'聊天记录检索失败，请稍后重试',
        };
        renderResults();
      }
    };
    if(immediate)runFetch();
    else debounceTimer=setTimeout(runFetch,160);
  }

  const queryEl=$('#jumpQuery');
  const clearBtnEl=document.getElementById('jumpClearBtn');
  const scopeBar=document.querySelector('#modalBody .jump-scope-bar');
  const resultsEl=document.getElementById('jumpResults');
  if(scopeBar){
    scopeBar.addEventListener('click',e=>{
      const btn=e.target?.closest?.('[data-jump-scope]');
      if(!btn)return;
      const next=btn.dataset.jumpScope==='all'?'all':'line';
      if(next===searchScope)return;
      searchScope=next;
      for(const b of scopeBar.querySelectorAll('[data-jump-scope]')){
        b.classList.toggle('is-active',b.dataset.jumpScope===searchScope);
      }
      scheduleChatSearch(true);
      queryEl?.focus();
    });
  }
  if(clearBtnEl){
    clearBtnEl.addEventListener('click',()=>{
      queryEl.value='';
      scheduleChatSearch(true);
      queryEl.focus();
    });
  }
  let lastPtrX=-1,lastPtrY=-1;
  if(resultsEl){
    resultsEl.addEventListener('mousemove',e=>{
      if(e.clientX===lastPtrX&&e.clientY===lastPtrY)return;
      lastPtrX=e.clientX;
      lastPtrY=e.clientY;
      const btn=e.target?.closest?.('button[data-cmd]');
      if(!btn)return;
      const btns=Array.from(resultsEl.querySelectorAll('button[data-cmd]'));
      const idx=btns.indexOf(btn);
      if(idx>=0&&idx!==activeIdx){
        activeIdx=idx;
        btns.forEach((b,i)=>b.classList.toggle('is-jump-active',i===activeIdx));
      }
    });
    resultsEl.addEventListener('click',e=>{
      const sw=e.target?.closest?.('[data-jump-scope-switch="all"]');
      if(!sw)return;
      searchScope='all';
      if(scopeBar){
        for(const b of scopeBar.querySelectorAll('[data-jump-scope]')){
          b.classList.toggle('is-active',b.dataset.jumpScope==='all');
        }
      }
      scheduleChatSearch(true);
      queryEl?.focus();
    });
  }
  queryEl.oninput=()=>scheduleChatSearch(false);
  queryEl.addEventListener('keydown',e=>{
    if(e.isComposing||(typeof isImeEnter==='function'&&isImeEnter(e)))return;
    const resBox=document.getElementById('jumpResults');
    const btns=resBox?Array.from(resBox.querySelectorAll('button[data-cmd]')):[];
    if(e.key==='ArrowDown'){
      if(!btns.length)return;
      e.preventDefault();
      activeIdx=(activeIdx+1)%btns.length;
      btns.forEach((b,i)=>b.classList.toggle('is-jump-active',i===activeIdx));
      btns[activeIdx].scrollIntoView({block:'nearest'});
    }else if(e.key==='ArrowUp'){
      if(!btns.length)return;
      e.preventDefault();
      activeIdx=activeIdx<=0?(btns.length-1):(activeIdx-1);
      btns.forEach((b,i)=>b.classList.toggle('is-jump-active',i===activeIdx));
      btns[activeIdx].scrollIntoView({block:'nearest'});
    }else if(e.key==='Enter'){
      const target=(activeIdx>=0&&btns[activeIdx])?btns[activeIdx]:btns[0];
      if(target){
        e.preventDefault();
        target.click();
      }
    }
  });
  renderResults();
  queryEl.focus();
}
function assignment(goal=null,presetAgent=''){
  const saved=!goal&&JSON.parse(sessionStorage.getItem('candidateDraft')||'null')||{};
  draftKey=saved.request_id||crypto.randomUUID();
  const fields=select('组织线','line',linePairs())+select('所属目标','goal',[])+select('执行者','agent',agentPairs)+select('验收者','reviewer',agentPairs)+select('授权交付目标','target',[]);
  show('交办新事项',`<form id="assignform" class="assign-cols"><section class="assign-left"><strong class="step-tag">第 1 步 · 告诉我你想完成什么</strong>
    ${field('交办内容或原文','body',saved.body||'',true)}${select('交付流程','flow',Object.entries(flows))}
    <details><summary>调整组织线、目标与执行范围</summary><div class="scope-fields">${fields}</div></details>
    <button type="button" class="mobile-only primary" data-cmd="assignnext">${viewUiText('下一步')}：核对范围 →</button></section>
    <section class="assign-right"><strong class="step-tag">第 2 步 · 核对派工确认单</strong><div class="focus-stage">
    <div id="assignScope" class="marks"></div>${field('任务名称','title',saved.title||'',false,false)}
    ${field('验收条件','criteria',saved.criteria||'',true,false)}<div id="assignFacts"></div></div>
    <details><summary>记录我的预判（可选）</summary>${select('预计验收','prediction',[['',viewUiText('跳过')],['一次通过','一次通过'],['需要返工','需要返工']])}${field('我关注的信号','signal','',false,false)}</details>
    <div class="form-actions"><button class="primary btn-hero" value="run">确认并立即派工</button><button value="draft">加入待确认</button><button type="button" class="mobile-only subtle" data-cmd="assignback">返回修改</button></div></section></form>`);
  modal.classList.add('assign-mode');
  const f=$('#assignform'),e=f.elements;
  setVal('line',goal?.line||saved.line||line||data.lines[0].id);
  const initFlow=presetAgent==='local'?'archive':(saved.flow||'brief');
  const initAgent=presetAgent&&presetAgent!=='local'?presetAgent:(saved.agent||'auto');
  setVal('flow',initFlow);setVal('agent',initAgent);setVal('reviewer',saved.reviewer||'auto');
  const criteria={quick:'简洁直接回应即可',brief:'完整回应交办内容，注明依据和待验证事项',research:'列出调研结论、依据及待核实事项',build:'按交办范围提供改动和可验证的测试依据',archive:'逐字保留原文并校验内容摘要'};
  function related(){
    e.goal.innerHTML=options([['','独立任务'],...data.goals.filter(g=>g.line===e.line.value).map(g=>[g.id,g.title])]);
    e.target.innerHTML=options([['','本工作台'],...data.targets.filter(t=>t.line===e.line.value).map(t=>[t.id,t.name])]);
    if(typeof syncAllApPickers==='function')syncAllApPickers(modal);
  }
  related();setVal('goal',goal?.id||saved.goal||'');setVal('target',saved.target||'');
  function preview(){
    e.title.placeholder=e.body.value.trim().split('\n')[0].slice(0,80)||'根据描述拟题，可调整';
    e.criteria.placeholder=criteria[e.flow.value];
    e.criteria.disabled=e.flow.value==='archive';
    $('#assignScope').innerHTML=org(e.line.value)+pill(flows[e.flow.value]);
    $('#assignFacts').innerHTML=hint((e.flow.value==='archive'?'本机执行与校验':names[e.agent.value]+' 执行 · '+names[e.reviewer.value]+' 验收')+' · 交付至 '+targetName(e.target.value));
  }
  f.oninput=ev=>{if(ev.target===e.line)related();preview();sessionStorage.setItem('candidateDraft',JSON.stringify({...Object.fromEntries(new FormData(f)),request_id:draftKey}));};
  preview();e.body.focus();
}

let _apTipTarget=null,_apTipTimer=0,_apTipLastHide=0,_apTipLastGroup='',_apTipMoveX=0,_apTipMoveY=0,_apCardTarget=null,_apTipsReady=false;
function _apTipGroupOf(el){
  if(!el||el.classList?.contains('ap-resize-handle'))return '';
  const grpMap=[
    ['.sb-rail','sb-rail'],
    ['.bot-group-rail','bot-group-rail'],
    ['#appTitlebar','titlebar'],
    ['.topbar','topbar'],
    ['.sb-sec-acts','sb-sec'],
    ['.sb-org-acts','sb-org'],
    ['.sb-row-acts','sb-row'],
    ['.briefing-head-acts','brief-head'],
    ['.session-msg-actions','msg-acts'],
    ['.cf-prior-actions','prior-acts'],
    ['#officeZoomHud','zoom-hud'],
    ['.composer-bar','composer'],
    ['.omni-bar','omni'],
  ];
  for(const [sel,name] of grpMap){
    const bar=el.closest?.(sel);
    if(bar)return name;
  }
  return '';
}
function hideApActionTooltip(){
  const prev=_apTipTarget;
  if(_apTipTimer){clearTimeout(_apTipTimer);_apTipTimer=0;}
  _apTipTarget=null;
  if(typeof document==='undefined')return;
  const el=document.getElementById('apTooltip');
  if(el){
    const wasOpen=el.classList.contains('is-open');
    el.classList.remove('is-open');
    if(wasOpen){
      _apTipLastHide=Date.now();
      _apTipLastGroup=_apTipGroupOf(prev);
    }
  }
}
function hideApPreviewCard(){
  _apCardTarget=null;
  if(typeof document==='undefined')return;
  const el=document.getElementById('apPreviewCard');
  if(el)el.classList.remove('is-open');
}
function hideApTooltip(opts={}){
  hideApActionTooltip();
  hideApPreviewCard();
  if(!opts?.preserveBotHover&&typeof hideBotHoverCard==='function')hideBotHoverCard(true);
  if(typeof hideTurnDotCard==='function')hideTurnDotCard();
}
function reconcileApTooltipsAfterRender(){
  if(_apTipTarget&&(!_apTipTarget.isConnected||!(_apTipTarget.matches?.(':hover')||_apTipTarget.matches?.(':focus-visible')))){
    hideApActionTooltip();
  }
  if(_apCardTarget&&(!_apCardTarget.isConnected||!(_apCardTarget.closest?.('.sb-tree-row, .bot-matter-row, .bot-recent-row')?.matches?.(':hover')||_apCardTarget.matches?.(':hover')||_apCardTarget.matches?.(':focus-visible')))){
    hideApPreviewCard();
  }
  if(typeof syncBotHoverCardOnRender==='function')syncBotHoverCardOnRender();
}
function _splitTooltipKbd(raw){
  const s=String(raw||'').trim();
  const m=s.match(/^(.*?)\s*\(([^()]{1,6})\)\s*$/);
  if(!m)return {text:s,kbd:''};
  const k=m[2].trim();
  if(/^(?:[⌘⌥⇧A-Z0-9+\-\[\]↵\/]{1,5}|Esc|Tab)$/i.test(k)){
    return {text:m[1].trim(),kbd:k};
  }
  return {text:s,kbd:''};
}
function _ensureTipLayer(id,cls){
  let el=document.getElementById(id);
  const openDlg=document.querySelector('dialog[open]');
  const fsEl=document.fullscreenElement;
  const mount=fsEl||openDlg||document.body;
  if(!el){
    el=document.createElement('div');
    el.id=id;
    el.className=cls;
    el.setAttribute('role','tooltip');
  }
  if(el.parentNode!==mount)mount.appendChild(el);
  return el;
}
function _ensureApCardEl(){return _ensureTipLayer('apPreviewCard','ap-tooltip is-card');}
function _ensureApTipEl(){return _ensureTipLayer('apTooltip','ap-tooltip is-action');}
function _isApTipDark(target){
  if(typeof document==='undefined')return false;
  if(document.documentElement.dataset.theme==='dark')return true;
  if(document.body?.classList?.contains('skin-codex'))return true;
  return Boolean(target?.closest?.('.skin-codex, .theme-atc, .office-page.is-fullscreen'));
}
function formatPreviewUpdatedTime(ts,fallbackAge=''){
  const isEn=typeof ApliotI18n!=='undefined'&&ApliotI18n.getLocale?.()==='en';
  const n=Number(ts||0);
  if(Number.isFinite(n)&&n>0){
    const d=new Date(n*1000);
    if(!Number.isNaN(d.getTime())){
      const now=new Date();
      const startOf=x=>new Date(x.getFullYear(),x.getMonth(),x.getDate()).getTime();
      const dayDiff=Math.round((startOf(now)-startOf(d))/86400000);
      const timeStr=isEn
        ?d.toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit',hour12:true})
        :d.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false});
      if(dayDiff===0)return (isEn?'Updated ':'更新于 ')+timeStr;
      if(dayDiff===1)return (isEn?'Updated Yesterday ':'更新于 昨天 ')+timeStr;
      if(d.getFullYear()===now.getFullYear()){
        return isEn
          ?'Updated '+d.toLocaleString('en-US',{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',hour12:true})
          :`更新于 ${d.getMonth()+1}月${d.getDate()}日 ${timeStr}`;
      }
      return isEn
        ?'Updated '+d.toLocaleString('en-US',{year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit',hour12:true})
        :`更新于 ${d.getFullYear()}/${d.getMonth()+1}/${d.getDate()} ${timeStr}`;
    }
  }
  const age=String(fallbackAge||'').trim();
  return age?((isEn?'Updated ':'更新于 ')+age):'';
}
function _previewCardStatusIcon(tone){
  if(tone==='ok')return ICONS.check;
  if(tone==='paused')return ICONS.pause;
  if(tone==='chat')return ICONS.chat;
  if(tone==='archived')return ICONS.archive;
  return sbStatusIcon(tone)||ICONS.clock;
}
function showApPreviewCardFor(target){
  if(typeof document==='undefined'||!target||!target.isConnected)return;
  if(document.getElementById('apPopover')){hideApPreviewCard();return;}
  const rawTip=String(target.dataset.tip||'').trim();
  if(!rawTip){hideApPreviewCard();return;}
  const el=_ensureApCardEl();
  el.className=`ap-tooltip is-card ${_isApTipDark(target)?'is-dark':'is-light'}`;
  const meta=String(target.dataset.tipMeta||'').trim();
  const ts=String(target.dataset.tipTs||'').trim();
  const age=String(target.dataset.tipAge||'').trim();
  const st=String(target.dataset.tipStatus||'').trim();
  const tone=String(target.dataset.tipTone||'run').trim();
  const snippet=String(target.dataset.tipSnippet||'').trim();
  const goal=String(target.dataset.tipGoal||'').trim();
  const updatedLabel=formatPreviewUpdatedTime(ts,age);
  const statusIco=_previewCardStatusIcon(tone);
  const rowsHtml=[
    goal?`<div class="ap-tip-card-row ap-tip-card-goal"><span class="ap-tip-card-ico" aria-hidden="true">${ICONS.target}</span><span class="ap-tip-card-val">所属专项：${esc(goal)}</span></div>`:'',
    `<div class="ap-tip-card-row"><span class="ap-tip-card-ico" aria-hidden="true">${ICONS.folder}</span><span class="ap-tip-card-val truncate">${esc(meta||'Veeco')}</span></div>`,
    updatedLabel?`<div class="ap-tip-card-row"><span class="ap-tip-card-ico" aria-hidden="true">${ICONS.clock}</span><span class="ap-tip-card-val">${esc(updatedLabel)}</span></div>`:'',
    st?`<div class="ap-tip-card-row is-status is-tone-${esc(tone)}"><span class="ap-tip-card-ico" aria-hidden="true">${statusIco}</span><span class="ap-tip-card-val">${esc(st)}</span></div>`:'',
  ].filter(Boolean).join('');
  const snippetHtml=snippet?`<div class="ap-tip-card-snippet">${esc(snippet)}</div>`:'';
  el.innerHTML=`<div class="ap-tip-card-title">${esc(rawTip)}</div>${snippetHtml}<div class="ap-tip-card-rows">${rowsHtml}</div>`;
  el.style.left='-9999px';
  el.style.top='-9999px';
  el.classList.add('is-open');
  const tr=zoomedRect(target);
  const er=zoomedRect(el);
  const ew=el.offsetWidth||er.width;
  const eh=el.offsetHeight||er.height;
  const {w:vw,h:vh}=zoomedViewport();
  let left,top;
  if(target.dataset.tipPos==='bottom'||target.closest('#appTitlebar')){
    left=tr.right-ew;
    top=tr.bottom+8;
    left=Math.max(8,Math.min(vw-ew-8,left));
    top=Math.max(8,Math.min(top,vh-eh-8));
  }else if(target.dataset.tipPos==='left'||target.closest('.bot-v4-rail')){
    const railEl=target.closest('.bot-v4-rail');
    const rail=railEl?zoomedRect(railEl):null;
    left=(rail?rail.left:tr.left)-ew-10;
    top=tr.top-6;
    if(left<8)left=Math.min(vw-ew-8,(rail?rail.right:tr.right)+10);
    top=Math.max(8,Math.min(top,vh-eh-8));
  }else{
    const sbEl=target.closest('.sidebar');
    const sb=sbEl?zoomedRect(sbEl):null;
    left=(sb?sb.right:tr.right)+10;
    top=tr.top-6;
    if(left+ew>vw-8)left=Math.max(8,tr.left-ew-10);
    top=Math.max(8,Math.min(top,vh-eh-8));
  }
  el.style.left=Math.round(left)+'px';
  el.style.top=Math.round(top)+'px';
  _apCardTarget=target;
}
function showApTooltipFor(target){
  if(typeof document==='undefined'||!target||!target.isConnected)return;
  const openPop=document.getElementById('apPopover');
  if(openPop&&!openPop.contains(target)){hideApActionTooltip();return;}
  if(target.hasAttribute('title')){
    const tVal=target.getAttribute('title')||'';
    if(tVal&&!target.dataset.tip)target.dataset.tip=tVal;
    target.removeAttribute('title');
  }
  const rawTip=String(target.dataset.tip||'').trim();
  if(!rawTip){hideApActionTooltip();return;}
  if(target.dataset.tipCard==='1'){showApPreviewCardFor(target);return;}
  const el=_ensureApTipEl();
  el.className=`ap-tooltip is-action ${_isApTipDark(target)?'is-dark':'is-light'}${target.dataset.tipWrap==='1'?' is-wrap':''}`;
  const parsed=_splitTooltipKbd(rawTip);
  el.innerHTML=`<span class="ap-tip-text">${esc(parsed.text)}</span>${parsed.kbd?`<kbd class="ap-tip-kbd">${esc(parsed.kbd)}</kbd>`:''}`;

  el.style.left='-9999px';
  el.style.top='-9999px';
  el.classList.add('is-open');

  const tr=zoomedRect(target);
  const er=zoomedRect(el);
  const {w:vw,h:vh}=zoomedViewport();
  let left=0,top=0;
  let pos=String(target.dataset.tipPos||'').trim();
  if(!pos){
    if(target.closest('.sb-rail,.bot-group-rail'))pos='right';
    else if(target.closest('.sb-row-act,.sb-org-act'))pos='top';
    else if(target.closest('#officeZoomHud,.sb-footer,#officeOmniDock,.composer-bar'))pos='top';
    else if(target.closest('#appTitlebar,.topbar,.office-fs-bar,.sb-quick-actions'))pos='bottom';
    else pos='top';
  }
  if(pos==='right'){
    const botRail=target.closest('.bot-group-rail');
    const railRight=botRail?zoomedRect(botRail).right:0;
    left=botRail?Math.max(tr.right+10,railRight+8):tr.right+8;
    top=tr.top+(tr.height-er.height)/2;
    if(left+er.width>vw-8)left=tr.left-er.width-8;
  }else if(pos==='left'){
    left=tr.left-er.width-8;
    top=tr.top+(tr.height-er.height)/2;
    if(left<8)left=tr.right+8;
  }else if(pos==='bottom'){
    left=tr.left+(tr.width-er.width)/2;
    top=tr.bottom+8;
    if(top+er.height>vh-8)top=tr.top-er.height-8;
  }else{
    left=tr.left+(tr.width-er.width)/2;
    top=tr.top-er.height-8;
    if(top<8)top=tr.bottom+8;
  }
  left=Math.max(8,Math.min(left,vw-er.width-8));
  if(target.closest('.sb-row-act,.sb-org-act')){
    const sbEl=target.closest('.sidebar');
    const sb=sbEl?zoomedRect(sbEl):null;
    if(sb)left=Math.max(8,Math.min(left,sb.right-er.width-4));
  }
  top=Math.max(8,Math.min(top,vh-er.height-8));
  el.style.left=Math.round(left)+'px';
  el.style.top=Math.round(top)+'px';
  _apTipTarget=target;
}
function _apTipDelayFor(hit){
  if(hit.closest?.('#apPopover'))return 140;
  if(hit.classList?.contains('ap-resize-handle'))return 650;
  const grp=_apTipGroupOf(hit);
  if(grp==='bot-group-rail'){
    return (grp===_apTipLastGroup&&(Date.now()-_apTipLastHide)<240)?100:180;
  }
  if(grp&&grp===_apTipLastGroup&&(Date.now()-_apTipLastHide)<200)return 160;
  return 450;
}
function initApTooltips(){
  if(typeof document==='undefined'||_apTipsReady)return;
  _apTipsReady=true;
  let _suppressedTipSig='';
  let _suppressedTipCmdKey='';
  let _suppressedClickX=-9999;
  let _suppressedClickY=-9999;
  const tipSigOf=el=>el?`${el.dataset?.cmd||''}|${el.dataset?.key||''}|${el.dataset?.tip||''}`:'';
  const tipCmdKeyOf=el=>(el&&el.dataset?.cmd)?`${el.dataset.cmd}|${el.dataset.key||''}`:'';
  const pickActionTarget=el=>{
    const hit=el?.closest?.('[data-tip]:not([data-tip-card="1"]),[title]:not([data-tip-card="1"])');
    if(!hit)return null;
    if(hit.hasAttribute('title')){
      const v=hit.getAttribute('title')||'';
      if(v&&!hit.dataset.tip)hit.dataset.tip=v;
      hit.removeAttribute('title');
    }
    return String(hit.dataset.tip||'').trim()?hit:null;
  };
  document.addEventListener('pointerover',e=>{
    if(e.pointerType&&e.pointerType!=='mouse')return;
    const botRailBtn=e.target?.closest?.('.bot-avatar-btn[data-bot-tip-id]');
    if(botRailBtn&&typeof handleBotRailPointerOver==='function'){
      hideApActionTooltip();
      hideApPreviewCard();
      handleBotRailPointerOver(botRailBtn,e);
      return;
    }
    const row=e.target?.closest?.('.sb-tree-row, .bot-matter-row, .bot-recent-row');
    const cardHost=row?.matches?.('[data-tip-card="1"]')
      ?row
      :(row?.querySelector?.('[data-tip-card="1"]')||e.target?.closest?.('[data-tip-card="1"]')||null);
    if(cardHost){
      if(cardHost!==_apCardTarget||!document.getElementById('apPreviewCard')?.classList.contains('is-open')){
        showApPreviewCardFor(cardHost);
      }
    }else if(_apCardTarget){
      hideApPreviewCard();
    }

    const hit=pickActionTarget(e.target);
    if(!hit){
      if(_apTipTarget&&!_apTipTarget.contains(e.target))hideApActionTooltip();
      _suppressedTipSig='';
      _suppressedTipCmdKey='';
      return;
    }
    if(_suppressedTipSig&&tipSigOf(hit)===_suppressedTipSig)return;
    const hitCmdKey=tipCmdKeyOf(hit);
    if(_suppressedTipCmdKey&&hitCmdKey===_suppressedTipCmdKey&&Math.hypot(e.clientX-_suppressedClickX,e.clientY-_suppressedClickY)<6){
      return;
    }
    _suppressedTipSig='';
    _suppressedTipCmdKey='';
    if(hit===_apTipTarget&&document.getElementById('apTooltip')?.classList.contains('is-open'))return;
    hideApActionTooltip();
    const delay=_apTipDelayFor(hit);
    _apTipTarget=hit;
    _apTipMoveX=e.clientX;
    _apTipMoveY=e.clientY;
    _apTipTimer=setTimeout(()=>{
      _apTipTimer=0;
      if(_apTipTarget===hit&&hit.isConnected)showApTooltipFor(hit);
    },delay);
  });
  document.addEventListener('pointermove',e=>{
    if(e.pointerType&&e.pointerType!=='mouse')return;
    if(_apTipTimer&&_apTipTarget&&_apTipTarget.classList?.contains('ap-resize-handle')){
      if(Math.hypot(e.clientX-_apTipMoveX,e.clientY-_apTipMoveY)>6){
        const hit=_apTipTarget;
        _apTipMoveX=e.clientX;
        _apTipMoveY=e.clientY;
        clearTimeout(_apTipTimer);
        _apTipTimer=setTimeout(()=>{
          _apTipTimer=0;
          if(_apTipTarget===hit)showApTooltipFor(hit);
        },650);
      }
    }
  },{passive:true});
  document.addEventListener('pointerout',e=>{
    const rel=e.relatedTarget;
    const botRailBtn=e.target?.closest?.('.bot-avatar-btn[data-bot-tip-id]');
    if(botRailBtn&&typeof handleBotRailPointerOut==='function'){
      handleBotRailPointerOut(botRailBtn,rel);
    }
    if(_apCardTarget){
      const hostWrap=_apCardTarget.closest('.sb-tree-row, .bot-matter-row, .bot-recent-row')||_apCardTarget;
      const relWrap=rel?.closest?.('.sb-tree-row, .bot-matter-row, .bot-recent-row')||null;
      if(!(rel&&(hostWrap.contains(rel)||relWrap===hostWrap)))hideApPreviewCard();
    }
    if(_apTipTarget){
      if(!(rel&&(_apTipTarget.contains(rel)||pickActionTarget(rel)===_apTipTarget))){
        hideApActionTooltip();
      }
    }
  });
  document.addEventListener('focusin',e=>{
    if(!e.target?.matches?.(':focus-visible'))return;
    const botRailBtn=e.target?.closest?.('.bot-avatar-btn[data-bot-tip-id]');
    if(botRailBtn&&typeof showBotHoverCardFor==='function'){showBotHoverCardFor(botRailBtn);return;}
    const cardHit=e.target?.closest?.('[data-tip-card="1"]');
    if(cardHit){showApPreviewCardFor(cardHit);return;}
    const hit=pickActionTarget(e.target);
    if(hit)showApTooltipFor(hit);
  });
  document.addEventListener('focusout',e=>{
    if(e.relatedTarget&&e.relatedTarget.closest?.('#apBotHoverCard'))return;
    const keepBotHover=Boolean(
      typeof isBotHoverCardPointerActive==='function'&&isBotHoverCardPointerActive()
      &&!e.target?.closest?.('.bot-avatar-btn[data-bot-tip-id],#apBotHoverCard')
    );
    hideApTooltip({preserveBotHover:keepBotHover});
  });
  document.addEventListener('pointerdown',e=>{
    if(e.target?.closest?.('#apBotHoverCard'))return;
    const botBtn=e.target?.closest?.('.bot-avatar-btn[data-bot-tip-id]');
    if(botBtn&&typeof suppressBotHoverOnPointerDown==='function'){
      suppressBotHoverOnPointerDown(botBtn,e);
    }
    const hit=pickActionTarget(e.target);
    _suppressedTipSig=hit?tipSigOf(hit):'';
    _suppressedTipCmdKey=hit?tipCmdKeyOf(hit):'';
    _suppressedClickX=e.clientX;
    _suppressedClickY=e.clientY;
    hideApTooltip();
  },true);
  document.addEventListener('scroll',e=>{
    const sc=e.target;
    const isDocScroll=(sc===document||sc===document.documentElement||sc===document.body);
    if(_apTipTarget&&(isDocScroll||(sc?.contains&&sc.contains(_apTipTarget)))){
      hideApActionTooltip();
    }
    if(_apCardTarget&&(isDocScroll||(sc?.contains&&sc.contains(_apCardTarget)))){
      hideApPreviewCard();
    }
    if(typeof _getBotHoverTriggerEl==='function'&&typeof hideBotHoverCard==='function'){
      const bt=_getBotHoverTriggerEl();
      if(bt&&(isDocScroll||(sc?.contains&&sc.contains(bt)&&!sc.closest?.('#apBotHoverCard')))){
        hideBotHoverCard(true);
      }
    }
    if(!e.target?.classList?.contains?.('ap-turn-rail-track')&&typeof hideTurnDotCard==='function')hideTurnDotCard();
  },true);
  document.addEventListener('keydown',e=>{if(e.key==='Escape')hideApTooltip();});
  window.addEventListener('blur',()=>hideApTooltip());
}
const _NON_URL_FILE_EXT_RE=/\.(?:py|js|mjs|cjs|ts|tsx|jsx|txt|md|markdown|json|jsonl|csv|tsv|xlsx|xls|html|htm|css|scss|less|png|jpe?g|gif|webp|svg|ico|pdf|zip|tar|gz|log|sql|sh|zsh|bash|swift|go|rs|java|kt|c|cc|cpp|h|hpp|yaml|yml|toml|ini|conf|lock|env)$/i;
function parseOmniboxUrl(raw){
  const s=String(raw||'').trim();
  if(!s||/\s/.test(s))return '';
  if(/^https?:\/\/.+/i.test(s))return s;
  const hostPath=s.split(/[/?#]/,1)[0].toLowerCase();
  if(/^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(:\d{1,5})?$/.test(hostPath))return 'http://'+s;
  if(_NON_URL_FILE_EXT_RE.test(hostPath))return '';
  if(/^(?:[a-z0-9-]+\.)+[a-z]{2,12}(?::\d{1,5})?$/i.test(hostPath))return 'https://'+s;
  return '';
}
function syncContextSideTabsDom(){
  if(typeof document==='undefined')return;
  const panel=document.getElementById('contextSidePanel');
  const ws=document.getElementById('workspace');
  const homePane=document.getElementById('ctxPaneHome');
  const browserPane=document.getElementById('ctxPaneBrowser');
  const filePane=document.getElementById('ctxPaneFile');
  const reviewPane=document.getElementById('ctxPaneReview');
  const open=Boolean(panel&&!panel.hidden);
  const prevOpen=Boolean(ws?.classList?.contains('has-ctx-panel'));
  const prevBrowser=Boolean(ws?.classList?.contains('has-ctx-browser'));
  const nextBrowser=open&&ctxPanelMode==='browser';
  const nextFile=open&&ctxPanelMode==='file';
  if(ws){
    ws.classList.toggle('has-ctx-panel',open);
    ws.classList.toggle('has-ctx-browser',nextBrowser);
    ws.classList.toggle('has-ctx-file',nextFile);
  }
  if(panel){
    panel.classList.toggle('is-browser-mode',nextBrowser);
    panel.classList.toggle('is-file-mode',nextFile);
  }
  const handle=document.getElementById('ctxResizeHandle');
  if(handle)handle.dataset.resizePane=(ctxPanelMode==='browser')?'ctxBrowser':(ctxPanelMode==='file'?'ctxFile':'ctx');
  if(homePane)homePane.hidden=(ctxPanelMode!=='home');
  if(browserPane)browserPane.hidden=(ctxPanelMode!=='browser');
  if(filePane)filePane.hidden=(ctxPanelMode!=='file');
  if(reviewPane)reviewPane.hidden=(ctxPanelMode!=='review');
  if((prevOpen!==open||prevBrowser!==nextBrowser)&&typeof data!=='undefined'&&data&&!$('#appTitlebar')?.hidden&&typeof renderAppTitlebar==='function'){
    renderAppTitlebar();
  }
}
function refreshContextSideHead(force=false){
  if(typeof document==='undefined')return;
  const slotEl=document.getElementById('tbCtxSlot');
  if(!slotEl)return;
  const mob=typeof isMobileViewport==='function'&&isMobileViewport();
  const show=Boolean(typeof data!=='undefined'&&data&&!mob&&isCtxPanelOpen()&&ctxPanelMode!=='browser');
  if(!show){
    slotEl.hidden=true;
    if(slotEl.innerHTML)slotEl.innerHTML='';
    _ctxHeadCache='';
    return;
  }
  slotEl.hidden=false;
  const ctxLine=resolveActiveProjectLine();
  const nextHtml=renderContextSideHeadHtml(ctxLine);
  if(force||_ctxHeadCache!==nextHtml||!slotEl.firstChild){
    _ctxHeadCache=nextHtml;
    slotEl.innerHTML=nextHtml;
  }
}
function setCtxPanelMode(mode){
  const next=(mode==='browser'&&ctxBrowserOpen)?'browser'
    :(mode==='review'&&ctxReviewState)?'review'
    :(mode==='file'&&ctxFilePreview)?'file'
    :'home';
  const prev=ctxPanelMode;
  ctxPanelMode=next;
  if(prev==='browser'&&next!=='browser'&&typeof detachBrowserLiveStream==='function')detachBrowserLiveStream();
  syncContextSideTabsDom();
  if(typeof applySavedPaneWidths==='function')applySavedPaneWidths();
  refreshContextSideHead();
  if(next==='home'){
    refreshContextSideDynamic();
  }else if(next==='browser'&&prev!=='browser'&&typeof resumeInlineBrowserView==='function'){
    resumeInlineBrowserView();
  }else if(next==='review'&&typeof renderCtxReviewPane==='function'){
    renderCtxReviewPane();
  }
}
function closeCtxPaneTab(tabKind){
  if(typeof setCtxMaximized==='function')setCtxMaximized(false);
  if(tabKind==='browser'){
    ctxBrowserOpen=false;
    if(typeof detachBrowserLiveStream==='function')detachBrowserLiveStream();
    if(ctxPanelMode==='browser')setCtxPanelMode(ctxReviewState?'review':(ctxFilePreview?'file':'home'));
    else refreshContextSideHead();
  }else if(tabKind==='review'){
    ctxReviewState=null;
    const revPane=document.getElementById('ctxPaneReview');
    if(revPane)revPane.innerHTML='';
    if(ctxPanelMode==='review')setCtxPanelMode(ctxFilePreview?'file':(ctxBrowserOpen?'browser':'home'));
    else refreshContextSideHead();
  }else if(tabKind==='file'){
    ctxFilePreview=null;
    const filePane=document.getElementById('ctxPaneFile');
    if(filePane)filePane.innerHTML='';
    if(ctxPanelMode==='file')setCtxPanelMode(ctxReviewState?'review':(ctxBrowserOpen?'browser':'home'));
    else refreshContextSideHead();
  }
}
function renderContextSideHeadHtml(ctxLine){
  const activeObj=ctxLine?(data?.lines||[]).find(l=>l.id===ctxLine):null;
  const ctx=activeObj?.context||{};
  const title=ctxLine?lineName(ctxLine):viewUiText('全部项目');
  const branchBadge=ctx.root_path
    ?(ctx.path_exists
      ?(ctx.git_branch?`<span class="ctx-pill" data-tip="${esc('Git 分支：'+ctx.git_branch)}" data-tip-pos="bottom">${ICONS.branch}<span class="ctx-pill-txt truncate">${esc(ctx.git_branch)}</span></span>`:'')
      :'<span class="ctx-pill is-warn"><span class="ctx-pill-txt">目录不可达</span></span>')
    :'';
  let browserTitle=viewUiText('浏览器');
  let browserRunning=false;
  if(ctxBrowserOpen&&typeof currentLiveSlotMeta==='function'){
    const meta=currentLiveSlotMeta();
    if(meta){
      browserRunning=Boolean(meta.running);
      const tab=meta.tabs?.find(t=>t.id===meta.active_tab_id)||meta.tabs?.[0];
      const rawT=String(tab?.title||'').trim();
      if(rawT&&rawT!=='about:blank'&&rawT!=='新标签页')browserTitle=rawT;
    }
  }
  const singleTab=!ctxBrowserOpen&&!ctxFilePreview&&!ctxReviewState;
  const homeTab=`<button type="button" class="ctx-pane-tab ${ctxPanelMode==='home'?'is-active':''}" data-ctx-tab="home" title="${esc(title)}">
    <span class="ctx-pane-tab-lbl truncate">${esc(title)}</span>${singleTab?branchBadge:''}
  </button>`;
  const browserTab=ctxBrowserOpen
    ?`<div class="ctx-pane-tab-wrap ${ctxPanelMode==='browser'?'is-active':''}">
        <button type="button" class="ctx-pane-tab ${ctxPanelMode==='browser'?'is-active':''}" data-ctx-tab="browser" title="${esc(browserTitle)}">
          ${ICONS.globe}<span class="ctx-pane-tab-lbl truncate">${esc(browserTitle)}</span>${browserRunning?'<i class="ctx-tab-dot" aria-hidden="true"></i>':''}
        </button>
        <button type="button" class="ctx-pane-tab-x" data-ctx-close-tab="browser" aria-label="关闭浏览器视图" title="关闭浏览器标签">×</button>
      </div>`
    :'';
  const reviewTab=ctxReviewState
    ?`<div class="ctx-pane-tab-wrap ${ctxPanelMode==='review'?'is-active':''}">
        <button type="button" class="ctx-pane-tab ${ctxPanelMode==='review'?'is-active':''}" data-ctx-tab="review" title="代码变更 Review">
          <svg class="icon icon-xs" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="9" y1="15" x2="15" y2="15"/><line x1="12" y1="12" x2="12" y2="18"/></svg>
          <span class="ctx-pane-tab-lbl truncate">Review</span>
        </button>
        <button type="button" class="ctx-pane-tab-x" data-ctx-close-tab="review" aria-label="关闭代码变更 Review" title="关闭代码变更 Review">×</button>
      </div>`
    :'';
  const fileTab=ctxFilePreview
    ?`<div class="ctx-pane-tab-wrap ${ctxPanelMode==='file'?'is-active':''}">
        <button type="button" class="ctx-pane-tab ${ctxPanelMode==='file'?'is-active':''}" data-ctx-tab="file" title="${esc(ctxFilePreview.name||'文件预览')}">
          ${fileTypeIconHtml(ctxFilePreview.name||'',ctxFilePreview.meta?.kind||'')}<span class="ctx-pane-tab-lbl truncate">${esc(ctxFilePreview.name||'文件预览')}</span>
        </button>
        <button type="button" class="ctx-pane-tab-x" data-ctx-close-tab="file" aria-label="关闭文件预览" title="关闭文件预览">×</button>
      </div>`
    :'';
  const maxed=typeof isCtxMaximized==='function'&&isCtxMaximized();
  const restoreBtn=maxed
    ?`<button type="button" class="tb-btn is-active" data-cmd="tbctxmax" data-tip="还原分栏" data-tip-pos="bottom" aria-label="还原分栏" aria-pressed="true">${ICONS.minimize}</button>`
    :'';
  return `<div class="ctx-pane-tabs ${singleTab?'is-single':''}" role="tablist" aria-label="右侧面板视图">${homeTab}${browserTab}${reviewTab}${fileTab}</div>
    <div class="tb-ctx-acts">
      ${restoreBtn}
      <button type="button" class="tb-btn is-active" data-cmd="tbrightpanel" data-tip="收起面板 (⇧⌘B)" data-tip-pos="bottom" aria-label="收起项目上下文面板" aria-pressed="true">${ICONS.sidebar}</button>
    </div>`;
}
function renderWorkspaceTreeNodes(ctxLine,relDir,depth){
  const lineMap=ctxTreeCache.get(ctxLine);
  const node=lineMap?lineMap.get(relDir):null;
  if(!node||node.loading){
    return `<div class="ctx-tree-status hint ap-loading-inline" data-depth="${Math.min(6,depth)}"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载目录…</span></div>`;
  }
  if(node.error){
    return `<div class="ctx-tree-status hint" data-depth="${Math.min(6,depth)}">${esc(node.error)}</div>`;
  }
  const entries=Array.isArray(node.entries)?node.entries:[];
  if(!entries.length){
    return `<div class="ctx-tree-status hint" data-depth="${Math.min(6,depth)}">空目录</div>`;
  }
  const expSet=ctxTreeExpanded.get(ctxLine)||new Set();
  const activeWsId=(ctxFilePreview&&ctxFilePreview.isWorkspaceFile)?ctxFilePreview.id:'';
  const dClamped=Math.min(6,depth);
  let out='';
  for(const ent of entries){
    if(ent.is_dir){
      const isOpen=expSet.has(ent.path);
      out+=`<button type="button" class="ctx-tree-row is-dir${isOpen?' is-open':''}" data-depth="${dClamped}" data-cmd="togglewstree" data-line="${esc(ctxLine)}" data-key="${esc(ent.path)}" title="${esc(ent.path)}" aria-expanded="${isOpen?'true':'false'}">`+
        `<span class="ctx-tree-chev" aria-hidden="true">${isOpen?ICONS.chevronDown:ICONS.chevronRight}</span>`+
        `<span class="ctx-tree-ico is-dir${isOpen?' is-open':''}" aria-hidden="true">${ICONS.folder}</span>`+
        `<span class="ctx-tree-name truncate">${esc(ent.name)}</span>`+
      `</button>`;
      if(isOpen){
        out+=renderWorkspaceTreeNodes(ctxLine,ent.path,depth+1);
      }
    }else{
      const wsId=`ws:${ctxLine}:${ent.path}`;
      const isActive=activeWsId===wsId;
      out+=`<button type="button" class="ctx-tree-row is-file${isActive?' is-active':''}" data-depth="${dClamped}" data-cmd="ctxpreviewwsfile" data-line="${esc(ctxLine)}" data-key="${esc(ent.path)}" title="${esc(ent.path+' · '+formatBytes(ent.size))}">`+
        `<span class="ctx-tree-chev is-spacer" aria-hidden="true"></span>`+
        `<span class="ctx-tree-ico" aria-hidden="true">${fileTypeIconHtml(ent.name,ent.kind||'file')}</span>`+
        `<span class="ctx-tree-name truncate">${esc(ent.name)}</span>`+
      `</button>`;
    }
  }
  if(node.truncated){
    out+=`<div class="ctx-tree-status hint" data-depth="${dClamped}">目录项较多，已展示前 ${entries.length} 项</div>`;
  }
  return out;
}
function renderWorkspaceTreeSectionHtml(ctxLine,ctx,q,isNative){
  if(!ctxLine||!ctx?.root_path||!ctx?.path_exists){
    return `<div class="ctx-tree-empty">
      <p class="hint ctx-empty-hint">${ctxLine?'当前项目尚未绑定本地目录':'选择左侧项目后可浏览工作区目录树'}</p>
      ${ctxLine?`<button type="button" class="btn-ghost btn-sm" data-cmd="linecfg" data-key="${esc(ctxLine)}">绑定工作区目录</button>`:''}
    </div>`;
  }
  const rootName=ctx.root_name||String(ctx.root_path).split('/').filter(Boolean).pop()||'工作区';
  if(q){
    const sKey=`${ctxLine}::${q}`;
    const hits=ctxWsSearchCache.get(sKey);
    if(!hits){
      return '<div class="ctx-tree-status hint ap-loading-inline" data-depth="0"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在检索工作区文件…</span></div>';
    }
    if(!hits.length){
      return '<p class="hint ctx-empty-hint">工作区中没有匹配的文件</p>';
    }
    const activeWsId=(ctxFilePreview&&ctxFilePreview.isWorkspaceFile)?ctxFilePreview.id:'';
    return `<div class="ctx-ws-tree">${hits.filter(it=>!it.is_dir).map(it=>{
      const wsId=`ws:${ctxLine}:${it.path}`;
      const isActive=activeWsId===wsId;
      const slash=it.path.lastIndexOf('/');
      const parentDir=slash>0?it.path.slice(0,slash):'';
      return `<button type="button" class="ctx-tree-row is-file is-search-hit${isActive?' is-active':''}" data-depth="0" data-cmd="ctxpreviewwsfile" data-line="${esc(ctxLine)}" data-key="${esc(it.path)}" title="${esc(it.path)}">`+
        `<span class="ctx-tree-ico" aria-hidden="true">${fileTypeIconHtml(it.name,'')}</span>`+
        `<span class="ctx-tree-hit-text"><strong class="truncate">${esc(it.name)}</strong>${parentDir?`<small class="truncate">${esc(parentDir)}</small>`:''}</span>`+
      `</button>`;
    }).join('')}</div>`;
  }
  return `<div class="ctx-ws-tree">
    <div class="ctx-tree-root-bar">
      <span class="ctx-tree-root-title truncate" title="${esc(ctx.root_path)}">${ICONS.folder}<span>${esc(rootName)}</span></span>
      <div class="ctx-tree-root-acts">
        <button type="button" class="icon-btn" data-cmd="refreshwstree" data-line="${esc(ctxLine)}" data-key="${esc(ctxLine)}" title="刷新目录树" aria-label="刷新目录树">${ICONS.refresh}</button>
        ${isNative?`<button type="button" class="icon-btn" data-cmd="nativereveal" data-key="${esc(ctx.root_path)}" title="在 Finder 打开工作区" aria-label="在 Finder 打开工作区">${ICONS.external}</button>`:''}
      </div>
    </div>
    <div class="ctx-tree-nodes">${renderWorkspaceTreeNodes(ctxLine,'',0)}</div>
  </div>`;
}
function renderContextSideDynamicHtml(ctxLine){
  const q=String(document.getElementById('ctxPanelSearch')?.value||'').trim().toLowerCase();
  const kind=typeof ctxArtKind!=='undefined'?ctxArtKind:'';
  const activeObj=ctxLine?(data?.lines||[]).find(l=>l.id===ctxLine):null;
  const ctx=activeObj?.context||{};
  const hasWorkspaceDir=Boolean(ctxLine&&ctx.root_path&&ctx.path_exists);
  const effectiveFilesTab=(ctxFilesTab==='workspace'&&hasWorkspaceDir)?'workspace':'artifacts';
  const detail=(typeof ctxLineDetailCache!=='undefined'&&ctxLine)?ctxLineDetailCache.get(ctxLine):null;
  const docFiles=Array.isArray(detail?.doc_files)?detail.doc_files:(Array.isArray(ctx.doc_files)?ctx.doc_files:[]);
  const instructions=String(detail?.instructions??ctx.instructions??'').trim();
  const isNative=Boolean(typeof window!=='undefined'&&window.apliotNative?.isNative);
  const rootDir=typeof artLibRootDir==='string'?artLibRootDir:'';
  const allArts=Array.isArray(typeof artLibItems!=='undefined'?artLibItems:null)?artLibItems:[];
  const scopedArts=allArts.filter(it=>!ctxLine||!it.line||it.line===ctxLine);
  const curTaskId=(page==='session'&&sessionTarget?.kind==='task')?sessionTarget.id:'';
  const filteredArts=scopedArts
    .filter(it=>(!kind||it.kind===kind)&&(!q||it.name.toLowerCase().includes(q)||it.rel_path.toLowerCase().includes(q)||(it.task_title||'').toLowerCase().includes(q)))
    .sort((a,b)=>((b.task===curTaskId?1:0)-(a.task===curTaskId?1:0))||((b.updated||0)-(a.updated||0)));
  const rawTasks=(data?.tasks||[]).filter(t=>!t.archived_at&&(!ctxLine||t.line===ctxLine)&&t.status!=='done');
  const rawCands=(data?.candidates||[]).filter(c=>!c.archived_at&&(!ctxLine||c.line===ctxLine));
  const matchQ=txt=>!q||String(txt||'').toLowerCase().includes(q);
  const activeTasks=rawTasks.filter(t=>matchQ(_sbDisplayGoalTaskTitle(t))||matchQ(t.title)||matchQ(statuses[t.status]||t.status));
  const pendingCands=rawCands.filter(c=>matchQ(_sbDisplayGoalTaskTitle(c))||matchQ(c.title));
  const kindPills=[['',viewUiText('全部')],['image',viewUiText('图片')],['markdown','文档'],['table','表格'],['code','代码']];
  const defFlow=ctx.default_flow?(flows[ctx.default_flow]||ctx.default_flow):'';
  const defAgent=ctx.default_agent
    ?(typeof formatExecCascadeTrigger==='function'
      ?(formatExecCascadeTrigger(ctx.default_agent,ctx.default_model_params||{}).fullLabel||formatExecCascadeTrigger(ctx.default_agent,ctx.default_model_params||{}).label)
      :(typeof agentDisplayLabel==='function'?agentDisplayLabel(ctx.default_agent):(names[ctx.default_agent]||ctx.default_agent)))
    :'';
  const bpSlots=Array.isArray(data?.browser_pool?.slots)?data.browser_pool.slots:[];
  const runningSlots=bpSlots.filter(s=>s.running);
  const totalLiveTabs=runningSlots.reduce((acc,s)=>acc+Number(s.tabs_count||0),0);
  const sharedOnline=runningSlots.some(s=>s.slot==='shared'&&s.mode==='embedded_electron');
  const browserSub=totalLiveTabs>0
    ?`${totalLiveTabs} 个页面运行中`
    :(sharedOnline?'右栏内置就绪':(runningSlots.length?viewUiText('后台运行中'):'右栏即开'));
  const browserLiveDot=(totalLiveTabs>0||runningSlots.length)?`<span class="ctx-tile-live" aria-label="${viewUiText('运行中')}"><i class="ctx-tab-dot" aria-hidden="true"></i></span>`:'';
  const ctxSummary=ctxLine?(ctx.root_name||ctx.root_path||'未绑定目录'):'新建或绑定';
  const quickGrid=`<div class="ctx-quick-grid">
    <button type="button" class="ctx-quick-tile" data-cmd="browserpool" data-key="">
      <div class="ctx-tile-top">${ICONS.globe}${browserLiveDot}</div>
      <div class="ctx-tile-text"><strong>${viewUiText('浏览器')}</strong><small class="truncate">${esc(browserSub)}</small></div>
    </button>
    ${ctxLine
      ?`<button type="button" class="ctx-quick-tile" data-cmd="linecfg" data-key="${esc(ctxLine)}">
          <div class="ctx-tile-top">${ICONS.sliders}</div>
          <div class="ctx-tile-text"><strong>项目上下文</strong><small class="truncate">${esc(ctxSummary)}</small></div>
        </button>`
      :`<button type="button" class="ctx-quick-tile" data-cmd="line">
          <div class="ctx-tile-top">${ICONS.folderPlus}</div>
          <div class="ctx-tile-text"><strong>项目上下文</strong><small class="truncate">${esc(ctxSummary)}</small></div>
        </button>`}
    <button type="button" class="ctx-quick-tile" data-cmd="${ctxLine?'openlinekb':'page'}" data-key="${esc(ctxLine||'knowledge')}">
      <div class="ctx-tile-top">${ICONS.book}</div>
      <div class="ctx-tile-text"><strong>${viewUiText('知识库')}</strong><small class="truncate">参考资料</small></div>
    </button>
    <button type="button" class="ctx-quick-tile" data-cmd="new">
      <div class="ctx-tile-top">${ICONS.compose}</div>
      <div class="ctx-tile-text"><strong>新建交办</strong><small class="truncate">快速派活</small></div>
    </button>
  </div>`;
  const lineSwitcher=(!ctxLine&&(data?.lines||[]).length>1)
    ?`<div class="ctx-line-pills">${(data.lines||[]).map(l=>`<button type="button" class="ctx-line-pill" data-cmd="org" data-key="${esc(l.id)}">${esc(l.name)}</button>`).join('')}</div>`
    :'';
  const ctxDetailsHtml=ctxLine&&(docFiles.length||instructions||defFlow||defAgent)
    ?`<div class="ctx-meta-card">
        ${docFiles.length?`<div class="ctx-doc-chips">${docFiles.map(d=>`<span class="chip">${esc(d.name)}</span>`).join('')}</div>`:''}
        ${defFlow||defAgent?`<div class="ctx-defaults hint">${[defFlow&&`默认流程：${defFlow}`,defAgent&&`默认模型：${defAgent}`].filter(Boolean).join(' · ')}</div>`:''}
        ${instructions?`<details class="ctx-inst-fold"><summary>项目说明与默认指令</summary><p class="ctx-inst-text">${esc(instructions)}</p></details>`:''}
      </div>`
    :'';
  const combinedTasks=[
    ...pendingCands.map(c=>({kind:'candidate',id:c.id,title:_sbDisplayGoalTaskTitle(c),statusLabel:viewUiText('待确认'),dot:'cand'})),
    ...activeTasks.map(t=>({kind:'task',id:t.id,title:_sbDisplayGoalTaskTitle(t),statusLabel:statuses[t.status]||t.status,dot:t.status==='blocked'?'warn':'run'})),
  ];
  const taskLimit=(q||ctxTasksExpanded)?combinedTasks.length:5;
  const visibleTasks=combinedTasks.slice(0,taskLimit);
  const taskRowsHtml=visibleTasks.length
    ?visibleTasks.map(item=>`<button type="button" class="ctx-task-row" data-cmd="session" data-key="${item.kind}:${esc(item.id)}"><span class="ctx-task-dot is-${item.dot}"></span><span class="ctx-task-title truncate">${esc(item.title)}</span><small>${esc(item.statusLabel)}</small></button>`).join('')
      +(combinedTasks.length>5&&!q?`<button type="button" class="ctx-expand-btn" data-ctx-expand="tasks">${ctxTasksExpanded?viewUiText('收起'):viewUiText('查看全部') + " "+combinedTasks.length+' 条'}</button>`:'')
    :`<p class="hint ctx-empty-hint">${q?'没有匹配的进行中任务':'当前项目暂无进行中或待确认任务'}</p>`;
  const renderArtActions=it=>{
    const dlUrl=typeof peerAssetUrl==='function'?peerAssetUrl(it.download_url):it.download_url;
    return `<div class="ctx-art-acts">`+
    `<a class="icon-btn" href="${esc(dlUrl)}" download="${esc(it.name)}" title="${viewUiText('下载')}" aria-label="${viewUiText('下载')}">${ICONS.download}</a>`+
    (isNative&&it.abs_path?`<button type="button" class="icon-btn" data-cmd="nativereveal" data-key="${esc(it.abs_path)}" title="Finder ${viewUiText('显示')}" aria-label="Finder ${viewUiText('显示')}">${ICONS.external}</button>`:'')+
  `</div>`;
  };
  const renderTypedArtifactsHtml=()=>{
    if(typeof artLibLoading!=='undefined'&&artLibLoading&&!scopedArts.length){
      return '<p class="hint ctx-empty-hint ap-loading-inline"><span class="lw-health-spin" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>正在加载文件产物…</span></p>';
    }
    if(!filteredArts.length){
      return `<p class="hint ctx-empty-hint">${q||kind?'没有匹配的文件产物':'当前项目暂无文件产物'}</p>`;
    }
    const isActiveId=id=>Boolean(ctxFilePreview&&!ctxFilePreview.isWorkspaceFile&&ctxFilePreview.id===id);
    const logs=[];
    const protos=[];
    const images=[];
    const docs=[];
    for(const it of filteredArts){
      if(isScratchLogArtifact(it)){logs.push(it);continue;}
      if(/\.(?:html?|htm|svg)$/i.test(String(it.name||''))){protos.push(it);continue;}
      if(it.kind==='image'&&it.download_url){images.push(it);continue;}
      docs.push(it);
    }
    const sections=[];
    if(protos.length){
      sections.push(`<div class="ctx-art-group">
        <div class="ctx-art-group-label">交互原型 <em>${protos.length}</em></div>
        <div class="ctx-art-proto-list">${protos.map(it=>`<div class="ctx-art-row is-proto${isActiveId(it.id)?' is-selected':''}">
          <button type="button" class="ctx-art-main" data-cmd="ctxpreviewartifact" data-key="${esc(it.id)}" title="${esc(it.rel_path||it.name)}">
            ${fileTypeIconHtml(it.name,it.kind)}
            <span class="ctx-art-info">
              <strong class="truncate">${esc(it.name)}</strong>
              <small class="truncate">${it.task!==curTaskId&&it.task_title?`${esc(it.task_title)} · `:''}${esc(formatBytes(it.size))}</small>
            </span>
          </button>
          ${renderArtActions(it)}
        </div>`).join('')}</div>
      </div>`);
    }
    if(images.length){
      const imgCap=(q||kind||ctxFilesExpanded)?images.length:6;
      const visImgs=images.slice(0,imgCap);
      sections.push(`<div class="ctx-art-group">
        <div class="ctx-art-group-label">图片截图 <em>${images.length}</em></div>
        <div class="ctx-art-img-grid">${visImgs.map(it=>`<div class="ctx-art-row is-img-card${isActiveId(it.id)?' is-selected':''}">
          <button type="button" class="ctx-art-img-btn" data-cmd="ctxpreviewartifact" data-key="${esc(it.id)}" title="${esc(it.rel_path||it.name)}">
            <span class="ctx-art-img-frame"><img src="${esc(typeof peerAssetUrl==='function'?peerAssetUrl(it.raw_url||it.download_url):(it.raw_url||it.download_url))}" alt="${esc(it.name)}" loading="lazy"></span>
            <span class="ctx-art-img-meta"><strong class="truncate">${esc(it.name)}</strong><small>${esc(formatBytes(it.size))}</small></span>
          </button>
          ${renderArtActions(it)}
        </div>`).join('')}</div>
        ${images.length>imgCap?`<button type="button" class="ctx-expand-btn" data-ctx-expand="files">${viewUiText('查看全部')} ${images.length} 张图片</button>`:''}
      </div>`);
    }
    if(docs.length){
      const docCap=(q||kind||ctxFilesExpanded)?docs.length:10;
      const visDocs=docs.slice(0,docCap);
      sections.push(`<div class="ctx-art-group">
        ${(protos.length||images.length)?`<div class="ctx-art-group-label">文档与数据 <em>${docs.length}</em></div>`:''}
        <div class="ctx-art-clean-list">${visDocs.map(it=>`<div class="ctx-art-row is-clean${isActiveId(it.id)?' is-selected':''}">
          <button type="button" class="ctx-art-main" data-cmd="ctxpreviewartifact" data-key="${esc(it.id)}" title="${esc(it.rel_path||it.name)}">
            ${fileTypeIconHtml(it.name,it.kind)}
            <span class="ctx-art-info">
              <strong class="truncate">${esc(it.name)}</strong>
              ${it.task!==curTaskId&&it.task_title?`<small class="truncate">${esc(it.task_title)}</small>`:''}
            </span>
            <span class="ctx-art-size-pill">${esc(formatBytes(it.size))}</span>
          </button>
          ${renderArtActions(it)}
        </div>`).join('')}</div>
        ${docs.length>docCap?`<button type="button" class="ctx-expand-btn" data-ctx-expand="files">${viewUiText('查看全部')} ${docs.length} 个文件</button>`:''}
      </div>`);
    }
    if(logs.length){
      const autoOpen=Boolean(q||(!protos.length&&!images.length&&!docs.length));
      sections.push(`<details class="ctx-art-logs-fold" ${autoOpen?'open':''}>
        <summary><span>日志与调试文件 <em>${logs.length}</em></span><span class="ctx-art-fold-chev" aria-hidden="true">›</span></summary>
        <div class="ctx-art-log-list">${logs.map(it=>`<div class="ctx-art-row is-log-item${isActiveId(it.id)?' is-selected':''}">
          <button type="button" class="ctx-art-main" data-cmd="ctxpreviewartifact" data-key="${esc(it.id)}" title="${esc(it.rel_path||it.name)}">
            ${fileTypeIconHtml(it.name,it.kind)}
            <span class="ctx-art-log-name truncate">${esc(it.name)}</span>
            <span class="ctx-art-size-pill">${esc(formatBytes(it.size))}</span>
          </button>
          ${renderArtActions(it)}
        </div>`).join('')}</div>
      </details>`);
    }
    return `<div class="ctx-art-sections">${sections.join('')}</div>`;
  };
  const artsListHtml=renderTypedArtifactsHtml();
  const filesSectionHtml=`<section id="ctxSecFiles" class="ctx-section">
      <div class="ctx-sec-head is-files-head">
        <div class="ctx-files-seg" role="tablist" aria-label="右侧文件来源">
          ${hasWorkspaceDir?`<button type="button" class="ctx-files-seg-btn ${effectiveFilesTab==='workspace'?'is-active':''}" data-ctx-files-tab="workspace" role="tab" aria-selected="${effectiveFilesTab==='workspace'?'true':'false'}">工作区</button>`:''}
          <button type="button" class="ctx-files-seg-btn ${effectiveFilesTab==='artifacts'?'is-active':''}" data-ctx-files-tab="artifacts" role="tab" aria-selected="${effectiveFilesTab==='artifacts'?'true':'false'}">任务产物<em>${scopedArts.length}</em></button>
        </div>
        ${effectiveFilesTab==='artifacts'&&isNative&&rootDir?`<button type="button" class="textlink" data-cmd="nativereveal" data-key="${esc(rootDir)}">打开目录</button>`:''}
      </div>
      ${effectiveFilesTab==='workspace'
        ?renderWorkspaceTreeSectionHtml(ctxLine,ctx,q,isNative)
        :`<div class="ctx-kind-pills" role="group" aria-label="筛选产物类型">
            ${kindPills.map(([v,lbl])=>`<button type="button" class="ctx-kind-pill ${kind===v?'is-active':''}" data-ctx-art-kind="${esc(v)}">${esc(lbl)}</button>`).join('')}
          </div>
          <div class="ctx-art-list">${artsListHtml}</div>`}
    </section>`;
  const tasksSectionHtml=`<section id="ctxSecTasks" class="ctx-section">
      <div class="ctx-sec-head"><span>进行中与待确认 <em>${combinedTasks.length}</em></span></div>
      <div class="ctx-task-list">${taskRowsHtml}</div>
    </section>`;
  return `<section id="ctxSecQuick" class="ctx-section">
      ${lineSwitcher}
      ${quickGrid}
      ${ctxDetailsHtml}
    </section>
    ${filesSectionHtml}
    ${tasksSectionHtml}`;
}
function refreshContextSideDynamic(){
  const panel=document.getElementById('contextSidePanel');
  const dyn=document.getElementById('ctxSideDynamic');
  if(!panel||!dyn||panel.hidden||!data||ctxPanelMode!=='home')return;
  const ctxLine=resolveActiveProjectLine();
  const nextHtml=renderContextSideDynamicHtml(ctxLine);
  if(dyn._lastCtxHtml===nextHtml)return;
  const prevTop=dyn.scrollTop;
  const tpl=document.createElement('template');
  tpl.innerHTML=nextHtml;
  const nextSecs=Array.from(tpl.content.children);
  const curSecs=Array.from(dyn.children);
  const canDiffSections=curSecs.length===nextSecs.length&&curSecs.length>0&&curSecs.every((el,i)=>el.id&&el.id===nextSecs[i].id);
  if(canDiffSections){
    for(let i=0;i<curSecs.length;i++){
      const curSec=curSecs[i],nextSec=nextSecs[i];
      const nextSecHtml=nextSec.outerHTML;
      const curSecHtml=typeof curSec._renderedHtml==='string'?curSec._renderedHtml:curSec.outerHTML;
      if(curSecHtml!==nextSecHtml){
        const cloned=nextSec.cloneNode(true);
        cloned._renderedHtml=nextSecHtml;
        curSec.replaceWith(cloned);
      }
    }
  }else{
    dyn.innerHTML=nextHtml;
    for(const sec of Array.from(dyn.children)){
      sec._renderedHtml=sec.outerHTML;
    }
  }
  dyn._lastCtxHtml=nextHtml;
  dyn.scrollTop=prevTop;
}
function renderContextSidePanel(){
  if(typeof document==='undefined')return;
  const panel=document.getElementById('contextSidePanel');
  const ws=document.getElementById('workspace');
  const mob=typeof isMobileViewport==='function'&&isMobileViewport();
  const open=Boolean(data)&&!mob&&isCtxPanelOpen();
  if(ws){
    ws.classList.toggle('has-ctx-panel',open);
    ws.classList.toggle('has-ctx-browser',open&&ctxPanelMode==='browser');
    ws.classList.toggle('has-ctx-file',open&&ctxPanelMode==='file');
    if(!open)ws.classList.remove('ctx-maximized');
  }
  if(!panel)return;
  panel.hidden=!open;
  panel.classList.toggle('is-browser-mode',open&&ctxPanelMode==='browser');
  if(!open){
    if(typeof detachBrowserLiveStream==='function')detachBrowserLiveStream();
    return;
  }
  const ctxLine=resolveActiveProjectLine();
  if(panel.dataset.mounted!=='1'){
    panel.dataset.mounted='1';
    panel.innerHTML=`<div id="ctxPaneHome" class="ctx-pane-view">
        <div class="ctx-side-search-wrap">${ICONS.search}<input id="ctxPanelSearch" type="search" autocomplete="off" placeholder="搜索文件、任务，或输入网址打开…"><span id="ctxOmniUrlHint" class="ctx-omni-hint" hidden>↵ 打开网页</span></div>
        <div id="ctxSideDynamic" class="ctx-side-body"></div>
      </div>
      <div id="ctxPaneBrowser" class="ctx-pane-view is-browser" hidden></div>
      <div id="ctxPaneReview" class="ctx-pane-view is-review" hidden></div>
      <div id="ctxPaneFile" class="ctx-pane-view is-file" hidden></div>`;
    const searchEl=document.getElementById('ctxPanelSearch');
    if(searchEl){
      searchEl.oninput=()=>{
        const hintEl=document.getElementById('ctxOmniUrlHint');
        if(hintEl)hintEl.hidden=!parseOmniboxUrl(searchEl.value);
        const qVal=String(searchEl.value||'').trim().toLowerCase();
        const curL=resolveActiveProjectLine();
        if(qVal&&curL&&typeof ensureWorkspaceFileSearch==='function'){
          ensureWorkspaceFileSearch(curL,qVal);
        }
        refreshContextSideDynamic();
      };
      searchEl.onkeydown=async e=>{
        if(e.key!=='Enter'||e.isComposing)return;
        const url=parseOmniboxUrl(searchEl.value);
        if(url){
          e.preventDefault();
          searchEl.value='';
          const hintEl=document.getElementById('ctxOmniUrlHint');
          if(hintEl)hintEl.hidden=true;
          if(typeof openBrowserLive==='function'){
            await openBrowserLive('',{url});
          }else if(typeof openBrowserLiveModal==='function'){
            await openBrowserLiveModal('',null);
          }
          return;
        }
        const firstFile=document.querySelector('#ctxSideDynamic [data-cmd="ctxpreviewwsfile"], #ctxSideDynamic [data-cmd="ctxpreviewartifact"]');
        if(firstFile&&searchEl.value.trim()){
          e.preventDefault();
          firstFile.click();
          return;
        }
        const firstTask=document.querySelector('#ctxSideDynamic [data-cmd="session"]');
        if(firstTask&&searchEl.value.trim()){
          e.preventDefault();
          firstTask.click();
        }
      };
    }
  }
  syncContextSideTabsDom();
  applySavedPaneWidths();
  refreshContextSideHead();
  panel.dataset.ctxLine=ctxLine||'';
  if(ctxPanelMode==='home')refreshContextSideDynamic();
  if(ctxPanelMode==='browser'&&typeof syncBrowserLiveProjectScope==='function'){
    syncBrowserLiveProjectScope(ctxLine);
  }
  if(typeof ensureProjectArtifacts==='function'&&typeof artLibScope!=='undefined'&&artLibScope!==ctxLine){
    ensureProjectArtifacts(ctxLine).catch(()=>{});
  }
  if(ctxLine&&typeof ensureLineContextDetail==='function'){
    ensureLineContextDetail(ctxLine).catch(()=>{});
  }
  if(ctxLine&&typeof ensureWorkspaceTreeDir==='function'){
    const activeObj=(data?.lines||[]).find(l=>l.id===ctxLine);
    if(activeObj?.context?.root_path&&activeObj?.context?.path_exists){
      ensureWorkspaceTreeDir(ctxLine,'').catch(()=>{});
    }
  }
}
let _apTurnNavReady=false,_apTurnCardTimer=0,_apTurnCardHideTimer=0,_apTurnFlashTimer=0,_apTurnCardTarget=null,_apTurnCardRail=null;
const _apTurnSpyLock=new WeakMap();
function formatTurnDotTime(ts){
  const n=Number(ts||0);
  if(!n||n<=0)return '';
  const d=new Date(n*1000);
  if(Number.isNaN(d.getTime()))return '';
  const nowDate=new Date();
  const sameDay=d.getFullYear()===nowDate.getFullYear()&&d.getMonth()===nowDate.getMonth()&&d.getDate()===nowDate.getDate();
  if(sameDay)return d.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false});
  return d.toLocaleString('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});
}
function renderTurnDotRail(items,scrollId){
  if(!Array.isArray(items)||items.length<2)return '';
  const total=items.length;
  const dots=items.map((item,i)=>{
    const idx=i+1;
    const raw=String(item?.text||'').replace(/\s+/g,' ').trim();
    const preview=(raw||'未命名问题').slice(0,220);
    const ts=Number(item?.at||0);
    const kind=String(item?.kind||'');
    const timeLabel=formatTurnDotTime(ts);
    const aria=`跳转到第 ${idx} / ${total} 条：${preview.slice(0,60)}`;
    return `<button type="button" class="ap-turn-dot${idx===total?' is-active':''}" data-turn-target="${esc(item.id)}" data-turn-index="${idx}" data-turn-total="${total}" data-turn-text="${esc(preview)}" data-turn-time="${esc(timeLabel)}" data-turn-kind="${esc(kind)}" aria-label="${esc(aria)}"${idx===total?' aria-current="true"':''}><span class="ap-turn-dot-pip" aria-hidden="true"></span></button>`;
  }).join('');
  return `<nav class="ap-turn-rail" data-turn-rail="${esc(scrollId)}" aria-label="问题与任务快速导航"><div class="ap-turn-rail-track">${dots}</div></nav>`;
}
function hideTurnDotCard(){
  if(_apTurnCardTimer){clearTimeout(_apTurnCardTimer);_apTurnCardTimer=0;}
  if(_apTurnCardHideTimer){clearTimeout(_apTurnCardHideTimer);_apTurnCardHideTimer=0;}
  _apTurnCardTarget=null;
  _apTurnCardRail=null;
  if(typeof document==='undefined')return;
  const el=document.getElementById('apTurnDotCard');
  if(el)el.classList.remove('is-open');
}
function showTurnDotCard(dot){
  if(typeof document==='undefined'||!dot||!dot.isConnected)return;
  if(document.getElementById('apPopover')){hideTurnDotCard();return;}
  const text=String(dot.dataset.turnText||'').trim();
  if(!text){hideTurnDotCard();return;}
  const idx=String(dot.dataset.turnIndex||'1');
  const total=String(dot.dataset.turnTotal||'1');
  const timeLabel=String(dot.dataset.turnTime||'').trim();
  const kind=String(dot.dataset.turnKind||'').trim();
  const el=_ensureTipLayer('apTurnDotCard','ap-tooltip is-turn-card');
  el.className=`ap-tooltip is-turn-card ${_isApTipDark(dot)?'is-dark':'is-light'}`;
  el.innerHTML=`<div class="ap-turn-card-text">${esc(text)}</div>`
    +`<div class="ap-turn-card-foot"><span class="ap-turn-card-meta">${kind==='supplement'?'<span class="ap-turn-card-tag">补充</span>':''}<span class="ap-turn-card-idx">${esc(idx)} / ${esc(total)}</span></span>${timeLabel?`<span class="ap-turn-card-time">${esc(timeLabel)}</span>`:''}</div>`;
  el.style.left='-9999px';
  el.style.top='-9999px';
  el.classList.add('is-open');
  const rail=dot.closest('.ap-turn-rail');
  const railRect=rail?.getBoundingClientRect();
  const dotRect=dot.getBoundingClientRect();
  const er=el.getBoundingClientRect();
  const vw=window.innerWidth,vh=window.innerHeight;
  let left=(railRect?railRect.right:dotRect.right)+10;
  if(left+er.width>vw-8)left=Math.max(8,(railRect?railRect.left:dotRect.left)-er.width-10);
  let top=dotRect.top+(dotRect.height-er.height)/2;
  top=Math.max(8,Math.min(top,vh-er.height-8));
  el.style.left=Math.round(left)+'px';
  el.style.top=Math.round(top)+'px';
  _apTurnCardTarget=dot;
  _apTurnCardRail=rail||null;
}
function resolveTurnRailScroll(rail){
  if(!rail)return null;
  const key=String(rail.dataset.turnRail||'');
  if(key==='briefingBody')return rail.parentElement?.querySelector('.briefing-body')||null;
  return key?document.getElementById(key):null;
}
function setTurnRailActive(rail,targetId){
  if(!rail||!targetId)return;
  let activeDot=null;
  for(const dot of rail.querySelectorAll('.ap-turn-dot')){
    const match=dot.dataset.turnTarget===targetId;
    dot.classList.toggle('is-active',match);
    if(match){
      dot.setAttribute('aria-current','true');
      activeDot=dot;
    }else{
      dot.removeAttribute('aria-current');
    }
  }
  const track=rail.querySelector('.ap-turn-rail-track');
  if(activeDot&&track&&track.scrollHeight>track.clientHeight+1){
    const dTop=activeDot.offsetTop;
    const dBot=dTop+activeDot.offsetHeight;
    if(dTop<track.scrollTop+4)track.scrollTop=Math.max(0,dTop-6);
    else if(dBot>track.scrollTop+track.clientHeight-4)track.scrollTop=Math.max(0,dBot-track.clientHeight+6);
  }
}
function syncTurnRailActive(scrollEl,rail){
  if(!scrollEl||!rail)return;
  const lockUntil=_apTurnSpyLock.get(scrollEl)||0;
  if(lockUntil&&Date.now()<lockUntil)return;
  const anchors=Array.from(scrollEl.querySelectorAll('[data-turn-anchor]'));
  if(anchors.length<2)return;
  const scrollRect=scrollEl.getBoundingClientRect();
  const refY=scrollRect.top+Math.min(120,scrollRect.height*0.28);
  const maxScroll=Math.max(0,scrollEl.scrollHeight-scrollEl.clientHeight);
  let activeIdx=0;
  if(maxScroll<=16){
    activeIdx=anchors.length-1;
  }else if((scrollEl.scrollHeight-scrollEl.scrollTop-scrollEl.clientHeight)<=16){
    let found=-1;
    for(let i=anchors.length-1;i>=0;i--){
      if(anchors[i].getBoundingClientRect().top<scrollRect.bottom-16){found=i;break;}
    }
    activeIdx=found>=0?found:anchors.length-1;
  }else if(scrollEl.scrollTop<=8){
    activeIdx=0;
  }else{
    for(let i=0;i<anchors.length;i++){
      if(anchors[i].getBoundingClientRect().top<=refY)activeIdx=i;
      else break;
    }
  }
  const id=anchors[activeIdx]?.dataset.turnAnchor;
  if(id)setTurnRailActive(rail,id);
}
function _scrollAndFlashElement(scrollEl,targetEl,flashSelector='.cf-user-pill, .msg-bubble-user'){
  if(!scrollEl||!targetEl)return;
  const nextTop=Math.max(0,scrollEl.scrollTop+(targetEl.getBoundingClientRect().top-scrollEl.getBoundingClientRect().top)-18);
  const reduced=typeof window!=='undefined'&&window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  scrollEl.scrollTo({top:nextTop,behavior:reduced?'auto':'smooth'});
  for(const prev of document.querySelectorAll('.is-turn-flash'))prev.classList.remove('is-turn-flash');
  const flashEl=targetEl.querySelector(flashSelector)||targetEl;
  void flashEl.offsetWidth;
  flashEl.classList.add('is-turn-flash');
  if(_apTurnFlashTimer)clearTimeout(_apTurnFlashTimer);
  _apTurnFlashTimer=setTimeout(()=>{
    _apTurnFlashTimer=0;
    flashEl.classList.remove('is-turn-flash');
  },900);
}
function jumpToTurnAnchor(targetId,scrollId='sessionScroll'){
  if(typeof document==='undefined'||!targetId)return false;
  const scrollEl=document.getElementById(scrollId)||document.getElementById('sessionScroll')||document.getElementById('chatScroll');
  if(!scrollEl)return false;
  const safeId=typeof CSS!=='undefined'&&CSS.escape?CSS.escape(targetId):String(targetId).replace(/"/g,'\\"');
  const targetEl=scrollEl.querySelector(`[data-turn-anchor="${safeId}"]`);
  if(!targetEl)return false;
  _apTurnSpyLock.set(scrollEl,Date.now()+480);
  if(scrollEl.id==='chatScroll'||scrollEl.matches?.('[data-chat-scroll="1"]')){
    if(typeof cancelChatBottomPin==='function')cancelChatBottomPin();
    if(typeof _chatUserScrolledUp!=='undefined')_chatUserScrolledUp=true;
  }else if(scrollEl.id==='sessionScroll'){
    if(typeof cancelSessionBottomPin==='function')cancelSessionBottomPin();
    if(typeof _streamUserScrolledUp!=='undefined')_streamUserScrolledUp=true;
  }
  const rail=document.querySelector(`.ap-turn-rail[data-turn-rail="${scrollEl.id}"]`);
  if(rail)setTurnRailActive(rail,targetId);
  _scrollAndFlashElement(scrollEl,targetEl,'.cf-user-pill, .msg-bubble-user');
  return true;
}
function jumpToChatMessage(msgId,scrollId='chatScroll'){
  if(typeof document==='undefined'||!msgId)return false;
  const scrollEl=document.getElementById(scrollId)||document.getElementById('chatScroll');
  if(!scrollEl)return false;
  const safeId=typeof CSS!=='undefined'&&CSS.escape?CSS.escape(msgId):String(msgId).replace(/"/g,'\\"');
  const targetEl=scrollEl.querySelector(`[data-msg-id="${safeId}"]`);
  if(!targetEl)return false;
  if(typeof cancelChatBottomPin==='function')cancelChatBottomPin();
  if(typeof _chatUserScrolledUp!=='undefined')_chatUserScrolledUp=true;
  _scrollAndFlashElement(scrollEl,targetEl,'.msg-bubble-user');
  return true;
}
function jumpToTurnDot(dot){
  const rail=dot?.closest('.ap-turn-rail');
  const targetId=String(dot?.dataset.turnTarget||'');
  if(!rail||!targetId)return;
  const scrollEl=resolveTurnRailScroll(rail);
  if(!scrollEl)return;
  jumpToTurnAnchor(targetId,scrollEl.id);
  hideTurnDotCard();
}
let _apTurnResizeObs=null;
function syncTurnRailFit(rail,scrollEl){
  if(!rail||!rail.isConnected)return;
  const host=rail.parentElement;
  if(!host)return;
  const hr=host.getBoundingClientRect();
  if(!hr.width){rail.classList.add('is-narrow-hidden');return;}
  const isBubble=host.classList.contains('office-briefing-bubble');
  const contentEl=scrollEl?.querySelector('.session-stream, .chat-stream, .agent-thread, .briefing-main');
  let hide=false;
  if(typeof window!=='undefined'&&window.innerWidth<=760){
    hide=true;
  }else if(isBubble){
    const cr=contentEl?contentEl.getBoundingClientRect():null;
    const gutter=cr?(cr.left-hr.left):0;
    hide=hr.width<560||gutter<20;
  }else{
    const cr=contentEl?contentEl.getBoundingClientRect():null;
    const gutter=cr?(cr.left-hr.left):0;
    hide=hr.width<840||gutter<34;
  }
  rail.classList.toggle('is-narrow-hidden',hide);
  if(hide&&_apTurnCardRail===rail)hideTurnDotCard();
}
function syncAllTurnRailFits(){
  if(typeof document==='undefined')return;
  for(const rail of document.querySelectorAll('.ap-turn-rail')){
    syncTurnRailFit(rail,resolveTurnRailScroll(rail));
  }
}
function bindTurnDotRails(scope=document){
  if(typeof document==='undefined'||!scope)return;
  for(const rail of scope.querySelectorAll('.ap-turn-rail')){
    const scrollEl=resolveTurnRailScroll(rail);
    if(!scrollEl)continue;
    if(scrollEl.dataset.turnSpyBound!=='1'){
      scrollEl.dataset.turnSpyBound='1';
      let raf=0;
      scrollEl.addEventListener('scroll',()=>{
        if(raf)return;
        raf=requestAnimationFrame(()=>{
          raf=0;
          const curRail=scrollEl.parentElement?.querySelector('.ap-turn-rail');
          if(curRail)syncTurnRailActive(scrollEl,curRail);
        });
      },{passive:true});
    }
    const host=rail.parentElement;
    if(host&&typeof ResizeObserver!=='undefined'){
      if(!_apTurnResizeObs){
        _apTurnResizeObs=new ResizeObserver(()=>syncAllTurnRailFits());
      }
      if(host.dataset.turnResizeObs!=='1'){
        host.dataset.turnResizeObs='1';
        _apTurnResizeObs.observe(host);
      }
    }
    syncTurnRailFit(rail,scrollEl);
    syncTurnRailActive(scrollEl,rail);
  }
}
function initTurnDotNav(){
  if(typeof document==='undefined'||_apTurnNavReady)return;
  _apTurnNavReady=true;
  if(typeof window!=='undefined'){
    window.addEventListener('resize',syncAllTurnRailFits,{passive:true});
  }
  document.addEventListener('pointerover',e=>{
    if(e.pointerType&&e.pointerType!=='mouse')return;
    const dot=e.target?.closest?.('.ap-turn-dot');
    if(!dot)return;
    if(_apTurnCardHideTimer){clearTimeout(_apTurnCardHideTimer);_apTurnCardHideTimer=0;}
    if(_apTurnCardTimer){clearTimeout(_apTurnCardTimer);_apTurnCardTimer=0;}
    const rail=dot.closest('.ap-turn-rail');
    const isCardOpen=document.getElementById('apTurnDotCard')?.classList.contains('is-open');
    if(isCardOpen&&_apTurnCardRail===rail){
      if(_apTurnCardTarget!==dot)showTurnDotCard(dot);
      return;
    }
    _apTurnCardTimer=setTimeout(()=>{
      _apTurnCardTimer=0;
      if(dot.isConnected)showTurnDotCard(dot);
    },60);
  });
  document.addEventListener('pointerout',e=>{
    const fromRail=e.target?.closest?.('.ap-turn-rail');
    if(!fromRail)return;
    const toRail=e.relatedTarget?.closest?.('.ap-turn-rail');
    if(toRail===fromRail)return;
    if(_apTurnCardTimer){clearTimeout(_apTurnCardTimer);_apTurnCardTimer=0;}
    if(_apTurnCardHideTimer)clearTimeout(_apTurnCardHideTimer);
    _apTurnCardHideTimer=setTimeout(()=>{
      _apTurnCardHideTimer=0;
      hideTurnDotCard();
    },40);
  });
  document.addEventListener('click',e=>{
    const dot=e.target?.closest?.('.ap-turn-dot');
    if(!dot)return;
    e.preventDefault();
    jumpToTurnDot(dot);
  });
  document.addEventListener('focusin',e=>{
    if(!e.target?.matches?.(':focus-visible'))return;
    const dot=e.target?.closest?.('.ap-turn-dot');
    if(dot)showTurnDotCard(dot);
  });
}
if(typeof document!=='undefined'){initApTooltips();initTurnDotNav();initPaneResizers();}
